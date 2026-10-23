"""
Undo/Redo commands using Qt's QUndoCommand framework.
Supports cell editing, block addition, block deletion, adjustment addition, adjustment deletion.
"""
from typing import Any, List, Optional
from copy import deepcopy
from PySide6.QtGui import QUndoCommand

from core.models import MainItemBlock, AdjustmentItem, is_sec_ii
from core.calculator import format_expression_number

def _snapshot_block(block):
    return {
        "block": block,
        "fields": deepcopy({key: value for key, value in vars(block).items() if key != "adjustments"}),
        "children": [(adj, deepcopy(vars(adj))) for adj in block.adjustments],
    }


def _restore_block(state):
    block = state["block"]
    vars(block).clear()
    vars(block).update(deepcopy(state["fields"]))
    block.adjustments = [adj for adj, _ in state["children"]]
    for adj, fields in state["children"]:
        vars(adj).clear()
        vars(adj).update(deepcopy(fields))


def _snapshot_edit_state(model, ref, col):
    household = model.household
    if ref.row_type == "SECTION":
        if ref.sec_code in ("II", "III"):
            blocks = [b for b in household.blocks if b.section == ref.sec_code]
        else:
            blocks = [b for b in household.blocks if ("II.a" if b.section == "II" else ("III.a" if b.section == "III" else b.section)) == ref.sec_code]
    elif ref.main_block is not None:
        blocks = [ref.main_block]
    else:
        blocks = [ref.main_block] if ref.main_block is not None else []
    return {
        "blocks": [_snapshot_block(block) for block in blocks],
        "section_coefficients": deepcopy(household.section_coefficients),
        "section_names": deepcopy(household.section_names),
        "section_value": (ref.sec_code, col, ref.sec_name),
    }


def _restore_edit_state(model, state):
    model.beginResetModel()
    try:
        for block_state in state["blocks"]:
            _restore_block(block_state)
        model.household.section_coefficients = deepcopy(state["section_coefficients"])
        model.household.section_names = deepcopy(state["section_names"])
        model._rebuild_row_mapping()
    finally:
        model.endResetModel()
    model.totalAmountChanged.emit(model.household.total_amount)


class EditCellCommand(QUndoCommand):
    def __init__(self, model, row: int, col: int, old_val: Any, new_val: Any, description: str = "Sửa ô"):
        super().__init__(description)
        self.model = model
        self.ref = model.rows[row]
        self.col = col
        self.old_val = old_val
        self.new_val = new_val
        self.before = _snapshot_edit_state(model, self.ref, col)
        self.after = None

    def _row(self):
        for index, ref in enumerate(self.model.rows):
            if ref.row_type != self.ref.row_type:
                continue
            if self.ref.row_type == "SECTION" and ref.sec_code == self.ref.sec_code:
                return index
            if self.ref.row_type == "MAIN" and ref.main_block is self.ref.main_block:
                return index
            if self.ref.row_type == "ADJ" and ref.adj_item is self.ref.adj_item:
                return index
        return -1

    def undo(self):
        _restore_edit_state(self.model, self.before)

    def redo(self):
        if self.after is not None:
            _restore_edit_state(self.model, self.after)
            return
        row = self._row()
        if row >= 0:
            self.model._apply_cell_value(row, self.col, self.new_val)
            self.after = _snapshot_edit_state(self.model, self.ref, self.col)

class AddMainBlockCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, description: str = "Thêm mục"):
        super().__init__(description)
        self.model = model
        self.block = block

    def redo(self):
        self.model.add_block(self.block)

    def undo(self):
        self.model.remove_block(self.block)


class AddMainBlocksCommand(QUndoCommand):
    def __init__(self, model, blocks: List[MainItemBlock], description: str = "Thêm các mục"):
        super().__init__(description)
        self.model = model
        self.blocks = list(blocks)

    def redo(self):
        self.model.add_blocks(self.blocks)

    def undo(self):
        self.model.remove_blocks(self.blocks)


class DeleteMainBlockCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, index: int, description: str = "Xóa mục"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.index = index

    def redo(self):
        self.model.remove_block(self.block)

    def undo(self):
        self.model.insert_block(self.index, self.block)

class DuplicateBlockCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, description: str = "Nhân bản dòng"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.new_block = None

    def redo(self):
        if self.new_block is None:
            self.new_block = self.model.duplicate_block(self.block)
        else:
            if self.block in self.model.household.blocks:
                idx = self.model.household.blocks.index(self.block)
                self.model.insert_block(idx + 1, self.new_block)
            else:
                self.model.add_block(self.new_block)

    def undo(self):
        if self.new_block:
            self.model.remove_block(self.new_block)

class PasteBlockCommand(QUndoCommand):
    def __init__(self, model, insert_index: int, block: MainItemBlock, description: str = "Dán dòng"):
        super().__init__(description)
        self.model = model
        self.insert_index = insert_index
        self.block = block

    def redo(self):
        self.model.insert_block(self.insert_index, self.block)

    def undo(self):
        self.model.remove_block(self.block)

class InsertBlankBlockCommand(QUndoCommand):
    def __init__(self, model, after_block: Optional[MainItemBlock] = None, section: str = "II.a", description: str = "Thêm dòng trống"):
        # Handle cases where caller passed (model, section, after_block) instead of (model, after_block, section)
        if isinstance(after_block, str) and (isinstance(section, MainItemBlock) or section is None):
            after_block, section = section, after_block
        super().__init__(description)
        self.model = model
        self.after_block = after_block
        self.section = section or "II.a"
        self.new_block = None

    def redo(self):
        if self.new_block is None:
            self.new_block = self.model.insert_blank_block(self.after_block, self.section)
        else:
            if self.after_block and self.after_block in self.model.household.blocks:
                idx = self.model.household.blocks.index(self.after_block)
                self.model.insert_block(idx + 1, self.new_block)
            else:
                self.model.add_block(self.new_block)

    def undo(self):
        if self.new_block:
            self.model.remove_block(self.new_block)

class ChangeBlockSectionCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, new_section: str, description: str = "Chuyển phân nhóm"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.before = _snapshot_block(block)
        self.after = None
        self.new_section = new_section

    def redo(self):
        if self.after is None:
            self.model.change_block_section(self.block, self.new_section)
            self.after = _snapshot_block(self.block)
        else:
            _restore_block(self.after)
            self.model.beginResetModel()
            self.model._rebuild_row_mapping()
            self.model.endResetModel()
            self.model.totalAmountChanged.emit(self.model.household.total_amount)

    def undo(self):
        _restore_block(self.before)
        self.model.beginResetModel()
        self.model._rebuild_row_mapping()
        self.model.endResetModel()
        self.model.totalAmountChanged.emit(self.model.household.total_amount)

def _resolve_catalog_item_for_block(model, block: MainItemBlock) -> Optional[dict]:
    """Helper to resolve QĐ 46 catalog item dictionary for a MainItemBlock."""
    if not block:
        return None
    raw = getattr(block, "raw_item", None)
    if isinstance(raw, dict) and raw.get("name") and ("pl" in raw or "category" in raw or "specific_adjs" in raw or "id" in raw):
        return raw

    repo = getattr(model, "repo", None)
    if not repo and hasattr(model, "parent"):
        parent = model.parent()
        repo = getattr(parent, "repo", None)
    if not repo:
        try:
            from data.qd46_repo import QD46Repository
            repo = QD46Repository()
        except Exception:
            repo = None

    if repo and hasattr(repo, "resolve_catalog_item"):
        cat_item = repo.resolve_catalog_item(block)
        if cat_item:
            block.raw_item = cat_item
            return cat_item

    return None

def _compute_synthesized_name(model, block: MainItemBlock, adjustments: list) -> Optional[str]:
    """Compute synthesized name combining QĐ 46 specifications and adjustments."""
    if not block:
        return None
    # For section III trees that are not composite parents, keep standard tree name
    if block.section.startswith("III") and not getattr(block, "is_composite_tree_parent", False):
        return None
    cat_item = _resolve_catalog_item_for_block(model, block)
    if not cat_item:
        cat_item = {"name": block.name, "category": block.section}
    try:
        from core.auto_matcher import synthesize_combined_item_name
        survey_raw = {"quy_cach_kich_thuoc": getattr(block, "notes", ""), "ten_tai_san": block.name, "ghi_chu": getattr(block, "notes", "")}
        if block.raw_item and isinstance(block.raw_item, dict):
            survey_raw.update(block.raw_item)
        new_name = synthesize_combined_item_name(cat_item, block.name, adjustments, raw_item=survey_raw)
        return new_name if (new_name and new_name.strip() and new_name != block.name) else None
    except Exception:
        return None

class AddAdjustmentCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, adjustments: List[AdjustmentItem], description: str = "Thêm quy cách/điều chỉnh"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.adjustments = adjustments
        self.old_name = block.name
        all_adjs = list(block.adjustments) + list(adjustments)
        self.new_name = _compute_synthesized_name(model, block, all_adjs)

    def redo(self):
        if self.new_name and self.new_name != self.old_name:
            self.block.name = self.new_name
        for adj in self.adjustments:
            self.model.add_adjustment_to_block(self.block, adj)
        if hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

    def undo(self):
        if self.new_name and self.new_name != self.old_name:
            self.block.name = self.old_name
        for adj in self.adjustments:
            self.model.remove_adjustment_from_block(self.block, adj)
        if hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

class DeleteAdjustmentCommand(QUndoCommand):
    def __init__(self, model, block: MainItemBlock, adjustment: AdjustmentItem, index: int, description: str = "Xóa quy cách/điều chỉnh"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.adjustment = adjustment
        self.index = index
        self.old_name = block.name
        remaining_adjs = [a for a in block.adjustments if a is not adjustment]
        self.new_name = _compute_synthesized_name(model, block, remaining_adjs)

    def redo(self):
        if self.new_name and self.new_name != self.old_name:
            self.block.name = self.new_name
        self.model.remove_adjustment_from_block(self.block, self.adjustment)
        if hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

    def undo(self):
        if self.new_name and self.new_name != self.old_name:
            self.block.name = self.old_name
        self.model.insert_adjustment_into_block(self.block, self.index, self.adjustment)
        if hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

class ApplyCatalogPriceCommand(QUndoCommand):
    """Apply a selected QĐ 46 catalog item to an existing MainItemBlock with automatic name synthesis."""
    def __init__(self, model, block: MainItemBlock, catalog_item: dict, description: str = "Áp giá QĐ 46"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.cat_item = catalog_item

        self.old_name = block.name
        self.old_code = block.code
        self.old_price = block.price
        self.old_base_price = block.base_price
        self.old_price_expr = getattr(block, "price_expr", "")
        self.old_unit = block.unit
        self.old_section = block.section
        self.old_base_he_so = block.base_he_so
        self.old_raw_item = dict(block.raw_item) if isinstance(block.raw_item, dict) else {}

        self.new_code = catalog_item.get("code") or str(catalog_item.get("stt", ""))
        self.new_price = float(catalog_item.get("price", 0))
        self.new_base_price = self.new_price
        self.new_price_expr = ""
        self.new_unit = catalog_item.get("unit") or block.unit
        self.new_raw_item = catalog_item

        # Determine target category section
        repo = getattr(model, "repo", None)
        if repo and hasattr(repo, "get_section_of_item"):
            target_cat_sec = repo.get_section_of_item(catalog_item)
        else:
            cat_str = str(catalog_item.get("category", "")).lower()
            pl_str = str(catalog_item.get("pl", "")).lower()
            if "pl02" in cat_str or "pl02" in pl_str or "cây" in cat_str or "hoa màu" in cat_str:
                target_cat_sec = "III"
            elif "đất" in cat_str:
                target_cat_sec = "I"
            else:
                target_cat_sec = "II"

        # Determine exact new section
        hh = getattr(model, "household", None)
        curr_sec = str(block.section or "")
        if target_cat_sec == "III":
            if hh and hh.is_ngoai_moc_active("III") and curr_sec.endswith(".b"):
                self.new_section = "III.b"
            elif hh and hh.is_ngoai_moc_active("III"):
                self.new_section = "III.a"
            else:
                self.new_section = "III"
            self.new_he_so = 1.0
            self.new_he_so_expr = ""
            self.new_base_he_so = 1.0
        elif target_cat_sec == "I":
            self.new_section = "I"
            self.new_he_so = 1.0
            self.new_he_so_expr = ""
            self.new_base_he_so = 1.0
        else:
            if hh and hh.is_ngoai_moc_active("II") and curr_sec.endswith(".b"):
                self.new_section = "II.b"
            elif hh and hh.is_ngoai_moc_active("II"):
                self.new_section = "II.a"
            else:
                self.new_section = "II"
            if is_sec_ii(curr_sec):
                base_hs = block.base_he_so
                if base_hs is None:
                    old_rate = hh.get_section_coefficient(curr_sec) if hh else 1.0
                    base_hs = block.he_so / old_rate if block.he_so is not None and old_rate else (hh.default_house_coefficient if hh else 1.1)
            else:
                base_hs = hh.default_house_coefficient if hh else 1.1
            self.new_base_he_so = base_hs
            new_rate = hh.get_section_coefficient(self.new_section) if hh else 1.0
            self.new_he_so = base_hs * new_rate
            self.new_he_so_expr = (f"{format_expression_number(base_hs)}*{format_expression_number(new_rate)}" if new_rate != 1.0 else format_expression_number(base_hs)) if (base_hs != 1.0 or new_rate != 1.0) else ""

        self.old_he_so = block.he_so
        self.old_he_so_expr = block.he_so_expr
        self.old_adjustments = list(block.adjustments)
        self.old_adjustment_fields = [(adj, deepcopy(vars(adj))) for adj in self.old_adjustments]
        
        # If migrated from building to tree, remove invalid building adjustments (e.g. PCCC, lợp tôn)
        if target_cat_sec == "III" and not curr_sec.startswith("III"):
            self.new_adjustments = []
        else:
            self.new_adjustments = list(block.adjustments)
        self.new_adjustment_fields = [(adj, deepcopy(vars(adj))) for adj in self.new_adjustments]
        for adj, fields in self.new_adjustment_fields:
            fields["he_so"] = self.new_he_so
            fields["he_so_expr"] = self.new_he_so_expr

        # Automatic combined name synthesis
        from core.auto_matcher import synthesize_combined_item_name
        survey_raw = {"quy_cach_kich_thuoc": block.notes, "ten_tai_san": block.name, "ghi_chu": block.notes}
        if isinstance(block.raw_item, dict):
            survey_raw.update(block.raw_item)
        scanned_name = str(survey_raw.get("ten_tai_san") or block.name or "")
        self.new_name = synthesize_combined_item_name(catalog_item, scanned_name, self.new_adjustments, raw_item=survey_raw)

    def redo(self):
        self.block.name = self.new_name
        self.block.code = self.new_code
        self.block.price = self.new_price
        self.block.base_price = self.new_base_price
        self.block.price_expr = self.new_price_expr
        self.block.unit = self.new_unit
        self.block.section = self.new_section
        self.block.he_so = self.new_he_so
        self.block.he_so_expr = self.new_he_so_expr
        self.block.base_he_so = self.new_base_he_so
        self.block.adjustments = list(self.new_adjustments)
        for adj, fields in self.new_adjustment_fields:
            vars(adj).clear()
            vars(adj).update(deepcopy(fields))
        self.block.raw_item = self.new_raw_item
        if self.old_section != self.new_section:
            if hasattr(self.model, "_rebuild_row_mapping"):
                self.model._rebuild_row_mapping()
            self.model.layoutChanged.emit()
        elif hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

    def undo(self):
        self.block.name = self.old_name
        self.block.code = self.old_code
        self.block.price = self.old_price
        self.block.base_price = self.old_base_price
        self.block.price_expr = self.old_price_expr
        self.block.unit = self.old_unit
        self.block.section = self.old_section
        self.block.he_so = self.old_he_so
        self.block.he_so_expr = self.old_he_so_expr
        self.block.base_he_so = self.old_base_he_so
        self.block.adjustments = list(self.old_adjustments)
        for adj, fields in self.old_adjustment_fields:
            vars(adj).clear()
            vars(adj).update(deepcopy(fields))
        self.block.raw_item = self.old_raw_item
        if self.old_section != self.new_section:
            if hasattr(self.model, "_rebuild_row_mapping"):
                self.model._rebuild_row_mapping()
            self.model.layoutChanged.emit()
        elif hasattr(self.model, "refresh_block"):
            self.model.refresh_block(self.block)

class ResynthesizeNameCommand(QUndoCommand):
    """Re-synthesize the combined name for a MainItemBlock based on QĐ 46 catalog item and adjustments."""
    def __init__(self, model, block: MainItemBlock, description: str = "Ghép lại tên chuẩn QĐ 46"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.old_name = block.name
        self.new_name = _compute_synthesized_name(model, block, block.adjustments) or self.old_name

    def redo(self):
        if self.new_name != self.old_name:
            self.block.name = self.new_name
            if hasattr(self.model, "refresh_block"):
                self.model.refresh_block(self.block)

    def undo(self):
        if self.new_name != self.old_name:
            self.block.name = self.old_name
            if hasattr(self.model, "refresh_block"):
                self.model.refresh_block(self.block)

class ClearAllBlocksCommand(QUndoCommand):
    def __init__(self, model, household, description: str = "Xóa tất cả mục"):
        super().__init__(description)
        self.model = model
        self.household = household
        self.old_blocks = list(household.blocks)

    def redo(self):
        self.model.clear_all_blocks()

    def undo(self):
        self.model.restore_blocks(self.old_blocks)


class DeleteSectionBlocksCommand(QUndoCommand):
    """Remove every main block (and its adjustments) in one catalog section."""

    def __init__(self, model, household, section_code: str, description: str = "Xóa mục lớn"):
        super().__init__(description)
        self.model = model
        self.household = household
        self.section_code = section_code
        self.old_blocks = list(household.blocks)

    def redo(self):
        self.model.clear_section_blocks(self.section_code)

    def undo(self):
        self.model.restore_blocks(self.old_blocks)


class MoveBlockCommand(QUndoCommand):
    """Move a main item block up or down within its section.
    All child adjustments/specifications move together with the main block.
    """
    def __init__(self, model, block: MainItemBlock, direction: int, description: str = "Di chuyển mục"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.direction = direction

    def redo(self):
        self.model.move_block(self.block, self.direction)

    def undo(self):
        self.model.move_block(self.block, -self.direction)


class MoveAdjustmentCommand(QUndoCommand):
    """Move an adjustment item up or down within its parent block."""
    def __init__(self, model, block: MainItemBlock, adj: AdjustmentItem, direction: int, description: str = "Di chuyển quy cách"):
        super().__init__(description)
        self.model = model
        self.block = block
        self.adj = adj
        self.direction = direction

    def redo(self):
        self.model.move_adjustment(self.block, self.adj, self.direction)

    def undo(self):
        self.model.move_adjustment(self.block, self.adj, -self.direction)
