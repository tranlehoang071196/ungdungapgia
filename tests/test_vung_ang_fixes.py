import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.auto_matcher import AutoPricingMatcher
from core.gemini_client import apply_step2_adjustments, build_results_from_step1
from core.matching.post_processors import balance_formula_parentheses, sanitize_ai_code
from data.catalog_repo import CatalogRepository


class VungAngRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = CatalogRepository()
        cls.matcher = AutoPricingMatcher(cls.repo, default_he_so_nha=1.15, pricing_mode=2)

    def test_balance_missing_leading_parenthesis_in_lambri_formula(self):
        raw = "8.5+8.5+6.5+6.5+4+4+4+4+3+3)*4-(1.2*2.3)-(0.9*1.1)*3-(0.7*0.9)*2-(0.8*2.3)*2+5.7*4-1.2*2.3"
        fixed, balanced = balance_formula_parentheses(raw)
        self.assertTrue(balanced)
        self.assertTrue(fixed.startswith("("))
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Lambri tường bằng gỗ xoan đâu có sơn PU đóng trực tiếp không có khung xương",
                    "dvt": "m2",
                    "cong_thuc": raw,
                    "khoi_luong": None,
                    "ma_qd": "PL4.5.9",
                }
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertAlmostEqual(results[0].block.qty, 217.37, places=2)

    def test_count_unit_keeps_discrete_qty_and_altar_size_code(self):
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "13",
                    "noi_dung": "Bàn thờ xây ngoài trời",
                    "dvt": "Cái",
                    "kich_thuoc": "0,8x0,6",
                    "cong_thuc": "0.8*0.6",
                    "khoi_luong": 1,
                    "ma_qd": "PL5.1.3",
                },
                {
                    "muc": "II",
                    "tt": "12",
                    "noi_dung": "Bàn thờ xây ngoài trời",
                    "dvt": "Cái",
                    "kich_thuoc": "0,5x0,6",
                    "cong_thuc": "0.5*0.6",
                    "khoi_luong": 1,
                    "ma_qd": "PL5.1.4",
                },
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertEqual(results[0].block.code, "PL5.1.4")
        self.assertAlmostEqual(results[0].block.qty, 1.0)
        self.assertEqual(results[1].block.code, "PL5.1.3")
        self.assertAlmostEqual(results[1].block.qty, 1.0)

    def test_sanitize_ai_code_guards(self):
        # Mác 75 vs Mác 50
        self.assertEqual(sanitize_ai_code("PL4.11.2", "Sân nền láng VXM mác 75"), "PL4.11.1")
        self.assertEqual(sanitize_ai_code("PL3.18.1", "Nền BT gạch vỡ láng XM M75"), "PL4.11.1")
        self.assertEqual(sanitize_ai_code("PL4.11.1", "Sân nền láng VXM mác 50"), "PL4.11.2")

        # Never PL1.4.6 (tranh tre) for masonry house
        self.assertEqual(sanitize_ai_code("PL1.4.6", "Nhà ở móng đá hộc tường gạch đá dày 15cm"), "PL2.2.1")
        self.assertEqual(sanitize_ai_code("PL1.4.6", "Nhà phụ tường táp lô 100 mái fibro"), "")

        # PL2.2.1 vs PL2.1.4 / PL2.1.3.1
        self.assertEqual(
            sanitize_ai_code("PL2.1.4", "Nhà ở có kết cấu tương tự móng đá hộc tường táp lô 150 cao 2,8m"),
            "PL2.2.1",
        )
        # Keep PL2.1.4 when steel-frame house is explicitly specified (Lương Thị Dân case)
        self.assertEqual(
            sanitize_ai_code("PL2.1.4", "Nhà khác tương đương kết cấu, tường táp lô 100, khung sườn thép hộp, cao 3,6m"),
            "PL2.1.4",
        )
        self.assertEqual(
            sanitize_ai_code("PL2.1.3.1", "Kho để đồ nhà thờ (nhà khác có kết cấu tương tự), táp lô 150, cao 2,4m"),
            "PL2.2.1",
        )

        # Never map Nhà 1 tầng (tương đương nhà khác có kết cấu tương tự) to Chuồng trại PL2.3.* (Lương Văn Đức case)
        self.assertEqual(
            sanitize_ai_code(
                "PL2.3.2",
                "Nhà 1 tầng (tương đương nhà khác có kết cấu tương tự): móng đá hộc, tường xây gạch táp lô 100, cao hộc 1,8m, nền láng XM, mái lợp Fibro XM, xà gồ gỗ, không trát, không cửa",
            ),
            "PL2.2.1",
        )
        self.assertEqual(
            sanitize_ai_code(
                "PL2.3.2",
                "Chuồng trại chăn nuôi: móng đá hộc, tường xây gạch táp lô 100, cao hộc 1,8m, nền láng XM, mái lợp Fibro XM",
            ),
            "PL2.3.2",
        )
        self.assertEqual(
            sanitize_ai_code(
                "PL2.3.1",
                "Nhà 1 tầng tường chịu lực xây gạch đặc 220, mái ngói",
            ),
            "PL1.4.2",
        )

        # Specific material/item guards
        self.assertEqual(sanitize_ai_code("PL4.2.6", "Giấy dán tường"), "PL4.5.18")
        self.assertEqual(sanitize_ai_code("PL4.4.18", "Trần tôn vân gỗ loại thường"), "PL4.4.14")
        self.assertEqual(sanitize_ai_code("PL5.1.1", "Sập bàn thờ ốp gạch men"), "PL5.1.9")
        self.assertEqual(sanitize_ai_code("PL5.1.9", "Bàn thờ xây gạch ốp đá granit"), "PL5.1.1")
        self.assertEqual(sanitize_ai_code("DC3.1.1.29", "Xịt xí"), "DC3.1.1.30")
        self.assertEqual(sanitize_ai_code("PL3.10.11", "Móng hàng rào xây đá hộc"), "PL3.9.1.1")
        self.assertEqual(sanitize_ai_code("PL3.18.5", "Sàn mái đổ BTCT sê nô BTCT"), "PL4.7.1")

    def test_step2_guards_wooden_house_and_height_and_contradictions(self):
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Nhà khung gỗ nhóm 3, cột cái cao 2,8m, mái ngói",
                    "dvt": "m2XD",
                    "cong_thuc": "8.1*4.8",
                    "ma_qd": "PL1.4.4.2",
                },
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Nhà xây bao, móng đá hộc, tường xây đá 220, chiều cao tường 2,6m",
                    "dvt": "m2XD",
                    "cong_thuc": "8.1*4.8",
                    "ma_qd": "PL1.4.3",
                },
                {
                    "muc": "II",
                    "tt": "3",
                    "noi_dung": "Nhà 1 tầng tường gạch 4-6 lỗ 150, chiều cao hộc 4m, mái BTCT không lợp mái",
                    "dvt": "m2XD",
                    "cong_thuc": "9.5*7.7",
                    "ma_qd": "PL1.4.2",
                },
                {
                    "muc": "II",
                    "tt": "4",
                    "noi_dung": "Nhà ở có kết cấu tương tự, tường không sơn, cao 3,0m",
                    "dvt": "m2XD",
                    "cong_thuc": "6.1*3.5",
                    "ma_qd": "PL2.2.1",
                },
                {
                    "muc": "II",
                    "tt": "5",
                    "noi_dung": "Bể tự hoại 3,312m3",
                    "dvt": "m3",
                    "cong_thuc": "1.6*2.3*0.9",
                    "ma_qd": "PL3.11.1.2",
                },
                {
                    "muc": "II",
                    "tt": "6",
                    "noi_dung": "Bể nước đặt chìm, thân gạch 4-6 lỗ 110, không nắp đậy",
                    "dvt": "m3",
                    "cong_thuc": "9*4.5*1+3.5*8*1",
                    "ma_qd": "PL3.12.1.2",
                },
                {
                    "muc": "II",
                    "tt": "7",
                    "noi_dung": "Ốp tường bằng tấm Aluminium khung sườn bằng sắt",
                    "dvt": "m2",
                    "cong_thuc": "10*2",
                    "ma_qd": "PL4.5.17",
                },
                {
                    "muc": "II",
                    "tt": "8",
                    "noi_dung": "Ốp tường Alu phổ thông đóng trực tiếp",
                    "dvt": "m2",
                    "cong_thuc": "3*2.2",
                    "ma_qd": "PL4.5.7",
                },
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)

        # Simulate buggy Step 2 AI choices observed in Vũng Áng
        adj_map = {
            0: [
                {"ma_dc": "DC1.4.4.1", "so_lan": 1},  # Should be dropped (PL1.4.3 exists)
                {"ma_dc": "DC1.4.4.8", "so_lan": 1, "cong_thuc_kl": "2"},  # Wrong sign, step & qty
            ],
            1: [
                {"ma_dc": "DC1.4.3.33", "so_lan": 6},  # Wrong sign & step (2.6m vs 3.0m -> -4 steps)
            ],
            2: [
                {"ma_dc": "DC1.4.2.41", "so_lan": -6},  # Wrong sign & step (4.0m vs 3.6m -> +4 steps)
                {"ma_dc": "DC1.4.2.11", "so_lan": 1},  # Contradicts 'mái BTCT không lợp mái'
            ],
            3: [
                {"ma_dc": "DC2.2.1.22", "so_lan": 1},  # False 'không trát' when only 'không sơn'
                {"ma_dc": "DC2.2.1.35", "so_lan": 1},  # Height == 3.0m standard -> should be dropped
            ],
            4: [
                {"ma_dc": "DC3.11.1.1", "so_lan": 1},  # '<2 m3' when qty is 3.312 -> should be dropped
            ],
            5: [],  # > 5 m3 -> DC3.12.1.2 should be auto-added
            6: [
                {"ma_dc": "DC4.5.1", "so_lan": 1},  # Has 'khung sườn bằng sắt' -> should be dropped
            ],
            7: [],  # Has 'đóng trực tiếp' -> DC4.5.1 should be auto-added
        }
        apply_step2_adjustments(results, adj_map, self.repo, pricing_mode=2)

        # 0: Wooden house
        codes0 = [a.code for a in results[0].block.adjustments]
        self.assertNotIn("DC1.4.4.1", codes0)
        self.assertIn("DC1.4.4.8", codes0)
        h_adj0 = next(a for a in results[0].block.adjustments if a.code == "DC1.4.4.8")
        self.assertAlmostEqual(h_adj0.price, -40000.0)
        self.assertAlmostEqual(h_adj0.qty, results[0].block.qty)

        # 1: Nhà xây bao (2.6m vs 3.0m -> -4 * 20k = -80k)
        h_adj1 = next(a for a in results[1].block.adjustments if a.code == "DC1.4.3.33")
        self.assertAlmostEqual(h_adj1.price, -80000.0)

        # 2: Nhà 1 tầng (4.0m vs 3.6m -> +4 * 25k = +100k; DC1.4.2.11 dropped)
        codes2 = [a.code for a in results[2].block.adjustments]
        self.assertNotIn("DC1.4.2.11", codes2)
        h_adj2 = next(a for a in results[2].block.adjustments if a.code == "DC1.4.2.41")
        self.assertAlmostEqual(h_adj2.price, 100000.0)

        # 3: PL2.2.1 (both false 'không trát' and 0-step height dropped)
        self.assertEqual(results[3].block.adjustments, [])

        # 4: Tank 3.312m3 ('< 2m3' dropped, '2m3 < V <= 5m3' DC3.11.1.2 auto-added)
        codes4 = [a.code for a in results[4].block.adjustments]
        self.assertNotIn("DC3.11.1.1", codes4)
        self.assertEqual(codes4, ["DC3.11.1.2"])

        # 5: Tank 68.5m3 ('DC3.12.1.2' auto-added)
        self.assertIn("DC3.12.1.2", [a.code for a in results[5].block.adjustments])

        # 6: Alu with steel frame (DC4.5.1 dropped)
        self.assertEqual(results[6].block.adjustments, [])

        # 7: Alu direct mount (DC4.5.1 auto-added)
        self.assertIn("DC4.5.1", [a.code for a in results[7].block.adjustments])

    def test_pl02_tree_sizing_without_cm_and_banana_growth_phrases(self):
        # Banana 'phát triển bình thường' / 'PTÔĐ'
        res_b1 = self.matcher.match_item(
            {"muc": "III", "stt": "1", "ten_tai_san": "Cây chuối sinh trưởng phát triển bình thường", "dvt": "cây", "khoi_luong": 50}
        )
        self.assertEqual(len(res_b1.block.adjustments), 1)
        self.assertAlmostEqual(res_b1.block.adjustments[0].price, 50000.0)

        res_b2 = self.matcher.match_item(
            {"muc": "III", "stt": "2", "ten_tai_san": "Cây chuối PTÔĐ", "dvt": "cây", "khoi_luong": 84}
        )
        self.assertEqual(len(res_b2.block.adjustments), 1)
        self.assertAlmostEqual(res_b2.block.adjustments[0].price, 50000.0)

        # Trees with ĐK written WITHOUT 'cm'
        res_t1 = self.matcher.match_item(
            {"muc": "III", "stt": "3", "ten_tai_san": "Cây nhãn", "quy_cach_kich_thuoc": "ĐK 20", "dvt": "cây", "khoi_luong": 2}
        )
        self.assertEqual(len(res_t1.block.adjustments), 1)
        self.assertGreater(res_t1.block.adjustments[0].price, 0)

        res_t2 = self.matcher.match_item(
            {"muc": "III", "stt": "4", "ten_tai_san": "Cây mít", "quy_cach_kich_thuoc": "ĐK 15-20", "dvt": "cây", "khoi_luong": 1}
        )
        self.assertEqual(len(res_t2.block.adjustments), 1)
        self.assertAlmostEqual(res_t2.block.adjustments[0].price, 2400000.0)

        res_t3 = self.matcher.match_item(
            {"muc": "III", "stt": "5", "ten_tai_san": "Cây bưởi", "quy_cach_kich_thuoc": "ĐK < 3", "dvt": "cây", "khoi_luong": 4}
        )
        self.assertEqual(len(res_t3.block.adjustments), 1)
        self.assertGreater(res_t3.block.adjustments[0].price, 0)

    def test_bbkd_stt_preserved_with_sub_labels_across_pipeline(self):
        from core.models import Household
        from web_ui.api import WebViewBridge

        step1 = {
            "hang_muc": [
                {"muc": "II", "tt": "18", "noi_dung": "Hỗ trợ di dời vòi nước", "dvt": "cái", "khoi_luong": 3, "ma_qd": "DC3.1.1.30"},
                {"muc": "II", "tt": "18", "noi_dung": "Hỗ trợ di dời xí xổm", "dvt": "cái", "khoi_luong": 1, "ma_qd": "DC3.1.1.29"},
                {"muc": "II", "tt": "19", "noi_dung": "Bàn bếp BTCT ốp gạch men", "dvt": "m2", "cong_thuc": "1.8*0.5", "ma_qd": "PL4.12.5"},
                {"muc": "II", "tt": "19", "noi_dung": "Cánh cửa mặt tiền kệ bếp", "dvt": "md", "cong_thuc": "1.8", "ma_qd": "PL4.12.9"},
                {"muc": "II", "tt": "20", "noi_dung": "Nhà ở có kết cấu tương đương", "dvt": "m2XD", "cong_thuc": "9*14.6", "ma_qd": "PL2.2.1"},
                {"muc": "II", "tt": "21", "noi_dung": "Song cửa sổ thép hộp có sơn", "dvt": "m2", "cong_thuc": "1.2*1.2", "ma_qd": "PL4.1.19"},
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        stts = [r.block.stt for r in results]
        # HTDD items sharing STT 18 group into parent '18' (18.1, 18.2); non-HTDD duplicate STT 19 becomes 19a, 19b
        self.assertEqual(stts, ["18", "19a", "19b", "20", "21"])
        self.assertEqual(results[0].block.code, "HTDD")
        self.assertEqual(len(results[0].block.adjustments), 2)
        self.assertTrue(all(r.block.custom_stt for r in results))

        # Round-trip through Household.from_dict + renumber_section_ii
        hh = Household(owner_name="Test", blocks=[r.block for r in results])
        hh2 = Household.from_dict(hh.to_dict())
        self.assertEqual([b.stt for b in hh2.blocks], ["18", "19a", "19b", "20", "21"])

        # Verify WebViewBridge._build_rows and _prepare_household_export_dict preserve STTs
        api = WebViewBridge()
        api.project.households = [hh2]
        api.project.active_household_id = hh2.id
        rows, _ = api._build_table_rows(hh2)
        main_row_stts = [r["tt"] for r in rows if r["row_type"] == "MAIN"]
        self.assertEqual(main_row_stts, ["18", "19a", "19b", "20", "21"])
        htdd_child_stts = [r["tt"] for r in rows if r["row_type"] == "ADJ" and r["block_id"] == hh2.blocks[0].id]
        self.assertEqual(htdd_child_stts, ["18.1", "18.2"])

        exp = api._prepare_household_export_dict(hh2)
        exp_main_stts = [it["stt"] for it in exp["items"] if it["type"] == "Mục chính"]
        self.assertEqual(exp_main_stts, ["18", "19a", "19b", "20", "21"])

    def test_permanent_vung_ang_prevention_guards(self):
        from core.matching.post_processors import detect_formula_anomalies

        # 1. Catalog fixes: DC3.10.5 must be -50%, QC02.I.12.1 must be 35,000
        dc3105 = self.repo.get_adjustment_by_code("DC3.10.5")
        self.assertIsNotNone(dc3105)
        self.assertEqual(dc3105["value"], -50.0)
        tl_sizes = [s for s in self.repo.all_sizes if s.get("code") == "QC02.I.12.1"]
        self.assertEqual(len(tl_sizes), 1)
        self.assertEqual(tl_sizes[0]["price"], 35000.0)

        # 2. New sanitize_ai_code guards
        self.assertEqual(sanitize_ai_code("PL3.18.4", "Sân nền BT đá mạt"), "PL4.11.4")
        self.assertEqual(sanitize_ai_code("PL4.6.8", "Ốp tường bằng tấm Aluminium có khung"), "PL4.5.17")
        self.assertEqual(sanitize_ai_code("PL5.1.1", "Bàn bếp bằng BTCT ốp đá granit màu xám"), "PL4.12.4")
        self.assertEqual(sanitize_ai_code("PL3.8.3", "Mương thoát nước bằng BTCT"), "PL3.10.2")
        self.assertEqual(sanitize_ai_code("PL4.1.18", "Cửa tôn khung thép"), "PL4.1.2.18")
        self.assertEqual(sanitize_ai_code("PL3.8.1", "Móng hàng rào xây đá hộc"), "PL3.9.1.1")
        self.assertEqual(
            sanitize_ai_code("PL1.4.2", "Nhà ở có kết cấu tương đương: móng xây đá hộc, tường xây gạch táp lô 110"),
            "PL2.2.1",
        )
        self.assertEqual(sanitize_ai_code("PL4.11.14", "Ốp gạch ceramic tiết diện 0,3x0,6"), "PL4.11.15")

        # 3. Ceramic tile <=0.36m2 guard & gate/fence spacing percent_per_cm guard
        step1 = {
            "dia_chi": "TDP Trường Yên, Phường Vũng Áng",
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Nhà 1 tầng tường chịu lực, nền lát gạch ceramic 0,5x0,5m, mái BTCT, không lợp",
                    "dvt": "m2XD",
                    "cong_thuc": "8*10",
                    "ma_qd": "PL1.4.2",
                },
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Cánh cổng thép hộp mạ kẽm khoảng hở 8cm",
                    "dvt": "m2",
                    "cong_thuc": "2*2",
                    "ma_qd": "PL3.6.3.3",
                },
            ],
        }
        info, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.1, pricing_mode=2)
        self.assertIn("canh_bao_he_so", info)
        adj_map = {
            0: [{"ma_dc": "DC1.4.2.33", "so_lan": 1}, {"ma_dc": "DC1.4.2.11", "so_lan": 1}],
            1: [{"ma_dc": "DC3.6.3.1", "so_lan": 1}],
        }
        apply_step2_adjustments(results, adj_map, self.repo, pricing_mode=2)
        # DC1.4.2.33 (0.5x0.5=0.25<=0.36) and DC1.4.2.11 (mái BTCT không lợp) must both be dropped
        self.assertEqual([a.code for a in results[0].block.adjustments], [])
        # DC3.6.3.1 for 8cm gap (std 3cm -> 5 steps * -4% = -20% of 1,370,000 = -274,000)
        self.assertAlmostEqual(results[1].block.adjustments[0].price, -274000.0)

        # 4. Formula anomaly warnings
        self.assertTrue(detect_formula_anomalies("14*4.7*5.5", "m2XD"))
        self.assertTrue(detect_formula_anomalies("9.3+7.8+7.8", "m3"))
        self.assertTrue(detect_formula_anomalies("50-(1.2*2.1+5*2.7)", "m2"))

    def test_aluminium_bao_che_maps_to_pl468_not_pl461(self):
        # Lương Văn Chương item 25: "Bao che bằng tấm Aluminium có khung xương" -> PL4.6.8 (360k), not PL4.6.1 (660k)
        self.assertEqual(
            sanitize_ai_code("PL4.6.1", "Bao che bằng tấm Aluminium có khung xương"),
            "PL4.6.8",
        )
        # Preserve PL4.6.1 when explicitly alcorest cao cấp
        self.assertEqual(
            sanitize_ai_code("PL4.6.1", "Vách ốp alcorest cao cấp, khung xương sắt hộp"),
            "PL4.6.1",
        )
        # Ốp tường bằng tấm Aluminium still maps to PL4.5.17
        self.assertEqual(
            sanitize_ai_code("PL4.6.1", "Ốp tường bằng tấm Aluminium có khung"),
            "PL4.5.17",
        )
        # Lương Văn Đức TT 17: "Bao che Aluminium (tương đương ốp nhựa Aluminium phổ thông)" -> PL4.5.17, not PL4.6.8
        self.assertEqual(
            sanitize_ai_code("PL4.6.1", "Bao che Aluminium (tương đương ốp nhựa Aluminium phổ thông)"),
            "PL4.5.17",
        )
        self.assertEqual(
            sanitize_ai_code("PL4.5.17", "Bao che Aluminium (tương đương ốp nhựa Aluminium phổ thông)"),
            "PL4.5.17",
        )

        # Direct Step 1 pipeline
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "25",
                    "noi_dung": "Bao che bằng tấm Aluminium có khung xương",
                    "dvt": "m2",
                    "cong_thuc": "(8.3*3.7)-(1.3*1.2)-(0.7*0.9)-(1.9*2.4)",
                    "khoi_luong": 23.96,
                    "ma_qd": "PL4.6.1",
                }
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.15, pricing_mode=2)
        self.assertEqual(results[0].block.code, "PL4.6.8")
        self.assertAlmostEqual(results[0].block.price, 360000.0)
        self.assertAlmostEqual(results[0].block.qty, 23.96, places=2)
        self.assertIn("(Bao che)", results[0].block.name)

        # Rule-based AutoPricingMatcher pipeline
        matched = self.matcher.match_item(
            {
                "muc": "II",
                "stt": "25",
                "ten_tai_san": "Bao che bằng tấm Aluminium có khung xương",
                "dvt": "m2",
                "phep_tinh": "(8.3*3.7)-(1.3*1.2)-(0.7*0.9)-(1.9*2.4)",
            }
        )
        self.assertEqual(matched.block.code, "PL4.6.8")
        self.assertAlmostEqual(matched.block.price, 360000.0)
        self.assertAlmostEqual(matched.block.qty, 23.96, places=2)
        self.assertIn("(Bao che)", matched.block.name)


if __name__ == "__main__":
    unittest.main()
