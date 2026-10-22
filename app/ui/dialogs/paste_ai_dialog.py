"""
Dialog for pasting and parsing AI output from Gemini Web / ChatGPT / Claude / Excel
without requiring an active API key or consuming API quota.
"""
from typing import Dict, Any, List, Tuple
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QFrame, QMessageBox, QApplication
)
from PySide6.QtGui import QIcon
from core.ai_paste_parser import parse_pasted_ai_output, WEB_PROMPT_TEMPLATE

class PasteAIOutputDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("📋 Nhập Kết Quả Từ AI Web (Gemini Pro / ChatGPT / Excel)")
        self.resize(780, 560)
        self.parsed_data: Dict[str, Any] = {"thong_tin_chung": {}, "danh_sach_hang_muc": []}
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # 1. Header Banner
        header = QFrame()
        header.setStyleSheet("background-color: #0F766E; border-radius: 6px; padding: 10px;")
        h_layout = QVBoxLayout(header)
        h_layout.setContentsMargins(8, 6, 8, 6)
        h_layout.setSpacing(4)

        lbl_title = QLabel("📋 NHẬP KẾT QUẢ TỪ AI WEB / CHATGPT / GEMINI PRO / EXCEL")
        lbl_title.setStyleSheet("color: #FFFFFF; font-weight: bold; font-size: 13px;")
        h_layout.addWidget(lbl_title)

        lbl_desc = QLabel(
            "Tận dụng tài khoản Gemini Pro hoặc ChatGPT của bạn để bóc tách file PDF dài không giới hạn quota,\n"
            "sau đó dán kết quả vào đây để phần mềm tự động đối soát và áp giá chuẩn QĐ 46 Hà Tĩnh."
        )
        lbl_desc.setStyleSheet("color: #CCFBF1; font-size: 11px;")
        lbl_desc.setWordWrap(True)
        h_layout.addWidget(lbl_desc)

        layout.addWidget(header)

        # 2. Guide & Prompt Copy Bar
        guide_bar = QFrame()
        guide_bar.setStyleSheet("background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 5px; padding: 6px;")
        g_layout = QHBoxLayout(guide_bar)
        g_layout.setContentsMargins(6, 4, 6, 4)
        g_layout.setSpacing(8)

        lbl_step = QLabel("<b>Bước 1:</b> Kéo file PDF vào <b>gemini.google.com</b> ➔ <b>Bước 2:</b> Dán prompt mẫu ➔ <b>Bước 3:</b> Copy kết quả dán vào ô dưới:")
        lbl_step.setStyleSheet("color: #334155; font-size: 11px;")
        g_layout.addWidget(lbl_step, 1)

        btn_copy_prompt = QPushButton("📋 Sao Chép Prompt Mẫu")
        btn_copy_prompt.setFixedHeight(28)
        btn_copy_prompt.setStyleSheet("""
            QPushButton {
                background-color: #0284C7;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 4px;
                padding: 0 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #0369A1;
            }
        """)
        btn_copy_prompt.clicked.connect(self._copy_prompt_template)
        g_layout.addWidget(btn_copy_prompt)

        layout.addWidget(guide_bar)

        # 3. Main Text Input Area
        self.txt_input = QTextEdit()
        self.txt_input.setPlaceholderText(
            "Dán kết quả tại đây (Hỗ trợ định dạng JSON, bảng Markdown có dấu gạch đứng |, hoặc copy từ bảng Excel/Web)..."
        )
        self.txt_input.setStyleSheet("""
            QTextEdit {
                border: 1px solid #94A3B8;
                border-radius: 5px;
                padding: 8px;
                font-family: Consolas, 'Courier New', monospace;
                font-size: 12px;
                background-color: #FFFFFF;
            }
            QTextEdit:focus {
                border: 1px solid #0F766E;
            }
        """)
        self.txt_input.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.txt_input, 1)

        # 4. Status / Detection Bar
        self.lbl_status = QLabel("⏳ Chưa có dữ liệu. Hãy dán kết quả từ AI Web hoặc Excel vào khung trên.")
        self.lbl_status.setStyleSheet("color: #64748B; font-size: 12px; font-weight: 500;")
        layout.addWidget(self.lbl_status)

        # 5. Buttons Row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_paste = QPushButton("📋 Dán Từ Clipboard")
        btn_paste.setFixedHeight(34)
        btn_paste.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                border: 1px solid #94A3B8;
                border-radius: 4px;
                padding: 0 14px;
                font-weight: bold;
                color: #0F172A;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        btn_paste.clicked.connect(self._paste_clipboard)
        btn_row.addWidget(btn_paste)

        btn_clear = QPushButton("🧹 Xóa Trắng")
        btn_clear.setFixedHeight(34)
        btn_clear.setStyleSheet("QPushButton { border: 1px solid #CBD5E1; border-radius: 4px; padding: 0 12px; color: #64748B; }")
        btn_clear.clicked.connect(self.txt_input.clear)
        btn_row.addWidget(btn_clear)

        btn_row.addStretch()

        btn_cancel = QPushButton("Đóng")
        btn_cancel.setFixedHeight(34)
        btn_cancel.setFixedWidth(80)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        self.btn_apply = QPushButton("⚡ Bắt Đầu Đối Soát & Áp Giá")
        self.btn_apply.setFixedHeight(34)
        self.btn_apply.setEnabled(False)
        self.btn_apply.setStyleSheet("""
            QPushButton {
                background-color: #0F766E;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 4px;
                padding: 0 20px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #115E59;
            }
            QPushButton:disabled {
                background-color: #94A3B8;
            }
        """)
        self.btn_apply.clicked.connect(self._accept_and_apply)
        btn_row.addWidget(self.btn_apply)

        layout.addLayout(btn_row)

    def _copy_prompt_template(self):
        cb = QApplication.clipboard()
        cb.setText(WEB_PROMPT_TEMPLATE)
        QMessageBox.information(
            self,
            "Đã Sao Chép Prompt",
            "Đã sao chép prompt mẫu vào bộ nhớ tạm (Clipboard)!\n\n"
            "👉 Bạn chỉ cần:\n"
            "1. Mở trang gemini.google.com (hoặc ChatGPT / Claude).\n"
            "2. Kéo thả file PDF vào khung chat.\n"
            "3. Bấm Ctrl+V để dán prompt này và gửi.\n"
            "4. Sao chép kết quả AI trả về rồi dán vào đây!"
        )

    def _paste_clipboard(self):
        cb = QApplication.clipboard()
        text = cb.text()
        if text:
            self.txt_input.setPlainText(text)
        else:
            QMessageBox.warning(self, "Bộ nhớ tạm rỗng", "Bộ nhớ tạm (Clipboard) hiện đang trống. Hãy sao chép nội dung trước khi bấm Dán.")

    def _on_text_changed(self):
        text = self.txt_input.toPlainText().strip()
        if not text:
            self.lbl_status.setText("⏳ Chưa có dữ liệu. Hãy dán kết quả từ AI Web hoặc Excel vào khung trên.")
            self.lbl_status.setStyleSheet("color: #64748B; font-size: 12px;")
            self.btn_apply.setEnabled(False)
            self.parsed_data = {"thong_tin_chung": {}, "danh_sach_hang_muc": []}
            return

        self.parsed_data = parse_pasted_ai_output(text)
        items = self.parsed_data.get("danh_sach_hang_muc", [])
        info = self.parsed_data.get("thong_tin_chung", {})

        if items:
            chu_ho = info.get("chu_ho", "")
            chu_ho_str = f" • Chủ hộ: <b>{chu_ho}</b>" if chu_ho else ""
            cccd_str = f" • CCCD: <b>{info.get('cccd')}</b>" if info.get('cccd') else ""
            self.lbl_status.setText(f"✅ Đã nhận diện thành công <b>{len(items)} hạng mục</b>{chu_ho_str}{cccd_str}!")
            self.lbl_status.setStyleSheet("color: #059669; font-size: 12px; font-weight: 500;")
            self.btn_apply.setEnabled(True)
        else:
            self.lbl_status.setText("⚠️ Chưa nhận diện được bảng hạng mục nào. Vui lòng kiểm tra lại cấu trúc văn bản đã dán.")
            self.lbl_status.setStyleSheet("color: #DC2626; font-size: 12px;")
            self.btn_apply.setEnabled(False)

    def _accept_and_apply(self):
        if not self.parsed_data.get("danh_sach_hang_muc"):
            QMessageBox.warning(self, "Chưa có dữ liệu", "Vui lòng dán kết quả chứa ít nhất một hạng mục tài sản.")
            return
        self.accept()

    def get_parsed_results(self) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        return self.parsed_data.get("thong_tin_chung", {}), self.parsed_data.get("danh_sach_hang_muc", [])
