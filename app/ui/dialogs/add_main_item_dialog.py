"""
AddMainItemDialog for PySide6.
Dedicated modal dialog for searching and adding catalog main items (QĐ 46 Hà Tĩnh).
Includes multi-criteria relevance search, category tabs, composite tree sub-options chips,
and interactive quantity input.
"""
from typing import Optional, Dict, Any, List
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QRadioButton, QButtonGroup, QScrollArea, QWidget,
    QMessageBox
)
from data.qd46_repo import QD46Repository, remove_accents
from core.calculator import format_currency, try_eval_expr

class AddMainItemDialog(QDialog):
    def __init__(self, repo: QD46Repository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("🔍 Tra Cứu & Thêm Mục Chính (QĐ 46/2025/QĐ-UBND)")
        self.resize(980, 720)
        self.setMinimumSize(840, 560)

        self.selected_catalog_item: Optional[Dict[str, Any]] = None
        self.selected_tree_sub_name: Optional[str] = None
        self.result_data: Optional[Dict[str, Any]] = None

        self.filtered_items: List[Dict[str, Any]] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._filter_results)

        self._init_ui()
        self._filter_results()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # 1. Top Banner
        top_banner = QFrame()
        top_banner.setFixedHeight(44)
        top_banner.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1E3A8A, stop:1 #1E40AF);
                border-radius: 4px;
            }
        """)
        tb_layout = QHBoxLayout(top_banner)
        tb_layout.setContentsMargins(12, 0, 12, 0)
        lbl_banner = QLabel("TRA CỨU DANH MỤC TÀI SẢN, NHÀ CỬA, CÂY TRỒNG (QĐ 46 HÀ TĨNH)")
        lbl_banner.setStyleSheet("color: #FFFFFF; font-weight: bold; font-size: 13px;")
        tb_layout.addWidget(lbl_banner)
        layout.addWidget(top_banner)

        # 2. Search Bar
        search_box = QHBoxLayout()
        search_box.setSpacing(6)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("🔍 Gõ từ khóa tìm kiếm (Ví dụ: nha 2 tang, cot cong, buoi, ao ca, gieng khoan...)")
        self.txt_search.setFixedHeight(38)
        self.txt_search.setStyleSheet("""
            QLineEdit {
                background-color: #FFFFFF;
                border: 1.5px solid #94A3B8;
                border-radius: 4px;
                padding: 0 10px;
                font-size: 13px;
            }
            QLineEdit:focus {
                border-color: #2563EB;
            }
        """)
        self.txt_search.textChanged.connect(self._schedule_filter_results)
        self.txt_search.returnPressed.connect(self._filter_results)
        search_box.addWidget(self.txt_search, 1)

        btn_clear = QPushButton("✕")
        btn_clear.setFixedSize(38, 38)
        btn_clear.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                font-weight: bold;
                color: #64748B;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
        """)
        btn_clear.clicked.connect(lambda: self.txt_search.clear())
        search_box.addWidget(btn_clear)
        layout.addLayout(search_box)

        # 3. Category Filter Buttons
        cat_box = QHBoxLayout()
        cat_box.setSpacing(6)
        self.cat_group = QButtonGroup(self)
        self.categories = [
            ("Tất cả", "all"),
            ("Nhà ở (PL01)", "nhà"),
            ("CT khác", "công trình"),
            ("Cây cối (PL02)", "cây"),
            ("Thủy sản", "thủy sản"),
            ("Mồ mả", "mồ mả")
        ]
        for idx, (label, val) in enumerate(self.categories):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(30)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #F1F5F9;
                    border: 1px solid #CBD5E1;
                    border-radius: 15px;
                    padding: 0 12px;
                    font-size: 12px;
                    color: #334155;
                }
                QPushButton:checked {
                    background-color: #2563EB;
                    color: #FFFFFF;
                    font-weight: bold;
                    border-color: #1D4ED8;
                }
                QPushButton:hover:!checked {
                    background-color: #E2E8F0;
                }
            """)
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(self._filter_results)
            self.cat_group.addButton(btn, idx)
            cat_box.addWidget(btn)
        cat_box.addStretch()
        layout.addLayout(cat_box)

        # Count label
        self.lbl_count = QLabel("Đang hiển thị: 0 kết quả")
        self.lbl_count.setStyleSheet("color: #64748B; font-size: 11px; font-style: italic;")
        layout.addWidget(self.lbl_count)

        # 4. Results Table
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Mục / Tên tài sản, cây trồng, công trình", "Phân loại", "ĐVT", "Đơn giá"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                gridline-color: #F1F5F9;
                selection-background-color: #DBEAFE;
                selection-color: #1E3A8A;
                font-size: 12px;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #1E293B;
                padding: 6px;
                font-weight: bold;
                border: 1px solid #E2E8F0;
            }
        """)
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.table.itemDoubleClicked.connect(lambda _: self._on_confirm())
        layout.addWidget(self.table, 1)

        # 5. Composite Tree Chips Container (Hidden by default)
        self.tree_sub_frame = QFrame()
        self.tree_sub_frame.setStyleSheet("""
            QFrame {
                background-color: #F5F3FF;
                border: 1px solid #C4B5FD;
                border-radius: 6px;
            }
        """)
        self.tree_sub_layout = QVBoxLayout(self.tree_sub_frame)
        self.tree_sub_layout.setContentsMargins(10, 8, 10, 8)
        self.tree_sub_layout.setSpacing(6)

        lbl_tree_guide = QLabel("🌿 MỤC NÀY GỒM NHIỀU LOẠI CÂY TRỒNG — Vui lòng chọn loại cây cụ thể để ghi vào biên bản & bảng tính:")
        lbl_tree_guide.setStyleSheet("color: #6D28D9; font-weight: bold; font-size: 12px;")
        self.tree_sub_layout.addWidget(lbl_tree_guide)

        self.chips_widget = QWidget()
        self.chips_layout = QHBoxLayout(self.chips_widget)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(6)
        self.tree_sub_layout.addWidget(self.chips_widget)

        self.other_row = QWidget()
        other_layout = QHBoxLayout(self.other_row)
        other_layout.setContentsMargins(0, 0, 0, 0)
        lbl_oth = QLabel("Gõ loại cây cụ thể (trong ngoặc):")
        lbl_oth.setStyleSheet("color: #4C1D95; font-weight: bold; font-size: 12px;")
        other_layout.addWidget(lbl_oth)
        self.txt_other = QLineEdit()
        self.txt_other.setPlaceholderText("Ví dụ: bơ, chôm chôm, vú sữa...")
        self.txt_other.setFixedHeight(30)
        self.txt_other.textChanged.connect(self._on_other_text_changed)
        other_layout.addWidget(self.txt_other, 1)
        self.tree_sub_layout.addWidget(self.other_row)
        self.other_row.hide()

        self.lbl_tree_preview = QLabel()
        self.lbl_tree_preview.setStyleSheet("color: #15803D; font-weight: bold; font-size: 12px;")
        self.tree_sub_layout.addWidget(self.lbl_tree_preview)

        self.tree_sub_frame.hide()
        layout.addWidget(self.tree_sub_frame)

        # 6. Bottom Action Bar
        btm_box = QFrame()
        btm_box.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
        """)
        b_layout = QHBoxLayout(btm_box)
        b_layout.setContentsMargins(12, 8, 12, 8)
        b_layout.setSpacing(10)

        self.lbl_chosen = QLabel("Chưa chọn mục nào")
        self.lbl_chosen.setStyleSheet("font-size: 12px; font-weight: bold; color: #1E293B;")
        b_layout.addWidget(self.lbl_chosen, 1)

        lbl_kl = QLabel("Số lượng / KL:")
        lbl_kl.setStyleSheet("font-size: 12px; font-weight: bold;")
        b_layout.addWidget(lbl_kl)

        self.txt_qty = QLineEdit("1.0")
        self.txt_qty.setFixedWidth(80)
        self.txt_qty.setFixedHeight(32)
        self.txt_qty.setAlignment(Qt.AlignCenter)
        self.txt_qty.setStyleSheet("""
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                font-weight: bold;
                font-size: 12px;
            }
        """)
        b_layout.addWidget(self.txt_qty)

        self.btn_confirm = QPushButton("➕ Đưa Vào Bảng Tính")
        self.btn_confirm.setFixedHeight(36)
        self.btn_confirm.setEnabled(False)
        self.btn_confirm.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 4px;
                font-size: 12px;
                font-weight: bold;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
            QPushButton:disabled {
                background-color: #94A3B8;
            }
        """)
        self.btn_confirm.clicked.connect(self._on_confirm)
        b_layout.addWidget(self.btn_confirm)

        btn_cancel = QPushButton("Đóng")
        btn_cancel.setFixedHeight(36)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        btn_cancel.clicked.connect(self.reject)
        b_layout.addWidget(btn_cancel)

        layout.addWidget(btm_box)

    def _schedule_filter_results(self):
        self._search_timer.start()

    def _filter_results(self):
        self._search_timer.stop()
        query = self.txt_search.text().strip()
        cat_idx = self.cat_group.checkedId()
        _, cat_filter = self.categories[cat_idx if cat_idx >= 0 else 0]

        items = self.repo.search(query, category_filter=cat_filter, limit=60)
        self.filtered_items = items
        self.lbl_count.setText(f"Tìm thấy: {len(items)} mục (Hiển thị tối đa 60 mục phù hợp nhất)")

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(items))
            for row, it in enumerate(items):
                item_name = QTableWidgetItem(it.get("name", ""))
                self.table.setItem(row, 0, item_name)

                item_cat = QTableWidgetItem(it.get("category", ""))
                item_cat.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, 1, item_cat)

                item_unit = QTableWidgetItem(it.get("unit", ""))
                item_unit.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, 2, item_unit)

                price_val = it.get("price", 0)
                item_price = QTableWidgetItem(format_currency(price_val) if price_val > 0 else "Theo quy cách")
                item_price.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, 3, item_price)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.viewport().update()

    def _on_table_selection_changed(self):
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            self.btn_confirm.setEnabled(False)
            self.selected_catalog_item = None
            self.tree_sub_frame.hide()
            self.lbl_chosen.setText("Chưa chọn mục nào")
            return

        row = selected_rows[0].row()
        if 0 <= row < len(self.filtered_items):
            it = self.filtered_items[row]
            self.selected_catalog_item = it
            self.btn_confirm.setEnabled(True)

            tree_info = self.repo.get_composite_tree_info(it.get("name", ""), it.get("category", ""))
            if tree_info:
                self.tree_sub_frame.show()
                self._render_tree_chips(it, tree_info)
            else:
                self.tree_sub_frame.hide()
                self.selected_tree_sub_name = it.get("name", "")
                self.lbl_chosen.setText(f"Đã chọn: <b>{it.get('name')}</b> ({it.get('unit')}) — {format_currency(it.get('price', 0))}")

    def _render_tree_chips(self, it: Dict[str, Any], tree_info: Dict[str, Any]):
        # Clear chips layout
        while self.chips_layout.count() > 0:
            child = self.chips_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        self.chip_buttons = {}
        options = tree_info.get("options", [])
        matched = self.repo.match_sub_option(self.txt_search.text(), options)

        for opt in options:
            btn = QPushButton(opt)
            btn.setCheckable(True)
            btn.setFixedHeight(30)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #EDE9FE;
                    color: #5B21B6;
                    border: 1px solid #C4B5FD;
                    border-radius: 15px;
                    padding: 0 12px;
                    font-weight: bold;
                    font-size: 11px;
                }
                QPushButton:checked {
                    background-color: #7C3AED;
                    color: #FFFFFF;
                    border-color: #6D28D9;
                }
                QPushButton:hover:!checked {
                    background-color: #DDD6FE;
                }
            """)
            btn.clicked.connect(lambda checked, o=opt: self._set_sub_choice(o, False))
            self.chips_layout.addWidget(btn)
            self.chip_buttons[opt] = btn

        if tree_info.get("has_other"):
            other_lbl = tree_info.get("other_label", "Cây ăn quả khác")
            btn_oth = QPushButton(f"{other_lbl} (...)")
            btn_oth.setCheckable(True)
            btn_oth.setFixedHeight(30)
            btn_oth.setStyleSheet("""
                QPushButton {
                    background-color: #EDE9FE;
                    color: #5B21B6;
                    border: 1px solid #C4B5FD;
                    border-radius: 15px;
                    padding: 0 12px;
                    font-weight: bold;
                    font-size: 11px;
                }
                QPushButton:checked {
                    background-color: #7C3AED;
                    color: #FFFFFF;
                    border-color: #6D28D9;
                }
                QPushButton:hover:!checked {
                    background-color: #DDD6FE;
                }
            """)
            btn_oth.clicked.connect(lambda checked, ol=other_lbl: self._set_sub_choice(ol, True))
            self.chips_layout.addWidget(btn_oth)
            self.chip_buttons["__other__"] = btn_oth

        self.chips_layout.addStretch()
        self._set_sub_choice(matched, False)

    def _set_sub_choice(self, chosen_opt: str, is_other: bool):
        for k, btn in self.chip_buttons.items():
            btn.setChecked((k == "__other__") if is_other else (k == chosen_opt))

        if is_other:
            self.other_row.show()
            self.txt_other.setFocus()
            self._on_other_text_changed()
        else:
            self.other_row.hide()
            self.selected_tree_sub_name = chosen_opt
            self.lbl_tree_preview.setText(f"👉 Tên sẽ hiển thị trên biên bản: {chosen_opt} (Áp dụng bảng quy cách QĐ 46)")
            self.lbl_chosen.setText(f"Đã chọn: <b>{chosen_opt}</b> • Đơn giá theo quy cách QĐ 46")

    def _on_other_text_changed(self):
        custom = self.txt_other.text().strip()
        if custom:
            full = f"Cây ăn quả khác ({custom})"
        else:
            full = "Cây ăn quả khác (...)"
        self.selected_tree_sub_name = full
        self.lbl_tree_preview.setText(f"👉 Tên sẽ hiển thị trên biên bản: {full} (Áp dụng bảng quy cách QĐ 46)")
        self.lbl_chosen.setText(f"Đã chọn: <b>{full}</b> • Đơn giá theo quy cách QĐ 46")

    def _on_confirm(self):
        if not self.selected_catalog_item:
            return

        qty_text = self.txt_qty.text().strip()
        qty_val = try_eval_expr(qty_text) if qty_text else None
        if qty_val is None:
            QMessageBox.warning(self, "Khối lượng không hợp lệ", "Vui lòng nhập khối lượng hoặc công thức hợp lệ.")
            self.txt_qty.setFocus()
            return
        qty_expr = qty_text

        it = dict(self.selected_catalog_item)
        if self.selected_tree_sub_name:
            it["name"] = self.selected_tree_sub_name

        self.result_data = {
            "item": it,
            "qty": qty_val,
            "qty_expr": qty_expr
        }
        self.accept()
