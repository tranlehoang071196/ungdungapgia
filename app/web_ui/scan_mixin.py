"""AI BBKĐ scan (web paste & Gemini API), scan preview editing, and PDF rendering for WebViewBridge."""
from __future__ import annotations

import base64
import copy
import json
import logging
import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.ai_paste_parser import WEB_PROMPT_TEMPLATE, parse_pasted_ai_output
from core.auto_matcher import (
    AutoPricingMatcher,
    MatchResult,
    compute_catalog_adjustment_value,
)
from core.batch_scan_queue import deserialize_match_results
from core.calculator import (
    format_coefficient,
    format_currency,
    format_expression_number,
    format_quantity,
    try_eval_expr,
)
from core.gemini_client import (
    GeminiApiClient,
    GeminiCancelledError,
    apply_step2_adjustments,
    build_results_from_step1,
)
from core.models import AdjustmentItem, Household, MainItemBlock
from data.catalog_repo import format_step_adj_name, parse_step_adjustment
from persistence.config_manager import get_ordered_gemini_api_keys, load_user_config

logger = logging.getLogger(__name__)


class ScanAndPdfMixin:
    """Web paste parsing, Gemini API scanning, scan preview editing, and PDF page rendering."""

    def clear_scan_cache(self) -> Dict[str, Any]:
        self._scan_page_cache.clear()
        return {"ok": True}

    def get_web_prompt_template(self) -> str:
        return WEB_PROMPT_TEMPLATE

    def _recalc_scan_result(self, res: MatchResult) -> None:
        blk = res.block
        if not blk:
            return
        if blk.is_composite_parent and blk.adjustments:
            res.display_price = blk.adjustments[0].price if len(blk.adjustments) == 1 else 0.0
            res.display_line_amount = sum(a.amount for a in blk.adjustments)
            res.display_adjustment_amount = 0.0
        else:
            res.display_price = blk.net_unit_price
            res.display_line_amount = blk.direct_amount
            res.display_adjustment_amount = sum(a.amount for a in blk.adjustments if not blk.is_adjustment_merged(a))
        res.display_name = blk.name
        res.display_unit = blk.unit
        res.display_qty = blk.qty
        res.display_qty_expr = blk.qty_expr

    def _serialize_scan_results(self, general_info: Dict[str, Any], results: List[MatchResult]) -> Dict[str, Any]:
        self._last_scan_general_info = dict(general_info)
        self._last_scan_results = list(results)
        rows = []
        for idx, res in enumerate(results):
            blk = res.block
            raw = res.raw_item or {}
            raw_ten = str(raw.get("ten_tai_san") or raw.get("noi_dung") or raw.get("name") or "").strip()
            raw_qc = str(raw.get("quy_cach_kich_thuoc") or raw.get("kich_thuoc") or "").strip()
            raw_text = f"{raw_ten} ({raw_qc})" if (raw_ten and raw_qc) else raw_ten
            hs_val = float(blk.he_so if (blk and blk.he_so is not None) else 1.0)
            is_comp_priced = bool(blk and blk.is_composite_parent and blk.adjustments)
            price_display = (
                format_currency(res.display_price)
                if res.display_price != 0
                else ("Theo quy cách" if is_comp_priced else "Chưa áp giá")
            )
            rows.append({
                "idx": idx,
                "stt": str(res.display_stt or (blk.stt if blk else "") or "").strip(),
                "checked": True,
                "section": blk.section if blk else "II.a",
                "code": blk.code if blk else "",
                "name": res.display_name or (blk.name if blk else ""),
                "raw_text": raw_text,
                "unit": res.display_unit or (blk.unit if blk else ""),
                "qty": res.display_qty,
                "qty_display": "" if is_comp_priced else format_quantity(res.display_qty),
                "qty_expr": blk.qty_expr if blk else "",
                "price": res.display_price,
                "base_price": blk.base_price if blk else res.display_price,
                "price_expr": blk.price_expr if blk else "",
                "price_display": price_display,
                "is_composite_priced": is_comp_priced,
                "he_so": hs_val,
                "he_so_expr": (blk.he_so_expr if blk else "") or format_expression_number(hs_val),
                "he_so_display": format_coefficient(hs_val),
                "adj_count": len(blk.adjustments) if blk else 0,
                "adjustments": [
                    {
                        "adj_idx": a_idx,
                        "code": a.code or "",
                        "name": a.name or "",
                        "unit": a.unit or (blk.unit if blk else ""),
                        "qty": float(a.qty or 0.0),
                        "qty_display": format_quantity(a.qty),
                        "qty_expr": a.qty_expr or "",
                        "price": float(a.price or 0.0),
                        "price_display": format_currency(a.price),
                        "amount": int(a.amount),
                        "amount_display": format_currency(a.amount),
                    }
                    for a_idx, a in enumerate(blk.adjustments)
                ] if (blk and blk.adjustments) else [],
                "amount": int(res.display_line_amount + res.display_adjustment_amount),
                "amount_display": format_currency(res.display_line_amount + res.display_adjustment_amount),
                "needs_review": bool(not res.reviewed and (res.needs_review or not (blk and (blk.code or blk.price != 0)))),
                "review_reason": res.review_reason or res.explanation or "",
                "source_page": res.source_page,
                "source_y": res.source_y,
                "source_y_top": res.source_y_top,
                "source_y_bottom": res.source_y_bottom,
            })
        return {"general_info": general_info, "rows": rows}

    def parse_web_paste(self, raw_text: str) -> Dict[str, Any]:
        parsed = parse_pasted_ai_output(raw_text or "")
        if isinstance(parsed, dict):
            general_info = parsed.get("thong_tin_chung") or {}
            raw_items = parsed.get("danh_sach_hang_muc") or []
        elif isinstance(parsed, (list, tuple)) and len(parsed) == 2:
            general_info, raw_items = parsed
        else:
            general_info, raw_items = {}, (parsed if isinstance(parsed, list) else [])
        matcher = AutoPricingMatcher(
            self.repo,
            default_he_so_nha=self.project.he_so_nha_mac_dinh,
            pricing_mode=self.project.pricing_mode,
        )
        results = matcher.match_all_items(raw_items) if raw_items else []
        return self._serialize_scan_results(general_info, results)

    def pick_scan_file(self) -> Dict[str, Any]:
        if self._window is None:
            return {"cancelled": True, "path": ""}
        import webview
        res = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Biên bản kiểm đếm (*.pdf;*.png;*.jpg;*.jpeg)", "Tất cả file (*.*)"),
        )
        if not res:
            return {"cancelled": True, "path": "", "total_pages": 0}
        p = Path(res[0])
        self._last_scan_file_path = p
        self._scan_page_cache.clear()
        return {"cancelled": False, "path": str(p), "total_pages": self._get_scan_file_page_count(p)}

    def _get_scan_file_page_count(self, p: Path) -> int:
        if not p.exists():
            return 0
        if p.suffix.lower() != ".pdf":
            return 1
        try:
            st = p.stat()
            cache_key = (str(p.resolve()), int(st.st_mtime_ns))
        except OSError:
            return 0
        cached = self._pdf_page_count_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            import fitz
            with fitz.open(str(p)) as doc:
                count = len(doc)
            if len(self._pdf_page_count_cache) > 32:
                self._pdf_page_count_cache.clear()
            self._pdf_page_count_cache[cache_key] = count
            return count
        except Exception:
            return 0

    def render_scan_page(self, page_num: int = 1, dpi: int = 150, file_path: Optional[str] = None) -> Dict[str, Any]:
        """Render 1-based page of the scanned PDF/Image as base64 data URL (cached)."""
        p = Path(file_path) if file_path else self._last_scan_file_path
        if not p or not p.exists():
            return {"error": "Chưa chọn file PDF/Ảnh biên bản kiểm đếm."}
        page_num = max(1, int(page_num or 1))
        dpi = max(96, min(220, int(dpi or 150)))
        cache_key = (str(p), page_num, dpi)
        total_pages = self._get_scan_file_page_count(p)
        if cache_key in self._scan_page_cache:
            return {"data_url": self._scan_page_cache[cache_key], "page": page_num, "total_pages": total_pages}

        try:
            if p.suffix.lower() == ".pdf":
                import fitz
                with fitz.open(str(p)) as doc:
                    total_pages = len(doc)
                    idx = min(max(0, page_num - 1), max(0, total_pages - 1))
                    pix = doc[idx].get_pixmap(dpi=dpi)
                    img_bytes = pix.tobytes("jpeg", jpg_quality=82)
                b64 = base64.b64encode(img_bytes).decode("ascii")
                data_url = f"data:image/jpeg;base64,{b64}"
            else:
                mime = mimetypes.guess_type(str(p))[0] or "image/jpeg"
                b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                data_url = f"data:{mime};base64,{b64}"
                total_pages = 1
            self._scan_page_cache[cache_key] = data_url
            self._scan_page_cache.move_to_end(cache_key)
            while len(self._scan_page_cache) > 24:
                self._scan_page_cache.popitem(last=False)
            return {"data_url": data_url, "page": page_num, "total_pages": total_pages}
        except Exception as exc:
            return {"error": f"Không hiển thị được trang PDF: {exc}"}

    def cancel_api_scan(self) -> Dict[str, Any]:
        self._scan_cancel_event.set()
        client = self._active_gemini_client
        if client is not None:
            try:
                client.abort()
            except Exception:
                pass
        return {"ok": True}

    def update_scan_row_code(self, idx: int, new_code: str) -> Dict[str, Any]:
        """Re-apply a QĐ46 catalog code directly on a scan preview row before importing."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        code = str(new_code or "").strip().upper()
        cat_item = self.repo.get_item_by_code(code)
        if not cat_item:
            return {"error": f"Không tìm thấy mã '{code}' trong danh mục đơn giá."}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}
        price = float(cat_item.get("price", 0.0) or 0.0)
        is_pl02 = cat_item.get("pl") == "PL02"
        blk.code = cat_item["code"]
        blk.name = cat_item["name"]
        blk.unit = cat_item.get("unit") or blk.unit
        blk.price = price
        blk.base_price = price
        blk.raw_item = dict(cat_item)
        blk.adjustments = []
        blk.section = "III.a" if is_pl02 else "II.a"
        blk.he_so = 1.0 if is_pl02 else self.project.he_so_nha_mac_dinh
        self._refresh_block_name_for_mode(blk)
        res.display_name = blk.name
        res.display_unit = blk.unit
        self._recalc_scan_result(res)
        res.confidence = 1.0
        res.review_reason = ""
        res.reviewed = True
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def update_scan_row_qty(self, idx: int, qty_expr_str: str) -> Dict[str, Any]:
        """Update quantity or math formula directly on a scan preview row before importing."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        raw_str = str(qty_expr_str or "").strip()
        if not raw_str:
            return {"error": "Khối lượng không được để trống."}
        cleaned = raw_str.replace("×", "*").replace("x", "*").replace("X", "*").replace(":", "/").replace("÷", "/")
        val = try_eval_expr(cleaned)
        if val is None or val < 0:
            return {"error": f"Phép tính khối lượng không hợp lệ: '{raw_str}'"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}
        old_qty = blk.qty
        blk.qty = float(val)
        blk.qty_expr = cleaned if any(op in cleaned for op in "+-*/()") else format_quantity(val)
        for a in blk.adjustments:
            if abs(float(a.qty) - float(old_qty)) < 1e-6:
                a.qty = blk.qty
                a.qty_expr = blk.qty_expr
        self._recalc_scan_result(res)
        res.reviewed = True
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def update_scan_row_adj_qty(self, idx: int, adj_idx: int, qty_expr_str: str) -> Dict[str, Any]:
        """Update quantity of a specific quy cách / adjustment sub-row on a scan preview item."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk or not (0 <= adj_idx < len(blk.adjustments)):
            return {"error": "Mục quy chuẩn không hợp lệ"}
        raw_str = str(qty_expr_str or "").strip()
        if not raw_str:
            return {"error": "Khối lượng không được để trống."}
        cleaned = raw_str.replace("×", "*").replace("x", "*").replace("X", "*").replace(":", "/").replace("÷", "/")
        val = try_eval_expr(cleaned)
        if val is None or val < 0:
            return {"error": f"Phép tính khối lượng không hợp lệ: '{raw_str}'"}
        adj = blk.adjustments[adj_idx]
        adj.qty = float(val)
        adj.qty_expr = cleaned if any(op in cleaned for op in "+-*/()") else format_quantity(val)
        if blk.is_composite_parent:
            total_qty = sum(float(a.qty or 0) for a in blk.adjustments)
            blk.qty = total_qty
            blk.qty_expr = format_quantity(total_qty) if total_qty > 0 else ""
        self._recalc_scan_result(res)
        res.reviewed = True
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def update_scan_row_price(self, idx: int, price_expr_str: str) -> Dict[str, Any]:
        """Update unit price directly on a scan preview row before importing (e.g. VLXD price)."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        raw_str = re.sub(r"(?:đ|vnđ|vnd)\b", "", str(price_expr_str or ""), flags=re.IGNORECASE).strip()
        if not raw_str:
            return {"error": "Đơn giá không được để trống."}
        cleaned = raw_str.replace("×", "*").replace("x", "*").replace("X", "*").replace(":", "/").replace("÷", "/")
        val = try_eval_expr(cleaned)
        if val is None:
            return {"error": f"Đơn giá không hợp lệ: '{price_expr_str}'"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}
        blk.price = float(val)
        blk.base_price = float(val)
        blk.price_expr = cleaned if any(op in cleaned for op in "+-*/%()") else ""
        self._recalc_scan_result(res)
        res.confidence = 1.0
        res.reviewed = True
        if not blk.code:
            res.review_reason = "Đã áp đơn giá thủ công (ngoài danh mục)"
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def apply_scan_row_article1_factor(self, idx: int, factor: float) -> Dict[str, Any]:
        """Apply an Article 1 QĐ 99/2026 multiplier onto a scan preview row's unit price."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk or blk.is_composite_parent:
            return {"error": "Không áp hệ số Điều 1 cho dòng này."}
        try:
            f_val = float(factor)
        except (TypeError, ValueError):
            return {"error": "Hệ số không hợp lệ"}
        if f_val <= 0:
            return {"error": "Hệ số phải lớn hơn 0"}
        err = self._apply_article1_factor_to_block(blk, f_val)
        if err:
            return {"error": err}
        self._recalc_scan_result(res)
        res.reviewed = True
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def update_scan_row_fields(self, idx: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Directly edit name, unit, qty/formula, unit price, coefficient, or section on a scan preview row."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}

        if "name" in payload:
            new_name = str(payload.get("name") or "").strip()
            if new_name:
                blk.name = new_name
        if "unit" in payload:
            blk.unit = str(payload.get("unit") or "").strip()
        if "section" in payload:
            sec = str(payload.get("section") or "").strip()
            if sec in ("I", "II.a", "III.a"):
                blk.section = sec
        if "qty_expr" in payload:
            raw_q = str(payload.get("qty_expr") or "").strip()
            if raw_q:
                cleaned_q = raw_q.replace("×", "*").replace("x", "*").replace("X", "*").replace(":", "/").replace("÷", "/")
                q_val = try_eval_expr(cleaned_q)
                if q_val is None or q_val < 0:
                    return {"error": f"Phép tính khối lượng không hợp lệ: '{raw_q}'"}
                old_qty = blk.qty
                blk.qty = float(q_val)
                blk.qty_expr = cleaned_q if any(op in cleaned_q for op in "+-*/()") else format_quantity(q_val)
                for a in blk.adjustments:
                    if abs(float(a.qty) - float(old_qty)) < 1e-6:
                        a.qty = blk.qty
                        a.qty_expr = blk.qty_expr
        if "price_expr" in payload:
            raw_p = re.sub(r"(?:đ|vnđ|vnd)\b", "", str(payload.get("price_expr") or ""), flags=re.IGNORECASE).strip()
            if raw_p:
                cleaned_p = raw_p.replace("×", "*").replace("x", "*").replace("X", "*").replace(":", "/").replace("÷", "/")
                p_val = try_eval_expr(cleaned_p)
                if p_val is None:
                    return {"error": f"Đơn giá không hợp lệ: '{raw_p}'"}
                blk.price = float(p_val)
                blk.base_price = float(p_val)
                blk.price_expr = cleaned_p if any(op in cleaned_p for op in "+-*/%()") else ""
        if "he_so_expr" in payload:
            raw_hs = str(payload.get("he_so_expr") or "").strip()
            if raw_hs:
                cleaned_hs = raw_hs.replace(",", ".").replace("×", "*").replace("x", "*").replace("X", "*")
                hs_val = try_eval_expr(cleaned_hs)
                if hs_val is None or hs_val <= 0:
                    return {"error": f"Hệ số không hợp lệ: '{raw_hs}'"}
                blk.he_so = float(hs_val)
                blk.he_so_expr = cleaned_hs if any(op in cleaned_hs for op in "+-*/()") else (format_expression_number(hs_val) if hs_val != 1.0 else "")
                for a in blk.adjustments:
                    a.he_so = blk.he_so
                    a.he_so_expr = blk.he_so_expr

        self._recalc_scan_result(res)
        res.confidence = 1.0
        res.reviewed = True
        if not blk.code and blk.price > 0:
            res.review_reason = "Đã áp giá thủ công"
        elif blk.code:
            res.review_reason = f"Đã áp mã {blk.code}"
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def get_scan_row_inspector(self, idx: int) -> Dict[str, Any]:
        """Return available QĐ46 adjustments (DC*) and PL02 tree sizes for a scan preview row."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"sizes": [], "adjustments": [], "code": ""}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"sizes": [], "adjustments": [], "code": ""}
        sizes, adjs = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        active_codes = {a.code.upper() for a in blk.adjustments if a.code}
        active_size_names = {a.name for a in blk.adjustments if a.item_type == "Quy cách"}

        adj_rows = []
        for a in adjs:
            acode = a.get("code", "")
            aname = a.get("name", "")
            vtype = str(a.get("value_type", "vnd"))
            aval = float(a.get("value", a.get("price", 0)) or 0)
            if vtype == "percent":
                badge = f"{aval:+.1f}%".replace(".0%", "%")
            elif vtype == "k_factor":
                badge = f"K={format_expression_number(aval)}"
            elif vtype == "percent_per_cm":
                badge = f"{aval:+.1f}%/cm"
            elif aval != 0:
                badge = format_currency(aval)
            else:
                badge = "Ghi chú"
            step_info = parse_step_adjustment(aname, value_type=vtype, unit=str(a.get("unit") or ""))
            adj_rows.append({
                "code": acode,
                "name": aname,
                "badge": badge,
                "is_checked": acode.upper() in active_codes,
                "has_step": bool(step_info),
                "step_label": f"Số bước ({format_expression_number(step_info['step_val'])}{step_info['unit_dim']})" if step_info else "",
            })

        size_rows = []
        for s_idx, s in enumerate(sizes):
            sname = s.get("name") or s.get("size_label") or f"Quy cách {s_idx + 1}"
            size_rows.append({
                "idx": s_idx,
                "name": sname,
                "unit": s.get("unit") or blk.unit or "cây",
                "price": float(s.get("price", 0) or 0),
                "price_display": format_currency(float(s.get("price", 0) or 0)),
                "is_active": sname in active_size_names or (s.get("code", "").upper() in active_codes if s.get("code") else False),
            })

        return {
            "code": blk.code or "",
            "sizes": size_rows,
            "adjustments": adj_rows,
        }

    def toggle_scan_row_adjustment(self, idx: int, adj_code: str, checked: bool, step_count: float = 1.0) -> Dict[str, Any]:
        """Toggle a QĐ46 DC* adjustment directly on a scan preview row."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}
        _, adjs = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        adj_dict = next((a for a in adjs if a.get("code", "").upper() == str(adj_code or "").upper()), None)
        if not adj_dict:
            return {"error": f"Không tìm thấy điều chỉnh '{adj_code}' cho mã {blk.code}."}

        if not checked:
            blk.adjustments = [a for a in blk.adjustments if a.code.upper() != adj_dict["code"].upper()]
        else:
            steps = float(step_count or 1.0)
            base_p = blk.base_price if (blk.base_price is not None and blk.base_price > 0) else blk.price
            adj_p, p_expr = compute_catalog_adjustment_value(
                adj_dict, base_p, step_count=abs(steps), is_negative_step=(steps < 0)
            )
            aname = adj_dict["name"]
            step_info = parse_step_adjustment(
                aname,
                value_type=str(adj_dict.get("value_type") or ""),
                unit=str(adj_dict.get("unit") or ""),
            )
            if step_info and (steps != 1.0 or step_info.get("is_bidirectional")):
                direction = "giảm" if steps < 0 else (step_info["direction"] or "tăng")
                aname = format_step_adj_name(
                    aname, direction, step_info["step_val"], step_info["unit_dim"], abs(steps), adj_p
                )
            elif steps != 1.0:
                aname = f"{aname} [{format_quantity(steps)} lần]"
            blk.adjustments = [a for a in blk.adjustments if a.code.upper() != adj_dict["code"].upper()]
            blk.adjustments.append(AdjustmentItem(
                name=aname,
                code=adj_dict["code"],
                unit=adj_dict.get("unit") or blk.unit,
                qty=blk.qty,
                qty_expr=blk.qty_expr,
                price=adj_p,
                price_expr=p_expr,
                he_so=blk.he_so if blk.he_so is not None else 1.0,
                he_so_expr=blk.he_so_expr,
                item_type="Điều chỉnh",
            ))

        blk.pricing_mode = self.project.pricing_mode
        self._refresh_block_name_for_mode(blk)
        self._recalc_scan_result(res)
        res.reviewed = True
        data = self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)
        data["inspector"] = self.get_scan_row_inspector(idx)
        return data

    def set_scan_row_size(self, idx: int, size_idx: int) -> Dict[str, Any]:
        """Select a PL02 tree/aquaculture size directly on a scan preview row."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        res = self._last_scan_results[idx]
        blk = res.block
        if not blk:
            return {"error": "Dòng chưa có block"}
        sizes, _ = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        if not (0 <= size_idx < len(sizes)):
            return {"error": "Quy cách không hợp lệ"}
        sz = sizes[size_idx]
        qty_val = blk.qty if blk.qty > 0 else 1.0
        blk.adjustments = [AdjustmentItem(
            name=sz.get("name") or sz.get("size_label") or "Quy cách",
            code=sz.get("code") or "",
            unit=sz.get("unit") or blk.unit or "cây",
            qty=qty_val,
            qty_expr=blk.qty_expr or format_quantity(qty_val),
            price=float(sz.get("price", 0) or 0),
            he_so=1.0,
            item_type="Quy cách",
        )]
        self._recalc_scan_result(res)
        res.confidence = 1.0
        res.reviewed = True
        data = self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)
        data["inspector"] = self.get_scan_row_inspector(idx)
        return data

    def add_scan_row(self, page_num: Optional[int] = None) -> Dict[str, Any]:
        """Insert a blank row into the current scan preview list for manual entry."""
        blk = MainItemBlock(
            stt="",
            name="Hạng mục mới (tự nhập)",
            code="",
            unit="m2",
            qty=1.0,
            qty_expr="1",
            price=0.0,
            base_price=0.0,
            section="II.a",
            he_so=self.project.he_so_nha_mac_dinh,
            he_so_expr=format_expression_number(self.project.he_so_nha_mac_dinh) if self.project.he_so_nha_mac_dinh != 1.0 else "",
            pricing_mode=self.project.pricing_mode,
        )
        new_res = MatchResult(
            raw_item={"ten_tai_san": "Hạng mục thêm thủ công"},
            block=blk,
            confidence=0.0,
            explanation="Thêm thủ công — chọn mã đơn giá hoặc nhập đơn giá",
            display_name=blk.name,
            display_unit=blk.unit,
            display_qty=blk.qty,
            display_qty_expr=blk.qty_expr,
            display_price=0.0,
            display_line_amount=0.0,
            display_adjustment_amount=0.0,
            source_page=int(page_num) if page_num else None,
        )
        self._last_scan_results.append(new_res)
        data = self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)
        data["new_idx"] = len(self._last_scan_results) - 1
        return data

    def delete_scan_row(self, idx: int) -> Dict[str, Any]:
        """Delete a row from the scan preview list."""
        if not (0 <= idx < len(self._last_scan_results)):
            return {"error": "Dòng không hợp lệ"}
        self._last_scan_results.pop(idx)
        return self._serialize_scan_results(self._last_scan_general_info, self._last_scan_results)

    def _push_scan_status(self, msg: str) -> None:
        logger.info("Scan API: %s", msg)
        if self._window is None:
            return
        try:
            with self._status_js_lock:
                self._window.evaluate_js(f"if (window.updateScanStatus) window.updateScanStatus({json.dumps(msg)});")
        except Exception:
            pass

    def _run_gemini_two_step_scan(
        self,
        file_path: Path,
        on_status: Any,
        cancel_event: Any,
    ):
        cfg = load_user_config()
        ordered_keys = get_ordered_gemini_api_keys(cfg)
        if not ordered_keys:
            raise RuntimeError("Chưa cấu hình Gemini API Key trong mục Cài đặt.")
        with GeminiApiClient(
            api_key=ordered_keys[0],
            api_keys=ordered_keys,
            model=str(cfg.get("gemini_model") or "gemini-3.5-flash-lite"),
            enable_fallback=bool(cfg.get("gemini_fallback", True)),
            usd_vnd_rate=float(cfg.get("usd_vnd_rate", 25500) or 25500),
        ) as client:
            self._active_gemini_client = client
            try:
                step1_data, u1 = client.extract_bbkd_from_file(
                    file_path, self.repo, on_status=on_status, cancel_event=cancel_event
                )
                on_status("Đang đối soát danh mục & kiểm tra điều chỉnh tăng/giảm…")
                general_info, results = build_results_from_step1(
                    step1_data,
                    self.repo,
                    default_he_so_nha=self.project.he_so_nha_mac_dinh,
                    pricing_mode=self.project.pricing_mode,
                )
                u2_vnd = 0.0
                try:
                    adj_map, u2 = client.select_adjustments_batch(
                        results, self.repo, on_status=on_status, cancel_event=cancel_event
                    )
                    u2_vnd = float(u2.vnd or 0.0)
                    apply_step2_adjustments(results, adj_map, self.repo, pricing_mode=self.project.pricing_mode)
                except GeminiCancelledError:
                    raise
                except Exception:
                    logger.warning("Step 2 adjustments skipped", exc_info=True)
                    from core.matching.post_processors import sanitize_step2_adjustments
                    sanitize_step2_adjustments(results, self.repo, pricing_mode=self.project.pricing_mode)
                    on_status("Google đang quá tải ở bước xét tăng/giảm — giữ nguyên kết quả Bước 1…")
                return general_info, results, int(round(u1.vnd + u2_vnd))
            finally:
                self._active_gemini_client = None

    def _scan_single_file_for_batch(self, file_path: Path, on_status: Any, cancel_event: Any):
        return self._run_gemini_two_step_scan(file_path, on_status=on_status, cancel_event=cancel_event)

    def scan_bbkd_api(self, file_path: str) -> Dict[str, Any]:
        p = Path(file_path)
        self._last_scan_file_path = p
        self._active_batch_item_id = ""
        self._scan_page_cache.clear()
        self._scan_cancel_event.clear()

        try:
            general_info, results, usage_vnd = self._run_gemini_two_step_scan(
                p, on_status=self._push_scan_status, cancel_event=self._scan_cancel_event
            )
            data = self._serialize_scan_results(general_info, results)
            data["usage_vnd"] = usage_vnd
            data["total_pages"] = self._get_scan_file_page_count(p)
            return data
        except GeminiCancelledError as exc:
            return {"error": str(exc), "cancelled": True}
        except Exception as exc:
            logger.exception("Scan API failed")
            return {"error": str(exc)}

    # ------------------------------------------------------------------
    # Batch Scan Queue (Quét hàng loạt nhiều hộ chạy nền + checkpoint)
    # ------------------------------------------------------------------
    def get_batch_queue_state(self) -> Dict[str, Any]:
        return self._batch_queue.set_project(self.current_project_file)

    def pick_batch_scan_files(self) -> Dict[str, Any]:
        if self._window is None:
            return {"cancelled": True, "queue": self._batch_queue.get_snapshot()}
        import webview
        res = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=True,
            file_types=("Biên bản kiểm đếm (*.pdf;*.png;*.jpg;*.jpeg)", "Tất cả file (*.*)"),
        )
        if not res:
            return {"cancelled": True, "queue": self._batch_queue.get_snapshot()}
        paths = [str(p) for p in (res if isinstance(res, (list, tuple)) else [res]) if p]
        self._batch_queue.set_project(self.current_project_file)
        snap = self._batch_queue.add_files(paths)
        return {"cancelled": False, "queue": snap}

    def add_batch_scan_files(self, file_paths: List[str]) -> Dict[str, Any]:
        self._batch_queue.set_project(self.current_project_file)
        return self._batch_queue.add_files(file_paths)

    def start_batch_scan(self) -> Dict[str, Any]:
        cfg = load_user_config()
        if not get_ordered_gemini_api_keys(cfg):
            return {"ok": False, "error": "Chưa cấu hình Gemini API Key trong mục Cài đặt.", "queue": self._batch_queue.get_snapshot()}
        self._batch_queue.set_project(self.current_project_file)
        snap = self._batch_queue.start()
        return {"ok": True, "queue": snap}

    def stop_batch_scan(self) -> Dict[str, Any]:
        snap = self._batch_queue.stop()
        client = self._active_gemini_client
        if client is not None:
            try:
                client.abort()
            except Exception:
                pass
        return {"ok": True, "queue": snap}

    def retry_batch_scan_failed(self) -> Dict[str, Any]:
        cfg = load_user_config()
        if not get_ordered_gemini_api_keys(cfg):
            return {"ok": False, "error": "Chưa cấu hình Gemini API Key trong mục Cài đặt.", "queue": self._batch_queue.get_snapshot()}
        snap = self._batch_queue.retry_failed()
        return {"ok": True, "queue": snap}

    def remove_batch_scan_item(self, item_id: str) -> Dict[str, Any]:
        return self._batch_queue.remove_item(item_id)

    def clear_batch_scan_completed(self) -> Dict[str, Any]:
        return self._batch_queue.clear_completed()

    def clear_batch_scan_all(self) -> Dict[str, Any]:
        return self._batch_queue.clear_all()

    def open_batch_item_for_review(self, item_id: str) -> Dict[str, Any]:
        """Load a completed batch queue item into the main scan review table + PDF viewer."""
        item = self._batch_queue.get_item(item_id)
        if item is None:
            return {"error": "Không tìm thấy mục trong hàng đợi."}
        if item.status not in ("ready", "applied"):
            return {"error": "Mục này chưa quét xong để duyệt."}
        results = deserialize_match_results(
            item.results_data,
            default_house_coefficient=self.project.he_so_nha_mac_dinh,
        )
        p = Path(item.file_path)
        self._last_scan_file_path = p if p.exists() else None
        self._active_batch_item_id = item.item_id
        self._scan_page_cache.clear()
        data = self._serialize_scan_results(item.general_info, results)
        data["batch_item_id"] = item.item_id
        data["owner_name"] = item.owner_name
        data["file_path"] = item.file_path
        data["file_name"] = item.file_name
        data["total_pages"] = self._get_scan_file_page_count(p) if p.exists() else 0
        return data

    def check_scan_owner_conflict(self, owner_name: Optional[str] = None) -> Dict[str, Any]:
        """Check whether the scanned owner_name matches an existing household in the project."""
        import unicodedata

        def _norm(s: str) -> str:
            raw = str(s or "").strip()
            n = unicodedata.normalize("NFD", raw)
            out = "".join(c for c in n if unicodedata.category(c) != "Mn").replace("đ", "d").replace("Đ", "D")
            return re.sub(r"\s+", " ", out).strip().lower()

        raw_name = str(owner_name if owner_name is not None else (self._last_scan_general_info.get("chu_ho") or "")).strip()
        if not raw_name or re.match(r"^h[ộo]\s*d[âa]n\s*(?:s[ốo]\s*)?\d*$", raw_name, re.IGNORECASE):
            return {"conflict": False, "owner_name": raw_name}
        target_norm = _norm(raw_name)
        for idx, hh in enumerate(self.project.households, 1):
            if _norm(hh.owner_name) == target_norm:
                return {
                    "conflict": True,
                    "owner_name": raw_name,
                    "existing_household": {
                        "id": hh.id,
                        "index": idx,
                        "owner_name": hh.owner_name,
                        "block_count": len(hh.blocks),
                    },
                }
        return {"conflict": False, "owner_name": raw_name}

    def import_scan_results(
        self,
        selected_indices: List[int],
        target_mode: str = "current",
        target_household_id: str = "",
        batch_item_id: str = "",
    ) -> Dict[str, Any]:
        if not self._last_scan_results or not selected_indices:
            return self._build_state()
        self._push_undo()
        info = self._last_scan_general_info
        mode = str(target_mode or "current").strip().lower()

        if mode == "new":
            hh = Household(
                owner_name=str(info.get("chu_ho") or f"Hộ dân số {len(self.project.households) + 1}").strip(),
                owner_cccd=str(info.get("cccd") or "").strip(),
                owner_cccd_issue_date=str(info.get("ngay_cap_cccd") or "").strip(),
                owner_address=str(info.get("dia_chi") or "Tỉnh Hà Tĩnh").strip(),
                owner_phone=str(info.get("so_dien_thoai") or "").strip(),
                default_house_coefficient=self.project.he_so_nha_mac_dinh,
            )
            self.project.households.append(hh)
            self.project.active_household_id = hh.id
        elif mode in ("overwrite", "append") and target_household_id:
            hh = next((h for h in self.project.households if h.id == target_household_id), self.active_hh)
            self.project.active_household_id = hh.id
            if mode == "overwrite":
                hh.blocks = []
            if info.get("cccd") and not hh.owner_cccd:
                hh.owner_cccd = str(info["cccd"]).strip()
            if info.get("dia_chi") and (not hh.owner_address or hh.owner_address == "Tỉnh Hà Tĩnh"):
                hh.owner_address = str(info["dia_chi"]).strip()
            if info.get("so_dien_thoai") and not hh.owner_phone:
                hh.owner_phone = str(info["so_dien_thoai"]).strip()
        else:
            hh = self.active_hh
            if info.get("chu_ho") and (not hh.owner_name or hh.owner_name.startswith("Hộ dân số")):
                hh.owner_name = str(info["chu_ho"]).strip()
            if info.get("cccd") and not hh.owner_cccd:
                hh.owner_cccd = str(info["cccd"]).strip()
            if info.get("dia_chi") and (not hh.owner_address or hh.owner_address == "Tỉnh Hà Tĩnh"):
                hh.owner_address = str(info["dia_chi"]).strip()
            if info.get("so_dien_thoai") and not hh.owner_phone:
                hh.owner_phone = str(info["so_dien_thoai"]).strip()

        if self._last_scan_file_path and self._last_scan_file_path.exists():
            hh.source_pdf_path = str(self._last_scan_file_path)

        for idx in selected_indices:
            if 0 <= idx < len(self._last_scan_results):
                res = self._last_scan_results[idx]
                if res.block:
                    blk = copy.deepcopy(res.block)
                    blk.id = str(uuid.uuid4())
                    blk.pricing_mode = self.project.pricing_mode
                    blk.source_page = res.source_page
                    blk.source_y = res.source_y
                    blk.source_y_top = res.source_y_top
                    blk.source_y_bottom = res.source_y_bottom
                    hh.blocks.append(blk)

        active_bid = str(batch_item_id or self._active_batch_item_id or "").strip()
        if active_bid:
            self._batch_queue.mark_applied(
                active_bid,
                household_id=hh.id,
                household_name=hh.owner_name or "Hộ dân",
                updated_results=self._last_scan_results,
            )
            self._active_batch_item_id = ""

        self._mark_dirty()
        return self._build_state()

    def pick_household_pdf(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        """Attach a BBKĐ PDF/image to the active household for side-by-side review in the workspace."""
        target = file_path
        if not target:
            picked = self.pick_scan_file()
            if picked.get("cancelled") or not picked.get("path"):
                return {"cancelled": True, "state": self._build_state()}
            target = picked["path"]
        p = Path(target)
        if not p.exists():
            return {"cancelled": True, "error": f"Không tìm thấy file: {p.name}", "state": self._build_state()}
        self.active_hh.source_pdf_path = str(p)
        self._mark_dirty()
        return {
            "cancelled": False,
            "path": str(p),
            "name": p.name,
            "total_pages": self._get_scan_file_page_count(p),
            "state": self._build_state(),
        }

    def render_household_pdf_page(self, page_num: int = 1, dpi: int = 135) -> Dict[str, Any]:
        """Render a page of the active household's attached BBKĐ PDF/image for the workspace right pane."""
        pdf_path = self.active_hh.source_pdf_path
        if not pdf_path:
            return {"error": "Hộ này chưa gắn file PDF/ảnh biên bản kiểm đếm."}
        p = Path(pdf_path)
        if not p.exists():
            return {"error": f"Không tìm thấy file gốc: {p.name}. Bấm 'Chọn PDF' để chỉ lại đường dẫn."}
        return self.render_scan_page(page_num=page_num, dpi=dpi, file_path=str(p))
