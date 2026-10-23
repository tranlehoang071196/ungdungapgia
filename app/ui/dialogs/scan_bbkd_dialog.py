"""
ScanBBKDDialog for PySide6.
Streamlined AI Handwritten Inventory Record (BBKĐ) Parser & Auto-Pricing Matcher.
Receives pasted analysis results from Gemini Web (Markdown table or JSON),
matches items with official QĐ 46 catalog, and applies prices into the spreadsheet.
"""
import re
from typing import Optional, List, Dict, Any
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QMessageBox, QProgressBar,
    QRadioButton, QButtonGroup, QAbstractItemView, QInputDialog, QComboBox,
    QApplication, QMenu
)
from PySide6.QtGui import QDesktopServices, QColor

from core.models import MainItemBlock, Household, ProjectData
from core.calculator import format_currency, eval_expr, format_quantity, filter_export_note, format_expression_number
from core.ai_paste_parser import parse_pasted_ai_output, WEB_PROMPT_TEMPLATE
from core.auto_matcher import AutoPricingMatcher, MatchResult, synthesize_combined_item_name
from data.qd46_repo import QD46Repository


class _ScanMatchSignals(QObject):
    finished = Signal(object, object)
    failed = Signal(str)


class _ScanMatchRunnable(QRunnable):
    def __init__(self, repo: QD46Repository, raw_text: str, default_he_so_nha: float):
        super().__init__()
        self.repo = repo
        self.raw_text = raw_text
        self.default_he_so_nha = default_he_so_nha
        self.signals = _ScanMatchSignals()

    @Slot()
    def run(self):
        try:
            parsed_data = parse_pasted_ai_output(self.raw_text)
            if isinstance(parsed_data, dict):
                general_info = parsed_data.get("thong_tin_chung") or {}
                raw_items = parsed_data.get("danh_sach_hang_muc") or []
            elif isinstance(parsed_data, (list, tuple)) and len(parsed_data) == 2:
                general_info, raw_items = parsed_data
            else:
                general_info = {}
                raw_items = parsed_data if isinstance(parsed_data, list) else []

            if not isinstance(general_info, dict):
                general_info = {}
            if not isinstance(raw_items, list):
                raw_items = []

            if raw_items:
                matcher = AutoPricingMatcher(
                    self.repo,
                    default_he_so_nha=self.default_he_so_nha,
                )
                match_results = matcher.match_all_items(raw_items)
            else:
                match_results = []

            self.signals.finished.emit(general_info, match_results)
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class ScanBBKDDialog(QDialog):
    def __init__(self, repo: QD46Repository, active_household: Household, project: Optional[ProjectData] = None, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.active_household = active_household
        self.project = project
        self.default_he_so_nha = float(getattr(project, "he_so_nha_mac_dinh", 1.0) or 1.0) if project else 1.0
        self.applied_blocks: List[MainItemBlock] = []
        self.detected_general_info: Dict[str, Any] = {}
        self.match_results: List[MatchResult] = []
        self.target_mode: str = "current" # "current" or "new"
        self._match_worker = None

        self.setWindowTitle("⚡ Bóc Tách & Tự Động Áp Giá Từ Kết Quả Gemini (QĐ 46 Hà Tĩnh)")
        self.resize(1100, 740)
        self.setMinimumSize(900, 600)

        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # 1. Top Header Banner
        top_banner = QFrame()
        top_banner.setFixedHeight(50)
        top_banner.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1E3A8A, stop:1 #0284C7);
                border-radius: 5px;
            }
        """)
        tb_layout = QHBoxLayout(top_banner)
        tb_layout.setContentsMargins(14, 0, 14, 0)
        lbl_title = QLabel("⚡ BÓC TÁCH & TỰ ĐỘNG ÁP GIÁ TỪ KẾT QUẢ GEMINI (QĐ 46 HÀ TĨNH)")
        lbl_title.setStyleSheet("color: #FFFFFF; font-weight: bold; font-size: 13px;")
        tb_layout.addWidget(lbl_title)
        tb_layout.addStretch()

        btn_copy_prompt = QPushButton("📋 Sao Chép Prompt Mẫu")
        btn_copy_prompt.setFixedHeight(28)
        btn_copy_prompt.setStyleSheet("""
            QPushButton {
                background-color: #0F766E;
                color: #FFFFFF;
                border: 1px solid #2DD4BF;
                border-radius: 4px;
                padding: 0 14px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #115E59;
            }
        """)
        btn_copy_prompt.setToolTip("Sao chép câu lệnh chuyên dụng để gửi kèm ảnh/PDF biên bản trên Gemini Web")
        btn_copy_prompt.clicked.connect(self._copy_prompt_template)
        tb_layout.addWidget(btn_copy_prompt)

        btn_gemini_web = QPushButton("🌐 Mở Gemini Web")
        btn_gemini_web.setFixedHeight(28)
        btn_gemini_web.setStyleSheet("""
            QPushButton {
                background-color: #0369A1;
                color: #FFFFFF;
                border: 1px solid #38BDF8;
                border-radius: 4px;
                padding: 0 12px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #0284C7;
            }
        """)
        btn_gemini_web.setToolTip("Mở trang gemini.google.com trên trình duyệt để tải ảnh/PDF và dán prompt")
        btn_gemini_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://gemini.google.com/")))
        tb_layout.addWidget(btn_gemini_web)

        layout.addWidget(top_banner)

        # 2. Guide & Paste Input Card
        ctrl_card = QFrame()
        ctrl_card.setStyleSheet("QFrame { background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 5px; }")
        c_layout = QVBoxLayout(ctrl_card)
        c_layout.setContentsMargins(12, 10, 12, 10)
        c_layout.setSpacing(8)

        # Guide Steps Bar
        guide_text = QLabel(
            "<b>Bước 1:</b> Mở <a href='https://gemini.google.com/' style='color:#0284C7;'>gemini.google.com</a>, kéo ảnh/PDF biên bản vào • "
            "<b>Bước 2:</b> Bấm <b>'Sao Chép Prompt Mẫu'</b> ở trên, dán vào Gemini và gửi • "
            "<b>Bước 3:</b> Copy toàn bộ kết quả Gemini trả về, dán vào ô dưới đây rồi bấm <b>'Đối soát & Áp giá QĐ 46'</b>."
        )
        guide_text.setOpenExternalLinks(True)
        guide_text.setStyleSheet("color: #334155; font-size: 11.5px;")
        c_layout.addWidget(guide_text)

        # Text input row
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.txt_input = QTextEdit()
        self.txt_input.setPlaceholderText("👉 Dán kết quả từ Gemini Web (bảng Markdown hoặc JSON) vào đây...")
        self.txt_input.setFixedHeight(72)
        self.txt_input.setStyleSheet("""
            QTextEdit {
                border: 1.5px dashed #94A3B8;
                border-radius: 4px;
                padding: 6px;
                font-family: Consolas, monospace;
                font-size: 11.5px;
                background-color: #F8FAFC;
            }
            QTextEdit:focus {
                border-color: #2563EB;
                background-color: #FFFFFF;
            }
        """)
        input_row.addWidget(self.txt_input, 1)

        # Action Buttons Column
        btn_col = QVBoxLayout()
        btn_col.setSpacing(6)

        self.btn_paste = QPushButton("📋 Dán từ Clipboard")
        self.btn_paste.setFixedHeight(32)
        self.btn_paste.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                border: 1px solid #94A3B8;
                border-radius: 4px;
                font-weight: bold;
                color: #0F172A;
                font-size: 11px;
                padding: 0 10px;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        self.btn_paste.clicked.connect(self._paste_from_clipboard)
        btn_col.addWidget(self.btn_paste)

        self.btn_parse = QPushButton("⚡ Đối Soát & Áp Giá QĐ 46")
        self.btn_parse.setFixedHeight(34)
        self.btn_parse.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 4px;
                padding: 0 14px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
        """)
        self.btn_parse.clicked.connect(self._process_pasted_content)
        btn_col.addWidget(self.btn_parse)

        input_row.addLayout(btn_col)
        c_layout.addLayout(input_row)

        layout.addWidget(ctrl_card)

        # 3. Detected Household Information Card
        self.household_card = QFrame()
        self.household_card.setStyleSheet("QFrame { background-color: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 5px; }")
        self.household_card.hide()
        h_layout = QHBoxLayout(self.household_card)
        h_layout.setContentsMargins(12, 8, 12, 8)

        self.lbl_detected_hh = QLabel("👤 Chủ hộ: ...")
        self.lbl_detected_hh.setStyleSheet("font-weight: bold; color: #1E3A8A; font-size: 12px;")
        h_layout.addWidget(self.lbl_detected_hh, 1)

        self.rb_current = QRadioButton(f"Áp dụng vào hộ đang mở ({self.active_household.owner_name})")
        self.rb_current.setChecked(True)
        h_layout.addWidget(self.rb_current)

        self.rb_new = QRadioButton("Tạo thành hộ mới")
        h_layout.addWidget(self.rb_new)

        self.hh_group = QButtonGroup(self)
        self.hh_group.addButton(self.rb_current, 1)
        self.hh_group.addButton(self.rb_new, 2)

        layout.addWidget(self.household_card)

        # 4. Table View of Matched Items
        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "Chọn", "STT (BBKĐ)", "Tên & Quy cách (Gemini)", "Ghi chú (BBKĐ)",
            "Hạng mục áp giá QĐ 46", "ĐVT", "Khối lượng", "Đơn giá (đ)", "Thành tiền (đ)", "Trạng thái khớp"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeToContents)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                gridline-color: #E2E8F0;
                font-size: 12px;
            }
            QHeaderView::section {
                background-color: #F1F5F9;
                color: #0F172A;
                font-weight: bold;
                border: 1px solid #CBD5E1;
                padding: 6px;
            }
        """)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.cellChanged.connect(self._on_table_cell_changed)
        self.table.itemChanged.connect(self._on_scan_item_changed)
        self.table.currentCellChanged.connect(self._on_table_current_cell_changed)
        self.table.cellDoubleClicked.connect(self._on_table_cell_double_clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_scan_context_menu)
        layout.addWidget(self.table, 1)

        # 5. Selection controls: apply only the rows the reviewer approves.
        selection_bar = QFrame()
        selection_bar.setStyleSheet("QFrame { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 4px; }")
        sel_layout = QHBoxLayout(selection_bar)
        sel_layout.setContentsMargins(8, 5, 8, 5)
        sel_layout.setSpacing(6)
        self.lbl_selection_summary = QLabel("Mục đã chọn: 0")
        self.lbl_selection_summary.setStyleSheet("font-size: 12px; font-weight: bold; color: #334155; border: none;")
        sel_layout.addWidget(self.lbl_selection_summary, 1)

        sel_layout.addWidget(QLabel("Hiển thị:"))
        self.cb_scan_filter = QComboBox()
        self.cb_scan_filter.addItems(["Tất cả dòng", "Chỉ dòng đã khớp", "Chỉ dòng chưa áp giá", "Chỉ dòng đã chọn"])
        self.cb_scan_filter.setFixedHeight(28)
        self.cb_scan_filter.currentIndexChanged.connect(self._apply_scan_filter)
        sel_layout.addWidget(self.cb_scan_filter)

        btn_select_matched = QPushButton("☑ Chọn dòng đã khớp")
        btn_select_matched.setFixedHeight(28)
        btn_select_matched.setToolTip("Chọn các dòng có đơn giá QĐ 46; dòng chưa áp giá sẽ bỏ chọn")
        btn_select_matched.clicked.connect(lambda: self._set_scan_selection("matched"))
        sel_layout.addWidget(btn_select_matched)

        btn_select_all = QPushButton("☑ Chọn tất cả")
        btn_select_all.setFixedHeight(28)
        btn_select_all.setToolTip("Chọn cả dòng chưa áp giá để xử lý thủ công sau khi đưa vào bảng")
        btn_select_all.clicked.connect(lambda: self._set_scan_selection("all"))
        sel_layout.addWidget(btn_select_all)

        btn_clear_selection = QPushButton("☐ Bỏ chọn")
        btn_clear_selection.setFixedHeight(28)
        btn_clear_selection.clicked.connect(lambda: self._set_scan_selection("none"))
        sel_layout.addWidget(btn_clear_selection)
        layout.addWidget(selection_bar)

        # 6. Real-time formula inspection label
        self.lbl_selected_formula = QLabel("👉 Dán kết quả từ Gemini Web vào ô trên rồi bấm 'Đối Soát & Áp Giá QĐ 46'.")
        self.lbl_selected_formula.setStyleSheet("""
            QLabel {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                padding: 6px 10px;
                font-size: 12px;
                color: #1E293B;
            }
        """)
        layout.addWidget(self.lbl_selected_formula)

        # 7. Bottom Action & Summary Bar
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(10)

        self.lbl_summary = QLabel("Chưa có dữ liệu đối soát.")
        self.lbl_summary.setStyleSheet("font-weight: bold; color: #1E293B; font-size: 12px;")
        bottom_bar.addWidget(self.lbl_summary, 1)

        btn_cancel = QPushButton("Đóng")
        btn_cancel.setFixedHeight(36)
        btn_cancel.setFixedWidth(80)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
                color: #334155;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        btn_cancel.clicked.connect(self.reject)
        bottom_bar.addWidget(btn_cancel)

        self.btn_apply = QPushButton("➕ Đưa mục đã chọn vào bảng")
        self.btn_apply.setFixedHeight(36)
        self.btn_apply.setStyleSheet("""
            QPushButton {
                background-color: #16A34A;
                color: #FFFFFF;
                border: none;
                border-radius: 4px;
                padding: 0 20px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #15803D;
            }
            QPushButton:disabled {
                background-color: #94A3B8;
            }
        """)
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self._apply_to_household)
        bottom_bar.addWidget(self.btn_apply)

        layout.addLayout(bottom_bar)

    def _copy_prompt_template(self):
        clipboard = QApplication.clipboard()
        clipboard.setText(WEB_PROMPT_TEMPLATE)
        QMessageBox.information(
            self,
            "Đã sao chép Prompt",
            "Đã sao chép prompt mẫu vào bộ nhớ tạm (Clipboard)!\n\n"
            "👉 Hãy mở gemini.google.com, tải file ảnh / PDF biên bản kiểm đếm lên và dán (Ctrl+V) câu lệnh này vào rồi gửi."
        )

    def _paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        text = clipboard.text()
        if text:
            self.txt_input.setText(text)
            self._process_pasted_content()
        else:
            QMessageBox.information(self, "Bộ nhớ tạm trống", "Chưa có nội dung văn bản trong bộ nhớ tạm để dán.")

    def _process_pasted_content(self):
        raw_text = self.txt_input.toPlainText().strip()
        if not raw_text:
            QMessageBox.warning(self, "Chưa có nội dung", "Vui lòng dán kết quả trả về từ Gemini Web vào ô trên trước khi bấm đối soát.")
            return

        self.lbl_summary.setText("⏳ Đang phân tích kết quả bóc tách và đối soát với QĐ 46...")
        self.btn_parse.setEnabled(False)
        self.btn_paste.setEnabled(False)
        self._match_worker = _ScanMatchRunnable(
            self.repo,
            raw_text,
            self.default_he_so_nha,
        )
        self._match_worker.signals.finished.connect(self._on_match_finished)
        self._match_worker.signals.failed.connect(self._on_match_failed)
        QThreadPool.globalInstance().start(self._match_worker)

    def _on_match_finished(self, general_info: dict, match_results: List[MatchResult]):
        self._match_worker = None
        self.btn_parse.setEnabled(True)
        self.btn_paste.setEnabled(True)
        if not match_results:
            QMessageBox.warning(
                self,
                "Không tìm thấy hạng mục",
                "Không thể nhận diện danh sách tài sản từ nội dung dán vào.\n\n"
                "👉 Vui lòng đảm bảo bạn đã copy toàn bộ câu trả lời từ Gemini Web (chứa bảng kết quả hoặc mã JSON)."
            )
            self.lbl_summary.setText("Không nhận diện được hạng mục.")
            return
        self._on_parsing_finished(general_info, match_results)

    def _on_match_failed(self, error: str):
        self._match_worker = None
        self.btn_parse.setEnabled(True)
        self.btn_paste.setEnabled(True)
        QMessageBox.critical(self, "Lỗi đối soát", f"Có lỗi xảy ra khi xử lý dữ liệu:\n{error}")
        self.lbl_summary.setText(f"Lỗi: {error}")

    def _on_parsing_finished(self, general_info: dict, match_results: List[MatchResult]):
        self.detected_general_info = general_info
        self.match_results = match_results

        # Update Household Info Card
        def _general_text(key: str) -> str:
            return str(general_info.get(key) or "").strip()

        chu_ho = _general_text("chu_ho")
        cccd = _general_text("cccd")
        cccd_issue_date = _general_text("ngay_cap_cccd")
        phone = _general_text("so_dien_thoai")
        dia_chi = _general_text("dia_chi")

        info_str = f"👤 Chủ hộ nhận diện: <b>{chu_ho or '(Chưa rõ tên)'}</b>"
        if cccd:
            info_str += f" • CCCD: {cccd}"
        if cccd_issue_date:
            info_str += f" • Cấp ngày: {cccd_issue_date}"
        if phone:
            info_str += f" • SĐT: {phone}"
        if dia_chi:
            info_str += f" • Đ/C: {dia_chi}"

        self.lbl_detected_hh.setText(info_str)
        if chu_ho:
            self.rb_new.setText(f"Tạo thành hộ mới: {chu_ho}")
        self.household_card.show()

        # Render Table
        self._render_results_table()

    def _render_row(self, row_idx: int):
        res = self.match_results[row_idx]
        raw = res.raw_item or {}

        # 0. Selection checkbox
        select_item = self.table.item(row_idx, 0)
        if not select_item:
            select_item = QTableWidgetItem("")
            select_item.setTextAlignment(Qt.AlignCenter)
            select_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            select_item.setCheckState(Qt.Checked if res.is_matched else Qt.Unchecked)
            self.table.setItem(row_idx, 0, select_item)

        # 1. STT (BBKĐ) - Editable
        stt_val = res.display_stt or str(raw.get("stt", row_idx + 1))
        stt_item = QTableWidgetItem(stt_val)
        stt_item.setTextAlignment(Qt.AlignCenter)
        stt_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
        self.table.setItem(row_idx, 1, stt_item)

        # 2. Raw name & spec from Gemini
        handwritten_text = f"{raw.get('ten_tai_san', '')}"
        if raw.get("sub_specs"):
            for sp in raw["sub_specs"]:
                sp_qc = sp.get('quy_cach', '')
                sp_sl = sp.get('so_luong', '')
                sp_dvt = sp.get('dvt', 'cây')
                handwritten_text += f"\n👉 {sp_qc} ({sp_sl} {sp_dvt})"
        elif raw.get("quy_cach_kich_thuoc"):
            handwritten_text += f"\n👉 {raw.get('quy_cach_kich_thuoc')}"
        hw_item = QTableWidgetItem(handwritten_text)
        hw_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row_idx, 2, hw_item)

        # 3. Ghi chú (BBKĐ) - Editable
        initial_note = str(raw.get("ghi_chu", "") or "").strip()
        gc_item = QTableWidgetItem(initial_note)
        gc_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
        self.table.setItem(row_idx, 3, gc_item)

        is_land_item = bool(res.block and res.block.section == "I")

        # 4. Matched QĐ 46 description
        if is_land_item:
            qd46_text = f"🟢 Đất đai: {res.display_name}"
        elif res.confidence == 0.0 or res.display_price == 0.0:
            qd46_text = f"⚪ Chưa áp giá ({res.display_name})"
        else:
            qd46_text = res.display_name
            if res.block and res.block.adjustments:
                for a in res.block.adjustments:
                    a_label = str(a.name).strip()
                    if a.amount != 0:
                        amt_str = f": {format_currency(a.amount)}"
                    elif a.he_so != 1.0:
                        amt_str = f" (K={a.he_so})"
                    else:
                        amt_str = f": {format_currency(a.amount)}"
                    if a_label.startswith(("-", "↳", "•", "+")):
                        qd46_text += f"\n  {a_label}{amt_str}"
                    else:
                        qd46_text += f"\n  - {a_label}{amt_str}"
        qd_item = QTableWidgetItem(qd46_text)
        qd_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        qd_item.setToolTip("Nhấp đúp hoặc chuột phải để tra cứu & áp giá QĐ 46 thủ công cho dòng này")
        if is_land_item or res.confidence >= 0.8:
            qd_item.setForeground(Qt.black)
        elif res.confidence >= 0.5:
            qd_item.setForeground(Qt.darkYellow)
        else:
            qd_item.setForeground(Qt.gray)
        self.table.setItem(row_idx, 4, qd_item)

        # 5. Unit
        unit_item = QTableWidgetItem(res.display_unit)
        unit_item.setTextAlignment(Qt.AlignCenter)
        unit_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row_idx, 5, unit_item)

        # 6. Qty (Editable)
        qty_item = QTableWidgetItem(f"{res.display_qty:g}".replace('.', ','))
        qty_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if res.display_qty_expr:
            qty_item.setToolTip(f"📐 Phép tính khối lượng: {res.display_qty_expr} = {format_quantity(res.display_qty)} {res.display_unit}\n(Nhấp đúp chuột để xem / sửa trực tiếp phép tính)")
            qty_item.setData(Qt.UserRole, res.display_qty_expr)
        self.table.setItem(row_idx, 6, qty_item)

        # 7. Unit price
        if is_land_item:
            price_text = format_currency(res.display_price) if res.display_price > 0 else "Chờ nhập giá"
        elif res.block and res.block.is_composite_parent and len(res.block.adjustments) > 1:
            price_text = "Nhiều loại"
        else:
            price_text = format_currency(res.display_price)
        price_item = QTableWidgetItem(price_text)
        price_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        price_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        if is_land_item:
            price_item.setToolTip("Đơn giá đất do địa phương quy định riêng theo vị trí. Để trống và nhập giá trực tiếp sau khi nạp.")
        elif res.block and res.block.is_composite_parent and len(res.block.adjustments) > 1:
            price_item.setToolTip(f"Có {len(res.block.adjustments)} loại quy cách/đường kính với các mức đơn giá khác nhau.")
        self.table.setItem(row_idx, 7, price_item)

        # 8. Main-line amount
        if is_land_item and res.display_line_amount == 0.0:
            amount_text = "-"
        else:
            amount_text = format_currency(res.display_line_amount)
        amount_item = QTableWidgetItem(amount_text)
        amount_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        amount_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        if res.display_adjustment_amount:
            amount_item.setToolTip(
                f"Thành tiền dòng: {format_currency(res.display_line_amount)}\n"
                f"Điều chỉnh kèm: {format_currency(res.display_adjustment_amount)}\n"
                f"Tổng sau điều chỉnh: {format_currency(res.display_amount)}"
            )
        self.table.setItem(row_idx, 8, amount_item)

        # 9. Confidence badge
        if is_land_item:
            badge = "🟢 Đất đai"
        elif res.confidence >= 0.8:
            badge = "🟢 Khớp chuẩn"
        elif res.confidence >= 0.5:
            badge = "🟡 Gần đúng"
        elif res.display_price == 0.0 or res.confidence == 0.0:
            badge = "⚪ Chưa áp giá"
        else:
            badge = "⚪ Thủ công"
        conf_item = QTableWidgetItem(badge)
        conf_item.setTextAlignment(Qt.AlignCenter)
        conf_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row_idx, 9, conf_item)

        # Highlight unpriced rows in yellow
        is_composite_matched = bool(res.block and res.block.is_composite_parent and res.block.adjustments and all(a.price > 0 for a in res.block.adjustments))
        is_unpriced = (not is_land_item and not is_composite_matched and (res.confidence == 0.0 or res.display_price == 0.0 or not self._is_matchable(res)))
        bg_color = QColor("#FFF9C4") if is_unpriced else QColor("#FFFFFF")
        for col_i in range(10):
            c_it = self.table.item(row_idx, col_i)
            if c_it:
                c_it.setBackground(bg_color)

    def _render_results_table(self):
        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self.match_results))
            total_amount = 0.0
            for row_idx, res in enumerate(self.match_results):
                self._render_row(row_idx)
                total_amount += res.display_amount

            self.table.resizeRowsToContents()
            for row_idx in range(self.table.rowCount()):
                self.table.setRowHeight(row_idx, min(max(self.table.rowHeight(row_idx), 34), 96))
        finally:
            self.table.blockSignals(False)
            self.table.setUpdatesEnabled(True)
            self.table.viewport().update()

        self._update_selection_summary(total_amount)
        if self.match_results:
            self._on_table_current_cell_changed(0, 6, -1, -1)

    def _is_matchable(self, res: MatchResult) -> bool:
        if res.block is not None and res.block.section == "I":
            return True
        if res.block is not None and res.block.is_composite_parent and res.block.adjustments:
            return all(a.price > 0 for a in res.block.adjustments) and res.confidence >= 0.5
        return bool(res.block is not None and res.display_price > 0 and res.confidence >= 0.5)

    def _selected_result_rows(self) -> List[int]:
        selected = []
        for row_idx in range(self.table.rowCount()):
            item = self.table.item(row_idx, 0)
            if item is not None and item.checkState() == Qt.Checked:
                selected.append(row_idx)
        return selected

    def _set_scan_selection(self, mode: str):
        self.table.blockSignals(True)
        for row_idx, res in enumerate(self.match_results):
            item = self.table.item(row_idx, 0)
            if item is None:
                continue
            checked = mode == "all" or (mode == "matched" and self._is_matchable(res))
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.table.blockSignals(False)
        self._apply_scan_filter()
        self._update_selection_summary()

    def _on_scan_item_changed(self, item: QTableWidgetItem):
        if item.column() == 0:
            self._update_selection_summary()
            if self.cb_scan_filter.currentIndex() == 3:
                self._apply_scan_filter()

    def _apply_scan_filter(self):
        if not hasattr(self, "cb_scan_filter"):
            return
        mode = self.cb_scan_filter.currentIndex()
        for row_idx, res in enumerate(self.match_results):
            visible = True
            if mode == 1:
                visible = self._is_matchable(res)
            elif mode == 2:
                visible = not self._is_matchable(res)
            elif mode == 3:
                item = self.table.item(row_idx, 0)
                visible = item is not None and item.checkState() == Qt.Checked
            self.table.setRowHidden(row_idx, not visible)

    def _update_selection_summary(self, total_amount: Optional[float] = None):
        if total_amount is None:
            total_amount = sum(r.display_amount for r in self.match_results)
        matched = sum(1 for r in self.match_results if self._is_matchable(r))
        unmatched = len(self.match_results) - matched
        selected = len(self._selected_result_rows()) if self.match_results else 0
        self.lbl_selection_summary.setText(
            f"Đã chọn: {selected} • Khớp giá: {matched} • Chưa áp giá: {unmatched}"
        )
        self.lbl_summary.setText(
            f"✅ Bóc tách {len(self.match_results)} dòng • Khớp giá {matched} • Chưa áp giá {unmatched} • Tổng tạm tính: <b>{format_currency(total_amount)}</b>"
        )
        self.btn_apply.setText(f"➕ Đưa {selected} mục đã chọn vào bảng")
        self.btn_apply.setEnabled(selected > 0)

    def _on_table_current_cell_changed(self, currentRow: int, currentColumn: int, previousRow: int, previousColumn: int):
        if 0 <= currentRow < len(self.match_results):
            res = self.match_results[currentRow]
            expr = res.display_qty_expr
            if expr:
                self.lbl_selected_formula.setText(
                    f"📐 <b>Dòng {currentRow+1} ({res.display_name[:42]}):</b> Phép tính: <span style='color:#2563EB; font-weight:bold; font-size:13px;'>{expr}</span> = <b>{format_quantity(res.display_qty)} {res.display_unit}</b>"
                )
            else:
                self.lbl_selected_formula.setText(
                    f"📌 <b>Dòng {currentRow+1} ({res.display_name[:42]}):</b> Khối lượng: <b>{format_quantity(res.display_qty)} {res.display_unit}</b>"
                )

    def _show_scan_context_menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        row = idx.row()
        if not (0 <= row < len(self.match_results)):
            return

        menu = QMenu(self)
        act_cat = menu.addAction("🔍 Chọn mục QĐ 46 để áp giá cho dòng này...")
        act_cat.triggered.connect(lambda: self._manual_pick_qd46_item_for_row(row))
        act_qty = menu.addAction("📐 Sửa phép tính khối lượng...")
        act_qty.triggered.connect(lambda: self._edit_qty_for_row(row))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _on_table_cell_double_clicked(self, row: int, col: int):
        if col in (4, 7, 9) and 0 <= row < len(self.match_results):
            self._manual_pick_qd46_item_for_row(row)
        elif col == 6 and 0 <= row < len(self.match_results):
            self._edit_qty_for_row(row)

    def _manual_pick_qd46_item_for_row(self, row: int):
        if not (0 <= row < len(self.match_results)):
            return
        res = self.match_results[row]
        raw = res.raw_item or {}

        from ui.dialogs.add_main_item_dialog import AddMainItemDialog
        dlg = AddMainItemDialog(self.repo, parent=self)

        raw_name = str(raw.get("ten_tai_san", "") or res.display_name or "").strip()
        cleaned_hint = re.sub(r'^[0-9\.\-\s]+', '', raw_name).strip()
        cleaned_hint = cleaned_hint.split(',')[0].split('(')[0].strip()
        if cleaned_hint:
            dlg.txt_search.setText(cleaned_hint)

        if dlg.exec() and dlg.result_data:
            cat_item = dlg.result_data["item"]
            p_val = float(cat_item.get("price", 0))
            sec = self.repo.get_section_of_item(cat_item) if hasattr(self.repo, "get_section_of_item") else "II"

            hs_val = 1.0 if sec in ("I", "III") else self.default_he_so_nha
            if not res.block:
                res.block = MainItemBlock(
                    stt=res.display_stt,
                    name=cat_item.get("name", ""),
                    unit=cat_item.get("unit") or res.display_unit or "m²",
                    qty=res.display_qty,
                    qty_expr=res.display_qty_expr,
                    price=p_val,
                    base_price=p_val,
                    section=sec,
                    he_so=hs_val,
                    he_so_expr=format_expression_number(hs_val) if hs_val != 1.0 else "",
                    code=cat_item.get("code", ""),
                    raw_item=cat_item,
                    notes=raw.get("ghi_chu", "")
                )
            else:
                res.block.price = p_val
                res.block.base_price = p_val
                res.block.code = cat_item.get("code", "")
                res.block.unit = cat_item.get("unit") or res.block.unit
                res.block.section = sec
                res.block.he_so = hs_val
                res.block.he_so_expr = format_expression_number(hs_val) if hs_val != 1.0 else ""
                res.block.raw_item = cat_item
                if sec == "III":
                    res.block.adjustments = []

            res.confidence = 1.0
            res.explanation = f"Áp giá thủ công theo QĐ 46: {cat_item.get('name')}"

            scanned_name = raw.get("ten_tai_san") or res.display_name
            res.block.name = synthesize_combined_item_name(cat_item, scanned_name, res.block.adjustments, raw)

            # Re-render row
            self.table.blockSignals(True)
            self._render_row(row)
            self.table.blockSignals(False)

            total_amount = sum(r.display_amount for r in self.match_results)
            self.lbl_summary.setText(f"⚡ Đã áp giá QĐ 46 cho dòng {row+1}: '{res.block.name[:42]}...' • Tổng tạm tính: <b>{format_currency(total_amount)}</b>")
            self._update_selection_summary(total_amount)
            self._on_table_current_cell_changed(row, 4, -1, -1)

    def _edit_qty_for_row(self, row: int):
        if not (0 <= row < len(self.match_results)):
            return
        res = self.match_results[row]
        curr_expr = res.display_qty_expr or f"{res.display_qty:g}".replace('.', ',')
        text, ok = QInputDialog.getText(
            self,
            f"Sửa phép tính khối lượng (Dòng {row+1})",
            f"Nhập phép tính hoặc số lượng cho '{res.display_name[:38]}...':\n(Ví dụ: 1,8 x 0,6 + 3,4 x 0,6 hoặc 5.2*0.6)",
            text=curr_expr
        )
        if ok and text.strip():
            new_str = text.strip()
            calc_val, expr = eval_expr(new_str)
            if res.block:
                if res.block.section == "III" and res.block.adjustments:
                    res.block.adjustments[0].qty = calc_val
                    res.block.adjustments[0].qty_expr = expr
                else:
                    res.block.qty = calc_val
                    res.block.qty_expr = expr
                    if res.block.adjustments:
                        for a in res.block.adjustments:
                            if "khu" not in (a.unit or "").lower():
                                a.qty = calc_val
                                a.qty_expr = expr

            self.table.blockSignals(True)
            self.table.item(row, 6).setText(format_expression_number(calc_val))
            self.table.item(row, 6).setToolTip(f"📐 Phép tính khối lượng: {expr} = {format_quantity(calc_val)} {res.display_unit}")
            self.table.item(row, 8).setText(format_currency(res.display_line_amount))
            self.table.blockSignals(False)

            total_amount = sum(r.display_amount for r in self.match_results)
            self.lbl_summary.setText(f"✅ Đã cập nhật khối lượng • Tổng tạm tính (đã gồm điều chỉnh): <b>{format_currency(total_amount)}</b>")
            self._on_table_current_cell_changed(row, 6, -1, -1)

    def _on_table_cell_changed(self, row: int, column: int):
        if not (0 <= row < len(self.match_results)):
            return
        res = self.match_results[row]
        item = self.table.item(row, column)
        if not item:
            return

        if column == 1:
            val_stt = item.text().strip()
            if res.block:
                res.block.stt = val_stt
        elif column == 3:
            val_note = item.text().strip()
            if res.block:
                res.block.notes = val_note
        elif column == 6:
            if res.block:
                try:
                    val_str = item.text().strip()
                    calc_val, expr = eval_expr(val_str)
                    if res.block.section == "III" and res.block.adjustments:
                        res.block.adjustments[0].qty = calc_val
                        res.block.adjustments[0].qty_expr = expr
                    else:
                        res.block.qty = calc_val
                        res.block.qty_expr = expr
                        if res.block.adjustments:
                            for a in res.block.adjustments:
                                if "khu" not in (a.unit or "").lower():
                                    a.qty = calc_val
                                    a.qty_expr = expr

                    self.table.blockSignals(True)
                    item.setText(format_expression_number(calc_val))
                    if expr:
                        item.setToolTip(f"📐 Phép tính khối lượng: {expr} = {format_quantity(calc_val)} {res.display_unit}")
                    self.table.item(row, 8).setText(format_currency(res.display_line_amount))
                    self.table.blockSignals(False)

                    total_amount = sum(r.display_amount for r in self.match_results)
                    self.lbl_summary.setText(f"✅ Đã cập nhật khối lượng • Tổng tạm tính (đã gồm điều chỉnh): <b>{format_currency(total_amount)}</b>")
                    self._on_table_current_cell_changed(row, column, -1, -1)
                except Exception:
                    pass

    def _apply_to_household(self):
        raw_blocks = []
        for row_idx in self._selected_result_rows():
            res = self.match_results[row_idx]
            stt_item = self.table.item(row_idx, 1)
            row_stt = stt_item.text().strip() if stt_item else ""
            gc_item = self.table.item(row_idx, 3)
            row_note = gc_item.text().strip() if gc_item else ""

            if res.block:
                if row_stt:
                    res.block.stt = row_stt
                res.block.notes = row_note
                raw_blocks.append(res.block)
            else:
                raw = res.raw_item or {}
                gc_raw = row_note or str(raw.get("ghi_chu", "") or "").strip()
                cleaned_gc = filter_export_note(gc_raw, res.display_qty_expr)
                u_str = res.display_unit or str(raw.get("dvt", "")).strip() or "m²"
                n_str = res.display_name or str(raw.get("ten_tai_san", "")).strip() or "Mục scan chưa xác định"
                n_clean = remove_accents(n_str).lower().strip()
                tree_kws = ["cay", "buoi", "cam", "dao", "man", "mit", "chuoi", "keo", "tram", "hoa mau", "lua", "rau", "oi", "khe", "xoai", "nhan", "vai", "tre", "nua", "bach dan", "phi lao", "sa cu", "duong si", "thong", "cau", "dua", "chanh", "quyt", "quat", "tac", "hong", "le", "na", "thanh long", "sen", "sung", "bo", "sau rieng", "cafe", "ca phe", "tieu", "dieu", "mia", "ngo", "bap", "lac", "vung", "san", "khoai", "ot", "gung", "nghe"]
                is_tree_item = u_str in ["cây", "gốc", "bụi"] or any(re.search(r'\b' + kw + r'\b', n_clean) for kw in tree_kws)
                if is_tree_item:
                    fallback_sec = "III"
                    fallback_hs = 1.0
                elif "đất" in n_clean:
                    fallback_sec = "I"
                    fallback_hs = 1.0
                else:
                    fallback_sec = "II"
                    fallback_hs = self.default_he_so_nha

                raw_blocks.append(MainItemBlock(
                    stt=row_stt,
                    name=n_str,
                    unit=u_str,
                    qty=res.display_qty,
                    qty_expr=res.display_qty_expr,
                    price=0.0,
                    he_so=fallback_hs,
                    he_so_expr=format_expression_number(fallback_hs) if fallback_hs != 1.0 else "",
                    section=fallback_sec,
                    notes=cleaned_gc,
                    raw_item=raw,
                ))

        if not raw_blocks:
            QMessageBox.warning(self, "Chưa chọn mục", "Hãy đánh dấu ít nhất một dòng trước khi đưa vào bảng tính.")
            return

        self.applied_blocks = raw_blocks
        self.target_mode = "new" if self.rb_new.isChecked() else "current"
        self.accept()
