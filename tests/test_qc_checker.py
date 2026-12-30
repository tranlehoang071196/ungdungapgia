"""Unit tests for Project QC Checker (core/qc_checker.py + WebViewBridge endpoints + serialization)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
APP_DIR = ROOT_DIR / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.models import AdjustmentItem, Household, MainItemBlock, ProjectData  # noqa: E402
from core.qc_checker import run_project_qc, summarize_project_qc  # noqa: E402
from core.serializers import load_project_from_file, project_from_dict, save_project_to_file  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


class TestProjectQcChecker(unittest.TestCase):
    def _make_clean_project(self) -> ProjectData:
        hh = Household(
            owner_name="Nguyễn Văn A",
            owner_cccd="042085001234",
            owner_address="Thôn 1, xã Thạch Lạc, huyện Thạch Hà",
            default_house_coefficient=1.1,
            blocks=[
                MainItemBlock(
                    name="Nhà 1 tầng mái bằng BTCT",
                    code="PL1.2",
                    unit="m2",
                    qty=50.0,
                    qty_expr="10 x 5",
                    price=6_000_000,
                    section="II.a",
                    he_so=1.1,
                    adjustments=[
                        AdjustmentItem(
                            name="Không có hệ thống cấp nước",
                            code="DC1.2.1",
                            unit="m2",
                            qty=50.0,
                            price=-160_000,
                            he_so=1.1,
                            item_type="Điều chỉnh",
                        )
                    ],
                )
            ],
        )
        return ProjectData(
            ten_du_an="Dự án nâng cấp QL1A",
            he_so_nha_mac_dinh=1.1,
            households=[hh],
            active_household_id=hh.id,
        )

    def test_clean_project_has_zero_issues(self):
        proj = self._make_clean_project()
        report = run_project_qc(proj)
        self.assertEqual(report["active_error_count"], 0)
        self.assertEqual(report["active_warning_count"], 0)
        self.assertEqual(report["total_active"], 0)
        self.assertEqual(report["households_checked"], 1)

    def test_detects_admin_and_duplicate_issues(self):
        hh1 = Household(
            owner_name="Trần Văn B",
            owner_cccd="042090 001111",
            owner_address="Tỉnh Hà Tĩnh",
            blocks=[MainItemBlock(name="Nhà cấp 4", code="PL1.1", unit="m2", qty=20, price=3_000_000, he_so=1.1)],
        )
        hh2 = Household(
            owner_name="Trần Văn B",
            owner_cccd="042090001111",
            owner_address="Thôn 2, Cẩm Xuyên",
            blocks=[],
        )
        hh3 = Household(owner_name="", owner_address="Thôn 3", blocks=[])
        proj = ProjectData(he_so_nha_mac_dinh=1.1, households=[hh1, hh2, hh3], active_household_id=hh1.id)

        report = run_project_qc(proj)
        rule_ids = {it["rule_id"] for it in report["issues"]}
        self.assertIn("DUPLICATE_CCCD", rule_ids)
        self.assertIn("DUPLICATE_OWNER_NAME", rule_ids)
        self.assertIn("MISSING_ADDRESS", rule_ids)
        self.assertIn("EMPTY_HOUSEHOLD", rule_ids)
        self.assertIn("MISSING_OWNER_NAME", rule_ids)
        self.assertGreaterEqual(report["active_error_count"], 3)

    def test_detects_pricing_and_business_rule_issues(self):
        hh = Household(
            owner_name="Lê Thị C",
            owner_address="Thôn 4, Kỳ Anh",
            default_house_coefficient=1.1,
            blocks=[
                MainItemBlock(
                    name="Nhà tự nhập ngoài danh mục",
                    code="",
                    unit="m2",
                    qty=0.0,
                    qty_expr="5 + (",
                    price=0.0,
                    section="II.a",
                    he_so=1.15,  # mismatch with project 1.1
                    adjustments=[
                        AdjustmentItem(
                            name="Điều chỉnh mái",
                            code="DC1.1.1",
                            unit="m2",
                            qty=12.0,
                            price=-100_000,
                            he_so=1.15,
                            item_type="Điều chỉnh",
                        )
                    ],
                ),
                MainItemBlock(
                    name="Nhà 2 tầng",
                    code="PL1.5",
                    unit="m2",
                    qty=40.0,
                    price=7_000_000,
                    section="II.a",
                    he_so=1.1,
                    adjustments=[
                        AdjustmentItem(
                            name="Điều chỉnh cấp điện",
                            code="DC1.5.2",
                            unit="m2",
                            qty=25.0,  # mismatch with main qty 40.0
                            price=-150_000,
                            he_so=1.1,
                            item_type="Điều chỉnh",
                        )
                    ],
                ),
            ],
        )
        proj = ProjectData(he_so_nha_mac_dinh=1.1, households=[hh], active_household_id=hh.id)
        report = run_project_qc(proj)
        rule_ids = {it["rule_id"] for it in report["issues"]}
        self.assertIn("EXPR_INVALID_QTY", rule_ids)
        self.assertIn("QTY_INVALID", rule_ids)
        self.assertIn("PRICE_ZERO", rule_ids)
        self.assertIn("MISSING_CATALOG_CODE", rule_ids)
        self.assertIn("COEFF_MISMATCH_PROJECT", rule_ids)
        self.assertIn("ADJ_QTY_MISMATCH", rule_ids)

    def test_composite_tree_parent_not_flagged_for_zero_price_or_qty(self):
        hh = Household(
            owner_name="Phạm Văn D",
            owner_address="Thôn 5, Hương Sơn",
            blocks=[
                MainItemBlock(
                    name="Cây keo",
                    code="PL02.1",
                    unit="cây",
                    qty=0.0,
                    price=0.0,
                    section="III.a",
                    he_so=1.0,
                    adjustments=[
                        AdjustmentItem(
                            name="Đường kính gốc 5-10cm",
                            code="PL02.1.1",
                            unit="cây",
                            qty=15.0,
                            price=45_000,
                            he_so=1.0,
                            item_type="Quy cách",
                        )
                    ],
                )
            ],
        )
        proj = ProjectData(he_so_nha_mac_dinh=1.1, households=[hh], active_household_id=hh.id)
        report = run_project_qc(proj)
        self.assertEqual(report["active_error_count"], 0)
        self.assertEqual(report["active_warning_count"], 0)

    def test_dismiss_and_persistence_roundtrip(self):
        proj = self._make_clean_project()
        proj.households[0].blocks[0].he_so = 1.0  # triggers COEFF_MISMATCH_PROJECT
        before = run_project_qc(proj)
        self.assertEqual(before["active_warning_count"], 1)
        key = before["issues"][0]["issue_key"]
        proj.qc_dismissed_keys.append(key)

        after = run_project_qc(proj)
        self.assertEqual(after["active_warning_count"], 0)
        self.assertEqual(after["dismissed_count"], 1)

        with tempfile.TemporaryDirectory() as tmpdir:
            fpath = Path(tmpdir) / "test_qc.gpmb"
            save_project_to_file(proj, fpath)
            loaded = load_project_from_file(fpath)
            self.assertEqual(loaded.qc_dismissed_keys, [key])
            self.assertEqual(summarize_project_qc(loaded)["active_warning_count"], 0)

        # Backward compatibility: legacy dict without qc_dismissed_keys
        legacy = project_from_dict({"ten_du_an": "Legacy", "households": []})
        self.assertEqual(legacy.qc_dismissed_keys, [])

    def test_webview_bridge_qc_endpoints_and_state(self):
        bridge = WebViewBridge()
        bridge.new_project({"ten_du_an": "Dự án Test QC", "he_so_nha_mac_dinh": 1.1})
        bridge.add_blank_row("II.a")

        st = bridge.get_initial_state()
        self.assertIn("qc_summary", st)
        self.assertGreater(st["qc_summary"]["active_error_count"], 0)

        report = bridge.run_project_qc()
        self.assertGreater(len(report["issues"]), 0)
        first_key = report["issues"][0]["issue_key"]

        res = bridge.set_qc_issue_dismissed(first_key, True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["qc"]["dismissed_count"], 1)
        self.assertTrue(bridge.is_dirty)

        res2 = bridge.clear_qc_dismissed()
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["qc"]["dismissed_count"], 0)

    def test_bulk_switch_section_and_bulk_delete_single_undo(self):
        bridge = WebViewBridge()
        bridge.new_project({"ten_du_an": "Dự án Bulk Test", "he_so_nha_mac_dinh": 1.1})
        b1 = bridge.add_blank_row("II.a")["block_id"]
        b2 = bridge.add_blank_row("II.a")["block_id"]
        b3 = bridge.add_blank_row("II.a")["block_id"]
        bridge.add_ngoai_moc_section("II", 70, "Ngoài mốc 70%")

        bridge.bulk_switch_block_section([b1, b2], "II.b")
        secs = {b.id: b.section for b in bridge.active_hh.blocks}
        self.assertEqual(secs[b1], "II.b")
        self.assertEqual(secs[b2], "II.b")
        self.assertEqual(secs[b3], "II.a")

        # Single undo restores both blocks back to II.a
        bridge.undo()
        secs_after_undo = {b.id: b.section for b in bridge.active_hh.blocks}
        self.assertEqual(secs_after_undo[b1], "II.a")
        self.assertEqual(secs_after_undo[b2], "II.a")

        # Bulk delete removes 2 blocks in 1 undo step
        bridge.bulk_delete_blocks([b1, b2])
        self.assertEqual(len(bridge.active_hh.blocks), 1)
        bridge.undo()
        self.assertEqual(len(bridge.active_hh.blocks), 3)

    def test_tran_ton_van_go_khung_thep_never_matches_door(self):
        from core.auto_matcher import AutoPricingMatcher
        from data.catalog_repo import CatalogRepository

        repo = CatalogRepository(str(APP_DIR / "data" / "don_gia_2026.json"))
        matcher = AutoPricingMatcher(repo, default_he_so_nha=1.15)
        res = matcher.match_item({
            "ten_tai_san": "Trần Tôn vân gỗ khung thép",
            "quy_cach_kich_thuoc": "(5,9 x 8,9) - (3,1 x 2,7)",
            "dvt": "m2",
            "khoi_luong": 44.14,
            "ma_qd": "PL4.14",
        })
        self.assertEqual(res.block.code, "PL4.4.14")
        self.assertEqual(res.block.price, 175_000.0)

        res_pu = matcher.match_item({
            "ten_tai_san": "Trần tôn vân gỗ 3 lớp PU khung thép",
            "dvt": "m2",
            "khoi_luong": 20.0,
        })
        self.assertEqual(res_pu.block.code, "PL4.4.15")

    def test_banana_sinh_truong_ptos_matches_qc02_i_10_2(self):
        from core.auto_matcher import AutoPricingMatcher
        from data.catalog_repo import CatalogRepository

        repo = CatalogRepository(str(APP_DIR / "data" / "don_gia_2026.json"))
        matcher = AutoPricingMatcher(repo, default_he_so_nha=1.15)
        res = matcher.match_item({
            "ten_tai_san": "Cây chuối",
            "quy_cach_kich_thuoc": "Loại sinh trưởng PTOS",
            "dvt": "cây",
            "khoi_luong": 84,
            "ma_qd": "PL02.I.10",
        })
        self.assertEqual(res.block.code, "PL02.I.10")
        self.assertEqual(len(res.block.adjustments), 1)
        self.assertEqual(res.block.adjustments[0].code, "QC02.I.10.2")
        self.assertEqual(res.block.adjustments[0].price, 50_000.0)

    def test_pl02_sub_stts_2a_2b_2c_merge_into_single_parent_row(self):
        from core.auto_matcher import AutoPricingMatcher
        from data.catalog_repo import CatalogRepository

        repo = CatalogRepository(str(APP_DIR / "data" / "don_gia_2026.json"))
        matcher = AutoPricingMatcher(repo, default_he_so_nha=1.15)
        results = matcher.match_all_items([
            {"stt": "2a", "ten_tai_san": "Cây chuối", "quy_cach_kich_thuoc": "Loại mới trồng", "dvt": "cây", "khoi_luong": 38, "ma_qd": "PL02.I.10"},
            {"stt": "2b", "ten_tai_san": "Cây chuối", "quy_cach_kich_thuoc": "Loại sinh trưởng PTOS", "dvt": "cây", "khoi_luong": 84, "ma_qd": "PL02.I.10"},
            {"stt": "2c", "ten_tai_san": "Cây chuối", "quy_cach_kich_thuoc": "Loại có quả", "dvt": "cây", "khoi_luong": 5, "ma_qd": "PL02.I.10"},
        ])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].block.stt, "2")
        self.assertEqual(results[0].display_stt, "2")
        self.assertEqual([a.code for a in results[0].block.adjustments], ["QC02.I.10.1", "QC02.I.10.2", "QC02.I.10.4"])
        self.assertEqual([a.qty for a in results[0].block.adjustments], [38.0, 84.0, 5.0])

    def test_detects_unit_and_expression_contradictions(self):
        hh = Household(
            owner_name="Lương Thị Thùy An",
            owner_address="TDP Trường Yên, P. Vũng Áng",
            default_house_coefficient=1.15,
            blocks=[
                # 1. md with decimal multiplication (like Sheet 19 D47: (7*1.5)+(24*1))
                MainItemBlock(
                    name="Hàng rào bằng tre, nứa, gỗ tạp",
                    code="PL3.1",
                    unit="md",
                    qty=34.5,
                    qty_expr="(7*1.5)+(24*1)",
                    price=10_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # 2. Integer-count unit with decimal qty
                MainItemBlock(
                    name="Ban thờ xây loại lớn",
                    code="PL4.1",
                    unit="Cái",
                    qty=1.04,
                    qty_expr="0.8*1.3",
                    price=2_200_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # 3. m3 with only 2 factors (missing height/thickness)
                MainItemBlock(
                    name="Tủ, sập BTCT",
                    code="PL4.2",
                    unit="m3",
                    qty=4.485,
                    qty_expr="2.3*1.95",
                    price=795_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # 4. m2 with 3 decimal factors (suspect m3 formula)
                MainItemBlock(
                    name="Nền BT gạch vỡ",
                    code="PL4.3",
                    unit="m2",
                    qty=2.652,
                    qty_expr="5.2*3.4*0.15",
                    price=150_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # 5. Stored qty disagrees with qty_expr
                MainItemBlock(
                    name="Mái che tôn",
                    code="PL4.4",
                    unit="m2XD",
                    qty=20.0,
                    qty_expr="5*5",
                    price=480_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # 6. Deduction adjustment with positive unit price
                MainItemBlock(
                    name="Thân hàng rào gạch đặc",
                    code="PL3.2",
                    unit="m2",
                    qty=10.0,
                    qty_expr="5*2",
                    price=490_000,
                    section="II.a",
                    he_so=1.15,
                    adjustments=[
                        AdjustmentItem(
                            name="Nếu không trát 1 mặt",
                            code="DC3.2.1",
                            unit="m2",
                            qty=10.0,
                            qty_expr="5*2",
                            price=60_000,  # forgot minus sign!
                            he_so=1.15,
                            item_type="Điều chỉnh",
                        )
                    ],
                ),
            ],
        )
        proj = ProjectData(he_so_nha_mac_dinh=1.15, households=[hh], active_household_id=hh.id)
        report = run_project_qc(proj)
        rule_ids = {it["rule_id"] for it in report["issues"]}
        self.assertIn("UNIT_MD_MULT_DECIMAL", rule_ids)
        self.assertIn("UNIT_COUNT_DECIMAL_QTY", rule_ids)
        self.assertIn("UNIT_M3_UNDER_DIM", rule_ids)
        self.assertIn("UNIT_M2_OVER_DIM", rule_ids)
        self.assertIn("EXPR_QTY_MISMATCH", rule_ids)
        self.assertIn("ADJ_SIGN_MISMATCH", rule_ids)

    def test_valid_unit_expressions_produce_zero_false_positives(self):
        hh = Household(
            owner_name="Nguyễn Văn Chuẩn",
            owner_address="Thôn 1, P. Vũng Áng",
            default_house_coefficient=1.15,
            blocks=[
                # md with addition only -> valid
                MainItemBlock(
                    name="Hàng rào dây thép gai",
                    code="PL3.3",
                    unit="md",
                    qty=24.0,
                    qty_expr="9+15",
                    price=35_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # m3 with 3 dimensions -> valid
                MainItemBlock(
                    name="Móng hàng rào đá hộc",
                    code="PL3.4",
                    unit="m3",
                    qty=1.32,
                    qty_expr="11*0.4*0.3",
                    price=1_475_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # m3 cylinder with pi -> valid
                MainItemBlock(
                    name="Giếng đào",
                    code="PL4.5",
                    unit="m3",
                    qty=8.0384,
                    qty_expr="3.14*0.8^2*4",
                    price=520_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # m2 with 2 decimals * integer count -> valid (3 windows)
                MainItemBlock(
                    name="Song cửa gỗ dổi",
                    code="PL4.6",
                    unit="m2",
                    qty=2.97,
                    qty_expr="(0.9*1.1)*3",
                    price=657_000,
                    section="II.a",
                    he_so=1.15,
                ),
                # Bidirectional height adjustment with positive price -> valid
                MainItemBlock(
                    name="Nhà 1 tầng",
                    code="PL1.2",
                    unit="m2XD",
                    qty=49.5,
                    qty_expr="11*4.5",
                    price=6_675_000,
                    section="II.a",
                    he_so=1.15,
                    adjustments=[
                        AdjustmentItem(
                            name="Khi chiều cao nhà khác quy định, tăng hoặc giảm 0,1m điều chỉnh 25.000đ",
                            code="DC1.2.1",
                            unit="m2XD",
                            qty=49.5,
                            qty_expr="11*4.5",
                            price=50_000,
                            he_so=1.15,
                            item_type="Điều chỉnh",
                        )
                    ],
                ),
            ],
        )
        proj = ProjectData(he_so_nha_mac_dinh=1.15, households=[hh], active_household_id=hh.id)
        report = run_project_qc(proj)
        self.assertEqual(report["active_error_count"], 0)
        self.assertEqual(report["active_warning_count"], 0)


if __name__ == "__main__":
    unittest.main()
