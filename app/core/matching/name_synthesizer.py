"""Combined item name synthesizer for Pricing Mode 1."""
import re
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import format_expression_number
from data.catalog_repo import remove_accents


def _strip_pricing_instructions(s: str) -> str:
    """Remove trailing pricing/coefficient/percentage instructions like '(K = 0,5)', '(giảm 20%)', 'thì nhân hệ số...'."""
    out = s
    # Trailing parenthetical pricing notes: (K = 0,8), (giảm 20%), (giảm 3% đơn giá cho mỗi 1cm tăng), (85% đơn giá...)
    out = re.sub(
        r"\s*\(\s*(?:k\s*=\s*[0-9.,]+|(?:giảm|tăng)\s+[0-9.,]+\s*%[^)]*|[0-9.,]+\s*%\s*đơn\s+giá[^)]*)\s*\)",
        "",
        out,
        flags=re.IGNORECASE,
    )
    # Trailing clause starting with 'thì điều chỉnh/nhân/áp dụng/lấy đơn giá...' or ', điều chỉnh hệ số K = ...'
    out = re.sub(
        r"(?:,|\s+thì)?\s+(?:được\s+)?(?:điều\s+chỉnh|áp\s+dụng|nhân)\s+(?:đơn\s+giá\s+tương\s+ứng\s+với\s+)?(?:hệ\s+số(?:\s+điều\s+chỉnh|\s+tương\s+ứng)?\s*)?k\s*=\s*[0-9.,]+.*$",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\s+nhân\s+hệ\s+số(?:\s+tương\s+ứng)?\s*(?:k\s*=\s*)?[0-9.,]+.*$",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\s+thì\s+(?:tăng|giảm)\s+[0-9.,]+\s*%.*$",
        "",
        out,
        flags=re.IGNORECASE,
    )
    return out.strip(" ,;:.").strip()


def _clean_adj_phrase(name: str) -> str:
    """Turn an adjustment sentence into a concise descriptive phrase for Mode 1 name synthesis."""
    s = re.sub(r"^[\s\-\–\—\•\*\+]+", "", str(name or "")).strip()
    s = re.sub(r"^(?:nếu|trường\s+hợp|trường(?=\s+chiều\s+cao)|đối\s+với|khi)\s+", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"\s*:\s*(?:tăng|giảm|điều\s+chỉnh|nhân\s+hệ\s+số).*$", "", s, flags=re.IGNORECASE).strip()
    s = s.rstrip(":;,.").strip()
    return s


def _shorten_verbose_phrase(phrase: str, notes: str = "", price: float = 0.0) -> str:
    """Shorten verbose catalog adjustment sentences into concise technical labels."""
    p_clean = remove_accents(phrase).strip()
    notes_str = str(notes or "").strip()

    # 1. Khoảng hở (cổng / hàng rào sắt) -> "khoảng hở X cm" / "khoảng hở tăng X cm" / "khoảng hở tăng 10-15cm"
    if "khoang ho" in p_clean:
        m_exact = re.search(r"khoảng\s+hở\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*cm\b", notes_str, flags=re.IGNORECASE)
        if m_exact:
            return f"khoảng hở {m_exact.group(1)}cm"
        m_delta = re.search(r"\(\s*(?:tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*cm\s*\)", phrase, flags=re.IGNORECASE)
        if not m_delta:
            m_delta = re.search(r"\[\s*(?:tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*cm\b", phrase, flags=re.IGNORECASE)
        if m_delta:
            return f"khoảng hở tăng {m_delta.group(1)}cm"
        if re.search(r"trên\s+10\s*cm\s+đến\s+15\s*cm", phrase, flags=re.IGNORECASE):
            return "khoảng hở tăng 10-15cm"
        if re.search(r"trên\s+15\s*cm", phrase, flags=re.IGNORECASE):
            return "khoảng hở tăng >15cm"
        return _strip_pricing_instructions(phrase)

    # 2. Chiều cao (tầng / nhà / hộc / chái / cột cái / chuồng trại / hàng rào)
    if "chieu cao" in p_clean:
        m_notes_h = re.search(
            r"(?:chiều\s+cao(?:\s+(?:mỗi\s+tầng|tầng|hộc|cột\s+cái|nhà|chái|chuồng\s+trại|hàng\s+rào))?|cao(?:\s+hộc)?|h\s*=)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m\b",
            notes_str,
            flags=re.IGNORECASE,
        )
        m_label = re.search(
            r"(chiều\s+cao(?:\s+(?:mỗi\s+tầng|tầng\s+nhà|hộc|cột\s+cái|nhà|chái|chuồng\s+trại|hàng\s+rào))?)",
            phrase,
            flags=re.IGNORECASE,
        )
        h_label = m_label.group(1).strip() if m_label else "chiều cao"
        if m_notes_h:
            return f"{h_label} {m_notes_h.group(1)}m"
        m_delta = re.search(r"\[\s*(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*m\b", phrase, flags=re.IGNORECASE)
        if not m_delta:
            m_delta = re.search(r"(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*m\s*\(\s*\d", phrase, flags=re.IGNORECASE)
        if m_delta:
            return f"{h_label} {m_delta.group(1).lower()} {m_delta.group(2)}m"
        if "duoi 1,5m" in p_clean or "duoi 1.5m" in p_clean:
            return "chiều cao hàng rào <1,5m"
        if "khac voi muc quy dinh" in p_clean or "chiet tinh" in p_clean:
            dir_w = "giảm" if price < 0 else "tăng"
            return f"{h_label} {dir_w} 0,1m"
        return _strip_pricing_instructions(phrase)

    # 3. Đường kính cột cái / cạnh cột cái
    if "duong kinh cot cai" in p_clean or "canh cot cai" in p_clean:
        m_notes_d = re.search(
            r"(?:đường\s+kính(?:\s+cột(?:\s+cái)?)?|đk(?:\s+cột)?|d\s*=|cạnh\s+cột(?:\s+cái)?)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\b",
            notes_str,
            flags=re.IGNORECASE,
        )
        if m_notes_d:
            val_str = m_notes_d.group(1)
            unit_str = m_notes_d.group(2).lower()
            if unit_str == "m":
                cm_val = round(float(val_str.replace(",", ".")) * 100, 2)
                return f"đường kính cột cái {format_expression_number(cm_val)}cm"
            return f"đường kính cột cái {val_str}cm"
        m_delta = re.search(r"\[\s*(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\b", phrase, flags=re.IGNORECASE)
        if not m_delta:
            m_delta = re.search(r"(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\s*\(\s*\d", phrase, flags=re.IGNORECASE)
        if m_delta:
            d_dir = m_delta.group(1).lower()
            d_val = float(m_delta.group(2).replace(",", "."))
            d_unit = m_delta.group(3).lower()
            if d_unit == "m":
                d_val = round(d_val * 100, 2)
                d_unit = "cm"
            return f"đường kính cột cái {d_dir} {format_expression_number(d_val)}{d_unit}"
        dir_w = "giảm" if price < 0 else "tăng"
        return f"đường kính cột cái {dir_w} 1cm"

    # 4. Trần / Lambri / Ốp tường / Verbose pricing rules
    if "khong co khung xuong" in p_clean and ("dong truc tiep" in p_clean):
        return "đóng trực tiếp, không có khung xương"
    if "giat cap" in p_clean and "hoa van" in p_clean:
        return "có giật cấp, trang trí hoa văn"
    if "nha cot vuong" in p_clean and "cung chieu cao" in p_clean:
        return "cột vuông"
    if "nha su dung cot tron" in p_clean and "cung chieu cao" in p_clean:
        return "cột tròn"
    if "so day chang doc theo hang rao la" in p_clean:
        m_day = re.search(r"(\d+)\s*dây", phrase, flags=re.IGNORECASE)
        if m_day:
            return f"số dây chăng dọc {m_day.group(1)} dây"
    if "gian co do cao" in p_clean:
        m_h = re.search(r"([0-9.,]+\s*m\s*[><=≤≥]+\s*h(?:\s*[><=≤≥]+\s*[0-9.,]+\s*m)?)", phrase, flags=re.IGNORECASE)
        if m_h:
            return f"độ cao {m_h.group(1)}"
    if "nhieu hon mot khu ve sinh khep kin" in p_clean:
        return "có thêm khu vệ sinh khép kín"
    if p_clean.startswith("nha go khong xay bao"):
        return "nhà gỗ không xây bao"
    if "tiet dien cot thay doi" in p_clean:
        return "tiết diện cột thay đổi 1 cấp"
    if "ki-ot kinh doanh duoc xay lien ke" in p_clean:
        return "ki-ốt xây liền kề (tính riêng từng ốt)"
    if "do them via, se no bang btct" in p_clean:
        return "có đổ thêm via, sê nô bằng BTCT"
    if "than xay da hoc chit mach noi" in p_clean:
        return "thân xây đá hộc chít mạch nổi"
    if "tiet dien thep hop cua song va ma" in p_clean:
        return "tiết diện thép hộp song và mạ thay đổi 1 cấp"
    if "tiet dien long muong tang, giam 0,05m2" in p_clean:
        return "tiết diện lòng mương tăng/giảm 0,05m2"
    if "gieng khoan co do sau tren 25m" in p_clean:
        if "cap 3" in p_clean or "da cuoi" in p_clean:
            return "giếng khoan sâu >25m (đất cấp 3-4, đá cuội)"
        return "giếng khoan sâu >25m (đất cấp 1-2)"
    if any(k in p_clean for k in ["lay don gia", "lay gia tuong ung"]):
        m_wood = re.search(r"((?:trụ\s+|khuôn\s+cửa\s+)?gỗ\s+nhóm\s+[IVX\d]+(?:\s*[-–,+]\s*[IVX\d]+)?)", phrase, flags=re.IGNORECASE)
        if m_wood:
            return m_wood.group(1).strip()

    # 5. General cleanup: strip (K = ...), (giảm ...%), 'thì nhân hệ số...'
    return _strip_pricing_instructions(phrase)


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
    r"xây\s+tường\s+gạch\s+[^,;.()]+",
    r"tường\s+xây\s+(?:táp\s*lô|taplo|đá)[^,;.()]*",
    r"bao\s+che\s+xây\s+(?:táp\s*lô|taplo|gạch|đá)[^,;.()]*",
    r"xây\s+gạch\s+đặc\s+tường\s+\d+",
    r"thân\s+hàng\s+rào\s+xây\s+(?:bằng\s+)?(?:gạch|táp\s*lô|taplo|đá)\s*[^,;.()]*",
    r"thành\s+bể\s+xây\s+bằng\s+[^,;.()]+",
    r"xây\s+gạch\s+chỉ\s+\d+",
]

_FLOOR_BASE_PATTERNS = [
    r"nền\s+lát\s+gạch\s+[^,;.]+(?:\([^)]*\))?",
    r"nền\s+(?:đổ\s+)?(?:bê\s+tông|bt)(?:\s+đá\s+dăm)?",
    r"nền\s+láng\s+(?:vữa\s+)?(?:xi\s+măng|xm)",
    r"nền\s+(?:bằng\s+)?đất(?:\s*,\s*gạch\s+đá)?",
]

_DOOR_BASE_PATTERNS = [
    r"cửa\s+đi\s*,\s*cửa\s+sổ\s+[^;.]+(?:\([^)]*\))?",
    r"cửa\s+(?:đi\s+|sổ\s+)?(?:gỗ\s+nhóm\s+[IVX\d\-\+,]+(?:\s+hoặc\s+[^,;.()]+)?|gỗ\s+dổi|gỗ\s+lim|kính\s+khung\s+gỗ|sắt\s+xếp\s+bọc\s+tôn|nhôm\s+kính[^,;.()]*|nhựa\s+upvc|kính\s+upvc)",
    r"cửa\s+tạm[^,;.()]*",
]


def _apply_semantic_replacement(
    base: str,
    phrase: str,
    notes: str = "",
    price: float = 0.0,
) -> Tuple[str, bool]:
    """
    Attempt to replace the contradicting specification clause inside `base` with `phrase`.
    Returns (updated_base, was_replaced).
    """
    p_clean = remove_accents(phrase).strip()
    notes_str = str(notes or "").strip()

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

    # 2. WALLS / FENCES / TANKS (Tường xây / Hàng rào xây gạch / Táp lô / Đá quả / Thành bể / Bao che)
    if (
        any(
            k in p_clean
            for k in [
                "tuong xay",
                "tuong gach",
                "xay tap lo",
                "xay taplo",
                "xay gach",
                "xay bang gach",
                "xay bang da",
                "xay da qua",
                "thanh be xay",
                "thanh be do",
                "khong co bao che",
            ]
        )
        and "khong dung quy cach" not in p_clean
        and "tinh gia tri" not in p_clean
    ):
        if "khong co bao che" in p_clean:
            updated, ok = _replace_clause(base, [r"tường\s+bao\s+che[^,;.()]*", r"bao\s+che\s+xung\s+quanh[^,;.()]*"], "không có bao che")
            if ok:
                return updated, True
        else:
            # Preserve subject prefix for fence body ('Thân hàng rào ...')
            fence_pat = r"(thân\s+hàng\s+rào\s+)xây\s+(?:bằng\s+)?(?:gạch|táp\s*lô|taplo|đá)[^,;.()]*"
            if re.search(fence_pat, base, flags=re.IGNORECASE):
                repl_fence = re.sub(r"^tường\s+", "", phrase, flags=re.IGNORECASE).strip()
                updated, count = re.subn(fence_pat, lambda m: f"{m.group(1)}{repl_fence}", base, count=1, flags=re.IGNORECASE)
                if count > 0:
                    return updated, True

            # Preserve 'Bể ...' phrasing when replacing 'xây gạch chỉ 220'
            if re.search(r"xây\s+gạch\s+chỉ\s+\d+", base, flags=re.IGNORECASE):
                repl_tank = _strip_pricing_instructions(re.sub(r"^thành\s+bể\s+", "", phrase, flags=re.IGNORECASE).strip())
                updated, ok = _replace_clause(base, [r"xây\s+gạch\s+chỉ\s+\d+"], repl_tank)
                if ok:
                    return updated, True

            repl_wall = _strip_pricing_instructions(phrase)
            if p_clean.startswith("xay "):
                repl_wall = f"tường {repl_wall}"
            updated, ok = _replace_clause(base, _WALL_BASE_PATTERNS, repl_wall)
            if ok:
                return updated, True

    # 2.5. FENCE PILLARS (Bổ trụ gạch 350 replacing bổ trụ 220)
    if "bo tru" in p_clean:
        updated, ok = _replace_clause(base, [r"bổ\s+trụ\s+(?:gạch\s+)?\d+"], phrase)
        if ok:
            return updated, True

    # 3. FLOORING (Nền / Không láng nền / Không lát nền / Nền đổ bê tông / Nền đánh granito)
    if any(k in p_clean for k in ["nen lat", "nen be tong", "nen do be tong", "nen danh granito", "nen lang", "nen dat", "nen bang dat", "khong lat nen", "khong lang nen"]):
        updated, ok = _replace_clause(base, _FLOOR_BASE_PATTERNS, phrase)
        if ok:
            return updated, True

    # 4. SURFACE FINISH (Trát / Quét vôi ve / Sơn)
    if "khong trat" in p_clean:
        if "tường sơn" in base.lower():
            trat_repl = "tường không trát"
        elif "khong trat 1 mat" in p_clean:
            trat_repl = "không trát 1 mặt"
        elif "khong trat 2 mat" in p_clean:
            trat_repl = "không trát 2 mặt"
        else:
            trat_repl = "không trát"
        updated, ok = _replace_clause(
            base,
            [
                r"trát\s+2\s+mặt[^,;.()]*?(?=\s*[,;.()]|$)",
                r"tường\s+trát\s+(?:vữa\s+)?xi\s+măng[^,;.()]*?(?=\s*[,;.()]|$)",
                r"trát\s+(?:vữa\s+(?:xi\s+măng|xm)|trong\s+ngoài)[^,;.()]*?(?=\s*[,;.()]|$)",
                r"trát\s+hoàn\s+thiện",
                r"tường\s+sơn",
            ],
            "tường không trát" if ("tường sơn" in base.lower() or "tường trát" in base.lower()) else trat_repl,
        )
        if ok:
            return updated, True
    if any(k in p_clean for k in ["quet voi ve", "quet son"]) and re.search(
        r"\(chưa\s+tính\s+quét\s+vôi\s+ve\s+hoặc\s+sơn\)", base, flags=re.IGNORECASE
    ):
        updated, ok = _replace_clause(
            base,
            [r"\s*\(chưa\s+tính\s+quét\s+vôi\s+ve\s+hoặc\s+sơn\)"],
            f", {phrase}",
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

    # 5. DOORS (Cửa) — skip wood-grade formula notes like 'lấy đơn giá cửa gỗ dổi...'
    if (
        any(k in p_clean for k in ["cua go", "cua nhom", "cua kinh", "cua lap ban", "cua sat xep", "khong co cua"])
        and "lay don gia" not in p_clean
    ):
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

    # 9. HEIGHT DELTA (Chiều cao tầng / hộc / cột cái / nhà / chái / hàng rào)
    if "chieu cao" in p_clean:
        if "duoi 1,5m" in p_clean or "duoi 1.5m" in p_clean:
            updated, ok = _replace_clause(
                base,
                [r"chiều\s+cao\s+hàng\s+rào\s*[≥>=]\s*1[.,]5\s*m"],
                "chiều cao hàng rào <1,5m",
            )
            if ok:
                return updated, True

        m_base_h = re.search(
            r"((?:chiều\s+cao\s+(?:mỗi\s+tầng|hộc|cột\s+cái|nhà|chái|chuồng\s+trại)?|cao\s+hộc|cao)\s+)([0-9]+(?:[.,][0-9]+)?)\s*m\b",
            base,
            flags=re.IGNORECASE,
        )
        if m_base_h:
            # 9a. Exact height explicitly given in notes
            m_notes_h = re.search(
                r"(?:chiều\s+cao(?:\s+(?:mỗi\s+tầng|tầng|hộc|cột\s+cái|nhà|chái|chuồng\s+trại))?|cao(?:\s+hộc)?|h\s*=)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m\b",
                notes_str,
                flags=re.IGNORECASE,
            )
            if m_notes_h:
                new_h = float(m_notes_h.group(1).replace(",", "."))
                if new_h > 0:
                    new_h_str = format_expression_number(new_h) + "m"
                    updated = base[:m_base_h.start()] + f"{m_base_h.group(1)}{new_h_str}" + base[m_base_h.end():]
                    return updated, True

            # 9b. Explicit step delta in brackets/parens (avoid matching generic 'tăng hoặc giảm 0,1m')
            m_delta = re.search(r"\[\s*(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*m\b", phrase, flags=re.IGNORECASE)
            if not m_delta:
                m_delta = re.search(r"(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*m\s*\(\s*\d", phrase, flags=re.IGNORECASE)
            if m_delta:
                sign = 1.0 if m_delta.group(1).lower() == "tăng" else -1.0
                delta_m = float(m_delta.group(2).replace(",", "."))
                old_h = float(m_base_h.group(2).replace(",", "."))
                new_h = round(old_h + sign * delta_m, 2)
                if new_h > 0:
                    new_h_str = format_expression_number(new_h) + "m"
                    updated = base[:m_base_h.start()] + f"{m_base_h.group(1)}{new_h_str}" + base[m_base_h.end():]
                    return updated, True

    # 9.5. COLUMN DIAMETER / SHAPE (Đường kính cột cái / Cột tròn - cột vuông)
    if "duong kinh cot cai" in p_clean or "canh cot cai" in p_clean:
        m_base_d = re.search(
            r"(đường\s+kính\s+cột\s+cái\s+)([0-9]+(?:[.,][0-9]+)?)\s*cm\b",
            base,
            flags=re.IGNORECASE,
        )
        if m_base_d:
            m_notes_d = re.search(
                r"(?:đường\s+kính(?:\s+cột(?:\s+cái)?)?|đk(?:\s+cột)?|d\s*=|cạnh\s+cột(?:\s+cái)?)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\b",
                notes_str,
                flags=re.IGNORECASE,
            )
            if m_notes_d:
                new_d = float(m_notes_d.group(1).replace(",", "."))
                if m_notes_d.group(2).lower() == "m":
                    new_d = round(new_d * 100, 2)
                if new_d > 0:
                    updated = base[:m_base_d.start()] + f"{m_base_d.group(1)}{format_expression_number(new_d)}cm" + base[m_base_d.end():]
                    return updated, True

            m_delta = re.search(r"\[\s*(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\b", phrase, flags=re.IGNORECASE)
            if not m_delta:
                m_delta = re.search(r"(tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*(cm|m)\s*\(\s*\d", phrase, flags=re.IGNORECASE)
            if m_delta:
                sign = 1.0 if m_delta.group(1).lower() == "tăng" else -1.0
                d_val = float(m_delta.group(2).replace(",", "."))
                if m_delta.group(3).lower() == "m":
                    d_val = round(d_val * 100, 2)
                old_d = float(m_base_d.group(2).replace(",", "."))
                new_d = round(old_d + sign * d_val, 2)
                if new_d > 0:
                    updated = base[:m_base_d.start()] + f"{m_base_d.group(1)}{format_expression_number(new_d)}cm" + base[m_base_d.end():]
                    return updated, True

    if "nha su dung cot tron" in p_clean and re.search(r"\(cột\s+vuông\)", base, flags=re.IGNORECASE):
        updated, ok = _replace_clause(base, [r"\(cột\s+vuông\)"], "(cột tròn)")
        if ok:
            return updated, True

    # 9.6. GAP / POST SPACING / BARBED WIRE / MESH / TANK VOLUME
    if "khoang ho" in p_clean:
        m_song = re.search(
            r"khoảng\s+cách\s+giữa\s+các\s+song\s*[≤<=]\s*([0-9]+(?:[.,][0-9]+)?)\s*cm",
            base,
            flags=re.IGNORECASE,
        )
        if m_song:
            base_gap = float(m_song.group(1).replace(",", "."))
            m_exact = re.search(r"khoảng\s+hở\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*cm\b", notes_str, flags=re.IGNORECASE)
            if m_exact:
                repl_gap = f"khoảng hở {m_exact.group(1)}cm"
            else:
                m_delta = re.search(r"\(\s*(?:tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*cm\s*\)", phrase, flags=re.IGNORECASE)
                if not m_delta:
                    m_delta = re.search(r"\[\s*(?:tăng|giảm)\s+([0-9]+(?:[.,][0-9]+)?)\s*cm\b", phrase, flags=re.IGNORECASE)
                if m_delta:
                    actual_gap = round(base_gap + float(m_delta.group(1).replace(",", ".")), 2)
                    repl_gap = f"khoảng hở {format_expression_number(actual_gap)}cm"
                else:
                    repl_gap = _shorten_verbose_phrase(phrase, notes=notes_str, price=price)
            updated = base[:m_song.start()] + repl_gap + base[m_song.end():]
            return updated, True

    if "khoang cach coc" in p_clean:
        short_kc = _strip_pricing_instructions(phrase)
        updated, ok = _replace_clause(base, [r"khoảng\s+cách\s+cọc\s*<\s*4\s*m"], short_kc)
        if ok:
            return updated, True

    if "so day chang doc theo hang rao la" in p_clean:
        m_day = re.search(r"(\d+)\s*dây", phrase, flags=re.IGNORECASE)
        if m_day:
            updated, ok = _replace_clause(
                base,
                [r"số\s+dây\s+thép\s+gai\s+chăng\s+dọc\s+theo\s+hàng\s+rào\s*[≥>=]\s*\d+\s*dây"],
                f"số dây chăng dọc {m_day.group(1)} dây",
            )
            if ok:
                return updated, True

    if "co dan o" in p_clean:
        short_mesh = _strip_pricing_instructions(re.sub(r"^có\s+", "", phrase, flags=re.IGNORECASE).strip())
        updated, ok = _replace_clause(base, [r"\(không\s+đan\s+ô\)"], f"({short_mesh})")
        if ok:
            return updated, True

    if p_clean.startswith("the tich "):
        short_vol = _strip_pricing_instructions(phrase)
        updated, ok = _replace_clause(base, [r"thể\s+tích\s+[^,;.()]+"], short_vol)
        if ok:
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

    # 11. CEMENT MONUMENT / TOMB WITHOUT CERAMIC OR PAINTED (PL5.2.3.*)
    if "khong gan su" in p_clean:
        updated, ok = _replace_clause(
            base,
            [r"kết\s+hợp\s+gắn\s+sứ(?:\s*,\s*thủy\s+tinh\s+màu)?[^;.():]*"],
            "không gắn sứ, thủy tinh màu",
        )
        if ok:
            return updated, True
    if "son nhu" in p_clean and "gan su" in remove_accents(base):
        updated, ok = _replace_clause(
            base,
            [r"kết\s+hợp\s+gắn\s+sứ(?:\s*,\s*thủy\s+tinh\s+màu)?[^;.():]*"],
            "có sơn nhũ",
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
        a_notes = adj.get("notes", "") if isinstance(adj, dict) else getattr(adj, "notes", "")
        a_price = adj.get("price", 0.0) if isinstance(adj, dict) else getattr(adj, "price", 0.0)
        try:
            a_price_num = float(a_price or 0.0)
        except (TypeError, ValueError):
            a_price_num = 0.0

        phrase = _clean_adj_phrase(a_name)
        if not phrase:
            continue
        p_key = remove_accents(phrase)
        if p_key in seen:
            continue
        seen.add(p_key)

        updated, replaced = _apply_semantic_replacement(result, phrase, notes=a_notes, price=a_price_num)
        if replaced:
            result = updated
            continue

        concise = _shorten_verbose_phrase(phrase, notes=a_notes, price=a_price_num)
        if not concise:
            continue
        c_key = remove_accents(concise)
        if len(c_key) >= 10 and c_key in remove_accents(result):
            continue
        if c_key not in seen or c_key == p_key:
            extra_phrases.append(concise)

    # Clean up double spaces or stray punctuation after replacements
    result = re.sub(r"\s{2,}", " ", result).strip()

    if not extra_phrases:
        return result

    had_period = result.endswith(".")
    clean_result = result.rstrip(".; ").strip()
    joined = f"{clean_result}; {'; '.join(extra_phrases)}"
    return f"{joined}." if had_period else joined
