"""
Module to parse pasted output from AI Web chats (Gemini Web, ChatGPT, Claude)
or direct Excel/Word copies into structured inventory data for AutoPricingMatcher.
Normalizes pasted AI output into the app's stable inventory schema.
"""
import re
import json
from typing import Dict, Any, List, Optional, Tuple
from core.calculator import finite_number, try_eval_expr
from data.catalog_repo import remove_accents
from core.ai_paste_helpers import _merge_page_continuations, normalize_general_info

WEB_PROMPT_TEMPLATE = """Bạn là trợ lý AI chuyên nhận dạng chữ viết tay và số hóa bảng biểu (OCR) từ tài liệu sang định dạng JSON.
Nhiệm vụ của bạn là đọc kỹ toàn bộ nội dung từ tệp PDF / hình ảnh biên bản kiểm đếm tài sản đính kèm và trích xuất dữ liệu có cấu trúc theo đúng hướng dẫn dưới đây.

LƯU Ý QUAN TRỌNG:
- Nếu bạn chưa nhìn thấy tệp hoặc hình ảnh đính kèm, hãy thông báo nhắc người dùng tải tệp hoặc ảnh biên bản lên để bạn tiến hành đọc dữ liệu.
- Giữ nguyên trung thực mọi số liệu, tên tài sản và phép tính trên biên bản.
- TUYỆT ĐỐI KHÔNG tự đoán số khi chữ viết tay bị mờ, nhòe hoặc gạch sửa: nếu không chắc chắn, hãy ghi rõ `[cần kiểm tra: ...]` vào trường `ghi_chu`.

HƯỚNG DẪN TRÍCH XUẤT:
1. Thông tin tiêu đề biên bản (thong_tin_chung):
   - chu_ho: Tên chủ tài sản / người kê khai ghi trên tiêu đề (nếu có)
   - cccd: Số giấy tờ / CCCD / CMND ghi trên tiêu đề (dạng chuỗi, nếu có)
   - so_dien_thoai: Số điện thoại liên hệ (dạng chuỗi, giữ số 0 ở đầu nếu có)
   - ngay_cap_cccd: Ngày cấp giấy tờ (giữ nguyên định dạng ngày/tháng/năm)
   - dia_chi: Địa chỉ ghi trên tiêu đề biên bản
   - so_bien_ban: Số biên bản / số hiệu biên bản
   - ngay_lap: Ngày lập biên bản
   (Trường nào trên biên bản không có thì để chuỗi rỗng "")

2. Bóc tách chi tiết từng dòng trong bảng kiểm đếm tài sản, công trình xây dựng, cây cối, hoa màu trên toàn bộ các trang:
   - stt: Số thứ tự chính xác nguyên bản được ghi tại cột STT của dòng này (Ví dụ: "1", "2", "3", "3a", "4.1", "12", "38"...). TUYỆT ĐỐI GIỮ NGUYÊN STT của biên bản kiểm đếm, KHÔNG tự ý đánh số lại từ 1, KHÔNG tự ý bỏ qua số thứ tự, KHÔNG tự ý gán số mới. Nếu trên dòng không có STT (dòng ghi chú hoặc dòng phụ tiếp nối) thì để chuỗi rỗng "".
   - ten_tai_san: Tên tài sản, loại nhà, công trình hoặc loại cây trồng (Ví dụ: Nhà 1 tầng, Tường rào, Cổng sắt, Cây Đào, Cây Ổi, Cây chuối, Giếng khoan, Mương nước, Đất ở...)
     + Nếu trong tên có chữ ghi chú trong ngoặc đơn như "(kê sân)", "(nhà bếp)", "(Sàn BTCT)" thì giữ lại: "Khối xây gạch đặc (kê sân)".
     + TUYỆT ĐỐI KHÔNG ghép các phép tính hoặc công thức kích thước vào tên tài sản (ví dụ: "(2,7 + 2,5) x 2,3" là phép tính, phải đưa vào cột quy cách và trường phep_tinh).
     + Chú ý nhận dạng đúng thuật ngữ xây dựng địa phương: "phần nhà trát toocxi" (hoặc trát tooc xi, trát tocxi - tránh nhận nhầm thành toaxi/tooxi).
   - quy_cach_kich_thuoc: Toàn bộ thông tin kích thước, kết cấu, đường kính, chiều cao, vật liệu được ghi trong cột quy cách hoặc cột tên (Ví dụ: "ĐK thân > 10cm", "Loại trồng sinh trưởng phát triển ổn định chưa có hoa", "Loại có quả", "cao 3.6m, tường 220, có WC", "móng đá hộc", "loại mới trồng").
     + ĐẶC BIỆT chú ý trích xuất đầy đủ các yếu tố kỹ thuật phục vụ áp giá & điều chỉnh chính xác:
       * Nhà ở: số tầng (1 tầng, 2 tầng, 3-4 tầng, biệt thự, nhà gỗ nhóm II/III/IV, nhà tạm), chiều cao tầng (h = ...m), có/không đổ BT sàn mái, hệ thống điện/nước/chống sét.
       * Chuồng trại / Mái che: loại cột (cột BTCT, cột thép, cột gạch, cột gỗ), nền (láng XM, lát gạch, nền đất), mái (tôn chống nóng/xốp cách nhiệt, tôn thường/tôn màu, Fibro XM, ngói, bạt xếp, tôn nhựa lấy sáng), xà gồ gỗ hay thép.
       * Vật liệu xây & hoàn thiện: gạch đặc 110/220, gạch 4-6 lỗ 110/150, gạch táp lô 100/150, gạch 2 lỗ, đá hộc; bổ trụ 220, đổ trụ BTCT, trụ gạch 350, giằng khóa BTCT; trát 2 mặt/1 mặt/không trát; sơn 2 mặt/1 mặt, quét vôi ve, không sơn.
       * Trần & ốp lát: trần thạch cao/nhựa/gỗ, giật cấp trang trí, không khung xương; kích thước gạch ốp lát (30x45, 40x40, 50x50, 60x60, 80x80...).
       * Hàng rào / Cổng: loại cọc (cọc BTCT, cọc thép, cọc gỗ), khoảng cách cọc (ví dụ <4m, 4,5m, >5m), khoảng hở (hở 15cm, tăng 8cm), sơn tĩnh điện.
       * Giếng đào / Giếng khoan: cấp đất (đất cấp 1, 2, 3, 4), độ sâu (sâu ...m), ĐK ngoài / ĐK thành giếng và ĐK trong / ĐK miệng giếng (nếu có cả hai thì ghi rõ cả hai để trừ ra bề dày thành đá), loại thành giếng (giếng đất / xếp đá khan / ghép đá / xây gạch / ống bi).
       * Bể nước / Bồn tự hoại: dung tích (lít hoặc m3), vật liệu (nhựa Tân Á/Đại Thành, Composite, xây gạch 150/220), đặt chìm hay đặt nổi, có/không có nắp.
       * Mộ: diện tích (m2), mộ xây hay mộ lắp ghép, có quét sơn/ốp lát không.
       * Cây cối & Thủy sản: đường kính gốc/thân (cm), tình trạng sinh trưởng (mới trồng/có hoa/có quả); với thủy sản ghi rõ hình thức nuôi (thâm canh trên cát, bán thâm canh, quảng canh) và thời gian nuôi (... ngày).
   - dvt: Đơn vị tính ghi trên dòng (m2, m, cây, cái, md, m3, con, kg, bụi...)
   - so_luong: Khối lượng hoặc số lượng kiểm đếm (số thực hoặc số nguyên).
     + Nếu biên bản có ghi cả phép tính lẫn kết quả thì ghi đầy đủ cả `so_luong` và `phep_tinh`; chỉ để `so_luong: null` khi biên bản chỉ ghi phép tính mà không ghi kết quả.
     + Với bể nước hình trụ bằng ống bi bê tông có ghi "ĐK: ...; cao: ...", ghi công thức vào `phep_tinh` dạng `"3,14 x (ĐK/2)^2 x chiều cao"` và giá trị tương ứng vào `so_luong`.
   - phep_tinh: Ghi lại đầy đủ biểu thức / phép tính kích thước, khối lượng nếu có trên biên bản (Ví dụ: "(1,8 + 3,4) x 0,3 x 0,4" hoặc "1,8 x 0,6 + 3,4 x 0,6" hoặc "2 x 1,35" hoặc "4,3 x 5,1 + 4,5 x 6,0"). Không tự làm tròn sai lệch biểu thức. Nếu không có thì để trống "".
   - ghi_chu: CHỈ trích xuất nội dung được ghi trong cột "Ghi chú" (thường là cột ngoài cùng bên phải của bảng kiểm đếm) hoặc cảnh báo `[cần kiểm tra: ...]` nếu chữ viết tay bị mờ/gạch sửa.
     + TUYỆT ĐỐI KHÔNG đưa nội dung ở cột "Loại công trình, quy cách" hay cột "Tên tài sản" vào trường ghi_chu này.
     + Nếu cột "Ghi chú" trên dòng đó để trống và chữ viết rõ ràng, BẮT BUỘC trả về chuỗi rỗng "".

Quy tắc phân biệt giữa Quy cách và Ghi chú:
- Cột "Loại công trình, quy cách": Chứa tên công trình, vật liệu, kết cấu, kích thước, tình trạng cây cối -> Đưa vào ten_tai_san, quy_cach_kich_thuoc, phep_tinh. TUYỆT ĐỐI KHÔNG đưa vào ghi_chu.
- Cột "Ghi chú": Là cột riêng biệt ở bên phải bảng. CHỈ đọc chữ viết tại cột Ghi chú này (và bổ sung `[cần kiểm tra: ...]` khi số liệu bị mờ). Nếu không có gì thì ghi_chu BẮT BUỘC là "".

Quy tắc xử lý mục Di dời thiết bị / Thiết bị gắn liền (kể cả tiêu đề "Hỗ trợ di chuyển"):
- Khi gặp mục hỗ trợ di dời hoặc thiết bị gắn liền có các thiết bị con viết bên dưới với dấu cộng/trừ (+ Bình nóng lạnh, + xí bệt, + vòi sen, + chậu rửa, + gương soi, + đèn sưởi, + quạt hút...):
  + STT: BẮT BUỘC giữ nguyên STT của mục cha (ví dụ: "19"). Các dòng thiết bị con bên dưới để stt="" (hoặc "19.1", "19.2"...). TUYỆT ĐỐI KHÔNG tự ý tăng STT thành 20, 21, 22... cho các thiết bị con này, để tránh làm lệch số thứ tự của các mục chính tiếp theo.
  + Giữ nguyên công suất điều hòa (ví dụ 12.000 BTU) trong tên hoặc quy cách của từng thiết bị, không suy đoán khi biên bản không ghi.

Quy tắc dòng điều chỉnh công trình:
- Khi có dòng bắt đầu bằng "Điều chỉnh" nằm ngay dưới một công trình và không có STT riêng:
  + Nếu dòng điều chỉnh áp dụng cho cùng công trình cha và dùng chung khối lượng (không có khối lượng/phép tính riêng): gộp nội dung điều chỉnh đó vào `quy_cach_kich_thuoc` của công trình cha để hệ thống tự động áp mã điều chỉnh chuẩn xác.
  + Chỉ tách thành dòng riêng với `stt=""` khi dòng điều chỉnh có đơn vị tính hoặc phép tính/khối lượng riêng khác với công trình cha. Mục chính tiếp theo vẫn giữ đúng STT ghi trên biên bản.

Quy tắc bóc tách phần Đất đai (Bảng "I. Đất đai" hoặc bảng thống kê diện tích đất):
- Nếu tài liệu có bảng "I. Đất đai" (hoặc mục Đất đai với các cột Số thửa, Số tờ BĐ, Diện tích, Loại đất, Nguồn gốc, Ghi chú...):
  + Nếu loại đất là "ODT" hoặc "ONT" (chỉ có đất ở): ghi 1 dòng với ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích đo đạc.
  + Nếu loại đất là "ODT + CLN" hoặc "ONT + CLN" (hoặc trên cùng thửa đất có cả đất ở và đất trồng cây lâu năm/vườn):
    BẮT BUỘC tách thành 2 dòng riêng biệt:
    * Dòng 1: ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích đất ở (nếu có số riêng)
    * Dòng 2: ten_tai_san = "Đất trồng cây lâu năm trong cùng thửa đất ở", dvt = "m2", so_luong = diện tích đất CLN (nếu có số riêng)
  + Nếu là các loại đất độc lập khác: CLN ghi "Đất trồng cây lâu năm" (hoặc "Đất trồng cây lâu năm trong cùng thửa đất ở" nếu trong cùng thửa đất ở), HNK ghi "Đất trồng cây hàng năm khác", LUC ghi "Đất trồng lúa"...
  + dvt: "m2".
  + so_luong: Diện tích đất (lấy đúng số diện tích ghi trên biên bản — ưu tiên cột "Trong mốc" hoặc cột "Tổng").
  + quy_cach_kich_thuoc: Ghi thông tin nguồn gốc sử dụng đất nếu có (ví dụ: "GCNQSD ĐẤT").
  + ghi_chu: BẮT BUỘC ghi rõ số thửa và số tờ bản đồ theo đúng cấu trúc: "Thửa <số thửa>, tờ BĐ <số tờ BĐ>" (Ví dụ: Số thửa 296, Số tờ BĐ 32 -> ghi_chu là "Thửa 296, tờ BĐ 32"). Nếu trên biên bản có ghi chú bổ sung thì viết tiếp vào sau dấu chấm phẩy.

Quy tắc quan trọng khi tài liệu có nhiều trang:
- Nếu đầu trang sau có dòng "KT:"/"Kích thước:" hoặc một phép tính đứng riêng trước STT mới, đó là phần tiếp nối của mục cuối trang trước. Trả về dòng này với stt="", ten_tai_san="", đưa công thức vào phep_tinh/quy_cach_kich_thuoc.
- Tuyệt đối không gán dòng KT đầu trang vào mục STT mới ngay bên dưới nó.

Hãy phân tích kỹ chữ viết tay tiếng Việt (đặc biệt là dấu thanh và các ký hiệu viết tắt như ĐK, đk, BTCT, h=, D=...).
Chỉ trả về duy nhất một khối mã JSON hợp lệ theo đúng cấu trúc sau (không kèm lời dẫn Markdown ngoài khối JSON):
```json
{
  "thong_tin_chung": {
    "chu_ho": "Tên chủ hộ hoặc để trống nếu không có",
    "cccd": "Số CCCD hoặc để trống",
    "so_dien_thoai": "Số điện thoại liên hệ hoặc để trống",
    "ngay_cap_cccd": "Ngày cấp CCCD/CMND hoặc để trống",
    "dia_chi": "Địa chỉ hoặc để trống",
    "so_bien_ban": "Số biên bản hoặc để trống",
    "ngay_lap": "Ngày lập hoặc để trống"
  },
  "danh_sach_hang_muc": [
    {
      "stt": "1",
      "ten_tai_san": "Tên tài sản/cây trồng",
      "quy_cach_kich_thuoc": "Quy cách, đường kính hoặc kết cấu",
      "dvt": "m2/cây/...",
      "so_luong": 0.624,
      "phep_tinh": "(1,8 + 3,4) x 0,3 x 0,4",
      "ghi_chu": ""
    }
  ]
}
```
"""

def extract_general_info_from_text(text: str) -> Dict[str, str]:
    info = {
        "chu_ho": "",
        "cccd": "",
        "so_dien_thoai": "",
        "ngay_cap_cccd": "",
        "dia_chi": "",
        "so_bien_ban": "",
        "ngay_lap": ""
    }

    # Chu ho
    m = re.search(r"(?:chủ\s*hộ|họ\s*và\s*tên|ông/bà|ông\s*\(bà\))\s*[:\-–]\s*([^\n,;]+)", text, re.I)
    if m:
        info["chu_ho"] = m.group(1).strip()

    # CCCD / CMND
    m = re.search(r"(?:số\s*cccd|cccd|cmnd|cmnd/cccd|số\s*định\s*danh)\s*[:\-–]?\s*([0-9]{9,12})", text, re.I)
    if m:
        info["cccd"] = m.group(1).strip()

    # Dien thoai
    m = re.search(r"(?:số\s*điện\s*thoại|số\s*đt|đt\s*liên\s*hệ|di\s*động|sđt)\s*[:\-–]?\s*([0-9.\s]{9,15})", text, re.I)
    if m:
        cleaned_phone = re.sub(r"[^\d]", "", m.group(1).strip())
        if len(cleaned_phone) >= 9:
            info["so_dien_thoai"] = cleaned_phone

    # Ngay cap
    m = re.search(r"(?:cấp\s*ngày|ngày\s*cấp)\s*[:\-–]?\s*([0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{4})", text, re.I)
    if m:
        info["ngay_cap_cccd"] = m.group(1).strip().replace('.', '/').replace('-', '/')

    # Dia chi
    m = re.search(r"(?:địa\s*chỉ|nơi\s*thu\s*hồi|địa\s*điểm)\s*[:\-–]\s*([^\n]+)", text, re.I)
    if m:
        info["dia_chi"] = m.group(1).strip()

    # So bien ban
    m = re.search(r"(?:số\s*biên\s*bản|số\s*bbkđ|số\s*bb)\s*[:\-–]\s*([^\n,;]+)", text, re.I)
    if m:
        info["so_bien_ban"] = m.group(1).strip()

    # Ngay lap
    m = re.search(r"(?:ngày\s*lập|ngày\s*kiểm\s*đếm)\s*[:\-–]?\s*([0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{4})", text, re.I)
    if m:
        info["ngay_lap"] = m.group(1).strip().replace('.', '/').replace('-', '/')

    return normalize_general_info(info)

def _parse_qty_and_expr(val: Any) -> Tuple[Optional[float], str]:
    """
    Parses numeric quantity and any accompanying math expression.
    Uses eval_expr to properly compute complex expressions e.g. '(1,8 + 3,4) x 0,3 x 0,4' -> 0.624
    """
    if val is None:
        return None, ""
    if isinstance(val, (int, float)):
        try:
            return finite_number(val, "Khối lượng"), ""
        except ValueError:
            return 0.0, str(val)
    s = str(val).strip()
    if not s:
        return None, ""

    # Check for equality expression e.g. "1,8 x 0,6 + 3,4 x 0,6 = 3,12"
    if "=" in s:
        parts = s.split("=")
        left_expr = parts[0].strip()
        right_res = parts[1].strip()
        calc_val = try_eval_expr(left_expr)
        if calc_val is not None:
            return calc_val, left_expr
        calc_val_r = try_eval_expr(right_res)
        return (calc_val_r, left_expr) if calc_val_r is not None else (0.0, left_expr)

    # Try evaluating via eval_expr
    calc_val = try_eval_expr(s)
    has_math = any(op in s for op in ['+', '-', '*', '/', 'x', 'X', '×', '÷', ':'])
    if calc_val is not None:
        return calc_val, (s if has_math else "")

    # Keep an invalid expression attached to a zero quantity so the matcher can
    # leave the row unresolved instead of extracting a misleading first number.
    if has_math:
        return 0.0, s
    return 0.0, ""

def clean_parsed_item(it: Dict[str, Any]) -> Dict[str, Any]:
    """
    Strict note and specification cleanup:
    1. Removes AI placeholder notes like 'không', 'none', 'trống', '-'.
    2. Identifies if tree/building specs were mistakenly put into the note field,
       moves them back to 'quy_cach_kich_thuoc', and clears 'ghi_chu' to ''.
    3. Cleans bracketed tree specs from the asset name if present.
    """
    item = dict(it)
    ten = str(item.get("ten_tai_san", "") or "").strip()
    qc = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
    gc = str(item.get("ghi_chu", "") or "").strip()
    formula = str(item.get("phep_tinh", "") or item.get("phep_tinh_khoi_luong", "") or "").strip()
    qty_raw = item.get("so_luong")

    # Parse quantity and extract formula if embedded
    qty_val, extracted_expr = _parse_qty_and_expr(qty_raw)
    item["so_luong"] = qty_val
    if extracted_expr and not formula:
        item["phep_tinh"] = extracted_expr

    # 1. Clean AI placeholder notes
    gc_lower = gc.lower()
    if gc_lower in [
        "không", "không có", "không có ghi chú", "ko", "trống", "none", "null",
        "n/a", "-", "--", "chưa có", "bỏ trống", "không ghi chú", "k có", "không ghi", "để trống"
    ]:
        item["ghi_chu"] = ""
        gc = ""

    # 2. Check if AI mistakenly placed specification into the note field
    spec_keywords = [
        "loại", "sinh trưởng", "phát triển", "có hoa", "chưa có hoa", "có quả", "chưa có quả",
        "đường kính", "đk", "chiều cao", "chiều sâu", "mới trồng", "gốc", "thân", "bụi", "khóm",
        "móng", "tường", "mái", "bê tông", "btct", "gạch", "toocxi", "lợp tôn", "xà gồ",
        "xây năm", "năm xây dựng", "đặc tính", "quy cách"
    ]
    if gc:
        is_spec_mistake = any(k in gc_lower for k in spec_keywords)
        if is_spec_mistake:
            if not qc:
                item["quy_cach_kich_thuoc"] = gc
            elif gc not in qc:
                item["quy_cach_kich_thuoc"] = f"{qc} {gc}".strip()
            item["ghi_chu"] = ""

    # 3. If asset name contains bracketed specifications (e.g. "Cây chuối (loại có quả)")
    m_bracket = re.search(r'\(([^)]+)\)', ten)
    if m_bracket:
        bracket_content = m_bracket.group(1).strip()
        if any(k in bracket_content.lower() for k in ["loại", "sinh trưởng", "có quả", "chưa có hoa", "đk", "đường kính"]):
            if not item.get("quy_cach_kich_thuoc"):
                item["quy_cach_kich_thuoc"] = bracket_content
            item["ten_tai_san"] = ten[:m_bracket.start()].strip()

    return item

def parse_markdown_or_tsv_table(text: str) -> List[Dict[str, Any]]:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        return []

    # Detect delimiter: '|' or '\t'
    table_lines = [ln for ln in lines if '|' in ln or '\t' in ln]
    if not table_lines:
        return []

    is_pipe = sum(1 for ln in table_lines if '|' in ln) >= len(table_lines) / 2

    headers = []
    header_idx = -1
    for i, ln in enumerate(table_lines):
        if is_pipe:
            parts = [p.strip() for p in ln.strip('|').split('|')]
        else:
            parts = [p.strip() for p in ln.split('\t')]

        parts_clean = [remove_accents(p).lower() for p in parts]
        # Check if row looks like header
        if any(k in " ".join(parts_clean) for k in ["stt", "ten", "tai san", "quy cach", "dvt", "so luong", "khoi luong"]):
            headers = parts
            header_idx = i
            break

    if not headers:
        headers = ["stt", "ten_tai_san", "quy_cach_kich_thuoc", "dvt", "so_luong", "phep_tinh", "ghi_chu"]
        start_row = 0
    else:
        start_row = header_idx + 1

    # Map header column names to standard keys
    col_map = {}
    for col_idx, h in enumerate(headers):
        hl = remove_accents(h).lower()
        if any(k in hl for k in ["stt", "thu tu", "so tt", "no."]):
            col_map["stt"] = col_idx
        elif any(k in hl for k in ["ten tai san", "ten hang muc", "ten cong trinh", "loai tai san", "ten cay", "hang muc", "loai cay"]):
            if "ten_tai_san" not in col_map:
                col_map["ten_tai_san"] = col_idx
        elif any(k in hl for k in ["quy cach", "kich thuoc", "ket cau", "mo ta", "dac diem", "chieu cao", "duong kinh"]):
            if "quy_cach_kich_thuoc" not in col_map:
                col_map["quy_cach_kich_thuoc"] = col_idx
        elif any(k in hl for k in ["dvt", "don vi tinh", "don vi", "unit"]):
            col_map["dvt"] = col_idx
        elif any(k in hl for k in ["so luong", "khoi luong", "kl", "sl", "dien tich", "the tich", "qty"]):
            col_map["so_luong"] = col_idx
        elif any(k in hl for k in ["phep tinh", "cong thuc", "tinh toan", "dien giai"]):
            col_map["phep_tinh"] = col_idx
        elif any(k in hl for k in ["ghi chu", "note", "notes", "nhan xet"]):
            col_map["ghi_chu"] = col_idx
        elif any(k in hl for k in ["so thua", "thua so", "thua"]):
            col_map["so_thua"] = col_idx
        elif any(k in hl for k in ["so to bd", "to bd", "so to", "to ban do"]):
            col_map["so_to_bd"] = col_idx
        elif any(k in hl for k in ["loai dat"]):
            col_map["loai_dat"] = col_idx
        elif any(k in hl for k in ["nguon goc"]):
            col_map["nguon_goc"] = col_idx

    # Fallbacks if columns not identified
    if "ten_tai_san" not in col_map:
        for idx, h in enumerate(headers):
            if "ten" in remove_accents(h).lower():
                col_map["ten_tai_san"] = idx
                break
        if "ten_tai_san" not in col_map and len(headers) >= 2:
            col_map["ten_tai_san"] = 1

    if "so_luong" not in col_map and len(headers) >= 4:
        col_map["so_luong"] = min(4, len(headers) - 1)

    items: List[Dict[str, Any]] = []
    for ln in table_lines[start_row:]:
        # Skip markdown separator row like |:---|:---|
        if re.match(r"^[\s\|\:\-]+$", ln):
            continue
        if is_pipe:
            parts = [p.strip() for p in ln.strip('|').split('|')]
        else:
            parts = [p.strip() for p in ln.split('\t')]

        if not any(parts):
            continue

        def get_val(key: str, default: str = "", _parts=parts):
            idx = col_map.get(key)
            if idx is not None and idx < len(_parts):
                return _parts[idx].strip()
            return default

        stt = get_val("stt")
        name = get_val("ten_tai_san")
        qc = get_val("quy_cach_kich_thuoc")
        unit = get_val("dvt")
        qty_raw = get_val("so_luong", "0")
        formula = get_val("phep_tinh")
        notes = get_val("ghi_chu")

        # Skip headers accidentally matched
        if "ten tai san" in remove_accents(name).lower() or "so luong" in remove_accents(qty_raw).lower():
            continue

        so_thua_val = get_val("so_thua")
        so_to_val = get_val("so_to_bd")
        loai_dat_val = get_val("loai_dat")
        nguon_goc_val = get_val("nguon_goc")

        if not name and loai_dat_val:
            name = loai_dat_val
        if nguon_goc_val and not qc:
            qc = nguon_goc_val

        if so_thua_val or so_to_val:
            plot_str = f"Thửa {so_thua_val}, tờ BĐ {so_to_val}" if (so_thua_val and so_to_val) else (f"Thửa {so_thua_val}" if so_thua_val else f"Tờ BĐ {so_to_val}")
            if notes and plot_str not in notes:
                notes = f"{plot_str}; {notes}"
            elif not notes:
                notes = plot_str
            if not unit:
                unit = "m2"

        # If name is blank but qc has text
        if not name and qc:
            name, qc = qc, ""

        if not name:
            continue

        item = clean_parsed_item({
            "stt": stt,
            "ten_tai_san": name,
            "quy_cach_kich_thuoc": qc,
            "dvt": unit,
            "so_luong": qty_raw,
            "phep_tinh": formula,
            "ghi_chu": notes
        })
        items.append(item)

    return items

def parse_pasted_ai_output(text: str) -> Dict[str, Any]:
    """
    Parses any text output from Gemini/ChatGPT/Claude/Excel.
    Supports JSON, Markdown tables, and TSV tables.
    Applies multi-page continuation merging and schema normalization.
    Returns:
    {
        "thong_tin_chung": {...},
        "danh_sach_hang_muc": [...]
    }
    """
    if not text or not text.strip():
        return {"thong_tin_chung": {}, "danh_sach_hang_muc": []}

    cleaned = text.strip()

    # 1. Try JSON extraction first
    json_candidates = []

    # Code block regex (both closed ```...``` and unclosed ```... to end of text)
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)(?:```|$)", cleaned, re.I):
        cand = m.group(1).strip()
        if cand:
            json_candidates.append(cand)

    # Balanced brace extraction for all top-level or standalone JSON objects
    brace_indices = [i for i, c in enumerate(cleaned) if c == '{']
    for start_idx in reversed(brace_indices):
        depth = 0
        in_string = False
        escape = False
        for i in range(start_idx, len(cleaned)):
            c = cleaned[i]
            if escape:
                escape = False
                continue
            if c == '\\':
                escape = True
                continue
            if c == '"':
                in_string = not in_string
                continue
            if not in_string:
                if c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        cand = cleaned[start_idx:i+1].strip()
                        if cand not in json_candidates:
                            json_candidates.append(cand)
                        break

    # Balanced bracket extraction for array JSON
    bracket_indices = [i for i, c in enumerate(cleaned) if c == '[']
    for start_idx in reversed(bracket_indices):
        depth = 0
        in_string = False
        escape = False
        for i in range(start_idx, len(cleaned)):
            c = cleaned[i]
            if escape:
                escape = False
                continue
            if c == '\\':
                escape = True
                continue
            if c == '"':
                in_string = not in_string
                continue
            if not in_string:
                if c == '[':
                    depth += 1
                elif c == ']':
                    depth -= 1
                    if depth == 0:
                        cand = cleaned[start_idx:i+1].strip()
                        if cand not in json_candidates:
                            json_candidates.append(cand)
                        break

    # Also keep regex fallback candidates
    m_brace = re.search(r"(\{[\s\S]*\})", cleaned)
    if m_brace and m_brace.group(1) not in json_candidates:
        json_candidates.append(m_brace.group(1))

    m_array = re.search(r"(\[[\s\S]*\])", cleaned)
    if m_array and m_array.group(1) not in json_candidates:
        json_candidates.append(m_array.group(1))

    best_result = None
    max_items = 0

    for cand in json_candidates:
        try:
            cand_clean = cand.strip()
            parsed = json.loads(cand_clean)
            if isinstance(parsed, dict):
                info = parsed.get("thong_tin_chung") or {}
                items = parsed.get("danh_sach_hang_muc") or parsed.get("items") or parsed.get("hang_muc") or []
                if not info:
                    info = extract_general_info_from_text(cleaned)
                norm_items = [clean_parsed_item(dict(it)) for it in items]
                norm_items = _merge_page_continuations(norm_items)
                if len(norm_items) > max_items:
                    max_items = len(norm_items)
                    best_result = {
                        "thong_tin_chung": normalize_general_info(info),
                        "danh_sach_hang_muc": norm_items
                    }
            elif isinstance(parsed, list):
                norm_items = [clean_parsed_item(dict(it)) for it in parsed if isinstance(it, dict)]
                norm_items = _merge_page_continuations(norm_items)
                if len(norm_items) > max_items:
                    max_items = len(norm_items)
                    best_result = {
                        "thong_tin_chung": extract_general_info_from_text(cleaned),
                        "danh_sach_hang_muc": norm_items
                    }
        except Exception:
            continue

    if best_result:
        return best_result

    # 2. Try Table Parsing (Markdown / Tab-Delimited)
    table_items = parse_markdown_or_tsv_table(cleaned)
    if table_items:
        table_items = _merge_page_continuations(table_items)
        return {
            "thong_tin_chung": extract_general_info_from_text(cleaned),
            "danh_sach_hang_muc": table_items
        }

    # 3. Fallback: Parse bullet lines e.g. "1. Tên tài sản - Quy cách... - 10 m2"
    bullet_items = []
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    for ln in lines:
        m = re.match(r"^(\d+[\w.]*)\.?\s*(.+?)(?:[:\-–](.+))?$", ln)
        if m:
            stt = m.group(1).strip()
            rest1 = m.group(2).strip()
            rest2 = m.group(3).strip() if m.group(3) else ""
            full = f"{rest1} {rest2}".strip()
            m_qty = re.search(r"(\d+(?:[.,]\d+)?)\s*(m2|m3|m|md|cây|cái|con|kg|chậu|bộ|bụi)\b", full, re.I)
            qty = None
            unit = ""
            if m_qty:
                qty_val, expr = _parse_qty_and_expr(m_qty.group(1))
                qty = qty_val
                unit = m_qty.group(2).strip()
                name = full[:m_qty.start()].strip(" -:,;")
            else:
                name = rest1
            if name:
                bullet_items.append(clean_parsed_item({
                    "stt": stt,
                    "ten_tai_san": name,
                    "quy_cach_kich_thuoc": rest2 if name != rest2 else "",
                    "dvt": unit,
                    "so_luong": qty,
                    "phep_tinh": "",
                    "ghi_chu": ""
                }))

    if bullet_items:
        bullet_items = _merge_page_continuations(bullet_items)

    return {
        "thong_tin_chung": extract_general_info_from_text(cleaned),
        "danh_sach_hang_muc": bullet_items
    }
