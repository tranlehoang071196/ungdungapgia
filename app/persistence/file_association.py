"""Register per-user Windows file associations (.gpmb, .apgia) without admin privileges."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional, Tuple

from persistence.paths import get_resource_path

logger = logging.getLogger(__name__)

PROG_ID = "ApGiaGPMB.Project"
FILE_TYPE_DESC = "Hồ sơ Áp giá Bồi thường GPMB"
EXTENSIONS = (".gpmb", ".apgia")


def build_open_command_and_icon(entry_script: Optional[Path] = None) -> Tuple[str, str]:
    """Build the Windows shell open command and icon path for the current runtime."""
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        return f'"{exe_path}" "%1"', f"{exe_path},0"

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else py_exe

    script = (entry_script or (Path(__file__).resolve().parent.parent / "main_webview.py")).resolve()
    icon_path = get_resource_path("assets", "app_icon.ico")
    if not icon_path.exists():
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.ico"
    icon_value = str(icon_path.resolve()) if icon_path.exists() else f"{runner},0"
    return f'"{runner}" "{script}" "%1"', icon_value


def _set_hkcu_default(subkey: str, value: str) -> bool:
    """Write HKCU\\<subkey> default string value only when changed. Returns True if updated."""
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        try:
            current, reg_type = winreg.QueryValueEx(key, "")
            if reg_type == winreg.REG_SZ and current == value:
                return False
        except FileNotFoundError:
            pass
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)
        return True


def _notify_shell_associations_changed() -> None:
    try:
        import ctypes

        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass


def register_windows_file_associations(entry_script: Optional[Path] = None) -> bool:
    """Register .gpmb and .apgia under HKCU\\Software\\Classes so double-clicking opens the app."""
    if sys.platform != "win32":
        return False

    try:
        command, icon = build_open_command_and_icon(entry_script)
        changed = False
        for ext in EXTENSIONS:
            changed |= _set_hkcu_default(rf"Software\Classes\{ext}", PROG_ID)
        changed |= _set_hkcu_default(rf"Software\Classes\{PROG_ID}", FILE_TYPE_DESC)
        changed |= _set_hkcu_default(rf"Software\Classes\{PROG_ID}\DefaultIcon", icon)
        changed |= _set_hkcu_default(rf"Software\Classes\{PROG_ID}\shell\open\command", command)

        if changed:
            _notify_shell_associations_changed()
            logger.info("Đã đăng ký mở thẳng file %s với lệnh: %s", ", ".join(EXTENSIONS), command)
        return True
    except OSError as exc:
        logger.warning("Không thể đăng ký liên kết file Windows: %s", exc)
        return False
