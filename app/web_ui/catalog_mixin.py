"""Catalog search and block adjustment/size inspector for WebViewBridge."""
from __future__ import annotations

from typing import Any, Dict, List

from core.auto_matcher import compute_catalog_adjustment_value
from core.calculator import (
    eval_expr,
    format_currency,
    format_expression_number,
    format_quantity,
)
from core.models import AdjustmentItem
from data.catalog_repo import format_step_adj_name, parse_step_adjustment


class CatalogInspectorMixin:
    """Right-panel catalog search and live context inspector for blocks."""

    def search_catalog(self, query: str = "", pl_filter: str = "all", limit: int = 60) -> List[Dict[str, Any]]:
        items = self.repo.search(query.strip(), category_filter=pl_filter or "all", limit=int(limit or 60))
        out = []
        for it in items:
            price = float(it.get("price", 0) or 0)
            price_str = format_currency(price) if price > 0 else "Theo quy cách"
            unit = str(it.get("unit") or "").strip()
            raw_name = str(it.get("name") or "").strip()
            short_name = raw_name if len(raw_name) <= 88 else raw_name[:85].rstrip() + "…"
            out.append({
                "code": it["code"],
                "name": raw_name,
                "short_name": short_name,
                "unit": unit,
                "price": price,
                "price_display": f"{price_str} / {unit}" if unit and price > 0 else price_str,
                "pl": it.get("pl", ""),
                "group": it.get("group", ""),
            })
        return out

    def get_block_inspector(self, block_id: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return {"block": None, "sizes": [], "adjustments": []}
        cat_item = self.repo.resolve_catalog_item(blk)
        sizes, adjs = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        active_by_code = {a.code.upper(): a for a in blk.adjustments if a.code}
        base_p = blk.base_price if (blk.base_price is not None and blk.base_price > 0) else blk.price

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
            active_adj = active_by_code.get(acode.upper())
            saved_steps = 1.0
            if active_adj is not None and step_info:
                import re as _re
                m_cnt = _re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*lần", active_adj.name or "", _re.IGNORECASE)
                if m_cnt:
                    try:
                        saved_steps = float(m_cnt.group(1).replace(",", "."))
                    except ValueError:
                        saved_steps = 1.0
                    if active_adj.price < 0 and aval > 0:
                        saved_steps = -abs(saved_steps)
                elif aval != 0 and vtype == "vnd":
                    ratio = round(float(active_adj.price or 0) / aval, 2)
                    if ratio != 0:
                        saved_steps = ratio
            adj_rows.append({
                "code": acode,
                "name": aname,
                "badge": badge,
                "value_type": vtype,
                "is_checked": active_adj is not None,
                "has_step": bool(step_info),
                "step_count": saved_steps,
                "step_label": f"Số bước ({format_expression_number(step_info['step_val'])}{step_info['unit_dim']}/bước)" if step_info else "",
            })

        size_rows = []
        for idx, s in enumerate(sizes):
            size_rows.append({
                "idx": idx,
                "name": s.get("name") or s.get("size_label") or f"Quy cách {idx + 1}",
                "unit": s.get("unit") or blk.unit or "cây",
                "price": float(s.get("price", 0) or 0),
                "price_display": format_currency(float(s.get("price", 0) or 0)),
            })

        return {
            "block": {
                "id": blk.id,
                "code": (cat_item["code"] if cat_item else blk.code) or "Tự do",
                "name": blk.name,
                "pricing_mode": blk.pricing_mode,
                "base_price_display": format_currency(base_p),
                "net_price_display": format_currency(blk.net_unit_price),
                "has_merged": any(blk.is_adjustment_merged(a) for a in blk.adjustments),
            },
            "sizes": size_rows,
            "adjustments": adj_rows,
        }

    def toggle_block_adjustment(self, block_id: str, adj_code: str, checked: bool, step_count: float = 1.0) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return self._build_state()
        _, adjs = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        adj_dict = next((a for a in adjs if a.get("code", "").upper() == adj_code.upper()), None)
        if not adj_dict:
            return self._build_state()

        self._push_undo()
        if not checked:
            blk.adjustments = [a for a in blk.adjustments if a.code.upper() != adj_code.upper()]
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
            blk.adjustments = [a for a in blk.adjustments if a.code.upper() != adj_code.upper()]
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

        self._refresh_block_name_for_mode(blk)
        self._mark_dirty()
        return {"state": self._build_state(), "inspector": self.get_block_inspector(block_id)}

    def add_block_size(self, block_id: str, size_idx: int, qty_str: str = "1") -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return self._build_state()
        sizes, _ = self.repo.get_specific_sizes_and_adjs_for_block(blk)
        if not (0 <= size_idx < len(sizes)):
            return self._build_state()
        sz = sizes[size_idx]
        qty_val, _ = eval_expr(str(qty_str or "1"))
        if qty_val <= 0:
            qty_val = 1.0
        self._push_undo()
        blk.adjustments.append(AdjustmentItem(
            name=sz.get("name") or sz.get("size_label") or "Quy cách",
            code=sz.get("code") or "",
            unit=sz.get("unit") or blk.unit or "cây",
            qty=qty_val,
            qty_expr=format_quantity(qty_val),
            price=float(sz.get("price", 0) or 0),
            he_so=1.0,
            item_type="Quy cách",
        ))
        self._mark_dirty()
        return {"state": self._build_state(), "inspector": self.get_block_inspector(block_id)}
