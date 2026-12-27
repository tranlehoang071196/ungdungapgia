"""Domain classification & catalog item routing for the 2026 unit price catalog."""
import re
from typing import Any, Dict, Optional, Tuple

from core.matching.post_processors import (
    _parse_ceramic_tile_area_m2,
    is_stone_dug_well,
    is_uncatalogued_loose_item,
    pick_closest_frame_code,
    sanitize_ai_code,
)
from data.catalog_repo import CatalogRepository, remove_accents


def is_land_item(ten_clean: str, combined_clean: str) -> bool:
    """Detect Section I Land items so they are never mispriced as construction."""
    if not ten_clean:
        return False
    if any(
        ex in ten_clean
        for ex in [
            "nen dat", "dao dat", "dap dat", "dat cap", "mo dat", "gieng dat",
            "gach dat", "san lap", "chiu luc", "nha ", "tum ", "chuong ",
            "hang rao", "mai che", "cong trinh", "be nuoc", "be phot",
        ]
    ):
        return False
    return bool(
        re.search(r"^(?:dat\s+o|dat\s+trong|dat\s+nong\s+nghiep|dat\s+vuon|dat\s+lua|dat\s+tho\s+cu|dat\s+lam\s+nghiep|dat\s+chuyen\s+dung)\b", ten_clean)
        or re.search(r"\b(?:odt|ont|cln|hnk|bhk|rsx|rph|nts)\b", ten_clean)
        or (re.search(r"\bluc\b", ten_clean) and "dat" in ten_clean)
        or bool(re.search(r"\b(?:so\s+thua|thua\s+dat|thua\s+\d+)\b", ten_clean) and re.search(r"\b(?:to\s+bd|to\s+ban\s+do|so\s+to|to\s+\d+)\b", ten_clean))
    )


def detect_appendix_hint(title_clean: str, combined_clean: str) -> Optional[str]:
    """Classify primarily by the item's subject/title so interior spec words don't hijack the appendix."""
    head = title_clean or combined_clean
    if any(k in head for k in ["nha khung thep", "chuong trai", "chuong lon", "chuong heo", "chuong bo", "chuong trau", "chuong ga", "chuong vit", "chuong de", "chuong huou", "chuong chim", "chan nuoi", "nha cong nghiep", "nha kho", "nha xuong", "ki ot", "ki-ot", "ot kinh doanh", "quan ban hang", "quan tam", "san xuat"]):
        return "PL2"
    if any(k in head for k in ["nha o", "biet thu", "nha 1 tang", "nha 2 tang", "nha 3 tang", "nha 4 tang", "nha tu 3 den 4", "nha cap 4", "nha khung go", "nha go", "nha xay bao", "nha tam", "nha phu", "cong trinh lien ke", "cong trinh phu tro", "tum cau thang", "tum cho cau thang", "tum "]):
        if not any(k in head for k in ["nha ve sinh", "nha tam,", "nha tam nha tieu", "ve sinh doc lap"]):
            return "PL1"
    if (
        re.search(r"\b(?:mo\s+xay|mo\s+dat|mo\s+lap\s+ghep|lang\s+mo|quach|ban\s+tho|cot\s+thien\s+dai|hung\s+tang|cat\s+boc|hai\s+cot|bia\s+mo|nha\s+bia|cuon\s+thu)\b", head)
        or (re.search(r"\bmo\b", head) and not any(k in head for k in ["mo quay", "mo truot", "mo hat", "cua ", "canh cua"]))
    ):
        return "PL5"
    if any(k in head for k in ["san be tong", "san lang", "san gach", "san xi mang", "san nen", "nen lang", "nen be tong", "nen bt"]):
        return None
    if (
        any(k in head for k in ["ve sinh", "nha tam", "nha bep", "mai che", "diem mai", "bao che ton", "hang rao", "tuong rao", "mong hang rao", "cot cong", "tru cong", "canh cong", "be nuoc", "be phot", "tu hoai", "biogas", "gieng dao", "gieng khoan", "mat duong", "muong", "ranh", "cong thoat", "ong bi", "ong nuoc", "gian bau", "gian muop", "tram bien ap", "cot dien", "san lap", "dap dat", "dao dat", "mang ton", "thao lap dieu hoa", "dieu hoa", "xi bet", "xi xom", "chau rua", "lavabo", "lavobo", "chau tieu", "thuyen tam", "bon tam", "voi sen", "voi rua", "binh nong lanh", "guong soi", "quat hut", "den suoi", "bon chua nuoc", "ho tro di doi", "di chuyen"])
        or re.search(r"\bcong\b", head)
    ):
        return "PL3"
    if any(k in head for k in ["giang mong", "dam giang", "bao che", "khoi xay", "khung ngoai", "khuon ngoai", "khuon cua", "canh cua", "cua di", "cua so", "song cua", "nep cua", "cua cuon", "cua xep", "lan can", "cau thang", "bac tam cap", "ban bep", "tu bep", "tu duoi", "gac xep", "tru go", "tran go", "tran thach cao", "tran nhua", "tran ton", "san go", "phao nep", "lambri", "op gach", "lat gach", "lat nen", "op chan tuong", "op da", "lat da", "son tuong", "quet voi", "trat tuong", "mai ngoi", "mai ton", "xay gach", "be tong", "vach ngan", "vach kinh"]):
        return "PL4"
    if re.search(
        r"\b(?:cay|buoi|cam|chanh|quyt|xoai|nhan|vai|mit|chuoi|oi|tao|khe|na|dao|man|keo|bach\s+dan|phi\s+lao|xoan|lua|ngo|mia|rau|tom|ca|thuy\s+san|hoa\s+mau|loc\s+vung|du\s+du|hong\s+xiem|tre)\b",
        head,
    ):
        if not any(b in head for b in ["nha ", "tuong ", "san ", "nen ", "chuong ", "hang rao", "cua ", "tran ", "gieng ", "be ", "mo ", "mai che", "bao che", "quan ", "khoi xay", "lan can", "gac xep", "tru go", "cau thang", "ban bep", "vach ", "op ", "lat ", "cot ", "mong "]):
            return "PL02"
    return None


def find_best_catalog_item(
    repo: CatalogRepository,
    raw_item: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], float, str]:
    ten = str(raw_item.get("ten_tai_san") or raw_item.get("name") or "").strip()
    qc = str(raw_item.get("quy_cach_kich_thuoc") or raw_item.get("quy_cach") or "").strip()
    gc = str(raw_item.get("ghi_chu") or raw_item.get("notes") or "").strip()
    dvt = str(raw_item.get("dvt") or raw_item.get("unit") or "").strip()
    code_in = str(raw_item.get("code") or raw_item.get("ma_don_gia") or raw_item.get("ma_muc_chinh") or "").strip()

    combined = f"{ten} {qc} {gc}".strip()
    combined_clean = remove_accents(combined)
    title_clean = remove_accents(re.split(r"[:;]", ten)[0] if ten else "")

    # 1. Explicit PL code in input (sanitized via shared post-processor)
    if code_in:
        code_in = sanitize_ai_code(code_in, ten, qc)
        if code_in:
            hit = repo.get_item_by_code(code_in)
            if hit:
                return hit, 1.0, f"Khớp trực tiếp theo mã {hit['code']}"
    m_code = re.search(r"\b((?:PL|DC)\d+(?:\.\d+)*|PL02\.[IVX]+\.[\d._]+)\b", combined, flags=re.IGNORECASE)
    if m_code:
        hit = repo.get_item_by_code(m_code.group(1))
        if hit:
            return hit, 1.0, f"Khớp trực tiếp theo mã {hit['code']}"

    # 1.5. Exact catalog name match
    if ten:
        exact_hit = repo.get_item_by_name(ten)
        if exact_hit:
            return exact_hit, 0.99, f"Khớp chính xác tên chuẩn {exact_hit['code']}"

    if not combined_clean:
        return None, 0.0, "Không có mô tả tài sản"

    # 2. Domain classification & dedicated high-accuracy routers
    pl_hint = detect_appendix_hint(title_clean, combined_clean)

    # 2a. Nhà ở dân dụng (PL1)
    if pl_hint == "PL1":
        target_code = "PL1.4.1"
        if "biet thu" in combined_clean:
            target_code = "PL1.1"
        elif any(k in combined_clean for k in ["3 tang", "4 tang", "3 den 4"]):
            target_code = "PL1.2"
        elif "2 tang" in combined_clean:
            target_code = "PL1.3.2" if "tuong chiu luc" in combined_clean else "PL1.3.1"
        elif any(k in combined_clean for k in ["nha go", "khung go"]) and "nha xay bao" not in combined_clean:
            if any(k in combined_clean for k in ["nhom 5", "nhom 6", "nhom v", "nhom vi"]):
                target_code = "PL1.4.4.3"
            elif any(k in combined_clean for k in ["nhom 3", "nhom 4", "nhom iii", "nhom iv"]):
                target_code = "PL1.4.4.2"
            else:
                target_code = "PL1.4.4.1"
        elif "xay bao" in combined_clean and "khong xay bao" not in combined_clean:
            target_code = "PL1.4.3"
        elif "lien ke" in combined_clean:
            target_code = "PL1.4.5"
        elif any(k in combined_clean for k in ["nha tam", "nha phu", "tranh tre"]):
            target_code = "PL1.4.6"
        else:
            target_code = "PL1.4.2" if "tuong chiu luc" in combined_clean else "PL1.4.1"
        hit = repo.get_item_by_code(target_code)
        if hit:
            return hit, 0.92, f"Khớp nhóm Nhà ở ({hit['code']})"

    # 2b. Chuồng trại chăn nuôi (PL2.3.*)
    if any(k in combined_clean for k in ["chuong trai", "chuong lon", "chuong heo", "chuong bo", "chuong trau", "chuong ga", "chuong vit", "chuong de", "chuong huou", "chuong chim", "chan nuoi"]) and not any(k in combined_clean for k in ["chuong cua", "chuong dien"]):
        no_btct = re.sub(r"be\s+tong\s+cot\s+thep", "btct", combined_clean)
        target_code = "PL2.3.8"
        if "huou" in no_btct:
            target_code = "PL2.3.11"
        elif any(k in no_btct for k in ["chim", "bo cau"]):
            target_code = "PL2.3.10"
        elif any(k in no_btct for k in ["cot thep", "khung thep", "thep hop"]):
            target_code = "PL2.3.5"
        elif any(k in no_btct for k in ["giang mong", "giang btct", "tru btct"]) and any(k in no_btct for k in ["gach", "tuong xay", "tap lo", "taplo"]):
            target_code = "PL2.3.1"
        elif any(k in no_btct for k in ["nhom 2", "nhom 3", "nhom ii", "nhom iii"]):
            target_code = "PL2.3.3" if any(k in no_btct for k in ["mong da", "da hoc"]) else "PL2.3.6"
        elif any(k in no_btct for k in ["nhom 4", "nhom 5", "nhom iv", "nhom v"]):
            target_code = "PL2.3.4" if any(k in no_btct for k in ["mong da", "da hoc"]) else "PL2.3.7"
        elif any(k in no_btct for k in ["mong da", "da hoc"]) and any(k in no_btct for k in ["tuong xay", "xay gach", "tap lo", "taplo"]):
            target_code = "PL2.3.2"
        elif any(k in no_btct for k in ["cot bang go", "cot go", "tre"]) and "btct" not in no_btct:
            target_code = "PL2.3.9"
        hit = repo.get_item_by_code(target_code)
        if hit:
            return hit, 0.9, f"Khớp nhóm Chuồng trại chăn nuôi ({hit['code']})"

    # 2c. Giếng khoan theo cấp đất (PL3.13.2.1..4)
    if "gieng khoan" in combined_clean:
        cap = "1"
        m_cap = re.search(r"cap\s*([1-4])", combined_clean)
        if m_cap:
            cap = m_cap.group(1)
        hit = repo.get_item_by_code(f"PL3.13.2.{cap}")
        if hit:
            return hit, 0.92, f"Khớp Giếng khoan đất cấp {cap} ({hit['code']})"

    # 2c-bis. Giếng đào đá khan / Giếng đào / Xếp đá khan thành giếng (PL3.13.1 + PL3.13.3)
    if is_stone_dug_well(title_clean, combined_clean):
        hit = repo.get_item_by_code("PL3.13.1")
        if hit:
            return hit, 0.93, f"Khớp Giếng đào ({hit['code']}) — sẽ tách thêm phần xếp đá khan thành giếng (PL3.13.3)"
    if "gieng dao" in title_clean:
        hit = repo.get_item_by_code("PL3.13.1")
        if hit:
            return hit, 0.92, f"Khớp Giếng đào ({hit['code']})"
    if "xep da khan" in combined_clean and "gieng" in combined_clean:
        hit = repo.get_item_by_code("PL3.13.3")
        if hit:
            return hit, 0.92, f"Khớp Xếp đá khan thành giếng ({hit['code']})"

    # 2c2. Mương thoát nước (PL3.10.1..PL3.10.14; must run before sàn/nền láng XM)
    if any(k in title_clean for k in ["muong thoat nuoc", "muong ", "mang thoat nuoc"]) and "tam dan" not in title_clean:
        code_muong = None
        # Check masonry/stone wall materials FIRST so 'có nắp đậy BTCT' / 'đáy BTCT' never hijacks PL3.10.2
        if "tap lo 150" in combined_clean or "taplo 150" in combined_clean:
            code_muong = "PL3.10.13"
        elif "tap lo" in combined_clean or "taplo" in combined_clean:
            code_muong = "PL3.10.14"
        elif "da hoc" in combined_clean:
            code_muong = "PL3.10.11"
        elif "da qua" in combined_clean:
            code_muong = "PL3.10.12"
        elif "khong nung 220" in combined_clean:
            code_muong = "PL3.10.5"
        elif "khong nung" in combined_clean:
            code_muong = "PL3.10.10"
        elif any(k in combined_clean for k in ["4-6 lo 150", "4 - 6 lo 150", "6 lo 150", "4 lo 150"]):
            code_muong = "PL3.10.9"
        elif any(k in combined_clean for k in ["4-6 lo", "4 - 6 lo", "6 lo", "4 lo"]):
            code_muong = "PL3.10.8"
        elif "2 lo 220" in combined_clean:
            code_muong = "PL3.10.4"
        elif any(k in combined_clean for k in ["gach chi 220", "gach dac 220"]):
            code_muong = "PL3.10.3"
        elif any(k in combined_clean for k in ["gach chi", "gach dac"]):
            code_muong = "PL3.10.6"
        elif "gach lo" in combined_clean:
            code_muong = "PL3.10.7"
        elif any(k in combined_clean for k in ["btct", "be tong cot thep", "be tong co cot thep"]):
            code_muong = "PL3.10.2"
        elif "be tong" in combined_clean or "bt " in combined_clean:
            code_muong = "PL3.10.1"
        if code_muong:
            hit = repo.get_item_by_code(code_muong)
            if hit:
                return hit, 0.93, f"Khớp Mương thoát nước ({hit['code']})"

    # 2d. Sân bê tông / Nền BT gạch vỡ / Sân nền láng vữa xi măng (PL3.18.* / PL4.11.*)
    if any(k in title_clean for k in ["san be tong", "san lang", "san xi mang", "san xm", "san nen lang", "nen lang", "nen bt gach vo", "nen be tong gach vo"]):
        if any(k in combined_clean for k in ["lang vua", "lang vxm", "lang xm", "lang xi mang", "gach vo"]):
            code_san = "PL4.11.2" if re.search(r"\b(?:m|mac)\s*50\b", combined_clean) else "PL4.11.1"
        elif "10cm" in combined_clean or "10 cm" in combined_clean:
            code_san = "PL3.18.2"
        else:
            code_san = "PL3.18.1"
        hit = repo.get_item_by_code(code_san)
        if hit:
            return hit, 0.9, f"Khớp Sân bê tông / láng XM ({hit['code']})"

    # 2e. Cánh cổng thép hộp (PL3.6.2.x / PL3.6.4 / PL3.6.5)
    if any(k in title_clean for k in ["cong sat", "canh cong", "cong thep"]) and "thep hop" in combined_clean:
        code_cong = "PL3.6.4" if "b40" in combined_clean else ("PL3.6.5" if "thep dac" in combined_clean else "PL3.6.2.2")
        hit = repo.get_item_by_code(code_cong)
        if hit:
            return hit, 0.88, f"Khớp Cánh cổng thép hộp ({hit['code']})"

    # 2g. Hỗ trợ di dời thiết bị (DC3.1.1.25..39)
    if any(k in title_clean for k in ["dieu hoa", "xi bet", "xi xom", "chau rua", "lavabo", "lavobo", "chau tieu", "thuyen tam", "bon tam", "voi sen", "voi rua", "binh nong lanh", "guong soi", "quat hut", "den suoi", "bon chua nuoc"]):
        htdd_code = None
        if "dieu hoa" in combined_clean:
            m_btu = re.search(r"([0-9][0-9.,]*)\s*btu", combined_clean)
            btu_val = float(m_btu.group(1).replace(".", "").replace(",", "")) if m_btu else 9000.0
            if "<" in combined_clean and btu_val <= 9000:
                htdd_code = "DC3.1.1.38"
            elif btu_val < 9000:
                htdd_code = "DC3.1.1.38"
            else:
                htdd_code = "DC3.1.1.39"
        elif "chau rua" in title_clean or "lavabo" in title_clean or "lavobo" in title_clean:
            htdd_code = "DC3.1.1.25"
        elif "thuyen tam" in title_clean or "bon tam" in title_clean:
            htdd_code = "DC3.1.1.26"
        elif "xi bet" in title_clean:
            htdd_code = "DC3.1.1.27"
        elif "chau tieu" in title_clean:
            htdd_code = "DC3.1.1.28"
        elif "xi xom" in title_clean:
            htdd_code = "DC3.1.1.29"
        elif "voi sen" in title_clean or "voi rua" in title_clean:
            htdd_code = "DC3.1.1.30"
        elif "binh nong lanh" in title_clean:
            htdd_code = "DC3.1.1.31"
        elif "guong soi" in title_clean:
            htdd_code = "DC3.1.1.32"
        elif "quat hut" in title_clean:
            htdd_code = "DC3.1.1.33"
        elif "den suoi" in title_clean:
            htdd_code = "DC3.1.1.34"
        elif "bon chua nuoc" in title_clean:
            m_v = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*(m3|lit|l)\b", combined_clean)
            v_m3 = 1.0
            if m_v:
                num = float(m_v.group(1).replace(",", "."))
                v_m3 = num / 1000.0 if m_v.group(2) in ("lit", "l") else num
            if v_m3 <= 1.5:
                htdd_code = "DC3.1.1.35"
            elif v_m3 < 3.0:
                htdd_code = "DC3.1.1.36"
            else:
                htdd_code = "DC3.1.1.37"
        if htdd_code:
            hit = repo.get_item_by_code(htdd_code)
            if hit:
                return hit, 0.94, f"Khớp Hỗ trợ di dời ({hit['code']})"

    # 2g-bis. Diềm mái che (DC3.2.1.11)
    if "diem mai" in title_clean or "diem xung quanh" in combined_clean:
        hit = repo.get_item_by_code("DC3.2.1.11")
        if hit:
            return hit, 0.95, f"Khớp Diềm mái che ({hit['code']})"

    # 2h-0. Guard against uncatalogued loose steel bars/frames so they highlight yellow instead of false-matching
    if is_uncatalogued_loose_item(title_clean):
        return None, 0.0, "Hạng mục ngoài danh mục chuẩn — cần bôi vàng để chọn/nhập đơn giá thủ công"

    # 2h. Dedicated VKT routers for commonly confused items
    if "nha khung thep" in title_clean:
        hit = repo.get_item_by_code("PL2.1.4")
        if hit:
            return hit, 0.92, f"Khớp Nhà khung thép hộp ({hit['code']})"

    if any(k in title_clean for k in ["vach noi that"]) and "go" in combined_clean:
        hit = repo.get_item_by_code("PL4.6.9")
        if hit:
            return hit, 0.90, f"Khớp Vách ngăn bằng gỗ dổi dày 2cm ({hit['code']})"

    if "phao" in title_clean and "nep" in combined_clean:
        code_nep = "PL4.5.2" if "lim" in combined_clean else "PL4.5.1"
        hit = repo.get_item_by_code(code_nep)
        if hit:
            return hit, 0.88, f"Khớp Nẹp cửa ({hit['code']})"

    if "cua so" in title_clean and any(k in combined_clean for k in ["pano", "pa no"]) and "lim" in combined_clean:
        hit = repo.get_item_by_code("PL4.1.2.6")
        if hit:
            return hit, 0.93, f"Khớp Cửa sổ Pa nô kính gỗ lim theo giá cửa đi ({hit['code']})"

    if any(k in combined_clean for k in ["se no", "via se no", "do via"]):
        hit = repo.get_item_by_code("PL4.9.7")
        if hit:
            return hit, 0.94, f"Khớp Kết cấu BTCT khác (sê nô, lô gia, gác xép…) ({hit['code']})"

    if any(k in title_clean for k in ["giang mong", "dam giang"]) and "btct" in combined_clean:
        hit = repo.get_item_by_code("PL4.9.2")
        if hit:
            return hit, 0.92, f"Khớp Bê tông cốt thép dầm giằng móng ({hit['code']})"

    if "tran thach cao" in title_clean:
        code_tc = "PL4.4.28" if "chong am" in combined_clean else "PL4.4.27"
        hit = repo.get_item_by_code(code_tc)
        if hit:
            return hit, 0.92, f"Khớp Trần thạch cao ({hit['code']})"

    if (
        "tran" in title_clean
        and any(k in combined_clean for k in ("alu", "aluminium", "blu"))
        and ("nhua" in combined_clean or "blu" in combined_clean)
        and "nhom" not in combined_clean
        and not any(k in combined_clean for k in ("cao cap", "nano"))
    ):
        hit = repo.get_item_by_code("PL4.4.26")
        if hit:
            return hit, 0.93, f"Khớp Trần nhựa Alu / blu phổ thông ({hit['code']})"

    if "tran nhom" in title_clean:
        hit = repo.get_item_by_code("PL4.4.17")
        if hit:
            return hit, 0.93, f"Khớp Trần nhôm (aluminium) ({hit['code']})"

    if "tran" in title_clean and "ton" in combined_clean and "cua" not in title_clean:
        if "van go" in combined_clean:
            code_tt = (
                "PL4.4.15"
                if any(k in combined_clean for k in ("3 lop", "ba lop", "ton pu", " pu", "xop", "cach nhiet"))
                else "PL4.4.14"
            )
        else:
            code_tt = "PL4.4.16"
        hit = repo.get_item_by_code(code_tt)
        if hit:
            return hit, 0.94, f"Khớp Trần tôn ({hit['code']})"

    if "bao che" in title_clean and "fibro" in combined_clean:
        hit = repo.get_item_by_code("PL4.6.22")
        if hit:
            return hit, 0.88, f"Khớp Bao che fibro ({hit['code']})"

    if (
        any(k in title_clean for k in ("bao che", "vach thung"))
        and "nhua" in combined_clean
        and any(k in combined_clean for k in ("khung sat", "khung thep", "khung xuong", "sat hop", "sat tron", "thep hop", "thep ong"))
        and not any(k in combined_clean for k in ("khung go", "aluminium", "alcorest"))
    ):
        hit = repo.get_item_by_code("PL4.6.7")
        if hit:
            return hit, 0.92, f"Khớp Bao che bằng tấm nhựa, khung sắt theo Vách ngăn tấm nhựa khung sắt ({hit['code']})"

    if (
        any(k in title_clean for k in ("op tuong", "op alu", "op tam alu", "op alcorest", "op tam alcorest"))
        and any(k in combined_clean for k in ("aluminium", "alu", "alcorest", "blu"))
        and "vach" not in title_clean
        and "tran" not in title_clean
    ):
        code_alu = "PL4.5.16" if any(k in combined_clean for k in ("cao cap", "ma nhom")) else "PL4.5.17"
        hit = repo.get_item_by_code(code_alu)
        if hit:
            return hit, 0.93, f"Khớp Ốp tường bằng blu, nhựa Aluminium ({hit['code']})"

    if (
        any(k in title_clean for k in ("op tuong", "op tam nhua", "op nhua"))
        and "nhua" in combined_clean
        and not any(k in combined_clean for k in ("aluminium", "alu", "alcorest", "blu", "cao cap", "gach", "ceramic", "cramic", "tran"))
    ):
        hit = repo.get_item_by_code("PL4.6.3")
        if hit:
            return hit, 0.92, f"Khớp Ốp tường bằng nhựa theo Vách ốp nhựa phổ thông ({hit['code']})"

    if "gac xep" in title_clean and any(k in combined_clean for k in ["go", "xoan"]):
        code_gx = "PL4.2.5" if any(k in combined_clean for k in ["nhom 5", "nhom 6", "nhom v", "nhom vi"]) else "PL4.2.4"
        hit = repo.get_item_by_code(code_gx)
        if hit:
            return hit, 0.90, f"Khớp Gác xép gỗ ({hit['code']})"

    if "lan can" in title_clean and "xoan" in combined_clean:
        hit = repo.get_item_by_code("PL4.3.6")
        if hit:
            return hit, 0.88, f"Khớp Lan can gỗ nhóm III-IV ({hit['code']})"

    if (
        any(k in title_clean for k in ("vach ngan", "bao che", "vach thung"))
        and any(k in combined_clean for k in ("aluminium", "alu"))
        and "tran" not in title_clean
        and not any(k in combined_clean for k in ("pho thong", "op nhua", "blu"))
        and not any(k in combined_clean for k in ("cao cap", "alcorest"))
    ):
        hit = repo.get_item_by_code("PL4.6.8")
        if hit:
            return hit, 0.92, f"Khớp Vách ngăn / Bao che tấm aluminium ({hit['code']})"

    if any(k in title_clean for k in ("khung ngoai", "khuon ngoai", "khuon cua")):
        frame_code = pick_closest_frame_code(combined_clean) or "PL4.1.1.1.8"
        hit = repo.get_item_by_code(frame_code)
        if hit:
            return hit, 0.90, f"Khớp Khung ngoại/Khuôn cửa tiết diện gần nhất ({hit['code']})"

    if re.search(r"\b(?:hon\s+(?:non|nam|nan)\s+bo|(?:choi|khoi)\s+(?:xep\s+)?da\b)", title_clean):
        hit = repo.get_item_by_code("PL4.10.7")
        if hit:
            return hit, 0.88, f"Khớp Hòn non bộ / Khối xếp đá theo Khối xây táp lô ({hit['code']})"

    if "song cua" in title_clean and "go" in combined_clean and any(k in combined_clean for k in ["nhom 3", "nhom iii"]):
        hit = repo.get_item_by_code("PL4.1.16")
        if hit:
            return hit, 0.88, f"Khớp Song cửa gỗ ({hit['code']})"

    if ("op gach" in title_clean or "op tuong" in title_clean) and any(k in combined_clean for k in ["ceramic", "cramic"]):
        is_large = bool(re.search(r">\s*0[.,]16", combined_clean))
        if not is_large:
            tile_area = _parse_ceramic_tile_area_m2(combined_clean)
            if tile_area is not None and tile_area > 0.16 + 1e-6:
                is_large = True
        code_op = "PL4.11.15" if is_large else "PL4.11.14"
        hit = repo.get_item_by_code(code_op)
        if hit:
            return hit, 0.93, f"Khớp Ốp gạch Ceramic ({hit['code']})"

    if ("lat nen" in title_clean or "lat gach" in title_clean or "lat gach" in combined_clean) and "op gach" not in title_clean and any(k in combined_clean for k in ["ceramic", "cramic"]):
        is_large = bool(re.search(r">\s*0[.,]16", combined_clean))
        if not is_large:
            tile_area = _parse_ceramic_tile_area_m2(combined_clean)
            if tile_area is not None and tile_area > 0.16 + 1e-6:
                is_large = True
        code_lat = "PL4.11.12" if is_large else "PL4.11.11"
        hit = repo.get_item_by_code(code_lat)
        if hit:
            return hit, 0.92, f"Khớp Lát nền gạch Ceramic ({hit['code']})"

    # 2f. Cây cối tổng hợp (PL02)
    if pl_hint == "PL02" or dvt.lower() in ("cây", "gốc", "bụi"):
        # Extract concise tree name before '-' / 'loại' / 'kích thước' / 'ĐK' / growth stage so specs don't pollute search
        short_ten = re.split(
            r"\s*[-–—:(]\s*|\b(?:loai|kich\s+thuoc|dk\b|duong\s+kinh|than\s+cay|cao\s*[<>0-9]|sinh\s+truong|phat\s+trien|moi\s+trong|co\s+qua|co\s+hoa|co\s+buong|ptod|ptbt|stpt)",
            ten,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip()
        short_clean = remove_accents(short_ten or ten)
        if "chuoi" in short_clean:
            hit = repo.get_item_by_code("PL02.I.10")
            if hit:
                return hit, 0.94, f"Khớp Cây chuối ({hit['code']})"
        if "buoi" in short_clean and "phuc trach" not in combined_clean:
            hit = repo.get_item_by_code("PL02.I.2")
            if hit:
                return hit, 0.92, f"Khớp Bưởi ngoài vùng chỉ dẫn địa lý ({hit['code']})"
        if re.search(r"\btre\b", short_clean) and not any(k in combined_clean for k in ["dien truc", "manh tong", "bat do", "lay mang", "tre tau"]):
            hit = repo.get_item_by_code("PL02.II.11")
            if hit:
                return hit, 0.93, f"Khớp Cây Tre ({hit['code']})"
        if "xoan" in short_clean or "cay lay go" in combined_clean:
            hit = repo.get_item_by_code("PL02.III.1")
            if hit:
                return hit, 0.92, f"Khớp Cây lấy gỗ ({hit['code']})"
        if re.search(r"\btràm\b", (short_ten or ten).lower()) and "cây trám" not in ten.lower():
            hit = repo.get_item_by_code("PL02.III.2")
            if hit:
                return hit, 0.93, f"Khớp Cây tràm ({hit['code']})"
        if re.search(r"\btrám\b", (short_ten or ten).lower()):
            hit = repo.get_item_by_code("PL02.I.15")
            if hit:
                return hit, 0.93, f"Khớp Cây Trám ({hit['code']})"
        if any(k in short_clean for k in ["khe", "du da", "dau da", "long do trung ga", "trung ga", "hong xiem", "coc"]) or "cay an qua than go" in combined_clean:
            hit = repo.get_item_by_code("PL02.I.7")
            if hit:
                return hit, 0.90, f"Khớp Cây ăn quả khác ({hit['code']})"
        if "cay canh" in combined_clean and "trong chau" in combined_clean:
            hit = repo.get_item_by_code("PL02.V.4.2")
            if hit:
                return hit, 0.93, f"Khớp Cây cảnh trồng trong chậu ({hit['code']})"
        if "cay canh" in combined_clean and "tren dat" in combined_clean:
            hit = repo.get_item_by_code("PL02.V.4.1")
            if hit:
                return hit, 0.92, f"Khớp Cây cảnh trồng trên đất ({hit['code']})"
        hits = repo.search(short_ten or ten, category_filter="pl02", limit=3)
        if not hits and short_ten and short_ten != ten:
            hits = repo.search(ten, category_filter="pl02", limit=3)
        if hits:
            return hits[0], 0.92, f"Khớp danh mục Cây cối/Thủy sản ({hits[0]['code']})"

    # 3. Token-overlap scoring across candidate pool
    candidates = [
        it for it in repo.main_catalog
        if (not pl_hint or it["pl"] == pl_hint)
    ]
    if not candidates:
        candidates = repo.main_catalog

    stop_words = {
        "va", "cua", "cac", "loai", "bang", "co", "khong", "duoc", "theo", "cho",
        "tu", "den", "la", "tai", "trong", "ngoai", "tren", "duoi", "voi", "nhu",
        "chua", "tinh", "ghi", "so", "to", "thua", "khac", "them", "moi", "sau", "truoc",
    }
    norm_combined = re.sub(r"(\d+)\s*(?:lit|l)\b", r"\1l", combined_clean).replace("taplo", "tap lo")
    norm_ten = re.sub(r"(\d+)\s*(?:lit|l)\b", r"\1l", remove_accents(ten)).replace("taplo", "tap lo")
    q_tokens = [w for w in re.findall(r"[a-z0-9]+", norm_combined) if len(w) >= 2 and w not in stop_words]
    ten_tokens = [w for w in re.findall(r"[a-z0-9]+", norm_ten) if len(w) >= 2 and w not in stop_words]
    dvt_clean = remove_accents(dvt).replace("²", "2").replace("³", "3").strip()

    try:
        from rapidfuzz import fuzz as _rf_fuzz
    except ImportError:
        _rf_fuzz = None

    def _has_token_match(tok: str, cand_tokens: set) -> float:
        if tok in cand_tokens:
            return 1.0
        if _rf_fuzz is not None and len(tok) >= 4:
            for ct in cand_tokens:
                if len(ct) >= 4 and _rf_fuzz.ratio(tok, ct) >= 84.0:
                    return 0.85
        return 0.0

    best_item = None
    best_score = 0.0
    for it in candidates:
        it_clean = remove_accents(f"{it['name']} {it['group']}")
        it_tokens = set(re.findall(r"[a-z0-9]+", it_clean))
        if not it_tokens:
            continue
        overlap_all = sum(_has_token_match(t, it_tokens) for t in q_tokens)
        overlap_ten = sum(_has_token_match(t, it_tokens) for t in ten_tokens)
        if overlap_all == 0:
            continue
        score = overlap_ten * 3.0 + overlap_all * 1.2
        score += (overlap_all / max(len(q_tokens), 1)) * 4.0
        it_unit = remove_accents(it["unit"]).replace("²", "2").replace("³", "3").strip()
        if dvt_clean and it_unit and (dvt_clean == it_unit or dvt_clean in it_unit or it_unit in dvt_clean):
            score += 2.0
        if score > best_score:
            best_score = score
            best_item = it

    if best_item and best_score >= 4.0:
        conf = min(0.92, max(0.45, best_score / (max(len(ten_tokens), 1) * 3.0 + 6.0)))
        return best_item, round(conf, 2), f"Khớp từ khóa theo {best_item['code']} ({best_item['pl']})"

    return None, 0.0, "Chưa tìm thấy mã đơn giá phù hợp — vui lòng chọn thủ công"
