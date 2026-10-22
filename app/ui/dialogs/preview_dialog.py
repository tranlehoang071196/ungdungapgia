"""
Print / Document Preview Dialog for Compensation Record.
"""
from typing import Any
from html import escape
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QTextBrowser
)

from core.models import ProjectData, Household, is_sec_i, is_sec_ii, is_sec_iii
from core.calculator import format_currency, format_quantity, format_coefficient

class PreviewDialog(QDialog):
    def __init__(self, project: Any, household: Any = None, parent=None):
        if isinstance(project, Household) and isinstance(household, ProjectData):
            project, household = household, project
        elif household is None and isinstance(project, Household):
            household = project
            project = getattr(parent, "project", ProjectData())
        elif isinstance(project, Household) and household is None:
            household = project
            project = ProjectData()

        super().__init__(parent)
        self.project = project or ProjectData()
        self.household = household or Household()
        self.setWindowTitle(f"👁️ Xem Trước Biên Bản Áp Giá: {self.household.owner_name or 'Hộ dân'}")
        self.resize(900, 750)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setHtml(self._generate_html())
        layout.addWidget(self.browser)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()

        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        btn_box.addWidget(btn_close)

        layout.addLayout(btn_box)

    def _generate_html(self) -> str:
        hh = self.household
        proj = self.project

        def esc(value: Any) -> str:
            return escape("" if value is None else str(value), quote=True)

        # Build table rows
        rows_html = []
        sections = [(code, hh.get_section_name(code)) for code in hh.get_active_sections()]

        for sec_code, sec_title in sections:
            prefix = "II" if is_sec_ii(sec_code) else ("III" if is_sec_iii(sec_code) else "")
            if prefix and sec_code == prefix and hh.is_ngoai_moc_active(prefix):
                predicate = is_sec_ii if prefix == "II" else is_sec_iii
                total_blocks = [b for b in hh.blocks if predicate(b.section)]
                sec_blocks = []  # The parent heading shows a subtotal; details appear in its subgroups.
            elif prefix and sec_code == prefix:
                predicate = is_sec_ii if prefix == "II" else is_sec_iii
                total_blocks = sec_blocks = [b for b in hh.blocks if predicate(b.section)]
            elif is_sec_i(sec_code):
                total_blocks = sec_blocks = [b for b in hh.blocks if is_sec_i(b.section)]
            elif is_sec_ii(sec_code):
                total_blocks = sec_blocks = [b for b in hh.blocks if b.section == sec_code or (sec_code == "II.a" and b.section == "II")]
            elif is_sec_iii(sec_code):
                total_blocks = sec_blocks = [b for b in hh.blocks if b.section == sec_code or (sec_code == "III.a" and b.section == "III")]
            else:
                total_blocks = sec_blocks = [b for b in hh.blocks if b.section == sec_code]
            sec_tot = sum(b.amount for b in total_blocks)
            sec_tot_str = format_currency(sec_tot) if sec_tot != 0 else "-"

            # Section header
            rows_html.append(f"""
            <tr style="background-color: #E2E8F0; font-weight: bold;">
                <td align="center">{esc(sec_code)}</td>
                <td colspan="5">{esc(sec_title)}</td>
                <td align="right">{sec_tot_str}</td>
                <td></td>
            </tr>
            """)

            m_idx = 0
            for b in sec_blocks:
                m_idx += 1
                qty_str = "" if (b.is_composite_tree_parent) else format_quantity(b.qty)
                shown_price = b.net_unit_price if (is_sec_ii(b.section) and not b.is_composite_parent) else b.price
                price_str = "" if (b.is_composite_tree_parent) else format_currency(shown_price)
                hs_str = "" if (is_sec_i(sec_code) or b.is_composite_tree_parent or b.he_so is None) else format_coefficient(b.he_so)
                # Print the main line's own multiplication only. Adjustments
                # are printed as separate rows immediately below it.
                main_amount = b.direct_amount
                amt_str = format_currency(main_amount) if main_amount != 0 else ""

                b_stt = str(m_idx) if sec_code == "III" else (str(b.stt).strip() if (b.stt is not None and str(b.stt).strip() not in ("", "0")) else str(m_idx))
                b_name_style = "font-weight: bold;" if b.price == 0 else ""
                rows_html.append(f"""
                <tr>
                    <td align="center" style="font-weight: bold;">{esc(b_stt)}</td>
                    <td style="{b_name_style}">{esc(b.name)}</td>
                    <td align="center">{esc(b.unit)}</td>
                    <td align="right">{esc(qty_str)}</td>
                    <td align="right">{esc(price_str)}</td>
                    <td align="center">{esc(hs_str)}</td>
                    <td align="right" style="font-weight: bold;">{amt_str}</td>
                    <td>{esc(b.notes)}</td>
                </tr>
                """)

                a_idx = 0
                for adj in b.adjustments:
                    a_idx += 1
                    sub_stt = f"{b_stt}.{a_idx}" if (is_sec_i(sec_code) or is_sec_ii(sec_code)) else ""
                    a_hs_str = "" if (is_sec_i(sec_code) or adj.he_so is None) else format_coefficient(adj.he_so)
                    rows_html.append(f"""
                    <tr style="color: #334155; font-style: italic;">
                        <td align="center">{esc(sub_stt)}</td>
                        <td>- {esc(adj.name)}</td>
                        <td align="center">{esc(adj.unit)}</td>
                        <td align="right">{esc(format_quantity(adj.qty))}</td>
                        <td align="right">{esc(format_currency(adj.price))}</td>
                        <td align="center">{esc(a_hs_str)}</td>
                        <td align="right">{format_currency(adj.amount)}</td>
                        <td>{esc(adj.notes)}</td>
                    </tr>
                    """)

        total_str = format_currency(hh.total_amount)

        # Legal citations list
        cites_html = "".join(f"<li>{esc(c)}</li>" for c in proj.can_cu_phap_ly)

        html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: 'Times New Roman', serif; font-size: 13pt; line-height: 1.4; color: #000; }}
                table {{ width: 100%; border-collapse: collapse; margin-top: 15px; margin-bottom: 15px; }}
                th, td {{ border: 1px solid #000; padding: 6px 8px; font-size: 11pt; }}
                th {{ background-color: #F1F5F9; font-weight: bold; text-align: center; }}
                .top-header {{ width: 100%; margin-bottom: 20px; }}
                .top-header td {{ border: none; padding: 2px; }}
            </style>
        </head>
        <body>
            <table class="top-header">
                <tr>
                    <td align="center" style="width: 50%;">
                        {esc(proj.co_quan_cap_tren)}<br>
                        <b>{esc(proj.don_vi_lap)}</b><br>
                        Số: {esc(hh.so_bbag or proj.so_bbag_template)}
                    </td>
                    <td align="center" style="width: 50%;">
                        <b>CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</b><br>
                        <b>Độc lập - Tự do - Hạnh phúc</b>
                    </td>
                </tr>
            </table>

            <div style="text-align: center; font-size: 15pt; font-weight: bold; margin-top: 10px;">
                BIÊN BẢN ÁP GIÁ BỒI THƯỜNG CÔNG KHAI LẤY Ý KIẾN
            </div>
            <div style="text-align: center; font-size: 13pt; font-weight: bold; margin-bottom: 15px;">
                Dự án: {esc(proj.ten_du_an)}
            </div>

            <ul style="font-style: italic; font-size: 11pt; margin-bottom: 15px;">
                {cites_html}
            </ul>

            <div style="margin-bottom: 6px;">Căn cứ Biên bản kiểm đếm số: {esc(hh.so_bbkd or proj.so_bbkd_template)}</div>
            <div style="margin-bottom: 12px;">Hôm nay, ngày {esc(hh.calc_date or '...')} {esc(proj.council_name)} tiến hành áp giá bồi thường đối với:</div>

            <div style="margin-bottom: 4px;"><b>Hộ ông (bà):</b> <b>{esc(hh.owner_name)}</b></div>
            <div style="margin-bottom: 4px;">CCCD: {esc(hh.owner_cccd)}</div>
            <div style="margin-bottom: 4px;">Ngày cấp CCCD: {esc(hh.owner_cccd_issue_date)}</div>
            <div style="margin-bottom: 4px;">Địa chỉ: {esc(hh.owner_address)}</div>
            <div style="margin-bottom: 12px;">Số điện thoại: {esc(hh.owner_phone)}</div>

            <table>
                <thead>
                    <tr>
                        <th style="width: 5%;">TT</th>
                        <th style="width: 38%;">Nội dung</th>
                        <th style="width: 8%;">ĐVT</th>
                        <th style="width: 9%;">Khối lượng</th>
                        <th style="width: 12%;">Đơn giá (đồng)</th>
                        <th style="width: 8%;">Hệ số</th>
                        <th style="width: 14%;">Thành tiền (đồng)</th>
                        <th style="width: 6%;">Ghi chú</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(rows_html)}
                    <tr style="font-weight: bold; background-color: #F8FAFC;">
                        <td colspan="6" align="center">TỔNG GIÁ TRỊ BỒI THƯỜNG</td>
                        <td align="right" style="color: #B91C1C; font-size: 12pt;">{total_str}</td>
                        <td></td>
                    </tr>
                </tbody>
            </table>

            <table style="border: none; margin-top: 30px;">
                <tr style="border: none;">
                    <td align="center" style="border: none; width: 50%; vertical-align: top;">
                        <b>LÃNH ĐẠO PHÒNG</b><br><br><br><br><br>
                        <b>{esc(proj.lanh_dao_phong)}</b>
                    </td>
                    <td align="center" style="border: none; width: 50%; vertical-align: top;">
                        <b>GIÁM ĐỐC</b><br><br><br><br><br>
                        <b>{esc(proj.giam_doc)}</b>
                    </td>
                </tr>
            </table>
        </body>
        </html>
        """
        return html
