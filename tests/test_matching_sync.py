"""
Regression tests guaranteeing 100% parity between:
  - Web-paste pipeline (AutoPricingMatcher.match_all_items)
  - Direct Gemini API pipeline (gemini_client.build_results_from_step1)
across all business rules audited from real BBKĐ PDFs.
"""
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.auto_matcher import AutoPricingMatcher
from core.gemini_client import build_results_from_step1
from data.catalog_repo import CatalogRepository


class MatchingParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(str(APP_DIR / "data" / "don_gia_2026.json"))

    def test_house_chiu_luc_never_misclassified_as_land(self) -> None:
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.1)
        res = matcher.match_item({
            "ten_tai_san": "Nhà 1 tầng: Móng BTCT kết hợp xây gạch đá, khung chịu lực, tường bao che xây gạch đặc 150",
            "dvt": "m2 XD",
            "phep_tinh": "7.35*14.5",
        })
        self.assertIsNotNone(res.block)
        self.assertEqual(res.block.code, "PL1.4.1")
        self.assertNotEqual(res.block.section, "I")
        self.assertGreater(res.display_price, 0)

    def test_ceramic_tile_dimension_code_and_suffix_in_both_pipelines(self) -> None:
        # Web-paste pipeline
        matcher = AutoPricingMatcher(self.repo)
        res_web = matcher.match_item({
            "ten_tai_san": "Ốp gạch cramic tiết diện 0,3 x 0,6",
            "dvt": "m2",
            "khoi_luong": "12",
        })
        self.assertEqual(res_web.block.code, "PL4.11.15")
        self.assertIn("(0,3x0,6)", res_web.display_name)

        # Gemini API pipeline (even if AI wrongly guesses PL4.11.14, and in Mode 2)
        step1 = {
            "ho_ten": "Nguyễn Văn A",
            "phuong_xa": "Thành Sen",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Ốp gạch cramic tiết diện 0,4 x 0,8",
                    "dvt": "m2",
                    "khoi_luong": 10,
                    "ma_qd": "PL4.11.14",
                }
            ],
        }
        _, res_api = build_results_from_step1(step1, self.repo, pricing_mode=2)
        self.assertEqual(res_api[0].block.code, "PL4.11.15")
        self.assertIn("(0,4x0,8)", res_api[0].display_name)

    def test_do_via_se_no_and_uncatalogued_loose_steel_highlight_yellow(self) -> None:
        matcher = AutoPricingMatcher(self.repo)
        res_sn = matcher.match_item({"ten_tai_san": "Đổ vìa sê nô", "dvt": "m2", "khoi_luong": "8"})
        self.assertEqual(res_sn.block.code, "PL4.9.7")
        self.assertEqual(res_sn.display_price, 730000.0)

        res_steel = matcher.match_item({"ten_tai_san": "Thép hộp vuông bản 4 x 8cm", "dvt": "m", "khoi_luong": "10"})
        self.assertEqual(res_steel.block.code, "")
        self.assertEqual(res_steel.display_price, 0.0)
        self.assertTrue(res_steel.needs_review)

        # Gemini API pipeline must also clear wrong AI guess for loose steel
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Thép hộp vuông bản 2 x 2cm dài 10m",
                    "dvt": "m",
                    "khoi_luong": 10,
                    "ma_qd": "PL1.1",
                }
            ]
        }
        _, res_api = build_results_from_step1(step1, self.repo)
        self.assertEqual(res_api[0].block.code, "")
        self.assertTrue(res_api[0].needs_review)

    def test_window_suffix_and_door_diff_looks_both_above_and_below(self) -> None:
        # Door listed BEFORE the house (like BBKK-trang-2.pdf)
        raw_items = [
            {"ten_tai_san": "Cánh cửa đi bằng ván gỗ lim (tính chênh lệch)", "dvt": "m2", "khoi_luong": "5"},
            {"ten_tai_san": "Cửa sổ bằng pano kính gỗ lim (tính chênh lệch)", "dvt": "m2", "khoi_luong": "4"},
            {"ten_tai_san": "Nhà 1 tầng: Móng BTCT kết hợp xây gạch đá, khung chịu lực", "dvt": "m2XD", "khoi_luong": "80"},
        ]
        matcher = AutoPricingMatcher(self.repo)
        results = matcher.match_all_items(raw_items)
        self.assertEqual(results[0].block.code, "PL4.1.2.8")
        self.assertEqual(results[0].display_price, 3900000.0 - 3180000.0)  # +720,000 (lim > dổi)
        self.assertEqual(results[1].block.code, "PL4.1.2.6")
        self.assertIn("(cửa sổ)", results[1].display_name)
        self.assertEqual(results[1].display_price, 3180000.0 - 2875000.0)  # +305,000 vs PL4.1.2.5 (khung ván gỗ dổi)

        # Same exact result via Gemini API pipeline
        step1 = {
            "hang_muc": [
                {"muc": "II", "tt": "1", "noi_dung": "Cánh cửa đi bằng ván gỗ lim (tính chênh lệch)", "dvt": "m2", "khoi_luong": 5, "ma_qd": "PL4.1.2.8"},
                {"muc": "II", "tt": "2", "noi_dung": "Cửa sổ bằng pano kính gỗ lim (tính chênh lệch)", "dvt": "m2", "khoi_luong": 4, "ma_qd": "PL4.1.2.6"},
                {"muc": "II", "tt": "3", "noi_dung": "Nhà 1 tầng: Móng BTCT kết hợp xây gạch đá, khung chịu lực", "dvt": "m2XD", "khoi_luong": 80, "ma_qd": "PL1.4.1"},
            ]
        }
        _, api_results = build_results_from_step1(step1, self.repo, pricing_mode=2)
        self.assertEqual(api_results[0].display_price, 720000.0)
        self.assertIn("(cửa sổ)", api_results[1].display_name)
        self.assertEqual(api_results[1].display_price, 305000.0)

    def test_pl02_timber_2_4cm_and_cylinder_tank_volume(self) -> None:
        matcher = AutoPricingMatcher(self.repo)
        res_tree = matcher.match_item({
            "ten_tai_san": "Cây cừa (cây lấy gỗ) - Đường kính trên 2-4cm",
            "dvt": "cây",
            "khoi_luong": "3",
        })
        self.assertEqual(res_tree.block.code, "PL02.III.1")
        self.assertGreater(res_tree.display_price, 0)

        res_tank = matcher.match_item({
            "ten_tai_san": "Bể nước BT bằng ống bê tông đặt nổi trên mặt đất, có nắp đậy BTCT, ĐK: 1,2m; cao: 1,5m",
            "dvt": "m3",
            "khoi_luong": "",
        })
        self.assertAlmostEqual(res_tank.display_qty, 3.14 * 0.6 * 0.6 * 1.5, places=3)

        # P1.3: 'K=1.1' in notes must NOT be misread as cylinder diameter
        res_no_dk = matcher.match_item({
            "ten_tai_san": "Bể nước BT bằng ống bê tông đặt nổi, cao 1,5m",
            "ghi_chu": "K=1.1",
            "dvt": "m3",
            "khoi_luong": "",
        })
        self.assertEqual(res_no_dk.display_qty, 0.0)

    def test_mode_two_web_and_api_display_amounts_and_step2_suffix_preserved(self) -> None:
        from core.gemini_client import apply_step2_adjustments

        # P1.1: Mode 2 in AutoPricingMatcher must compute base display_price + separate display_adjustment_amount
        matcher_m2 = AutoPricingMatcher(self.repo, default_he_so_nha=1.0, pricing_mode=2)
        res_m2 = matcher_m2.match_item({
            "ten_tai_san": "Chuồng trại chăn nuôi xây gạch, không có điện",
            "dvt": "m2",
            "khoi_luong": "20",
            "ma_muc_chinh": "PL2.3.1",
            "ma_dieu_chinh": ["DC2.3.1.1"],
        })
        self.assertEqual(res_m2.block.pricing_mode, 2)
        self.assertEqual(res_m2.display_price, res_m2.block.base_price)
        self.assertNotEqual(res_m2.display_adjustment_amount, 0.0)

        # P1.2: apply_step2_adjustments must preserve '(cửa sổ)' / '(0,3x0,6)' suffixes in Mode 2
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Ốp gạch ceramic tiết diện 0,3 x 0,6",
                    "dvt": "m2",
                    "khoi_luong": 10,
                    "ma_qd": "PL4.11.15",
                }
            ]
        }
        _, api_res = build_results_from_step1(step1, self.repo, pricing_mode=2)
        self.assertIn("(0,3x0,6)", api_res[0].display_name)
        apply_step2_adjustments(api_res, {0: []}, self.repo, pricing_mode=2)
        self.assertIn("(0,3x0,6)", api_res[0].display_name)

    def test_session_manager_atomic_save_and_backup_pruning(self) -> None:
        import tempfile
        import time
        from core.models import ProjectData
        from persistence.session_manager import SessionManager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            session_file = tmp_path / "project.apgia"
            backup_dir = tmp_path / "backups"
            proj = ProjectData()
            mgr = SessionManager(proj, session_file, backup_dir=backup_dir, max_backups=2)
            mgr.save_immediately()
            self.assertTrue(session_file.exists())
            for _ in range(3):
                mgr.create_backup()
                time.sleep(0.02)
            backups = list(backup_dir.glob("project_*.apgia"))
            self.assertLessEqual(len(backups), 2)

    def test_mode_one_merges_only_same_qty_adjustments_and_refreshes_names_on_switch(self) -> None:
        from core.models import AdjustmentItem, Household, MainItemBlock, ProjectData

        adj_same = AdjustmentItem(name="Không có hệ thống điện", code="DC2.3.1.1", unit="m2", qty=80.0, price=-45000.0, he_so=1.0)
        adj_diff = AdjustmentItem(name="Trần tôn lạnh 1 phần", code="DC_TRAN", unit="m2", qty=20.0, price=150000.0, he_so=1.0)
        blk = MainItemBlock(
            name="Nhà 1 tầng mái tôn",
            code="PL2.3.1",
            unit="m2",
            qty=80.0,
            price=1000000.0,
            base_price=1000000.0,
            raw_item={"code": "PL2.3.1", "name": "Nhà 1 tầng mái tôn"},
            section="II.a",
            he_so=1.0,
            adjustments=[adj_same, adj_diff],
            pricing_mode=1,
        )
        # Only same-qty adjustment (-45,000) is merged into net_unit_price; different-qty (+150,000 * 20) is standalone
        self.assertTrue(blk.is_adjustment_merged(adj_same))
        self.assertFalse(blk.is_adjustment_merged(adj_diff))
        self.assertEqual(blk.net_unit_price, 955000.0)
        self.assertEqual(blk.direct_amount, 80 * 955000)
        self.assertEqual(blk.amount, 80 * 955000 + 20 * 150000)

        # Switching Mode 1 <-> Mode 2 with refresh_names=True updates block.name
        proj = ProjectData(pricing_mode=1, households=[Household(blocks=[blk])])
        proj.sync_pricing_mode(refresh_names=True)
        self.assertNotEqual(blk.name, "Nhà 1 tầng mái tôn")
        proj.pricing_mode = 2
        proj.sync_pricing_mode(refresh_names=True)
        self.assertEqual(blk.name, "Nhà 1 tầng mái tôn")

    def test_semantic_replacement_roofing_bat_nhua_kinh_and_wood_grades(self) -> None:
        from core.auto_matcher import synthesize_combined_item_name

        base_mc = "Mái che nhóm 1: Cột BTCT; khung sườn bằng gỗ nhóm II-III, lợp tôn màu"
        # Bạt xác rắn must REPLACE 'lợp tôn màu', NOT append after it
        out_bat = synthesize_combined_item_name(None, base_mc, [{"name": "Nếu lợp bạt xác rắn (loại dày)"}])
        self.assertNotIn("lợp tôn màu", out_bat)
        self.assertIn("lợp bạt xác rắn (loại dày)", out_bat)

        # Tôn nhựa lấy sáng & tấm nhựa thông minh Olympic (typo 'lớp' -> 'lợp')
        out_nhua = synthesize_combined_item_name(None, base_mc, [{"name": "Nếu lợp tôn nhựa lấy sáng"}])
        self.assertNotIn("lợp tôn màu", out_nhua)
        self.assertIn("lợp tôn nhựa lấy sáng", out_nhua)

        out_oly = synthesize_combined_item_name(None, base_mc, [{"name": "Nếu lớp tấm nhựa thông minh Olympic"}])
        self.assertNotIn("lợp tôn màu", out_oly)
        self.assertIn("lợp tấm nhựa thông minh Olympic", out_oly)

        # Wood grade substitution on doors/frames
        out_wood = synthesize_combined_item_name(
            None,
            "Cửa đi bằng Pa nô kính, gỗ dổi",
            [{"name": "Nếu các loại cửa có quy cách trên với gỗ nhóm III thì lấy đơn giá cửa gỗ dổi tương ứng nhân hệ số K=0,8"}],
        )
        self.assertNotIn("gỗ dổi", out_wood)
        self.assertIn("gỗ nhóm III", out_wood)

    def test_step2_roof_mutual_exclusion_drops_khong_lop_mai_ngoi_when_ton_chong_nong_selected(self) -> None:
        from core.auto_matcher import AutoPricingMatcher
        from core.gemini_client import apply_step2_adjustments

        matcher = AutoPricingMatcher(self.repo)
        res = matcher.match_item({
            "stt": "9",
            "ten_tai_san": "Nhà 1 tầng: Móng đá hộc kết hợp giằng móng BTCT; tường chịu lực; không đổ sàn mái, mái lợp tôn xốp chống nóng",
            "phep_tinh": "4*5.1",
            "ma_muc_chinh": "PL1.4.2",
        })
        self.assertEqual(res.block.code, "PL1.4.2")

        # Same area: Step 2 mistakenly returns BOTH "lợp tôn xốp chống nóng" (DC1.4.2.9) and "không lợp mái ngói" (DC1.4.2.12)
        apply_step2_adjustments(
            [res],
            {
                0: [
                    {"ma_dc": "DC1.4.2.9", "so_lan": 1, "cong_thuc_kl": ""},
                    {"ma_dc": "DC1.4.2.11", "so_lan": 1, "cong_thuc_kl": ""},
                    {"ma_dc": "DC1.4.2.12", "so_lan": 1, "cong_thuc_kl": ""},
                ]
            },
            self.repo,
            pricing_mode=1,
        )
        codes = {a.code for a in res.block.adjustments}
        self.assertIn("DC1.4.2.9", codes)
        self.assertIn("DC1.4.2.11", codes)  # không đổ BT sàn mái is kept
        self.assertNotIn("DC1.4.2.12", codes)  # không lợp mái ngói must be dropped

        # Mixed/split roof with different cong_thuc_kl: both kept
        apply_step2_adjustments(
            [res],
            {
                0: [
                    {"ma_dc": "DC1.4.2.9", "so_lan": 1, "cong_thuc_kl": "2*5"},
                    {"ma_dc": "DC1.4.2.12", "so_lan": 1, "cong_thuc_kl": "2*5.1"},
                ]
            },
            self.repo,
            pricing_mode=1,
        )
        codes_split = {a.code for a in res.block.adjustments}
        self.assertEqual(codes_split, {"DC1.4.2.9", "DC1.4.2.12"})

    def test_khuon_ngoai_and_parent_code_pl4_1_1_1_resolve_exact_section(self) -> None:
        # Web-paste / fallback pipeline without AI code
        matcher = AutoPricingMatcher(self.repo)
        res_web = matcher.match_item({
            "ten_tai_san": "Khuôn ngoại bằng gỗ Táu tiết diện 6x18",
            "dvt": "md",
            "phep_tinh": "10+5.2",
        })
        self.assertIsNotNone(res_web.block)
        self.assertEqual(res_web.block.code, "PL4.1.1.1.3")
        self.assertEqual(res_web.block.base_price, 790000.0)

        # Direct Gemini API pipeline when AI returns parent code PL4.1.1.1
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "12",
                    "noi_dung": "Khuôn ngoại bằng gỗ Táu tiết diện 6x18",
                    "kich_thuoc": "6x18",
                    "dvt": "md",
                    "cong_thuc": "10+5.2",
                    "ma_qd": "PL4.1.1.1",
                }
            ]
        }
        _, res_api = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertEqual(res_api[0].block.code, "PL4.1.1.1.3")
        self.assertEqual(res_api[0].block.base_price, 790000.0)
        self.assertNotIn("không có trong danh mục 2026", res_api[0].review_reason)

    def test_hon_non_bo_and_khoi_xep_da_map_to_pl4_10_7(self) -> None:
        matcher = AutoPricingMatcher(self.repo)
        res_web_23 = matcher.match_item({
            "ten_tai_san": "Chòi đá hòn Nam bộ",
            "phep_tinh": "1.7*1.3*1.3+1.7*1.5*1",
        })
        self.assertEqual(res_web_23.block.code, "PL4.10.7")
        self.assertEqual(res_web_23.block.base_price, 1030000.0)

        res_web_24 = matcher.match_item({
            "ten_tai_san": "Khối xếp đá xây hòn non bộ",
            "phep_tinh": "5.6*0.3*0.6",
        })
        self.assertEqual(res_web_24.block.code, "PL4.10.7")

        # Existing masonry code must not be hijacked
        res_hoc = matcher.match_item({
            "ten_tai_san": "Khối xây đá hộc",
            "dvt": "m3",
            "khoi_luong": "2",
        })
        self.assertEqual(res_hoc.block.code, "PL4.10.2")

        # API pipeline overrides wrong PL2.1.4 prediction for rockery
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "23",
                    "noi_dung": "Chòi đá hòn Nam bộ",
                    "cong_thuc": "1.7*1.3*1.3+1.7*1.5*1",
                    "ma_qd": "PL2.1.4",
                },
                {
                    "muc": "II",
                    "tt": "24",
                    "noi_dung": "Chòi xếp đá xây hòn nan bộ",
                    "cong_thuc": "5.6*0.3*0.6",
                    "ma_qd": "PL2.1.4",
                },
            ]
        }
        _, res_api = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertEqual(res_api[0].block.code, "PL4.10.7")
        self.assertEqual(res_api[1].block.code, "PL4.10.7")

    def test_pl02_d_notation_tram_vs_tram_and_chua_co_qua(self) -> None:
        matcher = AutoPricingMatcher(self.repo)
        # 1. Cây tràm D>40 -> PL02.III.2 + QC02.III.2.7 (42,000), NOT Cây Trám PL02.I.15
        res_tram = matcher.match_item({"ten_tai_san": "Cây tràm D>40", "dvt": "Cây", "khoi_luong": 2})
        self.assertEqual(res_tram.block.code, "PL02.III.2")
        self.assertEqual([a.code for a in res_tram.block.adjustments], ["QC02.III.2.7"])
        self.assertEqual(res_tram.display_price, 42000.0)

        # 2. Cây trám stays PL02.I.15
        res_tram_sac = matcher.match_item({"ten_tai_san": "Cây trám D=5cm", "dvt": "Cây", "khoi_luong": 1})
        self.assertEqual(res_tram_sac.block.code, "PL02.I.15")

        # 3. Cây phi lao D > 40 -> PL02.III.1 + QC02.III.1.12 (150,000)
        res_phi_lao = matcher.match_item({"ten_tai_san": "Cây phi lao D > 40", "dvt": "Cây", "khoi_luong": 1})
        self.assertEqual(res_phi_lao.block.code, "PL02.III.1")
        self.assertEqual([a.code for a in res_phi_lao.block.adjustments], ["QC02.III.1.12"])
        self.assertEqual(res_phi_lao.display_price, 150000.0)

        # 4. Various D/Ø/φ notations
        for text, expected_qc in [
            ("Cây tre D=5cm", "QC02.II.11.2"),
            ("Cây tre D: 5", "QC02.II.11.2"),
            ("Cây tre Ø5", "QC02.II.11.2"),
            ("Cây tre φ8", "QC02.II.11.3"),
            ("Cây tre D 6-9cm", "QC02.II.11.3"),
        ]:
            r_t = matcher.match_item({"ten_tai_san": text, "dvt": "Cây", "khoi_luong": 1})
            self.assertEqual([a.code for a in r_t.block.adjustments], [expected_qc], msg=text)

        # 5. Thanh long chưa có quả -> QC02.I.12.2 (80,000), NOT Loại có quả QC02.I.12.3 (170,000)
        res_tl = matcher.match_item({"ten_tai_san": "Thanh long chưa có quả", "dvt": "Cây", "khoi_luong": 25})
        self.assertEqual(res_tl.block.code, "PL02.I.12")
        self.assertEqual([a.code for a in res_tl.block.adjustments], ["QC02.I.12.2"])
        self.assertEqual(res_tl.display_price, 80000.0)

    def test_two_door_diff_picks_actual_door_instead_of_zero(self) -> None:
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "36",
                    "noi_dung": "Nhà 1 tầng: Móng đơn BTCT, tường chịu lực, cửa đi bằng pano kính gỗ dổi",
                    "dvt": "m2XD",
                    "khoi_luong": 100,
                    "ma_qd": "PL1.4.2",
                },
                {
                    "muc": "II",
                    "tt": "37",
                    "noi_dung": "Điều chỉnh chênh lệch cửa đi bằng pano kính gỗ dổi, cửa đi bằng sắt xếp bọc tôn",
                    "dvt": "m2",
                    "cong_thuc": "(0.7+0.8)*2.3+0.9*2.3+0.7*1.8",
                    "ma_qd": "PL4.1.2.1",
                },
                {
                    "muc": "II",
                    "tt": "39",
                    "noi_dung": "Điều chỉnh chênh lệch cửa sổ bằng pano kính gỗ dổi và cửa sổ bằng sắt xếp bọc tôn",
                    "dvt": "m2",
                    "cong_thuc": "0.6*1.3",
                    "ma_qd": "PL4.1.2.2",
                },
            ]
        }
        _, res = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        # STT 37: PL4.1.3 (565,000) - PL4.1.2.3 (3,180,000 khung ván gỗ dổi) = -2,615,000
        self.assertEqual(res[1].block.code, "PL4.1.3")
        self.assertEqual(res[1].display_price, 565000.0 - 3180000.0)
        # STT 39: PL4.1.3 (565,000) - PL4.1.2.5 (2,875,000 khung ván gỗ dổi) = -2,310,000
        self.assertEqual(res[2].block.code, "PL4.1.3")
        self.assertEqual(res[2].display_price, 565000.0 - 2875000.0)

    def test_oversized_tt_is_sanitized_and_rescued_into_noi_dung(self) -> None:
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1. Nhà ở có kết cấu tương tự - Móng xây đá hộc, tường xây gạch đặc 110",
                    "noi_dung": "",
                    "dvt": "m2XD",
                    "khoi_luong": 50,
                    "ma_qd": "PL2.2.1",
                },
                {
                    "muc": "II",
                    "tt": "2. Nhà 1 tầng tường chịu lực xây gạch đặc 220",
                    "noi_dung": "Nhà 1 tầng: tường chịu lực xây gạch đặc 220",
                    "dvt": "m2XD",
                    "khoi_luong": 60,
                    "ma_qd": "PL1.4.2",
                },
            ]
        }
        _, res = build_results_from_step1(step1, self.repo)
        self.assertEqual(res[0].block.stt, "1")
        self.assertEqual(res[0].block.code, "PL2.2.1")
        self.assertEqual(res[1].block.stt, "2")
        self.assertEqual(res[1].block.code, "PL1.4.2")

    def test_door_diff_excludes_song_cua_and_khung_ngoai(self) -> None:
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Nhà 1 tầng tường chịu lực, cửa đi gỗ dổi",
                    "dvt": "m2XD",
                    "khoi_luong": 50,
                    "ma_qd": "PL1.4.2",
                },
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Song cửa bằng gỗ dổi (tính chênh lệch)",
                    "dvt": "m2",
                    "khoi_luong": 1.2,
                    "ma_qd": "PL4.1.16",
                },
                {
                    "muc": "II",
                    "tt": "3",
                    "noi_dung": "Khung ngoại gỗ lim 6x18 (tính chênh lệch)",
                    "dvt": "md",
                    "khoi_luong": 10,
                    "ma_qd": "PL4.1.1.1.3",
                },
                {
                    "muc": "II",
                    "tt": "4",
                    "noi_dung": "Cửa đi mở quay 1 cánh nhôm Xingfa (tính chênh lệch)",
                    "dvt": "m2",
                    "khoi_luong": 2,
                    "ma_qd": "PL4.1.11.2.7",
                },
            ]
        }
        _, res = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertEqual(res[1].block.code, "PL4.1.16")
        self.assertEqual(res[1].display_price, 657000.0)
        self.assertEqual(res[2].block.code, "PL4.1.1.1.3")
        self.assertEqual(res[2].display_price, 790000.0)
        self.assertEqual(res[3].block.code, "PL4.1.11.2.7")
        self.assertEqual(res[3].display_price, 1745000.0 - 3180000.0)

    def test_stone_dug_well_splits_into_dig_and_dry_stone_lining(self) -> None:
        # 1. Real BBKĐ case (HH1 #51): both ĐK ngoài & ĐK trong measured -> thickness = (1.2 - 0.8)/2 = 0.2m
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.1, pricing_mode=2)
        res_real = matcher.match_all_items([
            {
                "stt": "51",
                "ten_tai_san": "Giếng đào xếp đá khan thành giếng, không chít mạch",
                "quy_cach_kich_thuoc": "ĐK ngoài 1,2m, ĐK trong 0,8m, sâu 4m",
                "dvt": "Cái",
                "khoi_luong": "1",
            },
        ])
        self.assertEqual([r.block.code for r in res_real], ["PL3.13.1", "PL3.13.3"])
        dig, stone = res_real[0], res_real[1]
        self.assertEqual(dig.block.stt, "51")
        # DC3.13.1.2: ĐK đào = ĐK miệng (0.8m) + 0.8m = 1.6m -> R = 0.8m
        self.assertAlmostEqual(dig.block.qty, 3.14 * 0.8 * 0.8 * 4.0, places=4)
        self.assertEqual(dig.block.qty_expr, "3.14*0,8*0,8*4")
        self.assertIn("DC3.13.1.8", [a.code for a in dig.block.adjustments])
        self.assertEqual(stone.block.stt, "")
        self.assertEqual(stone.block.price, 810000.0)
        self.assertAlmostEqual(stone.block.qty, 3.14 * (0.6 * 0.6 - 0.4 * 0.4) * 4.0, places=4)
        self.assertEqual(stone.block.qty_expr, "3.14*(0,6*0,6-0,4*0,4)*4")
        self.assertEqual([a.code for a in stone.block.adjustments], ["DC3.13.3.2"])
        self.assertAlmostEqual(stone.block.he_so, 1.1)
        self.assertIn("dày đá 0,2m", stone.block.notes)

        # 2. Only 1 diameter (no ĐK ngoài & no wall thickness): do NOT assume 0.4m for stone volume
        res_single_dk = matcher.match_all_items([
            {
                "stt": "5",
                "ten_tai_san": "Giếng đào bằng đá khan",
                "quy_cach_kich_thuoc": "ĐK 1,2m, sâu 5m, đất cấp 3",
                "dvt": "m3",
                "khoi_luong": "",
            },
        ])
        self.assertEqual([r.block.code for r in res_single_dk], ["PL3.13.1", "PL3.13.3"])
        self.assertAlmostEqual(res_single_dk[0].block.qty, 3.14 * 1.0 * 1.0 * 5.0, places=3)  # DC3.13.1.2 (+0.8m)
        self.assertIn("DC3.13.1.5", [a.code for a in res_single_dk[0].block.adjustments])
        self.assertIn("DC3.13.1.8", [a.code for a in res_single_dk[0].block.adjustments])
        self.assertEqual(res_single_dk[1].block.qty, 0.0)
        self.assertTrue(res_single_dk[1].needs_review)

        # 3. Explicit wall thickness (thành dày 30cm) with explicit excavation qty preserved
        res_xep = matcher.match_all_items([
            {
                "stt": "6",
                "ten_tai_san": "Giếng đào xếp đá khan",
                "quy_cach_kich_thuoc": "ĐK miệng 1,0m, sâu 7m, đất cấp 2, thành dày 30cm",
                "dvt": "m3",
                "khoi_luong": "12",
            },
        ])
        self.assertEqual([r.block.code for r in res_xep], ["PL3.13.1", "PL3.13.3"])
        self.assertEqual(res_xep[0].block.qty, 12.0)  # preserves explicit BBKĐ qty
        self.assertAlmostEqual(res_xep[1].block.qty, 3.14 * (0.8 * 0.8 - 0.5 * 0.5) * 7.0, places=3)
        self.assertEqual([a.code for a in res_xep[1].block.adjustments], ["DC3.13.3.3"])

        # 4. Gemini API pipeline: even if AI guesses PL3.13.3 with dvt='Cái' qty=1, normalize to pair in m3
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "51",
                    "noi_dung": "Giếng đào xếp đá khan thành giếng, không chít mạch",
                    "kich_thuoc": "ĐK ngoài 1,2m, ĐK trong 0,8m, sâu 4m",
                    "dvt": "Cái",
                    "khoi_luong": 1,
                    "ma_qd": "PL3.13.3",
                }
            ]
        }
        _, res_api = build_results_from_step1(step1, self.repo, default_he_so_nha=1.1, pricing_mode=2)
        self.assertEqual([r.block.code for r in res_api], ["PL3.13.1", "PL3.13.3"])
        self.assertAlmostEqual(res_api[0].block.qty, 8.0384, places=4)
        self.assertAlmostEqual(res_api[1].block.qty, 2.512, places=4)
        self.assertIn("DC3.13.1.8", [a.code for a in res_api[0].block.adjustments])
        self.assertEqual([a.code for a in res_api[1].block.adjustments], ["DC3.13.3.2"])

        # 5. Missing ĐK/depth: still adds PL3.13.3 with qty=0 and needs_review=True (never inflates total)
        res_no_dim = matcher.match_all_items([
            {
                "stt": "8",
                "ten_tai_san": "Giếng đào ghép đá",
                "quy_cach_kich_thuoc": "đất cấp 3",
                "dvt": "m3",
                "khoi_luong": "8",
            },
        ])
        self.assertEqual([r.block.code for r in res_no_dim], ["PL3.13.1", "PL3.13.3"])
        self.assertEqual(res_no_dim[0].block.qty, 8.0)
        self.assertEqual(res_no_dim[1].block.qty, 0.0)
        self.assertTrue(res_no_dim[1].needs_review)

        # 6. Non-splitting cases: brick well, standalone PL3.13.3, and already-separated BBKĐ rows
        res_non_split = matcher.match_all_items([
            {"stt": "9", "ten_tai_san": "Giếng đào xây gạch", "quy_cach_kich_thuoc": "Đất cấp 3, sâu 7m", "dvt": "m3", "khoi_luong": "8"},
            {"stt": "10", "ten_tai_san": "Xếp đá khan thành giếng", "quy_cach_kich_thuoc": "sâu 7m", "dvt": "m3", "khoi_luong": "5"},
        ])
        self.assertEqual([r.block.code for r in res_non_split], ["PL3.13.1", "PL3.13.3"])

        res_pre_split = matcher.match_all_items([
            {"stt": "11", "ten_tai_san": "Giếng đào bằng đá khan", "quy_cach_kich_thuoc": "ĐK 1,2m, sâu 5m", "dvt": "m3", "khoi_luong": "15.7"},
            {"stt": "", "ten_tai_san": "Xếp đá khan thành giếng", "quy_cach_kich_thuoc": "sâu 5m", "dvt": "m3", "khoi_luong": "10"},
        ])
        self.assertEqual([r.block.code for r in res_pre_split], ["PL3.13.1", "PL3.13.3"])

        # 7. Concrete-ring dug well volume uses +20cm per DC3.13.1.3
        res_bi = matcher.match_all_items([
            {"stt": "12", "ten_tai_san": "Giếng đào ống bi", "quy_cach_kich_thuoc": "ĐK 1,0m, sâu 4m", "dvt": "m3", "khoi_luong": ""},
        ])
        self.assertEqual([r.block.code for r in res_bi], ["PL3.13.1"])
        self.assertAlmostEqual(res_bi[0].block.qty, 3.14 * 0.6 * 0.6 * 4.0, places=3)


if __name__ == "__main__":
    unittest.main()
