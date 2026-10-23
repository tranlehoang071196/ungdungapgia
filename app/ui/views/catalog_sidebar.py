"""
Catalog Sidebar View for searching and exploring QĐ 46/2025/QĐ-UBND pricing items.
Supports debounced search, section filtering, and quick composite tree selection chips.
"""
from typing import Optional, Dict, Any, List
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QFont, QStandardItemModel, QStandardItem
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableView, QHeaderView, QComboBox, QMessageBox
)

from data.qd46_repo import QD46Repository
from core.calculator import format_currency, try_eval_expr

class CatalogSidebar(QFrame):
    itemAdded = Signal(dict, float, str, str)  # (item_dict, qty, qty_expr, custom_name)

    def __init__(self, repo: QD46Repository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.setObjectName("SidebarFrame")
        self.setMinimumWidth(320)
        self.setMaximumWidth(420)

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(150)
        self._debounce_timer.timeout.connect(self._do_search)

        self.current_results: List[Dict[str, Any]] = []
        self.selected_item: Optional[Dict[str, Any]] = None
        self.current_tree_name: str = ""

        self._init_ui()
        self._do_search()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Header Title
        title_lbl = QLabel("<b>🔍 TRA CỨU ĐƠN GIÁ QĐ 46/2025</b>")
        title_lbl.setStyleSheet("color: #1E3A8A; font-size: 11px;")
        layout.addWidget(title_lbl)

        # Search Box
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Gõ tên tài sản, cây trồng, nhà cửa...")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self._on_search_text_changed)
        layout.addWidget(self.search_box)

        # Filter Dropdown
        self.cb_filter = QComboBox()
        self.cb_filter.addItems([
            "TẤT CẢ PHÂN MỤC",
            "MỤC I (ĐẤT ĐAI)",
            "MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)",
            "MỤC III (CÂY CỐI, HOA MÀU)"
        ])
        self.cb_filter.currentIndexChanged.connect(lambda: self._do_search())
        layout.addWidget(self.cb_filter)

        # Composite Tree Chips Container (Dynamic)
        self.chip_frame = QFrame()
        self.chip_frame.setVisible(False)
        self.chip_frame.setStyleSheet("background-color: #EEF2FF; border: 1px solid #C7D2FE; border-radius: 6px; padding: 4px;")
        self.chip_layout = QVBoxLayout(self.chip_frame)
        self.chip_layout.setContentsMargins(4, 4, 4, 4)
        self.chip_layout.setSpacing(4)

        self.chip_title = QLabel("🌿 <b>Chọn loại cây cụ thể trong nhóm:</b>")
        self.chip_title.setStyleSheet("color: #4338CA; font-size: 11px;")
        self.chip_layout.addWidget(self.chip_title)

        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(4)
        self.chip_layout.addLayout(self.chips_row)

        layout.addWidget(self.chip_frame)

        # Catalog Table View (3 Columns: Tên, ĐVT, Đơn giá - Không để cột Mã trống)
        self.catalog_view = QTableView()
        self.catalog_view.setSelectionBehavior(QTableView.SelectRows)
        self.catalog_view.setSelectionMode(QTableView.SingleSelection)
        self.catalog_model = QStandardItemModel()
        self.catalog_model.setHorizontalHeaderLabels(["Tên tài sản, cây trồng, công trình", "ĐVT", "Đơn giá"])
        self.catalog_view.setModel(self.catalog_model)
        self.catalog_view.verticalHeader().setVisible(False)
        self.catalog_view.horizontalHeader().setHighlightSections(False)
        self.catalog_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.catalog_view.setColumnWidth(1, 60)
        self.catalog_view.setColumnWidth(2, 95)
        self.catalog_view.setWordWrap(True)

        self.catalog_view.selectionModel().selectionChanged.connect(self._on_item_selected)
        layout.addWidget(self.catalog_view)

        # Quantity & Add Box
        qty_box = QFrame()
        qty_box.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 6px;")
        q_layout = QHBoxLayout(qty_box)
        q_layout.setContentsMargins(4, 4, 4, 4)
        q_layout.setSpacing(6)

        q_lbl = QLabel("<b>Số lượng / KL:</b>")
        q_lbl.setStyleSheet("font-size: 11px;")
        q_layout.addWidget(q_lbl)

        self.txt_qty = QLineEdit("1.0")
        self.txt_qty.setFixedWidth(80)
        self.txt_qty.setPlaceholderText("VD: 5*6")
        q_layout.addWidget(self.txt_qty)

        btn_add = QPushButton("➕ Đưa Vào Bảng Tính")
        btn_add.setObjectName("PrimaryButton")
        btn_add.clicked.connect(self._on_add_clicked)
        q_layout.addWidget(btn_add)

        layout.addWidget(qty_box)

    def _on_search_text_changed(self):
        self._debounce_timer.start()

    def _do_search(self):
        q = self.search_box.text().strip()
        f_text = self.cb_filter.currentText()
        sec_f = "TẤT CẢ"
        if "ĐẤT" in f_text:
            sec_f = "MỤC I (ĐẤT ĐAI)"
        elif "NHÀ" in f_text:
            sec_f = "MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)"
        elif "CÂY" in f_text:
            sec_f = "MỤC III (CÂY CỐI, HOA MÀU)"

        self.current_results = self.repo.search(q, section_filter=sec_f, max_results=100)
        rows = []

        for it in self.current_results:
            n = QStandardItem(str(it.get("name", "")))
            u = QStandardItem(str(it.get("unit", "")))
            p_val = float(it.get("price", 0))
            p = QStandardItem(format_currency(p_val) if p_val > 0 else "")

            # Alignment
            u.setTextAlignment(Qt.AlignCenter)
            p.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

            rows.append([n, u, p])

        self.catalog_view.setUpdatesEnabled(False)
        try:
            self.catalog_model.removeRows(0, self.catalog_model.rowCount())
            if rows:
                self.catalog_model.invisibleRootItem().appendRows(rows)
        finally:
            self.catalog_view.setUpdatesEnabled(True)
            self.catalog_view.viewport().update()

        if self.current_results:
            self.catalog_view.selectRow(0)

    def _on_item_selected(self):
        selected_rows = self.catalog_view.selectionModel().selectedRows()
        if not selected_rows:
            self.selected_item = None
            self.chip_frame.setVisible(False)
            return

        row = selected_rows[0].row()
        if 0 <= row < len(self.current_results):
            self.selected_item = self.current_results[row]
            item_name = self.selected_item.get("name", "")
            cat = self.selected_item.get("category", "")

            # Check if this item has composite tree options
            info = self.repo.get_composite_tree_info(item_name, cat)
            if info and info.get("options"):
                self._render_tree_chips(info["options"])
            else:
                self.chip_frame.setVisible(False)
                self.current_tree_name = ""

    def _render_tree_chips(self, options: List[str]):
        # Clear existing chips
        while self.chips_row.count():
            w = self.chips_row.takeAt(0).widget()
            if w:
                w.deleteLater()

        # Auto-match chip based on current search text
        matched_opt = self.repo.match_sub_option(self.search_box.text(), options)
        self.current_tree_name = matched_opt

        for opt in options[:5]:  # show top 5 chips
            btn = QPushButton(opt)
            btn.setObjectName("ChipButton")
            if opt == matched_opt:
                btn.setStyleSheet("background-color: #4338CA; color: white; font-weight: bold; padding: 3px 8px; border-radius: 10px;")
            btn.clicked.connect(lambda _, name=opt: self._select_tree_chip(name))
            self.chips_row.addWidget(btn)

        self.chips_row.addStretch()
        self.chip_frame.setVisible(True)

    def _select_tree_chip(self, chip_name: str):
        self.current_tree_name = chip_name
        # Update styling of chips
        for i in range(self.chips_row.count()):
            item = self.chips_row.itemAt(i)
            if item and item.widget():
                btn = item.widget()
                if btn.text() == chip_name:
                    btn.setStyleSheet("background-color: #4338CA; color: white; font-weight: bold; padding: 3px 8px; border-radius: 10px;")
                else:
                    btn.setStyleSheet("background-color: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; padding: 3px 8px; border-radius: 10px;")

    def _on_add_clicked(self):
        if not self.selected_item:
            return

        qty_text = self.txt_qty.text().strip()
        qty_val = try_eval_expr(qty_text) if qty_text else None
        if qty_val is None:
            QMessageBox.warning(self, "Khối lượng không hợp lệ", "Vui lòng nhập khối lượng hoặc công thức hợp lệ.")
            self.txt_qty.setFocus()
            return
        qty_expr = qty_text
        custom_name = self.current_tree_name if self.current_tree_name else ""
        self.itemAdded.emit(self.selected_item, qty_val, qty_expr, custom_name)
