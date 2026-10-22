"""Regression coverage for the current pricing, catalog, and export behavior."""

from __future__ import annotations

import sys
import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

from core.calculator import (  # noqa: E402
    amount_vnd,
    compute_adjustment_price,
    format_excel_formula,
    try_eval_expr,
    try_eval_expr_fraction,
)
from core.auto_matcher import AutoPricingMatcher  # noqa: E402
from data.qd46_repo import QD46Repository  # noqa: E402
from persistence import config_manager  # noqa: E402
from persistence.paths import get_resource_path  # noqa: E402
from docx import Document  # noqa: E402
from export_excel import create_compensation_excel  # noqa: E402
from export_word import create_compensation_word  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from persistence import paths as app_paths  # noqa: E402


class PricingRegressionTests(unittest.TestCase):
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


class CatalogRegressionTests(unittest.TestCase):
    def test_catalog_search_and_composite_tree_options(self) -> None:
        repo = QD46Repository(APP_DIR / "data" / "du_lieu_qd46.json")
        self.assertEqual(len(repo.raw_items), 673)

        results = repo.search("tao roi", max_results=3)
        self.assertGreater(len(results), 0)
        item = results[0]
        self.assertEqual(
            item["name"],
            "Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác",
        )
        tree_info = repo.get_composite_tree_info(item["name"])
        self.assertIsNotNone(tree_info)
        assert tree_info is not None
        self.assertIn("Cây Ổi", tree_info["options"])

    def test_packaged_catalog_resource_is_resolved(self) -> None:
        self.assertEqual(
            get_resource_path("data", "du_lieu_qd46.json"),
            APP_DIR / "data" / "du_lieu_qd46.json",
        )

    def test_bundled_catalog_is_used_when_no_external_copy_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            app_root = Path(temp_dir) / "application"
            bundle_root = Path(temp_dir) / "bundle"
            (bundle_root / "data").mkdir(parents=True)
            bundled_file = bundle_root / "data" / "du_lieu_qd46.json"
            bundled_file.write_text("[]", encoding="utf-8")

            with (
                patch.object(app_paths, "get_application_dir", return_value=app_root),
                patch.object(app_paths.sys, "_MEIPASS", str(bundle_root), create=True),
            ):
                self.assertEqual(
                    app_paths.get_resource_path("data", "du_lieu_qd46.json"),
                    bundled_file,
                )


class ExportRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.household = {
            "owner_name": "Hộ kiểm thử hồi quy",
            "owner_address": "Huyện Hương Khê, Hà Tĩnh",
            "items": [],
        }
        self.project_info = {"project_name": "Dự án kiểm thử hồi quy"}

    def test_excel_export_keeps_official_headers(self) -> None:
        output = create_compensation_excel(self.household, project_info=self.project_info)
        workbook = load_workbook(output, data_only=False)
        sheet = workbook["Bien_Ban_Ap_Gia"]

        self.assertEqual(sheet["A1"].value, "UBND TỈNH HÀ TĨNH")
        self.assertEqual(sheet["E1"].value, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM")
        self.assertEqual(sheet["A5"].value, "BIÊN BẢN ÁP GIÁ BỒI THƯỜNG CÔNG KHAI LẤY Ý KIẾN")
        self.assertIn("TT", [cell.value for row in sheet.iter_rows() for cell in row])
        workbook.close()

    def test_word_export_keeps_household_and_project_names(self) -> None:
        output = create_compensation_word(self.household, project_info=self.project_info)
        document = Document(BytesIO(output.getvalue()))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        text += "\n" + "\n".join(
            cell.text
            for table in document.tables
            for row in table.rows
            for cell in row.cells
        )

        self.assertIn("Hộ kiểm thử hồi quy", text)
        self.assertIn("Dự án kiểm thử hồi quy", text)


class UserConfigMigrationTests(unittest.TestCase):
    def test_legacy_settings_are_read_and_saved_to_user_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            legacy_file = temp_path / "app" / "user_config.json"
            user_file = temp_path / "profile" / "ApGia" / "user_config.json"
            legacy_file.parent.mkdir(parents=True)
            legacy_payload = {
                "gemini_api_key": "fixture-key",
                "gemini_model": "fixture-model",
                "pdf_render_dpi": 220,
                "recent_files": [],
            }
            legacy_file.write_text(json.dumps(legacy_payload), encoding="utf-8")

            with (
                patch.object(config_manager, "CONFIG_FILE", user_file),
                patch.object(config_manager, "LEGACY_CONFIG_FILE", legacy_file),
            ):
                self.assertEqual(config_manager.load_user_config(), legacy_payload)
                self.assertTrue(config_manager.save_user_config({"pdf_render_dpi": 180}))
                saved = json.loads(user_file.read_text(encoding="utf-8"))

            self.assertEqual(saved["gemini_api_key"], "fixture-key")
            self.assertEqual(saved["gemini_model"], "fixture-model")
            self.assertEqual(saved["pdf_render_dpi"], 180)
            self.assertEqual(json.loads(legacy_file.read_text(encoding="utf-8")), legacy_payload)


class MatcherRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.matcher = AutoPricingMatcher(QD46Repository())

    def test_tree_match_preserves_current_price_and_amount(self) -> None:
        result = self.matcher.match_single_item(
            {
                "stt": "1",
                "ten_tai_san": "Cây Đào",
                "quy_cach_kich_thuoc": "ĐK thân > 10cm",
                "dvt": "cây",
                "so_luong": 4.0,
            }
        )
        self.assertTrue(result.is_matched)
        self.assertEqual(result.display_name, "Cây Đào")
        self.assertEqual(result.display_qty, 4.0)
        self.assertEqual(result.display_price, 1_900_000.0)
        self.assertEqual(result.display_amount, 7_600_000.0)

    def test_small_tree_match_preserves_current_price_and_amount(self) -> None:
        result = self.matcher.match_single_item(
            {
                "stt": "2",
                "ten_tai_san": "Cây ổi",
                "quy_cach_kich_thuoc": "mới trồng, đk <= 3cm",
                "dvt": "cây",
                "so_luong": 10.0,
            }
        )
        self.assertTrue(result.is_matched)
        self.assertEqual(result.display_name, "Cây Ổi")
        self.assertEqual(result.display_qty, 10.0)
        self.assertEqual(result.display_price, 80_000.0)
        self.assertEqual(result.display_amount, 800_000.0)

    def test_building_match_finds_nonzero_price_and_amount(self) -> None:
        result = self.matcher.match_single_item(
            {
                "stt": "3",
                "ten_tai_san": "Nhà 1 tầng",
                "quy_cach_kich_thuoc": "móng đá hộc, tường 220, có vệ sinh khép kín",
                "dvt": "m2",
                "so_luong": 50.0,
            }
        )
        self.assertTrue(result.is_matched)
        self.assertGreater(result.display_price, 0)
        self.assertGreater(result.display_amount, 0)

    def test_api_key_helpers_use_temporary_settings_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_config = Path(temp_dir) / "user_config.json"
            missing_legacy_file = Path(temp_dir) / "missing" / "user_config.json"
            with (
                patch.object(config_manager, "CONFIG_FILE", temp_config),
                patch.object(config_manager, "LEGACY_CONFIG_FILE", missing_legacy_file),
            ):
                self.assertTrue(config_manager.set_gemini_api_key("fixture-key-for-test"))
                self.assertEqual(config_manager.get_gemini_api_key(), "fixture-key-for-test")


class MainWindowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ui.main_window import MainWindow

        cls.application = QApplication.instance() or QApplication([])
        cls.main_window_type = MainWindow

    def test_window_loads_catalog_and_saves_session(self) -> None:
        from core.models import AdjustmentItem
        from ui.commands.commands import AddAdjustmentCommand

        window = self.main_window_type()
        try:
            self.assertGreater(len(window.repo.raw_items), 0)
            initial_count = len(window.active_hh.blocks)
            catalog_item = window.repo.raw_items[0]
            window._on_add_item_from_catalog(catalog_item, 10.0, "10", "Hạng mục thử")
            self.assertEqual(len(window.active_hh.blocks), initial_count + 1)

            window.undo_stack.undo()
            self.assertEqual(len(window.active_hh.blocks), initial_count)
            window.undo_stack.redo()
            self.assertEqual(len(window.active_hh.blocks), initial_count + 1)

            block = window.active_hh.blocks[-1]
            command = AddAdjustmentCommand(
                window.table_model,
                block,
                [AdjustmentItem(name="Quy cách thử", unit=block.unit, qty=1, price=100)],
            )
            window.undo_stack.push(command)
            household_data, project_info, _ = window._get_export_dicts()
            self.assertIn("owner_name", household_data)
            self.assertIn("items", household_data)
            self.assertIn("households", project_info)

            with tempfile.TemporaryDirectory() as temp_dir:
                session_file = Path(temp_dir) / "session.apgia"
                window.session_mgr._autosave_timer.stop()
                window.session_mgr.session_file = session_file
                window.session_mgr.backup_dir = Path(temp_dir) / "backups"
                window.session_mgr.save_immediately()
                self.assertTrue(session_file.is_file())
                self.assertGreater(session_file.stat().st_size, 0)
        finally:
            window.session_mgr._autosave_timer.stop()
            window.session_mgr._backup_timer.stop()
            window.close()


if __name__ == "__main__":
    unittest.main()
