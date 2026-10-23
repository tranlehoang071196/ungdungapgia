"""
Enhanced QTableView with Excel navigation, copy/paste, per-row delete buttons, and context menu.
"""
from html import escape
from typing import Optional
from PySide6.QtCore import Qt, QModelIndex, Signal, QEvent
from PySide6.QtGui import QFont, QFontMetrics, QKeySequence, QAction, QHelpEvent, QColor, QPen, QPainter
from PySide6.QtWidgets import (
    QTableView, QHeaderView, QApplication, QMenu, QMessageBox,
    QToolTip,
    QStyledItemDelegate, QStyleOptionViewItem, QStyle
)
from core.models import is_sec_ii, is_sec_iii


class RowSelectionDelegate(QStyledItemDelegate):
    """Highlight the selected row without replacing each cell's text color."""

    def __init__(self, view, parent=None):
        super().__init__(parent or view)
        self.view = view

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        current = self.view.currentIndex()
        if option.state & QStyle.State_Selected:
            # Let the model's ForegroundRole render normally.  The default
            # selected state would replace price/amount colors with one color.
            styled.state = option.state & ~QStyle.State_Selected
            styled.backgroundBrush = QColor(
                "#D6E8FF" if current.isValid() and index == current else "#EEF5FF"
            )
        QApplication.style().drawControl(QStyle.CE_ItemViewItem, styled, painter, self.view)

        if current.isValid() and index == current:
            painter.save()
            painter.setPen(QPen(QColor("#1D4ED8"), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(option.rect.adjusted(1, 1, -2, -2))
            painter.restore()


class DeleteButtonDelegate(QStyledItemDelegate):
    clicked = Signal(int)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._font = QFont("Segoe UI", 10, QFont.Bold)

    @staticmethod
    def _button_rect(rect):
        dx = max(0, (rect.width() - 24) // 2)
        dy = max(0, (rect.height() - 22) // 2)
        return rect.adjusted(dx, dy, -dx, -dy)

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        current = self.view.currentIndex()
        if option.state & QStyle.State_Selected:
            styled.state = option.state & ~QStyle.State_Selected
            styled.backgroundBrush = QColor(
                "#D6E8FF" if current.isValid() and index == current else "#EEF5FF"
            )
        QApplication.style().drawControl(QStyle.CE_ItemViewItem, styled, painter, self.view)

        button_rect = self._button_rect(option.rect)
        hovered = bool(option.state & QStyle.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#EF4444" if hovered else "#CBD5E1")))
        painter.setBrush(QColor("#EF4444" if hovered else "#E2E8F0"))
        painter.drawRoundedRect(button_rect, 4, 4)
        painter.setFont(self._font)
        painter.setPen(QColor("#FFFFFF" if hovered else "#64748B"))
        painter.drawText(button_rect, Qt.AlignCenter, "✕")
        painter.restore()

        if current.isValid() and index == current:
            painter.save()
            painter.setPen(QPen(QColor("#1D4ED8"), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(option.rect.adjusted(1, 1, -2, -2))
            painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            return False
        if event.button() != Qt.LeftButton:
            return False

        button_rect = self._button_rect(option.rect)
        if not button_rect.contains(event.pos()):
            return False
        if event.type() == QEvent.MouseButtonRelease:
            self.clicked.emit(index.row())
        return True

class SpreadsheetTableView(QTableView):
    requestAddAdjustment = Signal(int)  # row index
    requestDeleteRow = Signal(int)      # row index
    requestRenameRow = Signal(int)      # row index
    requestMoveRowUp = Signal(int)      # row index
    requestMoveRowDown = Signal(int)    # row index
    requestMoveAdjUp = Signal(int)      # row index
    requestMoveAdjDown = Signal(int)    # row index
    requestApplyCatalogItem = Signal(int)  # row index
    requestResynthesizeName = Signal(int)  # row index
    requestDuplicateRow = Signal(int)      # row index (kept for compatibility)
    requestCopyRow = Signal(int)           # row index
    requestCopyRows = Signal(list)         # list of row indices
    requestPasteRow = Signal(int)          # target row index
    requestPasteAdjustments = Signal(int)  # target row index to paste copied adjustments
    requestInsertBlankRow = Signal(int)    # row index
    requestSwitchSection = Signal(int, str)  # row index, target_section
    requestAddNgoaiMocSection = Signal(str)  # sec_prefix ("II" or "III")
    requestEditNgoaiMocSection = Signal(str)  # sec_code (e.g. "II.b")
    requestRemoveNgoaiMocSection = Signal(str)  # sec_code (e.g. "II.b")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._copied_block = None
        self.setAlternatingRowColors(False)
        # Selecting one cell selects the complete row so the active record is
        # immediately visible across all columns.
        self.setSelectionBehavior(QTableView.SelectRows)
        self.setSelectionMode(QTableView.ExtendedSelection)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.horizontalHeader().setFixedHeight(42)

        font = QFont("Segoe UI", 9)
        self.setFont(font)
        self.horizontalHeader().setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.setTabKeyNavigation(True)
        self.setWordWrap(True)
        self._row_selection_delegate = RowSelectionDelegate(self, self)
        self.setItemDelegate(self._row_selection_delegate)
        self._delete_button_delegate = DeleteButtonDelegate(self)
        self._delete_button_delegate.clicked.connect(self.requestDeleteRow.emit)
        self.setItemDelegateForColumn(7, self._delete_button_delegate)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def viewportEvent(self, event):
        """Show a wrapped fixed-width tooltip only for cells that are elided."""
        if event.type() == QEvent.ToolTip and isinstance(event, QHelpEvent):
            idx = self.indexAt(event.pos())
            if idx.isValid() and self.model():
                if idx.column() == getattr(self.model(), "COL_DELETE", 7):
                    rows = getattr(self.model(), "rows", ())
                    if 0 <= idx.row() < len(rows) and rows[idx.row()].row_type == "SECTION":
                        text = "Xóa toàn bộ mục lớn này"
                    else:
                        text = "Xóa dòng này"
                    QToolTip.showText(event.globalPos(), text, self, self.visualRect(idx), 8000)
                    return True

                value = self.model().data(idx, Qt.DisplayRole)
                text = str(value or "")
                rect = self.visualRect(idx)
                available = max(20, rect.width() - 14)
                metrics = QFontMetrics(self.font())
                is_elided = any(
                    metrics.horizontalAdvance(line) > available
                    for line in (text.splitlines() or [text])
                )
                if not text or not is_elided:
                    QToolTip.hideText()
                    return True

                tooltip = self.model().data(idx, Qt.ToolTipRole) or text
                tooltip_html = escape(str(tooltip)).replace("\n", "<br>")
                # Rich-text tooltips wrap long descriptions instead of
                # producing a single very wide line.
                wrapped = (
                    "<div style='width:520px; white-space:normal; "
                    "font-family:Segoe UI; font-size:9pt; color:#F8FAFC; line-height:1.4;'>"
                    f"{tooltip_html}</div>"
                )
                QToolTip.showText(event.globalPos(), wrapped, self, rect, 8000)
                return True
        return super().viewportEvent(event)

    def setModel(self, model):
        super().setModel(model)
        if model:
            self.selectionModel().currentChanged.connect(lambda *_: self.viewport().update())
            self._apply_column_widths()

    def _apply_column_widths(self):
        h = self.horizontalHeader()
        h.resizeSection(0, 50)   # TT
        h.setSectionResizeMode(1, QHeaderView.Stretch)  # Name expands
        h.resizeSection(2, 65)   # DVT
        h.resizeSection(3, 105)  # Qty
        h.resizeSection(4, 150)  # Price
        h.resizeSection(5, 65)   # HS
        h.resizeSection(6, 140)  # Amount
        h.resizeSection(7, 46)   # Delete button
        h.setSectionResizeMode(7, QHeaderView.Fixed)

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.pos())
        if index.isValid() and index.column() == getattr(self.model(), "COL_DELETE", 7):
            self.viewport().setCursor(Qt.PointingHandCursor)
        else:
            self.viewport().unsetCursor()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        # Alt+Up or Ctrl+Up -> Move Row Up
        if event.key() == Qt.Key_Up and ((event.modifiers() & Qt.AltModifier) or (event.modifiers() & Qt.ControlModifier)):
            curr = self.currentIndex()
            if curr.isValid() and self.state() != QTableView.EditingState:
                self.requestMoveRowUp.emit(curr.row())
                event.accept()
                return

        # Alt+Down or Ctrl+Down -> Move Row Down
        if event.key() == Qt.Key_Down and ((event.modifiers() & Qt.AltModifier) or (event.modifiers() & Qt.ControlModifier)):
            curr = self.currentIndex()
            if curr.isValid() and self.state() != QTableView.EditingState:
                self.requestMoveRowDown.emit(curr.row())
                event.accept()
                return

        # Enter -> Move Down
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            curr = self.currentIndex()
            if curr.isValid() and self.state() != QTableView.EditingState:
                next_row = curr.row() + 1
                if next_row < self.model().rowCount():
                    next_idx = self.model().index(next_row, curr.column())
                    self.setCurrentIndex(next_idx)
                event.accept()
                return

        # Ctrl+N -> Insert blank row
        if event.key() == Qt.Key_N and (event.modifiers() & Qt.ControlModifier):
            curr = self.currentIndex()
            if curr.isValid() and self.state() != QTableView.EditingState:
                self.requestInsertBlankRow.emit(curr.row())
                event.accept()
                return

        # Ctrl+C -> Copy row / selected rows
        if event.key() == Qt.Key_C and (event.modifiers() & Qt.ControlModifier):
            if self.state() != QTableView.EditingState:
                sel_rows = self.get_selected_row_indices()
                if sel_rows:
                    self.requestCopyRows.emit(sel_rows)
                    self.requestCopyRow.emit(sel_rows[0])
                    self.copy_selection()
                    event.accept()
                    return

        # Ctrl+V -> Paste row if clipboard has copied block, else paste text
        if event.key() == Qt.Key_V and (event.modifiers() & Qt.ControlModifier):
            curr = self.currentIndex()
            win = self.window()
            has_copied = (
                bool(self._copied_block) or
                (hasattr(win, "_copied_block") and bool(win._copied_block)) or
                (hasattr(win, "_copied_items") and bool(win._copied_items and (win._copied_items.get("blocks") or win._copied_items.get("adjustments"))))
            )
            if curr.isValid() and self.state() != QTableView.EditingState and has_copied:
                self.requestPasteRow.emit(curr.row())
                event.accept()
                return
            else:
                self.paste_clipboard()
                event.accept()
                return

        # Delete key on editable cell
        if event.key() == Qt.Key_Delete:
            selection = self.selectionModel().selectedIndexes()
            for idx in selection:
                if self.model().flags(idx) & Qt.ItemIsEditable:
                    self.model.setData(idx, "", Qt.EditRole)
            event.accept()
            return

        super().keyPressEvent(event)

    def get_selected_row_indices(self) -> List[int]:
        selected = self.selectionModel().selectedIndexes()
        if not selected:
            curr = self.currentIndex()
            return [curr.row()] if curr.isValid() else []
        return sorted(list(set(idx.row() for idx in selected)))

    def copy_selection(self):
        selection = self.selectionModel().selectedIndexes()
        if not selection:
            return

        rows_dict = {}
        for idx in selection:
            rows_dict.setdefault(idx.row(), []).append(idx)

        lines = []
        for r in sorted(rows_dict.keys()):
            cols = sorted(rows_dict[r], key=lambda i: i.column())
            line_vals = [str(self.model().data(c, Qt.DisplayRole) or "") for c in cols]
            lines.append("\t".join(line_vals))

        QApplication.clipboard().setText("\n".join(lines))

    def paste_clipboard(self):
        text = QApplication.clipboard().text()
        if not text:
            return

        curr = self.currentIndex()
        if not curr.isValid():
            return

        start_row = curr.row()
        start_col = curr.column()
        lines = text.strip().split("\n")

        for r_offset, line in enumerate(lines):
            r = start_row + r_offset
            if r >= self.model().rowCount():
                break
            cells = line.split("\t")
            for c_offset, cell_val in enumerate(cells):
                c = start_col + c_offset
                if c >= self.model().columnCount():
                    break
                target_idx = self.model().index(r, c)
                if self.model().flags(target_idx) & Qt.ItemIsEditable:
                    self.model.setData(target_idx, cell_val.strip(), Qt.EditRole)

    def _show_context_menu(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return

        row = index.row()
        ref = self.model().rows[row]
        menu = QMenu(self)

        win = self.window()
        sel_rows = self.get_selected_row_indices()
        if row not in sel_rows:
            sel_rows = [row]

        has_copied_blocks = (
            bool(self._copied_block) or
            (hasattr(win, "_copied_block") and bool(win._copied_block)) or
            (hasattr(win, "_copied_items") and bool(win._copied_items and win._copied_items.get("blocks")))
        )
        has_copied_adjs = (
            hasattr(win, "_copied_items") and bool(win._copied_items and win._copied_items.get("adjustments"))
        )

        if ref.row_type == "SECTION":
            if has_copied_blocks:
                act_paste = menu.addAction("📋 Dán các dòng đã sao chép vào đầu mục này (Ctrl+V)")
                act_paste.triggered.connect(lambda: self.requestPasteRow.emit(row))
            act_blank = menu.addAction("➕ Thêm dòng trống vào mục này (Ctrl+N)")
            act_blank.triggered.connect(lambda: self.requestInsertBlankRow.emit(row))
            menu.addSeparator()

            # Tùy chọn quản lý ngoài mốc cho Section
            is_nm = (ref.sec_code.startswith(("II.", "III.")) and not ref.sec_code.endswith(".a"))
            if is_nm:
                act_edit_nm = menu.addAction("✏️ Đổi tên / Tỷ lệ hỗ trợ nhóm ngoài mốc này...")
                act_edit_nm.triggered.connect(lambda: self.requestEditNgoaiMocSection.emit(ref.sec_code))
                act_rem_nm = menu.addAction("🗑️ Xóa phân nhóm ngoài mốc này")
                act_rem_nm.triggered.connect(lambda: self.requestRemoveNgoaiMocSection.emit(ref.sec_code))
            else:
                if ref.sec_code in ("II", "II.a"):
                    act_add_nm = menu.addAction("➕ Thêm phân nhóm ngoài mốc cho Mục II...")
                    act_add_nm.triggered.connect(lambda: self.requestAddNgoaiMocSection.emit("II"))
                elif ref.sec_code in ("III", "III.a"):
                    act_add_nm = menu.addAction("➕ Thêm phân nhóm ngoài mốc cho Mục III...")
                    act_add_nm.triggered.connect(lambda: self.requestAddNgoaiMocSection.emit("III"))
                menu.addSeparator()
                act_del_sec = menu.addAction("🗑️ Xóa toàn bộ mục này")
                act_del_sec.triggered.connect(lambda: self.requestDeleteRow.emit(row))

            menu.exec(self.viewport().mapToGlobal(pos))
            return

        # Main row or Adj row actions
        copy_label = f"📋 Sao chép {len(sel_rows)} dòng đã chọn (Ctrl+C)" if len(sel_rows) > 1 else ("📋 Sao chép dòng này (Ctrl+C)" if ref.row_type == "MAIN" else "📋 Sao chép dòng quy cách này (Ctrl+C)")
        act_copy_rows = menu.addAction(copy_label)
        act_copy_rows.triggered.connect(lambda: (self.requestCopyRows.emit(sel_rows), self.copy_selection()))

        if has_copied_blocks:
            act_paste = menu.addAction("📋 Dán dòng vào bên dưới (Ctrl+V)")
            act_paste.triggered.connect(lambda: self.requestPasteRow.emit(row))

        if has_copied_adjs and ref.row_type in ("MAIN", "ADJ"):
            act_paste_adj = menu.addAction("📋 Dán các quy cách/điều chỉnh đã copy vào mục này")
            act_paste_adj.triggered.connect(lambda: self.requestPasteAdjustments.emit(row))

        act_blank = menu.addAction("➕ Thêm dòng trống phía dưới (Ctrl+N)")
        act_blank.triggered.connect(lambda: self.requestInsertBlankRow.emit(row))
        menu.addSeparator()

        sec_c = ref.sec_code
        prefix = "II" if is_sec_ii(sec_c) else ("III" if is_sec_iii(sec_c) else "")
        hh = getattr(self.model(), "household", None)
        if prefix and hh and ref.row_type == "MAIN":
            active_nm = hh.get_active_ngoai_moc_sections(prefix)
            if active_nm:
                nm_menu = menu.addMenu("🔄 Chuyển sang phân nhóm...")
                in_sec = f"{prefix}.a"
                in_label = "Trong mốc (100%)"
                act_in = nm_menu.addAction(in_label)
                if sec_c in (prefix, in_sec):
                    act_in.setEnabled(False)
                act_in.triggered.connect(lambda: self.requestSwitchSection.emit(row, in_sec))

                for s in active_nm:
                    s_name = hh.get_section_name(s)
                    s_hs = hh.get_section_coefficient(s)
                    s_pct = round(s_hs * 100.0, 1)
                    s_label = f"Ngoài mốc ({s_pct:g}% - {s})"
                    act_s = nm_menu.addAction(s_label)
                    if sec_c == s:
                        act_s.setEnabled(False)
                    act_s.triggered.connect(lambda checked=False, target_s=s: self.requestSwitchSection.emit(row, target_s))

                nm_menu.addSeparator()
                act_add_new = nm_menu.addAction("➕ Thêm phân nhóm ngoài mốc mới...")
                act_add_new.triggered.connect(lambda: self.requestAddNgoaiMocSection.emit(prefix))
                menu.addSeparator()
            else:
                act_create_nm = menu.addAction(f"➕ Thêm phân nhóm ngoài mốc cho Mục {prefix}...")
                act_create_nm.triggered.connect(lambda: self.requestAddNgoaiMocSection.emit(prefix))
                menu.addSeparator()

        if ref.row_type == "MAIN":
            act_cat = menu.addAction("🔍 Tra cứu & Áp giá QĐ 46 cho mục này...")
            act_cat.triggered.connect(lambda: self.requestApplyCatalogItem.emit(row))
            act_resynth = menu.addAction("⚡ Ghép lại tên chuẩn theo QĐ 46 & Quy cách")
            act_resynth.triggered.connect(lambda: self.requestResynthesizeName.emit(row))
            menu.addSeparator()

            act_up = menu.addAction("⬆ Di chuyển lên (Alt+↑)")
            act_up.triggered.connect(lambda: self.requestMoveRowUp.emit(row))
            act_dn = menu.addAction("⬇ Di chuyển xuống (Alt+↓)")
            act_dn.triggered.connect(lambda: self.requestMoveRowDown.emit(row))
            menu.addSeparator()
        elif ref.row_type == "ADJ":
            b = ref.main_block
            if b and len(b.adjustments) > 1:
                act_adj_up = menu.addAction("⬆ Di chuyển quy cách lên")
                act_adj_up.triggered.connect(lambda: self.requestMoveAdjUp.emit(row))
                act_adj_dn = menu.addAction("⬇ Di chuyển quy cách xuống")
                act_adj_dn.triggered.connect(lambda: self.requestMoveAdjDown.emit(row))
                menu.addSeparator()
            act_up = menu.addAction("⬆ Di chuyển cả mục lên (Alt+↑)")
            act_up.triggered.connect(lambda: self.requestMoveRowUp.emit(row))
            act_dn = menu.addAction("⬇ Di chuyển cả mục xuống (Alt+↓)")
            act_dn.triggered.connect(lambda: self.requestMoveRowDown.emit(row))
            menu.addSeparator()

        act_adj = menu.addAction("➕ Thêm Điều chỉnh/Quy cách")
        act_adj.triggered.connect(lambda: self.requestAddAdjustment.emit(row))

        act_rename = menu.addAction("✏️ Đổi tên dòng này")
        act_rename.triggered.connect(lambda: self.requestRenameRow.emit(row))

        menu.addSeparator()

        act_del = menu.addAction("🗑️ Xóa dòng này")
        act_del.triggered.connect(lambda: self.requestDeleteRow.emit(row))

        menu.exec(self.viewport().mapToGlobal(pos))

        menu.exec(self.viewport().mapToGlobal(pos))
