"""Household CRUD, ngoài mốc sections, table row CRUD, and Article 1 factors for WebViewBridge."""
from __future__ import annotations

import copy
import uuid
from typing import Any, Dict, List, Optional

from core.calculator import (
    eval_expr,
    format_expression_number,
    format_quantity,
    try_eval_expr,
)
from core.matching.post_processors import format_tum_display_name
from core.models import (
    AdjustmentItem,
    Household,
    MainItemBlock,
    is_sec_ii,
    is_sec_iii,
)


class HouseholdAndRowsMixin:
    """Household management, ngoài mốc sections, row operations, and Article 1 multipliers."""

    # ------------------------------------------------------------------
    # Household CRUD
    # ------------------------------------------------------------------
    def select_household(self, hh_id: str) -> Dict[str, Any]:
        for hh in self.project.households:
            if hh.id == hh_id:
                self.project.active_household_id = hh.id
                break
        return self._build_state()

    def add_household(self) -> Dict[str, Any]:
        self._push_undo()
        idx = len(self.project.households) + 1
        hh = Household(
            owner_name=f"Hộ dân số {idx}",
            owner_address="Tỉnh Hà Tĩnh",
            default_house_coefficient=self.project.he_so_nha_mac_dinh,
        )
        self.project.households.append(hh)
        self.project.active_household_id = hh.id
        self._mark_dirty()
        return self._build_state()

    def duplicate_household(self, hh_id: str) -> Dict[str, Any]:
        src = next((h for h in self.project.households if h.id == hh_id), None)
        if not src:
            return self._build_state()
        self._push_undo()
        cloned = Household.from_dict(src.to_dict(), default_house_coefficient=self.project.he_so_nha_mac_dinh)
        cloned.id = str(uuid.uuid4())
        cloned.owner_name = f"{src.owner_name} (Bản sao)"
        for b in cloned.blocks:
            b.id = str(uuid.uuid4())
        self.project.households.append(cloned)
        self.project.active_household_id = cloned.id
        self._mark_dirty()
        return self._build_state()

    def delete_household(self, hh_id: str) -> Dict[str, Any]:
        if len(self.project.households) <= 1:
            return self._build_state()
        self._push_undo()
        self.project.households = [h for h in self.project.households if h.id != hh_id]
        self._ensure_active_household()
        self._mark_dirty()
        return self._build_state()

    def update_household_meta(self, meta: Dict[str, Any]) -> Dict[str, Any]:
        hh = self.active_hh
        updates: Dict[str, str] = {}
        for k in ("owner_name", "owner_cccd", "owner_cccd_issue_date", "owner_address", "owner_phone", "so_bbkd", "so_bbag"):
            if k in meta:
                val = str(meta[k] or "").strip()
                if getattr(hh, k) != val:
                    updates[k] = val
        if updates:
            self._push_undo()
            for k, val in updates.items():
                setattr(hh, k, val)
            self._mark_dirty()
        return self._build_state()

    def add_ngoai_moc_section(self, sec_prefix: str = "II", rate_pct: float = 70.0, custom_name: str = "") -> Dict[str, Any]:
        self._push_undo()
        hh = self.active_hh
        prefix = "III" if str(sec_prefix).strip().upper().startswith("III") else "II"
        rate = max(0.01, float(rate_pct) / 100.0)
        existing = set(hh.get_active_ngoai_moc_sections(prefix))
        sec_code = f"{prefix}.b"
        for ch in "bcdefghij":
            cand = f"{prefix}.{ch}"
            if cand not in existing:
                sec_code = cand
                break
        pct_str = format_expression_number(float(rate_pct))
        name = custom_name.strip() or f"Tài sản ngoài mốc (hỗ trợ {pct_str}%)"
        hh.add_ngoai_moc_section(sec_code, name, rate)
        self._mark_dirty()
        return self._build_state()

    def edit_ngoai_moc_section(self, sec_code: str, rate_pct: float = 70.0, custom_name: str = "") -> Dict[str, Any]:
        self._push_undo()
        hh = self.active_hh
        rate = max(0.01, float(rate_pct) / 100.0)
        if custom_name.strip():
            hh.section_names[sec_code] = custom_name.strip()
        hh.set_section_coefficient(sec_code, rate)
        self._mark_dirty()
        return self._build_state()

    def remove_ngoai_moc_section(self, sec_code: str) -> Dict[str, Any]:
        self._push_undo()
        self.active_hh.remove_ngoai_moc_section(sec_code)
        self._mark_dirty()
        return self._build_state()

    # ------------------------------------------------------------------
    # Row Context Actions (Duplicate, Copy/Paste, Switch Section, Apply Code, Clear)
    # ------------------------------------------------------------------
    def duplicate_row(self, block_id: str) -> Dict[str, Any]:
        blocks = self.active_hh.blocks
        idx = next((i for i, b in enumerate(blocks) if b.id == block_id), -1)
        if idx < 0:
            return self._build_state()
        self._push_undo()
        cloned = copy.deepcopy(blocks[idx])
        cloned.id = str(uuid.uuid4())
        blocks.insert(idx + 1, cloned)
        self._mark_dirty()
        return self._build_state()

    def copy_row(self, block_id: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return {"ok": False}
        self._copied_block_dict = blk.to_dict()
        self._copied_adjs_list = [a.to_dict() for a in blk.adjustments]
        return {"ok": True, "name": blk.name, "adj_count": len(self._copied_adjs_list)}

    def paste_row(self, after_block_id: Optional[str] = None) -> Dict[str, Any]:
        if not self._copied_block_dict:
            return self._build_state()
        self._push_undo()
        cloned = MainItemBlock.from_dict(
            copy.deepcopy(self._copied_block_dict),
            default_house_he_so=self.active_hh.default_house_coefficient,
        )
        cloned.id = str(uuid.uuid4())
        cloned.pricing_mode = self.project.pricing_mode
        blocks = self.active_hh.blocks
        if after_block_id:
            idx = next((i for i, b in enumerate(blocks) if b.id == after_block_id), -1)
            if idx >= 0:
                blocks.insert(idx + 1, cloned)
            else:
                blocks.append(cloned)
        else:
            blocks.append(cloned)
        self._mark_dirty()
        return self._build_state()

    def paste_adjustments(self, target_block_id: str) -> Dict[str, Any]:
        blk = self._find_block(target_block_id)
        if not blk or not self._copied_adjs_list:
            return self._build_state()
        self._push_undo()
        for a_dict in self._copied_adjs_list:
            adj = AdjustmentItem.from_dict(copy.deepcopy(a_dict))
            adj.qty = blk.qty
            adj.qty_expr = blk.qty_expr
            adj.he_so = blk.he_so if blk.he_so is not None else 1.0
            blk.adjustments.append(adj)
        self._refresh_block_name_for_mode(blk)
        self._mark_dirty()
        return self._build_state()

    def switch_block_section(self, block_id: str, target_section: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk or not target_section:
            return self._build_state()
        self._push_undo()
        self.active_hh.update_block_for_section(blk, target_section)
        self._mark_dirty()
        return self._build_state()

    def bulk_switch_block_section(self, block_ids: List[str], target_section: str) -> Dict[str, Any]:
        """Move multiple main blocks to another section in a single undoable step."""
        ids = {str(x) for x in (block_ids or []) if str(x).strip()}
        if not ids or not target_section:
            return self._build_state()
        targets = [b for b in self.active_hh.blocks if b.id in ids]
        if not targets:
            return self._build_state()
        self._push_undo()
        for blk in targets:
            self.active_hh.update_block_for_section(blk, target_section)
        self._mark_dirty()
        return self._build_state()

    def bulk_delete_blocks(self, block_ids: List[str]) -> Dict[str, Any]:
        """Delete multiple main blocks in a single undoable step."""
        ids = {str(x) for x in (block_ids or []) if str(x).strip()}
        if not ids:
            return self._build_state()
        before = len(self.active_hh.blocks)
        kept = [b for b in self.active_hh.blocks if b.id not in ids]
        if len(kept) == before:
            return self._build_state()
        self._push_undo()
        self.active_hh.blocks = kept
        self._mark_dirty()
        return self._build_state()

    def apply_catalog_to_block(self, block_id: str, code: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        cat_item = self.repo.get_item_by_code(code)
        if not blk or not cat_item:
            return self._build_state()
        self._push_undo()
        is_pl02 = cat_item.get("pl") == "PL02"
        price = float(cat_item.get("price", 0.0) or 0.0)
        blk.code = cat_item["code"]
        blk.name = cat_item["name"]
        blk.unit = cat_item.get("unit") or blk.unit
        blk.price = price
        blk.base_price = price
        blk.price_expr = ""
        blk.raw_item = dict(cat_item)
        if is_pl02 and not is_sec_iii(blk.section):
            blk.section = "III.a"
            blk.he_so = 1.0
            blk.he_so_expr = ""
        elif not is_pl02 and not is_sec_ii(blk.section):
            blk.section = "II.a"
            blk.he_so = self.active_hh.default_house_coefficient
        self._refresh_block_name_for_mode(blk)
        self._mark_dirty()
        return self._build_state()

    def resynthesize_block_name(self, block_id: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return self._build_state()
        self._push_undo()
        self._refresh_block_name_for_mode(blk)
        self._mark_dirty()
        return self._build_state()

    def clear_all_rows(self) -> Dict[str, Any]:
        if not self.active_hh.blocks:
            return self._build_state()
        self._push_undo()
        self.active_hh.blocks.clear()
        self._mark_dirty()
        return self._build_state()

    # ------------------------------------------------------------------
    # Table Row CRUD & Inline Editing
    # ------------------------------------------------------------------
    def add_catalog_item(self, code: str, qty_str: str = "1", section: Optional[str] = None) -> Dict[str, Any]:
        cat_item = self.repo.get_item_by_code(code)
        if not cat_item:
            return self._build_state()
        self._push_undo()
        qty_val, _ = eval_expr(str(qty_str or "1"))
        if qty_val <= 0:
            qty_val = 1.0
        is_pl02 = cat_item.get("pl") == "PL02"
        sec = section or ("III.a" if is_pl02 else "II.a")
        he_so = 1.0 if is_pl02 else self.active_hh.default_house_coefficient
        price = float(cat_item.get("price", 0.0) or 0.0)
        blk = MainItemBlock(
            name=cat_item["name"],
            code=cat_item["code"],
            unit=cat_item.get("unit") or ("cây" if is_pl02 else "m²"),
            qty=qty_val,
            qty_expr=str(qty_str).strip() if any(c in str(qty_str) for c in "+-*/xX×÷:()") else format_quantity(qty_val),
            price=price,
            base_price=price,
            raw_item=dict(cat_item),
            section=sec,
            he_so=he_so,
            he_so_expr=format_expression_number(he_so) if he_so != 1.0 else "",
            pricing_mode=self.project.pricing_mode,
        )
        self._refresh_block_name_for_mode(blk)
        self.active_hh.blocks.append(blk)
        self._mark_dirty()
        return {"block_id": blk.id, "state": self._build_state()}

    def add_blank_row(self, section: str = "II.a") -> Dict[str, Any]:
        self._push_undo()
        he_so = self.active_hh.default_house_coefficient if is_sec_ii(section) else 1.0
        blk = MainItemBlock(
            name="Hạng mục mới (nhấp đúp để sửa)",
            code="",
            unit="m²",
            qty=1.0,
            qty_expr="1",
            price=0.0,
            base_price=0.0,
            section=section,
            he_so=he_so,
            pricing_mode=self.project.pricing_mode,
        )
        self._refresh_block_name_for_mode(blk)
        self.active_hh.blocks.append(blk)
        self._mark_dirty()
        return {"block_id": blk.id, "state": self._build_state()}

    def update_cell(self, row_type: str, block_id: str, adj_id: str, field: str, raw_value: str) -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return self._build_state()
        target: Any = blk if row_type == "MAIN" else self._find_adjustment(blk, adj_id)
        if target is None:
            return self._build_state()

        val_str = str(raw_value or "").strip()

        if field == "name":
            if target.name == val_str:
                return self._build_state()
            self._push_undo()
            target.name = val_str
        elif field == "unit":
            if target.unit == val_str:
                return self._build_state()
            self._push_undo()
            target.unit = val_str
        elif field == "notes":
            if target.notes == val_str:
                return self._build_state()
            self._push_undo()
            target.notes = val_str
        elif field == "qty":
            num = try_eval_expr(val_str)
            if num is None or num < 0:
                return {**self._build_state(), "error": f"Khối lượng không hợp lệ: '{val_str}'"}
            self._push_undo()
            old_qty = float(target.qty or 0.0)
            target.qty = num
            target.qty_expr = val_str
            if row_type == "MAIN" and not blk.is_composite_parent:
                for adj in blk.adjustments:
                    if abs(float(adj.qty or 0.0) - old_qty) < 1e-6:
                        adj.qty = num
                        adj.qty_expr = val_str
            self._refresh_block_name_for_mode(blk)
        elif field == "price":
            num = try_eval_expr(val_str)
            if num is None:
                return {**self._build_state(), "error": f"Đơn giá không hợp lệ: '{val_str}'"}
            self._push_undo()
            target.price = num
            target.price_expr = val_str if any(c in val_str for c in "+-*/xX×÷:%()") else ""
            if row_type == "MAIN":
                blk.base_price = num
        elif field == "he_so":
            num = try_eval_expr(val_str)
            if num is None or num <= 0:
                return {**self._build_state(), "error": f"Hệ số không hợp lệ (phải > 0): '{val_str}'"}
            self._push_undo()
            old_hs = float(target.he_so if target.he_so is not None else 1.0)
            target.he_so = num
            target.he_so_expr = val_str if any(c in val_str for c in "+-*/xX×÷:()") else format_expression_number(num)
            if row_type == "MAIN" and not blk.is_composite_parent:
                for adj in blk.adjustments:
                    adj_hs = float(adj.he_so if adj.he_so is not None else old_hs)
                    if abs(adj_hs - old_hs) < 1e-6:
                        adj.he_so = num
                        adj.he_so_expr = target.he_so_expr
        else:
            return self._build_state()

        self._mark_dirty()
        return self._build_state()

    def delete_row(self, row_type: str, block_id: str, adj_id: str = "") -> Dict[str, Any]:
        blk = self._find_block(block_id)
        if not blk:
            return self._build_state()
        self._push_undo()
        if row_type == "MAIN":
            self.active_hh.blocks = [b for b in self.active_hh.blocks if b.id != block_id]
        elif row_type == "ADJ":
            try:
                idx = int(adj_id)
                if 0 <= idx < len(blk.adjustments):
                    blk.adjustments.pop(idx)
            except (TypeError, ValueError):
                pass
            self._refresh_block_name_for_mode(blk)
        self._mark_dirty()
        return self._build_state()

    def move_row(self, row_type: str, block_id: str, adj_id: str, direction: str) -> Dict[str, Any]:
        blocks = self.active_hh.blocks
        delta = -1 if direction == "up" else 1
        if row_type == "MAIN":
            idx = next((i for i, b in enumerate(blocks) if b.id == block_id), -1)
            if 0 <= idx < len(blocks):
                hh = self.active_hh
                has_nm_ii = hh.is_ngoai_moc_active("II")
                has_nm_iii = hh.is_ngoai_moc_active("III")

                def _eff_sec(b: MainItemBlock) -> str:
                    s = str(b.section)
                    if is_sec_ii(s):
                        return "II" if not has_nm_ii else ("II.a" if s in ("II", "II.a") else s)
                    if is_sec_iii(s):
                        return "III" if not has_nm_iii else ("III.a" if s in ("III", "III.a") else s)
                    return s

                cur_sec = _eff_sec(blocks[idx])
                same_sec_indices = [i for i, b in enumerate(blocks) if _eff_sec(b) == cur_sec]
                pos = same_sec_indices.index(idx)
                new_pos = pos + delta
                if 0 <= new_pos < len(same_sec_indices):
                    target_idx = same_sec_indices[new_pos]
                    self._push_undo()
                    blocks[idx], blocks[target_idx] = blocks[target_idx], blocks[idx]
                    self._mark_dirty()
        elif row_type == "ADJ":
            blk = self._find_block(block_id)
            if blk:
                adjs = blk.adjustments
                try:
                    idx = int(adj_id)
                except (TypeError, ValueError):
                    idx = -1
                new_idx = idx + delta
                if 0 <= idx < len(adjs) and 0 <= new_idx < len(adjs):
                    self._push_undo()
                    adjs[idx], adjs[new_idx] = adjs[new_idx], adjs[idx]
                    self._mark_dirty()
        return self._build_state()

    # ------------------------------------------------------------------
    # Article 1 QĐ 99/2026 Multipliers
    # ------------------------------------------------------------------
    def _apply_article1_factor_to_block(self, blk: MainItemBlock, factor: float) -> Optional[str]:
        """Multiply a block's catalog unit price by a QĐ 99/2026 Article 1 factor without changing K_kv."""
        cat = self.repo.get_item_by_code(blk.code) if blk.code else None
        orig = (
            float(cat["price"])
            if (cat and float(cat.get("price") or 0) > 0)
            else float((blk.raw_item or {}).get("price") or blk.base_price or blk.price or 0.0)
        )
        if orig <= 0:
            return "Dòng chưa có đơn giá gốc để áp hệ số Điều 1."
        if abs(factor - 1.0) < 1e-6:
            blk.price = orig
            blk.base_price = orig
            blk.price_expr = ""
        else:
            blk.price = round(orig * factor)
            blk.base_price = blk.price
            blk.price_expr = f"{int(round(orig))}*{factor:g}"
            if abs(factor - 0.7) < 1e-6:
                blk.name = format_tum_display_name(blk.name)
        return None

    def apply_block_article1_factor(self, block_id: str, factor: float) -> Dict[str, Any]:
        """Apply an Article 1 QĐ 99/2026 multiplier onto a main table block's unit price."""
        blk = self._find_block(block_id)
        if not blk:
            return {"error": "Không tìm thấy hạng mục"}
        if blk.is_composite_parent:
            return {"error": "Không áp hệ số Điều 1 cho dòng cha cây cối."}
        try:
            f_val = float(factor)
        except (TypeError, ValueError):
            return {"error": "Hệ số không hợp lệ"}
        if f_val <= 0:
            return {"error": "Hệ số phải lớn hơn 0"}
        self._push_undo()
        err = self._apply_article1_factor_to_block(blk, f_val)
        if err:
            if self._undo_stack:
                self._undo_stack.pop()
            return {"error": err}
        self._mark_dirty()
        return self._build_state()
