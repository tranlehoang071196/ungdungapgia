"""Deterministic catalog adjustment rules shared by both AutoPricingMatcher and Step 2 AI sanitization.

Covers all remaining QĐ 99/2026 adjustment groups that previously had no code-level guards:
1. Septic tanks & water tanks (PL3.11 / PL3.12)
2. Ceilings & wall cladding/lambri (PL4.4 / PL4.5)
3. Gate pillars (PL3.4)
4. Gate leaves & fences (PL3.6 / PL3.9)
5. Trellises & concrete pipes (PL3.3 / PL3.17)
6. Doors/frames & balcony railings (PL4.1 / PL4.3)
7. Tombs & memorials (PL5.2 / PL5.3 / PL5.4)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import format_expression_number
from core.models import AdjustmentItem
from data.catalog_repo import remove_accents


def _parse_gap_cm(text_clean: str) -> Optional[float]:
    m = re.search(
        r"(?:khoang\s*ho|ho\s*song|ho\s*nan|do\s*ho|ho)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm)\b",
        text_clean,
    )
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    if m.group(2) == "mm":
        val /= 10.0
    return val if 0.5 <= val <= 100.0 else None


def _parse_height_m(text_clean: str) -> Optional[float]:
    m = re.search(
        r"\b(?:do\s*cao|chieu\s*cao|cao|h)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(cm|mm|m)?\b",
        text_clean,
    )
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "").lower()
    if unit == "mm":
        val /= 1000.0
    elif unit == "cm" or (not unit and val >= 20.0):
        val /= 100.0
    return val if 0.05 <= val <= 10.0 else None


def _parse_tomb_area_m2(text_clean: str, qty_expr: str = "") -> Optional[float]:
    m = re.search(
        r"\b(?:dien\s*tich|tiet\s*dien|s)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*m\s*(?:2|²)\b",
        text_clean,
    )
    if m:
        val = float(m.group(1).replace(",", "."))
        if 0.1 <= val <= 20.0:
            return round(val, 4)
    for src in (text_clean, remove_accents(qty_expr or "")):
        m2 = re.search(
            r"\b([0-9]+(?:[.,][0-9]+)?)\s*(?:m)?\s*[x*×]\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:m)?\b",
            src,
        )
        if m2:
            a = float(m2.group(1).replace(",", "."))
            b = float(m2.group(2).replace(",", "."))
            if 0.3 <= a <= 5.0 and 0.3 <= b <= 5.0:
                return round(a * b, 4)
    return None


def apply_catalog_adjustment_rules(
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
    """Apply deterministic QĐ 99/2026 adjustment rules for the catalog item's group."""
    code = str(cat_item.get("code") or "").upper()
    if not code:
        return existing_adjs, False

    avail = (
        repo.get_adjustments_for_block(cat_item)
        if hasattr(repo, "get_adjustments_for_block")
        else repo.adjs_by_item_code.get(code, [])
    )
    if not avail:
        return existing_adjs, False

    allowed = {str(a.get("code") or "").upper(): a for a in avail}
    base_price = float(cat_item.get("price", 0.0) or 0.0)
    unit_default = cat_item.get("unit") or "m2"
    adjs = list(existing_adjs or [])
    changed = False

    def _has(dc: str) -> bool:
        return any(str(a.code or "").upper() == dc for a in adjs)

    def _drop(*dcs: str) -> None:
        nonlocal adjs, changed
        drop_set = {d.upper() for d in dcs}
        before = len(adjs)
        adjs = [a for a in adjs if str(a.code or "").upper() not in drop_set]
        if len(adjs) != before:
            changed = True

    def _add(
        dc: str,
        custom_price: Optional[float] = None,
        custom_expr: str = "",
        note: str = "",
    ) -> None:
        nonlocal changed
        dc_u = dc.upper()
        if dc_u not in allowed or _has(dc_u):
            return
        adj_dict = allowed[dc_u]
        if custom_price is not None:
            p_val, p_expr = custom_price, custom_expr
        else:
            p_val, p_expr = compute_catalog_adjustment_value(adj_dict, base_price)
        if p_val == 0.0 and adj_dict.get("value_type") == "note":
            return
        vtype = str(adj_dict.get("value_type", "vnd"))
        a_unit = (
            unit_default
            if vtype in ("k_factor", "percent", "percent_per_cm")
            else (adj_dict.get("unit") or unit_default)
        )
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

    # ------------------------------------------------------------------
    # 1. BỂ PHỐT (PL3.11.*) & BỂ NƯỚC SINH HOẠT (PL3.12.*)
    # ------------------------------------------------------------------
    if code.startswith("PL3.11.") or code.startswith("PL3.12."):
        is_septic = code.startswith("PL3.11.")
        vol = float(qty or 0.0)
        if vol <= 0:
            m_v = re.search(r"(?:the\s*tich|v\s*=)\s*([0-9]+(?:[.,][0-9]+)?)\s*m\s*(?:3|³)", combined_clean)
            if m_v:
                vol = float(m_v.group(1).replace(",", "."))

        if code.startswith("PL3.11.1.") and vol > 0:
            if vol < 2.0:
                _drop("DC3.11.1.2", "DC3.11.1.3")
                _add("DC3.11.1.1")
            elif vol <= 5.0:
                _drop("DC3.11.1.1", "DC3.11.1.3")
                _add("DC3.11.1.2")
            else:
                _drop("DC3.11.1.1", "DC3.11.1.2")
                _add("DC3.11.1.3")

        if code.startswith("PL3.12.1.") and vol > 0:
            if vol < 2.0:
                _drop("DC3.12.1.2")
                _add("DC3.12.1.1")
            elif vol > 5.0:
                _drop("DC3.12.1.1")
                _add("DC3.12.1.2")
            else:
                _drop("DC3.12.1.1", "DC3.12.1.2")

        # Wall material for PL3.11.1.* / PL3.12.1.*
        if code.startswith("PL3.11.1.") or code.startswith("PL3.12.1."):
            wall_map = (
                [
                    (["thanh be do bang bt", "thanh do bt", "thanh be tong", "thanh btct"], "DC3.11.1.12" if is_septic else "DC3.12.1.11"),
                    (["tap lo 110", "taplo 110", "tap lo day 110", "tap lo 100"], "DC3.11.1.11" if is_septic else "DC3.12.1.10"),
                    (["tap lo 150", "taplo 150", "tap lo day 150"], "DC3.11.1.10" if is_septic else "DC3.12.1.9"),
                    (["tap lo 220", "taplo 220", "4 lo 110", "6 lo 110", "4-6 lo 110", "4, 6 lo 110", "4,6 lo 110"], "DC3.11.1.9" if is_septic else "DC3.12.1.8"),
                    (["6 lo 150", "6 lo day 150"], "DC3.11.1.8" if is_septic else "DC3.12.1.7"),
                    (["4 lo 150", "4 lo day 150"], "DC3.11.1.7" if is_septic else "DC3.12.1.6"),
                    (["2 lo 110", "2 lo day 110"], "DC3.11.1.6" if is_septic else "DC3.12.1.5"),
                    (["gach chi 110", "gach dac 110"], "DC3.11.1.5" if is_septic else "DC3.12.1.4"),
                    (["gach chi 150", "gach dac 150", "2 lo 220", "hai lo 220"], "DC3.11.1.4" if is_septic else "DC3.12.1.3"),
                ]
            )
            for kws, dc_wall in wall_map:
                if any(k in combined_clean for k in kws):
                    _add(dc_wall)
                    break

        # No concrete lid
        if any(k in combined_clean for k in ("khong co nap", "khong nap", "ko co nap", "ko nap")):
            for dc_lid in ("DC3.11.1.13", "DC3.11.2.3", "DC3.12.1.12", "DC3.12.2.4"):
                if dc_lid in allowed:
                    _add(dc_lid)
                    break

        # Concrete-ring water tank: volume <= 1 m3 (DC3.12.2.1: K=1.05) and buried (DC3.12.2.3)
        if code == "PL3.12.2":
            if vol > 0 and vol <= 1.0 + 1e-6:
                _add("DC3.12.2.1")
            if any(k in combined_clean for k in ("dat chim", "chim duoi dat", "dat ngam")):
                _add("DC3.12.2.3")

        # Composite septic tank
        if is_septic and "composite" in combined_clean:
            _add("PL3.11.3.5")

    # ------------------------------------------------------------------
    # 2. TRẦN (PL4.4.*) & LAMBRI / ỐP TƯỜNG GỖ (PL4.5.*)
    # ------------------------------------------------------------------
    if code.startswith("PL4.4."):
        no_step = any(k in combined_clean for k in ("khong giat cap", "ko giat cap", "phang"))
        has_step = (not no_step) and any(k in combined_clean for k in ("giat cap", "trang tri hoa van"))
        if no_step:
            _drop("DC4.4.2")
        elif has_step:
            _add("DC4.4.2")

        if any(k in combined_clean for k in ("khong hoan thien", "khong bao")):
            _add("DC4.4.5")
        elif any(k in combined_clean for k in ("khong son pu", "ko son pu")):
            _add("DC4.4.3")
        elif "chi son phu" in combined_clean:
            _add("DC4.4.4")

    if code.startswith("PL4.5."):
        if any(k in combined_clean for k in ("khong son pu", "ko son pu")):
            _add("DC4.5.2")
        elif "chi son phu" in combined_clean:
            _add("DC4.5.3")

    # ------------------------------------------------------------------
    # 3. CỘT CỔNG (PL3.4.*)
    # ------------------------------------------------------------------
    if code.startswith("PL3.4."):
        if any(k in combined_clean for k in ("khong co loi", "khong loi btct", "khong loi", "ko loi")):
            _add("DC3.4.1.1")
        if "chit mach" in combined_clean and "da hoc" in combined_clean:
            _add("DC3.4.1.4")
        elif any(k in combined_clean for k in ("than xay da hoc", "xay da hoc", "da qua")):
            # Exclude 'móng xây đá hộc'
            if not re.search(r"mong\s+(?:xay\s+)?da\s+hoc", combined_clean) or "than xay da" in combined_clean:
                _add("DC3.4.1.2")
        elif any(k in combined_clean for k in ("tap lo", "taplo")):
            _add("DC3.4.1.3")

        if any(k in combined_clean for k in ("op da granit", "op granit tu nhien")):
            _add("DC3.4.1.5")
        elif "op da cam thach" in combined_clean:
            _add("DC3.4.1.6")
        elif "op gach granit" in combined_clean:
            _add("DC3.4.1.7")
        elif any(k in combined_clean for k in ("op gach ceramic", "op gach men", "op ceramic")):
            _add("DC3.4.1.8")

        if "son gia da" in combined_clean:
            _add("DC3.4.1.9")
        elif "son gia go" in combined_clean:
            _add("DC3.4.1.10")
        elif "quet voi" in combined_clean:
            _add("DC3.4.1.11")
        elif any(k in combined_clean for k in ("khong son", "ko son")):
            _add("DC3.4.1.12")

        if any(k in combined_clean for k in ("khong trat", "ko trat")):
            _add("DC3.4.1.13")
        if any(k in combined_clean for k in ("khong dap phao", "khong phao chi", "ko dap phao", "ko phao")):
            _add("DC3.4.1.14")

    # ------------------------------------------------------------------
    # 4. CÁNH CỔNG (PL3.6.*) & HÀNG RÀO (PL3.9.*)
    # ------------------------------------------------------------------
    if code.startswith("PL3.6."):
        gap = _parse_gap_cm(combined_clean)
        if gap is not None and gap > 3.0:
            delta = gap - 3.0
            # Find which tier family (DC3.6.1 / DC3.6.2 / DC3.6.3) belongs to this item
            for fam in ("DC3.6.1", "DC3.6.2", "DC3.6.3"):
                if f"{fam}.1" in allowed:
                    if delta <= 10.0:
                        _drop(f"{fam}.2", f"{fam}.3")
                        adj_dict = allowed[f"{fam}.1"]
                        step_val = float(adj_dict.get("value", -4.0) or -4.0)
                        p_val = round(base_price * (step_val / 100.0) * delta)
                        p_expr = f"{int(round(base_price))}*({format_expression_number(step_val)}%)*{format_expression_number(delta)}"
                        _drop(f"{fam}.1")
                        _add(f"{fam}.1", custom_price=p_val, custom_expr=p_expr, note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
                    elif delta <= 15.0:
                        _drop(f"{fam}.1", f"{fam}.3")
                        _add(f"{fam}.2", note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
                    else:
                        _drop(f"{fam}.1", f"{fam}.2")
                        _add(f"{fam}.3", note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
                    break

        if "son tinh dien" in combined_clean:
            _add("DC3.6.2.5")
        elif any(k in combined_clean for k in ("khong son", "ko son")):
            if "DC3.6.2.6" in allowed:
                _add("DC3.6.2.6")
            elif "DC3.6.3.4" in allowed:
                _add("DC3.6.3.4")
        if "cnc" in combined_clean:
            _add("DC3.6.3.5")

    if code.startswith("PL3.9."):
        # Spacing for metal fence PL3.9.3.* (standard 2 cm)
        if "DC3.9.3.1" in allowed:
            gap = _parse_gap_cm(combined_clean)
            if gap is not None and gap > 2.0:
                delta = gap - 2.0
                if delta <= 10.0:
                    _drop("DC3.9.3.2", "DC3.9.3.3")
                    adj_dict = allowed["DC3.9.3.1"]
                    step_val = float(adj_dict.get("value", -3.0) or -3.0)
                    p_val = round(base_price * (step_val / 100.0) * delta)
                    p_expr = f"{int(round(base_price))}*({format_expression_number(step_val)}%)*{format_expression_number(delta)}"
                    _drop("DC3.9.3.1")
                    _add("DC3.9.3.1", custom_price=p_val, custom_expr=p_expr, note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
                elif delta <= 15.0:
                    _drop("DC3.9.3.1", "DC3.9.3.3")
                    _add("DC3.9.3.2", note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
                else:
                    _drop("DC3.9.3.1", "DC3.9.3.2")
                    _add("DC3.9.3.3", note=f"Khoảng hở {format_expression_number(gap)}cm (tăng {format_expression_number(delta)}cm)")
            if "son tinh dien" in combined_clean:
                _add("DC3.9.3.5")
            elif "co son" in combined_clean and "khong son" not in combined_clean:
                _add("DC3.9.3.4")

        # Masonry fence PL3.9.1.*
        if "DC3.9.1.1" in allowed:
            if any(k in combined_clean for k in ("do tru btct", "co tru btct", "tru btct")):
                _add("DC3.9.1.1")
            if "giang khoa" in combined_clean:
                _add("DC3.9.1.2")
            if "bo tru gach 350" in combined_clean or "tru 350" in combined_clean:
                _add("DC3.9.1.3")
            brick_map = [
                (["gach dac 220", "gach chi 220"], "DC3.9.1.4"),
                (["gach lo 220", "2 lo 220"], "DC3.9.1.5"),
                (["gach dac 150", "gach chi 150"], "DC3.9.1.6"),
                (["2 lo 110"], "DC3.9.1.7"),
                (["khong nung 110"], "DC3.9.1.8"),
                (["4-6 lo 150", "4 - 6 lo 150", "6 lo 150", "4 lo 150"], "DC3.9.1.9"),
                (["4-6 lo 110", "4 - 6 lo 110", "6 lo 110", "4 lo 110"], "DC3.9.1.10"),
                (["tap lo 150", "taplo 150"], "DC3.9.1.11"),
                (["tap lo 110", "taplo 110", "tap lo 100", "taplo 100"], "DC3.9.1.12"),
                (["da qua"], "DC3.9.1.13"),
            ]
            for kws, dc_b in brick_map:
                if any(k in combined_clean for k in kws):
                    _add(dc_b)
                    break

            if any(k in combined_clean for k in ("khong trat 2 mat", "khong trat hai mat")):
                _drop("DC3.9.1.14")
                _add("DC3.9.1.15")
            elif any(k in combined_clean for k in ("khong trat 1 mat", "trat 1 mat", "trat vxm 1 mat")):
                _drop("DC3.9.1.15")
                _add("DC3.9.1.14")
            elif any(k in combined_clean for k in ("khong trat", "ko trat")):
                _drop("DC3.9.1.14")
                _add("DC3.9.1.15")

            if any(k in combined_clean for k in ("quet voi ve 2 mat", "quet voi 2 mat")):
                _add("DC3.9.1.17")
            elif any(k in combined_clean for k in ("quet voi ve 1 mat", "quet voi 1 mat")):
                _add("DC3.9.1.16")

            if "khong son" not in combined_clean:
                if "son 2 mat" in combined_clean:
                    _add("DC3.9.1.19")
                elif "son 1 mat" in combined_clean:
                    _add("DC3.9.1.18")

        # Barbed wire fence PL3.9.14.*
        if "DC3.9.14.1" in allowed:
            m_wire = re.search(r"\b([1-4])\s*day\b", combined_clean)
            if m_wire:
                wire_map = {"4": "DC3.9.14.1", "3": "DC3.9.14.2", "2": "DC3.9.14.3", "1": "DC3.9.14.4"}
                _add(wire_map[m_wire.group(1)])
            m_mesh = re.search(r"dan\s*o\s*(?:>|tren\s*)?([0-9]+)\s*(?:-\s*([0-9]+))?\s*cm", combined_clean)
            if m_mesh and "khong dan o" not in combined_clean:
                v1 = int(m_mesh.group(1))
                if ">" in m_mesh.group(0) or "tren" in m_mesh.group(0) or v1 > 50:
                    _add("DC3.9.14.6")
                elif 30 <= v1 <= 50:
                    _add("DC3.9.14.5")

    # ------------------------------------------------------------------
    # 5. GIÀN BẦU BÍ (PL3.3.*) & ỐNG BÊ TÔNG (PL3.17.*)
    # ------------------------------------------------------------------
    if code.startswith("PL3.3."):
        if any(k in combined_clean for k in ("tan dung", "thu hoi")):
            _add("DC3.3.3")
        else:
            h_m = _parse_height_m(combined_clean)
            if h_m is not None:
                if h_m < 0.5:
                    _drop("DC3.3.1")
                    _add("DC3.3.2")
                elif h_m < 1.5:
                    _drop("DC3.3.2")
                    _add("DC3.3.1")

    if code.startswith("PL3.17."):
        if "vo so" in combined_clean:
            _add("DC3.17.1")
        if any(k in combined_clean for k in ("co cot thep", "btct")) and "khong cot thep" not in combined_clean:
            _add("DC3.17.2")

    # ------------------------------------------------------------------
    # 6. CỬA / KHUÔN CỬA (PL4.1.*) & LAN CAN (PL4.3.*)
    # ------------------------------------------------------------------
    if code.startswith("PL4.1.1."):
        if "dinh huong" in combined_clean:
            _add("DC4.1.1.1.1")
        elif any(k in combined_clean for k in ("go sen", "go tau", "kien kien", "go doi", "nhom 3", "nhom iii")):
            _add("DC4.1.1.1.2")
        elif any(k in combined_clean for k in ("nhom 4", "nhom 5", "nhom iv", "nhom v")):
            _add("DC4.1.1.1.3")

    if code.startswith("PL4.1.2."):
        # DC4.1.2.1/2/3 only substitute wood groups III/IV/V onto gỗ dổi doors — NEVER on gỗ lim doors
        if code in ("PL4.1.2.6", "PL4.1.2.7", "PL4.1.2.8", "PL4.1.2.9", "PL4.1.2.19.1") or (
            "go lim" in combined_clean
            and not any(k in combined_clean for k in ("nhom 3", "nhom iii", "nhom 4", "nhom iv", "nhom 5", "nhom v"))
        ):
            _drop("DC4.1.2.1", "DC4.1.2.2", "DC4.1.2.3")
        elif any(k in combined_clean for k in ("nhom 3", "nhom iii")):
            _add("DC4.1.2.1")
        elif any(k in combined_clean for k in ("nhom 4", "nhom iv")):
            _add("DC4.1.2.2")
        elif any(k in combined_clean for k in ("nhom 5", "nhom v")):
            _add("DC4.1.2.3")

    if code.startswith("PL4.1.11."):
        if re.search(r"6[.,]38\s*mm", combined_clean):
            if "DC4.1.11.2.1.1" in allowed:
                _add("DC4.1.11.2.1.1")
            elif "cua di" in combined_clean and "DC4.1.11.1.2" in allowed:
                _add("DC4.1.11.1.2")
            elif "DC4.1.11.1.1" in allowed:
                _add("DC4.1.11.1.1")
        elif re.search(r"cuong\s*luc[^0-9]{0,8}10\s*(?:mm|ly)", combined_clean):
            _add("DC4.1.11.2.1.3" if "DC4.1.11.2.1.3" in allowed else "DC4.1.11.1.4")
        elif re.search(r"cuong\s*luc[^0-9]{0,8}8\s*(?:mm|ly)", combined_clean):
            _add("DC4.1.11.2.1.2" if "DC4.1.11.2.1.2" in allowed else "DC4.1.11.1.3")

    if code.startswith("PL4.3."):
        if any(k in combined_clean for k in ("hanh lang", "ban cong")):
            _add("PL4.3.13")
        elif "cau thang" in combined_clean:
            _drop("PL4.3.13")

    # ------------------------------------------------------------------
    # 7. MỘ XÂY, DI CHUYỂN MỘ & LĂNG MỘ (PL5.2 / PL5.3 / PL5.4)
    # ------------------------------------------------------------------
    if code.startswith("PL5.2."):
        if "son nhu" in combined_clean:
            for dc_nhu in ("DC5.2.3.2", "PL5.2.4.1.4", "PL5.2.4.2.4", "PL5.2.4.3.4"):
                if dc_nhu in allowed:
                    _add(dc_nhu)
                    break
        elif any(k in combined_clean for k in ("khong gan su", "ko gan su")):
            _add("DC5.2.3.1")

    if code.startswith("PL5.3."):
        if any(k in combined_clean for k in ("cat chay", "doi nui", "kho cat boc")):
            _add("DC5.3.1.1")
        if any(k in combined_clean for k in ("xay quach", "co quach")) and "khong quach" not in combined_clean:
            _add("DC5.3.1.2")

    if code.startswith("PL5.4."):
        tomb_s = _parse_tomb_area_m2(combined_clean, qty_expr)
        if tomb_s is not None:
            if "DC5.4.1.2.1" in allowed:
                if tomb_s < 0.8:
                    _drop("DC5.4.1.2.1", "DC5.4.1.2.2", "DC5.4.1.2.3")
                    _add("DC5.4.1.2.4")
                elif tomb_s < 1.2:
                    _drop("DC5.4.1.2.1", "DC5.4.1.2.2", "DC5.4.1.2.4")
                    _add("DC5.4.1.2.3")
                elif tomb_s < 1.8:
                    _drop("DC5.4.1.2.1", "DC5.4.1.2.3", "DC5.4.1.2.4")
                    _add("DC5.4.1.2.2")
                elif tomb_s < 2.2:
                    _drop("DC5.4.1.2.2", "DC5.4.1.2.3", "DC5.4.1.2.4")
                    _add("DC5.4.1.2.1")
            if "DC5.4.2.1" in allowed and tomb_s > 2.2:
                _add("DC5.4.2.1")

    return adjs, changed
