# Áp giá bồi thường GPMB Hà Tĩnh (Đơn giá 2026 & QĐ46 Cây trồng)

Ứng dụng desktop Python + Microsoft Edge WebView2 (`pywebview`, 100% offline, không cần Node.js/build tool) hỗ trợ tra cứu đơn giá bồi thường thiệt hại về nhà, công trình xây dựng theo Quyết định 99/2026/QĐ-UBND và cây trồng, vật nuôi theo Quyết định 46/2025/QĐ-UBND của UBND tỉnh Hà Tĩnh, lập hồ sơ hộ dân và xuất biên bản Excel.

## Tính năng chính

- Tra cứu nhanh danh mục đơn giá 2026 + PL02 QĐ46 (652 mục chính, 627 điều chỉnh, 300 quy cách cây cối/thủy sản).
- Tính khối lượng từ biểu thức tiếng Việt (`5,2 × 3,4`, `(11,4 + 11,8) x 0,5`), hỗ trợ Chế độ 1 (Tách dòng điều chỉnh) & Chế độ 2 (Gộp điều chỉnh cùng khối lượng), phân nhóm Ngoài mốc, quản lý nhiều hộ dân trong một dự án.
- Quét & đối soát Biên bản kiểm đếm (PDF/ảnh) qua Gemini API (pipeline 2 bước + xoay vòng nhiều API Key + tự nén/chia lô PDF) hoặc dán kết quả từ Gemini Web / AI khác, kèm trình xem PDF đối chiếu song song.
- Tự động lưu (autosave an toàn đa luồng), sao lưu cuốn chiếu định kỳ (15 phút, tối đa 10 bản gần nhất theo từng dự án), hoàn tác / làm lại (`Ctrl+Z` / `Ctrl+Y`).
- Xuất biên bản từng hộ và bảng tổng hợp nhiều hộ sang Excel (`.xlsx`) với công thức sống, tự căn cột và cấu hình sẵn khổ giấy in A4.

## Cài đặt và chạy từ mã nguồn

Workspace hiện chạy với Python 3.14 và các dependency trong `requirements.txt` (thuần `pywebview`, `openpyxl`, `requests`, `PyMuPDF` — không phụ thuộc Qt/PySide6):

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Chạy ứng dụng từ thư mục gốc:

```powershell
python app\main_webview.py
```

Hoặc nhấp đúp `Chay_Ung_Dung.bat` ngay tại thư mục gốc.

## Kiểm thử

Chạy toàn bộ bộ kiểm thử hồi quy bằng `unittest`:

```powershell
python -m unittest discover -s tests -v
```

## Đóng gói bản Windows

Cấu hình PyInstaller (one-dir, không dùng UPX để thân thiện với trình diệt virus) nằm trong `packaging/Ap_Gia_2026_HaTinh.spec`:

```powershell
python -m pip install -r requirements-dev.txt
python -m PyInstaller --clean --noconfirm packaging/Ap_Gia_2026_HaTinh.spec
```

Đầu ra là thư mục `dist\Ap_Gia_2026_HaTinh\Ap_Gia_2026_HaTinh.exe`. File `packaging/installer.iss` dùng thư mục này cùng tài liệu hướng dẫn để tạo bộ cài bằng Inno Setup 6 (`ISCC.exe packaging/installer.iss`).

## Dữ liệu và cấu hình người dùng

- Danh mục đơn giá: `app/data/don_gia_2026.json`.
- Cấu hình & nhật ký trên Windows: `%LOCALAPPDATA%\ApGia\user_config.json` và `%LOCALAPPDATA%\ApGia\logs\apgia.log`.
- Hồ sơ dự án: định dạng `.gpmb` (JSON nén Gzip, tương thích ngược mở `.apgia` và `.json` cũ). Bản sao lưu tự động lưu trong thư mục `backups` cạnh file hồ sơ.

## Cấu trúc mã nguồn

```text
Chay_Ung_Dung.bat          Nhấp đúp để chạy nhanh ứng dụng
app/
  assets/                  Biểu tượng ứng dụng (.ico, .png, .svg)
  core/
    gemini/                Pipeline Gemini API 2 bước (config, prompts, pdf_batches, http_client, result_builder)
    matching/              Bộ đối soát & quy tắc điều chỉnh (types, name_synthesizer, pricing_calc, catalog_router, pl02_matcher, adjustment_matcher, adjustment_rules, post_processors)
    auto_matcher.py        Facade & điều phối AutoPricingMatcher
    gemini_client.py       Facade tương thích cho core.gemini
    ai_paste_parser.py     Phân tích kết quả dán từ AI Web
    calculator.py          Tính biểu thức, làm tròn VND, chuyển số thành chữ
    models.py              Mô hình dữ liệu ProjectData / Household / MainItemBlock / AdjustmentItem
    serializers.py         Đọc/ghi nguyên tử .gpmb / .apgia / .json
  data/                    Bộ đơn giá 2026 + PL02 QĐ46 (don_gia_2026.json, catalog_repo.py)
  export/                  Xuất biểu mẫu Excel .xlsx chuẩn A4 (export_excel.py)
  persistence/             Cấu hình người dùng, đường dẫn, liên kết đuôi file, SessionManager
  web_ui/
    api.py                 WebViewBridge ghép nối các mixin
    state_builder.py       Dựng trạng thái bảng tính & dữ liệu xuất
    project_mixin.py       Quản lý dự án, autosave, backup, undo/redo
    household_mixin.py     Quản lý hộ dân, ngoài mốc, CRUD dòng bảng
    catalog_mixin.py       Tra cứu danh mục & Live Inspector
    scan_mixin.py          Quét AI, duyệt kết quả, render PDF
    settings_export_mixin.py Cài đặt API key & xuất Excel
    static/                Giao diện HTML/CSS/JS 100% offline (index.html, styles.css, app.js, js/*.js)
  main_webview.py          Điểm khởi chạy ứng dụng WebView2
docs/                      Tài liệu hướng dẫn sử dụng (HTML, TXT)
packaging/                 Cấu hình đóng gói Windows (PyInstaller .spec, Inno Setup .iss)
tests/                     Kiểm thử hồi quy & kiểm toán
requirements.txt           Dependency chạy ứng dụng
requirements-dev.txt       Dependency đóng gói Windows
```
