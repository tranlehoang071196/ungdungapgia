import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.comments import Comment
import io
import re
import datetime
import math

from core.models import is_sec_i, is_sec_ii, is_sec_iii
from core.calculator import (
    format_excel_formula,
    filter_export_note,
    amount_vnd,
    format_quantity,
    format_expression_number,
    num_to_words_vn,
    rounded_vnd,
)

# Border styles
thin_line = Side(style="thin", color="000000")
thin_border = Border(left=thin_line, right=thin_line, top=thin_line, bottom=thin_line)

def sanitize_sheet_title(title, max_len=31, existing_titles=None):
    cleaned = re.sub(r'[\\/*?:\[\]]', '', str(title).strip()).strip("'")
    if not cleaned:
        cleaned = "Sheet"
    base = cleaned[:max_len].strip("'") or "Sheet"
    if not existing_titles:
        return base
    existing_lower = {str(t).lower() for t in existing_titles}
    if base.lower() not in existing_lower:
        return base
    for suffix_idx in range(2, 1000):
        suffix = f"_{suffix_idx}"
        cand = f"{base[: max(1, max_len - len(suffix))].strip(chr(39))}{suffix}"
        if cand.lower() not in existing_lower:
            return cand
    return base


def _configure_a4_page_setup(ws, print_title_row=None, landscape=False):
    """Configure A4 print layout so all columns fit cleanly onto 1 page wide."""
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape else ws.ORIENTATION_PORTRAIT
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = 0.35
    ws.page_margins.right = 0.35
    ws.page_margins.top = 0.5
    ws.page_margins.bottom = 0.5
    ws.page_margins.header = 0.25
    ws.page_margins.footer = 0.25
    if print_title_row is not None:
        ws.print_title_rows = f"{print_title_row}:{print_title_row}"


def write_text_cell(ws, row, column, value):
    """Write user supplied content as literal text, even when it starts with '='."""
    cell = ws.cell(row=row, column=column, value="" if value is None else str(value))
    cell.data_type = "s"
    return cell


def write_formula_or_numeric_value(cell, value, source_expression=""):
    """Keep an Excel formula when present; otherwise write the current numeric value."""
    if cell.data_type != "f":
        cell.value = float(value)
    if source_expression:
        cell.comment = Comment(str(source_expression), "Biểu thức nhập liệu")


def enable_formula_recalculation(workbook):
    """Ask spreadsheet apps to recalculate formulas when the workbook opens."""
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcOnSave = True

# =============================================================================
# POPULATE OFFICIAL 8-COLUMN APPRAISAL SHEET FOR A HOUSEHOLD
# =============================================================================
def populate_household_sheet(ws, household_data, project_info=None):
    if project_info is None:
        project_info = {}

    font_family = "Times New Roman"
    # Thể thức theo Nghị định 30/2020/NĐ-CP:
    # - Tên cơ quan chủ quản (dòng 1): Cỡ 12 - 13, in đứng
    # - Tên cơ quan lập (dòng 2): Cỡ 12 - 13, in đậm
    # - Quốc hiệu (dòng 1): Cỡ 12 - 13, in hoa, đậm
    # - Tiêu ngữ (dòng 2): Cỡ 13 - 14, chữ in thường, đậm
    # - Số ký hiệu: Cỡ 13, đứng
    # - Tên loại văn bản / Tiêu đề: Cỡ 14 - 15, in hoa, đậm
    font_qh = Font(name=font_family, size=13, bold=True)
    font_tn = Font(name=font_family, size=14, bold=True)
    font_cq_tren = Font(name=font_family, size=13)
    font_cq_lap = Font(name=font_family, size=13, bold=True)
    font_so = Font(name=font_family, size=13)
    font_title = Font(name=font_family, size=15, bold=True)
    font_project = Font(name=font_family, size=13, bold=True)
    font_cite = Font(name=font_family, size=13, italic=True)

    # Nội dung toàn bộ size 13
    font_regular = Font(name=font_family, size=13)
    font_bold = Font(name=font_family, size=13, bold=True)
    font_italic = Font(name=font_family, size=13, italic=True)

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_center_nowrap = Alignment(horizontal="center", vertical="center", wrap_text=False)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center")

    ws.views.sheetView[0].showGridLines = True

    # 1. Top Headers (UBND Tỉnh / Quốc hiệu - Chuẩn Nghị định 30)
    co_quan_cap_tren = project_info.get("co_quan_cap_tren", "UBND TỈNH HÀ TĨNH").strip().upper()
    don_vi_lap = project_info.get("don_vi_lap", "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH").strip().upper()
    so_bbag_template = project_info.get("so_bbag_template", ".../BBAG-HHT").strip()

    ws.merge_cells("A1:D1")
    write_text_cell(ws, 1, 1, co_quan_cap_tren)
    ws["A1"].font = font_cq_tren
    ws["A1"].alignment = align_center

    ws.merge_cells("E1:H1")
    ws["E1"] = "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"
    ws["E1"].font = font_qh
    ws["E1"].alignment = align_center

    ws.merge_cells("A2:D2")
    write_text_cell(ws, 2, 1, don_vi_lap)
    ws["A2"].font = font_cq_lap
    ws["A2"].alignment = align_center

    ws.merge_cells("E2:H2")
    ws["E2"] = "Độc lập - Tự do - Hạnh phúc"
    ws["E2"].font = font_tn
    ws["E2"].alignment = align_center

    ws.merge_cells("A3:D3")
    proj_bbag = str(project_info.get("so_bbag_template") or so_bbag_template or "").strip()
    hh_bbag = str(household_data.get("bbag_num") or household_data.get("bbag_info") or "").strip()
    if not hh_bbag or hh_bbag.startswith("..."):
        bbag_num = proj_bbag or hh_bbag or ".../BBAG-HHT"
    else:
        bbag_num = hh_bbag
    ws["A3"] = f"Số: {bbag_num}"
    ws["A3"].font = font_so
    ws["A3"].alignment = align_center

    # 2. Document Title & Project Name
    doc_title = project_info.get("doc_title", "BIÊN BẢN ÁP GIÁ BỒI THƯỜNG CÔNG KHAI LẤY Ý KIẾN").strip().upper()
    project_name = project_info.get("project_name", "Dự án Bồi thường, hỗ trợ & TĐC trên địa bàn tỉnh Hà Tĩnh").strip()

    ws.merge_cells("A5:H5")
    write_text_cell(ws, 5, 1, doc_title)
    ws["A5"].font = font_title
    ws["A5"].alignment = align_center
    ws.row_dimensions[5].height = 28

    ws.merge_cells("A6:H6")
    ws["A6"] = f"Dự án: {project_name}"
    ws["A6"].font = font_project
    ws["A6"].alignment = align_center
    ws.row_dimensions[6].height = 26

    # 3. Legal Citations (Tất cả căn cứ gộp trong đúng 1 ô excel duy nhất có wrap text)
    citations = (
        project_info.get("legal_citations")
        or project_info.get("citations")
        or project_info.get("can_cu_phap_ly")
        or []
    )
    if isinstance(citations, str):
        citations = [c.strip() for c in citations.split("\n") if c.strip()]
    if not citations:
        citations = [
            "- Căn cứ Luật Đất đai ngày 18/01/2024;",
            "- Căn cứ Nghị định số 88/2024/NĐ-CP ngày 15/7/2024 của Chính phủ về bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất;",
            "- Căn cứ Quyết định số 24/2024/QĐ-UBND ngày 18/10/2024 của UBND tỉnh Hà Tĩnh về việc ban hành quy định về bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất trên địa bàn tỉnh Hà Tĩnh;",
            "- Căn cứ Quyết định số 99/2026/QĐ-UBND ngày 08/12/2026 của UBND tỉnh Hà Tĩnh ban hành Đơn giá bồi thường thiệt hại thực tế về nhà, nhà ở, công trình xây dựng và Quyết định số 46/2025/QĐ-UBND ngày 14/8/2025 của UBND tỉnh Hà Tĩnh (phần cây trồng, vật nuôi);",
            "- Căn cứ Quyết định số 43/QĐ-UBND ngày 24/7/2025 của UBND tỉnh Sửa đổi, bổ sung quy định ban hành kèm theo các Quyết định quy định thi hành Luật Đất đai."
        ]

    cur_r = 8
    all_cites_str = "\n".join(citations)
    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    cite_cell = ws[f"A{cur_r}"]
    cite_cell.value = all_cites_str
    cite_cell.data_type = "s"
    cite_cell.font = font_cite
    cite_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    est_cite_lines = sum(max(1, math.ceil(len(c.strip()) / 92)) for c in citations if c.strip())
    ws.row_dimensions[cur_r].height = max(28, est_cite_lines * 19 + 10)
    cur_r += 1

    # 4. BBKĐ & Council info
    proj_bbkd = str(project_info.get("so_bbkd_template") or "").strip()
    hh_bbkd = str(household_data.get("bbkd_info") or household_data.get("so_bbkd") or "").strip()
    if not hh_bbkd or hh_bbkd.startswith("...") or "ADB" in hh_bbkd or "AFD" in hh_bbkd:
        bbkd_str = proj_bbkd or hh_bbkd or ".../BBKĐ-HHT ngày .../..."
    else:
        bbkd_str = hh_bbkd
    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Căn cứ Biên bản kiểm đếm số: {bbkd_str}"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    council_name = project_info.get("council_name", f"Hội đồng bồi thường Dự án {project_name}").strip()
    calc_date_str = household_data.get("calc_date") or datetime.date.today().strftime("%d/%m/%Y")
    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Hôm nay, ngày {calc_date_str} {council_name} tiến hành áp giá bồi thường, hỗ trợ đối với diện tích đất, số lượng tài sản của:"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    # 5. Household Info
    owner_name = household_data.get("owner_name", "Hộ gia đình").strip()
    owner_cccd = household_data.get("owner_cccd", "").strip()
    owner_cccd_issue_date = household_data.get("owner_cccd_issue_date", "").strip()
    owner_address = household_data.get("owner_address", "Hà Tĩnh").strip()
    owner_phone = household_data.get("owner_phone", "").strip()

    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Hộ ông (bà): {owner_name}"
    ws[f"A{cur_r}"].font = font_bold
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"CCCD: {owner_cccd}"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Ngày cấp CCCD: {owner_cccd_issue_date}"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Địa chỉ: {owner_address}"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    # Thêm dòng Số điện thoại ngay dưới Địa chỉ
    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    ws[f"A{cur_r}"] = f"Số điện thoại: {owner_phone}"
    ws[f"A{cur_r}"].font = font_regular
    ws[f"A{cur_r}"].alignment = align_left
    cur_r += 1

    cur_r += 1

    # 6. Table Header (8 Official Columns - Cỡ chữ 13 đậm, Khối lượng 2 dòng)
    headers = [
        "TT",
        "Nội dung",
        "ĐVT",
        "Khối\nlượng",
        "Đơn giá\n(đồng)",
        "Hệ số",
        "Thành tiền\n(đồng)",
        "Ghi chú"
    ]
    tbl_hdr_row = cur_r
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=tbl_hdr_row, column=col_idx, value=h)
        cell.font = font_bold
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    # Allow Excel to naturally AutoFit header row height for 2-line headers (no customHeight lock)

    cur_r += 1

    # 7. Categorize Items into Roman Numeral Sections
    # 7. Categorize Items into Roman Numeral Sections
    all_items = household_data.get("items", [])
    sec_names = household_data.get("section_names", {})
    sec_coeffs = household_data.get("section_coefficients", {})
    active_nm_list = list(household_data.get("active_ngoai_moc_sections", []))

    # Detect active out-of-boundary sections for Section II and III
    nm_ii = sorted(list({str(it.get("section", "")) for it in all_items if str(it.get("section", "")).startswith("II.") and str(it.get("section", "")) != "II.a"} | {s for s in active_nm_list if s.startswith("II.")}))
    nm_iii = sorted(list({str(it.get("section", "")) for it in all_items if str(it.get("section", "")).startswith("III.") and str(it.get("section", "")) != "III.a"} | {s for s in active_nm_list if s.startswith("III.")}))

    has_nm_ii = len(nm_ii) > 0
    has_nm_iii = len(nm_iii) > 0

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

    subtotal_rows = []
    max_stt_len = 2
    row_ii = None
    row_iii = None
    sub_rows_ii = []
    sub_rows_iii = []

    for sec_code, sec_name in section_configs:
        sec_items = items_by_cat.get(sec_code, [])
        # Bỏ qua dòng phân nhóm ngoài mốc nếu không có mục nào
        is_nm_sub = (sec_code.startswith(("II.", "III.")) and not sec_code.endswith(".a"))
        if is_nm_sub and not sec_items:
            continue

        sec_hdr_row = cur_r
        c_tt = write_text_cell(ws, sec_hdr_row, 1, sec_code)
        c_nd = write_text_cell(ws, sec_hdr_row, 2, sec_name)
        c_dvt = ws.cell(row=sec_hdr_row, column=3, value="")
        c_sl = ws.cell(row=sec_hdr_row, column=4, value="")
        c_dg = ws.cell(row=sec_hdr_row, column=5, value="")

        sec_coeff = sec_coeffs.get(sec_code, 0.5 if sec_code.endswith(".b.2") else (0.7 if sec_code.endswith(".b") else 1.0))
        c_hs_val = sec_coeff if (sec_coeff != 1.0 and "." in sec_code) else ""
        c_hs = ws.cell(row=sec_hdr_row, column=6, value=c_hs_val)
        if c_hs_val != "":
            c_hs.number_format = "0.0#"

        c_ttien = ws.cell(row=sec_hdr_row, column=7)
        c_gc = ws.cell(row=sec_hdr_row, column=8, value="")

        for c in [c_tt, c_nd, c_dvt, c_sl, c_dg, c_hs, c_ttien, c_gc]:
            c.font = font_bold
            c.border = thin_border
        c_tt.alignment = align_center_nowrap
        c_nd.alignment = align_left
        c_ttien.alignment = align_right

        if has_nm_ii and sec_code == "II":
            row_ii = sec_hdr_row
            subtotal_rows.append(f"G{sec_hdr_row}")
            cur_r += 1
            continue

        if has_nm_iii and sec_code == "III":
            row_iii = sec_hdr_row
            subtotal_rows.append(f"G{sec_hdr_row}")
            cur_r += 1
            continue

        if has_nm_ii and sec_code.startswith("II."):
            sub_rows_ii.append(f"G{sec_hdr_row}")
        elif not has_nm_ii and sec_code == "II":
            subtotal_rows.append(f"G{sec_hdr_row}")

        if has_nm_iii and sec_code.startswith("III."):
            sub_rows_iii.append(f"G{sec_hdr_row}")
        elif not has_nm_iii and sec_code == "III":
            subtotal_rows.append(f"G{sec_hdr_row}")

        if sec_code == "I":
            subtotal_rows.append(f"G{sec_hdr_row}")

        cur_r += 1

        if not sec_items:
            c_ttien.value = "-"
            continue

        main_counter = 0
        adj_counter = 0
        current_parent_stt = ""
        start_item_row = cur_r
        main_item_rows = []
        sec2_sum_rows = []
        current_parent_is_composite = False
        for it_idx, it in enumerate(sec_items):
            is_adj = (it.get("type") in ("Điều chỉnh", "Quy cách", "Hỗ trợ di dời") or str(it.get("name", "")).startswith(("-", "–", "—", "↳")))
            qty = float(it.get("qty", 0))
            price = float(it.get("price", 0))
            stt_from_it = str(it.get("stt", "")).strip() if it.get("stt") is not None else ""

            if not is_adj:
                main_counter += 1
                adj_counter = 0
                main_item_rows.append(cur_r)
                tt_val = stt_from_it if stt_from_it else str(main_counter)
                current_parent_stt = tt_val
            else:
                adj_counter += 1
                if is_sec_i(sec_code) or is_sec_ii(sec_code):
                    parent_ref = current_parent_stt if current_parent_stt else str(main_counter)
                    tt_val = stt_from_it if stt_from_it else f"{parent_ref}.{adj_counter}"
                else:
                    tt_val = ""

            final_stt = tt_val
            if final_stt:
                max_stt_len = max(max_stt_len, len(str(final_stt)))
            c1 = write_text_cell(ws, cur_r, 1, final_stt)
            c2 = write_text_cell(ws, cur_r, 2, it.get("name", ""))
            c3 = write_text_cell(ws, cur_r, 3, it.get("unit", ""))

            default_sec_hs = float(project_info.get("he_so_nha_mac_dinh", 1.0)) if (is_sec_ii(sec_code) and project_info) else 1.0

            raw_hs = it.get("he_so")
            try:
                parsed_hs = float(str(raw_hs).replace(',', '.')) if raw_hs is not None and str(raw_hs).strip() not in ("", "None") else default_sec_hs
            except ValueError:
                parsed_hs = default_sec_hs

            raw_parent_hs = it.get("parent_he_so")
            try:
                parsed_parent_hs = float(str(raw_parent_hs).replace(',', '.')) if raw_parent_hs is not None and str(raw_parent_hs).strip() not in ("", "None") else default_sec_hs
            except ValueError:
                parsed_parent_hs = default_sec_hs

            it_name = str(it.get("name", ""))
            is_he_so_adj = (
                is_adj and price == 0 and (
                    parsed_hs != 1.0
                    or parsed_parent_hs != 1.0
                    or bool(re.search(r'\b[Kk]\s*=\s*[\d,\.]+|\bhệ\s*số\b', it_name, re.IGNORECASE))
                )
            )

            # Look ahead for child adjustments if this is a main item
            child_adj_rows = []
            merged_adj_rows = []
            if not is_adj:
                for k in range(it_idx + 1, len(sec_items)):
                    next_it = sec_items[k]
                    is_next_adj = (next_it.get("type") in ("Điều chỉnh", "Quy cách", "Hỗ trợ di dời") or str(next_it.get("name", "")).startswith(("-", "–", "—", "↳")))
                    if not is_next_adj:
                        break
                    child_row = cur_r + (k - it_idx)
                    child_adj_rows.append(child_row)
                    if not next_it.get("included_in_total", False):
                        merged_adj_rows.append(child_row)

            is_composite_parent = (
                not is_adj and price == 0 and len(child_adj_rows) > 0 and (
                    bool(it.get("is_composite_parent"))
                    or bool(it.get("is_composite_tree_parent"))
                    or sec_code.startswith("III")
                    or "di dời" in it_name.lower()
                    or it.get("code") == "HTDD"
                )
            )
            if not is_adj:
                current_parent_is_composite = is_composite_parent

            is_composite_child = (
                bool(it.get("is_composite_child"))
                or bool(it.get("is_htdd_child"))
                or (is_adj and current_parent_is_composite)
            )

            is_unpriced = (
                price == 0
                and not str(it.get("price_expr", "")).strip()
                and not is_composite_parent
                and not is_he_so_adj
            )

            if is_sec_ii(sec_code):
                if not is_adj and not is_composite_parent:
                    if price != 0 or is_unpriced:
                        sec2_sum_rows.append(cur_r)
                elif is_adj and (is_composite_child or it.get("included_in_total", False)):
                    if price != 0 or is_unpriced:
                        sec2_sum_rows.append(cur_r)

            if is_composite_parent:
                # Mục chính nhóm cây cối / quy cách có giá 0 ở dòng cha
                c4_val = ""
                c4 = ws.cell(row=cur_r, column=4, value="")
                c5_val = ""
                c5 = ws.cell(row=cur_r, column=5, value="")
                c6_val = ""
                c6 = ws.cell(row=cur_r, column=6, value="")
                c7 = ws.cell(row=cur_r, column=7, value="")
            elif is_he_so_adj:
                # Dòng quy cách / điều chỉnh áp giá bằng hệ số (giá 0 ở dòng con, tiền đã tính ở dòng chính hoặc nhân hệ số)
                qty_expr = str(it.get("qty_expr", "")).strip()
                c4_formula = format_excel_formula(qty_expr)
                c4_val = c4_formula if c4_formula else (float(qty) if qty != 0 else "")
                c4 = ws.cell(row=cur_r, column=4, value=c4_val)
                c5_val = 0
                c5 = ws.cell(row=cur_r, column=5, value=c5_val)
                raw_hs_expr = str(it.get("he_so_expr", "")).strip()
                if raw_hs_expr and any(op in raw_hs_expr for op in ['*', '+', '-', 'x', 'X', '/']):
                    c6_val = format_excel_formula(raw_hs_expr)
                else:
                    c6_val = parsed_hs if parsed_hs != 1.0 else (parsed_parent_hs if parsed_parent_hs != 1.0 else default_sec_hs)
                c6 = ws.cell(row=cur_r, column=6, value=c6_val)
                c7 = ws.cell(row=cur_r, column=7, value="")
            elif is_unpriced:
                # Dòng chưa áp giá: giữ nguyên số lượng kiểm kê, để trống đơn giá, hệ số theo mặc định dự án, thành tiền có công thức tự tính
                qty_expr = str(it.get("qty_expr", "")).strip()
                c4_formula = format_excel_formula(qty_expr)
                if c4_formula:
                    c4_val = c4_formula
                else:
                    c4_val = float(qty) if qty != 0 else ""
                c4 = ws.cell(row=cur_r, column=4, value=c4_val)
                c5_val = ""
                c5 = ws.cell(row=cur_r, column=5, value="")

                if sec_code == "I":
                    raw_hs_expr = str(it.get("he_so_expr", "")).strip()
                    if raw_hs_expr and any(op in raw_hs_expr for op in ['*', '+', '-', 'x', 'X', '/']):
                        c6_formula = format_excel_formula(raw_hs_expr)
                        c6_val = c6_formula if c6_formula else raw_hs_expr
                    elif parsed_hs != 1.0:
                        c6_val = parsed_hs
                    else:
                        c6_val = ""
                else:
                    raw_hs_expr = str(it.get("he_so_expr", "")).strip()
                    if raw_hs_expr and any(op in raw_hs_expr for op in ['*', '+', '-', 'x', 'X', '/']):
                        c6_formula = format_excel_formula(raw_hs_expr)
                        c6_val = c6_formula if c6_formula else raw_hs_expr
                    else:
                        raw_hs = it.get("he_so")
                        if raw_hs is not None and str(raw_hs).strip() not in ("", "None"):
                            try: c6_val = float(str(raw_hs).replace(',', '.'))
                            except ValueError: c6_val = default_sec_hs
                        else:
                            c6_val = default_sec_hs

                c6 = ws.cell(row=cur_r, column=6, value=c6_val if c6_val != "" else "")
                c7 = ws.cell(row=cur_r, column=7)
                c7.value = f"=IF(E{cur_r}=\"\",\"\",ROUND(IF(F{cur_r}<>\"\",D{cur_r}*E{cur_r}*F{cur_r},D{cur_r}*E{cur_r}),0))"
            else:
                # Quantity (Support formula =5*6 or 5x6 or nested brackets)
                qty_expr = str(it.get("qty_expr", "")).strip()
                c4_formula = format_excel_formula(qty_expr)
                if c4_formula:
                    c4_val = c4_formula
                else:
                    c4_val = float(qty)

                c4 = ws.cell(row=cur_r, column=4, value=c4_val)

                if merged_adj_rows and is_sec_ii(sec_code) and it.get("pricing_mode", 1) == 1:
                    # Show calculation formula referencing ONLY merged same-quantity child adjustments (e.g. =730000+E22+E23)
                    raw_base_expr = str(it.get("price_expr", "")).strip()
                    base_formula = format_excel_formula(raw_base_expr) if raw_base_expr else None
                    if base_formula:
                        c5_val = f"{base_formula}" + "".join(f"+E{r}" for r in merged_adj_rows)
                    else:
                        base_p = it.get("base_price")
                        if base_p is None or float(base_p) == 0:
                            base_p = float(it.get("price", 0)) - sum(
                                float(sec_items[k].get("price", 0))
                                for k in range(it_idx + 1, it_idx + 1 + len(child_adj_rows))
                                if not sec_items[k].get("included_in_total", False)
                            )
                        base_p = float(base_p)
                        if base_p == int(base_p):
                            bp_str = str(amount_vnd(1, base_p))
                        else:
                            bp_str = format_expression_number(base_p).replace(",", ".")
                        c5_val = f"={bp_str}" + "".join(f"+E{r}" for r in merged_adj_rows)
                else:
                    # Price (Support formula =20000*2.5 or 20000x2.5)
                    price_expr = str(it.get("price_expr", "")).strip()
                    c5_formula = format_excel_formula(price_expr)
                    if c5_formula:
                        if "%" in c5_formula and not c5_formula.upper().startswith("=ROUND("):
                            c5_val = f"=ROUND({c5_formula[1:]},0)"
                        else:
                            c5_val = c5_formula
                    else:
                        c5_val = float(price)

                c5 = ws.cell(row=cur_r, column=5, value=c5_val)

                # Use the same stored coefficient as the application total.
                if sec_code == "I":
                    raw_hs_expr = str(it.get("he_so_expr", "")).strip()
                    if raw_hs_expr and any(op in raw_hs_expr for op in ['*', '+', '-', 'x', 'X', '/']):
                        c6_formula = format_excel_formula(raw_hs_expr)
                        c6_val = c6_formula if c6_formula else raw_hs_expr
                    elif parsed_hs != 1.0:
                        c6_val = parsed_hs
                    else:
                        c6_val = ""
                else:
                    raw_hs_expr = str(it.get("he_so_expr", "")).strip()
                    if raw_hs_expr and any(op in raw_hs_expr for op in ['*', '+', '-', 'x', 'X', '/']):
                        c6_formula = format_excel_formula(raw_hs_expr)
                        c6_val = c6_formula if c6_formula else raw_hs_expr
                    else:
                        raw_hs = it.get("he_so")
                        if raw_hs is not None and str(raw_hs).strip() not in ("", "None"):
                            try: c6_val = float(str(raw_hs).replace(',', '.'))
                            except ValueError: c6_val = default_sec_hs
                        else:
                            c6_val = default_sec_hs

                c6 = ws.cell(row=cur_r, column=6, value=c6_val if c6_val != "" else "")

                # Amount formula: =D*E*F (or =D*E if F empty)
                c7 = ws.cell(row=cur_r, column=7)
                if c6_val != "":
                    c7.value = f"=ROUND(D{cur_r}*E{cur_r}*F{cur_r},0)"
                else:
                    if sec_code == "I":
                        c7.value = f"=ROUND(IF(F{cur_r}<>\"\",D{cur_r}*E{cur_r}*F{cur_r},D{cur_r}*E{cur_r}),0)"
                    else:
                        c7.value = f"=ROUND(D{cur_r}*E{cur_r},0)"

            if not is_composite_parent:
                if c4_val not in (None, ""):
                    write_formula_or_numeric_value(c4, qty, it.get("qty_expr", ""))
                else:
                    c4.value = None
                if is_unpriced:
                    c5.value = None
                else:
                    write_formula_or_numeric_value(c5, price, it.get("price_expr", ""))
                if c6_val in (None, ""):
                    c6.value = None
                else:
                    hs_num = c6_val if isinstance(c6_val, (int, float)) else parsed_hs
                    write_formula_or_numeric_value(c6, hs_num, it.get("he_so_expr", ""))
                    c6.number_format = "General"

            clean_note = filter_export_note(it.get("note", ""), it.get("qty_expr", ""))
            c8 = write_text_cell(ws, cur_r, 8, clean_note)

            # Styling: Mục cây cối, hoa màu (Mục III): toàn bộ dùng font_regular
            # Các mục chính ở Mục I, II (kể cả Hỗ trợ di dời): font_regular như mục chính bình thường
            # Mục con/điều chỉnh: font_italic
            if sec_code.startswith("III"):
                item_font = font_regular
            else:
                item_font = font_italic if is_adj else font_regular
            yellow_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
            for cell_obj in [c1, c2, c3, c4, c5, c6, c7, c8]:
                cell_obj.font = item_font
                cell_obj.border = thin_border
                if is_unpriced:
                    cell_obj.fill = yellow_fill

            c1.alignment = align_center_nowrap
            c2.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=0)
            c3.alignment = align_center
            c4.alignment = align_center
            c5.alignment = align_right
            c6.alignment = align_center
            c7.alignment = align_right
            c8.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

            # Number formats
            if is_composite_parent:
                pass
            elif is_he_so_adj:
                if c4_val != "":
                    c4.number_format = "General"
                c5.number_format = "#,##0"
                if c6_val != "":
                    c6.number_format = "General" if c6.data_type != "s" else "@"
            elif is_unpriced:
                if c4_val is not None and c4_val != "":
                    c4.number_format = "General"
                c5.number_format = "#,##0"
                if c6_val != "":
                    c6.number_format = "General" if c6.data_type != "s" else "@"
                c7.number_format = "#,##0"
            else:
                c4.number_format = "General"
                c5.number_format = "#,##0"
                if c6_val != "":
                    c6.number_format = "General" if c6.data_type != "s" else "@"
                c7.number_format = "#,##0"

            # Allow Excel to naturally AutoFit row height based on wrap_text=True
            # (Setting ws.row_dimensions[cur_r].height locks customHeight="1", which disables Excel's native AutoFit)

            cur_r += 1

        end_item_row = cur_r - 1
        if is_sec_ii(sec_code) and sec2_sum_rows:
            # User requirement:
            # "đơn giá sẽ là đơn giá sau khi cộng trừ các mục điều chỉnh,
            #  số tiền mục chính và mục điều chỉnh vẫn nhân ra như thường.
            #  Chỉ khác khi tính tổng Thành tiền chỉ cộng những mục chính lại.
            #  Mấy cái hỗ trợ di dời vẫn để mục Hỗ trợ di dời sau đó ghi từng mục ở dưới,
            #  ý lúc nãy của mình khi cộng thì cộng từng mục hỗ trợ di dời"
            ranges = []
            i = 0
            while i < len(sec2_sum_rows):
                start = sec2_sum_rows[i]
                end = start
                while i + 1 < len(sec2_sum_rows) and sec2_sum_rows[i + 1] == end + 1:
                    end = sec2_sum_rows[i + 1]
                    i += 1
                if start == end:
                    ranges.append(f"G{start}")
                else:
                    ranges.append(f"G{start}:G{end}")
                i += 1
            c_ttien.value = f"=SUM({','.join(ranges)})"
        else:
            c_ttien.value = f"=SUM(G{start_item_row}:G{end_item_row})"

        c_ttien.number_format = "#,##0"

    if has_nm_ii and row_ii is not None:
        c_ii = ws.cell(row=row_ii, column=7)
        c_ii.font = font_bold
        c_ii.border = thin_border
        c_ii.alignment = align_right
        c_ii.number_format = "#,##0"
        if sub_rows_ii:
            c_ii.value = f"=SUM({','.join(sub_rows_ii)})"
        else:
            c_ii.value = "-"

    if has_nm_iii and row_iii is not None:
        c_iii = ws.cell(row=row_iii, column=7)
        c_iii.font = font_bold
        c_iii.border = thin_border
        c_iii.alignment = align_right
        c_iii.number_format = "#,##0"
        if sub_rows_iii:
            c_iii.value = f"=SUM({','.join(sub_rows_iii)})"
        else:
            c_iii.value = "-"

    # 8. Grand Total Row
    tot_row = cur_r
    ws.merge_cells(f"A{tot_row}:F{tot_row}")
    ws[f"A{tot_row}"] = "TỔNG GIÁ TRỊ BỒI THƯỜNG"
    ws[f"A{tot_row}"].font = font_bold
    ws[f"A{tot_row}"].alignment = align_center

    c_tot = ws.cell(row=tot_row, column=7)
    valid_subtotals = [r for r in subtotal_rows if ws[r].value != "-"]
    if valid_subtotals:
        c_tot.value = "=" + "+".join(valid_subtotals)
    else:
        c_tot.value = 0
    c_tot.font = font_bold
    c_tot.alignment = align_right
    c_tot.number_format = "#,##0"

    ws.cell(row=tot_row, column=8, value="")
    for col_i in range(1, 9):
        ws.cell(row=tot_row, column=col_i).border = thin_border
    ws.row_dimensions[tot_row].height = 28

    cur_r += 1
    hh_total_val = household_data.get("total_amount", 0)
    words_str = num_to_words_vn(rounded_vnd(hh_total_val))
    ws.merge_cells(f"A{cur_r}:H{cur_r}")
    write_text_cell(ws, cur_r, 1, f"Bằng chữ: {words_str}")
    ws[f"A{cur_r}"].font = font_italic
    ws[f"A{cur_r}"].alignment = align_left
    ws.row_dimensions[cur_r].height = 24

    cur_r += 2  # Spacer row directly before Footers

    # 9. Footers (Option 1: Household Comments, Option 2: Signatures, Option 3: Both)
    footer_mode = project_info.get("footer_mode", "both") # "comments", "signatures", "both"

    # Part A: Household Comments (Ảnh 1)
    if footer_mode in ["comments", "both"]:
        ws.merge_cells(f"A{cur_r}:H{cur_r}")
        ws[f"A{cur_r}"] = "Ý KIẾN CỦA HỘ GIA ĐÌNH BỊ ẢNH HƯỞNG"
        ws[f"A{cur_r}"].font = font_bold
        ws[f"A{cur_r}"].alignment = align_center
        cur_r += 1

        dot_str = "." * 115
        for _ in range(5):
            ws.merge_cells(f"A{cur_r}:H{cur_r}")
            ws[f"A{cur_r}"] = dot_str
            ws[f"A{cur_r}"].font = font_regular
            ws[f"A{cur_r}"].alignment = align_left
            cur_r += 1

        cur_r += 1

    # Part B: Council & Leadership Signatures (Ảnh 2)
    if footer_mode in ["signatures", "both"]:
        cur_r += 1
        ws.merge_cells(f"A{cur_r}:H{cur_r}")
        ws[f"A{cur_r}"] = "CÁC THÀNH VIÊN THỰC HIỆN"
        ws[f"A{cur_r}"].font = font_bold
        ws[f"A{cur_r}"].alignment = align_center
        ws.row_dimensions[cur_r].height = 26
        cur_r += 1

        members = project_info.get("members", [])
        if not members:
            members = ["", "", "", ""]

        for i in range(0, len(members), 2):
            m_left = members[i].strip() if members[i] else "........................"
            ws.merge_cells(f"A{cur_r}:D{cur_r}")
            ws[f"A{cur_r}"] = f"{i+1}. {m_left} .......................;"
            ws[f"A{cur_r}"].font = font_regular
            ws[f"A{cur_r}"].alignment = Alignment(horizontal="left", vertical="center", indent=2)
            ws.row_dimensions[cur_r].height = 22

            if i + 1 < len(members):
                m_right = members[i+1].strip() if members[i+1] else "........................"
                ws.merge_cells(f"E{cur_r}:H{cur_r}")
                ws[f"E{cur_r}"] = f"{i+2}. {m_right} .......................;"
                ws[f"E{cur_r}"].font = font_regular
                ws[f"E{cur_r}"].alignment = Alignment(horizontal="left", vertical="center", indent=2)
            cur_r += 1
        cur_r += 1

        # Leadership Signatures
        ws.merge_cells(f"A{cur_r}:D{cur_r}")
        ws[f"A{cur_r}"] = "LÃNH ĐẠO PHÒNG"
        ws[f"A{cur_r}"].font = font_bold
        ws[f"A{cur_r}"].alignment = align_center
        ws.row_dimensions[cur_r].height = 26

        ws.merge_cells(f"E{cur_r}:H{cur_r}")
        ws[f"E{cur_r}"] = "GIÁM ĐỐC"
        ws[f"E{cur_r}"].font = font_bold
        ws[f"E{cur_r}"].alignment = align_center

        # 5 blank rows (added 2 rows) for ample physical signing & stamping room
        for s_i in range(1, 6):
            ws.row_dimensions[cur_r + s_i].height = 20
        cur_r += 6

        lanh_dao = str(project_info.get("lanh_dao_phong", "Nguyễn Chí Công") if "lanh_dao_phong" in project_info else "Nguyễn Chí Công").strip()
        giam_doc = str(project_info.get("giam_doc", "Thân Viết Văn") if "giam_doc" in project_info else "Thân Viết Văn").strip()

        ws.merge_cells(f"A{cur_r}:D{cur_r}")
        write_text_cell(ws, cur_r, 1, lanh_dao)
        ws[f"A{cur_r}"].font = font_bold
        ws[f"A{cur_r}"].alignment = align_center
        ws.row_dimensions[cur_r].height = 26

        ws.merge_cells(f"E{cur_r}:H{cur_r}")
        write_text_cell(ws, cur_r, 5, giam_doc)
        ws[f"E{cur_r}"].font = font_bold
        ws[f"E{cur_r}"].alignment = align_center

    # Column Widths & Autofit (Cột C, D, E, F, G tự động co giãn vừa khít theo nội dung và tiêu đề 2 dòng)
    all_items = household_data.get("items", [])
    if not all_items and "blocks" in household_data:
        all_items = []
        for b in household_data.get("blocks", []):
            all_items.append(b)
            for adj in b.get("adjustments", []):
                all_items.append(adj)

    # Cột C: ĐVT (Autofit theo header và nội dung ĐVT lớn nhất)
    max_len_c = max(len(line) for line in "ĐVT".split("\n"))
    for it in all_items:
        u = str(it.get("unit", "")).strip()
        if u:
            max_len_c = max(max_len_c, len(u))
    col_c_width = round(max(8.0, max_len_c + 3.0), 1)

    # Cột D: Khối\nlượng (Chỉ tính theo độ dài số hiển thị trong ô, không tính chuỗi công thức)
    max_len_d = max(len(line) for line in "Khối\nlượng".split("\n"))
    for it in all_items:
        qty = float(it.get("qty", 0))
        price = float(it.get("price", 0))
        is_adj = (it.get("type") in ("Điều chỉnh", "Quy cách") or str(it.get("name", "")).startswith(("-", "–", "—", "↳")))
        if price == 0 and not is_adj:
            continue
        s_q = format_quantity(qty)
        max_len_d = max(max_len_d, len(s_q))
    col_d_width = round(max(10.0, max_len_d + 3.5), 1)

    # Cột E: Đơn giá\n(đồng) (Autofit theo đơn giá lớn nhất)
    max_len_e = max(len(line) for line in "Đơn giá\n(đồng)".split("\n"))
    for it in all_items:
        price = float(it.get("price", 0))
        if price > 0:
            s_p = f"{amount_vnd(1, price):,}".replace(',', '.')
            max_len_e = max(max_len_e, len(s_p))
    col_e_width = round(max(11.5, max_len_e + 3.5), 1)

    # Cột F: Hệ số (Autofit nhỏ gọn)
    max_len_f = max(len(line) for line in "Hệ số".split("\n"))
    for it in all_items:
        raw_hs = it.get("he_so")
        if raw_hs is not None and str(raw_hs).strip() != "":
            max_len_f = max(max_len_f, len(str(raw_hs).strip()))
    col_f_width = round(max(7.5, max_len_f + 3.0), 1)

    # Cột G: Thành tiền\n(đồng) (Autofit theo số tiền thực tế lớn nhất, chống tràn ###)
    max_len_g = max(len(line) for line in "Thành tiền\n(đồng)".split("\n"))
    grand_total_calc = 0
    for it in all_items:
        qty = float(it.get("qty", 0))
        price = float(it.get("price", 0))
        raw_hs = it.get("he_so")
        hs = 1.0
        if raw_hs is not None and str(raw_hs).strip() not in ("", "None"):
            try:
                hs = float(str(raw_hs).replace(",", "."))
            except ValueError:
                hs = 1.0
        amt = qty * price * hs
        if amt != 0:
            s_amt = f"{amount_vnd(1, amt):,}".replace(',', '.')
            max_len_g = max(max_len_g, len(s_amt))
            grand_total_calc += amt
    if grand_total_calc != 0:
        s_tot = f"{amount_vnd(1, grand_total_calc):,}".replace(',', '.')
        max_len_g = max(max_len_g, len(s_tot))
    col_g_width = round(max(14.5, max_len_g + 3.5), 1)

    # Autofit Column A (STT): based on max length of rendered STT items
    col_a_width = round(max(8.0, max_stt_len + 2.5), 1)

    col_widths = {
        "A": col_a_width,  # TT (Không bao giờ xuống dòng, đủ chỗ cho 16.10, 16.16...)
        "B": 38,           # Nội dung (wrap text, rộng rãi)
        "C": col_c_width,  # ĐVT (Autofit)
        "D": col_d_width,  # Khối\nlượng (Autofit 2 dòng nhỏ gọn)
        "E": col_e_width,  # Đơn giá (đồng) (Autofit)
        "F": col_f_width,  # Hệ số (Autofit)
        "G": col_g_width,  # Thành tiền (đồng) (Autofit)
        "H": 14            # Ghi chú
    }
    for col_ltr, width in col_widths.items():
        ws.column_dimensions[col_ltr].width = width
    for col_ltr in ["A", "C", "D", "E", "F", "G"]:
        ws.column_dimensions[col_ltr].bestFit = True

    _configure_a4_page_setup(ws, print_title_row=tbl_hdr_row, landscape=False)
    return tot_row

# =============================================================================
# POPULATE SUMMARY SHEET FOR ENTIRE PROJECT ("TONG_HOP")
# =============================================================================
def populate_project_summary_sheet(ws, project_data):
    font_family = "Times New Roman"
    font_header_bold = Font(name=font_family, size=12, bold=True)
    font_title = Font(name=font_family, size=15, bold=True)
    font_project = Font(name=font_family, size=13, bold=True)
    font_regular = Font(name=font_family, size=13)
    font_bold = Font(name=font_family, size=13, bold=True)

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_center_nowrap = Alignment(horizontal="center", vertical="center", wrap_text=False)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    ws.views.sheetView[0].showGridLines = True

    p_info = project_data.get("project_info", {})
    co_quan = p_info.get("co_quan_cap_tren", "UBND TỈNH HÀ TĨNH").strip().upper()
    don_vi = p_info.get("don_vi_lap", "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH").strip().upper()
    p_name = p_info.get("project_name", "Dự án Bồi thường, hỗ trợ & TĐC trên địa bàn tỉnh Hà Tĩnh").strip()

    ws.merge_cells("A1:C1")
    write_text_cell(ws, 1, 1, co_quan)
    ws["A1"].font = font_header_bold
    ws["A1"].alignment = align_center

    ws.merge_cells("E1:G1")
    ws["E1"] = "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"
    ws["E1"].font = font_header_bold
    ws["E1"].alignment = align_center

    ws.merge_cells("A2:C2")
    write_text_cell(ws, 2, 1, don_vi)
    ws["A2"].font = font_header_bold
    ws["A2"].alignment = align_center

    ws.merge_cells("E2:G2")
    ws["E2"] = "Độc lập - Tự do - Hạnh phúc"
    ws["E2"].font = font_header_bold
    ws["E2"].alignment = align_center

    ws.merge_cells("A4:G4")
    ws["A4"] = "BẢNG TỔNG HỢP KINH PHÍ BỒI THƯỜNG, HỖ TRỢ TOÀN DỰ ÁN"
    ws["A4"].font = font_title
    ws["A4"].alignment = align_center

    ws.merge_cells("A5:G5")
    ws["A5"] = f"Dự án: {p_name}"
    ws["A5"].font = font_project
    ws["A5"].alignment = align_center

    headers = [
        "STT",
        "Họ và tên chủ hộ",
        "Số CCCD",
        "Địa chỉ / Thửa đất",
        "Số BBKĐ",
        "Kinh phí bồi thường (VNĐ)",
        "Ghi chú"
    ]
    start_r = 7
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=start_r, column=col_idx, value=h)
        cell.font = font_bold
        cell.alignment = align_center
        cell.border = thin_border
    ws.row_dimensions[start_r].height = 28

    cur_r = start_r + 1
    households = project_data.get("households", [])
    data_start = cur_r

    for idx, hh in enumerate(households, 1):
        c1 = ws.cell(row=cur_r, column=1, value=idx)
        c2 = write_text_cell(ws, cur_r, 2, hh.get("owner_name", ""))
        c3 = write_text_cell(ws, cur_r, 3, hh.get("owner_cccd", ""))
        c4 = write_text_cell(ws, cur_r, 4, hh.get("owner_address", ""))
        c5 = write_text_cell(ws, cur_r, 5, hh.get("bbkd_info", ""))

        # Amount
        tot = float(hh.get("total_amount", 0))
        c6 = ws.cell(row=cur_r, column=6, value=tot)
        c7 = write_text_cell(ws, cur_r, 7, hh.get("notes", ""))

        for c in [c1, c2, c3, c4, c5, c6, c7]:
            c.font = font_regular
            c.border = thin_border

        c1.alignment = align_center_nowrap
        c2.alignment = align_left
        c3.alignment = align_center
        c4.alignment = align_left
        c5.alignment = align_center
        c6.alignment = align_right
        c6.number_format = "#,##0"
        c7.alignment = align_left
        cur_r += 1

    data_end = cur_r - 1

    # Total Row
    tot_row = cur_r
    ws.merge_cells(f"A{tot_row}:E{tot_row}")
    ws[f"A{tot_row}"] = "TỔNG CỘNG TOÀN DỰ ÁN"
    ws[f"A{tot_row}"].font = font_bold
    ws[f"A{tot_row}"].alignment = align_center

    c_tot = ws.cell(row=tot_row, column=6)
    if households:
        c_tot.value = f"=SUM(F{data_start}:F{data_end})"
    else:
        c_tot.value = 0
    c_tot.font = font_bold
    c_tot.alignment = align_right
    c_tot.number_format = "#,##0"

    ws.cell(row=tot_row, column=7, value="")
    for col_i in range(1, 8):
        ws.cell(row=tot_row, column=col_i).border = thin_border

    cur_r += 2

    # Signatures
    ws.merge_cells(f"A{cur_r}:C{cur_r}")
    ws[f"A{cur_r}"] = "LÃNH ĐẠO PHÒNG"
    ws[f"A{cur_r}"].font = font_bold
    ws[f"A{cur_r}"].alignment = align_center
    ws.row_dimensions[cur_r].height = 26

    ws.merge_cells(f"E{cur_r}:G{cur_r}")
    ws[f"E{cur_r}"] = "GIÁM ĐỐC"
    ws[f"E{cur_r}"].font = font_bold
    ws[f"E{cur_r}"].alignment = align_center

    for s_i in range(1, 6):
        ws.row_dimensions[cur_r + s_i].height = 20
    cur_r += 6

    lanh_dao = p_info.get("lanh_dao_phong", "Nguyễn Chí Công").strip()
    giam_doc = p_info.get("giam_doc", "Thân Viết Văn").strip()

    ws.merge_cells(f"A{cur_r}:C{cur_r}")
    write_text_cell(ws, cur_r, 1, lanh_dao)
    ws[f"A{cur_r}"].font = font_bold
    ws[f"A{cur_r}"].alignment = align_center
    ws.row_dimensions[cur_r].height = 26

    ws.merge_cells(f"E{cur_r}:G{cur_r}")
    write_text_cell(ws, cur_r, 5, giam_doc)
    ws[f"E{cur_r}"].font = font_bold
    ws[f"E{cur_r}"].alignment = align_center

    widths = {"A": 8.0, "B": 28, "C": 15, "D": 25, "E": 18, "F": 22, "G": 18}
    for col_l, w in widths.items():
        ws.column_dimensions[col_l].width = w
    for col_l in ["A", "D", "E", "F", "G"]:
        ws.column_dimensions[col_l].bestFit = True
    _configure_a4_page_setup(ws, print_title_row=7, landscape=True)

# =============================================================================
# EXPORT FUNCTIONS
# =============================================================================
def create_compensation_excel(household_data, output_path=None, project_info=None):
    wb = openpyxl.Workbook()
    try:
        enable_formula_recalculation(wb)
        ws = wb.active
        ws.title = "Bien_Ban_Ap_Gia"
        populate_household_sheet(ws, household_data, project_info)

        if output_path:
            wb.save(output_path)
            return output_path
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return buf
    finally:
        wb.close()

def create_project_multi_sheet_excel(project_data, output_path=None):
    wb = openpyxl.Workbook()
    try:
        enable_formula_recalculation(wb)
        ws_summary = wb.active
        ws_summary.title = "TONG_HOP"
        populate_project_summary_sheet(ws_summary, project_data)

        p_info = project_data.get("project_info", {})
        households = project_data.get("households", [])

        for idx, hh in enumerate(households, 1):
            clean_name = re.sub(r'[^\w\d]', '', hh.get("owner_name", "")).strip() or f"Ho_{idx}"
            sheet_title = sanitize_sheet_title(f"{idx}.{clean_name[:15]}", existing_titles=wb.sheetnames)
            ws_hh = wb.create_sheet(title=sheet_title)
            total_row = populate_household_sheet(ws_hh, hh, p_info)
            quoted_sheet = ws_hh.title.replace("'", "''")
            ws_summary.cell(row=7 + idx, column=6).value = f"='{quoted_sheet}'!G{total_row}"

        if output_path:
            wb.save(output_path)
            return output_path
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return buf
    finally:
        wb.close()

def export_household_excel(project_data, household_data, output_path):
    p_info = project_data.get("project_info", project_data) if isinstance(project_data, dict) else {}
    return create_compensation_excel(household_data, output_path=output_path, project_info=p_info)

def export_project_excel(project_data, output_path):
    return create_project_multi_sheet_excel(project_data, output_path=output_path)
