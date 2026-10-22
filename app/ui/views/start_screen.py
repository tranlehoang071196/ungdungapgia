"""
Office-style Start / Blank Screen for Compensation Appraisal System.
Displays quick actions (Dự án mới, Mở file đã lưu) and Recent Projects list.
"""
import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QCursor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QScrollArea, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QSizePolicy
)

from persistence.config_manager import (
    get_recent_files, remove_recent_file, clear_recent_files
)

class ActionCard(QFrame):
    clicked = Signal()

    def __init__(self, icon_text: str, title: str, subtitle: str,
                 badge_text: str = "", accent_color: str = "#2563EB",
                 bg_accent: str = "#EFF6FF", parent=None):
        super().__init__(parent)
        self.accent_color = accent_color
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFixedHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1.5px solid #E2E8F0;
                border-radius: 10px;
            }}
            QFrame:hover {{
                background-color: {bg_accent};
                border: 1.5px solid {accent_color};
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(14)

        # Icon box
        lbl_icon = QLabel(icon_text)
        lbl_icon.setStyleSheet(f"""
            QLabel {{
                font-size: 32px;
                background-color: {bg_accent};
                border-radius: 8px;
                padding: 6px;
            }}
        """)
        lbl_icon.setAlignment(Qt.AlignCenter)
        lbl_icon.setFixedSize(54, 54)
        layout.addWidget(lbl_icon)

        # Text
        v_text = QVBoxLayout()
        v_text.setSpacing(4)
        v_text.setAlignment(Qt.AlignVCenter)

        h_title = QHBoxLayout()
        h_title.setSpacing(8)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet(f"""
            font-size: 14px;
            font-weight: bold;
            color: #0F172A;
            background: transparent;
            border: none;
        """)
        h_title.addWidget(lbl_title)

        if badge_text:
            lbl_badge = QLabel(badge_text)
            lbl_badge.setStyleSheet(f"""
                background-color: #E2E8F0;
                color: #475569;
                font-size: 10px;
                font-weight: bold;
                border-radius: 4px;
                padding: 2px 6px;
                border: none;
            """)
            h_title.addWidget(lbl_badge)
        h_title.addStretch()
        v_text.addLayout(h_title)

        lbl_sub = QLabel(subtitle)
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet("""
            font-size: 11px;
            color: #64748B;
            background: transparent;
            border: none;
        """)
        v_text.addWidget(lbl_sub)
        layout.addLayout(v_text, 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class StartScreen(QWidget):
    newProjectRequested = Signal()
    openProjectRequested = Signal()
    openRecentRequested = Signal(str)
    autoPriceRequested = Signal()
    openSettingsRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StartScreen")
        self._init_ui()

    def _init_ui(self):
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---------------------------------------------------------------------
        # 1. LEFT SIDEBAR PANEL (Office Dark Navy / Slate)
        # ---------------------------------------------------------------------
        sidebar = QFrame()
        sidebar.setFixedWidth(260)
        sidebar.setStyleSheet("""
            QFrame {
                background-color: #0F172A;
                border-right: 1px solid #1E293B;
            }
        """)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(18, 24, 18, 20)
        sb_layout.setSpacing(12)

        # Branding
        lbl_logo = QLabel("🏛️")
        lbl_logo.setStyleSheet("font-size: 38px; background: transparent; border: none;")
        sb_layout.addWidget(lbl_logo)

        lbl_app_name = QLabel("ÁP GIÁ BỒI THƯỜNG")
        lbl_app_name.setStyleSheet("""
            font-size: 16px;
            font-weight: bold;
            color: #FFFFFF;
            background: transparent;
            border: none;
            letter-spacing: 0.5px;
        """)
        sb_layout.addWidget(lbl_app_name)

        lbl_tag = QLabel("QĐ 46/2025/QĐ-UBND HÀ TĨNH")
        lbl_tag.setStyleSheet("""
            font-size: 10px;
            font-weight: bold;
            color: #38BDF8;
            background: transparent;
            border: none;
        """)
        sb_layout.addWidget(lbl_tag)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("background-color: #334155; max-height: 1px; margin-top: 8px; margin-bottom: 8px;")
        sb_layout.addWidget(sep)

        # Navigation buttons
        def create_nav_btn(text: str, is_active: bool = False):
            btn = QPushButton(text)
            btn.setFixedHeight(40)
            btn.setCursor(QCursor(Qt.PointingHandCursor))
            if is_active:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #1E293B;
                        color: #38BDF8;
                        border-left: 3px solid #38BDF8;
                        border-radius: 4px;
                        text-align: left;
                        padding-left: 14px;
                        font-weight: bold;
                        font-size: 13px;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #94A3B8;
                        border: none;
                        border-radius: 4px;
                        text-align: left;
                        padding-left: 14px;
                        font-size: 13px;
                    }
                    QPushButton:hover {
                        background-color: #1E293B;
                        color: #FFFFFF;
                    }
                """)
            return btn

        btn_home = create_nav_btn("🏠  Trang chủ", is_active=True)
        sb_layout.addWidget(btn_home)

        btn_nav_new = create_nav_btn("📄  Dự án mới")
        btn_nav_new.clicked.connect(self.newProjectRequested.emit)
        sb_layout.addWidget(btn_nav_new)

        btn_nav_open = create_nav_btn("📂  Mở file dự án")
        btn_nav_open.clicked.connect(self.openProjectRequested.emit)
        sb_layout.addWidget(btn_nav_open)

        btn_nav_settings = create_nav_btn("⚙️  Cài đặt mẫu & Căn cứ")
        btn_nav_settings.clicked.connect(self.openSettingsRequested.emit)
        sb_layout.addWidget(btn_nav_settings)

        sb_layout.addStretch()

        # Bottom info
        lbl_version = QLabel("Phiên bản chuẩn hóa 2026\nHệ thống hỗ trợ đền bù GPMB")
        lbl_version.setStyleSheet("""
            font-size: 10px;
            color: #64748B;
            background: transparent;
            border: none;
            line-height: 14px;
        """)
        sb_layout.addWidget(lbl_version)

        root_layout.addWidget(sidebar)

        # ---------------------------------------------------------------------
        # 2. MAIN RIGHT CONTENT AREA (Office Clean Slate #F8FAFC)
        # ---------------------------------------------------------------------
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)
        scroll_area.setStyleSheet("background-color: #F8FAFC;")

        main_content = QWidget()
        main_content.setStyleSheet("background-color: #F8FAFC;")
        m_layout = QVBoxLayout(main_content)
        m_layout.setContentsMargins(36, 30, 36, 30)
        m_layout.setSpacing(22)

        # Header Title
        v_hero = QVBoxLayout()
        v_hero.setSpacing(4)
        lbl_welcome = QLabel("Chào mừng bạn đến với Hệ Thống Áp Giá Bồi Thường GPMB")
        lbl_welcome.setStyleSheet("font-size: 20px; font-weight: bold; color: #0F172A;")
        v_hero.addWidget(lbl_welcome)

        lbl_welcome_sub = QLabel("Mở một hồ sơ dự án đã lưu (*.apgia) để tiếp tục làm việc, hoặc tạo một Dự án mới")
        lbl_welcome_sub.setStyleSheet("font-size: 13px; color: #64748B;")
        v_hero.addWidget(lbl_welcome_sub)
        m_layout.addLayout(v_hero)

        # Section: Bắt đầu làm việc (Quick Actions Cards)
        lbl_sec_start = QLabel("BẮT ĐẦU CÔNG VIỆC")
        lbl_sec_start.setStyleSheet("font-size: 11px; font-weight: bold; color: #94A3B8; letter-spacing: 0.5px;")
        m_layout.addWidget(lbl_sec_start)

        h_cards = QHBoxLayout()
        h_cards.setSpacing(16)

        # Card 1: DỰ ÁN MỚI
        self.card_new = ActionCard(
            icon_text="📄",
            title="Tạo Dự án mới",
            subtitle="Khởi tạo hồ sơ bồi thường mới hoàn toàn trống để bắt đầu nhập liệu",
            badge_text="Ctrl+N",
            accent_color="#2563EB",
            bg_accent="#EFF6FF"
        )
        self.card_new.clicked.connect(self.newProjectRequested.emit)
        h_cards.addWidget(self.card_new)

        # Card 2: MỞ FILE ĐÃ LƯU
        self.card_open = ActionCard(
            icon_text="📂",
            title="Mở file đã lưu",
            subtitle="Duyệt tìm file hồ sơ (*.apgia) đã lưu trên máy tính để tiếp tục làm việc",
            badge_text="Ctrl+O",
            accent_color="#059669",
            bg_accent="#ECFDF5"
        )
        self.card_open.clicked.connect(self.openProjectRequested.emit)
        h_cards.addWidget(self.card_open)

        # Card 3: TỰ ĐỘNG ÁP GIÁ
        self.card_auto = ActionCard(
            icon_text="⚡",
            title="Bóc tách BBKĐ tự động",
            subtitle="Scan hoặc nhập nội dung BBKĐ để hệ thống tự động bóc tách và áp giá",
            badge_text="AI OCR",
            accent_color="#D97706",
            bg_accent="#FFFBEB"
        )
        self.card_auto.clicked.connect(self.autoPriceRequested.emit)
        h_cards.addWidget(self.card_auto)

        m_layout.addLayout(h_cards)

        # Section: HỒ SƠ DỰ ÁN GẦN ĐÂY (Recent Projects)
        h_recent_head = QHBoxLayout()
        h_recent_head.setSpacing(10)

        lbl_sec_recent = QLabel("🕒 HỒ SƠ DỰ ÁN GẦN ĐÂY (RECENT PROJECTS)")
        lbl_sec_recent.setStyleSheet("font-size: 11px; font-weight: bold; color: #94A3B8; letter-spacing: 0.5px;")
        h_recent_head.addWidget(lbl_sec_recent)
        h_recent_head.addStretch()

        btn_browse_more = QPushButton("📂 Duyệt tìm file khác...")
        btn_browse_more.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #2563EB;
                border: none;
                font-size: 12px;
                font-weight: bold;
                text-decoration: underline;
            }
            QPushButton:hover {
                color: #1D4ED8;
            }
        """)
        btn_browse_more.setCursor(QCursor(Qt.PointingHandCursor))
        btn_browse_more.clicked.connect(self.openProjectRequested.emit)
        h_recent_head.addWidget(btn_browse_more)

        btn_clear_recent = QPushButton("Xóa danh sách")
        btn_clear_recent.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #94A3B8;
                border: none;
                font-size: 11px;
            }
            QPushButton:hover {
                color: #DC2626;
            }
        """)
        btn_clear_recent.setCursor(QCursor(Qt.PointingHandCursor))
        btn_clear_recent.clicked.connect(self._on_clear_recent)
        h_recent_head.addWidget(btn_clear_recent)

        m_layout.addLayout(h_recent_head)

        # Recent Files List Container
        self.recent_container = QVBoxLayout()
        self.recent_container.setSpacing(6)
        m_layout.addLayout(self.recent_container)

        m_layout.addStretch()
        scroll_area.setWidget(main_content)
        root_layout.addWidget(scroll_area, 1)

        # Populate recent projects
        self.refresh_recent_list()

    def refresh_recent_list(self):
        """Clears and re-populates recent project items."""
        # Clear existing
        while self.recent_container.count():
            item = self.recent_container.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        recent_files = get_recent_files()

        # Seed default autosave session if list is empty and file exists
        if not recent_files:
            app_dir = Path(__file__).resolve().parent.parent.parent
            autosave_p = app_dir / "autosave_session.apgia"
            if autosave_p.exists():
                from persistence.config_manager import add_recent_file
                add_recent_file(autosave_p, "Bản lưu tự động trước đó (autosave_session.apgia)")
                recent_files = get_recent_files()

        if not recent_files:
            # Empty state widget
            empty_frame = QFrame()
            empty_frame.setStyleSheet("""
                QFrame {
                    background-color: #FFFFFF;
                    border: 1px dashed #CBD5E1;
                    border-radius: 8px;
                    padding: 24px;
                }
            """)
            e_layout = QVBoxLayout(empty_frame)
            e_layout.setAlignment(Qt.AlignCenter)
            e_layout.setSpacing(8)

            lbl_e_icon = QLabel("📁")
            lbl_e_icon.setStyleSheet("font-size: 32px; background: transparent;")
            lbl_e_icon.setAlignment(Qt.AlignCenter)
            e_layout.addWidget(lbl_e_icon)

            lbl_e_text = QLabel("Chưa có dự án nào được mở gần đây")
            lbl_e_text.setStyleSheet("font-size: 13px; font-weight: bold; color: #475569; background: transparent;")
            lbl_e_text.setAlignment(Qt.AlignCenter)
            e_layout.addWidget(lbl_e_text)

            lbl_e_sub = QLabel("Hãy bấm 'Tạo Dự án mới' hoặc 'Mở file đã lưu' ở trên để bắt đầu làm việc.")
            lbl_e_sub.setStyleSheet("font-size: 12px; color: #94A3B8; background: transparent;")
            lbl_e_sub.setAlignment(Qt.AlignCenter)
            e_layout.addWidget(lbl_e_sub)

            self.recent_container.addWidget(empty_frame)
            return

        # Render list of recent files
        for item in recent_files:
            file_path = item.get("path", "")
            file_name = item.get("name", Path(file_path).name if file_path else "")
            project_name = item.get("project_name", file_name)
            last_opened = item.get("last_opened", "")
            size_str = item.get("size", "")

            row_frame = QFrame()
            row_frame.setCursor(QCursor(Qt.PointingHandCursor))
            row_frame.setStyleSheet("""
                QFrame {
                    background-color: #FFFFFF;
                    border: 1px solid #E2E8F0;
                    border-radius: 6px;
                }
                QFrame:hover {
                    background-color: #F1F5F9;
                    border-color: #94A3B8;
                }
            """)
            r_layout = QHBoxLayout(row_frame)
            r_layout.setContentsMargins(14, 10, 14, 10)
            r_layout.setSpacing(12)

            lbl_f_icon = QLabel("📄")
            lbl_f_icon.setStyleSheet("font-size: 22px; background: transparent; border: none;")
            r_layout.addWidget(lbl_f_icon)

            v_info = QVBoxLayout()
            v_info.setSpacing(2)
            lbl_p_name = QLabel(f"<b>{project_name}</b>")
            lbl_p_name.setStyleSheet("font-size: 13px; color: #0F172A; background: transparent; border: none;")
            v_info.addWidget(lbl_p_name)

            lbl_f_path = QLabel(file_path)
            lbl_f_path.setStyleSheet("font-size: 11px; color: #64748B; background: transparent; border: none;")
            v_info.addWidget(lbl_f_path)
            r_layout.addLayout(v_info, 1)

            if last_opened:
                lbl_time = QLabel(f"Mở lần cuối: {last_opened}")
                lbl_time.setStyleSheet("font-size: 11px; color: #94A3B8; background: transparent; border: none;")
                r_layout.addWidget(lbl_time)

            if size_str:
                lbl_size = QLabel(size_str)
                lbl_size.setStyleSheet("font-size: 10px; color: #94A3B8; background: #F1F5F9; padding: 2px 6px; border-radius: 4px;")
                r_layout.addWidget(lbl_size)

            btn_open_item = QPushButton("Mở")
            btn_open_item.setFixedHeight(28)
            btn_open_item.setStyleSheet("""
                QPushButton {
                    background-color: #2563EB;
                    color: #FFFFFF;
                    border: none;
                    border-radius: 4px;
                    padding: 0 12px;
                    font-size: 11px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #1D4ED8;
                }
            """)
            btn_open_item.clicked.connect(lambda checked=False, p=file_path: self._on_item_clicked(p))
            r_layout.addWidget(btn_open_item)

            btn_remove = QPushButton("✕")
            btn_remove.setFixedSize(26, 26)
            btn_remove.setToolTip("Xóa khỏi danh sách gần đây")
            btn_remove.setStyleSheet("""
                QPushButton {
                    background: transparent;
                    color: #94A3B8;
                    border: none;
                    border-radius: 4px;
                    font-size: 11px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #FEE2E2;
                    color: #DC2626;
                }
            """)
            btn_remove.clicked.connect(lambda checked=False, p=file_path: self._on_remove_item(p))
            r_layout.addWidget(btn_remove)

            # Clicking on the frame itself opens the file
            row_frame.mousePressEvent = lambda e, p=file_path: self._on_item_clicked(p)

            self.recent_container.addWidget(row_frame)

    def _on_item_clicked(self, path_str: str):
        p = Path(path_str)
        if not p.exists():
            QMessageBox.warning(
                self, "File không tồn tại",
                f"File hồ sơ '{p.name}' không còn tồn tại trên máy tính.\nĐường dẫn: {path_str}\n\nĐã xóa khỏi danh sách gần đây."
            )
            remove_recent_file(path_str)
            self.refresh_recent_list()
            return
        self.openRecentRequested.emit(path_str)

    def _on_remove_item(self, path_str: str):
        remove_recent_file(path_str)
        self.refresh_recent_list()

    def _on_clear_recent(self):
        clear_recent_files()
        self.refresh_recent_list()
