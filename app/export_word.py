import os
import io
import re
import datetime
import docx
from core.calculator import amount_vnd, rounded_vnd, format_quantity, format_coefficient
from core.models import is_sec_i, is_sec_ii, is_sec_iii
from docx.shared import Inches, Pt, RGBColor, Mm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import parse_xml, OxmlElement
from docx.oxml.ns import nsdecls, qn

def format_qty_vn(val):
    try:
        f = float(val)
        if f == int(f):
            return format_quantity(f) + ",0"
        return format_quantity(val)
    except Exception:
        return str(val)

from core.models import is_sec_i, is_sec_ii, is_sec_iii
from core.calculator import num_to_words_vn as num_to_vietnamese_words, filter_export_note

def set_cell_margins(cell, top=80, bottom=80, left=100, right=100):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def set_cell_borders(cell, top=None, bottom=None, left=None, right=None):
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = OxmlElement('w:tcBorders')
    borders = {'top': top, 'bottom': bottom, 'left': left, 'right': right}
    for border_name, border_val in borders.items():
        if border_val:
            node = OxmlElement(f'w:{border_name}')
            node.set(qn('w:val'), border_val.get('val', 'single'))
            node.set(qn('w:sz'), str(border_val.get('sz', 4)))
            node.set(qn('w:space'), '0')
            node.set(qn('w:color'), border_val.get('color', 'auto'))
            tcBorders.append(node)
        else:
            node = OxmlElement(f'w:{border_name}')
            node.set(qn('w:val'), 'none')
            tcBorders.append(node)
    tcPr.append(tcBorders)

def set_cell_shading(cell, color_hex):
    shading_xml = f'<w:shd {nsdecls("w")} w:fill="{color_hex}"/>'
    cell._tc.get_or_add_tcPr().append(parse_xml(shading_xml))

# =============================================================================
# CREATE WORD DOCUMENT MATCHING OFFICIAL 8-COLUMN APPRAISAL TEMPLATE
# =============================================================================
def create_compensation_word(household_data, output_path=None, project_info=None):
    if project_info is None:
        project_info = {}

    doc = docx.Document()

    # Page Setup: A4 Portrait, Margins 20mm, 20mm, 25mm, 15mm
    for s in doc.sections:
        s.page_width = Mm(210)
        s.page_height = Mm(297)
        s.top_margin = Mm(20)
        s.bottom_margin = Mm(20)
        s.left_margin = Mm(25)
        s.right_margin = Mm(15)

    normal_style = doc.styles['Normal']
    normal_style.font.name = 'Times New Roman'
    normal_style.font.size = Pt(11)
    normal_style.paragraph_format.space_before = Pt(0)
    normal_style.paragraph_format.space_after = Pt(2)
    normal_style.paragraph_format.line_spacing = 1.15

    # 1. Header Table (Quốc hiệu, Tiêu ngữ & Đơn vị lập)
    co_quan = project_info.get("co_quan_cap_tren", "UBND TỈNH HÀ TĨNH").strip().upper()
    don_vi = project_info.get("don_vi_lap", "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH").strip().upper()
    proj_bbag = str(project_info.get("so_bbag_template") or "").strip()
    hh_bbag = str(household_data.get("bbag_num") or household_data.get("bbag_info") or "").strip()
    if not hh_bbag or hh_bbag.startswith("...") or "ADB" in hh_bbag or "AFD" in hh_bbag:
        so_bbag = proj_bbag or hh_bbag or ".../BBAG-HHT"
    else:
        so_bbag = hh_bbag

    hdr_tbl = doc.add_table(rows=2, cols=2)
    hdr_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_tbl.autofit = False
    for r in hdr_tbl.rows:
        r.cells[0].width = Mm(75)
        r.cells[1].width = Mm(95)

    p0 = hdr_tbl.cell(0, 0).paragraphs[0]
    p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p0.add_run(f"{co_quan}\n"); r1.font.size = Pt(10)
    r2 = p0.add_run(don_vi); r2.font.size = Pt(10); r2.font.bold = True

    p1 = hdr_tbl.cell(0, 1).paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r3 = p1.add_run("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\n"); r3.font.size = Pt(10); r3.font.bold = True
    r4 = p1.add_run("Độc lập - Tự do - Hạnh phúc"); r4.font.size = Pt(10.5); r4.font.bold = True

    p2 = hdr_tbl.cell(1, 0).paragraphs[0]
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r5 = p2.add_run(f"Số: {so_bbag}"); r5.font.size = Pt(10); r5.font.italic = True

    p3 = hdr_tbl.cell(1, 1).paragraphs[0]
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r6 = p3.add_run("--------------------"); r6.font.size = Pt(9)

    # 2. Main Document Title & Project
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(8)
    p_title.paragraph_format.space_after = Pt(2)

    doc_title = project_info.get("doc_title", "BIÊN BẢN ÁP GIÁ BỒI THƯỜNG CÔNG KHAI LẤY Ý KIẾN").strip().upper()
    r_t = p_title.add_run(doc_title)
    r_t.font.size = Pt(12.5)
    r_t.font.bold = True

    project_name = project_info.get("project_name", "Dự án Cải thiện cơ sở hạ tầng đô thị Hương Khê").strip()
    p_proj = doc.add_paragraph()
    p_proj.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_proj.paragraph_format.space_before = Pt(0)
    p_proj.paragraph_format.space_after = Pt(6)
    r_pj = p_proj.add_run(f"Dự án: {project_name}")
    r_pj.font.size = Pt(11)
    r_pj.font.bold = True

    # 3. Legal Citations
    citations = project_info.get("citations", [])
    if isinstance(citations, str):
        citations = [c.strip() for c in citations.split("\n") if c.strip()]
    if not citations:
        citations = [
            "- Căn cứ Luật Đất đai ngày 18/01/2024;",
            "- Căn cứ Nghị định số 88/2024/NĐ-CP ngày 15/7/2024 của Chính phủ về bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất;",
            "- Căn cứ Quyết định số 24/2024/QĐ-UBND ngày 18/10/2024 của UBND tỉnh Hà Tĩnh về việc ban hành quy định về bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất trên địa bàn tỉnh Hà Tĩnh;",
            "- Căn cứ Quyết định số 46/2025/QĐ-UBND ngày 14/8/2025 của UBND tỉnh về việc Ban hành Đơn giá bồi thường thiệt hại thực tế về nhà, nhà ở, công trình xây dựng, cây trồng, vật nuôi để làm căn cứ tính bồi thường khi Nhà nước thu hồi đất trên địa bàn tỉnh Hà Tĩnh;",
            "- Căn cứ Quyết định số 43/QĐ-UBND ngày 24/7/2025 của UBND tỉnh Sửa đổi, bổ sung quy định ban hành kèm theo các Quyết định quy định thi hành Luật Đất đai."
        ]

    for cite in citations:
        p_c = doc.add_paragraph()
        p_c.paragraph_format.space_before = Pt(0)
        p_c.paragraph_format.space_after = Pt(1)
        r_c = p_c.add_run(cite)
        r_c.font.size = Pt(9.5)
        r_c.font.italic = True

    # 4. BBKĐ & Opening Sentence
    proj_bbkd = str(project_info.get("so_bbkd_template") or "").strip()
    hh_bbkd = str(household_data.get("bbkd_info") or household_data.get("so_bbkd") or "").strip()
    if not hh_bbkd or hh_bbkd.startswith("...") or "ADB" in hh_bbkd or "AFD" in hh_bbkd:
        bbkd_str = proj_bbkd or hh_bbkd or ".../BBKĐ-HHT ngày .../..."
    else:
        bbkd_str = hh_bbkd
    p_bbkd = doc.add_paragraph()
    p_bbkd.paragraph_format.space_before = Pt(2)
    p_bbkd.paragraph_format.space_after = Pt(2)
    r_bk = p_bbkd.add_run(f"Căn cứ Biên bản kiểm đếm số: {bbkd_str}")
    r_bk.font.size = Pt(10.5)

    council_name = project_info.get("council_name", f"Hội đồng bồi thường Dự án {project_name}").strip()
    calc_date_str = household_data.get("calc_date") or datetime.date.today().strftime("%d/%m/%Y")
    p_today = doc.add_paragraph()
    p_today.paragraph_format.space_before = Pt(0)
    p_today.paragraph_format.space_after = Pt(2)
    r_td = p_today.add_run(f"Hôm nay, ngày {calc_date_str} {council_name} tiến hành áp giá bồi thường, hỗ trợ đối với diện tích đất, số lượng tài sản của:")
    r_td.font.size = Pt(10.5)

    # 5. Household info
    owner_name = household_data.get("owner_name", "Hộ gia đình").strip()
    owner_cccd = household_data.get("owner_cccd", "").strip()
    owner_cccd_issue_date = household_data.get("owner_cccd_issue_date", "").strip()
    owner_address = household_data.get("owner_address", "Hà Tĩnh").strip()
    owner_phone = household_data.get("owner_phone", "").strip()

    p_o = doc.add_paragraph()
    r_o1 = p_o.add_run("Hộ ông (bà): "); r_o1.font.bold = True
    r_o2 = p_o.add_run(owner_name); r_o2.font.bold = True

    p_cd = doc.add_paragraph()
    r_c1 = p_cd.add_run("CCCD: "); r_c1.font.bold = True
    p_cd.add_run(owner_cccd)

    if owner_cccd_issue_date:
        p_cd_date = doc.add_paragraph()
        r_c2 = p_cd_date.add_run("Ngày cấp CCCD: "); r_c2.font.bold = True
        p_cd_date.add_run(owner_cccd_issue_date)

    p_ad = doc.add_paragraph()
    r_a1 = p_ad.add_run("Địa chỉ: "); r_a1.font.bold = True
    p_ad.add_run(owner_address)

    if owner_phone:
        p_ph = doc.add_paragraph()
        r_p1 = p_ph.add_run("Số điện thoại: "); r_p1.font.bold = True
        p_ph.add_run(owner_phone)

    # 6. Official 8-Column Table
    headers = ["TT", "Nội dung", "ĐVT", "Khối\nlượng", "Đơn giá\n(đồng)", "Hệ số", "Thành Tiền\n(đồng)", "Ghi chú"]
    col_widths = [Mm(10), Mm(60), Mm(13), Mm(16), Mm(22), Mm(14), Mm(26), Mm(16)]

    # Categorize items into Roman sections
    all_items = household_data.get("items", [])
    sec_names = household_data.get("section_names", {})
    sec_coeffs = household_data.get("section_coefficients", {})
    active_nm_list = list(household_data.get("active_ngoai_moc_sections", []))

    # Detect active out-of-boundary sections for Section II and III
    nm_ii = sorted(list({str(it.get("section", "")) for it in all_items if str(it.get("section", "")).startswith("II.") and str(it.get("section", "")) != "II.a"} | {s for s in active_nm_list if s.startswith("II.")}))
    nm_iii = sorted(list({str(it.get("section", "")) for it in all_items if str(it.get("section", "")).startswith("III.") and str(it.get("section", "")) != "III.a"} | {s for s in active_nm_list if s.startswith("III.")}))

    has_nm_ii = len(nm_ii) > 0
    has_nm_iii = len(nm_iii) > 0
    is_ngoai_moc_active = has_nm_ii or has_nm_iii

    items_by_cat = {"I": []}
    if has_nm_ii:
        items_by_cat["II.a"] = []
        for s in nm_ii: items_by_cat[s] = []
    else:
        items_by_cat["II"] = []

    if has_nm_iii:
        items_by_cat["III.a"] = []
        for s in nm_iii: items_by_cat[s] = []
    else:
        items_by_cat["III"] = []

    for it in all_items:
        sec = str(it.get("section", ""))
        if is_sec_i(sec):
            items_by_cat["I"].append(it)
        elif is_sec_ii(sec):
            if not has_nm_ii:
                items_by_cat["II"].append(it)
            else:
                target_sec = "II.a" if sec in ("II", "II.a") else sec
                if target_sec in items_by_cat:
                    items_by_cat[target_sec].append(it)
                else:
                    items_by_cat["II.a"].append(it)
        elif is_sec_iii(sec):
            if not has_nm_iii:
                items_by_cat["III"].append(it)
            else:
                target_sec = "III.a" if sec in ("III", "III.a") else sec
                if target_sec in items_by_cat:
                    items_by_cat[target_sec].append(it)
                else:
                    items_by_cat["III.a"].append(it)
        else:
            cat_str = str(it.get("category", "")).lower()
            pl_str = str(it.get("code", "")).lower() + " " + str(it.get("pl", "")).lower()
            name_str = str(it.get("name", "")).lower()
            if "đất" in cat_str or ("đất" in name_str and not ("gạch đá" in name_str or "nền" in name_str or "đào" in name_str)):
                items_by_cat["I"].append(it)
            elif "cây" in cat_str or "hoa màu" in cat_str or "pl02" in pl_str or it.get("pl") == "PL02":
                t_sec = "III.a" if has_nm_iii else "III"
                items_by_cat[t_sec].append(it)
            else:
                t_sec = "II.a" if has_nm_ii else "II"
                items_by_cat[t_sec].append(it)

    section_configs = [("I", sec_names.get("I", "Đất đai"))]
    if has_nm_ii:
        section_configs.append(("II", sec_names.get("II", "Nhà cửa, vật kiến trúc")))
        section_configs.append(("II.a", sec_names.get("II.a", "Nhà cửa, vật kiến trúc (Trong mốc)")))
        for s in nm_ii:
            section_configs.append((s, sec_names.get(s, f"Nhà cửa, vật kiến trúc ({s})")))
    else:
        section_configs.append(("II", sec_names.get("II", "Nhà cửa, vật kiến trúc")))

    if has_nm_iii:
        section_configs.append(("III", sec_names.get("III", "Cây cối, hoa màu")))
        section_configs.append(("III.a", sec_names.get("III.a", "Cây cối, hoa màu (Trong mốc)")))
        for s in nm_iii:
            section_configs.append((s, sec_names.get(s, f"Cây cối, hoa màu ({s})")))
    else:
        section_configs.append(("III", sec_names.get("III", "Cây cối, hoa màu")))

    table_rows_data = []
    default_hs = float(project_info.get("he_so_nha_mac_dinh", 1.0))
    grand_total = 0

    def process_word_sec_items(s_code, items_list):
        s_total = 0
        s_rows = []
        m_count = 0
        a_count = 0
        p_stt = ""
        for it in items_list:
            is_adj = (it.get("type") in ("Điều chỉnh", "Quy cách") or str(it.get("name", "")).startswith(("-", "–", "—", "↳")))
            qty = float(it.get("qty", 0))
            price = float(it.get("price", 0))
            stt_from_it = str(it.get("stt", "")).strip() if it.get("stt") is not None else ""

            if not is_adj:
                m_count += 1
                a_count = 0
                tt_val = stt_from_it if stt_from_it else str(m_count)
                p_stt = tt_val
            else:
                a_count += 1
                if is_sec_i(s_code) or is_sec_ii(s_code):
                    parent_ref = p_stt if p_stt else str(m_count)
                    tt_val = stt_from_it if stt_from_it else f"{parent_ref}.{a_count}"
                else:
                    tt_val = ""

            final_stt = tt_val

            if not is_adj and price == 0:
                is_land = (s_code == "I")
                s_rows.append({
                    "tt": final_stt,
                    "name": it.get("name", ""),
                    "unit": it.get("unit", ""),
                    "qty": format_qty_vn(qty) if (is_land and qty > 0) else "",
                    "price": "",
                    "hs": "",
                    "amount": "",
                    "note": filter_export_note(it.get("note", ""), it.get("qty_expr", "")),
                    "is_adj": False,
                    "is_header_item": s_code.startswith("III")
                })
                continue

            if s_code == "I":
                raw_hs = it.get("he_so")
                if raw_hs is not None and str(raw_hs).strip() != "":
                    try: num_hs = float(str(raw_hs).replace(',', '.'))
                    except ValueError: num_hs = 1.0
                else:
                    num_hs = 1.0
                raw_hs_expr = str(it.get("he_so_expr") or "").strip()
                if raw_hs_expr and any(op in raw_hs_expr for op in ['*', 'x', 'X', '/']):
                    hs_val = raw_hs_expr
                elif num_hs != 1.0:
                    hs_val = format_coefficient(num_hs)
                else:
                    hs_val = ""
                amt = int(it.get("amount_vnd")) if it.get("amount_vnd") is not None else amount_vnd(qty, price, num_hs)
            else:
                raw_hs = it.get("he_so")
                if raw_hs is not None and str(raw_hs).strip() != "":
                    try: num_hs = float(str(raw_hs).replace(',', '.'))
                    except ValueError: num_hs = 1.0
                else:
                    num_hs = 1.0
                raw_hs_expr = str(it.get("he_so_expr") or "").strip()
                if raw_hs_expr and any(op in raw_hs_expr for op in ['*', 'x', 'X', '/']):
                    hs_val = raw_hs_expr
                else:
                    hs_val = format_coefficient(num_hs)
                amt = int(it.get("amount_vnd")) if it.get("amount_vnd") is not None else amount_vnd(qty, price, num_hs)

            if is_sec_ii(s_code):
                is_comp_child = bool(it.get("is_composite_child") or it.get("is_htdd_child"))
                if (not is_adj and price != 0) or (is_adj and is_comp_child):
                    s_total += amt
            else:
                s_total += amt

            s_rows.append({
                "tt": final_stt,
                "name": it.get("name", ""),
                "unit": it.get("unit", ""),
                "qty": format_qty_vn(qty),
                "price": f"{rounded_vnd(price):,}".replace(',', '.'),
                "hs": hs_val,
                "amount": f"{int(amt):,}".replace(',', '.'),
                "note": filter_export_note(it.get("note", ""), it.get("qty_expr", "")),
                "is_adj": is_adj
            })
        return s_total, s_rows

    for sec_code, sec_name in section_configs:
        if has_nm_ii and sec_code == "II":
            tot_ii = 0
            for s in ["II.a"] + nm_ii:
                t_sub, _ = process_word_sec_items(s, items_by_cat.get(s, []))
                tot_ii += t_sub
            grand_total += tot_ii
            table_rows_data.append({
                "is_section_header": True,
                "code": "II",
                "name": sec_name,
                "hs_str": "",
                "total_str": f"{int(tot_ii):,}".replace(',', '.') if (tot_ii != 0) else "-"
            })
            continue

        if has_nm_iii and sec_code == "III":
            tot_iii = 0
            for s in ["III.a"] + nm_iii:
                t_sub, _ = process_word_sec_items(s, items_by_cat.get(s, []))
                tot_iii += t_sub
            grand_total += tot_iii
            table_rows_data.append({
                "is_section_header": True,
                "code": "III",
                "name": sec_name,
                "hs_str": "",
                "total_str": f"{int(tot_iii):,}".replace(',', '.') if (tot_iii != 0) else "-"
            })
            continue

        sec_items = items_by_cat.get(sec_code, [])
        # Bỏ qua phân nhóm ngoài mốc nếu không có mục nào
        is_nm_sub = (sec_code.startswith(("II.", "III.")) and not sec_code.endswith(".a"))
        if is_nm_sub and not sec_items:
            continue

        sec_total, sec_rows = process_word_sec_items(sec_code, sec_items)
        if (is_sec_i(sec_code)
                or (is_sec_ii(sec_code) and not has_nm_ii)
                or (is_sec_iii(sec_code) and not has_nm_iii)):
            grand_total += sec_total

        sec_coeff = sec_coeffs.get(sec_code, 0.5 if sec_code.endswith(".b.2") else (0.7 if sec_code.endswith(".b") else 1.0))
        hs_hdr_str = format_coefficient(sec_coeff) if (sec_coeff != 1.0 and "." in sec_code) else ""
        table_rows_data.append({
            "is_section_header": True,
            "code": sec_code,
            "name": sec_name,
            "hs_str": hs_hdr_str,
            "total_str": f"{int(sec_total):,}".replace(',', '.') if sec_items else "-"
        })
        for r in sec_rows:
            r["is_section_header"] = False
            table_rows_data.append(r)

    # Build Word Table
    tbl = doc.add_table(rows=1 + len(table_rows_data) + 1, cols=8)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False

    # Header Row
    hdr_cells = tbl.rows[0].cells
    for i, (h, w) in enumerate(zip(headers, col_widths)):
        hdr_cells[i].width = w
        set_cell_margins(hdr_cells[i], 80, 80, 60, 60)
        p = hdr_cells[i].paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(h); r.font.bold = True; r.font.size = Pt(9.5)

    # Data Rows
    row_idx = 1
    for rdata in table_rows_data:
        cells = tbl.rows[row_idx].cells
        for i, w in enumerate(col_widths):
            cells[i].width = w
            set_cell_margins(cells[i], 60, 60, 60, 60)

        if rdata.get("is_section_header"):
            # Section Header (e.g. II.a Nhà cửa, vật kiến trúc (Trong mốc))
            p0 = cells[0].paragraphs[0]; p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p0.add_run(rdata["code"]); r.font.bold = True; r.font.size = Pt(9.5)

            p1 = cells[1].paragraphs[0]; p1.alignment = WD_ALIGN_PARAGRAPH.LEFT
            r = p1.add_run(rdata["name"]); r.font.bold = True; r.font.size = Pt(9.5)

            if rdata.get("hs_str"):
                p5 = cells[5].paragraphs[0]; p5.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = p5.add_run(rdata["hs_str"]); r.font.bold = True; r.font.size = Pt(9.5)

            p6 = cells[6].paragraphs[0]; p6.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p6.add_run(rdata["total_str"]); r.font.bold = True; r.font.size = Pt(9.5)
        else:
            p0 = cells[0].paragraphs[0]; p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p0.add_run(rdata["tt"]); r.font.size = Pt(9.5)
            if rdata.get("is_header_item"): r.font.bold = True

            p1 = cells[1].paragraphs[0]; p1.alignment = WD_ALIGN_PARAGRAPH.LEFT
            r = p1.add_run(rdata["name"])
            r.font.size = Pt(9.5)
            if rdata["is_adj"]: r.font.italic = True
            elif rdata.get("is_header_item"): r.font.bold = True

            p2 = cells[2].paragraphs[0]; p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p2.add_run(rdata["unit"]); r.font.size = Pt(9)

            p3 = cells[3].paragraphs[0]; p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p3.add_run(rdata["qty"]); r.font.size = Pt(9.5)

            p4 = cells[4].paragraphs[0]; p4.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p4.add_run(rdata["price"]); r.font.size = Pt(9.5)

            p5 = cells[5].paragraphs[0]; p5.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p5.add_run(rdata["hs"]); r.font.size = Pt(9.5)

            p6 = cells[6].paragraphs[0]; p6.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p6.add_run(rdata["amount"]); r.font.size = Pt(9.5)

            p7 = cells[7].paragraphs[0]; p7.alignment = WD_ALIGN_PARAGRAPH.LEFT
            r = p7.add_run(rdata["note"]); r.font.size = Pt(9)

        row_idx += 1

    # Grand Total Row
    tot_cells = tbl.rows[row_idx].cells
    for i, w in enumerate(col_widths):
        tot_cells[i].width = w
        set_cell_margins(tot_cells[i], 80, 80, 60, 60)

    p_t = tot_cells[1].paragraphs[0]; p_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_tot = p_t.add_run("TỔNG GIÁ TRỊ BỒI THƯỜNG"); r_tot.font.bold = True; r_tot.font.size = Pt(10)

    p_a = tot_cells[6].paragraphs[0]; p_a.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_amt = p_a.add_run(f"{int(grand_total):,}".replace(',', '.')); r_amt.font.bold = True; r_amt.font.size = Pt(10)

    # In words
    p_words = doc.add_paragraph()
    p_words.paragraph_format.space_before = Pt(4)
    p_words.paragraph_format.space_after = Pt(8)
    words_vn = num_to_vietnamese_words(int(grand_total))
    r_w = p_words.add_run(f"Số tiền bằng chữ: {words_vn}")
    r_w.font.bold = True
    r_w.font.italic = True

    # 7. Footers (Option 1: Household Comments, Option 2: Signatures, Option 3: Both)
    footer_mode = project_info.get("footer_mode", "both")

    # Part A: Household Comments (Ảnh 1)
    if footer_mode in ["comments", "both"]:
        p_c_hdr = doc.add_paragraph()
        p_c_hdr.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_c_hdr.paragraph_format.space_before = Pt(6)
        p_c_hdr.paragraph_format.space_after = Pt(4)
        r_ch = p_c_hdr.add_run("Ý KIẾN CỦA HỘ GIA ĐÌNH BỊ ẢNH HƯỞNG")
        r_ch.font.bold = True

        for _ in range(5):
            p_dot = doc.add_paragraph()
            p_dot.paragraph_format.space_before = Pt(1)
            p_dot.paragraph_format.space_after = Pt(2)
            r_d = p_dot.add_run("......................................................................................................................................................")
            r_d.font.size = Pt(9.5)

    # Part B: Council & Leadership Signatures (Ảnh 2)
    if footer_mode in ["signatures", "both"]:
        p_mem_hdr = doc.add_paragraph()
        p_mem_hdr.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_mem_hdr.paragraph_format.space_before = Pt(8)
        p_mem_hdr.paragraph_format.space_after = Pt(4)
        r_mh = p_mem_hdr.add_run("CÁC THÀNH VIÊN THỰC HIỆN")
        r_mh.font.bold = True

        members = project_info.get("members", [])
        if not members:
            members = ["", "", "", ""]

        num_rows = (len(members) + 1) // 2
        if num_rows > 0:
            mem_tbl = doc.add_table(rows=num_rows, cols=2)
            mem_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            mem_tbl.autofit = False
            for r in mem_tbl.rows:
                r.cells[0].width = Mm(85)
                r.cells[1].width = Mm(85)

            for idx, m_name in enumerate(members):
                row_i = idx // 2
                col_i = idx % 2
                disp_m = m_name.strip() if m_name else "........................"
                p = mem_tbl.cell(row_i, col_i).paragraphs[0]
                p.add_run(f"{idx + 1}. {disp_m} .......................;")

        p_sp = doc.add_paragraph(); p_sp.paragraph_format.space_before = Pt(6)

        # Leadership Signatures Table
        sig_tbl = doc.add_table(rows=2, cols=2)
        sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        sig_tbl.autofit = False
        for r in sig_tbl.rows:
            r.cells[0].width = Mm(85)
            r.cells[1].width = Mm(85)

        p = sig_tbl.cell(0, 0).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("LÃNH ĐẠO PHÒNG"); r.font.bold = True

        p = sig_tbl.cell(0, 1).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("GIÁM ĐỐC"); r.font.bold = True

        # Spacer row for physical signature (generous height)
        sig_tbl.rows[1].cells[0].height = Mm(35)
        p = sig_tbl.cell(1, 0).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        lanh_dao = project_info.get("lanh_dao_phong", "Nguyễn Chí Công").strip() or "Nguyễn Chí Công"
        r = p.add_run(f"\n\n\n\n\n{lanh_dao}"); r.font.bold = True

        p = sig_tbl.cell(1, 1).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        giam_doc = project_info.get("giam_doc", "Thân Viết Văn").strip() or "Thân Viết Văn"
        r = p.add_run(f"\n\n\n\n\n{giam_doc}"); r.font.bold = True

    if output_path:
        doc.save(output_path)
        return output_path
    else:
        buf = io.BytesIO()
        doc.save(buf)
        buf.seek(0)
        return buf

def export_household_word(project_data, household_data, output_path):
    p_info = project_data.get("project_info", project_data) if isinstance(project_data, dict) else {}
    return create_compensation_word(household_data, output_path=output_path, project_info=p_info)
