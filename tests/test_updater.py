"""Unit tests for the silent background auto-updater (Antigravity-style Restart to update)."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from persistence.updater import (
    UpdateManager,
    detect_install_mode,
    is_newer_version,
    parse_semver,
)
from web_ui.api import WebViewBridge


def _make_stream_response(payload: bytes, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {"content-length": str(len(payload))}
    resp.iter_content.return_value = [payload]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class AutoUpdaterTests(unittest.TestCase):
    def test_semver_comparison(self) -> None:
        self.assertEqual(parse_semver("v2.1.0"), (2, 1, 0))
        self.assertTrue(is_newer_version("1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("v2.0.0", "1.9.9"))
        self.assertFalse(is_newer_version("1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))

    def test_detect_install_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(detect_install_mode(root, is_frozen=False), "source")
            self.assertEqual(detect_install_mode(root, is_frozen=True), "portable")
            (root / "unins000.exe").write_bytes(b"uninstaller")
            self.assertEqual(detect_install_mode(root, is_frozen=True), "installed")

    def test_background_download_verifies_sha256_and_emits_ready(self) -> None:
        pkg_bytes = b"fake-inno-setup-binary-payload-v1.1.0"
        pkg_sha = hashlib.sha256(pkg_bytes).hexdigest()

        manifest_resp = MagicMock(status_code=200)
        manifest_resp.json.return_value = {
            "version": "1.1.0",
            "setup_url": "https://example.invalid/setup.exe",
            "setup_sha256": pkg_sha,
            "notes": "Cải thiện độ chính xác áp giá",
        }
        sess = MagicMock()
        sess.get.side_effect = [manifest_resp, _make_stream_response(pkg_bytes)]

        events = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "unins000.exe").write_bytes(b"u")
            mgr = UpdateManager(
                manifest_url="https://example.invalid/latest.json",
                current_version="1.0.0",
                updates_dir=root / "updates",
                app_dir=root,
                is_frozen=True,
                session=sess,
                on_status_change=lambda st: events.append(st["status"]),
            )
            st = mgr.check_and_download(silent=True)
            self.assertEqual(st["status"], "ready")
            self.assertEqual(st["latest_version"], "1.1.0")
            self.assertTrue(Path(st["downloaded_path"]).exists())
            self.assertIn("ready", events)

            # Second check reuses verified file without re-downloading
            sess.get.side_effect = [manifest_resp]
            st2 = mgr.check_and_download(silent=True)
            self.assertEqual(st2["status"], "ready")

    def test_sha256_mismatch_rejects_corrupt_package(self) -> None:
        manifest_resp = MagicMock(status_code=200)
        manifest_resp.json.return_value = {
            "version": "1.1.0",
            "setup_url": "https://example.invalid/setup.exe",
            "setup_sha256": "0" * 64,
        }
        sess = MagicMock()
        sess.get.side_effect = [manifest_resp, _make_stream_response(b"tampered-bytes")]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "unins000.exe").write_bytes(b"u")
            mgr = UpdateManager(
                manifest_url="https://example.invalid/latest.json",
                current_version="1.0.0",
                updates_dir=root / "updates",
                app_dir=root,
                is_frozen=True,
                session=sess,
            )
            st = mgr.check_and_download(silent=False)
            self.assertEqual(st["status"], "error")
            self.assertIn("SHA-256", st["error"])
            self.assertFalse(any((root / "updates").rglob("*.exe")))

    def test_offline_failure_is_silent_in_background_mode(self) -> None:
        sess = MagicMock()
        sess.get.side_effect = requests.ConnectionError("No internet")
        with tempfile.TemporaryDirectory() as tmp:
            mgr = UpdateManager(
                manifest_url="https://example.invalid/latest.json",
                current_version="1.0.0",
                updates_dir=Path(tmp) / "updates",
                app_dir=Path(tmp),
                is_frozen=True,
                session=sess,
            )
            st_bg = mgr.check_and_download(silent=True)
            self.assertEqual(st_bg["status"], "idle")
            self.assertEqual(st_bg["error"], "")

            st_manual = mgr.check_and_download(silent=False)
            self.assertEqual(st_manual["status"], "error")

    def test_launch_installed_and_portable_updaters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Installed mode (Inno Setup)
            inst_dir = root / "installed_app"
            inst_dir.mkdir()
            (inst_dir / "unins000.exe").write_bytes(b"u")
            setup_exe = root / "updates" / "v1.1.0" / "Ap_Gia_Setup_v1.1.0.exe"
            setup_exe.parent.mkdir(parents=True)
            setup_exe.write_bytes(b"exe")

            mgr_inst = UpdateManager(
                current_version="1.0.0",
                updates_dir=root / "updates",
                app_dir=inst_dir,
                is_frozen=True,
            )
            mgr_inst._emit_status(status="ready", latest_version="1.1.0", downloaded_path=str(setup_exe))
            with patch("persistence.updater.subprocess.Popen") as mock_popen:
                res = mgr_inst.launch_downloaded_update(reopen_file="D:/test.gpmb")
                self.assertTrue(res["ok"])
                self.assertEqual(res["mode"], "installed")
                cmd = mock_popen.call_args.args[0]
                self.assertIn("/VERYSILENT", cmd)

            # 2. Portable mode (ZIP extraction + PowerShell swap script)
            port_dir = root / "portable_app"
            port_dir.mkdir()
            zip_path = root / "updates_p" / "v1.1.0" / "Ap_Gia_Portable_v1.1.0.zip"
            zip_path.parent.mkdir(parents=True)
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("Ap_Gia_2026_HaTinh.exe", b"new-exe")

            mgr_port = UpdateManager(
                current_version="1.0.0",
                updates_dir=root / "updates_p",
                app_dir=port_dir,
                is_frozen=True,
            )
            mgr_port._emit_status(status="ready", latest_version="1.1.0", downloaded_path=str(zip_path))
            with patch("persistence.updater.subprocess.Popen") as mock_popen:
                res_p = mgr_port.launch_downloaded_update(reopen_file="D:/ho_so.gpmb")
                self.assertTrue(res_p["ok"])
                self.assertEqual(res_p["mode"], "portable")
                script_file = zip_path.parent / "apply_portable_update.ps1"
                self.assertTrue(script_file.exists())
                self.assertIn("D:/ho_so.gpmb", script_file.read_text(encoding="utf-8-sig"))
                mock_popen.assert_called_once()

    def test_bridge_restart_to_update_flushes_project_and_records_reopen(self) -> None:
        bridge = WebViewBridge()
        bridge.new_project({"ten_du_an": "Auto Update Save Test"})
        with tempfile.TemporaryDirectory() as tmp, patch("web_ui.api.add_recent_file"):
            proj_file = Path(tmp) / "du_an.gpmb"
            bridge.save_project(file_path=str(proj_file))
            bridge.add_catalog_item("PL2.3.1", "5")
            self.assertTrue(bridge.is_dirty)

            with (
                patch.object(bridge._updater, "launch_downloaded_update", return_value={"ok": True, "mode": "installed"}) as mock_launch,
                patch("web_ui.settings_export_mixin.save_user_config") as mock_save_cfg,
            ):
                res = bridge.restart_to_update()
                self.assertTrue(res["ok"])
                self.assertFalse(bridge.is_dirty)
                mock_save_cfg.assert_called_with({"pending_reopen_file": str(proj_file)})
                mock_launch.assert_called_once_with(reopen_file=str(proj_file))


if __name__ == "__main__":
    unittest.main()
