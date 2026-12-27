"""Strict per-item adjustment matcher scoped to repo.adjs_by_item_code[cat_item['code']]."""
import re
from typing import Any, Dict, List, Optional

from core.calculator import format_expression_number
from core.matching.adjustment_rules import apply_catalog_adjustment_rules
from core.matching.post_processors import (
    apply_ditch_adjustments,
    filter_mutually_exclusive_roof_adjustments,
)
from core.matching.pricing_calc import compute_catalog_adjustment_value
from core.models import AdjustmentItem
from data.catalog_repo import CatalogRepository, normalize_catalog_code, remove_accents


def match_adjustments_for_item(
    repo: CatalogRepository,
    cat_item: Dict[str, Any],
    combined_clean: str,
    qty: float,
    qty_expr: str,
    he_so: float,
    explicit_dc_codes: Optional[List[str]] = None,
) -> List[AdjustmentItem]:
    """Match adjustments strictly from repo.adjs_by_item_code[cat_item['code']]."""
    avail = repo.adjs_by_item_code.get(cat_item["code"], [])
    if not avail:
        return []

    base_price = float(cat_item.get("price", 0.0) or 0.0)
    matched: List[AdjustmentItem] = []
    used_codes = set()

    def _add_adj(adj: Dict[str, Any]) -> None:
        if adj["code"] in used_codes:
            return
        price_val, price_expr = compute_catalog_adjustment_value(adj, base_price)
        if price_val == 0.0 and adj.get("value_type") == "note":
            return
        vtype = str(adj.get("value_type", "vnd"))
        a_unit = cat_item.get("unit") or "m²" if vtype in ("k_factor", "percent", "percent_per_cm") else (adj.get("unit") or cat_item.get("unit") or "m²")
        matched.append(
            AdjustmentItem(
                name=adj["name"],
                code=adj["code"],
                unit=a_unit,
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

    # 0. Explicit DC* codes provided by Gemini Gem
    if explicit_dc_codes:
        avail_by_code = {a["code"].upper(): a for a in avail}
        for dc in explicit_dc_codes:
            norm_dc = normalize_catalog_code(dc).upper()
            if norm_dc in avail_by_code:
                _add_adj(avail_by_code[norm_dc])
        if matched:
            return filter_mutually_exclusive_roof_adjustments(matched)

    # 1. Mutually exclusive ROOF group (prevents doubling 'tôn chống nóng' + 'tôn')
    roof_priority = [
        (["ton xop", "ton chong nong", "chong nong"], ["ton xop", "ton chong nong"]),
        (["lop fibro", "fibro xm", "fibroxm"], ["lop fibro", "fibro"]),
        (["lop ngoi", "mai ngoi"], ["lop ngoi"]),
        (["lop ton", "mai ton"], ["lop ton"]),
        (["lop tranh", "mai tranh"], ["lop tranh"]),
        (["khong lop mai", "khong mai"], ["khong lop mai"]),
    ]
    for in_kws, adj_kws in roof_priority:
        if any(k in combined_clean for k in in_kws):
            for adj in avail:
                ac = remove_accents(adj["name"].replace("nống", "nóng"))
                if any(ak in ac for ak in adj_kws):
                    if "lop ton" in adj_kws and "chong nong" in ac:
                        continue
                    _add_adj(adj)
                    break
            break

    # 2. General boolean/keyword rules
    rules = [
        (["khong co he thong dien", "khong dien"], ["khong co he thong dien"]),
        (["khong co he thong cap nuoc", "khong co nuoc", "khong nuoc"], ["khong co he thong cap nuoc"]),
        (["co he thong nuoc", "co cap nuoc"], ["co he thong nuoc", "co he thong cap nuoc"]),
        (["chong set"], ["chong set"]),
        (["khong trat"], ["khong trat"]),
        (["khong quet voi", "khong son"], ["khong quet voi", "khong son"]),
        (["nen dat"], ["nen dat", "nen bang dat"]),
        (["nen be tong da dam", "nen be tong"], ["nen be tong da dam", "nen do be tong da dam"]),
        (["nen lang vua", "nen lang xi mang", "nen lang xm"], ["nen lang vua", "nen lang xm"]),
        (["composite"], ["composite"]),
        (["gach chi 150"], ["gach chi 150"]),
        (["gach chi 110"], ["gach chi 110"]),
        (["tap lo 150", "taplo 150"], ["tap lo 150", "taplo 150"]),
        (["tap lo 110", "taplo 110"], ["tap lo 110", "taplo 110"]),
    ]
    cat_code_u = str(cat_item.get("code") or "").upper()
    for input_kws, adj_kws in rules:
        if input_kws == ["khong trat"] and (cat_code_u.startswith("PL3.10.") or cat_code_u.startswith("PL3.9.1.")):
            continue
        if not any(k in combined_clean for k in input_kws):
            continue
        for adj in avail:
            adj_clean = remove_accents(adj["name"])
            if any(ak in adj_clean for ak in adj_kws):
                _add_adj(adj)
                break

    # 3a. Hàng rào B40 khoảng cách cọc
    m_coc = re.search(r"khoang\s*cach\s*coc[^0-9]{0,10}([0-9]+(?:[.,][0-9]+)?)\s*m", combined_clean)
    if m_coc:
        d_coc = float(m_coc.group(1).replace(",", "."))
        for adj in avail:
            ac = remove_accents(adj["name"])
            if "khoang cach coc" not in ac:
                continue
            m_r = re.search(r"tu\s*(\d+)\s*den\s*duoi\s*(\d+)", ac)
            if m_r and float(m_r.group(1)) <= d_coc < float(m_r.group(2)):
                _add_adj(adj)
                break
            if ">=10" in ac.replace("≥", ">=") and d_coc >= 10.0:
                _add_adj(adj)
                break

    # 3b. Giếng đào / Xếp đá: cấp đất & độ sâu
    m_cap_dat = re.search(r"dat\s*cap\s*([1-4])", combined_clean)
    if m_cap_dat:
        cap_s = m_cap_dat.group(1)
        for adj in avail:
            ac = remove_accents(adj["name"])
            if f"dat cap {cap_s}" in ac or (cap_s in ("1", "2") and "dat cap 1,2" in ac):
                _add_adj(adj)
                break

    m_sau = re.search(r"(?:sau|do\s*sau)[^0-9]{0,8}([0-9]+(?:[.,][0-9]+)?)\s*m\b", combined_clean)
    if m_sau:
        d_sau = float(m_sau.group(1).replace(",", "."))
        for adj in avail:
            ac = remove_accents(adj["name"]).replace("≤", "<=")
            if "muc sau" not in ac:
                continue
            if d_sau <= 3 and "<=3m" in ac:
                _add_adj(adj)
                break
            if 3 < d_sau <= 6 and "<=6m" in ac:
                _add_adj(adj)
                break
            if 6 < d_sau <= 9 and "<=9m" in ac:
                _add_adj(adj)
                break
            if d_sau > 9 and ">9m" in ac:
                _add_adj(adj)
                break

    # 3c. Bể nước / Bể phốt thể tích (m3)
    m_vol = re.search(r"(?:the\s*tich|v\s*=)[^0-9]{0,8}([0-9]+(?:[.,][0-9]+)?)\s*m3", combined_clean)
    if m_vol:
        v_m3 = float(m_vol.group(1).replace(",", "."))
        for adj in avail:
            ac = remove_accents(adj["name"]).replace("≤", "<=")
            if "the tich" not in ac:
                continue
            if v_m3 < 2 and "<2" in ac:
                _add_adj(adj)
                break
            if 2 <= v_m3 <= 5 and "<=5" in ac:
                _add_adj(adj)
                break
            if v_m3 > 5 and ">5" in ac:
                _add_adj(adj)
                break

    # 3d. Mộ diện tích > 2,2 m2 (+20%)
    m_area = re.search(r"dien\s*tich[^0-9]{0,10}([0-9]+(?:[.,][0-9]+)?)\s*m2", combined_clean)
    if m_area and float(m_area.group(1).replace(",", ".")) > 2.2:
        for adj in avail:
            if "2,2" in adj["name"] and "lon hon" in remove_accents(adj["name"]):
                _add_adj(adj)
                break

    # 3e. Mương thoát nước (PL3.10.1..PL3.10.14): nắp BTCT, trát trong/ngoài, đáy láng XM/BTCT, tiết diện lòng mương
    he_so_expr = format_expression_number(he_so) if he_so != 1.0 else ""
    if str(cat_item.get("code") or "").startswith("PL3.10."):
        matched, _ = apply_ditch_adjustments(
            repo,
            cat_item,
            matched,
            combined_clean,
            qty,
            qty_expr,
            he_so,
            he_so_expr,
            compute_catalog_adjustment_value,
        )

    # 3f. Deterministic catalog adjustment rules for PL3.3/3.4/3.6/3.9/3.11/3.12/3.17/4.1/4.3/4.4/4.5/5.2/5.3/5.4
    matched, _ = apply_catalog_adjustment_rules(
        repo,
        cat_item,
        matched,
        combined_clean,
        qty,
        qty_expr,
        he_so,
        he_so_expr,
        compute_catalog_adjustment_value,
    )

    return matched
