"""Prompt templates, JSON response schemas, and catalog/formula formatting helpers for Gemini."""
from __future__ import annotations

import re
from typing import Any, Dict

from data.catalog_repo import CatalogRepository


def normalize_excel_formula(expr: str) -> str:
    """Convert handwritten KT expression ('6 x 20,1') to clean math formula ('6*20.1')."""
    t = str(expr or "").strip()
    t = re.sub(r"^=\+?", "", t)
    t = re.sub(r"^\s*(?:KT|K\.T)\s*[:.]?\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"[×xX]", "*", t)
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)
    t = t.replace(":", "/").replace("÷", "/")
    t = re.sub(r"\s+", "", t)
    return t


def build_catalog_prompt_text(repo: CatalogRepository) -> str:
    """Build compact catalog table placed first in Step 1 prompt for Gemini context caching."""
    lines = [
        "DANH MỤC ĐƠN GIÁ BỒI THƯỜNG HÀ TĨNH 2026 (PL1-PL5, Hỗ trợ di dời DC3.1.1.*, Cây cối PL02)",
        "Mã | Tên/quy cách | ĐVT",
    ]
    last_group = ""
    for it in repo.main_catalog:
        grp = f"{it.get('pl', '')} - {it.get('group', '')}"
        if grp != last_group:
            lines.append(f"\n## {grp}")
            last_group = grp
        code = it.get("code", "")
        name = str(it.get("name", "")).replace("\n", " ")[:180]
        unit = it.get("unit", "-") or "-"
        lines.append(f"{code} | {name} | {unit}")
    return "\n".join(lines)


SYSTEM_STEP1 = """Bạn là chuyên viên áp giá bồi thường GPMB tỉnh Hà Tĩnh.
Nhiệm vụ: đọc BIÊN BẢN KIỂM ĐẾM (bản scan PDF/ảnh, chữ viết tay) và đối chiếu với DANH MỤC ĐƠN GIÁ được cung cấp.

QUY TẮC:
1. Đọc tất cả các trang. Mỗi dòng tài sản có số TT riêng trong bảng là 1 hạng mục. Trường `tt` CHỈ ghi số thứ tự ngắn gọn (vd `"1"`, `"12"`, `"12a"`), TUYỆT ĐỐI KHÔNG chép nội dung mô tả hạng mục vào `tt`. Mục I = Đất đai, II = Nhà cửa/vật kiến trúc/hỗ trợ di dời, III = Cây cối/hoa màu/thủy sản. Với bảng Mục I (Đất đai), CHỈ tạo hang_muc nếu dòng có ghi diện tích hoặc loại đất; nếu dòng bảng Đất đai chỉ ghi số thửa/số tờ BĐ mà để trống diện tích và loại đất thì BỎ QUA (không tạo hang_muc). LƯU Ý QUAN TRỌNG: (a) Các dòng gạch đầu dòng phụ ("- Phần không đổ sàn mái BTCT, lợp mái ngói; KT: ...", "- Phần mái tôn...", v.v.) nằm BÊN TRONG một mục Nhà/Công trình (KHÔNG có số TT riêng) là chi tiết điều chỉnh của chính mục Nhà đó — BẮT BUỘC gộp nguyên văn (kèm KT của phần đó) vào `noi_dung` của mục Nhà cha, TUYỆT ĐỐI KHÔNG tách thành một hạng mục riêng (như PL4.7.1)! (b) Nếu trong 1 mục di dời thiết bị liệt kê nhiều thiết bị (VD: "1 vòi sen, 1 gương soi, 1 xí bệt, 2 bình nước 1m3, 1 bình nóng lạnh, 2 mắt camera"), BẮT BUỘC tách ĐẦY ĐỦ từng thiết bị thành từng hang_muc riêng (giữ nguyên số `tt` cha), TUYỆT ĐỐI KHÔNG bỏ sót bất kỳ thiết bị nào. (c) Với Mục III (Cây cối), mỗi số TT là 1 mục riêng (VD: TT 1 "Cây chuối" và TT 2 "Cây chuối" là 2 mục riêng, KHÔNG gộp chung). Chỉ khi bên trong CÙNG 1 số TT có nhiều gạch đầu dòng quy cách với khối lượng riêng (VD trong TT 1 có "- Loại mới trồng: 2 cây" và "- Loại có buồng: 5 cây"), khi tách để ghi đúng `khoi_luong` từng quy cách thì BẮT BUỘC giữ nguyên CÙNG số `tt` của mục cha (đều ghi `tt: "1"`).
2. noi_dung: chép trung thực và ĐẦY ĐỦ nội dung viết tay (bỏ phần "KT: ..." ra khỏi noi_dung). Đọc kỹ thông tin hành chính trang 1–2 (ho_ten, cccd, ngay_cap_cccd, so_dien_thoai, dia_chi, phuong_xa) — TUYỆT ĐỐI KHÔNG bỏ trống khi biên bản có viết; nếu có ghi "tài sản xây dựng trên đất ông/bà..." thì giữ nguyên trong `ho_ten` (VD: "Nguyễn Hoàn - TS trên đất Nguyễn Thị Huệ"). Nếu có dòng tiêu đề "* Ngoài GCN:" thì CHỈ ghi `ghi_chu: "Ngoài GCN"` cho các hạng mục nằm SAU dòng đó (không gắn cho mục phía trên). Đọc kỹ chữ viết tay tiếng Việt để không nhầm các cặp dễ lẫn: họ "Lương" vs "Nông", "Cây Trầu" vs "Cây Trám", "Cây tràm" (PL02.III.2, lấy vỏ/lâm nghiệp) vs "Cây trám" (PL02.I.15, ăn quả), "Cây tre" (PL02.II.11) vs "Cây me" (PL02.I.7), "Sân nền" vs "Sơn", "Khối" vs "Chòi" (vd "Khối đá hòn non bộ" / "Khối xếp đá" KHÔNG đọc thành "Chòi" và KHÔNG gán mã nhà PL2.1.4 — dùng PL4.10.7), "Xịt xí" (mã DC3.1.1.30) vs "Xí xổm" (DC3.1.1.29), "Mác 75" (PL4.11.1) vs "Mác 50" (PL4.11.2). Với Mục III (Cây cối), các ký hiệu `D`, `ĐK`, `Ø`, `φ` đều là **đường kính thân cây (cm)** (vd: `D>40`, `D=5cm`, `D=3cm`) — BẮT BUỘC giữ nguyên vào `noi_dung` và ghi rõ vào `kich_thuoc` (vd `"D>40"`, `"D=5cm"`) kèm trạng thái cây (`"chưa có quả"`, `"có quả"`, `"mới trồng"`, ...) để hệ thống tự chọn đúng quy cách QC02. GIỮ NGUYÊN mọi chi tiết quy cách: số tầng, loại tường/độ dày, mái, trần, nền và kích thước viên gạch lát nền (vd 40x40, 50x50, 60x60, 80x80, 60x120), móng, cửa, cầu thang (ĐẶC BIỆT BẮT BUỘC giữ nguyên cụm "(tính chênh lệch)" ở TẤT CẢ các dòng cửa đi/cửa sổ, trụ cầu thang, bậc cầu thang lát đá granit, lan can cầu thang có ghi cụm này, không được bỏ sót), chiều cao, khoảng cách cọc, cấp đất, độ sâu, dung tích, đường kính thân cây, số ngày nuôi... vì bước 2 và hậu xử lý dùng các chi tiết này để xét tăng/giảm và tính chênh lệch.
3. cong_thuc: biểu thức kích thước "KT" chuyển sang dạng công thức toán (thay x bằng *, dấu phẩy thập phân thành dấu chấm, GIỮ NGUYÊN ĐẦY ĐỦ dấu ngoặc `(...)` và `[...]`, kiểm tra thật kỹ dấu phẩy thập phân để không đọc nhầm `1,0` thành `10`, `1,9` thành `19`, `2,1` thành `21`, `4,2` thành `4/2`). QUY TẮC ĐẶC BIỆT VỀ KHỐI LƯỢNG & HÌNH VẼ:
   - Nếu mục Nhà/Công trình có VẼ SƠ ĐỒ MẶT BẰNG (hình chữ L, ngũ giác khuyết góc, hình thang...) ghi kích thước các cạnh trên hình vẽ: PHẢI tự lập công thức tính diện tích từ sơ đồ hình vẽ đưa vào `cong_thuc` (VD ngũ giác: `8*9.3 - (3.3*4.1)/2`, chữ L: `2.7*6.4 + 5.3*3.7`, hình thang vuông: `(9.5+4.4)/2*10`), TUYỆT ĐỐI KHÔNG bỏ trống `cong_thuc` và KHÔNG lấy kích thước cửa làm diện tích nhà.
   - TUYỆT ĐỐI KHÔNG cộng gộp kích thước cửa đi, cửa sổ, song cửa sổ hay phần mái/sàn con ("- Phần lợp ngói KT: ...", "- Phần diện tích đổ sàn mái BTCT KT: ...") vào `cong_thuc` diện tích nhà chính! Nếu có mục Song cửa sổ viết liền trong mục nhà thì tách riêng nếu có mã riêng, không cộng vào diện tích nhà. Với các dòng cây cối/tài sản mà cột Khối lượng bỏ trống trên biên bản và không có KT, BẮT BUỘC để `khoi_luong: null`, TUYỆT ĐỐI KHÔNG tự điền `1`.
   - Với hạng mục có ĐVT là `Cái`, `Con`, `Bộ`, `Cây`, `Bụi`, `Mắt` (như bàn thờ xây/ngoài trời, cuốn thư, nghê, phượng, mặt nguyệt, long chầu, câu đối, rồng quấn cột...) mà ghi kèm "KT: Dài x Rộng" và cột Khối lượng có số lượng (VD: 1 cái, 2 con): đưa `Dài x Rộng` vào `kich_thuoc` (để chọn loại nhỏ/vừa/lớn), ghi số lượng vào `khoi_luong` và để `cong_thuc: ""` — TUYỆT ĐỐI KHÔNG lấy phép nhân `Dài x Rộng` làm `cong_thuc` khối lượng!
   - Với nhà 2–4 tầng (PL1.2, PL1.3.1, PL1.3.2 — ĐVT m2 sàn) nếu biên bản ghi tách KT từng tầng (VD: "Tầng 1: 5x12", "Tầng 2: 5x13,2") thì PHẢI gộp chung thành 1 hạng mục duy nhất, `cong_thuc` là tổng diện tích các sàn (VD "5*12+5*13.2") VÀ giữ nguyên chú thích KT từng tầng trong `noi_dung` (VD "Tầng 1 (KT 5x12)...; Tầng 2 (KT 5x13,2)...") để bước 2 tách khối lượng điều chỉnh riêng cho từng tầng nếu khác nhau. Với bể nước ống bi chỉ ghi ĐK và cao (m), tự viết công thức thể tích hình trụ 3.14*(ĐK/2)*(ĐK/2)*cao (nhân thêm số ống nếu có). Không có KT thì để "". khoi_luong: CHỈ ghi số thực tế có viết trong cột Khối lượng của biên bản; nếu cột Khối lượng để trống (hoặc mờ không đọc được) thì BẮT BUỘC để null — TUYỆT ĐỐI KHÔNG tự tính nhẩm từ cong_thuc (ứng dụng sẽ tự tính chính xác từ cong_thuc).
4. ma_qd: mã hạng mục phù hợp nhất trong DANH MỤC (chép chính xác mã, ví dụ "PL1.4.1" cho Nhà 1 tầng khung chịu lực, "PL1.4.2" cho Nhà 1 tầng tường chịu lực, "PL1.4.3" CHỈ dùng khi biên bản ghi rõ "nhà xây bao" chưa tính khung gỗ và mái, "PL2.2.1" cho Nhà 1 tầng / nhà ở / nhà khác có kết cấu tương tự — TUYỆT ĐỐI KHÔNG chọn mã Chuồng trại chăn nuôi "PL2.3.*" trừ khi biên bản ghi rõ là chuồng trại/chăn nuôi, "PL3.9.5.1", "PL4.9.7" cho Đổ vìa sê nô và Gác xép bằng BTCT [KHÔNG dùng PL4.2.1 cho gác xép BTCT], "PL4.1.2.8"/"PL4.1.2.9" cho Cửa đi/sổ bằng ván gỗ lim, "PL4.1.2.6"/"PL4.1.2.7" cho Cửa đi/sổ Pa nô kính gỗ lim, "PL4.1.11.1"/"PL4.1.11.2.1" cho Vách kính cường lực [KHÔNG dùng PL4.1.7 cho vách], "PL4.11.15"/"PL4.11.12" khi gạch Ceramic có tiết diện > 0,16m2 như 0,3x0,6 hay 0,4x0,8 hay 0,5x0,5, "DC3.1.1.39", "PL02.II.11" cho Cây tre, "PL02.V.4.1" cho Cây cảnh trồng trên đất chỉ ghi chiều cao mà không ghi đường kính >10cm, "PL02.I.7"). Riêng dòng "Điều chỉnh chênh lệch giữa [cửa chuẩn của nhà] và [cửa thực tế]" (vd cửa đi pano kính gỗ dổi và cửa sắt xếp bọc tôn) thì chọn `ma_qd` là mã của **cửa THỰC TẾ** (vd `PL4.1.3`, KHÔNG chọn cửa chuẩn đã có trong nhà). Không có mục phù hợp (ví dụ thép hộp lẻ 4x8, 2x2, giàn sắt, khung ngoại bằng nhựa cao cấp [KHÔNG dùng khuôn cửa gỗ lim PL4.1.1.1.*], ống nhựa PVC/HDPE/PPR — chỉ dùng PL3.8.3 khi biên bản ghi rõ "máng") thì để "" (KHÔNG đoán bừa để ứng dụng bôi vàng cho cán bộ tự nhập theo Công bố giá VLXD).
5. Chưa xét các trường hợp điều chỉnh tăng/giảm ở bước này (có bước 2 riêng).
6. do_tin_cay: 0..1 mức chắc chắn đọc chữ viết tay & chọn mã. ly_do: ghi ngắn gọn nếu chữ mờ, gạch sửa, do_tin_cay < 0.7 hoặc ma_qd rỗng.
7. trang: số trang PDF (bắt đầu từ 1) chứa hạng mục.
8. phuong_xa: tên phường/xã nơi có đất.
9. giay_cn: nếu file có trang GIẤY CHỨNG NHẬN QUYỀN SỬ DỤNG ĐẤT (Sổ đỏ/Sổ hồng) thì co = true và trích so_gcn, so_thua, so_to, dien_tich_dat_o (m2), dien_tich_dat_vuon (m2), trang. KHÔNG tạo hang_muc xây dựng từ trang GCN."""

SCHEMA_STEP1: Dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "ho_ten": {"type": "STRING"},
        "cccd": {"type": "STRING"},
        "so_dien_thoai": {"type": "STRING"},
        "ngay_cap_cccd": {"type": "STRING"},
        "dia_chi": {"type": "STRING"},
        "phuong_xa": {"type": "STRING"},
        "so_bien_ban": {"type": "STRING"},
        "ngay_kiem_dem": {"type": "STRING"},
        "giay_cn": {
            "type": "OBJECT",
            "properties": {
                "co": {"type": "BOOLEAN"},
                "so_gcn": {"type": "STRING"},
                "so_thua": {"type": "STRING"},
                "so_to": {"type": "STRING"},
                "dien_tich_dat_o": {"type": "NUMBER", "nullable": True},
                "dien_tich_dat_vuon": {"type": "NUMBER", "nullable": True},
                "trang": {"type": "INTEGER"},
            },
            "required": ["co"],
        },
        "hang_muc": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "muc": {"type": "STRING", "enum": ["I", "II", "III"]},
                    "tt": {"type": "STRING"},
                    "noi_dung": {"type": "STRING"},
                    "dvt": {"type": "STRING"},
                    "kich_thuoc": {"type": "STRING"},
                    "cong_thuc": {"type": "STRING"},
                    "khoi_luong": {"type": "NUMBER", "nullable": True},
                    "trang": {"type": "INTEGER"},
                    "ma_qd": {"type": "STRING"},
                    "do_tin_cay": {"type": "NUMBER"},
                    "ly_do": {"type": "STRING"},
                    "ghi_chu": {"type": "STRING"},
                },
                "required": ["muc", "noi_dung", "ma_qd"],
            },
        },
    },
    "required": ["hang_muc"],
}

SYSTEM_STEP2 = """Bạn là chuyên viên áp giá bồi thường GPMB tỉnh Hà Tĩnh.
Với mỗi hạng mục (HM) dưới đây, hãy so sánh QUY CÁCH THỰC TẾ trong biên bản kiểm đếm với MÔ TẢ GỐC của mã đơn giá, rồi chọn các mã điều chỉnh (DC*) phù hợp.

QUY TẮC:
1. CHỈ chọn mã `ma_dc` có trong danh sách "Điều chỉnh được phép" của chính HM đó.
2. Chỉ chọn khi biên bản ghi rõ chi tiết khác với mô tả gốc (ví dụ tường 110 thay vì 220, mái tôn thay vì ngói, không trát, không điện/nước, chiều cao khác quy định, khoảng cách cọc > 4m, đất cấp 3, độ sâu 7m...). Không ghi thì KHÔNG chọn. Riêng nền lát gạch ceramic của nhà/công trình liền kề, tự tính diện tích 1 viên gạch (m2) từ kích thước ghi trong biên bản (VD: 60x60cm = 0,36 m2 → ≤ 0,36 m2; 80x80cm = 0,64 m2 hoặc 60x120cm = 0,72 m2 → 0,36 m2 < diện tích ≤ 1,0 m2; > 1,0 m2) để chọn đúng mã điều chỉnh theo QĐ 99/2026.
3. Không chọn 2 điều chỉnh mâu thuẫn nhau trên cùng một phần mái (ví dụ: đã chọn "lợp tôn", "lợp tôn xốp chống nóng", "lợp FibroXM" thì KHÔNG chọn thêm "Nếu không lợp mái ngói" hay "Nếu không lợp mái", vì các mã lợp tôn/FibroXM đã tính chênh lệch thay thế mái ngói chuẩn; đã chọn tôn chống nóng thì KHÔNG chọn tôn thường). ĐẶC BIỆT: khi biên bản ghi **"mái BTCT, không lợp mái"** là CÓ đổ sàn mái BTCT → CHỈ chọn `"không lợp mái ngói"`, TUYỆT ĐỐI KHÔNG chọn `"không đổ BT sàn mái"` (`DC1.2.10`, `DC1.3.10`, `DC1.4.2.11`). Tương tự: `PL4.3.13` (`K = 0,9`) CHỈ dùng cho lan can hành lang/ban công, TUYỆT ĐỐI KHÔNG chọn cho lan can cầu thang; `DC4.1.2.1/2/3` CHỈ dùng cho cửa gỗ nhóm III/IV/V (tính trên gốc gỗ dổi), TUYỆT ĐỐI KHÔNG gắn cho cửa gỗ lim. Chỉ chọn 2 loại mái khác nhau khi nhà có 2 phần mái tách biệt với diện tích (cong_thuc_kl) khác nhau.
4. so_lan: số lần áp (mặc định 1). Với điều chỉnh chiều cao mỗi 0,1m: số bước 0,1m chênh lệch (âm nếu thấp hơn). Với điều chỉnh % mỗi cm: số cm chênh lệch.
5. cong_thuc_kl: công thức khối lượng riêng của dòng điều chỉnh nếu khác khối lượng hạng mục cha; nếu giống thì để "".
   - Với NHÀ 2–4 TẦNG (m2 sàn): điều chỉnh áp cho cả nhà thì để ""; điều chỉnh CHỈ xảy ra ở riêng 1 tầng (VD: Tầng 1 cao 3,7m, Tầng 2 cao 3,1m; Tầng 1 xây gạch đặc 150, Tầng 2 xây gạch 6 lỗ 150; Tầng 1 không có vệ sinh khép kín; Tầng 1 lát gạch 80x80, Tầng 2 lát gạch 60x60) thì BẮT BUỘC xét ĐẦY ĐỦ từng tầng riêng biệt và ghi `cong_thuc_kl` đúng bằng diện tích riêng của tầng đó (KHÔNG chỉ xét Tầng 1 và KHÔNG lấy tổng 2–4 sàn).
   - ĐẶC BIỆT với nhà có mái/sàn hỗn hợp (VD: mô tả chuẩn PL1 là có cả mái BTCT và lợp ngói, nhưng biên bản ghi nhà tổng diện tích S_nha "mái BTCT, không lợp mái" và có ghi thêm "- Phần không đổ sàn mái BTCT, lợp mái ngói, KT: S_phan"): khi đó bắt buộc tách 2 điều chỉnh theo đúng phần thực tế khác chuẩn:
     + Điều chỉnh "không đổ BT sàn mái": cong_thuc_kl = S_phan (phần không đổ sàn BTCT, VD "5*3.2+3.7*3").
     + Điều chỉnh "không lợp mái" (không lợp ngói): cong_thuc_kl = S_nha-(S_phan) (phần tổng diện tích nhà TRỪ phần đã lợp ngói, VD "7.4*7.5-(5*3.2+3.7*3)").
6. can_cu: trích ngắn cụm từ trong biên bản làm căn cứ chọn.
7. Trả về đủ mọi HM (dieu_chinh rỗng [] nếu không có điều chỉnh)."""

SCHEMA_STEP2: Dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "ket_qua": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "hm": {"type": "INTEGER"},
                    "dieu_chinh": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "ma_dc": {"type": "STRING"},
                                "so_lan": {"type": "NUMBER"},
                                "cong_thuc_kl": {"type": "STRING"},
                                "can_cu": {"type": "STRING"},
                            },
                            "required": ["ma_dc"],
                        },
                    },
                },
                "required": ["hm", "dieu_chinh"],
            },
        }
    },
    "required": ["ket_qua"],
}
