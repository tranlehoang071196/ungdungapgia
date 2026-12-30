"""Result builders converting Gemini Step 1 & Step 2 outputs into MatchResult objects."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from core.auto_matcher import (
    AutoPricingMatcher,
    MatchResult,
    compute_catalog_adjustment_value,
    synthesize_combined_item_name,
)
from core.calculator import format_quantity, try_eval_expr
from core.gemini.config import KHU_VUC_115
from core.gemini.prompts import normalize_excel_formula
from core.matching.post_processors import (
    append_display_suffixes,
    balance_formula_parentheses,
    detect_formula_anomalies,
    expand_stone_dug_well_results,
    filter_mutually_exclusive_roof_adjustments,
    format_tum_display_name,
    group_htdd_results,
    is_count_unit,
    merge_same_stt_pl02_results,
    normalize_results_bbkd_stts,
    sanitize_ai_code,
    sanitize_step2_adjustments,
    sanitize_stt_and_content,
)
from core.models import AdjustmentItem, MainItemBlock
from data.catalog_repo import (
    CatalogRepository,
    format_step_adj_name,
    parse_step_adjustment,
    remove_accents,
)


def build_results_from_step1(
    step1_data: Dict[str, Any],
    repo: CatalogRepository,
    default_he_so_nha: float = 1.0,
    pricing_mode: int = 2,
) -> Tuple[Dict[str, Any], List[MatchResult]]:
    """Convert Gemini Step 1 JSON into general_info + MatchResult list (using project settings coefficient & GCN land auto-detection)."""
    ho_ten = str(step1_data.get("ho_ten") or "").strip()
    dia_chi = str(step1_data.get("dia_chi") or "").strip()
    phuong_xa = str(step1_data.get("phuong_xa") or "").strip()
    effective_he_so = float(default_he_so_nha or 1.0)

    general_info: Dict[str, Any] = {
        "chu_ho": ho_ten,
        "cccd": str(step1_data.get("cccd") or "").strip(),
        "so_dien_thoai": str(step1_data.get("so_dien_thoai") or "").strip(),
        "ngay_cap_cccd": str(step1_data.get("ngay_cap_cccd") or "").strip(),
        "dia_chi": dia_chi or phuong_xa,
        "phuong_xa": phuong_xa,
        "khu_vuc": "",
        "he_so_khu_vuc": effective_he_so,
        "so_bien_ban": str(step1_data.get("so_bien_ban") or "").strip(),
        "ngay_lap": str(step1_data.get("ngay_kiem_dem") or "").strip(),
    }
    addr_norm = remove_accents(f"{dia_chi} {phuong_xa}")
    if any(remove_accents(k) in addr_norm for k in KHU_VUC_115 + ["Truong Yen", "Ky Thinh", "Ky Loi", "Ky Long"]):
        general_info["khu_vuc"] = "Vũng Áng (K=1,15)"
        if abs(effective_he_so - 1.15) > 1e-4:
            general_info["canh_bao_he_so"] = (
                f"Địa chỉ '{dia_chi or phuong_xa}' thuộc khu vực K = 1,15 (Điều 3 QĐ 99/2026) "
                f"nhưng dự án đang để hệ số {effective_he_so}!"
            )

    matcher = AutoPricingMatcher(repo, default_he_so_nha=effective_he_so, pricing_mode=pricing_mode)
    results: List[MatchResult] = []
    raw_items_list: List[Dict[str, Any]] = []
    has_land_o = False
    has_land_vuon = False

    for hm in step1_data.get("hang_muc") or []:
        tt, noi_dung = sanitize_stt_and_content(hm.get("tt"), hm.get("noi_dung"))
        if not noi_dung:
            continue
        muc = str(hm.get("muc") or "").strip().upper()
        dvt = str(hm.get("dvt") or "").strip()
        kt = str(hm.get("kich_thuoc") or "").strip()
        ct_raw = str(hm.get("cong_thuc") or "").strip()
        ct = normalize_excel_formula(ct_raw) if ct_raw else ""
        ct, ct_balanced = balance_formula_parentheses(ct) if ct else ("", True)
        kl_ai = hm.get("khoi_luong")
        trang = hm.get("trang")
        ma_qd = str(hm.get("ma_qd") or "").strip()
        tin_cay_ai = hm.get("do_tin_cay")
        ly_do = str(hm.get("ly_do") or "").strip()
        ghi_chu = str(hm.get("ghi_chu") or "").strip()

        # Preserve discrete count quantity (Cái/Con/Bộ...) when AI mistakenly placed 'Dài x Rộng' into cong_thuc
        if is_count_unit(dvt) and kl_ai is not None and ct:
            if re.fullmatch(r"\d+(?:\.\d+)?\*\d+(?:\.\d+)?", ct):
                if ct_raw and ct_raw not in kt:
                    kt = f"{kt} {ct_raw}".strip()
                ct = ""
                ct_balanced = True

        # Guard & normalize AI-chosen ma_qd so API scan stays 100% synced with AutoPricingMatcher rules
        ma_qd = sanitize_ai_code(ma_qd, noi_dung, kt)

        # Check formula vs handwritten quantity discrepancy (> 2% or > 0.05)
        review_reasons: List[str] = []
        if ly_do:
            review_reasons.append(ly_do)
        if not ct_balanced:
            review_reasons.append(f"Biểu thức khối lượng '{ct_raw}' mất cân bằng ngoặc — cần kiểm tra lại")
        for f_warn in detect_formula_anomalies(ct, dvt):
            review_reasons.append(f_warn)
        ct_val = try_eval_expr(ct) if ct else None
        if ct_val is not None and kl_ai is not None:
            try:
                kl_num = float(kl_ai)
                if abs(ct_val - kl_num) > max(0.02 * abs(kl_num), 0.05):
                    review_reasons.append(
                        f"Công thức tính ra {format_quantity(ct_val)} ≠ khối lượng ghi tay {format_quantity(kl_num)}"
                    )
            except (TypeError, ValueError):
                pass
        if ma_qd and not repo.get_item_by_code(ma_qd):
            review_reasons.append(f"Mã '{ma_qd}' không có trong danh mục 2026")
            ma_qd = ""

        raw_item = {
            "muc": muc,
            "stt": tt,
            "ten_tai_san": noi_dung,
            "quy_cach_kich_thuoc": kt,
            "dvt": dvt,
            "khoi_luong": kl_ai if kl_ai is not None else (ct_val if ct_val is not None else ""),
            "phep_tinh": ct if ct_val is not None else "",
            "ghi_chu": ghi_chu,
            "ma_muc_chinh": ma_qd,
            "trang": trang,
        }

        res = matcher.match_item(raw_item)
        if res.block:
            if res.block.section.startswith("II") and res.block.code and (res.block.qty or 0) <= 0:
                review_reasons.append("Khối lượng = 0 — kiểm tra lại kích thước/hình vẽ trên biên bản")
            if res.block.section.startswith("III") and res.block.code.startswith("PL02.") and res.block.amount <= 0 and (res.block.qty or 0) > 0:
                review_reasons.append("Chưa chọn được quy cách/đơn giá cây cối — cần chọn quy cách")
            if muc == "I" and res.block.section != "I":
                res.block.section = "I"
                res.block.name = noi_dung
                res.block.code = ""
                res.block.raw_item = {}
                res.block.price = 0.0
                res.block.base_price = 0.0
                res.block.he_so = 1.0
                res.block.adjustments = []
                res.display_name = noi_dung
                res.display_price = 0.0
                res.display_line_amount = 0.0
                res.display_adjustment_amount = 0.0
                res.explanation = "Đất đai (Mục I) — nhập đơn giá đất theo bảng giá địa phương"
            if res.block.section == "I":
                low_nd = remove_accents(noi_dung)
                if any(k in low_nd for k in ["dat o", "odt", "ont"]):
                    has_land_o = True
                if any(k in low_nd for k in ["vuon", "cln", "cay lau nam"]):
                    has_land_vuon = True

        if tin_cay_ai is not None:
            try:
                res.confidence = min(res.confidence or 1.0, float(tin_cay_ai)) if res.block and res.block.code else float(tin_cay_ai)
            except (TypeError, ValueError):
                pass
        res.source_page = int(trang) if isinstance(trang, int) and trang > 0 else None
        vy = hm.get("vi_tri_y")
        vy_top = hm.get("vi_tri_y_dau")
        vy_bot = hm.get("vi_tri_y_cuoi")
        top_i = int(vy_top) if isinstance(vy_top, (int, float)) and 0 <= int(vy_top) <= 1000 else None
        bot_i = int(vy_bot) if isinstance(vy_bot, (int, float)) and 0 <= int(vy_bot) <= 1000 else None
        mid_i = int(vy) if isinstance(vy, (int, float)) and 0 <= int(vy) <= 1000 else None
        if top_i is not None and bot_i is not None and bot_i > top_i:
            # Clamp unreasonable tall boxes (e.g. if AI accidentally spanned multiple spec lines)
            if (bot_i - top_i) > 75:
                bot_i = min(1000, top_i + 38)
            res.source_y_top = top_i
            res.source_y_bottom = bot_i
            res.source_y = (top_i + bot_i) // 2
        elif mid_i is not None:
            res.source_y = mid_i
        res.review_reason = "; ".join(review_reasons)
        raw_items_list.append(raw_item)
        results.append(res)

    matcher.apply_door_diff_adjustments(raw_items_list, results)
    results = merge_same_stt_pl02_results(results)
    results = group_htdd_results(results)
    results = expand_stone_dug_well_results(results, repo, pricing_mode=pricing_mode)
    results = normalize_results_bbkd_stts(results)

    # Auto-add Section I Land rows from GCN (Sổ đỏ) if present and not already listed
    gcn = step1_data.get("giay_cn")
    if isinstance(gcn, dict) and gcn.get("co"):
        so_gcn = str(gcn.get("so_gcn") or "").strip()
        so_thua = str(gcn.get("so_thua") or "").strip()
        so_to = str(gcn.get("so_to") or "").strip()
        gcn_page = gcn.get("trang")
        note_parts = []
        if so_thua:
            note_parts.append(f"Thửa {so_thua}")
        if so_to:
            note_parts.append(f"tờ BĐ {so_to}")
        if so_gcn:
            note_parts.append(f"GCN {so_gcn}")
        gcn_note = ", ".join(note_parts)

        gcn_rows: List[MatchResult] = []
        if not has_land_o and gcn.get("dien_tich_dat_o") is not None:
            dt = float(gcn["dien_tich_dat_o"])
            blk = MainItemBlock(stt="", name="Đất ở", section="I", unit="m²", qty=dt, qty_expr=format_quantity(dt), price=0.0, base_price=0.0, he_so=1.0, notes=gcn_note)
            gcn_rows.append(MatchResult(
                raw_item={"ten_tai_san": "Đất ở (theo GCN)", "dvt": "m²", "khoi_luong": dt, "ghi_chu": gcn_note},
                block=blk, confidence=0.85, explanation=f"Tự tách từ GCN ({gcn_note}) — nhập đơn giá đất",
                display_name="Đất ở", display_unit="m²", display_qty=dt, display_qty_expr=format_quantity(dt),
                source_page=int(gcn_page) if isinstance(gcn_page, int) and gcn_page > 0 else None,
                review_reason=f"Theo {gcn_note} — kiểm tra diện tích thu hồi & nhập đơn giá đất",
            ))
        if not has_land_vuon and gcn.get("dien_tich_dat_vuon") is not None:
            dt = float(gcn["dien_tich_dat_vuon"])
            blk = MainItemBlock(stt="", name="Đất trồng cây lâu năm trong cùng thửa đất ở", section="I", unit="m²", qty=dt, qty_expr=format_quantity(dt), price=0.0, base_price=0.0, he_so=1.0, notes=gcn_note)
            gcn_rows.append(MatchResult(
                raw_item={"ten_tai_san": "Đất vườn / CLN (theo GCN)", "dvt": "m²", "khoi_luong": dt, "ghi_chu": gcn_note},
                block=blk, confidence=0.85, explanation=f"Tự tách từ GCN ({gcn_note}) — nhập đơn giá đất",
                display_name=blk.name, display_unit="m²", display_qty=dt, display_qty_expr=format_quantity(dt),
                source_page=int(gcn_page) if isinstance(gcn_page, int) and gcn_page > 0 else None,
                review_reason=f"Theo {gcn_note} — kiểm tra diện tích thu hồi & nhập đơn giá đất",
            ))
        if gcn_rows:
            results = gcn_rows + results

    return general_info, results


def apply_step2_adjustments(
    results: List[MatchResult],
    adj_map: Dict[int, List[Dict[str, Any]]],
    repo: CatalogRepository,
    pricing_mode: int = 2,
) -> int:
    """Apply Step 2 Gemini-selected DC* adjustments onto matched MainItemBlocks."""
    applied_count = 0
    for idx, dc_entries in adj_map.items():
        if not (0 <= idx < len(results)):
            continue
        res = results[idx]
        blk = res.block
        if not blk or not blk.code:
            continue
        cat_item = repo.get_item_by_code(blk.code)
        if not cat_item:
            continue
        allowed = {a["code"].upper(): a for a in repo.adjs_by_item_code.get(blk.code, [])}
        if not allowed:
            continue

        new_adjs: List[AdjustmentItem] = []
        seen_codes: set[str] = set()
        base_price = float(cat_item.get("price", 0.0) or 0.0)

        for entry in dc_entries:
            code = str(entry.get("ma_dc") or "").strip().upper()
            if not code or code in seen_codes:
                continue
            adj_dict = allowed.get(code)
            if not adj_dict:
                continue
            seen_codes.add(code)

            try:
                so_lan = float(entry.get("so_lan") if entry.get("so_lan") is not None else 1.0)
            except (TypeError, ValueError):
                so_lan = 1.0
            if so_lan == 0:
                so_lan = 1.0

            ct_kl = normalize_excel_formula(str(entry.get("cong_thuc_kl") or ""))
            if ct_kl:
                ct_kl, _ = balance_formula_parentheses(ct_kl)
            kl_override = try_eval_expr(ct_kl) if ct_kl else None
            if ct_kl and kl_override is None:
                warn_msg = f"Công thức KL điều chỉnh {code} không hợp lệ ({ct_kl}) — tạm dùng KL mục chính"
                res.review_reason = f"{res.review_reason}; {warn_msg}".strip("; ")
            adj_qty = kl_override if kl_override is not None else blk.qty
            adj_qty_expr = ct_kl if kl_override is not None else blk.qty_expr

            adj_price, price_expr = compute_catalog_adjustment_value(
                adj_dict, base_price, step_count=abs(so_lan), is_negative_step=(so_lan < 0)
            )
            if adj_dict.get("value_type") == "note" and adj_price == 0.0:
                continue

            adj_name = adj_dict["name"]
            step_info = parse_step_adjustment(
                adj_name,
                value_type=str(adj_dict.get("value_type") or ""),
                unit=str(adj_dict.get("unit") or ""),
            )
            if step_info and (so_lan != 1.0 or step_info.get("is_bidirectional")):
                direction = "giảm" if so_lan < 0 else (step_info["direction"] or "tăng")
                adj_name = format_step_adj_name(
                    adj_name,
                    direction,
                    step_info["step_val"],
                    step_info["unit_dim"],
                    abs(so_lan),
                    adj_price,
                )
            elif so_lan != 1.0:
                adj_name = f"{adj_name} [{format_quantity(so_lan)} lần]"

            vtype = adj_dict.get("value_type", "fixed")
            adj_unit = (
                (cat_item.get("unit") or blk.unit)
                if vtype in ("k_factor", "percent", "percent_per_cm")
                else (adj_dict.get("unit") or blk.unit)
            )

            new_adjs.append(
                AdjustmentItem(
                    name=adj_name,
                    code=adj_dict["code"],
                    unit=adj_unit,
                    qty=adj_qty,
                    price=adj_price,
                    qty_expr=adj_qty_expr,
                    price_expr=price_expr,
                    scope=adj_dict.get("scope", ""),
                    he_so=blk.he_so if blk.he_so is not None else 1.0,
                    he_so_expr=blk.he_so_expr,
                    notes=str(entry.get("can_cu") or "").strip(),
                    item_type="Điều chỉnh",
                )
            )
            applied_count += 1

        new_adjs = filter_mutually_exclusive_roof_adjustments(new_adjs)
        blk.adjustments = new_adjs
        blk.pricing_mode = pricing_mode
        ten = str((res.raw_item or {}).get("ten_tai_san") or (res.raw_item or {}).get("name") or "")
        qc = str((res.raw_item or {}).get("quy_cach_kich_thuoc") or (res.raw_item or {}).get("quy_cach") or "")
        if not str(blk.name or "").strip().lower().startswith("tính chênh lệch"):
            if pricing_mode == 1:
                merged_adjs = [a for a in new_adjs if blk.is_adjustment_merged(a)]
                base_disp = (
                    synthesize_combined_item_name(cat_item, cat_item["name"], merged_adjs, raw_item=res.raw_item)
                    if merged_adjs
                    else cat_item["name"]
                )
            else:
                base_disp = cat_item["name"]
            blk.name = append_display_suffixes(blk.code, base_disp, ten, qc, adjustments=new_adjs)
            if blk.code.startswith("PL1.") and re.search(r"\btum\b", remove_accents(ten)):
                blk.name = format_tum_display_name(blk.name)

        res.display_name = blk.name
        res.display_price = blk.net_unit_price
        res.display_line_amount = blk.direct_amount
        res.display_adjustment_amount = sum(a.amount for a in new_adjs if not blk.is_adjustment_merged(a))

    sanitize_step2_adjustments(results, repo, pricing_mode=pricing_mode)
    return applied_count
