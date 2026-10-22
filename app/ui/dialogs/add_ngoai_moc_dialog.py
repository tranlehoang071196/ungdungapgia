"""
Dialog for creating or editing an out-of-boundary (Ngoài mốc) sub-section on-demand.
Allows choosing target category (Section II or III), pre-set support rates (70%, 50%, or custom %),
and custom display name.
"""
from typing import Optional, Dict, Any
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QDoubleSpinBox, QRadioButton,
    QButtonGroup, QFrame, QMessageBox
)
from core.models import is_sec_ii

class AddNgoaiMocDialog(QDialog):
    def __init__(self, household, default_prefix: str = "II", edit_sec_code: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.household = household
        self.default_prefix = default_prefix
        self.edit_sec_code = edit_sec_code
        self.result_data: Optional[Dict[str, Any]] = None

        title = "✏️ Chỉnh Sửa Phân Nhóm Ngoài Mốc" if edit_sec_code else "➕ Thêm Phân Nhóm Ngoài Mốc Mới"
        self.setWindowTitle(title)
        self.setFixedSize(540, 420)
        self._init_ui()
        self._populate_initial_data()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # Header banner
        header = QFrame()
        header.setFixedHeight(46)
        header.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #B45309, stop:1 #D97706);
                border-radius: 6px;
            }
        """)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(12, 0, 12, 0)
        lbl_h = QLabel("QUẢN LÝ PHÂN NHÓM TÀI SẢN NGOÀI MỐC THEO THỜI ĐIỂM" if not self.edit_sec_code else "ĐỔI TÊN / TỶ LỆ HỖ TRỢ NGOÀI MỐC")
        lbl_h.setStyleSheet("color: #FFFFFF; font-weight: bold; font-size: 13px;")
        h_layout.addWidget(lbl_h)
        layout.addWidget(header)

        # 1. Target Section ComboBox
        row_sec = QHBoxLayout()
        lbl_sec = QLabel("Thuộc mục lớn:")
        lbl_sec.setFixedWidth(130)
        lbl_sec.setStyleSheet("font-weight: bold; color: #1E293B;")
        self.cbo_prefix = QComboBox()
        self.cbo_prefix.addItem("Mục II - Nhà cửa, vật kiến trúc", "II")
        self.cbo_prefix.addItem("Mục III - Cây cối, hoa màu", "III")
        self.cbo_prefix.setStyleSheet("padding: 5px; font-size: 12px;")
        if self.edit_sec_code:
            self.cbo_prefix.setEnabled(False)
        else:
            self.cbo_prefix.currentIndexChanged.connect(self._on_preset_changed)
        row_sec.addWidget(lbl_sec)
        row_sec.addWidget(self.cbo_prefix, 1)
        layout.addLayout(row_sec)

        # 2. Preset Radio Buttons
        row_preset = QVBoxLayout()
        row_preset.setSpacing(6)
        lbl_pr = QLabel("Mẫu mức hỗ trợ thường dùng:")
        lbl_pr.setStyleSheet("font-weight: bold; color: #1E293B;")
        row_preset.addWidget(lbl_pr)

        self.btn_group = QButtonGroup(self)
        self.rb_70 = QRadioButton("Mức 70% (Tài sản ngoài mốc theo quy định thông thường)")
        self.rb_50 = QRadioButton("Mức 50% (Tài sản ngoài mốc xây dựng sau thời điểm quy định)")
        self.rb_custom = QRadioButton("Tùy chọn mức khác (tự nhập %)")

        self.btn_group.addButton(self.rb_70, 70)
        self.btn_group.addButton(self.rb_50, 50)
        self.btn_group.addButton(self.rb_custom, 0)

        for rb in (self.rb_70, self.rb_50, self.rb_custom):
            rb.setStyleSheet("font-size: 12px; color: #334155;")
            row_preset.addWidget(rb)

        self.btn_group.idClicked.connect(self._on_preset_changed)
        layout.addLayout(row_preset)

        # 3. Rate input
        row_rate = QHBoxLayout()
        lbl_rate = QLabel("Tỷ lệ hỗ trợ áp dụng:")
        lbl_rate.setFixedWidth(130)
        lbl_rate.setStyleSheet("font-weight: bold; color: #1E293B;")
        self.spin_rate = QDoubleSpinBox()
        self.spin_rate.setRange(1.0, 100.0)
        self.spin_rate.setValue(70.0)
        self.spin_rate.setSuffix(" %")
        self.spin_rate.setDecimals(1)
        self.spin_rate.setStyleSheet("padding: 4px; font-weight: bold; font-size: 13px; color: #B45309;")
        self.spin_rate.valueChanged.connect(self._on_rate_value_changed)
        row_rate.addWidget(lbl_rate)
        row_rate.addWidget(self.spin_rate)
        row_rate.addStretch()
        layout.addLayout(row_rate)

        # 4. Custom Section Name
        row_name = QVBoxLayout()
        row_name.setSpacing(4)
        lbl_name = QLabel("Tên hiển thị trên tiêu đề bảng tính:")
        lbl_name.setStyleSheet("font-weight: bold; color: #1E293B;")
        self.txt_name = QLineEdit()
        self.txt_name.setStyleSheet("""
            QLineEdit {
                background: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 4px;
                padding: 6px 8px;
                font-size: 12px;
                font-weight: bold;
                color: #0F172A;
            }
            QLineEdit:focus {
                border-color: #D97706;
            }
        """)
        row_name.addWidget(lbl_name)
        row_name.addWidget(self.txt_name)
        layout.addLayout(row_name)

        layout.addStretch()

        # Action buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)

        self.btn_save = QPushButton("➕ Tạo Phân Nhóm" if not self.edit_sec_code else "💾 Lưu Thay Đổi")
        self.btn_save.setFixedHeight(36)
        self.btn_save.setStyleSheet("""
            QPushButton {
                background-color: #D97706;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 4px;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #B45309;
            }
        """)
        self.btn_save.clicked.connect(self._on_save)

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

        btn_box.addStretch()
        btn_box.addWidget(self.btn_save)
        btn_box.addWidget(btn_cancel)
        layout.addLayout(btn_box)

    def _populate_initial_data(self):
        if self.edit_sec_code:
            prefix = "II" if is_sec_ii(self.edit_sec_code) else "III"
            idx = 0 if prefix == "II" else 1
            self.cbo_prefix.setCurrentIndex(idx)

            curr_name = self.household.get_section_name(self.edit_sec_code)
            curr_hs = self.household.get_section_coefficient(self.edit_sec_code)
            curr_pct = round(curr_hs * 100.0, 1)

            self.spin_rate.setValue(curr_pct)
            self.txt_name.setText(curr_name)

            if abs(curr_pct - 70.0) < 0.1:
                self.rb_70.setChecked(True)
            elif abs(curr_pct - 50.0) < 0.1:
                self.rb_50.setChecked(True)
            else:
                self.rb_custom.setChecked(True)
        else:
            idx = 0 if self.default_prefix == "II" else 1
            self.cbo_prefix.setCurrentIndex(idx)
            self.rb_70.setChecked(True)
            self.spin_rate.setValue(70.0)
            self._update_suggested_name()

    def _on_preset_changed(self):
        chosen_id = self.btn_group.checkedId()
        self.spin_rate.blockSignals(True)
        if chosen_id == 70:
            self.spin_rate.setValue(70.0)
        elif chosen_id == 50:
            self.spin_rate.setValue(50.0)
        elif chosen_id == 0:
            self.spin_rate.setFocus()
            self.spin_rate.selectAll()
        self.spin_rate.blockSignals(False)

        self._update_suggested_name()

    def _on_rate_value_changed(self, val: float):
        # Tự động đồng bộ radio button theo tỷ lệ % đang nhập
        self.btn_group.blockSignals(True)
        if abs(val - 70.0) < 0.05:
            self.rb_70.setChecked(True)
        elif abs(val - 50.0) < 0.05:
            self.rb_50.setChecked(True)
        else:
            self.rb_custom.setChecked(True)
        self.btn_group.blockSignals(False)

        if not self.edit_sec_code:
            self._update_suggested_name()

    def _update_suggested_name(self):
        prefix = self.cbo_prefix.currentData()
        rate = self.spin_rate.value()
        sec_label = "Nhà cửa, vật kiến trúc" if prefix == "II" else "Cây cối, hoa màu"

        # Auto-compute next section index for preview
        existing = self.household.get_active_ngoai_moc_sections(prefix)
        next_letter = "b"
        if len(existing) == 1 and existing[0].endswith(".b"):
            next_letter = "c"
        elif len(existing) >= 2:
            next_letter = chr(ord('b') + len(existing))

        if abs(rate - 70.0) < 0.1:
            suggested = f"{sec_label} (Ngoài mốc - Hỗ trợ 70%)"
        elif abs(rate - 50.0) < 0.1:
            suggested = f"{sec_label} (Ngoài mốc xây dựng sau thời điểm quy định - Hỗ trợ 50%)"
        else:
            suggested = f"{sec_label} (Ngoài mốc - Hỗ trợ {rate:g}%)"

        self.txt_name.setText(suggested)

    def _on_save(self):
        name = self.txt_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập tên hiển thị cho phân nhóm ngoài mốc.")
            return

        prefix = self.cbo_prefix.currentData()
        rate = self.spin_rate.value()
        coeff = rate / 100.0

        if self.edit_sec_code:
            sec_code = self.edit_sec_code
        else:
            # Determine unique sec_code
            existing = self.household.get_active_ngoai_moc_sections(prefix)
            if not existing:
                sec_code = f"{prefix}.b"
            else:
                candidate_letters = ["b", "c", "d", "e", "f", "g"]
                chosen_suffix = None
                for letter in candidate_letters:
                    cand = f"{prefix}.{letter}"
                    if cand not in existing:
                        chosen_suffix = cand
                        break
                sec_code = chosen_suffix or f"{prefix}.b.{len(existing)+1}"

        self.result_data = {
            "sec_code": sec_code,
            "prefix": prefix,
            "name": name,
            "coeff": coeff,
            "rate_percent": rate
        }
        self.accept()
