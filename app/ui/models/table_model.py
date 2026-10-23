"""
Complete QAbstractTableModel for the interactive compensation spreadsheet.
Provides flattened mapping, in-place zero-flicker calculation, and full Undo/Redo support.
"""
import re
from typing import List, Any, Optional
from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, Signal
from PySide6.QtGui import QFont, QColor, QBrush
from PySide6.QtGui import QUndoStack

from core.models import Household, MainItemBlock, AdjustmentItem, is_sec_i, is_sec_ii, is_sec_iii
from core.calculator import (
    eval_expr, try_eval_expr, format_currency, format_quantity, format_coefficient, clean_stt,
    resolve_adjustment_price_info, format_expression_number
)
from data.qd46_repo import remove_accents
from ui.commands.commands import EditCellCommand

class RowRef:
    TYPE_SECTION = "SECTION"
    TYPE_MAIN = "MAIN"
    TYPE_ADJ = "ADJ"

    def __init__(self, row_type: str, sec_code: str, sec_name: str = "",
                 main_block: Optional[MainItemBlock] = None,
                 adj_item: Optional[AdjustmentItem] = None,
                 main_idx: int = 0, adj_idx: int = 0, display_stt: str = ""):
        self.row_type = row_type
        self.sec_code = sec_code
        self.sec_name = sec_name
        self.main_block = main_block
        self.adj_item = adj_item
        self.main_idx = main_idx
        self.adj_idx = adj_idx
        self.display_stt = display_stt

    @property
    def section_code(self) -> str:
        return self.sec_code

    @property
    def section_name(self) -> str:
        return self.sec_name

class CompensationTableModel(QAbstractTableModel):
    totalAmountChanged = Signal(float)

    COL_TT = 0
    COL_NAME = 1
    COL_UNIT = 2
    COL_QTY = 3
    COL_PRICE = 4
    COL_HS = 5
    COL_AMOUNT = 6
    COL_DELETE = 7
    COL_COUNT = 8

    HEADERS = [
        "TT", "Nội dung tài sản / công trình", "ĐVT",
        "Khối\nlượng", "Đơn giá\n(đồng)", "Hệ số",
        "Thành tiền\n(đồng)", "Xóa"
    ]

    def __init__(self, household: Household, undo_stack: QUndoStack, repo: Optional[Any] = None, parent=None):
        super().__init__(parent)
        self.household = household
        self.undo_stack = undo_stack
        self.repo = repo
        self.price_override_allowed = False
        self.rows: List[RowRef] = []
        self._rebuild_row_mapping()

    def set_price_override_allowed(self, allowed: bool):
        """Allow an explicit user action before changing official catalog prices."""
        self.price_override_allowed = bool(allowed)
        if self.rowCount() > 0:
            self.dataChanged.emit(
                self.index(0, self.COL_PRICE),
                self.index(self.rowCount() - 1, self.COL_PRICE),
                [Qt.DisplayRole, Qt.EditRole],
            )

    def set_household(self, household: Household):
        self.beginResetModel()
        self.household = household
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def _rebuild_row_mapping(self):
        """Builds flat row list from household blocks categorized into active sections."""
        self.rows.clear()
        section_order = self.household.get_active_sections()
        items_by_sec = {s: [] for s in section_order}

        has_ngoai_moc_ii = self.household.is_ngoai_moc_active("II")
        has_ngoai_moc_iii = self.household.is_ngoai_moc_active("III")

        for b in self.household.blocks:
            sec = str(b.section)
            # Automatic section recovery for misclassified tree blocks
            raw_c = str(getattr(b, "raw_item", {}).get("category", "")).lower() if isinstance(getattr(b, "raw_item", None), dict) else ""
            raw_p = str(getattr(b, "raw_item", {}).get("pl", "")).lower() if isinstance(getattr(b, "raw_item", None), dict) else ""
            b_name_clean = remove_accents(b.name).lower().strip()
            bld_kws = ["nha", "mai", "cot", "mong", "tuong", "chuong", "hang rao", "cong", "san", "be ", "gieng", "kenh", "duong", "ranh", "tran", "cua", "vach", "lop", "khung", "sat", "thep", "ton", "fibro", "ximang", "gach", "da hoc", "da dam", "btct", "be tong", "op lat", "lang", "cau thang", "quat", "bo cua"]
            has_bld = any(k in b_name_clean for k in bld_kws)
            tree_starters = ["cay ", "buoi ", "cam ", "dao ", "man ", "mit ", "chuoi ", "keo ", "tram ", "hoa mau ", "lua ", "rau ", "oi ", "xoai ", "nhan ", "vai ", "thong ", "chanh "]
            is_definitely_tree = (
                "pl02" in raw_c or "pl02" in raw_p or "cây ăn quả" in raw_c or "cây lâm nghiệp" in raw_c or "hoa màu" in raw_c or "hàng năm" in raw_c
                or getattr(b, "unit", "") in ["cây", "gốc", "bụi"]
                or (not has_bld and any(b_name_clean.startswith(s) for s in tree_starters))
            )
            if is_definitely_tree and not sec.startswith("III"):
                sec = "III.b" if sec.endswith(".b") else "III"
                b.section = sec
                b.he_so = 1.0
                b.he_so_expr = ""
                # Strip out invalid building adjustments (e.g. PCCC, lợp tôn) accidentally attached
                if b.adjustments:
                    b.adjustments = [a for a in b.adjustments if "pccc" not in a.name.lower() and "sàn mái" not in a.name.lower() and "khu vệ sinh" not in a.name.lower()]

            if is_sec_i(sec):
                target_sec = "I"
            elif is_sec_ii(sec):
                if not has_ngoai_moc_ii:
                    target_sec = "II"
                    if b.section != "II":
                        b.section = "II"
                else:
                    if sec in ("II", "II.a"):
                        target_sec = "II.a"
                        b.section = "II.a"
                    elif sec in items_by_sec:
                        target_sec = sec
                    else:
                        target_sec = "II.a"
                        b.section = "II.a"
            elif is_sec_iii(sec):
                if not has_ngoai_moc_iii:
                    target_sec = "III"
                    if b.section != "III":
                        b.section = "III"
                else:
                    if sec in ("III", "III.a"):
                        target_sec = "III.a"
                        b.section = "III.a"
                    elif sec in items_by_sec:
                        target_sec = sec
                    else:
                        target_sec = "III.a"
                        b.section = "III.a"
            else:
                target_sec = "II" if not has_ngoai_moc_ii else "II.a"

            if target_sec in items_by_sec:
                items_by_sec[target_sec].append(b)

        for s_code in section_order:
            s_name = self.household.get_section_name(s_code)
            self.rows.append(RowRef(RowRef.TYPE_SECTION, s_code, s_name, display_stt=s_code))
            m_counter = 0
            for b in items_by_sec[s_code]:
                m_counter += 1
                if getattr(b, 'custom_stt', False) and b.stt and str(b.stt).strip():
                    curr_stt = str(b.stt).strip()
                elif b.stt and str(b.stt).strip() and not str(b.stt).strip().isdigit():
                    curr_stt = str(b.stt).strip()
                else:
                    curr_stt = str(m_counter)
                    b.stt = curr_stt
                self.rows.append(RowRef(
                    RowRef.TYPE_MAIN, s_code, s_name,
                    main_block=b, main_idx=m_counter, display_stt=curr_stt
                ))
                a_counter = 0
                for adj in b.adjustments:
                    a_counter += 1
                    sub_stt = f"{curr_stt}.{a_counter}" if is_sec_ii(s_code) or is_sec_i(s_code) else ""
                    self.rows.append(RowRef(
                        RowRef.TYPE_ADJ, s_code, s_name,
                        main_block=b, adj_item=adj,
                        main_idx=m_counter, adj_idx=a_counter, display_stt=sub_stt
                    ))

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return self.COL_COUNT

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole) -> Any:
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            if 0 <= section < len(self.HEADERS):
                return self.HEADERS[section]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags

        ref = self.rows[index.row()]
        col = index.column()
        if ref.row_type == RowRef.TYPE_SECTION:
            if col == self.COL_NAME:
                return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable
            if col == self.COL_HS and (ref.sec_code.startswith("II.") or ref.sec_code.startswith("III.")):
                return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        if col in (self.COL_AMOUNT, self.COL_DELETE):
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if col == self.COL_TT and (ref.row_type != RowRef.TYPE_MAIN or is_sec_i(ref.sec_code) or is_sec_iii(ref.sec_code)):
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        if ref.row_type == RowRef.TYPE_MAIN and ref.main_block.is_composite_tree_parent:
            if col in (self.COL_QTY, self.COL_PRICE, self.COL_HS):
                return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        if (
            col == self.COL_PRICE
            and ref.row_type == RowRef.TYPE_MAIN
            and ref.main_block.price > 0
            and ref.main_block.raw_item
            and not self.price_override_allowed
            and ref.sec_code != "I"
        ):
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None

        row = index.row()
        col = index.column()
        ref = self.rows[row]

        # 1. SECTION HEADER ROW
        if ref.row_type == RowRef.TYPE_SECTION:
            if role in (Qt.DisplayRole, Qt.EditRole):
                if col == self.COL_TT:
                    return ref.sec_code
                elif col == self.COL_NAME:
                    return self.household.get_section_name(ref.sec_code)
                elif col == self.COL_HS:
                    if "." in ref.sec_code:
                        sec_hs = self.household.get_section_coefficient(ref.sec_code)
                        return format_expression_number(sec_hs)
                    return ""
                elif col == self.COL_AMOUNT:
                    if ref.sec_code == "II":
                        sec_tot = sum(b.amount for b in self.household.blocks if is_sec_ii(b.section))
                    elif ref.sec_code == "III":
                        sec_tot = sum(b.amount for b in self.household.blocks if is_sec_iii(b.section))
                    elif ref.sec_code == "II.a":
                        sec_tot = sum(b.amount for b in self.household.blocks if b.section in ("II", "II.a"))
                    elif ref.sec_code == "III.a":
                        sec_tot = sum(b.amount for b in self.household.blocks if b.section in ("III", "III.a"))
                    else:
                        sec_tot = sum(b.amount for b in self.household.blocks if b.section == ref.sec_code)
                    return format_currency(sec_tot) if sec_tot > 0 else "-"
                return ""
            elif role == Qt.FontRole:
                if ref.sec_code in ("I", "II", "III"):
                    return QFont("Segoe UI", 10, QFont.Bold)
                return QFont("Segoe UI", 9, QFont.Bold)
            elif role == Qt.ForegroundRole:
                if col == self.COL_AMOUNT:
                    return QBrush(QColor("#16A34A"))
                is_nm = (ref.sec_code.startswith(("II.", "III.")) and not ref.sec_code.endswith(".a"))
                if is_nm:
                    return QBrush(QColor("#B45309"))  # Amber/brownish for ngoài mốc
                return QBrush(QColor("#1E3A8A"))
            elif role == Qt.BackgroundRole:
                is_nm = (ref.sec_code.startswith(("II.", "III.")) and not ref.sec_code.endswith(".a"))
                if is_nm:
                    return QBrush(QColor("#FEF3C7"))  # Light amber background for ngoài mốc
                if ref.sec_code.endswith(".a"):
                    return QBrush(QColor("#F1F5F9"))  # Sub-header slate
                return QBrush(QColor("#E2E8F0"))      # Major header slate (I, II, III)
            elif role == Qt.TextAlignmentRole:
                if col in (self.COL_QTY, self.COL_PRICE, self.COL_AMOUNT):
                    return int(Qt.AlignRight | Qt.AlignVCenter)
                if col in (self.COL_TT, self.COL_UNIT, self.COL_HS, self.COL_DELETE):
                    return int(Qt.AlignCenter)
                return int(Qt.AlignLeft | Qt.AlignVCenter)
            return None

        # 2. MAIN OR ADJUSTMENT ROW
        b = ref.main_block
        adj = ref.adj_item
        is_main = (ref.row_type == RowRef.TYPE_MAIN)

        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == self.COL_TT:
                return ref.display_stt
            elif col == self.COL_NAME:
                if is_main:
                    return b.name
                adj_name = adj.name
                if adj_name.startswith("↳"):
                    adj_name = adj_name.lstrip("↳").strip()
                return f"- {adj_name}" if not adj_name.startswith(("-", "–", "—")) else adj_name
            elif col == self.COL_UNIT:
                return b.unit if is_main else adj.unit
            elif col == self.COL_QTY:
                if is_main and b.is_composite_tree_parent:
                    return ""
                qty = b.qty if is_main else adj.qty
                qty_expr = b.qty_expr if is_main else adj.qty_expr
                if role == Qt.EditRole and qty_expr:
                    return qty_expr
                return format_quantity(qty)
            elif col == self.COL_PRICE:
                if is_main and b.is_composite_tree_parent:
                    return ""
                price = b.price if is_main else adj.price
                price_expr = b.price_expr if is_main else adj.price_expr
                if is_main:
                    if role == Qt.EditRole:
                        if price_expr:
                            return price_expr
                        base_val = b.base_price if b.base_price is not None else b.price
                        return f"{base_val:,.0f}".replace(',', '.') if base_val != 0 else ""
                    if ref.sec_code == "I" and price == 0:
                        return ""
                    if is_sec_ii(b.section):
                        return format_currency(b.net_unit_price)
                    return format_currency(price)
                else:
                    # Adjustment row
                    parent_base = b.base_price if b and b.base_price is not None else (b.price if b else 0.0)
                    info = resolve_adjustment_price_info(adj.name, adj.price, parent_base, price_expr)
                    if role == Qt.EditRole:
                        if price_expr:
                            return price_expr
                        if info["has_calculation"]:
                            return info.get("math_expr") or info["formula_str"]
                        return f"{price:,.0f}".replace(',', '.') if price != 0 else ""
                    if info["has_calculation"] and not adj.price_expr:
                        adj.price_expr = info.get("math_expr") or info["formula_str"]
                    return info["display_text"]
            elif col == self.COL_HS:
                hs = b.he_so if is_main else adj.he_so
                hs_expr = getattr(b if is_main else adj, 'he_so_expr', '')
                is_sec2 = (is_sec_ii(ref.sec_code) or (b and is_sec_ii(b.section)))
                is_comp = (b.is_composite_parent if is_main and b else False)
                if is_sec2 and not is_comp and hs is None:
                    hs = self.household.default_house_coefficient
                if role == Qt.EditRole and hs_expr:
                    return hs_expr
                if hs_expr and any(op in str(hs_expr) for op in ['*', 'x', 'X', '/']):
                    return hs_expr
                if hs is None or (hs == 1.0 and not hs_expr and not is_sec2):
                    return ""
                return format_coefficient(hs)
            elif col == self.COL_AMOUNT:
                # Keep each visible row independent: the main row shows only
                # its own quantity × price × coefficient. Adjustment rows show
                # their own positive/negative amount; the section/household
                # totals still use MainItemBlock.amount and include children.
                amt = b.direct_amount if is_main else adj.amount
                return format_currency(amt) if amt != 0 else ""
            elif col == self.COL_DELETE:
                return ""

        elif role == Qt.FontRole:
            if is_main:
                return QFont("Segoe UI", 9, QFont.Bold)
            else:
                is_htdd = ("ho tro di doi" in remove_accents(b.name).lower() or b.code == "HTDD")
                f = QFont("Segoe UI", 9)
                if not is_htdd:
                    f.setItalic(True)
                if col in (self.COL_AMOUNT, self.COL_PRICE):
                    f.setBold(True)
                return f

        elif role == Qt.ForegroundRole:
            is_htdd = ("ho tro di doi" in remove_accents(b.name).lower() or b.code == "HTDD")
            if is_main:
                if is_sec_iii(b.section):
                    if col == self.COL_PRICE:
                        return QBrush(QColor("#16A34A" if b.price >= 0 else "#DC2626"))
                    elif col == self.COL_AMOUNT:
                        return QBrush(QColor("#15803D" if b.amount >= 0 else "#DC2626"))
                    return QBrush(QColor("#0369A1"))
                else:
                    if col == self.COL_PRICE:
                        return QBrush(QColor("#1D4ED8"))
                    elif col == self.COL_AMOUNT:
                        return QBrush(QColor("#15803D"))
                    return QBrush(QColor("#0F172A"))
            else:
                # Adjustment / Sub-item
                if is_htdd:
                    if col == self.COL_NAME:
                        return QBrush(QColor("#0F172A"))
                    elif col == self.COL_PRICE:
                        return QBrush(QColor("#1D4ED8"))
                    elif col == self.COL_AMOUNT:
                        return QBrush(QColor("#15803D"))
                    elif col in (self.COL_TT, self.COL_UNIT):
                        return QBrush(QColor("#475569"))
                    return QBrush(QColor("#0F172A"))
                else:
                    if col == self.COL_NAME:
                        return QBrush(QColor("#6D28D9"))
                    elif col == self.COL_PRICE:
                        return QBrush(QColor("#16A34A" if adj.price >= 0 else "#DC2626"))
                    elif col == self.COL_AMOUNT:
                        return QBrush(QColor("#15803D" if adj.amount >= 0 else "#DC2626"))
                    elif col in (self.COL_TT, self.COL_UNIT):
                        return QBrush(QColor("#475569"))
                    return QBrush(QColor("#334155"))

        elif role == Qt.TextAlignmentRole:
            if col in (self.COL_QTY, self.COL_PRICE, self.COL_AMOUNT):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            elif col in (self.COL_TT, self.COL_UNIT, self.COL_HS, self.COL_DELETE):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        elif role == Qt.BackgroundRole:
            if is_main and b.price == 0 and not b.adjustments and not b.is_composite_tree_parent:
                if is_sec_i(b.section):
                    return QBrush(QColor("#FFFFFF"))
                return QBrush(QColor("#FFF9C4"))
            if is_main and is_sec_iii(b.section):
                return QBrush(QColor("#E0F2FE"))
            if not is_main and adj.price == 0:
                is_he_so = (
                    (adj.he_so is not None and adj.he_so != 1.0)
                    or (b is not None and b.he_so is not None and b.he_so != 1.0)
                    or bool(re.search(r'\b[Kk]\s*=\s*[\d,\.]+|\bhệ\s*số\b', adj.name, re.IGNORECASE))
                )
                if not is_he_so:
                    return QBrush(QColor("#FFF9C4"))
            return QBrush(QColor("#FFFFFF"))

        elif role == Qt.ToolTipRole:
            if is_main:
                if col == self.COL_QTY and b.qty_expr:
                    return f"📐 Phép tính khối lượng: {b.qty_expr} = {format_quantity(b.qty)} {b.unit}\n(Nhấp đúp vào ô để xem / sửa trực tiếp phép tính)"
                elif col == self.COL_PRICE:
                    if is_sec_ii(b.section) and b.adjustments:
                        base_p = b.base_price if b.base_price is not None else b.price
                        adj_p = sum(a.price for a in b.adjustments)
                        adj_sign = "+" if adj_p >= 0 else ""
                        return f"Đơn giá sau điều chỉnh: {format_currency(b.net_unit_price)}\n• Đơn giá gốc QĐ 46: {format_currency(base_p)}\n• Tổng điều chỉnh: {adj_sign}{format_currency(adj_p)}"
                    elif b.price_expr:
                        return f"💰 Phép tính đơn giá: {b.price_expr} = {format_currency(b.price)}"
                elif col == self.COL_NAME:
                    info = f"Tên: {b.name}"
                    if b.notes:
                        info += f"\nQuy cách: {b.notes}"
                    return info
            else:
                if col == self.COL_QTY and adj.qty_expr:
                    return f"📐 Phép tính khối lượng: {adj.qty_expr} = {format_quantity(adj.qty)} {adj.unit}\n(Nhấp đúp vào ô để xem / sửa trực tiếp phép tính)"
                elif col == self.COL_PRICE:
                    parent_base = b.base_price if b and b.base_price is not None else (b.price if b else 0.0)
                    info = resolve_adjustment_price_info(adj.name, adj.price, parent_base, adj.price_expr)
                    if info["tooltip_str"]:
                        return info["tooltip_str"] + "\n(Nhấp đúp hoặc xem thanh công thức fx để kiểm tra)"
                    elif adj.price_expr:
                        return f"💰 Phép tính đơn giá: {adj.price_expr} = {format_currency(adj.price)}"
                elif col == self.COL_NAME:
                    return f"Điều chỉnh: {adj.name}"

        return None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if not index.isValid() or role != Qt.EditRole:
            return False

        row = index.row()
        col = index.column()
        ref = self.rows[row]

        if ref.row_type == RowRef.TYPE_SECTION:
            if col == self.COL_NAME:
                old_val = self.household.get_section_name(ref.sec_code)
            elif col == self.COL_HS and (ref.sec_code.startswith("II.") or ref.sec_code.startswith("III.")):
                old_val = str(self.household.get_section_coefficient(ref.sec_code))
            else:
                return False
            if str(value).strip() == str(old_val).strip():
                return False
            if col == self.COL_HS:
                coefficient = try_eval_expr(str(value).strip())
                if coefficient is None or coefficient <= 0:
                    return False
            cmd = EditCellCommand(self, row, col, old_val, value, f"Sửa mục {ref.sec_code}")
            self.undo_stack.push(cmd)
            return True

        target = ref.main_block if ref.row_type == RowRef.TYPE_MAIN else ref.adj_item
        if col == self.COL_TT:
            if ref.row_type != RowRef.TYPE_MAIN:
                return False
            old_val = getattr(target, 'stt', '') or ''
        elif col == self.COL_NAME:
            old_val = target.name
        elif col == self.COL_UNIT:
            old_val = target.unit
        elif col == self.COL_QTY:
            old_val = target.qty_expr or target.qty
        elif col == self.COL_PRICE:
            old_val = target.price_expr or target.price
        elif col == self.COL_HS:
            old_val = getattr(target, 'he_so_expr', '') or (target.he_so if target.he_so is not None else "")
        else:
            return False
        if str(value).strip() == str(old_val).strip():
            return False

        if col in (self.COL_QTY, self.COL_PRICE, self.COL_HS):
            candidate = str(value).strip()
            if col == self.COL_PRICE:
                candidate = candidate.replace('đ', '').replace('Đ', '').replace(' ', '')
            if col != self.COL_HS or candidate:
                parsed_value = try_eval_expr(candidate)
                if parsed_value is None or (col == self.COL_HS and parsed_value <= 0):
                    return False

        cmd = EditCellCommand(self, row, col, old_val, value, f"Sửa ô ({row+1}, {col+1})")
        self.undo_stack.push(cmd)
        return True

    def _apply_cell_value(self, row: int, col: int, value: Any):
        if row < 0 or row >= len(self.rows):
            return
        ref = self.rows[row]
        b = ref.main_block
        adj = ref.adj_item
        is_main = (ref.row_type == RowRef.TYPE_MAIN)
        target = b if is_main else adj

        val_str = str(value).strip()

        if ref.row_type == RowRef.TYPE_SECTION:
            if col == self.COL_NAME:
                new_n = val_str
                if new_n:
                    self.household.set_section_name(ref.sec_code, new_n)
                    ref.sec_name = new_n
                    idx_name = self.index(row, col)
                    self.dataChanged.emit(idx_name, idx_name, [Qt.DisplayRole, Qt.EditRole])
            elif col == self.COL_HS:
                calc_val, _ = eval_expr(val_str)
                if calc_val > 0:
                    self.household.set_section_coefficient(ref.sec_code, calc_val)
                    self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1), [Qt.DisplayRole, Qt.EditRole])
                    self.totalAmountChanged.emit(self.household.total_amount)
            return

        if col == self.COL_TT:
            if is_main and not is_sec_iii(ref.sec_code):
                target.stt = clean_stt(val_str)
                target.custom_stt = bool(val_str.strip())
                self._rebuild_row_mapping()
                self.layoutChanged.emit()
            return
        elif col == self.COL_NAME:
            clean_name = re.sub(r'^[↳\-\–\—]\s*', '', val_str)
            target.name = clean_name
        elif col == self.COL_UNIT:
            target.unit = val_str
        elif col == self.COL_QTY:
            old_qty = target.qty
            old_qty_expr = target.qty_expr
            calc_val, expr = eval_expr(val_str)
            target.qty = calc_val
            target.qty_expr = expr

            # Tự động đồng bộ khối lượng mục điều chỉnh con theo mục chính ở Nhà cửa, vật kiến trúc (Mục II)
            if is_main and is_sec_ii(b.section) and not b.is_composite_tree_parent:
                for adj in b.adjustments:
                    if adj.item_type == "Điều chỉnh" and (adj.qty == old_qty or adj.qty == 0.0 or not adj.qty_expr or adj.qty_expr == old_qty_expr):
                        adj.qty = calc_val
                        adj.qty_expr = expr
                        adj_row = self.find_row_for_adjustment(b, adj)
                        if adj_row >= 0:
                            idx_q = self.index(adj_row, self.COL_QTY)
                            idx_a = self.index(adj_row, self.COL_AMOUNT)
                            self.dataChanged.emit(idx_q, idx_q, [Qt.DisplayRole, Qt.EditRole])
                            self.dataChanged.emit(idx_a, idx_a, [Qt.DisplayRole])
        elif col == self.COL_PRICE:
            clean_p = val_str.replace('đ', '').replace('Đ', '').replace(' ', '')
            calc_val, expr = eval_expr(clean_p)
            target.price = calc_val
            target.price_expr = expr
            if is_main:
                target.base_price = calc_val
        elif col == self.COL_HS:
            if val_str == "":
                if is_main:
                    base = self.household.default_house_coefficient if is_sec_ii(b.section) else 1.0
                    section = ("II.a" if b.section == "II" else ("III.a" if b.section == "III" else b.section))
                    rate = self.household.get_section_coefficient(section)
                    target.base_he_so = base
                    target.he_so = base * rate
                else:
                    target.he_so = b.he_so if is_sec_ii(b.section) else 1.0
                target.he_so_expr = (format_expression_number(target.he_so) if target.he_so != 1.0 else "")
            else:
                calc_val = try_eval_expr(val_str)
                if calc_val is None:
                    raise ValueError("Hệ số phải là một số hữu hạn")
                expr = val_str
                target.he_so = calc_val
                if hasattr(target, 'he_so_expr'):
                    target.he_so_expr = expr
                if is_main:
                    sec_hs = self.household.get_section_coefficient(b.section)
                    target.base_he_so = calc_val / sec_hs if sec_hs > 0 else calc_val

        # Emit dataChanged
        idx_edited = self.index(row, col)
        idx_amount = self.index(row, self.COL_AMOUNT)
        self.dataChanged.emit(idx_edited, idx_edited, [Qt.DisplayRole, Qt.EditRole])
        self.dataChanged.emit(idx_amount, idx_amount, [Qt.DisplayRole])

        # If adjustment was edited in Section II, parent main block price and amount also change
        if not is_main and b and is_sec_ii(b.section):
            for r_i, r_ref in enumerate(self.rows):
                if r_ref.row_type == RowRef.TYPE_MAIN and r_ref.main_block is b:
                    idx_p = self.index(r_i, self.COL_PRICE)
                    idx_amt = self.index(r_i, self.COL_AMOUNT)
                    self.dataChanged.emit(idx_p, idx_p, [Qt.DisplayRole])
                    self.dataChanged.emit(idx_amt, idx_amt, [Qt.DisplayRole])
                    break

        # If adjustment was edited, parent composite tree amount also changes
        if not is_main and b and b.is_composite_tree_parent:
            for r_i, r_ref in enumerate(self.rows):
                if r_ref.row_type == RowRef.TYPE_MAIN and r_ref.main_block is b:
                    idx_p = self.index(r_i, self.COL_AMOUNT)
                    self.dataChanged.emit(idx_p, idx_p, [Qt.DisplayRole])
                    break

        # Update Section Total
        for r_i, r_ref in enumerate(self.rows):
            if r_ref.row_type == RowRef.TYPE_SECTION and r_ref.sec_code == ref.sec_code:
                idx_sec = self.index(r_i, self.COL_AMOUNT)
                self.dataChanged.emit(idx_sec, idx_sec, [Qt.DisplayRole])
                break

        self.totalAmountChanged.emit(self.household.total_amount)

    # -------------------------------------------------------------
    # BLOCK & ADJUSTMENT INSERTION / REMOVAL METHODS
    # -------------------------------------------------------------
    def add_block(self, block: MainItemBlock):
        self.beginResetModel()
        self.household.blocks.append(block)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def add_blocks(self, blocks: List[MainItemBlock]):
        blocks = list(blocks)
        if not blocks:
            return
        self.beginResetModel()
        self.household.blocks.extend(blocks)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def remove_blocks(self, blocks: List[MainItemBlock]):
        block_ids = {id(block) for block in blocks}
        if not block_ids or not any(id(block) in block_ids for block in self.household.blocks):
            return
        self.beginResetModel()
        self.household.blocks = [
            block for block in self.household.blocks
            if id(block) not in block_ids
        ]
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def insert_block(self, index: int, block: MainItemBlock):
        self.beginResetModel()
        self.household.blocks.insert(index, block)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def duplicate_block(self, block: MainItemBlock) -> Optional[MainItemBlock]:
        """Duplicate a main item block along with all its adjustments."""
        if block not in self.household.blocks:
            return None
        import copy
        new_block = copy.deepcopy(block)
        idx = self.household.blocks.index(block)
        self.beginResetModel()
        self.household.blocks.insert(idx + 1, new_block)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)
        return new_block

    def add_ngoai_moc_section(self, sec_code: str, name: str, coeff: float):
        """Adds a new out-of-boundary section dynamically on-demand."""
        self.beginResetModel()
        self.household.add_ngoai_moc_section(sec_code, name, coeff)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def remove_ngoai_moc_section(self, sec_code: str):
        """Removes an out-of-boundary section and relocates items to in-boundary."""
        self.beginResetModel()
        self.household.remove_ngoai_moc_section(sec_code)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def update_ngoai_moc_section(self, sec_code: str, name: str, coeff: float):
        """Updates name and support rate of an existing out-of-boundary section."""
        self.beginResetModel()
        self.household.set_section_name(sec_code, name)
        self.household.set_section_coefficient(sec_code, coeff)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def insert_blank_block(self, after_block: Optional[MainItemBlock] = None, section: str = "") -> MainItemBlock:
        """Insert a blank main item block for custom/manual pricing."""
        if not section:
            if after_block and after_block.section:
                section = after_block.section
            else:
                section = "II.a" if self.household.is_ngoai_moc_active("II") else "II"
        else:
            if is_sec_ii(section) and not self.household.is_ngoai_moc_active("II"):
                section = "II"
            elif section == "II" and self.household.is_ngoai_moc_active("II"):
                section = "II.a"
            elif is_sec_iii(section) and not self.household.is_ngoai_moc_active("III"):
                section = "III"
            elif section == "III" and self.household.is_ngoai_moc_active("III"):
                section = "III.a"

        default_hs = 1.0 if is_sec_iii(section) else (self.household.default_house_coefficient if is_sec_ii(section) else None)
        sec_hs = self.household.get_section_coefficient(section)
        eff_hs = default_hs * sec_hs if default_hs is not None else 1.0
        hs_expr = f"{format_expression_number(default_hs)}*{format_expression_number(sec_hs)}" if (default_hs and sec_hs != 1.0) else (format_expression_number(default_hs) if (default_hs and default_hs != 1.0) else "")
        new_block = MainItemBlock(
            name="",
            unit="",
            qty=0.0,
            price=0.0,
            section=section,
            he_so=eff_hs,
            he_so_expr=hs_expr,
            base_he_so=default_hs,
            code=""
        )
        self.beginResetModel()
        if after_block and after_block in self.household.blocks:
            idx = self.household.blocks.index(after_block)
            self.household.blocks.insert(idx + 1, new_block)
        else:
            self.household.blocks.append(new_block)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)
        return new_block

    def change_block_section(self, block: MainItemBlock, new_section: str):
        """Move block into another section (e.g. II.a -> II.b) and recalculate effective coefficient."""
        if block in self.household.blocks:
            self.beginResetModel()
            self.household.update_block_for_section(block, new_section)
            self._rebuild_row_mapping()
            self.endResetModel()
            self.totalAmountChanged.emit(self.household.total_amount)

    def remove_block(self, block: MainItemBlock):
        if block in self.household.blocks:
            self.beginResetModel()
            self.household.blocks.remove(block)
            self._rebuild_row_mapping()
            self.endResetModel()
            self.totalAmountChanged.emit(self.household.total_amount)

    def add_adjustment_to_block(self, block: MainItemBlock, adj: AdjustmentItem):
        self.beginResetModel()
        block.adjustments.append(adj)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def insert_adjustment_into_block(self, block: MainItemBlock, index: int, adj: AdjustmentItem):
        self.beginResetModel()
        block.adjustments.insert(index, adj)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def remove_adjustment_from_block(self, block: MainItemBlock, adj: AdjustmentItem):
        if adj in block.adjustments:
            self.beginResetModel()
            block.adjustments.remove(adj)
            self._rebuild_row_mapping()
            self.endResetModel()
            self.totalAmountChanged.emit(self.household.total_amount)

    def refresh_block(self, block: Optional[MainItemBlock] = None):
        self.beginResetModel()
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def clear_all_blocks(self):
        self.beginResetModel()
        self.household.blocks.clear()
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def clear_section_blocks(self, section_code: str):
        """Remove all blocks shown under a section header, preserving other sections."""
        def belongs_to_section(block):
            if section_code == "II":
                return is_sec_ii(block.section)
            elif section_code == "III":
                return is_sec_iii(block.section)
            b_sec = "II.a" if block.section == "II" else ("III.a" if block.section == "III" else block.section)
            return b_sec == section_code

        self.beginResetModel()
        self.household.blocks = [
            block for block in self.household.blocks
            if not belongs_to_section(block)
        ]
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def restore_blocks(self, blocks: List[MainItemBlock]):
        self.beginResetModel()
        self.household.blocks = list(blocks)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)

    def find_row_for_block(self, block: MainItemBlock) -> int:
        """Find table row index for a main block."""
        for idx, ref in enumerate(self.rows):
            if ref.row_type == RowRef.TYPE_MAIN and ref.main_block is block:
                return idx
        return -1

    def find_row_for_adjustment(self, block: MainItemBlock, adj: AdjustmentItem) -> int:
        """Find table row index for an adjustment item."""
        for idx, ref in enumerate(self.rows):
            if ref.row_type == RowRef.TYPE_ADJ and ref.main_block is block and ref.adj_item is adj:
                return idx
        return -1

    def _get_group_sections_for_block(self, block: MainItemBlock) -> List[str]:
        sec = block.section
        if is_sec_i(sec):
            return ["I"]
        elif is_sec_ii(sec):
            if self.household.is_ngoai_moc_active("II"):
                return ["II.a"] + self.household.get_active_ngoai_moc_sections("II")
            return ["II"]
        elif is_sec_iii(sec):
            if self.household.is_ngoai_moc_active("III"):
                return ["III.a"] + self.household.get_active_ngoai_moc_sections("III")
            return ["III"]
        return [sec]

    def _normalize_block_section(self, block: MainItemBlock) -> str:
        sec = block.section
        if is_sec_ii(sec):
            if self.household.is_ngoai_moc_active("II") and sec == "II":
                return "II.a"
            if not self.household.is_ngoai_moc_active("II") and sec.startswith("II."):
                return "II"
        elif is_sec_iii(sec):
            if self.household.is_ngoai_moc_active("III") and sec == "III":
                return "III.a"
            if not self.household.is_ngoai_moc_active("III") and sec.startswith("III."):
                return "III"
        return sec

    def can_move_block(self, block: MainItemBlock, direction: int) -> bool:
        """Check if block can be moved up or down within its section or crossing between active sections."""
        if not self.household or block not in self.household.blocks:
            return False

        group_secs = self._get_group_sections_for_block(block)
        curr_sec = self._normalize_block_section(block)

        items = [b for b in self.household.blocks if self._normalize_block_section(b) == curr_sec]
        if block not in items:
            return False
        idx = items.index(block)
        sec_idx = group_secs.index(curr_sec) if curr_sec in group_secs else -1

        if direction < 0:
            if idx > 0:
                return True
            # At top of section: can transition UP into previous section of same group (e.g. III.b -> III.a)
            if sec_idx > 0:
                return True
            return False
        else:
            if idx < len(items) - 1:
                return True
            # At bottom of section: can transition DOWN into next section of same group (e.g. III.a -> III.b)
            if 0 <= sec_idx < len(group_secs) - 1:
                return True
            return False

    def move_block(self, block: MainItemBlock, direction: int) -> bool:
        """Move a main item block up or down. If crossing boundary between sections, updates section and coefficient."""
        if not self.can_move_block(block, direction):
            return False

        group_secs = self._get_group_sections_for_block(block)
        curr_sec = self._normalize_block_section(block)
        block.section = curr_sec

        items = [b for b in self.household.blocks if self._normalize_block_section(b) == curr_sec]
        idx = items.index(block)
        sec_idx = group_secs.index(curr_sec) if curr_sec in group_secs else -1

        self.beginResetModel()
        if direction < 0:
            if idx > 0:
                # Swap with previous item in same section
                prev_b = items[idx - 1]
                p_idx = self.household.blocks.index(prev_b)
                c_idx = self.household.blocks.index(block)
                self.household.blocks[p_idx], self.household.blocks[c_idx] = self.household.blocks[c_idx], self.household.blocks[p_idx]
            elif sec_idx > 0:
                # Transition UP to previous section in group
                target_sec = group_secs[sec_idx - 1]
                self.household.update_block_for_section(block, target_sec)
                self.household.blocks.remove(block)
                # Place at the end of target_sec
                target_items = [b for b in self.household.blocks if self._normalize_block_section(b) == target_sec]
                if target_items:
                    last_pos = self.household.blocks.index(target_items[-1])
                    self.household.blocks.insert(last_pos + 1, block)
                else:
                    # Target section has no items yet: find insertion point before curr_sec or later sections
                    later_secs = set(group_secs[sec_idx:])
                    insert_pos = len(self.household.blocks)
                    for i, b in enumerate(self.household.blocks):
                        if self._normalize_block_section(b) in later_secs:
                            insert_pos = i
                            break
                    self.household.blocks.insert(insert_pos, block)
        else:
            if idx < len(items) - 1:
                # Swap with next item in same section
                next_b = items[idx + 1]
                n_idx = self.household.blocks.index(next_b)
                c_idx = self.household.blocks.index(block)
                self.household.blocks[n_idx], self.household.blocks[c_idx] = self.household.blocks[c_idx], self.household.blocks[n_idx]
            elif 0 <= sec_idx < len(group_secs) - 1:
                # Transition DOWN to next section in group
                target_sec = group_secs[sec_idx + 1]
                self.household.update_block_for_section(block, target_sec)
                self.household.blocks.remove(block)
                # Place at beginning of target_sec
                target_items = [b for b in self.household.blocks if self._normalize_block_section(b) == target_sec]
                if target_items:
                    first_pos = self.household.blocks.index(target_items[0])
                    self.household.blocks.insert(first_pos, block)
                else:
                    # Target section has no items yet: place right after last item of earlier sections
                    earlier_secs = set(group_secs[:sec_idx + 1])
                    insert_pos = 0
                    for i, b in enumerate(self.household.blocks):
                        if self._normalize_block_section(b) in earlier_secs:
                            insert_pos = i + 1
                    self.household.blocks.insert(insert_pos, block)

        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)
        return True

    def can_move_adjustment(self, block: MainItemBlock, adj: AdjustmentItem, direction: int) -> bool:
        """Check if adjustment can be moved in direction within parent block."""
        if not self.household or block not in self.household.blocks or adj not in block.adjustments:
            return False
        idx = block.adjustments.index(adj)
        new_idx = idx + direction
        return 0 <= new_idx < len(block.adjustments)

    def move_adjustment(self, block: MainItemBlock, adj: AdjustmentItem, direction: int) -> bool:
        """Move an adjustment up or down among siblings within its parent block."""
        if not self.can_move_adjustment(block, adj, direction):
            return False
        idx = block.adjustments.index(adj)
        new_idx = idx + direction
        self.beginResetModel()
        block.adjustments.remove(adj)
        block.adjustments.insert(new_idx, adj)
        self._rebuild_row_mapping()
        self.endResetModel()
        self.totalAmountChanged.emit(self.household.total_amount)
        return True
