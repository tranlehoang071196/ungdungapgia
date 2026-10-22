"""
HouseholdSidebar widget for PySide6 matching the exact CustomTkinter aesthetic.
Displays the scrollable list of household cards on the left, with duplicate/delete actions,
active household highlighting (#DBEAFE with #2563EB border), and project grand total.
"""
from typing import Optional
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QSizePolicy
)
from PySide6.QtGui import QPainter, QFontMetrics
from core.models import ProjectData, Household
from core.calculator import format_currency

class ElidedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)

    def setText(self, text):
        self._full_text = text
        self.update()

    def text(self):
        return self._full_text

    def minimumSizeHint(self):
        fm = self.fontMetrics()
        return QSize(20, fm.height())

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(50, fm.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        metrics = self.fontMetrics()
        elided = metrics.elidedText(self._full_text, Qt.ElideRight, max(0, self.width()))
        painter.drawText(self.rect(), int(self.alignment() | Qt.AlignVCenter), elided)

class HouseholdCard(QFrame):
    clicked = Signal(str)
    duplicateRequested = Signal(str)
    deleteRequested = Signal(str)

    def __init__(self, household: Household, index: int, is_active: bool = False, parent=None):
        super().__init__(parent)
        self.household = household
        self.hh_id = household.id
        self.index = index
        self.is_active = is_active
        self._init_ui()
        self.set_active(is_active)

    def _init_ui(self):
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(48)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 5, 6, 5)
        layout.setSpacing(2)

        # Row 1: Name full width (No address, clean and prominent)
        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(0)

        name_str = f"{self.index}. {self.household.owner_name or 'Chưa nhập tên'}"
        self.lbl_name = ElidedLabel(name_str)
        self.lbl_name.setStyleSheet("font-size: 12px; font-weight: bold; color: #0F172A; border: none; background: transparent;")
        r1.addWidget(self.lbl_name, 1)

        layout.addLayout(r1)
        self.setToolTip(name_str)

        # Row 2: Total Amount (left) + Action Buttons (right)
        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(4)

        self.lbl_total = QLabel(format_currency(self.household.total_amount))
        self.lbl_total.setStyleSheet("font-size: 12px; font-weight: bold; color: #16A34A; border: none; background: transparent;")
        r2.addWidget(self.lbl_total)
        r2.addStretch(1)

        self.btn_dup = QPushButton("📋")
        self.btn_dup.setToolTip("Sao chép hộ này")
        self.btn_dup.setFixedSize(22, 20)
        self.btn_dup.setStyleSheet("""
            QPushButton {
                background-color: #E2E8F0;
                color: #0F172A;
                border: none;
                border-radius: 3px;
                font-size: 10px;
                padding: 0;
            }
            QPushButton:hover {
                background-color: #CBD5E1;
            }
        """)
        self.btn_dup.clicked.connect(lambda: self.duplicateRequested.emit(self.hh_id))
        r2.addWidget(self.btn_dup)

        self.btn_del = QPushButton("✕")
        self.btn_del.setToolTip("Xóa hộ này")
        self.btn_del.setFixedSize(22, 20)
        self.btn_del.setStyleSheet("""
            QPushButton {
                background-color: #FEE2E2;
                color: #DC2626;
                border: none;
                border-radius: 3px;
                font-size: 10px;
                font-weight: bold;
                padding: 0;
            }
            QPushButton:hover {
                background-color: #EF4444;
                color: #FFFFFF;
            }
        """)
        self.btn_del.clicked.connect(lambda: self.deleteRequested.emit(self.hh_id))
        r2.addWidget(self.btn_del)

        layout.addLayout(r2)

    def set_active(self, is_active: bool):
        self.is_active = is_active
        if is_active:
            self.setStyleSheet("""
                HouseholdCard {
                    background-color: #DBEAFE;
                    border: 2px solid #2563EB;
                    border-radius: 6px;
                }
            """)
        else:
            self.setStyleSheet("""
                HouseholdCard {
                    background-color: #FFFFFF;
                    border: 1px solid #E2E8F0;
                    border-radius: 6px;
                }
                HouseholdCard:hover {
                    background-color: #F8FAFC;
                    border-color: #CBD5E1;
                }
            """)

    def update_data(self):
        name_str = f"{self.index}. {self.household.owner_name or 'Chưa nhập tên'}"
        self.lbl_name.setText(name_str)
        self.setToolTip(name_str)
        self.lbl_total.setText(format_currency(self.household.total_amount))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.hh_id)
        super().mousePressEvent(event)


class HouseholdSidebar(QWidget):
    householdSelected = Signal(str)
    householdAdded = Signal()
    householdDuplicated = Signal(str)
    householdDeleted = Signal(str)
    exportProjectRequested = Signal()

    def __init__(self, project: ProjectData, parent=None):
        super().__init__(parent)
        self.project = project
        self.cards = {}
        self._init_ui()
        self.refresh_list()

    def _init_ui(self):
        self.setMinimumWidth(280)
        self.setMaximumWidth(500)
        self.resize(320, self.height())
        self.setStyleSheet("background-color: #F8FAFC;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 1. Top Header (Height 52px, Background #E2E8F0)
        hdr_frame = QFrame()
        hdr_frame.setFixedHeight(52)
        hdr_frame.setStyleSheet("""
            QFrame {
                background-color: #E2E8F0;
                border: none;
                border-bottom: 1px solid #CBD5E1;
            }
        """)
        h_layout = QHBoxLayout(hdr_frame)
        h_layout.setContentsMargins(14, 8, 12, 8)
        h_layout.setSpacing(6)

        self.lbl_count = QLabel(f"👥 <b>HỒ SƠ CÁC HỘ ({len(self.project.households)})</b>")
        self.lbl_count.setStyleSheet("color: #0F172A; font-size: 13px; font-weight: bold;")
        h_layout.addWidget(self.lbl_count, 1)

        btn_add = QPushButton("➕ Thêm Hộ")
        btn_add.setFixedSize(92, 32)
        btn_add.setStyleSheet("""
            QPushButton {
                background-color: #10B981;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                padding: 0;
            }
            QPushButton:hover {
                background-color: #059669;
            }
        """)
        btn_add.clicked.connect(self.householdAdded.emit)
        h_layout.addWidget(btn_add)

        layout.addWidget(hdr_frame)

        # 2. Scroll Area of Household Cards
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: #F8FAFC;
            }
            QScrollBar:vertical {
                background: #F8FAFC;
                width: 6px;
                margin: 0;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical {
                background: #CBD5E1;
                min-height: 28px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical:hover {
                background: #94A3B8;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self.cards_container = QWidget()
        self.cards_container.setStyleSheet("background-color: #F8FAFC;")
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(6, 6, 6, 6)
        self.cards_layout.setSpacing(5)
        self.cards_layout.addStretch()

        self.scroll.setWidget(self.cards_container)
        layout.addWidget(self.scroll, 1)

        # 3. Compact active-household summary fills the otherwise empty sidebar area.
        quick_frame = QFrame()
        quick_frame.setObjectName("QuickSummaryFrame")
        quick_frame.setFixedHeight(82)
        quick_frame.setStyleSheet("""
            QFrame#QuickSummaryFrame {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
            QLabel {
                border: none;
                background: transparent;
            }
        """)
        q_layout = QVBoxLayout(quick_frame)
        q_layout.setContentsMargins(12, 7, 12, 7)
        q_layout.setSpacing(2)

        q_title = QLabel("TÓM TẮT HỒ SƠ ĐANG CHỌN")
        q_title.setStyleSheet("color: #475569; font-size: 10px; font-weight: bold;")
        q_layout.addWidget(q_title)

        self.lbl_active_summary = QLabel("Chưa chọn hồ sơ")
        self.lbl_active_summary.setWordWrap(True)
        self.lbl_active_summary.setStyleSheet("color: #0F172A; font-size: 11px; font-weight: 600;")
        q_layout.addWidget(self.lbl_active_summary)
        layout.addWidget(quick_frame)

        # 4. Bottom Summary & Project Export (Height 116px, Background #E2E8F0)
        btm_frame = QFrame()
        btm_frame.setFixedHeight(116)
        btm_frame.setStyleSheet("""
            QFrame {
                background-color: #E2E8F0;
                border: none;
                border-top: 1px solid #CBD5E1;
            }
        """)
        b_layout = QVBoxLayout(btm_frame)
        b_layout.setContentsMargins(14, 10, 14, 10)
        b_layout.setSpacing(4)

        lbl_grand_title = QLabel("TỔNG CỘNG TOÀN DỰ ÁN:")
        lbl_grand_title.setStyleSheet("font-size: 11px; font-weight: bold; color: #475569;")
        b_layout.addWidget(lbl_grand_title)

        self.lbl_grand_total = QLabel("0 đ")
        self.lbl_grand_total.setStyleSheet("font-size: 16px; font-weight: bold; color: #B45309;")
        b_layout.addWidget(self.lbl_grand_total)

        btn_export_all = QPushButton("📚 Xuất Toàn Dự Án (Nhiều Sheet)")
        btn_export_all.setFixedHeight(36)
        btn_export_all.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #047857;
            }
        """)
        btn_export_all.clicked.connect(self.exportProjectRequested.emit)
        b_layout.addWidget(btn_export_all)

        layout.addWidget(btm_frame)

    def refresh_list(self):
        # Clear existing cards
        while self.cards_layout.count() > 1:
            child = self.cards_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        self.cards.clear()
        active_id = self.project.active_household_id

        for idx, hh in enumerate(self.project.households, 1):
            is_act = (hh.id == active_id)
            card = HouseholdCard(hh, idx, is_act, parent=self.cards_container)
            card.clicked.connect(self._on_card_clicked)
            card.duplicateRequested.connect(self.householdDuplicated.emit)
            card.deleteRequested.connect(self.householdDeleted.emit)

            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
            self.cards[hh.id] = card

        self.lbl_count.setText(f"👥 <b>HỒ SƠ CÁC HỘ ({len(self.project.households)})</b>")
        self.update_totals()

    def set_active_household(self, hh_id: str):
        self.project.active_household_id = hh_id
        for hid, card in self.cards.items():
            card.set_active(hid == hh_id)
        self._update_active_summary()

    def update_active_card_info(self):
        active_id = self.project.active_household_id
        if active_id in self.cards:
            self.cards[active_id].update_data()
        self.update_totals()

    def update_totals(self):
        grand = sum(h.total_amount for h in self.project.households)
        self.lbl_grand_total.setText(format_currency(grand))
        active_id = self.project.active_household_id
        if active_id in self.cards:
            self.cards[active_id].update_data()
        self._update_active_summary()

    def _update_active_summary(self):
        if not hasattr(self, "lbl_active_summary"):
            return
        active_id = self.project.active_household_id
        active = next((h for h in self.project.households if h.id == active_id), None)
        if active is None:
            self.lbl_active_summary.setText("Chưa chọn hồ sơ")
            return
        main_count = len(active.blocks)
        adjustment_count = sum(len(block.adjustments) for block in active.blocks)
        self.lbl_active_summary.setText(
            f"{main_count} mục chính • {adjustment_count} điều chỉnh\n"
            f"Giá trị hộ hiện tại: {format_currency(active.total_amount)}"
        )

    def _on_card_clicked(self, hh_id: str):
        self.set_active_household(hh_id)
        self.householdSelected.emit(hh_id)
