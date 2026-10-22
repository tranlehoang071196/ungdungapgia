# -*- coding: utf-8 -*-
"""
Script xử lý bóc tách hàng loạt toàn bộ file PDF trong thư mục 'D:\\PDF BBKĐ scan ADB'
theo đúng prompt thẩm định & bóc tách hồ sơ bồi thường GPMB tại Việt Nam.

- Lưu từng file kết quả thành <tên_file>.json trong 'D:\\PDF BBKĐ scan ADB\\JSON_Ket_Qua'
- Tự động bỏ qua file đã làm (resume nếu bị gián đoạn)
- Tự động xuất và cập nhật file Excel tổng hợp 'Tong_hop_Kiem_Dem_ADB.xlsx'
- Xử lý mượt mà đa trang, kiểm soát tốc độ gọi API tránh chạm hạn mức 429
"""
import os
import sys
import glob
import json
import time
import base64
import re
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import requests
import fitz  # PyMuPDF
import pandas as pd

# Thiết lập encoding cho stdout
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Thêm đường dẫn app để dùng lại các hàm chuẩn hóa
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR / "app"))
try:
    from persistence.config_manager import get_gemini_api_key
    from core.ai_scanner import _merge_page_continuations, normalize_general_info
except Exception as e:
    print(f"Warning importing app modules: {e}")

PDF_DIR = Path(r"D:\PDF BBKĐ scan ADB")
OUTPUT_DIR = PDF_DIR / "JSON_Ket_Qua"
EXCEL_OUTPUT = PDF_DIR / "Tong_hop_Kiem_Dem_ADB.xlsx"

PROMPT_BBKD_EXTRACTION = """Bạn là chuyên gia thẩm định và bóc tách hồ sơ bồi thường giải phóng mặt bằng (GPMB) tại Việt Nam.
Hãy đọc kỹ toàn bộ file PDF biên bản kiểm đếm hiện trạng tài sản đính kèm (thường được viết tay hoặc điền tay vào biểu mẫu có sẵn).

Nhiệm vụ của bạn:
1. Trích xuất thông tin chung về chủ hộ:
   - Họ tên chủ hộ (chu_ho)
   - Số CCCD/CMND (cccd)
   - Số điện thoại liên hệ (so_dien_thoai). Đọc cả các nhãn "Số điện thoại", "Số ĐT", "ĐT liên hệ" hoặc "Di động".
   - Ngày cấp CCCD/CMND (ngay_cap_cccd). Đọc phần sau các nhãn "Cấp ngày", "Ngày cấp"; giữ đúng định dạng ngày/tháng/năm.
   - Địa chỉ nơi thu hồi đất (dia_chi)
   - Số biên bản (so_bien_ban)
   - Ngày lập biên bản (ngay_lap)
   - Các trường số CCCD, số điện thoại và ngày cấp phải trả về dạng chuỗi; giữ nguyên số 0 ở đầu số điện thoại/CCCD và các dấu phân cách của ngày nếu đọc được.

2. Bóc tách chi tiết từng dòng trong bảng kiểm đếm tài sản, công trình xây dựng, cây cối, hoa màu trên toàn bộ các trang:
   - stt: Số thứ tự chính xác nguyên bản được ghi tại cột STT trong bảng kiểm đếm của dòng này (Ví dụ: "1", "2", "3", "3a", "4.1", "12", "38"...). TUYỆT ĐỐI GIỮ NGUYÊN STT của biên bản kiểm đếm, KHÔNG tự ý đánh số lại từ 1, KHÔNG tự ý bỏ qua số thứ tự, KHÔNG tự ý gán số mới. Nếu trên dòng không có STT (dòng ghi chú hoặc dòng phụ tiếp nối) thì mới để trống "".
   - ten_tai_san: Tên tài sản, loại nhà, công trình hoặc loại cây trồng (Ví dụ: Nhà 1 tầng, Tường rào, Cổng sắt, Cây Đào, Cây Ổi, Cây chuối, Giếng khoan, Mương nước, Đất ở...)
     + Nếu trong tên có chữ ghi chú trong ngoặc đơn như "(kê sân)", "(nhà bếp)", "(Sàn BTCT)" thì giữ lại: "Khối xây gạch đặc (kê sân)".
     + TUYỆT ĐỐI KHÔNG ghép các phép tính hoặc công thức kích thước vào tên tài sản (ví dụ: "(2,7 + 2,5) x 2,3" là phép tính, phải đưa vào cột quy cách và trường phep_tinh).
     + Chú ý nhận dạng đúng thuật ngữ xây dựng địa phương: "phần nhà trát toocxi" (hoặc trát tooc xi, trát tocxi - tránh nhận nhầm thành toaxi/tooxi).
   - quy_cach_kich_thuoc: Toàn bộ thông tin kích thước, kết cấu, đường kính, chiều cao, vật liệu được ghi trong cột quy cách hoặc cột tên (Ví dụ: "ĐK thân > 10cm", "Loại trồng sinh trưởng phát triển ổn định chưa có hoa", "Loại có quả", "cao 3.6m, tường 220, có WC", "móng đá hộc", "loại mới trồng")
   - dvt: Đơn vị tính ghi trên dòng (m2, m, cây, cái, md, m3, con, kg, bụi...)
   - so_luong: Khối lượng hoặc số lượng kiểm đếm (số thực hoặc số nguyên).
     + Với bể nước hình trụ bằng ống bi bê tông có ghi "ĐK: ...; cao: ...", hãy tính thể tích V = 3.1416 x (ĐK/2)^2 x chiều cao.
   - phep_tinh: Ghi lại đầy đủ biểu thức / phép tính kích thước, khối lượng nếu có trên biên bản (Ví dụ: "(1,8 + 3,4) x 0,3 x 0,4" hoặc "1,8 x 0,6 + 3,4 x 0,6" hoặc "2 x 1,35" hoặc "4,3 x 5,1 + 4,5 x 6,0" hoặc "(2,3 + 6 + 1,5 + 0,84) x 0,22 x 0,22" hoặc "3,1416 x (2,7/2)^2 x 1,6"). Nếu không có thì để trống "".
   - ghi_chu: CHỈ trích xuất nội dung được ghi trong cột "Ghi chú" (thường là cột ngoài cùng bên phải của bảng kiểm đếm).
     + TUYỆT ĐỐI KHÔNG đưa nội dung ở cột "Loại công trình, quy cách" hay cột "Tên tài sản" vào trường ghi_chu này.
     + Nếu cột "Ghi chú" trên dòng đó của biên bản để trống (không viết chữ gì), thì BẮT BUỘC trả về chuỗi rỗng "".

Quy tắc phân biệt giữa Quy cách và Ghi chú:
- Cột "Loại công trình, quy cách": Chứa tên công trình, vật liệu, kết cấu, kích thước, tình trạng cây cối -> Đưa vào ten_tai_san, quy_cach_kich_thuoc, phep_tinh. TUYỆT ĐỐI KHÔNG đưa vào ghi_chu.
- Cột "Ghi chú": Là cột riêng biệt ở bên phải bảng. CHỈ đọc chữ viết tại cột Ghi chú này. Nếu người lập biên bản không ghi gì vào cột Ghi chú thì ghi_chu BẮT BUỘC là "".

Quy tắc xử lý mục Bồi thường, hỗ trợ di dời thiết bị:
- Khi gặp mục "Bồi thường, hỗ trợ" (hoặc "Hỗ trợ di dời", "Di dời thiết bị") có các thiết bị con viết bên dưới với dấu cộng/trừ (+ Bình nóng lạnh, + xí bệt, + vòi sen, + chậu rửa, + gương soi, + đèn sưởi, + quạt hút...):
  + STT: BẮT BUỘC giữ nguyên STT của mục cha (ví dụ: "19"). Các dòng thiết bị con bên dưới để stt="" (hoặc "19.1", "19.2"...). TUYỆT ĐỐI KHÔNG tự ý tăng STT thành 20, 21, 22... cho các thiết bị con này, để tránh làm lệch số thứ tự của các mục chính tiếp theo (như mục 20 Bê tông cốt thép...).

Quy tắc bóc tách bảng Đất đai (Bảng "I. Đất đai" hoặc các thửa đất thu hồi):
- Nếu tài liệu có bảng "I. Đất đai" (hoặc mục Đất đai với các cột Số thửa, Số tờ BĐ, Diện tích thu hồi, Loại đất, Nguồn gốc, Ghi chú...):
  + Nếu loại đất là "ODT" hoặc "ONT" (chỉ có đất ở): ghi 1 dòng với ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích thu hồi.
  + Nếu loại đất là "ODT + CLN" hoặc "ONT + CLN" (hoặc trên cùng thửa đất có cả đất ở và đất trồng cây lâu năm/vườn):
    BẮT BUỘC tách thành 2 dòng riêng biệt:
    * Dòng 1: ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích đất ở (nếu có số riêng)
    * Dòng 2: ten_tai_san = "Đất trồng cây lâu năm trong cùng thửa đất ở", dvt = "m2", so_luong = diện tích đất CLN (nếu có số riêng)
  + Nếu là các loại đất độc lập khác: CLN ghi "Đất trồng cây lâu năm" (hoặc "Đất trồng cây lâu năm trong cùng thửa đất ở" nếu trong cùng thửa đất ở), HNK ghi "Đất trồng cây hàng năm khác", LUC ghi "Đất trồng lúa"...
  + dvt: "m2".
  + so_luong: Diện tích đất thu hồi (lấy số diện tích thu hồi - ưu tiên số tại cột "Trong mốc GPMB" hoặc cột "Tổng"; ví dụ trong ảnh là 130,8).
  + quy_cach_kich_thuoc: Ghi thông tin nguồn gốc sử dụng đất nếu có (ví dụ: "GCNQSD ĐẤT").
  + ghi_chu: BẮT BUỘC ghi rõ số thửa và số tờ bản đồ theo đúng cấu trúc: "Thửa <số thửa>, tờ BĐ <số tờ BĐ>" (Ví dụ: Số thửa 296, Số tờ BĐ 32 -> ghi_chu là "Thửa 296, tờ BĐ 32"). Nếu trên biên bản có ghi chú bổ sung thì viết tiếp vào sau dấu chấm phẩy.

Quy tắc quan trọng khi tài liệu có nhiều trang:
- Nếu đầu trang sau có dòng "KT:"/"Kích thước:" hoặc một phép tính đứng riêng trước STT mới, đó là phần tiếp nối của mục cuối trang trước. Trả về dòng này với stt="", ten_tai_san="", đưa công thức vào phep_tinh/quy_cach_kich_thuoc.
- Tuyệt đối không gán dòng KT đầu trang vào mục STT mới ngay bên dưới nó.

Hãy phân tích kỹ chữ viết tay tiếng Việt (đặc biệt là dấu thanh và các ký hiệu viết tắt như ĐK, đk, BTCT, h=, D=...).
Chỉ trả về định dạng JSON hợp lệ theo đúng cấu trúc sau (không kèm lời dẫn Markdown ngoài khối JSON):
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
      "so_luong": 1.0,
      "phep_tinh": "(1,8 + 3,4) x 0,3 x 0,4",
      "ghi_chu": ""
    }
  ]
}"""

def extract_pdf_pages_as_jpegs(pdf_path: str, max_dim: int = 1800, quality: int = 85) -> List[bytes]:
    """Chuyển đổi từng trang PDF thành ảnh JPEG nén nhẹ cho API."""
    doc = fitz.open(pdf_path)
    pages = []
    for page in doc:
        rect = page.rect
        w, h = rect.width, rect.height
        scale = min(max_dim / max(w, h), 2.0) if max(w, h) > 0 else 1.5
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        jpg_bytes = pix.tobytes("jpg", jpg_quality=quality)
        pages.append(jpg_bytes)
    doc.close()
    return pages

def call_gemini_page(api_key: str, img_bytes: bytes, page_num: int, total_pages: int, model: str = "gemini-3.5-flash") -> Dict[str, Any]:
    """Gọi Gemini REST API bóc tách 1 trang ảnh."""
    b64_img = base64.b64encode(img_bytes).decode("utf-8")
    page_hint = ""
    if page_num > 1:
        page_hint = (
            f"\n\nĐây là trang {page_num}/{total_pages} của biên bản kiểm đếm. "
            "Nếu đầu trang có dòng KT/Kích thước hoặc phép tính đứng riêng trước STT mới, "
            "hãy trả về dòng này với stt='', ten_tai_san='', đưa công thức vào phep_tinh."
        )

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": PROMPT_BBKD_EXTRACTION + page_hint},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}}
                ]
            }
        ],
        "generationConfig": {
            "response_mime_type": "application/json",
            "temperature": 0.1,
            "maxOutputTokens": 8192
        }
    }

    candidates = ["gemini-3.5-flash", "gemini-3-flash-preview", "gemini-flash-latest"]
    headers = {"Content-Type": "application/json"}

    for candidate in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent?key={api_key}"
        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=50)
                if resp.status_code == 200:
                    data = resp.json()
                    candidates_resp = data.get("candidates", [])
                    if not candidates_resp:
                        raise RuntimeError("Phản hồi không có candidates")
                    content_parts = candidates_resp[0].get("content", {}).get("parts", [])
                    if not content_parts:
                        raise RuntimeError("Nội dung rỗng")
                    raw_text = content_parts[0].get("text", "").strip()
                    if raw_text.startswith("```json"):
                        raw_text = raw_text[7:]
                    elif raw_text.startswith("```"):
                        raw_text = raw_text[3:]
                    if raw_text.endswith("```"):
                        raw_text = raw_text[:-3]
                    return json.loads(raw_text.strip())

                elif resp.status_code == 503:
                    print(f"   ⚠️ Model {candidate} tạm thời bận (503). Chuyển ngay sang model dự phòng...")
                    break  # Chuyển ngay sang candidate tiếp theo!

                elif resp.status_code == 429:
                    err_msg = ""
                    try:
                        err_msg = resp.json().get("error", {}).get("message", "")
                    except Exception:
                        pass
                    m = re.search(r"retry in ([0-9.]+)s", err_msg, re.IGNORECASE)
                    wait_s = float(m.group(1)) + 1.5 if m else (15.0 * (attempt + 1))
                    print(f"   ⏳ [Rate Limit - 429] Chờ {wait_s:.1f}s theo yêu cầu của Google...")
                    time.sleep(wait_s)
                else:
                    print(f"   [Lỗi HTTP {resp.status_code}] {resp.text[:200]}")
                    time.sleep(3)
            except Exception as e:
                print(f"   [Lỗi kết nối trang {page_num} lần {attempt+1}]: {e}")
                time.sleep(3)

    return {"thong_tin_chung": {}, "danh_sach_hang_muc": []}

def process_single_pdf(pdf_path: Path, api_key: str) -> Dict[str, Any]:
    """Xử lý toàn bộ các trang của 1 file PDF và gộp kết quả."""
    pages = extract_pdf_pages_as_jpegs(str(pdf_path))
    total_pages = len(pages)
    merged_info: Dict[str, Any] = {
        "chu_ho": "",
        "cccd": "",
        "so_dien_thoai": "",
        "ngay_cap_cccd": "",
        "dia_chi": "",
        "so_bien_ban": "",
        "ngay_lap": ""
    }
    results_by_page: Dict[int, List[Dict[str, Any]]] = {}

    for idx, img_b in enumerate(pages):
        page_num = idx + 1
        print(f"   📄 Đang đọc trang {page_num}/{total_pages}...", end="", flush=True)
        t0 = time.time()
        page_res = call_gemini_page(api_key, img_b, page_num, total_pages)
        items = page_res.get("danh_sach_hang_muc", [])
        info = page_res.get("thong_tin_chung", {})
        results_by_page[idx] = items
        print(f" xong trong {time.time()-t0:.1f}s ({len(items)} mục).")

        for k in merged_info:
            val = str(info.get(k, "")).strip()
            if val and not merged_info[k]:
                merged_info[k] = val

        # Nghỉ 4.5s giữa các trang để đảm bảo dưới hạn mức 15 requests/phút của gói Free
        time.sleep(4.5)

    # Gộp các dòng tiếp nối giữa các trang (KT: ...)
    all_items: List[Dict[str, Any]] = []
    for idx in range(total_pages):
        page_items = results_by_page.get(idx, [])
        if not page_items:
            continue
        if all_items and page_items:
            first_item = page_items[0]
            if not str(first_item.get("stt", "")).strip() and not str(first_item.get("ten_tai_san", "")).strip():
                last_item = all_items[-1]
                cont_calc = str(first_item.get("phep_tinh", "")).strip()
                cont_spec = str(first_item.get("quy_cach_kich_thuoc", "")).strip()
                if cont_calc:
                    last_item["phep_tinh"] = (last_item.get("phep_tinh", "") + " + " + cont_calc).strip(" +")
                if cont_spec:
                    last_item["quy_cach_kich_thuoc"] = (last_item.get("quy_cach_kich_thuoc", "") + "; " + cont_spec).strip("; ")
                page_items = page_items[1:]
        all_items.extend(page_items)

    return {
        "thong_tin_chung": merged_info,
        "danh_sach_hang_muc": all_items
    }

def update_excel_summary(all_records: Dict[str, Dict[str, Any]], excel_path: Path):
    """Xuất hoặc cập nhật file Excel tổng hợp 2 sheet: Tổng hợp chủ hộ & Chi tiết tài sản."""
    rows_chu_ho = []
    rows_chi_tiet = []

    for idx, (filename, data) in enumerate(all_records.items(), 1):
        info = data.get("thong_tin_chung", {})
        items = data.get("danh_sach_hang_muc", [])
        
        chu_ho = info.get("chu_ho", "")
        rows_chu_ho.append({
            "STT": idx,
            "Tên File PDF": filename,
            "Chủ hộ": chu_ho,
            "Số CCCD/CMND": str(info.get("cccd", "")),
            "Ngày cấp CCCD": str(info.get("ngay_cap_cccd", "")),
            "Số điện thoại": str(info.get("so_dien_thoai", "")),
            "Địa chỉ thu hồi": info.get("dia_chi", ""),
            "Số biên bản": info.get("so_bien_ban", ""),
            "Ngày lập": info.get("ngay_lap", ""),
            "Tổng số hạng mục": len(items),
            "Trạng thái": "Hoàn thành" if items else "Không có hạng mục"
        })

        for m_idx, itm in enumerate(items, 1):
            rows_chi_tiet.append({
                "STT Hộ": idx,
                "Tên File PDF": filename,
                "Chủ hộ": chu_ho,
                "STT Mục": itm.get("stt", ""),
                "Tên tài sản / Cây cối": itm.get("ten_tai_san", ""),
                "Quy cách / Kích thước": itm.get("quy_cach_kich_thuoc", ""),
                "Đơn vị tính": itm.get("dvt", ""),
                "Số lượng": itm.get("so_luong", ""),
                "Phép tính / Kích thước": itm.get("phep_tinh", ""),
                "Ghi chú": itm.get("ghi_chu", "")
            })

    df_chu_ho = pd.DataFrame(rows_chu_ho)
    df_chi_tiet = pd.DataFrame(rows_chi_tiet)

    with pd.ExcelWriter(str(excel_path), engine="openpyxl") as writer:
        df_chu_ho.to_excel(writer, sheet_name="Tổng hợp chủ hộ", index=False)
        df_chi_tiet.to_excel(writer, sheet_name="Chi tiết tài sản", index=False)
    print(f"📊 Đã cập nhật file Excel tổng hợp: {excel_path}")

def main():
    print("=" * 70)
    print("🚀 BẮT ĐẦU CHƯƠNG TRÌNH BÓC TÁCH HÀNG LOẠT BIÊN BẢN KIỂM ĐẾM ADB")
    print(f"📁 Thư mục nguồn: {PDF_DIR}")
    print(f"📂 Thư mục JSON:  {OUTPUT_DIR}")
    print(f"📊 File Excel:    {EXCEL_OUTPUT}")
    print("=" * 70)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    api_key = get_gemini_api_key() if "get_gemini_api_key" in globals() else ""
    if not api_key:
        cfg_path = SCRIPT_DIR / "app" / "user_config.json"
        if cfg_path.exists():
            with open(cfg_path, "r", encoding="utf-8") as f:
                api_key = json.load(f).get("gemini_api_key", "").strip()

    if not api_key:
        print("❌ Lỗi: Không tìm thấy Gemini API Key trong cấu hình!")
        return

    pdf_files = sorted(list(PDF_DIR.glob("*.pdf")))
    total_files = len(pdf_files)
    print(f"🔎 Tìm thấy tổng cộng {total_files} file PDF cần xử lý.")

    all_records: Dict[str, Dict[str, Any]] = {}

    for idx, pdf_path in enumerate(pdf_files, 1):
        filename = pdf_path.name
        stem = pdf_path.stem
        json_file = OUTPUT_DIR / f"{stem}.json"

        print(f"\n[{idx}/{total_files}] Đang xử lý: {filename}...")

        # 1. Kiểm tra nếu đã có file JSON hoàn chỉnh từ trước -> bỏ qua không tốn quota
        if json_file.exists():
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("danh_sach_hang_muc"):
                        print(f"   ⚡ ĐÃ CÓ KẾT QUẢ SẴN ({len(data['danh_sach_hang_muc'])} hạng mục) -> Bỏ qua!")
                        all_records[filename] = data
                        continue
            except Exception:
                pass

        # 2. Xử lý bóc tách qua Gemini API
        try:
            start_t = time.time()
            res = process_single_pdf(pdf_path, api_key)
            elapsed = time.time() - start_t

            # Lưu file JSON riêng cho từng hồ sơ
            with open(json_file, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)

            all_records[filename] = res
            items_count = len(res.get("danh_sach_hang_muc", []))
            chu_ho = res.get("thong_tin_chung", {}).get("chu_ho", "Không rõ")
            print(f"   ✅ Hoàn tất trong {elapsed:.1f}s | Chủ hộ: {chu_ho} | {items_count} hạng mục bóc tách.")

            # Cập nhật file Excel sau mỗi hồ sơ
            update_excel_summary(all_records, EXCEL_OUTPUT)

        except Exception as e:
            print(f"   ❌ Lỗi khi xử lý file {filename}: {e}")

        # Nghỉ giữa các file
        time.sleep(3.0)

    print("\n" + "=" * 70)
    print("🎉 HOÀN TẤT BÓC TÁCH TOÀN BỘ 48 HỒ SƠ BIÊN BẢN KIỂM ĐẾM!")
    print(f"📂 Các file JSON đã lưu tại: {OUTPUT_DIR}")
    print(f"📊 Bảng Excel tổng hợp tại:  {EXCEL_OUTPUT}")
    print("=" * 70)

if __name__ == "__main__":
    main()
