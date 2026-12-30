"""State serialization and export payload builders for WebViewBridge."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.calculator import (
    format_coefficient,
    format_currency,
    format_expression_number,
    format_quantity,
    num_to_words_vn,
    rounded_vnd,
)
from core.models import (
    Household,
    MainItemBlock,
    is_sec_i,
    is_sec_ii,
    is_sec_iii,
)
from core.qc_checker import summarize_project_qc
from persistence.config_manager import get_recent_files, load_user_config
from version import APP_VERSION


class StateBuilderMixin:
    """Builds UI state payloads, flattened table rows, and Excel export dicts."""

    def _build_table_rows(self, hh: Household) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Build flattened table rows matching CompensationTableModel + validation issues."""
        self.project.sync_pricing_mode()
        hh.renumber_section_iii()
        has_nm_ii = hh.is_ngoai_moc_active("II")
        has_nm_iii = hh.is_ngoai_moc_active("III")
        active_secs = hh.get_active_sections()

        blocks_by_sec: Dict[str, List[MainItemBlock]] = {s: [] for s in active_secs}
        for b in hh.blocks:
            sec = str(b.section)
            if is_sec_i(sec):
                target = "I"
            elif is_sec_ii(sec):
                target = "II" if not has_nm_ii else ("II.a" if sec in ("II", "II.a") else sec)
                if target not in blocks_by_sec:
                    target = "II.a" if has_nm_ii else "II"
            elif is_sec_iii(sec):
                target = "III" if not has_nm_iii else ("III.a" if sec in ("III", "III.a") else sec)
                if target not in blocks_by_sec:
                    target = "III.a" if has_nm_iii else "III"
            else:
                target = "II" if not has_nm_ii else "II.a"
            blocks_by_sec.setdefault(target, []).append(b)

        rows: List[Dict[str, Any]] = []
        issues: List[Dict[str, Any]] = []
        main_idx_global = 0

        for sec_code in active_secs:
            if sec_code == "II":
                sec_tot = sum(b.amount for b in hh.blocks if is_sec_ii(b.section))
            elif sec_code == "III":
                sec_tot = sum(b.amount for b in hh.blocks if is_sec_iii(b.section))
            elif sec_code == "II.a":
                sec_tot = sum(b.amount for b in hh.blocks if b.section in ("II", "II.a"))
            elif sec_code == "III.a":
                sec_tot = sum(b.amount for b in hh.blocks if b.section in ("III", "III.a"))
            else:
                sec_tot = sum(b.amount for b in hh.blocks if b.section == sec_code)

            is_nm = sec_code.startswith(("II.", "III.")) and not sec_code.endswith(".a")
            rows.append({
                "row_type": "SECTION",
                "sec_code": sec_code,
                "tt": sec_code,
                "name": hh.get_section_name(sec_code),
                "amount": int(sec_tot),
                "amount_display": format_currency(sec_tot).replace(" đ", "") if sec_tot > 0 else "-",
                "is_ngoai_moc": is_nm,
                "is_major": sec_code in ("I", "II", "III"),
            })

            sec_blocks = blocks_by_sec.get(sec_code, [])
            for m_local, b in enumerate(sec_blocks, 1):
                main_idx_global += 1
                cur_stt = str(b.stt or "").strip()
                if cur_stt and (getattr(b, "custom_stt", False) or not cur_stt.isdigit()):
                    stt = cur_stt
                else:
                    stt = str(m_local)
                    b.stt = stt
                is_comp = b.is_composite_parent
                has_merged = any(b.is_adjustment_merged(a) for a in b.adjustments)
                shown_price = b.net_unit_price if (b.pricing_mode == 1 and is_sec_ii(sec_code) and has_merged and not is_comp) else b.price
                hs = b.he_so if b.he_so is not None else (hh.default_house_coefficient if is_sec_ii(sec_code) else 1.0)
                amt = b.direct_amount

                if not is_comp:
                    if b.qty <= 0:
                        issues.append({"block_id": b.id, "msg": f"Thiếu khối lượng: {b.name[:45]}"})
                    if shown_price == 0 and not b.price_expr and not is_sec_i(sec_code):
                        issues.append({"block_id": b.id, "msg": f"Chưa có đơn giá: {b.name[:45]}"})

                rows.append({
                    "row_type": "MAIN",
                    "block_id": b.id,
                    "adj_id": "",
                    "sec_code": sec_code,
                    "tt": stt,
                    "code": b.code,
                    "name": b.name,
                    "unit": b.unit,
                    "qty": b.qty,
                    "qty_expr": b.qty_expr or "",
                    "qty_display": "" if is_comp else format_quantity(b.qty),
                    "price": shown_price,
                    "base_price": b.base_price if b.base_price is not None else b.price,
                    "price_expr": b.price_expr or "",
                    "price_display": "" if is_comp else (format_currency(shown_price).replace(" đ", "") if shown_price != 0 else ""),
                    "he_so": hs,
                    "he_so_expr": b.he_so_expr or "",
                    "he_so_display": "" if (is_comp or (is_sec_i(sec_code) and hs == 1.0)) else format_coefficient(hs),
                    "amount": int(amt),
                    "amount_display": "" if is_comp else (format_currency(amt).replace(" đ", "") if amt != 0 else ""),
                    "notes": b.notes or "",
                    "is_composite_parent": is_comp,
                    "has_merged_adjs": has_merged,
                    "pricing_mode": b.pricing_mode,
                    "adj_count": len(b.adjustments),
                    "source_page": b.source_page,
                    "source_y": b.source_y,
                    "source_y_top": b.source_y_top,
                    "source_y_bottom": b.source_y_bottom,
                })

                for a_idx, adj in enumerate(b.adjustments, 1):
                    merged = b.is_adjustment_merged(adj)
                    a_hs = adj.he_so if adj.he_so is not None else hs
                    a_amt = adj.amount
                    rows.append({
                        "row_type": "ADJ",
                        "block_id": b.id,
                        "adj_id": str(a_idx - 1),
                        "sec_code": sec_code,
                        "tt": f"{stt}.{a_idx}" if not is_sec_iii(sec_code) else "",
                        "code": adj.code,
                        "name": adj.name,
                        "unit": adj.unit,
                        "qty": adj.qty,
                        "qty_expr": adj.qty_expr or "",
                        "qty_display": format_quantity(adj.qty) if adj.qty != 0 else "",
                        "price": adj.price,
                        "price_expr": adj.price_expr or "",
                        "price_display": format_currency(adj.price).replace(" đ", "") if adj.price != 0 else "",
                        "he_so": a_hs,
                        "he_so_expr": adj.he_so_expr or "",
                        "he_so_display": format_coefficient(a_hs),
                        "amount": int(a_amt),
                        "amount_display": "(đã gộp)" if merged else (format_currency(a_amt).replace(" đ", "") if a_amt != 0 else ""),
                        "is_merged": merged,
                        "notes": adj.notes or "",
                        "item_type": adj.item_type or "Điều chỉnh",
                        "source_page": b.source_page,
                        "source_y": b.source_y,
                        "source_y_top": b.source_y_top,
                        "source_y_bottom": b.source_y_bottom,
                    })

        return rows, issues

    def _build_state(self) -> Dict[str, Any]:
        hh = self.active_hh
        rows, issues = self._build_table_rows(hh)
        hh_total = hh.total_amount
        main_count = len(hh.blocks)
        adj_count = sum(len(b.adjustments) for b in hh.blocks)

        households_summary = []
        grand_total = 0
        for idx, h in enumerate(self.project.households, 1):
            h_tot = int(h.total_amount)
            grand_total += h_tot
            households_summary.append({
                "id": h.id,
                "index": idx,
                "owner_name": h.owner_name or f"Hộ dân số {idx}",
                "owner_address": h.owner_address or "",
                "total_amount": h_tot,
                "total_display": format_currency(h_tot),
                "is_active": h.id == hh.id,
            })

        cfg = load_user_config()
        raw_keys = cfg.get("gemini_api_keys") or []
        active_k_idx = int(cfg.get("gemini_active_key_index", 0) or 0)
        if active_k_idx >= len(raw_keys):
            active_k_idx = 0
        masked_keys = []
        for i, entry in enumerate(raw_keys):
            lbl = str(entry.get("label") or f"Key {i + 1}") if isinstance(entry, dict) else f"Key {i + 1}"
            kval = str(entry.get("key") or "") if isinstance(entry, dict) else str(entry or "")
            masked = f"{kval[:6]}…{kval[-4:]}" if len(kval) > 12 else ("••••" if kval else "")
            masked_keys.append({"idx": i, "label": lbl, "masked": masked, "is_active": i == active_k_idx})

        qc_key = (
            id(self.project),
            getattr(self, "_dirty_gen", 0),
            len(self.project.households),
            tuple(self.project.qc_dismissed_keys or ()),
        )
        if getattr(self, "_qc_cache_key", None) == qc_key and getattr(self, "_qc_cache_val", None) is not None:
            qc_summary = self._qc_cache_val
        else:
            qc_summary = summarize_project_qc(self.project)
            self._qc_cache_key = qc_key
            self._qc_cache_val = qc_summary

        return {
            "view": self.view,
            "is_dirty": self.is_dirty,
            "file_name": self.current_project_file.name if self.current_project_file else "",
            "file_path": str(self.current_project_file) if self.current_project_file else "",
            "last_saved_time": self.last_saved_time,
            "can_undo": len(self._undo_stack) > 0,
            "can_redo": len(self._redo_stack) > 0,
            "project": {
                "ten_du_an": self.project.ten_du_an,
                "co_quan_cap_tren": self.project.co_quan_cap_tren,
                "don_vi_lap": self.project.don_vi_lap,
                "so_bbag_template": self.project.so_bbag_template,
                "so_bbkd_template": self.project.so_bbkd_template,
                "council_name": self.project.council_name,
                "he_so_nha_mac_dinh": self.project.he_so_nha_mac_dinh,
                "pricing_mode": self.project.pricing_mode,
                "can_cu_phap_ly": list(self.project.can_cu_phap_ly),
                "members": list(self.project.members),
                "lanh_dao_phong": self.project.lanh_dao_phong,
                "giam_doc": self.project.giam_doc,
                "grand_total": int(grand_total),
                "grand_total_display": format_currency(grand_total),
            },
            "households": households_summary,
            "active_household": {
                "id": hh.id,
                "owner_name": hh.owner_name,
                "owner_cccd": hh.owner_cccd,
                "owner_cccd_issue_date": hh.owner_cccd_issue_date,
                "owner_address": hh.owner_address,
                "owner_phone": hh.owner_phone,
                "so_bbkd": hh.so_bbkd,
                "so_bbag": hh.so_bbag,
                "total_amount": int(hh_total),
                "total_display": format_currency(hh_total),
                "total_words": num_to_words_vn(rounded_vnd(hh_total)),
                "main_count": main_count,
                "adj_count": adj_count,
                "has_ngoai_moc": hh.is_ngoai_moc_active(),
                "ngoai_moc_sections": hh.get_active_ngoai_moc_sections(),
                "section_coefficients": dict(hh.section_coefficients),
                "source_pdf_path": hh.source_pdf_path or "",
                "source_pdf_name": Path(hh.source_pdf_path).name if hh.source_pdf_path else "",
                "source_pdf_pages": (
                    self._get_scan_file_page_count(Path(hh.source_pdf_path))
                    if hh.source_pdf_path and Path(hh.source_pdf_path).exists()
                    else 0
                ),
            },
            "rows": rows,
            "validation_issues": issues,
            "qc_summary": qc_summary,
            "recent_files": get_recent_files() if self.view == "start" else [],
            "has_active_project": bool(
                self.current_project_file
                or self.is_dirty
                or any(h.blocks for h in self.project.households)
            ),
            "app_version": APP_VERSION,
            "auto_check_updates": bool(cfg.get("auto_check_updates", True)),
            "update_status": self._updater.get_status(),
            "gemini_config": {
                "gemini_api_keys": masked_keys,
                "gemini_active_key_index": active_k_idx,
                "gemini_model": cfg.get("gemini_model", "gemini-3.5-flash-lite"),
                "gemini_fallback": bool(cfg.get("gemini_fallback", True)),
            },
        }

    def get_initial_state(self) -> Dict[str, Any]:
        return self._build_state()

    # ------------------------------------------------------------------
    # Export Payload Builder (100% synced with MainWindow._prepare_household_dict)
    # ------------------------------------------------------------------
    def _prepare_household_export_dict(self, hh: Household) -> Dict[str, Any]:
        self.project.sync_pricing_mode()
        hh.renumber_section_iii()
        items: List[Dict[str, Any]] = []
        has_nm_ii = hh.is_ngoai_moc_active("II")
        has_nm_iii = hh.is_ngoai_moc_active("III")

        active_secs = hh.get_active_sections()
        block_sec_order = [
            s for s in active_secs
            if not (s == "II" and has_nm_ii) and not (s == "III" and has_nm_iii)
        ]

        items_by_sec: Dict[str, List[MainItemBlock]] = {s: [] for s in block_sec_order}
        for b in hh.blocks:
            sec = str(b.section)
            if is_sec_i(sec):
                target_sec = "I"
            elif is_sec_ii(sec):
                target_sec = "II" if not has_nm_ii else ("II.a" if sec in ("II", "II.a") else sec)
                if target_sec not in items_by_sec:
                    target_sec = "II.a" if has_nm_ii else "II"
            elif is_sec_iii(sec):
                target_sec = "III" if not has_nm_iii else ("III.a" if sec in ("III", "III.a") else sec)
                if target_sec not in items_by_sec:
                    target_sec = "III.a" if has_nm_iii else "III"
            else:
                target_sec = "II" if not has_nm_ii else "II.a"
            if target_sec in items_by_sec:
                items_by_sec[target_sec].append(b)

        total_main_idx = 0
        for s_code in block_sec_order:
            cat_name = hh.get_section_name(s_code)
            for m_sec_idx, block in enumerate(items_by_sec[s_code], 1):
                total_main_idx += 1
                cur_stt = str(block.stt or "").strip()
                if cur_stt and cur_stt != "0":
                    block_stt = cur_stt
                else:
                    block_stt = str(m_sec_idx) if is_sec_iii(s_code) else str(total_main_idx)
                has_merged_adjs = any(block.is_adjustment_merged(a) for a in block.adjustments)
                m_price = block.net_unit_price if (block.pricing_mode == 1 and is_sec_ii(s_code) and has_merged_adjs and not block.is_composite_parent) else block.price
                m_price_expr = block.price_expr or ""
                def_hs = hh.default_house_coefficient if is_sec_ii(s_code) else 1.0
                b_hs = block.he_so if block.he_so is not None else def_hs
                b_hs_expr = block.he_so_expr or (format_expression_number(b_hs) if (is_sec_ii(s_code) and b_hs != 1.0) else "")
                items.append({
                    "stt": block_stt,
                    "name": block.name,
                    "code": block.code,
                    "unit": block.unit,
                    "qty": block.qty,
                    "qty_expr": block.qty_expr,
                    "price": m_price,
                    "price_expr": m_price_expr,
                    "base_price": block.base_price if block.base_price is not None else block.price,
                    "he_so": b_hs,
                    "he_so_expr": b_hs_expr,
                    "notes": block.notes,
                    "note": block.notes,
                    "category": cat_name,
                    "section": s_code,
                    "type": "Mục chính",
                    "is_composite_parent": block.is_composite_parent,
                    "is_composite_tree_parent": block.is_composite_tree_parent,
                    "amount_vnd": int(block.direct_amount),
                    "pricing_mode": block.pricing_mode,
                    "included_in_total": not block.is_composite_parent,
                })
                is_comp = block.is_composite_parent
                for adj_idx, adj in enumerate(block.adjustments, 1):
                    adj_stt = f"{block_stt}.{adj_idx}" if (is_sec_i(s_code) or is_sec_ii(s_code)) else ""
                    adj_raw = adj.name.lstrip("↳").strip()
                    adj_name = adj_raw if adj_raw.startswith(("- ", "– ", "— ")) else f"- {adj_raw}"
                    a_hs = adj.he_so if adj.he_so is not None else (b_hs if is_sec_ii(s_code) else 1.0)
                    a_hs_expr = adj.he_so_expr or (format_expression_number(a_hs) if (is_sec_ii(s_code) and a_hs != 1.0) else "")
                    items.append({
                        "stt": adj_stt,
                        "name": adj_name,
                        "code": adj.code,
                        "unit": adj.unit,
                        "qty": adj.qty,
                        "qty_expr": adj.qty_expr,
                        "price": adj.price,
                        "price_expr": adj.price_expr,
                        "he_so": a_hs,
                        "he_so_expr": a_hs_expr,
                        "parent_he_so": b_hs,
                        "parent_price": block.base_price if block.base_price is not None else block.price,
                        "notes": adj.notes,
                        "note": adj.notes,
                        "category": cat_name,
                        "section": s_code,
                        "type": adj.item_type or "Điều chỉnh",
                        "is_composite_child": is_comp,
                        "is_htdd_child": is_comp,
                        "amount_vnd": int(adj.amount),
                        "included_in_total": not block.is_adjustment_merged(adj),
                    })

        so_bbkd = (hh.so_bbkd or "").strip() or self.project.so_bbkd_template
        so_bbag = (hh.so_bbag or "").strip() or self.project.so_bbag_template
        return {
            "id": hh.id,
            "owner_name": hh.owner_name or "Hộ gia đình",
            "owner_cccd": hh.owner_cccd or "",
            "owner_cccd_issue_date": hh.owner_cccd_issue_date or "",
            "owner_address": hh.owner_address or "Hà Tĩnh",
            "land_plot": hh.land_plot or "",
            "owner_phone": hh.owner_phone or "",
            "so_bbkd": so_bbkd,
            "bbkd_info": so_bbkd,
            "so_bbag": so_bbag,
            "bbag_num": so_bbag,
            "bbag_info": so_bbag,
            "calc_date": hh.calc_date or "",
            "notes": hh.notes or "",
            "items": items,
            "total_amount": hh.total_amount,
            "has_ngoai_moc": (has_nm_ii or has_nm_iii),
            "active_ngoai_moc_sections": hh.get_active_ngoai_moc_sections(),
            "section_coefficients": hh.section_coefficients,
            "section_names": hh.section_names,
        }

    def _prepare_project_export_dict(self) -> Dict[str, Any]:
        p = self.project
        return {
            "project_name": p.ten_du_an,
            "ten_du_an": p.ten_du_an,
            "co_quan_cap_tren": p.co_quan_cap_tren,
            "don_vi_lap": p.don_vi_lap,
            "so_bbag_template": p.so_bbag_template,
            "so_bbkd_template": p.so_bbkd_template,
            "council_name": p.council_name,
            "he_so_nha_mac_dinh": p.he_so_nha_mac_dinh,
            "footer_mode": p.footer_mode,
            "pricing_mode": p.pricing_mode,
            "can_cu_phap_ly": list(p.can_cu_phap_ly),
            "citations": list(p.can_cu_phap_ly),
            "legal_citations": list(p.can_cu_phap_ly),
            "members": list(p.members),
            "lanh_dao_phong": p.lanh_dao_phong,
            "giam_doc": p.giam_doc,
        }
