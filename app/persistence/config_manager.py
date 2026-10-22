"""Load and save user settings without writing into the application folder."""
import logging
import os
import json
import tempfile
import threading
from pathlib import Path
from typing import Dict, Any, List, Union

from persistence.paths import get_application_dir, get_user_config_dir

logger = logging.getLogger(__name__)


def get_base_dir() -> Path:
    """Return the source or executable directory for legacy callers."""
    return get_application_dir()

CONFIG_FILE: Path = get_user_config_dir() / "user_config.json"
LEGACY_CONFIG_FILE: Path = get_base_dir() / "user_config.json"
_CONFIG_LOCK = threading.RLock()

DEFAULT_CONFIG: Dict[str, Any] = {
    "gemini_api_key": "",
    "gemini_model": "gemini-3.6-flash",
    "pdf_render_dpi": 150,
    "recent_files": []
}

def load_user_config() -> Dict[str, Any]:
    """Load current settings, falling back to the adjacent legacy file."""
    config = {**DEFAULT_CONFIG, "recent_files": []}
    config_source = CONFIG_FILE if CONFIG_FILE.exists() else LEGACY_CONFIG_FILE
    if config_source.exists():
        try:
            with config_source.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                config.update(saved)
        except (OSError, json.JSONDecodeError, TypeError):
            # Keep the user's damaged file intact so it can be recovered.
            logger.warning("Không đọc được cấu hình tại %s", config_source, exc_info=True)
    if not isinstance(config.get("gemini_api_key"), str):
        config["gemini_api_key"] = ""
    if not isinstance(config.get("gemini_model"), str):
        config["gemini_model"] = DEFAULT_CONFIG["gemini_model"]
    if not isinstance(config.get("recent_files"), list):
        config["recent_files"] = []
    return config

def save_user_config(config: Dict[str, Any]) -> bool:
    """Atomically merge and save settings in the user's config directory."""
    with _CONFIG_LOCK:
        return _save_user_config_locked(config)

def _save_user_config_locked(config: Dict[str, Any]) -> bool:
    temporary = None
    try:
        if not isinstance(config, dict):
            return False
        current = {**DEFAULT_CONFIG, "recent_files": []}
        config_source = CONFIG_FILE if CONFIG_FILE.exists() else LEGACY_CONFIG_FILE
        if config_source.exists():
            try:
                with config_source.open("r", encoding="utf-8") as f:
                    saved = json.load(f)
                if not isinstance(saved, dict):
                    return False
                current.update(saved)
            except (OSError, json.JSONDecodeError, TypeError):
                logger.warning("Không đọc được cấu hình tại %s", config_source, exc_info=True)
                return False
        current.update(config)
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=CONFIG_FILE.parent, prefix=".user-config-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, CONFIG_FILE)
        temporary = None
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass

def get_gemini_api_key() -> str:
    """Return the configured Gemini key or the ``GEMINI_API_KEY`` value."""
    cfg = load_user_config()
    key_value = cfg.get("gemini_api_key", "")
    key = key_value.strip() if isinstance(key_value, str) else ""
    if not key:
        # Fallback to environment variable if set
        env_key = os.environ.get("GEMINI_API_KEY", "")
        key = env_key.strip() if isinstance(env_key, str) else ""
    return key

def set_gemini_api_key(api_key: str) -> bool:
    """Store a Gemini API key in the per-user settings file."""
    return save_user_config({"gemini_api_key": api_key.strip() if isinstance(api_key, str) else ""})

def get_recent_files() -> List[Dict[str, Any]]:
    """Return valid recent-file entries from the saved settings."""
    cfg = load_user_config()
    recent = cfg.get("recent_files", [])
    if not isinstance(recent, list):
        return []
    clean = []
    for item in recent:
        path_value = item.get("path") if isinstance(item, dict) else None
        if isinstance(path_value, str) and path_value.strip():
            clean.append(item)
    return clean

def add_recent_file(file_path: Union[str, Path], project_name: str = "") -> None:
    """Add or refresh one recent project entry."""
    try:
        import datetime
        with _CONFIG_LOCK:
            p = Path(file_path).resolve()
            cfg = load_user_config()
            recent = cfg.get("recent_files", [])
            if not isinstance(recent, list):
                recent = []
            recent = [r for r in recent if isinstance(r, dict) and Path(r.get("path", "")).resolve() != p]

            mtime_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
            size_str = ""
            if p.exists():
                try:
                    mtime = datetime.datetime.fromtimestamp(p.stat().st_mtime)
                    mtime_str = mtime.strftime("%d/%m/%Y %H:%M")
                    sz = p.stat().st_size
                    if sz < 1024 * 1024:
                        size_str = f"{sz / 1024:.1f} KB"
                    else:
                        size_str = f"{sz / (1024*1024):.1f} MB"
                except Exception:
                    pass

            new_entry = {
                "path": str(p),
                "name": p.name,
                "project_name": project_name or p.stem,
                "last_opened": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
                "mtime": mtime_str,
                "size": size_str
            }
            recent.insert(0, new_entry)
            save_user_config({"recent_files": recent[:15]})
    except Exception as e:
        logger.exception("Không thể thêm hồ sơ vào danh sách gần đây")

def remove_recent_file(file_path: Union[str, Path]) -> None:
    """Remove a project from the recent-file list."""
    try:
        with _CONFIG_LOCK:
            p = Path(file_path).resolve()
            cfg = load_user_config()
            recent = cfg.get("recent_files", [])
            if not isinstance(recent, list):
                recent = []
            recent = [r for r in recent if isinstance(r, dict) and Path(r.get("path", "")).resolve() != p]
            save_user_config({"recent_files": recent})
    except Exception as e:
        logger.exception("Không thể xóa hồ sơ khỏi danh sách gần đây")

def clear_recent_files() -> None:
    """Clear the recent-file list while retaining other user settings."""
    save_user_config({"recent_files": []})
