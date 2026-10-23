"""
Complete PySide6 MainWindow for Compensation Appraisal (QĐ 46 Hà Tĩnh).
Architecture:
- Left Sidebar: Household list cards (add, duplicate, delete, project total, multi-sheet export).
- Right Workstation:
  - Active Household Metadata Header.
  - Action Toolbar: Add Main Item (dialog), Add Adjustment/Spec (dialog), Delete row, Move up/down, Export Excel/Word, Preview, Undo/Redo.
  - Interactive TableView with row-specific colors, fonts, and per-row red delete buttons.
  - Bottom summary of household total and amount in words.
"""
import sys
import os
import logging
import hashlib
import subprocess
import datetime
import uuid
from pathlib import Path
from typing import Optional, Union

from PySide6.QtCore import Qt, Slot, QModelIndex, QTimer, QLockFile
from PySide6.QtGui import QAction, QFont, QKeySequence, QIcon, QPalette, QColor, QShortcut
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QFrame, QLabel, QPushButton, QLineEdit, QCheckBox,
    QMessageBox, QInputDialog, QFileDialog, QMenu, QHeaderView,
    QApplication, QStackedWidget, QScrollArea
)
from PySide6.QtGui import QUndoStack, QUndoCommand
from persistence.config_manager import (
    add_recent_file, get_recent_files, remove_recent_file
)
from ui.views.start_screen import StartScreen
from ui.dialogs.new_project_dialog import NewProjectDialog


from core.models import ProjectData, Household, MainItemBlock, AdjustmentItem, is_sec_i, is_sec_ii, is_sec_iii
from core.calculator import format_currency, num_to_words_vn, eval_expr, resolve_adjustment_price_info, rounded_vnd, format_expression_number
from core.serializers import load_project_from_file, save_project_to_file
from data.qd46_repo import QD46Repository, remove_accents
from persistence.session_manager import SessionManager
from persistence.paths import get_application_dir, get_resource_path, get_user_data_dir
from ui.models.table_model import CompensationTableModel, RowRef
from ui.views.spreadsheet_view import SpreadsheetTableView
from ui.views.household_sidebar import HouseholdSidebar
from ui.commands.commands import (
    AddMainBlockCommand, AddMainBlocksCommand, DeleteMainBlockCommand,
    AddAdjustmentCommand, DeleteAdjustmentCommand,
    ClearAllBlocksCommand, DeleteSectionBlocksCommand,
    MoveBlockCommand, MoveAdjustmentCommand,
    ApplyCatalogPriceCommand, ResynthesizeNameCommand,
    DuplicateBlockCommand, InsertBlankBlockCommand,
    ChangeBlockSectionCommand, PasteBlockCommand
)
from ui.dialogs.settings_dialog import SettingsDialog
from ui.dialogs.add_main_item_dialog import AddMainItemDialog
from ui.dialogs.spec_dialog import SpecSelectionDialog
from ui.dialogs.preview_dialog import PreviewDialog
from ui.dialogs.scan_bbkd_dialog import ScanBBKDDialog
from ui.workers.export_worker import run_export_task
import export_excel
import export_word

logger = logging.getLogger(__name__)


def _recovery_root() -> Path:
    path = get_user_data_dir() / "Recovery"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _recovery_path_for(project_path: Optional[Path], unsaved_id: str) -> Path:
    key = str(Path(project_path).resolve()) if project_path else f"unsaved:{unsaved_id}"
    recovery_id = hashlib.sha256(key.casefold().encode("utf-8")).hexdigest()
    return _recovery_root() / f"{recovery_id}.apgia"

class MainWindow(QMainWindow):
    def __init__(self, session_path: Optional[Path] = None):
        super().__init__()
        self.setWindowTitle("Hệ Thống Áp Giá Bồi Thường GPMB (QĐ 46/2025/QĐ-UBND Hà Tĩnh)")
        self.setMinimumSize(1000, 620)
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            self.resize(
                min(1380, max(1000, available.width() - 40)),
                min(840, max(620, available.height() - 60)),
            )
        else:
            self.resize(1380, 840)

        # 1. Base Paths & Data Repo
        self.base_dir = get_application_dir()

        data_file = get_resource_path("data", "du_lieu_qd46.json")
        self.repo = QD46Repository(data_file)

        # 2. Session & Persistence
        self.base_title = "Hệ Thống Áp Giá Bồi Thường GPMB (QĐ 46/2025/QĐ-UBND Hà Tĩnh)"
        self.current_project_file = None
        self._project_lock = None
        self._unsaved_recovery_id = uuid.uuid4().hex
        self._startup_recovery_project = None
        self._startup_recovery_file = None
        self.is_dirty = False
        self.session_load_error = None
        self.failed_session_file = None

        if session_path and Path(session_path).exists():
            requested_path = Path(session_path).resolve()
            try:
                self._project_lock = self._lock_project_file(requested_path)
                self.project = load_project_from_file(requested_path)
                self.current_project_file = requested_path
                self.session_file = _recovery_path_for(requested_path, self._unsaved_recovery_id)
                if self.session_file.exists() and self.session_file.stat().st_mtime > requested_path.stat().st_mtime:
                    try:
                        self._startup_recovery_project = load_project_from_file(self.session_file)
                        self._startup_recovery_file = self.session_file
                    except (OSError, ValueError, TypeError):
                        self._startup_recovery_project = None
                add_recent_file(self.current_project_file, self.project.ten_du_an)
            except Exception as e:
                if self._project_lock is not None:
                    self._project_lock.unlock()
                    self._project_lock = None
                logger.exception("Không thể mở hồ sơ tại %s", session_path)
                self.session_load_error = str(e)
                self.failed_session_file = Path(session_path)
                self.project = ProjectData()
                self.session_file = _recovery_path_for(None, self._unsaved_recovery_id)
        else:
            # Office-style: Starts blank! Waiting for user to open file or create new project.
            self.project = ProjectData()
            self.session_file = _recovery_path_for(None, self._unsaved_recovery_id)

        # Ensure at least 1 household exists for internal model bindings
        if not self.project.households:
            hh = Household(
                id="hh_default_1",
                owner_name="Hộ dân số 1",
                owner_address="Tỉnh Hà Tĩnh",
                so_bbag=self.project.so_bbag_template,
                so_bbkd=self.project.so_bbkd_template,
                default_house_coefficient=self.project.he_so_nha_mac_dinh
            )
            self.project.households.append(hh)
        for hh in self.project.households:
            hh.default_house_coefficient = self.project.he_so_nha_mac_dinh

        # Clean up any legacy ADB/AFD placeholder templates from loaded households & renumber section III
        for hh in self.project.households:
            hh.renumber_section_iii()
            cur_bbag = str(hh.so_bbag or "").strip()
            if not cur_bbag or "ADB" in cur_bbag or "AFD" in cur_bbag:
                hh.so_bbag = self.project.so_bbag_template
            cur_bbkd = str(hh.so_bbkd or "").strip()
            if not cur_bbkd or "ADB" in cur_bbkd or "AFD" in cur_bbkd:
                hh.so_bbkd = self.project.so_bbkd_template

        self.session_mgr = SessionManager(self.project, self.session_file, parent=self)
        self.session_mgr.saveError.connect(self._on_session_save_error)
        self.session_mgr.saveCompleted.connect(self._on_session_save_completed)

        # 3. Active Household
        self.active_hh = self._resolve_active_household()

        # 4. Undo Stack
        self.undo_stack = QUndoStack(self)
        self._copied_block: Optional[MainItemBlock] = None
        self._copied_items: Dict[str, Any] = {"blocks": [], "adjustments": []}

        # 5. Build UI & Apply Styling
        self._init_ui()
        self._apply_theme()

        for cand in [self.base_dir / "app_icon.ico", self.base_dir / "app_icon.png", self.base_dir / "app_icon.svg"]:
            if cand.exists():
                self.setWindowIcon(QIcon(str(cand)))
                break

        # Office Start Behavior:
        # If opened with a file argument, show Workstation (1).
        # Otherwise, show Start Screen (0) ("Mở ra là trống, mở file đã lưu để tiếp tục").
        if self.current_project_file:
            self.central_stack.setCurrentIndex(1)
        else:
            self.central_stack.setCurrentIndex(0)
        self._update_window_title()

        if self.session_load_error:
            QTimer.singleShot(0, self._show_session_load_warning)
        elif self._startup_recovery_project is not None:
            QTimer.singleShot(0, self._offer_startup_recovery)

    def _show_session_load_warning(self):
        QMessageBox.warning(
            self, "Không thể mở file hồ sơ",
            f"File hồ sơ được chỉ định bị lỗi và không thể nạp:\n{self.failed_session_file}\n\n"
            f"Lỗi chi tiết: {self.session_load_error}\n\n"
            "Bạn có thể mở một bản trong thư mục backups để phục hồi dữ liệu."
        )

    def _lock_project_file(self, project_path: Path):
        path = Path(project_path).resolve()
        if self.current_project_file and path == self.current_project_file.resolve() and self._project_lock is not None:
            return self._project_lock
        lock = QLockFile(str(path) + ".lock")
        lock.setStaleLockTime(30000)
        if not lock.tryLock(0):
            raise RuntimeError("Hồ sơ đang được mở để chỉnh sửa trong một cửa sổ hoặc tiến trình khác.")
        return lock

    def _release_project_lock(self):
        lock = self._project_lock
        self._project_lock = None
        if lock is not None and lock.isLocked():
            lock.unlock()

    def _offer_startup_recovery(self):
        if self._startup_recovery_project is None or self._startup_recovery_file is None:
            return
        answer = QMessageBox.question(
            self, "Bản phục hồi tự động",
            "Tìm thấy bản phục hồi mới hơn hồ sơ đã lưu. Bạn có muốn khôi phục các thay đổi đó không?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
        )
        recovery_project = self._startup_recovery_project
        recovery_file = self._startup_recovery_file
        self._startup_recovery_project = None
        self._startup_recovery_file = None
        if answer == QMessageBox.Yes:
            self._activate_project(recovery_project, self.current_project_file, self._project_lock)
            self.is_dirty = True
            self._update_window_title()
        else:
            recovery_file.unlink(missing_ok=True)

    def _choose_recovery(self, project_path: Path, project: ProjectData):
        recovery_file = _recovery_path_for(project_path, self._unsaved_recovery_id)
        try:
            if not recovery_file.exists():
                return project, False
            if recovery_file.stat().st_mtime <= project_path.stat().st_mtime:
                recovery_file.unlink(missing_ok=True)
                return project, False
            recovered = load_project_from_file(recovery_file)
        except (OSError, ValueError, TypeError):
            return project, False
        answer = QMessageBox.question(
            self, "Bản phục hồi tự động",
            "Tìm thấy bản phục hồi mới hơn hồ sơ đã lưu. Bạn có muốn khôi phục các thay đổi đó không?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
        )
        if answer == QMessageBox.Yes:
            return recovered, True
        recovery_file.unlink(missing_ok=True)
        return project, False

    def _on_session_save_error(self, error: str):
        if hasattr(self, 'lbl_status'):
            self.lbl_status.setText("✕ Lỗi lưu tự động")
            self.lbl_status.setStyleSheet("color: #DC2626; font-size: 10px; font-weight: bold;")
        QMessageBox.critical(self, "Lỗi tự động lưu", f"Không thể lưu dữ liệu:\n{error}")

    def _on_session_save_completed(self, saved_at: str):
        """Reflect the last successful autosave in the status bar."""
        if hasattr(self, 'lbl_status'):
            self.lbl_status.setText(f"✓ Đã lưu lúc {saved_at}")
            self.lbl_status.setStyleSheet("color: #16A34A; font-size: 10px; font-weight: bold;")

    def _set_save_pending(self):
        if hasattr(self, 'lbl_status'):
            self.lbl_status.setText("● Đang lưu…")
            self.lbl_status.setStyleSheet("color: #D97706; font-size: 10px; font-weight: bold;")

    def _mark_dirty(self):
        self.is_dirty = True
        self._set_save_pending()
        self._update_window_title()
        self.session_mgr.mark_dirty()

    def closeEvent(self, event):
        if hasattr(self, 'central_stack') and self.central_stack.currentIndex() == 1:
            if not self._check_save_if_dirty():
                event.ignore()
                return
            self.session_mgr._autosave_timer.stop()
        self._release_project_lock()
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'btn_add_main'):
            self._update_toolbar_responsive_mode(event.size().width())

    def _apply_toolbar_btn_styles(self, pad: str = "0 8px", font_size: str = "11.5px"):
        """Áp dụng màu sắc, padding và font-size đồng bộ cho các nút trên Toolbar."""
        if not hasattr(self, 'btn_add_main'):
            return

        def _btn_style(bg: str, hover: str, text: str = "#FFFFFF", weight: str = "bold", border: str = "none") -> str:
            return f"""
                QPushButton {{
                    background-color: {bg};
                    color: {text};
                    border: {border};
                    border-radius: 4px;
                    font-size: {font_size};
                    font-weight: {weight};
                    padding: {pad};
                }}
                QPushButton:hover {{
                    background-color: {hover};
                }}
            """

        self.btn_add_main.setStyleSheet(_btn_style("#2563EB", "#1D4ED8"))
        self.btn_add_adj.setStyleSheet(_btn_style("#7C3AED", "#6D28D9"))
        self.btn_add_blank.setStyleSheet(_btn_style("#059669", "#047857"))
        self.btn_add_ngoai_moc.setStyleSheet(_btn_style("#D97706", "#B45309"))
        self.btn_auto_price.setStyleSheet(_btn_style("#0284C7", "#0369A1"))
        self.btn_preview.setStyleSheet(_btn_style("#64748B", "#475569", weight="500"))
        self.btn_export_excel.setStyleSheet(_btn_style("#10B981", "#059669"))
        self.btn_export_word.setStyleSheet(_btn_style("#1D4ED8", "#1E40AF"))
        self.btn_clear_all.setStyleSheet(f"""
            QPushButton {{
                background-color: #FEE2E2;
                color: #DC2626;
                border: 1px solid #FECACA;
                border-radius: 4px;
                font-size: {font_size};
                font-weight: bold;
                padding: {pad};
            }}
            QPushButton:hover {{
                background-color: #EF4444;
                color: #FFFFFF;
            }}
        """)

    def _update_toolbar_responsive_mode(self, width: int = None):
        """Tự động co giãn kích thước nhãn và nút theo độ phân giải màn hình hoặc kích thước cửa sổ."""
        if not hasattr(self, 'btn_add_main'):
            return
        if width is None:
            width = self.width()

        if width < 1080:
            # Chế độ Ultra-compact: cho màn hình nhỏ / laptop thu nhỏ
            self.btn_add_main.setText("➕ Mục")
            self.btn_add_adj.setText("➕ Quy cách")
            self.btn_add_blank.setText("➕ Dòng trống")
            self.btn_add_ngoai_moc.setText("🏷️ Ngoài mốc")
            self.btn_auto_price.setText("⚡ Áp giá")
            self.btn_preview.setText("👁️ Xem")
            self.btn_export_excel.setText("📊 Excel")
            self.btn_export_word.setText("📄 Word")
            self.btn_clear_all.setText("🗑️ Xóa")
            self._apply_toolbar_btn_styles(pad="0 5px", font_size="11px")
        elif width < 1260:
            # Chế độ Compact: cho laptop 13-14 inch, màn hình HD 1366x768 hoặc Windows scale 125%
            self.btn_add_main.setText("➕ Mục chính")
            self.btn_add_adj.setText("➕ Quy cách")
            self.btn_add_blank.setText("➕ Dòng trống")
            self.btn_add_ngoai_moc.setText("🏷️ Ngoài mốc")
            self.btn_auto_price.setText("⚡ Áp giá TĐ")
            self.btn_preview.setText("👁️ Xem trước")
            self.btn_export_excel.setText("📊 Excel")
            self.btn_export_word.setText("📄 Word")
            self.btn_clear_all.setText("🗑️ Xóa hết")
            self._apply_toolbar_btn_styles(pad="0 7px", font_size="11.5px")
        else:
            # Chế độ Full: cho màn hình Full HD, màn hình lớn
            self.btn_add_main.setText("➕ Mục chính")
            self.btn_add_adj.setText("➕ Quy cách")
            self.btn_add_blank.setText("➕ Dòng trống")
            self.btn_add_ngoai_moc.setText("🏷️ Ngoài mốc")
            self.btn_auto_price.setText("⚡ Tự động áp giá")
            self.btn_preview.setText("👁️ Xem trước")
            self.btn_export_excel.setText("📊 Xuất Excel")
            self.btn_export_word.setText("📄 Xuất Word")
            self.btn_clear_all.setText("🗑️ Xóa hết")
            self._apply_toolbar_btn_styles(pad="0 10px", font_size="12px")

    def _resolve_active_household(self) -> Household:
        for hh in self.project.households:
            if hh.id == self.project.active_household_id:
                return hh
        return self.project.households[0]

    def _init_ui(self):
        self.central_stack = QStackedWidget(self)
        self.setCentralWidget(self.central_stack)

        # ---------------------------------------------------------------------
        # PAGE 0: OFFICE START SCREEN (Mở ra là trống, mở file hoặc tạo dự án mới)
        # ---------------------------------------------------------------------
        self.start_screen = StartScreen(self)
        self.start_screen.newProjectRequested.connect(self._on_new_project_clicked)
        self.start_screen.openProjectRequested.connect(self._on_load_project_file)
        self.start_screen.openRecentRequested.connect(self._load_project_file_path)
        self.start_screen.autoPriceRequested.connect(self._on_start_screen_auto_price)
        self.start_screen.openSettingsRequested.connect(self._on_settings_clicked)
        self.central_stack.addWidget(self.start_screen)

        # ---------------------------------------------------------------------
        # PAGE 1: WORKSTATION WIDGET
        # ---------------------------------------------------------------------
        self.workstation_widget = QWidget(self)
        main_layout = QVBoxLayout(self.workstation_widget)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)
        self.central_stack.addWidget(self.workstation_widget)

        # =========================================================================
        # 1. TOP TITLE & CONTROLS BAR (Height 48px, Navy #1E3A8A)
        # =========================================================================
        top_bar = QFrame()
        top_bar.setObjectName("TopTitleBar")
        top_bar.setFixedHeight(48)
        top_bar.setStyleSheet("""
            QFrame#TopTitleBar {
                background-color: #1E3A8A;
                border-radius: 6px;
            }
        """)
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(14, 0, 14, 0)
        tb_layout.setSpacing(8)

        lbl_p_title = QLabel("🏛️ <b>ÁP GIÁ BỒI THƯỜNG GPMB — QĐ 46 HÀ TĨNH</b>")
        lbl_p_title.setStyleSheet("font-size: 13px; color: #FFFFFF; font-weight: bold; background: transparent;")
        tb_layout.addWidget(lbl_p_title)

        # Active project badge
        self.lbl_active_file_badge = QLabel("")
        self.lbl_active_file_badge.setStyleSheet("""
            QLabel {
                background-color: #3B82F6;
                color: #FFFFFF;
                font-size: 11px;
                font-weight: bold;
                border-radius: 4px;
                padding: 3px 8px;
            }
        """)
        tb_layout.addWidget(self.lbl_active_file_badge)

        tb_layout.addStretch()

        # Nút DỰ ÁN MỚI (New Project Button - Prominent Office Style)
        btn_new_proj = QPushButton("📄 Dự án mới")
        btn_new_proj.setToolTip("Khởi tạo hồ sơ dự án bồi thường mới (Ctrl+N)")
        btn_new_proj.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: 1px solid #3B82F6;
                border-radius: 4px;
                padding: 5px 14px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
        """)
        btn_new_proj.clicked.connect(self._on_new_project_clicked)
        tb_layout.addWidget(btn_new_proj)

        # Nút Mở dự án
        btn_open = QPushButton("📂 Mở dự án")
        btn_open.setToolTip("Mở file hồ sơ dự án đã lưu (*.apgia) (Ctrl+O)")
        btn_open.setStyleSheet("""
            QPushButton {
                background-color: #334155;
                color: #FFFFFF;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #475569;
            }
        """)
        btn_open.clicked.connect(self._on_load_project_file)
        tb_layout.addWidget(btn_open)

        # Nút Lưu dự án
        btn_save = QPushButton("💾 Lưu dự án")
        btn_save.setToolTip("Lưu các thay đổi của hồ sơ hiện tại (Ctrl+S)")
        btn_save.setStyleSheet("""
            QPushButton {
                background-color: #334155;
                color: #FFFFFF;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #475569;
            }
        """)
        btn_save.clicked.connect(self._on_save_project_file)
        tb_layout.addWidget(btn_save)

        # Nút Lưu thành
        btn_save_as = QPushButton("💾 Lưu thành...")
        btn_save_as.setToolTip("Lưu dự án hiện tại thành một file mới (Ctrl+Shift+S)")
        btn_save_as.setStyleSheet("""
            QPushButton {
                background-color: #334155;
                color: #FFFFFF;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #475569;
            }
        """)
        btn_save_as.clicked.connect(self._on_save_project_as)
        tb_layout.addWidget(btn_save_as)

        # Nút Cài đặt mẫu
        btn_settings = QPushButton("⚙️ Cài đặt mẫu && Căn cứ")
        btn_settings.setStyleSheet("""
            QPushButton {
                background-color: #F59E0B;
                color: #000000;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #D97706;
            }
        """)
        btn_settings.clicked.connect(self._on_settings_clicked)
        tb_layout.addWidget(btn_settings)

        # Nút Hướng dẫn sử dụng
        btn_guide = QPushButton("📖 Hướng dẫn")
        btn_guide.setToolTip("Mở sổ tay hướng dẫn sử dụng phần mềm (F1)")
        btn_guide.setStyleSheet("""
            QPushButton {
                background-color: #0F766E;
                color: #FFFFFF;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #0D9488;
            }
        """)
        btn_guide.clicked.connect(self._open_user_guide)
        tb_layout.addWidget(btn_guide)

        # Phím tắt F1 mở hướng dẫn
        act_help = QAction(self)
        act_help.setShortcut(QKeySequence.HelpContents)
        act_help.triggered.connect(self._open_user_guide)
        self.addAction(act_help)

        # Nút Đóng dự án (Quay về màn hình khởi động)
        btn_close_proj = QPushButton("🏠 Đóng dự án")
        btn_close_proj.setToolTip("Đóng hồ sơ hiện tại và quay về màn hình khởi động (Ctrl+W)")
        btn_close_proj.setStyleSheet("""
            QPushButton {
                background-color: #475569;
                color: #FFFFFF;
                border: 1px solid #64748B;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #DC2626;
                border-color: #EF4444;
            }
        """)
        btn_close_proj.clicked.connect(self._on_close_project_clicked)
        tb_layout.addWidget(btn_close_proj)

        main_layout.addWidget(top_bar, 0)

        # =========================================================================
        # 2. MAIN BODY SPLITTER: Left Sidebar (Households) + Right Workstation
        # =========================================================================
        splitter = QSplitter(Qt.Horizontal)

        # 2.1 LEFT SIDEBAR: Household List
        self.sidebar = HouseholdSidebar(self.project, parent=self)
        self.sidebar.householdSelected.connect(self._on_switch_household)
        self.sidebar.householdAdded.connect(self._on_add_household)
        self.sidebar.householdDuplicated.connect(self._on_duplicate_household)
        self.sidebar.householdDeleted.connect(self._on_delete_household)
        self.sidebar.exportProjectRequested.connect(self._on_export_project_excel)
        splitter.addWidget(self.sidebar)

        # 2.2 RIGHT WORKSTATION
        workstation = QWidget()
        ws_layout = QVBoxLayout(workstation)
        ws_layout.setContentsMargins(6, 4, 4, 4)
        ws_layout.setSpacing(6)

        # 2.2.1 Active Household Metadata Bar
        meta_bar = QFrame()
        # Keep the unused part of the form as a neutral surface.  Giving the
        # frame click focus means a click in the empty area clears the last
        # QLineEdit focus/caret instead of making it look as if the blank area
        # is still an editable field.
        meta_bar.setFocusPolicy(Qt.ClickFocus)
        meta_bar.setCursor(Qt.ArrowCursor)
        meta_bar.setToolTip("Chỉ các ô có viền là vùng nhập liệu; Số BBAG/BBKĐ cấu hình trong Cài đặt mẫu Dự án/Căn cứ")
        meta_bar.setFixedHeight(88)
        meta_bar.setStyleSheet("""
            QFrame {
                background-color: #F1F5F9;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
            QLabel {
                font-size: 12px;
                font-weight: bold;
                color: #0F172A;
                border: none;
                background: transparent;
            }
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #94A3B8;
                border-radius: 6px;
                padding: 0 8px;
                height: 30px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus {
                border: 1.5px solid #2563EB;
            }
        """)
        # Two balanced rows keep the bar compact and make the whole width
        # useful.  Project-level BBAG/BBKĐ references are edited in Settings,
        # so this form only contains household identity and contact data.
        m_layout = QVBoxLayout(meta_bar)
        m_layout.setContentsMargins(12, 6, 12, 6)
        m_layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        top_row.addWidget(QLabel("Chủ hộ:"))
        self.txt_owner = QLineEdit()
        self.txt_owner.setPlaceholderText("Họ tên chủ hộ...")
        self.txt_owner.setStyleSheet("font-weight: bold;")
        self.txt_owner.editingFinished.connect(self._on_meta_edited)
        top_row.addWidget(self.txt_owner, 1)

        top_row.addWidget(QLabel("CCCD:"))
        self.txt_cccd = QLineEdit()
        self.txt_cccd.setPlaceholderText("Số CCCD...")
        self.txt_cccd.setFixedWidth(145)
        self.txt_cccd.editingFinished.connect(self._on_meta_edited)
        top_row.addWidget(self.txt_cccd)

        top_row.addWidget(QLabel("Ngày cấp CCCD:"))
        self.txt_cccd_issue_date = QLineEdit()
        self.txt_cccd_issue_date.setPlaceholderText("dd/mm/yyyy...")
        self.txt_cccd_issue_date.setFixedWidth(125)
        self.txt_cccd_issue_date.editingFinished.connect(self._on_meta_edited)
        top_row.addWidget(self.txt_cccd_issue_date)
        m_layout.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        bottom_row.addWidget(QLabel("Địa chỉ:"))
        self.txt_address = QLineEdit()
        self.txt_address.setPlaceholderText("Địa chỉ, thửa đất...")
        self.txt_address.editingFinished.connect(self._on_meta_edited)
        bottom_row.addWidget(self.txt_address, 1)

        bottom_row.addWidget(QLabel("Số điện thoại:"))
        self.txt_phone = QLineEdit()
        self.txt_phone.setPlaceholderText("Số điện thoại...")
        self.txt_phone.setFixedWidth(135)
        self.txt_phone.editingFinished.connect(self._on_meta_edited)
        bottom_row.addWidget(self.txt_phone)

        self.chk_ngoai_moc = QCheckBox("🏷️ Có tài sản ngoài mốc")
        self.chk_ngoai_moc.setToolTip("Tích chọn nếu hộ dân có tài sản ngoài mốc (hiển thị thêm Mục II.b và III.b). Mặc định chỉ có Mục II và III.")
        self.chk_ngoai_moc.setStyleSheet("""
            QCheckBox {
                font-size: 12px;
                font-weight: bold;
                color: #B45309;
                spacing: 6px;
                margin-left: 8px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
            }
        """)
        self.chk_ngoai_moc.toggled.connect(self._on_toggle_ngoai_moc)
        bottom_row.addWidget(self.chk_ngoai_moc)
        m_layout.addLayout(bottom_row)

        ws_layout.addWidget(meta_bar)

        # ---------------------------------------------------------------------
        # 2.2.2 ACTION TOOLBAR (Thanh công cụ thao tác nhanh bọc trong ScrollArea)
        # ---------------------------------------------------------------------
        self.toolbar_widget = QFrame()
        self.toolbar_widget.setObjectName("WorkstationToolbar")
        self.toolbar_widget.setStyleSheet("""
            QFrame#WorkstationToolbar {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
            QLabel {
                border: none;
                background: transparent;
            }
        """)
        tb_action_layout = QHBoxLayout(self.toolbar_widget)
        tb_action_layout.setContentsMargins(6, 4, 6, 4)
        tb_action_layout.setSpacing(4)

        def add_toolbar_separator():
            separator = QFrame()
            separator.setFrameShape(QFrame.VLine)
            separator.setFrameShadow(QFrame.Sunken)
            separator.setStyleSheet("color: #CBD5E1;")
            tb_action_layout.addWidget(separator)

        # Button 1: Thêm Mục chính
        self.btn_add_main = QPushButton("➕ Mục chính")
        self.btn_add_main.setFixedHeight(32)
        self.btn_add_main.setToolTip("Thêm hạng mục tài sản chính từ Quyết định 46 (Ctrl+M)")
        self.btn_add_main.clicked.connect(self._open_add_main_item_dialog)
        tb_action_layout.addWidget(self.btn_add_main)

        # Button 2: Thêm Điều chỉnh/Quy cách
        self.btn_add_adj = QPushButton("➕ Quy cách")
        self.btn_add_adj.setFixedHeight(32)
        self.btn_add_adj.setToolTip("Thêm điều chỉnh / quy cách cho hạng mục đã chọn")
        self.btn_add_adj.clicked.connect(self._open_add_adjustment_dialog)
        tb_action_layout.addWidget(self.btn_add_adj)

        # Button 3: Thêm dòng trống (tự do / ngoài QĐ 46)
        self.btn_add_blank = QPushButton("➕ Dòng trống")
        self.btn_add_blank.setFixedHeight(32)
        self.btn_add_blank.setToolTip("Thêm nhanh một dòng trống tự áp giá ngoài QĐ 46 (Ctrl+N)")
        self.btn_add_blank.clicked.connect(lambda checked=False: self._on_insert_blank_row())
        tb_action_layout.addWidget(self.btn_add_blank)

        # Button 4: Thêm nhóm ngoài mốc riêng
        self.btn_add_ngoai_moc = QPushButton("🏷️ Ngoài mốc")
        self.btn_add_ngoai_moc.setFixedHeight(32)
        self.btn_add_ngoai_moc.setToolTip("Thêm phân nhóm ngoài mốc riêng (hỗ trợ 70%, 50% hoặc tùy chỉnh %) theo thời điểm xây dựng")
        self.btn_add_ngoai_moc.clicked.connect(lambda: self._open_add_ngoai_moc_dialog("II"))
        tb_action_layout.addWidget(self.btn_add_ngoai_moc)

        # Button 5: Tự động áp giá (Mở cửa sổ Bóc tách & Áp giá tự động)
        self.btn_auto_price = QPushButton("⚡ Tự động áp giá")
        self.btn_auto_price.setFixedHeight(32)
        self.btn_auto_price.setToolTip("Mở cửa sổ bóc tách biên bản kiểm đếm và tự động áp giá QĐ 46")
        self.btn_auto_price.clicked.connect(self._open_scan_bbkd_dialog)
        tb_action_layout.addWidget(self.btn_auto_price)

        add_toolbar_separator()

        # Button 6: Xem trước
        self.btn_preview = QPushButton("👁️ Xem trước")
        self.btn_preview.setFixedHeight(32)
        self.btn_preview.setToolTip("Xem trước bảng tính áp giá chi tiết")
        self.btn_preview.clicked.connect(self._on_preview_clicked)
        tb_action_layout.addWidget(self.btn_preview)

        # Button 7: Xuất Excel Single
        self.btn_export_excel = QPushButton("📊 Xuất Excel")
        self.btn_export_excel.setFixedHeight(32)
        self.btn_export_excel.setToolTip("Xuất bảng tính của hộ dân hiện tại sang Excel (.xlsx)")
        self.btn_export_excel.clicked.connect(self._on_export_single_excel)
        tb_action_layout.addWidget(self.btn_export_excel)

        # Button 8: Xuất Word Single
        self.btn_export_word = QPushButton("📄 Xuất Word")
        self.btn_export_word.setFixedHeight(32)
        self.btn_export_word.setToolTip("Xuất bảng tính của hộ dân hiện tại sang Word (.docx)")
        self.btn_export_word.clicked.connect(self._on_export_single_word)
        tb_action_layout.addWidget(self.btn_export_word)

        add_toolbar_separator()

        # Button 9: Xóa tất cả
        self.btn_clear_all = QPushButton("🗑️ Xóa hết")
        self.btn_clear_all.setFixedHeight(32)
        self.btn_clear_all.setToolTip("Xóa toàn bộ các dòng hiện tại của hộ dân này")
        self.btn_clear_all.clicked.connect(self._on_clear_all_rows)
        tb_action_layout.addWidget(self.btn_clear_all)

        # Setup Ctrl+Z and Ctrl+Y keyboard shortcuts
        act_undo = QAction(self)
        act_undo.setShortcut(QKeySequence.Undo)
        act_undo.triggered.connect(self.undo_stack.undo)
        self.addAction(act_undo)

        act_redo = QAction(self)
        act_redo.setShortcut(QKeySequence.Redo)
        act_redo.triggered.connect(self.undo_stack.redo)
        self.addAction(act_redo)

        tb_action_layout.addStretch()

        # Áp dụng responsive styling cho các nút ban đầu
        self._apply_toolbar_btn_styles(pad="0 8px", font_size="11.5px")

        # ScrollArea bọc toolbar: đảm bảo không bao giờ bị cắt chữ/vỡ giao diện trên màn hình nhỏ/laptop
        self.scroll_toolbar = QScrollArea()
        self.scroll_toolbar.setWidgetResizable(True)
        self.scroll_toolbar.setFixedHeight(46)
        self.scroll_toolbar.setFrameShape(QFrame.NoFrame)
        self.scroll_toolbar.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_toolbar.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_toolbar.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:horizontal {
                height: 4px;
                background: #F1F5F9;
                border-radius: 2px;
            }
            QScrollBar::handle:horizontal {
                background: #CBD5E1;
                border-radius: 2px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #94A3B8;
            }
        """)
        self.scroll_toolbar.setWidget(self.toolbar_widget)
        ws_layout.addWidget(self.scroll_toolbar)

        # 2.2.3 Formula Bar (Thanh hiển thị công thức / Phép tính đối chiếu)
        self.formula_bar = QFrame()
        self.formula_bar.setFixedHeight(34)
        self.formula_bar.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 4px;
            }
            QLabel {
                font-size: 12px;
                font-weight: bold;
                color: #2563EB;
                border: none;
                background: transparent;
            }
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #94A3B8;
                border-radius: 3px;
                padding: 0 8px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus {
                border: 1.5px solid #2563EB;
            }
        """)
        fb_layout = QHBoxLayout(self.formula_bar)
        fb_layout.setContentsMargins(8, 2, 8, 2)
        fb_layout.setSpacing(8)

        lbl_fx = QLabel("📐 fx :")
        lbl_fx.setFixedWidth(44)
        fb_layout.addWidget(lbl_fx)

        self.txt_formula = QLineEdit()
        self.txt_formula.setPlaceholderText("Nhấp vào bất kỳ ô nào (nhất là cột Khối lượng) để xem chi tiết phép tính...")
        self.txt_formula.returnPressed.connect(self._on_formula_bar_return)
        fb_layout.addWidget(self.txt_formula, 1)

        self.btn_price_override = QPushButton("🔒 Đơn giá chuẩn")
        self.btn_price_override.setCheckable(True)
        self.btn_price_override.setFixedSize(112, 26)
        self.btn_price_override.setToolTip("Đơn giá QĐ46 đang khóa. Bật để cho phép sửa thủ công.")
        self.btn_price_override.setStyleSheet("""
            QPushButton { background: #E2E8F0; color: #334155; border: 1px solid #CBD5E1; border-radius: 4px; font-size: 11px; font-weight: bold; }
            QPushButton:checked { background: #FEF3C7; color: #92400E; border-color: #F59E0B; }
        """)
        self.btn_price_override.toggled.connect(self._toggle_price_override)
        fb_layout.addWidget(self.btn_price_override)

        self.btn_move_up = QPushButton("⬆ Lên")
        self.btn_move_up.setFixedSize(60, 26)
        self.btn_move_up.setToolTip("Di chuyển mục được chọn lên trên (Alt+↑)")
        self.btn_move_up.setCursor(Qt.PointingHandCursor)
        self.btn_move_up.setStyleSheet("""
            QPushButton { background: #F1F5F9; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 4px; font-size: 11px; font-weight: bold; }
            QPushButton:hover { background: #E2E8F0; color: #0F172A; border-color: #94A3B8; }
            QPushButton:pressed { background: #CBD5E1; }
        """)
        self.btn_move_up.clicked.connect(self._move_selected_up)
        fb_layout.addWidget(self.btn_move_up)

        self.btn_move_down = QPushButton("⬇ Xuống")
        self.btn_move_down.setFixedSize(68, 26)
        self.btn_move_down.setToolTip("Di chuyển mục được chọn xuống dưới (Alt+↓)")
        self.btn_move_down.setCursor(Qt.PointingHandCursor)
        self.btn_move_down.setStyleSheet("""
            QPushButton { background: #F1F5F9; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 4px; font-size: 11px; font-weight: bold; }
            QPushButton:hover { background: #E2E8F0; color: #0F172A; border-color: #94A3B8; }
            QPushButton:pressed { background: #CBD5E1; }
        """)
        self.btn_move_down.clicked.connect(self._move_selected_down)
        fb_layout.addWidget(self.btn_move_down)

        ws_layout.addWidget(self.formula_bar)

        # 2.2.4 Spreadsheet Table
        self.table_model = CompensationTableModel(self.active_hh, self.undo_stack, repo=self.repo, parent=self)
        self.table_model.totalAmountChanged.connect(self._on_table_amount_changed)

        self.table_view = SpreadsheetTableView(self)
        self.table_view.setModel(self.table_model)
        self.table_view.requestDeleteRow.connect(self._on_delete_row)
        self.table_view.requestAddAdjustment.connect(self._open_add_adjustment_for_row)
        self.table_view.requestRenameRow.connect(self._on_rename_row)
        self.table_view.requestApplyCatalogItem.connect(self._on_apply_catalog_item_for_row)
        self.table_view.requestResynthesizeName.connect(self._on_resynthesize_name_for_row)
        self.table_view.requestMoveRowUp.connect(self._on_move_row_up)
        self.table_view.requestMoveRowDown.connect(self._on_move_row_down)
        self.table_view.requestMoveAdjUp.connect(self._on_move_adj_up)
        self.table_view.requestMoveAdjDown.connect(self._on_move_adj_down)
        self.table_view.requestDuplicateRow.connect(self._on_duplicate_row)
        self.table_view.requestCopyRow.connect(self._on_copy_row)
        self.table_view.requestCopyRows.connect(self._on_copy_rows)
        self.table_view.requestPasteRow.connect(self._on_paste_row)
        self.table_view.requestPasteAdjustments.connect(self._on_paste_adjustments)
        self.table_view.requestInsertBlankRow.connect(self._on_insert_blank_row)
        self.table_view.requestSwitchSection.connect(self._on_switch_section)
        self.table_view.requestAddNgoaiMocSection.connect(self._open_add_ngoai_moc_dialog)
        self.table_view.requestEditNgoaiMocSection.connect(self._open_edit_ngoai_moc_dialog)
        self.table_view.requestRemoveNgoaiMocSection.connect(self._on_remove_ngoai_moc_section)
        self.table_view.selectionModel().currentChanged.connect(self._on_table_current_cell_changed)
        self.table_view.clicked.connect(self._on_table_cell_clicked)
        ws_layout.addWidget(self.table_view, 1)

        # 2.2.4 Bottom Summary Bar
        summary_frame = QFrame()
        summary_frame.setObjectName("SummaryFrame")
        summary_frame.setStyleSheet("""
            QFrame#SummaryFrame {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
            QLabel {
                border: none;
                background: transparent;
            }
        """)
        s_layout = QHBoxLayout(summary_frame)
        s_layout.setContentsMargins(14, 8, 14, 8)

        self.lbl_status = QLabel("✓ Đã lưu tự động")
        self.lbl_status.setStyleSheet("color: #16A34A; font-size: 10px; font-weight: bold;")
        self.lbl_status.setToolTip("Trạng thái tự động lưu hồ sơ")
        self.lbl_status.setFixedWidth(180)
        self.lbl_status.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        s_layout.addWidget(self.lbl_status)

        tot_layout = QVBoxLayout()
        tot_layout.setSpacing(2)
        tot_layout.setAlignment(Qt.AlignRight)

        self.lbl_grand_total = QLabel(f"GIÁ TRỊ BỒI THƯỜNG HỘ HIỆN TẠI: {format_currency(self.active_hh.total_amount)}")
        self.lbl_grand_total.setStyleSheet("font-size: 14px; font-weight: bold; color: #DC2626;")
        tot_layout.addWidget(self.lbl_grand_total)

        words = num_to_words_vn(rounded_vnd(self.active_hh.total_amount))
        self.lbl_total_words = QLabel(f"Số tiền bằng chữ: {words}")
        self.lbl_total_words.setStyleSheet("font-size: 11px; color: #475569; font-style: italic;")
        tot_layout.addWidget(self.lbl_total_words)

        s_layout.addStretch(1)
        s_layout.addLayout(tot_layout)
        ws_layout.addWidget(summary_frame)

        splitter.addWidget(workstation)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 1000])

        main_layout.addWidget(splitter, 1)

        # Load active household metadata into entries
        self._populate_meta_entries()

        # Office-style Global Shortcuts
        QShortcut(QKeySequence("Ctrl+N"), self, self._on_new_project_clicked)
        QShortcut(QKeySequence("Ctrl+O"), self, self._on_load_project_file)
        QShortcut(QKeySequence("Ctrl+S"), self, self._on_save_project_file)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, self._on_save_project_as)
        QShortcut(QKeySequence("Ctrl+W"), self, self._on_close_project_clicked)

    # -------------------------------------------------------------------------
    # HOUSEHOLD METADATA SYNC
    # -------------------------------------------------------------------------
    def _populate_meta_entries(self):
        self.txt_owner.setText(self.active_hh.owner_name or "")
        self.txt_cccd.setText(self.active_hh.owner_cccd or "")
        self.txt_cccd_issue_date.setText(self.active_hh.owner_cccd_issue_date or "")
        self.txt_address.setText(self.active_hh.owner_address or "")
        self.txt_phone.setText(self.active_hh.owner_phone or "")
        if hasattr(self, 'chk_ngoai_moc'):
            self.chk_ngoai_moc.blockSignals(True)
            self.chk_ngoai_moc.setChecked(self.active_hh.is_ngoai_moc_active())
            self.chk_ngoai_moc.blockSignals(False)

    def _on_toggle_ngoai_moc(self, checked: bool):
        if checked:
            # If household does not have any out-of-boundary sections yet, prompt user to create one
            if not self.active_hh.is_ngoai_moc_active():
                self._open_add_ngoai_moc_dialog("II")
                self.chk_ngoai_moc.blockSignals(True)
                self.chk_ngoai_moc.setChecked(self.active_hh.is_ngoai_moc_active())
                self.chk_ngoai_moc.blockSignals(False)
        else:
            active_secs = self.active_hh.get_active_ngoai_moc_sections()
            if active_secs:
                res = QMessageBox.question(
                    self,
                    "Xác nhận tắt tài sản ngoài mốc",
                    "Hiện tại hộ dân này đang có các phân nhóm Ngoài mốc.\n\n"
                    "Nếu bỏ chọn, tất cả các hạng mục ngoài mốc sẽ được chuyển về Trong mốc và khôi phục hệ số gốc.\n\n"
                    "Bạn có chắc chắn muốn bỏ chọn không?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No
                )
                if res != QMessageBox.Yes:
                    self.chk_ngoai_moc.blockSignals(True)
                    self.chk_ngoai_moc.setChecked(True)
                    self.chk_ngoai_moc.blockSignals(False)
                    return

                for s in list(active_secs):
                    self.active_hh.remove_ngoai_moc_section(s)

                self.table_model.beginResetModel()
                self.table_model._rebuild_row_mapping()
                self.table_model.endResetModel()
                self.table_model.totalAmountChanged.emit(self.active_hh.total_amount)
                self._update_total_labels()
                self._mark_dirty()
                if hasattr(self, 'lbl_status'):
                    self.lbl_status.setText("🏷️ Đã xóa các phân nhóm ngoài mốc và gộp tài sản về mục tiêu chuẩn.")

    def _open_add_ngoai_moc_dialog(self, prefix: str = "II"):
        from ui.dialogs.add_ngoai_moc_dialog import AddNgoaiMocDialog
        dlg = AddNgoaiMocDialog(self.active_hh, default_prefix=prefix, parent=self)
        if dlg.exec() and dlg.result_data:
            res = dlg.result_data
            self.table_model.add_ngoai_moc_section(res["sec_code"], res["name"], res["coeff"])
            if hasattr(self, 'chk_ngoai_moc'):
                self.chk_ngoai_moc.blockSignals(True)
                self.chk_ngoai_moc.setChecked(True)
                self.chk_ngoai_moc.blockSignals(False)
            self._update_total_labels()
            self._mark_dirty()
            pct = res.get("rate_percent", 70.0)
            self.lbl_status.setText(f"🏷️ Đã tạo phân nhóm ngoài mốc: '{res['name']}' (Hỗ trợ {pct:g}%).")

    def _open_edit_ngoai_moc_dialog(self, sec_code: str):
        from ui.dialogs.add_ngoai_moc_dialog import AddNgoaiMocDialog
        dlg = AddNgoaiMocDialog(self.active_hh, edit_sec_code=sec_code, parent=self)
        if dlg.exec() and dlg.result_data:
            res = dlg.result_data
            self.table_model.update_ngoai_moc_section(sec_code, res["name"], res["coeff"])
            self._update_total_labels()
            self._mark_dirty()
            pct = res.get("rate_percent", 70.0)
            self.lbl_status.setText(f"🏷️ Đã cập nhật phân nhóm ngoài mốc: '{res['name']}' (Hỗ trợ {pct:g}%).")

    def _on_remove_ngoai_moc_section(self, sec_code: str):
        items = [b for b in self.active_hh.blocks if b.section == sec_code]
        if items:
            reply = QMessageBox.question(
                self,
                "Xác nhận xóa phân nhóm ngoài mốc",
                f"Phân nhóm '{sec_code}' đang có {len(items)} hạng mục tài sản.\n\n"
                "Nếu xóa nhóm này, tất cả các hạng mục bên trong sẽ được chuyển về Trong mốc (100%).\n\n"
                "Bạn có chắc chắn muốn xóa phân nhóm này không?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return

        self.table_model.remove_ngoai_moc_section(sec_code)
        if hasattr(self, 'chk_ngoai_moc'):
            self.chk_ngoai_moc.blockSignals(True)
            self.chk_ngoai_moc.setChecked(self.active_hh.is_ngoai_moc_active())
            self.chk_ngoai_moc.blockSignals(False)
        self._update_total_labels()
        self._mark_dirty()
        self.lbl_status.setText(f"🗑️ Đã xóa phân nhóm ngoài mốc '{sec_code}'.")

    def _on_meta_edited(self):
        self.active_hh.owner_name = self.txt_owner.text().strip()
        self.active_hh.owner_cccd = self.txt_cccd.text().strip()
        self.active_hh.owner_cccd_issue_date = self.txt_cccd_issue_date.text().strip()
        self.active_hh.owner_address = self.txt_address.text().strip()
        self.active_hh.owner_phone = self.txt_phone.text().strip()

        self.sidebar.update_active_card_info()
        self._mark_dirty()

    # -------------------------------------------------------------------------
    # HOUSEHOLD SWITCHING & CRUD
    # -------------------------------------------------------------------------
    def _on_switch_household(self, hh_id: str):
        for hh in self.project.households:
            if hh.id == hh_id:
                self.active_hh = hh
                self.project.active_household_id = hh.id
                break

        self._populate_meta_entries()
        self.undo_stack.clear()
        self.table_model.set_household(self.active_hh)
        self._update_total_labels()
        if hasattr(self, 'txt_formula'): self.txt_formula.setText("")

    def _on_add_household(self):
        new_count = len(self.project.households) + 1
        new_hh = Household(
            owner_name=f"Hộ dân số {new_count}",
            owner_address="Tỉnh Hà Tĩnh",
            so_bbag=self.project.so_bbag_template,
            so_bbkd=self.project.so_bbkd_template
        )
        self.project.households.append(new_hh)
        self.project.active_household_id = new_hh.id
        self.sidebar.refresh_list()
        self._on_switch_household(new_hh.id)
        self._mark_dirty()

    def _on_duplicate_household(self, hh_id: str):
        source_hh = next((h for h in self.project.households if h.id == hh_id), None)
        if not source_hh:
            return

        import copy
        new_hh = copy.deepcopy(source_hh)
        new_hh.id = f"hh_{len(self.project.households)+1}_{os.urandom(3).hex()}"
        new_hh.owner_name = f"{source_hh.owner_name} (Bản sao)"

        self.project.households.append(new_hh)
        self.project.active_household_id = new_hh.id
        self.sidebar.refresh_list()
        self._on_switch_household(new_hh.id)
        self._mark_dirty()

    def _on_delete_household(self, hh_id: str):
        if len(self.project.households) <= 1:
            QMessageBox.warning(self, "Không thể xóa", "Dự án phải có ít nhất một hộ dân!")
            return

        target_hh = next((h for h in self.project.households if h.id == hh_id), None)
        if not target_hh:
            return

        reply = QMessageBox.question(
            self, "Xác nhận xóa",
            f"Bạn có chắc chắn muốn xóa hồ sơ của:\n'{target_hh.owner_name}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.project.households = [h for h in self.project.households if h.id != hh_id]
            if self.project.active_household_id == hh_id:
                self.project.active_household_id = self.project.households[0].id

            self.sidebar.refresh_list()
            self._on_switch_household(self.project.active_household_id)
            self._mark_dirty()

    # -------------------------------------------------------------------------
    # DIALOGS: ADD MAIN ITEM & ADD ADJUSTMENT (TAB MỚI)
    # -------------------------------------------------------------------------
    def _open_add_main_item_dialog(self):
        curr_sec = ""
        curr = self.table_view.currentIndex()
        if curr.isValid() and curr.row() < len(self.table_model.rows):
            ref = self.table_model.rows[curr.row()]
            if ref.row_type == RowRef.TYPE_SECTION:
                curr_sec = ref.sec_code
            elif ref.main_block:
                curr_sec = ref.main_block.section

        dlg = AddMainItemDialog(self.repo, parent=self)
        if dlg.exec():
            res = dlg.result_data
            if not res:
                return
            item = res["item"]
            qty = res["qty"]
            qty_expr = res.get("qty_expr") or str(qty)
            self._on_add_item_from_catalog(item, qty, qty_expr, item.get("name"), target_section=curr_sec)

    def _on_add_item_from_catalog(self, item, qty, qty_expr="", custom_name=None, target_section: str = ""):
        is_ngoai_moc_ii = self.active_hh.is_ngoai_moc_active("II")
        is_ngoai_moc_iii = self.active_hh.is_ngoai_moc_active("III")
        cat = item.get("category", "").lower()
        pl_val = str(item.get("pl", "")).lower()

        if "đất" in cat:
            sec = "I"
        elif "cây" in cat or "hoa màu" in cat or "pl02" in cat or "pl02" in pl_val:
            if is_ngoai_moc_iii and target_section.startswith("III.") and target_section != "III.a":
                sec = target_section
            elif is_ngoai_moc_iii:
                sec = "III.a"
            else:
                sec = "III"
        else:
            if is_ngoai_moc_ii and target_section.startswith("II.") and target_section != "II.a":
                sec = target_section
            elif is_ngoai_moc_ii:
                sec = "II.a"
            else:
                sec = "II"

        from data.qd46_repo import remove_accents
        is_composite_parent = (sec.startswith("III") and item.get("price", 0) == 0)
        is_htdd_device = bool(item.get("is_htdd_device")) or str(item.get("code", "")).startswith("HTDD.")
        is_htdd_parent = (not is_htdd_device) and ("ho tro di doi" in remove_accents(item.get("name", "")).lower() or item.get("code") == "HTDD")

        name = custom_name or item.get("name", "")
        price_val = float(item.get("price", 0))

        # Nếu là thiết bị di dời cụ thể (Điều hòa, Xí bệt, Bình nóng lạnh...): đưa thẳng vào bảng tính
        if is_htdd_device:
            adj = AdjustmentItem(
                name=name,
                code=item.get("code", "HTDD"),
                unit=item.get("unit", "cái"),
                qty=qty,
                qty_expr=qty_expr or format_expression_number(qty),
                price=price_val,
                price_expr="",
                he_so=1.0,
                notes="",
                item_type="Di dời"
            )
            # Kiểm tra xem trong phân nhóm sec đã có mục chính Hỗ trợ di dời chưa
            existing_htdd = next((b for b in self.active_hh.blocks if b.section == sec and (b.code == "HTDD" or "ho tro di doi" in remove_accents(b.name).lower())), None)
            if existing_htdd:
                cmd = AddAdjustmentCommand(self.table_model, existing_htdd, [adj])
                self.undo_stack.push(cmd)
                target_block = existing_htdd
            else:
                htdd_block = MainItemBlock(
                    name="Hỗ trợ di dời",
                    code="HTDD",
                    unit="cái",
                    qty=0.0,
                    qty_expr="",
                    price=0.0,
                    section=sec,
                    he_so=1.0,
                    notes="",
                    adjustments=[adj],
                    raw_item={"name": "Hỗ trợ di dời", "code": "HTDD", "price": 0}
                )
                cmd = AddMainBlockCommand(self.table_model, htdd_block)
                self.undo_stack.push(cmd)
                target_block = htdd_block

            new_row = self.table_model.find_row_for_adjustment(target_block, adj)
            if new_row < 0:
                new_row = self.table_model.find_row_for_block(target_block)
            if new_row >= 0 and hasattr(self, 'table_view'):
                idx = self.table_model.index(new_row, self.table_model.COL_NAME)
                self.table_view.setCurrentIndex(idx)
                self.table_view.scrollTo(idx)
            self.lbl_status.setText(f"⚡ Đã thêm thiết bị di dời: '{name}' ({price_val:,.0f} đ, SL: {qty}).")
            return

        is_ngoai_moc = is_ngoai_moc_iii if sec.startswith("III") else is_ngoai_moc_ii
        base_hs = 1.0 if sec.startswith("III") else (None if sec == "I" else self.project.he_so_nha_mac_dinh)
        sec_coeff = self.active_hh.get_section_coefficient(sec) if is_ngoai_moc else 1.0
        eff_hs = base_hs * sec_coeff if (base_hs is not None) else None

        hs_expr = ""
        if eff_hs is not None and eff_hs != 1.0:
            hs_expr = format_expression_number(eff_hs)

        block = MainItemBlock(
            name=name,
            unit=item.get("unit", ""),
            qty=0.0 if (is_composite_parent or is_htdd_parent) else qty,
            qty_expr=qty_expr,
            price=price_val,
            base_price=price_val,
            base_he_so=base_hs,
            he_so=eff_hs,
            he_so_expr=hs_expr,
            section=sec,
            code=item.get("code", ""),
            raw_item=item
        )
        cmd = AddMainBlockCommand(self.table_model, block)
        self.undo_stack.push(cmd)

        new_row = self.table_model.find_row_for_block(block)
        if new_row >= 0 and hasattr(self, 'table_view'):
            idx = self.table_model.index(new_row, self.table_model.COL_NAME)
            self.table_view.setCurrentIndex(idx)
            self.table_view.scrollTo(idx)

        if is_composite_parent or is_htdd_parent:
            self._open_add_adjustment_for_block(block)

    def _open_add_adjustment_dialog(self):
        curr_idx = self.table_view.currentIndex()
        if not curr_idx.isValid() or curr_idx.row() >= len(self.table_model.rows):
            # Target last block
            if not self.active_hh.blocks:
                QMessageBox.warning(self, "Chưa có Mục chính", "Vui lòng thêm ít nhất một Mục chính trước khi thêm điều chỉnh / quy cách!")
                return
            target_block = self.active_hh.blocks[-1]
        else:
            ref = self.table_model.rows[curr_idx.row()]
            if ref.row_type == RowRef.TYPE_SECTION:
                sec_blocks = [b for b in self.active_hh.blocks if b.section == ref.sec_code]
                if sec_blocks:
                    target_block = sec_blocks[-1]
                elif self.active_hh.blocks:
                    target_block = self.active_hh.blocks[-1]
                else:
                    QMessageBox.warning(self, "Chưa có Mục chính", "Vui lòng thêm ít nhất một Mục chính trước khi thêm điều chỉnh / quy cách!")
                    return
            else:
                target_block = ref.main_block

        if target_block:
            self._open_add_adjustment_for_block(target_block)

    def _open_add_adjustment_for_row(self, row_idx: int):
        if 0 <= row_idx < len(self.table_model.rows):
            ref = self.table_model.rows[row_idx]
            if ref.main_block:
                self._open_add_adjustment_for_block(ref.main_block)

    def _open_add_adjustment_for_block(self, block: MainItemBlock):
        dlg = SpecSelectionDialog(block, self.repo, parent=self)
        if dlg.exec():
            selected_adjs = dlg.get_selected_adjustments()
            if selected_adjs:
                cmd = AddAdjustmentCommand(self.table_model, block, selected_adjs)
                self.undo_stack.push(cmd)
                self.lbl_status.setText(f"⚡ Đã thêm {len(selected_adjs)} điều chỉnh/quy cách vào '{block.name[:30]}...'")

    def _open_scan_bbkd_dialog(self):
        dlg = ScanBBKDDialog(self.repo, self.active_hh, project=self.project, parent=self)
        if dlg.exec():
            self._handle_scan_dialog_result(dlg)

    def _open_paste_ai_flow(self):
        dlg = ScanBBKDDialog(self.repo, self.active_hh, project=self.project, parent=self)
        dlg._open_paste_ai_dialog()
        if dlg.exec():
            self._handle_scan_dialog_result(dlg)


    def _handle_scan_dialog_result(self, dlg: ScanBBKDDialog):
        blocks = dlg.applied_blocks
        if not blocks:
            return

        general = dlg.detected_general_info or {}
        def _general_text(*keys):
            for key in keys:
                value = general.get(key)
                if value not in (None, ""):
                    text = str(value).strip()
                    if text:
                        return text
            return ""

        chu_ho = _general_text("chu_ho", "ho_ten", "ten_chu_ho")
        cccd = _general_text("cccd", "so_cccd", "cmnd", "so_cmnd")
        cccd_issue_date = _general_text(
            "ngay_cap_cccd", "cccd_ngay_cap", "ngay_cap_cmnd", "ngay_cap"
        )
        phone = _general_text(
            "so_dien_thoai", "so_dt", "sdt", "dien_thoai", "phone", "mobile"
        )
        dia_chi = _general_text("dia_chi", "dia_chi_thu_hoi")
        so_bbkd = _general_text("so_bien_ban", "so_bbkd")

        if dlg.target_mode == "new" and chu_ho:
            # Create and switch to new household
            new_hh = Household(
                owner_name=chu_ho,
                owner_address=dia_chi or "Tỉnh Hà Tĩnh",
                owner_cccd=cccd,
                owner_cccd_issue_date=cccd_issue_date,
                owner_phone=phone,
                so_bbkd=so_bbkd or self.project.so_bbkd_template,
                so_bbag=self.project.so_bbag_template
            )
            self.project.households.append(new_hh)
            self.project.active_household_id = new_hh.id
            self.sidebar.refresh_list()
            self._on_switch_household(new_hh.id)
        else:
            # Keep the existing name unless the scan is filling the
            # untouched sample household, but always import identified
            # identity/contact fields.
            changed_info = False
            if chu_ho and (not self.active_hh.owner_name or self.active_hh.owner_name == "Hộ gia đình mẫu"):
                self.active_hh.owner_name = chu_ho
                changed_info = True
            if cccd:
                self.active_hh.owner_cccd = cccd
                changed_info = True
            if cccd_issue_date:
                self.active_hh.owner_cccd_issue_date = cccd_issue_date
                changed_info = True
            if phone:
                self.active_hh.owner_phone = phone
                changed_info = True
            if dia_chi and (not self.active_hh.owner_address or self.active_hh.owner_address == "Tỉnh Hà Tĩnh"):
                self.active_hh.owner_address = dia_chi
                changed_info = True
            if so_bbkd:
                self.active_hh.so_bbkd = so_bbkd
                changed_info = True
            if changed_info:
                self._populate_meta_entries()
                self.sidebar.refresh_list()

        # Add all blocks with undo support (preserving separate items according to BBKĐ order)
        default_hs = float(getattr(self.project, "he_so_nha_mac_dinh", 1.0) or 1.0)
        import re
        for b in blocks:
            if b.section == "II" and not b.is_composite_parent and (b.he_so is None or b.he_so == 1.0):
                has_k = any(
                    (a.he_so is not None and a.he_so != 1.0)
                    or bool(re.search(r'\b[Kk]\s*=\s*[\d,\.]+|\bhệ\s*số\b', a.name, re.I))
                    for a in b.adjustments
                )
                if not has_k and default_hs != 1.0:
                    b.he_so = default_hs
                    if b.he_so_expr in ("", "1.0", "1,0"):
                        b.he_so_expr = format_expression_number(default_hs)
        self.undo_stack.push(AddMainBlocksCommand(
            self.table_model,
            blocks,
            f"Thêm {len(blocks)} mục từ kết quả đối soát",
        ))

        self._mark_dirty()
        cnt = len(blocks)
        priced_cnt = sum(1 for b in blocks if b.price > 0 or any(a.price != 0 for a in b.adjustments))
        manual_cnt = cnt - priced_cnt
        owner = self.active_hh.owner_name or "Hộ gia đình"
        self.lbl_status.setText(
            f"⚡ Đã đưa {cnt} mục từ file scan/kết quả AI vào hộ '{owner}' "
            f"({priced_cnt} đã áp giá, {manual_cnt} cần xử lý thủ công)."
        )
        QMessageBox.information(
            self,
            "Hoàn tất quét & áp giá",
            f"Đã đưa {cnt} hạng mục đã chọn vào bảng tính của hộ '{owner}'.\n"
            f"Đã áp giá: {priced_cnt} • Cần xử lý thủ công: {manual_cnt}.\n\n"
            "Bạn có thể kiểm tra lại số liệu hoặc nhấn Ctrl+Z để hoàn tác."
        )


    # -------------------------------------------------------------------------
    # ROW ACTIONS: DELETE & RENAME & MOVE & CLEAR ALL
    # -------------------------------------------------------------------------
    def _on_clear_all_rows(self):
        if not self.active_hh.blocks:
            QMessageBox.information(self, "Thông báo", "Bảng tính hiện tại không có dữ liệu để xóa.")
            return

        cnt = len(self.active_hh.blocks)
        name = self.active_hh.owner_name or "Hộ dân"
        reply = QMessageBox.question(
            self,
            "Xác nhận xóa tất cả",
            f"Bạn có chắc chắn muốn xóa toàn bộ {cnt} mục trong bảng tính của hộ '{name}' không?\n\n(Thao tác này có thể hoàn tác lại bằng tổ hợp phím Ctrl + Z)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            cmd = ClearAllBlocksCommand(self.table_model, self.active_hh, f"Xóa tất cả {cnt} mục của {name}")
            self.undo_stack.push(cmd)
            self.lbl_status.setText(f"⚡ Đã xóa toàn bộ {cnt} mục của {name}. (Nhấn Ctrl+Z để hoàn tác)")

    def _on_delete_selected_row(self):
        curr = self.table_view.currentIndex()
        if not curr.isValid() or curr.row() >= len(self.table_model.rows):
            QMessageBox.information(self, "Chọn dòng", "Vui lòng nhấp chọn dòng cần xóa!")
            return
        self._on_delete_row(curr.row())

    def _move_selected_up(self):
        curr = self.table_view.currentIndex()
        if curr.isValid():
            self._on_move_row_up(curr.row())

    def _move_selected_down(self):
        curr = self.table_view.currentIndex()
        if curr.isValid():
            self._on_move_row_down(curr.row())

    def _on_move_row_up(self, row: int):
        self._move_block_at_row(row, -1)

    def _on_move_row_down(self, row: int):
        self._move_block_at_row(row, +1)

    def _move_block_at_row(self, row: int, direction: int):
        if not (0 <= row < len(self.table_model.rows)):
            return
        ref = self.table_model.rows[row]
        if ref.row_type == RowRef.TYPE_SECTION:
            return
        block = ref.main_block
        if not block:
            return

        if not self.table_model.can_move_block(block, direction):
            direction_text = "trên cùng" if direction < 0 else "dưới cùng"
            self.lbl_status.setText(f"ℹ️ Mục '{block.name[:35]}' đã ở vị trí {direction_text} của phần.")
            return

        curr_col = self.table_view.currentIndex().column()
        curr_adj = ref.adj_item if ref.row_type == RowRef.TYPE_ADJ else None

        desc = f"Di chuyển '{block.name[:30]}' {'lên' if direction < 0 else 'xuống'}"
        cmd = MoveBlockCommand(self.table_model, block, direction, desc)
        self.undo_stack.push(cmd)
        self._mark_dirty()

        # Restore selection to the moved block (or adjustment if that was selected)
        if curr_adj:
            new_row = self.table_model.find_row_for_adjustment(block, curr_adj)
        else:
            new_row = self.table_model.find_row_for_block(block)

        if new_row >= 0:
            target_col = max(0, curr_col)
            idx = self.table_model.index(new_row, target_col)
            self.table_view.setCurrentIndex(idx)
            self.table_view.scrollTo(idx)

        self.lbl_status.setText(f"⬆️ Đã di chuyển mục '{block.name[:35]}'.")

    def _on_move_adj_up(self, row: int):
        self._move_adj_at_row(row, -1)

    def _on_move_adj_down(self, row: int):
        self._move_adj_at_row(row, +1)

    def _move_adj_at_row(self, row: int, direction: int):
        if not (0 <= row < len(self.table_model.rows)):
            return
        ref = self.table_model.rows[row]
        if ref.row_type != RowRef.TYPE_ADJ or not ref.main_block or not ref.adj_item:
            return

        block = ref.main_block
        adj = ref.adj_item
        if not self.table_model.can_move_adjustment(block, adj, direction):
            direction_text = "đầu" if direction < 0 else "cuối"
            self.lbl_status.setText(f"ℹ️ Quy cách đã ở vị trí {direction_text}.")
            return

        curr_col = self.table_view.currentIndex().column()
        desc = f"Di chuyển quy cách '{adj.name[:30]}' {'lên' if direction < 0 else 'xuống'}"
        cmd = MoveAdjustmentCommand(self.table_model, block, adj, direction, desc)
        self.undo_stack.push(cmd)
        self._mark_dirty()

        new_row = self.table_model.find_row_for_adjustment(block, adj)
        if new_row >= 0:
            target_col = max(0, curr_col)
            idx = self.table_model.index(new_row, target_col)
            self.table_view.setCurrentIndex(idx)
            self.table_view.scrollTo(idx)

        self.lbl_status.setText(f"⬆️ Đã di chuyển quy cách '{adj.name[:35]}'.")

    def _on_delete_row(self, row_idx: int):
        if row_idx < 0 or row_idx >= len(self.table_model.rows):
            return

        ref = self.table_model.rows[row_idx]
        if ref.row_type == RowRef.TYPE_SECTION:
            section_blocks = [
                block for block in self.active_hh.blocks
                if block.section == ref.sec_code or (
                    ref.sec_code == "II" and is_sec_ii(block.section)
                ) or (
                    ref.sec_code == "III" and is_sec_iii(block.section)
                )
            ]
            if not section_blocks:
                return
            reply = QMessageBox.question(
                self,
                f"Xác nhận xóa mục {ref.sec_code}",
                f"Bạn có chắc chắn muốn xóa {len(section_blocks)} mục chính và toàn bộ điều chỉnh "
                f"trong mục '{ref.sec_code}. {ref.sec_name}' không?\n\n"
                "Thao tác này có thể hoàn tác bằng Ctrl + Z.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                cmd = DeleteSectionBlocksCommand(
                    self.table_model,
                    self.active_hh,
                    ref.sec_code,
                    f"Xóa mục {ref.sec_code} - {ref.sec_name}",
                )
                self.undo_stack.push(cmd)
                self.lbl_status.setText(
                    f"🗑️ Đã xóa toàn bộ mục {ref.sec_code}. Nhấn Ctrl+Z để hoàn tác."
                )
            return

        if ref.row_type == RowRef.TYPE_MAIN:
            block = ref.main_block
            idx = self.active_hh.blocks.index(block)
            cmd = DeleteMainBlockCommand(self.table_model, block, idx, f"Xóa mục {block.name}")
            self.undo_stack.push(cmd)
            self.lbl_status.setText(f"🗑️ Đã xóa '{block.name[:42]}'. Nhấn Ctrl+Z để hoàn tác.")
        elif ref.row_type == RowRef.TYPE_ADJ:
            block = ref.main_block
            adj = ref.adj_item
            idx = block.adjustments.index(adj)
            cmd = DeleteAdjustmentCommand(self.table_model, block, adj, idx, f"Xóa điều chỉnh {adj.name}")
            self.undo_stack.push(cmd)
            self.lbl_status.setText(f"🗑️ Đã xóa điều chỉnh '{adj.name[:42]}'. Nhấn Ctrl+Z để hoàn tác.")

    def _on_rename_row(self, row_idx: int):
        if row_idx < 0 or row_idx >= len(self.table_model.rows):
            return
        ref = self.table_model.rows[row_idx]
        if ref.row_type == RowRef.TYPE_SECTION:
            return

        current_name = ref.main_block.name if ref.row_type == RowRef.TYPE_MAIN else ref.adj_item.name
        new_name, ok = QInputDialog.getText(self, "Đổi tên dòng", "Nhập tên mới cho dòng này:", text=current_name)
        if ok and new_name.strip():
            self.table_model.setData(self.table_model.index(row_idx, self.table_model.COL_NAME), new_name.strip(), Qt.EditRole)

    def _on_apply_catalog_item_for_row(self, row_idx: int):
        if row_idx < 0 or row_idx >= len(self.table_model.rows):
            return
        ref = self.table_model.rows[row_idx]
        if ref.row_type != RowRef.TYPE_MAIN or not ref.main_block:
            QMessageBox.information(self, "Thông báo", "Vui lòng chọn dòng mục chính để áp giá danh mục QĐ 46.")
            return

        block = ref.main_block
        dlg = AddMainItemDialog(self.repo, parent=self)
        search_hint = block.name
        if search_hint:
            import re
            cleaned_hint = re.sub(r'^[0-9\.\-\s]+', '', search_hint).strip()
            cleaned_hint = cleaned_hint.split(',')[0].split('(')[0].strip()
            if cleaned_hint:
                dlg.txt_search.setText(cleaned_hint)

        if dlg.exec() and dlg.result_data:
            cat_item = dlg.result_data["item"]
            cmd = ApplyCatalogPriceCommand(self.table_model, block, cat_item)
            self.undo_stack.push(cmd)
            self.lbl_status.setText(f"⚡ Đã áp giá QĐ 46 ({cat_item.get('code')}) và tự động ghép tên: '{block.name[:42]}...'")

            # Check if this item has available adjustments, offer to add them
            _, avail_adjs = self.repo.get_specific_sizes_and_adjs_for_block(block)
            if avail_adjs:
                reply = QMessageBox.question(
                    self,
                    "Chọn Quy cách / Điều chỉnh kèm theo?",
                    f"Mục '{block.name[:45]}...' có {len(avail_adjs)} quy cách/điều chỉnh có thể áp dụng theo QĐ 46.\n\n"
                    "Bạn có muốn mở bảng chọn Quy cách / Điều chỉnh ngay bây giờ không?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes
                )
                if reply == QMessageBox.Yes:
                    self._open_add_adjustment_for_block(block)

    def _on_resynthesize_name_for_row(self, row_idx: int):
        if row_idx < 0 or row_idx >= len(self.table_model.rows):
            return
        ref = self.table_model.rows[row_idx]
        if ref.row_type != RowRef.TYPE_MAIN or not ref.main_block:
            return

        block = ref.main_block
        cmd = ResynthesizeNameCommand(self.table_model, block)
        if cmd.new_name != cmd.old_name:
            self.undo_stack.push(cmd)
            self.lbl_status.setText(f"⚡ Đã ghép lại tên chuẩn: '{block.name[:45]}...'")
        else:
            QMessageBox.information(
                self,
                "Ghép tên QĐ 46",
                f"Tên mục hiện tại đã khớp chuẩn với danh mục QĐ 46 và các quy cách kèm theo:\n\n{block.name}"
            )

    def _on_copy_rows(self, row_indices: List[int]):
        if not row_indices:
            return
        blocks = []
        adjs = []
        for r_i in row_indices:
            if 0 <= r_i < len(self.table_model.rows):
                ref = self.table_model.rows[r_i]
                if ref.row_type == RowRef.TYPE_MAIN and ref.main_block:
                    if ref.main_block not in blocks:
                        blocks.append(ref.main_block)
                elif ref.row_type == RowRef.TYPE_ADJ and ref.adj_item:
                    if ref.adj_item not in adjs:
                        adjs.append(ref.adj_item)

        if blocks:
            self._copied_items = {"blocks": blocks, "adjustments": []}
            self._copied_block = blocks[0]
            if hasattr(self, 'table_view'):
                self.table_view._copied_block = blocks[0]
            if len(blocks) == 1:
                self.lbl_status.setText(f"📋 Đã sao chép 1 mục chính '{blocks[0].name[:35]}' (kèm {len(blocks[0].adjustments)} quy cách). Nhấn Ctrl+V để dán.")
            else:
                self.lbl_status.setText(f"📋 Đã sao chép {len(blocks)} mục chính (bao gồm các quy cách kèm theo). Nhấn Ctrl+V để dán.")
        elif adjs:
            self._copied_items = {"blocks": [], "adjustments": adjs}
            self._copied_block = None
            if hasattr(self, 'table_view'):
                self.table_view._copied_block = None
            self.lbl_status.setText(f"📋 Đã sao chép {len(adjs)} quy cách/điều chỉnh. Chọn mục chính và nhấn Ctrl+V để dán vào.")

    def _on_copy_row(self, row_idx: int):
        self._on_copy_rows([row_idx])

    def _create_clean_copied_block(self, source_block: MainItemBlock, target_section: str) -> MainItemBlock:
        import copy
        is_ngoai_moc = self.active_hh.is_ngoai_moc_active()
        default_hs = 1.0 if is_sec_iii(target_section) else (self.active_hh.default_house_coefficient if is_sec_ii(target_section) else None)
        sec_hs = self.active_hh.get_section_coefficient(target_section) if is_ngoai_moc else 1.0
        eff_hs = default_hs * sec_hs if default_hs is not None else 1.0
        hs_expr = f"{format_expression_number(default_hs)}*{format_expression_number(sec_hs)}" if (default_hs and sec_hs != 1.0) else (format_expression_number(default_hs) if (default_hs and default_hs != 1.0) else "")

        # Giữ nguyên toàn bộ quy cách/điều chỉnh đã chọn của mục
        copied_adjustments = []
        for adj in source_block.adjustments:
            new_adj = copy.deepcopy(adj)
            new_adj.he_so = eff_hs
            new_adj.he_so_expr = hs_expr
            copied_adjustments.append(new_adj)

        new_b = MainItemBlock(
            name=source_block.name,
            code=source_block.code,
            unit=source_block.unit,
            qty=source_block.qty,
            qty_expr=source_block.qty_expr,
            price=source_block.price,
            price_expr=source_block.price_expr,
            base_price=source_block.base_price,
            raw_item=copy.deepcopy(source_block.raw_item) if source_block.raw_item else {},
            section=target_section,
            he_so=eff_hs,
            he_so_expr=hs_expr,
            base_he_so=default_hs,
            notes=source_block.notes,
            adjustments=copied_adjustments
        )
        return new_b

    def _on_paste_row(self, row_idx: int = -1):
        has_blocks = bool(self._copied_items.get("blocks")) or bool(self._copied_block)
        has_adjs = bool(self._copied_items.get("adjustments"))

        if not has_blocks and not has_adjs:
            self.lbl_status.setText("⚠️ Chưa có dòng nào được sao chép. Vui lòng chọn dòng và nhấn Ctrl+C trước.")
            return

        if row_idx < 0:
            curr = self.table_view.currentIndex()
            if curr.isValid():
                row_idx = curr.row()

        if has_adjs and not has_blocks:
            self._on_paste_adjustments(row_idx)
            return

        blocks_to_copy = self._copied_items.get("blocks") or ([self._copied_block] if self._copied_block else [])
        if not blocks_to_copy:
            return

        blocks = self.active_hh.blocks
        target_section = ""
        insert_idx = len(blocks)

        if 0 <= row_idx < len(self.table_model.rows):
            ref = self.table_model.rows[row_idx]
            if ref.row_type == RowRef.TYPE_SECTION:
                target_section = ref.sec_code
                for i, b in enumerate(blocks):
                    if b.section == target_section:
                        insert_idx = i
                        break
            elif ref.main_block:
                target_section = ref.main_block.section
                if ref.main_block in blocks:
                    cur_i = blocks.index(ref.main_block)
                    insert_idx = cur_i + 1

        is_ngoai_moc = self.active_hh.is_ngoai_moc_active()
        if not target_section:
            target_section = blocks_to_copy[0].section

        if not is_ngoai_moc:
            if is_sec_ii(target_section):
                target_section = "II"
            elif is_sec_iii(target_section):
                target_section = "III"
        else:
            if target_section == "II":
                target_section = "II.a"
            elif target_section == "III":
                target_section = "III.a"

        last_pasted_block = None
        for b_src in blocks_to_copy:
            new_block = self._create_clean_copied_block(b_src, target_section)
            cmd = PasteBlockCommand(self.table_model, insert_idx, new_block)
            self.undo_stack.push(cmd)
            insert_idx += 1
            last_pasted_block = new_block

        self._mark_dirty()

        if last_pasted_block:
            new_row = self.table_model.find_row_for_block(last_pasted_block)
            if new_row >= 0:
                idx = self.table_model.index(new_row, self.table_model.COL_NAME)
                self.table_view.setCurrentIndex(idx)
                self.table_view.scrollTo(idx)
        self.lbl_status.setText(f"📋 Đã dán {len(blocks_to_copy)} mục vào {target_section}.")

    def _on_paste_adjustments(self, target_row_idx: int):
        adjs_to_copy = self._copied_items.get("adjustments", [])
        if not adjs_to_copy:
            return
        if target_row_idx < 0:
            curr = self.table_view.currentIndex()
            if curr.isValid():
                target_row_idx = curr.row()
        if target_row_idx < 0 or target_row_idx >= len(self.table_model.rows):
            QMessageBox.warning(self, "Chọn mục đích", "Vui lòng chọn một mục chính để dán các quy cách/điều chỉnh vào!")
            return

        ref = self.table_model.rows[target_row_idx]
        target_block = ref.main_block
        if not target_block:
            QMessageBox.warning(self, "Chọn mục đích", "Vui lòng chọn một mục chính để dán các quy cách/điều chỉnh vào!")
            return

        import copy
        new_adjs = [copy.deepcopy(a) for a in adjs_to_copy]
        cmd = AddAdjustmentCommand(self.table_model, target_block, new_adjs)
        self.undo_stack.push(cmd)
        self._mark_dirty()
        self.lbl_status.setText(f"⚡ Đã dán {len(new_adjs)} quy cách/điều chỉnh vào '{target_block.name[:30]}...'")

    def _on_duplicate_row(self, row_idx: int):
        self._on_copy_row(row_idx)
        self._on_paste_row(row_idx)

    def _on_insert_blank_row(self, row_idx: int = -1, section: str = ""):
        if not isinstance(row_idx, int) or row_idx < 0:
            curr = self.table_view.currentIndex()
            if curr.isValid():
                row_idx = curr.row()
            else:
                row_idx = -1

        target_section = section
        insert_after_block = None
        if not target_section and 0 <= row_idx < len(self.table_model.rows):
            ref = self.table_model.rows[row_idx]
            if ref.row_type == RowRef.TYPE_SECTION:
                target_section = ref.sec_code
            elif ref.main_block:
                target_section = ref.main_block.section
                insert_after_block = ref.main_block

        if not target_section or (target_section == "II" and self.active_hh.is_ngoai_moc_active()):
            target_section = "II.a" if self.active_hh.is_ngoai_moc_active() else "II"
        elif target_section == "III" and self.active_hh.is_ngoai_moc_active():
            target_section = "III.a"

        cmd = InsertBlankBlockCommand(self.table_model, after_block=insert_after_block, section=target_section)
        self.undo_stack.push(cmd)
        self._mark_dirty()

        new_row = self.table_model.find_row_for_block(cmd.new_block)
        if new_row >= 0:
            idx = self.table_model.index(new_row, self.table_model.COL_NAME)
            self.table_view.setCurrentIndex(idx)
            self.table_view.scrollTo(idx)
            self.table_view.edit(idx)
        self.lbl_status.setText(f"➕ Đã thêm dòng trống vào mục {target_section}. Nhấn Enter để lưu.")

    def _on_switch_section(self, row_idx: int, target_section: str):
        if row_idx < 0 or row_idx >= len(self.table_model.rows):
            return
        ref = self.table_model.rows[row_idx]
        if ref.row_type == RowRef.TYPE_SECTION or not ref.main_block:
            return
        block = ref.main_block
        if block.section == target_section:
            return
        cmd = ChangeBlockSectionCommand(self.table_model, block, target_section)
        self.undo_stack.push(cmd)
        self._mark_dirty()
        new_row = self.table_model.find_row_for_block(block)
        if new_row >= 0:
            idx = self.table_model.index(new_row, self.table_model.COL_NAME)
            self.table_view.setCurrentIndex(idx)
            self.table_view.scrollTo(idx)
        self.lbl_status.setText(f"➡ Đã chuyển mục '{block.name[:30]}' sang {target_section}. Nhấn Ctrl+Z để hoàn tác.")

    def _move_selected_block(self, direction: int):
        curr = self.table_view.currentIndex()
        if not curr.isValid() or curr.row() >= len(self.table_model.rows):
            return
        ref = self.table_model.rows[curr.row()]
        if ref.row_type != RowRef.TYPE_MAIN or not ref.main_block:
            return

        block = ref.main_block
        blocks = self.active_hh.blocks
        cur_idx = blocks.index(block)
        new_idx = cur_idx + direction

        # Only allow reordering within same section
        if 0 <= new_idx < len(blocks) and blocks[new_idx].section == block.section:
            blocks[cur_idx], blocks[new_idx] = blocks[new_idx], blocks[cur_idx]
            self.table_model.beginResetModel()
            self.table_model._rebuild_row_mapping()
            self.table_model.endResetModel()
            self._mark_dirty()
    # -------------------------------------------------------------------------
    # FORMULA BAR & CELL SELECTION SYNC
    # -------------------------------------------------------------------------
    def _on_table_current_cell_changed(self, current, previous):
        if not current.isValid():
            if hasattr(self, 'txt_formula'): self.txt_formula.setText("")
            return

        row = current.row()
        col = current.column()
        if row >= len(self.table_model.rows):
            return

        ref = self.table_model.rows[row]
        if ref.row_type == RowRef.TYPE_SECTION:
            self.txt_formula.setText(ref.sec_name)
            return

        b = ref.main_block
        adj = ref.adj_item
        is_main = (ref.row_type == RowRef.TYPE_MAIN)
        target = b if is_main else adj

        if col == self.table_model.COL_QTY:
            expr = target.qty_expr if target else ""
            if expr:
                self.txt_formula.setText(expr)
            else:
                qty_val = target.qty if target else 0.0
                self.txt_formula.setText(format_expression_number(qty_val))
        elif col == self.table_model.COL_PRICE:
            if not is_main and adj:
                info = resolve_adjustment_price_info(adj.name, adj.price, b.price if b else 0.0, adj.price_expr)
                if info["has_calculation"]:
                    self.txt_formula.setText(info["formula_str"])
                elif adj.price_expr:
                    self.txt_formula.setText(adj.price_expr)
                else:
                    p_val = adj.price
                    self.txt_formula.setText(f"{p_val:,.0f}".replace(',', '.'))
            else:
                expr = target.price_expr if target else ""
                if expr:
                    self.txt_formula.setText(expr)
                else:
                    p_val = target.price if target else 0.0
                    self.txt_formula.setText(f"{p_val:,.0f}".replace(',', '.'))
        elif col == self.table_model.COL_NAME:
            self.txt_formula.setText(target.name if target else "")
        elif col == self.table_model.COL_UNIT:
            self.txt_formula.setText(target.unit if target else "")
        elif col == self.table_model.COL_HS:
            expr = getattr(target, 'he_so_expr', '') if target else ''
            if expr:
                self.txt_formula.setText(expr)
            else:
                hs = target.he_so if target else 1.0
                self.txt_formula.setText(format_expression_number(hs) if hs is not None else "")
        else:
            val = self.table_model.data(current, Qt.DisplayRole)
            self.txt_formula.setText(str(val or ""))

    def _on_table_cell_clicked(self, index):
        self._on_table_current_cell_changed(index, QModelIndex())

    def _on_formula_bar_return(self):
        curr = self.table_view.currentIndex()
        if curr.isValid() and (self.table_model.flags(curr) & Qt.ItemIsEditable):
            new_text = self.txt_formula.text().strip()
            self.table_model.setData(curr, new_text, Qt.EditRole)

    def _toggle_price_override(self, enabled: bool):
        self.table_model.set_price_override_allowed(enabled)
        if enabled:
            self.btn_price_override.setText("🔓 Sửa đơn giá")
            self.lbl_status.setText("⚠️ Đã mở sửa đơn giá QĐ46. Kiểm tra lại trước khi xuất hồ sơ.")
        else:
            self.btn_price_override.setText("🔒 Đơn giá chuẩn")
            self.lbl_status.setText("🔒 Đã khóa lại đơn giá QĐ46 chuẩn.")

    # -------------------------------------------------------------------------
    # TOTAL LABELS & SYNC
    # -------------------------------------------------------------------------
    def _on_table_amount_changed(self, new_total: float):
        self._update_total_labels()
        self.sidebar.update_totals()
        self._mark_dirty()

    def _update_total_labels(self):
        tot = self.active_hh.total_amount
        self.lbl_grand_total.setText(f"GIÁ TRỊ BỒI THƯỜNG HỘ HIỆN TẠI: {format_currency(tot)}")
        words = num_to_words_vn(rounded_vnd(tot))
        self.lbl_total_words.setText(f"Số tiền bằng chữ: {words}")

    def _get_export_dicts(self):
        hh_dict = self._prepare_household_dict(self.active_hh)
        proj_dict = self.project.to_dict()
        return hh_dict, proj_dict, proj_dict

    # -------------------------------------------------------------------------
    # PROJECT SETTINGS & FILE OPS (OFFICE STYLE WORKFLOW)
    # -------------------------------------------------------------------------
    def _update_window_title(self):
        base = self.base_title
        if hasattr(self, 'central_stack') and self.central_stack.currentIndex() == 0:
            self.setWindowTitle(base)
            return

        proj_name = self.project.ten_du_an if (hasattr(self, 'project') and self.project and self.project.ten_du_an) else "Dự án mới"
        if getattr(self, 'current_project_file', None):
            fname = self.current_project_file.name
        else:
            fname = "Chưa lưu"

        dirty_flag = "* " if getattr(self, 'is_dirty', False) else ""
        self.setWindowTitle(f"{dirty_flag}[{fname}] — {proj_name} — {base}")

        if hasattr(self, 'lbl_active_file_badge'):
            if self.current_project_file:
                self.lbl_active_file_badge.setText(f"📁 {fname}")
                self.lbl_active_file_badge.setStyleSheet("""
                    QLabel {
                        background-color: #3B82F6;
                        color: #FFFFFF;
                        font-size: 11px;
                        font-weight: bold;
                        border-radius: 4px;
                        padding: 3px 8px;
                        border: none;
                    }
                """)
            else:
                self.lbl_active_file_badge.setText("📄 Dự án mới (Chưa lưu)")
                self.lbl_active_file_badge.setStyleSheet("""
                    QLabel {
                        background-color: #F59E0B;
                        color: #000000;
                        font-size: 11px;
                        font-weight: bold;
                        border-radius: 4px;
                        padding: 3px 8px;
                        border: none;
                    }
                """)

    def _check_save_if_dirty(self) -> bool:
        if not getattr(self, 'is_dirty', False):
            return True
        doc_name = self.current_project_file.name if self.current_project_file else (self.project.ten_du_an or "Dự án mới")
        reply = QMessageBox.question(
            self,
            "Lưu thay đổi hồ sơ",
            f"Hồ sơ '{doc_name}' có những thay đổi chưa được lưu.\n\nBạn có muốn lưu các thay đổi trước khi tiếp tục không?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save
        )
        if reply == QMessageBox.Save:
            return self._on_save_project_file()
        elif reply == QMessageBox.Discard:
            self.session_mgr._autosave_timer.stop()
            try:
                self.session_mgr.session_file.unlink(missing_ok=True)
            except OSError:
                QMessageBox.warning(self, "Không xóa được bản phục hồi", "Các thay đổi đã bỏ có thể còn trong tệp phục hồi riêng.")
                return False
            self.is_dirty = False
            return True
        else:  # Cancel
            return False

    def _activate_project(self, project: ProjectData, file_path: Optional[Path] = None, project_lock=None):
        resolved_path = Path(file_path).resolve() if file_path else None
        if resolved_path and project_lock is None:
            project_lock = self._lock_project_file(resolved_path)
        previous_lock = self._project_lock
        self.project = project
        self.current_project_file = resolved_path
        self.is_dirty = False

        if not self.project.households:
            hh = Household(
                id="hh_default_1",
                owner_name="Hộ dân số 1",
                owner_address="Tỉnh Hà Tĩnh",
                so_bbag=self.project.so_bbag_template,
                so_bbkd=self.project.so_bbkd_template,
                default_house_coefficient=self.project.he_so_nha_mac_dinh
            )
            self.project.households.append(hh)
            self.project.active_household_id = hh.id

        # Clean up legacy ADB/AFD placeholder templates
        for hh in self.project.households:
            hh.default_house_coefficient = self.project.he_so_nha_mac_dinh
            hh.renumber_section_iii()
            cur_bbag = str(hh.so_bbag or "").strip()
            if not cur_bbag or "ADB" in cur_bbag or "AFD" in cur_bbag:
                hh.so_bbag = self.project.so_bbag_template
            cur_bbkd = str(hh.so_bbkd or "").strip()
            if not cur_bbkd or "ADB" in cur_bbkd or "AFD" in cur_bbkd:
                hh.so_bbkd = self.project.so_bbkd_template

        # Update SessionManager
        self._project_lock = project_lock if resolved_path else None
        self.session_file = _recovery_path_for(resolved_path, self._unsaved_recovery_id)

        self.session_mgr.project = self.project
        self.session_mgr.session_file = self.session_file

        # Resolve active household
        self.active_hh = self._resolve_active_household()

        # Update Sidebar & Table
        self.sidebar.project = self.project
        self.sidebar.refresh_list()
        self.undo_stack.clear()
        self.table_model.set_household(self.active_hh)
        self._populate_meta_entries()
        self._update_total_labels()

        # Update Window title & badge
        self._update_window_title()

        # Switch to Workstation view
        self.central_stack.setCurrentIndex(1)
        if previous_lock is not None and previous_lock is not self._project_lock and previous_lock.isLocked():
            previous_lock.unlock()

    def _on_new_project_clicked(self):
        if not self._check_save_if_dirty():
            return
        dlg = NewProjectDialog(self)
        if dlg.exec():
            new_proj = dlg.get_project_data()
            self._activate_project(new_proj, file_path=None)
            self.is_dirty = False
            self._update_window_title()
            if hasattr(self, 'lbl_status'):
                self.lbl_status.setText("● Dự án mới đã sẵn sàng")
                self.lbl_status.setStyleSheet("color: #2563EB; font-size: 10px; font-weight: bold;")
            if hasattr(self, 'txt_owner'):
                self.txt_owner.setFocus()
                self.txt_owner.selectAll()

    def _on_load_project_file(self):
        if not self._check_save_if_dirty():
            return
        start_dir = str(self.current_project_file.parent if self.current_project_file else self.base_dir)
        filename, _ = QFileDialog.getOpenFileName(
            self, "Mở file Dự án Bồi thường",
            start_dir,
            "Hồ sơ Áp giá (*.apgia);;All Files (*)"
        )
        if filename:
            self._load_project_file_path(Path(filename))

    def _load_project_file_path(self, path: Union[str, Path]) -> bool:
        if not self._check_save_if_dirty():
            return False
        p = Path(path).resolve()
        if not p.exists():
            QMessageBox.warning(
                self, "File không tồn tại",
                f"File hồ sơ '{p.name}' không còn tồn tại trên máy tính.\nĐường dẫn: {p}\n\nĐã xóa khỏi danh sách gần đây."
            )
            remove_recent_file(p)
            if hasattr(self, 'start_screen'):
                self.start_screen.refresh_recent_list()
            return False
        acquired_lock = None
        try:
            acquired_lock = self._lock_project_file(p)
            proj = load_project_from_file(p)
            proj, recovered = self._choose_recovery(p, proj)
            self._activate_project(proj, file_path=p, project_lock=acquired_lock)
            if recovered:
                self.is_dirty = True
                self._update_window_title()
            add_recent_file(p, proj.ten_du_an)
            if hasattr(self, 'lbl_status'):
                self.lbl_status.setText(f"✓ Đã mở file {p.name}")
                self.lbl_status.setStyleSheet("color: #16A34A; font-size: 10px; font-weight: bold;")
            return True
        except Exception as e:
            if acquired_lock is not None and acquired_lock is not self._project_lock and acquired_lock.isLocked():
                acquired_lock.unlock()
            QMessageBox.critical(self, "Lỗi mở file", f"Không thể mở hồ sơ dự án:\n{e}")
            return False

    def _on_save_project_file(self) -> bool:
        if self.current_project_file:
            try:
                save_project_to_file(self.project, self.current_project_file, atomic=True)
                self.session_mgr._autosave_timer.stop()
                self.session_mgr.session_file.unlink(missing_ok=True)
                self.is_dirty = False
                self._update_window_title()
                add_recent_file(self.current_project_file, self.project.ten_du_an)
                self._on_session_save_completed(datetime.datetime.now().strftime("%H:%M:%S"))
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi lưu file", f"Không thể lưu dự án:\n{e}")
                return False
        else:
            return self._on_save_project_as()

    def _on_save_project_as(self) -> bool:
        suggested = self.project.ten_du_an or "Du_An_Boi_Thuong"
        safe = "".join(c for c in suggested if c.isalnum() or c in (' ', '_', '-')).strip()
        if not safe:
            safe = "Du_An_Boi_Thuong"
        start_dir = str(self.current_project_file.parent if self.current_project_file else self.base_dir)
        filename, _ = QFileDialog.getSaveFileName(
            self, "Lưu file Dự án Bồi thường (Save As)",
            os.path.join(start_dir, f"{safe}.apgia"),
            "Hồ sơ Áp giá (*.apgia);;All Files (*)"
        )
        if filename:
            p = Path(filename)
            if not p.suffix:
                p = p.with_suffix(".apgia")
            acquired_lock = None
            try:
                acquired_lock = self._lock_project_file(p.resolve())
                save_project_to_file(self.project, p, atomic=True)
                previous_lock = self._project_lock
                previous_recovery = self.session_mgr.session_file
                self.current_project_file = p
                self._project_lock = acquired_lock
                self.session_file = _recovery_path_for(p, self._unsaved_recovery_id)
                self.session_mgr.session_file = self.session_file
                self.session_mgr._autosave_timer.stop()
                previous_recovery.unlink(missing_ok=True)
                self.session_file.unlink(missing_ok=True)
                if previous_lock is not None and previous_lock is not self._project_lock and previous_lock.isLocked():
                    previous_lock.unlock()
                self.is_dirty = False
                self._update_window_title()
                add_recent_file(p, self.project.ten_du_an)
                self._on_session_save_completed(datetime.datetime.now().strftime("%H:%M:%S"))
                QMessageBox.information(self, "Thành công", f"Đã lưu hồ sơ dự án thành công vào:\n{p.name}")
                return True
            except Exception as e:
                if acquired_lock is not None and acquired_lock is not self._project_lock and acquired_lock.isLocked():
                    acquired_lock.unlock()
                QMessageBox.critical(self, "Lỗi lưu file", f"Không thể lưu dự án:\n{e}")
                return False
        return False

    def _on_close_project_clicked(self):
        if not self._check_save_if_dirty():
            return
        self.session_mgr._autosave_timer.stop()
        self._release_project_lock()
        self.central_stack.setCurrentIndex(0)
        self.current_project_file = None
        self.is_dirty = False
        self._update_window_title()
        self.start_screen.refresh_recent_list()

    def _on_start_screen_auto_price(self):
        if not self._check_save_if_dirty():
            return
        new_proj = ProjectData()
        hh = Household(
            id="hh_1",
            owner_name="Hộ dân số 1",
            owner_address="Tỉnh Hà Tĩnh",
            so_bbag=new_proj.so_bbag_template,
            so_bbkd=new_proj.so_bbkd_template
        )
        new_proj.households.append(hh)
        self._activate_project(new_proj, file_path=None)
        self._open_scan_bbkd_dialog()

    def _on_settings_clicked(self):
        dlg = SettingsDialog(self.project, parent=self)
        if dlg.exec():
            self._mark_dirty()
            self._update_window_title()
            self.table_model.beginResetModel()
            self.table_model._rebuild_row_mapping()
            self.table_model.endResetModel()
            self._update_total_labels()
            self.sidebar.update_totals()

    def _open_user_guide(self):
        candidates = [
            self.base_dir / "HUONG_DAN_SU_DUNG_AP_GIA_QD46.pdf",
            self.base_dir.parent / "HUONG_DAN_SU_DUNG_AP_GIA_QD46.pdf",
            self.base_dir / "HUONG_DAN_SU_DUNG.html",
            self.base_dir / "HUONG_DAN_SU_DUNG.txt",
        ]
        target = None
        for p in candidates:
            if p.exists():
                target = p
                break
        if target:
            try:
                os.startfile(str(target.resolve()))
            except Exception as e:
                QMessageBox.information(self, "Hướng dẫn sử dụng", f"File hướng dẫn được lưu tại:\n{target}")
        else:
            QMessageBox.warning(self, "Thông báo", "Chưa tìm thấy file hướng dẫn sử dụng.")


    # -------------------------------------------------------------------------
    # EXPORT EXCEL & WORD & PREVIEW
    # -------------------------------------------------------------------------
    def _prepare_household_dict(self, hh: Household) -> dict:
        hh.renumber_section_iii()
        items = []
        has_nm_ii = hh.is_ngoai_moc_active("II")
        has_nm_iii = hh.is_ngoai_moc_active("III")

        active_secs = hh.get_active_sections()
        block_sec_order = []
        for s in active_secs:
            if s == "II" and has_nm_ii:
                continue
            if s == "III" and has_nm_iii:
                continue
            block_sec_order.append(s)

        items_by_sec = {s: [] for s in block_sec_order}
        for b in hh.blocks:
            sec = str(b.section)
            if is_sec_i(sec):
                target_sec = "I"
            elif is_sec_ii(sec):
                if not has_nm_ii:
                    target_sec = "II"
                else:
                    target_sec = "II.a" if sec in ("II", "II.a") else sec
                    if target_sec not in items_by_sec:
                        target_sec = "II.a"
            elif is_sec_iii(sec):
                if not has_nm_iii:
                    target_sec = "III"
                else:
                    target_sec = "III.a" if sec in ("III", "III.a") else sec
                    if target_sec not in items_by_sec:
                        target_sec = "III.a"
            else:
                target_sec = "II" if not has_nm_ii else "II.a"

            if target_sec in items_by_sec:
                items_by_sec[target_sec].append(b)

        sections = [(s, hh.get_section_name(s)) for s in block_sec_order]

        total_main_idx = 0
        for s_code, cat_name in sections:
            m_sec_idx = 0
            for block in items_by_sec[s_code]:
                total_main_idx += 1
                m_sec_idx += 1
                if is_sec_iii(s_code):
                    block_stt = str(m_sec_idx)
                    block.stt = block_stt
                else:
                    block_stt = str(block.stt).strip() if (block.stt is not None and str(block.stt).strip() not in ("", "0")) else str(total_main_idx)
                m_price = block.net_unit_price if (is_sec_ii(s_code) and block.adjustments and not block.is_composite_parent) else block.price
                m_price_expr = block.price_expr if block.price_expr else ("" if (is_sec_ii(s_code) and block.adjustments and not block.is_composite_parent) else block.price_expr)
                def_hs = hh.default_house_coefficient if is_sec_ii(s_code) else 1.0
                b_hs = block.he_so if (block.he_so is not None and str(block.he_so).strip() not in ("", "None")) else def_hs
                b_hs_expr = block.he_so_expr or (format_expression_number(b_hs) if (is_sec_ii(s_code) and b_hs != 1.0) else "")
                items.append({
                    "stt": block_stt,
                    "name": block.name,
                    "code": block.code,
                    "unit": block.unit,
                    "qty": block.qty,
                    "qty_expr": block.qty_expr,
                    "price": m_price,
                    "price_expr": m_price_expr,
                    "base_price": block.base_price if block.base_price is not None else block.price,
                    "he_so": b_hs,
                    "he_so_expr": b_hs_expr,
                    "notes": block.notes,
                    "note": block.notes,
                    "category": cat_name,
                    "section": s_code,
                    "type": "Mục chính",
                    "is_composite_parent": block.is_composite_parent,
                    "is_composite_tree_parent": block.is_composite_tree_parent,
                    "amount_vnd": int(block.direct_amount),
                    "included_in_total": not block.is_composite_parent
                })
                adj_idx = 0
                is_comp = block.is_composite_parent
                for adj in block.adjustments:
                    adj_idx += 1
                    adj_stt = f"{block_stt}.{adj_idx}" if (is_sec_i(s_code) or is_sec_ii(s_code)) else ""
                    adj_raw = adj.name.lstrip("↳").strip()
                    adj_name = adj_raw if adj_raw.startswith(("- ", "– ", "— ")) else f"- {adj_raw}"
                    a_hs = adj.he_so if (adj.he_so is not None and str(adj.he_so).strip() not in ("", "None")) else (b_hs if is_sec_ii(s_code) else 1.0)
                    a_hs_expr = adj.he_so_expr or (format_expression_number(a_hs) if (is_sec_ii(s_code) and a_hs != 1.0) else "")
                    items.append({
                        "stt": adj_stt,
                        "name": adj_name,
                        "code": adj.code,
                        "unit": adj.unit,
                        "qty": adj.qty,
                        "qty_expr": adj.qty_expr,
                        "price": adj.price,
                        "price_expr": adj.price_expr,
                        "he_so": a_hs,
                        "he_so_expr": a_hs_expr,
                        "parent_he_so": b_hs,
                        "parent_price": block.base_price if block.base_price is not None else block.price,
                        "notes": adj.notes,
                        "note": adj.notes,
                        "category": cat_name,
                        "section": s_code,
                        "type": adj.item_type or "Điều chỉnh",
                        "is_composite_child": is_comp,
                        "is_htdd_child": is_comp,
                        "amount_vnd": int(adj.amount),
                        "included_in_total": is_comp or not is_sec_ii(s_code)
                    })

        so_bbkd = (hh.so_bbkd or "").strip()
        if not so_bbkd or so_bbkd.startswith("...") or "ADB" in so_bbkd or "AFD" in so_bbkd:
            so_bbkd = self.project.so_bbkd_template

        so_bbag = (hh.so_bbag or "").strip()
        if not so_bbag or so_bbag.startswith("...") or "ADB" in so_bbag or "AFD" in so_bbag:
            so_bbag = self.project.so_bbag_template

        return {
            "id": hh.id,
            "owner_name": hh.owner_name or "Hộ gia đình",
            "owner_cccd": hh.owner_cccd or "",
            "owner_cccd_issue_date": hh.owner_cccd_issue_date or "",
            "owner_address": hh.owner_address or "Hà Tĩnh",
            "land_plot": hh.land_plot or "",
            "owner_phone": hh.owner_phone or "",
            "so_bbkd": so_bbkd,
            "bbkd_info": so_bbkd,
            "so_bbag": so_bbag,
            "bbag_num": so_bbag,
            "bbag_info": so_bbag,
            "calc_date": hh.calc_date or "",
            "notes": hh.notes or "",
            "items": items,
            "total_amount": hh.total_amount,
            "has_ngoai_moc": (has_nm_ii or has_nm_iii),
            "active_ngoai_moc_sections": hh.get_active_ngoai_moc_sections(),
            "section_coefficients": hh.section_coefficients,
            "section_names": hh.section_names
        }

    def _prepare_project_dict(self) -> dict:
        p = self.project
        return {
            "project_name": p.ten_du_an,
            "ten_du_an": p.ten_du_an,
            "co_quan_cap_tren": p.co_quan_cap_tren,
            "don_vi_lap": p.don_vi_lap,
            "so_bbag_template": p.so_bbag_template,
            "so_bbkd_template": p.so_bbkd_template,
            "council_name": p.council_name,
            "he_so_nha_mac_dinh": p.he_so_nha_mac_dinh,
            "footer_mode": p.footer_mode,
            "citations": p.can_cu_phap_ly,
            "can_cu_phap_ly": p.can_cu_phap_ly,
            "legal_citations": p.can_cu_phap_ly,
            "members": p.members,
            "lanh_dao_phong": p.lanh_dao_phong,
            "giam_doc": p.giam_doc
        }

    def _on_preview_clicked(self):
        dlg = PreviewDialog(self.project, self.active_hh, parent=self)
        dlg.exec()

    def _on_export_single_excel(self):
        default_name = f"Bang_Ap_Gia_{self.active_hh.owner_name or 'Ho_Dan'}.xlsx"
        filepath, _ = QFileDialog.getSaveFileName(self, "Xuất Bảng Tính Excel Hộ Dân", default_name, "Excel Files (*.xlsx)")
        if not filepath:
            return

        self.lbl_status.setText("⏳ Đang xuất dữ liệu sang Excel...")
        p_dict = self._prepare_project_dict()
        hh_dict = self._prepare_household_dict(self.active_hh)

        def _task():
            return export_excel.create_compensation_excel(hh_dict, output_path=filepath, project_info=p_dict)

        def _done(res):
            self.lbl_status.setText("⚡ Sẵn sàng. Xuất Excel thành công!")
            reply = QMessageBox.question(
                self, "Xuất thành công",
                f"Đã xuất file Excel thành công:\n{filepath}\n\nBạn có muốn mở file ngay không?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                os.startfile(filepath)

        def _err(e):
            self.lbl_status.setText("❌ Xuất Excel thất bại!")
            QMessageBox.critical(self, "Lỗi xuất Excel", f"Không thể xuất file Excel:\n{e}")

        run_export_task(_task, _done, _err)

    def _on_export_project_excel(self):
        default_name = f"Bang_Tong_Hop_Boi_Thuong_{self.project.ten_du_an or 'Du_An'}.xlsx"
        filepath, _ = QFileDialog.getSaveFileName(self, "Xuất Toàn Bộ Dự Án (Nhiều Sheet)", default_name, "Excel Files (*.xlsx)")
        if not filepath:
            return

        self.lbl_status.setText("⏳ Đang xuất toàn bộ dự án sang Excel (Nhiều Sheet)...")
        p_dict = self._prepare_project_dict()
        proj_data = {
            "project_info": p_dict,
            "households": [self._prepare_household_dict(h) for h in self.project.households]
        }

        def _task():
            return export_excel.create_project_multi_sheet_excel(proj_data, output_path=filepath)

        def _done(res):
            self.lbl_status.setText("⚡ Sẵn sàng. Xuất toàn bộ dự án thành công!")
            reply = QMessageBox.question(
                self, "Xuất thành công",
                f"Đã xuất toàn bộ dự án sang Excel thành công:\n{filepath}\n\nBạn có muốn mở file ngay không?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                os.startfile(filepath)

        def _err(e):
            self.lbl_status.setText("❌ Xuất toàn dự án thất bại!")
            QMessageBox.critical(self, "Lỗi xuất Excel", f"Không thể xuất toàn dự án:\n{e}")

        run_export_task(_task, _done, _err)

    def _on_export_single_word(self):
        default_name = f"Bien_Ban_Ap_Gia_{self.active_hh.owner_name or 'Ho_Dan'}.docx"
        filepath, _ = QFileDialog.getSaveFileName(self, "Xuất Biên Bản Word Hộ Dân", default_name, "Word Documents (*.docx)")
        if not filepath:
            return

        self.lbl_status.setText("⏳ Đang xuất biên bản sang Word...")
        p_dict = self._prepare_project_dict()
        hh_dict = self._prepare_household_dict(self.active_hh)

        def _task():
            return export_word.create_compensation_word(hh_dict, output_path=filepath, project_info=p_dict)

        def _done(res):
            self.lbl_status.setText("⚡ Sẵn sàng. Xuất Word thành công!")
            reply = QMessageBox.question(
                self, "Xuất thành công",
                f"Đã xuất biên bản Word thành công:\n{filepath}\n\nBạn có muốn mở file ngay không?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                os.startfile(filepath)

        def _err(e):
            self.lbl_status.setText("❌ Xuất Word thất bại!")
            QMessageBox.critical(self, "Lỗi xuất Word", f"Không thể xuất biên bản Word:\n{e}")

        run_export_task(_task, _done, _err)


    # -------------------------------------------------------------------------
    # STYLING (QSS)
    # -------------------------------------------------------------------------
    def _apply_theme(self):
        qss = """
        QMainWindow {
            background-color: #F8FAFC;
        }
        QWidget#CentralWidget {
            background-color: #F8FAFC;
        }
        QWidget {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            color: #1E293B;
        }
        QFrame#TopTitleBar {
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1E3A8A, stop:1 #1E40AF);
            border-radius: 4px;
        }
        QTableView {
            background-color: #FFFFFF;
            border: 1px solid #CBD5E1;
            gridline-color: #E2E8F0;
        }
        QHeaderView::section {
            background-color: #F1F5F9;
            color: #1E293B;
            padding: 6px;
            border: 1px solid #CBD5E1;
            font-weight: bold;
        }
        QLineEdit {
            background-color: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 4px;
            padding: 4px 8px;
            font-size: 12px;
            color: #1E293B;
        }
        QLineEdit:focus {
            border-color: #2563EB;
        }
        QPushButton {
            background-color: #F1F5F9;
            border: 1px solid #CBD5E1;
            border-radius: 4px;
            padding: 5px 12px;
            font-weight: 500;
            color: #1E293B;
        }
        QPushButton:hover {
            background-color: #E2E8F0;
        }
        QToolTip {
            background-color: #1E293B;
            color: #F8FAFC;
            border: 1px solid #475569;
            border-radius: 4px;
            padding: 6px 10px;
            font-size: 11px;
            font-weight: 500;
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
        }
        """
        app = QApplication.instance()
        if app:
            palette = app.palette()
            palette.setColor(QPalette.ToolTipBase, QColor("#1E293B"))
            palette.setColor(QPalette.ToolTipText, QColor("#F8FAFC"))
            app.setPalette(palette)
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
