"""Regression tests for all findings fixed from AUDIT_REPORT.md."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import openpyxl

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.calculator import num_to_words_vn  # noqa: E402
from core.serializers import load_project_from_file, save_project_to_file  # noqa: E402
from persistence.updater import UpdateManager  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


class _FakeResp:
    def __init__(self, status_code: int = 200, json_data=None, content: bytes = b""):
        self.status_code = status_code
        self._json_data = json_data
        self._content = content
        self.headers = {"content-length": str(len(content))}

    def json(self):
        return self._json_data

    def iter_content(self, chunk_size: int = 1024):
        yield self._content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeSession:
    def __init__(self, manifest):
        self._manifest = manifest

    def get(self, url, **kwargs):
        return _FakeResp(200, json_data=self._manifest)


class AuditV2RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="apgia_v2_test_")
        self._orig_local = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(Path(self._tmp.name) / "appdata")
        self.bridge = WebViewBridge()

    def tearDown(self) -> None:
        if self._orig_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self._orig_local
        self._tmp.cleanup()

    def test_calc01_and_calc03_main_qty_and_heso_sync_adjustments_and_unicode_times(self) -> None:
        self.bridge.new_project({"ten_du_an": "Test", "he_so_nha_mac_dinh": 1.1, "pricing_mode": 1})
        res = self.bridge.add_catalog_item("PL1.2", "5,2 × 3,4")
        blk_id = res["block_id"]
        blk = self.bridge._find_block(blk_id)
        self.assertEqual(blk.qty_expr, "5,2 × 3,4")

        insp = self.bridge.get_block_inspector(blk_id)
        adj_code = insp["adjustments"][0]["code"]
        self.bridge.toggle_block_adjustment(blk_id, adj_code, True, 1.0)
        self.assertAlmostEqual(blk.adjustments[0].qty, 17.68, places=4)

        # Edit MAIN qty -> child adjustment with same qty must sync & stay merged
        self.bridge.update_cell("MAIN", blk_id, "", "qty", "25")
        self.assertAlmostEqual(blk.qty, 25.0, places=4)
        self.assertAlmostEqual(blk.adjustments[0].qty, 25.0, places=4)
        self.assertTrue(blk.is_adjustment_merged(blk.adjustments[0]))

        # Edit MAIN he_so -> child adjustment with same he_so must sync
        self.bridge.update_cell("MAIN", blk_id, "", "he_so", "1,15")
        self.assertAlmostEqual(blk.he_so, 1.15, places=4)
        self.assertAlmostEqual(blk.adjustments[0].he_so, 1.15, places=4)

    def test_calc03_num_to_words_vn_handles_huge_numbers(self) -> None:
        words = num_to_words_vn(10**18)
        self.assertIn("tỷ", words.lower())
        self.assertTrue(words.endswith("đồng chẵn."))

    def test_ui05_invalid_cell_returns_error_without_polluting_undo_and_section_scoped_move(self) -> None:
        self.bridge.new_project({"ten_du_an": "Test"})
        r1 = self.bridge.add_catalog_item("PL1.2", "10")
        r2 = self.bridge.add_catalog_item("PL1.1", "20")
        pl02 = self.bridge.search_catalog("buoi", "pl02", 2)
        rt = self.bridge.add_catalog_item(pl02[0]["code"], "3")

        undo_before = len(self.bridge._undo_stack)
        bad = self.bridge.update_cell("MAIN", r1["block_id"], "", "qty", "abc")
        self.assertIn("error", bad)
        self.assertEqual(len(self.bridge._undo_stack), undo_before)

        # Moving the only PL02 item up should NOT swap it across section II
        order_before = [b.id for b in self.bridge.active_hh.blocks]
        self.bridge.move_row("MAIN", rt["block_id"], "", "up")
        self.assertEqual([b.id for b in self.bridge.active_hh.blocks], order_before)

        # Moving r2 up within section II SHOULD swap with r1
        self.bridge.move_row("MAIN", r2["block_id"], "", "up")
        self.assertEqual(self.bridge.active_hh.blocks[0].id, r2["block_id"])

    def test_exl01_exl02_excel_has_bang_chu_respects_blank_leaders_and_right_aligns_money(self) -> None:
        self.bridge.new_project({"ten_du_an": "Test Excel"})
        self.bridge.update_project_settings({"lanh_dao_phong": "", "giam_doc": ""})
        self.bridge.add_catalog_item("PL1.2", "10")

        # Save & reload preserves blank leaders
        pfile = Path(self._tmp.name) / "blank_leaders.gpmb"
        save_project_to_file(self.bridge.project, pfile)
        loaded = load_project_from_file(pfile)
        self.assertEqual(loaded.lanh_dao_phong, "")
        self.assertEqual(loaded.giam_doc, "")

        # Export Excel checks
        xlsx = Path(self._tmp.name) / "out.xlsx"
        res = self.bridge.export_excel_single(str(xlsx))
        self.assertFalse(res.get("error"))
        wb = openpyxl.load_workbook(xlsx, data_only=False)
        ws = wb.active
        all_texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Bằng chữ:" in t for t in all_texts))
        self.assertFalse(any("Nguyễn Chí Công" in t for t in all_texts))
        self.assertFalse(any("Thân Viết Văn" in t for t in all_texts))
        # Check money columns E & G alignment on item row
        for row in ws.iter_rows():
            if row[6].value and isinstance(row[6].value, str) and row[6].value.startswith("=ROUND("):
                self.assertEqual(row[4].alignment.horizontal, "right")
                self.assertEqual(row[6].alignment.horizontal, "right")
                break
        wb.close()

    def test_sec01_updater_rejects_missing_sha256_and_zipslip(self) -> None:
        mgr = UpdateManager(
            current_version="1.0.0",
            updates_dir=Path(self._tmp.name) / "updates",
            app_dir=Path(self._tmp.name) / "app",
            is_frozen=True,
            session=_FakeSession({
                "version": "1.1.0",
                "setup_url": "https://example.com/setup.exe",
                "setup_sha256": "",
            }),
        )
        st = mgr.check_and_download(silent=False)
        self.assertEqual(st["status"], "error")
        self.assertIn("SHA-256", st["error"])

        # ZipSlip check on launch_downloaded_update
        bad_zip = Path(self._tmp.name) / "updates" / "v1.1.0" / "bad.zip"
        bad_zip.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../evil.txt", "pwned")
        bad_zip.write_bytes(buf.getvalue())
        mgr._state.status = "ready"
        mgr._state.downloaded_path = str(bad_zip)
        mgr._state.install_mode = "portable"
        with self.assertRaises(ValueError):
            mgr.launch_downloaded_update()

    def test_ui01_web_prompt_template_endpoint(self) -> None:
        prompt = self.bridge.get_web_prompt_template()
        self.assertIn("thong_tin_chung", prompt)
        self.assertIn("danh_sach_hang_muc", prompt)


if __name__ == "__main__":
    unittest.main()
