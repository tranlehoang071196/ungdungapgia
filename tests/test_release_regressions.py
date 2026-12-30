"""Regression coverage for the 2026 unit price catalog, pricing modes, matcher, UI, and exports."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

from core.auto_matcher import (  # noqa: E402
    AutoPricingMatcher,
    compute_catalog_adjustment_value,
    synthesize_combined_item_name,
)
from core.calculator import (  # noqa: E402
    amount_vnd,
    compute_adjustment_price,
    format_excel_formula,
    format_quantity,
    try_eval_expr,
    try_eval_expr_fraction,
)
from core.models import AdjustmentItem, Household, MainItemBlock, ProjectData  # noqa: E402
from core.serializers import project_from_dict, project_to_dict  # noqa: E402
from data.catalog_repo import CatalogRepository  # noqa: E402
from export.export_excel import create_compensation_excel  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from persistence import config_manager  # noqa: E402
from persistence import paths as app_paths  # noqa: E402
from persistence.paths import get_resource_path  # noqa: E402


class PricingRegressionTests(unittest.TestCase):
    def test_quantity_display_hides_float_noise_without_losing_normal_precision(self) -> None:
        self.assertEqual(format_quantity(4.9 * 1.6), "7,84")
        self.assertEqual(format_quantity(0.1 + 0.2), "0,3")
        self.assertEqual(format_quantity(43.650000000000006), "43,65")
        self.assertEqual(format_quantity(1234.567891), "1.234,567891")

    def test_half_vnd_amounts_round_away_from_zero(self) -> None:
        self.assertEqual(amount_vnd(0.5, 1), 1)
        self.assertEqual(amount_vnd(-0.5, 1), -1)

    def test_vietnamese_expression_and_percentage_adjustment(self) -> None:
        self.assertEqual(try_eval_expr("1.234,5 x 2"), 2469.0)
        self.assertEqual(str(try_eval_expr_fraction("1,25 x 4")), "5")
        self.assertEqual(format_excel_formula("1,2 x 3"), "=1.2*3")
        self.assertEqual(
            compute_adjustment_price("Tăng 5% đơn giá gốc", 5, 200_000),
            (10_000.0, "200000*5%"),
        )


class PricingModeTests(unittest.TestCase):
    def test_modes_and_project_round_trip(self) -> None:
        block = MainItemBlock(
            name="Chuồng trại chăn nuôi",
            code="PL2.3.1",
            section="II",
            qty=10,
            price=1_735_000,
            he_so=1,
            adjustments=[AdjustmentItem(name="Không có hệ thống điện", code="DC2.3.1.1", qty=10, price=-45_000, he_so=1)],
        )
        project = ProjectData(households=[Household(blocks=[block])])
        # Default is now Tách dòng (pricing_mode == 2)
        self.assertEqual(project.pricing_mode, 2)
        self.assertEqual(block.net_unit_price, 1_735_000)

        # Merge mode (pricing_mode=1): same-qty adjustment modifies main item net unit price: (1,735,000 - 45,000) * 10 = 16,900,000
        project.pricing_mode = 1
        project.sync_pricing_mode()
        self.assertEqual(block.net_unit_price, 1_690_000)
        self.assertEqual(block.amount, 16_900_000)

        # Mode 2: main item stays untouched (1,735,000 * 10), adjustment row is summed separately (-45,000 * 10)
        project.pricing_mode = 2
        project.sync_pricing_mode()
        self.assertEqual(block.net_unit_price, 1_735_000)
        self.assertEqual(block.direct_amount, 17_350_000)
        self.assertEqual(block.amount, 16_900_000)

        loaded = project_from_dict(project_to_dict(project))
        self.assertEqual(loaded.pricing_mode, 2)
        self.assertEqual(loaded.grand_total, 16_900_000)

        old = project_to_dict(project)
        old.pop("pricing_mode")
        self.assertEqual(project_from_dict(old).grand_total, 16_900_000)

    def test_mode_one_renames_main_and_mode_two_preserves_main(self) -> None:
        from web_ui.api import WebViewBridge

        bridge = WebViewBridge()
        bridge.new_project({"ten_du_an": "Mode Test", "he_so_nha_mac_dinh": 1.0})
        res_add = bridge.add_catalog_item("PL2.3.1", "10")
        self.assertTrue(res_add["block_id"])
        blk = bridge.active_hh.blocks[0]
        orig_name = blk.name

        # Mode 1: modifies main name and net unit price
        dc_dien = bridge.repo.get_adjustment_by_code("DC2.3.1.1")
        assert dc_dien is not None
        expected_net = 1_735_000 + dc_dien["price"]
        bridge.set_pricing_mode(1)
        bridge.toggle_block_adjustment(blk.id, "DC2.3.1.1", True, 1.0)
        self.assertNotEqual(blk.name, orig_name)
        self.assertIn("không có hệ thống điện", blk.name.lower())
        self.assertEqual(blk.net_unit_price, expected_net)
        bridge.undo()
        blk = bridge.active_hh.blocks[0]
        self.assertEqual(blk.name, orig_name)
        self.assertEqual(blk.net_unit_price, 1_735_000)

        # Mode 2: does NOT rename or modify main unit price
        bridge.set_pricing_mode(2)
        bridge.toggle_block_adjustment(blk.id, "DC2.3.1.1", True, 1.0)
        self.assertEqual(blk.name, orig_name)
        self.assertEqual(blk.net_unit_price, 1_735_000)
        self.assertEqual(blk.amount, expected_net * 10)
        bridge.undo()
        blk = bridge.active_hh.blocks[0]
        self.assertEqual(blk.name, orig_name)
        self.assertEqual(blk.amount, 17_350_000)


class Catalog2026IntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(APP_DIR / "data" / "don_gia_2026.json")

    def test_exact_counts_and_unique_codes(self) -> None:
        self.assertEqual(len(self.repo.main_catalog), 652)
        self.assertEqual(len(self.repo.all_adjustments), 627)
        self.assertEqual(len(self.repo.all_sizes), 300)
        self.assertEqual(len(self.repo.items_by_code), 652)
        self.assertEqual(len(self.repo.adjs_by_code), 627)
        self.assertEqual(set(self.repo.items_by_code.keys()) & set(self.repo.adjs_by_code.keys()), set())

        # Appendix counts (PL1..PL5 from 2026 draft + 15 HTDD + Diềm mái che DC3.2.1.11 + Đổ vìa sê nô PL4.9.7 + PL02 from QĐ 46)
        by_pl = {pl: sum(1 for it in self.repo.main_catalog if it["pl"] == pl) for pl in ["PL1", "PL2", "PL3", "PL4", "PL5", "PL02"]}
        self.assertEqual(by_pl, {"PL1": 12, "PL2": 21, "PL3": 180, "PL4": 252, "PL5": 106, "PL02": 81})

        # DC3.2.1.11 (Diềm mái che) separated into standalone main item
        self.assertIsNotNone(self.repo.get_item_by_code("DC3.2.1.11"))
        self.assertIsNone(self.repo.get_adjustment_by_code("DC3.2.1.11"))

        # DC3.1.1.24..39 separated out of PL3.1.1 into standalone Hỗ trợ di dời group
        pl311_adj_codes = {a["code"] for a in self.repo.adjs_by_item_code.get("PL3.1.1", [])}
        for idx in range(24, 40):
            self.assertNotIn(f"DC3.1.1.{idx}", pl311_adj_codes)
        for idx in range(25, 40):
            it = self.repo.get_item_by_code(f"DC3.1.1.{idx}")
            self.assertIsNotNone(it)
            self.assertEqual(it["parent_code"], "DC3.1.1.24")

    def test_pl02_trees_composite_options_and_strict_isolation(self) -> None:
        res = self.repo.search("tao roi", category_filter="pl02", limit=5)
        self.assertGreater(len(res), 0)
        item = res[0]
        self.assertEqual(item["pl"], "PL02")
        self.assertEqual(self.repo.get_section_of_item(item), "III")
        tree_info = self.repo.get_composite_tree_info(item["name"])
        self.assertIsNotNone(tree_info)
        self.assertIn("Cây Ổi", tree_info["options"])

        # Block renamed to sub-option 'Cây Ổi' still gets PL02 sizes and ZERO Section II building adjustments
        b_oi = MainItemBlock(name="Cây Ổi", code=item["code"], section="III.a", unit="cây", raw_item={"code": item["code"]})
        sizes, adjs = self.repo.get_specific_sizes_and_adjs_for_block(b_oi)
        self.assertGreater(len(sizes), 0)
        self.assertEqual(len(adjs), 0)
        self.assertTrue(all(s["pl"] == "PL02" for s in sizes))

        # Annual crops (PL02 - VI) have direct unit prices
        lua = self.repo.search("lua chua thu hoach", category_filter="pl02", limit=3)
        self.assertGreater(len(lua), 0)
        self.assertEqual(lua[0]["price"], 7_000.0)

    def test_zero_cross_appendix_adjustment_leakage(self) -> None:
        for code, adjs in self.repo.adjs_by_item_code.items():
            item_pl = self.repo.items_by_code[code]["pl"]
            for adj in adjs:
                self.assertEqual(
                    adj["pl"],
                    item_pl,
                    f"Adjustment {adj['code']} ({adj['pl']}) leaked into item {code} ({item_pl})",
                )

    def test_chuong_trai_never_gets_house_adjustments(self) -> None:
        for code, expected_count in [
            ("PL2.3.1", 22),
            ("PL2.3.2", 13),
            ("PL2.3.3", 13),
            ("PL2.3.4", 13),
            ("PL2.3.5", 13),
            ("PL2.3.6", 13),
            ("PL2.3.7", 13),
            ("PL2.3.8", 13),
            ("PL2.3.9", 0),
            ("PL2.3.10", 0),
            ("PL2.3.11", 5),
        ]:
            it = self.repo.get_item_by_code(code)
            self.assertIsNotNone(it, f"Missing {code}")
            # Even if user renames the block completely, unique PL code resolves strictly to Chuồng trại
            block = MainItemBlock(name="Chuồng gà mái tôn tự đặt tên", code=code, price=it["price"], raw_item={"code": code})
            _, adjs = self.repo.get_specific_sizes_and_adjs_for_block(block)
            self.assertEqual(len(adjs), expected_count, f"Wrong adj count for {code}")
            self.assertTrue(all(a["pl"] == "PL2" for a in adjs))
            self.assertFalse(any(a["code"].startswith("DC1.") for a in adjs))

    def test_spot_check_prices_and_structured_adjustment_types(self) -> None:
        self.assertEqual(self.repo.get_item_by_code("PL1.1")["price"], 8_875_000.0)
        self.assertEqual(self.repo.get_item_by_code("PL1.2")["price"], 6_700_000.0)
        self.assertEqual(self.repo.get_item_by_code("PL2.3.1")["price"], 1_735_000.0)
        self.assertEqual(self.repo.get_item_by_code("PL2.3.11")["price"], 2_250_000.0)
        self.assertEqual(self.repo.get_item_by_code("PL4.1.11.2.7")["price"], 1_745_000.0)
        self.assertEqual(self.repo.get_item_by_code("PL5.1.1")["price"], 2_600_000.0)

        # DC sub-header propagation (DC1.4.3.2 -> DC1.4.3.2.1)
        dc_vs = self.repo.get_adjustment_by_code("DC1.4.3.2.1")
        self.assertIsNotNone(dc_vs)
        self.assertIn("vệ sinh khép kín", dc_vs["name"].lower())

        # PL-coded K-factor adjustments attached to siblings
        bon_adjs = self.repo.adjs_by_item_code["PL3.11.3.1"]
        self.assertTrue(any(a["code"] == "PL3.11.3.5" and a["value_type"] == "k_factor" and a["value"] == 0.75 for a in bon_adjs))

        lan_can_adjs = self.repo.adjs_by_item_code["PL4.3.1"]
        self.assertTrue(any(a["code"] == "PL4.3.13" and a["value_type"] == "k_factor" and a["value"] == 0.9 for a in lan_can_adjs))

        # Computation for all 4 numeric value_types
        p_vnd, _ = compute_catalog_adjustment_value({"value_type": "vnd", "value": -45_000}, 1_735_000)
        self.assertEqual(p_vnd, -45_000.0)

        p_pct, e_pct = compute_catalog_adjustment_value({"value_type": "percent", "value": -10}, 1_000_000)
        self.assertEqual(p_pct, -100_000.0)
        self.assertEqual(e_pct, "-1000000*10%")

        p_cm, e_cm = compute_catalog_adjustment_value({"value_type": "percent_per_cm", "value": -4}, 1_000_000, step_count=3)
        self.assertEqual(p_cm, -120_000.0)
        self.assertEqual(e_cm, "-1000000*12%")

        p_k, e_k = compute_catalog_adjustment_value({"value_type": "k_factor", "value": 0.75}, 2_400_000)
        self.assertEqual(p_k, -600_000.0)
        self.assertIn("2400000*", e_k)

    def test_search_by_code_and_appendix_filter(self) -> None:
        res_code = self.repo.search("PL2.3.1", limit=5)
        self.assertEqual(res_code[0]["code"], "PL2.3.1")

        res_pl2 = self.repo.search("chuong trai", category_filter="pl2", limit=20)
        self.assertGreaterEqual(len(res_pl2), 10)
        self.assertTrue(all(it["pl"] == "PL2" for it in res_pl2))

    def test_packaged_catalog_resource_is_resolved(self) -> None:
        self.assertEqual(
            get_resource_path("data", "don_gia_2026.json"),
            APP_DIR / "data" / "don_gia_2026.json",
        )

    def test_bundled_catalog_is_used_when_no_external_copy_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            app_root = Path(temp_dir) / "application"
            bundle_root = Path(temp_dir) / "bundle"
            (bundle_root / "data").mkdir(parents=True)
            bundled_file = bundle_root / "data" / "don_gia_2026.json"
            bundled_file.write_text("{}", encoding="utf-8")

            with (
                patch.object(app_paths, "get_application_dir", return_value=app_root),
                patch.object(app_paths.sys, "_MEIPASS", str(bundle_root), create=True),
            ):
                self.assertEqual(
                    app_paths.get_resource_path("data", "don_gia_2026.json"),
                    bundled_file,
                )


class AutoMatcher2026Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(APP_DIR / "data" / "don_gia_2026.json")
        cls.matcher = AutoPricingMatcher(cls.repo, default_he_so_nha=1.0)

    def test_chuong_trai_matches_pl2_and_only_pl2_adjustments(self) -> None:
        res = self.matcher.match_item({
            "stt": "1",
            "ten_tai_san": "Chuồng lợn",
            "quy_cach_kich_thuoc": "Móng đá hộc, tường xây gạch, mái lợp tôn, nền đất",
            "dvt": "m2",
            "khoi_luong": "20",
        })
        self.assertIsNotNone(res.block)
        self.assertEqual(res.block.code, "PL2.3.2")
        self.assertEqual(res.block.base_price, 1_010_000.0)
        self.assertTrue(len(res.block.adjustments) >= 1)
        self.assertTrue(all(a.code.startswith("DC2.3.") for a in res.block.adjustments))
        # Ensure name is NOT double-prefixed
        self.assertNotIn("Chuồng trại chăn nuôi (gia súc, gia cầm): Chuồng trại", res.block.name)

    def test_direct_code_match(self) -> None:
        res = self.matcher.match_item({
            "stt": "2",
            "code": "PL2.3.11",
            "ten_tai_san": "Chuồng nuôi hươu",
            "quy_cach_kich_thuoc": "Mái lợp tôn",
            "dvt": "m2",
            "khoi_luong": "15",
        })
        self.assertEqual(res.block.code, "PL2.3.11")
        self.assertEqual(res.confidence, 1.0)
        self.assertTrue(all(a.code.startswith("DC2.3.11.") for a in res.block.adjustments))

    def test_semantic_name_synthesis_replaces_contradicting_clauses(self) -> None:
        # 1. Exact user-reported case: Mái che lợp tôn màu + Nếu lợp Fibro XM -> replaces 'lợp tôn màu'
        mai_che = {"name": "Mái che các loại - Mái che nhóm 1: Cột BTCT; khung sườn bằng gỗ nhóm II-III, lợp tôn màu"}
        out1 = synthesize_combined_item_name(mai_che, mai_che["name"], [{"name": "Nếu lợp Fibro XM"}])
        self.assertIn("lợp Fibro XM", out1)
        self.assertNotIn("lợp tôn màu", out1)
        self.assertNotIn("(", out1)

        # 2. Chuồng trại: replace roof + floor + keep non-overlapping extra note
        chuong = self.repo.get_item_by_code("PL2.3.2")
        assert chuong is not None
        out2 = synthesize_combined_item_name(
            chuong,
            chuong["name"],
            [
                {"name": "Nếu mái lợp tôn"},
                {"name": "Nếu nền đất"},
                {"name": "Nếu không trát"},
            ],
        )
        self.assertIn("lợp tôn", out2.lower())
        self.assertNotIn("fibro", out2.lower())
        self.assertIn("nền đất", out2.lower())
        self.assertNotIn("nền láng xi măng", out2.lower())

        # 3. Wall & paint replacement on Chuồng trại PL2.3.1
        c1 = self.repo.get_item_by_code("PL2.3.1")
        assert c1 is not None
        out3 = synthesize_combined_item_name(
            c1,
            c1["name"],
            [
                {"name": "Nếu tường xây gạch đặc 220"},
                {"name": "Nếu tường không quét vôi ve"},
            ],
        )
        self.assertIn("tường xây gạch đặc 220", out3.lower())
        self.assertNotIn("gạch 2 lỗ 110", out3.lower())
        self.assertIn("không quét vôi ve", out3.lower())

        # 4. Phụ lục I (Nhà ở PL1.2): roof slab, purlins, wall, paint, doors, water, stairs, height
        nha = self.repo.get_item_by_code("PL1.2")
        assert nha is not None
        out4 = synthesize_combined_item_name(
            nha,
            nha["name"],
            [
                {"name": "Nếu không đổ BT sàn mái"},
                {"name": "Nếu hệ thống xà gồ bằng thép"},
                {"name": "Nếu tường quét vôi ve"},
                {"name": "Nếu xây táp lô 150"},
                {"name": "Nếu không có hệ thống cấp nước"},
                {"name": "Nếu có hệ thống chống sét"},
                {"name": "Khi chiều cao tầng nhà khác với mức quy định [tăng 0,3m - 3 lần]"},
            ],
        )
        self.assertIn("không đổ BT sàn mái", out4)
        self.assertNotIn("mái BTCT", out4)
        self.assertIn("hệ thống xà gồ bằng thép", out4)
        self.assertNotIn("xà gồ gỗ", out4)
        self.assertIn("tường quét vôi ve", out4)
        self.assertNotIn("tường sơn", out4)
        self.assertIn("tường xây táp lô 150", out4)
        self.assertNotIn("gạch đặc 220", out4)
        self.assertIn("không có hệ thống cấp nước", out4)
        self.assertIn("; có hệ thống chống sét.", out4)
        self.assertNotIn(". (", out4)
        self.assertIn("3,9m", out4)
        self.assertNotIn("3,6m", out4)

        # 5. Hàng rào PL3.9.1.2: replace gạch đặc 110 in-place (no duplicate brick type) & preserve space before '('
        fence = self.repo.get_item_by_code("PL3.9.1.2")
        assert fence is not None
        out5 = synthesize_combined_item_name(
            fence,
            fence["name"],
            [
                self.repo.adjs_by_code["DC3.9.1.12"],  # Nếu xây gạch táp lô 110
                self.repo.adjs_by_code["DC3.9.1.15"],  # Nếu không trát 2 mặt
            ],
        )
        self.assertTrue(out5.startswith("Thân hàng rào xây gạch táp lô 110,"))
        self.assertNotIn("gạch đặc 110", out5)
        self.assertNotIn("; xây gạch", out5)
        self.assertIn("không trát 2 mặt (chưa tính", out5)
        self.assertNotIn("trát(", out5)

        out6 = synthesize_combined_item_name(
            fence,
            fence["name"],
            [
                self.repo.adjs_by_code["DC3.9.1.10"],  # Nếu xây gạch 4-6 lỗ 110
                self.repo.adjs_by_code["DC3.9.1.3"],   # Nếu bổ trụ gạch 350
                self.repo.adjs_by_code["DC3.9.1.18"],  # Nếu quét sơn 1 mặt
            ],
        )
        self.assertTrue(out6.startswith("Thân hàng rào xây gạch 4-6 lỗ 110,"))
        self.assertNotIn("gạch đặc 110", out6)
        self.assertIn("bổ trụ gạch 350", out6)
        self.assertNotIn("bổ trụ 220", out6)
        self.assertIn(", quét sơn 1 mặt", out6)
        self.assertNotIn("chưa tính quét", out6)

        # 6. Concise parameter labels (khoảng hở, chiều cao cột/hộc, ĐK cột, khoảng cách cọc, thể tích)
        gate = self.repo.get_item_by_code("PL3.6.2.1")
        assert gate is not None
        out_gap = synthesize_combined_item_name(
            gate,
            gate["name"],
            [{"name": self.repo.adjs_by_code["DC3.6.1.1"]["name"] + " (Tăng 5cm)", "price": -100_000}],
        )
        self.assertIn("khoảng hở 8cm", out_gap)
        self.assertNotIn("giảm 4%", out_gap)
        self.assertNotIn("≤ 3cm", out_gap)

        wood_house = self.repo.get_item_by_code("PL1.4.4.1")
        assert wood_house is not None
        out_wood = synthesize_combined_item_name(
            wood_house,
            wood_house["name"],
            [
                {"name": self.repo.adjs_by_code["DC1.4.4.8"]["name"] + " [tăng 0,4m - 4 lần]", "price": 20_000},
                {"name": self.repo.adjs_by_code["DC1.4.4.9"]["name"] + " [tăng 0,02m - 2 lần]", "price": 10_000},
            ],
        )
        self.assertIn("chiều cao cột cái 4m", out_wood)
        self.assertIn("đường kính cột cái 20cm", out_wood)
        self.assertNotIn("khác với mức quy định", out_wood)

        b40 = self.repo.get_item_by_code("PL3.9.5.1")
        assert b40 is not None
        out_b40 = synthesize_combined_item_name(b40, b40["name"], [self.repo.adjs_by_code["DC3.9.5.2"]])
        self.assertIn("khoảng cách cọc từ 5 đến dưới 6m", out_b40)
        self.assertNotIn("giảm 15%", out_b40)
        self.assertNotIn("<4m", out_b40)

        septic = self.repo.get_item_by_code("PL3.11.1.1")
        assert septic is not None
        out_septic = synthesize_combined_item_name(
            septic,
            septic["name"],
            [self.repo.adjs_by_code["DC3.11.1.11"], self.repo.adjs_by_code["DC3.11.1.3"]],
        )
        self.assertIn("xây bằng táp lô dày 110", out_septic)
        self.assertIn("thể tích >5 m3", out_septic)
        self.assertNotIn("K =", out_septic)
        self.assertNotIn("gạch chỉ 220", out_septic)

    def test_auto_matcher_seven_audit_fixes(self) -> None:
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.0)

        # 1. Section I Land items stay in Section I with price=0 and are never mis-matched to construction
        r_land = matcher.match_item({"ten_tai_san": "Đất ở nông thôn", "dvt": "m2", "khoi_luong": "120"})
        self.assertEqual(r_land.block.section, "I")
        self.assertEqual(r_land.block.code, "")
        self.assertEqual(r_land.block.price, 0.0)
        self.assertEqual(r_land.confidence, 1.0)

        # 2. PL1 Houses routing (1 floor, 2 floors, wooden house)
        r_h1 = matcher.match_item({
            "ten_tai_san": "Nhà ở 1 tầng",
            "quy_cach_kich_thuoc": "Tường xây gạch 220, mái BTCT lợp ngói, nền lát gạch ceramic",
            "dvt": "m2",
            "khoi_luong": "85",
        })
        self.assertEqual(r_h1.block.code, "PL1.4.1")

        r_h2 = matcher.match_item({
            "ten_tai_san": "Nhà ở 2 tầng",
            "quy_cach_kich_thuoc": "Khung BTCT, tường 220, mái bằng",
            "dvt": "m2",
            "khoi_luong": "160",
        })
        self.assertEqual(r_h2.block.code, "PL1.3.1")

        r_go = matcher.match_item({
            "ten_tai_san": "Nhà gỗ 3 gian",
            "quy_cach_kich_thuoc": "Gỗ nhóm III, mái lợp ngói đất nung",
            "dvt": "m2",
            "khoi_luong": "60",
        })
        self.assertEqual(r_go.block.code, "PL1.4.4.2")

        # 3. Mutually exclusive roof adjustments (tôn chống nóng must NOT also trigger tôn)
        r_ga = matcher.match_item({
            "ten_tai_san": "Chuồng gà",
            "quy_cach_kich_thuoc": "Cột thép, khung sườn thép hộp, mái lợp tôn chống nóng, nền láng xi măng",
            "dvt": "m2",
            "khoi_luong": "25",
        })
        self.assertEqual(r_ga.block.code, "PL2.3.5")
        self.assertEqual([a.code for a in r_ga.block.adjustments], ["DC2.3.8.3"])

        # 4. Mái che Fibro XM + Hàng rào B40 spacing + Giếng đào K-factors + Giếng khoan + Bồn Composite + Sân BT
        r_mc = matcher.match_item({
            "ten_tai_san": "Mái che nhóm 1",
            "quy_cach_kich_thuoc": "Cột BTCT, khung gỗ nhóm II-III, lợp tấm Fibro XM",
            "dvt": "m2",
            "khoi_luong": "40",
        })
        self.assertEqual(r_mc.block.code, "PL3.2.1.3")
        self.assertIn("DC3.2.1.3", [a.code for a in r_mc.block.adjustments])

        r_b40 = matcher.match_item({
            "ten_tai_san": "Hàng rào lưới B40",
            "quy_cach_kich_thuoc": "Cọc BTCT, khoảng cách cọc 4,5m",
            "dvt": "m2",
            "khoi_luong": "50",
        })
        self.assertEqual(r_b40.block.code, "PL3.9.5.1")
        self.assertEqual([a.code for a in r_b40.block.adjustments], ["DC3.9.5.1"])

        r_gd = matcher.match_item({
            "ten_tai_san": "Giếng đào xây gạch",
            "quy_cach_kich_thuoc": "Đất cấp 3, sâu 7m",
            "dvt": "m3",
            "khoi_luong": "8",
        })
        self.assertEqual(r_gd.block.code, "PL3.13.1")
        self.assertIn("DC3.13.1.5", [a.code for a in r_gd.block.adjustments])
        self.assertIn("DC3.13.1.9", [a.code for a in r_gd.block.adjustments])

        r_gk = matcher.match_item({
            "ten_tai_san": "Giếng khoan",
            "quy_cach_kich_thuoc": "Đất cấp 2, ống nhựa PVC D60",
            "dvt": "m",
            "khoi_luong": "35",
        })
        self.assertEqual(r_gk.block.code, "PL3.13.2.2")

        r_bon = matcher.match_item({
            "ten_tai_san": "Bồn tự hoại Composite",
            "quy_cach_kich_thuoc": "Loại 1000 lít",
            "dvt": "cái",
            "khoi_luong": "1",
        })
        self.assertEqual(r_bon.block.code, "PL3.11.3.2")
        self.assertEqual([a.code for a in r_bon.block.adjustments], ["PL3.11.3.5"])

        r_san = matcher.match_item({
            "ten_tai_san": "Sân bê tông xi măng",
            "quy_cach_kich_thuoc": "Mác 150, dày 10cm",
            "dvt": "m2",
            "khoi_luong": "60",
            "phep_tinh": "10*6",
        })
        self.assertEqual(r_san.block.code, "PL3.18.2")
        self.assertEqual(r_san.block.qty_expr, "10*6")
        self.assertAlmostEqual(r_san.block.qty, 60.0)

        # 5. PL02 Trees & Aquaculture auto-size matching + composite sub-name extraction
        r_buoi = matcher.match_item({
            "ten_tai_san": "Cây bưởi Phúc Trạch",
            "quy_cach_kich_thuoc": "Đường kính gốc 12cm",
            "dvt": "cây",
            "khoi_luong": "5",
        })
        self.assertEqual(r_buoi.block.code, "PL02.I.2")
        self.assertEqual([a.code for a in r_buoi.block.adjustments], ["QC02.I.2.4"])
        self.assertEqual(r_buoi.block.adjustments[0].item_type, "Quy cách")
        self.assertEqual(r_buoi.block.adjustments[0].price, 4_800_000.0)

        r_oi = matcher.match_item({
            "ten_tai_san": "Cây ổi",
            "quy_cach_kich_thuoc": "ĐK thân 8cm",
            "dvt": "cây",
            "khoi_luong": "3",
        })
        self.assertEqual(r_oi.block.code, "PL02.I.7")
        self.assertEqual(r_oi.block.name, "Cây Ổi")
        self.assertEqual([a.code for a in r_oi.block.adjustments], ["QC02.I.7.3"])

        r_keo = matcher.match_item({
            "ten_tai_san": "Cây keo",
            "quy_cach_kich_thuoc": "Đường kính 5cm",
            "dvt": "cây",
            "khoi_luong": "200",
        })
        self.assertEqual(r_keo.block.code, "PL02.III.1")
        self.assertEqual([a.code for a in r_keo.block.adjustments], ["QC02.III.1.4"])

        r_tom = matcher.match_item({
            "ten_tai_san": "Tôm thẻ chân trắng",
            "quy_cach_kich_thuoc": "Nuôi được 45 ngày",
            "dvt": "m2",
            "khoi_luong": "500",
        })
        self.assertEqual(r_tom.block.code, "PL02.VII.1.1")
        self.assertEqual([a.code for a in r_tom.block.adjustments], ["QC02.VII.1.1.2"])

        # 6. Explicit ma_dieu_chinh codes from AI/JSON input are honored
        r_exp = matcher.match_item({
            "ten_tai_san": "Chuồng trại",
            "ma_muc_chinh": "PL2.3.1",
            "ma_dieu_chinh": ["DC2.3.1.1", "DC2.3.1.2"],
            "khoi_luong": "15",
        })
        self.assertEqual(r_exp.block.code, "PL2.3.1")
        self.assertEqual([a.code for a in r_exp.block.adjustments], ["DC2.3.1.1", "DC2.3.1.2"])

        # 7. Standalone Hỗ trợ di dời (DC3.1.1.25..39) auto-matching
        for name, qc, exp_code, exp_price in [
            ("Tháo lắp điều hòa loại 9000 BTU", "loại 9000 BTU", "DC3.1.1.39", 2_500_000.0),
            ("Tháo lắp điều hòa loại < 9000 BTU", "", "DC3.1.1.38", 2_000_000.0),
            ("Xí bệt", "", "DC3.1.1.27", 2_150_000.0),
            ("Vòi sen, vòi rửa", "", "DC3.1.1.30", 230_000.0),
            ("Gương soi", "", "DC3.1.1.32", 200_000.0),
            ("Bình nóng lạnh", "", "DC3.1.1.31", 2_025_000.0),
            ("Diềm mái che", "", "DC3.2.1.11", 120_000.0),
        ]:
            r_dd = matcher.match_item({"ten_tai_san": name, "quy_cach_kich_thuoc": qc, "dvt": "cái", "khoi_luong": "1"})
            self.assertEqual(r_dd.block.code, exp_code)
            self.assertEqual(r_dd.display_price, exp_price)


class ExportRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.household = {
            "owner_name": "Hộ kiểm thử hồi quy",
            "owner_address": "Huyện Hương Khê, Hà Tĩnh",
            "items": [],
        }
        self.project_info = {"project_name": "Dự án kiểm thử hồi quy"}

    def test_mode_two_exports_sum_each_row(self) -> None:
        self.household["items"] = [
            {
                "stt": "1",
                "name": "Chuồng trại chăn nuôi",
                "section": "II",
                "type": "Mục chính",
                "qty": 10,
                "price": 1_010_000,
                "base_price": 1_010_000,
                "he_so": 1,
                "pricing_mode": 2,
                "amount_vnd": 10_100_000,
                "included_in_total": True,
            },
            {
                "stt": "1.1",
                "name": "- Nếu mái lợp tôn",
                "section": "II",
                "type": "Điều chỉnh",
                "qty": 10,
                "price": 85_000,
                "he_so": 1,
                "amount_vnd": 850_000,
                "included_in_total": True,
            },
        ]
        workbook = load_workbook(create_compensation_excel(self.household, project_info=self.project_info))
        sheet = workbook["Bien_Ban_Ap_Gia"]
        row = next(cell.row for cells in sheet.iter_rows() for cell in cells if cell.value == "Chuồng trại chăn nuôi")
        self.assertEqual(sheet.cell(row, 5).value, 1_010_000)
        self.assertIn(f"G{row}:G{row + 1}", sheet.cell(row - 1, 7).value)
        workbook.close()


class WebViewIntegrationTests(unittest.TestCase):
    def test_webview_inspector_strict_scoping(self) -> None:
        from web_ui.api import WebViewBridge

        bridge = WebViewBridge()
        bridge.new_project({"project_name": "Scoping Test"})
        self.assertEqual(len(bridge.repo.main_catalog), 652)

        bridge.add_catalog_item("PL2.3.1", "20")
        b_chuong = bridge.active_hh.blocks[0]
        insp_chuong = bridge.get_block_inspector(b_chuong.id)
        self.assertEqual(len(insp_chuong["adjustments"]), 22)
        self.assertTrue(all(a["code"].startswith("DC2.3.1.") for a in insp_chuong["adjustments"]))

        bridge.add_catalog_item("PL1.2", "100")
        b_nha = bridge.active_hh.blocks[1]
        insp_nha = bridge.get_block_inspector(b_nha.id)
        self.assertGreater(len(insp_nha["adjustments"]), 30)
        self.assertTrue(all(a["code"].startswith("DC1.2.") for a in insp_nha["adjustments"]))

    def test_direction_two_live_inspector_modes_inline_code_and_validation(self) -> None:
        from web_ui.api import WebViewBridge

        bridge = WebViewBridge()
        bridge.new_project({"project_name": "Inspector Test"})

        # 1. Add Chuồng trại PL2.3.1 directly from catalog
        bridge.add_catalog_item("PL2.3.1", "20")
        self.assertEqual(len(bridge.active_hh.blocks), 1)
        blk = bridge.active_hh.blocks[0]
        self.assertEqual(blk.code, "PL2.3.1")
        self.assertTrue(blk.id.startswith("blk_"))

        # 2. Switch to Merge mode (pricing_mode=1) -> live toggle DC2.3.1.1 (-45.000) modifies main net price & name
        bridge.set_pricing_mode(1)
        dc_dien = bridge.repo.get_adjustment_by_code("DC2.3.1.1")
        assert dc_dien is not None
        bridge.toggle_block_adjustment(blk.id, "DC2.3.1.1", True, 1.0)
        self.assertEqual(blk.net_unit_price, 1_735_000.0 + dc_dien["price"])
        self.assertIn("không có hệ thống điện", blk.name.lower())

        # 3. Undo reverts cleanly
        bridge.undo()
        blk = bridge.active_hh.blocks[0]
        self.assertEqual(blk.net_unit_price, 1_735_000.0)
        self.assertEqual(len(blk.adjustments), 0)

        # 4. Quick switch to Mode 2 -> toggling DC2.3.1.1 keeps main name & base price untouched
        bridge.set_pricing_mode(2)
        self.assertEqual(bridge.project.pricing_mode, 2)
        orig_name = blk.name
        bridge.toggle_block_adjustment(blk.id, "DC2.3.1.1", True, 1.0)
        self.assertEqual(blk.name, orig_name)
        self.assertEqual(blk.net_unit_price, 1_735_000.0)
        self.assertEqual(len(blk.adjustments), 1)
        self.assertEqual(blk.adjustments[0].code, "DC2.3.1.1")

        # 5. Validation detects qty=0 and price=0 blank row
        res_blank = bridge.add_blank_row("II.a")
        state = res_blank["state"]
        issues = state["validation_issues"]
        self.assertGreaterEqual(len(issues), 1)
        self.assertTrue(any(i.get("block_id") == res_blank["block_id"] for i in issues))

        # 6. Inline catalog code apply onto blank row
        blk_zero = bridge.active_hh.blocks[-1]
        bridge.apply_catalog_to_block(blk_zero.id, "PL2.3.11")
        self.assertEqual(blk_zero.code, "PL2.3.11")
        self.assertEqual(blk_zero.base_price, 2_250_000.0)

    def test_scan_web_paste_parses_all_rows_cleanly(self) -> None:
        from web_ui.api import WebViewBridge

        bridge = WebViewBridge()
        bridge.new_project({"project_name": "Scan Test"})
        sample_json = json.dumps({
            "thong_tin_chung": {"chu_ho": "Nguyễn Văn Thịnh", "cccd": "042064003786"},
            "danh_sach_hang_muc": [
                {
                    "stt": "1",
                    "ten_tai_san": "Hàng rào xây gạch tap lo 100",
                    "quy_cach_kich_thuoc": "Không trát 2 mặt VXM mác 50",
                    "dvt": "m2",
                    "so_luong": None,
                    "phep_tinh": "11,4 x 1,1 + 11,8 x 0,95",
                    "ghi_chu": "",
                },
                {
                    "stt": "2",
                    "ten_tai_san": "Móng hàng rào xây đá hộc",
                    "quy_cach_kich_thuoc": "",
                    "dvt": "m3",
                    "so_luong": None,
                    "phep_tinh": "(11,4 + 11,8) x 0,5 x 0,35",
                    "ghi_chu": "",
                },
                {
                    "stt": "3",
                    "ten_tai_san": "Cây mít",
                    "quy_cach_kich_thuoc": "loại ĐK thân > 30cm",
                    "dvt": "cây",
                    "so_luong": 2,
                    "phep_tinh": "",
                    "ghi_chu": "",
                },
                {
                    "stt": "4",
                    "ten_tai_san": "Cây ổi",
                    "quy_cach_kich_thuoc": "ĐK thân 7 cm",
                    "dvt": "cây",
                    "so_luong": 1,
                    "phep_tinh": "",
                    "ghi_chu": "",
                },
            ],
        }, ensure_ascii=False)
        res = bridge.parse_web_paste(sample_json)
        rows = res["rows"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[3]["code"], "PL02.I.7")
        self.assertGreater(rows[3]["price"], 0.0)
        self.assertGreater(rows[3]["amount"], 0.0)

    def test_gemini_two_step_pipeline_k11_gcn_review_and_household_import(self) -> None:
        from core.gemini_client import (
            UsageSummary,
            apply_step2_adjustments,
            build_catalog_prompt_text,
            build_results_from_step1,
            detect_khu_vuc_he_so,
        )
        from web_ui.api import WebViewBridge

        repo = CatalogRepository()
        self.assertEqual(detect_khu_vuc_he_so("Tổ dân phố 17, phường Thành Sen, Hà Tĩnh"), ("Thành Sen", 1.1))
        self.assertEqual(detect_khu_vuc_he_so("Xã Phúc Trạch, Hương Khê, Hà Tĩnh"), ("", 1.0))

        cat_txt = build_catalog_prompt_text(repo)
        self.assertIn("PL1.4.1 |", cat_txt)
        self.assertIn("DC3.1.1.39 |", cat_txt)

        # Cost estimation with cached tokens
        u = UsageSummary()
        u.add({"promptTokenCount": 100_000, "cachedContentTokenCount": 80_000, "candidatesTokenCount": 2_000}, "gemini-2.5-flash", 25500)
        self.assertGreater(u.vnd, 0)

        step1 = {
            "ho_ten": "Nguyễn Văn Thịnh",
            "cccd": "042064003786",
            "dia_chi": "TDP 17, phường Thành Sen, Hà Tĩnh",
            "phuong_xa": "Thành Sen",
            "giay_cn": {
                "co": True,
                "so_gcn": "CH00123",
                "so_thua": "62",
                "so_to": "2",
                "dien_tich_dat_o": 150.0,
                "dien_tich_dat_vuon": 200.0,
                "trang": 2,
            },
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Chuồng trại chăn nuôi cột BTCT, không có hệ thống điện",
                    "dvt": "m2",
                    "cong_thuc": "10*5",
                    "khoi_luong": 40.0,  # deliberate discrepancy (50 != 40) -> triggers needs_review
                    "trang": 3,
                    "ma_qd": "PL2.3.1",
                    "do_tin_cay": 0.92,
                },
                {
                    "muc": "II",
                    "tt": "2",
                    "noi_dung": "Tháo lắp điều hòa 9000 BTU",
                    "dvt": "cái",
                    "khoi_luong": 2.0,
                    "trang": 9,
                    "ma_qd": "DC3.1.1.39",
                    "do_tin_cay": 0.95,
                },
            ],
        }
        general, results = build_results_from_step1(step1, repo, default_he_so_nha=1.0, pricing_mode=1)
        self.assertEqual(general["khu_vuc"], "")
        self.assertEqual(general["he_so_khu_vuc"], 1.0)
        # 2 GCN land rows + 2 construction rows = 4 rows
        self.assertEqual(len(results), 4)
        self.assertEqual(results[0].block.section, "I")
        self.assertEqual(results[0].source_page, 2)
        chuong_res = results[2]
        self.assertEqual(chuong_res.block.code, "PL2.3.1")
        self.assertEqual(chuong_res.block.he_so, 1.0)
        self.assertEqual(chuong_res.source_page, 3)
        self.assertTrue(chuong_res.needs_review)
        self.assertIn("50", chuong_res.review_reason)

        # Step 2: apply valid DC2.3.1.1 (-45,000) and verify out-of-scope DC1.2.1 is rejected
        applied = apply_step2_adjustments(
            results,
            {2: [{"ma_dc": "DC2.3.1.1", "so_lan": 1, "can_cu": "không có điện"}, {"ma_dc": "DC1.2.1", "so_lan": 1}]},
            repo,
            pricing_mode=1,
        )
        self.assertEqual(applied, 1)
        self.assertEqual([a.code for a in chuong_res.block.adjustments], ["DC2.3.1.1"])
        dc2311 = repo.get_adjustment_by_code("DC2.3.1.1")
        assert dc2311 is not None
        self.assertEqual(chuong_res.display_price, 1_735_000.0 + dc2311["price"])

        # Import into WebViewBridge as a new household cleanly
        bridge = WebViewBridge()
        bridge.new_project({"project_name": "Import Test"})
        before_hh = len(bridge.project.households)
        bridge._last_scan_general_info = general
        bridge._last_scan_results = results
        imp = bridge.import_scan_results([0, 1, 2, 3], target_mode="new")
        self.assertEqual(imp["view"], "workspace")
        self.assertEqual(len(bridge.project.households), before_hh + 1)
        self.assertEqual(len(bridge.active_hh.blocks), 4)

    def test_gemini_http_client_retry_fallback_auth_and_cancel(self) -> None:
        import threading
        from unittest.mock import MagicMock
        from core.gemini_client import GeminiApiClient, GeminiCancelledError

        # 1. Mock 404 on primary model -> automatic fallback to next model -> 200 OK
        resp_404 = MagicMock(status_code=404, text='{"error":{"message":"Model not found"}}')
        resp_404.json.return_value = {"error": {"message": "Model not found"}}
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"hang_muc": []}'}]}}],
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 50},
            "modelVersion": "gemini-2.5-flash",
        }
        sess = MagicMock()
        sess.post.side_effect = [resp_404, resp_200]
        client = GeminiApiClient("AIzaTestKey", model="gemini-99-nonexistent", enable_fallback=True, session=sess)
        parsed, usage, used_model = client.call_generate_content({"contents": []})
        self.assertEqual(parsed, {"hang_muc": []})
        self.assertEqual(used_model, "gemini-2.5-flash")
        self.assertEqual(sess.post.call_count, 2)

        # 2. Mock 401 invalid key -> fails immediately without retry
        resp_401 = MagicMock(status_code=401, text='{"error":{"message":"API_KEY_INVALID"}}')
        resp_401.json.return_value = {"error": {"message": "API_KEY_INVALID"}}
        sess2 = MagicMock()
        sess2.post.return_value = resp_401
        client2 = GeminiApiClient("bad-key", model="gemini-2.5-flash", session=sess2)
        with self.assertRaises(RuntimeError):
            client2.call_generate_content({"contents": []})
        self.assertEqual(sess2.post.call_count, 1)

        # 3. Cooperative cancel before request raises GeminiCancelledError
        ev = threading.Event()
        ev.set()
        with self.assertRaises(GeminiCancelledError):
            client2.call_generate_content({"contents": []}, cancel_event=ev)

    def test_deprecated_model_auto_upgrade_and_503_fallback(self) -> None:
        from unittest.mock import MagicMock, patch
        from core.gemini_client import FALLBACK_MODELS, GeminiApiClient

        self.assertFalse(any(m.startswith("gemini-2.5") for m in FALLBACK_MODELS))
        self.assertNotIn("gemini-flash-lite-latest", FALLBACK_MODELS)
        self.assertIn("gemini-3.1-flash-lite-preview", FALLBACK_MODELS)

        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
            "usageMetadata": {},
            "modelVersion": "gemini-3.5-flash-lite",
        }
        sess = MagicMock()
        sess.post.return_value = resp_200
        client = GeminiApiClient("AIzaTestKey", model="gemini-2.5-flash-lite", session=sess)
        self.assertEqual(client.model, "gemini-3.5-flash-lite")
        _, _, used_model = client.call_generate_content({"contents": []})
        self.assertEqual(used_model, "gemini-3.5-flash-lite")
        self.assertIn("models/gemini-3.5-flash-lite:generateContent", sess.post.call_args.args[0])

        # Immediate failover on 503: 1st 503 switches straight to next distinct model
        resp_503 = MagicMock(status_code=503, text='{"error":{"message":"Overloaded"}}')
        resp_503.json.return_value = {"error": {"message": "Overloaded"}}
        sess2 = MagicMock()
        sess2.post.side_effect = [resp_503, resp_200]
        client2 = GeminiApiClient("AIzaTestKey", model="gemini-3.1-flash-lite-preview", enable_fallback=True, session=sess2)
        with patch.object(client2, "_sleep_cancelable"):
            _, _, used_model2 = client2.call_generate_content({"contents": []})
        self.assertEqual(used_model2, "gemini-3.5-flash-lite")
        self.assertEqual(sess2.post.call_count, 2)
        self.assertIn("models/gemini-3.5-flash-lite:generateContent", sess2.post.call_args_list[1].args[0])

        # Full-round 503 sweep triggers increasing backoff across rounds (not stuck at 5s)
        sess3 = MagicMock()
        sess3.post.side_effect = [resp_503] * 6 + [resp_200]
        client3 = GeminiApiClient("AIzaTestKey", model="gemini-3.5-flash-lite", enable_fallback=True, session=sess3)
        sleeps: list[float] = []
        with patch.object(client3, "_sleep_cancelable", side_effect=lambda s, _ev=None: sleeps.append(s)):
            client3.call_generate_content({"contents": []})
        # Round 1 end sleep (~5.5-6.5s), Round 2 end sleep (~10.5-11.5s)
        self.assertEqual(len(sleeps), 6)
        self.assertGreaterEqual(sleeps[2], 5.0)
        self.assertGreater(sleeps[5], sleeps[2])


class UserConfigMigrationTests(unittest.TestCase):
    def test_legacy_settings_are_read_and_saved_to_user_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            user_cfg = root / "user_config.json"
            legacy_cfg = root / "legacy_config.json"
            legacy_cfg.write_text(json.dumps({"pdf_render_dpi": 200}), encoding="utf-8")

            with (
                patch.object(config_manager, "CONFIG_FILE", user_cfg),
                patch.object(config_manager, "LEGACY_CONFIG_FILE", legacy_cfg),
            ):
                loaded = config_manager.load_user_config()
                self.assertEqual(loaded["pdf_render_dpi"], 200)
                loaded["pdf_render_dpi"] = 180
                config_manager.save_user_config(loaded)
                self.assertTrue(user_cfg.exists())
                self.assertEqual(json.loads(user_cfg.read_text(encoding="utf-8"))["pdf_render_dpi"], 180)


class ScanOptimizationAndTreeNameTests(unittest.TestCase):
    def test_pl02_tree_names_preserve_exact_species_and_other_names(self) -> None:
        from core.auto_matcher import AutoPricingMatcher
        from data.catalog_repo import CatalogRepository

        repo = CatalogRepository()
        matcher = AutoPricingMatcher(repo, default_he_so_nha=1.0, pricing_mode=1)

        r_khe = matcher.match_item({
            "muc": "III",
            "stt": "15",
            "ten_tai_san": "Cây khế: Kích thước cây: ĐK thân > 20cm",
            "dvt": "cây",
            "khoi_luong": 1,
            "ma_muc_chinh": "PL02.I.7",
        })
        self.assertEqual(r_khe.block.code, "PL02.I.7")
        self.assertEqual(r_khe.block.name, "Cây Khế")

        r_nhan = matcher.match_item({
            "muc": "III",
            "stt": "18",
            "ten_tai_san": "Cây nhãn: Loại mới trồng đến ĐK thân <= 3cm",
            "dvt": "cây",
            "khoi_luong": 4,
            "ma_muc_chinh": "PL02.I.4",
        })
        self.assertEqual(r_nhan.block.code, "PL02.I.4")
        self.assertEqual(r_nhan.block.name, "Cây Nhãn")

        r_trung_ga = matcher.match_item({
            "muc": "III",
            "stt": "17",
            "ten_tai_san": "Cây lòng đỏ trứng gà: Loại mới trồng đến ĐK thân <= 3cm",
            "dvt": "cây",
            "khoi_luong": 1,
            "ma_muc_chinh": "PL02.I.7",
        })
        self.assertEqual(r_trung_ga.block.code, "PL02.I.7")
        self.assertEqual(r_trung_ga.block.name, "Cây lòng đỏ trứng gà")

    def test_thinking_config_and_batch_merge(self) -> None:
        from core.gemini_client import GeminiApiClient, SCHEMA_STEP1, _thinking_config_for_model

        self.assertNotIn("vi_tri_y", SCHEMA_STEP1["properties"]["hang_muc"]["items"]["properties"])
        self.assertEqual(_thinking_config_for_model("gemini-3-flash-preview", "LOW"), {"thinkingLevel": "LOW"})
        self.assertEqual(_thinking_config_for_model("gemini-2.5-flash", "LOW"), {"thinkingBudget": 512})
        self.assertEqual(_thinking_config_for_model("gemini-2.5-flash", "MINIMAL"), {"thinkingBudget": 0})
        self.assertIsNone(_thinking_config_for_model("gemini-2.0-flash", "LOW"))

        client = GeminiApiClient("AIzaTestKey")
        merged = client._merge_step1_batches([
            (1, 4, False, {"ho_ten": "Nguyễn Văn A", "hang_muc": [
                {"muc": "II", "tt": "1", "noi_dung": "Nhà", "trang": 2, "ma_qd": "PL1.4.1"},
                {"muc": "II", "tt": "10", "noi_dung": "Sân bê tông", "trang": 4, "ma_qd": "PL3.2.1", "khoi_luong": None},
            ]}),
            (5, 8, True, {"hang_muc": [
                {"muc": "II", "tt": "10", "noi_dung": "Sân bê tông", "trang": 1, "cong_thuc": "4*6", "khoi_luong": 24.0, "ma_qd": "PL3.2.1"},
                {"muc": "III", "tt": "11", "noi_dung": "Cây khế", "trang": 3, "ma_qd": "PL02.I.7"},
            ]}),
        ])
        self.assertEqual(merged["ho_ten"], "Nguyễn Văn A")
        self.assertEqual(len(merged["hang_muc"]), 3)
        self.assertEqual(merged["hang_muc"][0]["trang"], 2)
        self.assertEqual(merged["hang_muc"][1]["khoi_luong"], 24.0)
        self.assertEqual(merged["hang_muc"][2]["trang"], 6)

    def test_pl02_groups_within_same_stt_but_keeps_distinct_stts_separate(self) -> None:
        from core.gemini_client import build_results_from_step1
        from data.catalog_repo import CatalogRepository

        repo = CatalogRepository()
        step1_data = {
            "hang_muc": [
                {"muc": "III", "tt": "1", "noi_dung": "Cây chuối: Loại mới trồng", "dvt": "cây", "khoi_luong": 2, "trang": 1, "ma_qd": "PL02.I.10"},
                {"muc": "III", "tt": "1", "noi_dung": "Cây chuối: Loại có buồng", "dvt": "cây", "khoi_luong": 5, "trang": 1, "ma_qd": "PL02.I.10"},
                {"muc": "III", "tt": "2", "noi_dung": "Cây chuối: Loại mới trồng", "dvt": "cây", "khoi_luong": 5, "trang": 1, "ma_qd": "PL02.I.10"},
                {"muc": "III", "tt": "2", "noi_dung": "Cây chuối: Loại có quả", "dvt": "cây", "khoi_luong": 5, "trang": 1, "ma_qd": "PL02.I.10"},
            ]
        }
        _, results = build_results_from_step1(step1_data, repo)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].block.stt, "1")
        self.assertEqual(len(results[0].block.adjustments), 2)
        self.assertEqual(results[0].block.qty, 7.0)
        self.assertEqual(results[1].block.stt, "2")
        self.assertEqual(len(results[1].block.adjustments), 2)
        self.assertEqual(results[1].block.qty, 10.0)


if __name__ == "__main__":
    unittest.main()
