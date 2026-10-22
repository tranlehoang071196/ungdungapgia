"""
Dialog to select specifications (Quy cách) and adjustments (Điều chỉnh)
strictly dependent on the selected MainItemBlock according to QĐ 46/2025/QĐ-UBND.
Replicates the exact workflow and logic from the original gui.py.
"""
import re
from typing import List, Dict, Any, Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QWidget, QFrame, QCheckBox,
    QMessageBox
)

from core.models import MainItemBlock, AdjustmentItem, is_sec_ii, is_sec_iii
from core.calculator import format_currency, eval_expr, format_quantity, resolve_adjustment_price_info, compute_adjustment_price, rounded_vnd, format_expression_number
from data.qd46_repo import (
    QD46Repository, parse_step_adjustment, format_step_adj_name,
    get_adj_prop_key, remove_accents
)

class SpecSelectionDialog(QDialog):
    def __init__(self, main_block: MainItemBlock, repo: Optional[QD46Repository] = None, parent=None):
        super().__init__(parent)
        self.main_block = main_block

        # Resolve repository
        if isinstance(repo, QD46Repository):
            self.repo = repo
        elif hasattr(parent, "repo") and isinstance(parent.repo, QD46Repository):
            self.repo = parent.repo
        else:
            self.repo = QD46Repository()

        self.selected_adjustments: List[AdjustmentItem] = []

        # Get exact available sizes and adjustments for this specific block
        self.available_sizes, self.available_adjs = self.repo.get_specific_sizes_and_adjs_for_block(self.main_block)

        self.size_widgets: List[Dict[str, Any]] = []
        self.adj_widgets: List[Dict[str, Any]] = []

        is_htdd = "ho tro di doi" in remove_accents(self.main_block.name).lower() or getattr(self.main_block, "code", "") == "HTDD"
        if is_htdd:
            self.setWindowTitle("Chọn Danh Mục Thiết Bị Hỗ Trợ Di Dời (QĐ 46 Hà Tĩnh)")
        else:
            stt_display = self.main_block.stt or ""
            self.setWindowTitle(f"Thêm Điều Chỉnh / Quy Cách Cho Mục {stt_display}: {self.main_block.name[:45]}")
        self.resize(880, 650)
        self.setMinimumSize(740, 500)

        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        is_htdd = "ho tro di doi" in remove_accents(self.main_block.name).lower() or getattr(self.main_block, "code", "") == "HTDD"

        # 1. Top Banner
        banner = QFrame()
        bg_css = "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0D9488, stop:1 #115E59);" if is_htdd else "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7C3AED, stop:1 #4C1D95);"
        banner.setStyleSheet(f"""
            QFrame {{
                {bg_css}
                border-radius: 5px;
                padding: 8px 12px;
            }}
        """)
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(4, 2, 4, 2)
        b_layout.setSpacing(2)

        stt_str = f"[{self.main_block.stt}] " if self.main_block.stt else ""
        price_str = format_currency(self.main_block.price)
        is_tree_block = is_sec_iii(self.main_block.section) or getattr(self.main_block, "unit", "") in ["cây", "gốc", "bụi"]
        unit_str = self.main_block.unit or ("cái" if is_htdd else ("cây" if is_tree_block else "m²"))

        title_text = "DANH MỤC THIẾT BỊ ĐƯỢC BỒI THƯỜNG, HỖ TRỢ DI DỜI:" if is_htdd else f"ĐIỀU CHỈNH / QUY CÁCH PHỤ THUỘC CHO MỤC CHÍNH {stt_str}:"
        lbl_b_title = QLabel(title_text)
        lbl_b_title.setStyleSheet("color: #CCFBF1; font-size: 11px; font-weight: bold;" if is_htdd else "color: #DDD6FE; font-size: 11px; font-weight: bold;")
        b_layout.addWidget(lbl_b_title)

        qty_disp = self.main_block.qty_expr if self.main_block.qty_expr else (format_quantity(self.main_block.qty) if self.main_block.qty > 0 else "")
        qty_info = f" • Khối lượng: {qty_disp} {unit_str}" if qty_disp else ""
        base_p = self.main_block.base_price if self.main_block.base_price is not None else self.main_block.price
        price_str = format_currency(base_p)
        lbl_b_name = QLabel(f"{self.main_block.name} (ĐVT: {unit_str}{qty_info} • Đơn giá gốc QĐ 46: {price_str})" if not is_htdd else f"{self.main_block.name} — Bồi thường, hỗ trợ di dời các loại thiết bị")
        lbl_b_name.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: bold;")
        lbl_b_name.setWordWrap(True)
        b_layout.addWidget(lbl_b_name)

        cat_name = self.main_block.raw_item.get("name", "") if isinstance(self.main_block.raw_item, dict) else ""
        if cat_name and cat_name != self.main_block.name and not is_htdd:
            lbl_cat_sub = QLabel(f"Khớp chuẩn QĐ 46: {cat_name}")
            lbl_cat_sub.setStyleSheet("color: #E9D5FF; font-size: 11px; font-style: italic;")
            lbl_cat_sub.setWordWrap(True)
            b_layout.addWidget(lbl_cat_sub)

        layout.addWidget(banner)

        # 2. Scrollable Content Area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: 1px solid #CBD5E1; background-color: #F8FAFC; border-radius: 4px; }")

        content = QWidget()
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(12, 12, 12, 12)
        c_layout.setSpacing(12)

        has_any_items = False

        # -------------------------------------------------------------
        # 2.1 QUY CÁCH / KÍCH THƯỚC CÂY TRỒNG & THIẾT BỊ HỖ TRỢ DI DỜI
        # -------------------------------------------------------------
        if self.available_sizes:
            has_any_items = True
            if is_htdd:
                lbl_s = QLabel("📦 DANH MỤC THIẾT BỊ HỖ TRỢ DI DỜI (Chọn thiết bị & nhập số lượng tương ứng):")
                lbl_s.setStyleSheet("color: #0F766E; font-size: 13px; font-weight: bold;")
            else:
                lbl_s = QLabel("🌳 QUY CÁCH / KÍCH THƯỚC CÂY TRỒNG (Chọn quy cách & nhập khối lượng tương ứng):")
                lbl_s.setStyleSheet("color: #1D4ED8; font-size: 13px; font-weight: bold;")
            c_layout.addWidget(lbl_s)

            for s in self.available_sizes:
                s_name = s.get("name") or s.get("size", "")
                clean_name = s_name.lstrip("-").strip()
                s_price = float(s.get("price", 0))
                s_unit = s.get("unit") or ("cái" if is_htdd else (self.main_block.unit or "cây"))

                s_row = QFrame()
                s_row.setStyleSheet("""
                    QFrame {
                        background-color: #FFFFFF;
                        border: 1px solid #E2E8F0;
                        border-radius: 4px;
                    }
                    QFrame:hover {
                        border-color: #93C5FD;
                        background-color: #F0F9FF;
                    }
                """)
                sr_layout = QHBoxLayout(s_row)
                sr_layout.setContentsMargins(10, 6, 10, 6)
                sr_layout.setSpacing(10)

                chk = QCheckBox(f"{clean_name}   ➔   Đơn giá: {format_currency(s_price)} ({s_unit})")
                chk.setStyleSheet(f"font-size: 12px; font-weight: {'bold' if s_price > 0 else 'normal'}; color: #0F172A;")
                sr_layout.addWidget(chk, 1)

                lbl_q = QLabel("Số lượng:" if is_htdd else "Khối lượng:")
                lbl_q.setStyleSheet("color: #475569; font-size: 12px;")
                sr_layout.addWidget(lbl_q)

                txt_qty = QLineEdit("1,0")
                txt_qty.setFixedWidth(75)
                txt_qty.setFixedHeight(28)
                txt_qty.setAlignment(Qt.AlignRight)
                txt_qty.setStyleSheet("QLineEdit { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; font-size: 12px; font-weight: bold; } QLineEdit:focus { border-color: #2563EB; }")
                txt_qty.textChanged.connect(lambda text, c=chk: c.setChecked(True))
                sr_layout.addWidget(txt_qty)

                self.size_widgets.append({
                    "chk": chk,
                    "size": s,
                    "txt_qty": txt_qty,
                    "unit": s_unit
                })
                c_layout.addWidget(s_row)

        # -------------------------------------------------------------
        # 2.2 CÁC TRƯỜNG HỢP ĐIỀU CHỈNH THEO QUYẾT ĐỊNH 46 (Phụ lục 01)
        # -------------------------------------------------------------
        if self.available_adjs:
            has_any_items = True
            lbl_a = QLabel("⚙️ CÁC TRƯỜNG HỢP ĐIỀU CHỈNH THEO QUYẾT ĐỊNH 46 (Nhập số đơn vị / độ lệch thực tế nếu có):")
            lbl_a.setStyleSheet("color: #7C3AED; font-size: 13px; font-weight: bold; margin-top: 6px;")
            c_layout.addWidget(lbl_a)

            is_nha_vkt = is_sec_ii(self.main_block.section) and not is_htdd and not is_tree_block
            if is_nha_vkt:
                main_q_str = self.main_block.qty_expr or (format_quantity(self.main_block.qty) if self.main_block.qty > 0 else "")
                q_text = f"<b>{main_q_str} {self.main_block.unit or 'm²'}</b>" if main_q_str else "<b>theo mục chính</b>"
                lbl_hint = QLabel(f"💡 <i>Khối lượng mục điều chỉnh sẽ tự nhảy bằng khối lượng mục chính ({q_text}, giữ nguyên phép tính).</i>")
                lbl_hint.setStyleSheet("color: #5B21B6; font-size: 11px; background-color: #EDE9FE; border: 1px dashed #A78BFA; border-radius: 4px; padding: 4px 8px; margin-bottom: 4px;")
                c_layout.addWidget(lbl_hint)

            for adj_idx, adj in enumerate(self.available_adjs):
                a_name = adj.get("name") or adj.get("description", "")
                a_price = float(adj.get("price", 0))
                prefix = "+" if a_price > 0 else ""
                chk_text = f"[{prefix}{format_currency(a_price)}]  {a_name}"

                step_info = parse_step_adjustment(a_name)
                prop_key = get_adj_prop_key(a_name)
                direction = step_info["direction"] if step_info else ("tăng" if a_price > 0 else ("giảm" if a_price < 0 else None))

                card = QFrame()
                card.setStyleSheet("""
                    QFrame {
                        background-color: #FFFFFF;
                        border: 1px solid #CBD5E1;
                        border-radius: 5px;
                    }
                    QFrame:hover {
                        border-color: #C4B5FD;
                    }
                """)
                card_layout = QVBoxLayout(card)
                card_layout.setContentsMargins(10, 6, 10, 6)
                card_layout.setSpacing(4)

                chk = QCheckBox(chk_text)
                chk.setStyleSheet(f"font-size: 12px; font-weight: {'bold' if step_info else 'normal'}; color: #1E293B;")
                card_layout.addWidget(chk)

                txt_steps = None
                txt_delta = None
                lbl_calc_price = None

                if step_info:
                    ctrl_row = QFrame()
                    ctrl_row.setStyleSheet("background-color: #F1F5F9; border: 1px solid #E2E8F0; border-radius: 4px; padding: 2px 6px;")
                    cr_layout = QHBoxLayout(ctrl_row)
                    cr_layout.setContentsMargins(6, 4, 6, 4)
                    cr_layout.setSpacing(6)

                    lbl_sub = QLabel("⚡ Quy cách thực tế:")
                    lbl_sub.setStyleSheet("color: #475569; font-weight: bold; font-size: 11px;")
                    cr_layout.addWidget(lbl_sub)

                    cr_layout.addWidget(QLabel("Số đơn vị (bước):"))
                    txt_steps = QLineEdit("1")
                    txt_steps.setFixedWidth(55)
                    txt_steps.setFixedHeight(26)
                    txt_steps.setAlignment(Qt.AlignCenter)
                    txt_steps.setStyleSheet("background: white; border: 1px solid #CBD5E1; border-radius: 3px; font-weight: bold;")
                    cr_layout.addWidget(txt_steps)

                    cr_layout.addWidget(QLabel("lần  │  Độ lệch:"))
                    init_delta_str = format_expression_number(step_info['step_val'])
                    txt_delta = QLineEdit(init_delta_str)
                    txt_delta.setFixedWidth(65)
                    txt_delta.setFixedHeight(26)
                    txt_delta.setAlignment(Qt.AlignCenter)
                    txt_delta.setStyleSheet("background: white; border: 1px solid #CBD5E1; border-radius: 3px; font-weight: bold;")
                    cr_layout.addWidget(txt_delta)

                    cr_layout.addWidget(QLabel(f"{step_info['unit_dim']}  │  ➔ Mức điều chỉnh:"))

                    init_color = "#16A34A" if a_price > 0 else "#DC2626"
                    lbl_calc_price = QLabel(f"{prefix}{format_currency(a_price)} / {self.main_block.unit or 'm²'}")
                    lbl_calc_price.setStyleSheet(f"color: {init_color}; font-weight: bold; font-size: 12px;")
                    cr_layout.addWidget(lbl_calc_price)
                    cr_layout.addStretch()

                    card_layout.addWidget(ctrl_row)

                    def _on_step_change(text, c=chk, s_info=step_info, base_p=a_price, ent_d=txt_delta, lbl_p=lbl_calc_price, ent_s=txt_steps):
                        c.setChecked(True)
                        s_val, _ = eval_expr(ent_s.text())
                        if s_val > 0:
                            d_val = s_val * s_info["step_val"]
                            ent_d.blockSignals(True)
                            ent_d.setText(format_expression_number(d_val))
                            ent_d.blockSignals(False)
                            p_val = base_p * s_val
                            p_pfx = "+" if p_val > 0 else ""
                            lbl_p.setText(f"{p_pfx}{format_currency(p_val)} / {self.main_block.unit or 'm²'}")
                            lbl_p.setStyleSheet(f"color: {'#16A34A' if p_val > 0 else '#DC2626'}; font-weight: bold; font-size: 12px;")

                    def _on_delta_change(text, c=chk, s_info=step_info, base_p=a_price, ent_s=txt_steps, lbl_p=lbl_calc_price, ent_d=txt_delta):
                        c.setChecked(True)
                        d_val, _ = eval_expr(ent_d.text())
                        if d_val > 0 and s_info["step_val"] > 0:
                            s_val = d_val / s_info["step_val"]
                            ent_s.blockSignals(True)
                            ent_s.setText(format_expression_number(s_val))
                            ent_s.blockSignals(False)
                            p_val = base_p * s_val
                            p_pfx = "+" if p_val > 0 else ""
                            lbl_p.setText(f"{p_pfx}{format_currency(p_val)} / {self.main_block.unit or 'm²'}")
                            lbl_p.setStyleSheet(f"color: {'#16A34A' if p_val > 0 else '#DC2626'}; font-weight: bold; font-size: 12px;")

                    txt_steps.textChanged.connect(_on_step_change)
                    txt_delta.textChanged.connect(_on_delta_change)

                entry_info = {
                    "chk": chk,
                    "adj": adj,
                    "step_info": step_info,
                    "txt_steps": txt_steps,
                    "txt_delta": txt_delta,
                    "prop_key": prop_key,
                    "direction": direction
                }
                chk.toggled.connect(lambda checked, idx=adj_idx: self._on_adj_toggled(idx, checked))
                self.adj_widgets.append(entry_info)
                c_layout.addWidget(card)

        if not has_any_items:
            lbl_none = QLabel("<i>Không có danh mục quy cách hoặc điều chỉnh mặc định riêng cho mục này theo QĐ 46. Bạn có thể tự thêm mục điều chỉnh tùy biến ở phía dưới:</i>")
            lbl_none.setStyleSheet("color: #64748B; padding: 16px; font-size: 12px;")
            c_layout.addWidget(lbl_none)

        # -------------------------------------------------------------
        # 2.3 THÊM MỤC ĐIỀU CHỈNH TÙY BIẾN KHÁC
        # -------------------------------------------------------------
        lbl_custom = QLabel("✏️ HOẶC THÊM MỤC ĐIỀU CHỈNH TÙY BIẾN KHÁC (Ghi chú riêng):")
        lbl_custom.setStyleSheet("color: #64748B; font-size: 12px; font-weight: bold; margin-top: 8px;")
        c_layout.addWidget(lbl_custom)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)

        self.txt_custom_name = QLineEdit()
        self.txt_custom_name.setPlaceholderText("Mô tả điều chỉnh bổ sung...")
        self.txt_custom_name.setFixedHeight(34)
        self.txt_custom_name.setStyleSheet("QLineEdit { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; padding: 0 8px; font-size: 12px; } QLineEdit:focus { border-color: #2563EB; }")
        custom_row.addWidget(self.txt_custom_name, 1)

        self.txt_custom_price = QLineEdit()
        self.txt_custom_price.setPlaceholderText("Đơn giá (VD: 25000 hoặc -15000)")
        self.txt_custom_price.setFixedWidth(230)
        self.txt_custom_price.setFixedHeight(34)
        self.txt_custom_price.setStyleSheet("QLineEdit { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; padding: 0 8px; font-size: 12px; } QLineEdit:focus { border-color: #2563EB; }")
        custom_row.addWidget(self.txt_custom_price)

        c_layout.addLayout(custom_row)
        c_layout.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        # 3. Bottom Action Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()

        btn_cancel = QPushButton("Hủy")
        btn_cancel.setFixedHeight(36)
        btn_cancel.setStyleSheet("background-color: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 4px; padding: 0 18px; font-size: 12px;")
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_cancel)

        btn_apply = QPushButton("✔️ Áp Dụng Điều Chỉnh / Quy Cách")
        btn_apply.setFixedHeight(36)
        btn_apply.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: white;
                font-weight: bold;
                padding: 0 24px;
                border-radius: 4px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
        """)
        btn_apply.clicked.connect(self._apply_adjustments)
        btn_box.addWidget(btn_apply)

        layout.addLayout(btn_box)

    def _on_adj_toggled(self, current_i: int, checked: bool):
        if not checked:
            return
        curr = self.adj_widgets[current_i]
        if curr["prop_key"] and curr["direction"]:
            opp_dir = "giảm" if curr["direction"] == "tăng" else ("tăng" if curr["direction"] == "giảm" else None)
            if opp_dir:
                for other_i, other in enumerate(self.adj_widgets):
                    if other_i != current_i and other["prop_key"] == curr["prop_key"] and other["direction"] == opp_dir:
                        other["chk"].setChecked(False)

    def _apply_adjustments(self):
        added_items: List[AdjustmentItem] = []
        project_default_hs = getattr(getattr(self.parent(), "project", None), "he_so_nha_mac_dinh", getattr(self.repo, "he_so_nha_mac_dinh", 1.1))
        parent_hs = self.main_block.he_so if (self.main_block.he_so is not None and is_sec_ii(self.main_block.section)) else (project_default_hs if is_sec_ii(self.main_block.section) else 1.0)
        parent_hs_expr = getattr(self.main_block, 'he_so_expr', '') or (format_expression_number(parent_hs) if (is_sec_ii(self.main_block.section) and parent_hs != 1.0) else "")

        is_htdd = "ho tro di doi" in remove_accents(self.main_block.name).lower() or getattr(self.main_block, "code", "") == "HTDD"
        is_tree_block = is_sec_iii(self.main_block.section) or getattr(self.main_block, "unit", "") in ["cây", "gốc", "bụi"]
        is_nha_vkt = is_sec_ii(self.main_block.section) and not is_htdd and not is_tree_block

        # Khi thêm điều chỉnh ở nhà cửa, vật kiến trúc:
        # Khối lượng mục điều chỉnh tự nhảy bằng khối lượng mục chính luôn (vẫn giữ nguyên phép tính)
        if is_nha_vkt:
            main_q = self.main_block.qty
            main_expr = str(self.main_block.qty_expr or "").strip()
            if main_expr:
                default_adj_qty = main_q
                default_adj_qty_expr = main_expr
            elif main_q > 0:
                default_adj_qty = main_q
                default_adj_qty_expr = format_quantity(main_q)
            else:
                default_adj_qty = 0.0
                default_adj_qty_expr = ""
        else:
            default_adj_qty = 1.0
            default_adj_qty_expr = "1,0"

        # 1. Process chosen sizes (Quy cách cây trồng)
        for item in self.size_widgets:
            if item["chk"].isChecked():
                s = item["size"]
                s_name = s.get("name") or s.get("size", "")
                clean_name = s_name.lstrip("-").strip()
                s_price = float(s.get("price", 0))
                s_unit = item.get("unit") or self.main_block.unit or "cây"

                raw_q = item["txt_qty"].text().strip()
                q_val, q_expr = eval_expr(raw_q)
                if q_val <= 0:
                    q_val = 1.0

                if not self.main_block.unit:
                    self.main_block.unit = s_unit

                qc_item = AdjustmentItem(
                    name=clean_name,
                    code=f"{self.main_block.code}-QC" if self.main_block.code else "QC",
                    unit=s_unit,
                    qty=q_val,
                    price=s_price,
                    qty_expr=q_expr if q_expr else format_quantity(q_val),
                    price_expr="",
                    scope=str(s.get("scope", "")),
                    he_so=parent_hs,
                    he_so_expr=parent_hs_expr,
                    item_type="Quy cách"
                )
                added_items.append(qc_item)

        # 2. Process chosen adjustments (Điều chỉnh nhà cửa)
        for item in self.adj_widgets:
            if item["chk"].isChecked():
                adj = item["adj"]
                a_name = adj.get("name") or adj.get("description", "")
                a_price = float(adj.get("price", 0))
                a_unit = adj.get("unit") or self.main_block.unit or "m²"
                step_info = item["step_info"]
                ent_s = item["txt_steps"]
                price_expr = ""
                final_name = a_name
                final_price = a_price

                if step_info and ent_s:
                    s_val, _ = eval_expr(ent_s.text())
                    if s_val <= 0:
                        s_val = 1.0
                    final_price = a_price * s_val
                    price_expr = f"{format_expression_number(a_price)}*{format_expression_number(s_val)}"
                    final_name = format_step_adj_name(
                        a_name, step_info["direction"], step_info["step_val"],
                        step_info["unit_dim"], s_val, final_price
                    )

                base_p = self.main_block.base_price if self.main_block.base_price is not None and self.main_block.base_price > 0 else self.main_block.price
                if not price_expr and final_price == 0:
                    m_k = re.search(r'\b[Kk]\s*=\s*([\d,\.]+)', final_name)
                    if m_k:
                        k_num = float(m_k.group(1).replace(',', '.'))
                        if base_p > 0:
                            final_price = float(rounded_vnd(base_p * (k_num - 1.0)))
                            price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num - 1.0)}"
                            if not self.main_block.price_expr or '*' not in self.main_block.price_expr:
                                self.main_block.price_expr = f"{rounded_vnd(base_p):d}*{format_expression_number(k_num)}"

                if not price_expr and base_p > 0:
                    c_p, c_expr = compute_adjustment_price(final_name, final_price, base_p)
                    if c_expr:
                        final_price = c_p
                        price_expr = c_expr

                clean_adj_name = final_name.lstrip("-").strip()
                if not price_expr and final_price != 0:
                    info = resolve_adjustment_price_info(clean_adj_name, final_price, base_p, "")
                    if info["has_calculation"]:
                        price_expr = info.get("math_expr") or info["formula_str"]

                adj_item = AdjustmentItem(
                    name=clean_adj_name,
                    code=f"{self.main_block.code}-DC" if self.main_block.code else "DC",
                    unit=a_unit,
                    qty=default_adj_qty,
                    price=final_price,
                    qty_expr=default_adj_qty_expr,
                    price_expr=price_expr,
                    scope=str(adj.get("scope", "")),
                    he_so=parent_hs,
                    he_so_expr=parent_hs_expr,
                    item_type="Điều chỉnh"
                )
                added_items.append(adj_item)

        # 3. Process custom adjustment entry (if filled)
        custom_name = self.txt_custom_name.text().strip()
        custom_price_str = self.txt_custom_price.text().strip()
        if custom_name:
            p_val, p_expr = eval_expr(custom_price_str) if custom_price_str else (0.0, "")
            c_item = AdjustmentItem(
                name=custom_name.lstrip("-").strip(),
                code=f"{self.main_block.code}-DC" if self.main_block.code else "DC",
                unit=self.main_block.unit or "m²",
                qty=default_adj_qty,
                price=p_val,
                qty_expr=default_adj_qty_expr,
                price_expr=p_expr,
                scope="",
                he_so=parent_hs,
                he_so_expr=parent_hs_expr,
                item_type="Điều chỉnh"
            )
            added_items.append(c_item)

        if not added_items:
            QMessageBox.information(self, "Thông báo", "Chưa có quy cách hoặc điều chỉnh nào được chọn!")
            return

        self.selected_adjustments = added_items
        self.accept()

    def get_selected_adjustments(self) -> List[AdjustmentItem]:
        return self.selected_adjustments
