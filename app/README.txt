========================================================================
   PHẦN MỀM ÁP GIÁ BỒI THƯỜNG GPMB (HÀ TĨNH PRO - QĐ 46/2025/QĐ-UBND)
   Phiên bản: PySide6 Workstation Edition (Chạy độc lập Portable)
   Căn cứ pháp lý: Quyết định số 46/2025/QĐ-UBND ngày 14/8/2025 UBND tỉnh Hà Tĩnh
========================================================================

HƯỚNG DẪN SỬ DỤNG:
1. KHỞI CHẠY PHẦN MỀM:
   - Nhấp đúp trực tiếp vào file "Ap_Gia_QD46_HaTinh.exe" để mở app ngay lập tức (không cần cài đặt Python).
   - Hoặc nhấp vào "Chay_App_PySide6.bat" nếu muốn chạy qua môi trường Python trên máy.

2. CÁC TÍNH NĂNG CHÍNH:
   - Quản lý danh sách nhiều hộ gia đình bên cột trái (Thêm hộ, xóa hộ, đổi tên, sao chép hộ, tự động lưu phiên làm việc).
   - ➕ Thêm Mục chính: Tra cứu nhanh theo từ khóa, hỗ trợ chia nhóm cây con (Cây Na, Đào, Mơ, Mận, Ổi, Khế...).
   - ➕ Thêm Điều chỉnh / Quy cách:
     + Với Nhà cửa / Vật kiến trúc: Tự động nạp đúng các trường hợp điều chỉnh theo STT/phạm vi của mục chính đó trong QĐ 46 (hỗ trợ tính bước nhảy tăng/giảm theo độ lệch thực tế).
     + Với Cây cối / Hoa màu (Phụ lục 2): Tự động nạp bảng quy cách kích thước/đường kính chuẩn QĐ 46, tích chọn và nhập khối lượng tương ứng.
   - 🗑️ Xóa tất cả / Xóa dòng: Hỗ trợ Undo / Redo toàn diện bằng Ctrl+Z và Ctrl+Y.
   - 👁️ Xem trước: Xem trước biên bản áp giá bồi thường chi tiết theo form mẫu chuẩn pháp lý.
   - 📊 Xuất Excel (.xlsx): Xuất bảng tính chi tiết từng hộ hoặc toàn bộ dự án với đầy đủ công thức số học.
   - 📄 Xuất Word (.docx): Xuất biên bản bồi thường chuẩn thể thức Nghị định 30/2020/NĐ-CP có phần ký tên hội đồng bồi thường.

3. LƯU Ý DỮ LIỆU:
   - File "data/du_lieu_qd46.json" chứa 1.778 hạng mục chuẩn của Quyết định 46/2025/QĐ-UBND.
   - Hồ sơ chính (.apgia) được lưu tại vị trí người dùng chọn bằng chức năng Lưu/Lưu thành.
   - Trên Windows, bản phục hồi tự động nằm trong "%LOCALAPPDATA%\ApGia\Recovery"; bản sao lưu theo thời gian nằm trong thư mục con "backups" (mỗi 15 phút, giữ tối đa 10 bản gần nhất).
========================================================================
