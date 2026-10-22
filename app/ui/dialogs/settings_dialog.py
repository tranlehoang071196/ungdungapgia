"""
Settings Dialog for Project Metadata, Council Members, Legal Citations, and Leadership Defaults.
"""
import math
from typing import List
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTextEdit, QComboBox, QScrollArea, QWidget,
    QFrame, QTabWidget, QMessageBox
)

from core.models import ProjectData, is_sec_ii
from core.calculator import format_expression_number

class SettingsDialog(QDialog):
    def __init__(self, project: ProjectData, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("⚙️ Cài Đặt Mẫu Dự Án & Căn Cứ Pháp Lý")
        self.resize(750, 600)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        tabs = QTabWidget()

        # TAB 1: THÔNG TIN DỰ ÁN & HỘI ĐỒNG
        tab1 = QWidget()
        l1 = QVBoxLayout(tab1)
        l1.setSpacing(10)

        l1.addWidget(QLabel("<b>Tên Dự án:</b>"))
        self.txt_project = QLineEdit(self.project.ten_du_an)
        l1.addWidget(self.txt_project)

        row_cq = QHBoxLayout()
        v_cq1 = QVBoxLayout()
        v_cq1.addWidget(QLabel("<b>Cơ quan cấp trên:</b>"))
        self.txt_cq_tren = QLineEdit(self.project.co_quan_cap_tren)
        v_cq1.addWidget(self.txt_cq_tren)
        row_cq.addLayout(v_cq1)

        v_cq2 = QVBoxLayout()
        v_cq2.addWidget(QLabel("<b>Đơn vị lập biên bản:</b>"))
        self.txt_don_vi = QLineEdit(self.project.don_vi_lap)
        v_cq2.addWidget(self.txt_don_vi)
        row_cq.addLayout(v_cq2)
        l1.addLayout(row_cq)

        row_so = QHBoxLayout()
        v_so1 = QVBoxLayout()
        v_so1.addWidget(QLabel("<b>Mẫu số BB Áp giá:</b>"))
        self.txt_bbag = QLineEdit(self.project.so_bbag_template)
        v_so1.addWidget(self.txt_bbag)
        row_so.addLayout(v_so1)

        v_so2 = QVBoxLayout()
        v_so2.addWidget(QLabel("<b>Mẫu số BB Kiểm đếm:</b>"))
        self.txt_bbkd = QLineEdit(self.project.so_bbkd_template)
        v_so2.addWidget(self.txt_bbkd)
        row_so.addLayout(v_so2)
        l1.addLayout(row_so)

        l1.addWidget(QLabel("<b>Tên Hội đồng bồi thường:</b>"))
        self.txt_council = QLineEdit(self.project.council_name)
        l1.addWidget(self.txt_council)

        row_opt = QHBoxLayout()
        v_opt1 = QVBoxLayout()
        v_opt1.addWidget(QLabel("<b>Hệ số nhà mặc định:</b>"))
        self.txt_hs_nha = QLineEdit(str(self.project.he_so_nha_mac_dinh))
        v_opt1.addWidget(self.txt_hs_nha)
        row_opt.addLayout(v_opt1)

        v_opt2 = QVBoxLayout()
        v_opt2.addWidget(QLabel("<b>Chế độ phần cuối biên bản:</b>"))
        self.cb_footer = QComboBox()
        self.cb_footer.addItems(["Chữ ký Hội đồng & Lãnh đạo", "Ý kiến Hộ gia đình", "Cả hai (Ý kiến + Chữ ký)"])
        mode_idx = 0 if self.project.footer_mode == "signatures" else (1 if self.project.footer_mode == "comments" else 2)
        self.cb_footer.setCurrentIndex(mode_idx)
        v_opt2.addWidget(self.cb_footer)
        row_opt.addLayout(v_opt2)
        l1.addLayout(row_opt)

        l1.addStretch()
        tabs.addTab(tab1, "🏛️ Dự án & Hội đồng")

        # TAB 2: LÃNH ĐẠO & THÀNH VIÊN
        tab2 = QWidget()
        l2 = QVBoxLayout(tab2)
        l2.setSpacing(10)

        row_ld = QHBoxLayout()
        v_ld1 = QVBoxLayout()
        v_ld1.addWidget(QLabel("<b>Lãnh đạo phòng (mặc định):</b>"))
        self.txt_ld = QLineEdit(self.project.lanh_dao_phong or "Nguyễn Chí Công")
        v_ld1.addWidget(self.txt_ld)
        row_ld.addLayout(v_ld1)

        v_ld2 = QVBoxLayout()
        v_ld2.addWidget(QLabel("<b>Giám đốc (mặc định):</b>"))
        self.txt_gd = QLineEdit(self.project.giam_doc or "Thân Viết Văn")
        v_ld2.addWidget(self.txt_gd)
        row_ld.addLayout(v_ld2)
        l2.addLayout(row_ld)

        l2.addWidget(QLabel("<b>Các thành viên thực hiện kiểm đếm/áp giá:</b>"))
        
        # Member entries container
        self.member_scroll = QScrollArea()
        self.member_scroll.setWidgetResizable(True)
        self.member_widget = QWidget()
        self.member_layout = QVBoxLayout(self.member_widget)
        self.member_layout.setContentsMargins(4, 4, 4, 4)
        self.member_layout.setSpacing(6)
        self.member_entries: List[QLineEdit] = []

        # Populate current members
        mems = self.project.members if self.project.members else ["Nguyễn Tuấn Vũ", "Trần Lê Hoàng", "Nguyễn Thị Thúy"]
        for m in mems:
            self._add_member_row(m)

        self.member_scroll.setWidget(self.member_widget)
        l2.addWidget(self.member_scroll)

        btn_add_mem = QPushButton("➕ Thêm thành viên")
        btn_add_mem.clicked.connect(lambda: self._add_member_row(""))
        l2.addWidget(btn_add_mem)

        tabs.addTab(tab2, "✍️ Lãnh đạo & Thành viên")

        # TAB 3: CĂN CỨ PHÁP LÝ
        tab3 = QWidget()
        l3 = QVBoxLayout(tab3)
        l3.setSpacing(8)
        l3.addWidget(QLabel("<b>Các căn cứ pháp lý áp dụng (mỗi dòng một căn cứ):</b>"))
        self.txt_cites = QTextEdit()
        self.txt_cites.setPlainText("\n".join(self.project.can_cu_phap_ly))
        l3.addWidget(self.txt_cites)
        tabs.addTab(tab3, "📜 Căn cứ pháp lý")

        layout.addWidget(tabs)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()

        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_cancel)

        btn_save = QPushButton("💾 Lưu Thiết Lập")
        btn_save.setStyleSheet("background-color: #2563EB; color: white; font-weight: bold; padding: 6px 16px;")
        btn_save.clicked.connect(self._save_settings)
        btn_box.addWidget(btn_save)

        layout.addLayout(btn_box)

    def _add_member_row(self, name: str):
        row = QFrame()
        r_layout = QHBoxLayout(row)
        r_layout.setContentsMargins(0, 0, 0, 0)
        r_layout.setSpacing(6)

        ent = QLineEdit(name)
        ent.setPlaceholderText("Họ và tên thành viên...")
        self.member_entries.append(ent)
        r_layout.addWidget(ent)

        btn_del = QPushButton("✕")
        btn_del.setFixedWidth(28)
        btn_del.setStyleSheet("color: red; font-weight: bold;")
        btn_del.clicked.connect(lambda: self._remove_member_row(row, ent))
        r_layout.addWidget(btn_del)

        self.member_layout.addWidget(row)

    def _remove_member_row(self, row_frame: QFrame, ent: QLineEdit):
        if ent in self.member_entries:
            self.member_entries.remove(ent)
        row_frame.deleteLater()

    def _save_settings(self):
        old_bbag = self.project.so_bbag_template
        old_bbkd = self.project.so_bbkd_template

        old_hs = float(getattr(self.project, "he_so_nha_mac_dinh", 1.0) or 1.0)
        try:
            new_hs = float(self.txt_hs_nha.text().replace(',', '.').strip())
        except (TypeError, ValueError, OverflowError):
            QMessageBox.warning(self, "Hệ số không hợp lệ", "Hệ số nhà mặc định phải là một số hữu hạn lớn hơn 0.")
            return
        if not math.isfinite(new_hs) or new_hs <= 0:
            QMessageBox.warning(self, "Hệ số không hợp lệ", "Hệ số nhà mặc định phải là một số hữu hạn lớn hơn 0.")
            return

        coefficient_updates = []
        if new_hs != old_hs:
            try:
                for hh in self.project.households:
                    for block in hh.blocks:
                        if not is_sec_ii(block.section):
                            continue
                        section = "II.a" if block.section == "II" else block.section
                        rate = float(hh.get_section_coefficient(section))
                        if not math.isfinite(rate) or rate <= 0:
                            raise ValueError(f"Hệ số phân nhóm {section} phải là số hữu hạn lớn hơn 0.")
                        if block.base_he_so is None:
                            old_base = (float(block.he_so) / rate) if block.he_so is not None else old_hs
                        else:
                            old_base = float(block.base_he_so)
                        if not math.isfinite(old_base) or old_base <= 0:
                            raise ValueError(f"Hệ số gốc của mục {block.name or block.code} không hợp lệ.")
                        base = new_hs if math.isclose(old_base, old_hs, rel_tol=0.0, abs_tol=1e-9) else old_base
                        effective = base * rate
                        if not math.isfinite(effective) or effective <= 0:
                            raise ValueError(f"Hệ số hiệu lực của mục {block.name or block.code} không hợp lệ.")
                        expr = (f"{format_expression_number(base)}*{format_expression_number(rate)}" if rate != 1.0 else format_expression_number(base)) if (base != 1.0 or rate != 1.0) else ""
                        coefficient_updates.append((block, base, effective, expr))
            except (TypeError, ValueError, OverflowError) as exc:
                QMessageBox.warning(self, "Hệ số không hợp lệ", str(exc))
                return

        self.project.ten_du_an = self.txt_project.text().strip()
        self.project.co_quan_cap_tren = self.txt_cq_tren.text().strip()
        self.project.don_vi_lap = self.txt_don_vi.text().strip()
        new_bbag = self.txt_bbag.text().strip()
        new_bbkd = self.txt_bbkd.text().strip()
        self.project.so_bbag_template = new_bbag
        self.project.so_bbkd_template = new_bbkd
        self.project.council_name = self.txt_council.text().strip()

        # Synchronize households using placeholder or old template
        for hh in self.project.households:
            cur_bbag = str(hh.so_bbag or "").strip()
            if not cur_bbag or cur_bbag == old_bbag or cur_bbag.startswith("...") or "ADB" in cur_bbag or "AFD" in cur_bbag:
                hh.so_bbag = new_bbag
            cur_bbkd = str(hh.so_bbkd or "").strip()
            if not cur_bbkd or cur_bbkd == old_bbkd or cur_bbkd.startswith("...") or "ADB" in cur_bbkd or "AFD" in cur_bbkd:
                hh.so_bbkd = new_bbkd

        self.project.he_so_nha_mac_dinh = new_hs

        # Update inherited defaults and effective coefficients without replacing
        # per-item base coefficients entered explicitly by the user.
        if new_hs != old_hs:
            for hh in self.project.households:
                hh.default_house_coefficient = new_hs
            for block, base, effective, expr in coefficient_updates:
                block.base_he_so = base
                block.he_so = effective
                block.he_so_expr = expr
                for adj in block.adjustments:
                    adj.he_so = effective
                    adj.he_so_expr = expr


        f_idx = self.cb_footer.currentIndex()
        self.project.footer_mode = "signatures" if f_idx == 0 else ("comments" if f_idx == 1 else "both")

        # Leadership defaults
        self.project.lanh_dao_phong = self.txt_ld.text().strip() or "Nguyễn Chí Công"
        self.project.giam_doc = self.txt_gd.text().strip() or "Thân Viết Văn"

        # Members
        mems = [e.text().strip() for e in self.member_entries if e.text().strip()]
        self.project.members = mems

        # Citations
        cites = [line.strip() for line in self.txt_cites.toPlainText().split('\n') if line.strip()]
        self.project.can_cu_phap_ly = cites

        self.accept()
