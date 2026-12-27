"""Regression tests for the comprehensive 2026 audit fixes and modular architecture."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from openpyxl import load_workbook  # noqa: E402

from core.ai_paste_helpers import _merge_page_continuations  # noqa: E402
from core.ai_paste_parser import parse_pasted_ai_output  # noqa: E402
from core.auto_matcher import AutoPricingMatcher  # noqa: E402
from core.calculator import format_excel_formula, try_eval_expr  # noqa: E402
from core.gemini_client import (  # noqa: E402
    GeminiApiClient,
    apply_step2_adjustments,
    build_results_from_step1,
)
from core.matching.post_processors import sanitize_ai_code  # noqa: E402
from core.models import Household, ProjectData  # noqa: E402
from core.serializers import load_project_from_file, save_project_to_file  # noqa: E402
from data.catalog_repo import CatalogRepository  # noqa: E402
from export.export_excel import (  # noqa: E402
    create_compensation_excel,
    create_project_multi_sheet_excel,
    sanitize_sheet_title,
)
from persistence import config_manager  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


class ModularAuditRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = CatalogRepository(APP_DIR / "data" / "don_gia_2026.json")

    def test_calculator_preserves_three_decimal_leading_zero_and_unicode_operators(self) -> None:
        # Leading-zero 3-decimal floats must NOT be stripped as Vietnamese thousand separators
        self.assertAlmostEqual(try_eval_expr("0.125 * 4"), 0.5)
        self.assertAlmostEqual(try_eval_expr("0.250 + 0.500"), 0.75)
        self.assertEqual(format_excel_formula("0.125 * 4"), "=0.125*4")
        # Vietnamese thousand separators with non-zero leading digit still work
        self.assertAlmostEqual(try_eval_expr("1.234,5 x 2"), 2469.0)
        # Unicode multiplication/division operators from ChatGPT/Claude paste
        self.assertAlmostEqual(try_eval_expr("5,2 × 3,4"), 17.68)
        self.assertAlmostEqual(try_eval_expr("10 ÷ 4"), 2.5)
        self.assertEqual(format_excel_formula("5,2 × 3,4"), "=5.2*3.4")

    def test_ceramic_tile_cm_notation_and_pl41114_not_cleared(self) -> None:
        # PL4.11.14 without tile dimensions in noi_dung must NOT be cleared to ""
        self.assertEqual(sanitize_ai_code("PL4.11.14", "Ốp gạch Ceramic", "2,5x1,2"), "PL4.11.14")
        # cm notation (50x50, 30x60cm) must map to PL4.11.15 (> 0.16 m2) in Web Paste / AutoPricingMatcher
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.0)
        res = matcher.match_item({
            "ten_tai_san": "Ốp gạch ceramic 30x60cm",
            "dvt": "m2",
            "khoi_luong": "12",
        })
        self.assertEqual(res.block.code, "PL4.11.15")

    def test_ditch_one_sided_unplastered_not_double_counted(self) -> None:
        matcher = AutoPricingMatcher(self.repo, default_he_so_nha=1.0)
        res = matcher.match_item({
            "ten_tai_san": "Mương thoát nước xây gạch 110",
            "quy_cach_kich_thuoc": "Không trát ngoài",
            "dvt": "m",
            "khoi_luong": "10",
        })
        self.assertTrue(res.block.code.startswith("PL3.10."))
        adj_codes = [a.code for a in res.block.adjustments]
        self.assertEqual(len(adj_codes), 1)
        self.assertNotIn("DC3.10.3", adj_codes)

    def test_web_paste_continuation_formula_and_non_math_qty(self) -> None:
        merged = _merge_page_continuations([
            {"stt": "1", "ten_tai_san": "Tường rào", "phep_tinh": "10*2", "dvt": "m2"},
            {"stt": "", "ten_tai_san": "", "phep_tinh": "+ 5*2", "quy_cach_kich_thuoc": "tiếp theo"},
        ])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["phep_tinh"], "10*2 + 5*2")

        parsed = parse_pasted_ai_output(json.dumps({
            "danh_sach_hang_muc": [
                {"stt": "1", "ten_tai_san": "Cây mít", "dvt": "cây", "so_luong": "10 cây"},
            ]
        }))
        self.assertEqual(parsed["danh_sach_hang_muc"][0].get("phep_tinh", ""), "")

    def test_stone_dug_well_adjustments_survive_empty_step2(self) -> None:
        step1 = {
            "hang_muc": [
                {
                    "muc": "II",
                    "tt": "1",
                    "noi_dung": "Giếng đào xếp đá khan đất cấp 3 sâu 7m ĐK trong 1m dày 0,3m",
                    "dvt": "m3",
                    "khoi_luong": 5.5,
                    "ma_qd": "PL3.13.1",
                }
            ]
        }
        _, results = build_results_from_step1(step1, self.repo, default_he_so_nha=1.0, pricing_mode=2)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].block.code, "PL3.13.1")
        self.assertEqual(results[1].block.code, "PL3.13.3")
        # Even if Step 2 returns empty adjustments, dug well depth/soil K-factors survive
        apply_step2_adjustments(results, {0: [], 1: []}, self.repo, pricing_mode=2)
        self.assertTrue(len(results[0].block.adjustments) >= 1)

    def test_gemini_parallel_key_rotation_does_not_skip_key(self) -> None:
        client = GeminiApiClient("key1", api_keys=["key1", "key2", "key3"])
        self.assertEqual(client.api_key, "key1")
        # Worker A fails on key1 -> rotates to key2
        self.assertTrue(client._rotate_api_key("429", failed_key="key1"))
        self.assertEqual(client.api_key, "key2")
        # Worker B also failed on key1 concurrently -> must NOT skip key2
        self.assertTrue(client._rotate_api_key("429", failed_key="key1"))
        self.assertEqual(client.api_key, "key2")

    def test_gemini_404_prunes_model_and_strips_json_fences(self) -> None:
        resp_404 = MagicMock(status_code=404, text='{"error":{"message":"Not found"}}')
        resp_404.json.return_value = {"error": {"message": "Not found"}}
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '```json\n{"ok": true}\n```'}]}}],
            "usageMetadata": {},
            "modelVersion": "gemini-3.5-flash-lite",
        }
        sess = MagicMock()
        sess.post.side_effect = [resp_404, resp_200]
        client = GeminiApiClient("AIzaTestKey", model="gemini-bad-model", enable_fallback=True, session=sess)
        parsed, _, _ = client.call_generate_content({"contents": []})
        self.assertEqual(parsed, {"ok": True})

    def test_excel_a4_page_setup_and_sheet_title_dedup(self) -> None:
        self.assertEqual(sanitize_sheet_title("'Hộ dân'"), "Hộ dân")
        self.assertEqual(sanitize_sheet_title("1.NguyenVanA", existing_titles=["1.nguyenvana"]), "1.NguyenVanA_2")

        hh = {
            "owner_name": "Nguyễn Văn A",
            "bbag_num": "12/BBAG-ADB-2026",
            "items": [
                {
                    "stt": "1",
                    "name": "Chuồng trại",
                    "section": "II.a",
                    "type": "Mục chính",
                    "qty": 10,
                    "price": 1_010_000,
                    "base_price": 1_010_000,
                    "he_so": 1.0,
                    "pricing_mode": 2,
                    "included_in_total": True,
                }
            ],
        }
        wb = load_workbook(create_compensation_excel(hh, project_info={"so_bbag_template": ".../BBAG-HHT"}))
        ws = wb["Bien_Ban_Ap_Gia"]
        self.assertEqual(str(ws.page_setup.paperSize), str(ws.PAPERSIZE_A4))
        self.assertTrue(ws.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(ws.page_setup.fitToWidth, 1)
        self.assertEqual(ws.page_setup.fitToHeight, 0)
        self.assertEqual(ws["A3"].value, "Số: 12/BBAG-ADB-2026")
        wb.close()

        # Multi-sheet project export deduplicates identical household sheet titles cleanly
        wb2 = load_workbook(create_project_multi_sheet_excel({"project_info": {}, "households": [hh, hh]}))
        self.assertEqual(len(wb2.sheetnames), 3)
        ws_sum = wb2["TONG_HOP"]
        self.assertTrue(ws_sum.sheet_properties.pageSetUpPr.fitToPage)
        self.assertIn(wb2.sheetnames[2], str(ws_sum.cell(row=9, column=6).value))
        wb2.close()

    def test_corrupt_gpmb_raises_value_error_and_utf8_bom_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_bad = Path(tmp) / "corrupt.gpmb"
            p_bad.write_bytes(b"\x1f\x8b\x08\x00corrupt-stream")
            with self.assertRaises(ValueError):
                load_project_from_file(p_bad)

            p_bom = Path(tmp) / "bom.json"
            proj = ProjectData(ten_du_an="BOM Project", households=[Household(owner_name="Hộ BOM")])
            save_project_to_file(proj, p_bom, atomic=True, compress=False)
            p_bom.write_bytes(b"\xef\xbb\xbf" + p_bom.read_bytes())
            loaded = load_project_from_file(p_bom)
            self.assertEqual(loaded.ten_du_an, "BOM Project")

    def test_corrupt_user_config_auto_recovers_on_save(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "user_config.json"
            cfg_file.write_text("{bad json", encoding="utf-8")
            with patch.object(config_manager, "CONFIG_FILE", cfg_file), patch.object(
                config_manager, "LEGACY_CONFIG_FILE", Path(tmp) / "missing.json"
            ):
                ok = config_manager.save_user_config({"pdf_render_dpi": 160})
                self.assertTrue(ok)
                self.assertEqual(json.loads(cfg_file.read_text(encoding="utf-8"))["pdf_render_dpi"], 160)
                self.assertTrue((Path(tmp) / "user_config.json.corrupt").exists())

    def test_webview_household_meta_supports_undo(self) -> None:
        bridge = WebViewBridge()
        bridge.new_project({"ten_du_an": "Meta Undo"})
        orig_name = bridge.active_hh.owner_name
        bridge.update_household_meta({"owner_name": "Nguyễn Văn Mới"})
        self.assertEqual(bridge.active_hh.owner_name, "Nguyễn Văn Mới")
        bridge.undo()
        self.assertEqual(bridge.active_hh.owner_name, orig_name)

    def test_rapidfuzz_catalog_search_handles_ocr_typos(self) -> None:
        # OCR typo 'chuong chan nuoi' / 'gach cramic' / 'fibrro' still finds relevant catalog items via RapidFuzz
        hits_ceramic = self.repo.search("gach cramic", limit=5)
        self.assertGreater(len(hits_ceramic), 0)
        self.assertTrue(any("ceramic" in h["name"].lower() for h in hits_ceramic))

        hits_alu = self.repo.search("aluminim", limit=5)
        self.assertGreater(len(hits_alu), 0)
        self.assertTrue(any("alum" in h["name"].lower() for h in hits_alu))


if __name__ == "__main__":
    unittest.main()
