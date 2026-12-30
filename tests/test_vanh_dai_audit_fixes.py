"""Regression tests for all Gemini interpretation & pricing audit fixes
discovered in the Vành Đai Phía Đông GĐ2 (Đại Nài) 12-household BBKĐ audit.
"""
from __future__ import annotations

import pytest

from core.auto_matcher import AutoPricingMatcher
from core.gemini.result_builder import apply_step2_adjustments, build_results_from_step1
from core.matching.post_processors import sanitize_ai_code
from data.catalog_repo import CatalogRepository


@pytest.fixture(scope="module")
def repo() -> CatalogRepository:
    return CatalogRepository()


class TestSanitizeAiCodeVanhDai:
    def test_granite_cladding_color_guard(self):
        assert sanitize_ai_code("PL4.11.19", "Ốp đá granit màu xám", "(0,2x1)x4") == "PL4.11.21"
        assert sanitize_ai_code("PL4.11.19", "Ốp đá granit tự nhiên màu đen") == "PL4.11.20"
        assert sanitize_ai_code("PL4.11.21", "Ốp đá granit màu vàng") == "PL4.11.19"

    def test_gac_xep_btct_rewritten_from_cau_thang(self):
        assert sanitize_ai_code("PL4.2.1", "Gác xép bằng BTCT", "2,2x2,7") == "PL4.9.7"
        assert sanitize_ai_code("PL4.2.1", "Cầu thang BTCT thô", "6,8x0,85") == "PL4.2.1"

    def test_tru_go_lim_cross_section_tiers(self):
        # 0.2 x 0.2 = 0.04 m2 -> <= 0.06 m2 (PL4.2.21, not PL4.2.22)
        assert sanitize_ai_code("PL4.2.22", "Trụ cầu thang bằng gỗ lim tiết diện 0,2 x 0,2") == "PL4.2.21"
        # 0.25 x 0.25 = 0.0625 m2 -> > 0.06 m2 (PL4.2.22)
        assert sanitize_ai_code("PL4.2.21", "Trụ cầu thang bằng gỗ lim tiết diện 0,25 x 0,25") == "PL4.2.22"
        # 0.1 x 0.1 = 0.01 m2 -> < 0.015 m2 (PL4.2.19)
        assert sanitize_ai_code("PL4.2.22", "Trụ gỗ lim tiết diện 10x10cm") == "PL4.2.19"

    def test_plastic_frame_never_maps_to_wood_frame(self):
        assert sanitize_ai_code("PL4.1.1.1.3", "Khung ngoại bằng nhựa cao cấp tiết diện 6x18cm") == ""
        assert sanitize_ai_code("PL4.1.1.1.3", "Khung ngoại bằng gỗ lim tiết diện 6x18cm") == "PL4.1.1.1.3"

    def test_vach_kinh_cuong_luc_never_maps_to_door(self):
        assert sanitize_ai_code("PL4.1.7", "Vách kính cường lực", "2,7x0,8") == "PL4.1.11.1"
        assert sanitize_ai_code("PL4.1.7", "Vách kính Xingfa cường lực") == "PL4.1.11.2.1"
        assert sanitize_ai_code("PL4.1.7", "Cửa kính cường lực") == "PL4.1.7"

    def test_wood_group_3_5_door_not_mapped_to_sheet_metal_door(self):
        assert sanitize_ai_code("PL4.1.2.18", "Cửa gỗ nhóm III", "1x1,2") == "PL4.1.2.3"
        assert sanitize_ai_code("PL4.1.2.18", "Cửa đi bằng ván gỗ nhóm V (tính chênh lệch)") == "PL4.1.2.3"
        assert sanitize_ai_code("PL4.1.2.18", "Cửa đi bằng tôn khung thép") == "PL4.1.2.18"

    def test_van_go_lim_vs_pano_kinh(self):
        assert sanitize_ai_code("PL4.1.2.6", "Cửa đi bằng ván gỗ lim (tính chênh lệch)") == "PL4.1.2.8"
        assert sanitize_ai_code("PL4.1.2.7", "Cửa sổ bằng ván gỗ lim (tính chênh lệch)") == "PL4.1.2.9"
        # Pano kính gỗ lim keeps PL4.1.2.6 (with '(cửa sổ)' suffix per existing business rule)
        assert sanitize_ai_code("PL4.1.2.6", "Cửa sổ bằng pano kính gỗ lim (tính chênh lệch)") == "PL4.1.2.6"

    def test_xingfa_don_diem_vs_da_diem(self):
        assert sanitize_ai_code("PL4.1.11.2.5", "Cửa sổ xingfa mở quay 2 cánh, thanh cài đơn điểm") == "PL4.1.11.2.4"

    def test_mai_che_wood_group_iv_and_fibro_not_thatch(self):
        assert sanitize_ai_code("PL3.2.1.4", "Mái che cột khung sườn bằng gỗ nhóm IV, mái lợp Fibro XM") == "PL3.2.1.6"
        assert sanitize_ai_code("PL3.2.2", "Mái che cột khung sườn bằng tre gỗ, mái lợp Fibro XM") == "PL3.2.1.6"

    def test_cay_tre_and_cay_canh_guards(self):
        assert sanitize_ai_code("PL02.I.7", "Cây tre", "ĐK thân <= 3cm") == "PL02.II.11"
        assert sanitize_ai_code("PL02.V.4.3", "Cây cảnh trồng trên đất cao > 1m") == "PL02.V.4.1"
        assert sanitize_ai_code("PL02.V.4.3", "Cây cảnh trồng trên đất loại đường kính 10cm <= d <= 20cm") == "PL02.V.4.3"


class TestStep2AndPostProcessingVanhDai:
    def test_two_story_house_btct_roof_and_tile_guards(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Nguyễn Công Tứ",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "25",
                    "noi_dung": "Nhà 2 tầng: khung chịu lực, nền lát gạch ceramic tầng 1 (0,4x0,4m), tầng 2 (0,6x0,6m), mái BTCT, không lợp mái",
                    "dvt": "m2 sàn",
                    "cong_thuc": "10*10+10*10",
                    "ma_qd": "PL1.3.1",
                },
                {
                    "muc": "II",
                    "tt": "50",
                    "noi_dung": "Nhà 2 tầng: nền lát gạch ceramic tầng 1 (0,8x0,8m), tầng 2 (0,6x0,6m)",
                    "dvt": "m2 sàn",
                    "cong_thuc": "8*10+8*10",
                    "ma_qd": "PL1.3.1",
                },
            ],
        }
        _, results = build_results_from_step1(step1, repo, default_he_so_nha=1.1)
        apply_step2_adjustments(
            results,
            {
                0: [
                    {"ma_dc": "DC1.3.10", "so_lan": 1, "can_cu": "không đổ sàn mái"},
                    {"ma_dc": "DC1.3.11", "so_lan": 1, "can_cu": "không lợp mái"},
                    {"ma_dc": "DC1.3.31", "so_lan": 1, "can_cu": "0,6x0,6m"},
                ],
                1: [
                    {"ma_dc": "DC1.3.32", "so_lan": 1, "can_cu": "0,8x0,8m"},
                ],
            },
            repo,
        )
        codes_0 = {a.code for a in results[0].block.adjustments}
        assert "DC1.3.10" not in codes_0  # mái BTCT -> must NOT deduct không đổ BT sàn mái
        assert "DC1.3.11" in codes_0
        assert "DC1.3.31" not in codes_0  # 0.6x0.6 = 0.36 <= 0.36 -> must NOT add >0.36

        codes_1 = {a.code for a in results[1].block.adjustments}
        assert "DC1.3.32" not in codes_1  # 0.8x0.8 = 0.64 <= 1.0 -> downgraded to DC1.3.31
        assert "DC1.3.31" in codes_1

    def test_lan_can_cau_thang_strips_ban_cong_k09(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Nguyễn Công Tứ",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "16",
                    "noi_dung": "Lan can cầu thang bằng gỗ lim",
                    "dvt": "md",
                    "khoi_luong": 10.7,
                    "ma_qd": "PL4.3.3",
                },
                {
                    "muc": "II",
                    "tt": "19",
                    "noi_dung": "Lan can bằng sắt hộp (ban công)",
                    "dvt": "md",
                    "khoi_luong": 12.9,
                    "ma_qd": "PL4.3.1",
                },
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        apply_step2_adjustments(
            results,
            {
                0: [{"ma_dc": "PL4.3.13", "so_lan": 1, "can_cu": "Lan can cầu thang"}],
                1: [{"ma_dc": "PL4.3.13", "so_lan": 1, "can_cu": "ban công"}],
            },
            repo,
        )
        assert not any(a.code == "PL4.3.13" for a in results[0].block.adjustments)
        assert any(a.code == "PL4.3.13" for a in results[1].block.adjustments)

    def test_go_lim_door_never_gets_dc4123_group_v(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Nguyễn Hoàn",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "20",
                    "noi_dung": "Cửa chớp bằng gỗ lim",
                    "dvt": "m2",
                    "cong_thuc": "2.5*0.4",
                    "ma_qd": "PL4.1.2.19.1",
                }
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        apply_step2_adjustments(results, {0: [{"ma_dc": "DC4.1.2.3", "so_lan": 1, "can_cu": "gỗ lim"}]}, repo)
        assert not any(a.code == "DC4.1.2.3" for a in results[0].block.adjustments)

    def test_stair_diff_and_unit_mismatch_door_diff(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Nguyễn Công Thận",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "50",
                    "noi_dung": "Nhà 2 tầng khung chịu lực",
                    "dvt": "m2 sàn",
                    "cong_thuc": "10*10+10*10",
                    "ma_qd": "PL1.3.1",
                },
                {
                    "muc": "II",
                    "tt": "36",
                    "noi_dung": "Lan can cầu thang bằng gỗ lim (tính chênh lệch)",
                    "dvt": "md",
                    "khoi_luong": 8.2,
                    "ma_qd": "PL4.3.3",
                },
                {
                    "muc": "II",
                    "tt": "37",
                    "noi_dung": "Bậc cầu thang lát đá granit màu xám (tính chênh lệch)",
                    "dvt": "m2",
                    "cong_thuc": "8.3*0.9",
                    "ma_qd": "PL4.2.8",
                },
                {
                    "muc": "II",
                    "tt": "48",
                    "noi_dung": "Cửa đi bằng nhựa giả gỗ loại cao cấp (tính chênh lệch)",
                    "dvt": "Bộ",
                    "khoi_luong": 3,
                    "ma_qd": "PL4.1.2.16",
                },
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        # Lan can gỗ lim (1,654,000) - Lan can gỗ nhóm III (1,140,000) = 514,000
        assert results[1].block.price == pytest.approx(514000.0)
        # Bậc lát đá granit (865,000) - Bậc lát gạch Ceramic (233,000) = 632,000
        assert results[2].block.price == pytest.approx(632000.0)
        # Cửa nhựa giả gỗ (Bộ, 4,515,000) must NOT subtract 3,180,000/m2 blindly
        assert results[3].block.price == pytest.approx(4515000.0)
        assert "đơn vị tính" in (results[3].review_reason or "").lower()

    def test_kitchen_cabinet_upper_60_percent(self, repo: CatalogRepository):
        matcher = AutoPricingMatcher(repo, default_he_so_nha=1.1)
        res = matcher.match_item({
            "muc": "II",
            "stt": "21",
            "ten_tai_san": "Tủ bếp treo tường bằng gỗ dổi tủ trên",
            "dvt": "md",
            "khoi_luong": "3",
            "ma_muc_chinh": "PL4.12.11",
        })
        assert res.block.price == pytest.approx(round(5150000.0 * 0.6))
        assert res.block.price_expr == "5150000*0.6"

    def test_pl02_du_du_co_qua_and_cay_tro_gt_3m(self, repo: CatalogRepository):
        matcher = AutoPricingMatcher(repo)
        res_dd = matcher.match_item({
            "muc": "III",
            "stt": "3",
            "ten_tai_san": "Cây đu đủ - Loại đã có quả",
            "dvt": "cây",
            "khoi_luong": "3",
            "ma_muc_chinh": "PL02.I.11",
        })
        assert res_dd.block.adjustments
        assert res_dd.block.adjustments[0].code == "QC02.I.11.3"
        assert res_dd.block.adjustments[0].price == pytest.approx(120000.0)

        res_tro = matcher.match_item({
            "muc": "III",
            "stt": "3",
            "ten_tai_san": "Cây tro loại thân cao > 3m",
            "dvt": "cây",
            "khoi_luong": "1",
            "ma_muc_chinh": "PL02.II.4",
        })
        assert res_tro.block.adjustments
        assert res_tro.block.adjustments[0].code == "QC02.II.4.3"
        assert res_tro.block.adjustments[0].price == pytest.approx(200000.0)

    def test_wooden_house_column_diameter_step_count(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Nguyễn Hoàn",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Nhà khung gỗ nhóm 3, chiều cao cột cái 3,8m; đường kính cột cái 20cm; mái lợp ngói 22v/m2",
                    "dvt": "m2XD",
                    "cong_thuc": "10.3*8.8",
                    "ma_qd": "PL1.4.4.2",
                }
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        apply_step2_adjustments(
            results,
            {0: [{"ma_dc": "DC1.4.4.9", "so_lan": 1, "can_cu": "đường kính cột cái 20cm"}]},
            repo,
        )
        dc9 = next(a for a in results[0].block.adjustments if a.code == "DC1.4.4.9")
        # 20cm vs standard 18cm = +2 steps * 5,000đ = 10,000đ (even when AI passed so_lan=1 -> 5,000đ)
        assert dc9.price == pytest.approx(10000.0)

    def test_differential_door_wording_formula_and_excel_export(self, repo: CatalogRepository):
        from openpyxl import Workbook
        from export.export_excel import populate_household_sheet

        step1 = {
            "ho_ten": "Nguyễn Văn Test",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Nhà 2 tầng khung chịu lực, cửa đi Pa nô kính gỗ dổi",
                    "dvt": "m2XD",
                    "cong_thuc": "80",
                    "ma_qd": "PL1.2.1",
                },
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Cửa sắt xếp bọc tôn (tính chênh lệch)",
                    "dvt": "m2",
                    "cong_thuc": "5",
                    "ma_qd": "PL4.1.3",
                },
                {
                    "muc": "II",
                    "tt": "3",
                    "noi_dung": "Cửa đi bằng ván gỗ lim (tính chênh lệch)",
                    "dvt": "m2",
                    "cong_thuc": "4",
                    "ma_qd": "PL4.1.2.8",
                },
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        dec_blk = results[1].block
        inc_blk = results[2].block

        assert dec_blk.name.startswith("Tính chênh lệch giảm trừ: ")
        assert " so với " in dec_blk.name
        assert dec_blk.price < 0
        assert "-" in dec_blk.price_expr
        assert dec_blk.notes == "PL4.1.3 trừ cho PL4.1.2.3"

        assert inc_blk.name.startswith("Tính chênh lệch tăng thêm: ")
        assert " so với " in inc_blk.name
        assert inc_blk.price > 0
        assert "-" in inc_blk.price_expr
        assert inc_blk.notes == "PL4.1.2.8 trừ cho PL4.1.2.3"

        # Verify Excel export writes full subtraction formula in column E and concise code note in column H
        wb = Workbook()
        ws = wb.active
        populate_household_sheet(
            ws,
            {
                "ho_ten": "Nguyễn Văn Test",
                "items": [
                    {
                        "stt": "1",
                        "name": dec_blk.name,
                        "code": dec_blk.code,
                        "unit": dec_blk.unit,
                        "qty": dec_blk.qty,
                        "qty_expr": dec_blk.qty_expr,
                        "price": dec_blk.price,
                        "price_expr": dec_blk.price_expr,
                        "base_price": dec_blk.base_price,
                        "he_so": 1.0,
                        "note": dec_blk.notes,
                        "category": "NHÀ CỬA, VẬT KIẾN TRÚC",
                        "section": "II.a",
                        "type": "Mục chính",
                        "pricing_mode": 1,
                        "included_in_total": True,
                    }
                ],
            },
        )
        found = None
        for r in range(1, ws.max_row + 1):
            if str(ws.cell(r, 2).value or "").startswith("Tính chênh lệch giảm trừ:"):
                found = r
                break
        assert found is not None
        assert str(ws.cell(found, 5).value) == f"={dec_blk.price_expr}"
        assert str(ws.cell(found, 8).value) == "PL4.1.3 trừ cho PL4.1.2.3"

    def test_htdd_sub_items_grouped_into_parent_and_numbered_25_1_25_2(self, repo: CatalogRepository):
        from openpyxl import Workbook
        from export.export_excel import populate_household_sheet

        step1 = {
            "ho_ten": "Nguyễn Công Thận",
            "hang_muc": [
                {"muc": "II", "tt": "25a", "noi_dung": "Hỗ trợ di dời: Xí bệt", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.27"},
                {"muc": "II", "tt": "25b", "noi_dung": "Hỗ trợ di dời: Vòi sen, vòi rửa", "dvt": "cái", "cong_thuc": "4", "ma_qd": "DC3.1.1.30"},
                {"muc": "II", "tt": "25c", "noi_dung": "Hỗ trợ di dời: Gương soi", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.32"},
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        assert len(results) == 1
        parent = results[0].block
        assert parent.stt == "25"
        assert parent.code == "HTDD"
        assert parent.name == "Hỗ trợ di dời"
        assert parent.is_composite_parent is True
        assert len(parent.adjustments) == 3
        assert [a.name for a in parent.adjustments] == ["Xí bệt", "Vòi sen, vòi rửa", "Gương soi"]
        assert all(a.item_type == "Hỗ trợ di dời" for a in parent.adjustments)

        # Verify Excel export renders 25 -> 25.1, 25.2, 25.3
        export_items = [
            {
                "stt": parent.stt,
                "name": parent.name,
                "code": parent.code,
                "unit": "",
                "qty": 0,
                "price": 0,
                "he_so": 1.1,
                "category": "NHÀ CỬA, VẬT KIẾN TRÚC",
                "section": "II.a",
                "type": "Mục chính",
                "is_composite_parent": True,
                "pricing_mode": 2,
                "included_in_total": False,
            }
        ]
        for idx, adj in enumerate(parent.adjustments, 1):
            export_items.append({
                "stt": f"{parent.stt}.{idx}",
                "name": f"- {adj.name}",
                "code": adj.code,
                "unit": adj.unit,
                "qty": adj.qty,
                "price": adj.price,
                "he_so": 1.1,
                "category": "NHÀ CỬA, VẬT KIẾN TRÚC",
                "section": "II.a",
                "type": adj.item_type,
                "is_composite_child": True,
                "is_htdd_child": True,
                "included_in_total": True,
            })

        wb = Workbook()
        ws = wb.active
        populate_household_sheet(ws, {"ho_ten": "Nguyễn Công Thận", "items": export_items})
        stts = [str(ws.cell(r, 1).value or "") for r in range(1, ws.max_row + 1)]
        assert "25" in stts
        r25 = stts.index("25") + 1
        assert ws.cell(r25, 2).value == "Hỗ trợ di dời"
        assert ws.cell(r25 + 1, 1).value == "25.1"
        assert ws.cell(r25 + 2, 1).value == "25.2"
        assert ws.cell(r25 + 3, 1).value == "25.3"
        assert ws.cell(r25 + 1, 2).value == "- Xí bệt"

    def test_step2_preserves_differential_title_and_live_scan_groups_duplicate_plain_htdd_stt(self, repo: CatalogRepository):
        step1 = {
            "ho_ten": "Test Live Scan",
            "hang_muc": [
                {"muc": "II", "tt": "1", "noi_dung": "Nhà 2 tầng khung chịu lực, cửa đi gỗ dổi", "dvt": "m2XD", "cong_thuc": "80", "ma_qd": "PL1.2.1"},
                {"muc": "II", "tt": "2", "noi_dung": "Cửa đi bằng ván gỗ lim (tính chênh lệch)", "dvt": "m2", "cong_thuc": "4", "ma_qd": "PL4.1.2.8"},
                # Plain duplicate STT "25" (exact Gemini Step 1 output before normalize_results_bbkd_stts)
                {"muc": "II", "tt": "25", "noi_dung": "Hỗ trợ di dời: Xí bệt", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.27"},
                {"muc": "II", "tt": "25", "noi_dung": "Hỗ trợ di dời: Vòi sen, vòi rửa", "dvt": "cái", "cong_thuc": "2", "ma_qd": "DC3.1.1.30"},
                # Separate STT "41" must stay separate, NEVER merged with "25"
                {"muc": "II", "tt": "41", "noi_dung": "Hỗ trợ di dời: Bình nóng lạnh", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.31"},
                {"muc": "II", "tt": "41", "noi_dung": "Hỗ trợ di dời: Gương soi", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.32"},
                # Standalone STT "53" stays standalone
                {"muc": "II", "tt": "53", "noi_dung": "Hỗ trợ di dời: Bồn chứa nước loại ≤1,5m3", "dvt": "cái", "cong_thuc": "1", "ma_qd": "DC3.1.1.35"},
            ],
        }
        _, results = build_results_from_step1(step1, repo)
        # Simulate Step 2 running on all results (including the differential door at idx 1)
        apply_step2_adjustments(results, {1: []}, repo)

        # 1. Differential title must survive Step 2 untouched
        diff_blk = results[1].block
        assert diff_blk.name.startswith("Tính chênh lệch tăng thêm: ")
        assert " so với " in diff_blk.name
        assert diff_blk.price_expr == "3900000-3180000"
        assert diff_blk.notes == "PL4.1.2.8 trừ cho PL4.1.2.3"

        # 2. HTDD groups stay strictly per-STT: 25 (2 children), 41 (2 children), 53 (standalone)
        assert len(results) == 5
        assert results[2].block.stt == "25" and results[2].block.code == "HTDD" and len(results[2].block.adjustments) == 2
        assert results[3].block.stt == "41" and results[3].block.code == "HTDD" and len(results[3].block.adjustments) == 2
        assert results[4].block.stt == "53" and results[4].block.code == "DC3.1.1.35" and not results[4].block.is_composite_parent

    def test_dainai2_ai_code_guards(self):
        # 1. Ốp gạch prefixed with 'Nhà ở chính:' must never become PL1.4.1
        assert sanitize_ai_code("PL1.4.1", "Nhà ở chính: Ốp gạch ceramic tiết diện 0,4 x 0,8") == "PL4.11.15"
        assert sanitize_ai_code("PL1.4.1", "Nhà ở chính: Ốp gạch ceramic 0,25 x 0,4") == "PL4.11.14"
        # 2. Trần nhựa must never become Am thờ PL5.1.11
        assert sanitize_ai_code("PL5.1.11", "Trần nhựa loại thường") == "PL4.4.12"
        # 3. Cửa sổ gỗ must never become Cầu thang gỗ PL4.2.2
        assert sanitize_ai_code("PL4.2.2", "Cửa sổ bằng gỗ nhóm III") == "PL4.1.2.5"
        # 4. Cánh cửa mặt tiền tủ bếp -> PL4.12.9
        assert sanitize_ai_code("PL3.6.11", "Cánh cửa mặt tiền") == "PL4.12.9"
        assert sanitize_ai_code("PL4.1.2.18", "Cánh cửa mặt tiền kệ bếp") == "PL4.12.9"
        # 5. Bồn nước capacity guard
        assert sanitize_ai_code("DC3.1.1.37", "Hỗ trợ di dời: Bồn nước loại < 3m3") == "DC3.1.1.36"
        assert sanitize_ai_code("DC3.1.1.37", "Hỗ trợ di dời: Bồn chứa nước Inox loại 1,5m3") == "DC3.1.1.35"
        assert sanitize_ai_code("DC3.1.1.37", "Hỗ trợ di dời: Bồn nước loại ≥ 3m3") == "DC3.1.1.37"




