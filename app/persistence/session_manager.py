"""
Session Manager with Debounced Autosave, Atomic Writes, and Rolling Backups.
"""
import datetime
import logging
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional

from core.models import ProjectData
from core.serializers import save_project_to_file

logger = logging.getLogger(__name__)


class _Signal:
    """Lightweight pure-Python signal compatible with .connect() / .emit()."""

    def __init__(self) -> None:
        self._callbacks: List[Callable[..., Any]] = []

    def connect(self, cb: Callable[..., Any]) -> None:
        if cb not in self._callbacks:
            self._callbacks.append(cb)

    def emit(self, *args: Any) -> None:
        for cb in list(self._callbacks):
            try:
                cb(*args)
            except Exception:
                logger.exception("Signal callback failed")


class SessionManager:
    def __init__(
        self,
        project: ProjectData,
        session_file: Path,
        backup_dir: Optional[Path] = None,
        max_backups: int = 10,
        parent: Optional[Any] = None,
    ) -> None:
        self.parent = parent
        self.project = project
        self.session_file = Path(session_file)
        self.backup_dir = backup_dir or self.session_file.parent / "backups"
        self.max_backups = max_backups
        self.saveError = _Signal()
        self.saveCompleted = _Signal()
        self._autosave_timer: Optional[threading.Timer] = None
        self._lock = threading.Lock()

    def mark_dirty(self) -> None:
        """Called whenever data changes. Debounces saving to disk (500ms)."""
        with self._lock:
            if self._autosave_timer is not None:
                self._autosave_timer.cancel()
            t = threading.Timer(0.5, self._do_save)
            t.daemon = True
            t.start()
            self._autosave_timer = t

    def _do_save(self) -> None:
        """Atomic write of session file."""
        try:
            save_project_to_file(self.project, self.session_file, atomic=True)
            self.saveCompleted.emit(datetime.datetime.now().strftime("%H:%M:%S"))
        except Exception as e:
            logger.exception("Không thể tự động lưu hồ sơ")
            self.saveError.emit(str(e))

    def save_immediately(self) -> None:
        """Saves session synchronously."""
        with self._lock:
            if self._autosave_timer is not None:
                self._autosave_timer.cancel()
                self._autosave_timer = None
        self._do_save()

    def create_backup(self) -> None:
        """Creates timestamped backup and removes old ones exceeding max_backups."""
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup_path = self.backup_dir / f"project_{timestamp}.apgia"
            save_project_to_file(self.project, backup_path, atomic=True)

            # Prune old backups
            existing_backups = sorted(
                list(self.backup_dir.glob("project_*.apgia")),
                key=lambda p: p.stat().st_mtime,
            )
            while len(existing_backups) > self.max_backups:
                oldest = existing_backups.pop(0)
                try:
                    oldest.unlink()
                except Exception:
                    pass
        except Exception:
            logger.exception("Không thể tạo bản sao lưu hồ sơ")
