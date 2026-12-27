"""Regression tests verifying all P0/P1/P2 audit fixes and Word export removal."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from openpyxl import load_workbook  # noqa: E402

from core.auto_matcher import AutoPricingMatcher, synthesize_combined_item_name  # noqa: E402
from core.gemini_client import GeminiApiClient  # noqa: E402
from core.models import AdjustmentItem, Household, MainItemBlock, ProjectData  # noqa: E402
from data.catalog_repo import CatalogRepository  # noqa: E402
from persistence import config_manager  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


class AuditRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(APP_DIR / "data" / "don_gia_2026.json")

    def setUp(self) -> None:
        self.bridge = WebViewBridge()

    def test_word_export_is_completely_removed(self) -> None:
        self.assertFalse((APP_DIR / "export" / "export_word.py").exists())
        self.assertFalse(hasattr(self.bridge, "export_word_single"))
        html = (APP_DIR / "web_ui" / "static" / "index.html").read_text(encoding="utf-8")
        js = (APP_DIR / "web_ui" / "static" / "app.js").read_text(encoding="utf-8")
        reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("exportSingleWord", html)
        self.assertNotIn("exportSingleWord", js)
        self.assertNotIn("python-docx", reqs)

    def test_p0_1_ngoai_moc_preserves_base_he_so_and_syncs_adjustments(self) -> None:
        self.bridge.new_project({"ten_du_an": "Test K1.1", "he_so_nha_mac_dinh": 1.1, "pricing_mode": 2})
        added = self.bridge.add_catalog_item("PL1.4.1", "50")
        blk_id = added["block_id"]
        first_adj_code = self.repo.adjs_by_item_code["PL1.4.1"][0]["code"]
        self.bridge.toggle_block_adjustment(blk_id, first_adj_code, True, 1.0)
        self.bridge.add_ngoai_moc_section("II", 70.0, "Ngoài mốc 70%")

        self.bridge.switch_block_section(blk_id, "II.b")
        blk = self.bridge._find_block(blk_id)
        self.assertIsNotNone(blk)
        self.assertAlmostEqual(blk.base_he_so, 1.1, places=6)
        self.assertAlmostEqual(blk.he_so, 0.77, places=6)
        self.assertAlmostEqual(blk.adjustments[0].he_so, 0.77, places=6)

        # Updating section rate to 50% must recompute 1.1 * 0.5 = 0.55 for block & adjustments
        self.bridge.edit_ngoai_moc_section("II.b", 50.0, "Ngoài mốc 50%")
        self.assertAlmostEqual(blk.he_so, 0.55, places=6)
        self.assertAlmostEqual(blk.adjustments[0].he_so, 0.55, places=6)

    def test_p0_2_mode_two_web_paste_does_not_double_count_adjustments(self) -> None:
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.0, pricing_mode=2)
        res = matcher.match_item(
            {
                "ten_tai_san": "Chuồng trại chăn nuôi",
                "quy_cach_kich_thuoc": "Cột gạch, không lợp mái",
                "dvt": "m2",
                "so_luong": 10,
                "code": "PL2.3.1",
            }
        )
        self.assertIsNotNone(res.block)
        self.assertAlmostEqual(res.display_line_amount, res.block.direct_amount, places=2)
        self.assertAlmostEqual(res.display_amount, res.block.amount, places=2)

    def test_p0_3_duplicate_household_does_not_crash(self) -> None:
        st = self.bridge.new_project({"ten_du_an": "Test Clone", "he_so_nha_mac_dinh": 1.1, "pricing_mode": 1})
        hh_id = st["active_household"]["id"]
        self.bridge.add_catalog_item("PL1.4.1", "20")
        st2 = self.bridge.duplicate_household(hh_id)
        self.assertEqual(len(st2["households"]), 2)
        self.assertIn("(Bản sao)", st2["active_household"]["owner_name"])

    def test_p0_5_no_raw_gemini_api_key_in_state_and_esc_quotes(self) -> None:
        st = self.bridge.get_initial_state()
        self.assertNotIn("gemini_api_key", st["gemini_config"])
        js = (APP_DIR / "web_ui" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("&#39;", js)

    def test_p1_1_and_excel_mode1_same_and_diff_qty_plus_multisheet(self) -> None:
        self.bridge.new_project({"ten_du_an": "Dự án Audit Excel", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        custom_cite = "- Căn cứ Quyết định ĐẶC BIỆT 999/2026/QĐ-UBND;"
        self.bridge.update_project_settings({"can_cu_phap_ly": [custom_cite]})

        added = self.bridge.add_catalog_item("PL2.3.1", "10")
        blk_id = added["block_id"]
        self.bridge.toggle_block_adjustment(blk_id, "DC2.3.1.1", True, 1.0)
        self.bridge.toggle_block_adjustment(blk_id, "DC2.3.1.2", True, 1.0)
        # Make 2nd adjustment have different quantity (4 m2 vs 10 m2)
        blk = self.bridge._find_block(blk_id)
        blk.adjustments[1].qty = 4.0
        blk.adjustments[1].qty_expr = "4"

        # Clone a 2nd household for multi-sheet test
        hh1_id = self.bridge.active_hh.id
        self.bridge.duplicate_household(hh1_id)

        with tempfile.TemporaryDirectory() as tmp:
            single_path = Path(tmp) / "single.xlsx"
            res1 = self.bridge.export_excel_single(str(single_path))
            self.assertFalse(res1.get("cancelled"))
            self.assertNotIn("error", res1)

            wb = load_workbook(single_path)
            ws = wb["Bien_Ban_Ap_Gia"]
            self.assertIn(custom_cite, str(ws["A8"].value))
            # Find main row
            main_row = next(
                r for r in range(1, ws.max_row + 1)
                if "Chuồng trại" in str(ws.cell(r, 2).value or "")
            )
            # Mode 1 main row E must reference ONLY the same-qty merged adj (main_row + 1), NOT diff-qty (main_row + 2)
            e_formula = str(ws.cell(main_row, 5).value)
            self.assertIn(f"+E{main_row + 1}", e_formula)
            self.assertNotIn(f"+E{main_row + 2}", e_formula)
            # Section II subtotal must include main_row AND diff-qty row (main_row + 2), excluding merged (main_row + 1)
            sec_formula = str(ws.cell(main_row - 1, 7).value)
            self.assertIn(f"G{main_row}", sec_formula)
            self.assertIn(f"G{main_row + 2}", sec_formula)
            self.assertNotIn(f"G{main_row + 1}", sec_formula)
            wb.close()

            multi_path = Path(tmp) / "project.xlsx"
            res2 = self.bridge.export_excel_project(str(multi_path))
            self.assertFalse(res2.get("cancelled"))
            wb2 = load_workbook(multi_path)
            self.assertIn("TONG_HOP", wb2.sheetnames)
            self.assertEqual(len(wb2.sheetnames), 3)
            ws_sum = wb2["TONG_HOP"]
            self.assertTrue(str(ws_sum["F8"].value).startswith("='1."))
            self.assertTrue(str(ws_sum["F9"].value).startswith("='2."))
            wb2.close()

    def test_p1_3_semantic_name_synthesis_four_real_catalog_cases(self) -> None:
        # 1. Tắc môn (no duplicated 'thủy tinh màu')
        item1 = self.repo.get_item_by_code("PL5.2.3.1.1")
        adj1 = self.repo.adjs_by_code["DC5.2.3.1"]
        name1 = synthesize_combined_item_name(item1, item1["name"], [adj1])
        self.assertEqual(name1.lower().count("thủy tinh màu"), 1)

        # 2. Khuôn cửa gỗ nhóm IV-V (clean wood substitution, no raw sentence)
        item2 = self.repo.get_item_by_code("PL4.1.1.1.1")
        adj2 = self.repo.adjs_by_code["DC4.1.1.1.3"]
        name2 = synthesize_combined_item_name(item2, item2["name"], [adj2])
        self.assertIn("gỗ nhóm IV-V", name2)
        self.assertNotIn("lấy giá tương ứng", name2.lower())

        # 3. Nhà khung thép hộp (no leftover 'IV,6' or 'hoặc bằng tôn')
        item3 = self.repo.get_item_by_code("PL2.1.4")
        adj3 = self.repo.adjs_by_code["DC2.1.4.27"]
        name3 = synthesize_combined_item_name(item3, item3["name"], [adj3])
        self.assertNotIn("IV,6", name3)
        self.assertNotIn("hoặc bằng tôn", name3.lower())

        # 4. Kính 5 ly replaced cleanly by kính an toàn 6,38 mm
        item4 = self.repo.get_item_by_code("PL4.1.11.1")
        adj4 = self.repo.adjs_by_code["DC4.1.11.1.1"]
        name4 = synthesize_combined_item_name(item4, item4["name"], [adj4])
        self.assertNotIn("kính 5 ly", name4.lower())
        self.assertIn("kính an toàn", name4.lower())

    def test_p1_5_mode_switch_preserves_display_suffix_and_custom_name(self) -> None:
        cat_tile = self.repo.get_item_by_code("PL4.11.15")
        adj = AdjustmentItem(name="Điều chỉnh thử", code="DC_TEST", qty=10.0, price=10_000.0)
        b_suffix = MainItemBlock(
            name=f"{cat_tile['name']} (0,3x0,6)",
            code=cat_tile["code"],
            qty=10.0,
            price=cat_tile["price"],
            base_price=cat_tile["price"],
            section="II.a",
            raw_item=dict(cat_tile),
            adjustments=[adj],
            pricing_mode=1,
        )
        b_custom = MainItemBlock(
            name="Tên do cán bộ tự đặt",
            code=cat_tile["code"],
            qty=10.0,
            price=cat_tile["price"],
            base_price=cat_tile["price"],
            section="II.a",
            raw_item=dict(cat_tile),
            adjustments=[AdjustmentItem(name="Điều chỉnh thử", code="DC_TEST", qty=10.0, price=10_000.0)],
            pricing_mode=1,
        )
        proj = ProjectData(pricing_mode=2, households=[Household(blocks=[b_suffix, b_custom])])
        proj.sync_pricing_mode(refresh_names=True)
        self.assertTrue(b_suffix.name.endswith("(0,3x0,6)"))
        self.assertEqual(b_custom.name, "Tên do cán bộ tự đặt")

    def test_p1_6_gemini_client_rotates_key_on_429_immediately(self) -> None:
        sess = MagicMock()
        resp_429 = MagicMock(status_code=429, text='{"error":{"message":"Quota exceeded"}}')
        resp_429.json.return_value = {"error": {"message": "Quota exceeded"}}
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
            "usageMetadata": {},
            "modelVersion": "gemini-2.5-flash",
        }
        sess.post.side_effect = [resp_429, resp_200]

        with GeminiApiClient(
            api_key="KEY_1",
            api_keys=["KEY_1", "KEY_2"],
            model="gemini-2.5-flash",
            session=sess,
        ) as client:
            parsed, _, used_model = client.call_generate_content({"contents": []})
            self.assertEqual(parsed, {"ok": True})
            self.assertEqual(used_model, "gemini-2.5-flash")
            self.assertEqual(client.api_key, "KEY_2")
            self.assertEqual(sess.post.call_count, 2)
            self.assertEqual(sess.post.call_args_list[0].kwargs["headers"]["x-goog-api-key"], "KEY_1")
            self.assertEqual(sess.post.call_args_list[1].kwargs["headers"]["x-goog-api-key"], "KEY_2")

    def test_p1_12_legacy_api_keys_not_imported_on_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            legacy_file = tmp_dir / "legacy_config.json"
            user_file = tmp_dir / "user_config.json"
            legacy_file.write_text(
                json.dumps({
                    "gemini_api_key": "LEAKED_KEY",
                    "gemini_api_keys": [{"label": "Old", "key": "LEAKED_KEY"}],
                    "gemini_model": "gemini-2.5-pro",
                }),
                encoding="utf-8",
            )
            with patch.object(config_manager, "CONFIG_FILE", user_file), \
                 patch.object(config_manager, "LEGACY_CONFIG_FILE", legacy_file):
                ok = config_manager.save_user_config({"recent_files": []})
                self.assertTrue(ok)
                saved = json.loads(user_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["gemini_api_key"], "")
                self.assertEqual(saved["gemini_api_keys"], [])
                self.assertEqual(saved["gemini_model"], "gemini-2.5-pro")

    def test_multiple_door_diffs_ignore_adjacent_pl145_and_inline_scan_qty_edit(self) -> None:
        from core.gemini_client import build_results_from_step1

        step1 = {
            "hang_muc": [
                {"muc": "II", "tt": "45", "noi_dung": "Nhà 2 tầng khung chịu lực", "dvt": "m2", "khoi_luong": 100, "ma_qd": "PL1.3.1"},
                {"muc": "II", "tt": "48", "noi_dung": "Cánh cửa đi bằng pano kính gỗ lim (tính chênh lệch)", "dvt": "m2", "cong_thuc": "2.25*1.4", "khoi_luong": 3.15, "ma_qd": "PL4.1.2.6"},
                {"muc": "II", "tt": "49", "noi_dung": "Cánh cửa đi bằng ván gỗ lim (tính chênh lệch)", "dvt": "m2", "cong_thuc": "(0.75*1.85)*2", "khoi_luong": 2.775, "ma_qd": "PL4.1.2.8"},
                {"muc": "II", "tt": "51", "noi_dung": "Cửa sổ bằng pano kính gỗ lim (tính chênh lệch)", "dvt": "m2", "cong_thuc": "1.2*1.4+1.3*1.5+0.55*1.4", "khoi_luong": 4.4, "ma_qd": "PL4.1.2.7"},
                {"muc": "II", "tt": "53", "noi_dung": "Công trình phụ trợ liền kề 1 mặt giáp nhà chính", "dvt": "m2", "khoi_luong": 20, "ma_qd": "PL1.4.5"},
            ]
        }
        general, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.1, pricing_mode=2)
        # All 3 doors must compute diff against PL1.3.1 (gỗ dổi), NOT be hijacked by closer PL1.4.5!
        self.assertIn("Tính chênh lệch", results[1].explanation)
        self.assertIn("Tính chênh lệch", results[2].explanation)
        self.assertIn("Tính chênh lệch", results[3].explanation)
        self.assertEqual(results[1].display_price, 0.0)         # 3.180.000 (PL4.1.2.6) - 3.180.000 (PL4.1.2.3 khung ván gỗ dổi)
        self.assertEqual(results[2].display_price, 720_000.0)   # 3.900.000 - 3.180.000 (PL4.1.2.3)
        self.assertEqual(results[3].display_price, 0.0)         # 2.875.000 (PL4.1.2.7) - 2.875.000 (PL4.1.2.5 khung ván gỗ dổi)

        # Inline scan KL formula tooltip & edit
        data = self.bridge._serialize_scan_results(general, results)
        self.assertEqual(data["rows"][2]["qty_expr"], "(0.75*1.85)*2")
        updated = self.bridge.update_scan_row_qty(2, "(0,8 x 1,85) x 2")
        self.assertNotIn("error", updated)
        self.assertAlmostEqual(updated["rows"][2]["qty"], 2.96, places=4)
        self.assertEqual(updated["rows"][2]["qty_expr"], "(0,8 * 1,85) * 2")

    def test_pvc_pipe_not_matched_as_gutter_and_inline_scan_price_edit(self) -> None:
        from core.gemini_client import build_results_from_step1

        # 1. Web paste pipeline: Ống nhựa PVC -> uncatalogued (yellow), Máng ống nhựa PVC -> PL3.8.3
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.0, pricing_mode=1)
        res_pipe = matcher.match_item({"ten_tai_san": "Ống nhựa PVC D90", "dvt": "md", "so_luong": 12})
        self.assertEqual(res_pipe.block.code, "")
        self.assertEqual(res_pipe.display_price, 0.0)

        res_gutter = matcher.match_item({"ten_tai_san": "Máng ống nhựa PVC", "dvt": "md", "so_luong": 5})
        self.assertEqual(res_gutter.block.code, "PL3.8.3")

        # 2. Gemini API pipeline: even if AI wrongly guesses PL3.8.3 for Ống nhựa PVC, sanitize_ai_code rejects it
        step1 = {
            "hang_muc": [
                {"muc": "II", "tt": "1", "noi_dung": "Ống nhựa PVC phi 110", "dvt": "md", "khoi_luong": 10, "ma_qd": "PL3.8.3"},
                {"muc": "II", "tt": "2", "noi_dung": "Máng xối ống nhựa PVC", "dvt": "md", "khoi_luong": 6, "ma_qd": "PL3.8.3"},
            ]
        }
        general, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.0, pricing_mode=1)
        self.assertEqual(results[0].block.code, "")
        self.assertEqual(results[0].display_price, 0.0)
        self.assertEqual(results[1].block.code, "PL3.8.3")

        # 3. Inline price edit directly on scan comparison table (e.g. entering Công bố giá VLXD)
        data = self.bridge._serialize_scan_results(general, results)
        self.assertTrue(data["rows"][0]["needs_review"])
        updated = self.bridge.update_scan_row_price(0, "45.000")
        self.assertNotIn("error", updated)
        self.assertEqual(updated["rows"][0]["price"], 45_000.0)
        self.assertEqual(updated["rows"][0]["amount"], 450_000)
        self.assertFalse(updated["rows"][0]["needs_review"])

    def test_workspace_side_by_side_pdf_metadata_persists_in_gpmb(self) -> None:
        from core.gemini_client import build_results_from_step1

        self.bridge.new_project({"ten_du_an": "Test PDF Workspace", "he_so_nha_mac_dinh": 1.0, "pricing_mode": 1})
        with tempfile.TemporaryDirectory() as tmp:
            fake_img = Path(tmp) / "bbkd_scan.png"
            fake_img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            self.bridge._last_scan_file_path = fake_img

            step1 = {
                "hang_muc": [
                    {"muc": "II", "tt": "1", "noi_dung": "Máng ống nhựa PVC", "dvt": "md", "khoi_luong": 5, "ma_qd": "PL3.8.3", "trang": 3, "vi_tri_y": 420},
                ]
            }
            general, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.0, pricing_mode=1)
            self.bridge._serialize_scan_results(general, results)
            st = self.bridge.import_scan_results([0], target_mode="current")

            self.assertEqual(st["active_household"]["source_pdf_path"], str(fake_img))
            main_rows = [r for r in st["rows"] if r["row_type"] == "MAIN"]
            self.assertEqual(main_rows[0]["source_page"], 3)
            self.assertEqual(main_rows[0]["source_y"], 420)

            # Save to .gpmb and reopen -> source_pdf_path & source_page/source_y must survive!
            gpmb = Path(tmp) / "saved.gpmb"
            with patch("web_ui.api.add_recent_file"):
                self.bridge.save_project(file_path=str(gpmb))
                opened = self.bridge.open_project(str(gpmb))
            st2 = opened["state"]
            self.assertEqual(st2["active_household"]["source_pdf_path"], str(fake_img))
            main_rows2 = [r for r in st2["rows"] if r["row_type"] == "MAIN"]
            self.assertEqual(main_rows2[0]["source_page"], 3)
            self.assertEqual(main_rows2[0]["source_y"], 420)

    def test_gemini_read_timeout_respects_budget_and_rotates_model_on_timeout(self) -> None:
        import requests

        seen_calls: list[tuple[str, tuple]] = []

        class _FakeResp:
            status_code = 200
            text = ""

            def json(self):
                return {
                    "candidates": [{"content": {"parts": [{"text": '{"ket_qua": []}'}]}}],
                    "usageMetadata": {},
                    "modelVersion": "gemini-3.1-flash-lite-preview",
                }

        class _FakeSession:
            def post(self, url, headers=None, json=None, timeout=None):
                seen_calls.append((url, timeout))
                if len(seen_calls) == 1:
                    raise requests.ReadTimeout("simulated timeout")
                return _FakeResp()

            def close(self):
                pass

        with GeminiApiClient(
            api_key="AIzaTestKey1",
            model="gemini-3.5-flash-lite",
            enable_fallback=True,
            session=_FakeSession(),
        ) as client:
            parsed, _, used_model = client.call_generate_content(
                {"contents": []},
                max_attempts=3,
                max_elapsed_sec=20.0,
                read_timeout=25.0,
            )
        self.assertEqual(parsed, {"ket_qua": []})
        self.assertEqual(used_model, "gemini-3.1-flash-lite-preview")
        self.assertEqual(len(seen_calls), 2)
        # First request read timeout must be capped by remaining max_elapsed_sec (<= 20s), not 240s
        self.assertLessEqual(seen_calls[0][1][1], 20.0)
        # Timeout on first model must switch to the next fallback model immediately
        self.assertIn("gemini-3.5-flash-lite", seen_calls[0][0])
        self.assertIn("gemini-3.1-flash-lite-preview", seen_calls[1][0])

        app_js = (ROOT / "app" / "web_ui" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.updateScanStatus", app_js)


if __name__ == "__main__":
    unittest.main()
