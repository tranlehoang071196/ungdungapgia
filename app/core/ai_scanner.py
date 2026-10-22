"""
AI Scanner module for extracting handwritten inventory records (BBKĐ) using Google Gemini Vision API.
Supports multi-page PDF documents and image files (PNG, JPG).
Optimized with smart JPEG downsampling, parallel page-by-page processing, and real-time progress callbacks.
"""
import os
import io
import logging
import re
import json
import base64
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

logger = logging.getLogger(__name__)

PROMPT_BBKD_EXTRACTION = """
Bạn là trợ lý AI chuyên nhận dạng chữ viết tay và số hóa bảng biểu (OCR) từ tài liệu sang định dạng JSON.
Nhiệm vụ của bạn là đọc kỹ toàn bộ nội dung từ tệp PDF / hình ảnh biên bản kiểm đếm tài sản đính kèm và trích xuất dữ liệu có cấu trúc theo đúng hướng dẫn dưới đây.

LƯU Ý QUAN TRỌNG:
- Nếu bạn chưa nhìn thấy tệp hoặc hình ảnh đính kèm, hãy thông báo nhắc người dùng tải tệp hoặc ảnh biên bản lên để bạn tiến hành đọc dữ liệu.
- Giữ nguyên trung thực mọi số liệu, tên tài sản và phép tính trên biên bản.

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
     + ĐẶC BIỆT chú ý trích xuất đầy đủ các yếu tố kỹ thuật phục vụ phân loại chính xác:
       * Loại vật liệu xây: gạch đặc 110/220, gạch 4-6 lỗ 110/150, gạch táp lô 100/150, gạch 2 lỗ, đá hộc...
       * Kết cấu trụ/giằng: bổ trụ 220, đổ trụ BTCT, trụ gạch 350, giằng khóa BTCT, dán ngói...
       * Trát/hoàn thiện: trát 2 mặt, trát 1 mặt, không trát...
       * Sơn/vôi: có sơn 2 mặt, có sơn 1 mặt, quét vôi ve 2 mặt, không sơn...
       * Trần: có giật cấp trang trí hoa văn, không có khung xương (đóng trực tiếp), trần thạch cao, trần nhựa, trần gỗ...
       * Mái: lợp bạt xếp lượn sóng, lợp tôn xốp cách nhiệt, lợp tôn nhựa lấy sáng, lợp ngói, xà gồ thép...
       * Hàng rào/cổng: khoảng hở (ví dụ hở 15cm, tăng 8cm), có sơn tĩnh điện...
       * Bể nước: đặt chìm dưới mặt đất, đặt nổi, không có nắp...
       * Kích thước gạch ốp lát: ghi rõ kích thước (ví dụ 40x80, 30x45, 60x60, 80x80, 40x40, 50x50, 85x60)...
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

Quy tắc xử lý mục Di dời thiết bị / Thiết bị gắn liền:
- Khi gặp mục hỗ trợ di dời hoặc thiết bị gắn liền có các thiết bị con viết bên dưới với dấu cộng/trừ (+ Bình nóng lạnh, + xí bệt, + vòi sen, + chậu rửa, + gương soi, + đèn sưởi, + quạt hút...):
  + STT: BẮT BUỘC giữ nguyên STT của mục cha (ví dụ: "19"). Các dòng thiết bị con bên dưới để stt="" (hoặc "19.1", "19.2"...). TUYỆT ĐỐI KHÔNG tự ý tăng STT thành 20, 21, 22... cho các thiết bị con này, để tránh làm lệch số thứ tự của các mục chính tiếp theo.

Quy tắc bóc tách phần Đất đai (Bảng "I. Đất đai" hoặc bảng thống kê diện tích đất):
- Nếu tài liệu có bảng "I. Đất đai" (hoặc mục Đất đai với các cột Số thửa, Số tờ BĐ, Diện tích, Loại đất, Nguồn gốc, Ghi chú...):
  + Nếu loại đất là "ODT" hoặc "ONT" (chỉ có đất ở): ghi 1 dòng với ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích đo đạc.
  + Nếu loại đất là "ODT + CLN" hoặc "ONT + CLN" (hoặc trên cùng thửa đất có cả đất ở và đất trồng cây lâu năm/vườn):
    BẮT BUỘC tách thành 2 dòng riêng biệt:
    * Dòng 1: ten_tai_san = "Đất ở", dvt = "m2", so_luong = diện tích đất ở (nếu có số riêng)
    * Dòng 2: ten_tai_san = "Đất trồng cây lâu năm trong cùng thửa đất ở", dvt = "m2", so_luong = diện tích đất CLN (nếu có số riêng)
  + Nếu là các loại đất độc lập khác: CLN ghi "Đất trồng cây lâu năm" (hoặc "Đất trồng cây lâu năm trong cùng thửa đất ở" nếu trong cùng thửa đất ở), HNK ghi "Đất trồng cây hàng năm khác", LUC ghi "Đất trồng lúa"...
  + dvt: "m2".
  + so_luong: Diện tích đất (lấy số diện tích ghi trên biên bản - ưu tiên số tại cột "Trong mốc" hoặc cột "Tổng"; ví dụ trong ảnh là 130,8).
  + quy_cach_kich_thuoc: Ghi thông tin nguồn gốc sử dụng đất nếu có (ví dụ: "GCNQSD ĐẤT").
  + ghi_chu: BẮT BUỘC ghi rõ số thửa và số tờ bản đồ theo đúng cấu trúc: "Thửa <số thửa>, tờ BĐ <số tờ BĐ>" (Ví dụ: Số thửa 296, Số tờ BĐ 32 -> ghi_chu là "Thửa 296, tờ BĐ 32"). Nếu trên biên bản có ghi chú bổ sung thì viết tiếp vào sau dấu chấm phẩy.

Quy tắc quan trọng khi tài liệu có nhiều trang:
- Nếu đầu trang sau có dòng "KT:"/"Kích thước:" hoặc một phép tính đứng riêng trước STT mới, đó là phần tiếp nối của mục cuối trang trước. Trả về dòng này với stt="", ten_tai_san="", đưa công thức vào phep_tinh/quy_cach_kich_thuoc.
- Tuyệt đối không gán dòng KT đầu trang vào mục STT mới ngay bên dưới nó.

Quy tắc số liệu bắt buộc:
- Không tự điền số lượng 1 khi tài liệu không ghi rõ khối lượng. Dùng null cho so_luong nếu không đọc được hoặc không có số; giữ công thức đọc được trong phep_tinh.
- Giữ nguyên số lượng bằng 0 và số âm đúng như tài liệu; không đổi thành số dương.
- Với sub_specs, áp dụng cùng quy tắc: thiếu số lượng thì so_luong=null, không suy đoán.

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
      "so_luong": null,
      "phep_tinh": "(1,8 + 3,4) x 0,3 x 0,4",
      "ghi_chu": ""
    }
  ]
}
```
"""

def extract_images_from_file(
    file_path: str,
    max_pages: Optional[int] = None,
    max_dim: int = 1800,
    quality: int = 85
) -> List[Tuple[bytes, str]]:
    """
    Reads a file (PDF or Image) and returns a list of (image_bytes, mime_type) for all pages.
    Optimized for high-speed AI OCR: uses JPEG compression with resolution capped at max_dim
    to drastically cut payload size (from 80MB+ down to ~2MB for multi-page documents).
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File không tồn tại: {file_path}")

    ext = path.suffix.lower()
    results: List[Tuple[bytes, str]] = []

    if ext == ".pdf":
        import fitz  # PyMuPDF
        doc = fitz.open(str(path))
        num_pages = len(doc)
        if max_pages is not None and max_pages > 0:
            num_pages = min(len(doc), max_pages)
        for page_idx in range(num_pages):
            page = doc[page_idx]
            rect = page.rect
            w, h = rect.width, rect.height
            scale = min(max_dim / max(w, h), 2.0) if max(w, h) > 0 else 1.5
            mat = fitz.Matrix(scale, scale)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            jpg_bytes = pix.tobytes("jpg", jpg_quality=quality)
            results.append((jpg_bytes, "image/jpeg"))
        doc.close()
    elif ext in [".png", ".jpg", ".jpeg", ".bmp", ".webp"]:
        import fitz
        try:
            doc = fitz.open(str(path))
            page = doc[0]
            rect = page.rect
            w, h = rect.width, rect.height
            scale = min(max_dim / max(w, h), 1.0) if max(w, h) > max_dim else 1.0
            mat = fitz.Matrix(scale, scale)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            jpg_bytes = pix.tobytes("jpg", jpg_quality=quality)
            results.append((jpg_bytes, "image/jpeg"))
            doc.close()
        except Exception:
            with path.open("rb") as f:
                mime = "image/png" if ext == ".png" else "image/jpeg"
                results.append((f.read(), mime))
    else:
        raise ValueError(f"Định dạng file không được hỗ trợ: {ext}. Vui lòng chọn file PDF hoặc ảnh (PNG/JPG).")

    return results

def call_gemini_vision_api_page(
    api_key: str,
    img_bytes: bytes,
    mime_type: str = "image/jpeg",
    model: str = "gemini-3.6-flash",
    timeout: int = 40,
    page_number: Optional[int] = None,
    total_pages: Optional[int] = None,
    progress_callback: Optional[Callable[[str, int], None]] = None
) -> Dict[str, Any]:
    """
    Calls Google Gemini REST API for a single page image and returns parsed JSON.
    Uses ultra-fast models and automatic fallback.
    """
    if not api_key:
        raise ValueError("Chưa cấu hình Google Gemini API Key. Vui lòng nhập API Key trong phần Cài đặt.")

    b64_data = base64.b64encode(img_bytes).decode("utf-8")
    page_hint = ""
    if page_number and page_number > 1:
        page_hint = (
            f"\n\nĐây là trang {page_number}/{total_pages or page_number} của tài liệu nhiều trang. "
            "Hãy kiểm tra dòng đầu trang trước khi gán cho STT mới: nếu có KT/phép tính đứng riêng "
            "trước tên mục đầu tiên thì trả thành một dòng tiếp nối với stt và ten_tai_san để trống."
        )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": PROMPT_BBKD_EXTRACTION + page_hint},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": b64_data
                        }
                    }
                ]
            }
        ],
        "generationConfig": {
            "response_mime_type": "application/json",
            "temperature": 0.1,
            "maxOutputTokens": 8192
        }
    }

    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    # Verified active models in Google Generative Language API
    default_candidates = [
        "gemini-3.6-flash",
        "gemini-3-flash-preview",
    ]
    candidate_models = []
    # Ignore deprecated models (2.0, 2.5) that return 404
    if model and not any(dep in model for dep in ["2.0", "2.5"]) and model not in candidate_models:
        candidate_models.append(model)
    for m in default_candidates:
        if m not in candidate_models:
            candidate_models.append(m)

    last_err = ""
    for candidate in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent"
        for attempt in range(2):
            try:
                response = requests.post(url, headers=headers, json=payload, timeout=timeout)
                if response.status_code == 200:
                    res_json = response.json()
                    candidates = res_json.get("candidates", [])
                    if not candidates:
                        raise RuntimeError("Gemini không trả về kết quả nào cho trang này.")

                    content_parts = candidates[0].get("content", {}).get("parts", [])
                    if not content_parts:
                        raise RuntimeError("Nội dung phản hồi từ Gemini rỗng.")

                    raw_text = content_parts[0].get("text", "").strip()
                    if raw_text.startswith("```json"):
                        raw_text = raw_text[7:]
                    elif raw_text.startswith("```"):
                        raw_text = raw_text[3:]
                    if raw_text.endswith("```"):
                        raw_text = raw_text[:-3]

                    parsed = json.loads(raw_text.strip())
                    return parsed

                elif response.status_code in [503, 429]:
                    last_err = f"Model {candidate} tạm thời quá tải hoặc chạm hạn mức (Mã {response.status_code})"
                    wait_sec = 4.0 * (attempt + 1)
                    try:
                        err_json = response.json()
                        err_msg = err_json.get("error", {}).get("message", "")
                        m_wait = re.search(r"[Pp]lease retry in ([0-9.]+)\s*s", err_msg)
                        if m_wait:
                            wait_sec = min(float(m_wait.group(1)) + 1.0, 35.0)
                    except Exception:
                        pass
                    if attempt < 1:
                        if progress_callback:
                            total_s = int(wait_sec)
                            for sec_left in range(total_s, 0, -1):
                                p_num = page_number or 1
                                t_num = total_pages or 1
                                base_pct = 10 + int((p_num - 1) / t_num * 80)
                                progress_callback(
                                    f"⏳ Google AI tạm giới hạn tốc độ (429/503), tự động đợi hồi quota ({sec_left}s)... [Trang {p_num}/{t_num}]",
                                    base_pct
                                )
                                time.sleep(1.0)
                        else:
                            time.sleep(wait_sec)
                        continue
                    else:
                        break

                elif response.status_code == 404:
                    last_err = f"Model {candidate} không khả dụng (404)"
                    break

                else:
                    # Do not echo upstream bodies: they may include request details or credentials.
                    raise RuntimeError(f"Lỗi từ Google Gemini API ({candidate} - Mã {response.status_code}).")

            except json.JSONDecodeError as parse_err:
                last_err = f"Phản hồi JSON không hợp lệ từ {candidate}: {parse_err}"
                if attempt == 0:
                    time.sleep(0.5)
                    continue
                break

            except requests.exceptions.RequestException as req_err:
                last_err = f"Lỗi kết nối tới {candidate} ({type(req_err).__name__})"
                if attempt == 0:
                    time.sleep(1.0)
                    continue
                else:
                    break

    if "429" in last_err or "hạn mức" in last_err:
        raise RuntimeError(
            "Tài khoản Google Gemini API đã chạm hạn mức gói miễn phí (Rate Limit 20 lượt gọi/phút). "
            "Vui lòng đợi khoảng 1-2 phút rồi quét lại, hoặc bấm nút 'Lấy API Key miễn phí' để tạo thêm key mới."
        )
    raise RuntimeError(f"Các mô hình Gemini AI hiện đang quá tải: {last_err}")


def _is_page_continuation(item: Dict[str, Any]) -> bool:
    """Return True for a wrapped table row emitted at the top of the next page."""
    name = str(item.get("ten_tai_san", "") or "").strip()
    stt = str(item.get("stt", "") or "").strip()
    spec = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
    formula = str(item.get("phep_tinh", "") or item.get("phep_tinh_khoi_luong", "") or "").strip()
    def looks_like_formula(value: str) -> bool:
        value_clean = re.sub(r"\s+", " ", value.lower()).strip()
        if re.match(r"^(?:kt|kích\s*thước|kich\s*thuoc)\s*[:=]", value_clean):
            return True
        return bool(re.search(r"\d\s*[+x*/]\s*\d", value_clean)) and not re.search(r"[a-zà-ỹ]{3,}\s+[a-zà-ỹ]{3,}", value_clean)

    is_formula_line = looks_like_formula(name) or looks_like_formula(spec) or looks_like_formula(formula)
    # A continuation has no new asset identity and carries only the wrapped
    # dimensions/calculation. A numbered or named row is kept as a new item.
    return (is_formula_line and (not name or looks_like_formula(name))) or (not name and not stt and bool(spec or formula))


def _merge_page_continuations(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge OCR rows split by a PDF page break into the preceding asset row."""
    merged: List[Dict[str, Any]] = []
    for raw_item in items:
        item = dict(raw_item)
        if not merged or not _is_page_continuation(item):
            merged.append(item)
            continue

        previous = merged[-1]
        previous_spec = str(previous.get("quy_cach_kich_thuoc", "") or "").strip()
        current_spec = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
        current_name = str(item.get("ten_tai_san", "") or "").strip()
        spec_parts = [part for part in (current_spec, current_name) if part]
        for part in spec_parts:
            if part and part not in previous_spec:
                previous_spec = f"{previous_spec} {part}".strip()
        if previous_spec:
            previous["quy_cach_kich_thuoc"] = previous_spec

        current_formula = str(item.get("phep_tinh", "") or item.get("phep_tinh_khoi_luong", "") or "").strip()
        if current_formula and not previous.get("phep_tinh"):
            previous["phep_tinh"] = current_formula

        if not previous.get("dvt") and item.get("dvt"):
            previous["dvt"] = item.get("dvt")
        curr_gc = str(item.get("ghi_chu", "") or "").strip()
        prev_gc = str(previous.get("ghi_chu", "") or "").strip()
        if curr_gc:
            if not prev_gc:
                previous["ghi_chu"] = curr_gc
            elif curr_gc not in prev_gc:
                previous["ghi_chu"] = f"{prev_gc}; {curr_gc}"

        # Gemini sometimes puts the calculated value only on the continuation
        # line. Keep it when the previous page used the default placeholder 1.
        current_qty = item.get("so_luong")
        previous_qty = previous.get("so_luong")
        try:
            if current_qty not in (None, "", 0, 0.0) and float(previous_qty or 0) in (0.0, 1.0) and float(current_qty) not in (0.0, 1.0):
                previous["so_luong"] = current_qty
        except (TypeError, ValueError):
            pass

    return merged


_GENERAL_INFO_ALIASES = {
    "chu_ho": ("chu_ho", "ho_ten", "ten_chu_ho", "ho_va_ten"),
    "cccd": ("cccd", "so_cccd", "cmnd", "so_cmnd"),
    "so_dien_thoai": (
        "so_dien_thoai", "so_dt", "sdt", "dien_thoai", "phone", "mobile",
        "so_dien_thoai_lien_he", "dien_thoai_lien_he",
    ),
    "ngay_cap_cccd": (
        "ngay_cap_cccd", "cccd_ngay_cap", "ngay_cap_cmnd", "ngay_cap_can_cuoc",
        "ngay_cap", "cccd_issue_date",
    ),
    "dia_chi": ("dia_chi", "dia_chi_thu_hoi", "dia_chi_noi_thu_hoi_dat"),
    "so_bien_ban": ("so_bien_ban", "so_bbkd", "so_bien_ban_kiem_dem"),
    "ngay_lap": ("ngay_lap", "ngay_lap_bien_ban", "ngay_kiem_dem"),
}


def normalize_general_info(info: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize common Gemini key variants into the app's stable schema."""
    source = info if isinstance(info, dict) else {}
    normalized = dict(source)
    for canonical, aliases in _GENERAL_INFO_ALIASES.items():
        value = ""
        for alias in aliases:
            candidate = source.get(alias)
            if candidate not in (None, ""):
                value = str(candidate).strip()
                if value:
                    break
        if value:
            normalized[canonical] = value
    return normalized

def scan_document_with_ai(
    file_path: str,
    api_key: str,
    model: str = "gemini-3.6-flash",
    progress_callback: Optional[Callable[[str, int], None]] = None
) -> Dict[str, Any]:
    """
    High-performance multi-page scanner with parallel processing & real-time progress updates.
    Processes pages concurrently using ThreadPoolExecutor, eliminating freeze & token cutoffs.
    """
    if progress_callback:
        progress_callback("📄 Đang nạp file và tối ưu hoá trang ảnh...", 5)

    pages = extract_images_from_file(file_path)
    total_pages = len(pages)
    if total_pages == 0:
        raise ValueError("Không thể trích xuất trang nào từ file đã chọn.")

    # 1. Single Page Document
    if total_pages == 1:
        if progress_callback:
            progress_callback(f"🧠 Đang gửi 1 trang đến Gemini AI ({model})...", 20)
        img_bytes, mime_type = pages[0]
        res = call_gemini_vision_api_page(api_key, img_bytes, mime_type=mime_type, model=model, timeout=45)
        if progress_callback:
            items_count = len(res.get("danh_sach_hang_muc", []))
            progress_callback(f"⚡ Hoàn tất bóc tách 1 trang ({items_count} mục)!", 90)
        res["thong_tin_chung"] = normalize_general_info(res.get("thong_tin_chung", {}))
        return res

    # 2. Multi-Page Document: Process with controlled pacing to respect API rate limits
    if progress_callback:
        progress_callback(f"🧠 Đang khởi chạy bóc tách {total_pages} trang...", 10)

    results_by_page: Dict[int, List[Dict[str, Any]]] = {}
    merged_info: Dict[str, Any] = {}
    failed_pages = []

    for idx in range(total_pages):
        img_b, mime = pages[idx]
        curr_total = sum(len(l) for l in results_by_page.values())
        chu_ho_str = f" • Chủ hộ: {merged_info.get('chu_ho')}" if merged_info.get('chu_ho') else ""
        pct = 10 + int((idx / total_pages) * 80)
        if progress_callback:
            progress_callback(
                f"🧠 Đang bóc tách trang {idx + 1}/{total_pages} ({curr_total} mục{chu_ho_str})...",
                pct
            )

        success = False
        last_page_err = ""
        for retry in range(2):
            try:
                page_res = call_gemini_vision_api_page(
                    api_key,
                    img_b,
                    mime_type=mime,
                    model=model,
                    timeout=50,
                    page_number=idx + 1,
                    total_pages=total_pages,
                    progress_callback=progress_callback
                )
                items = page_res.get("danh_sach_hang_muc", [])
                info = normalize_general_info(page_res.get("thong_tin_chung", {}))
                results_by_page[idx] = items

                for k, v in info.items():
                    if v and not merged_info.get(k):
                        merged_info[k] = v

                success = True
                break
            except Exception as e:
                last_page_err = str(e)
                logger.warning(
                    "Lỗi khi xử lý trang %d (lần %d): %s",
                    idx + 1,
                    retry + 1,
                    e,
                    exc_info=True,
                )
                time.sleep(2.0)

        if not success:
            logger.error("Trang %d thất bại hoàn toàn: %s", idx + 1, last_page_err)
            failed_pages.append(idx + 1)

        # Pause 1.0s between pages to prevent triggering burst rate limits
        if idx < total_pages - 1:
            time.sleep(1.0)

    if failed_pages:
        pages_text = ", ".join(map(str, sorted(failed_pages)))
        raise RuntimeError(
            f"Không thể đọc đầy đủ tài liệu. Trang lỗi: {pages_text}/{total_pages}. "
            "Vui lòng quét lại; chưa có dữ liệu nào được áp vào hồ sơ."
        )

    # Sort all items by original page order
    all_items: List[Dict[str, Any]] = []
    for p_idx in sorted(results_by_page.keys()):
        all_items.extend(results_by_page[p_idx])
    all_items = _merge_page_continuations(all_items)

    if progress_callback:
        progress_callback(f"⚡ Hoàn tất bóc tách {len(all_items)} mục từ {total_pages} trang!", 92)

    return {
        "thong_tin_chung": normalize_general_info(merged_info),
        "danh_sach_hang_muc": all_items
    }

def call_gemini_vision_api(
    api_key: str,
    image_bytes_list: List[bytes],
    model: str = "gemini-flash-lite-latest",
    timeout: int = 90
) -> Dict[str, Any]:
    """
    Backward-compatible wrapper for single or multi-image inputs.
    """
    if len(image_bytes_list) == 1:
        return call_gemini_vision_api_page(api_key, image_bytes_list[0], mime_type="image/jpeg", model=model, timeout=timeout)
    else:
        results_by_page = {}
        merged_info = {}
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {
                executor.submit(call_gemini_vision_api_page, api_key, img, "image/jpeg", model, 45): idx
                for idx, img in enumerate(image_bytes_list)
            }
            for f in as_completed(futures):
                idx = futures[f]
                res = f.result()
                results_by_page[idx] = res.get("danh_sach_hang_muc", [])
                for k, v in res.get("thong_tin_chung", {}).items():
                    if v and not merged_info.get(k):
                        merged_info[k] = v
        all_items = []
        for idx in sorted(results_by_page.keys()):
            all_items.extend(results_by_page[idx])
        return {
            "thong_tin_chung": merged_info,
            "danh_sach_hang_muc": all_items
        }
