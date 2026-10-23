"""
Auto-Pricing Matcher Engine for QĐ 46/2025/QĐ-UBND.
Maps item descriptions parsed from pasted AI output to official QĐ 46 catalog items,
detecting tree specifications and building adjustments automatically.
"""
import re
from typing import List, Dict, Any, Optional, Tuple, Union
from core.models import MainItemBlock, AdjustmentItem, Household
from core.calculator import format_currency, eval_expr, clean_stt, compute_adjustment_price, finite_number, try_eval_expr, rounded_vnd
from data.qd46_repo import QD46Repository, COMPOSITE_TREE_MAP, remove_accents

def is_text_bracket(bracket_str: str) -> bool:
    """
    Returns True only if bracket contains descriptive text (Vietnamese letters/words),
    NOT math expressions or calculations like (2,7 + 2,5) or (1,8 + 3,4) or (2,3 + 6 + 1,5).
    """
    inner = bracket_str.strip('()[]{} ')
    has_math_ops = bool(re.search(r'[\+\-\*\/xX=]', inner))
    has_digits = bool(re.search(r'\d', inner))
    words = [w for w in re.split(r'[^a-zA-Zà-ỹÀ-Ỹ]+', inner) if len(w) >= 2]
    # If it contains math operations on numbers and has no actual words of length >= 2
    if has_math_ops and has_digits and not words:
        return False
    # If it only contains numbers, symbols or punctuation without words
    if not words:
        return False
    return True

def extract_bracket_notes(text: str) -> Tuple[str, str]:
    """
    Separates descriptive text notes inside parentheses or brackets from the main asset name.
    E.g. 'Khối xây gạch đặc (kê sân)' -> ('Khối xây gạch đặc', '(kê sân)')
    Math formulas like 'KT: (2,7 + 2,5) x 2,3' are ignored and NOT treated as bracket notes.
    """
    if not text:
        return "", ""
    matches = re.findall(r'[\(\[\{][^\)\]\}]+[\)\]\}]', text)
    valid_brackets = [b for b in matches if is_text_bracket(b)]
    clean_text = text
    for b in valid_brackets:
        clean_text = clean_text.replace(b, ' ')
    clean_text = re.sub(r'\s+', ' ', clean_text).strip()
    bracket_notes = " ".join(valid_brackets).strip()
    return clean_text, bracket_notes

def parse_cylinder_volume(text: str) -> Tuple[Optional[float], str]:
    """
    Parses diameter and height from text like:
    'ĐK: 2,7m; cao 1,6m' or 'DK 0,8m, cao 1,3m' or 'D=2.7m h=1.6m'
    Returns (calculated_m3, formula_str)
    """
    m_d = re.search(r'(?:đường kính|duong kinh|đk|dk|\bd\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|cm|mm)?', text, re.IGNORECASE)
    m_h = re.search(r'(?:chiều sâu|chieu sau|chiều cao|chieu cao|sâu|sau|cao|\bh\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m?', text, re.IGNORECASE)
    if m_d and m_h:
        d_val = float(m_d.group(1).replace(',', '.'))
        h_val = float(m_h.group(1).replace(',', '.'))
        r_val = d_val / 2.0
        vol = 3.14159265 * (r_val ** 2) * h_val
        d_str = m_d.group(1)
        h_str = m_h.group(1)
        expr = f"3,1416 x ({d_str}/2)² x {h_str}"
        return vol, expr
    return None, ""

def parse_well_dimensions(text: str) -> Tuple[float, float, str, str]:
    """
    Parses diameter (m) and depth (m) for wells.
    Returns (d_val_m, h_val_m, d_str, h_str)
    """
    # 1. Diameter
    m_d = re.search(r'(?:đường kính|duong kinh|đk|dk|\bd\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|cm|mm)?', text, re.IGNORECASE)
    d_val = 0.8
    d_str = "0,8"
    if m_d:
        raw_num = float(m_d.group(1).replace(',', '.'))
        unit = (m_d.group(2) or "").lower()
        if unit == "mm":
            d_val = raw_num / 1000.0
            d_str = f"{d_val:g}".replace('.', ',')
        elif unit == "cm":
            d_val = raw_num / 100.0
            d_str = f"{d_val:g}".replace('.', ',')
        elif raw_num >= 50:
            d_val = raw_num / 1000.0
            d_str = f"{d_val:g}".replace('.', ',')
        else:
            d_val = raw_num
            d_str = m_d.group(1)

    # 2. Depth H
    m_h = re.search(r'(?:chiều sâu|chieu sau|chiều cao|chieu cao|sâu|sau|cao|\bh\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m?', text, re.IGNORECASE)
    h_val = 5.0
    h_str = "5"
    if m_h:
        h_val = float(m_h.group(1).replace(',', '.'))
        h_str = m_h.group(1)

    return d_val, h_val, d_str, h_str

def parse_tile_dimensions(text: str) -> Tuple[Optional[float], Optional[str]]:
    """
    Parses ceramic tile dimensions from text like 'tiết diện 0,4 x 0,4m' or '(0,45 x 0,45)' or '40x40cm'.
    Returns (area_in_m2, dimension_calculation_expression).
    E.g. for '0,45 x 0,45' -> (0.2025, '0,45 x 0,45')
    for '40x40cm' -> (0.16, '0,4 x 0,4')
    for '0,16m2' -> (0.16, '0,16m2')
    """
    if not text:
        return None, None
    # 1. Look for m format: e.g. 0,4 x 0,4m or 0,85 x 0,6 or (0,45 x 0,45)
    m_m = re.search(r'([0-9]+[.,][0-9]+)\s*[xX*]\s*([0-9]+[.,][0-9]+)', text)
    if m_m:
        try:
            d1_str = m_m.group(1).replace('.', ',')
            d2_str = m_m.group(2).replace('.', ',')
            w = float(m_m.group(1).replace(',', '.'))
            h = float(m_m.group(2).replace(',', '.'))
            area = w * h
            return area, f"{d1_str} x {d2_str}"
        except Exception:
            pass
    # 2. Look for cm format: e.g. 40x40cm, 30 x 30 cm, 60x60 cm
    m_cm = re.search(r'([0-9]{2,3})\s*[xX*]\s*([0-9]{2,3})\s*cm\b', text)
    if m_cm:
        try:
            c1 = float(m_cm.group(1))
            c2 = float(m_cm.group(2))
            w = c1 / 100.0
            h = c2 / 100.0
            area = w * h
            d1_str = f"{w:g}".replace('.', ',')
            d2_str = f"{h:g}".replace('.', ',')
            return area, f"{d1_str} x {d2_str}"
        except Exception:
            pass
    # 3. Direct single area mention: e.g. "0,16m2"
    m_a = re.search(r'([0-9]+[.,][0-9]+)\s*m2\b', text, re.IGNORECASE)
    if m_a:
        try:
            val = float(m_a.group(1).replace(',', '.'))
            return val, f"{m_a.group(1).replace('.', ',')}m2"
        except Exception:
            pass
    return None, None

def parse_tile_area(text: str) -> Optional[float]:
    """
    Parses ceramic tile dimensions from text like 'tiết diện 0,4 x 0,4m' or '0,85 x 0,6' or '40x40cm'
    Returns area in m2.
    """
    area, _ = parse_tile_dimensions(text)
    return area

def parse_frame_dimension(text: str) -> Optional[Tuple[int, int]]:
    """
    Parses door/window frame cross-section in cm, e.g. '6 x 18cm', '6x18', '5 x 25cm'
    Returns sorted tuple (min_dim, max_dim) in cm.
    """
    if not text:
        return None
    m = re.search(r'([0-9]+)\s*[xX*]\s*([0-9]+)\s*(?:cm\b)?', text)
    if m:
        try:
            d1 = int(m.group(1))
            d2 = int(m.group(2))
            return tuple(sorted([d1, d2]))
        except Exception:
            pass
    return None

def extract_floor_formula(text: str) -> Tuple[Optional[str], Optional[float]]:
    """
    Parses expressions specifying floor dimensions, e.g.:
    'Tầng 1: 7,8 x 11,3; Tầng 2: 7,8 x 11,3' -> '(7,8 x 11,3) + (7,8 x 11,3)', 176.28
    'T1: 7,8 x 11,3; T2: 7,8 x 11,3' -> '(7,8 x 11,3) + (7,8 x 11,3)', 176.28
    'Tầng 1: 80m2, Tầng 2: 80m2' -> '80 + 80', 160.0
    'Sàn 1: 5 x 15; Sàn 2: 5 x 15' -> '(5 x 15) + (5 x 15)', 150.0
    """
    if not text:
        return None, None
    pattern = r'(?:t\u1ea7ng|tang|s\u00e0n|san|t)\s*([0-9ivx]+)\s*[:=]\s*([0-9\.,\+\-\*\/\(\)\[\]\s xXm\u00b2]+?)(?=(?:t\u1ea7ng|tang|s\u00e0n|san|t)\s*[0-9ivx]+|;|\,\s*(?:t\u1ea7ng|tang|s\u00e0n|san|t|\D)|$)'
    matches = re.findall(pattern, text, re.IGNORECASE)
    if len(matches) >= 2:
        parts = []
        for fl_idx, expr in matches:
            clean_expr = expr.strip().rstrip(';,')
            clean_expr = re.sub(r'm2|m\u00b2|m\b', '', clean_expr, flags=re.IGNORECASE).strip()
            m_math = re.match(r'^([0-9\.,\+\-\*\/\(\)\[\]\s xX]+)', clean_expr)
            if m_math:
                clean_expr = m_math.group(1).strip()
            v, _ = eval_expr(clean_expr)
            if v > 0:
                if any(op in clean_expr for op in ['+', '-', '*', 'x', 'X', '/']):
                    parts.append(f"({clean_expr})")
                else:
                    parts.append(clean_expr)
        if len(parts) >= 2:
            combined = " + ".join(parts)
            tot_v, _ = eval_expr(combined)
            return combined, tot_v
    return None, None

def extract_formula(text: str) -> str:
    """
    Extracts math expression/dimensions from handwritten text like:
    'KT: 2 x 1,35' -> '2 x 1,35'
    'KT: (1,8 + 3,4) x 0,3 x 0,4' -> '(1,8 + 3,4) x 0,3 x 0,4'
    'KT: [(1,5 + 0,3) x 0,12] + ...' -> '[(1,5 + 0,3) x 0,12] + ...'
    '(2,3 + 6 + 1,5 + 0,84) x 0,22 x 0,22' -> '(2,3 + 6 + 1,5 + 0,84) x 0,22 x 0,22'
    """
    if not text:
        return ""
    # Floor formulas (Tầng 1: ..., Tầng 2: ...)
    floor_f, _ = extract_floor_formula(text)
    if floor_f:
        return floor_f

    # 1. Look for explicit KT:, Kích thước: prefix (supports nested brackets [], {})
    m = re.search(r'(?:KT|kt|Kt|Kích thước|Kich thuoc|KTH|kth)\s*[:=]\s*([0-9\.,\+\-\*\/\(\)\[\]\{\}\s xX]+)', text)
    if m:
        expr = m.group(1).strip().rstrip(';,')
        v, _ = eval_expr(expr)
        if v > 0:
            return expr

    # Clean profile / cross-section specs from text before general math search
    # e.g. 'bản 6x18; 3 x 2 + ...' -> '3 x 2 + ...'
    clean_text = text
    clean_text = re.sub(r'(?:bản|ban|tiết diện khung|tiet dien khung|tiết diện|tiet dien)\s*[:=]?\s*\d+\s*[xX*]\s*\d+(?:\s*(?:mm|cm))?\s*[;,:]?\s*', '', clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r'(?:khung\s*)?\b\d+\s*[xX*]\s*\d+\s*(?:mm|cm)\s*[;,:]?\s*', '', clean_text, flags=re.IGNORECASE)
    clean_text = re.sub(r'^\s*(?:khung\s*)?\d+\s*[xX*]\s*\d+\s*[;,:]\s*', '', clean_text, flags=re.IGNORECASE)

    # 2. General math expression with +, -, *, /, x, X, and brackets
    m2 = re.search(r'([\[\(]?[0-9]+(?:[\.,][0-9]+)?[\)\]]?\s*[\*xX\+\/]\s*[\(\[]?[0-9\.,\+\-\*\/\(\)\[\]\{\}\s xX]+)', clean_text)
    if m2:
        tail = clean_text[m2.end():].lstrip()
        # Do not treat steel profile or cross section specs like 9x80mm, 2x40mm, 5x2,5cm as formulas
        if not re.match(r'^(?:mm|cm)\b', tail, re.IGNORECASE):
            expr = m2.group(1).strip().rstrip(';,')
            if not any(op in expr for op in ['+', '-', '/', '(', ')', '[', ']', '{', '}']):
                if re.match(r'^\d+\s*[xX*]\s*\d+$', expr.strip()):
                    if any(w in text.lower() for w in ['khung', 'tiet dien', 'tiết diện', 'bản', 'ban', 'hop', 'hộp', 'md', 'm dài', 'm dai']):
                        return ""
            v, _ = eval_expr(expr)
            if v > 0:
                return expr
    return ""

ADMIN_STOP_WORDS = {
    'boi', 'thuong', 'ho', 'tro', 'kinh', 'phi', 'tong', 'cong',
    'hang', 'muc', 'tai', 'san', 'trinh', 'chi',
    'phan', 'danh', 'sach', 'bien', 'ban', 'kiem', 'dem', 'ghi', 'chu', 'khac'
}

def is_generic_non_asset(ten: str, quy_cach: str = '') -> bool:
    """
    Returns True if the item is just a generic administrative header or category phrase,
    such as 'Bồi thường, hỗ trợ', 'Kinh phí bồi thường', 'Tổng cộng', etc.
    These should NOT be priced automatically as concrete assets.
    """
    clean = remove_accents(ten).lower().strip()
    clean = re.sub(r'[\,\;\:\-\_\.\(\)\[\]\/\\]+', ' ', clean)
    words = [w for w in clean.split() if w]
    if not words:
        return True

    # Floor labels in a BBKĐ are grouping headers (e.g. "Tầng 1"), not
    # assets.  Keep an actual asset such as "Nhà 1 tầng" eligible for lookup.
    if re.fullmatch(r"tang\s*(?:\d+|[ivx]+)", " ".join(words), flags=re.IGNORECASE):
        return True

    substantive = [w for w in words if w not in ADMIN_STOP_WORDS]
    if not substantive:
        qc_clean = remove_accents(quy_cach).lower().strip()
        qc_words = [w for w in re.sub(r'[\,\;\:\-\_\.\(\)\[\]\/\\]+', ' ', qc_clean).split() if w]
        qc_substantive = [w for w in qc_words if w not in ADMIN_STOP_WORDS]
        if not qc_substantive:
            return True
TREE_ALIAS_MAP = {
    "hong xiem": ("Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả khác (Hồng Xiêm)"),
    "cay hong xiem": ("Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả khác (Hồng Xiêm)"),
    "sa bo che": ("Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả khác (Hồng Xiêm)"),
    "saboche": ("Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả khác (Hồng Xiêm)"),
    "thau dau": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Xoan đâu"),
    "thau": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Xoan đâu"),
    "xoan dau": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Xoan đâu"),
    "sang": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Sang"),
    "gioi": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Giới"),
    "mung": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Mưng"),
    "loc vung": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Lộc vừng"),
    "cay loc vung": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Lộc vừng"),
    "tram": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Trâm"),
    "mang cau": ("Na, mơ, đào, mận", "PL02 - I. CÂY ĂN QUẢ", "Cây Mãng cầu"),
    "vai thieu": ("Xoài, nhãn, vải, vú sữa, hồng", "PL02 - I. CÂY ĂN QUẢ", "Cây Vải"),
    "sau": ("Cây mưng, bàng, phượng", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây Sấu"),
    "tro": ("Tro, cọ", "PL02 - II. CÂY VƯỜN LẤY QUẢ, LẤY LÁ, LẤY GỖ", "Cây Tro"),
    "co": ("Tro, cọ", "PL02 - II. CÂY VƯỜN LẤY QUẢ, LẤY LÁ, LẤY GỖ", "Cây Cọ"),
    "chanh day": ("Chanh dây, nho, gấc", "PL02 - I. CÂY ĂN QUẢ", "Cây Chanh dây"),
    "chanh leo": ("Chanh dây, nho, gấc", "PL02 - I. CÂY ĂN QUẢ", "Cây Chanh leo"),
    "cay lay go": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây lấy gỗ khác"),
    "cay lay go khac": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây lấy gỗ khác"),
    "lay go": ("Các loại cây trồng rừng nguyên liệu", "PL02 - III. CÂY TRỒNG RỪNG, CÂY LÂM NGHIỆP, PHÒNG HỘ, CHẮN SÓNG …", "Cây lấy gỗ khác"),
    "quat": ("(chanh, quýt", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả có múi khác (Quất)"),
    "cay quat": ("(chanh, quýt", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả có múi khác (Quất)"),
    "tac": ("(chanh, quýt", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả có múi khác (Tắc)"),
    "cay tac": ("(chanh, quýt", "PL02 - I. CÂY ĂN QUẢ", "Cây ăn quả có múi khác (Tắc)"),
    "mia": ("Mía trồng chưa thu hoạch", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Mía trồng chưa thu hoạch"),
    "cay mia": ("Mía trồng chưa thu hoạch", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Mía trồng chưa thu hoạch"),
    "bap": ("Ngô", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Ngô"),
    "cay bap": ("Ngô", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Ngô"),
    "dau phong": ("Lạc, vừng", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Lạc, vừng, đậu đỗ… chưa thu hoạch"),
    "khoai mi": ("Sắn, dong riềng", "PL02 - VI. CÂY TRỒNG HÀNG NĂM", "Sắn, dong riềng, gừng, nghệ, … chưa thu hoạch"),
}

class MatchResult:
    def __init__(self, raw_item: Dict[str, Any], block: Optional[MainItemBlock], confidence: float, explanation: str):
        self.raw_item = raw_item
        self.block = block
        self.confidence = confidence
        self.explanation = explanation

    @property
    def display_stt(self) -> str:
        if self.block and self.block.stt is not None and str(self.block.stt).strip() != "":
            return clean_stt(self.block.stt)
        return clean_stt(self.raw_item.get("stt", ""))

    @property
    def is_matched(self) -> bool:
        if self.block and self.block.section == "I":
            return True
        if self.block and self.block.is_composite_parent and self.block.adjustments:
            return all(adj.price > 0 for adj in self.block.adjustments) and self.confidence >= 0.5
        return self.block is not None and abs(self.display_price) > 0 and self.confidence >= 0.5

    @property
    def display_name(self) -> str:
        if self.block:
            name = self.block.name
        else:
            name = self.raw_item.get("ten_tai_san", "")
        return re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(name)).strip()

    @property
    def display_unit(self) -> str:
        if self.block:
            return self.block.unit
        return self.raw_item.get("dvt", "")

    @property
    def display_qty(self) -> float:
        if self.block:
            if self.block.is_composite_parent and self.block.adjustments:
                return sum(a.qty for a in self.block.adjustments)
            return self.block.qty
        raw_qty = next((self.raw_item.get(key) for key in ("so_luong", "khoi_luong", "sl")
                        if self.raw_item.get(key) is not None and str(self.raw_item.get(key)).strip() != ""), 0.0)
        parsed = try_eval_expr(str(raw_qty))
        if parsed is not None:
            return parsed
        try:
            return finite_number(str(raw_qty).strip().replace(',', '.'), "Khối lượng")
        except ValueError:
            return 0.0

    @property
    def display_qty_expr(self) -> str:
        if self.block and self.block.qty_expr:
            return self.block.qty_expr
        if self.block and self.block.is_composite_parent and self.block.adjustments:
            exprs = [a.qty_expr for a in self.block.adjustments if a.qty_expr]
            if exprs:
                return "; ".join(exprs)
        return str(self.raw_item.get("phep_tinh", "") or self.raw_item.get("phep_tinh_khoi_luong", "") or "")

    @property
    def display_price(self) -> float:
        if self.block:
            if self.block.is_composite_parent and self.block.adjustments:
                if len(self.block.adjustments) == 1:
                    return self.block.adjustments[0].price
                prices = {a.price for a in self.block.adjustments}
                if len(prices) == 1:
                    return next(iter(prices))
                return rounded_vnd(self.block.amount / max(self.display_qty, 1.0))
            if self.block.section == "II" and self.block.adjustments:
                return self.block.net_unit_price
            return self.block.price
        return 0.0

    @property
    def display_amount(self) -> float:
        if self.block:
            return self.block.amount
        return 0.0

    @property
    def display_line_amount(self) -> float:
        """Amount for the visible matched line, excluding child adjustments."""
        if self.block:
            if self.block.is_composite_parent:
                # Composite items have no own price; their child line is the
                # priced row shown by the matcher.
                return self.block.amount
            return self.block.direct_amount
        return 0.0

    @property
    def display_adjustment_amount(self) -> float:
        if self.block:
            return sum(adj.amount for adj in self.block.adjustments)
        return 0.0

def synthesize_combined_item_name(cat_item: Optional[Dict[str, Any]], scanned_name: str = "", adjustments: Optional[List[Any]] = None, raw_item: Optional[Dict[str, Any]] = None) -> str:
    """
    Tổng hợp tên tài sản/công trình kết hợp chuẩn xác giữa quy cách kỹ thuật định mức theo QĐ 46
    và hiện trạng thực tế khảo sát (từ BBKĐ scan được cùng các điều chỉnh tương ứng).

    Quy tắc nghiệp vụ:
    - Nếu KHÔNG CÓ mục điều chỉnh: Nội dung mục chính lấy theo QĐ 46 chuẩn (có các tinh chỉnh như kích thước gạch ốp lát, đá granit lát nền, chú thích phụ trong ngoặc đơn).
    - Nếu CÓ mục điều chỉnh: Thay thế/kết hợp thông tin điều chỉnh vào tên chuẩn của QĐ 46.
    """
    if adjustments is None:
        adjustments = []
    if raw_item is None:
        raw_item = {}

    if not cat_item or not isinstance(cat_item, dict):
        return re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(scanned_name or "")).strip()

    qd_name = str(cat_item.get("name", "")).strip()
    qd_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', qd_name).strip()

    scanned_clean = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(scanned_name or raw_item.get("ten_tai_san") or "")).strip()
    scanned_lower = scanned_clean.lower()
    quy_cach = str(raw_item.get("quy_cach_kich_thuoc", "") or "").strip()
    ghi_chu = str(raw_item.get("ghi_chu", "") or "").strip()
    combined_clean = f"{scanned_lower} {quy_cach.lower()} {ghi_chu.lower()}".strip()

    # Thu thập tên tất cả các điều chỉnh đã áp dụng (hỗ trợ cả dict và AdjustmentItem)
    adj_names = []
    for a in adjustments:
        if isinstance(a, dict):
            n = str(a.get("name", "")).strip()
        elif hasattr(a, "name"):
            n = str(a.name).strip()
        else:
            n = str(a).strip()
        if n:
            adj_names.append(re.sub(r'^[\s\-\–\—\•\*\+]+', '', n).strip())

    adj_str = " ".join(adj_names)
    adj_str_lower = adj_str.lower()
    has_adjustments = len(adj_names) > 0

    # =========================================================================
    # 1. THÂN HÀNG RÀO XÂY GẠCH (Mục 10.1)
    # =========================================================================
    if "thân hàng rào xây bằng gạch" in qd_name.lower() or ("thân hàng rào" in qd_name.lower() and "gạch" in qd_name.lower()):
        res = qd_name

        # 1.1 Loại gạch / vật liệu xây
        mat = None
        for a in adj_names:
            al = a.lower()
            if "gạch 4-6 lỗ 110" in al or "4-6 lỗ 110" in al or "4-6 lo 110" in al:
                mat = "gạch 4-6 lỗ 110"
                break
            elif "gạch 4-6 lỗ 150" in al or "4-6 lỗ 150" in al or "4-6 lo 150" in al:
                mat = "gạch 4-6 lỗ 150"
                break
            elif "gạch táp lô 100" in al or "tap lo 100" in al or "taplo 100" in al:
                mat = "gạch táp lô 100"
                break
            elif "gạch táp lô 150" in al or "tap lo 150" in al or "taplo 150" in al:
                mat = "gạch táp lô 150"
                break
            elif "gạch đặc 220" in al or "gach dac 220" in al:
                mat = "gạch đặc 220"
                break
            elif "gạch lỗ 220" in al or "gach lo 220" in al:
                mat = "gạch lỗ 220"
                break
            elif "gạch đặc 150" in al or "gach dac 150" in al:
                mat = "gạch đặc 150"
                break
            elif "gạch 2 lỗ 110" in al or "2 lỗ 110" in al or "gach 2 lo" in al:
                mat = "gạch 2 lỗ 110"
                break
            elif "gạch không nung 110" in al or "không nung" in al or "khong nung" in al:
                mat = "gạch không nung 110"
                break
            elif "đá quả tự nhiên" in al or "da qua" in al:
                mat = "đá quả tự nhiên"
                break

        if not mat and has_adjustments:
            if re.search(r'(?:4\s*[-–—/]\s*6|4|6)\s*lỗ\s*110', combined_clean) or "4-6 lỗ" in combined_clean or "4-6 lo" in combined_clean:
                mat = "gạch 4-6 lỗ 110"
            elif "4-6 lỗ 150" in combined_clean or "6 lỗ 150" in combined_clean or "4-6 lo 150" in combined_clean:
                mat = "gạch 4-6 lỗ 150"
            elif any(k in combined_clean for k in ["táp lô 100", "taplo 100", "tap lo 100", "táp lô 110", "taplo 110"]):
                mat = "gạch táp lô 100"
            elif any(k in combined_clean for k in ["táp lô 150", "taplo 150", "tap lo 150"]):
                mat = "gạch táp lô 150"
            elif any(k in combined_clean for k in ["táp lô", "taplo", "tap lo"]):
                mat = "gạch táp lô 100"
            elif any(k in combined_clean for k in ["2 lỗ", "2 lo"]):
                mat = "gạch 2 lỗ 110"
            elif "đặc 220" in combined_clean or "dac 220" in combined_clean:
                mat = "gạch đặc 220"
            elif "lỗ 220" in combined_clean or "lo 220" in combined_clean:
                mat = "gạch lỗ 220"
            elif "đặc 150" in combined_clean or "dac 150" in combined_clean:
                mat = "gạch đặc 150"
            elif "không nung" in combined_clean or "khong nung" in combined_clean:
                mat = "gạch không nung 110"
            elif "đá quả" in combined_clean or "da qua" in combined_clean:
                mat = "đá quả tự nhiên"

        if mat:
            res = re.sub(r'gạch\s+đặc\s+110', mat, res, flags=re.I)

        # 1.2 Bổ trụ / Đổ trụ BTCT / Giằng khóa
        if any("trụ gạch 350" in a.lower() or "trụ 350" in a.lower() or "tru 350" in a.lower() for a in adj_names):
            res = re.sub(r'bổ\s+trụ\s+220', 'bổ trụ gạch 350', res, flags=re.I)
        if any("đổ trụ btct" in a.lower() or "do tru btct" in a.lower() for a in adj_names):
            res = re.sub(r'bổ\s+trụ\s+220\s+khoảng\s+cách\s+3,5m', 'đổ trụ BTCT', res, flags=re.I)
        if any("giẳng khóa" in a.lower() or "giằng khóa" in a.lower() or "dán ngói" in a.lower() for a in adj_names):
            if "giằng khóa" not in res.lower():
                res += ", có giằng khóa BTCT, dán ngói"

        # 1.3 Trát hoàn thiện
        if any("không trát 2 mặt" in a.lower() or "khong trat 2 mat" in a.lower() for a in adj_names):
            res = re.sub(r'trát\s+2\s+mặt\s+vxm\s+mác\s+50', 'không trát', res, flags=re.I)
        elif any("không trát 1 mặt" in a.lower() or "khong trat 1 mat" in a.lower() for a in adj_names):
            res = re.sub(r'trát\s+2\s+mặt\s+vxm\s+mác\s+50', 'trát 1 mặt VXM mác 50', res, flags=re.I)

        # 1.4 Sơn / Quét vôi ve
        son_wash = None
        for a in adj_names:
            al = a.lower()
            if "quét sơn 2 mặt" in al or "sơn 2 mặt" in al or "son 2 mat" in al:
                son_wash = "có sơn 2 mặt"
                break
            elif "quét sơn 1 mặt" in al or "sơn 1 mặt" in al or "son 1 mat" in al:
                son_wash = "có sơn 1 mặt"
                break
            elif "quét vôi ve 2 mặt" in al or "vôi ve 2 mặt" in al or "voi ve 2 mat" in al:
                son_wash = "có quét vôi ve 2 mặt"
                break
            elif "quét vôi ve 1 mặt" in al or "vôi ve 1 mặt" in al or "voi ve 1 mat" in al:
                son_wash = "có quét vôi ve 1 mặt"
                break

        if son_wash:
            res = re.sub(r'\(chưa\s+tính\s+quét\s+vôi\s+ve\s+hoặc\s+sơn\)', son_wash, res, flags=re.I)
            res = re.sub(r'\,?\s*(' + re.escape(son_wash) + r')', r', \1', res)
        else:
            res = re.sub(r'\s*\(chưa\s+tính\s+quét\s+vôi\s+ve\s+hoặc\s+sơn\)', '', res, flags=re.I)

        # 1.5 Tên phụ (Đốc, Tường rào, Tường bao...)
        if any(w in scanned_lower for w in ["đốc", "doc"]) and "đốc" not in res.lower():
            res += " (Đốc)"
        elif any(k in scanned_lower for k in ["tường rào", "tuong rao", "tường bao", "tuong bao"]) and "hàng rào" in res.lower():
            res = res.replace("Thân hàng rào", "Thân hàng rào (tường rào)")

        return res.strip(', ')

    # =========================================================================
    # 2. MÓNG HÀNG RÀO XÂY ĐÁ HỘC (Mục 10.1 / 10.4)
    # =========================================================================
    elif "móng hàng rào" in qd_name.lower() or ("móng" in qd_name.lower() and "hàng rào" in qd_name.lower()):
        res = qd_name
        if any(k in scanned_lower for k in ["tường rào", "tuong rao"]) and "hàng rào" in res.lower():
            res = res.replace("Móng hàng rào", "Móng hàng rào (tường rào)")
        return res

    # =========================================================================
    # 3. TRẦN CÁC LOẠI (Mục 17: Trần thạch cao, trần nhựa, trần gỗ...)
    # =========================================================================
    elif "trần" in qd_name.lower():
        res = qd_name
        if has_adjustments:
            if any("giật cấp" in a.lower() or "trang trí" in a.lower() for a in adj_names) or "giật cấp" in combined_clean or "giat cap" in combined_clean:
                if "có giật cấp, trang trí" not in res:
                    if "khung xương bằng thép" in res:
                        res = re.sub(r',\s*khung\s+xương\s+bằng\s+thép', ' có giật cấp, trang trí', res, flags=re.I)
                        if "khung xương bằng thép" in res:
                            res = res.replace("khung xương bằng thép", "có giật cấp, trang trí")
                    elif "loại thường" in res:
                        res = res.replace("loại thường", "loại thường có giật cấp, trang trí")
                    elif "chịu nước" in res:
                        res = res.replace("chịu nước", "chịu nước có giật cấp, trang trí")
                    else:
                        res += " có giật cấp, trang trí"
            elif any("không có khung xương" in a.lower() or "đóng trực tiếp" in a.lower() for a in adj_names) or "không có khung xương" in combined_clean:
                if "không có khung xương" not in res:
                    res = res.replace("khung xương bằng thép", "không có khung xương (đóng trực tiếp)")
            if any("không sơn pu" in a.lower() for a in adj_names):
                res += " không sơn PU"
            elif any("chỉ sơn phủ" in a.lower() for a in adj_names):
                res += " chỉ sơn phủ"
            elif any("không hoàn thiện" in a.lower() for a in adj_names):
                res += " không hoàn thiện"
            if res.lower().startswith("trần thạch cao"):
                res = "Trần Thạch Cao" + res[len("trần thạch cao"):]
            return res.strip(', ')
        else:
            # Không có điều chỉnh: theo QĐ 46 chuẩn
            if "trần thạch cao loại thường" in qd_name.lower():
                return "Trần Thạch Cao loại thường"
            return qd_name

    # =========================================================================
    # 4. MÁI CHE CÁC LOẠI (Mục 5 / Mục 11)
    # =========================================================================
    elif "mái che" in qd_name.lower():
        res = qd_name
        if has_adjustments:
            lop_mat = None
            for a in adj_names:
                al = a.lower()
                if "fibro" in al:
                    lop_mat = "lợp Fibro XM"
                    break
                elif "thông minh" in al or "olympic" in al:
                    lop_mat = "lợp tấm nhựa thông minh Olympic"
                    break
                elif "kính cường lực" in al or "kinh cuong luc" in al:
                    lop_mat = "lợp kính cường lực"
                    break
                elif "tôn xốp" in al or "cách nhiệt" in al or "ton xop" in al:
                    lop_mat = "lợp tôn xốp cách nhiệt"
                    break
                elif "chống nóng" in al or "chong nong" in al:
                    lop_mat = "lợp tôn có lớp chống nóng"
                    break
                elif "tôn nhựa" in al or "lấy sáng" in al or "ton nhua" in al:
                    lop_mat = "lợp tôn nhựa lấy sáng"
                    break
                elif "bạt xếp" in al or "lượn sóng" in al or "bat xep" in al:
                    lop_mat = "lợp bằng mái bạt xếp lượn sóng"
                    break
                elif "xác rắn" in al or "xac ran" in al:
                    lop_mat = "lợp bạt xác rắn"
                    break
                elif "tranh" in al:
                    lop_mat = "lợp tranh"
                    break
                elif "không lợp mái" in al or "khong lop mai" in al or "không mái" in al:
                    lop_mat = "không lợp mái"
                    break
                elif "ngói" in al or "ngoi" in al:
                    lop_mat = "lợp mái ngói"
                    break

            if not lop_mat:
                if "fibro" in combined_clean:
                    lop_mat = "lợp Fibro XM"
                elif any(k in combined_clean for k in ["nhua thong minh", "olympic"]):
                    lop_mat = "lợp tấm nhựa thông minh Olympic"
                elif "kinh cuong luc" in combined_clean:
                    lop_mat = "lợp kính cường lực"
                elif any(k in combined_clean for k in ["ton xop", "cach nhiet"]):
                    lop_mat = "lợp tôn xốp cách nhiệt"
                elif "chong nong" in combined_clean:
                    lop_mat = "lợp tôn có lớp chống nóng"
                elif any(k in combined_clean for k in ["ton nhua", "lay sang"]):
                    lop_mat = "lợp tôn nhựa lấy sáng"
                elif any(k in combined_clean for k in ["bat xep", "luon song"]):
                    lop_mat = "lợp bằng mái bạt xếp lượn sóng"
                elif "xac ran" in combined_clean:
                    lop_mat = "lợp bạt xác rắn"
                elif "tranh" in combined_clean:
                    lop_mat = "lợp tranh"
                elif any(k in combined_clean for k in ["khong lop mai", "khong mai", "chua lop mai"]):
                    lop_mat = "không lợp mái"
                elif "ngoi" in combined_clean or "ngói" in combined_clean:
                    lop_mat = "lợp mái ngói"

            if lop_mat:
                res = re.sub(r'lợp\s+(?:bằng\s+)?(?:mái\s+)?tôn(?:\s+màu)?', lop_mat, res, flags=re.I)
                if lop_mat not in res:
                    if re.search(r'lợp\s+[^\,;]+', res, flags=re.I):
                        res = re.sub(r'lợp\s+[^\,;]+', lop_mat, res, flags=re.I)
                    else:
                        res += f", {lop_mat}"
        return res

    # =========================================================================
    # 5. HÀNG RÀO KIM LOẠI / CÁNH CỔNG / LƯỚI B40 / DÂY THÉP GAI (Mục 10.2 - 10.20, 7.3)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["hàng rào", "cánh cổng", "cửa cổng", "song sắt", "khung sắt"]):
        res = qd_name
        if has_adjustments:
            # 5.1 Sơn / Phun sơn / Sơn tĩnh điện
            if any("sơn tĩnh điện" in a.lower() for a in adj_names) or "sơn tĩnh điện" in combined_clean or "son tinh dien" in combined_clean:
                if "chưa phun sơn" in res:
                    res = res.replace("chưa phun sơn", "sơn tĩnh điện")
                elif "có phun sơn" in res:
                    res = res.replace("có phun sơn", "sơn tĩnh điện")
            elif any("có sơn" in a.lower() or "phun sơn" in a.lower() for a in adj_names) or "có sơn" in combined_clean or "co son" in combined_clean:
                if "chưa phun sơn" in res:
                    res = res.replace("chưa phun sơn", "có phun sơn")

            # 5.2 Khoảng hở giữa 2 thanh / Khoảng cách giữa các song
            # A. Tìm mức tăng delta từ tên điều chỉnh (ví dụ: "(Tăng 8cm)", "(Tăng 5cm)")
            m_tang = re.search(r'\(Tăng\s+([0-9]+(?:[.,][0-9]+)?)\s*cm\)', adj_str, re.I)
            
            # B. Tìm khoảng hở ghi trực tiếp trong biên bản kiểm đếm / quy cách (ví dụ: "khoảng hở 10cm", "hở 10cm", "khe hở 10cm", "khoảng cách 10cm")
            m_scan_gap = re.search(r'(?:khoảng\s*hở|khoang\s*ho|khe\s*hở|khe\s*ho|khoảng\s*cách|khoang\s*cach|hở|ho)\s*(?:giữa\s*(?:2\s*)?thanh\s*|giữa\s*các\s*song\s*)?[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*cm', combined_clean, re.I)
            
            actual_gap = None
            base_gap = 3.0 if any(k in qd_name.lower() for k in ["cánh cổng", "cửa cổng"]) else 2.0

            # Ưu tiên 1: Tính từ delta của điều chỉnh (độ chính xác tuyệt đối, tránh nhận nhầm 2cm/3cm trong tên cũ)
            if m_tang:
                try:
                    delta = float(m_tang.group(1).replace(',', '.'))
                    actual_gap = base_gap + delta
                except Exception:
                    pass

            # Ưu tiên 2: Lấy từ biên bản quét nếu chưa có delta hoặc delta không có trong tên điều chỉnh (chỉ nhận nếu > base_gap)
            if actual_gap is None and m_scan_gap:
                try:
                    val = float(m_scan_gap.group(1).replace(',', '.'))
                    if val > base_gap:
                        actual_gap = val
                except Exception:
                    pass

            if actual_gap is not None and actual_gap > 0:
                gap_str = f"{int(actual_gap)}" if actual_gap.is_integer() else f"{actual_gap:g}".replace('.', ',')
                
                # 1. Hàng rào thép hộp / thép tròn / thép vuông (mẫu QĐ 46 có: "khoảng hở giữa 2 thanh 2cm.")
                if re.search(r'khoảng\s*hở\s*giữa\s*2\s*thanh\s*[0-9]+(?:[.,][0-9]+)?\s*cm', res, re.I):
                    res = re.sub(r'khoảng\s*hở\s*giữa\s*2\s*thanh\s*[0-9]+(?:[.,][0-9]+)?\s*cm', f'khoảng hở giữa 2 thanh {gap_str}cm', res, flags=re.I)
                elif re.search(r'khoảng\s*hở\s*[0-9]+(?:[.,][0-9]+)?\s*cm', res, re.I):
                    res = re.sub(r'khoảng\s*hở\s*[0-9]+(?:[.,][0-9]+)?\s*cm', f'khoảng hở {gap_str}cm', res, flags=re.I)
                
                # 2. Cánh cổng (mẫu QĐ 46 có: "khoảng cách giữa các song ≤ 3cm")
                elif re.search(r'khoảng\s*cách\s*giữa\s*các\s*song\s*(?:≤|<=|<)?\s*[0-9]+(?:[.,][0-9]+)?\s*cm', res, re.I):
                    res = re.sub(r'khoảng\s*cách\s*giữa\s*các\s*song\s*(?:≤|<=|<)?\s*[0-9]+(?:[.,][0-9]+)?\s*cm', f'khoảng cách giữa các song {gap_str}cm', res, flags=re.I)
                elif "khoảng cách giữa các song" in res.lower():
                    res = re.sub(r'khoảng\s*cách\s*giữa\s*các\s*song\s*[^,;.]+', f'khoảng cách giữa các song {gap_str}cm', res, flags=re.I)
                else:
                    # Nếu tên QĐ 46 chưa có chữ khoảng hở (ví dụ Hàng rào Inox 10.7), bổ sung vào cuối
                    if "khoảng hở" not in res.lower():
                        res = res.rstrip('.;, ') + f", khoảng hở giữa 2 thanh {gap_str}cm."

            # 5.3 Cánh cổng cắt CNC
            if any("cnc" in a.lower() for a in adj_names) or "cnc" in combined_clean:
                if "thép tấm cắt cnc" not in res.lower():
                    res = re.sub(r'song\s+thép\s+[^,;]+', 'thép tấm cắt CNC', res, flags=re.I)

            # 5.4 Hàng rào lưới B40 - Khoảng cách cọc (Mục 10.8 - 10.11)
            m_coc_adj = re.search(r'khoảng\s*cách\s*cọc\s*(?:từ\s*)?([0-9]+(?:\s*-\s*[0-9]+)?\s*m|> ?10\s*m)', adj_str_lower)
            if m_coc_adj:
                coc_dist = m_coc_adj.group(1).strip()
                res = re.sub(r'khoảng\s*cách\s*cọc\s*(?:<|≤|<=)?\s*4\s*m', f'khoảng cách cọc {coc_dist}', res, flags=re.I)
            else:
                m_coc_scan = re.search(r'khoảng\s*cách\s*cọc\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?\s*m)', combined_clean)
                if m_coc_scan:
                    coc_dist = m_coc_scan.group(1).strip()
                    res = re.sub(r'khoảng\s*cách\s*cọc\s*(?:<|≤|<=)?\s*4\s*m', f'khoảng cách cọc {coc_dist}', res, flags=re.I)

            # 5.5 Hàng rào dây thép gai - Số dây chăng dọc (Mục 10.16 - 10.20)
            m_day = re.search(r'số\s*dây\s*(?:chăng\s*dọc\s*(?:theo\s*hàng\s*rào\s*)?)?là\s*([1-4])\s*dây', adj_str_lower)
            if m_day:
                num_day = m_day.group(1)
                res = re.sub(r'số\s*dây\s*thép\s*gai\s*chăng\s*dọc\s*theo\s*hàng\s*rào\s*(?:≥|>=)?\s*5\s*dây', f'số dây thép gai chăng dọc theo hàng rào {num_day} dây', res, flags=re.I)

        return res

    # =========================================================================
    # 6. SÂN, MẶT ĐƯỜNG BÊ TÔNG (Mục 24)
    # =========================================================================
    elif "sân, mặt đường bê tông" in qd_name.lower() or "mặt đường bê tông" in qd_name.lower() or ("sân" in qd_name.lower() and "bê tông" in qd_name.lower() and "đá dăm" in qd_name.lower()):
        res = qd_name
        if has_adjustments:
            for t in ["5cm", "10cm", "12cm", "15cm", "20cm"]:
                if t in adj_str_lower or t in combined_clean:
                    res = re.sub(r'dày\s+\d+cm', f'dày {t}', res, flags=re.I)
                    break
            for m in ["mác 250", "mac 250", "m250"]:
                if m in adj_str_lower or m in combined_clean:
                    res = re.sub(r'mác\s+\d+', 'mác 250', res, flags=re.I)
                    break
        if "sân" in scanned_lower and not any(k in scanned_lower for k in ["mặt đường", "duong"]):
            res = re.sub(r'Sân,\s*mặt\s+đường\s+bê\s+tông', 'Sân bê tông', res, flags=re.I)
        return res

    # =========================================================================
    # 7. BỂ NƯỚC, BỂ PHỐT, BỂ TỰ HOẠI, HỐ GA (Mục 12, 13 PL01 - V & Mục 28)
    # =========================================================================
    elif ("bể nước" in qd_name.lower() or "bể phốt" in qd_name.lower() or "bể tự hoại" in qd_name.lower() or "bể nước thải" in qd_name.lower()) and not any(k in qd_name.lower() for k in ["vệ sinh", "nhà tắm", "nhà tiêu", "nhà tiểu"]):
        res = qd_name
        if has_adjustments:
            # 7.1 Đặt chìm / đặt nổi
            if any("đặt chìm" in a.lower() or "chìm dưới đất" in a.lower() for a in adj_names) or "chìm" in combined_clean:
                if "đặt nổi" in res:
                    res = res.replace("đặt nổi trên mặt đất", "đặt chìm dưới mặt đất")
                elif "đặt chìm" not in res:
                    res = res.rstrip(',;.') + ", đặt chìm dưới mặt đất"
            elif any("đặt nổi" in a.lower() for a in adj_names) or "nổi" in combined_clean:
                if "đặt chìm" in res:
                    res = res.replace("đặt chìm dưới mặt đất", "đặt nổi trên mặt đất")

            # 7.2 Nắp đậy BTCT / không có nắp đậy
            if any("không nắp" in a.lower() or "khong nap" in a.lower() or "không có nắp" in a.lower() for a in adj_names) or any(k in combined_clean for k in ["không có nắp", "không nắp", "khong nap"]):
                if "nắp đậy btct" in res.lower() or "nắp đậy bt" in res.lower():
                    res = re.sub(r'nắp\s+đậy\s+btct?', 'không có nắp đậy BT', res, flags=re.I)
                elif "không có nắp" not in res.lower():
                    res = res.rstrip(',;.') + ", không có nắp đậy BT"

            # 7.3 Thành bể: gạch chỉ 150/110, 2 lỗ 110, 4-6 lỗ, táp lô 110/150/220, đổ bê tông
            thanh = None
            for a in adj_names:
                al = a.lower()
                if "đổ bằng bt" in al or "thành bể đổ bằng bt" in al or "bằng bt" in al: thanh = "thành bể đổ bằng BT"; break
                elif "táp lô 110" in al or "taplo 110" in al: thanh = "thành bể xây bằng táp lô 110"; break
                elif "táp lô 150" in al or "taplo 150" in al: thanh = "thành bể xây bằng táp lô 150"; break
                elif "taplô 220" in al or "táp lô 220" in al: thanh = "thành bể xây táp lô 220"; break
                elif "gạch 2 lỗ 110" in al or "2 lỗ 110" in al: thanh = "thành bể xây bằng gạch 2 lỗ 110"; break
                elif "gạch 4 lỗ dày 150" in al or "4 lỗ dày 150" in al or "4 lỗ 150" in al: thanh = "thành bể xây bằng gạch 4 lỗ dày 150"; break
                elif "gạch 6 lỗ dày 150" in al or "6 lỗ dày 150" in al or "6 lỗ 150" in al: thanh = "thành bể xây bằng gạch 6 lỗ dày 150"; break
                elif "gạch chỉ 110" in al: thanh = "thành bể xây bằng gạch chỉ 110"; break
                elif "gạch chỉ 150" in al: thanh = "thành bể xây bằng gạch chỉ 150"; break
            if thanh:
                if "xây gạch chỉ 220" in res:
                    res = res.replace("xây gạch chỉ 220", thanh)
                elif re.search(r'thành\s+bể\s+xây\s+[^,;]+', res, flags=re.I):
                    res = re.sub(r'thành\s+bể\s+xây\s+[^,;]+', thanh, res, flags=re.I)

            # 7.4 Thể tích (dung tích)
            m_vol = re.search(r'thể\s*tích\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m[3³]', combined_clean)
            if m_vol:
                v_str = m_vol.group(1).replace('.', ',')
                if re.search(r'thể\s+tích\s+\d+m3', res, flags=re.I):
                    res = re.sub(r'thể\s+tích\s+\d+m3', f'thể tích {v_str}m³', res, flags=re.I)

        return res.strip(',; ')

    # =========================================================================
    # 8. CỘT CỔNG (Mục 7.1)
    # =========================================================================
    elif "cột cổng" in qd_name.lower():
        res = qd_name

        # Chuẩn hóa tên phụ: Nếu biên bản scan ghi "Cột cổng (loại không mái)" hoặc tương đương
        if any(k in scanned_lower for k in ["loại không mái", "loai khong mai", "không mái", "khong mai"]) and "không có mái" in res.lower():
            res = re.sub(r'\(thuộc\s+loại\s+cổng\s+không\s+có\s+mái\)', '(loại không có mái):', res, flags=re.I)
        elif any(k in scanned_lower for k in ["loại có mái", "loai co mai", "có mái", "co mai"]) and "có mái" in res.lower():
            res = re.sub(r'\(thuộc\s+loại\s+cổng\s+có\s+mái\)', '(loại có mái):', res, flags=re.I)

        if has_adjustments:
            # 8.1 Thân xây:
            if any("táp lô" in a.lower() or "tap lo" in a.lower() for a in adj_names):
                res = re.sub(r'thân\s+xây\s+gạch', 'thân xây gạch táp lô', res, flags=re.I)
            elif any("chít mạch" in a.lower() or "chit mach" in a.lower() for a in adj_names):
                res = re.sub(r'thân\s+xây\s+gạch', 'thân xây đá hộc chít mạch nổi', res, flags=re.I)
            elif any("đá hộc" in a.lower() or "đá quả" in a.lower() for a in adj_names):
                res = re.sub(r'thân\s+xây\s+gạch', 'thân xây đá hộc, đá quả', res, flags=re.I)

            # 8.2 Lõi BTCT:
            if any("không có lỏi" in a.lower() or "không lõi" in a.lower() or "khong loi" in a.lower() for a in adj_names):
                res = re.sub(r'trụ\s+có\s+lỏi\s+btct', 'không có lõi BTCT', res, flags=re.I)

            # 8.3 Trát:
            if any("không trát" in a.lower() or "khong trat" in a.lower() for a in adj_names):
                res = re.sub(r'(?:,\s*vxm)?,\s*trát\s+vữa\s+xm', ', không trát vữa xi măng', res, flags=re.I)
                if "không trát" not in res.lower():
                    res = re.sub(r'trát\s+vữa\s+xm', 'không trát', res, flags=re.I)

            # 8.4 Phào chỉ:
            if any("không đắp phào" in a.lower() or "không phào" in a.lower() for a in adj_names):
                res = re.sub(r'đắp\s+phào\s+chỉ', 'không đắp phào chỉ', res, flags=re.I)

            # 8.5 Sơn / Quét vôi:
            if any("không sơn" in a.lower() or "khong son" in a.lower() for a in adj_names):
                res = re.sub(r'quét\s+sơn', 'không sơn', res, flags=re.I)
            elif any("quét vôi" in a.lower() or "quet voi" in a.lower() for a in adj_names):
                res = re.sub(r'quét\s+sơn', 'quét vôi', res, flags=re.I)
            elif any("sơn giả đá" in a.lower() for a in adj_names):
                res = re.sub(r'quét\s+sơn', 'sơn giả đá', res, flags=re.I)
            elif any("sơn giả gỗ" in a.lower() for a in adj_names):
                res = re.sub(r'quét\s+sơn', 'sơn giả gỗ', res, flags=re.I)

            # 8.6 Ốp đá / gạch:
            if any("granit nhân tạo" in a.lower() for a in adj_names):
                res += ", ốp gạch Granit nhân tạo"
            elif any("granit" in a.lower() for a in adj_names):
                res += ", ốp đá Granit"
            elif any("cẩm thạch" in a.lower() for a in adj_names):
                res += ", ốp đá cẩm thạch"
            elif any("ceramic" in a.lower() for a in adj_names):
                res += ", ốp gạch Ceramic"

        return res.strip(',; ')

    # =========================================================================
    # 9. CÔNG TRÌNH VỆ SINH, NHÀ TẮM, NHÀ TIỂU (Mục 3.1, 3.2, 3.4, 3.5)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["nhà tắm nhà tiểu", "công trình vệ sinh độc lập", "vệ sinh độc lập", "nhà vệ sinh ủ ngăn", "nhà tắm, nhà vệ sinh", "công trình vệ sinh"]):
        res = qd_name
        if has_adjustments:
            # 9.1 NHÀ TẮM NHÀ TIỂU ĐƠN GIẢN (Mục 3.4)
            if "nhà tắm nhà tiểu" in qd_name.lower():
                # Tường:
                tuong = None
                for a in adj_names:
                    al = a.lower()
                    if "táp lô 110" in al or "taplo 110" in al or "tap lo 110" in al:
                        tuong = "xây tường táp lô 110"
                        break
                    elif "táp lô 150" in al or "taplo 150" in al or "tap lo 150" in al:
                        tuong = "xây tường táp lô 150"
                        break
                    elif "4, 6 lỗ 110" in al or "4-6 lỗ 110" in al or "4-6 lo 110" in al:
                        tuong = "xây tường gạch 4-6 lỗ 110"
                        break
                    elif "4, 6 lỗ 150" in al or "4-6 lỗ 150" in al or "4-6 lo 150" in al:
                        tuong = "xây tường gạch 4-6 lỗ 150"
                        break
                    elif "2 lỗ 110" in al or "2 lo 110" in al:
                        tuong = "xây tường gạch 2 lỗ 110"
                        break
                    elif "2 lỗ 220" in al or "2 lo 220" in al:
                        tuong = "xây tường gạch 2 lỗ 220"
                        break
                    elif "đặc 150" in al or "dac 150" in al:
                        tuong = "xây tường gạch đặc 150"
                        break
                    elif "đặc 110" in al or "dac 110" in al:
                        tuong = "xây tường gạch đặc 110"
                        break
                    elif "táp lô" in al or "tap lo" in al:
                        tuong = "xây tường táp lô 110"
                        break

                if not tuong:
                    if any(k in combined_clean for k in ["táp lô 110", "taplo 110", "tap lo 110"]):
                        tuong = "xây tường táp lô 110"
                    elif any(k in combined_clean for k in ["táp lô 150", "taplo 150", "tap lo 150"]):
                        tuong = "xây tường táp lô 150"
                    elif any(k in combined_clean for k in ["táp lô", "taplo", "tap lo"]):
                        tuong = "xây tường táp lô 110"

                if tuong:
                    res = re.sub(r'xây\s+tường\s+gạch\s+đặc\s+220', tuong, res, flags=re.I)

                # Mái:
                mai = None
                for a in adj_names:
                    al = a.lower()
                    if "fibro" in al:
                        mai = "mái lợp Fibro XM"
                        break
                    elif "đổ mái btct" in al or "mái btct" in al or "đổ btct" in al:
                        mai = "đổ mái BTCT"
                        break
                    elif "ngói" in al or "ngoi" in al:
                        mai = "mái lợp ngói"
                        break
                    elif "tôn xốp" in al or "chống nóng" in al or "cách nhiệt" in al:
                        mai = "mái lợp tôn xốp chống nóng"
                        break
                    elif "lợp tôn" in al or "mái lợp tôn" in al or "mái tôn" in al:
                        mai = "mái lợp tôn"
                        break
                    elif "tranh" in al:
                        mai = "mái lợp tranh"
                        break

                if not mai:
                    if "fibro" in combined_clean:
                        mai = "mái lợp Fibro XM"
                    elif "btct" in combined_clean:
                        mai = "đổ mái BTCT"
                    elif "ngói" in combined_clean or "ngoi" in combined_clean:
                        mai = "mái lợp ngói"
                    elif any(k in combined_clean for k in ["ton xop", "chong nong", "cach nhiet"]):
                        mai = "mái lợp tôn xốp chống nóng"
                    elif any(k in combined_clean for k in ["lop ton", "mai ton"]):
                        mai = "mái lợp tôn"
                    elif "tranh" in combined_clean:
                        mai = "mái lợp tranh"

                if mai:
                    res = re.sub(r'\s*\(Không\s+lợp\s+mái\)', f', {mai}', res, flags=re.I)

                # Cửa:
                if any("không có cửa" in a.lower() or "khong co cua" in a.lower() or "không cửa" in a.lower() for a in adj_names) or any(k in combined_clean for k in ["không có cửa", "khong co cua", "không cửa", "khong cua"]):
                    res = re.sub(r'cửa\s+pano\s+ván\s+ghép\s+nhóm\s+VI-VII\s+hoặc\s+nhôm\s*,\s*nhựa', 'không có cửa', res, flags=re.I)
                    if "không có cửa" not in res.lower() and "cửa" in res.lower():
                        res = re.sub(r'cửa\s+[^,;)]+', 'không có cửa', res, flags=re.I)

                # Trát:
                if any("không trát" in a.lower() or "khong trat" in a.lower() for a in adj_names) or "không trát" in combined_clean or "khong trat" in combined_clean:
                    res = re.sub(r'trát\s+vữa\s+xi\s+măng', 'không trát', res, flags=re.I)

                # Nền:
                nen = None
                for a in adj_names:
                    al = a.lower()
                    if "liên doanh" in al:
                        nen = "nền lát gạch liên doanh"
                        break
                    elif "gạch men" in al:
                        nen = "nền lát gạch men"
                        break
                    elif "gạch hoa" in al or "hoa ximăng" in al:
                        nen = "nền lát gạch hoa xi măng"
                        break
                    elif "đất nung" in al:
                        nen = "nền lát gạch đất nung"
                        break
                    elif "không láng nền" in al or "nền đất" in al:
                        nen = "nền đất (không láng nền)"
                        break

                if nen:
                    res = re.sub(r'nền\s+láng\s+xi\s+măng', nen, res, flags=re.I)

                # Sơn / Quét vôi ve:
                if any("quét vôi" in a.lower() or "vôi ve" in a.lower() for a in adj_names):
                    if "vôi ve" not in res.lower():
                        res += ", tường quét vôi ve"
                elif any("có sơn" in a.lower() or "sơn" in a.lower() for a in adj_names):
                    if "sơn" not in res.lower():
                        res += ", tường có sơn"

                res = re.sub(r',\s*,+', ',', res)
                return res.strip(', ')

            # 9.2 CÔNG TRÌNH VỆ SINH ĐỘC LẬP (Mục 3.1)
            elif "công trình vệ sinh" in qd_name.lower() or "vệ sinh độc lập" in qd_name.lower():
                # Tường:
                tuong = None
                for a in adj_names:
                    al = a.lower()
                    if "táp lô 110" in al or "taplo 110" in al:
                        tuong = "tường xây táp lô 110"
                        break
                    elif "táp lô 150" in al or "taplo 150" in al:
                        tuong = "tường xây táp lô 150"
                        break
                    elif "4, 6 lỗ 100" in al or "4-6 lỗ 100" in al or "4,6 lỗ 100" in al:
                        tuong = "tường xây gạch 4-6 lỗ 100"
                        break
                    elif "4, 6 lỗ 150" in al or "4-6 lỗ 150" in al or "4,6 lỗ 150" in al:
                        tuong = "tường xây gạch 4-6 lỗ 150"
                        break
                    elif "2 lỗ 110" in al:
                        tuong = "tường xây gạch 2 lỗ 110"
                        break
                    elif "2 lỗ 220" in al:
                        tuong = "tường xây gạch 2 lỗ 220"
                        break
                    elif "đặc 110" in al:
                        tuong = "tường xây gạch đặc 110"
                        break
                    elif "đặc 150" in al:
                        tuong = "tường xây gạch đặc 150"
                        break
                    elif "táp lô" in al or "taplo" in al or "tap lo" in al:
                        tuong = "tường xây táp lô 110"
                        break

                if not tuong:
                    if any(k in combined_clean for k in ["táp lô 110", "taplo 110", "tap lo 110"]):
                        tuong = "tường xây táp lô 110"
                    elif any(k in combined_clean for k in ["táp lô 150", "taplo 150", "tap lo 150"]):
                        tuong = "tường xây táp lô 150"
                    elif any(k in combined_clean for k in ["táp lô", "taplo", "tap lo"]):
                        tuong = "tường xây táp lô 110"
                    elif "đặc 110" in combined_clean:
                        tuong = "tường xây gạch đặc 110"
                    elif "đặc 150" in combined_clean:
                        tuong = "tường xây gạch đặc 150"

                if tuong:
                    res = re.sub(r'tường\s+xây\s+gạch\s+đặc\s+220', tuong, res, flags=re.I)

                # Mái:
                mai = None
                for a in adj_names:
                    al = a.lower()
                    if "chống nóng" in al or "tôn xốp" in al or "cách nhiệt" in al:
                        mai = "mái lợp tôn chống nóng, không đổ BTCT"
                        break
                    elif "tôn thường" in al or "mái lợp tôn" in al or "lợp tôn" in al:
                        mai = "mái lợp tôn thường, không đổ BTCT"
                        break
                    elif "fibro" in al:
                        mai = "mái lợp Fibro XM, không đổ BTCT"
                        break
                    elif "ngói" in al or "ngoi" in al:
                        mai = "mái lợp ngói, không đổ BTCT"
                        break

                if not mai:
                    if any(k in combined_clean for k in ["ton chong nong", "chong nong", "ton xop"]):
                        mai = "mái lợp tôn chống nóng, không đổ BTCT"
                    elif any(k in combined_clean for k in ["fibro"]):
                        mai = "mái lợp Fibro XM, không đổ BTCT"
                    elif any(k in combined_clean for k in ["lop ton", "mai ton", "ton"]):
                        mai = "mái lợp tôn thường, không đổ BTCT"
                    elif "ngói" in combined_clean or "ngoi" in combined_clean:
                        mai = "mái lợp ngói, không đổ BTCT"

                if mai:
                    res = re.sub(r'sàn\s+mái\s+btct', mai, res, flags=re.I)

                # Nền:
                nen = None
                for a in adj_names:
                    al = a.lower()
                    if "láng ximăng" in al or "láng xi măng" in al:
                        nen = "nền láng xi măng"
                        break
                    elif "trung quốc" in al:
                        nen = "nền lát gạch men Trung Quốc"
                        break
                    elif "gạch hoa" in al or "hoa ximăng" in al:
                        nen = "nền lát gạch hoa xi măng"
                        break
                    elif "đất nung" in al:
                        nen = "nền lát gạch đất nung"
                        break

                if nen:
                    res = re.sub(r'nền\s+lát\s+gạch\s+men\s+ceramic', nen, res, flags=re.I)

                # Ốp tường:
                if any("không ốp gạch" in a.lower() or "không ốp" in a.lower() for a in adj_names) or any(k in combined_clean for k in ["không ốp gạch", "khong op gach", "không ốp", "khong op"]):
                    res = re.sub(r'ốp\s+tường\s+gạch\s+liên\s+doanh', 'không ốp tường', res, flags=re.I)

                # Sơn / Quét vôi ve:
                if any("quét vôi" in a.lower() or "vôi ve" in a.lower() for a in adj_names):
                    res = re.sub(r'tường\s+ngoài\s+sơn', 'tường ngoài quét vôi ve', res, flags=re.I)
                elif any("không sơn" in a.lower() or "khong son" in a.lower() for a in adj_names):
                    res = re.sub(r'tường\s+ngoài\s+sơn', 'tường ngoài không sơn', res, flags=re.I)

                # Trát:
                if any("không trát" in a.lower() or "khong trat" in a.lower() for a in adj_names):
                    if "không trát" not in res.lower():
                        res += ", không trát"

                # Hầm phốt:
                if any("không có bể phốt" in a.lower() or "không có hầm phốt" in a.lower() or "không bể phốt" in a.lower() or "không hầm phốt" in a.lower() for a in adj_names):
                    res = re.sub(r'hầm\s+phốt\s+tự\s+hoại\s+xây\s+gạch,\s*đổ\s+BT\s+hoặc\s+bồn\s+nhựa', 'không có hầm phốt', res, flags=re.I)

                res = re.sub(r',\s*,+', ',', res)
                return res.strip(', ')

            # 9.3 NHÀ VỆ SINH Ủ NGĂN (Mục 3.2)
            elif "nhà vệ sinh ủ ngăn" in qd_name.lower():
                mai = None
                for a in adj_names:
                    al = a.lower()
                    if "ngói" in al or "ngoi" in al:
                        mai = "mái lợp ngói"
                        break
                    elif "tôn xốp" in al or "chống nóng" in al:
                        mai = "mái lợp tôn xốp chống nóng"
                        break
                    elif "lợp tôn" in al or "mái tôn" in al:
                        mai = "mái lợp tôn"
                        break
                    elif "tranh" in al:
                        mai = "mái lợp tranh"
                        break
                    elif "mái btct" in al or "btct" in al:
                        mai = "đổ mái BTCT"
                        break
                    elif "không có mái" in al or "không mái" in al:
                        mai = "không có mái"
                        break
                if mai:
                    res = re.sub(r'mái\s+lợp\s+Fibro\s+xi\s+măng', mai, res, flags=re.I)

                if any("không có cửa" in a.lower() or "khong co cua" in a.lower() for a in adj_names):
                    res = re.sub(r'cửa\s+pano\s+ván\s+ghép\s+nhóm\s+V-VI:?', 'không có cửa', res, flags=re.I)

                if any("không trát" in a.lower() or "khong trat" in a.lower() for a in adj_names):
                    res = re.sub(r'tường\s+trát\s+xi\s+măng', 'tường không trát', res, flags=re.I)

                res = re.sub(r',\s*,+', ',', res)
                return res.strip(', :')

        return res

    # =========================================================================
    # 10. CÔNG TRÌNH LIỀN KỀ (Mục 4.6 PL01 - III)
    # =========================================================================
    elif "công trình liền kề" in qd_name.lower() or "nhà liền kề" in qd_name.lower():
        res = qd_name
        if has_adjustments:
            # 10.1 Mặt tường liên kết
            if any("3 mặt tường" in a.lower() for a in adj_names) or "3 mặt" in combined_clean:
                res = re.sub(r'\(được\s+liên\s+kết\s+với\s+1\s+mặt\s+tường\s+của\s+công\s+trình\s+chính\)', '(được liên kết với 3 mặt tường của công trình chính)', res, flags=re.I)
            elif any("2 mặt tường" in a.lower() for a in adj_names) or "2 mặt" in combined_clean:
                res = re.sub(r'\(được\s+liên\s+kết\s+với\s+1\s+mặt\s+tường\s+của\s+công\s+trình\s+chính\)', '(được liên kết với 2 mặt tường của công trình chính)', res, flags=re.I)

            # 10.2 Móng & Giằng móng
            if any("kết hợp xây đá hộc" in a.lower() or "btct kết hợp" in a.lower() for a in adj_names) or "móng btct" in combined_clean:
                res = re.sub(r'Móng\s+xây\s+gạch\s+đá', 'Móng BTCT kết hợp xây đá hộc', res, flags=re.I)
            if any("giằng móng" in a.lower() for a in adj_names) or "giằng móng" in combined_clean:
                if "giằng móng" not in res.lower():
                    res = re.sub(r'(Móng\s+[^,;]+)', r'\1, có giằng móng BTCT', res, flags=re.I)

            # 10.3 Tường xây
            tuong = None
            for a in adj_names:
                al = a.lower()
                if "đặc 220" in al: tuong = "tường xây gạch đặc 220"; break
                elif "đặc 150" in al: tuong = "tường xây gạch đặc 150"; break
                elif "đặc 110" in al: tuong = "tường xây gạch đặc 110"; break
                elif "2 lỗ 220" in al: tuong = "tường xây gạch 2 lỗ 220"; break
                elif "2 lỗ 110" in al: tuong = "tường xây gạch 2 lỗ 110"; break
                elif "không nung 220" in al: tuong = "tường gạch không nung 220"; break
                elif "không nung 110" in al: tuong = "tường gạch không nung 110"; break
                elif "4, 6 lỗ 150" in al or "4-6 lỗ 150" in al or "4,6 lỗ 150" in al: tuong = "tường xây gạch 4-6 lỗ 150"; break
                elif "4, 6 lỗ 110" in al or "4-6 lỗ 110" in al or "4,6 lỗ 110" in al: tuong = "tường xây gạch 4-6 lỗ 110"; break
                elif "táp lô 150" in al or "taplo 150" in al: tuong = "tường xây gạch táp lô 150"; break
                elif "táp lô 110" in al or "taplo 110" in al: tuong = "tường xây táp lô 110"; break
                elif "tổ ong" in al: tuong = "tường xây gạch tổ ong"; break

            if not tuong:
                if "đặc 220" in combined_clean: tuong = "tường xây gạch đặc 220"
                elif "đặc 150" in combined_clean: tuong = "tường xây gạch đặc 150"
                elif "đặc 110" in combined_clean: tuong = "tường xây gạch đặc 110"
                elif "2 lỗ 220" in combined_clean: tuong = "tường xây gạch 2 lỗ 220"
                elif "2 lỗ 110" in combined_clean: tuong = "tường xây gạch 2 lỗ 110"
                elif any(k in combined_clean for k in ["4-6 lỗ 150", "4,6 lỗ 150"]): tuong = "tường xây gạch 4-6 lỗ 150"
                elif any(k in combined_clean for k in ["4-6 lỗ 110", "4,6 lỗ 110", "4-6 lỗ"]): tuong = "tường xây gạch 4-6 lỗ 110"
                elif any(k in combined_clean for k in ["taplo 150", "táp lô 150"]): tuong = "tường xây gạch táp lô 150"
                elif any(k in combined_clean for k in ["taplo 110", "táp lô 110"]): tuong = "tường xây táp lô 110"

            if tuong:
                res = re.sub(r'tường\s+xây\s+táp\s+lô\s+110\s+hoặc\s+xây\s+đá', tuong, res, flags=re.I)

            # 10.4 Chiều cao
            m_h = re.search(r'(?:cao\s*hộc|cao|chiều\s*cao)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m', combined_clean)
            if m_h:
                val_h = m_h.group(1).replace('.', ',')
                res = re.sub(r'cao\s+hộc\s+[0-9]+(?:[.,][0-9]+)?\s*m', f'cao hộc {val_h}m', res, flags=re.I)

            # 10.5 Cửa
            cua = None
            for a in adj_names:
                al = a.lower()
                if "nhóm ii-iii" in al or "nhóm 2-3" in al: cua = "cửa gỗ nhóm II-III"; break
                elif "nhóm iv" in al or "nhóm 4" in al: cua = "cửa gỗ nhóm IV"; break
                elif "upvc" in al: cua = "cửa kính uPVC"; break
                elif "nhôm kính" in al: cua = "cửa nhôm kính"; break
                elif "sắt xếp" in al or "cửa tôn" in al: cua = "cửa sắt xếp bọc tôn"; break
                elif "ván ghép" in al: cua = "cửa lắp bản ván ghép"; break
                elif "không có cửa" in al or "không cửa" in al: cua = "không có cửa"; break

            if not cua:
                if "upvc" in combined_clean: cua = "cửa kính uPVC"
                elif "nhôm kính" in combined_clean: cua = "cửa nhôm kính"
                elif "sắt xếp" in combined_clean: cua = "cửa sắt xếp bọc tôn"
                elif any(k in combined_clean for k in ["không có cửa", "khong co cua"]): cua = "không có cửa"

            if cua:
                res = re.sub(r'cửa\s+gỗ\s+nhóm\s+V-VI', cua, res, flags=re.I)

            # 10.6 Sơn / Quét vôi
            if any("tường sơn" in a.lower() or "sơn" in a.lower() for a in adj_names if "tĩnh điện" not in a.lower()):
                res = re.sub(r'tường\s+quét\s+vôi\s+ve', 'tường sơn', res, flags=re.I)
            elif any("không quét vôi" in a.lower() for a in adj_names):
                res = re.sub(r'tường\s+quét\s+vôi\s+ve', 'tường không quét vôi ve', res, flags=re.I)

            # 10.7 Trát
            if any("không trát" in a.lower() for a in adj_names) or "không trát" in combined_clean:
                if "không trát" not in res.lower():
                    res += ", không trát"

            # 10.8 Nền
            nen = None
            for a in adj_names:
                al = a.lower()
                if "granit" in al: nen = "nền lát đá Granit tự nhiên"; break
                elif "ceramic" in al: nen = "nền lát gạch Ceramic"; break
                elif "liên doanh" in al: nen = "nền lát gạch liên doanh"; break
                elif "hoa ximăng" in al or "hoa xi măng" in al: nen = "nền lát gạch hoa xi măng"; break
                elif "đất nung" in al: nen = "nền lát gạch đất nung"; break
                elif "bê tông đá dăm" in al: nen = "nền đổ bê tông đá dăm"; break
                elif "không láng nền" in al or "nền đất" in al: nen = "nền đất (không láng nền)"; break

            if not nen:
                if "granit" in combined_clean: nen = "nền lát đá Granit tự nhiên"
                elif "ceramic" in combined_clean: nen = "nền lát gạch Ceramic"
                elif "liên doanh" in combined_clean: nen = "nền lát gạch liên doanh"
                elif "hoa xi măng" in combined_clean or "hoa ximang" in combined_clean: nen = "nền lát gạch hoa xi măng"
                elif "đất nung" in combined_clean: nen = "nền lát gạch đất nung"
                elif "bê tông đá dăm" in combined_clean or "bt đá dăm" in combined_clean: nen = "nền đổ bê tông đá dăm"

            if nen:
                res = re.sub(r'nền\s+láng\s+xi\s+măng', nen, res, flags=re.I)

            # 10.9 Mái
            mai = None
            for a in adj_names:
                al = a.lower()
                if "chống nóng" in al or "tôn xốp" in al: mai = "mái lợp tôn xốp chống nóng"; break
                elif "lợp tôn" in al or "mái tôn" in al: mai = "mái lợp tôn"; break
                elif "fibro" in al: mai = "mái lợp FibroXM"; break
                elif "tranh" in al: mai = "mái lợp tranh"; break

            if not mai:
                if any(k in combined_clean for k in ["chong nong", "ton xop", "tôn xốp"]): mai = "mái lợp tôn xốp chống nóng"
                elif any(k in combined_clean for k in ["lop ton", "mai ton", "lợp tôn", "mái tôn"]): mai = "mái lợp tôn"
                elif "fibro" in combined_clean: mai = "mái lợp FibroXM"
                elif "tranh" in combined_clean: mai = "mái lợp tranh"

            if mai:
                res = re.sub(r'mái\s+lợp\s+ngói\s+22v/m[²2]', mai, res, flags=re.I)

            # 10.10 Tiện ích (điện, nước, vệ sinh)
            if any("không có hệ thống điện" in a.lower() or "không điện" in a.lower() for a in adj_names):
                res = re.sub(r'có\s+hệ\s+thống\s+điện', 'không có hệ thống điện', res, flags=re.I)
            if any("cấp nước" in a.lower() or "hệ thống nước" in a.lower() for a in adj_names) or "cấp nước" in combined_clean:
                if "cấp nước" not in res.lower() and "hệ thống nước" not in res.lower():
                    res = res.rstrip('.,; ') + ", có hệ thống cấp nước"
            if any("vệ sinh khép kín" in a.lower() for a in adj_names) or "vệ sinh khép kín" in combined_clean:
                if "vệ sinh khép kín" not in res.lower():
                    res = res.rstrip('.,; ') + ", có vệ sinh khép kín"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip('.,; ')

    # =========================================================================
    # 11. NHÀ Ở DÂN DỤNG / NHÀ 1-5 TẦNG / NHÀ CẤP 4 / NHÀ PHỤ / NHÀ TẠM (PL01 - I đến IV)
    # =========================================================================
    elif any(k in qd_name.lower() for k in [
        "nhà 1 tầng", "nhà 2 tầng", "nhà từ 3", "nhà 3 tầng", "nhà 4 tầng", "nhà 5 tầng",
        "nhà phụ", "nhà tạm", "nhà khung thép", "ốt kinh doanh", "quán bán hàng",
        "nhà xây bao", "nhà khung gỗ", "nhà ở lắp ghép", "nhà công nghiệp", "nhà kho",
        "tường chịu lực", "khung chịu lực"
    ]):
        res = qd_name
        if has_adjustments:
            # 11.1 Chiều cao
            m_cao = re.search(r'chiều\s*cao\s*([a-zA-Zà-ỹÀ-Ỹ\s]+?)\s*khác\s*với\s*mức\s*quy\s*định[,\s]*tăng/giảm\s*([0-9.,]+)m', adj_str_lower)
            if not m_cao:
                m_cao_scan = re.search(r'(?:cao\s*hộc|cao\s*hoc|chiều\s*cao|cao)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m', combined_clean)
                if m_cao_scan:
                    val_h = m_cao_scan.group(1).replace(',', '.')
                    if "chiều cao" in res.lower():
                        res = re.sub(r'chiều\s*cao\s*(?:hộc|cột\s*cái|trung\s*bình\s*mỗi\s*tầng)?\s*[0-9]+(?:[.,][0-9]+)?\s*m', f'chiều cao {val_h}m', res, flags=re.I)

            # 11.2 Móng & Giằng móng
            if any("kết hợp xây đá hộc" in a.lower() or "btct kết hợp" in a.lower() for a in adj_names):
                res = re.sub(r'Móng\s+(?:đá\s+hộc|gạch\s+đá)', 'Móng BTCT kết hợp xây đá hộc', res, flags=re.I)
            if any("giằng móng" in a.lower() for a in adj_names):
                if "giằng móng" not in res.lower():
                    res = re.sub(r'(Móng\s+[^,;]+)', r'\1, có giằng móng BTCT', res, flags=re.I)

            # 11.3 Tường
            tuong = None
            for a in adj_names:
                al = a.lower()
                if "đặc 220" in al: tuong = "tường xây gạch đặc 220"; break
                elif "đặc 150" in al: tuong = "tường xây gạch đặc 150"; break
                elif "đặc 110" in al: tuong = "tường xây gạch đặc 110"; break
                elif "2 lỗ 220" in al: tuong = "tường xây gạch 2 lỗ 220"; break
                elif "2 lỗ 110" in al: tuong = "tường xây gạch 2 lỗ 110"; break
                elif "không nung 220" in al: tuong = "tường xây gạch không nung 220"; break
                elif "không nung 110" in al: tuong = "tường xây gạch không nung 110"; break
                elif "4, 6 lỗ 150" in al or "4-6 lỗ 150" in al or "4,6 lỗ 150" in al: tuong = "tường xây gạch 4-6 lỗ 150"; break
                elif "4, 6 lỗ 110" in al or "4-6 lỗ 110" in al or "4,6 lỗ 110" in al: tuong = "tường xây gạch 4-6 lỗ 110"; break
                elif "4, 6 lỗ 100" in al or "4-6 lỗ 100" in al or "4,6 lỗ 100" in al: tuong = "tường xây gạch 4-6 lỗ 100"; break
                elif "táp lô 220" in al or "taplo 220" in al: tuong = "tường xây gạch táp lô 220"; break
                elif "táp lô 150" in al or "taplo 150" in al: tuong = "tường xây gạch táp lô 150"; break
                elif "táp lô 110" in al or "taplo 110" in al: tuong = "tường xây táp lô 110"; break
                elif "táp lô 100" in al or "taplo 100" in al: tuong = "tường xây táp lô 100"; break
                elif "đá quả" in al: tuong = "tường xây đá quả"; break
                elif "không có bao che" in al or "không bao che" in al: tuong = "không có bao che"; break
                elif "không xây bao" in al: tuong = "không xây bao"; break

            if not tuong:
                if any(k in combined_clean for k in ["dac 220", "đặc 220"]): tuong = "tường xây gạch đặc 220"
                elif any(k in combined_clean for k in ["dac 150", "đặc 150"]): tuong = "tường xây gạch đặc 150"
                elif any(k in combined_clean for k in ["dac 110", "đặc 110"]): tuong = "tường xây gạch đặc 110"
                elif any(k in combined_clean for k in ["2 lo 220", "2 lỗ 220"]): tuong = "tường xây gạch 2 lỗ 220"
                elif any(k in combined_clean for k in ["2 lo 110", "2 lỗ 110"]): tuong = "tường xây gạch 2 lỗ 110"
                elif any(k in combined_clean for k in ["khong nung 220", "không nung 220"]): tuong = "tường xây gạch không nung 220"
                elif any(k in combined_clean for k in ["khong nung 110", "không nung 110"]): tuong = "tường xây gạch không nung 110"
                elif any(k in combined_clean for k in ["4-6 lo 150", "4,6 lo 150", "4-6 lỗ 150", "4,6 lỗ 150", "4, 6 lo 150", "4, 6 lỗ 150"]): tuong = "tường xây gạch 4-6 lỗ 150"
                elif any(k in combined_clean for k in ["4-6 lo 110", "4,6 lo 110", "4-6 lỗ 110", "4,6 lỗ 110", "4, 6 lo 110", "4, 6 lỗ 110"]): tuong = "tường xây gạch 4-6 lỗ 110"
                elif any(k in combined_clean for k in ["4-6 lo 100", "4,6 lo 100", "4-6 lỗ 100", "4,6 lỗ 100", "4, 6 lo 100", "4, 6 lỗ 100"]): tuong = "tường xây gạch 4-6 lỗ 100"
                elif any(k in combined_clean for k in ["taplo 220", "táp lô 220"]): tuong = "tường xây gạch táp lô 220"
                elif any(k in combined_clean for k in ["taplo 150", "táp lô 150"]): tuong = "tường xây gạch táp lô 150"
                elif any(k in combined_clean for k in ["taplo 110", "táp lô 110"]): tuong = "tường xây táp lô 110"
                elif any(k in combined_clean for k in ["taplo 100", "táp lô 100"]): tuong = "tường xây táp lô 100"
                elif any(k in combined_clean for k in ["da qua", "đá quả"]): tuong = "tường xây đá quả"

            if tuong:
                tuong_suffix = re.sub(r'^tường\s+', '', tuong).strip()
                # 1. Trường hợp có "tường chịu lực" kèm dấu chấm phẩy (Mục 4.3, Mục 3.2 Nhà 2 tầng): "tường chịu lực; xây gạch đặc 220"
                if re.search(r'tường\s+chịu\s+lực\s*;\s*xây\s+gạch\s+đặc\s+(?:tường\s+)?220', res, flags=re.I):
                    repl = f'{tuong}' if tuong.startswith('không') else f'tường chịu lực; {tuong_suffix}'
                    res = re.sub(r'tường\s+chịu\s+lực\s*;\s*xây\s+gạch\s+đặc\s+(?:tường\s+)?220', repl, res, flags=re.I)
                # 2. Trường hợp có "tường chịu lực" không có chấm phẩy (Mục 4.2, Mục 3.2 Nhà 1 tầng): "tường chịu lực xây gạch đặc 220"
                elif re.search(r'tường\s+chịu\s+lực\s+xây\s+gạch\s+đặc\s+220', res, flags=re.I):
                    repl = f'{tuong}' if tuong.startswith('không') else f'tường chịu lực {tuong_suffix}'
                    res = re.sub(r'tường\s+chịu\s+lực\s+xây\s+gạch\s+đặc\s+220', repl, res, flags=re.I)
                # 3. Trường hợp Tường bao che (Mục 4.1, 3.1, 2, 1 - Khung chịu lực): "tường bao che xây gạch đặc 220"
                elif re.search(r'tường\s+bao\s+che\s+xây\s+gạch\s+đặc\s+220', res, flags=re.I):
                    res = re.sub(r'tường\s+bao\s+che\s+xây\s+gạch\s+đặc\s+220', tuong, res, flags=re.I)
                # 4. Trường hợp "xây gạch đặc tường 220"
                elif re.search(r'xây\s+gạch\s+đặc\s+tường\s+220', res, flags=re.I):
                    res = re.sub(r'xây\s+gạch\s+đặc\s+tường\s+220', tuong_suffix, res, flags=re.I)
                # 5. Trường hợp chung "tường xây gạch đặc 220"
                elif re.search(r'tường\s+xây\s+gạch\s+đặc\s+220', res, flags=re.I):
                    res = re.sub(r'tường\s+xây\s+gạch\s+đặc\s+220', tuong, res, flags=re.I)

            # 11.4 Mái
            mai = None
            for a in adj_names:
                al = a.lower()
                if "ngói 10v/m2" in al or "ngói 10v/m²" in al or "10v/m2" in al: mai = "mái lợp ngói 10v/m²"; break
                elif "chống nóng" in al or "tôn xốp" in al: mai = "mái lợp tôn xốp chống nóng"; break
                elif "lợp tôn" in al or "mái tôn" in al: mai = "mái lợp tôn"; break
                elif "fibro" in al: mai = "mái lợp FibroXM"; break
                elif "tranh" in al: mai = "mái lợp tranh"; break

            if mai:
                if re.search(r'lợp\s+ngói\s+22v/m[²2]', res, flags=re.I):
                    res = re.sub(r'lợp\s+ngói\s+22v/m[²2]', mai, res, flags=re.I)
                elif re.search(r'mái\s+BTCT[;,]\s*hệ\s+thống\s+xà\s+gồ\s+gỗ[;,]\s*lợp\s+ngói\s+22v/m[²2]', res, flags=re.I):
                    res = re.sub(r'mái\s+BTCT[;,]\s*hệ\s+thống\s+xà\s+gồ\s+gỗ[;,]\s*lợp\s+ngói\s+22v/m[²2]', mai, res, flags=re.I)

            # 11.5 Nền
            nen = None
            for a in adj_names:
                al = a.lower()
                if "granit" in al: nen = "nền lát đá Granit tự nhiên"; break
                elif "ceramic" in al: nen = "nền lát gạch ceramic"; break
                elif "liên doanh" in al: nen = "nền lát gạch liên doanh"; break
                elif "hoa ximăng" in al or "hoa xi măng" in al: nen = "nền lát gạch hoa xi măng"; break
                elif "đất nung" in al: nen = "nền lát gạch đất nung"; break
                elif "bê tông đá dăm" in al: nen = "nền đổ bê tông đá dăm"; break
                elif "láng xm" in al or "láng xi măng" in al: nen = "nền láng xi măng"; break
                elif "không láng nền" in al or "nền đất" in al: nen = "nền đất"; break

            if nen:
                if re.search(r'nền\s+lát\s+gạch\s+ceramic', res, flags=re.I):
                    res = re.sub(r'nền\s+lát\s+gạch\s+ceramic', nen, res, flags=re.I)
                elif re.search(r'nền\s+láng\s+xi\s+măng', res, flags=re.I):
                    res = re.sub(r'nền\s+láng\s+xi\s+măng', nen, res, flags=re.I)

            # 11.6 Cửa
            cua = None
            for a in adj_names:
                al = a.lower()
                if "nhóm ii-iii" in al or "nhóm 2-3" in al: cua = "cửa gỗ nhóm II-III"; break
                elif "nhóm iv" in al or "nhóm 4" in al: cua = "cửa gỗ nhóm IV"; break
                elif "upvc" in al: cua = "cửa kính uPVC"; break
                elif "nhôm kính" in al: cua = "cửa nhôm kính"; break
                elif "sắt xếp" in al: cua = "cửa sắt xếp bọc tôn"; break
                elif "ván ghép" in al: cua = "cửa lắp bản ván ghép"; break
                elif "không có cửa" in al: cua = "không có cửa"; break

            if cua:
                if re.search(r'cửa\s+đi[,\s]+cửa\s+sổ\s+(?:khung\s+ván\s+bằng\s+)?gỗ\s+dỗi\s*\(chưa\s+tính\s+khuôn\s+ngoại\)', res, flags=re.I):
                    res = re.sub(r'cửa\s+đi[,\s]+cửa\s+sổ\s+(?:khung\s+ván\s+bằng\s+)?gỗ\s+dỗi\s*\(chưa\s+tính\s+khuôn\s+ngoại\)', cua, res, flags=re.I)
                elif re.search(r'cửa\s+đi[,\s]+cửa\s+sổ\s+[^,;)]+\(chưa\s+tính\s+khuôn\s+ngoại\)', res, flags=re.I):
                    res = re.sub(r'cửa\s+đi[,\s]+cửa\s+sổ\s+[^,;)]+\(chưa\s+tính\s+khuôn\s+ngoại\)', cua, res, flags=re.I)

            # 11.7 Sơn / Quét vôi ve
            if any("tường quét vôi ve" in a.lower() or "quét vôi ve" in a.lower() for a in adj_names):
                res = re.sub(r'tường\s+sơn', 'tường quét vôi ve', res, flags=re.I)
            elif any("tường sơn" in a.lower() for a in adj_names):
                res = re.sub(r'tường\s+quét\s+vôi\s+ve', 'tường sơn', res, flags=re.I)
            elif any("không sơn" in a.lower() for a in adj_names):
                res = re.sub(r'tường\s+sơn', 'tường không sơn', res, flags=re.I)

            # 11.8 Trát
            if any("không trát" in a.lower() for a in adj_names):
                if "không trát" not in res.lower():
                    res += ", không trát"

            # 11.9 Tiện ích (cấp nước, điện, chống sét, PCCC, vệ sinh)
            if any("không có hệ thống cấp nước" in a.lower() for a in adj_names):
                if re.search(r'hệ\s+thống\s+điện,\s*nước', res, re.I):
                    res = re.sub(r'hệ\s+thống\s+điện,\s*nước', 'hệ thống điện (không có hệ thống cấp nước)', res, flags=re.I)
                elif re.search(r'hệ\s+thống\s+điện\s*nước', res, re.I):
                    res = re.sub(r'hệ\s+thống\s+điện\s*nước', 'hệ thống điện (không có hệ thống cấp nước)', res, flags=re.I)
                elif "không có hệ thống cấp nước" not in res.lower():
                    res = res.rstrip('.,; ') + ", không có hệ thống cấp nước"
            elif any("cấp nước" in a.lower() for a in adj_names):
                if "cấp nước" not in res.lower() and "nước" not in res.lower():
                    res = res.rstrip('.,; ') + ", có hệ thống cấp nước"

            if any("không có hệ thống điện" in a.lower() for a in adj_names):
                if re.search(r'hệ\s+thống\s+điện,\s*nước', res, re.I):
                    res = re.sub(r'hệ\s+thống\s+điện,\s*nước', 'hệ thống nước (không có hệ thống điện)', res, flags=re.I)
                elif re.search(r'có\s+hệ\s+thống\s+điện', res, re.I):
                    res = re.sub(r'có\s+hệ\s+thống\s+điện', 'không có hệ thống điện', res, flags=re.I)
                elif "không có hệ thống điện" not in res.lower():
                    res = res.rstrip('.,; ') + ", không có hệ thống điện"

            if any("chống sét" in a.lower() for a in adj_names):
                if "chống sét" not in res.lower():
                    res = res.rstrip('.,; ') + ", có hệ thống chống sét"
            if any("không có hệ thống pccc" in a.lower() or "không có pccc" in a.lower() for a in adj_names):
                if "pccc" not in res.lower():
                    res = res.rstrip('.,; ') + ", không có hệ thống PCCC"
            if any("không có vệ sinh khép kín" in a.lower() for a in adj_names):
                res = re.sub(r'vệ\s+sinh\s+khép\s+kín(\s+ở\s+các\s+tầng)?', 'không có vệ sinh khép kín', res, flags=re.I)
            elif any("có vệ sinh khép kín" in a.lower() for a in adj_names):
                if "vệ sinh khép kín" not in res.lower():
                    res = res.rstrip('.,; ') + ", có vệ sinh khép kín"

            res = re.sub(r',\s*,+', ',', res)
            res = re.sub(r';\s*;+', ';', res)
            return res.strip('.,; ')

    # =========================================================================
    # 12. CHUỒNG TRẠI CHĂN NUÔI GIA SÚC, GIA CẦM (Mục 4 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["chuồng chăn nuôi", "chuồng lợn", "chuồng trâu", "chuồng bò", "chuồng gia cầm", "chuồng gà", "chuồng phân"]):
        res = qd_name
        if has_adjustments:
            # 12.1 Mái
            mai = None
            for a in adj_names:
                al = a.lower()
                if "ngói" in al: mai = "mái lợp ngói 22v/m²"; break
                elif "chống nóng" in al or "tôn xốp" in al: mai = "mái lợp tôn xốp chống nóng"; break
                elif "lợp tôn" in al or "mái tôn" in al: mai = "mái lợp tôn"; break
                elif "fibro" in al: mai = "mái lợp Fibro xi măng"; break
                elif "tranh" in al: mai = "mái lợp tranh"; break
                elif "không lợp mái" in al or "không mái" in al: mai = "không lợp mái"; break

            if mai:
                if re.search(r'mái\s+lợp\s+Fibro\s+xi\s+măng\s+hoặc\s+lợp\s+ngói\s+22v/m[²2]', res, flags=re.I):
                    res = re.sub(r'mái\s+lợp\s+Fibro\s+xi\s+măng\s+hoặc\s+lợp\s+ngói\s+22v/m[²2]', mai, res, flags=re.I)
                elif re.search(r'mái\s+lợp\s+Fibro\s+xi\s+măng', res, flags=re.I):
                    res = re.sub(r'mái\s+lợp\s+Fibro\s+xi\s+măng', mai, res, flags=re.I)
                elif "không lợp mái" in mai:
                    res += f", {mai}"

            # 12.2 Cột / Trụ / Móng
            if any("không đổ trụ" in a.lower() or "tường chịu lực" in a.lower() for a in adj_names):
                res = re.sub(r'có\s+giằng\s+trụ\s+btct', 'không đổ trụ (tường chịu lực)', res, flags=re.I)
            if any("không có móng" in a.lower() for a in adj_names):
                if "không có móng" not in res.lower():
                    res += ", không có móng"
            if any("có xây bao" in a.lower() for a in adj_names):
                if "có xây bao" not in res.lower():
                    res += ", có xây bao"

            # 12.3 Tường
            if any("lưới mắt cáo" in a.lower() or "b40" in a.lower() for a in adj_names):
                res = re.sub(r'tường\s+xây\s+[^,;]+', 'che bằng lưới mắt cáo, B40', res, flags=re.I)

            # 12.4 Trát & Vôi ve
            if any("không trát" in a.lower() for a in adj_names):
                if "không trát" not in res.lower():
                    res += ", không trát"
            if any("quét vôi ve" in a.lower() for a in adj_names):
                if "quét vôi ve" not in res.lower():
                    res += ", tường có quét vôi ve phía ngoài"

            # 12.5 Nền
            if any("bê tông đá dăm" in a.lower() for a in adj_names):
                res = re.sub(r'nền\s+láng\s+xi\s+măng', 'nền bê tông đá dăm', res, flags=re.I)
            elif any("nền đất" in a.lower() for a in adj_names):
                res = re.sub(r'nền\s+láng\s+xi\s+măng', 'nền đất (không láng nền)', res, flags=re.I)

            # 12.6 Điện / Nước
            if any("không có hệ thống điện" in a.lower() for a in adj_names):
                res = re.sub(r'có\s+hệ\s+thống\s+điện', 'không có hệ thống điện', res, flags=re.I)
            if any("có hệ thống nước" in a.lower() for a in adj_names):
                if "nước" not in res.lower():
                    res += ", có hệ thống nước"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 13. MƯƠNG THOÁT NƯỚC, RÃNH THOÁT NƯỚC (Mục 11 PL01 - V)
    # =========================================================================
    elif "mương thoát nước" in qd_name.lower() or "rãnh thoát nước" in qd_name.lower():
        res = qd_name
        if has_adjustments:
            # 13.1 Nắp đậy
            if any("có nắp đậy btct" in a.lower() or "nắp đậy btct" in a.lower() for a in adj_names):
                if "có nắp đậy" not in res.lower():
                    res = res.rstrip(',;.') + ", có nắp đậy BTCT"
            elif any("không có nắp đậy" in a.lower() or "không nắp" in a.lower() for a in adj_names):
                if "không nắp" not in res.lower():
                    res = res.rstrip(',;.') + ", không có nắp đậy"

            # 13.2 Trát trong / ngoài
            khong_ngoai = any("không trát ngoài" in a.lower() for a in adj_names)
            khong_trong = any("không trát trong" in a.lower() for a in adj_names)
            if khong_ngoai and khong_trong:
                res = res.rstrip(',;.') + ", không trát trong và ngoài thành mương"
            elif khong_ngoai:
                res = res.rstrip(',;.') + ", không trát ngoài thành mương"
            elif khong_trong:
                res = res.rstrip(',;.') + ", không trát trong thành mương"

            # 13.3 Nền mương / đáy mương
            if any("bê tông có cốt thép" in a.lower() for a in adj_names):
                res = re.sub(r'đáy\s+BT\b', 'đáy BTCT', res, flags=re.I)
            elif any("nền láng xi măng" in a.lower() for a in adj_names):
                if "láng xi măng" not in res.lower():
                    res = res.rstrip(',;.') + ", nền láng xi măng"

            # 13.4 Giằng ngang
            if any("giằng ngang" in a.lower() for a in adj_names):
                if "giằng ngang" not in res.lower():
                    res = res.rstrip(',;.') + ", có giằng ngang mương"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 14. GIẾNG NƯỚC / GIẾNG ĐÀO / GIẾNG KHOAN (Mục 14 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["giếng đào", "giếng khoan", "xếp đá khan thành giếng", "giếng nước"]):
        res = qd_name
        if has_adjustments:
            # 14.1 Cấp đất
            if any("đất cấp 4" in a.lower() for a in adj_names):
                if "đất cấp" in res.lower():
                    res = re.sub(r'Đất\s+cấp\s+\d+', 'Đất cấp 4', res, flags=re.I)
                else:
                    res = res.rstrip(',;.') + ", đất cấp 4"
            elif any("đất cấp 3" in a.lower() for a in adj_names):
                if "đất cấp" in res.lower():
                    res = re.sub(r'Đất\s+cấp\s+\d+', 'Đất cấp 3', res, flags=re.I)
                else:
                    res = res.rstrip(',;.') + ", đất cấp 3"
            elif any("đất cấp 1" in a.lower() or "đất cấp 2" in a.lower() for a in adj_names):
                if "đất cấp" not in res.lower():
                    res = res.rstrip(',;.') + ", đất cấp 1-2"

            # 14.2 Mức sâu
            m_sau = None
            for a in adj_names:
                al = a.lower()
                if ">9m" in al or "> 9m" in al: m_sau = "độ sâu >9m"; break
                elif "≤9m" in al or "<=9m" in al: m_sau = "độ sâu ≤9m"; break
                elif "≤6m" in al or "<=6m" in al: m_sau = "độ sâu ≤6m"; break
                elif "≤3m" in al or "<=3m" in al: m_sau = "độ sâu ≤3m"; break

            if m_sau and m_sau not in res.lower():
                res = res.rstrip(',;.') + f", {m_sau}"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 15. LAMBRI, ỐP TƯỜNG, VÁCH GỖ, VÁCH NGĂN (Mục 18, 19 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["lambri", "vách gỗ", "vách ngăn", "lát sàn gỗ"]):
        res = qd_name
        if has_adjustments:
            if any("không có khung xương" in a.lower() or "đóng trực tiếp" in a.lower() for a in adj_names):
                if "không có khung xương" not in res.lower():
                    res = res.rstrip(',;.') + ", đóng trực tiếp không khung xương"
            if any("không sơn pu" in a.lower() for a in adj_names):
                if "không sơn pu" not in res.lower():
                    res = res.rstrip(',;.') + ", không sơn PU"
            elif any("chỉ sơn phủ" in a.lower() for a in adj_names):
                if "chỉ sơn phủ" not in res.lower():
                    res = res.rstrip(',;.') + ", chỉ sơn phủ"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 16. BAN THỜ, AM THỜ, MIẾU, HOA VĂN XI MĂNG (Mục 30, 31 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["ban thờ", "am thờ", "mặt nguyệt", "miếu", "đồ thờ"]):
        res = qd_name
        if has_adjustments:
            if any("có sơn nhủ" in a.lower() or "sơn nhủ" in a.lower() or "sơn nhũ" in a.lower() for a in adj_names):
                if any("không gắn sứ" in a.lower() for a in adj_names):
                    res = res.rstrip(',;.') + ", đắp xi măng không gắn sứ có sơn nhũ"
                elif "sơn nhũ" not in res.lower() and "sơn nhủ" not in res.lower():
                    res = res.rstrip(',;.') + ", có sơn nhũ"
            elif any("không gắn sứ" in a.lower() for a in adj_names):
                if "không gắn sứ" not in res.lower():
                    res = res.rstrip(',;.') + ", đắp xi măng không gắn sứ"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 17. DI CHUYỂN MỒ MẢ / MỘ CÁC LOẠI (PL01 - VI)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["mộ", "mồ mả", "quách"]):
        res = qd_name
        if has_adjustments:
            if any(">2,2m2" in a.lower() or "> 2,2m2" in a.lower() or ">2.2m2" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", kích thước >2,2m²"
            elif any("1,8m2 đến <2,2m2" in a.lower() or "1,8m2" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", kích thước 1,8m² - 2,2m²"
            elif any("1,2m2 đến <1,8m2" in a.lower() or "1,2m2" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", kích thước 1,2m² - 1,8m²"
            elif any("<0,8m2" in a.lower() or "0,8m2<1,2m2" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", kích thước <1,2m²"

            if any("cát chảy" in a.lower() or "đất đồi núi" in a.lower() or "khó cất bốc" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", vùng đất khó cất bốc (đất đồi núi, cát chảy)"
            if any("xây quách" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", có xây quách"

            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 18. ỐNG CỐNG, CỐNG TRÒN, ỐNG BI (Mục 23 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["ống cống", "ống bi", "cống tròn"]):
        res = qd_name
        if has_adjustments:
            if any("có cốt thép" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", có cốt thép"
            elif any("vỏ sò" in a.lower() for a in adj_names):
                res = res.rstrip(',;.') + ", kết cấu bằng vỏ sò và vôi"
            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 19. CỬA ĐI, CỬA SỔ, CỬA CUỐN, KHUÔN CỬA (Mục 6, 7.3, 20 PL01 - V)
    # =========================================================================
    elif any(k in qd_name.lower() for k in ["cửa cuốn", "cửa sắt xếp", "cửa xếp", "khuôn cửa gỗ", "cửa đi", "cửa sổ"]):
        res = qd_name
        if has_adjustments:
            if any("sơn tĩnh điện" in a.lower() for a in adj_names):
                if "chưa sơn tĩnh điện" in res.lower():
                    res = re.sub(r'chưa\s+sơn\s+tĩnh\s+điện', 'sơn tĩnh điện', res, flags=re.I)
                elif "sơn tĩnh điện" not in res.lower():
                    res = res.rstrip(',;.') + ", sơn tĩnh điện"
            if any("cắt cnc" in a.lower() for a in adj_names):
                res = re.sub(r'song\s+thép\s+[^,;]+', 'thép tấm cắt CNC', res, flags=re.I)
            res = re.sub(r',\s*,+', ',', res)
            return res.strip(',; ')

    # =========================================================================
    # 20. GẠCH CERAMIC (ỐP GẠCH / LÁT NỀN GẠCH CERAMIC THEO TIẾT DIỆN)
    # =========================================================================
    elif (
        "ốp gạch ceramic" in qd_name.lower()
        or "lát nền bằng gạch ceramic" in qd_name.lower()
        or (("ốp gạch" in qd_name.lower() or "lát nền" in qd_name.lower() or "lát gạch" in qd_name.lower()) and "ceramic" in qd_name.lower())
        or (str(cat_item.get("code", "")).strip() == "28" and any(k in qd_name.lower() for k in ["ốp gạch", "lát nền"]))
    ):
        res = qd_name
        has_dim_in_qd = bool(re.search(r'\([0-9.,\s]+[xX*][0-9.,\s]+\)', res))
        combined_text = f"{scanned_clean} {quy_cach} {ghi_chu}"
        t_area, dim_expr = parse_tile_dimensions(combined_text)

        if not has_dim_in_qd and dim_expr:
            dim_clean = dim_expr.strip().replace(" ", "").lower()
            if not any(dim_clean.startswith(x) for x in ["0,16", "<=0,16", "<0,16", "≤0,16", ">0,16"]):
                if "0,16m2" in res or "0,16 m2" in res:
                    res = re.sub(r'([≤<]=?\s*0,16\s*m2|> ?0,16\s*m2)', rf'\1 ({dim_expr})', res)
                elif f"({dim_expr})" not in res:
                    res = f"{res} ({dim_expr})"

        parens = re.findall(r'\(([^)]+)\)', scanned_clean)
        for p in parens:
            p_str = p.strip()
            a_p, _ = parse_tile_dimensions(p_str)
            if a_p is None and not any(p_str.lower().startswith(x) for x in ["0,16", "<=0,16", "<0,16", "≤0,16", ">0,16"]):
                if f"({p_str})" not in res:
                    res = f"{res} ({p_str})"

        return res.strip(', ')

    # =========================================================================
    # 21. ĐÁ GRANIT TỰ NHIÊN (LÁT NỀN vs ỐP)
    # =========================================================================
    elif "đá granit" in qd_name.lower() or "granit" in qd_name.lower():
        combined_norm = remove_accents(combined_clean).lower()
        is_lat = (
            any(k in combined_norm for k in ["lat", "nen", "san"])
            or any(k in combined_clean for k in ["lát", "nền", "sàn"])
            or any(k in qd_name.lower() for k in ["lát nền", "lát sàn"])
        )
        if is_lat:
            if "màu xám" in qd_name.lower() or "màu xám" in combined_clean or "xam" in combined_norm:
                return "Lát đá granit màu xám"
            elif "màu đen" in qd_name.lower() or "màu đen" in combined_clean or "den" in combined_norm:
                return "Lát đá granit màu đen"
            elif any(k in qd_name.lower() or k in combined_clean for k in ["màu đỏ", "đỏ rubi", "rubi"]) or "rubi" in combined_norm:
                return "Lát đá granit màu đỏ"
            elif any(k in qd_name.lower() or k in combined_clean for k in ["hồng", "vàng", "trắng"]):
                return "Lát đá granit tự nhiên màu hồng, vàng, trắng"
            else:
                return "Lát đá granit màu xám"
        return qd_name

    # =========================================================================
    # 22. CÁC MỤC CÓ TIẾT DIỆN QUY ĐỊNH (KHUÔN CỬA, BAN THỜ, TRỤ GỖ...)
    # =========================================================================
    elif "khuôn cửa gỗ" in qd_name.lower() or "tiết diện khung" in qd_name.lower() or "tiết diện bản đáy" in qd_name.lower() or ("trụ gỗ" in qd_name.lower() and "tiết diện" in qd_name.lower()):
        return qd_name

    # =========================================================================
    # 23. MẶC ĐỊNH CHO TẤT CẢ CÁC MỤC KHÁC TRONG BỘ ĐƠN GIÁ QĐ 46
    # =========================================================================
    # Quy tắc:
    # - Nếu KHÔNG CÓ điều chỉnh: Lấy chính xác tên QĐ 46 chuẩn (giữ chú thích ngoặc đơn phân loại nếu có)
    # - Nếu CÓ điều chỉnh: Kết hợp thông tin điều chỉnh vào tên QĐ 46 tự nhiên bằng dấu phẩy, TUYỆT ĐỐI KHÔNG DÙNG DẤU NGOẶC ĐƠN DỒN CỤC.
    res = qd_name

    if has_adjustments:
        # Trích xuất các vế điều chỉnh để kết hợp vào tên một cách liền mạch, tự nhiên
        extra_parts = []
        for a in adj_names:
            clean_a = re.sub(r'^[-\–\—\*\•\s]+', '', str(a)).strip()
            # Bỏ tiền tố Nếu/Trường hợp/Đối với/Khi
            clean_a = re.sub(r'^(?:Nếu\s+|Trường\s+hợp\s+|Đối\s+với\s+|Khi\s+)', '', clean_a, flags=re.I).strip()
            # Bỏ phần Tăng/Giảm/Nhân hệ số/Điều chỉnh hệ số hoặc (+...đ) hoặc (-...đ)
            m_cond = re.match(r'^(.*?)(?::\s*(?:Tăng|Giảm)|\s+nhân\s+hệ\s+số|\s+điều\s+chỉnh\s+hệ\s+số|:\s*K\s*=|:\s*nhân|\s*\([+\-]\s*[\d\.\,]+|\s*[+\-]\s*[\d\.\,]+\s*đ)', clean_a, re.I)
            if m_cond:
                part = m_cond.group(1).strip()
            else:
                # Nếu không có : Tăng/Giảm, có thể là "Tăng ... đ/m2 khi ..." hoặc "Giảm ..."
                part = re.sub(r'^(?:Tăng|Giảm)\s+[\d\.\,]+\s*(?:đ|đồng)?(?:\/[^\s:]+)?\s*(?:nếu|khi|cho)?\s*', '', clean_a, flags=re.I).strip()
                if not part:
                    part = clean_a

            # Lọc bỏ các thông báo kỹ thuật không phải quy cách
            if any(part.lower().startswith(x) for x in ["khi chiều cao", "đơn vị, tổ chức", "trường hợp quy cách", "điều chỉnh cho mục"]):
                continue

            part = part.strip(' :;,.-\t\n\r')

            # Rút ngắn nếu hợp lệ và chưa có trong tên
            if part and len(part) < 120 and part.lower() not in res.lower():
                extra_parts.append(part)

        if extra_parts:
            # Ghép tự nhiên bằng dấu phẩy, KHÔNG bọc ngoặc đơn (...)
            res = f"{res.rstrip('.,; ')}, {', '.join(extra_parts)}"
    else:
        # Không có điều chỉnh: Bảo tồn các chú thích trong ngoặc đơn từ scan nếu là chú thích phân loại bổ nghĩa
        parens = re.findall(r'\(([^)]+)\)', scanned_clean)
        for p in parens:
            p_str = p.strip()
            # Bỏ qua nếu là phép tính kích thước (chứa x, *, +, số thập phân)
            if not re.search(r'\d', p_str) and len(p_str) < 30:
                if f"({p_str})" not in res:
                    res = f"{res} ({p_str})"

    res = re.sub(r',\s*,+', ',', res)
    return res.strip('.,; ')

class AutoPricingMatcher:
    def __init__(self, repo: QD46Repository, default_he_so_nha: float = 1.0):
        self.repo = repo
        self.default_he_so_nha = default_he_so_nha

    def _resolve_notes(self, quy_cach: str, ghi_chu: str, qty_expr: str = "") -> str:
        from core.calculator import filter_export_note
        if ghi_chu and str(ghi_chu).strip():
            return filter_export_note(str(ghi_chu).strip(), qty_expr)
        return ""

    def _is_relocation_sub_item(self, item: Dict[str, Any]) -> bool:
        name = str(item.get("ten_tai_san", "") or "").strip()
        qc = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
        combined_clean = remove_accents(f"{name} {qc}").lower()
        keywords = [
            "xi bet", "xi xom", "voi sen", "voi rua", "guong soi", "guong",
            "chau rua", "bon rua", "bon rua bat", "chau rua bat", "bon rua mat", "chau rua mat",
            "lavabo", "binh nong lanh", "nong lanh", "binh nuoc nong",
            "dieu hoa", "may lanh", "may giat", "thuyen tam", "bon tam",
            "quat tran", "quat hut", "quat thong gio", "bom nuoc", "may bom",
            "may hut mui", "hut mui", "den suoi", "chau tieu", "tieu nam",
            "bon nuoc", "bon chua nuoc", "tec nuoc", "tu lanh", "tu dong",
            "thai duong nang", "nang luong mat troi"
        ]
        return any(k in combined_clean for k in keywords)

    def preprocess_raw_items(self, raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cleaned = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            it = dict(raw)
            ten = str(it.get("ten_tai_san", "") or "").strip()
            qc = str(it.get("quy_cach_kich_thuoc", "") or "").strip()
            gc = str(it.get("ghi_chu", "") or "").strip()

            # Typos
            ten = re.sub(r'\bganit\b', 'granit', ten, flags=re.I)
            qc = re.sub(r'\bganit\b', 'granit', qc, flags=re.I)
            ten = re.sub(r'\bcramic\b', 'ceramic', ten, flags=re.I)
            qc = re.sub(r'\bcramic\b', 'ceramic', qc, flags=re.I)
            ten = re.sub(r'\boramic\b', 'ceramic', ten, flags=re.I)
            qc = re.sub(r'\boramic\b', 'ceramic', qc, flags=re.I)
            ten = re.sub(r'\bfibo\b', 'fibro', ten, flags=re.I)
            qc = re.sub(r'\bfibo\b', 'fibro', qc, flags=re.I)
            ten = re.sub(r'\b(?:triết|kích)\s*diện\b', 'tiết diện', ten, flags=re.I)
            qc = re.sub(r'\b(?:triết|kích)\s*diện\b', 'tiết diện', qc, flags=re.I)
            ten = re.sub(r'\bvxm\b', 'vữa xi măng', ten, flags=re.I)
            qc = re.sub(r'\bvxm\b', 'vữa xi măng', qc, flags=re.I)
            ten = re.sub(r'\bgỗ\s+(?:dơi|dôi)\b', 'gỗ dỗi', ten, flags=re.I)
            qc = re.sub(r'\bgỗ\s+(?:dơi|dôi)\b', 'gỗ dỗi', qc, flags=re.I)
            qc = re.sub(r'\bcao\s+(?:học|hic)\b', 'chiều cao hộc', qc, flags=re.I)
            ten = re.sub(r'\bh[oồỗ]\s+(?:tẻo|tạo|tro|trợ)\b', 'hỗ trợ', ten, flags=re.I)
            ten = re.sub(r'\bB[oốồ]i\s+thường\b', 'Bồi thường', ten, flags=re.I)
            ten = re.sub(r'\bgạch\s+v[iỉĩíìị][aảãáàạ](?!\s+hè)\b', 'gạch vỡ', ten, flags=re.I)
            qc = re.sub(r'\bgạch\s+v[iỉĩíìị][aảãáàạ](?!\s+hè)\b', 'gạch vỡ', qc, flags=re.I)

            # Single-line tree spec extraction (e.g. "Cây dừa thân cây cao đến 1m" -> ten: "Cây dừa", qc: "thân cây cao đến 1m")
            if re.match(r'^cây\s+[a-zA-Zà-ỹÀ-Ỹ\s]+', ten, re.I):
                m_tree = re.match(r'^(cây\s+[^\d\:\;\-\–\—\,\(]+?)(?:\s+(?:loại|kích thước|kt|thân|có đk|đk|đường kính|chưa thu hoạch|phát triển|cao|mới)\b|\s*[\:\;\-\–\—\,\(]|\s*\d)', ten, flags=re.I)
                if m_tree:
                    tree_species = m_tree.group(1).strip()
                    spec_part = ten[len(m_tree.group(1)):].strip(' :;-–—,()')
                    if len(tree_species.split()) <= 4:
                        ten = tree_species
                        if spec_part and spec_part not in qc:
                            qc = f"{spec_part} {qc}".strip()

            it["ten_tai_san"] = ten
            it["quy_cach_kich_thuoc"] = qc
            it["ghi_chu"] = gc
            cleaned.append(it)

        # Multi-story building handling (Nhà 2 tầng -> Tầng 1, Tầng 2)
        # Continuation merging & empty headers
        merged = []
        i = 0
        while i < len(cleaned):
            it = cleaned[i]
            ten = str(it.get("ten_tai_san", "") or "").strip()
            stt = str(it.get("stt", "") or "").strip()
            qty = it.get("so_luong")
            formula = str(it.get("phep_tinh", "") or "").strip()
            qc = str(it.get("quy_cach_kich_thuoc", "") or "").strip()

            # Multi-floor house header consolidation
            m_house = re.search(r'\bnha\s+(\d+|hai|ba|bon)\s+tang\b', remove_accents(ten).lower())
            if m_house and qty in (None, "", 0, 0.0) and not formula:
                floors = []
                j = i + 1
                while j < len(cleaned):
                    next_it = cleaned[j]
                    n_ten = remove_accents(str(next_it.get("ten_tai_san", ""))).lower().strip()
                    if re.fullmatch(r"tang\s*(?:\d+|[ivx]+)", n_ten):
                        floors.append(next_it)
                        j += 1
                    else:
                        break
                if floors:
                    parent_house = dict(it)
                    floor_formulas = []
                    floor_specs = []
                    tot_floor_qty = 0.0
                    for fl in floors:
                        fl_ten = str(fl.get("ten_tai_san", "")).strip()
                        fl_qc = str(fl.get("quy_cach_kich_thuoc", "")).strip()
                        fl_f = str(fl.get("phep_tinh", "") or "").strip() or extract_formula(fl_qc)
                        fl_q = fl.get("so_luong")
                        has_explicit_floor_qty = fl_q is not None and str(fl_q).strip() != ""
                        if has_explicit_floor_qty:
                            fl_q_val = try_eval_expr(str(fl_q))
                            if fl_q_val is None:
                                try:
                                    fl_q_val = finite_number(str(fl_q).strip().replace(',', '.'), "Khối lượng tầng")
                                except ValueError:
                                    fl_q_val = 0.0
                        elif fl_f:
                            fl_q_val = try_eval_expr(fl_f)
                            if fl_q_val is None:
                                fl_q_val = 0.0
                        else:
                            fl_q_val = 0.0
                        tot_floor_qty += fl_q_val
                        if fl_f:
                            if any(op in fl_f for op in ['+', '-', '*', 'x', 'X', '/']):
                                floor_formulas.append(f"({fl_f})")
                            else:
                                floor_formulas.append(fl_f)
                        if fl_qc:
                            floor_specs.append(f"{fl_ten}: {fl_qc}")
                        else:
                            floor_specs.append(f"{fl_ten}")

                    parent_house["so_luong"] = tot_floor_qty
                    if floor_formulas:
                        parent_house["phep_tinh"] = " + ".join(floor_formulas)
                    combined_specs = "; ".join(floor_specs)
                    parent_house["quy_cach_kich_thuoc"] = f"{qc}; {combined_specs}".strip("; ") if qc else combined_specs
                    parent_house["dvt"] = "m² sàn"
                    merged.append(parent_house)
                    i = j
                    continue

            if not ten and not stt and qty in (None, "", 0, 0.0) and not formula:
                i += 1
                continue

            ten_clean = remove_accents(ten).lower().strip()
            norm_ten = re.sub(r'[^a-z0-9\s]', ' ', ten_clean)
            norm_ten_compact = ' '.join(norm_ten.split())

            # Relocation Equipment (HTDD) composite header followed by child items
            is_htdd_hdr = any(k in norm_ten_compact for k in [
                "boi thuong ho tro", "ho tro boi thuong", "ho tro di doi",
                "ho teo di doi", "di doi thiet bi", "di doi", "ho tao", "boi thuong ho tao"
            ])
            if is_htdd_hdr:
                children = []
                j = i + 1
                while j < len(cleaned):
                    next_it = cleaned[j]
                    if self._is_relocation_sub_item(next_it):
                        children.append(next_it)
                        j += 1
                    else:
                        break
                if children:
                    parent_htdd = dict(it)
                    parent_htdd["ten_tai_san"] = "Hỗ trợ di dời"
                    parent_htdd["stt"] = stt
                    parent_htdd["so_luong"] = 0.0
                    parent_htdd["sub_specs"] = []
                    for ch in children:
                        ch_name = str(ch.get("ten_tai_san", "") or "").strip()
                        ch_clean = re.sub(r'^[\-\–\—\+\*\•\s]+', '', ch_name).strip()
                        ch_qc = str(ch.get("quy_cach_kich_thuoc", "") or "").strip()
                        parent_htdd["sub_specs"].append({
                            "ten": ch_clean,
                            "quy_cach": ch_qc,
                            "so_luong": ch.get("so_luong"),
                            "dvt": ch.get("dvt") or "cái",
                            "phep_tinh": ch.get("phep_tinh") or "",
                            "ghi_chu": ch.get("ghi_chu", ""),
                            "raw": ch
                        })
                    merged.append(parent_htdd)
                    i = j
                    continue

            # Group consecutive relocation items even if header was omitted
            if self._is_relocation_sub_item(it):
                reloc_group = [it]
                j = i + 1
                while j < len(cleaned):
                    next_it = cleaned[j]
                    if self._is_relocation_sub_item(next_it):
                        reloc_group.append(next_it)
                        j += 1
                    else:
                        break
                parent_htdd = {
                    "stt": stt or "HTDD",
                    "ten_tai_san": "Hỗ trợ di dời",
                    "quy_cach_kich_thuoc": "",
                    "dvt": "cái",
                    "so_luong": 0.0,
                    "sub_specs": []
                }
                for ch in reloc_group:
                    ch_name = str(ch.get("ten_tai_san", "") or "").strip()
                    ch_clean = re.sub(r'^[\-\–\—\+\*\•\s]+', '', ch_name).strip()
                    ch_qc = str(ch.get("quy_cach_kich_thuoc", "") or "").strip()
                    parent_htdd["sub_specs"].append({
                        "ten": ch_clean,
                        "quy_cach": ch_qc,
                        "so_luong": ch.get("so_luong"),
                        "dvt": ch.get("dvt") or "cái",
                        "phep_tinh": ch.get("phep_tinh") or "",
                        "ghi_chu": ch.get("ghi_chu", ""),
                        "raw": ch
                    })
                merged.append(parent_htdd)
                i = j
                continue

            is_generic_title = (
                re.fullmatch(r"(?:tang|tong)\s*(?:\d+|[ivx]+)\s*[:.]?", ten_clean) or
                any(k in ten_clean for k in ["tong cong", "kinh phi boi thuong", "kinh phi ho tro"]) or
                (is_htdd_hdr and (qty in (None, "", 0, 0.0) or not qty) and not formula)
            )
            if is_generic_title and (qty in (None, "", 0, 0.0, 1.0) and not formula):
                i += 1
                continue

            if merged:
                prev = merged[-1]
                prev_ten_clean = remove_accents(str(prev.get("ten_tai_san", ""))).lower()
                prev_is_building = any(k in prev_ten_clean for k in ["nha ", "cong trinh", "be nuoc", "be phot"])
                prev_has_no_calc = not prev.get("phep_tinh") and prev.get("so_luong") in (None, "", 0, 0.0)

                same_stt_continuation = bool(stt and prev.get("stt") == stt and prev_is_building and prev_has_no_calc)
                is_bld_continuation = ((not stt and prev_is_building and prev_has_no_calc and (
                    any(ten_clean.startswith(k) for k in ["he thong", "lop ton", "mai ", "tuong ", "mong ", "xa go", "cua di", "chieu cao", "ngoai,"])
                    or bool(re.search(r'^\b(?:kt|kich thuoc)\b', remove_accents(qc).lower()))
                )) or same_stt_continuation)

                if is_bld_continuation:
                    prev["ten_tai_san"] = f"{prev.get('ten_tai_san', '')}, {ten}"
                    if qc and qc not in str(prev.get("quy_cach_kich_thuoc", "")):
                        prev["quy_cach_kich_thuoc"] = f"{prev.get('quy_cach_kich_thuoc', '')} {qc}".strip()
                    if formula and not prev.get("phep_tinh"):
                        prev["phep_tinh"] = formula
                    if qty not in (None, "", 0, 0.0) and prev.get("so_luong") in (None, "", 0, 0.0):
                        prev["so_luong"] = qty
                    i += 1
                    continue

            merged.append(it)
            i += 1

        # Tree hierarchy propagation
        def is_tree_spec_row(name, qc, dvt):
            n_clean = remove_accents(name).strip().lower()
            if n_clean.startswith(("-", "–", "—", "+", "*", "•")):
                return True
            if any(n_clean.startswith(k) for k in ["loai", "kich thuoc", "dk", "duong kinh", "chu vi", "chieu cao", "than cay"]):
                return True
            if dvt in ["cay", "cây"] and any(k in n_clean for k in ["moi trong", "on dinh", "co hoa", "co buong", "co qua", "than cao", "dk than"]):
                return True
            return False

        def is_known_tree_header(name):
            n_clean = remove_accents(name).strip().lower()
            if any(k in n_clean for k in ["ho tro", "di doi", "boi thuong", "nha ", "cong trinh", "tuong", "be "]):
                return False
            tree_kws = [
                "cay", "mit", "vai", "keo", "xoai", "oi", "thau dau", "tro", "sang", "gioi",
                "mung", "chuoi", "tram", "duoi", "sau", "chanh", "cau", "dua", "mai",
                "tre", "truc", "nua", "luong", "vau", "cam", "quyt", "buoi", "hong", "na",
                "man", "dao", "le", "nhan", "khe", "xa cu", "bach dan", "phi lao", "sung",
                "loc vung", "hoa mau", "cay canh", "cay an qua", "cay lay go"
            ]
            for k in tree_kws:
                if k == "tro":
                    if re.search(r'\bcay\s+tro\b', n_clean):
                        return True
                    continue
                if re.search(r'\b' + re.escape(k) + r'\b', n_clean):
                    return True
            return False

        final_items = []
        i = 0
        while i < len(merged):
            it = merged[i]
            ten = str(it.get("ten_tai_san", "") or "").strip()
            qty = it.get("so_luong")
            dvt = str(it.get("dvt", "") or "").strip().lower()
            stt = str(it.get("stt", "") or "").strip()
            ten_clean = remove_accents(ten).strip().lower()

            # Pattern 1: Tree header without quantity, followed by spec sub-rows
            if is_known_tree_header(ten) and qty in (None, "", 0, 0.0) and not it.get("phep_tinh"):
                children = []
                j = i + 1
                while j < len(merged):
                    next_it = merged[j]
                    n_name = str(next_it.get("ten_tai_san", "") or "")
                    n_qc = str(next_it.get("quy_cach_kich_thuoc", "") or "")
                    n_dvt = str(next_it.get("dvt", "") or "").strip().lower()
                    n_stt = str(next_it.get("stt", "") or "").strip()
                    if is_tree_spec_row(n_name, n_qc, n_dvt) or (not n_stt and is_known_tree_header(n_name)):
                        children.append(next_it)
                        j += 1
                    else:
                        break

                if children:
                    parent_tree = dict(it)
                    parent_tree["so_luong"] = 0.0
                    parent_tree["sub_specs"] = []
                    for ch in children:
                        ch_name = str(ch.get("ten_tai_san", "") or "").strip()
                        ch_clean = re.sub(r'^[\-\–\—\+\*\•\s]+', '', ch_name).strip()
                        n_qc = str(ch.get("quy_cach_kich_thuoc", "") or "").strip()
                        spec_text = f"{ch_clean} {n_qc}".strip() if n_qc != ch_clean else ch_clean
                        parent_tree["sub_specs"].append({
                            "ten": ch_name,
                            "quy_cach": spec_text,
                            "so_luong": ch.get("so_luong"),
                            "dvt": ch.get("dvt") or "cây",
                            "phep_tinh": ch.get("phep_tinh") or ch.get("phep_tinh_khoi_luong") or "",
                            "ghi_chu": ch.get("ghi_chu", ""),
                            "raw": ch
                        })
                    final_items.append(parent_tree)
                    i = j
                    continue

            # Pattern 2: Tree row with quantity & STT, followed by subsequent rows of the same tree (empty STT, same STT or same tree species)
            if is_known_tree_header(ten) and (dvt in ["cay", "cây", "bụi", "bui", "gốc", "goc", "chau", "chậu"] or "cay" in ten_clean):
                subsequent = []
                j = i + 1
                while j < len(merged):
                    next_it = merged[j]
                    n_name = str(next_it.get("ten_tai_san", "") or "").strip()
                    n_qc = str(next_it.get("quy_cach_kich_thuoc", "") or "")
                    n_dvt = str(next_it.get("dvt", "") or "").strip().lower()
                    n_stt = str(next_it.get("stt", "") or "").strip()
                    n_clean = remove_accents(n_name).strip().lower()

                    same_tree_name = bool(n_clean and ten_clean and (n_clean == ten_clean or n_clean in ten_clean or ten_clean in n_clean))
                    is_spec = is_tree_spec_row(n_name, n_qc, n_dvt)

                    # Group if subsequent row has no STT or same STT, or carries the same tree name
                    if (not n_stt or n_stt == stt) and (same_tree_name or is_spec):
                        subsequent.append(next_it)
                        j += 1
                    elif same_tree_name and (not n_stt or n_stt == stt or re.match(r'^\d+(?:\.\d+)?$', n_stt)):
                        subsequent.append(next_it)
                        j += 1
                    else:
                        break

                if subsequent:
                    parent_tree = dict(it)
                    parent_tree["so_luong"] = 0.0
                    parent_tree["sub_specs"] = [
                        {
                            "ten": it.get("ten_tai_san", ""),
                            "quy_cach": it.get("quy_cach_kich_thuoc", ""),
                            "so_luong": it.get("so_luong"),
                            "dvt": it.get("dvt") or "cây",
                            "phep_tinh": it.get("phep_tinh") or "",
                            "ghi_chu": it.get("ghi_chu", ""),
                            "raw": it
                        }
                    ]
                    for ch in subsequent:
                        ch_name = str(ch.get("ten_tai_san", "") or "").strip()
                        ch_clean = re.sub(r'^[\-\–\—\+\*\•\s]+', '', ch_name).strip()
                        n_qc = str(ch.get("quy_cach_kich_thuoc", "") or "").strip()
                        spec_text = f"{ch_clean} {n_qc}".strip() if n_qc != ch_clean else ch_clean
                        parent_tree["sub_specs"].append({
                            "ten": ch_name,
                            "quy_cach": spec_text,
                            "so_luong": ch.get("so_luong"),
                            "dvt": ch.get("dvt") or "cây",
                            "phep_tinh": ch.get("phep_tinh") or "",
                            "ghi_chu": ch.get("ghi_chu", ""),
                            "raw": ch
                        })
                    final_items.append(parent_tree)
                    i = j
                    continue

            final_items.append(it)
            i += 1

        return final_items

    def match_all_items(self, raw_items: List[Dict[str, Any]]) -> List[MatchResult]:
        preprocessed = self.preprocess_raw_items(raw_items)
        results: List[MatchResult] = []
        for it in preprocessed:
            try:
                res = self.match_single_item(it)
            except (TypeError, ValueError, OverflowError) as exc:
                raw = it if isinstance(it, dict) else {}
                unresolved = MainItemBlock(
                    stt=clean_stt(raw.get("stt")),
                    name=str(raw.get("ten_tai_san", "") or "Hạng mục cần kiểm tra khối lượng"),
                    unit=str(raw.get("dvt", "") or ""),
                    qty=0.0,
                    price=0.0,
                    section="II",
                    he_so=self.default_he_so_nha,
                    notes=str(raw.get("ghi_chu", "") or "")
                )
                res = MatchResult(raw, unresolved, 0.0, f"Chưa áp giá: dữ liệu khối lượng không hợp lệ ({type(exc).__name__}).")
            if isinstance(res, list):
                results.extend(res)
            else:
                results.append(res)

        # Enforce default_he_so_nha for Section II blocks (including HTDD).
        # User requirement: "Mấy cái hệ số điều chỉnh thay vì nhân vào hệ số thì giờ vẫn để nguyên hệ số và nhân vào đơn giá luôn nhé"
        for r in results:
            b = r.block
            if b and b.section == "II":
                # Ensure base house coefficient is preserved
                b.he_so = self.default_he_so_nha
                b.he_so_expr = format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else ""
                for a in b.adjustments:
                    a.he_so = self.default_he_so_nha
                    a.he_so_expr = format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else ""

                # Check if block has custom K factor from adjustments and multiply into unit price
                for a in b.adjustments:
                    m_k = re.search(r'\b[Kk]\s*=\s*([\d,\.]+)', a.name)
                    if m_k:
                        k_num = float(m_k.group(1).replace(',', '.'))
                        base_p = b.base_price if b.base_price is not None and b.base_price > 0 else b.price
                        if base_p > 0:
                            diff_p = rounded_vnd(base_p * (k_num - 1.0))
                            a.price = float(diff_p)
                            a.price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num - 1.0)}"
                            if not b.price_expr or '*' not in b.price_expr:
                                b.price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num)}"
                        break
                    elif a.price == 0 and a.he_so is not None and a.he_so != 1.0 and a.he_so != self.default_he_so_nha:
                        k_num = a.he_so
                        base_p = b.base_price if b.base_price is not None and b.base_price > 0 else b.price
                        if base_p > 0:
                            diff_p = rounded_vnd(base_p * (k_num - 1.0))
                            a.price = float(diff_p)
                            a.price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num - 1.0)}"
                            if not b.price_expr or '*' not in b.price_expr:
                                b.price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num)}"
                        a.he_so = self.default_he_so_nha
                        a.he_so_expr = format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else ""
                        break


        # Section I (Đất đai) post-processing:
        # Enforce user requirement: "Mọi tài sản ở mục II thì k đưa vào mục I nhé"
        # If any block is in Section I, but is actually an asset belonging to Section II
        # (buildings, walls, fences, roofs, doors, stairs, railings, yards, equipment, etc. or has a unit price),
        # move it immediately to Section II.
        for r in results:
            b = r.block
            if b and b.section == "I":
                b_name_clean = remove_accents(b.name).lower()
                is_sec2_leak = (
                    any(k in b_name_clean for k in [
                        "lan can", "cau thang", "tay vin", "bac cap", "tam cap", "hang rao",
                        "nha ", "mong ", "san ", "tuong ", "be ", "mai ", "cua ", "chuong ",
                        "op gach", "lat gach", "tran ", "gieng", "nhom kinh", "sat hop",
                        "thep hop", "be tong", "khoi xay", "xay gach", "da hoc", "ho ga", "ong bi"
                    ])
                    or b.unit in ["md", "m dài", "m dai", "cai", "cái", "chiec", "chiếc", "bo", "bộ", "m3", "m³"]
                    or (b.price > 0.0)
                )
                if is_sec2_leak:
                    b.section = "II"
                    if self.default_he_so_nha != 1.0 and (b.he_so is None or b.he_so == 1.0):
                        b.he_so = self.default_he_so_nha
                        b.he_so_expr = format_expression_number(self.default_he_so_nha)

        # Renumber Section I sequentially 1, 2, 3...
        # And if there is residential land (Đất ở) in Section I,
        # ensure any CLN item is titled "Đất trồng cây lâu năm trong cùng thửa đất ở"
        has_residential_land = any(
            r.block and r.block.section == "I" and "đất ở" in r.block.name.lower()
            for r in results
        )
        land_counter = 0
        for r in results:
            if r.block and r.block.section == "I":
                land_counter += 1
                r.block.stt = str(land_counter)
                if has_residential_land:
                    b_name_clean = remove_accents(r.block.name).lower()
                    if "cay lau nam" in b_name_clean and "trong cung thua" not in b_name_clean:
                        r.block.name = "Đất trồng cây lâu năm trong cùng thửa đất ở"

        return results

    def match_single_item(self, raw: Dict[str, Any]) -> Union[MatchResult, List[MatchResult]]:
        ten = str(raw.get("ten_tai_san", "")).strip()
        quy_cach = str(raw.get("quy_cach_kich_thuoc") or raw.get("quy_cach") or "").strip()
        dvt = str(raw.get("dvt", "")).strip().lower()
        ghi_chu = str(raw.get("ghi_chu", "")).strip()
        raw_qty = next((raw.get(k) for k in ("so_luong", "khoi_luong", "sl")
                        if raw.get(k) is not None and str(raw.get(k)).strip() != ""), None)
        qty_present = raw_qty is not None and str(raw_qty).strip() != ""
        parsed_qty = try_eval_expr(str(raw_qty)) if qty_present else 0.0
        if qty_present and parsed_qty is None:
            try:
                parsed_qty = finite_number(str(raw_qty).strip().replace(',', '.'), "Khối lượng")
            except ValueError as exc:
                raise ValueError("Khối lượng hoặc biểu thức khối lượng không hợp lệ") from exc
        qty = parsed_qty

        clean_ten, bracket_notes = extract_bracket_notes(ten)
        all_brackets = bracket_notes

        combined_text = f"{clean_ten} {quy_cach} {ghi_chu} {all_brackets}".strip()
        combined_clean = remove_accents(combined_text).lower()
        ten_clean = remove_accents(clean_ten).lower()
        dvt_clean = remove_accents(dvt).lower()

        # Extract formula / expression if present
        raw_formula = str(raw.get("phep_tinh", "") or raw.get("phep_tinh_khoi_luong", "")).strip()
        if not raw_formula:
            raw_formula = extract_formula(str(raw.get("so_luong") or raw.get("khoi_luong") or ""))
        if not raw_formula:
            raw_formula = extract_formula(quy_cach)
        if not raw_formula:
            raw_formula = extract_formula(ghi_chu)

        # Check water tank vs well
        is_water_tank = ("be nuoc" in combined_clean or "be phot" in combined_clean or 
                         ("be" in combined_clean and any(k in combined_clean for k in ["chua nuoc", "be ngam", "be noi", "be chim", "the tich", "nap day"])))
        is_well = not is_water_tank and ("gieng" in combined_clean or ("ong bi" in combined_clean and not is_water_tank))

        # Cylinder volume detection for water tanks
        if is_water_tank and qty != 0.0 and (not raw_formula or qty == 1.0):
            cyl_vol, cyl_expr = parse_cylinder_volume(f"{quy_cach} {ghi_chu} {ten}")
            if cyl_vol:
                qty = cyl_vol
                raw_formula = cyl_expr

        if raw_formula and not (is_water_tank and "3,1416" in raw_formula):
            # Check if raw_formula itself is solely a cross-section dimension (e.g. '6x18' or '6x25cm')
            # rather than a real quantity calculation
            is_single_dim = bool(re.match(r'^\s*\d+(?:[\.,]\d+)?\s*[xX*]\s*\d+(?:[\.,]\d+)?(?:\s*(?:mm|cm))?\s*$', raw_formula))
            has_dim_context = (
                any(k in remove_accents(quy_cach).lower() for k in ["tiet dien", "khung", "khoang ho", "ban"])
                or dvt_clean in ["md", "m dài", "m dai", "cai", "cái", "chiec", "chiếc", "bo", "bộ"]
            )
            if is_single_dim and has_dim_context:
                raw_formula = ""
            else:
                calc_val = try_eval_expr(raw_formula)
                # The handwritten dimension expression is the authoritative
                # quantity. Gemini may also return a stale/shifted so_luong value
                # from a neighbouring row; keeping that value silently produces
                # wrong compensation totals.
                if calc_val is None:
                    raise ValueError("Biểu thức khối lượng không hợp lệ")
                qty = calc_val

        if not qty_present and not raw_formula:
            raise ValueError("Thiếu khối lượng kiểm đếm")

        raw_stt = clean_stt(raw.get("stt"))

        # Safeguard: Do not auto-price generic administrative phrases / headers (e.g. 'Bồi thường, hỗ trợ')
        if not raw.get("sub_specs") and is_generic_non_asset(clean_ten, quy_cach):
            final_name = clean_ten or ten or "Mục bồi thường / hỗ trợ"
            if bracket_notes and bracket_notes not in final_name:
                final_name += f" {bracket_notes}"
            block = MainItemBlock(
                stt=raw_stt,
                name=final_name,
                unit=dvt or "",
                qty=qty,
                qty_expr=raw_formula,
                price=0.0,
                section="II",
                he_so=self.default_he_so_nha,
                notes=self._resolve_notes(quy_cach, ghi_chu, raw_formula)
            )
            return MatchResult(
                raw, block, 0.0,
                f"Cụm từ tiêu đề/phân loại chung ('{final_name}'), không tự động áp giá."
            )

        # 1. Check relocation equipment (Section II - Hỗ trợ di dời)
        reloc_keywords = [
            "binh nong lanh", "binh nuoc nong", "thao lap dieu hoa", "dieu hoa", "may lanh",
            "lavabo", "la va bo", "chau rua", "bon rua", "bon rua bat", "chau rua bat", "bon rua mat", "chau rua mat",
            "xi bet", "chau tieu", "xi xom", "voi sen",
            "voi rua", "thuyen tam", "bon tam", "guong soi", "quat hut", "den suoi"
        ]
        is_reloc = any(k in combined_clean for k in reloc_keywords) or (
            ("bon chua nuoc" in combined_clean or "bon nuoc" in combined_clean or "tec nuoc" in combined_clean)
            and dvt_clean in ["cai", "cái", "chiec", "chiếc", "bo", "bộ", ""]
            and "be " not in ten_clean
        ) or bool(raw.get("sub_specs") and any(k in ten_clean for k in ["ho tro di doi", "boi thuong ho tro", "di doi", "thiet bi"]))

        # 2. Section II Building & Architectural Structure Keywords
        building_keywords = [
            "nha", "cong trinh", "tuong", "mong", "hang rao", "san", "cong", "gieng",
            "be nuoc", "be phot", "be", "chuong", "kenh", "duong", "ranh", "ao",
            "khoi xay", "xay gach", "gach", "mai che", "mai", "vach", "toocxi", "tooc xi",
            "bao che", "ton", "sat", "thep", "be tong", "btct", "bt", "da hoc", "taplo",
            "tap lo", "lang vua", "trat", "kenh muong", "tru cong", "cot cong", "bac tam cap", "san nen",
            "ho ga", "ong bi", "cong ranh", "cua", "cua di", "cua so", "chenh lech", "dieu chinh",
            "lan can", "cau thang", "sat hop", "thep hop", "ong thep", "vach ngan", "op lat", "op gach",
            "lat gach", "tran go", "tran thach cao", "tran nhua", "tac mon", "binh phong", "tu bep",
            "bac cap", "tam cap", "tay vin", "chong tham", "chong nong", "quet voi", "son",
            "da granit", "granito", "cam thach", "nhom kinh", "kinh cuong luc",
            "chuong ga", "chuong heo", "chuong bo", "chuong lon", "chuong trau",
            "dap dat", "dao dat", "nen dat", "gach dat", "via he",
            "khuon", "khuon cua", "khuon ngoai", "khung bao",
            "kiot", "ki ot", "ki-ot", "ot kinh doanh", "quan ban hang",
            "khung thep", "thep ong", "thep hop", "ket cau don gian", "nha khung thep", "nha thep", "nha cong nghiep", "nha lap ghep"
        ]
        def matches_bld_keyword(kw: str, text: str) -> bool:
            if kw == "mai" and ("cay mai" in text or "mai vang" in text):
                return False
            if len(kw) <= 3:
                return bool(re.search(r'\b' + re.escape(kw) + r'\b', text))
            return kw in text

        # Aquaculture asset identifier (PL02 - VII. NUÔI TRỒNG THỦY SẢN)
        aquaculture_keywords = [
            "nuoi tham canh", "ban tham canh", "quang canh", "ca nuoc ngot", "ca man lo",
            "nuoi ca", "nuoi tom", "nuoi cua", "long be", "ngheu", "thuy san"
        ]
        is_aquaculture = (
            any(k in combined_clean for k in aquaculture_keywords)
            and not is_water_tank
            and not any(k in ten_clean for k in ["be ", "ho ga", "kenh", "muong", "cong ", "dao dat", "dap bo", "bo ao"])
        )

        # SECTION II ASSET IDENTIFIER:
        # User requirement: "Mọi tài sản ở mục II thì k đưa vào mục I nhé"
        is_section_ii_asset = not is_aquaculture and (
            is_reloc
            or is_water_tank
            or is_well
            or any(matches_bld_keyword(k, ten_clean) for k in building_keywords)
            or dvt_clean in ["md", "m dài", "m dai", "cai", "cái", "chiec", "chiếc", "bo", "bộ", "m3", "m³", "diem", "điểm"]
        )

        # 3. Land item classification (Section I)
        # Strict rule: Land items represent LAND ONLY. Any Section II asset is strictly excluded.
        land_types_regex = r'\b(odt|ont|cln|hnk|luc|luk|bhk|nkp|ntd|skc|dgt|nts|rsx|rph)\b'
        is_land_keyword = (
            any(k in ten_clean for k in [
                "dat o", "dat vuon", "dat nong nghiep", "dat trong cay", "dat lam nghiep",
                "dat rung", "dat lua", "dat tho cu", "dat phi nong nghiep", "thua dat",
                "dien tich dat", "dat sxkd", "dat thu hoi", "dat do thi", "dat nong thon",
                "dat o do thi", "dat o nong thon"
            ])
            or bool(re.search(land_types_regex, ten_clean))
            or (bool(re.search(r'\b(odt|ont)\b', ten_clean)) or bool(re.search(r'\b(odt|ont)\b', combined_clean)))
            or (
                ("thua" in combined_clean and any(k in combined_clean for k in ["to bd", "to ban do", "gcnqsd", "loai dat"]))
                and not is_section_ii_asset
            )
            or (raw.get("section") == "I" and ("dat" in ten_clean or bool(re.search(land_types_regex, ten_clean))))
        )
        is_land = not is_aquaculture and is_land_keyword and not is_section_ii_asset

        is_building = not is_aquaculture and not is_land and (
            is_section_ii_asset or
            any(k in ten_clean for k in ["kiot", "ki ot", "ki-ot", "ot kinh doanh", "nha ot", "ot ban hang", "quan ban hang", "nha khung thep", "khung thep", "thep ong", "thep hop", "nha thep", "nha cong nghiep", "nha lap ghep"]) or
            (not ten_clean.startswith("cay mai") and not ten_clean.startswith("cay canh")) and (
                any(matches_bld_keyword(k, ten_clean) for k in building_keywords) or
                dvt_clean in ["m3", "m³", "md", "m dài", "m dai"] or
                (dvt_clean in ["m2", "m²", "m2xd", "m²xd", "m2 sàn", "m² sàn", "m2san", "m²san"] and not any(k in ten_clean for k in ["rau", "lua", "hoa mau", "dua", "mia", "co", "khoai", "san", "nghe", "gung", "lac", "vung", "ngo", "bap", "dau", "dau phong"]))
            )
        )

        tree_keywords_regex = r'\b(cay|buoi|cam|dao|man|mit|chuoi|keo|tram|hoa mau|lua|rau|oi|khe|xoai|nhan|vai|tre|nua|bach dan|phi lao|sa cu|duong si|thong|cau|dua|chanh|quyt|quat|tac|hong|hong xiem|sa bo che|saboche|le|na|thanh long|sua|sen|sung|bo|sau rieng|cafe|ca phe|tieu|dieu|mia|ngo|bap|lac|vung|san|khoai|ot|gung|nghe|dong rieng|cu dau|dau do|dau phong)\b'
        is_tree = not is_aquaculture and not is_land and not is_building and not any(k in ten_clean for k in ["kiot", "ki ot", "ki-ot", "ot kinh doanh", "nha ot", "ot ban hang", "quan ban hang", "nha khung thep", "khung thep", "thep ong", "thep hop"]) and (
            any(k in dvt_clean for k in ["cay", "cây", "goc", "gốc", "chau", "chậu", "bui", "bụi"]) or
            bool(re.search(tree_keywords_regex, ten_clean))
        )

        if is_reloc:
            res = self._match_relocation_item(raw, ten, quy_cach, dvt, qty, combined_text, qty_expr=raw_formula)
        elif is_aquaculture:
            res = self._match_aquaculture_item(raw, ten, quy_cach, dvt, qty, combined_text, qty_expr=raw_formula)
        elif is_land:
            res = self._match_land_item(raw, ten, quy_cach, dvt, qty, combined_text)
        elif is_tree:
            res = self._match_tree_item(raw, ten, quy_cach, dvt, qty, combined_text, qty_expr=raw_formula)
        elif is_well:
            res = self._match_well_item(raw, ten, quy_cach, dvt, qty, combined_text)
        else:
            res = self._match_building_item(raw, ten, quy_cach, dvt, qty, combined_text, qty_expr=raw_formula)

        res_list = res if isinstance(res, list) else [res]
        scanned_asset_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(raw.get("ten_tai_san") or ten or "")).strip()
        is_generic_parent = any(k == remove_accents(scanned_asset_name).lower().strip() for k in ["ho tro di doi", "boi thuong ho tro", "di doi", "thiet bi"])
        for idx, r in enumerate(res_list):
            if r and r.block:
                b = r.block
                if b.section == "II" and not b.is_composite_tree_parent:
                    if b.raw_item and isinstance(b.raw_item, dict) and not is_generic_parent:
                        b.name = synthesize_combined_item_name(b.raw_item, scanned_asset_name, b.adjustments, raw)
                    elif scanned_asset_name and not is_generic_parent and len(res_list) == 1:
                        b.name = scanned_asset_name
                    if b.base_price is None and b.price != 0:
                        b.base_price = b.price
                if b.section == "I":
                    b.stt = ""
                elif idx == 0:
                    b.stt = raw_stt
                else:
                    b.stt = f"{raw_stt}b" if raw_stt else ""
        return res

    def _find_best_relocation_size(self, sizes: List[Dict[str, Any]], combined_clean: str) -> Optional[Dict[str, Any]]:
        best_size = None
        best_score = -1

        for s in sizes:
            s_name = s.get("name", "")
            s_clean = remove_accents(s_name).lower().replace('m³', 'm3')
            score = 0

            # Direct keyword checks
            if any(k in combined_clean for k in ["chau rua", "bon rua", "lavabo", "la va bo"]) and ("chau rua" in s_clean or "lavabo" in s_clean):
                score += 260
            elif ("dieu hoa" in combined_clean or "may lanh" in combined_clean) and "dieu hoa" in s_clean:
                text_clean_digits = combined_clean.replace('.', '').replace(',', '')
                has_btu = re.search(r'(\d+)\s*btu', text_clean_digits, re.IGNORECASE)
                btu_val = float(has_btu.group(1)) if has_btu else None
                if btu_val is not None:
                    if btu_val < 9000 and "< 9.000" in s_name:
                        score += 200
                    elif btu_val >= 9000 and (">= 9.000" in s_name or "≥ 9.000" in s_name):
                        score += 200
                else:
                    if ">= 9.000" in s_name or "≥ 9.000" in s_name:
                        score += 150
            elif ("thuyen tam" in combined_clean or "bon tam" in combined_clean) and ("thuyen tam" in s_clean or "bon tam" in s_clean):
                score += 250
            elif ("bon nuoc" in combined_clean or "bon chua nuoc" in combined_clean or "tec nuoc" in combined_clean) and ("bon" in s_clean and "tam" not in s_clean):
                text_norm = combined_clean.replace('m³', 'm3')
                if '< 3' in text_norm or '<3' in text_norm:
                    if '< 3' in s_clean or '<3' in s_clean:
                        score += 250
                elif any(k in text_norm for k in ['>= 3', '>=3', '≥ 3', '≥3']):
                    if any(k in s_clean for k in ['>= 3', '>=3', '≥ 3', '≥3']):
                        score += 250
                elif any(k in text_norm for k in ['< 1,5', '<1,5', '< 1.5', '<1.5']):
                    if any(k in s_clean for k in ['<1,5', '< 1,5', '<1.5']):
                        score += 250
                else:
                    m_lit = re.search(r'(\d+)\s*(?:l|lit|lít)\b', text_norm, re.IGNORECASE)
                    m_m3 = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*m3', text_norm, re.IGNORECASE)
                    vol_val = (float(m_lit.group(1)) / 1000.0) if m_lit else ((float(m_m3.group(1).replace(',', '.'))) if m_m3 else None)
                    if vol_val is not None:
                        if vol_val < 1.5 and ("<1,5" in s_clean or "< 1,5" in s_clean):
                            score += 200
                        elif 1.5 <= vol_val <= 3.0 and "< 3" in s_clean:
                            score += 200
                        elif vol_val > 3.0 and (">=3" in s_clean or "≥3" in s_clean or ">= 3" in s_clean or "≥ 3" in s_clean):
                            score += 200
                    else:
                        if "< 3" in s_clean:
                            score += 180
                        elif "<1,5" in s_clean:
                            score += 150
            else:
                s_words = [w for w in re.findall(r'\w+', s_clean) if len(w) >= 2 and w not in ["loai", "cac", "thiet", "bi", "dong", "cai"]]
                matched_words = sum(1 for w in s_words if w in combined_clean)
                score = matched_words * 20

            if score > best_score:
                best_score = score
                best_size = s

        if best_size is None and sizes:
            best_size = sizes[0]
        return best_size

    def _match_relocation_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str, qty_expr: str = "") -> MatchResult:
        htdd_block = MainItemBlock(name="Hỗ trợ di dời", code="HTDD", price=0.0)
        sizes, _ = self.repo.get_specific_sizes_and_adjs_for_block(htdd_block)

        sub_specs = raw.get("sub_specs")
        if sub_specs:
            raw_stt = clean_stt(raw.get("stt"))
            parent_block = MainItemBlock(
                stt=raw_stt or "HTDD",
                name="Hỗ trợ di dời",
                code="HTDD",
                unit="cái",
                qty=0.0,
                price=0.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr),
                adjustments=[]
            )
            for idx, sp in enumerate(sub_specs):
                sp_ten = str(sp.get("ten", "") or "").strip()
                sp_qc = str(sp.get("quy_cach", "") or "").strip()
                sp_expr = str(sp.get("phep_tinh", "") or "")
                raw_sp_qty = next((sp.get(key) for key in ("so_luong", "khoi_luong", "sl")
                                   if sp.get(key) is not None and str(sp.get(key)).strip() != ""), None)
                if sp_expr:
                    sp_qty = try_eval_expr(sp_expr)
                    if sp_qty is None:
                        raise ValueError("Biểu thức khối lượng thiết bị di dời không hợp lệ")
                elif raw_sp_qty is not None:
                    sp_qty = try_eval_expr(str(raw_sp_qty))
                    if sp_qty is None:
                        sp_qty = finite_number(str(raw_sp_qty).strip().replace(',', '.'), "Khối lượng thiết bị di dời")
                else:
                    sp_qty = 0.0
                sp_gc = str(sp.get("ghi_chu", "") or "")
                sp_dvt = sp.get("dvt") or dvt or "cái"
                sp_clean = remove_accents(f"{sp_ten} {sp_qc} {sp_gc}").lower()

                sz = self._find_best_relocation_size(sizes, sp_clean)
                missing_sp_qty = raw_sp_qty is None and not sp_expr
                s_price = float(sz.get("price", 0)) if sz and not missing_sp_qty else 0.0
                s_name = sz.get("name", "") if sz else sp_ten
                if missing_sp_qty:
                    s_name = f"Chưa có khối lượng: {s_name}"
                s_unit = (sz.get("unit") if sz else None) or sp_dvt

                item_name = sp_ten if sp_ten and not any(k == remove_accents(sp_ten).lower().strip() for k in ["ho tro di doi", "boi thuong ho tro", "di doi", "thiet bi"]) else s_name
                adj = AdjustmentItem(
                    name=item_name,
                    code=sz.get("code", "HTDD") if sz else "HTDD",
                    unit=s_unit,
                    qty=sp_qty,
            qty_expr=sp_expr if sp_expr else (format_expression_number(sp_qty) if raw_sp_qty is not None else ""),
                    price=s_price,
                    price_expr="",
                    he_so=1.0,
                    notes=self._resolve_notes(sp_qc, sp_gc, sp_expr),
                    item_type="Di dời"
                )
                parent_block.adjustments.append(adj)
            return MatchResult(raw, parent_block, 0.95, f"Khớp nhóm Hỗ trợ di dời: {len(parent_block.adjustments)} thiết bị")

        combined_clean = remove_accents(combined_text).lower()
        best_size = self._find_best_relocation_size(sizes, combined_clean)

        s_price = float(best_size.get("price", 0)) if best_size else 0.0
        s_name = best_size.get("name", "") if best_size else ten
        s_unit = (best_size.get("unit") if best_size else None) or dvt or "cái"
        item_name = ten.strip() if ten.strip() and not any(k == remove_accents(ten).lower().strip() for k in ["ho tro di doi", "boi thuong ho tro", "di doi", "thiet bi"]) else s_name

        adj = AdjustmentItem(
            name=item_name,
            code=best_size.get("code", "HTDD") if best_size else "HTDD",
            unit=s_unit,
            qty=qty,
            qty_expr=qty_expr if qty_expr else (format_expression_number(qty) if qty != 0 else ""),
            price=s_price,
            price_expr="",
            he_so=1.0,
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr),
            item_type="Di dời"
        )
        main_block = MainItemBlock(
            stt=clean_stt(raw.get("stt")),
            name="Hỗ trợ di dời",
            code="HTDD",
            unit="cái",
            qty=0.0,
            price=0.0,
            section="II",
            he_so=1.0,
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr),
            adjustments=[adj]
        )
        conf = 0.95 if s_price > 0 else 0.6
        explanation = f"Khớp thiết bị di dời: {s_name} ({s_price:,.0f} đ)"
        return MatchResult(raw, main_block, conf, explanation)

    def _find_best_tree_size(self, sizes: List[Dict[str, Any]], qc_text: str) -> Optional[Dict[str, Any]]:
        if not sizes:
            return None
        best_size = None
        best_size_score = -1
        best_candidates = []
        qc_clean = remove_accents(qc_text).lower()
        qc_norm = qc_clean.replace('≤', '<=').replace('≥', '>=')
        qc_core = re.sub(r'^[-\s\•\*\+]+', '', qc_clean).strip()

        num_match = re.search(r'([0-9]+([.,][0-9]+)?)\s*(cm|m|mm)?', qc_norm)
        found_num = float(num_match.group(1).replace(',', '.')) if num_match else None

        # Check presence of negative modifiers in survey text
        qc_has_not = any(neg in qc_clean for neg in ["chua", "khong"])
        m_qc_range = re.search(r'(?:>|tu|tren)\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?\s*(?:den|-|–|—|va|<=|<)\s*(?:<=|<|den|-|–|—)?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?', qc_norm)
        qc_low = float(m_qc_range.group(1).replace(',', '.')) if m_qc_range else None
        qc_high = float(m_qc_range.group(2).replace(',', '.')) if m_qc_range else None

        for s in sizes:
            s_name = s.get("name", "")
            s_clean = remove_accents(s_name).lower()
            s_norm = s_clean.replace('≤', '<=').replace('≥', '>=')
            s_core = re.sub(r'^[-\s\•\*\+]+', '', s_clean).strip()
            score = 0

            # Exact stage/size string match bonus
            if qc_core == s_core:
                score += 300

            words = [w for w in re.findall(r'\w+', qc_clean) if len(w) >= 2]
            for w in words:
                if w in ["cay", "loai"]:
                    continue
                if w in s_clean:
                    score += 10

            s_has_not = any(neg in s_clean for neg in ["chua", "khong"])

            # Stage: Fruit / Buồng / Quả
            is_qc_fruit = any(k in qc_clean for k in ["co buong", "co qua", "buong", "co trai", "cho qua", "ra qua"])
            is_s_fruit = any(k in s_clean for k in ["co buong", "co qua", "buong", "co trai", "cho qua", "ra qua"])
            if is_qc_fruit:
                if not qc_has_not:
                    if is_s_fruit and not s_has_not:
                        score += 180
                    elif s_has_not:
                        score -= 100
                else:
                    if s_has_not and is_s_fruit:
                        score += 180
                    elif not s_has_not:
                        score -= 100

            # Stage: Flower / Hoa (excluding 'hoa màu')
            is_qc_flower = any(k in qc_clean for k in ["co hoa", "ra hoa", "no hoa"]) or ("hoa" in qc_clean and "hoa mau" not in qc_clean)
            is_s_flower = any(k in s_clean for k in ["co hoa", "ra hoa", "no hoa"]) or ("hoa" in s_clean and "hoa mau" not in s_clean)
            if is_qc_flower:
                if not qc_has_not:
                    # Survey specifies "có hoa" (flowering)
                    if is_s_flower and not s_has_not:
                        score += 200
                    elif s_has_not:
                        score -= 100  # "chưa có hoa" contradicts "có hoa"
                else:
                    # Survey specifies "chưa có hoa" (not yet flowering)
                    if s_has_not and is_s_flower:
                        score += 200
                    elif not s_has_not:
                        score -= 100

            # Stage: Stable growth / Phát triển ổn định
            is_qc_growth = any(k in qc_clean for k in ["on dinh", "phat trien on dinh", "sinh truong"])
            is_s_growth = any(k in s_clean for k in ["on dinh", "phat trien on dinh", "sinh truong"])
            if is_qc_growth and is_s_growth:
                if not is_qc_flower:
                    score += 150
                else:
                    score += 50

            # Stage: Newly planted / Mới trồng
            if any(k in qc_clean for k in ["moi trong", "vua trong"]) and "moi trong" in s_clean:
                score += 200

            # Height bonuses
            if ("> 3m" in qc_clean or ">3m" in qc_clean) and ("> 3m" in s_clean or ">3m" in s_clean):
                score += 120
            if ("> 2m" in qc_clean or ">2m" in qc_clean) and ("> 2m" in s_clean or ">2m" in s_clean):
                score += 120
            if ("1m" in qc_clean and "3m" in qc_clean) and ("1m <" in s_clean or "< 3m" in s_clean):
                score += 120
            if "den 1m" in qc_clean and "den 1m" in s_clean:
                score += 120
            if ("0,5" in qc_clean or "0.5" in qc_clean) and "0,5" in s_clean:
                score += 120

            # Exact range matching when survey has a lower and upper bound (e.g. > 3cm đến <= 5cm)
            if qc_low is not None and qc_high is not None:
                m_between = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?\s*(?:<|den|-|–|—)\s*.*?(?:<=|<|den|-|–|—)\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?', s_norm)
                if m_between:
                    s_low = float(m_between.group(1).replace(',', '.'))
                    s_high = float(m_between.group(2).replace(',', '.'))
                    if abs(s_low - qc_low) < 0.1 and abs(s_high - qc_high) < 0.1:
                        score += 500

            # Diameter range bonuses
            ranges = [
                ("2", "4"), ("4", "6"), ("6", "9"),
                ("9", "15"), ("15", "20"), ("15", "25"),
                ("20", "25"), ("25", "30"),
                ("3", "5"), ("5", "10"), ("10", "15"), ("15", "20"), ("20", "25"), ("25", "30")
            ]
            for n1, n2 in ranges:
                if re.search(rf'\b{n1}\b', qc_clean) and re.search(rf'\b{n2}\b', qc_clean) and \
                   re.search(rf'\b{n1}\b', s_clean) and re.search(rf'\b{n2}\b', s_clean):
                    score += 350

            # Greater than checks
            if any(g in qc_clean for g in ["> 25", ">25", "tren 25", "tu 25"]) and ("> 25" in s_norm or "tren 25" in s_norm):
                score += 400
            if any(g in qc_clean for g in ["> 20", ">20", "tren 20", "tu 20"]) and ("> 20" in s_norm or "tren 20" in s_norm):
                score += 400
            if any(g in qc_clean for g in ["> 10", ">10", "tren 10", "tu 10"]) and ("> 10" in s_norm or "tren 10" in s_norm):
                score += 400

            # Less than / newly planted checks
            has_explicit_le = any(l in qc_norm for l in ["< 3", "<3", "<= 3", "<=3", "duoi 3", "nho hon 3", "den 3"])
            if has_explicit_le and any(k in s_norm for k in ["<= 3", "< 3", "den dk than <= 3", "den duong kinh than <= 3"]):
                score += 400

            if found_num is not None:
                # Numerical diameter range matching
                m_between = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?\s*(?:<|den|-|–|—)\s*.*?(?:<=|<|den|-|–|—)\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?', s_norm)
                m_top = re.search(r'(?:tu\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?\s*tro\s*len|[>]\s*([0-9]+(?:[.,][0-9]+)?)|tren\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|m)?\s*(?:tro\s*len|$))', s_norm)
                m_low = re.search(r'(?:<=|<|duoi|den)\s*(?:dk|duong kinh)?\s*(?:than)?\s*([0-9]+(?:[.,][0-9]+)?)', s_norm)

                if m_between:
                    low_val = float(m_between.group(1).replace(',', '.'))
                    high_val = float(m_between.group(2).replace(',', '.'))
                    if low_val < found_num <= high_val and not has_explicit_le:
                        score += 250
                elif m_top:
                    val = float((m_top.group(1) or m_top.group(2) or m_top.group(3)).replace(',', '.'))
                    if found_num >= val and not has_explicit_le:
                        score += 250
                elif m_low:
                    val = float(m_low.group(1).replace(',', '.'))
                    if found_num <= val and not any(g in qc_clean for g in ["> 20", ">20", "> 10", ">10", "> 3", ">3", "> 5", ">5", "> 2", ">2", "> 4", ">4", "> 6", ">6", "tren", "lon hon", "tu "]):
                        score += 250

                if "moi trong" in qc_clean and "moi trong" in s_clean:
                    score += 50
                if ">" in qc_clean and ">" in s_clean and str(int(found_num)) in s_clean:
                    score += 60
                if "<" in s_norm and found_num <= 3 and ("<= 3" in s_norm or "<=3" in s_norm) and not any(g in qc_clean for g in ["> 3", ">3", "tren 3"]):
                    score += 50
                elif 3 < found_num <= 5 and ("3" in s_clean and "5" in s_clean):
                    score += 50
                elif 5 < found_num <= 10 and ("5" in s_clean and "10" in s_clean):
                    score += 50
                elif found_num > 10 and "> 10cm" in s_clean:
                    score += 50
                elif found_num > 10 and "> 10cm" in s_clean:
                    score += 50

            if score > best_size_score:
                best_size_score = score
                best_size = s
                best_candidates = [s]
            elif score == best_size_score and score > 0:
                best_candidates.append(s)

        # A size is selectable only when the survey gives positive evidence and
        # that evidence identifies one catalog band unambiguously.
        if best_size_score < 100 or len(best_candidates) != 1:
            return None
        return best_size

    def _match_tree_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str, qty_expr: str = "") -> MatchResult:
        ten_clean = remove_accents(ten).lower().strip()
        qc_clean_raw = remove_accents(quy_cach).lower().strip()
        comb = f"{ten_clean} {qc_clean_raw}"

        # 1. Rau củ quả
        if "rau" in comb:
            block = MainItemBlock(
                name="Rau củ quả các loại chưa thu hoạch",
                code="VI.rau",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=10000.0,
                section="III",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Rau củ quả các loại chưa thu hoạch' (10.000 đ/m²)")

        matched_alias_display = None

        # 2. Cây cảnh trồng trong chậu
        if ("cay canh" in comb or "mai" in comb) and any(k in comb for k in ["trong chau", "chau"]):
            ten = "Đối với cây cảnh trồng trong chậu"
            matched_alias_display = raw.get("ten_tai_san")
        # 3. Cây cảnh trồng trên đất / Cây mai / Cau cảnh / Ngũ gia bì
        elif any(k in ten_clean for k in ["cay canh", "mai", "ngu gia bi", "cau canh"]) or "trong tren dat" in comb:
            num_m = re.search(r'([0-9]+)\s*cm', f"{quy_cach} {ten}")
            d_val = float(num_m.group(1)) if num_m else 0
            if d_val > 10:
                ten = "Đối với cây cảnh trồng trên đất, có đường kính > 10cm, cao > 1,5m"
            else:
                ten = "Đối với cây cảnh trồng trên đất"
            matched_alias_display = raw.get("ten_tai_san")
        # 3b. Tre, mét, trúc vs Tre lấy măng
        elif any(k in ten_clean for k in ["tre", "met", "truc"]):
            if any(k in comb for k in ["mang", "dien truc", "manh tong", "bat do", "tre tau"]):
                for it in self.repo.raw_items:
                    if "tre lấy măng" in it.get("name", "").lower():
                        ten = it.get("name")
                        matched_alias_display = "Tre điền trúc"
                        break
            else:
                for it in self.repo.raw_items:
                    if it.get("name") == "Tre, mét, trúc":
                        ten = it.get("name")
                        if "met" in ten_clean:
                            matched_alias_display = "Cây Mét"
                        elif "truc" in ten_clean:
                            matched_alias_display = "Cây Trúc"
                        else:
                            matched_alias_display = "Cây Tre"
                        break
        else:
            # 4. Alias lookup
            for alias, (target_name, target_cat, display_name) in TREE_ALIAS_MAP.items():
                if re.search(r'\b' + re.escape(alias) + r'\b', ten_clean):
                    for it in self.repo.raw_items:
                        if target_name in it.get("name", ""):
                            ten = it.get("name")
                            matched_alias_display = display_name
                            break
                    if matched_alias_display:
                        break

        search_term = ten if ten else combined_text
        matches = self.repo.search(search_term, section_filter="MỤC III (CÂY CỐI, HOA MÀU)", limit=10)
        if not matches:
            # Try searching with individual words
            matches = self.repo.search(combined_text, section_filter="MỤC III (CÂY CỐI, HOA MÀU)", limit=10)

        if not matches:
            # Fallback block with 0 price for manual review
            block = MainItemBlock(
                name=ten or "Cây trồng (Chưa khớp QĐ 46)",
                unit=dvt or "cây",
                qty=qty,
                qty_expr=qty_expr,
                price=0.0,
                section="III",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.2, "Không tìm thấy cây tương ứng trong QĐ 46")

        tree_catalog_item = matches[0]
        tree_info = self.repo.get_composite_tree_info(tree_catalog_item.get("name", ""), tree_catalog_item.get("category", ""))
        
        # Resolve specific tree sub-name if it's a composite group
        final_tree_name = tree_catalog_item.get("name", "")
        if tree_info:
            matched_opt = self.repo.match_sub_option(ten or combined_text, tree_info.get("options", []))
            if matched_opt:
                final_tree_name = matched_opt

        # Fetch available sizes
        temp_block = MainItemBlock(
            name=final_tree_name,
            code=tree_catalog_item.get("code", ""),
            unit=dvt or "cây",
            section="III",
            raw_item=tree_catalog_item
        )
        sizes, _ = self.repo.get_specific_sizes_and_adjs_for_block(temp_block)

        # Construct hierarchical tree block
        if matched_alias_display:
            final_tree_name = matched_alias_display

        # If item has multiple diameter/stage sub-specifications
        sub_specs = raw.get("sub_specs")
        if sub_specs:
            parent_block = MainItemBlock(
                stt=clean_stt(raw.get("stt")),
                name=final_tree_name,
                unit=dvt or "cây",
                qty=0.0,
                price=0.0,
                section="III",
                he_so=1.0,
                code=tree_catalog_item.get("code", ""),
                raw_item=tree_catalog_item,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            for sp in sub_specs:
                sp_qc = sp.get("quy_cach", "")
                sp_ten = sp.get("ten", "")
                raw_sp_qty = next((sp.get(k) for k in ("so_luong", "khoi_luong", "sl")
                                   if sp.get(k) is not None and str(sp.get(k)).strip() != ""), None)
                sp_expr = str(sp.get("phep_tinh", "") or "")
                if sp_expr:
                    sp_qty = try_eval_expr(sp_expr)
                    if sp_qty is None:
                        raise ValueError("Biểu thức khối lượng quy cách cây không hợp lệ")
                elif raw_sp_qty is None:
                    sp_qty = 0.0
                else:
                    sp_qty = try_eval_expr(str(raw_sp_qty))
                    if sp_qty is None:
                        sp_qty = finite_number(str(raw_sp_qty).strip().replace(',', '.'), "Khối lượng quy cách cây")
                sp_gc = str(sp.get("ghi_chu", "") or "")
                sp_dvt = sp.get("dvt") or dvt or "cây"

                sp_size = self._find_best_tree_size(sizes, f"{sp_ten} {sp_qc} {sp_gc}")
                if raw_sp_qty is None and not sp_expr:
                    parent_block.adjustments.append(AdjustmentItem(
                        name=f"Chưa có khối lượng: {sp_qc or sp_ten or final_tree_name}",
                        unit=sp_dvt,
                        qty=0.0,
                        price=0.0,
                        notes=self._resolve_notes(sp_qc, sp_gc, sp_expr),
                        item_type="Quy cách cây"
                    ))
                elif sp_size:
                    s_price = float(sp_size.get("price", 0))
                    s_name = sp_size.get("name", "")
                    s_unit = sp_size.get("unit") or sp_dvt
                    adj = AdjustmentItem(
                        name=s_name,
                        code=sp_size.get("code", ""),
                        unit=s_unit,
                        qty=sp_qty,
                        qty_expr=sp_expr,
                        price=s_price,
                        scope=sp_size.get("scope", ""),
                        notes=self._resolve_notes(sp_qc, sp_gc, sp_expr),
                        item_type="Quy cách cây"
                    )
                    parent_block.adjustments.append(adj)
                elif not sizes and float(tree_catalog_item.get("price", 0)) > 0:
                    s_price = float(tree_catalog_item.get("price", 0))
                    s_name = sp_qc or sp_ten or final_tree_name
                    s_unit = sp_dvt or tree_catalog_item.get("unit") or "m²"
                    adj = AdjustmentItem(
                        name=s_name,
                        code=tree_catalog_item.get("code", ""),
                        unit=s_unit,
                        qty=sp_qty,
                        qty_expr=sp_expr,
                        price=s_price,
                        scope=tree_catalog_item.get("scope", ""),
                        notes=self._resolve_notes(sp_qc, sp_gc, sp_expr),
                        item_type="Quy cách cây"
                    )
                    parent_block.adjustments.append(adj)
                else:
                    parent_block.adjustments.append(AdjustmentItem(
                        name=f"Chưa xác định quy cách: {sp_qc or sp_ten or final_tree_name}",
                        unit=sp_dvt,
                        qty=sp_qty,
                        qty_expr=sp_expr,
                        price=0.0,
                        notes=self._resolve_notes(sp_qc, sp_gc, sp_expr),
                        item_type="Quy cách cây"
                    ))

            unresolved_specs = [a for a in parent_block.adjustments if a.price <= 0]
            explanation = f"Khớp cây '{final_tree_name}' ({len(parent_block.adjustments)} loại quy cách/đường kính)"
            if unresolved_specs:
                explanation += f" • {len(unresolved_specs)} quy cách chưa đủ căn cứ áp đơn giá"
            return MatchResult(raw, parent_block, 0.25 if unresolved_specs else 0.95, explanation)

        # Smart size matching for single spec
        best_size = self._find_best_tree_size(sizes, f"{quy_cach} {ten}")

        parent_block = MainItemBlock(
            stt=clean_stt(raw.get("stt")),
            name=final_tree_name,
            unit=dvt or "cây",
            qty=qty,
            qty_expr=qty_expr,
            price=0.0,
            section="III",
            he_so=1.0,
            code=tree_catalog_item.get("code", ""),
            raw_item=tree_catalog_item,
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
        )

        explanation = f"Khớp cây '{final_tree_name}'"
        if best_size:
            s_price = float(best_size.get("price", 0))
            s_name = best_size.get("name", "")
            s_unit = best_size.get("unit") or dvt or "cây"
            adj_size = AdjustmentItem(
                name=s_name,
                code=best_size.get("code", ""),
                unit=s_unit,
                qty=qty,
                qty_expr=qty_expr,
                price=s_price,
                scope=best_size.get("scope", ""),
                item_type="Quy cách cây"
            )
            parent_block.adjustments.append(adj_size)
            explanation += f" • Quy cách: {s_name} ({format_currency(s_price)})"
            conf = 0.95
        elif not sizes and float(tree_catalog_item.get("price", 0)) > 0:
            catalog_price = float(tree_catalog_item.get("price", 0))
            catalog_unit = tree_catalog_item.get("unit") or dvt or "m²"
            parent_block.price = catalog_price
            parent_block.qty = qty
            parent_block.qty_expr = qty_expr
            parent_block.unit = catalog_unit
            explanation = f"Khớp cây trồng/hoa màu '{final_tree_name}' ({format_currency(catalog_price)}/{catalog_unit})"
            conf = 0.95
        else:
            parent_block.adjustments.append(AdjustmentItem(
                name=f"Chưa xác định quy cách: {quy_cach or ten or final_tree_name}",
                unit=dvt or "cây",
                qty=qty,
                qty_expr=qty_expr,
                price=0.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr),
                item_type="Quy cách cây"
            ))
            explanation += " • Chưa đủ căn cứ xác định dải quy cách; cần duyệt đơn giá thủ công"
            conf = 0.25

        return MatchResult(raw, parent_block, conf, explanation)

    def _find_aquaculture_item_and_size(self, ten_text: str, qc_text: str, dvt_text: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        comb = f"{remove_accents(ten_text)} {remove_accents(qc_text)}".lower()

        # 1. Determine target main item in PL02 - VII. NUÔI TRỒNG THỦY SẢN
        target_name_kw = None

        if "ca nuoc ngot" in comb:
            if any(k in comb for k in ["ban tham canh", "ban-tham canh"]):
                target_name_kw = "Nuôi bán thâm canh cá nước ngọt"
            elif any(k in comb for k in ["quang canh", "quang canh cai tien"]):
                target_name_kw = "Nuôi quảng canh cải tiến cá nước ngọt"
            else: # "tham canh" or default
                target_name_kw = "Nuôi thâm canh cá nước ngọt"
        elif "ca man lo" in comb:
            if any(k in comb for k in ["ban tham canh", "ban-tham canh"]):
                target_name_kw = "Nuôi bán thâm canh cá mặn lợ"
            else:
                target_name_kw = "Nuôi thâm canh cá mặn lợ"
        elif "long be" in comb or "ca long" in comb:
            if "nuoc ngot" in comb:
                target_name_kw = "Cá nuôi lồng bè nước ngọt"
            else:
                target_name_kw = "Cá nuôi lồng bè mặn lợ"
        elif "tom the" in comb or "the chan trang" in comb:
            if "cat" in comb:
                target_name_kw = "Nuôi thâm canh trên cát (mật độ ≥ 100 con/m²)"
            elif "ao dat" in comb:
                target_name_kw = "Nuôi thâm canh trong ao đất (mật độ ≥ 60 con/m²)"
            elif "ban tham canh" in comb:
                target_name_kw = "Nuôi bán thâm canh (mật độ 20 – dưới 60 con/m²)"
            elif "quang canh" in comb:
                target_name_kw = "Nuôi quảng canh cải tiến (mật độ dưới 20 con/m²)"
            else:
                target_name_kw = "Nuôi thâm canh trên cát (mật độ ≥ 100 con/m²)"
        elif "tom su" in comb:
            if "ban tham canh" in comb:
                target_name_kw = "Nuôi bán thâm canh (mật độ 10-24 con/m²)"
            elif "quang canh" in comb:
                target_name_kw = "Nuôi quảng canh cải tiến (mật độ dưới 10 con/m²)"
            else:
                target_name_kw = "Nuôi thâm canh (mật độ ≥ 25 con/m²)"
        elif "tom" in comb:
            if "cat" in comb:
                target_name_kw = "Nuôi thâm canh trên cát (mật độ ≥ 100 con/m²)"
            elif "ao dat" in comb:
                target_name_kw = "Nuôi thâm canh trong ao đất (mật độ ≥ 60 con/m²)"
            elif "ban tham canh" in comb:
                target_name_kw = "Nuôi bán thâm canh (mật độ 20 – dưới 60 con/m²)"
            elif "quang canh" in comb:
                target_name_kw = "Nuôi quảng canh cải tiến (mật độ dưới 20 con/m²)"
            else:
                target_name_kw = "Nuôi thâm canh trong ao đất (mật độ ≥ 60 con/m²)"
        elif "cua" in comb or "xen ghep" in comb:
            target_name_kw = "Nuôi cua hoặc nuôi xen ghép (tôm-cá, tôm-cua- cá,…)"
        elif "ngheu" in comb:
            target_name_kw = "Nghêu nuôi bãi triều ven biển (nhuyễn thể) mật độ 3 tấn giống/ha (kích cỡ giống 1.000 con/kg)"
        else:
            # Default if user just says "Nuôi thâm canh" or "Nuôi cá"
            if "ban tham canh" in comb:
                target_name_kw = "Nuôi bán thâm canh cá nước ngọt"
            elif "quang canh" in comb:
                target_name_kw = "Nuôi quảng canh cải tiến cá nước ngọt"
            else:
                target_name_kw = "Nuôi thâm canh cá nước ngọt"

        cat_item = None
        for it in self.repo.raw_items:
            if "THỦY SẢN" in it.get("category", ""):
                if target_name_kw and target_name_kw.lower() in it.get("name", "").lower():
                    cat_item = it
                    break

        if not cat_item and target_name_kw:
            matches = self.repo.search(target_name_kw, limit=5)
            if matches:
                cat_item = matches[0]

        if not cat_item:
            return None, None

        # 2. Get sizes for this main item
        temp_block = MainItemBlock(name=cat_item["name"], raw_item=cat_item)
        sizes, _ = self.repo.get_specific_sizes_and_adjs_for_block(temp_block)
        if not sizes:
            sizes = cat_item.get("specific_sizes") or []

        # 3. Find best size based on harvest/duration keywords
        best_size = None
        if any(k in comb for k in ["thu hoach", "> 150", ">150", "tren 150", "> 120", ">120", "tren 120", "> 90", ">90", "tren 90", ">= 12 thang", ">=12 thang"]):
            for s in sizes:
                s_clean = remove_accents(s.get("name", "")).lower()
                if "thu hoach" in s_clean or ">" in s_clean or "tren" in s_clean:
                    best_size = s
                    break
        elif any(k in comb for k in ["91", "150", "90 - 150", "91 - 150", "90 ngay -150 ngay"]):
            for s in sizes:
                s_clean = remove_accents(s.get("name", "")).lower()
                if "91" in s_clean or "150" in s_clean or "90" in s_clean:
                    best_size = s
                    break
        elif any(k in comb for k in ["30 - 90", "30-90", "30 - 60", "61 -90", "61 - 90"]):
            for s in sizes:
                s_clean = remove_accents(s.get("name", "")).lower()
                if "30" in s_clean or "61" in s_clean or "60" in s_clean:
                    best_size = s
                    break
        elif any(k in comb for k in ["duoi 30", "< 30", "<30", "duoi 90", "< 90", "<90", "< 12"]):
            for s in sizes:
                s_clean = remove_accents(s.get("name", "")).lower()
                if "duoi" in s_clean or "<" in s_clean:
                    best_size = s
                    break

        if not best_size and sizes:
            best_size = sizes[0]

        return cat_item, best_size

    def _match_aquaculture_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str, qty_expr: str = "") -> MatchResult:
        cat_item, best_size = self._find_aquaculture_item_and_size(ten, quy_cach, dvt)

        if not cat_item:
            block = MainItemBlock(
                stt=clean_stt(raw.get("stt")),
                name=ten or "Thủy sản nuôi trồng (Chưa khớp QĐ 46)",
                unit=dvt or "m²",
                qty=qty,
                qty_expr=qty_expr,
                price=0.0,
                section=raw.get("section", "II"),
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.2, "Không tìm thấy mục nuôi trồng thủy sản tương ứng trong QĐ 46")

        final_name = cat_item["name"]
        final_unit = cat_item.get("unit") or dvt or "m²"

        parent_block = MainItemBlock(
            stt=clean_stt(raw.get("stt")),
            name=final_name,
            code=cat_item.get("code", ""),
            unit=final_unit,
            qty=0.0,
            price=0.0,
            section=raw.get("section", "II"),
            he_so=1.0,
            raw_item=cat_item,
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
        )

        explanation = f"Khớp thủy sản '{final_name}'"
        if best_size:
            s_price = float(best_size.get("price", 0))
            s_name = best_size.get("name", "")
            s_unit = best_size.get("unit") or final_unit
            adj_size = AdjustmentItem(
                name=s_name,
                code=best_size.get("code", ""),
                unit=s_unit,
                qty=qty,
                qty_expr=qty_expr,
                price=s_price,
                scope=best_size.get("scope", ""),
                item_type="Quy cách"
            )
            parent_block.adjustments.append(adj_size)
            explanation += f" • Quy cách: {s_name} ({format_currency(s_price)})"
            conf = 0.95
        else:
            conf = 0.6

        return MatchResult(raw, parent_block, conf, explanation)

    def _match_well_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str) -> Union[MatchResult, List[MatchResult]]:
        combined_clean = remove_accents(combined_text).lower()
        ten_clean = remove_accents(ten).lower()
        dvt_clean = remove_accents(dvt).lower().strip()

        # 1. Giếng khoan
        if any(k in combined_clean for k in ["gieng khoan", "khoan gieng"]):
            cat_item = None
            for it in self.repo.main_items:
                if "Giếng khoan" in it.get("name", ""):
                    cat_item = it
                    break
            name_gk = cat_item.get("name", "Giếng khoan sâu ≤ 25m: Đất cấp 1") if cat_item else "Giếng khoan sâu ≤ 25m: Đất cấp 1"
            price_gk = float(cat_item.get("price", 4600000.0)) if cat_item else 4600000.0
            block = MainItemBlock(
                name=name_gk,
                code="14.2",
                unit="cái",
                qty=qty,
                price=price_gk,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), "")
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Giếng khoan' (QĐ 46 Mục 14.2)")

        # 1.5. Ống giếng bê tông (Mục 23) độc lập (không phải công tác đào đất giếng)
        is_only_pipe = (
            ("ong gieng" in ten_clean or "ong bi" in ten_clean or 
             ("san xuat" in ten_clean and "lap dat" in ten_clean))
            and "dao" not in ten_clean
        ) or (dvt_clean in ["md", "m", "m dai"] and "dao" not in ten_clean and "gieng" in ten_clean)

        if is_only_pipe:
            d_val, h_val, d_str, h_str = parse_well_dimensions(f"{quy_cach} {raw.get('ghi_chu', '')} {ten}")
            pipe_qty = qty
            pipe_qty_str = format_expression_number(pipe_qty)

            if any(k in combined_clean for k in ["mac 200", "mác 200", "mai 200"]):
                if any(k in combined_clean for k in [">1m", "> 1m", "d > 1", "d>1"]):
                    pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D >1m"
                    pipe_price = 1058000.0
                else:
                    pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D từ 0,7-1m"
                    pipe_price = 948000.0
            elif d_val <= 0.65:
                pipe_name = "Ống giếng bê tong ĐK 600 thành BT dày 50-70, mác 150"
                pipe_price = 280000.0
            elif d_val <= 0.75:
                pipe_name = "Ống giếng bê tong ĐK 700 thành BT dày 50-70, mác 150"
                pipe_price = 310000.0
            elif d_val <= 0.85:
                pipe_name = "Ống giếng bê tông ĐK 800 thành BT dày 60-70 , mác 150"
                pipe_price = 355000.0
            elif d_val <= 1.0:
                pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D từ 0,7-1m"
                pipe_price = 948000.0
            else:
                pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D >1m"
                pipe_price = 1058000.0

            block_ong = MainItemBlock(
                name=pipe_name,
                code="23",
                unit="md",
                qty=float(pipe_qty),
                qty_expr=f"{pipe_qty_str} md",
                price=pipe_price,
                he_so=self.default_he_so_nha,
                he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
                section="II",
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), f"{pipe_qty_str} md")
            )
            return MatchResult(
                raw_item=raw,
                block=block_ong,
                confidence=0.95,
                explanation="Khớp 'Ống giếng bê tông md' (QĐ 46 Mục 23)"
            )

        # 2. Giếng đào (Excavated Well)
        d_val, h_val, d_str, h_str = parse_well_dimensions(f"{quy_cach} {raw.get('ghi_chu', '')} {ten}")
        if qty > 1.0 and (h_val == 5.0 and "5" not in quy_cach and "5" not in raw.get('ghi_chu', '')):
            h_val = qty
            h_str = format_expression_number(h_val)

        is_ong_bi = any(k in combined_clean for k in ["ong bi", "ong be tong", "be tong"]) or bool(re.search(r'\bbi\b', combined_clean))
        is_ghep_da = any(k in combined_clean for k in ["ghep da", "xep da", "da hoc", "da che", "xay da"]) or bool(re.search(r'\bda\b', combined_clean))

        # Diameter for excavation volume according to QĐ 46 Mục 14.1:
        # - Giếng đất: D_đào = D_miệng
        # - Giếng ghép đá: D_đào = D_miệng + 0.8m
        # - Giếng ống bi: D_đào = D_miệng + 0.2m
        if is_ong_bi:
            d_dao = round(d_val + 0.2, 2)
            d_dao_str = f"{d_dao:.1f}".replace('.', ',') if d_dao == int(d_dao) else f"{d_dao:g}".replace('.', ',')
            note_dao = f"ĐK miệng {d_str}m (+20cm ống bi) = {d_dao_str}m; sâu {h_str}m"
        elif is_ghep_da:
            d_dao = round(d_val + 0.8, 2)
            d_dao_str = f"{d_dao:.1f}".replace('.', ',') if d_dao == int(d_dao) else f"{d_dao:g}".replace('.', ',')
            note_dao = f"ĐK miệng {d_str}m (+80cm ghép đá) = {d_dao_str}m; sâu {h_str}m"
        else:
            d_dao = round(d_val, 2)
            d_dao_str = f"{d_dao:.1f}".replace('.', ',') if d_dao == int(d_dao) else f"{d_dao:g}".replace('.', ',')
            note_dao = f"ĐK miệng thực tế {d_str}m; sâu {h_str}m"

        r_dao = d_dao / 2.0
        v_dao = 3.14159265 * (r_dao ** 2) * h_val
        qty_expr_dao = f"3,1416 x ({d_dao_str}/2)² x {h_str}"

        # Depth adjustment coefficient K according to QĐ 46 Mục 14.1:
        # <= 3m: K=1
        # <= 6m: K=1,45
        # <= 9m: K=1,8
        # > 9m: K=2,25
        if h_val <= 3.0:
            k_val = 1.0
            k_name = "Mức sâu nhất của giếng ≤3m: K=1"
        elif h_val <= 6.0:
            k_val = 1.45
            k_name = "Mức sâu nhất của giếng ≤6m: K=1,45"
        elif h_val <= 9.0:
            k_val = 1.80
            k_name = "Mức sâu nhất của giếng ≤9m: K=1,8"
        else:
            k_val = 2.25
            k_name = "Mức sâu nhất của giếng >9m: K=2,25"

        k_str = format_expression_number(k_val)
        base_price_dao = 500000.0
        hs_dao = self.default_he_so_nha
        hs_dao_expr = format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else ""
        diff_price_dao = rounded_vnd(base_price_dao * (k_val - 1.0))
        price_expr_dao = f"500.000*{k_str}" if k_val != 1.0 else ""

        # Item 1: Excavation volume block (Mục 14.1)
        cat_dao_name = "Giếng đào (phần ống giếng và xây gạch, ghép đá tính riêng)"
        block_dao = MainItemBlock(
            name=cat_dao_name,
            code="14.1",
            unit="m³",
            qty=v_dao,
            qty_expr=qty_expr_dao,
            price=base_price_dao,
            price_expr=price_expr_dao,
            base_price=base_price_dao,
            he_so=hs_dao,
            he_so_expr=hs_dao_expr,
            section="II",
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr_dao)
        )
        if k_val != 1.0:
            block_dao.adjustments.append(AdjustmentItem(
                name=k_name,
                code="14.1",
                unit="m³",
                qty=v_dao,
                price=float(diff_price_dao),
                price_expr=f"500.000*{format_expression_number(k_val - 1.0)}",
                he_so=hs_dao,
                he_so_expr=hs_dao_expr,
                scope="14.1",
                item_type="Điều chỉnh"
            ))


        raw_stt = str(raw.get("stt", ""))
        raw_dao = dict(raw)
        has_separate_pipe = (dvt_clean in ["m3", "m³"])
        raw_dao["ten_tai_san"] = ten if has_separate_pipe else f"{ten} (Đào đất giếng)"
        raw_dao["dvt"] = "m³"
        raw_dao["so_luong"] = v_dao
        raw_dao["phep_tinh"] = qty_expr_dao
        raw_dao["stt"] = raw_stt

        res_dao = MatchResult(
            raw_item=raw_dao,
            block=block_dao,
            confidence=0.95,
            explanation=f"Khớp 'Giếng đào m³' (QĐ 46 Mục 14.1, K={k_str}) • {note_dao}"
        )

        # If it is giếng ống bi and unit is NOT m3, create Item 2: Ống bi bê tông (Mục 23)
        if is_ong_bi and not has_separate_pipe:
            if d_val <= 0.65:
                pipe_name = "Ống giếng bê tong ĐK 600 thành BT dày 50-70, mác 150"
                pipe_price = 280000.0
            elif d_val <= 0.75:
                pipe_name = "Ống giếng bê tong ĐK 700 thành BT dày 50-70, mác 150"
                pipe_price = 310000.0
            elif d_val <= 0.85:
                pipe_name = "Ống giếng bê tông ĐK 800 thành BT dày 60-70 , mác 150"
                pipe_price = 355000.0
            elif d_val <= 1.0:
                pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D từ 0,7-1m"
                pipe_price = 948000.0
            else:
                pipe_name = "Sản xuất và lắp đặt ống giếng BT mác 200 không cốt thép D >1m"
                pipe_price = 1058000.0

            block_ong = MainItemBlock(
                name=pipe_name,
                code="23",
                unit="md",
                qty=float(h_val),
                qty_expr=f"{h_str} md",
                price=pipe_price,
                he_so=self.default_he_so_nha,
                he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
                section="II",
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), f"{h_str} md")
            )

            raw_ong = dict(raw)
            raw_ong["ten_tai_san"] = f"{ten} (Ống bi bê tông)"
            raw_ong["dvt"] = "md"
            raw_ong["so_luong"] = float(h_val)
            raw_ong["phep_tinh"] = f"{h_str} md"
            raw_ong["stt"] = f"{raw_stt}b" if raw_stt else ""

            res_ong = MatchResult(
                raw_item=raw_ong,
                block=block_ong,
                confidence=0.95,
                explanation="Khớp 'Ống giếng bê tông md' (QĐ 46 Mục 23)"
            )

            return [res_dao, res_ong]

        elif is_ghep_da and not has_separate_pipe:
            r_ngoai = d_dao / 2.0
            r_trong = d_val / 2.0
            v_da = 3.14159265 * (r_ngoai ** 2 - r_trong ** 2) * h_val
            qty_expr_da = f"3,1416 x (({d_dao_str}/2)² - ({d_str}/2)²) x {h_str}"

            block_da = MainItemBlock(
                name="Xếp đá khan thành giếng",
                code="14.3",
                unit="m³",
                qty=v_da,
                qty_expr=qty_expr_da,
                price=800000.0,
                he_so=1.0,
                he_so_expr="1,0",
                section="II",
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr_da)
            )

            raw_da = dict(raw)
            raw_da["ten_tai_san"] = f"{ten} (Xếp đá thành giếng)"
            raw_da["dvt"] = "m³"
            raw_da["so_luong"] = v_da
            raw_da["phep_tinh"] = qty_expr_da
            raw_da["stt"] = f"{raw_stt}b" if raw_stt else ""

            res_da = MatchResult(
                raw_item=raw_da,
                block=block_da,
                confidence=0.95,
                explanation="Khớp 'Xếp đá khan thành giếng' (QĐ 46 Mục 14.3)"
            )
            return [res_dao, res_da]

        return [res_dao]

    def _match_building_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str, qty_expr: str = "") -> MatchResult:
        clean_ten, bracket_notes = extract_bracket_notes(ten)
        clean_quy_cach = quy_cach
        all_brackets = bracket_notes

        combined_clean = remove_accents(f"{clean_ten} {clean_quy_cach} {all_brackets}").lower()
        ten_clean = remove_accents(clean_ten).lower()
        qc_clean = remove_accents(f"{clean_quy_cach} {all_brackets} {raw.get('ghi_chu', '')}").lower()
        dvt_clean = remove_accents(dvt).lower().strip()
        is_unpainted = bool(re.search(r'\b(?:chua|khong|ko)\s*(?:bao\s*gom|tinh)?\s*(?:co\s+)?(?:phun|quet|ba|tinh)?\s*son\b', combined_clean))

        cat_item = None
        matched_adjs = []
        explanation = ""
        matched_he_so = None
        main_item_k = None

        # =========================================================================
        # NGUYÊN TẮC 3: GUARDRAILS PHỦ ĐỊNH (EXCLUSION LISTS)
        # Bất kỳ luật nào quét từ khóa chung ("thép hộp", "inox", "bê tông", "khối xây")
        # đều gắn danh sách cấm phòng ngừa xung đột triệt để.
        # =========================================================================
        EXCLUDE_FOR_STEEL_FENCE = [
            "b40", "luoi b40", "thep gai", "day thep gai", "chang thep gai",
            "mai che", "mai ton", "canh cong", "cua cong", "cong", "cua", "cua di", "cua so",
            "lan can", "cau thang", "gian bau bi", "chuong", "nha tam", "ve sinh", "bao che"
        ]
        EXCLUDE_FOR_GENERIC_STEEL = [
            "hang rao", "tuong rao", "bo rao", "canh cong", "cot cong", "cua cong",
            "mai che", "mai ton", "mai ngoi", "cua", "song cua", "lan can",
            "bao che", "tran", "vach", "b40", "thep gai", "chuong", "ve sinh", "nha tam"
        ]
        EXCLUDE_FOR_GENERIC_MASONRY = [
            "hang rao", "tuong rao", "cot cong", "cong xay", "tru cong", "mai che",
            "cau thang", "cong trinh lien ke", "nha lien ke", "ho ga", "ranh", "muong",
            "be nuoc", "be phot", "be tu hoai", "kiot", "ki ot", "ki-ot", "ot ", "ve sinh",
            "cong trinh ve sinh", "b40", "thep gai", "canh cong", "cua cong", "nha tam"
        ]
        EXCLUDE_FOR_GENERIC_CONCRETE = [
            "nha o", "nha 1 tang", "nha 2 tang", "nha 3 tang", "nha 4 tang", "nha 5 tang",
            "nha tang", "nha cap 4", "biet thu", "be nuoc", "be phot", "ong bi", "san nen",
            "gach vo", "tru cong", "cot cong", "hang rao", "mai che", "nhom iv", "nhom 4",
            "chuong", "chuong trai", "chan nuoi", "b40", "thep gai", "canh cong", "cua cong",
            "ve sinh", "nha tam", "san", "mat duong"
        ]

        # =========================================================================
        # NGUYÊN TẮC 1: TÁCH TẦNG NGỮ NGHĨA (SEMANTIC HIERARCHY)
        # Tên tài sản (ten_clean) quyết định Nhóm danh mục chính.
        # Quy cách kích thước (qc_clean) CHỈ dùng để:
        #  - Chọn nhánh con trong nhóm (ví dụ cọc BTCT, cọc thép, hay khung thép hộp 10.10)
        #  - Bóc tách các dòng tăng/giảm điều chỉnh
        # =========================================================================

        # 1. Nhóm Hàng rào lưới B40 (QĐ 46 Mục 10.8 - 10.11, 10.3)
        # Tên tài sản có B40 hoặc lưới B40 -> 100% KHÔNG ĐƯỢC PHÉP THOÁT RA KHỎI KHỐI MỤC 10.8 - 10.11
        is_b40_fence = (
            ("b40" in ten_clean or "luoi b40" in ten_clean or (
                "b40" in combined_clean and any(k in ten_clean for k in ["hang rao", "tuong rao", "bo rao", "rao", "roa"])
            ))
            and not any(k in ten_clean for k in ["canh cong", "cua cong", "khung canh", "dai canh", "bao che", "gian bau bi", "gian", "vach", "long"])
        )

        # 2. Nhóm Hàng rào dây thép gai (QĐ 46 Mục 10.16 - 10.20)
        # Tên tài sản có thép gai, dây thép gai -> 100% KHÔNG THOÁT RA KHỎI MỤC 10.16 - 10.20
        is_barbed_wire_fence = (
            any(k in ten_clean for k in ["thep gai", "day thep gai", "chang thep gai", "chang day thep gai"])
            or (
                any(k in combined_clean for k in ["thep gai", "day thep gai", "chang thep gai"])
                and any(k in ten_clean for k in ["hang rao", "tuong rao", "bo rao", "rao", "roa"])
            )
        ) and not any(k in ten_clean for k in ["canh cong", "cua cong", "bao che"])

        # 3. Nhóm Cột cổng / Trụ cổng (QĐ 46 Mục 7.1)
        is_cot_cong = (
            any(k in ten_clean for k in ["cot cong", "tru cong", "cong xay"])
            or ("cot" in ten_clean and "cong" in ten_clean and not any(k in ten_clean for k in ["canh cong", "khung canh", "dai canh", "cua cong"]))
            or (any(k in combined_clean for k in ["cot cong", "tru cong"]) and not any(k in ten_clean for k in ["canh cong", "cua cong", "khung canh", "dai canh", "hang rao", "tuong rao"]))
        ) and not any(k in ten_clean for k in ["canh cong", "dai canh cong", "khung canh cong", "cua cong"])

        # 4. Nhóm Cánh cổng các loại (QĐ 46 Mục 7.3: 7.3.1 - 7.3.9)
        is_canh_cong = (
            any(k in ten_clean for k in ["canh cong", "dai canh cong", "khung canh cong", "cong sat", "cong thep", "cong inox", "cong ma"])
            or ("cong" in ten_clean and any(k in ten_clean for k in ["sat", "thep", "inox", "b40", "hop"]))
            or (ten_clean == "cong" or (ten_clean.startswith("cong ") and not any(k in ten_clean for k in ["cot cong", "tru cong", "cong trinh", "cong ranh", "cong thoat nuoc", "cong vien", "cong chuc"])))
            or (any(k in combined_clean for k in ["canh cong", "dai canh cong", "khung canh cong"]) and not is_cot_cong)
            or (("canh cua" in ten_clean or "cua cong" in ten_clean) and "cong" in combined_clean)
        ) and not is_cot_cong

        # 5. Nhóm Mái che các loại (QĐ 46 Mục 5: 5.1 - 5.8, 5.diem)
        is_diem_mai = (
            "diem mai che" in ten_clean or "diem mai" in ten_clean or "lam diem mai" in ten_clean
            or (("diem mai che" in combined_clean or "diem mai" in combined_clean) and not any(k in ten_clean for k in ["mai che", "mai ton", "mai ngoi", "mai bat"]))
        )
        is_mai_che = not is_diem_mai and (
            any(k in ten_clean for k in ["mai che", "mai vom", "mai hien", "mai che nang", "mai che mua", "mai ton che", "mai lup"])
            or (ten_clean.startswith("mai ") and not any(k in ten_clean for k in ["nha ", "cong trinh", "cay mai", "mai ngoi nha", "mai ton nha", "mai bang", "mai nha"]))
            or ("mai che" in combined_clean and not any(k in ten_clean for k in ["nha ", "chuong ", "kiot", "ot "]))
        )

        # 6. Sân / Mặt đường bê tông (QĐ 46 Mục 24)
        is_yard_or_road = any(k in ten_clean for k in ["san", "mat duong", "duong be tong", "via he", "via-he"])

        # 7. Bể nước / Bể phốt / Bể chứa (QĐ 46 Mục 28)
        is_water_tank = not is_yard_or_road and not is_cot_cong and (
            any(k in combined_clean for k in ["be nuoc", "be phot", "be chua", "be tu hoai", "be ngam", "be noi", "be chim", "be loc", "be bi"]) or
            (bool(re.search(r'\bbe(?!\s*tong)\b', combined_clean)) and any(k in combined_clean for k in ["ong be tong", "ong bi", "chua nuoc", "the tich", "nap day"]))
        )

        # 8. Nhóm Móng hàng rào / Móng tường rào (QĐ 46 Mục 10.4)
        is_mong_hang_rao = (
            any(k in ten_clean for k in ["mong tuong rao", "mong hang rao", "mong bo rao", "mong rao"])
            or ("mong" in ten_clean and any(k in ten_clean for k in ["hang rao", "tuong rao", "bo rao"]))
            or (any(k in combined_clean for k in ["mong tuong rao", "mong hang rao"]) and "da hoc" in combined_clean)
        )

        # 9. Nhóm Thân hàng rào xây gạch / tường đốc (QĐ 46 Mục 10.1)
        is_than_hang_rao = not is_b40_fence and not is_barbed_wire_fence and not is_mong_hang_rao and (
            any(k in ten_clean for k in ["than hang rao", "than tuong rao", "than bo rao"])
            or (
                any(k in ten_clean for k in ["tuong rao", "hang rao", "bo rao", "tuong bao"])
                and not any(k in ten_clean for k in ["b40", "thep gai", "thep hop", "thep vuong", "thep tron", "inox", "sat", "song sat", "mong", "canh cong"])
                and not any(k in qc_clean for k in ["b40", "thep gai", "chan song", "song sat", "thep hop", "inox"])
            )
            or (
                ("đốc" in ten.lower() or any(w == "doc" for w in ten_clean.split()))
                and not any(k in ten_clean for k in ["doc lap", "doc duong", "do doc"])
            )
        )

        # 10. Nhóm Hàng rào kim loại chấn song sắt thép / inox (QĐ 46 Mục 10.5, 10.6, 10.7) - LUẬT TỔNG QUÁT CỦA HÀNG RÀO KIM LOẠI
        is_hang_rao_kim_loai = not is_b40_fence and not is_barbed_wire_fence and not is_mong_hang_rao and not is_than_hang_rao and not is_canh_cong and (
            any(k in ten_clean for k in [
                "hang rao thep", "hang rao sat", "hang rao inox", "hang rao sat hop", "hang rao thep hop",
                "hang rao chan song", "hang rao song sat", "rao thep", "rao sat", "rao inox"
            ])
            or (
                any(k in ten_clean for k in ["hang rao", "tuong rao", "bo rao", "rao", "roa"])
                and any(k in combined_clean for k in ["thep hop", "thep vuong", "thep tron", "sat hop", "inox", "chan song", "song sat", "song thep"])
            )
        ) and not any(k in combined_clean for k in EXCLUDE_FOR_STEEL_FENCE)

        # Safeguard: if misrouted tree/ornamental plant, redirect to _match_tree_item
        if any(k in ten_clean for k in ["cay mai", "ngu gia bi", "cau canh"]) or ("mai" in ten_clean and "cay" in ten_clean):
            return self._match_tree_item(raw, ten, quy_cach, dvt, qty, combined_text, qty_expr=qty_expr)

        # -------------------------------------------------------------
        # 1. SPECIAL FIELD ASSET RULES
        # -------------------------------------------------------------
        # 1.0.0a Ốt kinh doanh, nhà bán hàng, kiot kinh doanh (PL01 - V Mục 1: 2.582.000 đ/m² XD)
        is_ot_kinh_doanh = (
            any(k in ten_clean for k in ["kiot", "ki ot", "ki-ot", "ot kinh doanh", "nha ot", "ot ban hang", "quan ban hang"])
            or (ten_clean.startswith("ot ") or ten_clean == "ot" or ten_clean.startswith("kiot"))
            or any(k in combined_clean for k in ["kiot kinh doanh", "ot kinh doanh", "ki-ot kinh doanh", "ki ot kinh doanh"])
        ) and not ten_clean.startswith(("op ", "lat ", "son ", "trat ", "tran ", "pha do", "thao do"))

        # 1.0.0b Nhà phụ, nhà tạm (PL01 - III Mục 4.7: 415.000 đ/m² XD)
        is_nha_tam = (
            (any(k in ten_clean for k in ["nha tam", "nha phu"]) or any(k in combined_clean for k in ["nha tam ket cau", "nha tam tranh tre", "nha phu nha tam", "nha phu, nha tam"]))
            and not any(k in ten.lower() for k in ["tắm", "tăm", "vệ sinh", "tiểu", "toilet", "wc"])
            and not any(k in combined_clean for k in ["nha tam nha tieu", "nha tam tieu", "tam tieu", "u ngan", "be phot", "be tu hoai", "khep kin"])
        )

        # 1.0.0c Chuồng trại chăn nuôi (PL01 - V Mục 4)
        is_chuong_trai = (
            any(k in ten_clean for k in [
                "chuong trai", "chuong chan nuoi", "chan nuoi", 
                "chuong lon", "chuong heo", "chuong bo", "chuong trau", 
                "chuong ga", "chuong vit", "chuong chim", "chuong de", 
                "chuong tho", "chuong gia suc", "chuong gia cam"
            ])
            or (ten_clean.startswith("chuong ") or ten_clean == "chuong")
            or any(k in combined_clean for k in [
                "chuong trai", "chuong chan nuoi", 
                "chuong lon", "chuong heo", "chuong bo", "chuong trau", 
                "chuong ga", "chuong vit", "chuong chim", "chuong de", 
                "chuong tho", "chuong gia suc", "chuong gia cam"
            ])
        ) and not any(k in combined_clean for k in ["chuong cua", "chuong bao", "chuong dien", "chuong gio", "chuong vang"])

        # 1.0.0d Nhà khung thép hộp, thép ống (kết cấu đơn giản) (PL01 - IV Mục 4: 1.302.000 đ/m2XD)
        is_nha_khung_thep_don_gian = (
            any(k in ten_clean for k in [
                "khung thep ong", "khung thep hop", "thep ong ket cau don gian", "thep hop ket cau don gian",
                "khung thep ket cau don gian", "nha khung thep ong", "nha khung thep hop",
                "nha khung thep (ket cau don gian)", "nha ket cau don gian", "khung ong ket cau don gian",
                "nha khung thep", "nha thep ong", "nha thep hop"
            ]) or (
                "nha" in ten_clean and any(k in combined_clean for k in ["thep ong", "thep hop", "ong thep", "hop thep"]) and any(k in combined_clean for k in ["don gian", "d60", "cot thep ong", "cot thep hop", "vi keo"])
            ) or (
                any(k in combined_clean for k in ["nha khung thep ong", "nha khung thep hop", "thep ong (ket cau don gian)", "thep hop (ket cau don gian)", "khung thep ket cau don gian"])
            )
        ) and not any(k in ten_clean for k in [
            "mai che", "bien quang cao", "hang rao", "canh cong", "gian bau bi", "long khung thep", "cua", "vach", "op ", "lat ", "son ", "trat ", "tran ", "be nuoc", "bon nuoc", "truong hop", "dieu chinh", "chenh lech",
            "b40", "thep gai", "chuong trai", "chuong", "nha tam", "ve sinh", "cot cong", "tru cong"
        ]) and not any(k in combined_clean for k in EXCLUDE_FOR_GENERIC_STEEL)

        # 1.0.0e Nhà vệ sinh / Nhà tắm / Nhà tiêu (QĐ 46 Mục 3: 3.1 - 3.5)
        is_sanitary_asset = not is_nha_tam and (
            any(k in ten_clean for k in ["cong trinh ve sinh", "ve sinh doc lap", "nha ve sinh doc lap", "ve sinh kien co"])
            or (
                (any(k in ten_clean for k in ["nha ve sinh", "ve sinh", "nha tam", "nha tieu", "tam tieu"]) or any(k in combined_clean for k in ["nha tam tieu", "nha tam nha tieu", "tam tieu don gian"]))
                and not ten_clean.startswith(("op ", "lat ", "gach op", "gach lat", "son ", "trat ", "dan tuong", "tran ", "cua ", "song cua", "lan can", "vach "))
                and not any(k in ten_clean for k in ["op gach", "lat gach", "op tuong", "lat nen"])
            )
        ) and not any(k in combined_clean for k in ["ve sinh khep kin", "khu ve sinh khep kin"])

        # 1.0.0e Nhà công nghiệp, nhà lắp ghép kết cấu nhẹ (PL01 - IV Mục 1, 2, 3)
        is_nha_cong_nghiep = (
            any(k in ten_clean for k in [
                "nha cong nghiep", "nha tien che", "nha lap ghep", "ket cau nhe", "nha xuong"
            ]) or any(k in combined_clean for k in ["nha cong nghiep", "nha lap ghep ket cau nhe", "tien che tai nha may", "gia cong thu cong"])
        ) and not is_nha_khung_thep_don_gian and not any(k in ten_clean for k in ["mai che", "hang rao", "cua"])

        # 1.0.0 NHÀ Ở DÂN DỤNG VÀ CÁC CÔNG TRÌNH CÓ KẾT CẤU TƯƠNG TỰ (PL01 - III)
        is_res_house = (
            any(k in ten_clean for k in [
                "nha 1 tang", "nha 2 tang", "nha 3 tang", "nha 4 tang", "nha 5 tang",
                "nha mot tang", "nha hai tang", "nha ba tang", "nha bon tang",
                "nha cap 4", "nha cap iv", "nha biet thu", "biet thu",
                "nha o", "nha o dan dung", "nha o rieng le",
                "nha xay bao", "nha khung go", "nha go",
                "cong trinh lien ke", "nha lien ke", "chai nha", "nha chai"
            ]) or (
                ten_clean.startswith("nha ") and not any(k in ten_clean for k in [
                    "nha tam", "nha phu", "nha ve sinh", "nha tieu", "nha kho", "nha luoi",
                    "nha xe", "nha de xe", "nha bao ve", "nha vom", "nha bat", "nha mang",
                    "nha xuong", "nha tranh de rom",
                    "nha khung thep", "nha thep", "nha cong nghiep", "nha tien che", "nha lap ghep"
                ])
            ) or (
                "nha" in ten_clean and any(k in combined_clean for k in [
                    "1 tang", "2 tang", "3 tang", "4 tang", "cap 4", "biet thu",
                    "khung chiu luc", "tuong chiu luc"
                ]) and not any(k in ten_clean for k in [
                    "nha tam", "nha phu", "nha ve sinh", "nha tieu", "nha kho", "nha luoi", "nha xe"
                ])
            )
        ) and not is_chuong_trai and not is_ot_kinh_doanh and not is_nha_tam and not is_nha_khung_thep_don_gian and not is_nha_cong_nghiep

        if is_res_house:
            target_stt = None
            if any(k in combined_clean for k in ["biet thu", "dang biet thu"]):
                target_stt = "1"
            elif any(k in combined_clean for k in [
                "3 tang", "4 tang", "5 tang", "3 den 4 tang", "3-4 tang", "3, 4 tang",
                "ba tang", "bon tang", "nam tang"
            ]):
                target_stt = "2"
            elif any(k in combined_clean for k in ["2 tang", "hai tang"]):
                if "tuong chiu luc" in combined_clean and "khung" not in combined_clean:
                    target_stt = "3.2"
                else:
                    target_stt = "3.1"
            elif "xay bao" in combined_clean and not any(k in combined_clean for k in ["1 tang", "2 tang", "3 tang"]):
                target_stt = "4.4"
            elif any(k in combined_clean for k in ["khung go", "nha go"]) and not any(k in combined_clean for k in ["1 tang", "2 tang", "3 tang"]):
                if any(k in combined_clean for k in ["nhom 2", "nhom ii"]):
                    target_stt = "4.5_2"
                elif any(k in combined_clean for k in ["nhom 3", "nhom 4", "nhom iii", "nhom iv", "nhom 3-4"]):
                    target_stt = "4.5_3"
                else:
                    target_stt = "4.5_5"
            elif any(k in combined_clean for k in ["cong trinh lien ke", "nha lien ke", "chai nha", "nha chai"]) and not any(k in combined_clean for k in ["1 tang", "2 tang", "3 tang"]):
                target_stt = "4.6"
            else:
                has_khung = any(k in combined_clean for k in ["khung chiu luc", "khung btct", "khung be tong", "ket cau khung"])
                has_tuong_chiu_luc = any(k in combined_clean for k in ["tuong chiu luc", "xay tuong chiu luc"])
                has_mai_btct = any(k in combined_clean for k in ["mai btct", "do mai", "san mai", "mai be tong", "be tong cot thep"])

                if has_khung and not has_tuong_chiu_luc:
                    target_stt = "4.1"
                elif has_tuong_chiu_luc and has_mai_btct:
                    target_stt = "4.2"
                elif has_tuong_chiu_luc and not has_mai_btct:
                    target_stt = "4.3"
                elif has_khung:
                    target_stt = "4.1"
                elif has_mai_btct:
                    target_stt = "4.2"
                else:
                    if any(k in combined_clean for k in ["mong da hoc", "da hoc"]) and not has_mai_btct:
                        target_stt = "4.3"
                    else:
                        target_stt = "4.1"

            for it in self.repo.raw_items:
                c_cat = it.get("category", "")
                if "NHÀ Ở DÂN DỤNG" in c_cat or "PL01 - III" in c_cat:
                    stt_clean = str(it.get("stt", "")).strip().rstrip('.')
                    if target_stt == "4.5_2" and stt_clean == "4.5" and "nhóm 2" in it.get("name", "").lower():
                        cat_item = it
                        break
                    elif target_stt == "4.5_3" and stt_clean == "4.5" and any(k in it.get("name", "").lower() for k in ["nhóm 3", "nhóm 4", "nhóm 3-4"]):
                        cat_item = it
                        break
                    elif target_stt == "4.5_5" and stt_clean == "4.5" and any(k in it.get("name", "").lower() for k in ["nhóm 5", "nhóm 6", "nhóm 5-6"]):
                        cat_item = it
                        break
                    elif stt_clean == target_stt:
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục {cat_item.get('stt')})"

                # Multi-floor quantity resolution:
                # Đơn vị tính m2 sàn thì bằng tổng diện tích từng sàn
                floor_f, floor_q = extract_floor_formula(f"{quy_cach}; {raw.get('ghi_chu', '')}; {ten}")
                if floor_f and floor_q and floor_q > 0:
                    qty = floor_q
                    qty_expr = floor_f
                elif target_stt in ["1", "2", "3.1", "3.2"]:
                    is_sub_floor = bool(re.search(r'\(tang\s*\d+\)', ten_clean)) or (bool(re.search(r'\btang\s*\d+\b', ten_clean)) and not any(k in ten_clean for k in ["nha 2 tang", "nha 3 tang", "nha 4 tang", "nha 5 tang", "hai tang", "ba tang", "bon tang"]))
                    num_fl = 2 if target_stt in ["3.1", "3.2"] else (3 if target_stt == "2" else 1)
                    curr_expr = qty_expr or str(raw.get("phep_tinh", "") or "")
                    if not is_sub_floor and num_fl > 1 and curr_expr:
                        has_multiplier = bool(re.search(rf'[\*xX]\s*{num_fl}\b', curr_expr))
                        has_add = '+' in curr_expr
                        if not has_multiplier and not has_add:
                            v_single, _ = eval_expr(curr_expr)
                            if v_single > 0 and (qty == v_single or qty == 1.0 or qty == 0.0):
                                qty = v_single * num_fl
                                qty_expr = f"({curr_expr}) x {num_fl}"

        elif is_ot_kinh_doanh:
            for it in self.repo.raw_items:
                if "Ốt kinh doanh" in it.get("name", ""):
                    cat_item = it
                    break
            if cat_item:
                explanation = "Khớp 'Ốt kinh doanh, nhà bán hàng' (QĐ 46 Mục 1 - 2.582.000 đ/m² XD)"
                _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(MainItemBlock(name=cat_item["name"], raw_item=cat_item))

                # 1. Giằng móng BTCT (+115.000 đ/m² XD)
                if any(k in combined_clean for k in ["giang mong btct", "giang mong", "giang btct"]):
                    a_gm = next((a for a in avail_adjs if "giang mong btct" in remove_accents(a.get("name", "")).lower()), None)
                    if a_gm:
                        matched_adjs.append(a_gm)

                # 2. Tường xây gạch
                # - 4-6 lỗ 110 (-79.000 đ/m² XD)
                if (
                    any(k in combined_clean for k in ["4-6 lo 110", "4, 6 lo 110", "4,6 lo 110", "6 lo 110", "4 lo 110", "4-6 lo", "4, 6 lo", "4,6 lo", "6 lo", "4 lo"])
                    and not any(k in combined_clean for k in ["150", "220", "2 lo"])
                ):
                    a_g = next((a for a in avail_adjs if "4, 6 lo 110" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - 4-6 lỗ 150 (-50.000 đ/m² XD)
                elif any(k in combined_clean for k in ["4-6 lo 150", "4, 6 lo 150", "4,6 lo 150", "6 lo 150", "4 lo 150"]):
                    a_g = next((a for a in avail_adjs if "4, 6 lo 150" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - 2 lỗ 110 (-56.000 đ/m² XD)
                elif any(k in combined_clean for k in ["2 lo 110", "gach 2 lo 110"]) or ("2 lo" in combined_clean and not any(k in combined_clean for k in ["220", "150"])):
                    a_g = next((a for a in avail_adjs if "2 lo 110" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - 2 lỗ 220 (+161.000 đ/m² XD)
                elif any(k in combined_clean for k in ["2 lo 220", "gach 2 lo 220"]):
                    a_g = next((a for a in avail_adjs if "2 lo 220" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - Gạch đặc 220 (+225.000 đ/m² XD)
                elif any(k in combined_clean for k in ["dac 220", "gach dac 220"]):
                    a_g = next((a for a in avail_adjs if "gach dac 220" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - Gạch đặc 150 (+116.000 đ/m² XD)
                elif any(k in combined_clean for k in ["dac 150", "gach dac 150"]):
                    a_g = next((a for a in avail_adjs if "gach dac 150" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - Táp lô 110 (-105.000 đ/m² XD)
                elif any(k in combined_clean for k in ["taplo 110", "tap lo 110"]):
                    a_g = next((a for a in avail_adjs if "tap lo 110" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - Táp lô 150 (-95.000 đ/m² XD)
                elif any(k in combined_clean for k in ["taplo 150", "tap lo 150"]):
                    a_g = next((a for a in avail_adjs if "tap lo 150" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)
                # - Xây đá (+50.000 đ/m² XD)
                elif "tuong xay da" in combined_clean or ("tuong" in combined_clean and "xay da" in combined_clean):
                    a_g = next((a for a in avail_adjs if "tuong xay da" in remove_accents(a.get("name", "")).lower()), None)
                    if a_g:
                        matched_adjs.append(a_g)

                # 3. Trát tường: Không trát (-162.000 đ/m² XD)
                if any(k in combined_clean for k in ["khong trat", "chua trat"]):
                    a_t = next((a for a in avail_adjs if "khong trat tuong" in remove_accents(a.get("name", "")).lower()), None)
                    if a_t:
                        matched_adjs.append(a_t)

                # 4. Sơn / vôi ve
                if any(k in combined_clean for k in ["son tuong", "quet son"]) and not is_unpainted:
                    a_s = next((a for a in avail_adjs if "son tuong" in remove_accents(a.get("name", "")).lower()), None)
                    if a_s:
                        matched_adjs.append(a_s)
                elif any(k in combined_clean for k in ["khong voi ve", "khong quet voi", "chua quet voi", "khong voi"]):
                    a_v = next((a for a in avail_adjs if "khong quet voi ve" in remove_accents(a.get("name", "")).lower()), None)
                    if a_v:
                        matched_adjs.append(a_v)

                # 5. Mái
                if any(k in combined_clean for k in ["ton xop", "chong nong", "ton pu", "3 lop"]):
                    a_m = next((a for a in avail_adjs if "ton xop" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m:
                        matched_adjs.append(a_m)
                elif any(k in combined_clean for k in ["mai ngoi", "lop ngoi", "ngoi 22v"]):
                    a_m = next((a for a in avail_adjs if "ngoi 22v" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m:
                        matched_adjs.append(a_m)
                elif any(k in combined_clean for k in ["fibro", "fi bro", "fibo"]):
                    a_m = next((a for a in avail_adjs if "fibro" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m:
                        matched_adjs.append(a_m)
                elif any(k in combined_clean for k in ["mai tranh", "lop tranh"]):
                    a_m = next((a for a in avail_adjs if "lop tranh" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m:
                        matched_adjs.append(a_m)

                # 6. Nền
                if any(k in combined_clean for k in ["nen da granit", "lat da granit", "granit"]):
                    a_n = next((a for a in avail_adjs if "granit" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n:
                        matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["gach hoa", "hoa ximang", "hoa xi mang"]):
                    a_n = next((a for a in avail_adjs if "gach hoa" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n:
                        matched_adjs.append(a_n)
                elif "dat nung" in combined_clean:
                    a_n = next((a for a in avail_adjs if "dat nung" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n:
                        matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["lang ximang", "lang xi mang", "lang xm"]):
                    a_n = next((a for a in avail_adjs if "lang ximang" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n:
                        matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["nen dat", "khong lang nen", "khong lat"]):
                    a_n = next((a for a in avail_adjs if "khong lang nen" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n:
                        matched_adjs.append(a_n)

                # 7. Móng gạch không nung / táp lô
                if any(k in combined_clean for k in ["mong gach khong nung", "mong taplo", "mong tap lo"]):
                    a_mg = next((a for a in avail_adjs if "mong xay gach khong nung" in remove_accents(a.get("name", "")).lower()), None)
                    if a_mg:
                        matched_adjs.append(a_mg)

                # 8. Cửa / Điện / Nước
                if any(k in combined_clean for k in ["khong co dien", "khong dien", "chua co dien"]):
                    a_d = next((a for a in avail_adjs if "khong co he thong dien" in remove_accents(a.get("name", "")).lower()), None)
                    if a_d:
                        matched_adjs.append(a_d)
                if any(k in combined_clean for k in ["cap nuoc", "co he thong nuoc"]):
                    a_cn = next((a for a in avail_adjs if "he thong cap nuoc" in remove_accents(a.get("name", "")).lower()), None)
                    if a_cn:
                        matched_adjs.append(a_cn)
                if any(k in combined_clean for k in ["ve sinh khep kin", "khep kin"]):
                    a_vs = next((a for a in avail_adjs if "ve sinh khep kin" in remove_accents(a.get("name", "")).lower()), None)
                    if a_vs:
                        matched_adjs.append(a_vs)
                if any(k in combined_clean for k in ["khong co cua", "khong cua", "chua co cua"]):
                    a_kc = next((a for a in avail_adjs if "khong co cua" in remove_accents(a.get("name", "")).lower()), None)
                    if a_kc:
                        matched_adjs.append(a_kc)



                # 10. Liền kề 85%
                if any(k in combined_clean for k in ["lien ke 85%", "xay lien ke"]):
                    matched_he_so = 0.85

        elif is_nha_tam:
            for it in self.repo.raw_items:
                if str(it.get("stt", "")).strip() == "4.7" and "PL01 - III" in it.get("category", ""):
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    if str(it.get("stt", "")).strip() == "4.7" and int(it.get("price", 0)) == 415000:
                        cat_item = it
                        break
            if cat_item:
                explanation = "Khớp 'Nhà phụ, nhà tạm' (QĐ 46 Mục 4.7 - 415.000 đ/m² XD)"

        # 1.0.0d Nhà khung thép hộp, thép ống (kết cấu đơn giản) (PL01 - IV Mục 4: 1.302.000 đ/m2XD)
        elif is_nha_khung_thep_don_gian:
            for it in self.repo.raw_items:
                cat = it.get("category", "")
                stt_val = str(it.get("stt", "")).strip().rstrip('.')
                if ("NHÀ CÔNG NGHIỆP" in cat or "PL01 - IV" in cat) and stt_val == "4":
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    if "kết cấu đơn giản" in it.get("name", "").lower() and ("thép ống" in it.get("name", "").lower() or "thép hộp" in it.get("name", "").lower()):
                        cat_item = it
                        break

            if cat_item:
                explanation = "Khớp 'Nhà khung thép hộp, thép ống (kết cấu đơn giản)' (QĐ 46 Mục 4 - 1.302.000 đ/m² XD)"
                _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(MainItemBlock(name=cat_item["name"], raw_item=cat_item))

                # 1. Không bao che (bao gồm cả tường, cửa, vôi ve...)
                if any(k in combined_clean for k in ["khong bao che", "khong co bao che", "khong tuong bao", "khong xay tuong", "chua bao che"]):
                    a_kbc = next((a for a in avail_adjs if "khong bao che" in remove_accents(a.get("name", "")).lower()), None)
                    if a_kbc:
                        matched_adjs.append(a_kbc)
                else:
                    # Tường xây
                    if any(k in combined_clean for k in ["dac 220", "gach dac 220"]):
                        a_t = next((a for a in avail_adjs if "gach dac 220" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["dac 110", "gach dac 110"]):
                        a_t = next((a for a in avail_adjs if "gach dac 110" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["2 lo 220", "gach 2 lo 220"]):
                        a_t = next((a for a in avail_adjs if "2 lo 220" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["2 lo 110", "gach 2 lo 110"]):
                        a_t = next((a for a in avail_adjs if "2 lo 110" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["dac 150", "gach dac 150"]):
                        a_t = next((a for a in avail_adjs if "gach dac 150" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["4-6 lo 150", "4, 6 lo 150", "4,6 lo 150", "6 lo 150", "4 lo 150"]):
                        a_t = next((a for a in avail_adjs if "4, 6 lo 150" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["4-6 lo 110", "4, 6 lo 110", "4,6 lo 110", "6 lo 110", "4 lo 110", "4-6 lo", "4, 6 lo"]):
                        a_t = next((a for a in avail_adjs if "4, 6 lo 110" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["khong nung 220", "gach khong nung 220"]):
                        a_t = next((a for a in avail_adjs if "khong nung 220" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["khong nung 110", "gach khong nung 110"]):
                        a_t = next((a for a in avail_adjs if "khong nung 110" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)
                    elif any(k in combined_clean for k in ["taplo 150", "tap lo 150"]):
                        a_t = next((a for a in avail_adjs if "tap lo 150" in remove_accents(a.get("name", "")).lower()), None)
                        if a_t: matched_adjs.append(a_t)

                    # Trát tường: Không trát (-188.000 đ/m² XD)
                    if any(k in combined_clean for k in ["khong trat", "chua trat"]):
                        a_tr = next((a for a in avail_adjs if "khong trat" in remove_accents(a.get("name", "")).lower()), None)
                        if a_tr: matched_adjs.append(a_tr)

                    # Sơn / vôi ve
                    if any(k in combined_clean for k in ["son tuong", "quet son"]) and not is_unpainted:
                        a_s = next((a for a in avail_adjs if "tuong son" in remove_accents(a.get("name", "")).lower()), None)
                        if a_s: matched_adjs.append(a_s)
                    elif any(k in combined_clean for k in ["khong voi ve", "khong quet voi", "chua quet voi", "khong voi"]):
                        a_vv = next((a for a in avail_adjs if "khong quet voi ve" in remove_accents(a.get("name", "")).lower()), None)
                        if a_vv: matched_adjs.append(a_vv)

                # 2. Mái
                if any(k in combined_clean for k in ["ton xop", "chong nong", "ton pu", "3 lop"]):
                    a_m = next((a for a in avail_adjs if "ton xop" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m: matched_adjs.append(a_m)
                elif any(k in combined_clean for k in ["fibro", "fi bro", "fibo"]):
                    a_m = next((a for a in avail_adjs if "fibro" in remove_accents(a.get("name", "")).lower()), None)
                    if a_m: matched_adjs.append(a_m)

                # 3. Nền
                if any(k in combined_clean for k in ["nen do bt", "do be tong", "nen be tong", "be tong da dam"]):
                    a_n = next((a for a in avail_adjs if "nen do bt" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n: matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["gach hoa", "hoa ximang", "hoa xi mang"]):
                    a_n = next((a for a in avail_adjs if "gach hoa" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n: matched_adjs.append(a_n)
                elif "dat nung" in combined_clean:
                    a_n = next((a for a in avail_adjs if "dat nung" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n: matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["lang ximang", "lang xi mang", "lang xm"]):
                    a_n = next((a for a in avail_adjs if "lang ximang" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n: matched_adjs.append(a_n)
                elif any(k in combined_clean for k in ["khong lang nen", "nen dat", "khong lat"]):
                    a_n = next((a for a in avail_adjs if "khong lang nen" in remove_accents(a.get("name", "")).lower()), None)
                    if a_n: matched_adjs.append(a_n)

                # 4. Cửa
                if any(k in combined_clean for k in ["cua go nhom 3", "cua go nhom 4", "cua go nhom iii", "cua go nhom iv"]):
                    a_c = next((a for a in avail_adjs if "go nhom iii-iv" in remove_accents(a.get("name", "")).lower()), None)
                    if a_c: matched_adjs.append(a_c)
                elif any(k in combined_clean for k in ["kinh upvc", "cua upvc"]):
                    a_c = next((a for a in avail_adjs if "upvc" in remove_accents(a.get("name", "")).lower()), None)
                    if a_c: matched_adjs.append(a_c)
                elif any(k in combined_clean for k in ["nhom kinh loai thuong", "nhom kinh thuong"]) or ("nhom kinh" in combined_clean and not any(k in combined_clean for k in ["xingfa", "viet phap", "he", "cao cap"])):
                    a_c = next((a for a in avail_adjs if "nhom kinh loai thuong" in remove_accents(a.get("name", "")).lower()), None)
                    if a_c: matched_adjs.append(a_c)

                # 5. Điện / Nước / Chống sét / Vệ sinh
                if any(k in combined_clean for k in ["khong co dien", "khong dien", "chua co dien"]):
                    a_d = next((a for a in avail_adjs if "khong co he thong dien" in remove_accents(a.get("name", "")).lower()), None)
                    if a_d: matched_adjs.append(a_d)
                if any(k in combined_clean for k in ["chong set", "he thong chong set"]):
                    a_cs = next((a for a in avail_adjs if "chong set" in remove_accents(a.get("name", "")).lower()), None)
                    if a_cs: matched_adjs.append(a_cs)
                if any(k in combined_clean for k in ["cap nuoc", "co he thong nuoc"]):
                    a_cn = next((a for a in avail_adjs if "cap nuoc" in remove_accents(a.get("name", "")).lower()), None)
                    if a_cn: matched_adjs.append(a_cn)
                if any(k in combined_clean for k in ["ve sinh khep kin", "khep kin"]):
                    a_vs = next((a for a in avail_adjs if "ve sinh khep kin" in remove_accents(a.get("name", "")).lower()), None)
                    if a_vs: matched_adjs.append(a_vs)

                # 6. Liền kề 85%
                if any(k in combined_clean for k in ["lien ke 85%", "xay lien ke"]):
                    matched_he_so = 0.85

        # 1.0.0e Nhà công nghiệp, nhà lắp ghép kết cấu nhẹ (PL01 - IV Mục 1, 2, 3)
        elif is_nha_cong_nghiep:
            target_stt = None
            if any(k in combined_clean for k in ["lap ghep", "ket cau nhe"]):
                if any(k in combined_clean for k in ["2 tang", "hai tang"]):
                    target_stt = "3.2"
                else:
                    target_stt = "3.1"
            elif any(k in combined_clean for k in ["tien che", "tai nha may", "tien che tai nha may"]):
                if any(k in combined_clean for k in [">15m", "> 15m", "lon hon 15m", "cao >6m", "cao > 6m"]):
                    target_stt = "1.2"
                else:
                    target_stt = "1.1"
            elif any(k in combined_clean for k in ["thu cong", "gia cong thu cong"]):
                if any(k in combined_clean for k in [">15m", "> 15m", "lon hon 15m", "cao >6m", "cao > 6m"]):
                    target_stt = "2.2"
                else:
                    target_stt = "2.1"
            else:
                target_stt = "1.1"

            for it in self.repo.raw_items:
                cat = it.get("category", "")
                stt_val = str(it.get("stt", "")).strip().rstrip('.')
                if ("NHÀ CÔNG NGHIỆP" in cat or "PL01 - IV" in cat) and stt_val == target_stt:
                    cat_item = it
                    break
            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục {cat_item.get('stt')})"

        # 1.0.0c Chuồng trại chăn nuôi (PL01 - V Mục 4)
        elif is_chuong_trai:
            target_stt = ""
            # 1. Chuồng chim bồ câu (Mục 4.10)
            if any(k in combined_clean for k in ["chim", "bo cau"]):
                target_stt = "4.10"
            # 2. Cột thép, khung thép hộp (Mục 4.5)
            elif any(k in combined_clean for k in ["cot thep", "khung thep hop", "thep hop", "khung thep"]):
                target_stt = "4.5"
            # 3. Chuồng kiên cố móng đá, giằng BTCT, trụ BTCT, tường gạch/táp lô (Mục 4.1)
            elif (
                any(k in combined_clean for k in ["tru btct", "cot btct", "giang mong", "giang btct"])
                and any(k in combined_clean for k in ["xay gach", "taplo", "tap lo", "tuong xay", "than xay", "gach 2 lo", "gach dac", "gach 4-6 lo", "gach 4, 6 lo"])
                and not any(k in combined_clean for k in ["khung suon bang go", "khung go", "khung suon go", "cot bang go"])
            ) or (
                ("giang mong" in combined_clean or "giang btct" in combined_clean)
                and any(k in combined_clean for k in ["tru btct", "cot btct"])
            ):
                target_stt = "4.1"
            # 4. Có cột BTCT hoặc khung sườn tre/gỗ
            elif any(k in combined_clean for k in ["cot btct", "tru btct", "btct", "be tong"]) or any(k in combined_clean for k in ["khung suon", "khung", "cot"]):
                if any(k in combined_clean for k in ["tre", "go tap", "nhom 6", "nhom 7", "tre go", "go tre"]):
                    target_stt = "4.8"
                elif any(k in combined_clean for k in ["nhom 4", "nhom 5", "nhom iv", "nhom v"]):
                    target_stt = "4.4" if any(k in combined_clean for k in ["mong da", "da hoc"]) else "4.7"
                elif any(k in combined_clean for k in ["nhom 2", "nhom 3", "nhom ii", "nhom iii"]):
                    target_stt = "4.3" if any(k in combined_clean for k in ["mong da", "da hoc"]) else "4.6"
                else:
                    if any(k in combined_clean for k in ["mong da", "da hoc"]) and not any(k in combined_clean for k in ["tre", "go tap"]):
                        target_stt = "4.4"
                    else:
                        target_stt = "4.8"
            # 5. Móng đá hộc, tường xây chịu lực (Mục 4.2)
            elif any(k in combined_clean for k in ["mong da", "da hoc"]) and any(k in combined_clean for k in ["xay gach", "taplo", "tap lo", "tuong xay"]):
                target_stt = "4.2"
            # 6. Cột bằng gỗ, tre đơn giản (Mục 4.9)
            elif any(k in combined_clean for k in ["cot go", "cot bang go", "tre"]):
                target_stt = "4.9"
            else:
                target_stt = "4.8"

            for it in self.repo.raw_items:
                if str(it.get("stt", "")).strip() == target_stt and "CÔNG TRÌNH XÂY DỰNG" in it.get("category", ""):
                    cat_item = dict(it)
                    cat_item["name"] = f"Chuồng trại chăn nuôi: {it.get('name')}"
                    break

            if cat_item:
                explanation = f"Khớp 'Chuồng trại chăn nuôi' (QĐ 46 Mục {target_stt})"
                text_clean_roof = re.sub(r'\bbe\s*tong\b|\bbtct\b', ' ', combined_clean)

                if target_stt in ["4.2", "4.3", "4.4", "4.5", "4.6", "4.7", "4.8", "4.9"]:
                    # Xây bao (+60.000 đ/m² XD)
                    if target_stt in ["4.3", "4.4", "4.5", "4.6", "4.7", "4.8"]:
                        if any(k in combined_clean for k in ["xay bao", "than xay", "xay gach", "xay taplo", "tuong xay", "xay tuong", "taplo", "tap lo"]) and not any(k in combined_clean for k in ["khung go", "bao che bang khung go"]):
                            matched_adjs.append({
                                "name": "- Mục 4.3 đến 4.8 nếu có xây bao: Tăng 60.000 đ/m² XD",
                                "code": "4.xb",
                                "unit": "m² XD",
                                "price": 60000.0
                            })
                    # Nền bê tông đá dăm (+65.000 đ/m² XD)
                    if any(k in combined_clean for k in ["nen be tong da dam", "be tong da dam", "nen be tong", "da dam"]):
                        matched_adjs.append({
                            "name": "- Nếu nền bê tông đá dăm: Tăng 65.000 đ/m² XD",
                            "code": "4.dd",
                            "unit": "m² XD",
                            "price": 65000.0
                        })
                    # Mái lợp ngói (+185.000 đ/m² XD)
                    if bool(re.search(r'\b(?:lop\s+ngoi|mai\s+ngoi|ngoi)\b', text_clean_roof)):
                        matched_adjs.append({
                            "name": "- Mái lợp ngói : Tăng 185.000 đ/m² XD",
                            "code": "4.ngoi",
                            "unit": "m² XD",
                            "price": 185000.0
                        })
                    # Mái lợp tôn chống nóng (+112.000 đ/m² XD)
                    elif bool(re.search(r'\b(?:ton\s+chong\s+nong|ton\s+xop|chong\s+nong)\b', text_clean_roof)):
                        matched_adjs.append({
                            "name": "- Nếu mái lợp tôn chống nóng: Tăng 112.000 đ/m² XD",
                            "code": "4.cn",
                            "unit": "m² XD",
                            "price": 112000.0
                        })
                    # Mái lợp tôn (+82.000 đ/m² XD)
                    elif bool(re.search(r'\b(?:lop\s+ton|mai\s+ton|ton)\b', text_clean_roof)):
                        matched_adjs.append({
                            "name": "- Nếu mái lợp tôn: Tăng 82.000 đ/m² XD",
                            "code": "4.ton",
                            "unit": "m² XD",
                            "price": 82000.0
                        })
                    # Mái lợp tranh (-95.000 đ/m² XD)
                    if bool(re.search(r'\b(?:lop\s+tranh|mai\s+tranh|tranh)\b', text_clean_roof)):
                        matched_adjs.append({
                            "name": "- Nếu mái lợp tranh: Giảm 95.000 đ/m² XD",
                            "code": "4.tranh",
                            "unit": "m² XD",
                            "price": -95000.0
                        })
                    # Không lợp mái (-120.000 đ/m² XD)
                    if any(k in combined_clean for k in ["khong lop mai", "khong mai"]):
                        matched_adjs.append({
                            "name": "- Nếu không lợp mái: Giảm 120.000 đ/m² XD",
                            "code": "4.kmai",
                            "unit": "m² XD",
                            "price": -120000.0
                        })
                    # Không có móng (-110.000 đ/m² XD)
                    if any(k in combined_clean for k in ["khong mong", "khong co mong"]):
                        matched_adjs.append({
                            "name": "- Nếu không có móng: Giảm 110.000 đ/m² XD",
                            "code": "4.kmong",
                            "unit": "m² XD",
                            "price": -110000.0
                        })
                    # Nền đất (-75.000 đ/m² XD)
                    if any(k in combined_clean for k in ["nen dat", "dat"]) and not any(k in combined_clean for k in ["da hoc", "da dam"]):
                        matched_adjs.append({
                            "name": "- Nếu nền đất: Giảm 75.000 đ/m² XD",
                            "code": "4.ndat",
                            "unit": "m² XD",
                            "price": -75000.0
                        })
                    # Quét vôi ve ngoài (+25.000 đ/m² XD)
                    if any(k in combined_clean for k in ["quet voi ve", "voi ve", "quet voi"]):
                        matched_adjs.append({
                            "name": "- Nếu tường có quét vôi ve phía ngoài: Tăng 25.000 đ/m² XD",
                            "code": "4.vv",
                            "unit": "m² XD",
                            "price": 25000.0
                        })
                    # Không trát (-25.000 đ/m² XD)
                    if any(k in combined_clean for k in ["khong trat", "chua trat"]):
                        matched_adjs.append({
                            "name": "- Nếu không trát: Giảm 25.000 đ/m² XD",
                            "code": "4.ktrat",
                            "unit": "m² XD",
                            "price": -25000.0
                        })
                    # Gạch không nung (+50.000 đ/m² XD)
                    if any(k in combined_clean for k in ["khong nung", "gach khong nung"]):
                        matched_adjs.append({
                            "name": "- Nếu tường xây bằng gạch không nung:Tăng 50.000 đ/m² XD",
                            "code": "4.gkn",
                            "unit": "m² XD",
                            "price": 50000.0
                        })
                    # Lưới B40 (-50.000 đ/m² XD)
                    if any(k in combined_clean for k in ["luoi b40", "mat cao", "b40"]):
                        matched_adjs.append({
                            "name": "- Nếu che bằng lưới mắt cáo, B40: Giảm 50.000 đ/m² XD",
                            "code": "4.b40",
                            "unit": "m² XD",
                            "price": -50000.0
                        })

        # =========================================================================
        # NGUYÊN TẮC 2: LUẬT CHUYÊN BIỆT LUÔN ĐỨNG TRƯỚC LUẬT TỔNG QUÁT
        # Hàng rào B40 (10.8 - 10.11), Dây thép gai (10.16 - 10.20), Cột cổng (7.1),
        # Cánh cổng (7.3), Mái che (5), Vệ sinh (3) được kiểm tra TRƯỚC các luật
        # tổng quát (Hàng rào chấn song sắt thép 10.6, Khối xây, Bê tông, Sắt hộp).
        # =========================================================================

        # 1. Hàng rào lưới B40 các loại (QĐ 46 Mục 10: 10.3, 10.8 - 10.11)
        # Bắt buộc: Tên tài sản có B40 -> 100% không thoát ra khỏi khối 10.8 - 10.11
        elif is_b40_fence:
            # Nguyên tắc 1: Quy cách chỉ dùng để chọn nhánh con trong nhóm
            if any(k in qc_clean for k in ["tru bt", "tru xay", "20x20", "220"]):
                target_code = "10.3"
            elif any(k in qc_clean for k in [
                "han khung", "khung thep hop", "khung thep ong", "khung ong", "khung hop",
                "khung thep", "thep hop", "thep ong", "sat hop", "hop thep", "ong thep", "khung sat"
            ]):
                target_code = "10.10"
            elif any(k in qc_clean for k in ["coc thep", "thep v", "cot thep", "thep goc", "sat v"]):
                target_code = "10.9"
            elif any(k in qc_clean for k in ["coc go", "cot go", "tre", "nua", "cay"]):
                target_code = "10.11"
            elif any(k in qc_clean for k in ["coc btct", "coc bt", "cot btct", "cot bt"]):
                target_code = "10.8"
            else:
                target_code = "10.8"

            for it in self.repo.raw_items:
                stt_str = str(it.get("stt", "")).strip().rstrip('.')
                code_str = str(it.get("code", "")).strip().rstrip('.')
                if (stt_str == target_code or code_str == target_code) and "PL01 - V" in it.get("category", ""):
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    stt_str = str(it.get("stt", "")).strip().rstrip('.')
                    code_str = str(it.get("code", "")).strip().rstrip('.')
                    if stt_str == target_code or code_str == target_code:
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục {target_code})"
                base_p = float(cat_item.get("price", 0.0))
                # Cọc distance adjustment if specified (> 4m)
                m_coc = re.search(r'khoang\s*cach\s*(?:coc|cot)?\s*([0-9]+(?:[.,][0-9]+)?)\s*m', combined_clean)
                if m_coc:
                    try:
                        d_val = float(m_coc.group(1).replace(',', '.'))
                        if 4.0 <= d_val < 5.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 4-5m: giảm 10% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.10), "code": target_code})
                        elif 5.0 <= d_val < 6.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 5-6m: giảm 15% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.15), "code": target_code})
                        elif 6.0 <= d_val < 7.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 6-7m: giảm 20% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.20), "code": target_code})
                        elif 7.0 <= d_val < 8.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 7-8m: giảm 25% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.25), "code": target_code})
                        elif 8.0 <= d_val < 9.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 8-9m: giảm 30% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.30), "code": target_code})
                        elif 9.0 <= d_val <= 10.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc từ 9-10m: giảm 35% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.35), "code": target_code})
                        elif d_val > 10.0:
                            matched_adjs.append({"name": "- Trường hợp khoảng cách cọc >10m: giảm 40% đơn giá", "unit": "m²", "price": -rounded_vnd(base_p * 0.40), "code": target_code})
                    except Exception:
                        pass

        # 2. Hàng rào dây thép gai các loại (QĐ 46 Mục 10.16 - 10.20)
        # Bắt buộc: Tên tài sản có thép gai -> 100% không thoát ra khỏi khối 10.16 - 10.20
        elif is_barbed_wire_fence:
            # Nguyên tắc 1: Quy cách chỉ dùng để chọn nhánh con trong nhóm
            if any(k in qc_clean for k in ["nep dinh", "cay song", "bo rao"]):
                target_code = "10.20"
            elif "dan o" in qc_clean and not any(k in qc_clean for k in ["khong dan o", "ko dan o", "chua dan o"]):
                target_code = "10.16"
            elif any(k in qc_clean for k in ["coc go", "cot go", "tre", "met", "nua"]):
                target_code = "10.18"
            elif any(k in qc_clean for k in ["coc thep", "cot thep", "thep v", "thep ong", "thep hop", "ong thep", "hop thep", "thep goc", "sat v"]):
                target_code = "10.19"
            else:
                target_code = "10.17"

            for it in self.repo.raw_items:
                stt_str = str(it.get("stt", "")).strip().rstrip('.')
                code_str = str(it.get("code", "")).strip().rstrip('.')
                if (stt_str == target_code or code_str == target_code) and "PL01 - V" in it.get("category", ""):
                    cat_item = it
                    break

            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục {target_code})"
                base_p = float(cat_item.get("price", 0))

                # Điều chỉnh số dây thép gai chạy dọc
                num_wires = None
                m_wire = re.search(r'(?:chay\s*doc(?:\s*theo)?(?:\s*hang\s*rao)?\s*(\d+)|(\d+)\s*(?:day|soi|duong)\s*(?:chay\s*doc|thep\s*gai)?|chang\s*(\d+)\s*(?:day|soi)|so\s*day\s*[:=]?\s*(\d+))', combined_clean)
                if m_wire:
                    for g in m_wire.groups():
                        if g:
                            num_wires = int(g)
                            break
                if num_wires is None:
                    m_simple = re.search(r'\b([1-4])\s*(?:day|soi)\b', combined_clean)
                    if m_simple:
                        num_wires = int(m_simple.group(1))

                if num_wires == 4:
                    matched_adjs.append({
                        "name": "- Trường hợp số dây chăng dọc theo hàng rào là 4 dây: Giảm 20% đơn giá",
                        "code": target_code,
                        "unit": cat_item.get("unit", "md"),
                        "price": -rounded_vnd(base_p * 0.20),
                        "price_expr": f"-{format_expression_number(base_p)}*20%"
                    })
                elif num_wires == 3:
                    matched_adjs.append({
                        "name": "- Trường hợp số dây chăng dọc theo hàng rào là 3 dây: Giảm 30% đơn giá",
                        "code": target_code,
                        "unit": cat_item.get("unit", "md"),
                        "price": -rounded_vnd(base_p * 0.30),
                        "price_expr": f"-{format_expression_number(base_p)}*30%"
                    })
                elif num_wires == 2:
                    matched_adjs.append({
                        "name": "- Trường hợp số dây chăng dọc theo hàng rào là 2 dây: Giảm 40% đơn giá.",
                        "code": target_code,
                        "unit": cat_item.get("unit", "md"),
                        "price": -rounded_vnd(base_p * 0.40),
                        "price_expr": f"-{format_expression_number(base_p)}*40%"
                    })
                elif num_wires == 1:
                    matched_adjs.append({
                        "name": "- Trường hợp số dây chăng dọc theo hàng rào là 1 dây: Giảm 60% đơn giá.",
                        "code": target_code,
                        "unit": cat_item.get("unit", "md"),
                        "price": -rounded_vnd(base_p * 0.60),
                        "price_expr": f"-{format_expression_number(base_p)}*60%"
                    })

                # Điều chỉnh đan ô cho mục 10.16
                if target_code == "10.16":
                    if any(k in combined_clean for k in [">50", "> 50", "tren 50"]):
                        matched_adjs.append({
                            "name": "- Trường hợp có đan ô >50 cm: Giảm 50% đơn giá.",
                            "code": target_code,
                            "unit": cat_item.get("unit", "m²"),
                            "price": -rounded_vnd(base_p * 0.50),
                            "price_expr": f"-{format_expression_number(base_p)}*50%"
                        })
                    elif any(k in combined_clean for k in ["30-50", "30 - 50", "30 den 50"]):
                        matched_adjs.append({
                            "name": "- Trường hợp có đan ô 30-50 cm: Giảm 30% đơn giá.",
                            "code": target_code,
                            "unit": cat_item.get("unit", "m²"),
                            "price": -rounded_vnd(base_p * 0.30),
                            "price_expr": f"-{format_expression_number(base_p)}*30%"
                        })

        # 3. Cột cổng các loại (QĐ 46 Mục 7.1: 5.700.000 - 8.100.000 đ/m³ cột)
        elif is_cot_cong:
            # Nguyên tắc 1: Quy cách chỉ dùng để chọn nhánh con trong nhóm 7.1
            if any(k in qc_clean for k in ["co mai", "mai cong"]) and not any(k in qc_clean for k in ["khong co mai", "khong mai", "chua co mai"]):
                target_code = "7.1.1"
            elif any(k in qc_clean for k in ["thep hop", "thep ong", "ong duc", "ong trang kem", "tru thep", "sat hop"]) and not any(k in qc_clean for k in ["da hoc", "xay gach", "khong mai", "co mai", "btct"]):
                target_code = "7.1.3"
            elif any(k in qc_clean for k in ["tru btct", "<0,04", "tiet dien <", "0,04m2"]):
                target_code = "7.1.4"
            else:
                target_code = "7.1.2"  # Mặc định cột cổng thông thường không mái

            for it in self.repo.raw_items:
                if str(it.get("stt", "")).strip() == target_code or str(it.get("code", "")).strip() == target_code:
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if it_name.startswith("Cột cổng") and target_code in str(it.get("stt", "")):
                        cat_item = it
                        break
                    elif target_code == "7.1.2" and "không có mái" in it_name:
                        cat_item = it
                        break
                    elif target_code == "7.1.1" and "có mái" in it_name and "không có mái" not in it_name:
                        cat_item = it
                        break
                    elif target_code == "7.1.3" and "thép hộp" in it_name and "Cột cổng" in it_name:
                        cat_item = it
                        break
            if cat_item:
                explanation = f"Khớp 'Cột cổng QĐ 46 Mục {target_code}' ({cat_item.get('price'):,g} đ/{cat_item.get('unit')})"

                # Check adjustments for 7.1.1 & 7.1.2
                if target_code in ["7.1.1", "7.1.2"]:
                    _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(
                        MainItemBlock(name=cat_item["name"], raw_item=cat_item)
                    )
                    for a in avail_adjs:
                        a_clean = remove_accents(a.get("name", "")).lower()
                        # 1. Không có lõi BTCT (-650.000)
                        if any(k in combined_clean for k in ["khong loi", "khong co loi", "khong loi btct", "khong co loi btct", "khong cot thep", "khong co cot thep"]) and ("khong co loi" in a_clean or "khong loi" in a_clean):
                            matched_adjs.append(a)
                        # 2. Thân xây đá hộc chít mạch nổi (-520.000)
                        elif any(k in combined_clean for k in ["chit mach noi", "mach noi", "xay chit mach", "da hoc chit mach"]) and ("chit mach" in a_clean or "mach noi" in a_clean):
                            matched_adjs.append(a)
                        # 3. Thân xây đá hộc, đá quả (-550.000)
                        elif any(k in combined_clean for k in ["than xay da", "than da hoc", "than da qua", "than xay bang da", "than bang da"]) and ("da qua" in a_clean or ("than xay da" in a_clean and "chit mach" not in a_clean)):
                            matched_adjs.append(a)
                        # 4. Thân xây táp lô (-230.000)
                        elif any(k in combined_clean for k in ["tap lo", "taplo", "gach tap lo", "gach taplo", "than xay tap lo", "than xay gach tap lo", "xay tap lo"]) and ("tap lo" in a_clean or "taplo" in a_clean):
                            matched_adjs.append(a)
                        # 5. Không sơn (-188.000)
                        elif any(k in combined_clean for k in ["khong son", "chua son", "khong quet son", "khong co son"]) and "khong son" in a_clean:
                            matched_adjs.append(a)
                        # 6. Không trát (-709.000)
                        elif any(k in combined_clean for k in ["khong trat", "chua trat", "khong trat vua"]) and "khong trat" in a_clean:
                            matched_adjs.append(a)
                        # 7. Không đắp phào chỉ (-500.000)
                        elif any(k in combined_clean for k in ["khong dap phao chi", "khong dap phao", "khong phao chi", "khong phao", "khong co phao chi", "khong go phao"]) and ("khong dap phao chi" in a_clean or "khong dap phao" in a_clean):
                            matched_adjs.append(a)
                        # 8. Ốp đá granit (+3.600.000)
                        elif any(k in combined_clean for k in ["op da granit", "da granit", "op da granite", "da granite", "hoa cuong", "op granit"]) and ("granit" in a_clean and "nhan tao" not in a_clean and "gach" not in a_clean):
                            matched_adjs.append(a)
                        # 9. Ốp đá cẩm thạch (+1.680.000)
                        elif any(k in combined_clean for k in ["cam thach", "da cam thach", "op da cam thach"]) and "cam thach" in a_clean:
                            matched_adjs.append(a)
                        # 10. Ốp gạch Granit nhân tạo (+1.200.000)
                        elif any(k in combined_clean for k in ["granit nhan tao", "granite nhan tao", "gach granit", "gach granite"]) and "nhan tao" in a_clean:
                            matched_adjs.append(a)
                        # 11. Ốp gạch Ceramic (+450.000)
                        elif any(k in combined_clean for k in ["ceramic", "gach ceramic", "op ceramic", "op gach men", "gach men"]) and "ceramic" in a_clean:
                            matched_adjs.append(a)
                        # 12. Sơn giả đá (+600.000)
                        elif any(k in combined_clean for k in ["son gia da", "gia da"]) and ("son gia da" in a_clean or "gia da" in a_clean):
                            matched_adjs.append(a)
                        # 13. Sơn giả gỗ (+900.000)
                        elif any(k in combined_clean for k in ["son gia go", "gia go"]) and ("son gia go" in a_clean or "gia go" in a_clean):
                            matched_adjs.append(a)
                        # 14. Quét vôi (-114.000)
                        elif any(k in combined_clean for k in ["quet voi", "voi ve", "quet voi ve"]) and "quet voi" in a_clean:
                            matched_adjs.append(a)

        # 4. Cánh cổng các loại (QĐ 46 Mục 7.3: 7.3.1 - 7.3.9)
        elif is_canh_cong:
            # Nguyên tắc 1: Tách tầng ngữ nghĩa - Quy cách chỉ chọn nhánh con
            target_code = "7.3.6"
            if "b40" in combined_clean or "luoi" in combined_clean:
                target_code = "7.3.8"
                if "thep ong" in combined_clean and "thep hop" not in combined_clean:
                    custom_name = "Cánh cổng khung thép ống, đan lưới B40"
                elif "thep hop" in combined_clean and "thep ong" not in combined_clean:
                    custom_name = "Cánh cổng khung thép hộp, đan lưới B40"
                else:
                    custom_name = "Cánh cổng khung thép ống, thép hộp, đan lưới B40"

                cat_it = next((it for it in self.repo.raw_items if str(it.get("code", "")).strip() == "7.3.8" or str(it.get("stt", "")).strip() == "7.3.8"), None)
                p_738 = float(cat_it.get("price", 362000.0)) if cat_it else 362000.0
                block = MainItemBlock(
                    name=custom_name,
                    code="7.3.8",
                    unit="m²",
                    qty=qty,
                    qty_expr=qty_expr,
                    price=p_738,
                    section="II",
                    he_so=self.default_he_so_nha,
                    raw_item=cat_it,
                    notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
                )
                return MatchResult(raw, block, 0.95, f"Khớp '{custom_name}' (QĐ 46 Mục 7.3.8 - {format_currency(p_738)}/m²)")
            elif "thep dac" in combined_clean and not any(k in combined_clean for k in ["thep ban", "ma kem", "hop den"]):
                target_code = "7.3.9"
            elif "inox" in combined_clean:
                if any(d in combined_clean for d in ["10x5", "5x10", "10 x 5", "5 x 10"]):
                    target_code = "7.3.1"
                else:
                    target_code = "7.3.2"
            elif any(k in combined_clean for k in ["hop den", "thep hop den"]) or ("den" in combined_clean and not any(k in combined_clean for k in ["ma kem", "son tinh dien"])):
                if any(d in combined_clean for d in ["10x5", "5x10", "10 x 5", "5 x 10"]):
                    target_code = "7.3.3"
                else:
                    target_code = "7.3.4"
            else: # Thép bản mạ kẽm sơn tĩnh điện
                if any(d in combined_clean for d in ["10x5", "5x10", "10 x 5", "5 x 10"]):
                    target_code = "7.3.5"
                elif any(d in combined_clean for d in ["6x3", "3x6", "6 x 3", "3 x 6"]):
                    target_code = "7.3.7"
                else:
                    target_code = "7.3.6"

            for it in self.repo.raw_items:
                if str(it.get("code", "")).strip() == target_code or str(it.get("stt", "")).strip() == target_code:
                    cat_item = it
                    break

            if not cat_item:
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if target_code == "7.3.6" and "thép bản mạ kẽm" in it_name and "8x4" in it_name:
                        cat_item = it
                        break
                    elif target_code == "7.3.5" and "thép bản mạ kẽm" in it_name and "10x5" in it_name:
                        cat_item = it
                        break
                    elif target_code == "7.3.7" and "thép bản mạ kẽm" in it_name and "6x3" in it_name:
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp 'Cánh cổng QĐ 46 Mục {target_code}'"
                base_p = float(cat_item.get("price", 0.0))

                # Adjustments for 7.3.1 - 7.3.7 (Gap adjustments: standard is <= 3cm)
                if target_code in ["7.3.1", "7.3.2", "7.3.3", "7.3.4", "7.3.5", "7.3.6", "7.3.7"]:
                    m_gap = re.search(r'khoang\s*(?:ho|cach)\s*(?:giua\s*(?:cac\s*)?song\s*)?([0-9]+(?:[.,][0-9]+)?)\s*cm', combined_clean)
                    if m_gap:
                        try:
                            gap_val = float(m_gap.group(1).replace(',', '.'))
                            if gap_val > 3.0:
                                delta = gap_val - 3.0
                                delta_str = f"{int(delta)}" if delta.is_integer() else f"{delta:g}".replace('.', ',')
                                if delta <= 10.0:
                                    pct = 4.0 * delta
                                    adj_val = -rounded_vnd(base_p * (pct / 100.0))
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng thêm từ 1 đến 10 cm: Giảm 4% đơn giá trên cho 1cm Tăng. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*{format_expression_number(pct)}%"
                                    })
                                elif delta <= 15.0:
                                    adj_val = -rounded_vnd(base_p * 0.39)
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng trên 10: Giảm 39% đơn giá trên. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*39%"
                                    })
                                else:
                                    adj_val = -rounded_vnd(base_p * 0.45)
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng trên 15: Giảm 45% đơn giá trên. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*45%"
                                    })
                        except Exception:
                            pass

                    # Other adjustments for 7.3.5 - 7.3.7
                    if target_code in ["7.3.5", "7.3.6", "7.3.7"]:
                        if is_unpainted or any(k in combined_clean for k in ["khong son", "chua son", "chua phun son"]):
                            matched_adjs.append({
                                "name": "- Nếu không sơn: Giảm 200.000 đ/m²",
                                "code": target_code,
                                "unit": "m²",
                                "price": -200000.0
                            })
                        if "cnc" in combined_clean:
                            matched_adjs.append({
                                "name": "- Nếu cánh cổng không làm song thép hộp mà làm bằng thép tấm cắt CNC: Tăng 100.000 đ/m²",
                                "code": target_code,
                                "unit": "m²",
                                "price": 100000.0
                            })
                    # Adjustments for 7.3.3 - 7.3.4 (Thép hộp đen)
                    elif target_code in ["7.3.3", "7.3.4"]:
                        if "son tinh dien" in combined_clean:
                            matched_adjs.append({
                                "name": "- Nếu có sơn tĩnh điện: Tăng 180.000 đ/m²",
                                "code": target_code,
                                "unit": "m²",
                                "price": 180000.0
                            })
                        elif "co son" in combined_clean or ("son" in combined_clean and not is_unpainted):
                            matched_adjs.append({
                                "name": "- Nếu có sơn: Tăng 60.000 đ/m²",
                                "code": target_code,
                                "unit": "m²",
                                "price": 60000.0
                            })

        # 5. Diềm mái che (QĐ 46 Mục 5.diem - Mục chính 120.000 đ/m²)
        elif is_diem_mai:
            for it in self.repo.raw_items:
                if it.get("name") == "Diềm mái che":
                    cat_item = it
                    break
            if not cat_item:
                cat_item = {
                    "name": "Diềm mái che",
                    "unit": "m²",
                    "price": 120000.0,
                    "code": "5.diem",
                    "category": "PL01 - V. CÔNG TRÌNH XÂY DỰNG, VẬT KIẾN TRÚC KHÁC"
                }
            explanation = "Khớp 'Diềm mái che' (QĐ 46 Mục 5.diem)"

        # 6. Mái che các loại (QĐ 46 Mục 5: 5.1 đến 5.8)
        elif is_mai_che:
            target_code = "5.6"  # Default: Cột BTCT hoặc gỗ nhóm IV; khung sườn bằng gỗ nhóm IV trở xuống...
            if "con son" in combined_clean or "khong cot" in combined_clean:
                target_code = "5.2"
            elif any(k in combined_clean for k in ["tre nua", "tranh phu tam", "che nang"]):
                target_code = "5.8"
            elif ("thep ong" in combined_clean or "ong thep" in combined_clean) and any(k in combined_clean for k in ["khung go", "go nhom iv", "go nhom 4", "khung suon bang go"]):
                target_code = "5.7"
            elif ("thep ong" in combined_clean or "ong thep" in combined_clean or "hop thep" in combined_clean) and not any(k in combined_clean for k in ["go nhom", "khung suon bang go"]):
                target_code = "5.1"
            elif any(k in combined_clean for k in ["nhom ii-iii", "nhom 2-3", "nhom 2", "nhom 3"]):
                if "btct" in combined_clean:
                    target_code = "5.3"
                elif "cot go nhom iv" in combined_clean or "cot go nhom 4" in combined_clean:
                    target_code = "5.4"
                else:
                    target_code = "5.5"
            else:
                target_code = "5.6"

            for it in self.repo.raw_items:
                if str(it.get("code", "")).strip() == target_code:
                    cat_item = it
                    break

            if not cat_item:
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if it_name.startswith("Cột BTCT hoặc gỗ nhóm IV") and "lợp tôn màu" in it_name:
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp 'Mái che QĐ 46 Mục {target_code}'"

                # Detect adjustments for Scope 5.1 - 5.8
                _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(
                    MainItemBlock(name=cat_item["name"], raw_item=cat_item)
                )
                for a in avail_adjs:
                    a_clean = remove_accents(a.get("name", "")).lower()
                    # 1. Fibro XM (-65.000)
                    if ("fibro" in combined_clean or "xi mang" in combined_clean) and "fibro" in a_clean:
                        matched_adjs.append(a)
                    # 2. Kính cường lực (+400.000)
                    elif ("kinh cuong luc" in combined_clean or "kinh" in combined_clean) and "kinh cuong luc" in a_clean:
                        matched_adjs.append(a)
                    # 3. Tấm nhựa thông minh Olympic (+1.050.000)
                    elif ("olympic" in combined_clean or "thong minh" in combined_clean) and "olympic" in a_clean:
                        matched_adjs.append(a)
                    # 4. Tôn xốp cách nhiệt (+100.000)
                    elif ("ton xop" in combined_clean or "cach nhiet" in combined_clean) and "xop cach nhiet" in a_clean:
                        matched_adjs.append(a)
                    # 5. Tôn có lớp chống nóng (+20.000)
                    elif "chong nong" in combined_clean and "chong nong" in a_clean:
                        matched_adjs.append(a)
                    # 6. Tôn nhựa lấy sáng (-60.000)
                    elif "lay sang" in combined_clean and "lay sang" in a_clean:
                        matched_adjs.append(a)
                    # 7. Lợp tranh (-97.000)
                    elif "tranh" in combined_clean and "lop tranh" in a_clean:
                        matched_adjs.append(a)
                    # 8. Mái bạt xếp lượn sóng di động (-40.000)
                    elif ("bat xep" in combined_clean or "luon song" in combined_clean) and "luon song" in a_clean:
                        matched_adjs.append(a)
                    # 9. Bạt xác rắn (-120.000)
                    elif "xac ran" in combined_clean and "xac ran" in a_clean:
                        matched_adjs.append(a)
                    # 10. Không lợp mái (-140.000)
                    elif ("khong lop mai" in combined_clean or "khong mai" in combined_clean) and "khong lop mai" in a_clean:
                        matched_adjs.append(a)

        # 7. Nhà tắm nhà tiểu đơn giản (QĐ 46 Mục 3.4) & Công trình vệ sinh (Mục 3)
        elif is_sanitary_asset:
            # 1. Nhà vệ sinh ủ ngăn (Mục 3.2 - 2.748.000 đ/m² XD)
            if any(k in combined_clean for k in ["u ngan", "ho chua ngan"]):
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if str(it.get("stt", "")).strip() == "3.2" and "PL01 - V" in it.get("category", ""):
                        cat_item = it
                        break
                    elif "ủ ngăn" in it_name or "u ngan" in remove_accents(it_name).lower():
                        cat_item = it
                        break
                if not cat_item:
                    cat_item = {
                        "stt": "3.2",
                        "code": "3.2",
                        "scope": "3.2",
                        "type": "Mục chính",
                        "name": "Nhà vệ sinh ủ ngăn: xây tường gạch liên kết hố chứa ngăn bằng bê tông tấm đan BTCT, mái lợp Fibro xi măng, tường trát xi măng, cửa pano ván ghép nhóm V-VI:",
                        "unit": "m² XD",
                        "price": 2748000.0,
                        "category": "PL01 - V. CÔNG TRÌNH XÂY DỰNG, VẬT KIẾN TRÚC KHÁC"
                    }
                explanation = "Khớp 'Nhà vệ sinh ủ ngăn' (QĐ 46 Mục 3.2)"
            # 2. Nhà tắm nhà tiểu đơn giản (Mục 3.4 - 1.690.000 đ/m² XD)
            elif any(k in combined_clean for k in ["tam tieu", "nha tam", "nha tieu", "don gian"]) and not any(k in combined_clean for k in ["khep kin", "doc lap", "ham phot", "be phot", "be tu hoai", "thep hop"]):
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if str(it.get("stt", "")).strip() == "3.4" and "PL01 - V" in it.get("category", ""):
                        cat_item = it
                        break
                    elif it_name.startswith("Nhà tắm nhà tiểu đơn giản"):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Nhà tắm nhà tiểu đơn giản' (QĐ 46 Mục 3.4)"
            # 3. Nhà vệ sinh khung thép tôn (Mục 3.5 - 1.010.000 đ/m² XD)
            elif any(k in combined_clean for k in ["thep hop", "vach ton", "khung thep"]):
                for it in self.repo.raw_items:
                    if str(it.get("stt", "")).strip() == "3.5" and "PL01 - V" in it.get("category", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Nhà tắm, nhà vệ sinh khung thép' (QĐ 46 Mục 3.5)"
            # 4. Vệ sinh tạm (Mục 3.3 - 350.000 đ/m² XD)
            elif any(k in combined_clean for k in ["tam bo", "tranh tre", "phen nua", "ho xi"]):
                for it in self.repo.raw_items:
                    if str(it.get("stt", "")).strip() == "3.3" and "PL01 - V" in it.get("category", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Công trình vệ sinh tạm' (QĐ 46 Mục 3.3)"
            # 5. Công trình vệ sinh độc lập (Mục 3.1 - 4.457.000 đ/m² XD)
            else:
                for it in self.repo.raw_items:
                    if str(it.get("stt", "")).strip() == "3.1" and "PL01 - V" in it.get("category", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Công trình vệ sinh độc lập' (QĐ 46 Mục 3.1)"

        # 8. Móng tường rào / Móng hàng rào xây đá hộc (QĐ 46 Mục 10.4)
        elif is_mong_hang_rao:
            block = MainItemBlock(
                name="Móng hàng rào xây đá hộc",
                code="10.4",
                unit="m³",
                qty=qty,
                qty_expr=qty_expr,
                price=1420000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Móng hàng rào xây đá hộc' (1.420.000 đ/m³)")

        # 9. Thân hàng rào xây gạch (taplo, gạch đặc, v.v.) & Đốc (tường đốc, đốc nhà) (QĐ 46 Mục 10.1)
        elif is_than_hang_rao:
            for it in self.repo.raw_items:
                it_name = it.get("name", "")
                if "Thân hàng rào xây bằng gạch đặc 110" in it_name:
                    cat_item = it
                    break
            if cat_item:
                if not any(k in ten_clean for k in ["hang rao", "tuong rao"]):
                    orig_alias = clean_ten.strip()
                    if orig_alias and f"({orig_alias})" not in cat_item.get("name", ""):
                        cat_item = dict(cat_item)
                        cat_item["name"] = f"{cat_item['name']} ({orig_alias})"

                explanation = "Khớp 'Thân hàng rào xây gạch' (QĐ 46 Mục 10.1)"
                _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(
                    MainItemBlock(name=cat_item["name"], raw_item=cat_item)
                )
                for a in avail_adjs:
                    a_name_clean = remove_accents(a.get("name", "")).lower()
                    # 1. Đổ trụ BTCT (+110.000)
                    if ("tru btct" in combined_clean or "do tru btct" in combined_clean) and "tru btct" in a_name_clean:
                        matched_adjs.append(a)
                    # 2. Giằng khóa BTCT, dán ngói (+180.000)
                    elif ("giang khoa" in combined_clean or "dan ngoi" in combined_clean) and "giang khoa" in a_name_clean:
                        matched_adjs.append(a)
                    # 3. Bổ trụ gạch 350 (+28.000)
                    elif ("bo tru" in combined_clean or "tru" in combined_clean) and "350" in combined_clean and "350" in a_name_clean:
                        matched_adjs.append(a)
                    # 4. Gạch đặc 220 (+95.000)
                    elif "220" in combined_clean and "dac" in combined_clean and "gach dac 220" in a_name_clean:
                        matched_adjs.append(a)
                    # 5. Gạch lỗ 220 (+95.000)
                    elif "220" in combined_clean and "lo" in combined_clean and "dac" not in combined_clean and "gach lo 220" in a_name_clean:
                        matched_adjs.append(a)
                    # 6. Gạch đặc 150 (+75.000)
                    elif "150" in combined_clean and "dac" in combined_clean and "gach dac 150" in a_name_clean:
                        matched_adjs.append(a)
                    # 7. Gạch 2 lỗ 110 (-34.000)
                    elif "2 lo" in combined_clean and "gach 2 lo" in a_name_clean:
                        matched_adjs.append(a)
                    # 8. Gạch không nung 110 (-54.000)
                    elif "khong nung" in combined_clean and "khong nung" in a_name_clean:
                        matched_adjs.append(a)
                    # 9. Gạch 4-6 lỗ 150 (-10.000)
                    elif ("4-6 lo 150" in combined_clean or ("6 lo" in combined_clean and "150" in combined_clean)) and "4-6 lo 150" in a_name_clean:
                        matched_adjs.append(a)
                    # 10. Gạch 4-6 lỗ 110 (-36.500)
                    elif (
                        bool(re.search(r'(?:4\s*[-–—/]\s*6|4|6)\s*lo', combined_clean)) or
                        any(k in combined_clean for k in ["4-6 lo", "4 - 6 lo", "4–6 lo", "4/6 lo", "4 lo", "6 lo", "gach 4-6", "gach 4 - 6", "gach lo 110", "gach lo"])
                    ) and "150" not in combined_clean and "220" not in combined_clean and "2 lo" not in combined_clean and "4-6 lo 110" in a_name_clean:
                        matched_adjs.append(a)
                    # 11. Gạch táp lô 150 (-28.000)
                    elif ("taplo 150" in combined_clean or "tap lo 150" in combined_clean or ("taplo" in combined_clean and "150" in combined_clean)) and "tap lo 150" in a_name_clean:
                        matched_adjs.append(a)
                    # 12. Gạch táp lô 100 (-58.000)
                    elif ("taplo" in combined_clean or "tap lo" in combined_clean) and "150" not in combined_clean and "tap lo 100" in a_name_clean:
                        matched_adjs.append(a)
                    # 13. Đá quả tự nhiên (-45.600)
                    elif "da qua" in combined_clean and "da qua" in a_name_clean:
                        matched_adjs.append(a)
                    # 14. Không trát 1 mặt (-65.000) (Trát 1 mặt = 1 mặt còn lại không trát)
                    elif (
                        any(k in combined_clean for k in [
                            "khong trat 1 mat", "1 mat khong trat", "khong trat mot mat", "mot mat khong trat", "khong trat 01 mat", "01 mat khong trat",
                            "trat 1 mat", "1 mat trat", "trat mot mat", "mot mat trat", "trat 01 mat", "01 mat trat", "chi trat 1 mat", "chi trat mot mat"
                        ]) or bool(re.search(r'\btrat\s*(?:vxm\s*)?(?:1|01|mot)\s*mat\b|\b(?:1|01|mot)\s*mat\s*(?:vxm\s*)?trat\b', combined_clean))
                    ) and not any(k in combined_clean for k in ["trat 2 mat", "2 mat trat", "trat hai mat", "hai mat trat", "khong trat 2 mat", "2 mat khong trat"]) and "khong trat 1 mat" in a_name_clean:
                        matched_adjs.append(a)
                    # 15. Không trát 2 mặt (-130.000)
                    elif (
                        any(k in combined_clean for k in ["khong trat 2 mat", "2 mat khong trat", "khong trat hai mat", "hai mat khong trat"]) or
                        ("khong trat" in combined_clean and not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat"])) or
                        ("chua trat" in combined_clean and not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat"]))
                    ) and "khong trat 2 mat" in a_name_clean:
                        matched_adjs.append(a)
                    # 16. Vôi ve 1 mặt (+10.000)
                    elif any(k in combined_clean for k in [
                        "voi ve 1 mat", "1 mat voi ve", "voi 1 mat", "1 mat voi", "quet voi 1 mat", "1 mat quet voi", "voi ve mot mat", "mot mat voi ve", "voi ve 01 mat", "01 mat voi ve"
                    ]) and "voi ve 1 mat" in a_name_clean:
                        matched_adjs.append(a)
                    # 17. Vôi ve 2 mặt (+20.000)
                    elif (
                        any(k in combined_clean for k in [
                            "voi ve 2 mat", "2 mat voi ve", "voi 2 mat", "2 mat voi", "quet voi 2 mat", "2 mat quet voi", "voi ve hai mat", "hai mat voi ve", "voi ve 02 mat", "02 mat voi ve"
                        ]) or (
                            ("voi ve" in combined_clean or "quet voi" in combined_clean)
                            and not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat"])
                        )
                    ) and "voi ve 2 mat" in a_name_clean:
                        matched_adjs.append(a)
                    # 18. Sơn 1 mặt (+30.000)
                    elif not is_unpainted and any(k in combined_clean for k in ["son 1 mat", "1 mat son", "son mot mat", "mot mat son", "son 01 mat", "01 mat son", "quet son 1 mat"]) and "son 1 mat" in a_name_clean:
                        matched_adjs.append(a)
                    # 19. Sơn 2 mặt (+60.000)
                    elif not is_unpainted and (
                        any(k in combined_clean for k in ["son 2 mat", "2 mat son", "son hai mat", "hai mat son", "son 02 mat", "02 mat son", "quet son 2 mat"]) or
                        ("son" in combined_clean and not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat", "mai che", "canh cong"]))
                    ) and "son 2 mat" in a_name_clean:
                        matched_adjs.append(a)

        # 10. Hàng rào thép / inox chấn song (QĐ 46 Mục 10.5, 10.6, 10.7) - LUẬT TỔNG QUÁT CỦA HÀNG RÀO KIM LOẠI
        # Bắt buộc: Phải đứng SAU B40 và Dây thép gai, và có guardrail phủ định EXCLUDE_FOR_STEEL_FENCE
        elif is_hang_rao_kim_loai:
            target_code = "10.6"
            if "inox" in combined_clean:
                target_code = "10.7"
            elif any(k in combined_clean for k in ["vuong dac", "thep vuong", "thep tron"]):
                target_code = "10.5"
            else:
                target_code = "10.6"

            for it in self.repo.raw_items:
                if str(it.get("code", "")).strip() == target_code:
                    cat_item = it
                    break

            if not cat_item:
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if target_code == "10.6" and "thép hộp hàn liên kết" in it_name:
                        cat_item = it
                        break
                    elif target_code == "10.5" and "thép vuông đặc" in it_name:
                        cat_item = it
                        break
                    elif target_code == "10.7" and "inox" in it_name:
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp 'Hàng rào thép/inox QĐ 46 Mục {target_code}'"
                base_p = float(cat_item.get("price", 0.0))

                # Adjustments for 10.3 - 10.6
                if target_code in ["10.5", "10.6"]:
                    m_gap = re.search(r'khoang\s*(?:ho|cach)\s*(?:giua\s*(?:2\s*)?thanh\s*)?([0-9]+(?:[.,][0-9]+)?)\s*cm', combined_clean)
                    if m_gap:
                        try:
                            gap_val = float(m_gap.group(1).replace(',', '.'))
                            if gap_val > 2.0:
                                delta = gap_val - 2.0
                                delta_str = f"{int(delta)}" if delta.is_integer() else f"{delta:g}".replace('.', ',')
                                if delta <= 10.0:
                                    pct = 3.0 * delta
                                    adj_val = -rounded_vnd(base_p * (pct / 100.0))
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng thêm từ 1 đến 10 cm: Giảm 3% đơn giá trên cho 1cm Tăng. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*{format_expression_number(pct)}%"
                                    })
                                elif delta <= 15.0:
                                    adj_val = -rounded_vnd(base_p * 0.40)
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng trên 10: Giảm 40% đơn giá trên. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*40%"
                                    })
                                else:
                                    adj_val = -rounded_vnd(base_p * 0.50)
                                    matched_adjs.append({
                                        "name": f"- Nếu khoảng hở Tăng trên 15: Giảm 50% đơn giá trên. (Tăng {delta_str}cm)",
                                        "code": target_code,
                                        "unit": "m²",
                                        "price": float(adj_val),
                                        "price_expr": f"-{format_expression_number(base_p)}*50%"
                                    })
                        except Exception:
                            pass

                    # Paint adjustment
                    if "son tinh dien" in combined_clean:
                        matched_adjs.append({
                            "name": "- Nếu sơn tĩnh điện: Tăng 70.000 đ/m²",
                            "code": target_code,
                            "unit": "m²",
                            "price": 70000.0
                        })
                    elif "co son" in combined_clean or ("phun son" in combined_clean and not is_unpainted):
                        matched_adjs.append({
                            "name": "- Nếu có sơn: Tăng 40.000 đ/m²",
                            "code": target_code,
                            "unit": "m²",
                            "price": 40000.0
                        })

        # 11. Sân, mặt đường bê tông đá dăm, cuội sỏi các loại (QĐ 46 Mục 24)
        elif is_yard_or_road and (
            any(k in combined_clean for k in ["da dam", "cuoi soi", "da cuoi", "mac 200", "mac 250", "day 5cm", "day 10cm", "day 12cm", "day 15cm", "day 20cm", "lang nhua"])
            or ("be tong" in combined_clean and any(k in combined_clean for k in ["day 5", "day 10", "day 12", "day 15", "day 20", "mac 200", "mac 250"]))
        ) and not any(k in ten_clean for k in ["lat ", "lat gach", "ceramic", "gach", "men", "granit", "block", "la dua", "terrazzo", "op "]) and not any(k in combined_clean for k in ["ceramic", "gach ceramic", "lat gach", "gach block", "gach la dua", "gach dat nung", "gach xi mang", "gach xm", "gach terrazzo"]):
            if "lang nhua" in combined_clean:
                target_rate = "1,8"
                if "5,5" in combined_clean or "5.5" in combined_clean:
                    target_rate = "5,5"
                elif "4,5" in combined_clean or "4.5" in combined_clean:
                    target_rate = "4,5"
                elif "3kg" in combined_clean or "3 kg" in combined_clean:
                    target_rate = "3"
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if "láng nhựa" in it_name and f"{target_rate}kg" in it_name:
                        cat_item = it
                        break
                if cat_item:
                    explanation = f"Khớp 'Mặt đường đá dăm láng nhựa {target_rate}kg/m²' (QĐ 46 Mục 24)"
            else:
                is_mac250 = "250" in combined_clean
                m_thick = re.search(r'(?:day|d\u00e0y|\bd\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm|p)?', combined_clean)
                thick_val = 5.0
                if m_thick:
                    thick_val = float(m_thick.group(1).replace(',', '.'))
                elif "10cm" in combined_clean or "10 cm" in combined_clean:
                    thick_val = 10.0
                elif "5cm" in combined_clean or "5 cm" in combined_clean:
                    thick_val = 5.0
                elif "12cm" in combined_clean or "12 cm" in combined_clean:
                    thick_val = 12.0
                elif "15cm" in combined_clean or "15 cm" in combined_clean:
                    thick_val = 15.0
                elif "20cm" in combined_clean or "20 cm" in combined_clean:
                    thick_val = 20.0

                thick_str = f"{int(thick_val)}cm" if thick_val == int(thick_val) else f"{thick_val:g}cm"
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if str(it.get("stt", "")).strip().rstrip(".") == "24" or str(it.get("scope", "")).strip().rstrip(".") == "24":
                        if f"dày {thick_str}" in it_name or f"dày {int(thick_val)}cm" in it_name:
                            if is_mac250 and "250" in it_name:
                                cat_item = it
                                break
                            elif not is_mac250 and ("200" in it_name or "250" not in it_name):
                                cat_item = it
                                break
                if not cat_item:
                    for it in self.repo.raw_items:
                        it_name = it.get("name", "")
                        if (str(it.get("stt", "")).strip().rstrip(".") == "24" or str(it.get("scope", "")).strip().rstrip(".") == "24") and "bê tông đá dăm" in it_name:
                            if f"{int(thick_val)}cm" in it_name:
                                cat_item = it
                                break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 24)"

        # 12. Bể nước / Bể phốt / Bể chứa (QĐ 46 Mục 28)
        elif is_water_tank:
            # Check concrete pipe vs masonry brick
            if any(k in combined_clean for k in ["ong be tong", "ong bi", "ong duc san", "ong"]) or ("be tong" in combined_clean and any(k in combined_clean for k in ["ong", "bi", "the tich 1m3"])):
                target_name = "Bể nước Bê tông mác 200 bằng ống bê tông, thể tích 1m3/ống"
                if "be phot" in combined_clean:
                    target_name = "Bể phốt Bê tông mác 200 bằng ống bê tông, thể tích 1m3/ống"
                for it in self.repo.raw_items:
                    if target_name in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 28)"
                    # Check adjustments: chìm (+350k), không nắp (-260k)
                    _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(MainItemBlock(name=cat_item["name"], raw_item=cat_item))
                    for a in avail_adjs:
                        a_clean = remove_accents(a.get("name", "")).lower()
                        if "chim" in combined_clean and "chim" in a_clean:
                            matched_adjs.append(a)
                        elif any(k in combined_clean for k in ["khong nap", "khong co nap", "be ho", "chua co nap", "chua lam nap", "chua day nap", "khong nap day"]) and ("khong co nap" in a_clean or "khong nap" in a_clean):
                            matched_adjs.append(a)
            elif "be phot" in combined_clean:
                for it in self.repo.raw_items:
                    if "Bể phốt xây gạch chỉ 220" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Bể phốt xây gạch chỉ 220' (QĐ 46)"
            else: # Bể nước xây gạch
                is_submerged = "chim" in combined_clean
                target_prefix = "Bể nước đặt chìm" if is_submerged else "Bể nước đặt nổi"
                for it in self.repo.raw_items:
                    if it.get("name", "").startswith(target_prefix):
                        cat_item = it
                        break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46)"

        # 13. Công trình liền kề (QĐ 46 Mục 4.6: 2.300.000 đ/m² XD)
        elif (
            not any(k in ten_clean for k in ["cot cong", "tru cong", "cong xay", "canh cong", "cong"])
            and not any(k in combined_clean for k in ["cot cong", "tru cong", "canh cong"])
            and (
                "cong trinh lien ke" in combined_clean
                or (bool(re.search(r'\blien ke\b', combined_clean)) and any(k in combined_clean for k in ["giap nha", "nha chinh", "tuong", "mong", "hoc", "mai"]))
                or ten_clean.startswith(("cong trinh lien ke", "nha lien ke"))
            )
        ):
            for it in self.repo.raw_items:
                if str(it.get("stt", "")).strip() == "4.6" and "liền kề" in it.get("name", "").lower():
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    if "liền kề" in it.get("name", "").lower() and int(it.get("price", 0)) == 2300000:
                        cat_item = it
                        break
            if cat_item:
                explanation = "Khớp 'Công trình liền kề' (QĐ 46 Mục 4.6 - 2.300.000 đ/m² XD)"

        # 1.1.9 Vách ngăn, vách ốp, vách thưng (QĐ 46 Mục 19)
        elif any(k in ten_clean for k in ["vach ", "vach ngan", "vach op", "vach thung"]) or (
            ten_clean.startswith("vach") and not any(k in ten_clean for k in ["nha ", "chuong "])
        ) or (
            "vach" in ten_clean and any(k in combined_clean for k in ["nhom", "kinh", "thach cao", "alu", "nhua", "go", "van", "tre", "nua", "khung"])
        ) or any(k in combined_clean for k in ["vach ngan", "vach op", "vach thung"]):
            target_name = None

            # 1. Vách ngăn bằng khung nhôm lá, kính 5-8mm (484.000 đ/m²)
            if any(k in combined_clean for k in [
                "nhom kinh", "nhom la", "khung nhom", "kinh 5-8mm", "kinh 5-8",
                "kinh 5mm", "kinh 8mm", "nhom la, kinh", "nhom kinh loai thuong",
                "nhom co", "kinh khung nhom", "nhom", "kinh"
            ]):
                target_name = "Vách ngăn bằng khung nhôm lá, kính 5-8mm"

            # 2. Vách thạch cao
            elif "thach cao" in combined_clean:
                if any(k in combined_clean for k in ["cach am", "chong am"]):
                    target_name = "Vách thạch cao cách âm 2 mặt, khung xương bằng thép"
                else:
                    target_name = "Vách thạch cao 2 mặt loại thường, khung xương bằng thép"

            # 3. Vách Alcorest / Aluminium
            elif any(k in combined_clean for k in ["alcorest", "alcolest", "alu", "aluminium"]):
                if any(k in combined_clean for k in ["op alu", "op alcorest", "cao cap"]):
                    target_name = "Vách ốp alcorest cao cấp, khung xương sắt hộp"
                else:
                    target_name = "Vách ngăn tấm aluminium, khung xương thép hộp"

            # 4. Vách ốp nhựa / Vách ngăn tấm nhựa
            elif "nhua" in combined_clean:
                if any(k in combined_clean for k in ["cao cap", "nhua cao cap"]):
                    target_name = "Vách ốp nhựa cao cấp; khung xương sắt tròn, sắt hộp"
                elif any(k in combined_clean for k in ["op nhua", "pho thong", "nhua pho thong"]):
                    target_name = "Vách ốp nhựa phổ thông; khung xương sắt tròn, sắt hộp"
                else:
                    target_name = "Vách ngăn bằng tấm nhựa, khung sắt tròn, sắt hộp"

            # 5. Vách gỗ / ván
            elif any(k in combined_clean for k in ["go doi", "doi day 2cm", "doi 2cm"]):
                target_name = "Vách ngăn bằng gỗ dỗi dày 2cm"
            elif any(k in combined_clean for k in ["van ep", "van"]):
                target_name = "Vách ngăn bằng ván ép"
            elif any(k in combined_clean for k in ["go nhom 2", "nhom 2", "nhom ii"]):
                target_name = "Vách thưng bằng gỗ nhóm 2"
            elif any(k in combined_clean for k in ["go nhom 3", "go nhom 4", "nhom 3", "nhom 4", "nhom iii", "nhom iv", "nhom 3-4"]):
                target_name = "Vách thưng bằng gỗ nhóm 3-4"
            elif any(k in combined_clean for k in ["go nhom 5", "go nhom 6", "nhom 5", "nhom 6", "nhom v", "nhom vi", "nhom 5-6"]):
                target_name = "Vách thưng bằng gỗ nhóm 5-6"
            elif any(k in combined_clean for k in ["phen tre", "phen nua", "tre nua", "phen"]):
                target_name = "Vách thưng bằng phên tre nứa các loại"
            else:
                target_name = "Vách ngăn bằng khung nhôm lá, kính 5-8mm"

            if target_name:
                for it in self.repo.raw_items:
                    if str(it.get("code", "")).strip() == "19" or str(it.get("stt", "")).strip() == "19":
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 19)"

        # 1.2 Bao che các loại (QĐ 46 Mục 19)
        elif "bao che" in combined_clean and "khong bao che" not in combined_clean and not is_chuong_trai and not is_res_house and not any(k in ten_clean for k in ["nha ", "nha 1", "nha 2", "nha 3", "nha 4", "biet thu", "hang rao", "tuong rao", "canh cong", "cot cong", "tru cong"]):
            if "ton" in combined_clean:
                if any(k in combined_clean for k in ["go", "khung go"]):
                    target_name = "Bao che tôn khung gỗ"
                else:  # khung thép, sắt tròn, sắt hộp, hoặc mặc định
                    target_name = "Bao che tôn, khung xương bằng sắt tròn, sắt hộp"
            elif any(k in combined_clean for k in ["b40", "luoi b40"]):
                if any(k in combined_clean for k in ["thep", "sat", "khung thep", "khung sat", "thep hop", "thep tron"]):
                    target_name = "Bao che lưới B40, khung thép hộp hoặc théo tròn"
                else:
                    target_name = "Bao che lưới B40 khung gỗ 5x6"
            elif any(k in combined_clean for k in ["mat cao", "luoi thep mat cao"]):
                target_name = "Bao che bằng tấm lưới thép mắt cáo có khung gỗ"
            elif any(k in combined_clean for k in ["nhua", "tam nhua"]):
                target_name = "Bao che bằng tấm nhựa, khung gỗ"
            elif any(k in combined_clean for k in ["fibro", "fi bro", "fibo", "fi bo"]):
                target_name = "Bao che bằng fibro ép khung gỗ"
            elif any(k in combined_clean for k in ["van", "van ghep"]):
                target_name = "Bao che ván ghép nẹp xung quanh"
            else:
                target_name = None

            if target_name:
                for it in self.repo.raw_items:
                    if str(it.get("code", "")).strip() == "19" or str(it.get("stt", "")).strip() == "19":
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 19)"

        # 1.3 Sân nền BT gạch vỡ, láng vữa XM mác 75 / 50
        elif (
            any(k in combined_clean for k in ["gach vo", "gach via", "gach via lang", "bt gach vo", "bt gach via"])
            or ("lang vua" in combined_clean and any(k in combined_clean for k in ["mac 75", "mac 50", "m75", "m50"]))
        ) and any(k in combined_clean for k in ["san", "nen", "lang"]):
            target_mac = "75" if "75" in combined_clean else "50"
            for it in self.repo.raw_items:
                it_name = it.get("name", "")
                if "Nền BT gạch vỡ" in it_name and f"mác {target_mac}" in it_name:
                    cat_item = it
                    break
            if cat_item:
                explanation = f"Khớp 'Nền BT gạch vỡ láng vữa XM mác {target_mac}' (QĐ 46 Mục 28)"

        # 1.3.1 Nền BT đá mạt hoặc đá xô bồ (QĐ 46 Mục 28 - 170.000 đ/m²)
        elif (
            any(k in combined_clean for k in ["da mat", "xo bo", "da xo bo", "be tong mat", "bt mat", "be tong da mat", "nen bt mat"])
            and not any(k in combined_clean for k in ["ban bep", "mat bep", "lien ke", "giap nha", "1 mat", "2 mat", "3 mat", "mat giap", "mat tien"])
        ) and any(k in ten_clean for k in ["nen", "san", "be tong", "bt", "da"]):
            for it in self.repo.raw_items:
                it_name = it.get("name", "")
                if "Nền BT đá mạt" in it_name or "đá xô bồ" in it_name:
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    it_clean = remove_accents(it.get("name", "")).lower()
                    if "da mat" in it_clean or "xo bo" in it_clean:
                        cat_item = it
                        break
            if cat_item:
                explanation = "Khớp 'Nền BT đá mạt hoặc đá xô bồ' (QĐ 46 Mục 28 - 170.000 đ/m²)"

        # 1.4 Các loại khối xây (QĐ 46 Mục 27: 800.000 - 1.950.000 đ/m³)
        elif not is_ot_kinh_doanh and not is_nha_tam and not any(k in ten_clean for k in EXCLUDE_FOR_GENERIC_MASONRY) and not bool(re.search(r'\b(?:nha|chuong|bep|nha kho|kiot|ot|quan)\b', ten_clean)) and (
            any(k in ten_clean for k in ["khoi xay", "tuong xay"]) or (
                ("xay gach" in ten_clean or "xay da hoc" in ten_clean or "xay taplo" in ten_clean or "xay tap lo" in ten_clean)
            ) or (
                "khoi" in ten_clean and "xay" in ten_clean
            ) or (
                dvt in ["m3", "m³"] and any(k in ten_clean for k in ["khoi xay", "tuong xay", "xay gach", "da hoc", "taplo", "tap lo"])
            )
        ):
            # 1. Khối xây táp lô (QĐ 46 Mục 27: 800.000 đ/m³) - Phải xét TRƯỚC để táp lô không bị ăn nhầm vào gạch lỗ!
            if any(k in combined_clean for k in ["taplo", "tap lo", "xi mang cat"]):
                for it in self.repo.raw_items:
                    if "Khối xây táp lô" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây táp lô' (QĐ 46 Mục 27 - 800.000 đ/m³)"

            # 2. Khối xây gạch 2 lỗ (QĐ 46 Mục 27: 1.667.000 đ/m³)
            elif any(k in combined_clean for k in ["2 lo", "hai lo", "gach 2 lo", "gach 2"]):
                for it in self.repo.raw_items:
                    if "Khối xây gạch 2 lỗ" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây gạch 2 lỗ' (QĐ 46 Mục 27 - 1.667.000 đ/m³)"

            # 3. Khối xây gạch 6 lỗ / 4-6 lỗ / 4 lỗ / gạch lỗ tuynel (QĐ 46 Mục 27: 1.455.000 đ/m³)
            elif any(k in combined_clean for k in ["6 lo", "4-6 lo", "4 - 6 lo", "4, 6 lo", "4,6 lo", "4 lo", "tuynel", "gach lo", "tuynel lo"]) and not any(k in combined_clean for k in ["taplo", "tap lo"]):
                for it in self.repo.raw_items:
                    if "Khối xây gạch 6 lỗ" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây gạch 6 lỗ (gạch 4-6 lỗ)' (QĐ 46 Mục 27 - 1.455.000 đ/m³)"

            # 4. Khối xây gạch không nung (QĐ 46 Mục 27: 1.432.000 đ/m³)
            elif any(k in combined_clean for k in ["khong nung", "ba vanh"]):
                for it in self.repo.raw_items:
                    if "Khối xây gạch không nung" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây gạch không nung' (QĐ 46 Mục 27 - 1.432.000 đ/m³)"

            # 5. Khối xây gạch đặc / gạch chỉ (QĐ 46 Mục 27: 1.950.000 đ/m³)
            elif any(k in combined_clean for k in ["gach dac", "gach chi", "dac"]):
                for it in self.repo.raw_items:
                    if "Khối xây gạch đặc" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây gạch đặc' (QĐ 46 Mục 27 - 1.950.000 đ/m³)"

            # 6. Khối xây đá hộc (QĐ 46 Mục 27: 1.065.000 đ/m³)
            elif any(k in combined_clean for k in ["da hoc", "da"]) and not any(k in combined_clean for k in ["mong", "ke"]):
                for it in self.repo.raw_items:
                    if "Khối xây đá hộc" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây đá hộc' (QĐ 46 Mục 27 - 1.065.000 đ/m³)"

            # 7. Mặc định nếu ghi chung chung là 'Khối xây gạch' / 'Xây gạch' (và không phải táp lô)
            elif "gach" in combined_clean and not any(k in combined_clean for k in ["taplo", "tap lo"]):
                for it in self.repo.raw_items:
                    if "Khối xây gạch 6 lỗ" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Khối xây gạch 6 lỗ' (QĐ 46 Mục 27 - 1.455.000 đ/m³)"


        # 1.4.3 Tắc môn xây bằng gạch chỉ
        elif "tac mon" in combined_clean or "binh phong" in combined_clean:
            block = MainItemBlock(
                name="Tắc môn xây bằng gạch chỉ tường 11",
                code="29.tm",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=1575000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Tắc môn xây gạch chỉ' (1.575.000 đ/m²)")

        # 1.4.4 Tủ bếp các loại (QĐ 46 Mục 29)
        elif ("tu bep" in combined_clean or ("tu" in combined_clean and "bep" in combined_clean) or "ke bep" in combined_clean) and not any(k in combined_clean for k in ["ban bep", "be bep"]):
            has_tren = "tren" in combined_clean or "treo" in combined_clean
            has_duoi = any(k in combined_clean for k in ["duoi", "ke bep"])

            if any(k in combined_clean for k in ["canh cua mat tien", "chi lam canh cua", "lam canh cua"]):
                name_tb = "- Trường hợp tủ dưới đã xây kệ bếp, chỉ làm cánh cửa mặt tiền"
                p_val = 600000.0
            else:
                if has_duoi and "tren" not in combined_clean:
                    is_duoi = True
                    is_tren = False
                elif has_tren and not has_duoi:
                    is_tren = True
                    is_duoi = False
                else:
                    is_tren = False
                    is_duoi = False

                is_nhom = any(k in combined_clean for k in ["nhom kinh", "nhom"])
                is_go_do = bool(re.search(r'\bgo\s+do\b|\bgo\s+go\s*do\b|\bgo\s+go\b', combined_clean))
                is_cn = any(k in combined_clean for k in ["cong nghiep", "acrylic", "nhua acrylic", "mdf", "go mdf", "nhua"])

                if is_nhom:
                    if is_tren:
                        name_tb = "- Tủ bếp treo tường bằng nhôm kính (tủ trên)"
                        p_val = 900000.0
                    elif is_duoi:
                        name_tb = "- Tủ bếp treo tường bằng nhôm kính (tủ dưới, không bao gồm mặt đá, kệ giá)"
                        p_val = 1000000.0
                    else:
                        name_tb = "- Tủ bếp treo tường bằng nhôm kính (cả tủ trên và tủ dưới)"
                        p_val = 1900000.0
                elif is_go_do:
                    if is_tren:
                        name_tb = "- Tủ bếp treo tường bằng gỗ gọ đỏ (tủ trên chiếm 60%)"
                        p_val = 3360000.0
                    elif is_duoi:
                        name_tb = "- Tủ bếp treo tường bằng gỗ gọ đỏ (tủ dưới chiếm 40%)"
                        p_val = 2240000.0
                    else:
                        name_tb = "- Tủ bếp treo tường bằng gỗ gọ đỏ (tủ trên và dưới, chưa bao gồm mặt đá và phụ kiện kệ, giá…); Đơn giá tủ trên chiếm 60% và tủ dưới chiếm 40%"
                        p_val = 5600000.0
                elif is_cn:
                    if is_tren:
                        name_tb = "- Tủ bếp bằng gỗ công nghiệp, nhựa acrylic (tủ trên chiếm 60%)"
                        p_val = 2700000.0
                    elif is_duoi:
                        name_tb = "- Tủ bếp bằng gỗ công nghiệp, nhựa acrylic (tủ dưới chiếm 40%)"
                        p_val = 1800000.0
                    else:
                        name_tb = "- Tủ bếp bằng gỗ công nghiệp, nhựa acrylic (tủ trên và dưới, chưa bao gồm mặt đá và phụ kiện kệ, giá…); Đơn giá tủ trên chiếm 60% và tủ dưới chiếm 40%"
                        p_val = 4500000.0
                else:  # Gỗ dỗi, vàng tâm hoặc gỗ tự nhiên thông thường
                    if is_tren:
                        name_tb = "- Tủ bếp treo tường bằng gỗ dỗi, vàng tâm (tủ trên chiếm 60%)"
                        p_val = 3000000.0
                    elif is_duoi:
                        name_tb = "- Tủ bếp treo tường bằng gỗ dỗi, vàng tâm (tủ dưới chiếm 40%)"
                        p_val = 2000000.0
                    else:
                        name_tb = "- Tủ bếp treo tường bằng gỗ dỗi, vàng tâm (tủ trên và dưới, chưa bao gồm mặt đá và phụ kiện kệ, giá…); Đơn giá tủ trên chiếm 60% và tủ dưới chiếm 40%"
                        p_val = 5000000.0

            block = MainItemBlock(
                name=name_tb,
                code="29.tb",
                unit="md",
                qty=qty,
                qty_expr=qty_expr,
                price=p_val,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{name_tb}' (QĐ 46)")

        # 1.4.5 Vách nhựa / Vách ốp gỗ công nghiệp
        elif "vach" in combined_clean and any(k in combined_clean for k in ["nhua", "go cong nghiep", "that"]):
            target_name = "Vách ốp nhựa phổ thông" if "nhua" in combined_clean else "Vách ốp gỗ công nghiệp"
            target_p = 270000.0 if "nhua" in combined_clean else 473000.0
            block = MainItemBlock(
                name=target_name,
                code="19.vn",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=target_p,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{target_name}' (QĐ 46)")

        # 1.4.6 Song cửa sổ / song cửa các loại (QĐ 46 Mục 6.3)
        elif (
            not any(k in ten_clean for k in ["canh cong", "dai canh", "khung canh", "cong sat", "cong thep", "cong inox", "cong ma", "tru cong", "cot cong", "hang rao", "b40", "thep gai", "mai che"])
            and not ("cong" in ten_clean and not any(k in ten_clean for k in ["song cua", "cua so", "cua di"]))
            and not any(k in combined_clean for k in ["canh cong", "dai canh cong", "khung canh cong", "b40", "thep gai"])
            and ("song cua" in combined_clean or ("song" in combined_clean and any(k in combined_clean for k in ["cua so", "cua di", "cua", "go", "sat", "inox", "thep"])))
        ):
            # Check for wood group: nhóm III, IV, V, 3, 4, 5, etc.
            group_match = re.search(r'\b(?:nhom|n)\.?\s*([ivx]+|[1-8])\b', combined_clean)
            if not group_match:
                group_match = re.search(r'\(\s*(?:nhom\s*)?([ivx]+|[1-8])\s*\)', combined_clean)
            if not group_match:
                group_match = re.search(r'\b(iii|iv|vii{0,2}|viii|vi)\b', combined_clean)

            roman_map = {
                "1": "I", "i": "I",
                "2": "II", "ii": "II",
                "3": "III", "iii": "III",
                "4": "IV", "iv": "IV",
                "5": "V", "v": "V",
                "6": "VI", "vi": "VI",
                "7": "VII", "vii": "VII",
                "8": "VIII", "viii": "VIII",
            }
            grp = roman_map.get(group_match.group(1).lower()) if group_match else None

            is_wood = bool(re.search(r'\bgo\b', combined_clean)) or any(k in combined_clean for k in ["dinh huong", "lim", "tau", "doi", "vang tam"]) or (grp is not None and not any(k in combined_clean for k in ["thep", "sat", "inox"]))

            if any(k in combined_clean for k in ["dinh huong", "dinh"]):
                s_name = "- Song cửa bằng gỗ đinh hương"
                s_price = 1200000.0
            elif any(k in combined_clean for k in ["lim"]):
                s_name = "- Song cửa bằng gỗ lim"
                s_price = 900000.0
            elif any(k in combined_clean for k in ["tau"]):
                s_name = "- Song cửa bằng gỗ táu"
                s_price = 700000.0
            elif is_wood and grp:
                s_name = f"- Song cửa bằng gỗ dổi ({grp})"
                s_price = 650000.0
            elif any(k in combined_clean for k in ["doi", "vang tam"]) or is_wood:
                s_name = "- Song cửa bằng gỗ dổi"
                s_price = 650000.0
            elif any(k in combined_clean for k in ["201"]):
                s_name = "- Song cửa bằng inox 201"
                s_price = 600000.0
            elif any(k in combined_clean for k in ["inox", "304"]):
                s_name = "- Song cửa bằng inox 304"
                s_price = 650000.0
            elif any(k in combined_clean for k in ["hoa sat"]):
                s_name = "- Song cửa hoa sắt sơn tĩnh điện"
                s_price = 500000.0
            elif any(k in combined_clean for k in ["thep hop", "sat hop", "hop thep", "tinh dien"]):
                s_name = "- Song cửa bằng thép hộp sơn tĩnh điện"
                s_price = 450000.0
            else:
                s_name = "- Song cửa bằng thép hộp sơn tĩnh điện"
                s_price = 450000.0

            base_s_name = s_name.split('(')[0].strip().lstrip("- ")
            cat_it = next((it for it in self.repo.raw_items if str(it.get("stt", "")).strip() == "6.3" and base_s_name in it.get("name", "")), None)
            block = MainItemBlock(
                name=s_name,
                code="6.3",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=s_price,
                section="II",
                he_so=1.0,
                raw_item=cat_it,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{s_name}' (QĐ 46 Mục 6.3 - {format_currency(s_price)}/m²)")

        # 1.4.7 Cửa sổ pano kính gỗ táu/tấu (QĐ 46 Mục 6.2)
        elif "cua so" in combined_clean and any(k in combined_clean for k in ["tau"]) and not any(k in combined_clean for k in ["song cua", "song", "khuon", "khung ngoai", "nep"]):
            cat_it = next((it for it in self.repo.raw_items if "Cửa sổ bằng kính, gỗ dỗi" in it.get("name", "")), None)
            block = MainItemBlock(
                name="Cửa sổ bằng kính, gỗ táu",
                code="6.2",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=2400000.0,
                section="II",
                he_so=1.0,
                raw_item=cat_it,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Cửa sổ kính gỗ táu (lấy theo mức gỗ dỗi)' (QĐ 46 Mục 6.2 - 2.400.000 đ/m²)")

        # 1.4.7.0 Cửa cuốn các loại (QĐ 46 Mục 6.2)
        elif "cua cuon" in combined_clean or ("cuon" in combined_clean and any(k in combined_clean for k in ["mo to", "motor", "dong co", "nguon du phong", "luu dien", "binh luu dien"])):
            is_motor = (
                any(k in combined_clean for k in ["mo to", "moto", "motor", "dong co"])
                and not any(k in combined_clean for k in ["khong co mo to", "khong mo to", "chua co mo to", "chua tinh mo to", "chua bao gom mo to", "ko mo to", "ko co mo to", "khong motor", "khong co motor"])
                and (dvt_clean in ["cai", "chiec", "bo", "qua"] or any(k in ten_clean for k in ["mo to", "moto", "motor", "dong co"]))
                and dvt_clean not in ["m2", "m³", "m3", "md", "m"]
            )
            is_ups = (
                any(k in combined_clean for k in ["nguon du phong", "luu dien", "binh luu dien", "ups", "binh tich dien", "tich dien"])
                and dvt_clean not in ["m2", "m³", "m3", "md", "m"]
                and not any(k in combined_clean for k in ["khong co", "chua co", "ko co"])
            )
            if is_motor:
                cat_it = next((it for it in self.repo.raw_items if "Mô tơ cửa cuốn" in it.get("name", "")), None)
                target_name = "Mô tơ cửa cuốn"
                target_p = 5900000.0
                target_u = "Cái"
            elif is_ups:
                cat_it = next((it for it in self.repo.raw_items if "Nguồn dự phòng cửa cuốn" in it.get("name", "")), None)
                target_name = "Nguồn dự phòng cửa cuốn"
                target_p = 4000000.0
                target_u = "Cái"
            else:
                cat_it = next((it for it in self.repo.raw_items if "Cửa cuốn (chưa tính môtơ và nguồn dự phòng)" in it.get("name", "")), None)
                target_name = "Cửa cuốn (chưa tính môtơ và nguồn dự phòng)"
                target_p = 850000.0
                target_u = "m²"

            block = MainItemBlock(
                name=target_name,
                code="6.2",
                unit=target_u,
                qty=qty,
                qty_expr=qty_expr,
                price=target_p,
                section="II",
                he_so=self.default_he_so_nha,
                he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
                raw_item=cat_it,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{target_name}' (QĐ 46 Mục 6.2 - {format_currency(target_p)}/{target_u})")

        # 1.4.7.1 Cửa đi/sổ bằng thép hộp / tôn khung thép
        elif ("cua di" in combined_clean or "cua so" in combined_clean) and ("thep hop" in combined_clean or "ton khung thep" in combined_clean) and not any(k in combined_clean for k in ["song cua", "song", "hang rao", "b40", "thep gai", "mai che", "canh cong"]):
            block = MainItemBlock(
                name="Cửa tôn khung thép / khung thép hộp",
                code="20.ct",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=400000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Cửa tôn khung thép' (400.000 đ/m²)")

        # 1.4.7.2 Giàn bầu bí
        elif "gian bau bi" in combined_clean or ("gian" in combined_clean and any(k in combined_clean for k in ["bau", "bi", "chang luoi"])):
            block = MainItemBlock(
                name="Giàn bầu bí: Cột khung sườn bằng thép chăng lưới",
                code="29.gb",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=125000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Giàn bầu bí chăng lưới' (125.000 đ/m²)")

        # 1.4.8 Cửa đi / Cửa sổ nhôm kính loại thường (QĐ 46 Mục 6.2)
        elif ("cua di" in combined_clean or "cua so" in combined_clean or "cua" in combined_clean) and "nhom" in combined_clean and any(k in combined_clean for k in ["thuy", "thuong", "nhom kinh"]) and not any(k in combined_clean for k in ["xingfa", "viet phap", "nhom he", "cuong luc", "thuy luc", "gia go"]):
            if "cua di" in combined_clean:
                door_name = "Cửa đi bằng nhôm kính loại thường"
            elif "cua so" in combined_clean:
                door_name = "Cửa sổ bằng nhôm kính loại thường"
            else:
                door_name = "Cửa nhôm kính loại thường"
            block = MainItemBlock(
                name=door_name,
                code="6.2",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=900000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{door_name}' (QĐ 46 Mục 6.2 - 900.000 đ/m²)")

        # 1.4.8.1 Khuôn cửa / Khuôn ngoại các loại (QĐ 46 Mục 6.1)
        elif any(k in combined_clean for k in ["khuon ngoai", "khung ngoai", "khuon cua", "khung bao cua", "khung bao"]) or (
            "khuon" in combined_clean and any(k in combined_clean for k in ["cua", "go", "lim", "dinh huong", "doi", "tau", "sen", "tiet dien", "khung"])
        ):
            sizes_lim = [
                ("6x25cm", 1100000.0, r'\b6\s*[xX*]\s*25(?:\b|cm)|60\s*[xX*]\s*250'),
                ("5x25cm", 1050000.0, r'\b5\s*[xX*]\s*25(?:\b|cm)|50\s*[xX*]\s*250'),
                ("6x18cm", 760000.0,  r'\b6\s*[xX*]\s*18(?:\b|cm)|60\s*[xX*]\s*180'),
                ("5x18cm", 710000.0,  r'\b5\s*[xX*]\s*18(?:\b|cm)|50\s*[xX*]\s*180'),
                ("6x14cm", 650000.0,  r'\b6\s*[xX*]\s*14(?:\b|cm)|60\s*[xX*]\s*140'),
                ("5x14cm", 590000.0,  r'\b5\s*[xX*]\s*14(?:\b|cm)|50\s*[xX*]\s*140'),
                ("8x8cm",  550000.0,  r'\b8\s*[xX*]\s*8(?:\b|cm)|80\s*[xX*]\s*80'),
                ("6x8cm",  425000.0,  r'\b6\s*[xX*]\s*8(?:\b|cm)|60\s*[xX*]\s*80'),
            ]
            matched_size = None
            base_price = None

            for sz_label, sz_price, sz_pat in sizes_lim:
                if re.search(sz_pat, combined_clean):
                    matched_size = sz_label
                    base_price = sz_price
                    break

            if not matched_size:
                if any(k in combined_clean for k in ["tuong 220", "tuong 22", "tuong 250"]):
                    matched_size = "6x25cm"
                    base_price = 1100000.0
                elif any(k in combined_clean for k in ["tuong 110", "tuong 11", "tuong 140"]):
                    matched_size = "6x14cm"
                    base_price = 650000.0
                else:
                    # Mặc định khuôn ngoại (khuôn bao tường ngoài tường 220) là 6x25cm
                    matched_size = "6x25cm"
                    base_price = 1100000.0

            # Hệ số điều chỉnh theo loại gỗ (QĐ 46 Mục 6.1)
            k_wood = 1.0
            wood_name = "gỗ lim"
            if any(k in combined_clean for k in ["dinh huong", "dinh"]):
                k_wood = 1.4
                wood_name = "gỗ đinh hương"
            elif any(k in combined_clean for k in ["sen", "tau", "kien kien", "doi", "vang tam"]):
                k_wood = 0.8
                wood_name = "gỗ dổi (sến, táu, kiền kiền)"
            elif any(k in combined_clean for k in ["nhom 4", "nhom 5", "nhom iv", "nhom v", "xoan", "mit", "thong"]):
                k_wood = 0.6
                wood_name = "gỗ nhóm IV-V"

            final_price = rounded_vnd(base_price * k_wood)
            frame_name = f"Khuôn cửa {wood_name}: Tiết diện khung {matched_size}"
            cat_it = next((it for it in self.repo.raw_items if f"Tiết diện khung {matched_size}" in it.get("name", "") and "Khuôn cửa gỗ lim" in it.get("name", "")), None)
            if cat_it:
                cat_it = dict(cat_it)
                cat_it["name"] = frame_name

            price_expr = f"{rounded_vnd(base_price)}*{format_expression_number(k_wood)}" if k_wood != 1.0 else ""
            block = MainItemBlock(
                name=frame_name,
                code="6.1",
                unit="md",
                qty=qty,
                qty_expr=qty_expr,
                price=final_price,
                base_price=base_price,
                price_expr=price_expr,
                section="II",
                he_so=1.0,
                raw_item=cat_it,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            k_note = f" (K={format_expression_number(k_wood)})" if k_wood != 1.0 else ""
            return MatchResult(raw, block, 0.95, f"Khớp '{frame_name}'{k_note} (QĐ 46 Mục 6.1 - {format_currency(final_price)}/md)")

        # 1.4.9 Lan can cầu thang gỗ lim
        elif "lan can" in combined_clean and "cau thang" in combined_clean and "lim" in combined_clean:
            block = MainItemBlock(
                name="Lan can tay vịn cầu thang bằng gỗ lim",
                code="29.lc",
                unit="md",
                qty=qty,
                qty_expr=qty_expr,
                price=1200000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Lan can tay vịn gỗ lim' (QĐ 46)")

        # 1.4.10 Điều chỉnh chênh lệch cửa
        elif "chenh lech" in combined_clean:
            if "cua di" in combined_clean and "lim" in combined_clean:
                p_adj = 700000.0 if "van" in combined_clean else 300000.0
                n_adj = "Điều chỉnh chênh lệch cửa đi gỗ lim với gỗ dỗi"
            elif "cua so" in combined_clean and "lim" in combined_clean:
                p_adj = 700000.0 if "van" in combined_clean else 400000.0
                n_adj = "Điều chỉnh chênh lệch cửa sổ gỗ lim với gỗ dỗi"
            elif "cuong luc" in combined_clean and "doi" in combined_clean:
                p_adj = -1150000.0
                n_adj = "Điều chỉnh chênh lệch cửa đi kính cường lực với cửa ván gỗ dỗi"
            elif "xingfa" in combined_clean or "nhom" in combined_clean:
                p_adj = -1300000.0
                n_adj = "Điều chỉnh chênh lệch cửa sổ nhôm Xingfa với cửa gỗ dỗi"
            else:
                p_adj = 300000.0
                n_adj = "Điều chỉnh chênh lệch vật liệu cửa"

            block = MainItemBlock(
                name=n_adj,
                code="DC.CL",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=p_adj,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, f"Khớp '{n_adj}'")

        # 1.4.11 Đổ via sê nô, lô gia, gác xép BTCT (Mục 12 QĐ 46: 700.000 đ/m²)
        elif (
            any(k in combined_clean for k in ["se no", "seno", "sem no", "sem", "lo gia", "logia"])
            or "via se no" in combined_clean
            or "do via" in combined_clean
            or (("gac xep" in combined_clean or "gac lung" in combined_clean) and any(b in combined_clean for b in ["btct", "be tong", "do "]))
        ):
            unit_val = "m³" if dvt in ["m3", "m³"] else "m²"
            price_val = 2900000.0 if unit_val == "m³" else 700000.0
            block = MainItemBlock(
                name="Đổ thêm kết cấu BTCT khác (sê nô, lô gia, gác xép...)",
                code="12.btct",
                unit=unit_val,
                qty=qty,
                qty_expr=qty_expr,
                price=price_val,
                section="II",
                he_so=self.default_he_so_nha,
                he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Kết cấu BTCT khác (sê nô, lô gia...)' (700.000 đ/m² theo Mục 12 QĐ 46)")

        # 1.4.11b Gác xép bằng gỗ các loại (Mục 8 PL01 - V: nhóm III-IV giá 761.000 đ/m², nhóm V-VI giá 630.000 đ/m²)
        elif "gac xep" in combined_clean or "gac lung" in combined_clean:
            is_nhom_3_4 = any(k in combined_clean for k in [
                "nhom 3-4", "nhom 3, 4", "nhom 3,4", "nhom 3", "nhom 4",
                "nhom iii-iv", "nhom iii, iv", "nhom iii,iv", "nhom iii", "nhom iv",
                "go nhom 3", "go nhom 4", "go nhom iii", "go nhom iv",
                "doi", "sen", "tau", "kien kien", "lim"
            ])
            if is_nhom_3_4:
                target_name = "Gác xép bằng gỗ nhóm III-IV"
                gx_price = 761000.0
                gx_expl = "Khớp 'Gác xép bằng gỗ nhóm III-IV' (761.000 đ/m² theo Mục 8 QĐ 46)"
            else:
                target_name = "Gác xép bằng gỗ nhóm V-VI"
                gx_price = 630000.0
                gx_expl = "Khớp 'Gác xép bằng gỗ nhóm V-VI' (630.000 đ/m² theo Mục 8 QĐ 46)"

            cat_it = next((it for it in self.repo.raw_items if target_name in it.get("name", "")), None)
            block = MainItemBlock(
                name=target_name,
                code="8",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=gx_price,
                base_price=gx_price,
                section="II",
                he_so=self.default_he_so_nha,
                he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
                raw_item=cat_it,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, gx_expl)

        # 1.4.12 Sân nền láng vữa XM mác 75
        elif "san nen" in combined_clean and "lang vua" in combined_clean and "75" in combined_clean:
            block = MainItemBlock(
                name="Nền BT gạch vỡ, láng vữa XM mác 75",
                code="28.75",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=130000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Sân nền láng vữa XM mác 75' (130.000 đ/m²)")

        # 1.4.13 Bể đặt chìm (tăng 350k/m3)
        elif "be" in combined_clean and "chim" in combined_clean:
            block = MainItemBlock(
                name="Bể đặt chìm dưới đất (điều chỉnh tăng)",
                code="28.chim",
                unit="m³",
                qty=qty,
                qty_expr=qty_expr,
                price=350000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Bể đặt chìm dưới đất: Tăng 350.000 đ/m³'")

        # 1.4.14 Phần diện tích không đổ BTCT
        elif "khong do btct" in combined_clean or "khong do be tong" in combined_clean:
            block = MainItemBlock(
                name="Không đổ sàn/mái BTCT (điều chỉnh giảm)",
                code="DC.kBTCT",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=-350000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Không đổ BTCT' (Điều chỉnh)")

        # 1.4.15 Ống thép cấp nước (chỉ áp dụng cho vật tư đường ống cấp nước riêng lẻ, không thuộc mái che, cánh cổng, hàng rào, v.v.)
        elif (
            ("ong thep" in ten_clean or "duong ong" in ten_clean) and
            any(k in combined_clean for k in ["phi", "cap nuoc", "trang kem", "d21", "d27", "d34", "d42", "d50", "d60"]) and
            not any(k in combined_clean for k in ["mai che", "canh cong", "cong", "hang rao", "cua", "lan can", "song cua"])
        ):
            block = MainItemBlock(
                name="Hệ thống cấp nước bằng ống thép tráng kẽm",
                code="28.ong",
                unit="md",
                qty=qty,
                qty_expr=qty_expr,
                price=75000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Hệ thống cấp nước ống thép' (QĐ 46)")

        # 1.4.16 Sắt hộp, xà gồ sắt hộp rời (chỉ áp dụng khi là vật tư riêng lẻ hoặc xà gồ, không phải hàng rào, cánh cổng, mái che, v.v.)
        elif (
            ("xa go" in ten_clean and ("sat hop" in combined_clean or "thep hop" in combined_clean)) or
            (ten_clean.startswith(("sat hop", "thep hop")) and not any(k in combined_clean for k in EXCLUDE_FOR_GENERIC_STEEL))
        ) and not any(k in combined_clean for k in EXCLUDE_FOR_GENERIC_STEEL):
            block = MainItemBlock(
                name="Khung sườn, xà gồ bằng sắt hộp",
                code="26.sh",
                unit="md" if dvt in ["md", "m dài"] else "cây",
                qty=qty,
                qty_expr=qty_expr,
                price=150000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Khung sườn sắt hộp' (QĐ 46)")

        # 1.4.17 Nhà tranh để rơm (Nhà tạm cột BTCT khung tre không bao che)
        elif "nha tranh" in combined_clean or ("nha" in combined_clean and "de rom" in combined_clean):
            block = MainItemBlock(
                name="Nhà tạm cột BTCT khung sườn tre (nhà để rơm)",
                code="11.nt",
                unit="m²",
                qty=qty,
                qty_expr=qty_expr,
                price=350000.0,
                section="II",
                he_so=1.0,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.95, "Khớp 'Nhà tạm khung tre (nhà để rơm)' (350.000 đ/m²)")


        # 1.7 Phần nhà trát toocxi (nhận dạng bao gồm cả toocxi, tooc xi, toaxi, tooxi, tocxi, toc xi do chữ viết tay)
        elif any(k in combined_clean for k in ["toocxi", "tooc xi", "toaxi", "tooxi", "tocxi", "toc xi", "toox", "toax", "tooc"]) and ("trat" in combined_clean or "vach" in combined_clean or "phan nha" in combined_clean or "nha" in combined_clean):
            for it in self.repo.raw_items:
                it_name = it.get("name", "")
                if "Tooc xi" in it_name or "tooc xi" in it_name:
                    cat_item = it
                    break
            if not cat_item:
                # Direct block matching adjustment rate
                cat_item = {
                    "name": "- Vách bao che Tooc xi",
                    "unit": "m²",
                    "price": 150000.0,
                    "code": "4.5",
                    "category": "PL01 - III. NHÀ Ở DÂN DỤNG VÀ CÁC CÔNG TRÌNH KHÁC CÓ KẾT CẤU TƯƠNG TỰ"
                }
            explanation = "Khớp 'Vách bao che Tooc xi' (QĐ 46 Mục 4.5)"


        # 1.9 Nhà khung gỗ nhóm 3
        elif "nha khung go" in combined_clean:
            for it in self.repo.raw_items:
                it_name = it.get("name", "")
                if it_name.startswith("Nhà khung gỗ nhóm 3-4"):
                    cat_item = it
                    break
            if cat_item:
                explanation = "Khớp 'Nhà khung gỗ nhóm 3-4' (QĐ 46)"
                _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(
                    MainItemBlock(name=cat_item["name"], raw_item=cat_item)
                )
                for a in avail_adjs:
                    a_name_clean = remove_accents(a.get("name", "")).lower()
                    if "fibro" in combined_clean and "fibro" in a_name_clean:
                        matched_adjs.append(a)

        # 1.10.c Lan can cầu thang (Mục 9)
        # Match the material explicitly. A glass + inox railing must not fall
        # back to the more expensive glass + lim wood catalog row.
        elif "lan can" in combined_clean:
            catalog_9 = [
                it for it in self.repo.raw_items
                if str(it.get("code", "")).strip() == "9"
            ]
            material_checks = []
            if "kinh" in combined_clean:
                if "go lim" in combined_clean:
                    material_checks.append(lambda n: "lan can" in n and "kinh" in n and "go lim" in n and "inox" in n)
                else:
                    material_checks.append(lambda n: "lan can" in n and "kinh" in n and "inox" in n and "go lim" not in n)
            elif "inox" in combined_clean:
                material_checks.append(lambda n: "lan can" in n and "inox" in n and "kinh" not in n)
            elif "go doi" in combined_clean:
                material_checks.append(lambda n: "lan can" in n and "go doi" in n)
            elif "go go" in combined_clean or "dinh huong" in combined_clean:
                material_checks.append(lambda n: "lan can" in n and ("go go" in n or "dinh huong" in n))
            elif "go mit" in combined_clean:
                material_checks.append(lambda n: "lan can" in n and "go mit" in n)
            elif any(k in combined_clean for k in ["hoa sat", "sat hop"]):
                material_checks.append(lambda n: "lan can hoa sat" in n or ("lan can" in n and "sat hop" in n))

            for check in material_checks:
                cat_item = next((it for it in catalog_9 if check(remove_accents(it.get("name", "")).lower())), None)
                if cat_item:
                    break
            if not cat_item and catalog_9:
                # For an unspecified railing, keep the conservative plain steel row.
                cat_item = next((it for it in catalog_9 if "hoa sat" in remove_accents(it.get("name", "")).lower()), catalog_9[0])
            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')}' (QĐ 46 Mục 9)"


        # 1.12 Bàn bếp / mặt bếp (Mục 29)
        # OCR often describes the concrete base first and the granite finish after it.
        elif "ban bep" in combined_clean or ("bep" in combined_clean and any(k in combined_clean for k in ["granit", "mat bep", "gach men", "btct", "be bep"])):
            kitchen_text = f"{combined_clean} {remove_accents(str(raw.get('ghi_chu', ''))).lower()}"
            kitchen_target = ""
            if "granit" in kitchen_text:
                if "mau den" in kitchen_text:
                    kitchen_target = "Bàn bếp nấu bằng đá granit màu đen (mặt bếp và bệ đỡ)"
                elif "do rubi" in kitchen_text or "mau do" in kitchen_text:
                    kitchen_target = "Bàn bếp nấu bằng đá granit màu đỏ Rubi (mặt bếp và bệ đỡ)"
                elif "mau xam" in kitchen_text:
                    kitchen_target = "Bàn bếp nấu bằng đá granit màu xám (mặt bếp và bệ đỡ)"
                elif "nhap khau" in kitchen_text:
                    kitchen_target = "Bàn bếp nấu bằng đá granit nhập khẩu (mặt bếp và bệ đỡ)"
            elif any(k in kitchen_text for k in ["gach men", "men", "ceramic", "op gach", "btct"]):
                kitchen_target = "Bàn bếp nấu bằng BTCT (mặt bếp và bệ đỡ) loại ốp gạch men"
            elif any(k in kitchen_text for k in ["xi mang", "lang xi mang"]):
                kitchen_target = "Bàn bếp nấu bằng BTCT (cả mặt bếp và bệ đỡ) láng xi măng"
            else:
                kitchen_target = "Bàn bếp nấu bằng BTCT (mặt bếp và bệ đỡ) loại ốp gạch men"

            if kitchen_target:
                for it in self.repo.raw_items:
                    if it.get("name", "") == kitchen_target:
                        cat_item = it
                        break
                if cat_item:
                    explanation = f"Khớp '{kitchen_target}' (QĐ 46 Mục 29)"

        # 1.12.a Dán tường (Mục 18)
        # QĐ 46 only has one standard for wallpaper. Keep explicit "dán tường"
        # rows out of the generic text-search fallback.
        elif "dan tuong" in combined_clean or "giay dan tuong" in combined_clean:
            for it in self.repo.raw_items:
                if str(it.get("code", "")).strip() == "18" and "Dán tường bằng giấy dán tường" in it.get("name", ""):
                    cat_item = it
                    break
            if not cat_item:
                for it in self.repo.raw_items:
                    if "Dán tường bằng giấy dán tường" in it.get("name", ""):
                        cat_item = it
                        break
            if cat_item:
                explanation = "Khớp 'Dán tường bằng giấy dán tường các loại' (QĐ 46 Mục 18)"

        # 1.13 Trần các loại (Mục 17)
        elif ("tran " in combined_clean or combined_clean.startswith("tran ") or "la phong" in combined_clean) and not any(k in combined_clean for k in ["nha o", "biet thu", "mai che", "be nuoc", "be phot"]):
            if "thach cao" in combined_clean:
                target_name = "Trần thạch cao chống ẩm, khung xương bằng thép" if "chong am" in combined_clean else "Trần thạch cao loại thường, khung xương bằng thép"
            elif any(k in combined_clean for k in ["xoan dau", "xoan", "de"]):
                target_name = "Trần gỗ xoan đâu, de đã có sơn PU"
            elif any(k in combined_clean for k in ["doi", "mit", "vang tam"]):
                target_name = "Trần gỗ dỗi, mít, vàng tâm đã có sơn PU"
            elif any(k in combined_clean for k in ["po mu", "pomu"]):
                target_name = "Trần gỗ Pơmu đã có sơn PU"
            elif "tram" in combined_clean and "go" in combined_clean:
                target_name = "Trần gỗ tràm đã có sơn PU"
            elif any(k in combined_clean for k in ["nhom 3", "nhom iii"]):
                target_name = "Trần gỗ nhóm 3 đã có sơn PU"
            elif any(k in combined_clean for k in ["go tap", "nhom 5", "nhom 6", "nhom v"]):
                target_name = "Trần gỗ tạp, gỗ nhóm 5-6 đã có sơn PU"
            elif any(k in combined_clean for k in ["go dan", "van ep"]):
                target_name = "Trần gỗ dán có tấm cách âm, cách nhiệt acostic" if any(k in combined_clean for k in ["cach am", "cach nhiet", "acostic"]) else "Trần gỗ dán, ván ép"
            elif any(k in combined_clean for k in ["cong nghiep", "thai lan"]):
                target_name = "Trần gỗ công nghiệp Thái Lan – loại 10mm" if "10" in combined_clean else "Trần gỗ công nghiệp Thái lan – loại 8mm"
            elif "ton" in combined_clean:
                if any(k in combined_clean for k in ["van go", "gia go"]):
                    target_name = "Trần tôn vân gỗ loại 3 lớp (tôn PU)" if any(k in combined_clean for k in ["3 lop", "pu", "xop"]) else "Trần tôn vân gỗ loại thường"
                else:
                    target_name = "Trần tôn sóng thường"
            elif any(k in combined_clean for k in ["tram", "nhom 3", "nhom iii", "go tap", "nhom 5", "nhom 6", "nhom v", "go dan", "van ep", "cong nghiep", "thai lan"]) or ("go" in combined_clean and not any(k in combined_clean for k in ["ton", "van go", "gia go", "nhua"])):
                if "tram" in combined_clean:
                    target_name = "Trần gỗ tràm đã có sơn PU"
                elif any(k in combined_clean for k in ["nhom 3", "nhom iii"]):
                    target_name = "Trần gỗ nhóm 3 đã có sơn PU"
                elif any(k in combined_clean for k in ["go tap", "nhom 5", "nhom 6", "nhom v"]):
                    target_name = "Trần gỗ tạp, gỗ nhóm 5-6 đã có sơn PU"
                elif any(k in combined_clean for k in ["go dan", "van ep"]):
                    target_name = "Trần gỗ dán có tấm cách âm, cách nhiệt acostic" if any(k in combined_clean for k in ["cach am", "cach nhiet", "acostic"]) else "Trần gỗ dán, ván ép"
                elif any(k in combined_clean for k in ["cong nghiep", "thai lan"]):
                    target_name = "Trần gỗ công nghiệp Thái Lan – loại 10mm" if "10" in combined_clean else "Trần gỗ công nghiệp Thái lan – loại 8mm"
                else:
                    target_name = "Trần gỗ xoan đâu, de đã có sơn PU" if "pu" in combined_clean else "Trần gỗ tạp, gỗ nhóm 5-6 đã có sơn PU"
            elif "cot ep" in combined_clean:
                target_name = "Trần cót ép"
            elif any(k in combined_clean for k in ["nem xop", "xop cach am", "nem cach am"]):
                target_name = "Ốp trần bằng nệm xốp cách âm"
            elif "xop" in combined_clean:
                target_name = "Trần xốp dày 5cm" if "5" in combined_clean else "Trần xốp dày 3cm"
            elif any(k in combined_clean for k in ["bat", "vai nhua"]):
                target_name = "Trần bạt vải nhựa sọc"
            elif "nano" in combined_clean or "pvc" in combined_clean:
                target_name = "Trần nhựa Nano PVC cao cấp"
            elif "nhua" in combined_clean:
                target_name = "Trần nhựa loại thường"
            elif any(k in combined_clean for k in ["alumi", "alu", "blu", "aluminium"]):
                target_name = "Trần Alumi, khung xương sắt hộp" if any(k in combined_clean for k in ["khung xuong", "sat hop", "thep"]) else "Trần bằng blu, nhựa Aluminium phổ thông"
            else:
                target_name = None

            if target_name:
                for it in self.repo.raw_items:
                    if str(it.get("code", "")).strip() == "17" or str(it.get("stt", "")).strip() == "17":
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 17)"

        # 1.13.b Đá Granit tự nhiên / Đá cẩm thạch, hoa cương / Gạch Granit nhân tạo (Mục 28 & 8)
        elif any(k in combined_clean for k in ["granit", "granite", "cam thach", "hoa cuong"]) and not any(k in combined_clean for k in ["nha o", "biet thu", "mai che", "be nuoc", "be phot", "ong bi", "mo ", "bia mo"]):
            # 1. Bậc cấp cầu thang lát đá granit / gạch granit
            if any(k in combined_clean for k in ["bac cap", "cau thang", "bac tam cap"]):
                if any(k in combined_clean for k in ["gach granit", "granit nhan tao"]):
                    target_name = "Bậc cấp cầu thang lát gạch granit nhân tạo"
                elif any(k in combined_clean for k in ["cam thach", "hoa cuong"]):
                    target_name = "Bậc cấp cầu thang lát lát đá cẩm thạch"
                else:
                    target_name = "Bậc cấp cầu thang lát đá granit"
                for it in self.repo.raw_items:
                    if target_name.lower() in it.get("name", "").lower():
                        cat_item = it
                        break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 8)"
            # 2. Gạch Granit nhân tạo (Lát nền / ốp)
            elif any(k in combined_clean for k in ["gach granit", "granit nhan tao", "gach gia da"]):
                for it in self.repo.raw_items:
                    if "Lát nền bằng gạch Granit" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    explanation = "Khớp 'Lát nền bằng gạch Granit nhân tạo' (QĐ 46 Mục 28)"
            # 3. Đá cẩm thạch, hoa cương
            elif any(k in combined_clean for k in ["cam thach", "hoa cuong"]):
                for it in self.repo.raw_items:
                    if "Ốp đá cẩm thạch" in it.get("name", ""):
                        cat_item = it
                        break
                if cat_item:
                    if any(k in combined_clean for k in ["lat", "nen", "san"]):
                        main_item_k = 0.8
                    explanation = "Khớp 'Ốp đá cẩm thạch, hoa cương' (QĐ 46 Mục 28)"
            # 4. Đá Granit tự nhiên (Ốp / Lát)
            else:
                is_lat = any(k in combined_clean for k in ["lat", "nen", "san"])
                if any(k in combined_clean for k in ["den", "mau den"]):
                    target_name = "Ốp đá Granit tự nhiên màu đen"
                elif any(k in combined_clean for k in ["hong", "vang", "trang"]):
                    target_name = "Ốp đá Granit tự nhiên màu hồng, vàng, trắng"
                else:  # màu xám hoặc mặc định
                    target_name = "Ốp đá Granit tự nhiên màu xám"

                for it in self.repo.raw_items:
                    if target_name.lower() in it.get("name", "").lower():
                        cat_item = it
                        break
                if cat_item:
                    # Theo QĐ 46: Trường hợp lát nền, sàn nhân hệ số K = 0,8
                    if is_lat and ("mau xam" in target_name.lower() or "k = 0,8" in cat_item.get("name", "").lower()):
                        main_item_k = 0.8
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 28)"

        # 1.13.c Ốp tường, lambri, dán tường (QĐ 46 Mục 18)
        elif any(k in combined_clean for k in ["op tuong", "lambri", "lam ri", "dan tuong", "nem xop", "xop cach am"]) or (
            any(k in ten_clean for k in ["op tuong", "lambri", "lam ri", "dan tuong"])
        ) or (
            bool(re.search(r'\bop\b', ten_clean)) and any(k in combined_clean for k in ["alu", "alumi", "aluminium", "blu", "nhua", "go", "giay dan"])
            and not any(k in combined_clean for k in ["gach", "ceramic", "men", "da ", "da granit", "da hoa cuong", "da cam thach", "chop", "cua so", "cua di", "cua", "hop"])
        ):
            target_name = None

            # 1. Ốp tường bằng blu, nhựa Aluminium (Mục 18: 514k cao cấp / 224k phổ thông)
            if any(k in combined_clean for k in ["aluminium", "alumi", "alu", "blu", "tam nhua aluminium", "nhua aluminium"]):
                if any(k in combined_clean for k in ["cao cap", "alcorest"]):
                    target_name = "Ốp tường bằng blu, nhựa Aluminium cao cấp"
                elif any(k in combined_clean for k in ["pho thong", "thuong", "loai thuong"]):
                    target_name = "Ốp tường bằng blu, nhựa Aluminium phổ thông"
                else:
                    target_name = "Ốp tường bằng blu, nhựa Aluminium cao cấp" if "cao cap" in combined_clean else "Ốp tường bằng blu, nhựa Aluminium phổ thông"

            # 2. Dán tường bằng giấy dán tường (Mục 18: 159.000 đ/m²)
            elif any(k in combined_clean for k in ["dan tuong", "giay dan tuong", "giay dan"]):
                target_name = "Dán tường bằng giấy dán tường các loại"

            # 3. Ốp trần bằng nệm xốp cách âm (Mục 18: 662.000 đ/m²)
            elif any(k in combined_clean for k in ["nem xop", "xop cach am", "nem cach am", "dem cach am"]):
                target_name = "Ốp trần bằng nệm xốp cách âm"

            # 4. Lambri tường gỗ có sơn PU (Mục 18: 245k - 788k đ/m²)
            elif any(k in combined_clean for k in ["lambri", "lam ri", "op tuong go", "op go"]):
                if any(k in combined_clean for k in ["po mu", "pomu"]):
                    target_name = "Lambri tường gỗ Pơmu đã có sơn PU"
                elif any(k in combined_clean for k in ["doi", "mit", "vang tam"]):
                    target_name = "Lambri tường gỗ dỗi, mít, vàng tâm đã có sơn PU"
                elif any(k in combined_clean for k in ["nhom 3", "nhom iii"]):
                    target_name = "Lambri tường gỗ nhóm 3 đã có sơn PU"
                elif any(k in combined_clean for k in ["xoan dau", "xoan", "de"]):
                    target_name = "Lambri tường gỗ xoan đâu, de đã có sơn PU"
                elif any(k in combined_clean for k in ["tram", "go tram"]):
                    target_name = "Lambri tường gỗ tràm đã có sơn PU"
                elif any(k in combined_clean for k in ["nhom 5", "nhom 6", "nhom v", "nhom vi", "go tap", "go vuon"]):
                    target_name = "Lambri tường gỗ tạp, nhóm 5-6 đã có sơn PU"
                else:
                    target_name = "Lambri tường gỗ tạp, nhóm 5-6 đã có sơn PU"

            # 5. Mặc định nếu có op tuong nhựa thông thường
            elif "nhua" in combined_clean and "op" in combined_clean:
                target_name = "Ốp tường bằng blu, nhựa Aluminium phổ thông"

            if target_name:
                for it in self.repo.raw_items:
                    if str(it.get("code", "")).strip() == "18" or str(it.get("stt", "")).strip() == "18":
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if target_name.lower() in it.get("name", "").lower():
                            cat_item = it
                            break
                if cat_item:
                    explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 18)"

        # 1.14 Gạch lát nền Ceramic / Ốp gạch Ceramic / Ốp thẻ / Ốp chân tường (Mục 28)
        elif any(k in combined_clean for k in ["ceramic", "lat nen", "san nen", "lat san", "op gach", "op tuong", "op chan tuong", "op vien tuong", "chan tuong", "vien tuong", "gach the", "da trang tri"]) and any(k in combined_clean for k in ["ceramic", "men", "gach", "tiet dien", "chan tuong", "vien tuong", "the", "trang tri"]) and not any(k in combined_clean for k in ["cot cong", "tru cong", "hang rao", "nha o", "biet thu", "mai che", "be nuoc", "be phot", "ong bi"]):
            # 1. Ốp gạch thẻ (265.000 đ/m²)
            if any(k in combined_clean for k in ["gach the", "op the", "op gach the"]):
                for it in self.repo.raw_items:
                    if "Ốp gạch thẻ" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Ốp gạch thẻ' (QĐ 46 Mục 28)"
            # 2. Ốp viền tường, chân tường (245.000 đ/m²)
            elif any(k in combined_clean for k in ["chan tuong", "vien tuong", "op vien", "op chan"]):
                for it in self.repo.raw_items:
                    if "Ốp viền tường, chân tường" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Ốp viền tường, chân tường' (QĐ 46 Mục 28)"
            # 3. Ốp đá trang trí (420.000 đ/m²)
            elif any(k in combined_clean for k in ["da trang tri", "op da trang tri"]):
                for it in self.repo.raw_items:
                    if "Ốp đá trang trí" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Ốp đá trang trí' (QĐ 46 Mục 28)"
            # 4. Lát gạch Granit nhân tạo (410.000 đ/m²)
            elif "granit" in combined_clean and any(k in combined_clean for k in ["lat", "nen", "san"]):
                for it in self.repo.raw_items:
                    if "Lát nền bằng gạch Granit" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Lát nền bằng gạch Granit' (QĐ 46 Mục 28)"
            # 4.1 Lát sân, vỉa hè, đường gạch Block tự chèn (150k - 170k đ/m²)
            elif any(k in combined_clean for k in ["block", "tu chen", "tu-chen"]):
                is_35 = any(k in combined_clean for k in ["3,5", "3.5", "3,5cm", "3.5cm"])
                target_thick = "3,5cm" if is_35 else "5,5cm"
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if "Blôck tự chèn" in it_name or "Block tự chèn" in it_name or "tự chèn" in it_name:
                        if target_thick in it_name:
                            cat_item = it
                            break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if "tự chèn" in it.get("name", ""):
                            cat_item = it
                            break
                explanation = f"Khớp 'Lát gạch Block tự chèn {target_thick}' (QĐ 46 Mục 28)"
            # 4.2 Lát nền, sân bằng gạch lá dừa (150.000 đ/m²)
            elif "la dua" in combined_clean:
                for it in self.repo.raw_items:
                    if "lá dừa" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Lát gạch lá dừa' (QĐ 46 Mục 28 - 150.000 đ/m²)"
            # 4.3 Lát nền, vỉa hè bằng gạch đất nung (140.000 đ/m²)
            elif any(k in combined_clean for k in ["dat nung", "gach tau", "gach do"]):
                for it in self.repo.raw_items:
                    if "gạch đất nung" in it.get("name", "") or "đất nung" in it.get("name", ""):
                        cat_item = it
                        break
                explanation = "Khớp 'Lát gạch đất nung' (QĐ 46 Mục 28 - 140.000 đ/m²)"
            # 4.4 Lát bằng gạch xi măng (120.000 - 145.000 đ/m²)
            elif any(k in combined_clean for k in ["gach xi mang", "gach xm"]):
                is_road = any(k in combined_clean for k in ["san", "via he", "duong"])
                for it in self.repo.raw_items:
                    it_name = it.get("name", "")
                    if is_road and "Lát sân, vĩa hè, đường bằng gạch XM" in it_name:
                        cat_item = it
                        break
                    elif not is_road and "Lát nền bằng gạch xi măng" in it_name:
                        cat_item = it
                        break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if "gạch xi măng" in it.get("name", "") or "gạch XM" in it.get("name", ""):
                            cat_item = it
                            break
                explanation = f"Khớp '{cat_item.get('name', '')[:35]}...' (QĐ 46 Mục 28)"
            # 5. Gạch Ceramic (Ốp / Lát theo tiết diện)
            else:
                is_op = any(k in ten_clean for k in ["op gach", "op tuong", "op "]) or (any(k in combined_clean for k in ["op gach", "op tuong", "op "]) and not any(k in combined_clean for k in ["lat", "san nen", "lat nen"]))
                t_area, dim_expr = parse_tile_dimensions(f"{ten} {quy_cach} {raw.get('ghi_chu', '')}")
                is_large = (t_area is not None and t_area > 0.16)

                if is_op:
                    for it in self.repo.raw_items:
                        it_name = it.get("name", "")
                        if "Ốp gạch Ceramic" in it_name:
                            if is_large and ">" in it_name:
                                cat_item = it
                                break
                            elif not is_large and ("≤" in it_name or "<=" in it_name or "nhỏ hơn" in it_name or "< 0,16" in it_name):
                                cat_item = it
                                break
                    if not cat_item:
                        for it in self.repo.raw_items:
                            if "Ốp gạch Ceramic" in it.get("name", ""):
                                cat_item = it
                                break
                    area_note = f"tiết diện {t_area:g}m² > 0.16m²" if is_large else (f"tiết diện {t_area:g}m² ≤ 0.16m²" if t_area else "")
                    explanation = f"Khớp '{cat_item.get('name', '')[:35]}...' ({area_note})"
                else:  # Lát nền / lát sân / sân nền
                    for it in self.repo.raw_items:
                        it_name = it.get("name", "")
                        if "Lát nền bằng gạch Ceramic" in it_name:
                            if is_large and ">" in it_name:
                                cat_item = it
                                break
                            elif not is_large and ("≤" in it_name or "<=" in it_name or "nhỏ hơn" in it_name or "< 0,16" in it_name):
                                cat_item = it
                                break
                    if not cat_item:
                        for it in self.repo.raw_items:
                            if "Lát nền bằng gạch Ceramic" in it.get("name", ""):
                                cat_item = it
                                break
                    area_note = f"tiết diện {t_area:g}m² > 0.16m²" if is_large else (f"tiết diện {t_area:g}m² ≤ 0.16m²" if t_area else "")
                    explanation = f"Khớp '{cat_item.get('name', '')[:35]}...' ({area_note})"

                # Append dimension calculation expression to item name e.g. "Ốp gạch Ceramic tiết diện > 0,16m2 (0,45 x 0,45)"
                if cat_item and dim_expr:
                    dim_clean = dim_expr.strip().replace(" ", "").lower()
                    if not any(dim_clean.startswith(x) for x in ["0,16", "<=0,16", "<0,16", "≤0,16", ">0,16"]):
                        cat_item = dict(cat_item)
                        c_name = cat_item.get("name", "")
                        if "0,16m2" in c_name:
                            c_name = re.sub(r'([≤<]=?\s*0,16m2|> ?0,16m2)', rf'\1 ({dim_expr})', c_name)
                        elif f"({dim_expr})" not in c_name:
                            c_name = f"{c_name} ({dim_expr})"
                        cat_item["name"] = c_name



        # 1.14 Khung ngoại / Khuôn cửa (Mục 6.1) & Nẹp cửa (Mục 18)
        elif any(k in combined_clean for k in ["khung ngoai", "khuon cua", "nep cua"]):
            if "nep cua" in combined_clean:
                is_lim = "lim" in combined_clean
                target_name = "Nẹp cửa đi, cửa sổ bằng gỗ lim" if is_lim else "Nẹp cửa đi, cửa sổ bằng gỗ dỗi"
                for it in self.repo.raw_items:
                    if target_name in it.get("name", ""):
                        cat_item = it
                        break
                if not cat_item:
                    for it in self.repo.raw_items:
                        if "Nẹp cửa đi, cửa sổ" in it.get("name", ""):
                            cat_item = it
                            break
                explanation = f"Khớp '{target_name}' (QĐ 46 Mục 18)"
            else:
                # Khung ngoại / Khuôn cửa
                f_dim = parse_frame_dimension(f"{ten} {quy_cach} {raw.get('ghi_chu', '')}")
                std_dims = {
                    (6, 25): "6.1.1",
                    (5, 25): "6.1.2",
                    (6, 18): "6.1.3",
                    (5, 18): "6.1.4",
                    (6, 14): "6.1.5",
                    (5, 14): "6.1.6",
                    (8, 8):  "6.1.7",
                    (6, 8):  "6.1.8"
                }
                target_code = "6.1.3" # Default 6x18cm
                if f_dim:
                    if f_dim in std_dims:
                        target_code = std_dims[f_dim]
                    else:
                        input_area = f_dim[0] * f_dim[1]
                        best_diff = 999999
                        for d, code in std_dims.items():
                            diff = abs((d[0] * d[1]) - input_area)
                            if diff < best_diff:
                                best_diff = diff
                                target_code = code

                for it in self.repo.raw_items:
                    if str(it.get("code", "")).strip() == target_code or str(it.get("stt", "")).strip() == target_code:
                        cat_item = it
                        break

                if not cat_item:
                    for it in self.repo.raw_items:
                        it_name = it.get("name", "")
                        if "Khuôn cửa gỗ lim" in it_name:
                            if target_code == "6.1.3" and "6x18" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.1" and "6x25" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.2" and "5x25" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.4" and "5x18" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.5" and "6x14" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.6" and "5x14" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.7" and "8x8" in it_name:
                                cat_item = it
                                break
                            elif target_code == "6.1.8" and "6x8" in it_name:
                                cat_item = it
                                break

                # Wood coefficient
                wood_name = "gỗ lim"
                if "dinh huong" in combined_clean:
                    main_item_k = 1.4
                    wood_name = "gỗ đinh hương"
                    explanation = f"Khớp 'Khung ngoại QĐ 46 Mục {target_code}' (Đinh hương: K=1,4)"
                elif any(k in combined_clean for k in ["sen", "tau", "kien kien", "doi", "doi"]):
                    main_item_k = 0.8
                    wood_name = "gỗ dổi (sến, táu, kiền kiền)"
                    explanation = f"Khớp 'Khung ngoại QĐ 46 Mục {target_code}' (Gỗ dỗi/sến/táu: K=0,8)"
                elif any(k in combined_clean for k in ["nhom iv", "nhom v", "nhom 4", "nhom 5"]):
                    main_item_k = 0.6
                    wood_name = "gỗ nhóm IV-V"
                    explanation = f"Khớp 'Khung ngoại QĐ 46 Mục {target_code}' (Gỗ nhóm IV-V: K=0,6)"
                else:
                    main_item_k = 1.0
                    wood_name = "gỗ lim"
                    explanation = f"Khớp 'Khung ngoại QĐ 46 Mục {target_code}'"

                if cat_item and wood_name != "gỗ lim":
                    cat_item_copy = dict(cat_item)
                    cat_item_copy["name"] = re.sub(r'gỗ\s+lim', wood_name, cat_item.get("name", ""), flags=re.IGNORECASE)
                    cat_item = cat_item_copy

        # 1.15 Cửa sổ chớp các loại (QĐ 46 Mục 6.2)
        # 1.15 Cửa đi, cửa sổ bằng gỗ các loại (QĐ 46 Mục 6.2)
        elif (
            (
                any(k in combined_clean for k in ["cua so chop", "cua chop", "chop cua", "chop cua so"])
                or ("chop" in combined_clean and any(k in combined_clean for k in ["cua", "cua so", "go", "doi", "lim", "de", "van"]))
                or (any(k in ten_clean for k in ["chop cua", "cua chop", "cua so chop"]) and not any(k in ten_clean for k in ["khoa", "ban le", "son", "ve"]))
            ) or (
                any(k in ten_clean for k in ["cua di", "cua so", "cua"])
                and any(k in combined_clean for k in ["pa no", "pano", "kinh", "van", "go", "lim", "doi", "de", "dinh huong"])
                and not any(k in combined_clean for k in ["nhom", "thep", "sat", "cuon", "xep", "upvc", "nhua", "cuong luc", "thuy luc", "canh cong", "cong", "khuon", "khung bao", "nep"])
            )
        ):
            is_window = "cua so" in combined_clean
            is_lim = "lim" in combined_clean
            is_de = "de" in combined_clean and not any(k in combined_clean for k in ["doi", "lim"])
            is_dinh_huong = any(k in combined_clean for k in ["dinh huong", "dinh"])
            is_chop = "chop" in combined_clean
            is_pano_kinh = any(k in combined_clean for k in ["pa no", "pano", "kinh"]) and not any(k in combined_clean for k in ["van", "chop"])

            if is_chop:
                if is_lim:
                    target_name = "Cửa sổ chớp gỗ Lim"
                elif is_de:
                    target_name = "Cửa sổ chớp gỗ De"
                else:
                    target_name = "Cửa sổ chớp gỗ Dỗi"
            elif is_dinh_huong:
                target_name = "- Cửa sổ bằng gỗ đinh hương ván loại lớn" if is_window else "- Cửa đi bằng gỗ đinh hương ván loại lớn"
            elif is_pano_kinh:
                if is_window:
                    if is_lim: target_name = "- Cửa sổ bằng kính, gỗ lim"
                    elif is_de: target_name = "- Cửa sổ bằng kính, gỗ de"
                    else: target_name = "- Cửa sổ bằng kính, gỗ dỗi"
                else:
                    if is_lim: target_name = "- Cửa đi bằng Pa nô kính, gỗ lim"
                    elif is_de: target_name = "- Cửa đi bằng Pa nô kính, gỗ de"
                    else: target_name = "- Cửa đi bằng Pa nô kính, gỗ dỗi"
            else: # Cửa bằng ván gỗ
                if is_window:
                    if is_lim: target_name = "- Cửa sổ bằng ván gỗ lim"
                    elif is_de: target_name = "- Cửa sổ bằng ván gỗ de"
                    else: target_name = "- Cửa sổ bằng ván gỗ dỗi"
                else:
                    if is_lim: target_name = "- Cửa đi bằng ván gỗ lim"
                    elif is_de: target_name = "- Cửa đi bằng ván gỗ de"
                    else: target_name = "- Cửa đi bằng ván gỗ dỗi"

            for it in self.repo.raw_items:
                if str(it.get("stt", "")).strip() == "6.2" and "CÔNG TRÌNH XÂY DỰNG" in it.get("category", ""):
                    it_name = it.get("name", "").strip()
                    if it_name == target_name or it_name.lstrip("- ") == target_name.lstrip("- "):
                        cat_item = it
                        break

            if not cat_item:
                for it in self.repo.raw_items:
                    if target_name.lstrip("- ") in it.get("name", ""):
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp '{cat_item.get('name').lstrip('- ')}' (QĐ 46 Mục 6.2)"

        # 1.16 Bê tông các loại (QĐ 46 Mục 26)
        elif (
            ("be tong cot thep" in combined_clean or "btct" in combined_clean or "be tong" in combined_clean)
            and (
                any(k in combined_clean for k in ["cot nha", "cot tru nha", "tru nha", "giang mong", "dam mong", "cau kien", "m200", "m150", "m100", "xa go", "xa nha", "dam xa"])
                or bool(re.search(r'\bxa\b', combined_clean))
                or ("dam" in combined_clean and not any(k in combined_clean for k in ["da dam", "dam dat"]))
            )
            and not any(k in combined_clean for k in EXCLUDE_FOR_GENERIC_CONCRETE)
            and not ten_clean.startswith("nha ")
        ):
            if any(k in combined_clean for k in ["dam giang", "giang mong", "dam mong", "gang mong"]):
                target_name = "Bê tông cốt thép dầm gằng móng"
            elif any(k in combined_clean for k in ["cau kien khac", "cau kien"]):
                target_name = "Bê tông cốt thép các cấu kiện khác"
            elif "m200" in combined_clean and "khong cot thep" in combined_clean:
                target_name = "Bê tông M200 không cốt thép"
            elif "m150" in combined_clean and "khong cot thep" in combined_clean:
                target_name = "Bê tông M150 không cốt thép"
            elif "m100" in combined_clean and "khong cot thep" in combined_clean:
                target_name = "Bê tông M100 không cốt thép"
            else:
                target_name = "Bê tông cốt thép cột, xà, dầm nhà"

            for it in self.repo.raw_items:
                if str(it.get("code", "")).strip() == "26" or str(it.get("stt", "")).strip() == "26":
                    if target_name.lower() in it.get("name", "").lower():
                        cat_item = it
                        break

            if not cat_item:
                for it in self.repo.raw_items:
                    if target_name.lower() in it.get("name", "").lower():
                        cat_item = it
                        break

            if cat_item:
                explanation = f"Khớp '{cat_item.get('name')[:35]}...' (QĐ 46 Mục 26)"

        # 1.17 Đầu đao, Mặt nguyệt, Hoa văn trang trí (QĐ 46 Mục 31)
        elif any(k in combined_clean for k in ["dau dao", "mat nguyet", "rong chau", "con nghe"]) or (
            any(k in ten_clean for k in ["dau dao", "mat nguyet"])
        ):
            is_dau_dao = "dau dao" in combined_clean
            is_mat_nguyet = "mat nguyet" in combined_clean
            is_rong_chau = "rong chau" in combined_clean
            is_con_nghe = "con nghe" in combined_clean

            is_gan_su = any(k in combined_clean for k in ["gan su", "thuy tinh mau", "thuy tinh", "kham sanh"])
            is_bang_su = any(k in combined_clean for k in ["bang su", "su"]) and not any(k in combined_clean for k in ["xi mang", "gan su"])

            def _parse_size_bracket(clean_txt: str) -> str:
                if any(k in clean_txt for k in [">= 0,8", ">=0,8", ">= 0.8", ">=0.8", "tu 0,8", "tu 0.8", "0,8-1", "0,8 - 1", "0.8-1", "0.8 - 1", "0,8 den 1", "0.8 den 1"]):
                    return "0,8 - 1m"
                if any(k in clean_txt for k in ["< 0,55", "<0,55", "< 0.55", "<0.55", "nho hon 0,55", "nho hon 0.55", "duoi 0,55", "duoi 0.55"]):
                    return "< 0,55m"
                if any(k in clean_txt for k in [">= 0,55", ">=0,55", ">= 0.55", ">=0.55", "tu 0,55", "tu 0.55", "0,55 - 0,8", "0,55-0,8", "0.55 - 0.8", "0.55-0.8", "0,55 den 0,8", "0.55 den 0.8"]):
                    return "0,55 - 0,8m"

                m_l = re.search(r'(?:chieu\s*dai|dai|\bl\b)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|cm)?', clean_txt)
                if not m_l:
                    m_l = re.search(r'\b([0-9]+(?:[.,][0-9]+)?)\s*(m|cm)\b', clean_txt)
                if m_l:
                    v = float(m_l.group(1).replace(',', '.'))
                    u = m_l.group(2)
                    if u == 'cm' or v > 10:
                        v = v / 100.0
                    if v < 0.55:
                        return "< 0,55m"
                    elif v < 0.8:
                        return "0,55 - 0,8m"
                    else:
                        return "0,8 - 1m"
                return "0,55 - 0,8m"

            bracket = _parse_size_bracket(combined_clean)
            has_son_nhu = "son nhu" in combined_clean

            target_name = None
            target_code = "31"
            target_price = 0.0
            target_unit = "Cái"

            if is_dau_dao:
                if is_gan_su:
                    target_code = "31.7"
                    if any(k in combined_clean for k in ["1x", "1 x", "1x0,6", "1 x 0,6"]):
                        target_name = "Đầu đao đắp xi măng gắn sứ, thủy tinh màu: Kích thước 1x 0,6m"
                        target_price = 525000.0
                    elif any(k in combined_clean for k in ["0,9", "0.9", "0,9x", "0,9 x"]):
                        target_name = "Đầu đao đắp xi măng gắn sứ, thủy tinh màu: Kích thước 0,9 x 0,55m"
                        target_price = 473000.0
                    else:
                        target_name = "Đầu đao đắp xi măng gắn sứ, thủy tinh màu: Kích thước 0,7x 0,35m"
                        target_price = 263000.0
                elif is_bang_su:
                    target_code = "31.16"
                    if bracket == "< 0,55m":
                        target_name = "Đầu đao bằng sứ: Loại chiều dài < 0,55m"
                        target_price = 114000.0
                    elif bracket == "0,8 - 1m":
                        target_name = "Đầu đao bằng sứ: Loại chiều dài từ 0,8-1m"
                        target_price = 263000.0
                    else:
                        target_name = "Đầu đao bằng sứ: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"
                        target_price = 189000.0
                else:  # đắp bằng xi măng (Mục 31.13)
                    target_code = "31.13"
                    if bracket == "< 0,55m":
                        target_name = "Đầu đao đắp bằng xi măng: Loại chiều dài < 0,55m"
                        target_price = 57000.0
                    elif bracket == "0,8 - 1m":
                        target_name = "Đầu đao đắp bằng xi măng: Loại chiều dài từ 0,8-1m"
                        target_price = 263000.0
                    else:
                        target_name = "Đầu đao đắp bằng xi măng: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"
                        target_price = 158000.0

            elif is_mat_nguyet:
                if is_gan_su:
                    target_code = "31.6"
                    if any(k in combined_clean for k in ["1,7", "1.7", "1,7x", "1,7 x"]):
                        target_name = "Mặt nguyệt đắp xi măng gắn sứ, thủy tinh màu: Kích thước 1,7x1,15m"
                        target_price = 2940000.0
                    elif any(k in combined_clean for k in ["1,3", "1.3", "1,3x", "1,3 x"]):
                        target_name = "Mặt nguyệt đắp xi măng gắn sứ, thủy tinh màu: Kích thước 1,3x1m"
                        target_price = 2205000.0
                    else:
                        target_name = "Mặt nguyệt đắp xi măng gắn sứ, thủy tinh màu: Kích thước 1,2x0,8m"
                        target_price = 1890000.0
                elif is_bang_su:
                    target_code = "31.17"
                    if bracket == "< 0,55m":
                        target_name = "Mặt nguyệt bằng sứ: Loại chiều dài < 0,55m"
                        target_price = 272000.0
                    elif bracket == "0,8 - 1m":
                        target_name = "Mặt nguyệt bằng sứ: Loại chiều dài từ 0,8-1m"
                        target_price = 452000.0
                    else:
                        target_name = "Mặt nguyệt bằng sứ: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"
                        target_price = 368000.0
                else:  # đắp bằng xi măng (Mục 31.14)
                    target_code = "31.14"
                    if bracket == "< 0,55m":
                        target_name = "Mặt nguyệt đắp bằng xi măng: Loại chiều dài < 0,55m"
                        target_price = 114000.0
                    elif bracket == "0,8 - 1m":
                        target_name = "Mặt nguyệt đắp bằng xi măng: Loại chiều dài từ 0,8-1m"
                        target_price = 315000.0
                    else:
                        target_name = "Mặt nguyệt đắp bằng xi măng: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"
                        target_price = 210000.0

            elif is_rong_chau:
                target_code = "31.18"
                target_unit = "Đôi"
                if bracket == "< 0,55m":
                    target_name = "Rồng chầu bằng sứ: Loại chiều dài < 0,55m"
                elif bracket == "0,8 - 1m":
                    target_name = "Rồng chầu bằng sứ: Loại chiều dài từ 0,8-1m"
                else:
                    target_name = "Rồng chầu bằng sứ: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"

            elif is_con_nghe:
                target_code = "31.19"
                target_unit = "Con"
                if bracket == "< 0,55m":
                    target_name = "Con nghê bằng sứ: Loại chiều dài < 0,55m"
                elif bracket == "0,8 - 1m":
                    target_name = "Con nghê bằng sứ: Loại chiều dài từ 0,8-1m"
                else:
                    target_name = "Con nghê bằng sứ: Loại chiều dài từ 0,55 đến nhỏ hơn 0,8m"

            if target_name:
                cat_it = next((c for c in self.repo.raw_items if target_name.lower() in c.get('name', '').lower()), None)
                if cat_it:
                    target_price = float(cat_it.get("price", target_price))
                    target_unit = cat_it.get("unit", target_unit)

                hs_val = self.default_he_so_nha
                hs_expr = format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else ""
                price_expr = f"{format_expression_number(target_price)}*1,12" if has_son_nhu else ""
                block = MainItemBlock(
                    name=target_name,
                    code=target_code,
                    unit=target_unit,
                    qty=qty,
                    qty_expr=qty_expr,
                    price=target_price,
                    price_expr=price_expr,
                    base_price=target_price,
                    section="II",
                    he_so=hs_val,
                    he_so_expr=hs_expr,
                    raw_item=cat_it,
                    notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
                )
                if has_son_nhu:
                    diff_son_nhu = rounded_vnd(target_price * 0.12)
                    adj_item = AdjustmentItem(
                        name="- Nếu được sơn nhũ: Điều chỉnh hệ số k=1,12 của đơn giá trên",
                        code=target_code,
                        unit=target_unit,
                        qty=qty,
                        qty_expr=qty_expr,
                        price=float(diff_son_nhu),
                        price_expr=f"{format_expression_number(target_price)}*0,12",
                        he_so=hs_val,
                        he_so_expr=hs_expr,
                        scope=target_code,
                        item_type="Điều chỉnh"
                    )
                    block.adjustments.append(adj_item)


                son_nhu_str = " (có sơn nhũ K=1,12)" if has_son_nhu else ""
                return MatchResult(raw, block, 0.95, f"Khớp '{target_name}' (QĐ 46 Mục {target_code} - {format_currency(target_price)}/{target_unit}){son_nhu_str}")

        # -------------------------------------------------------------
        # 2. GENERAL SEARCH FALLBACK (IF NOT MATCHED BY RULES)
        # -------------------------------------------------------------
        if not cat_item:
            search_query = f"{clean_ten} {clean_quy_cach}".strip()
            matches = self.repo.search(search_query, section_filter="MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)", limit=10)
            if not matches and clean_ten:
                matches = self.repo.search(clean_ten, section_filter="MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)", limit=10)

            if matches:
                cand = None
                # Ưu tiên hạng mục thuộc PL01 - III. NHÀ Ở DÂN DỤNG nếu tên tài sản là nhà ở
                is_res_house = any(k in ten_clean for k in ["nha 1 tang", "nha 2 tang", "nha 3 tang", "nha 4 tang", "nha tang", "nha o", "nha cap 4"]) or ten_clean.startswith("nha ")
                if is_res_house:
                    res_matches = [m for m in matches if "NHA O DAN DUNG" in remove_accents(m.get("category", "")).upper()]
                    if res_matches:
                        matches = res_matches + [m for m in matches if m not in res_matches]

                q_substantive = [w for w in re.findall(r'\w+', remove_accents(search_query or clean_ten).lower()) if w not in ADMIN_STOP_WORDS]
                for m in matches:
                    m_clean = remove_accents(m.get("name", "")).lower()
                    # Bao che must not match full houses or commercial kiosks
                    if "bao che" in combined_clean and not any(k in combined_clean for k in ["nha ", "quan ban hang"]):
                        if m_clean.startswith("nha ") or "nha khung thep" in m_clean or m_clean.startswith("quan ban hang"):
                            continue
                    # Không khớp sang Nhà ở/Biệt thự nếu tên tài sản là các hạng mục phụ trợ/vật kiến trúc (nền, sân, tường, móng,...)
                    is_house_item = any(k in m_clean for k in ["nha o rieng le", "xay dang biet thu", "nha 1 tang", "nha 2 tang", "nha 3 tang", "nha 4 tang", "nha 5 tang", "nha cap 4"])
                    if is_house_item and not any(k in ten_clean for k in ["nha", "biet thu", "can ho"]):
                        continue
                    if not q_substantive or any(w in m_clean for w in q_substantive):
                        cand = m
                        break
                if cand:
                    cat_item = cand
                    explanation = f"Khớp công trình: '{cat_item.get('name')[:35]}...'"

        # Ceiling adjustments from QĐ 46 Mục 17: K=0,7/K=1,1 and natural-wood reductions.
        if cat_item and (str(cat_item.get("stt", "")).strip().rstrip(".") == "17" or str(cat_item.get("code", "")).strip().rstrip(".") == "17"):
            _, ceiling_adjs = self.repo.get_specific_sizes_and_adjs_for_block(
                MainItemBlock(name=cat_item.get("name", ""), raw_item=cat_item)
            )
            ceiling_text = f"{combined_clean} {qc_clean}"
            k_adj = None
            k_value = None
            if "truc tiep" in ceiling_text or "khong co khung xuong" in ceiling_text:
                k_value = 0.7
                k_adj = next((a for a in ceiling_adjs if "k=0,7" in remove_accents(a.get("name", "")).lower().replace(" ", "")), None)
            elif "giat cap" in ceiling_text or "trang tri hoa van" in ceiling_text or "hoa van" in ceiling_text:
                k_value = 1.1
                k_adj = next((a for a in ceiling_adjs if "k=1,1" in remove_accents(a.get("name", "")).lower().replace(" ", "")), None)
            if k_adj:
                main_item_k = k_value

            cat_name_clean = remove_accents(cat_item.get("name", "")).lower()
            if "tran go" in cat_name_clean or "tran go" in ceiling_text:
                reduction = None
                if "khong hoan thien" in ceiling_text or all(k in ceiling_text for k in ["khong bao", "khong son", "khong ghep"]):
                    reduction = -200000
                elif "khong son pu" in ceiling_text:
                    reduction = -100000
                elif "chi son phu" in ceiling_text:
                    reduction = -70000
                if reduction is not None:
                    wood_adj = next((a for a in ceiling_adjs if float(a.get("price", 0)) == reduction), None)
                    if wood_adj:
                        matched_adjs.append(wood_adj)

        if not cat_item:
            final_name = clean_ten
            if bracket_notes and bracket_notes not in final_name:
                final_name += f" {bracket_notes}"
            block = MainItemBlock(
                name=final_name or "Công trình (Chưa khớp QĐ 46)",
                unit=dvt or "m2",
                qty=qty,
                qty_expr=qty_expr,
                price=0.0,
                section="II",
                he_so=self.default_he_so_nha,
                notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
            )
            return MatchResult(raw, block, 0.2, "Không tìm thấy công trình tương ứng trong QĐ 46")

        # -------------------------------------------------------------
        # 3. CONSTRUCT RESULT BLOCK
        # -------------------------------------------------------------
        # Check if cat_item name itself has coefficient (e.g. "K = 0,8" or "nhân hệ số K = 0,8")
        if main_item_k is None and cat_item:
            m_k_item = re.search(r'\b[Kk]\s*=\s*([\d,\.]+)', cat_item.get("name", ""))
            if m_k_item:
                try:
                    k_parsed = float(m_k_item.group(1).replace(',', '.'))
                    if k_parsed > 0 and k_parsed != 1.0:
                        main_item_k = k_parsed
                except Exception:
                    pass

        orig_cat_price = float(cat_item.get("price", 0))
        item_unit = cat_item.get("unit") or dvt or "m2"

        # Apply main item coefficient directly to unit price (User requirement:
        # "2. Ở chỗ nhân hệ số mục chính thì nhân thẳng vào đơn giá nhé, đừng để 0,8 ở đây. như này là sai")
        if main_item_k is not None and main_item_k != 1.0:
            item_price = float(rounded_vnd(orig_cat_price * main_item_k))
            int_cat_p = rounded_vnd(orig_cat_price) if orig_cat_price == int(orig_cat_price) else orig_cat_price
            price_expr = f"{int_cat_p}*{format_expression_number(main_item_k)}"
            hs_val = 1.0
        else:
            item_price = orig_cat_price
            price_expr = ""
            hs_val = matched_he_so if matched_he_so is not None else self.default_he_so_nha

        scanned_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(raw.get("ten_tai_san") or clean_ten or "")).strip()
        display_block_name = synthesize_combined_item_name(cat_item, scanned_name, matched_adjs, raw)

        block = MainItemBlock(
            name=display_block_name,
            unit=item_unit,
            qty=qty,
            qty_expr=qty_expr,
            price=item_price,
            base_price=item_price,
            price_expr=price_expr,
            section="II",
            he_so=hs_val,
            code=cat_item.get("code", ""),
            raw_item=cat_item,
            notes=self._resolve_notes(quy_cach, raw.get("ghi_chu", ""), qty_expr)
        )

        # Attach pre-matched adjustments
        for adj in matched_adjs:
            a_price = float(adj.get("price", 0))
            is_area = "khu" not in (adj.get("unit") or "").lower()
            adj_item = AdjustmentItem(
                name=adj.get("name", ""),
                code=adj.get("code", ""),
                unit=adj.get("unit") or item_unit,
                qty=qty if is_area else 1.0,
                qty_expr=qty_expr if is_area else "",
                price=a_price,
                he_so=float(adj.get("he_so", self.default_he_so_nha))
            )
            block.adjustments.append(adj_item)

        # Luôn quét available_adjs của chính block này từ QĐ 46 để áp dụng các điều chỉnh ngữ nghĩa thông minh
        _, available_adjs = self.repo.get_specific_sizes_and_adjs_for_block(block)

        def norm_name(n: str) -> str:
            n = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(n)).strip()
            return remove_accents(n).lower()

        existing_adj_names = {norm_name(a.name) for a in block.adjustments}
        has_trat_adj = any("khong trat" in norm_name(a.name) for a in block.adjustments)
        has_nap_adj = any("khong co nap" in norm_name(a.name) or "khong nap" in norm_name(a.name) for a in block.adjustments)
        has_chim_adj = any("chim" in norm_name(a.name) for a in block.adjustments)
        has_voi_adj = any("voi ve" in norm_name(a.name) or "khong son" in norm_name(a.name) or "tuong son" in norm_name(a.name) or "co son" in norm_name(a.name) or "son tinh dien" in norm_name(a.name) or "son" in norm_name(a.name) for a in block.adjustments)
        has_cua_adj = any("cua" in norm_name(a.name) for a in block.adjustments)
        has_wc_adj = any("ve sinh" in norm_name(a.name) or "wc" in norm_name(a.name) for a in block.adjustments)
        has_dien_adj = any("dien" in norm_name(a.name) for a in block.adjustments)
        has_nuoc_adj = any("cap nuoc" in norm_name(a.name) or "nuoc" in norm_name(a.name) for a in block.adjustments)
        has_nen_adj = any("nen" in norm_name(a.name) for a in block.adjustments)
        has_mong_adj = any("giang mong" in norm_name(a.name) or "mong" in norm_name(a.name) for a in block.adjustments)
        has_pu_adj = any("son pu" in norm_name(a.name) for a in block.adjustments)
        has_thang_adj = any("cau thang" in norm_name(a.name) for a in block.adjustments)
        has_mai_adj = any("mai" in norm_name(a.name) or "lop" in norm_name(a.name) for a in block.adjustments)
        has_tuong_adj = any("tuong" in norm_name(a.name) or "gach" in norm_name(a.name) for a in block.adjustments)

        # --- CHIỀU CAO HỘC / CHÁI LỆCH CHUẨN (nếu có trong available_adjs) ---
        h_adj_tang = next((a for a in available_adjs if "chieu cao" in remove_accents(a.get("name", "")).lower() and "tang 0,1m" in remove_accents(a.get("name", "")).lower()), None)
        h_adj_giam = next((a for a in available_adjs if "chieu cao" in remove_accents(a.get("name", "")).lower() and "giam 0,1m" in remove_accents(a.get("name", "")).lower()), None)

        if h_adj_tang or h_adj_giam:
            m_h = re.search(r'(?:cao\s*hoc|cao\s*h\u1ed9c|chieu\s*cao\s*hoc|chieu\s*cao|cao\s*giot|cao\s*mai|cao)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m', combined_clean)
            if m_h:
                actual_h = float(m_h.group(1).replace(',', '.'))
                cat_name_clean = remove_accents(cat_item.get("name", "")).lower()
                m_std = re.search(r'(?:chieu\s*cao\s*(?:trung\s*binh\s*)?moi\s*tang|chieu\s*cao\s*hoc|chieu\s*cao\s*cot\s*cai|cao\s*hoc|hoc\s*cao|hoc|cao)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m', cat_name_clean)
                if m_std:
                    std_h = float(m_std.group(1).replace(',', '.'))
                elif any(k in cat_name_clean for k in ["nha 1 tang", "nha 2 tang", "nha tu 3", "biet thu", "pl01 - iii"]):
                    std_h = 3.6
                else:
                    std_h = 3.0
                delta_h = round(actual_h - std_h, 2)
                if abs(delta_h) >= 0.05:
                    steps = round(abs(delta_h) / 0.1)
                    if delta_h > 0 and h_adj_tang:
                        step_p = float(h_adj_tang.get("price", 23000))
                        adj_p = step_p * steps
                        m_target = re.search(r'chiều cao\s+([a-zA-Zà-ỹÀ-Ỹ\s]+?)\s+khác', h_adj_tang.get("name", ""), re.IGNORECASE)
                        term_str = m_target.group(1).strip() if m_target else ("nhà" if any(k in cat_name_clean for k in ["nha", "ot", "kiot", "quan"]) else "chái")
                        adj_name = f"Khi chiều cao {term_str} khác với mức quy định, tăng {delta_h:g}m ({steps} lần x 0,1m)"
                        block.adjustments.append(AdjustmentItem(
                            name=adj_name,
                            code=h_adj_tang.get("code", ""),
                            unit=cat_item.get("unit") or item_unit,
                            qty=qty,
                            qty_expr=qty_expr,
                            price=adj_p,
                            price_expr=f"{format_expression_number(step_p)}*{steps}",
                            he_so=float(h_adj_tang.get("he_so", self.default_he_so_nha))
                        ))
                        existing_adj_names.add(norm_name(h_adj_tang.get("name", "")))
                    elif delta_h < 0 and h_adj_giam:
                        step_p = -abs(float(h_adj_giam.get("price", 23000)))
                        adj_p = step_p * steps
                        m_target = re.search(r'chiều cao\s+([a-zA-Zà-ỹÀ-Ỹ\s]+?)\s+khác', h_adj_giam.get("name", ""), re.IGNORECASE)
                        term_str = m_target.group(1).strip() if m_target else ("nhà" if any(k in cat_name_clean for k in ["nha", "ot", "kiot", "quan"]) else "chái")
                        adj_name = f"Khi chiều cao {term_str} khác với mức quy định, giảm {abs(delta_h):g}m ({steps} lần x 0,1m)"
                        block.adjustments.append(AdjustmentItem(
                            name=adj_name,
                            code=h_adj_giam.get("code", ""),
                            unit=cat_item.get("unit") or item_unit,
                            qty=qty,
                            qty_expr=qty_expr,
                            price=adj_p,
                            price_expr=f"{format_expression_number(step_p)}*{steps}",
                            he_so=float(h_adj_giam.get("he_so", self.default_he_so_nha))
                        ))
                        existing_adj_names.add(norm_name(h_adj_giam.get("name", "")))

        has_specific_1_side_unpainted = any(
            "khong son" in remove_accents(a.get("name", "")).lower()
            and any(k in remove_accents(a.get("name", "")).lower() for k in ["1 mat", "mot mat", "tuong ngoai", "1 ben", "mot ben"])
            for a in available_adjs
        )
        is_one_side_unpainted = (
            any(k in combined_clean for k in [
                "tuong ngoai khong son", "khong son tuong ngoai",
                "tuong trong khong son", "khong son tuong trong",
                "khong son 1 mat", "khong son mot mat", "khong son 01 mat",
                "1 mat khong son", "mot mat khong son", "01 mat khong son",
                "chi son 1 mat", "chi son mot mat", "chi son 01 mat",
                "son 1 mat", "son mot mat", "son 01 mat",
                "1 ben khong son", "mot ben khong son", "khong son 1 ben", "khong son mot ben"
            ]) or (
                any(k in combined_clean for k in ["khong son", "chua son", "tuong moc"])
                and any(k in combined_clean for k in ["tuong ngoai", "ngoai,", "ngoai ", "1 mat", "mot mat", "01 mat", "1 ben", "mot ben"])
                and not any(k in combined_clean for k in ["2 mat", "hai mat", "02 mat", "ca hai mat", "ca 2 mat", "trong va ngoai", "trong ngoai"])
            )
        )

        for adj in available_adjs:
            adj_name = adj.get("name", "")
            adj_clean_norm = norm_name(adj_name)
            if adj_clean_norm in existing_adj_names:
                continue
            adj_clean = remove_accents(adj_name).lower()
            if "chieu cao" in adj_clean and ("0,1m" in adj_clean or "0.1m" in adj_clean):
                continue
            should_add = False

            # --- NHÓM 1: TRÁT TƯỜNG (1 mặt vs không trát) ---
            if not has_trat_adj:
                # 1a. Trát 1 mặt (hiện trạng chỉ trát 1 mặt = không trát 1 mặt theo QĐ 46)
                if any(k in combined_clean for k in ["trat 1 mat", "trat mot mat", "chi trat 1 mat", "chi trat mot mat", "trat trong", "chi trat trong", "trat ngoai", "chi trat ngoai", "trat 1 ben", "trat mot ben"]):
                    if "khong trat 1 mat" in adj_clean or ("khong trat" in adj_clean and ("1 mat" in adj_clean or "mot mat" in adj_clean or "1 mat" in adj.get("unit", "").lower())):
                        should_add = True
                    elif "khong trat" in adj_clean and "130.000" in adj_name and ("san" in adj.get("unit", "").lower() or "xd" in adj.get("unit", "").lower()):
                        should_add = True
                # 1b. Không trát toàn bộ (xây thô, tường mộc, chưa trát)
                elif any(k in combined_clean for k in ["khong trat", "chua trat", "xay tho khong trat", "tuong tho khong trat", "khong trat vxm"]):
                    if "khong trat" in adj_clean and not any(k in adj_clean for k in ["1 mat", "mot mat"]):
                        should_add = True

            # --- NHÓM 2: SƠN TƯỜNG vs VÔI VE ---
            if not should_add and not has_voi_adj:
                # 2a. Tường quét vôi ve (Nhà dân dụng chuẩn là đã sơn, kiểm kê ghi quét vôi ve thì giảm trừ theo QĐ 46; hoặc hàng rào chuẩn là chưa vôi/sơn thì tăng)
                if any(k in combined_clean for k in ["quet voi ve", "voi ve", "quet voi", "tuong voi ve", "tuong quet voi", "tuong quet voi ve"]) and not any(k in combined_clean for k in ["tuong son", "son"]):
                    if ("quet voi ve" in adj_clean or "voi ve" in adj_clean or "quet voi" in adj_clean) and "khong" not in adj_clean:
                        if "1 mat" in adj_clean or "mot mat" in adj_clean:
                            if any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat", "1 ben", "mot ben"]) and not any(k in combined_clean for k in ["2 mat", "hai mat", "02 mat", "2 ben", "hai ben"]):
                                should_add = True
                        elif "2 mat" in adj_clean or "hai mat" in adj_clean:
                            if any(k in combined_clean for k in ["2 mat", "hai mat", "02 mat", "2 ben", "hai ben"]) or not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat", "1 ben", "mot ben"]):
                                should_add = True
                        elif "giam" in adj_clean or "tang" in adj_clean:
                            should_add = True
                # 2b. Tường không sơn / tường mộc (chưa sơn hoàn thiện)
                elif is_unpainted or is_one_side_unpainted or any(k in combined_clean for k in ["khong son", "chua son", "tuong moc", "tuong tho chua son", "chua quet son"]):
                    if "khong son" in adj_clean:
                        if has_specific_1_side_unpainted:
                            if is_one_side_unpainted:
                                if any(k in adj_clean for k in ["1 mat", "mot mat", "tuong ngoai", "1 ben", "mot ben"]):
                                    should_add = True
                            else:
                                if not any(k in adj_clean for k in ["1 mat", "mot mat", "tuong ngoai", "1 ben", "mot ben"]):
                                    should_add = True
                        else:
                            should_add = True
                # 2c. Không quét vôi ve (áp dụng cho chuồng trại / nhà tạm vốn có đơn giá gốc là vôi ve)
                elif any(k in combined_clean for k in ["khong quet voi ve", "khong voi ve", "chua quet voi ve", "khong quet voi"]):
                    if "khong quet voi ve" in adj_clean:
                        should_add = True
                # 2d. Tường sơn (khi công trình chuẩn là vôi ve hoặc chưa sơn, nếu hiện trạng sơn tường thì tăng)
                elif not is_unpainted and any(k in combined_clean for k in ["tuong son", "quet son", "son"]) and not any(k in combined_clean for k in ["mai che", "canh cong", "son pu"]):
                    if "son tinh dien" in adj_clean and "son tinh dien" not in combined_clean:
                        pass
                    elif "son" in adj_clean and not any(k in adj_clean for k in ["khong son", "chua son", "pu", "nhu"]):
                        if "1 mat" in adj_clean or "mot mat" in adj_clean:
                            # Chỉ tăng sơn 1 mặt khi ghi rõ 1 mặt (và không ghi 2 mặt)
                            if any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat", "1 ben", "mot ben"]) and not any(k in combined_clean for k in ["2 mat", "hai mat", "02 mat", "2 ben", "hai ben"]):
                                should_add = True
                        elif "2 mat" in adj_clean or "hai mat" in adj_clean:
                            # Tăng sơn 2 mặt khi ghi 2 mặt HOẶC khi chỉ ghi chung chung 'sơn'/'quét sơn'
                            if any(k in combined_clean for k in ["2 mat", "hai mat", "02 mat", "2 ben", "hai ben"]) or not any(k in combined_clean for k in ["1 mat", "mot mat", "01 mat", "1 ben", "mot ben"]):
                                should_add = True
                        elif "tang" in adj_clean or "tuong son" in adj_clean:
                            should_add = True

            # --- NHÓM 3: CỬA ĐI, CỬA SỔ ---
            if not should_add and not has_cua_adj:
                # 3a. Không có cửa / chưa làm cửa / nhà thô chưa cửa
                if any(k in combined_clean for k in ["khong co cua", "chua co cua", "khong cua", "chua lap cua", "chua lam cua", "tho chua cua"]):
                    if "khong co cua" in adj_clean:
                        should_add = True
                # 3b. Cửa nhôm kính thường / nhôm cỏ
                elif any(k in combined_clean for k in ["nhom co", "nhom kinh thuong", "nhom thuong", "nhom kinh loai thuong"]):
                    if "nhom kinh loai thuong" in adj_clean or "nhom kinh thuong" in adj_clean:
                        should_add = True
                # 3c. Cửa sắt xếp bọc tôn, cửa tôn khung thép
                elif any(k in combined_clean for k in ["sat xep boc ton", "ton khung thep", "cua ton khung thep", "cua ton", "cua sat xep", "cua keo ton"]):
                    if "sat xep boc ton" in adj_clean or "cua ton khung thep" in adj_clean or "ton khung thep" in adj_clean:
                        should_add = True
                # 3d. Cửa gỗ nhóm II-III / IV
                elif any(k in combined_clean for k in ["cua go nhom ii", "cua go nhom iii", "go nhom 2", "go nhom 3"]):
                    if "cua go nhom ii-iii" in adj_clean:
                        should_add = True
                elif any(k in combined_clean for k in ["cua go nhom iv", "go nhom iv", "go nhom 4"]):
                    if "cua go nhom iv" in adj_clean:
                        should_add = True
                # 3e. Cửa kính uPVC
                elif any(k in combined_clean for k in ["cua upvc", "kinh upvc", "cua nhua loi thep"]):
                    if "cua kinh upvc" in adj_clean:
                        should_add = True

            # --- NHÓM 4: CẤP NƯỚC, ĐIỆN, VỆ SINH ---
            if not should_add:
                # 4a. Cấp nước
                if not has_nuoc_adj:
                    if any(k in combined_clean for k in ["khong co cap nuoc", "chua co cap nuoc", "chua co nuoc", "khong co nuoc", "chua keo nuoc", "khong cap nuoc", "khong he thong nuoc"]):
                        if ("khong co he thong cap nuoc" in adj_clean or "khong co cap nuoc" in adj_clean) or (adj.get("price", 0) < 0 and "cap nuoc" in adj_clean):
                            should_add = True
                    elif (
                        any(k in combined_clean for k in ["co cap nuoc", "co he thong cap nuoc", "co nuoc sinh hoat", "dien, nuoc", "dien nuoc", "he thong nuoc"]) or
                        ("nuoc" in combined_clean and not any(k in combined_clean for k in ["khong", "chua", "be nuoc", "gieng", "thoat nuoc"]))
                    ):
                        if ("co he thong cap nuoc" in adj_clean or "co cap nuoc" in adj_clean) and "khong" not in adj_clean and "chua" not in adj_clean and adj.get("price", 0) > 0:
                            should_add = True
                # 4b. Điện sinh hoạt
                if not should_add and not has_dien_adj:
                    if any(k in combined_clean for k in ["khong co dien", "chua co dien", "khong dien", "chua keo dien", "chua co he thong dien"]):
                        if "khong co he thong dien" in adj_clean or "khong co dien" in adj_clean or (adj.get("price", 0) < 0 and "he thong dien" in adj_clean):
                            should_add = True
                    elif any(k in combined_clean for k in ["co dien", "co he thong dien", "dien sinh hoat"]):
                        if ("co he thong dien" in adj_clean or "co dien" in adj_clean) and "khong" not in adj_clean and "chua" not in adj_clean and adj.get("price", 0) > 0:
                            should_add = True
                # 4c. Vệ sinh khép kín
                if not should_add and not has_wc_adj:
                    if any(k in combined_clean for k in ["khong co ve sinh khep kin", "khong ve sinh khep kin", "ve sinh ngoai", "wc ngoai", "khong co wc", "ve sinh ngoai nha", "khong khep kin"]):
                        if "khong co ve sinh khep kin" in adj_clean or "khong co ve sinh" in adj_clean or (adj.get("price", 0) < 0 and "ve sinh khep kin" in adj_clean):
                            should_add = True
                    elif ("ve sinh khep kin" in combined_clean or "wc khep kin" in combined_clean) and not any(k in combined_clean for k in ["khong", "chua", "ngoai"]):
                        if any(k in combined_clean for k in ["nhieu hon 1", "nhieu hon mot", "2 ve sinh", "3 ve sinh", "2 khu ve sinh", "3 khu ve sinh", "2 wc", "3 wc", "ve sinh thu 2"]):
                            if "nhieu hon mot" in adj_clean:
                                should_add = True
                        elif "nhieu hon mot" not in adj_clean and "2.000.000" not in adj_name and "1.800.000" not in adj_name:
                            if ("co khu ve sinh" in adj_clean or "co 1 khu ve sinh" in adj_clean or "co ve sinh khep kin" in adj_clean) and "khong" not in adj_clean and adj.get("price", 0) > 0:
                                should_add = True
                # 4d. Hệ thống chống sét
                if not should_add and "chong set" in combined_clean and not any(k in combined_clean for k in ["khong", "chua"]):
                    if "chong set" in adj_clean and ("co he thong chong set" in adj_clean or "chong set" in adj_clean) and adj.get("price", 0) > 0:
                        should_add = True

            # --- NHÓM 5: MÁI LỢP & KẾT CẤU MÁI ---
            if not should_add and not has_mai_adj:
                t_no_bt = re.sub(r'\bbe\s*tong\b|\bbtct\b|\bbt\b|\bboc\s*ton\b|\bcua\s*(?:di\s*)?(?:bang\s*)?ton\b|\bton\s*khung\b', '', combined_clean)
                # 5a. Không đổ BT sàn mái (giảm trừ cho công trình chuẩn có mái BTCT)
                if ("khong do bt san mai" in adj_clean or "khong do mai" in adj_clean or "khong do be tong" in adj_clean):
                    if any(k in combined_clean for k in ["khong do bt san mai", "khong do mai", "khong do be tong mai", "khong do san mai", "khong mai btct"]):
                        should_add = True
                # 5b. Mái BTCT (bổ sung tăng giá cho công trình không có mái BTCT trong giá gốc)
                elif "mai btct" in adj_clean and "khong" not in adj_clean and adj.get("price", 0) > 0:
                    if any(k in combined_clean for k in ["mai btct", "do mai btct", "san mai btct", "mai be tong", "mai bang btct"]):
                        should_add = True
                # 5c. Tôn xốp chống nóng
                elif any(k in adj_clean for k in ["ton xop", "ton chong nong", "chong nong"]):
                    if any(k in combined_clean for k in ["ton xop", "ton chong nong", "ton pu", "ton 3 lop", "ton mat", "chong nong"]):
                        should_add = True
                # 5d. Lợp tôn thông thường
                elif ("lop ton" in adj_clean or "mai lop ton" in adj_clean or "mai ton" in adj_clean or ("ton" in adj_clean and "boc ton" not in adj_clean)) and not any(k in adj_clean for k in ["xop", "chong nong", "ton pu", "lay sang", "nhua", "olympic", "kinh", "tranh"]):
                    is_mai_che = str(cat_item.get("code", "")).startswith("5.") or str(cat_item.get("scope", "")).startswith("5.") or cat_item.get("name", "").startswith("Mái che")
                    if not is_mai_che:
                        if (any(k in t_no_bt for k in ["lop ton", "mai ton", "mai lop ton", "ton song", "ton lanh"]) or bool(re.search(r'\b(?:mai|lop)\s+ton\b', t_no_bt))) and not any(k in t_no_bt for k in ["ton xop", "chong nong", "lay sang", "ton nhua", "olympic"]):
                            should_add = True
                # 5e. Fibro xi măng
                elif any(k in adj_clean for k in ["fibroxm", "fibro xm", "fibro", "xi mang"]):
                    if any(k in combined_clean for k in ["fibro xm", "fibroxm", "fibro", "fi bro", "xi mang"]) and not any(k in combined_clean for k in ["hoa xi mang", "hoa xm"]):
                        should_add = True
                # 5f. Lợp ngói 10v/m2
                elif "10v" in adj_clean or "10 v" in adj_clean:
                    if any(k in combined_clean for k in ["10v", "10 v", "ngoi 10v"]):
                        should_add = True
                # 5g. Ngói nhựa
                elif "ngoi nhua" in adj_clean:
                    if any(k in combined_clean for k in ["ngoi nhua", "nhua"]):
                        should_add = True
                # 5h. Không lợp mái ngói
                elif "khong lop mai ngoi" in adj_clean or "khong lop ngoi" in adj_clean:
                    if any(k in combined_clean for k in ["khong lop mai ngoi", "khong lop ngoi", "khong ngoi"]):
                        should_add = True
                # 5i. Nhựa lấy sáng
                elif "lay sang" in adj_clean or "ton nhua" in adj_clean:
                    if any(k in combined_clean for k in ["lay sang", "ton nhua", "nhua lay sang"]):
                        should_add = True
                # 5j. Kính cường lực
                elif "kinh" in adj_clean:
                    if any(k in combined_clean for k in ["kinh cuong luc", "mai kinh", "lop kinh"]):
                        should_add = True
                # 5k. Olympic / nhựa thông minh
                elif "olympic" in adj_clean or "thong minh" in adj_clean:
                    if any(k in combined_clean for k in ["olympic", "nhua thong minh", "tam nhua"]):
                        should_add = True
                # 5l. Bạt xếp
                elif "luon song" in adj_clean or "bat xep" in adj_clean:
                    if any(k in combined_clean for k in ["bat xep", "luon song"]):
                        should_add = True
                # 5m. Xác rắn
                elif "xac ran" in adj_clean:
                    if any(k in combined_clean for k in ["xac ran", "bat xac ran"]):
                        should_add = True
                # 5n. Mái tranh
                elif "lop tranh" in adj_clean or "mai tranh" in adj_clean or "tranh" in adj_clean:
                    if any(k in combined_clean for k in ["mai tranh", "lop tranh", "tranh"]):
                        should_add = True
                # 5o. Mái ngói (bổ sung cho công trình gốc không có ngói)
                elif ("mai ngoi" in adj_clean or "lop ngoi" in adj_clean) and adj.get("price", 0) > 0 and not any(k in adj_clean for k in ["10v", "khong"]):
                    if any(k in combined_clean for k in ["mai ngoi", "lop ngoi"]):
                        should_add = True
                # 5p. Không có mái
                elif "khong co mai" in adj_clean or "khong mai" in adj_clean:
                    if any(k in combined_clean for k in ["khong co mai", "khong mai", "chua co mai"]):
                        should_add = True

            # --- NHÓM XÀ GỒ THÉP / SƯỜN MÁI ---
            if not should_add:
                if any(k in combined_clean for k in ["xa go thep", "xa go bang thep", "suon mai thep", "suon mai bang thep", "xa go sat"]):
                    if any(k in combined_clean for k in ["ket hop go", "va go", "go va thep"]):
                        if "ket hop go" in adj_clean:
                            should_add = True
                    elif "xa go bang thep" in adj_clean and "ket hop go" not in adj_clean:
                        should_add = True

            # --- NHÓM 6: VẬT LIỆU XÂY TƯỜNG (LOẠI GẠCH) ---
            if not should_add and not has_tuong_adj:
                if ("150" in combined_clean and "dac" in combined_clean) or "gach dac 150" in combined_clean:
                    if "gach dac 150" in adj_clean:
                        should_add = True
                elif ("220" in combined_clean and "dac" in combined_clean) or "gach dac 220" in combined_clean:
                    if "gach dac 220" in adj_clean:
                        should_add = True
                elif ("110" in combined_clean and "dac" in combined_clean) or "gach dac 110" in combined_clean:
                    if "gach dac 110" in adj_clean:
                        should_add = True
                elif ("taplo 150" in combined_clean or "tap lo 150" in combined_clean):
                    if "tap lo 150" in adj_clean or "taplo 150" in adj_clean:
                        should_add = True
                elif any(k in combined_clean for k in ["taplo 110", "tap lo 110", "taplo 100", "tap lo 100", "taplo", "tap lo"]):
                    if "tap lo 110" in adj_clean or "taplo 110" in adj_clean or "taplo 100" in adj_clean or "than xay tap lo" in adj_clean or ("tap lo" in adj_clean and not any(d in adj_clean for d in ["100", "110", "150", "220"])):
                        should_add = True
                elif "2 lo" in combined_clean:
                    if "220" in combined_clean and "2 lo 220" in adj_clean:
                        should_add = True
                    elif "110" in combined_clean and "2 lo 110" in adj_clean:
                        should_add = True
                    elif "2 lo" in adj_clean:
                        should_add = True
                elif "khong nung" in combined_clean:
                    if "220" in combined_clean and "khong nung 220" in adj_clean:
                        should_add = True
                    elif "110" in combined_clean and "khong nung 110" in adj_clean:
                        should_add = True
                    elif "khong nung" in adj_clean:
                        should_add = True
                elif any(k in combined_clean for k in ["4, 6 lo", "4-6 lo", "4 lo", "6 lo"]):
                    if "150" in combined_clean and ("150" in adj_clean and any(k in adj_clean for k in ["4, 6 lo", "4-6 lo", "4 lo", "6 lo"])):
                        should_add = True
                    elif ("110" in combined_clean or "100" in combined_clean) and (("110" in adj_clean or "100" in adj_clean) and any(k in adj_clean for k in ["4, 6 lo", "4-6 lo", "4 lo", "6 lo"])):
                        should_add = True
                elif "to ong" in combined_clean:
                    if "to ong" in adj_clean:
                        should_add = True

            # --- NHÓM 7: BỂ NƯỚC, BỂ PHỐT (Mục 12, 13, 28) ---
            if not should_add:
                # 7a. Bể không có nắp (bể hở, chưa đậy nắp, chưa làm nắp BT)
                if not has_nap_adj and any(k in combined_clean for k in ["be ho", "chua co nap", "chua lam nap", "khong nap", "khong co nap", "chua day nap", "khong nap day"]):
                    if "khong co nap day bt" in adj_clean or "khong co nap" in adj_clean:
                        should_add = True
                # 7b. Đặt chìm dưới đất
                elif not has_chim_adj and any(k in combined_clean for k in ["dat chim", "xay chim", "be chim"]) and not any(k in combined_clean for k in ["noi", "tren mat dat"]):
                    if "dat chim" in adj_clean or ("chim" in adj_clean and "giam" not in adj_clean and "khong" not in adj_clean):
                        should_add = True

            # --- NHÓM 8: CỘT CỔNG, CÔNG TRÌNH XÂY KHÔNG TRÁT (Mục 7.1) ---
            if not should_add and not has_trat_adj:
                if any(k in combined_clean for k in ["cot khong trat", "cot tho", "xay tho", "gach tran", "khong trat"]):
                    if "khong trat" in adj_clean and "cot" in combined_clean:
                        should_add = True

            # --- NHÓM 8b: PHÀO CHỈ CỘT CỔNG (Mục 7.1) ---
            if not should_add and any(k in combined_clean for k in ["khong dap phao chi", "khong dap phao", "khong phao chi", "khong phao", "khong co phao chi", "khong go phao"]):
                if ("khong dap phao chi" in adj_clean or "khong dap phao" in adj_clean) and "chit mach" not in adj_clean:
                    should_add = True

            # --- NHÓM 9: TRẦN GỖ (Mục 17) ---
            if not should_add and not has_pu_adj:
                if any(k in combined_clean for k in ["tran moc", "chua son pu", "khong son pu", "go moc"]):
                    if "khong son pu" in adj_clean:
                        should_add = True

            # --- NHÓM 10: CẦU THANG XÂY THÔ ---
            if not should_add and not has_thang_adj:
                if any(k in combined_clean for k in ["cau thang xay tho", "cau thang tho", "thang tho", "chua co tay vin", "chua op bac"]):
                    if "cau thang chi moi xay tho" in adj_clean or "cau thang xay tho" in adj_clean:
                        should_add = True

            # --- NHÓM 11: NỀN & MÓNG ---
            if not should_add:
                # 11a. Nền
                if not has_nen_adj:
                    if any(k in combined_clean for k in ["nen dat", "chua lang nen", "khong lang nen", "nen tu nhien", "chua do nen"]):
                        if "khong lang nen" in adj_clean or "nen bang dat" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["nen lang xi mang", "lang ximang", "lang vxm", "nen lang vxm"]):
                        if "nen lang xi mang" in adj_clean or "nen lang ximang" in adj_clean or "nen lang vxm" in adj_clean or "nen lang vua xi mang" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["ceramic", "gach ceramic"]):
                        if "ceramic" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["granit", "da granit"]):
                        if "granit" in adj_clean:
                            should_add = True
                    elif "lien doanh" in combined_clean:
                        if "lien doanh" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["hoa ximang", "hoa xi mang", "hoa xm"]):
                        if "hoa ximang" in adj_clean or "hoa xi mang" in adj_clean:
                            should_add = True
                    elif "dat nung" in combined_clean:
                        if "dat nung" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["da dam", "be tong da dam"]):
                        if "da dam" in adj_clean:
                            should_add = True
                # 11b. Móng & Giằng móng
                if not should_add and not has_mong_adj:
                    # Giảm trừ khi không có giằng móng (nhà chuẩn có giằng móng)
                    if any(k in combined_clean for k in ["khong co giang mong", "khong giang mong", "khong co giang btct", "mong khong giang"]):
                        if "khong co giang mong btct" in adj_clean or "khong co giang mong" in adj_clean:
                            should_add = True
                    # Bổ sung tăng giá khi CÓ giằng móng BTCT (công trình liền kề 4.6 hoặc công trình chưa có giằng trong giá chuẩn)
                    elif any(k in combined_clean for k in ["giang mong btct", "giang mong be tong", "co giang mong", "giang btct", "giang mong"]) and not any(k in combined_clean for k in ["khong", "chua"]):
                        if "co giang mong btct" in adj_clean or "co giang mong" in adj_clean:
                            should_add = True
                    # Móng BTCT kết hợp đá hộc (+250.000)
                    elif any(k in combined_clean for k in ["mong nha be tong cot thep ket hop", "mong btct ket hop da hoc", "mong be tong ket hop da"]) and not any(k in combined_clean for k in ["khong", "chua"]):
                        if "mong nha be tong cot thep ket hop" in adj_clean or "mong btct" in adj_clean:
                            should_add = True
                    elif any(k in combined_clean for k in ["khong do tru", "khong co tru", "tuong chiu luc khong tru"]):
                        if "khong do tru" in adj_clean:
                            should_add = True

            # --- NHÓM 12: LIÊN KẾT MẶT TƯỜNG (CÔNG TRÌNH LIỀN KỀ) ---
            if not should_add:
                if any(k in combined_clean for k in ["2 mat tuong", "2 mat giap", "giap 2 mat", "lien ket 2 mat"]):
                    if "2 mat tuong" in adj_clean:
                        should_add = True
                elif any(k in combined_clean for k in ["3 mat tuong", "3 mat giap", "giap 3 mat", "lien ket 3 mat"]):
                    if "3 mat tuong" in adj_clean:
                        should_add = True

            if should_add:
                a_price = float(adj.get("price", 0))
                adj_name = adj.get("name", "")

                # Nếu ghi tường ngoài không sơn / không sơn 1 mặt mà trong danh mục điều chỉnh của mục chính
                # không có điều chỉnh riêng cho 1 mặt không sơn thì lấy điều chỉnh giảm do tường không sơn rồi chia đôi ra
                if is_one_side_unpainted and not has_specific_1_side_unpainted and "khong son" in adj_clean and not any(k in adj_clean for k in ["pu", "nhu", "tinh dien"]):
                    a_price = rounded_vnd(a_price / 2.0)
                    formatted_half_p = format_currency(abs(a_price))
                    if any(k in combined_clean for k in ["tuong ngoai", "ngoai"]):
                        new_label = "Nếu tường ngoài không sơn"
                    else:
                        new_label = "Nếu tường không sơn 1 mặt"
                    adj_name = re.sub(r'^(?:[\s\-\–\—\•\*]+)?Nếu\s+(?:tường\s+)?không\s+sơn', f'- {new_label}', adj_name, flags=re.I)
                    adj_name = re.sub(r'(Giảm\s+)[0-9\.]+(?:\s*đ|\s*d)?', f'\\g<1>{formatted_half_p}', adj_name, flags=re.I)
                adj_raw_unit = str(adj.get("unit") or "").strip()
                if any(k in adj_raw_unit.lower() for k in ["m2 xd", "m² xd"]):
                    adj_unit = "m² XD"
                elif any(k in adj_raw_unit.lower() for k in ["m2", "m²"]):
                    adj_unit = "m²"
                elif any(k in adj_raw_unit.lower() for k in ["m3", "m³"]):
                    adj_unit = "m³"
                elif any(k in adj_raw_unit.lower() for k in ["md", "m"]):
                    adj_unit = "md"
                else:
                    adj_unit = adj_raw_unit or item_unit
                is_area = "khu" not in adj_raw_unit.lower()
                base_p = block.base_price if block.base_price is not None and block.base_price > 0 else block.price
                calc_p, calc_expr = compute_adjustment_price(adj_name, a_price, base_p)
                adj_item = AdjustmentItem(
                    name=adj_name,
                    code=adj.get("code", ""),
                    unit=adj_unit,
                    qty=qty if is_area else 1.0,
                    qty_expr=qty_expr if is_area else "",
                    price=calc_p if calc_expr else a_price,
                    price_expr=calc_expr,
                    he_so=float(adj.get("he_so", self.default_he_so_nha))
                )
                block.adjustments.append(adj_item)
                existing_adj_names.add(adj_clean_norm)
                if "khong trat" in adj_clean: has_trat_adj = True
                if "khong co nap" in adj_clean or "khong nap" in adj_clean: has_nap_adj = True
                if "chim" in adj_clean: has_chim_adj = True
                if "voi ve" in adj_clean or "son" in adj_clean: has_voi_adj = True
                if "cua" in adj_clean: has_cua_adj = True
                if "ve sinh" in adj_clean: has_wc_adj = True
                if "dien" in adj_clean: has_dien_adj = True
                if "cap nuoc" in adj_clean or "nuoc" in adj_clean: has_nuoc_adj = True
                if "mai" in adj_clean or "lop" in adj_clean: has_mai_adj = True
                if "tuong" in adj_clean or "gach" in adj_clean: has_tuong_adj = True
                if "nen" in adj_clean: has_nen_adj = True
                if "giang mong" in adj_clean: has_mong_adj = True
                if "son pu" in adj_clean: has_pu_adj = True
                if "cau thang" in adj_clean: has_thang_adj = True

        # Luôn đảm bảo tên mục chính được tổng hợp kết hợp chuẩn xác giữa QĐ 46 và tất cả điều chỉnh đã áp dụng
        if cat_item:
            block.name = synthesize_combined_item_name(cat_item, scanned_name, block.adjustments, raw)

        if block.adjustments:
            explanation += f" (+ {len(block.adjustments)} điều chỉnh kèm theo)"

        conf = 0.95 if item_price > 0 else 0.5
        return MatchResult(raw, block, conf, explanation)

    def _parse_combined_odt_cln_areas(self, text: str, total_qty: float, sub_specs: Optional[List[Any]] = None) -> Tuple[float, float]:
        if sub_specs:
            qty_odt = 0.0
            qty_cln = 0.0
            for sp in sub_specs:
                if isinstance(sp, dict):
                    sp_str = str(sp).lower()
                    sp_sl = float(sp.get("so_luong", 0.0) or 0.0)
                    if any(k in sp_str for k in ["odt", "ont", "dat o"]):
                        qty_odt = sp_sl
                    elif any(k in sp_str for k in ["cln", "cay lau nam", "vuon"]):
                        qty_cln = sp_sl
            if qty_odt > 0 or qty_cln > 0:
                if qty_odt > 0 and qty_cln == 0.0 and total_qty > qty_odt:
                    qty_cln = total_qty - qty_odt
                elif qty_cln > 0 and qty_odt == 0.0 and total_qty > qty_cln:
                    qty_odt = total_qty - qty_cln
                return qty_odt, qty_cln

        m_odt = re.search(r'(?:odt|ont|đất\s*ở|dat\s*o)\s*[:=–\-]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?', text, re.I)
        if not m_odt:
            m_odt = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?\s*(?:odt|ont|đất\s*ở|dat\s*o)', text, re.I)

        m_cln = re.search(r'(?:cln|cây\s*lâu\s*năm|cay\s*lau\s*nam|vườn|vuon)\s*[:=–\-]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?', text, re.I)
        if not m_cln:
            m_cln = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?\s*(?:cln|cây\s*lâu\s*năm|cay\s*lau\s*nam|vườn|vuon)', text, re.I)

        qty_odt = 0.0
        qty_cln = 0.0
        if m_odt:
            try: qty_odt = float(m_odt.group(1).replace(',', '.'))
            except ValueError: pass
        if m_cln:
            try: qty_cln = float(m_cln.group(1).replace(',', '.'))
            except ValueError: pass

        if qty_odt > 0 and qty_cln == 0.0 and total_qty > qty_odt:
            qty_cln = total_qty - qty_odt
        elif qty_cln > 0 and qty_odt == 0.0 and total_qty > qty_cln:
            qty_odt = total_qty - qty_cln
        elif qty_odt == 0.0 and qty_cln == 0.0:
            m_plus = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?\s*\+\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:m2|m²)?', text)
            if m_plus:
                try:
                    qty_odt = float(m_plus.group(1).replace(',', '.'))
                    qty_cln = float(m_plus.group(2).replace(',', '.'))
                except ValueError:
                    pass
            else:
                qty_odt = total_qty
                qty_cln = 0.0

        return qty_odt, qty_cln

    def _match_land_item(self, raw: Dict[str, Any], ten: str, quy_cach: str, dvt: str, qty: float, combined_text: str) -> Union[MatchResult, List[MatchResult]]:
        ten_clean = remove_accents(ten).lower()
        combined_clean = remove_accents(combined_text).lower()

        clean_dvt = dvt.strip() if dvt else "m²"
        if clean_dvt.lower() in ["m2", "m²"]:
            clean_dvt = "m²"

        # 1. Extract plot info for note: "Thửa ... tờ BĐ ...."
        raw_gc = str(raw.get("ghi_chu", "") or "").strip()
        search_sources = [raw_gc, quy_cach, combined_text]
        thua = str(raw.get("so_thua", "") or raw.get("thua", "") or "").strip()
        to_bd = str(raw.get("so_to_bd", "") or raw.get("to_bd", "") or raw.get("so_to", "") or "").strip()

        if not thua or not to_bd:
            for src in search_sources:
                if not thua:
                    m_thua = re.search(r'(?:số\s*thửa|thửa\s*số|thửa)\s*[:=]?\s*([0-9]+[a-zA-Z]*)', src, re.I)
                    if m_thua:
                        thua = m_thua.group(1).strip()
                if not to_bd:
                    m_to = re.search(r'(?:số\s*tờ\s*bđ|số\s*tờ|tờ\s*bđ|to\s*bd|tờ\s*bản\s*đồ|tờ)\s*[:=]?\s*([0-9]+[a-zA-Z]*)', src, re.I)
                    if m_to:
                        to_bd = m_to.group(1).strip()

        land_note = ""
        if thua and to_bd:
            land_note = f"Thửa {thua}, tờ BĐ {to_bd}"
        elif thua:
            land_note = f"Thửa {thua}"
        elif to_bd:
            land_note = f"Tờ BĐ {to_bd}"
        elif raw_gc:
            land_note = raw_gc

        if raw_gc and land_note and raw_gc not in land_note and land_note not in raw_gc:
            if not re.search(r'thửa|tờ', raw_gc, re.I):
                land_note = f"{land_note}; {raw_gc}"

        # 2. Check for combined residential + perennial land (ODT + CLN hoặc ONT + CLN):
        # User requirement:
        # "Nếu loại đất là ODT hoặc ONT thì chỉ cần dòng 1 là đất ở,
        #  còn nếu ODT + CLN hoặc ONT + CLN thì ghi cả 2 dòng là 1 đất ở và 2 Đất trồng cây lâu năm trong cùng thửa đất ở"
        is_combined_odt_cln = bool(
            re.search(r'\b(odt|ont|dat o)\s*[\+,\/&;]\s*(?:cln|cay lau nam|dat vuon)\b', combined_clean)
            or re.search(r'\b(cln|cay lau nam|dat vuon)\s*[\+,\/&;]\s*(?:odt|ont|dat o)\b', combined_clean)
            or re.search(r'\b(odt|ont|dat o)\s+(?:va|kem|cung)\s+(?:cln|cay lau nam|dat vuon)\b', combined_clean)
            or (
                ("odt" in combined_clean or "ont" in combined_clean)
                and ("cln" in combined_clean or "cay lau nam" in combined_clean)
                and "trong cung thua dat o" not in combined_clean
            )
            or (raw.get("sub_specs") and any("odt" in str(s).lower() or "ont" in str(s).lower() for s in raw["sub_specs"]) and any("cln" in str(s).lower() for s in raw["sub_specs"]))
        )

        if is_combined_odt_cln:
            qty_odt, qty_cln = self._parse_combined_odt_cln_areas(combined_text, qty, raw.get("sub_specs"))

            block_odt = MainItemBlock(
                name="Đất ở",
                unit=clean_dvt,
                qty=qty_odt,
                price=0.0,
                section="I",
                he_so=None,
                notes=land_note
            )
            res_odt = MatchResult(raw, block_odt, 1.0, "Dòng 1: Đất ở (tách từ ODT + CLN)")

            block_cln = MainItemBlock(
                name="Đất trồng cây lâu năm trong cùng thửa đất ở",
                unit=clean_dvt,
                qty=qty_cln,
                price=0.0,
                section="I",
                he_so=None,
                notes=land_note
            )
            res_cln = MatchResult(raw, block_cln, 1.0, "Dòng 2: Đất trồng cây lâu năm trong cùng thửa đất ở (tách từ ODT + CLN)")

            return [res_odt, res_cln]

        # 3. Single land item normalization:
        if bool(re.search(r'\bcln\b', ten_clean)) or "cay lau nam" in ten_clean:
            if "trong cung thua" in ten_clean or "trong cung thua dat o" in ten_clean or "trong cung thua" in combined_clean:
                display_name = "Đất trồng cây lâu năm trong cùng thửa đất ở"
            else:
                display_name = "Đất trồng cây lâu năm"
        elif bool(re.search(r'\bhnk\b', ten_clean)) or "hang nam" in ten_clean:
            display_name = "Đất trồng cây hàng năm khác"
        elif bool(re.search(r'\bluc\b', ten_clean)) or "trong lua" in ten_clean or bool(re.search(r'\bluc\b', combined_clean)):
            display_name = "Đất trồng lúa"
        elif bool(re.search(r'\bbhk\b', ten_clean)):
            display_name = "Đất bằng trồng cây hàng năm khác"
        elif bool(re.search(r'\bnkp\b', ten_clean)):
            display_name = "Đất nông nghiệp khác"
        elif bool(re.search(r'\brst\b', ten_clean)) or "rung san xuat" in ten_clean:
            display_name = "Đất rừng sản xuất"
        elif (
            bool(re.search(r'\b(odt|ont)\b', ten_clean))
            or "dat o" in ten_clean
            or "tho cu" in ten_clean
            or bool(re.search(r'\b(odt|ont)\b', combined_clean))
        ):
            # User rule: "Nếu loại đất là ODT hoặc ONT thì chỉ cần dòng 1 là đất ở"
            display_name = "Đất ở"
        elif ten:
            display_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(ten)).strip()
        else:
            display_name = "Đất ở"

        block = MainItemBlock(
            name=display_name,
            unit=clean_dvt,
            qty=qty,
            price=0.0,
            section="I",
            he_so=None,
            notes=land_note
        )
        return MatchResult(raw, block, 1.0, f"Mục đất đai ({display_name}): Đơn giá và hệ số để trống chờ nhập")
