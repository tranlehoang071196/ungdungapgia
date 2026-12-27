"""
Desktop entry point for Áp Giá Bồi Thường GPMB Hà Tĩnh (QĐ46 — 2026)
Powered by pywebview (Microsoft Edge WebView2) + 100% offline Fluent HTML/CSS/JS UI.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path

# Ensure `app/` is on sys.path both in source and frozen PyInstaller builds
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import webview  # noqa: E402

from persistence.config_manager import load_user_config, save_user_config  # noqa: E402
from persistence.file_association import register_windows_file_associations  # noqa: E402
from persistence.paths import get_resource_path, get_user_data_dir  # noqa: E402
from web_ui.api import WebViewBridge  # noqa: E402


def _configure_logging() -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    try:
        log_dir = get_user_data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_dir / "apgia.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> None:
    _configure_logging()
    register_windows_file_associations(Path(__file__))
    bridge = WebViewBridge()
    opened_initial = False
    if len(sys.argv) > 1:
        arg_path = Path(sys.argv[1])
        if arg_path.exists() and arg_path.suffix.lower() in (".gpmb", ".apgia", ".json"):
            bridge.open_project(str(arg_path))
            opened_initial = True

    cfg = load_user_config()
    pending_reopen = str(cfg.get("pending_reopen_file") or "").strip()
    if pending_reopen:
        save_user_config({"pending_reopen_file": ""})
        if not opened_initial:
            p_reopen = Path(pending_reopen)
            if p_reopen.exists() and p_reopen.suffix.lower() in (".gpmb", ".apgia", ".json"):
                bridge.open_project(str(p_reopen))

    if bool(cfg.get("auto_check_updates", True)):
        bridge.start_background_update_check(delay_sec=5.0)

    index_path = get_resource_path("web_ui", "static", "index.html")
    if not index_path.exists():
        index_path = APP_DIR / "web_ui" / "static" / "index.html"

    window = webview.create_window(
        title="Hệ Thống Áp Giá Bồi Thường GPMB — Đơn giá 2026 Hà Tĩnh",
        url=index_path.resolve().as_uri(),
        js_api=bridge,
        width=1380,
        height=840,
        min_size=(1060, 660),
        maximized=True,
        background_color="#F2F3FB",
        text_select=True,
    )
    bridge.attach_window(window)
    window.events.closing += bridge.on_window_closing
    webview.start(gui="edgechromium", debug=False)


if __name__ == "__main__":
    main()
