"""Combined item name synthesizer for Pricing Mode 1."""
import re
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import format_expression_number
from data.catalog_repo import remove_accents


def _clean_adj_phrase(name: str) -> str:
    """Turn an adjustment sentence into a concise descriptive phrase for Mode 1 name synthesis."""
    s = re.sub(r"^[\s\-\–\—\•\*\+]+", "", str(name or "")).strip()
    s = re.sub(r"^(?:nếu|trường hợp|đối với|khi)\s+", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"\s*:\s*(?:tăng|giảm|điều chỉnh|nhân hệ số).*$", "", s, flags=re.IGNORECASE).strip()
    s = s.rstrip(":;,.").strip()
    return s


def _replace_clause(text: str, patterns: List[str], replacement: str) -> Tuple[str, bool]:
    """Try replacing the first matching regex pattern in `text` with `replacement`."""
    for pat in patterns:
        new_text, count = re.subn(pat, replacement, text, count=1, flags=re.IGNORECASE)
        if count > 0:
            return new_text, True
    return text, False


# Semantic replacement rules: target base regex patterns
_ROOF_BASE_PATTERNS = [
    r"(?:mái\s+)?lợp\s+tôn\s+(?:xốp\s+)?chống\s+nóng",
    r"(?:mái\s+)?lợp\s+tôn\s+màu(?:\s+[^,;.()]+)?",
    r"(?:mái\s+)?lợp\s+tôn(?:\s+sóng|\s+mạ\s+màu|\s+liên\s+doanh)?",
    r"(?:mái\s+)?lợp\s+ngói(?:\s+\d+\s*v/\s*m[²2])?",
    r"(?:mái\s+)?lợp\s+fibro\s*x\.?m\.?",
    r"(?:mái\s+)?lợp\s+tranh(?:\s*,\s*lá)?",
    r"mái\s+bằng\s+btct",
]

_WALL_BASE_PATTERNS = [
    r"tường\s+(?:bao\s+che\s+|chịu\s+lực\s+)?xây\s+(?:bằng\s+)?gạch\s+[^,;.()]+",
    r"tường\s+xây\s+(?:táp\s*lô|taplo|đá)[^,;.()]*",
    r"xây\s+gạch\s+đặc\s+tường\s+\d+",
    r"thân\s+hàng\s+rào\s+xây\s+bằng\s+gạch\s+[^,;.()]+",
    r"thành\s+bể\s+xây\s+bằng\s+[^,;.()]+",
]

_FLOOR_BASE_PATTERNS = [
    r"nền\s+lát\s+gạch\s+[^,;.]+(?:\([^)]*\))?",
    r"nền\s+bê\s+tông\s+đá\s+dăm",
    r"nền\s+láng\s+(?:vữa\s+)?(?:xi\s+măng|xm)",
    r"nền\s+(?:bằng\s+)?đất(?:\s*,\s*gạch\s+đá)?",
]

_DOOR_BASE_PATTERNS = [
    r"cửa\s+đi\s*,\s*cửa\s+sổ\s+[^;.]+(?:\([^)]*\))?",
    r"cửa\s+(?:đi\s+|sổ\s+)?(?:gỗ\s+nhóm\s+[IVX\d\-\+,]+(?:\s+hoặc\s+[^,;.()]+)?|gỗ\s+dổi|gỗ\s+lim|kính\s+khung\s+gỗ|sắt\s+xếp\s+bọc\s+tôn|nhôm\s+kính[^,;.()]*|nhựa\s+upvc|kính\s+upvc)",
    r"cửa\s+tạm[^,;.()]*",
]


def _apply_semantic_replacement(base: str, phrase: str) -> Tuple[str, bool]:
    """
    Attempt to replace the contradicting specification clause inside `base` with `phrase`.
    Returns (updated_base, was_replaced).
    """
    p_clean = remove_accents(phrase).strip()

    # 1. ROOFING & PURLINS & ROOF SLAB (Mái lợp / Xà gồ / Sàn mái BTCT)
    if "khong do bt san mai" in p_clean or "khong do san mai" in p_clean:
        updated, ok = _replace_clause(base, [r"mái\s+bằng\s+btct", r"mái\s+btct", r"sàn\s+mái\s+btct"], "không đổ BT sàn mái")
        if ok:
            return updated, True

    if "xa go" in p_clean:
        updated, ok = _replace_clause(base, [r"(?:hệ\s+thống\s+)?xà\s+gồ\s+[^,;.()]+"], phrase)
        if ok:
            return updated, True

    if (
        p_clean.startswith(("lop ", "khong lop mai"))
        or any(k in p_clean for k in ["lop fibro", "lop ton", "lop ngoi", "lop tranh", "khong lop mai", "lop bat", "lop kinh", "mai bat", "tam nhua thong minh"])
    ):
        repl = re.sub(r"^lớp\s+(?=tấm\s+nhựa)", "lợp ", phrase, flags=re.IGNORECASE).strip()
        if "khong lop mai" in p_clean:
            repl = "không lợp mái"
        elif "lop fibro" in p_clean:
            repl = "lợp Fibro XM"
        elif "ton nhua lay sang" in p_clean:
            repl = "lợp tôn nhựa lấy sáng"
        elif "ton xop" in p_clean:
            repl = "lợp tôn xốp cách nhiệt"
        elif "chong nong" in p_clean or "chong nong" in remove_accents(phrase.replace("nống", "nóng")):
            repl = "lợp tôn chống nóng"
        elif "lop ngoi" in p_clean:
            m_ngoi = re.search(r"lợp\s+ngói(?:\s+\d+\s*v/\s*m[²2])?", phrase, flags=re.IGNORECASE)
            repl = m_ngoi.group(0) if m_ngoi else "lợp ngói"
        elif "lop tranh" in p_clean:
            repl = "lợp tranh"
        elif "lop ton" in p_clean and len(p_clean) <= 18:
            repl = "lợp tôn"
        updated, ok = _replace_clause(base, _ROOF_BASE_PATTERNS + [r"lợp\s+tôn\s+màu", r"mái\s+lợp\s+[^,;.()]+"], repl)
        if ok:
            return updated, True

    # 2. WALLS (Tường xây / Xây táp lô / Gạch không nung / Đá quả / Thành bể / Bao che)
    if any(k in p_clean for k in ["tuong xay", "tuong gach", "xay tap lo", "xay taplo", "xay gach khong nung", "xay da qua", "thanh be xay", "thanh be do", "khong co bao che"]):
        if "khong co bao che" in p_clean:
            updated, ok = _replace_clause(base, [r"tường\s+bao\s+che[^,;.()]*", r"bao\s+che\s+xung\s+quanh[^,;.()]*"], "không có bao che")
            if ok:
                return updated, True
        else:
            repl_wall = phrase
            if p_clean.startswith("xay "):
                repl_wall = f"tường {phrase}"
            updated, ok = _replace_clause(base, _WALL_BASE_PATTERNS, repl_wall)
            if ok:
                return updated, True

    # 3. FLOORING (Nền / Không láng nền / Không lát nền / Nền đổ bê tông / Nền đánh granito)
    if any(k in p_clean for k in ["nen lat", "nen be tong", "nen do be tong", "nen danh granito", "nen lang", "nen dat", "nen bang dat", "khong lat nen", "khong lang nen"]):
        updated, ok = _replace_clause(base, _FLOOR_BASE_PATTERNS, phrase)
        if ok:
            return updated, True

    # 4. SURFACE FINISH (Trát / Quét vôi ve / Sơn)
    if "khong trat" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"trát\s+2\s+mặt[^,;.()]*", r"trát\s+(?:vữa\s+xi\s+măng|trong\s+ngoài)[^,;.()]*", r"trát\s+hoàn\s+thiện", r"tường\s+sơn"],
            "tường không trát" if "tường sơn" in base.lower() else "không trát",
        )
        if ok:
            return updated, True
    if "tuong quet voi ve" in p_clean:
        updated, ok = _replace_clause(base, [r"tường\s+sơn"], "tường quét vôi ve")
        if ok:
            return updated, True
    if "khong quet voi" in p_clean:
        updated, ok = _replace_clause(base, [r"quét\s+vôi\s+ve[^,;.()]*"], "không quét vôi ve")
        if ok:
            return updated, True
    if "khong son pu" in p_clean or "chi son phu" in p_clean:
        updated, ok = _replace_clause(base, [r"sơn\s+pu"], "chỉ sơn phủ" if "chi son phu" in p_clean else "không sơn PU")
        if ok:
            return updated, True
    if "khong son" in p_clean or "khong quet son" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"tường\s+sơn", r"(?:quét\s+)?sơn\s+(?:\d+\s+nước|1\s+lớp[^,;.()]*|hoàn\s+thiện|nước)", r"quét\s+sơn"],
            "tường không sơn" if "tường sơn" in base.lower() else "không sơn",
        )
        if ok:
            return updated, True
    if any(k in p_clean for k in ["son tinh dien", "co son", "quet son"]):
        repl = "sơn tĩnh điện" if "tinh dien" in p_clean else "quét sơn"
        updated, ok = _replace_clause(base, [r"chưa\s+phun\s+sơn", r"quét\s+vôi\s+ve"], repl)
        if ok:
            return updated, True

    # 4.5. WOOD GRADE SUBSTITUTION (must run before generic DOORS so 'Khuôn cửa gỗ nhóm IV-V' isn't hijacked)
    m_wood_grp = re.search(r"(gỗ\s+nhóm\s+[IVX\d]+(?:\s*[-–,+]\s*[IVX\d]+)?)", phrase, flags=re.IGNORECASE)
    if m_wood_grp and any(k in p_clean for k in ["lay don gia", "lay gia tuong ung"]):
        updated, ok = _replace_clause(base, [r"gỗ\s+dổi", r"gỗ\s+lim"], m_wood_grp.group(1))
        if ok:
            return updated, True
    if "khuon cua dinh huong" in p_clean:
        updated, ok = _replace_clause(base, [r"gỗ\s+lim"], "gỗ đinh hương")
        if ok:
            return updated, True
    if "khuon cua sen" in p_clean:
        updated, ok = _replace_clause(base, [r"gỗ\s+lim"], "gỗ sến, táu, kiền kiền, dổi")
        if ok:
            return updated, True

    # 5. DOORS (Cửa)
    if any(k in p_clean for k in ["cua go", "cua nhom", "cua kinh", "cua lap ban", "cua sat xep", "khong co cua"]):
        updated, ok = _replace_clause(base, _DOOR_BASE_PATTERNS, phrase)
        if ok:
            return updated, True

    # 6. STAIRS (Cầu thang)
    if "cau thang" in p_clean and "xay tho" in p_clean:
        updated, ok = _replace_clause(base, [r"cầu\s+thang\s+[^;.]+"], "cầu thang xây thô (chưa có tay vịn, trụ và ốp bậc cấp)")
        if ok:
            return updated, True

    # 7. FOUNDATION & COLUMNS (Móng / Trụ / Cột)
    if "khong co mong" in p_clean or p_clean.startswith("mong nha "):
        updated, ok = _replace_clause(base, [r"móng\s+[^,;.()]+"], "không có móng" if "khong co mong" in p_clean else phrase)
        if ok:
            return updated, True
    if "khong do tru" in p_clean:
        updated, ok = _replace_clause(base, [r"trụ\s+btct"], "không đổ trụ, tường chịu lực")
        if ok:
            return updated, True
    if "khong co giang btct" in p_clean:
        updated, ok = _replace_clause(base, [r"giằng\s+móng\s+(?:bê\s+tông\s+cốt\s+thép|btct)\s*,\s*trụ\s+btct"], "không có giằng BTCT, trụ BTCT")
        if ok:
            return updated, True
    if "cot bang btct" in p_clean or "cot btct duc san" in p_clean:
        updated, ok = _replace_clause(base, [r"cột\s+(?:gỗ|bằng\s+gỗ|thép)[^,;.()]*"], "cột BTCT đúc sẵn")
        if ok:
            return updated, True

    # 8. UTILITIES (Điện / Nước / Vệ sinh khép kín — including combined 'hệ thống điện, nước, vệ sinh khép kín')
    if "khong co he thong dien" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"hệ\s+thống\s+điện\s*,\s*nước", r"(?:có\s+)?hệ\s+thống\s+điện(?:\s+chiếu\s+sáng)?"],
            "hệ thống nước, không có hệ thống điện" if re.search(r"hệ\s+thống\s+điện\s*,\s*nước", base, re.I) else "không có hệ thống điện",
        )
        if ok:
            return updated, True
    if "khong co he thong cap nuoc" in p_clean or "khong co he thong nuoc" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"hệ\s+thống\s+điện\s*,\s*nước", r"(?:có\s+)?hệ\s+thống\s+(?:cấp\s+(?:thoát\s+)?)?nước"],
            "hệ thống điện, không có hệ thống cấp nước" if re.search(r"hệ\s+thống\s+điện\s*,\s*nước", base, re.I) else "không có hệ thống cấp nước",
        )
        if ok:
            return updated, True
    if "khong co ve sinh khep kin" in p_clean:
        updated, ok = _replace_clause(base, [r"(?:có\s+)?(?:khu\s+)?vệ\s+sinh\s+khép\s+kín"], "không có vệ sinh khép kín")
        if ok:
            return updated, True

    # 9. HEIGHT DELTA (Chiều cao tầng / hộc / cột cái)
    if "chieu cao" in p_clean:
        m_delta = re.search(r"(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*m\b", phrase, flags=re.IGNORECASE)
        if m_delta:
            sign = 1.0 if m_delta.group(1).lower() == "tăng" else -1.0
            delta_m = float(m_delta.group(2).replace(",", "."))
            m_base_h = re.search(r"(chiều\s+cao\s+(?:mỗi\s+tầng|hộc|cột\s+cái|nhà)?\s*)([0-9]+(?:[.,][0-9]+)?)\s*m", base, flags=re.IGNORECASE)
            if m_base_h:
                old_h = float(m_base_h.group(2).replace(",", "."))
                new_h = round(old_h + sign * delta_m, 2)
                if new_h > 0:
                    new_h_str = format_expression_number(new_h) + "m"
                    updated = base[:m_base_h.start()] + f"{m_base_h.group(1)}{new_h_str}" + base[m_base_h.end():]
                    return updated, True

    # 10. GLASS THICKNESS / TYPE (Kính cửa & vách nhôm PL4.1.11.*)
    if "su dung kinh" in p_clean:
        m_glass = re.search(r"(kính\s+[^,;.()]+)", phrase, flags=re.IGNORECASE)
        if m_glass:
            updated, ok = _replace_clause(
                base,
                [
                    r"kính\s+(?:trắng|thường|an\s+toàn|cường\s+lực)\s+[^,;.()]+",
                    r"kính\s+\d+(?:[.,]\d+)?\s*(?:ly|mm)",
                ],
                m_glass.group(1).strip(),
            )
            if ok:
                return updated, True

    # 11. CEMENT MONUMENT / TOMB WITHOUT CERAMIC (PL5.2.3.*)
    if "khong gan su" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"kết\s+hợp\s+gắn\s+sứ(?:\s*,\s*thủy\s+tinh\s+màu)?[^;.():]*"],
            "không gắn sứ, thủy tinh màu",
        )
        if ok:
            return updated, True

    # 12. CONCRETE WELL RINGS / PIPES (PL3.17.*)
    if "ong bi ket cau bang vo so" in p_clean or "ong cong be tong co cot thep" in p_clean:
        repl_pipe = "kết cấu bằng vỏ sò và vôi" if "vo so" in p_clean else "bê tông có cốt thép"
        updated, ok = _replace_clause(base, [r"bt\s+mác\s+\d+\s+không\s+cốt\s+thép", r"bê\s+tông\s+không\s+cốt\s+thép"], repl_pipe)
        if ok:
            return updated, True

    return base, False


def synthesize_combined_item_name(
    cat_item: Optional[Dict[str, Any]],
    base_name: str,
    adjustments: List[Any],
    raw_item: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Synthesize a clean combined item description for Pricing Mode 1.
    Semantically replaces contradicting clauses (roofing, walls, floor, plaster/paint,
    doors, foundation, utilities) in place instead of appending contradictory notes.
    """
    base = ""
    if isinstance(cat_item, dict) and cat_item.get("name"):
        base = str(cat_item["name"]).strip()
    elif base_name:
        base = str(base_name).strip()
    if not base:
        return ""

    if not adjustments:
        return base

    result = base
    extra_phrases: List[str] = []
    seen = set()

    for adj in adjustments:
        a_name = adj.get("name", "") if isinstance(adj, dict) else getattr(adj, "name", "")
        phrase = _clean_adj_phrase(a_name)
        if not phrase:
            continue
        p_key = remove_accents(phrase)
        if p_key in seen:
            continue
        seen.add(p_key)

        updated, replaced = _apply_semantic_replacement(result, phrase)
        if replaced:
            result = updated
            continue

        if len(p_key) >= 12 and p_key in remove_accents(result):
            continue
        extra_phrases.append(phrase)

    # Clean up double spaces or stray punctuation after replacements
    result = re.sub(r"\s{2,}", " ", result).strip()

    if not extra_phrases:
        return result

    had_period = result.endswith(".")
    clean_result = result.rstrip(".; ").strip()
    joined = f"{clean_result}; {'; '.join(extra_phrases)}"
    return f"{joined}." if had_period else joined
