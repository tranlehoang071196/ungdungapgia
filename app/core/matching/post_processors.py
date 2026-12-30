"""
Single source of truth for post-matching business rules shared across BOTH:
  - Direct Gemini API scan (`core.gemini_client.build_results_from_step1`)
  - Manual Gemini Web paste (`core.auto_matcher.AutoPricingMatcher.match_all_items`)

Keeping these rules here guarantees both scan pipelines stay 100% synchronized.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import eval_expr, format_expression_number, format_quantity, rounded_vnd, try_eval_expr
from core.models import AdjustmentItem, MainItemBlock
from data.catalog_repo import CatalogRepository, format_step_adj_name, parse_step_adjustment, remove_accents

CERAMIC_TILE_CODES = ("PL4.11.11", "PL4.11.12", "PL4.11.14", "PL4.11.15")
PL44_FLOOR_CODES = frozenset({"PL4.4.3", "PL4.4.4", "PL4.4.5", "PL4.4.6", "PL4.4.7"})
PL45_CLADDING_CODES = frozenset({
    "PL4.5.9", "PL4.5.10", "PL4.5.11", "PL4.5.12", "PL4.5.13", "PL4.5.14",
    "PL4.5.16", "PL4.5.17", "PL4.5.19", "PL4.5.20", "PL4.5.21", "PL4.5.22",
})

COUNT_UNIT_TOKENS = {
    "cai",
    "con",
    "bo",
    "cay",
    "bui",
    "goc",
    "khom",
    "mat",
    "chiec",
    "chau",
    "he thong",
    "ht",
    "ho",
    "diem",
}

STANDARD_HOUSE_HEIGHT_M: Dict[str, float] = {
    "PL1.4.1": 3.6,
    "PL1.4.2": 3.6,
    "PL1.4.3": 3.0,
    "PL1.4.4.1": 3.6,
    "PL1.4.4.2": 3.6,
    "PL1.4.4.3": 3.6,
    "PL1.4.5": 3.0,
    "PL2.1.4": 3.6,
    "PL2.2.1": 3.0,
}

HEIGHT_ADJ_CODES = {
    "DC1.4.2.41",
    "DC1.4.3.33",
    "DC1.4.4.8",
    "DC1.4.5.42",
    "DC2.2.1.35",
}


def is_count_unit(dvt: str) -> bool:
    """Return True when unit is a discrete count unit (Cái, Con, Cây, Bộ...) rather than m2/m3/md."""
    u = remove_accents(str(dvt or "").strip())
    return u in COUNT_UNIT_TOKENS


def sanitize_stt_and_content(tt: Any, noi_dung: Any) -> Tuple[str, str]:
    """Prevent AI-spilled item descriptions inside `tt` from blowing up the narrow STT column.

    Normal STTs like '1', '12a', 'II.1' are kept untouched. Oversized strings (>12 chars or >=3 words)
    have any leading STT token extracted while rescuing the remaining text into `noi_dung` if needed.
    """
    stt = re.sub(r"\s+", " ", str(tt or "")).strip()
    content = str(noi_dung or "").strip()
    if len(stt) <= 12 and len(stt.split()) <= 2:
        return stt, content
    m = re.match(r"^([IVX]+|\d+(?:\.\d+)*[a-zA-Z]?)\s*[.):\-–—]?\s+(.*)$", stt)
    if m:
        lead, rest = m.group(1).strip(), m.group(2).strip()
        if not content or len(content) < 8:
            content = rest
        return lead[:12], content
    if not content:
        content = stt
    return "", content


def balance_formula_parentheses(expr: str) -> Tuple[str, bool]:
    """
    Normalize brackets and repair the common handwritten OCR pattern where a leading '('
    was omitted (e.g. '8.5+8.5+3+3)*4 - 1.2*2.3' -> '(8.5+8.5+3+3)*4 - 1.2*2.3').
    Returns (repaired_expr, is_balanced).
    """
    s = str(expr or "").strip()
    if not s:
        return "", True
    s = s.replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    depth = 0
    min_depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < min_depth:
                min_depth = depth
    if depth == 0 and min_depth == 0:
        return s, True
    # Common handwriting omission: exactly 1 unmatched ')' because the opening '(' at the start was missed
    if depth == -1 and min_depth == -1:
        candidate = f"({s}"
        if try_eval_expr(candidate) is not None:
            return candidate, True
    return s, False


def _parse_dim_area_m2(text_clean: str) -> Optional[float]:
    """Parse general dimension 'a x b' in meters (e.g. '0,8x0,6', '1,2x0,5', '0.7*0.7') into m2."""
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*[xX×*]\s*(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?\b", text_clean)
    if not m:
        return None
    a = float(m.group(1).replace(",", "."))
    b = float(m.group(2).replace(",", "."))
    u = (m.group(3) or "").lower()
    if u == "mm":
        a, b = a / 1000.0, b / 1000.0
    elif u == "cm" or (not u and (a >= 10 or b >= 10)):
        a, b = a / 100.0, b / 100.0
    area = a * b
    return area if 0.01 <= area <= 10.0 else None

# Cross-section (cm) for PL4.1.1.1.* wooden door/window frames (sorted large -> small)
FRAME_SECTION_CM: Dict[str, Tuple[float, float]] = {
    "PL4.1.1.1.1": (6.0, 25.0),
    "PL4.1.1.1.2": (5.0, 25.0),
    "PL4.1.1.1.3": (6.0, 18.0),
    "PL4.1.1.1.4": (5.0, 18.0),
    "PL4.1.1.1.5": (6.0, 14.0),
    "PL4.1.1.1.6": (5.0, 14.0),
    "PL4.1.1.1.7": (8.0, 8.0),
    "PL4.1.1.1.8": (6.0, 8.0),
}


def pick_closest_frame_code(text_clean: str) -> Optional[str]:
    """Pick the PL4.1.1.1.* code whose cross-section is closest to the dimension written in BBKĐ."""
    m = re.search(
        r"(?:tiet\s+dien(?:\s+khung)?|khung|khuon)[^0-9]{0,12}(\d+(?:[.,]\d+)?)\s*[xX×*]\s*(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?",
        text_clean,
    )
    if not m:
        m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*[xX×*]\s*(\d+(?:[.,]\d+)?)\s*(cm|mm)\b", text_clean)
    if not m:
        return None
    a = float(m.group(1).replace(",", "."))
    b = float(m.group(2).replace(",", "."))
    unit = (m.group(3) or "").lower()
    if unit == "mm" or (not unit and max(a, b) > 40):
        a, b = a / 10.0, b / 10.0
    elif unit == "m" or (not unit and max(a, b) < 1.0):
        a, b = a * 100.0, b * 100.0
    if a <= 0 or b <= 0 or max(a, b) > 40:
        return None
    target_pair = (min(a, b), max(a, b))
    target_area = a * b
    best_code = None
    best_key = None
    for fcode, (fa, fb) in FRAME_SECTION_CM.items():
        if (min(fa, fb), max(fa, fb)) == target_pair:
            return fcode
        farea = fa * fb
        # Closest cross-section area; tie-break by smaller area (lower price)
        key = (abs(farea - target_area), farea)
        if best_key is None or key < best_key:
            best_key = key
            best_code = fcode
    return best_code


def is_uncatalogued_loose_item(title_clean: str) -> bool:
    """Return True for uncatalogued VLXD items (loose steel bars/frames, PVC water/drain pipes) so they highlight yellow."""
    is_loose_steel = bool(
        re.search(r"^(?:thep\s+hop|gian\s+sat)\b", title_clean)
        and not any(
            k in title_clean
            for k in ["nha ", "mai che", "hang rao", "canh cong", "cot cong", "song cua", "lan can"]
        )
    )
    is_pvc_pipe = bool(
        re.search(
            r"\b(?:ong\s+(?:nhua|pvc|hdpe|ppr|nuoc|thoat\s+nuoc|dan\s+nuoc)|duong\s+ong\s+(?:nhua|pvc|hdpe|ppr))\b",
            title_clean,
        )
        and not any(k in title_clean for k in ["mang", "gieng khoan", "ong bi", "ong cong"])
    )
    return is_loose_steel or is_pvc_pipe


def _parse_ceramic_tile_area_m2(text_clean: str) -> Optional[float]:
    """Parse ceramic tile dimensions in m (0,3x0,6 / 0,5x0,5m) or cm (30x60cm / 40x40) into m2."""
    m_m = re.search(r"\b(0[.,]\d+)\s*[xX×*]\s*(0[.,]\d+)(?:\s*m)?\b", text_clean)
    if m_m:
        return float(m_m.group(1).replace(",", ".")) * float(m_m.group(2).replace(",", "."))
    m_cm = re.search(r"\b(\d{2,3})\s*[xX×*]\s*(\d{2,3})\s*(cm|mm)?\b", text_clean)
    if m_cm:
        a = float(m_cm.group(1))
        b = float(m_cm.group(2))
        u = (m_cm.group(3) or "").lower()
        if u == "mm" or max(a, b) >= 200:
            a, b = a / 1000.0, b / 1000.0
        else:
            a, b = a / 100.0, b / 100.0
        if 0.01 <= a * b <= 4.0:
            return a * b
    return None


def sanitize_ai_code(ma_qd: str, noi_dung: str, kt: str = "") -> str:
    """Normalize/guard an AI-predicted catalog code against deterministic business rules."""
    code = str(ma_qd or "").strip()
    title_clean = remove_accents(noi_dung)
    nd_clean = remove_accents(f"{noi_dung} {kt}")

    if is_uncatalogued_loose_item(title_clean):
        return ""
    if code == "PL3.8.3" and any(k in title_clean for k in ("muong", "mang thoat nuoc")) and "btct" in nd_clean:
        return "PL3.10.2"
    if code == "PL3.8.3" and "mang" not in nd_clean:
        return ""
    if code == "PL02.I.1" and "phuc trach" not in nd_clean:
        return "PL02.I.2"

    # 1. Ceramic tile (PL4.11.11/12 lát nền vs PL4.11.14/15 ốp tường, <=0.16 vs >0.16 m2)
    if code in CERAMIC_TILE_CODES:
        is_op = ("op gach" in title_clean or "op tuong" in title_clean) and "lat nen" not in title_clean
        is_lat = ("lat nen" in title_clean or "lat san" in title_clean) and not is_op
        if is_op and code in ("PL4.11.11", "PL4.11.12"):
            code = "PL4.11.15" if code == "PL4.11.12" else "PL4.11.14"
        elif is_lat and code in ("PL4.11.14", "PL4.11.15"):
            code = "PL4.11.12" if code == "PL4.11.15" else "PL4.11.11"
        area_m2 = _parse_ceramic_tile_area_m2(nd_clean)
        if re.search(r">\s*0[.,]16", nd_clean) or (area_m2 is not None and area_m2 > 0.16 + 1e-6):
            if code == "PL4.11.14":
                return "PL4.11.15"
            if code == "PL4.11.11":
                return "PL4.11.12"
        elif re.search(r"(?:<=|≤|<)\s*0[.,]16", nd_clean) or (area_m2 is not None and area_m2 <= 0.16 + 1e-6):
            if code == "PL4.11.15":
                return "PL4.11.14"
            if code == "PL4.11.12":
                return "PL4.11.11"

    # 1b. Granite wall cladding color guard (PL4.11.19 hồng/vàng/trắng vs PL4.11.20 đen vs PL4.11.21 xám)
    if code in ("PL4.11.19", "PL4.11.20", "PL4.11.21"):
        if "mau xam" in nd_clean:
            return "PL4.11.21"
        if "mau den" in nd_clean:
            return "PL4.11.20"
        if any(k in nd_clean for k in ("mau hong", "mau vang", "mau trang")):
            return "PL4.11.19"

    # 1b2. Gác xép bằng BTCT -> PL4.9.7 (never PL4.2.1 Cầu thang BTCT thô)
    if code == "PL4.2.1" and "gac xep" in title_clean and "cau thang" not in title_clean:
        return "PL4.9.7"

    # 1b3. Ốp gạch ceramic prefixed with 'Nhà ở chính:' must NEVER map to a house (PL1.*/PL2.*)
    if (
        code.startswith(("PL1.", "PL2."))
        and ("op gach" in title_clean or "op tuong" in title_clean)
        and not any(k in title_clean for k in ("mong", "khung chiu luc", "tuong chiu luc", "san btct", "nha 1 tang", "nha 2 tang"))
    ):
        area_m2 = _parse_ceramic_tile_area_m2(nd_clean)
        if re.search(r">\s*0[.,]16", nd_clean) or (area_m2 is not None and area_m2 > 0.16 + 1e-6):
            return "PL4.11.15"
        return "PL4.11.14"

    # 1b4. Trần nhựa must NEVER map to Am thờ (PL5.1.11) or non-ceiling codes
    if "tran nhua" in title_clean and not code.startswith("PL4.4."):
        return "PL4.4.12"

    # 1b5. Cửa sổ bằng gỗ must NEVER map to Cầu thang gỗ (PL4.2.2)
    if code == "PL4.2.2" and "cua so" in title_clean and "cau thang" not in title_clean:
        return "PL4.1.2.5"

    # 1b6. Cánh cửa mặt tiền (kệ/tủ bếp dưới) -> PL4.12.9 (never cửa tôn khung thép PL3.6.11 / PL4.1.2.18)
    if "canh cua mat tien" in title_clean and code in ("PL3.6.11", "PL4.1.2.18", "PL4.1.3", ""):
        return "PL4.12.9"

    # 1b7. Bồn nước capacity guard: ≤1,5m3 -> DC3.1.1.35, <3m3 -> DC3.1.1.36, ≥3m3 -> DC3.1.1.37
    if code in ("DC3.1.1.35", "DC3.1.1.36", "DC3.1.1.37"):
        if re.search(r"(?:<=|≤|<)\s*1[.,]5\s*m3|\bloat?i\s*1[.,]5\s*m3\b|\b1[.,]5\s*m3\b|\b1\s*m3\b|\b1000\s*l", nd_clean) and not re.search(r">\s*1[.,]5|1[.,]5\s*[-–]\s*3", nd_clean):
            return "DC3.1.1.35"
        if re.search(r"(?<![>≥])<\s*3\s*m3|\b2\s*m3\b|\b2[.,]5\s*m3\b", nd_clean) and not re.search(r"(?:>=|≥|>)\s*3\s*m3", nd_clean):
            return "DC3.1.1.36"
        if re.search(r"(?:>=|≥|>)\s*3\s*m3", nd_clean):
            return "DC3.1.1.37"

    # 1c. Staircase wooden pillars (PL4.2.19..29) -> enforce exact cross-section area tier
    if code in ("PL4.2.19", "PL4.2.20", "PL4.2.21", "PL4.2.22", "PL4.2.23", "PL4.2.24", "PL4.2.25", "PL4.2.26", "PL4.2.27", "PL4.2.28", "PL4.2.29"):
        pillar_area = _parse_dim_area_m2(nd_clean)
        if pillar_area is not None:
            if code in ("PL4.2.19", "PL4.2.20", "PL4.2.21", "PL4.2.22"):
                if pillar_area < 0.015 - 1e-6:
                    return "PL4.2.19"
                if pillar_area < 0.03 - 1e-6:
                    return "PL4.2.20"
                if pillar_area <= 0.06 + 1e-6:
                    return "PL4.2.21"
                return "PL4.2.22"
            if code in ("PL4.2.23", "PL4.2.24", "PL4.2.25", "PL4.2.26"):
                if pillar_area < 0.015 - 1e-6:
                    return "PL4.2.23"
                if pillar_area < 0.03 - 1e-6:
                    return "PL4.2.24"
                if pillar_area <= 0.06 + 1e-6:
                    return "PL4.2.25"
                return "PL4.2.26"
            if code in ("PL4.2.27", "PL4.2.28", "PL4.2.29"):
                if pillar_area < 0.015 - 1e-6:
                    return "PL4.2.27"
                if pillar_area < 0.03 - 1e-6:
                    return "PL4.2.28"
                return "PL4.2.29"

    # 1d. Plastic door frames must never map to wooden door frames (PL4.1.1.1.*)
    if (code == "PL4.1.1.1" or code.startswith("PL4.1.1.1.")) and "nhua" in title_clean and not re.search(r"\bgo\b", title_clean):
        return ""

    # 1e. Fixed tempered glass partition ('Vách kính cường lực') must not map to tempered glass door (PL4.1.7)
    if code == "PL4.1.7" and "vach" in title_clean and "cua" not in title_clean:
        if any(k in nd_clean for k in ("xingfa", "xinfa", "nhom he", "viet phap")):
            return "PL4.1.11.2.1"
        return "PL4.1.11.1"

    # 1f. Wooden doors of group III/IV/V must use gỗ dổi base (PL4.1.2.3/5), never PL4.1.2.18 (cửa tôn/ván ghép)
    if (
        code == "PL4.1.2.18"
        and any(k in title_clean for k in ("go nhom", "nhom iii", "nhom iv", "nhom v", "nhom 3", "nhom 4", "nhom 5"))
        and not any(k in nd_clean for k in ("ton", "van ghep"))
    ):
        return "PL4.1.2.5" if "cua so" in title_clean else "PL4.1.2.3"

    # 1g. Solid ironwood ('ván gỗ lim') doors/windows vs glass-panel ('pa nô kính gỗ lim')
    if code in ("PL4.1.2.6", "PL4.1.2.7") and "van go lim" in title_clean and not any(k in title_clean for k in ("pano", "pa no", "kinh")):
        return "PL4.1.2.9" if "cua so" in title_clean else "PL4.1.2.8"

    # 1h. Xingfa casement window: single-point latch (PL4.1.11.2.4) vs multi-point (PL4.1.11.2.5)
    if code == "PL4.1.11.2.5" and "don diem" in nd_clean and "da diem" not in nd_clean:
        return "PL4.1.11.2.4"

    # 1i. Canopies (Mái che): wood group IV frame -> PL3.2.1.6; Fibro XM roof -> never PL3.2.2 (thatch)
    if code == "PL3.2.1.4" and any(k in nd_clean for k in ("nhom iv", "nhom 4")) and not any(k in nd_clean for k in ("nhom ii", "nhom iii", "nhom 2", "nhom 3")):
        return "PL3.2.1.6"
    if code == "PL3.2.2" and "fibro" in nd_clean:
        return "PL3.2.1.6"

    # 1j. Trees: 'Cây tre' must never map to PL02.I.* (fruit trees); ornamental ground plant without Ø -> PL02.V.4.1
    if code.startswith("PL02.I.") and re.search(r"\bcay\s+tre\b", title_clean) and "cay me" not in title_clean:
        return "PL02.II.11"
    if code == "PL02.V.4.3" and not re.search(r"(?:\bdk\b|duong\s*kinh|[øφ]|\bcm\b)", nd_clean):
        return "PL02.V.4.1"

    # 2. PL1 Houses: khung chịu lực vs tường chịu lực vs nhà xây bao vs công trình liền kề vs nhà gỗ
    has_khung_cl = any(k in nd_clean for k in ("khung chiu luc", "khung dam chiu luc"))
    has_tuong_cl = "tuong chiu luc" in nd_clean and not has_khung_cl
    if code in ("PL1.4.1", "PL1.4.2", "PL1.4.3") and "cong trinh lien ke" in title_clean:
        return "PL1.4.5"
    if code == "PL1.4.5" and "lien ke" not in nd_clean and any(k in title_clean for k in ("nha 1 tang", "nha o")):
        return "PL1.4.1" if has_khung_cl else "PL1.4.2"
    if code == "PL1.4.3" and "xay bao" not in nd_clean:
        if has_khung_cl:
            return "PL1.4.1"
        if any(k in nd_clean for k in ("tuong chiu luc", "giang mong", "mai lop", "nha 1 tang")):
            return "PL1.4.2"
    if code == "PL1.4.1" and has_tuong_cl:
        return "PL1.4.2"
    if code == "PL1.4.2" and has_khung_cl:
        return "PL1.4.1"
    if code == "PL1.3.1" and has_tuong_cl:
        return "PL1.3.2"
    if code == "PL1.3.2" and has_khung_cl:
        return "PL1.3.1"
    if code.startswith("PL1.4.4."):
        if any(k in nd_clean for k in ("nhom 5", "nhom 6", "nhom v", "nhom vi")):
            return "PL1.4.4.3"
        if any(k in nd_clean for k in ("nhom 3", "nhom 4", "nhom iii", "nhom iv")):
            return "PL1.4.4.2"
        if any(k in nd_clean for k in ("nhom 2", "nhom ii")):
            return "PL1.4.4.1"

    # 3. PL4.1.1.1.* Wooden door/window frames -> closest cross-section (also handle parent code PL4.1.1.1)
    if code == "PL4.1.1.1" or code.startswith("PL4.1.1.1."):
        closest_frame = pick_closest_frame_code(nd_clean)
        if closest_frame:
            return closest_frame

    # 4. PL3.13.2.* Borehole well soil class (cấp 1..4)
    if code.startswith("PL3.13.2."):
        m_cap = re.search(r"cap\s*([1-4])\b", nd_clean)
        if m_cap:
            return f"PL3.13.2.{m_cap.group(1)}"

    # 5. DC3.1.1.38/39 AC BTU & DC3.1.1.35/36/37 Water tank volume
    if code in ("DC3.1.1.38", "DC3.1.1.39"):
        m_btu = re.search(r"([0-9][0-9.,]*)\s*btu", nd_clean)
        if m_btu:
            btu = float(m_btu.group(1).replace(".", "").replace(",", ""))
            if "<" in nd_clean and btu <= 9000:
                return "DC3.1.1.38"
            return "DC3.1.1.38" if btu < 9000 else "DC3.1.1.39"
    if code in ("DC3.1.1.35", "DC3.1.1.36", "DC3.1.1.37"):
        m_v = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*(m3|lit|l)\b", nd_clean)
        if m_v:
            num = float(m_v.group(1).replace(",", "."))
            v_m3 = num / 1000.0 if m_v.group(2) in ("lit", "l") else num
            if v_m3 <= 1.5:
                return "DC3.1.1.35"
            if v_m3 < 3.0:
                return "DC3.1.1.36"
            return "DC3.1.1.37"

    # 6. PL4.4.27/28 Gypsum ceiling (thường vs chống ẩm)
    if code == "PL4.4.27" and "chong am" in nd_clean:
        return "PL4.4.28"
    if code == "PL4.4.28" and "chong am" not in nd_clean:
        return "PL4.4.27"

    # 7. Mortar grade M75 vs M50 (PL4.11.1 vs PL4.11.2; default to M75 PL4.11.1 unless M50 is explicitly stated)
    has_m50 = bool(re.search(r"\b(?:m|mac)\s*50\b", nd_clean))
    has_m75 = bool(re.search(r"\b(?:m|mac)\s*75\b", nd_clean))
    if code == "PL4.11.2" and not has_m50:
        return "PL4.11.1"
    if code in ("PL4.11.2", "PL3.18.1") and has_m75 and "da dam" not in nd_clean:
        return "PL4.11.1"
    if code in ("PL4.11.1", "PL3.18.1") and has_m50 and "da dam" not in nd_clean:
        return "PL4.11.2"
    if code == "PL3.18.1" and "da dam" not in nd_clean and any(k in nd_clean for k in ("gach vo", "lang vxm", "lang vua", "lang xm", "lang xi mang")):
        return "PL4.11.2" if has_m50 else "PL4.11.1"

    # 8. Never allow PL1.4.6 (nhà tạm tranh tre nứa lá) when masonry/stone walls are described
    if code == "PL1.4.6" and not any(k in nd_clean for k in ("tranh", "tre", "nua", "la")):
        if any(k in nd_clean for k in ("gach", "da hoc", "da ong", "da qua", "tap lo", "xay da", "mong da")):
            if any(k in nd_clean for k in ("ket cau tuong tu", "nha o")):
                return "PL2.2.1"
            return ""

    # 9. PL2.2.1 vs PL2.1.4 / PL2.1.3.1 / PL2.3.* for 'nhà ở / nhà khác có kết cấu tương tự'
    is_similar_house = any(
        k in title_clean
        for k in (
            "nha o co ket cau tuong tu",
            "nha khac co ket cau tuong tu",
            "nha o hoac nha khac",
            "nha o tuong duong",
            "tuong duong nha khac",
            "kho de do",
        )
    )
    is_steel_or_prefab = any(
        k in nd_clean for k in ("lap ghep", "khung thep hop", "khung suon thep hop", "khung thep ong")
    )
    if code in ("PL2.1.4", "PL2.1.3.1"):
        if is_similar_house and not is_steel_or_prefab:
            return "PL2.2.1"

    # 9b. Never map a 1-story house / 'nhà khác có kết cấu tương tự' to Chuồng trại (PL2.3.*)
    # unless the BBKĐ explicitly describes a livestock shed.
    if code.startswith("PL2.3."):
        is_livestock = any(
            k in title_clean
            for k in ("chuong", "chan nuoi", "gia suc", "gia cam", "nuoi huou", "bo cau")
        )
        if not is_livestock:
            if (
                is_similar_house
                or any(
                    k in title_clean
                    for k in ("ket cau tuong tu", "ket cau tuong duong", "ki ot", "kiot", "ot kinh doanh", "nha ban hang")
                )
            ) and not is_steel_or_prefab:
                return "PL2.2.1"
            if re.search(r"^nha\s+1\s+tang\b", title_clean):
                if has_khung_cl:
                    return "PL1.4.1"
                if any(k in nd_clean for k in ("tap lo", "fibro", "khong trat", "khong cua")) and not any(
                    k in nd_clean for k in ("tuong chiu luc", "gach dac 220")
                ):
                    return "PL2.2.1"
                return "PL1.4.2"

    # 10. Outdoor masonry altar PL5.1.2 (<0.2m2) / PL5.1.3 (0.2..0.3m2) / PL5.1.4 (>0.3m2)
    if code in ("PL5.1.2", "PL5.1.3", "PL5.1.4"):
        altar_area = _parse_dim_area_m2(nd_clean)
        if altar_area is not None:
            if altar_area < 0.2 - 1e-6:
                return "PL5.1.2"
            if altar_area <= 0.3 + 1e-6:
                return "PL5.1.3"
            return "PL5.1.4"

    # 11. Specific item/material guards observed in Vũng Áng audits
    if "giay dan tuong" in title_clean and code != "PL4.5.18":
        return "PL4.5.18"
    if "tran ton van go" in title_clean and code == "PL4.4.18":
        return "PL4.4.14"
    if (
        "tran" in title_clean
        and any(k in nd_clean for k in ("alu", "aluminium", "blu"))
        and ("nhua" in nd_clean or "blu" in nd_clean)
        and "nhom" not in nd_clean
        and not any(k in nd_clean for k in ("cao cap", "nano"))
        and code != "PL4.4.26"
    ):
        return "PL4.4.26"
    if ("ban tho" in title_clean or "sap ban tho" in title_clean) and code in ("PL5.1.1", "PL5.1.8", "PL5.1.9"):
        if "granit" in nd_clean:
            return "PL5.1.1"
        if "gach men" in nd_clean and "khong op" not in nd_clean:
            return "PL5.1.9"
    if ("xit xi" in title_clean or "voi xit" in title_clean) and code == "DC3.1.1.29":
        return "DC3.1.1.30"
    if "mong hang rao" in title_clean and (code.startswith("PL3.10.") or code == "PL3.8.1"):
        return "PL3.9.1.1"
    if any(k in title_clean for k in ("san nen", "nen bt", "nen be tong")) and any(k in nd_clean for k in ("da mat", "da xo bo")) and code == "PL3.18.4":
        return "PL4.11.4"
    if (
        any(k in title_clean for k in ("op tuong", "op alu", "op tam alu", "op alcorest", "op tam alcorest"))
        and "vach" not in title_clean
        and "tran" not in title_clean
        and any(k in nd_clean for k in ("aluminium", "alu", "alcorest", "blu"))
        and code in ("PL4.6.8", "PL4.6.1", "PL4.6.2", "PL4.6.3")
    ):
        return "PL4.5.16" if any(k in nd_clean for k in ("cao cap", "ma nhom")) else "PL4.5.17"
    if "ban bep" in title_clean and "granit" in nd_clean and code == "PL5.1.1":
        return "PL4.12.4"
    if any(k in title_clean for k in ("muong", "mang thoat nuoc")) and "btct" in nd_clean and code == "PL3.8.3":
        return "PL3.10.2"
    if "cua" in title_clean and "ton khung thep" in nd_clean and "song cua" not in title_clean and code in ("PL4.1.18", "PL4.1.3", "PL3.6.11"):
        return "PL4.1.2.18"
    if code in ("PL1.4.2", "PL2.1.2.1") and any(k in title_clean for k in ("ket cau tuong duong", "ket cau tuong tu", "tuong duong ot kinh doanh")) and "tap lo" in nd_clean and "da hoc" in nd_clean:
        return "PL2.2.1"
    if ("san mai" in title_clean or "se no" in title_clean) and code.startswith("PL3.18."):
        return "PL4.7.1" if "san mai" in title_clean else "PL4.9.7"
    if re.search(r"\b(?:hon\s+(?:non|nam|nan)\s+bo|(?:choi|khoi)\s+(?:xep\s+)?da\b)", title_clean):
        return "PL4.10.7"
    if (
        any(k in title_clean for k in ("bao che", "vach ngan", "vach thung"))
        and any(k in nd_clean for k in ("aluminium", "alu"))
        and "tran" not in title_clean
        and "op tuong" not in title_clean
        and not any(k in nd_clean for k in ("pho thong", "op nhua", "blu"))
        and not any(k in nd_clean for k in ("cao cap", "alcorest"))
        and code != "PL4.6.8"
    ):
        return "PL4.6.8"
    if (
        code == "PL4.6.1"
        and any(k in nd_clean for k in ("aluminium", "alu"))
        and "tran" not in title_clean
        and "op tuong" not in title_clean
        and not any(k in nd_clean for k in ("cao cap", "alcorest"))
    ):
        return "PL4.5.17" if any(k in nd_clean for k in ("pho thong", "op nhua", "blu")) else "PL4.6.8"
    if (
        any(k in title_clean for k in ("bao che", "vach thung"))
        and "nhua" in nd_clean
        and any(k in nd_clean for k in ("khung sat", "khung thep", "khung xuong", "sat hop", "sat tron", "thep hop", "thep ong"))
        and not any(k in nd_clean for k in ("khung go", "aluminium", "alcorest"))
        and code != "PL4.6.7"
    ):
        return "PL4.6.7"
    if (
        any(k in title_clean for k in ("op tuong", "op tam nhua", "op nhua"))
        and "nhua" in nd_clean
        and not any(k in nd_clean for k in ("aluminium", "alu", "alcorest", "blu", "cao cap", "gach", "ceramic", "cramic", "tran"))
        and code != "PL4.6.3"
    ):
        return "PL4.6.3"

    return code


def format_tum_display_name(name: str) -> str:
    """Replace leading 'Nhà X tầng:' prefix with 'Tum chờ cầu thang:' per Clause 10 Article 1 QĐ 99/2026."""
    text = str(name or "").strip()
    if not text:
        return "Tum chờ cầu thang"
    if remove_accents(text).startswith("tum "):
        return text
    replaced = re.sub(
        r"^(?:Nhà\s+(?:1\s+tầng|2\s+tầng|từ\s+3\s+đến\s+4\s+tầng|ở\s+biệt\s+thự|ở))\s*[:\-–]\s*",
        "Tum chờ cầu thang: ",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    if replaced != text:
        return replaced
    return f"Tum chờ cầu thang: {text}"


def is_ceiling_catalog_code(code: str) -> bool:
    """Return True for PL4.4.* ceiling items (excluding PL4.4.3..PL4.4.7 wood floors)."""
    code_u = str(code or "").strip().upper()
    return code_u.startswith("PL4.4.") and code_u not in PL44_FLOOR_CODES


def is_frame_eligible_catalog_code(code: str) -> bool:
    """Return True for PL4.4.* ceiling items and PL4.5.* lambri/wall-cladding items whose default includes khung xương."""
    code_u = str(code or "").strip().upper()
    return is_ceiling_catalog_code(code_u) or code_u in PL45_CLADDING_CODES


def _has_no_frame_adj(code: str, adjustments: Optional[List[Any]]) -> bool:
    """Return True if DC4.4.1 (for PL4.4.*) or DC4.5.1 (for PL4.5.*) is present in adjustments."""
    if not adjustments:
        return False
    code_u = str(code or "").strip().upper()
    target_dc = "DC4.4.1" if code_u.startswith("PL4.4.") else ("DC4.5.1" if code_u.startswith("PL4.5.") else "")
    if not target_dc:
        return False
    for adj in adjustments:
        acode = (adj.get("code", "") if isinstance(adj, dict) else getattr(adj, "code", "")) or ""
        if str(acode).strip().upper() == target_dc:
            return True
    return False


def append_display_suffixes(
    code: str,
    disp_name: str,
    ten: str = "",
    qc: str = "",
    adjustments: Optional[List[Any]] = None,
) -> str:
    """Preserve '(cửa sổ)' for PL4.1.2.6 windows, '(Bao che)' for PL4.6.7 plastic cladding, '(Ốp tường)' for PL4.6.3 plastic wall cladding, '(0,3x0,6)' tile dimensions for Ceramic items, and '(có khung xương)' for PL4.4.* ceilings / PL4.5.* lambri-cladding when DC4.4.1 / DC4.5.1 is not applied."""
    out = disp_name
    ten_clean = remove_accents(ten)
    if code == "PL4.1.2.6" and "cua so" in ten_clean and "(cửa sổ)" not in out.lower():
        out = f"{out} (cửa sổ)"
    if code in ("PL4.6.7", "PL4.6.8") and "bao che" in ten_clean and "(bao che)" not in out.lower():
        out = f"{out} (Bao che)"
    if code == "PL4.6.3" and any(k in ten_clean for k in ("op tuong", "op tam nhua", "op nhua")) and "(ốp tường)" not in out.lower():
        out = f"{out} (Ốp tường)"
    if code in CERAMIC_TILE_CODES:
        m_tile = re.search(r"(0[.,]\d+)\s*[xX×*]\s*(0[.,]\d+)", f"{ten} {qc}")
        if m_tile:
            dim_str = f"({m_tile.group(1).replace('.', ',')}x{m_tile.group(2).replace('.', ',')})"
            if dim_str not in out:
                out = f"{out} {dim_str}"
    if is_frame_eligible_catalog_code(code):
        if _has_no_frame_adj(code, adjustments):
            out = re.sub(r"\s*\(có khung xương\)", "", out, flags=re.IGNORECASE).strip()
        elif "khung xuong" not in remove_accents(out):
            out = f"{out} (có khung xương)"
    return out


def _normalize_length_unit_m(raw_num: str, raw_unit: str) -> float:
    val = float(raw_num.replace(",", "."))
    unit = (raw_unit or "").lower()
    if unit == "mm":
        val /= 1000.0
    elif unit == "cm" or (not unit and val >= 10.0):
        val /= 100.0
    return val


def _parse_well_diameters_m(text_clean: str) -> Tuple[Optional[float], Optional[float]]:
    """Parse (outer_diameter_m, inner_diameter_m) from text such as:
    'ĐK ngoài 1,2m, ĐK trong 0,8m' or 'ĐK thành giếng 1,2m, ĐK miệng 0,8m'.
    """
    m_out = re.search(
        r"(?:\b(?:dk|duong\s*kinh|d)\s*(?:ngoai|thanh(?:\s+gieng)?|dao)\s*[:=/]?\s*)"
        r"([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    m_in = re.search(
        r"(?:\b(?:dk|duong\s*kinh|d)\s*(?:trong|mieng(?:\s+gieng)?|long(?:\s+gieng)?)\s*[:=/]?\s*)"
        r"([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    d_out = _normalize_length_unit_m(m_out.group(1), m_out.group(2)) if m_out else None
    d_in = _normalize_length_unit_m(m_in.group(1), m_in.group(2)) if m_in else None
    if d_out is not None and not (0.2 <= d_out <= 10.0):
        d_out = None
    if d_in is not None and not (0.2 <= d_in <= 10.0):
        d_in = None
    if d_out is not None and d_in is not None and d_out <= d_in:
        d_out, d_in = max(d_out, d_in), min(d_out, d_in)
    return d_out, d_in


def _parse_diameter_m(text_clean: str) -> Optional[float]:
    """Parse well/tank diameter in meters (supports 'ĐK 1,2m', 'ĐK 120cm', 'đường kính miệng 1,0m', 'ø1,2')."""
    d_out, d_in = _parse_well_diameters_m(text_clean)
    if d_in is not None:
        return d_in
    if d_out is not None:
        return d_out
    m = re.search(
        r"(?:\b(?:dk|duong\s*kinh)(?:\s+(?:mieng|trong|ngoai|thanh)(?:\s+gieng)?)?\s*[:=/]?\s*|ø\s*)([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    if not m:
        return None
    val = _normalize_length_unit_m(m.group(1), m.group(2))
    return val if 0.2 <= val <= 10.0 else None


def _parse_depth_m(text_clean: str) -> Optional[float]:
    """Parse well depth/height in meters (supports 'sâu 5m', 'độ sâu 7,5m', 'cao 4m', 'h=5m')."""
    m = re.search(
        r"(?:\b(?:sau|do\s*sau|muc\s*sau|cao|chieu\s*cao)\s*[:=/]?\s*|\bh\s*=\s*)([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "").lower()
    if unit == "mm":
        val /= 1000.0
    elif unit == "cm":
        val /= 100.0
    return val if 0.1 <= val <= 100.0 else None


def _parse_stone_wall_thickness_m(text_clean: str) -> Optional[float]:
    """Parse optional stone lining wall thickness in meters (e.g. 'thành dày 30cm', 'dày 0,4m')."""
    m = re.search(
        r"(?:thanh(?:\s+gieng)?\s+)?day\s*[:=/]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)\b",
        text_clean,
    )
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "").lower()
    if unit == "mm":
        val /= 1000.0
    elif unit == "cm":
        val /= 100.0
    return val if 0.1 <= val <= 1.0 else None


def is_stone_dug_well(title_clean: str, combined_clean: str, code: str = "") -> bool:
    """Return True for a combined dug well lined with dry stone (giếng đào bằng/xếp/ghép đá khan).

    Excludes boreholes (giếng khoan), brick/concrete-ring/earth wells without stone lining,
    and standalone 'Xếp đá khan thành giếng' rows already separated on BBKĐ.
    """
    if code.startswith("PL3.13.2.") or "gieng khoan" in combined_clean:
        return False
    if any(neg in combined_clean for neg in ("khong ghep da", "khong xep da", "khong da khan")):
        return False
    has_stone_cue = any(k in combined_clean for k in ("da khan", "ghep da", "xep da")) or (
        "bang da" in combined_clean and "da hoc" not in combined_clean and "xay da" not in combined_clean
    )
    if not has_stone_cue:
        return False
    # Standalone "Xếp đá khan thành giếng" (no excavation mention) stays PL3.13.3 only
    if "xep da khan" in title_clean and "gieng dao" not in combined_clean:
        return False
    if "gieng dao" in combined_clean:
        return True
    if "gieng da khan" in title_clean:
        return True
    if code == "PL3.13.1":
        return True
    return False


def derive_cylinder_or_depth_qty(
    ten_clean: str,
    combined_clean: str,
    dvt: str,
) -> Tuple[float, str]:
    """Auto-derive cylinder volume (m3) for dug wells (DC3.13.1.1..3) and concrete-ring tanks, or depth (m)."""
    dvt_clean = remove_accents(dvt).strip()
    d_out, d_in = _parse_well_diameters_m(combined_clean)
    dk_val = _parse_diameter_m(combined_clean)
    h_val = _parse_depth_m(combined_clean)
    is_dug_well = ("gieng dao" in ten_clean or "gieng da khan" in ten_clean) and "gieng khoan" not in combined_clean

    if is_dug_well and dvt_clean not in ("m", "md") and h_val is not None and (d_out is not None or dk_val is not None):
        # If explicit outer diameter (ĐK ngoài / ĐK thành) is given, use it for excavation.
        # Otherwise apply DC3.13.1.1..3: earth +0cm, stone-lined +80cm, concrete-ring +20cm.
        if d_out is not None:
            d_dao = d_out
        elif any(k in combined_clean for k in ("da khan", "ghep da", "xep da")) or (
            "bang da" in combined_clean and "da hoc" not in combined_clean and "xay da" not in combined_clean
        ):
            d_dao = dk_val + 0.8
        elif "ong bi" in combined_clean:
            d_dao = dk_val + 0.2
        else:
            d_dao = dk_val
        r_dao = round(d_dao / 2.0, 4)
        h_r = round(h_val, 4)
        qty_expr = (
            f"3.14*{format_expression_number(r_dao)}*{format_expression_number(r_dao)}"
            f"*{format_expression_number(h_r)}"
        )
        qty_val, _ = eval_expr(qty_expr)
        return qty_val, qty_expr

    if h_val is not None and (dvt_clean in ("m", "md") or (is_dug_well and dvt_clean == "")):
        return h_val, format_expression_number(h_val)

    if dk_val is not None and h_val is not None and any(k in ten_clean for k in ["be nuoc", "ong bi", "ong be tong", "be bt"]):
        m_cnt = re.search(r"\(\s*(\d+)\s*ong\s*\)", combined_clean)
        cnt = int(m_cnt.group(1)) if m_cnt else 1
        r_val = round(dk_val / 2.0, 4)
        h_r = round(h_val, 4)
        base_expr = f"3.14*{format_expression_number(r_val)}*{format_expression_number(r_val)}*{format_expression_number(h_r)}"
        qty_expr = f"{base_expr}*{cnt}" if cnt > 1 else base_expr
        qty_val, _ = eval_expr(qty_expr)
        return qty_val, qty_expr
    return 0.0, ""


def _build_well_adjustments_from_catalog(
    repo: CatalogRepository,
    cat_item: Dict[str, Any],
    combined_clean: str,
    qty: float,
    qty_expr: str,
    he_so: float,
    compute_fn: Any,
) -> List[AdjustmentItem]:
    """Match soil-grade (PL3.13.1) and depth (PL3.13.1 / PL3.13.3) K-factor adjustments cleanly."""
    avail = repo.adjs_by_item_code.get(cat_item["code"], [])
    if not avail:
        return []
    base_price = float(cat_item.get("price", 0.0) or 0.0)
    adjs: List[AdjustmentItem] = []
    used_codes: set[str] = set()

    def _add(adj: Dict[str, Any]) -> None:
        if adj["code"] in used_codes:
            return
        price_val, price_expr = compute_fn(adj, base_price)
        if price_val == 0.0 and adj.get("value_type") == "note":
            return
        adjs.append(
            AdjustmentItem(
                name=adj["name"],
                code=adj["code"],
                unit=cat_item.get("unit") or "m3",
                qty=qty,
                price=price_val,
                qty_expr=qty_expr,
                price_expr=price_expr,
                scope=adj.get("scope", ""),
                he_so=he_so,
                he_so_expr=format_expression_number(he_so) if he_so != 1.0 else "",
                item_type="Điều chỉnh",
            )
        )
        used_codes.add(adj["code"])

    m_cap_dat = re.search(r"dat\s*cap\s*([1-4])", combined_clean)
    if m_cap_dat:
        cap_s = m_cap_dat.group(1)
        for adj in avail:
            ac = remove_accents(adj["name"])
            if f"dat cap {cap_s}" in ac or (cap_s in ("1", "2") and "dat cap 1,2" in ac):
                _add(adj)
                break

    d_sau = _parse_depth_m(combined_clean)
    if d_sau is not None:
        for adj in avail:
            ac = remove_accents(adj["name"]).replace("≤", "<=")
            if "muc sau" not in ac:
                continue
            if d_sau <= 3 and "<=3m" in ac:
                _add(adj)
                break
            if 3 < d_sau <= 6 and "<=6m" in ac:
                _add(adj)
                break
            if 6 < d_sau <= 9 and "<=9m" in ac:
                _add(adj)
                break
            if d_sau > 9 and ">9m" in ac:
                _add(adj)
                break
    return adjs


def _has_adjacent_or_same_stt_code(results: List[Any], idx: int, target_code: str) -> bool:
    """Return True if a row with target_code already sits beside `idx` or shares its non-empty STT."""
    cur_blk = getattr(results[idx], "block", None)
    cur_stt = str(getattr(cur_blk, "stt", "") or "").strip()
    for j, other in enumerate(results):
        if j == idx:
            continue
        oblk = getattr(other, "block", None)
        if oblk is None or oblk.code != target_code:
            continue
        if abs(j - idx) == 1:
            return True
        if cur_stt and str(oblk.stt or "").strip() == cur_stt:
            return True
    return False


def expand_stone_dug_well_results(
    results: List[Any],
    repo: CatalogRepository,
    pricing_mode: int = 2,
) -> List[Any]:
    """
    Per QĐ 99/2026 (PL3.13.1 & PL3.13.3):
    For a combined stone-lined dug well ('giếng đào bằng/xếp/ghép đá khan'), always price:
      1) PL3.13.1 - Giếng đào (excavation, diameter = mouth + 0.8m per DC3.13.1.2)
      2) PL3.13.3 - Xếp đá khan thành giếng (annulus stone volume, depth K-factor DC3.13.3.*)
    Skips adding a duplicate if the companion row already exists in the BBKĐ.
    """
    from core.auto_matcher import (
        MatchResult,
        compute_catalog_adjustment_value,
        synthesize_combined_item_name,
    )

    cat_dig = repo.get_item_by_code("PL3.13.1")
    cat_stone = repo.get_item_by_code("PL3.13.3")
    if not cat_dig or not cat_stone:
        return results

    expanded: List[Any] = []
    for idx, res in enumerate(results):
        blk = getattr(res, "block", None)
        if blk is None or blk.section == "I" or blk.section.startswith("III"):
            expanded.append(res)
            continue

        raw = getattr(res, "raw_item", None) or {}
        ten = str(raw.get("ten_tai_san") or raw.get("noi_dung") or raw.get("name") or blk.name or "").strip()
        qc = str(raw.get("quy_cach_kich_thuoc") or raw.get("kich_thuoc") or raw.get("quy_cach") or "").strip()
        gc = str(raw.get("ghi_chu") or raw.get("notes") or "").strip()
        pt = str(raw.get("phep_tinh") or "").strip()
        title_clean = remove_accents(ten)
        combined_clean = remove_accents(f"{ten} {qc} {gc} {pt}")

        if not is_stone_dug_well(title_clean, combined_clean, code=blk.code):
            expanded.append(res)
            continue

        # Already split on BBKĐ?
        if blk.code == "PL3.13.1" and _has_adjacent_or_same_stt_code(results, idx, "PL3.13.3"):
            expanded.append(res)
            continue
        if blk.code == "PL3.13.3" and _has_adjacent_or_same_stt_code(results, idx, "PL3.13.1"):
            expanded.append(res)
            continue

        he_so = blk.he_so if blk.he_so is not None else 1.0
        he_so_expr = blk.he_so_expr or (format_expression_number(he_so) if he_so != 1.0 else "")
        d_out, d_in = _parse_well_diameters_m(combined_clean)
        dk_val = d_in if d_in is not None else _parse_diameter_m(combined_clean)
        h_val = _parse_depth_m(combined_clean)
        wall_t = _parse_stone_wall_thickness_m(combined_clean)

        raw_dvt_clean = remove_accents(str(raw.get("dvt") or "")).strip()
        is_count_qty = raw_dvt_clean in COUNT_UNIT_TOKENS

        # Ensure primary row is PL3.13.1 (handles cases where fuzzy match or AI returned PL3.13.3)
        if blk.code != "PL3.13.1" or ((float(blk.qty or 0.0) <= 0 or is_count_qty) and h_val is not None and (d_out is not None or dk_val is not None)):
            dig_qty = float(blk.qty or 0.0)
            dig_qty_expr = blk.qty_expr or ""
            # Count unit (e.g. 'Cái', qty=1) on BBKĐ must be converted to m3 when dimensions are known
            # Per DC3.13.1.2: giếng ghép đá lấy đường kính miệng giếng + 80cm (0,8m)
            if (dig_qty <= 0 or is_count_qty) and h_val is not None and (dk_val is not None or d_out is not None):
                d_dao = (dk_val + 0.8) if dk_val is not None else d_out
                r_dao = round(d_dao / 2.0, 4)
                h_r = round(h_val, 4)
                dig_qty_expr = (
                    f"3.14*{format_expression_number(r_dao)}*{format_expression_number(r_dao)}"
                    f"*{format_expression_number(h_r)}"
                )
                dig_qty, _ = eval_expr(dig_qty_expr)
                if dk_val is not None:
                    dc_note = f"Giếng đào (ĐK miệng {format_expression_number(dk_val)}m + 0,8m)"
                    if dc_note not in (blk.notes or ""):
                        blk.notes = f"{dc_note}; {blk.notes}".strip("; ")
            if blk.code != "PL3.13.1":
                dig_adjs = _build_well_adjustments_from_catalog(
                    repo, cat_dig, combined_clean, dig_qty, dig_qty_expr, he_so, compute_catalog_adjustment_value
                )
            else:
                dig_adjs = list(blk.adjustments or [])
                for adj in dig_adjs:
                    adj.qty = dig_qty
                    adj.qty_expr = dig_qty_expr
            dig_base = float(cat_dig["price"])
            dig_name = (
                synthesize_combined_item_name(cat_dig, cat_dig["name"], dig_adjs, raw_item=raw)
                if pricing_mode == 1 and dig_adjs
                else cat_dig["name"]
            )
            blk.code = cat_dig["code"]
            blk.name = dig_name
            blk.unit = cat_dig.get("unit") or "m3"
            blk.qty = dig_qty
            blk.qty_expr = dig_qty_expr
            blk.price = dig_base
            blk.base_price = dig_base
            blk.price_expr = ""
            blk.raw_item = dict(cat_dig)
            blk.adjustments = dig_adjs
            blk.pricing_mode = pricing_mode
            res.display_name = blk.name
            res.display_unit = blk.unit
            res.display_qty = blk.qty
            res.display_qty_expr = blk.qty_expr
            res.display_price = blk.net_unit_price
            res.display_line_amount = blk.direct_amount
            res.display_adjustment_amount = sum(a.amount for a in dig_adjs if not blk.is_adjustment_merged(a))
            res.explanation = (
                f"Khớp Giếng đào ({cat_dig['code']}) — tự động tách thêm phần xếp đá khan thành giếng (PL3.13.3)"
            )

        expanded.append(res)

        # Build companion PL3.13.3 row ('Xếp đá khan thành giếng')
        stone_review = ""
        stone_note = "Tách từ giếng đào đá khan (PL3.13.1)"
        if h_val is not None and d_out is not None and d_in is not None and d_out > d_in:
            r_out = round(d_out / 2.0, 4)
            r_in = round(d_in / 2.0, 4)
            t_actual = round((d_out - d_in) / 2.0, 4)
            h_r = round(h_val, 4)
            stone_qty_expr = (
                f"3.14*({format_expression_number(r_out)}*{format_expression_number(r_out)}"
                f"-{format_expression_number(r_in)}*{format_expression_number(r_in)})"
                f"*{format_expression_number(h_r)}"
            )
            stone_qty, _ = eval_expr(stone_qty_expr)
            stone_note = (
                f"Tách từ giếng đào đá khan (PL3.13.1); ĐK ngoài {format_expression_number(d_out)}m, "
                f"ĐK trong {format_expression_number(d_in)}m (dày đá {format_expression_number(t_actual)}m)"
            )
        elif h_val is not None and dk_val is not None and wall_t is not None:
            r_in = round(dk_val / 2.0, 4)
            r_out = round(r_in + wall_t, 4)
            h_r = round(h_val, 4)
            stone_qty_expr = (
                f"3.14*({format_expression_number(r_out)}*{format_expression_number(r_out)}"
                f"-{format_expression_number(r_in)}*{format_expression_number(r_in)})"
                f"*{format_expression_number(h_r)}"
            )
            stone_qty, _ = eval_expr(stone_qty_expr)
            stone_note = (
                f"Tách từ giếng đào đá khan (PL3.13.1); bề dày thành đá {format_expression_number(wall_t)}m"
            )
        else:
            stone_qty = 0.0
            stone_qty_expr = ""
            stone_review = (
                "Tự tách phần xếp đá khan thành giếng từ giếng đào (PL3.13.1) — "
                "thiếu ĐK ngoài/ĐK trong (hoặc bề dày thành đá) và độ sâu, cần nhập khối lượng m³ xếp đá thực tế"
            )

        stone_adjs = _build_well_adjustments_from_catalog(
            repo, cat_stone, combined_clean, stone_qty, stone_qty_expr, he_so, compute_catalog_adjustment_value
        )
        stone_base = float(cat_stone["price"])
        stone_qc = qc
        if ten and ten.lower() not in (qc or "").lower():
            stone_qc = f"{ten}; {qc}".strip("; ")
        stone_raw = {
            "muc": raw.get("muc") or "II",
            "stt": "",
            "ten_tai_san": "Xếp đá khan thành giếng (tách từ giếng đào)",
            "quy_cach_kich_thuoc": stone_qc,
            "dvt": cat_stone.get("unit") or "m3",
            "khoi_luong": stone_qty if stone_qty > 0 else "",
            "phep_tinh": stone_qty_expr,
            "ghi_chu": gc,
            "ma_muc_chinh": cat_stone["code"],
            "trang": raw.get("trang"),
        }
        stone_name = (
            synthesize_combined_item_name(cat_stone, cat_stone["name"], stone_adjs, raw_item=stone_raw)
            if pricing_mode == 1 and stone_adjs
            else cat_stone["name"]
        )
        stone_blk = MainItemBlock(
            stt="",
            name=stone_name,
            code=cat_stone["code"],
            unit=cat_stone.get("unit") or "m3",
            qty=stone_qty,
            qty_expr=stone_qty_expr,
            price=stone_base,
            price_expr="",
            base_price=stone_base,
            raw_item=dict(cat_stone),
            section=blk.section or "II.a",
            he_so=he_so,
            he_so_expr=he_so_expr,
            notes=f"{stone_note}; {gc}".strip("; "),
            adjustments=stone_adjs,
            pricing_mode=pricing_mode,
        )
        stone_adj_amt = sum(a.amount for a in stone_adjs if not stone_blk.is_adjustment_merged(a))
        stone_res = MatchResult(
            raw_item=stone_raw,
            block=stone_blk,
            confidence=min(float(getattr(res, "confidence", 0.9) or 0.9), 0.9),
            explanation=f"Tự động tách phần Xếp đá khan thành giếng ({cat_stone['code']}) đi kèm giếng đào (PL3.13.1)",
            display_stt="",
            display_name=stone_blk.name,
            display_unit=stone_blk.unit,
            display_qty=stone_blk.qty,
            display_qty_expr=stone_blk.qty_expr,
            display_price=stone_blk.net_unit_price,
            display_line_amount=stone_blk.direct_amount,
            display_adjustment_amount=stone_adj_amt,
            source_page=getattr(res, "source_page", None),
            source_y=getattr(res, "source_y", None),
            source_y_top=getattr(res, "source_y_top", None),
            source_y_bottom=getattr(res, "source_y_bottom", None),
            review_reason=stone_review,
        )
        expanded.append(stone_res)

    return expanded


def resolve_house_baseline_door_code(
    house_block: MainItemBlock,
    door_code: str,
    is_window: bool,
) -> Optional[str]:
    """Infer the baseline door/window catalog code stipulated by the nearest house specification."""
    house_spec = remove_accents(str((house_block.raw_item or {}).get("name") or house_block.name or ""))
    is_solid_wood = door_code in ("PL4.1.2.3", "PL4.1.2.5", "PL4.1.2.8", "PL4.1.2.9", "PL4.1.2.12", "PL4.1.2.13")
    if "go doi" in house_spec:
        # Per QĐ 99/2026 standard house specs (PL1.2/PL1.3/PL1.4.1/2/3): cửa đi, cửa sổ khung ván gỗ dổi
        return "PL4.1.2.5" if is_window else "PL4.1.2.3"
    if any(k in house_spec for k in ["go nhom iii", "go nhom 3", "go de"]):
        if is_window:
            return "PL4.1.2.13" if is_solid_wood else "PL4.1.2.11"
        return "PL4.1.2.12" if is_solid_wood else "PL4.1.2.10"
    if "nhom kinh" in house_spec:
        return "PL4.1.2.17"
    return None


def _resolve_second_door_code_for_diff(
    raw_text: str,
    base_code: str,
    is_window: bool,
) -> Optional[str]:
    """When a '(chênh lệch)' row names BOTH the house baseline door and a second door type
    and matching accidentally picked the baseline code (diff = 0), detect the actual/second door."""
    candidates: List[str] = []
    if any(k in raw_text for k in ("sat xep boc ton", "cua sat xep", "cua xep boc ton", "sat xep")):
        candidates.append("PL4.1.3")
    if "cua cuon" in raw_text:
        candidates.append("PL4.1.4")
    if any(k in raw_text for k in ("cua ton khung thep", "lap ban van ghep", "van ghep")):
        candidates.append("PL4.1.2.18")
    if "nhom kinh" in raw_text:
        candidates.append("PL4.1.2.17")
    if "thep van go" in raw_text:
        candidates.append("PL4.1.2.4")
    if "kinh cuong luc" in raw_text:
        candidates.append("PL4.1.7")
    if "go lim" in raw_text:
        if "van" in raw_text:
            candidates.append("PL4.1.2.9" if is_window else "PL4.1.2.8")
        else:
            candidates.append("PL4.1.2.7" if is_window else "PL4.1.2.6")
    if "go de" in raw_text or "go nhom iii" in raw_text or "go nhom 3" in raw_text:
        if "van" in raw_text:
            candidates.append("PL4.1.2.13" if is_window else "PL4.1.2.12")
        else:
            candidates.append("PL4.1.2.11" if is_window else "PL4.1.2.10")
    if "go doi" in raw_text:
        if "van" in raw_text:
            candidates.append("PL4.1.2.5" if is_window else "PL4.1.2.3")
        else:
            candidates.append("PL4.1.2.2" if is_window else "PL4.1.2.1")
    for c in candidates:
        if c != base_code and not (base_code in ("PL4.1.2.1", "PL4.1.2.2", "PL4.1.2.3", "PL4.1.2.5") and c in ("PL4.1.2.1", "PL4.1.2.2", "PL4.1.2.3", "PL4.1.2.5")):
            return c
    for c in candidates:
        if c != base_code:
            return c
    return None


def _is_door_leaf_code_for_diff(code: str) -> bool:
    """Only actual door/window leaves (not frames PL4.1.1.*, motors PL4.1.5/6, fixed glass PL4.1.11.1 / PL4.1.11.2.1, or bars PL4.1.13..20)."""
    if not code.startswith("PL4.1."):
        return False
    if code.startswith("PL4.1.1."):
        return False
    if code in (
        "PL4.1.5", "PL4.1.6",
        "PL4.1.11.1", "PL4.1.11.2.1",
        "PL4.1.13", "PL4.1.14", "PL4.1.15", "PL4.1.16",
        "PL4.1.17", "PL4.1.18", "PL4.1.19", "PL4.1.20",
    ):
        return False
    return True


def _resolve_stair_baseline_price(
    repo: CatalogRepository,
    house_block: MainItemBlock,
    item_code: str,
) -> Optional[Tuple[str, str, float]]:
    """Resolve the baseline stair component (code, name, unit_price) included in a multi-story house spec."""
    house_spec = remove_accents(str((house_block.raw_item or {}).get("name") or house_block.name or ""))
    if "cau thang" not in house_spec:
        return None
    # 1. Stair treads (PL4.2.8..18) vs baseline 'cầu thang bậc lát gạch Ceramic' (PL4.2.12)
    if item_code in ("PL4.2.8", "PL4.2.9", "PL4.2.10", "PL4.2.11", "PL4.2.13", "PL4.2.14", "PL4.2.15", "PL4.2.16", "PL4.2.17", "PL4.2.18"):
        if "gach ceramic" in house_spec:
            base = repo.get_item_by_code("PL4.2.12")
            if base and float(base.get("price") or 0) > 0:
                return base["code"], base["name"], float(base["price"])
    # 2. Stair railing (PL4.3.*) vs baseline 'lan can, tay vịn bằng gỗ nhóm III' (PL4.3.6)
    if item_code.startswith("PL4.3.") and item_code != "PL4.3.6":
        if any(k in house_spec for k in ("go nhom iii", "go nhom 3")):
            base = repo.get_item_by_code("PL4.3.6")
            if base and float(base.get("price") or 0) > 0:
                return base["code"], base["name"], float(base["price"])
    # 3. Stair wooden pillar (PL4.2.19..26) vs baseline 'trụ ... bằng gỗ nhóm III' (trụ gỗ dổi * 0.8 per DC4.2.1)
    if item_code in ("PL4.2.19", "PL4.2.20", "PL4.2.21", "PL4.2.22", "PL4.2.23", "PL4.2.24", "PL4.2.25", "PL4.2.26"):
        if any(k in house_spec for k in ("go nhom iii", "go nhom 3")):
            doi_map = {
                "PL4.2.19": "PL4.2.27", "PL4.2.23": "PL4.2.27",
                "PL4.2.20": "PL4.2.28", "PL4.2.24": "PL4.2.28",
                "PL4.2.21": "PL4.2.29", "PL4.2.25": "PL4.2.29",
                "PL4.2.22": "PL4.2.29", "PL4.2.26": "PL4.2.29",
            }
            base = repo.get_item_by_code(doi_map[item_code])
            if base and float(base.get("price") or 0) > 0:
                p_nhom3 = float(rounded_vnd(float(base["price"]) * 0.8))
                return base["code"], f"{base['name']} × 0,8 (gỗ nhóm III)", p_nhom3
    return None


def _clean_diff_item_label(label: str) -> str:
    """Strip redundant '(tính chênh lệch)' suffixes before building a Phương án 1 differential title."""
    s = str(label or "").strip()
    s = re.sub(r"\s*\(\s*(?:tính\s+)?chênh\s+lệch[^)]*\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*[-–—:,;]+\s*(?:tính\s+)?chênh\s+lệch\s*$", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip(" -–—:;,")


def _clean_non_diff_notes(notes: str) -> str:
    """Keep unrelated notes (e.g. 'Ngoài GCN') while dropping redundant chênh lệch notes."""
    parts = [p.strip() for p in re.split(r"[;\n]+", str(notes or "")) if p.strip()]
    kept = []
    for p in parts:
        p_norm = remove_accents(p)
        if re.fullmatch(r"\(?\s*(?:tinh\s+)?chenh\s+lech\s*\)?", p_norm):
            continue
        if p_norm.startswith("tinh chenh lech"):
            continue
        if re.search(r"\b(?:tru cho|cong voi)\b", p_norm) and re.search(r"\bPL\d", p, re.IGNORECASE):
            continue
        kept.append(p)
    return "; ".join(kept)


def _apply_differential_fields(
    block: MainItemBlock,
    res: Any,
    actual_price: float,
    base_price: float,
    base_code: str,
    base_name: str,
) -> None:
    """Apply Phương án 1 differential name, full subtraction price_expr, and concise code note."""
    actual_int = int(rounded_vnd(actual_price))
    base_int = int(rounded_vnd(base_price))
    diff_price = float(actual_price) - float(base_price)
    diff_int = int(rounded_vnd(diff_price))
    direction = "giảm trừ" if diff_price < 0 else "tăng thêm"

    actual_label = _clean_diff_item_label(block.name) or block.code
    base_label = _clean_diff_item_label(base_name) or base_code
    diff_name = f"Tính chênh lệch {direction}: {actual_label} so với {base_label}"
    code_note = f"{block.code} trừ cho {base_code}" if (block.code and base_code) else (block.code or base_code)

    block.name = diff_name
    block.price = diff_price
    block.base_price = diff_price
    block.price_expr = f"{actual_int}-{base_int}"

    prev_notes = _clean_non_diff_notes(block.notes)
    block.notes = f"{prev_notes}; {code_note}".strip("; ") if prev_notes else code_note

    res.display_name = diff_name
    res.display_price = diff_price
    res.display_line_amount = block.direct_amount
    res.explanation = (
        f"{res.explanation} | {diff_name} ({code_note}: {actual_int:,} - {base_int:,} = {diff_int:,})"
    )


def apply_door_diff_adjustments(
    repo: CatalogRepository,
    raw_items: List[Dict[str, Any]],
    results: List[Any],
) -> List[Any]:
    """
    For door/window or stair-component rows marked '(tính chênh lệch)', find the nearest house
    (above OR below) and compute diff_price = actual_price - house_baseline_price.
    """
    house_entries: List[Tuple[int, MainItemBlock]] = [
        (idx, res.block)
        for idx, res in enumerate(results)
        if res.block is not None and res.block.code.startswith(("PL1.", "PL2."))
    ]
    if not house_entries:
        return results

    for idx, (raw_item, res) in enumerate(zip(raw_items, results, strict=False)):
        block = res.block
        if block is None:
            continue
        is_door = _is_door_leaf_code_for_diff(block.code)
        is_stair_comp = block.code.startswith(("PL4.2.", "PL4.3."))
        if not is_door and not is_stair_comp:
            continue
        raw_text = remove_accents(
            " ".join(
                str(x or "")
                for x in (
                    raw_item.get("ten_tai_san"),
                    raw_item.get("name"),
                    raw_item.get("quy_cach_kich_thuoc"),
                    raw_item.get("quy_cach"),
                    raw_item.get("kich_thuoc"),
                    raw_item.get("ghi_chu"),
                    raw_item.get("ly_do"),
                    block.notes,
                )
            )
        )
        if "chenh lech" not in raw_text:
            continue

        # Handle stair components marked '(tính chênh lệch)'
        if is_stair_comp and not is_door:
            stair_houses: List[Tuple[int, MainItemBlock, Tuple[str, str, float]]] = []
            for h_idx, h_blk in house_entries:
                sb = _resolve_stair_baseline_price(repo, h_blk, block.code)
                if sb:
                    stair_houses.append((h_idx, h_blk, sb))
            if not stair_houses:
                continue
            above_s = [e for e in stair_houses if e[0] < idx]
            _, _, (b_code, b_name, base_stair_price) = (
                max(above_s, key=lambda e: e[0])
                if above_s
                else min(stair_houses, key=lambda e: abs(e[0] - idx))
            )
            _apply_differential_fields(
                block=block,
                res=res,
                actual_price=float(block.price),
                base_price=float(base_stair_price),
                base_code=b_code,
                base_name=b_name,
            )
            continue

        is_window = ("cua so" in raw_text) or ("cua so" in remove_accents(block.name or ""))
        resolvable_houses: List[Tuple[int, MainItemBlock, str]] = []
        for h_idx, h_blk in house_entries:
            bc = resolve_house_baseline_door_code(h_blk, block.code, is_window)
            if bc:
                resolvable_houses.append((h_idx, h_blk, bc))
        if not resolvable_houses:
            continue
        # Prefer the nearest resolvable house ABOVE the door (standard BBKĐ order); fall back to nearest BELOW.
        above = [entry for entry in resolvable_houses if entry[0] < idx]
        if above:
            _, nearest_house, base_code = max(above, key=lambda entry: entry[0])
        else:
            _, nearest_house, base_code = min(resolvable_houses, key=lambda entry: abs(entry[0] - idx))
        if block.code == base_code or (
            block.code in ("PL4.1.2.1", "PL4.1.2.2")
            and base_code in ("PL4.1.2.3", "PL4.1.2.5")
        ):
            alt_code = _resolve_second_door_code_for_diff(raw_text, base_code, is_window)
            alt_item = repo.get_item_by_code(alt_code) if alt_code else None
            if alt_item and float(alt_item.get("price") or 0) > 0:
                block.code = alt_item["code"]
                block.name = alt_item["name"]
                block.raw_item = dict(alt_item)
                block.price = float(alt_item["price"])
                block.base_price = float(alt_item["price"])
                res.display_name = alt_item["name"]
        base_item = repo.get_item_by_code(base_code) if base_code else None
        if base_item and float(base_item.get("price") or 0) > 0:
            # Guard unit mismatch (e.g. PL4.1.2.16 'Bộ' vs baseline 'm2'): never subtract price/m2 from price/Bộ
            if is_count_unit(block.unit) and not is_count_unit(base_item.get("unit", "")):
                warn_u = (
                    f"Không tự trừ chênh lệch do lệch đơn vị tính ({block.unit} vs {base_item.get('unit', 'm2')} "
                    f"của {base_item['code']}) — cần quy đổi diện tích/bộ để tính chênh lệch"
                )
                res.review_reason = f"{res.review_reason}; {warn_u}".strip("; ")
                continue
            _apply_differential_fields(
                block=block,
                res=res,
                actual_price=float(block.price),
                base_price=float(base_item["price"]),
                base_code=str(base_item["code"]),
                base_name=str(base_item["name"]),
            )
    return results


def _base_pl02_stt(stt: Any) -> str:
    """Extract numeric base STT for PL02 sub-items (e.g. '2a', '2b', '2.1' -> '2')."""
    s = str(stt or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d+)(?:[a-zA-Z]+|\.\d+)?$", s)
    return m.group(1) if m else s


def merge_same_stt_pl02_results(results: List[Any]) -> List[Any]:
    """
    Merge consecutive PL02 (tree/crop) MatchResults that share the same non-empty base STT
    (including sub-labels like 2a, 2b, 2c -> 2), catalog code, and tree name into a single
    composite MainItemBlock with multiple Quy cách rows.
    Items with different base STTs (e.g. TT 1 'Cây chuối' and TT 2 'Cây chuối') are NEVER merged.
    """
    merged: List[Any] = []
    for res in results:
        blk = getattr(res, "block", None)
        cur_base_stt = _base_pl02_stt(blk.stt) if blk is not None else ""
        if (
            merged
            and blk is not None
            and blk.code.startswith("PL02.")
            and blk.section.startswith("III")
            and cur_base_stt
            and blk.adjustments
        ):
            prev = merged[-1]
            pblk = getattr(prev, "block", None)
            prev_base_stt = _base_pl02_stt(pblk.stt) if pblk is not None else ""
            if (
                pblk is not None
                and pblk.code == blk.code
                and prev_base_stt == cur_base_stt
                and remove_accents(pblk.name) == remove_accents(blk.name)
                and pblk.adjustments
            ):
                pblk.stt = cur_base_stt
                prev.display_stt = cur_base_stt
                pblk.adjustments.extend(blk.adjustments)
                total_qty = sum(float(a.qty or 0) for a in pblk.adjustments)
                pblk.qty = total_qty
                pblk.qty_expr = format_quantity(total_qty) if total_qty > 0 else ""
                prev.display_qty = pblk.qty
                prev.display_qty_expr = pblk.qty_expr
                prev.display_price = pblk.adjustments[0].price if len(pblk.adjustments) == 1 else 0.0
                prev.display_line_amount = pblk.amount
                prev.confidence = min(float(prev.confidence or 1.0), float(res.confidence or 1.0))
                if res.review_reason and res.review_reason not in (prev.review_reason or ""):
                    prev.review_reason = (
                        f"{prev.review_reason}; {res.review_reason}" if prev.review_reason else res.review_reason
                    )
                continue
        merged.append(res)
    return merged


def _strip_htdd_prefix(name: str) -> str:
    """Strip leading 'Hỗ trợ di dời:' / 'Hỗ trợ di chuyển:' prefix for HTDD child rows."""
    s = str(name or "").strip()
    s = re.sub(r"^(?:hỗ\s*trợ\s*di\s*(?:dời|chuyển)|di\s*(?:dời|chuyển))\s*[:\-–—]\s*", "", s, flags=re.IGNORECASE)
    return s.strip() or str(name or "").strip()


def _is_htdd_block(blk: Optional[MainItemBlock]) -> bool:
    if blk is None:
        return False
    code = str(blk.code or "").strip().upper()
    if code.startswith(("DC3.1.1.", "DC3.1.2.")):
        return True
    norm_name = remove_accents(blk.name or "")
    return ("ho tro di doi" in norm_name) or ("ho tro di chuyen" in norm_name)


def _extract_sub_stt_base(stt: Any) -> str:
    """Return numeric base STT for grouping consecutive same-STT HTDD rows (e.g. '25', '25a', '25.1' -> '25')."""
    s = str(stt or "").strip()
    m = re.match(r"^(\d+)(?:[a-zA-Z]+|\.\d+)?$", s)
    return m.group(1) if m else ""


def group_htdd_results(results: List[Any]) -> List[Any]:
    """
    Group consecutive Section II sub-labeled items (e.g. 25a, 25b, ..., 25f) belonging to a
    'Hỗ trợ di dời' block into ONE composite parent MainItemBlock (stt='25', code='HTDD',
    name='Hỗ trợ di dời') with child AdjustmentItem rows (25.1, 25.2, ...).
    """
    if not results:
        return results
    out: List[Any] = []
    i = 0
    n = len(results)
    while i < n:
        res = results[i]
        blk = getattr(res, "block", None)
        base_stt = _extract_sub_stt_base(blk.stt) if blk is not None else ""
        if (
            blk is not None
            and base_stt
            and blk.section.startswith("II")
            and not blk.is_composite_parent
            and not blk.adjustments
        ):
            j = i + 1
            while j < n:
                nxt = getattr(results[j], "block", None)
                if (
                    nxt is not None
                    and nxt.section == blk.section
                    and _extract_sub_stt_base(nxt.stt) == base_stt
                    and not nxt.is_composite_parent
                    and not nxt.adjustments
                ):
                    j += 1
                else:
                    break
            run = results[i:j]
            if len(run) >= 2 and any(_is_htdd_block(getattr(r, "block", None)) for r in run):
                first_res = run[0]
                first_blk = first_res.block
                children: List[AdjustmentItem] = []
                review_reasons: List[str] = []
                min_conf = 1.0
                for r in run:
                    b = r.block
                    children.append(
                        AdjustmentItem(
                            code=b.code,
                            name=_strip_htdd_prefix(b.name),
                            unit=b.unit,
                            qty=b.qty,
                            qty_expr=b.qty_expr,
                            price=b.price,
                            price_expr=b.price_expr,
                            he_so=b.he_so,
                            he_so_expr=b.he_so_expr,
                            notes=b.notes,
                            item_type="Hỗ trợ di dời",
                        )
                    )
                    min_conf = min(min_conf, float(getattr(r, "confidence", 1.0) or 1.0))
                    rr = str(getattr(r, "review_reason", "") or "").strip()
                    if rr and rr not in review_reasons:
                        review_reasons.append(rr)

                parent_blk = MainItemBlock(
                    stt=base_stt,
                    name="Hỗ trợ di dời",
                    code="HTDD",
                    unit="",
                    qty=0.0,
                    qty_expr="",
                    price=0.0,
                    base_price=0.0,
                    price_expr="",
                    he_so=first_blk.he_so,
                    he_so_expr=first_blk.he_so_expr,
                    notes="",
                    section=first_blk.section,
                    pricing_mode=2,
                    adjustments=children,
                    source_page=first_blk.source_page,
                    source_y=first_blk.source_y,
                    source_y_top=first_blk.source_y_top,
                    source_y_bottom=first_blk.source_y_bottom,
                )
                first_res.block = parent_blk
                first_res.display_stt = base_stt
                first_res.display_name = "Hỗ trợ di dời"
                first_res.display_code = "HTDD"
                first_res.display_unit = ""
                first_res.display_qty = 0.0
                first_res.display_qty_expr = ""
                first_res.display_price = 0.0
                first_res.display_line_amount = parent_blk.amount
                first_res.confidence = min_conf
                first_res.review_reason = "; ".join(review_reasons)
                out.append(first_res)
                i = j
                continue
        out.append(res)
        i += 1
    return out


_ALT_ROOF_KEYWORDS = (
    "lop ton",
    "lop fibro",
    "lop ngoi",
    "lop tranh",
    "lop kinh",
    "lop bat",
    "mai bat",
    "ton xop",
    "ton chong nong",
    "ton cach nhiet",
    "tam nhua",
)


def filter_mutually_exclusive_roof_adjustments(adjs: List[Any]) -> List[Any]:
    """Drop conflicting roof-covering adjustments on the same roof area.

    Specifically:
    - An alternative roof covering (e.g. "Nếu lợp tôn xốp chống nóng", "Nếu lợp tôn",
      "Nếu lợp FibroXM") already accounts for the price difference against the standard
      roof (e.g. mái ngói), so "Nếu không lợp mái ngói" / "Nếu không lợp mái" must NOT
      also be deducted on the same area.
    - Specific insulated/anti-heat corrugated iron ("tôn xốp chống nóng" / "tôn chống nóng")
      supersedes generic "lợp tôn" on the same area.
    - Adjustments with different area formulas/quantities (split/mixed roofs) are kept.
    """
    if len(adjs) <= 1:
        return adjs

    def _classify(adj: Any) -> Tuple[bool, bool, bool, bool]:
        ac = remove_accents(getattr(adj, "name", "") or "")
        is_no_roof = "khong lop mai" in ac
        is_alt_roof = (not is_no_roof) and any(k in ac for k in _ALT_ROOF_KEYWORDS)
        is_hot_ton = is_alt_roof and any(
            k in ac for k in ("ton xop", "ton chong nong", "ton cach nhiet", "lop chong nong")
        )
        is_plain_ton = is_alt_roof and ("lop ton" in ac) and (not is_hot_ton) and ("nhua" not in ac)
        return is_no_roof, is_alt_roof, is_hot_ton, is_plain_ton

    def _area_key(adj: Any) -> Tuple[float, str]:
        qty = round(float(getattr(adj, "qty", 0.0) or 0.0), 4)
        if qty > 0:
            return (qty, "")
        expr = re.sub(r"\s+", "", str(getattr(adj, "qty_expr", "") or "").lower())
        return (0.0, expr)

    flags = [_classify(a) for a in adjs]
    has_alt_by_area: Dict[Tuple[float, str], bool] = {}
    has_hot_ton_by_area: Dict[Tuple[float, str], bool] = {}

    for adj, (_is_no_roof, is_alt_roof, is_hot_ton, _) in zip(adjs, flags, strict=False):
        key = _area_key(adj)
        if is_alt_roof:
            has_alt_by_area[key] = True
        if is_hot_ton:
            has_hot_ton_by_area[key] = True

    filtered: List[Any] = []
    for adj, (is_no_roof, _, _, is_plain_ton) in zip(adjs, flags, strict=False):
        key = _area_key(adj)
        if is_no_roof and has_alt_by_area.get(key):
            continue
        if is_plain_ton and has_hot_ton_by_area.get(key):
            continue
        filtered.append(adj)
    return filtered


def _extract_house_height_m(nd_clean: str) -> Optional[float]:
    """Extract stated house/column/wall height in meters (e.g. 'cao hoc 4m', 'cot cai cao 2,8m', 'chieu cao 2,6m')."""
    patterns = (
        r"(?:chieu\s*cao(?:\s*(?:hoc|nha|tuong|cot\s*cai|cot|chai))?|cao\s*(?:hoc|cot\s*cai|cot|tuong|chai|nha))\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*m?\b",
        r"(?:cot\s*cai|cot|tuong|hoc|nha|chai)\s+cao\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*m?\b",
        r"\bcao\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*m\b",
        r"\bh\s*=\s*(\d+(?:[.,]\d+)?)\s*m?\b",
    )
    for pat in patterns:
        m = re.search(pat, nd_clean)
        if m:
            try:
                val = float(m.group(1).replace(",", "."))
                if 1.5 <= val <= 6.5:
                    return val
            except ValueError:
                pass
    return None


def _parse_ditch_section_area_m2(text_clean: str, qty_expr: str = "") -> Optional[float]:
    """Parse inner cross-section area S (m2) of a drainage ditch from BBKĐ text or KT expression."""
    # 1. Explicit cross-section area: 'tiết diện 0,12m2', 'S=0,08m2', 'td 0,15 m2'
    m_area = re.search(
        r"\b(?:tiet\s*dien(?:\s+long\s+muong)?|td|s)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m\s*(?:2|²)\b",
        text_clean,
    )
    if m_area:
        val = float(m_area.group(1).replace(",", "."))
        if 0.005 <= val <= 5.0:
            return round(val, 4)

    # 2. Explicit width x depth/height: 'rộng 0,3m, sâu/cao 0,4m' or 'r 0,3 c 0,4'
    m_w = re.search(
        r"\b(?:rong|r|be\s*rong|long(?:\s+muong)?)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    m_h = re.search(
        r"\b(?:sau|cao|c|h|chieu\s*(?:sau|cao))\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    if m_w and m_h:
        w = _normalize_length_unit_m(m_w.group(1), m_w.group(2))
        h = _normalize_length_unit_m(m_h.group(1), m_h.group(2))
        if 0.05 <= w <= 3.0 and 0.05 <= h <= 3.0:
            return round(w * h, 4)

    # 3. Pair after 'lòng' / 'tiết diện' / 'kt lòng': 'lòng 0,3x0,4', 'tiết diện 0,3x0,35'
    m_pair = re.search(
        r"\b(?:long(?:\s+muong)?|tiet\s*dien)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\s*[x*×]\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    if m_pair:
        w = _normalize_length_unit_m(m_pair.group(1), m_pair.group(2) or m_pair.group(4))
        h = _normalize_length_unit_m(m_pair.group(3), m_pair.group(4) or m_pair.group(2))
        if 0.05 <= w <= 3.0 and 0.05 <= h <= 3.0:
            return round(w * h, 4)

    # 4. 3D formula in KT/text: e.g. '5x0,3x0,25' or '(2,2+3,5)x0,3x0,4' -> last two dims are (width, depth)
    for src in (text_clean, remove_accents(qty_expr or "")):
        m_3d = re.search(
            r"(?:\([^)]+\)|[0-9]+(?:[.,][0-9]+)?)\s*[x*×]\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\s*[x*×]\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
            src,
        )
        if m_3d:
            w = _normalize_length_unit_m(m_3d.group(1), m_3d.group(2) or m_3d.group(4))
            h = _normalize_length_unit_m(m_3d.group(3), m_3d.group(4) or m_3d.group(2))
            if 0.05 <= w <= 2.5 and 0.05 <= h <= 2.5:
                return round(w * h, 4)

    return None


def apply_ditch_adjustments(
    repo: Any,
    cat_item: Dict[str, Any],
    existing_adjs: List[AdjustmentItem],
    combined_clean: str,
    qty: float,
    qty_expr: str,
    he_so: float,
    he_so_expr: str,
    compute_catalog_adjustment_value: Any,
) -> Tuple[List[AdjustmentItem], bool]:
    """Ensure drainage ditch (PL3.10.1..PL3.10.14) carries accurate DC3.10.1..DC3.10.7 adjustments."""
    code = str(cat_item.get("code") or "").upper()
    if not code.startswith("PL3.10."):
        return existing_adjs, False
    try:
        sub_num = int(code.split(".")[-1])
    except (TypeError, ValueError):
        return existing_adjs, False
    # PL3.10.15..17 are Tấm đan BTCT, not ditches
    if sub_num >= 15:
        return existing_adjs, False

    avail = repo.get_adjustments_for_block(cat_item) if hasattr(repo, "get_adjustments_for_block") else repo.adjs_by_item_code.get(code, [])
    allowed = {str(a.get("code") or "").upper(): a for a in avail}
    if not allowed:
        return existing_adjs, False

    base_price = float(cat_item.get("price", 0.0) or 0.0)
    adjs = list(existing_adjs or [])
    changed = False
    unit_default = cat_item.get("unit") or "md"

    def _has_code(dc: str) -> bool:
        return any(str(a.code or "").upper() == dc for a in adjs)

    def _add_catalog_dc(dc: str, custom_price: Optional[float] = None, custom_expr: str = "", note: str = "") -> None:
        nonlocal changed
        if dc not in allowed or _has_code(dc):
            return
        adj_dict = allowed[dc]
        if custom_price is not None:
            p_val, p_expr = custom_price, custom_expr
        else:
            p_val, p_expr = compute_catalog_adjustment_value(adj_dict, base_price)
        vtype = str(adj_dict.get("value_type", "vnd"))
        a_unit = unit_default if vtype in ("k_factor", "percent", "percent_per_cm") else (adj_dict.get("unit") or unit_default)
        adjs.append(
            AdjustmentItem(
                name=adj_dict["name"],
                code=adj_dict["code"],
                unit=a_unit,
                qty=qty,
                price=p_val,
                qty_expr=qty_expr,
                price_expr=p_expr,
                scope=adj_dict.get("scope", ""),
                he_so=he_so,
                he_so_expr=he_so_expr,
                notes=note,
                item_type="Điều chỉnh",
            )
        )
        changed = True

    # 1. Nắp đậy BTCT (DC3.10.1: +150.000/m)
    no_lid = any(k in combined_clean for k in ("khong nap", "khong co nap", "ko nap"))
    has_lid = (not no_lid) and any(k in combined_clean for k in ("nap day btct", "nap btct", "co nap day", "co nap btct", "nap be tong"))
    if has_lid:
        _add_catalog_dc("DC3.10.1")

    # 2. Không trát ngoài / không trát trong (DC3.10.2 / DC3.10.3: K=0.98 each)
    no_plaster_out = any(k in combined_clean for k in ("khong trat ngoai", "ko trat ngoai"))
    no_plaster_in = any(k in combined_clean for k in ("khong trat trong", "ko trat trong"))
    no_plaster_both = any(k in combined_clean for k in ("khong trat trong ngoai", "khong trat ngoai trong", "khong trat 2 mat", "khong trat hai mat"))
    no_plaster_generic = any(k in combined_clean for k in ("khong trat", "ko trat")) and not (no_plaster_out or no_plaster_in)
    if no_plaster_both or no_plaster_generic:
        _add_catalog_dc("DC3.10.2")
        _add_catalog_dc("DC3.10.3")
    else:
        if no_plaster_out or ("trat 1 mat" in combined_clean or "trat trong" in combined_clean):
            _add_catalog_dc("DC3.10.2")
        if no_plaster_in:
            _add_catalog_dc("DC3.10.3")

    # 3. Đáy / nền mương (DC3.10.6: nền láng XM -40.000; DC3.10.7: nền BTCT +125.000)
    has_mortar_floor = any(
        k in combined_clean
        for k in ("nen lang xi mang", "nen lang xm", "nen lang vxm", "day lang xi mang", "day lang xm", "day lang vxm", "lang vxm", "lang xi mang")
    )
    has_btct_floor = any(
        k in combined_clean
        for k in ("nen btct", "nen be tong cot thep", "nen be tong co cot thep", "day btct", "day be tong cot thep", "day be tong co cot thep")
    )
    if has_mortar_floor:
        _add_catalog_dc("DC3.10.6")
    elif has_btct_floor:
        _add_catalog_dc("DC3.10.7")

    # 4. Tiết diện lòng mương (chuẩn 0,4 m2):
    #    - < 0,1 m2 -> DC3.10.5 (-50%)
    #    - >= 0,1 m2 và != 0,4 m2 -> DC3.10.4 (tăng/giảm 5% mỗi 0,05 m2 = (S - 0,4) * 100%)
    area = _parse_ditch_section_area_m2(combined_clean, qty_expr)
    if area is not None:
        if area < 0.1 - 1e-6:
            before = len(adjs)
            adjs = [a for a in adjs if str(a.code or "").upper() != "DC3.10.4"]
            if len(adjs) != before:
                changed = True
            _add_catalog_dc("DC3.10.5", note=f"Tiết diện lòng mương {format_expression_number(area)} m² < 0,1 m²")
        elif abs(area - 0.4) > 1e-3:
            before = len(adjs)
            adjs = [a for a in adjs if str(a.code or "").upper() != "DC3.10.5"]
            if len(adjs) != before:
                changed = True
            delta_ratio = round(area - 0.4, 4)
            adj_price = round(base_price * delta_ratio)
            pct_str = format_expression_number(round(delta_ratio * 100, 2))
            p_expr = f"{int(round(base_price))}*{format_expression_number(delta_ratio)}"
            note_s = f"Tiết diện lòng mương {format_expression_number(area)} m² (so với 0,4 m²: {pct_str}%)"
            existing_dc4 = next((a for a in adjs if str(a.code or "").upper() == "DC3.10.4"), None)
            if existing_dc4 is not None:
                if abs(float(existing_dc4.price or 0.0) - adj_price) > 1.0:
                    existing_dc4.price = adj_price
                    existing_dc4.price_expr = p_expr
                    existing_dc4.notes = note_s
                    changed = True
            else:
                _add_catalog_dc("DC3.10.4", custom_price=adj_price, custom_expr=p_expr, note=note_s)

    return adjs, changed


def sanitize_step2_adjustments(
    results: List[Any],
    repo: CatalogRepository,
    pricing_mode: int = 2,
) -> int:
    """
    Deterministic post-processing guards for adjustments across a household's matched results.
    Shared by both Gemini API Step 2 and AutoPricingMatcher so both pipelines stay synchronized.
    Returns number of blocks modified.
    """
    from core.auto_matcher import compute_catalog_adjustment_value, synthesize_combined_item_name

    has_nha_xay_bao = any(
        getattr(r, "block", None) is not None and r.block.code == "PL1.4.3"
        for r in results
    )

    modified = 0
    for res in results:
        blk = getattr(res, "block", None)
        if blk is None or not blk.code or blk.section == "I" or blk.section.startswith("III"):
            continue
        cat_item = repo.get_item_by_code(blk.code)
        if not cat_item or cat_item.get("pl") == "PL02":
            continue

        raw = getattr(res, "raw_item", None) or {}
        ten = str(raw.get("ten_tai_san") or raw.get("noi_dung") or raw.get("name") or "").strip()
        qc = str(raw.get("quy_cach_kich_thuoc") or raw.get("kich_thuoc") or raw.get("quy_cach") or "").strip()
        gc = str(raw.get("ghi_chu") or raw.get("notes") or "").strip()
        nd_clean = remove_accents(f"{ten} {qc} {gc}")

        allowed = {a["code"].upper(): a for a in repo.adjs_by_item_code.get(blk.code, [])}
        base_price = float(cat_item.get("price", 0.0) or 0.0)
        eff_hs = blk.he_so if blk.he_so is not None else 1.0
        eff_hs_expr = blk.he_so_expr

        adjs: List[AdjustmentItem] = list(blk.adjustments or [])
        changed = False

        # 1. Drop DC1.4.4.1 ('nhà gỗ không xây bao') when the same household has a PL1.4.3 ('nhà xây bao')
        if blk.code.startswith("PL1.4.4.") and has_nha_xay_bao:
            before = len(adjs)
            adjs = [a for a in adjs if str(a.code or "").upper() != "DC1.4.4.1"]
            if len(adjs) != before:
                changed = True

        # 2. Enforce exact sign, step count, and parent qty for house height adjustments
        std_h = STANDARD_HOUSE_HEIGHT_M.get(blk.code)
        actual_h = _extract_house_height_m(nd_clean) if std_h is not None else None
        if std_h is not None and actual_h is not None:
            delta_steps = round((actual_h - std_h) / 0.1)
            new_list: List[AdjustmentItem] = []
            for a in adjs:
                acode = str(a.code or "").upper()
                ac_name = remove_accents(a.name or "")
                is_height_adj = (acode in HEIGHT_ADJ_CODES) or ("chieu cao" in ac_name and "0,1m" in (a.name or "").lower())
                if not is_height_adj:
                    new_list.append(a)
                    continue
                if delta_steps == 0:
                    changed = True
                    continue
                adj_dict = allowed.get(acode)
                if adj_dict:
                    adj_price, price_expr = compute_catalog_adjustment_value(
                        adj_dict,
                        base_price,
                        step_count=abs(delta_steps),
                        is_negative_step=(delta_steps < 0),
                    )
                    step_info = parse_step_adjustment(
                        adj_dict["name"],
                        value_type=str(adj_dict.get("value_type") or ""),
                        unit=str(adj_dict.get("unit") or ""),
                    )
                    if step_info:
                        direction = "giảm" if delta_steps < 0 else "tăng"
                        new_name = format_step_adj_name(
                            adj_dict["name"],
                            direction,
                            step_info["step_val"],
                            step_info["unit_dim"],
                            abs(delta_steps),
                            adj_price,
                        )
                    else:
                        new_name = a.name
                    if (
                        abs(float(a.price) - float(adj_price)) > 1e-6
                        or abs(float(a.qty) - float(blk.qty)) > 1e-6
                        or a.name != new_name
                    ):
                        a.price = adj_price
                        a.price_expr = price_expr
                        a.name = new_name
                        a.qty = blk.qty
                        a.qty_expr = blk.qty_expr
                        changed = True
                new_list.append(a)
            adjs = new_list

        # 3. Drop false 'không trát' adjustment when BBKĐ only says 'không sơn' / 'không vôi ve'
        mentions_no_plaster = any(k in nd_clean for k in ("khong trat", "ko trat", "chua trat"))
        if not mentions_no_plaster:
            before = len(adjs)
            adjs = [a for a in adjs if "khong trat" not in remove_accents(a.name or "")]
            if len(adjs) != before:
                changed = True

        # 4. Tank volume rules: drop '< 2 m3' when qty >= 2.0; ensure DC3.12.1.2 (> 5 m3) for PL3.12.1.*
        if blk.qty >= 2.0:
            before = len(adjs)
            adjs = [
                a
                for a in adjs
                if not any(k in remove_accents(a.name or "") for k in ("<2 m3", "< 2 m3", "duoi 2 m3", "nho hon 2 m3"))
            ]
            if len(adjs) != before:
                changed = True
        if blk.code.startswith("PL3.12.1.") and blk.qty > 5.0:
            if "DC3.12.1.2" in allowed and not any(str(a.code or "").upper() == "DC3.12.1.2" for a in adjs):
                adj_dict = allowed["DC3.12.1.2"]
                adj_price, price_expr = compute_catalog_adjustment_value(adj_dict, base_price)
                adjs.append(
                    AdjustmentItem(
                        name=adj_dict["name"],
                        code=adj_dict["code"],
                        unit=cat_item.get("unit") or blk.unit,
                        qty=blk.qty,
                        price=adj_price,
                        qty_expr=blk.qty_expr,
                        price_expr=price_expr,
                        scope=adj_dict.get("scope", ""),
                        he_so=eff_hs,
                        he_so_expr=eff_hs_expr,
                        notes="Tự động bổ sung do thể tích > 5 m³",
                        item_type="Điều chỉnh",
                    )
                )
                changed = True

        # 4b. Drainage ditch adjustments (PL3.10.1..PL3.10.14): lid, plastering, floor, cross-section area
        if blk.code.startswith("PL3.10."):
            adjs, ditch_changed = apply_ditch_adjustments(
                repo,
                cat_item,
                adjs,
                nd_clean,
                blk.qty,
                blk.qty_expr,
                eff_hs,
                eff_hs_expr,
                compute_catalog_adjustment_value,
            )
            if ditch_changed:
                changed = True

        # 4c. Deterministic catalog adjustment rules for all other groups (PL3.3/3.4/3.6/3.9/3.11/3.12/3.17/4.1/4.3/4.4/4.5/5.2/5.3/5.4)
        from core.matching.adjustment_rules import apply_catalog_adjustment_rules

        adjs, extra_changed = apply_catalog_adjustment_rules(
            repo,
            cat_item,
            adjs,
            nd_clean,
            blk.qty,
            blk.qty_expr,
            eff_hs,
            eff_hs_expr,
            compute_catalog_adjustment_value,
        )
        if extra_changed:
            changed = True

        # 5. Frame vs direct-mount (-30%: DC4.4.1 / DC4.5.1)
        is_direct = any(
            k in nd_clean
            for k in (
                "dong truc tiep",
                "ban thang truc tiep",
                "khong khung xuong",
                "khong co khung xuong",
                "ko khung xuong",
                "khong khung",
            )
        )
        has_frame = (not is_direct) and any(
            k in nd_clean
            for k in ("co khung xuong", "khung xuong", "khung thep", "khung suon", "khung sat", "khung go")
        )
        if has_frame:
            before = len(adjs)
            adjs = [a for a in adjs if str(a.code or "").upper() not in ("DC4.4.1", "DC4.5.1")]
            if len(adjs) != before:
                changed = True
        elif is_direct:
            target_dc = "DC4.5.1" if blk.code.startswith("PL4.5.") else ("DC4.4.1" if blk.code.startswith("PL4.4.") else "")
            if target_dc and target_dc in allowed and not any(str(a.code or "").upper() == target_dc for a in adjs):
                adj_dict = allowed[target_dc]
                adj_price, price_expr = compute_catalog_adjustment_value(adj_dict, base_price)
                adjs.append(
                    AdjustmentItem(
                        name=adj_dict["name"],
                        code=adj_dict["code"],
                        unit=cat_item.get("unit") or blk.unit,
                        qty=blk.qty,
                        price=adj_price,
                        qty_expr=blk.qty_expr,
                        price_expr=price_expr,
                        scope=adj_dict.get("scope", ""),
                        he_so=eff_hs,
                        he_so_expr=eff_hs_expr,
                        notes="Tự động bổ sung do đóng trực tiếp không khung xương",
                        item_type="Điều chỉnh",
                    )
                )
                changed = True

        # 6. Contradictory material adjustments + ceramic tile area + spacing + wooden house floor dedup
        before = len(adjs)
        has_btct_no_roof = (
            any(k in re.sub(r"[,.;:\s]+", " ", nd_clean) for k in ("mai btct khong lop", "san mai btct khong lop", "mai do btct khong lop"))
            and "khong do" not in nd_clean
        )
        has_ton_mau_only = "ton mau" in nd_clean and "nhua" not in nd_clean and "lay sang" not in nd_clean
        has_ngoi_no_ton = "mai ngoi" in nd_clean and "ton" not in nd_clean
        has_tap_lo_no_dac = (
            any(k in nd_clean for k in ("tap lo 100", "tap lo 110", "tap lo 150", "tap lo 200", "gach tap lo"))
            and "gach dac" not in nd_clean
        )
        has_wood_frame_only = (
            any(k in nd_clean for k in ("khung suon bang go", "khung suon go", "xa go go", "khung go"))
            and not any(k in nd_clean for k in ("xa go thep", "xa go bang thep", "khung thep", "khung sat"))
        )
        has_stone_foundation_tie_beam_only = (
            any(k in nd_clean for k in ("mong da hoc", "mong xay da hoc"))
            and "giang mong btct" in nd_clean
            and "mong btct" not in nd_clean
            and "mong nha be tong" not in nd_clean
        )
        # Parse ALL floor ceramic tile dimensions (e.g. Tầng 1 0,8x0,8 & Tầng 2 0,6x0,6) -> take max tile area
        all_tile_areas: List[float] = []
        for m_tm in re.finditer(r"\b(0[.,]\d+)\s*[xX×*]\s*(0[.,]\d+)(?:\s*m)?\b", nd_clean):
            a_t = float(m_tm.group(1).replace(",", ".")) * float(m_tm.group(2).replace(",", "."))
            if 0.01 <= a_t <= 4.0:
                all_tile_areas.append(a_t)
        for m_tc in re.finditer(r"\b(\d{2,3})\s*[xX×*]\s*(\d{2,3})\s*(cm|mm)?\b", nd_clean):
            av, bv = float(m_tc.group(1)), float(m_tc.group(2))
            u = (m_tc.group(3) or "").lower()
            if u == "mm" or max(av, bv) >= 200:
                av, bv = av / 1000.0, bv / 1000.0
            else:
                av, bv = av / 100.0, bv / 100.0
            if 0.01 <= av * bv <= 4.0:
                all_tile_areas.append(av * bv)
        floor_tile_area = max(all_tile_areas) if all_tile_areas else None

        # Fix DC1.4.4.9 (wooden house main column diameter, standard 18cm, ±10,000đ per 1cm)
        if blk.code.startswith("PL1.4.4."):
            m_col_d = re.search(r"duong\s*kinh\s*cot\s*cai[^0-9]{0,10}(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?\b", nd_clean)
            if m_col_d:
                d_cm = float(m_col_d.group(1).replace(",", "."))
                u_c = (m_col_d.group(2) or "cm").lower()
                if u_c == "m" or d_cm < 1.0:
                    d_cm *= 100.0
                elif u_c == "mm":
                    d_cm /= 10.0
                delta_cm = round(d_cm - 18.0)
                for a in adjs:
                    if str(a.code or "").upper() == "DC1.4.4.9" and delta_cm != 0:
                        adj_dict = allowed.get("DC1.4.4.9")
                        if adj_dict:
                            exp_p, exp_expr = compute_catalog_adjustment_value(
                                adj_dict, base_price, step_count=abs(delta_cm), is_negative_step=(delta_cm < 0)
                            )
                            if abs(float(a.price) - float(exp_p)) > 1e-6:
                                a.price = exp_p
                                a.price_expr = exp_expr
                                changed = True

        # Preserve soil-grade & depth K-factor adjustments on dug wells (PL3.13.1 / PL3.13.3) if Step 2 omitted them
        if blk.code in ("PL3.13.1", "PL3.13.3"):
            existing_codes = {str(a.code or "").upper() for a in adjs}
            well_adjs = _build_well_adjustments_from_catalog(
                repo, cat_item, nd_clean, blk.qty, blk.qty_expr, eff_hs, compute_catalog_adjustment_value
            )
            for wa in well_adjs:
                if str(wa.code or "").upper() not in existing_codes:
                    adjs.append(wa)
                    existing_codes.add(str(wa.code or "").upper())
                    changed = True

        cleaned_adjs: List[AdjustmentItem] = []
        for a in adjs:
            acode = str(a.code or "").upper()
            ac_name = remove_accents(a.name or "")
            if has_btct_no_roof and acode in ("DC1.4.2.11", "DC1.3.10", "DC1.2.10"):
                continue
            if has_ton_mau_only and acode == "DC3.2.1.4":
                continue
            if has_ngoi_no_ton and any(k in ac_name for k in ("ton chong nong", "ton xop", "ton cach nhiet")):
                continue
            if has_wood_frame_only and acode in ("DC1.4.2.13", "DC1.3.12", "DC1.2.12"):
                continue
            if has_stone_foundation_tie_beam_only and acode == "DC1.4.5.9":
                continue
            if blk.code in ("PL4.2.3", "PL4.2.5") and acode == "DC4.2.3":
                continue
            if has_tap_lo_no_dac and acode in ("DC2.1.4.17", "DC1.4.5.12"):
                continue
            if has_nha_xay_bao and blk.code.startswith("PL1.4.4") and acode == "DC1.4.4.1.1":
                continue
            if floor_tile_area is not None and floor_tile_area <= 0.36 + 1e-6:
                if acode in ("DC1.4.2.33", "DC1.4.2.34", "DC1.4.3.24", "DC1.3.31", "DC1.3.32", "DC1.2.31", "DC1.2.32"):
                    continue
                if acode == "DC1.4.5.26":
                    dc25 = repo.get_adjustment_by_code("DC1.4.5.25")
                    if dc25:
                        a.code = dc25["code"]
                        a.name = dc25["name"]
                        a.price = float(dc25.get("price") or dc25.get("value") or 175000.0)
                        a.price_expr = ""
                        changed = True
            elif floor_tile_area is not None and floor_tile_area <= 1.0 + 1e-6:
                downgrade_map = {"DC1.3.32": "DC1.3.31", "DC1.2.32": "DC1.2.31", "DC1.4.2.34": "DC1.4.2.33"}
                if acode in downgrade_map:
                    target_dc = repo.get_adjustment_by_code(downgrade_map[acode])
                    if target_dc:
                        a.code = target_dc["code"]
                        a.name = target_dc["name"]
                        a.price = float(target_dc.get("price") or target_dc.get("value") or 130000.0)
                        a.price_expr = ""
                        changed = True
            cleaned_adjs.append(a)
        if len(cleaned_adjs) != before:
            adjs = cleaned_adjs
            changed = True

        if changed:
            blk.adjustments = adjs
            blk.pricing_mode = pricing_mode
            if not str(blk.name or "").strip().lower().startswith("tính chênh lệch"):
                if pricing_mode == 1:
                    merged_adjs = [a for a in adjs if blk.is_adjustment_merged(a)]
                    base_disp = (
                        synthesize_combined_item_name(cat_item, cat_item["name"], merged_adjs, raw_item=raw)
                        if merged_adjs
                        else cat_item["name"]
                    )
                else:
                    base_disp = cat_item["name"]
                blk.name = append_display_suffixes(blk.code, base_disp, ten, qc, adjustments=adjs)
                if blk.code.startswith("PL1.") and re.search(r"\btum\b", remove_accents(ten)):
                    blk.name = format_tum_display_name(blk.name)
            res.display_name = blk.name
            res.display_price = blk.net_unit_price
            res.display_line_amount = blk.direct_amount
            res.display_adjustment_amount = sum(a.amount for a in adjs if not blk.is_adjustment_merged(a))
            modified += 1

    return modified


def normalize_results_bbkd_stts(results: List[Any]) -> List[Any]:
    """Preserve exact BBKĐ STT values on imported results so BBAG matches BBKĐ 1-to-1.

    - Every block with a non-empty BBKĐ STT gets ``custom_stt = True`` so UI rendering,
      loading, and Excel export never renumber it sequentially.
    - When multiple blocks in the same major section (I, II, III) share the same BBKĐ STT
      (e.g. TT 18 split into 2 relocation items, or TT 5 stone well split into excavation +
      stone lining), assign letter sub-labels (``18a``, ``18b``, ...) so subsequent TT
      numbers never shift and adjustment rows (``18a.1``, ``18a.2``) never collide.
    """
    from collections import Counter

    def _major_sec(sec: str) -> str:
        s = str(sec or "").strip().upper()
        if s.startswith("III"):
            return "III"
        if s.startswith("II"):
            return "II"
        if s.startswith("I"):
            return "I"
        return "II"

    counts: Counter = Counter()
    for res in results:
        blk = getattr(res, "block", None)
        if blk is None:
            continue
        raw_stt = str(blk.stt or "").strip()
        if raw_stt:
            counts[(_major_sec(blk.section), raw_stt)] += 1

    seen: Counter = Counter()
    for res in results:
        blk = getattr(res, "block", None)
        if blk is None:
            continue
        raw_stt = str(blk.stt or "").strip()
        if not raw_stt:
            continue
        key = (_major_sec(blk.section), raw_stt)
        if counts[key] > 1:
            idx = seen[key]
            seen[key] += 1
            suffix = chr(ord("a") + idx) if idx < 26 else f".{idx + 1}"
            new_stt = f"{raw_stt}{suffix}"
        else:
            new_stt = raw_stt
        blk.stt = new_stt
        blk.custom_stt = True
        if hasattr(res, "display_stt"):
            res.display_stt = new_stt

    return results


def detect_formula_anomalies(expr: str, unit: str = "") -> List[str]:
    """Flag high-risk OCR/dimension formula mistakes for immediate reviewer attention."""
    warnings: List[str] = []
    if not expr or not isinstance(expr, str):
        return warnings
    s = expr.strip().replace(",", ".").replace("×", "*").replace("x", "*").replace("X", "*")
    u = remove_accents(unit or "").replace("²", "2").replace("³", "3").strip()

    # 1. 3D multiplication a*b*c (all > 1.0) on an area unit (m2 / m2XD)
    if u.startswith("m2"):
        m3d = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*\*\s*(\d+(?:\.\d+)?)\s*\*\s*(\d+(?:\.\d+)?)\s*", s)
        if m3d:
            nums = [float(m3d.group(i)) for i in (1, 2, 3)]
            if all(n > 1.0 for n in nums) and all(n != int(n) or n > 3 for n in nums):
                warnings.append(f"Nghi nhân 3 chiều cho đơn vị diện tích ({unit}): '{expr}' — kiểm tra lại BBKĐ")

    # 2. Sum-only formula (no multiplication) on a volume unit (m3)
    if u.startswith("m3") and "+" in s and "*" not in s and "/" not in s:
        warnings.append(f"Đơn vị thể tích ({unit}) nhưng công thức chỉ cộng chiều dài '{expr}' — kiểm tra thiếu tiết diện")

    # 3. Suspicious minus before a parenthesized sum/expression: -(a + b ...)
    if re.search(r"-\s*\([^)]*\+", s):
        warnings.append(f"Cảnh báo dấu trừ trước ngoặc có phép cộng trong '{expr}' — kiểm tra dấu ngoặc")

    return warnings
