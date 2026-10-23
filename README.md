# Áp giá bồi thường QĐ46 Hà Tĩnh

Ứng dụng desktop Python/PySide6 hỗ trợ tra cứu đơn giá theo Quyết định 46/2025/QĐ-UBND của UBND tỉnh Hà Tĩnh, lập hồ sơ hộ dân và xuất biên bản.

## Tính năng

- Tra cứu danh mục đơn giá và các điều chỉnh theo phạm vi, quy cách.
- Tính khối lượng và thành tiền; hỗ trợ quản lý nhiều hộ trong một dự án, tự lưu và phục hồi phiên làm việc.
- Nhập kết quả nhận dạng từ Gemini Web hoặc công cụ AI khác, sau đó đối soát với danh mục đơn giá.
- Xuất biên bản và bảng tổng hợp sang Excel, Word.

## Cài đặt và chạy từ mã nguồn

Workspace hiện tại đã chạy với Python 3.14.6 và các dependency được khóa trong `requirements.txt`. Chưa kiểm tra khả năng chạy với phiên bản Python khác.

Trên Windows, tạo môi trường ảo và cài dependency:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Chạy ứng dụng từ thư mục repository:

```powershell
python app\main_pyside6.py
```

Hoặc, sau khi đã cài dependency, chạy `app\Chay_App_PySide6.bat`.

## Kiểm thử

Các kiểm thử hồi quy dùng thư viện `unittest` có sẵn trong Python:

```powershell
python -m unittest discover -s tests -v
```

## Tạo bản Windows

Đã có cấu hình PyInstaller một tệp trong `Ap_Gia_QD46_HaTinh.spec`. Cài dependency đóng gói rồi chạy từ thư mục gốc:

```powershell
python -m pip install -r requirements-dev.txt
python -m PyInstaller --clean --noconfirm Ap_Gia_QD46_HaTinh.spec
```

Đầu ra dự kiến là `dist\Ap_Gia_QD46_HaTinh.exe`. `installer.iss` dùng tệp này cùng hướng dẫn sử dụng; để tạo bộ cài cần cài Inno Setup 6 và chạy `ISCC.exe installer.iss` từ thư mục gốc. Cấu hình bộ cài dùng tên ứng dụng và tên tệp thực tế. Phiên bản phát hành, nhà phát hành và chữ ký số chưa được khai báo vì workspace chưa cung cấp thông tin đã xác nhận.

## Tải bản phát hành

Khi có bản phát hành, tải tệp cài đặt hoặc bản portable tại [trang Releases](https://github.com/tranlehoang071196/ungdungapgia/releases). Repository đã được xác minh; hiện chưa có bản phát hành.

## Dữ liệu và cấu hình người dùng

Danh mục chính được đóng gói từ `app/data/du_lieu_qd46.json`. Mã nguồn và các tài nguyên đi kèm ứng dụng nằm trong `app/`.

Trên Windows, cấu hình và nhật ký nằm dưới `%LOCALAPPDATA%\ApGia` (`user_config.json` và `logs\apgia.log`). Bản phục hồi nằm trong `Recovery`; các bản sao lưu theo thời gian nằm trong `Recovery\backups` (mỗi 15 phút, giữ tối đa 10 bản gần nhất). Hồ sơ chính `.apgia` được lưu tại vị trí người dùng chọn bằng chức năng Lưu/Lưu thành. Nếu có `app/user_config.json` cũ, ứng dụng đọc cấu hình đó cho tới khi cấu hình được ghi vào vị trí người dùng; tệp cũ không bị xóa.

## Cấu trúc

```text
app/
  core/             Tính toán, mô hình và tuần tự hóa hồ sơ
  data/             Bộ tra cứu dữ liệu QĐ46
  persistence/      Cấu hình, đường dẫn người dùng, lưu phiên
  ui/               Giao diện PySide6
  export_excel.py
  export_word.py
  main_pyside6.py
tests/              Kiểm thử hồi quy giá, tra cứu, Excel và Word
requirements.txt    Dependency chạy ứng dụng
requirements-dev.txt Dependency đóng gói Windows
Ap_Gia_QD46_HaTinh.spec Cấu hình PyInstaller
installer.iss       Cấu hình Inno Setup
```

## Giấy phép

Repository hiện chưa có tệp giấy phép. Người duy trì cần xác nhận quyền cấp phép mã nguồn và quyền phân phối các tài nguyên đi kèm (biểu tượng, tài liệu hướng dẫn, dữ liệu) trước khi thêm giấy phép MIT hoặc phát hành công khai.
