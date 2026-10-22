"""
Session Manager with Debounced Autosave, Atomic Writes, and Rolling Backups.
"""
import logging
import datetime
from pathlib import Path
from typing import Optional
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from core.models import ProjectData
from core.serializers import save_project_to_file

logger = logging.getLogger(__name__)


class SessionManager(QObject):
    saveError = Signal(str)
    saveCompleted = Signal(str)

    def __init__(
        self,
        project: ProjectData,
        session_file: Path,
        backup_dir: Optional[Path] = None,
        max_backups: int = 10,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.session_file = Path(session_file)
        self.backup_dir = backup_dir or self.session_file.parent / "backups"
        self.max_backups = max_backups

        # Autosave debounce timer (500ms)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(500)
        self._autosave_timer.timeout.connect(self._do_save)

        # Periodic rolling backup timer (15 minutes)
        self._backup_timer = QTimer(self)
        self._backup_timer.setInterval(15 * 60 * 1000)
        self._backup_timer.timeout.connect(self.create_backup)
        self._backup_timer.start()

    def mark_dirty(self) -> None:
        """Called whenever data changes. Debounces saving to disk."""
        try:
            if hasattr(self, "_autosave_timer") and self._autosave_timer is not None:
                self._autosave_timer.start()
        except RuntimeError:
            pass

    @Slot()
    def _do_save(self) -> None:
        """Atomic write of session file."""
        try:
            save_project_to_file(self.project, self.session_file, atomic=True)
            self.saveCompleted.emit(datetime.datetime.now().strftime("%H:%M:%S"))
        except Exception as e:
            logger.exception("Không thể tự động lưu hồ sơ")
            self.saveError.emit(str(e))

    def save_immediately(self) -> None:
        """Saves session synchronously and performs backup."""
        self._autosave_timer.stop()
        self._do_save()

    @Slot()
    def create_backup(self) -> None:
        """Creates timestamped backup and removes old ones exceeding max_backups."""
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = self.backup_dir / f"project_{timestamp}.apgia"
            save_project_to_file(self.project, backup_path, atomic=True)

            # Prune old backups
            existing_backups = sorted(
                list(self.backup_dir.glob("project_*.apgia")),
                key=lambda p: p.stat().st_mtime
            )
            while len(existing_backups) > self.max_backups:
                oldest = existing_backups.pop(0)
                try:
                    oldest.unlink()
                except Exception:
                    pass
        except Exception:
            logger.exception("Không thể tạo bản sao lưu hồ sơ")
