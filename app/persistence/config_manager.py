"""Load and save user settings without writing into the application folder."""
import datetime
import logging
import os
import json
import tempfile
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple, Union

from persistence.paths import get_application_dir, get_user_config_dir

logger = logging.getLogger(__name__)


def get_base_dir() -> Path:
    """Return the source or executable directory for legacy callers."""
    return get_application_dir()

CONFIG_FILE: Path = get_user_config_dir() / "user_config.json"
LEGACY_CONFIG_FILE: Path = get_base_dir() / "user_config.json"
_CONFIG_LOCK = threading.RLock()

DEFAULT_CONFIG: Dict[str, Any] = {
    "pdf_render_dpi": 150,
    "recent_files": [],
    "gemini_api_key": "",
    "gemini_api_keys": [],
    "gemini_active_key_index": 0,
    "gemini_model": "gemini-3.5-flash-lite",
    "gemini_fallback": True,
    "gemini_concurrency": 2,
    "usd_vnd_rate": 25500,
    "auto_check_updates": True,
    "pending_reopen_file": "",
}

def load_user_config() -> Dict[str, Any]:
    """Load current per-machine settings (never inheriting API keys from legacy app-folder files)."""
    config = {**DEFAULT_CONFIG, "recent_files": [], "gemini_api_keys": []}
    using_legacy = not CONFIG_FILE.exists() and LEGACY_CONFIG_FILE.exists()
    config_source = LEGACY_CONFIG_FILE if using_legacy else CONFIG_FILE
    if config_source.exists():
        try:
            with config_source.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                config.update({key: value for key, value in saved.items() if key in DEFAULT_CONFIG})
                if using_legacy:
                    # Security: never import API keys from an app-adjacent file copied from another PC
                    config["gemini_api_key"] = ""
                    config["gemini_api_keys"] = []
                    config["gemini_active_key_index"] = 0
        except (OSError, json.JSONDecodeError, TypeError):
            # Keep the user's damaged file intact so it can be recovered.
            logger.warning("Không đọc được cấu hình tại %s", config_source, exc_info=True)
    if not isinstance(config.get("recent_files"), list):
        config["recent_files"] = []
    if not isinstance(config.get("gemini_api_keys"), list):
        config["gemini_api_keys"] = []
    # Migrate single legacy gemini_api_key in per-machine AppData into gemini_api_keys list
    single_key = str(config.get("gemini_api_key") or "").strip()
    if single_key and not config["gemini_api_keys"]:
        config["gemini_api_keys"] = [{"label": "Key mặc định", "key": single_key}]
        config["gemini_active_key_index"] = 0
    return config


def get_ordered_gemini_api_keys(cfg: Dict[str, Any]) -> List[str]:
    """Return deduplicated API keys starting with the active key, followed by backups."""
    entries = cfg.get("gemini_api_keys") or []
    clean: List[str] = []
    for item in entries:
        if isinstance(item, dict):
            k = str(item.get("key") or "").strip()
        elif isinstance(item, str):
            k = item.strip()
        else:
            k = ""
        if k and k not in clean:
            clean.append(k)
    single = str(cfg.get("gemini_api_key") or "").strip()
    if single and single not in clean:
        clean.insert(0, single)
    if not clean:
        return []
    try:
        idx = int(cfg.get("gemini_active_key_index", 0) or 0)
    except (TypeError, ValueError):
        idx = 0
    if 0 <= idx < len(clean):
        return [clean[idx]] + [k for i, k in enumerate(clean) if i != idx]
    return clean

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
        using_legacy = (not CONFIG_FILE.exists()) and LEGACY_CONFIG_FILE.exists()
        config_source = CONFIG_FILE if CONFIG_FILE.exists() else LEGACY_CONFIG_FILE
        if config_source.exists():
            try:
                with config_source.open("r", encoding="utf-8") as f:
                    saved = json.load(f)
                if not isinstance(saved, dict):
                    return False
                if using_legacy:
                    saved.pop("gemini_api_key", None)
                    saved.pop("gemini_api_keys", None)
                    saved.pop("gemini_active_key_index", None)
                current.update({key: value for key, value in saved.items() if key in DEFAULT_CONFIG})
            except (OSError, json.JSONDecodeError, TypeError):
                logger.warning("Không đọc được cấu hình tại %s — tạo lại cấu hình mới", config_source, exc_info=True)
                if config_source == CONFIG_FILE:
                    try:
                        corrupt_path = CONFIG_FILE.with_suffix(".json.corrupt")
                        os.replace(CONFIG_FILE, corrupt_path)
                    except OSError:
                        pass
        current.update({key: value for key, value in config.items() if key in DEFAULT_CONFIG})
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=CONFIG_FILE.parent, prefix=".user-config-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        from core.serializers import atomic_replace_with_retry
        atomic_replace_with_retry(temporary, CONFIG_FILE)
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

def _format_file_metadata(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Return live (mtime, size) strings from disk, or (None, None) if unavailable."""
    try:
        st = path.stat()
    except OSError:
        return None, None
    mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")
    sz = st.st_size
    if sz < 1024 * 1024:
        size_str = f"{sz / 1024:.1f} KB"
    else:
        size_str = f"{sz / (1024 * 1024):.1f} MB"
    return mtime_str, size_str


def get_recent_files() -> List[Dict[str, Any]]:
    """Return valid recent-file entries refreshed with live mtime and size from disk."""
    cfg = load_user_config()
    recent = cfg.get("recent_files", [])
    if not isinstance(recent, list):
        return []
    clean = []
    for item in recent:
        path_value = item.get("path") if isinstance(item, dict) else None
        if isinstance(path_value, str) and path_value.strip():
            entry = dict(item)
            mtime_str, size_str = _format_file_metadata(Path(path_value))
            if mtime_str is not None:
                entry["mtime"] = mtime_str
            if size_str is not None:
                entry["size"] = size_str
            clean.append(entry)
    return clean

def _norm_path_key(raw_path: Any) -> str:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return ""
    return os.path.normcase(os.path.normpath(raw_path.strip()))


def add_recent_file(file_path: Union[str, Path], project_name: str = "") -> None:
    """Add or refresh one recent project entry."""
    try:
        with _CONFIG_LOCK:
            p = Path(file_path).resolve()
            target_key = _norm_path_key(str(p))
            cfg = load_user_config()
            recent = cfg.get("recent_files", [])
            if not isinstance(recent, list):
                recent = []
            recent = [
                r for r in recent
                if isinstance(r, dict) and _norm_path_key(r.get("path")) not in ("", target_key)
            ]

            disk_mtime, disk_size = _format_file_metadata(p)
            mtime_str = disk_mtime or datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
            size_str = disk_size or ""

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
    except Exception:
        logger.exception("Không thể thêm hồ sơ vào danh sách gần đây")

def remove_recent_file(file_path: Union[str, Path]) -> None:
    """Remove a project from the recent-file list."""
    try:
        with _CONFIG_LOCK:
            target_key = _norm_path_key(str(Path(file_path)))
            resolved_key = _norm_path_key(str(Path(file_path).resolve()))
            cfg = load_user_config()
            recent = cfg.get("recent_files", [])
            if not isinstance(recent, list):
                recent = []
            recent = [
                r for r in recent
                if isinstance(r, dict) and _norm_path_key(r.get("path")) not in ("", target_key, resolved_key)
            ]
            save_user_config({"recent_files": recent})
    except Exception:
        logger.exception("Không thể xóa hồ sơ khỏi danh sách gần đây")

def clear_recent_files() -> None:
    """Clear the recent-file list while retaining other user settings."""
    save_user_config({"recent_files": []})
