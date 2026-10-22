"""
Entry point for the PySide6 Application.
"""
import sys
import os
import logging
from pathlib import Path
from logging.handlers import RotatingFileHandler

from persistence.paths import get_application_dir, get_resource_path, get_user_data_dir

# Keep the existing working-directory behavior for relative application files.
BASE_DIR = get_application_dir()

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.chdir(BASE_DIR)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPalette, QColor, QIcon
from ui.main_window import MainWindow


def configure_logging() -> None:
    """Write diagnostic logs under the current user's application data."""
    log_path = get_user_data_dir() / "logs" / "apgia.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        logging.basicConfig(level=logging.INFO)
        logging.getLogger(__name__).exception("Không thể tạo tệp nhật ký tại %s", log_path)
        return

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[handler],
    )


def main() -> None:
    configure_logging()
    # Enable high-DPI scaling
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    # Set application icon
    icon_candidates = [get_resource_path(name) for name in (
        "app_icon.ico",
        "app_icon.png",
        "app_icon.svg",
    )]
    app_icon = None
    for cand in icon_candidates:
        if cand.exists():
            app_icon = QIcon(str(cand))
            break
    if app_icon and not app_icon.isNull():
        app.setWindowIcon(app_icon)
    
    # Configure global tooltip colors to ensure clear contrast across all platforms
    palette = app.palette()
    palette.setColor(QPalette.ToolTipBase, QColor("#1E293B"))
    palette.setColor(QPalette.ToolTipText, QColor("#F8FAFC"))
    app.setPalette(palette)
    
    initial_file = None
    if len(sys.argv) > 1:
        arg_path = Path(sys.argv[1]).resolve()
        if arg_path.exists() and arg_path.suffix.lower() == ".apgia":
            initial_file = arg_path

    window = MainWindow(session_path=initial_file)
    # Start maximized so the dense compensation table has the full work area.
    # Keep the normal Windows title bar and controls available to the user.
    window.showMaximized()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
