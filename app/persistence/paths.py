"""Resolve packaged resources and per-user application directories."""

from __future__ import annotations

import os
import sys
from pathlib import Path


APP_DATA_DIRECTORY = "ApGia"


def get_application_dir() -> Path:
    """Return the directory containing the executable or the source app."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def get_resource_path(*parts: str) -> Path:
    """Find a resource beside the app first, then in PyInstaller's bundle."""
    app_path = get_application_dir().joinpath(*parts)
    if app_path.exists():
        return app_path

    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        bundled_path = Path(bundle_root).joinpath(*parts)
        if bundled_path.exists():
            return bundled_path

    return app_path


def get_user_data_dir() -> Path:
    """Return the platform's writable directory for recovery and logs."""
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA")
        return (Path(root) if root else Path.home() / "AppData" / "Local") / APP_DATA_DIRECTORY
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DATA_DIRECTORY

    root = os.environ.get("XDG_DATA_HOME")
    return (Path(root) if root else Path.home() / ".local" / "share") / APP_DATA_DIRECTORY


def get_user_config_dir() -> Path:
    """Return the platform's writable directory for application settings."""
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA")
        return (Path(root) if root else Path.home() / "AppData" / "Local") / APP_DATA_DIRECTORY
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DATA_DIRECTORY

    root = os.environ.get("XDG_CONFIG_HOME")
    return (Path(root) if root else Path.home() / ".config") / APP_DATA_DIRECTORY
