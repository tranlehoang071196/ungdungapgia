"""
Dialog for creating a new compensation appraisal project.
Provides default values based on QĐ 46 Hà Tĩnh standards and lets user customize.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QMessageBox
)

from core.models import ProjectData, Household

class NewProjectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("📄 Khởi Tạo Dự Án Bồi Thường Mới")
        self.setFixedWidth(560)
        self.setModal(True)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Header Banner
        header = QFrame()
        header.setStyleSheet("""
            QFrame {
                background-color: #EFF6FF;
                border: 1px solid #BFDBFE;
                border-radius: 8px;
                padding: 6px;
            }
        """)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(12, 10, 12, 10)
        h_layout.setSpacing(12)

        lbl_icon = QLabel("🏛️")
        lbl_icon.setStyleSheet("font-size: 28px; background: transparent;")
        h_layout.addWidget(lbl_icon)

        v_head = QVBoxLayout()
        v_head.setSpacing(2)
        lbl_title = QLabel("TẠO HỒ SƠ DỰ ÁN BỒI THƯỜNG MỚI")
        lbl_title.setStyleSheet("font-size: 14px; font-weight: bold; color: #1E3A8A; background: transparent;")
        v_head.addWidget(lbl_title)

        lbl_sub = QLabel("Quy định theo Quyết định 46/2025/QĐ-UBND tỉnh Hà Tĩnh")
        lbl_sub.setStyleSheet("font-size: 11px; color: #3B82F6; background: transparent;")
        v_head.addWidget(lbl_sub)
        h_layout.addLayout(v_head)
        h_layout.addStretch()

        layout.addWidget(header)

        # Form fields
        form_frame = QFrame()
        form_frame.setStyleSheet("""
            QLabel {
                font-size: 12px;
                font-weight: 600;
                color: #1E293B;
            }
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus {
                border: 1.5px solid #2563EB;
            }
        """)
        f_layout = QVBoxLayout(form_frame)
        f_layout.setContentsMargins(4, 4, 4, 4)
        f_layout.setSpacing(10)

        f_layout.addWidget(QLabel("Tên Dự án bồi thường:"))
        self.txt_project = QLineEdit("Dự án Bồi thường, hỗ trợ & TĐC trên địa bàn tỉnh Hà Tĩnh")
        self.txt_project.setPlaceholderText("Nhập tên dự án bồi thường GPMB...")
        f_layout.addWidget(self.txt_project)

        f_layout.addWidget(QLabel("Cơ quan cấp trên phê duyệt:"))
        self.txt_cq_tren = QLineEdit("UBND TỈNH HÀ TĨNH")
        f_layout.addWidget(self.txt_cq_tren)

        f_layout.addWidget(QLabel("Đơn vị lập phương án bồi thường:"))
        self.txt_don_vi = QLineEdit("TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH")
        f_layout.addWidget(self.txt_don_vi)

        f_layout.addWidget(QLabel("Tên Hộ gia đình mở đầu:"))
        self.txt_first_hh = QLineEdit("Hộ dân số 1")
        self.txt_first_hh.setPlaceholderText("Ví dụ: Hộ ông/bà Nguyễn Văn A...")
        f_layout.addWidget(self.txt_first_hh)

        layout.addWidget(form_frame)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        btn_cancel = QPushButton("Hủy bỏ")
        btn_cancel.setFixedHeight(36)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 0 16px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
        """)
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_ok = QPushButton("✅ Bắt đầu Dự Án")
        btn_ok.setFixedHeight(36)
        btn_ok.setDefault(True)
        btn_ok.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 0 20px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
        """)
        btn_ok.clicked.connect(self._on_accept)
        btn_layout.addWidget(btn_ok)

        layout.addLayout(btn_layout)

    def _on_accept(self):
        ten_du_an = self.txt_project.text().strip()
        if not ten_du_an:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập Tên dự án bồi thường.")
            self.txt_project.setFocus()
            return
        self.accept()

    def get_project_data(self) -> ProjectData:
        proj = ProjectData(
            ten_du_an=self.txt_project.text().strip() or "Dự án Bồi thường GPMB",
            co_quan_cap_tren=self.txt_cq_tren.text().strip() or "UBND TỈNH HÀ TĨNH",
            don_vi_lap=self.txt_don_vi.text().strip() or "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH"
        )
        hh_name = self.txt_first_hh.text().strip() or "Hộ dân số 1"
        hh = Household(
            id="hh_1",
            owner_name=hh_name,
            owner_address="Tỉnh Hà Tĩnh",
            so_bbag=proj.so_bbag_template,
            so_bbkd=proj.so_bbkd_template
        )
        proj.households.append(hh)
        proj.active_household_id = hh.id
        return proj
