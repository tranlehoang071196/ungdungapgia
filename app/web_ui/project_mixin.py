"""Project lifecycle, autosave, rolling backups, undo/redo, and OS helpers for WebViewBridge."""
from __future__ import annotations

import datetime
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from core.models import ProjectData
from core.serializers import (
    load_project_from_file,
    project_from_dict,
    project_to_dict,
    save_project_to_file,
)
from persistence.config_manager import remove_recent_file, save_user_config
from persistence.paths import get_application_dir, get_resource_path

logger = logging.getLogger(__name__)


class ProjectMixin:
    """Project file operations, autosave, undo/redo, settings, and OS launchers."""

    def _cancel_autosave(self) -> None:
        with self._autosave_lock:
            if self._autosave_timer is not None:
                self._autosave_timer.cancel()
                self._autosave_timer = None

    def on_window_closing(self) -> bool:
        """Flush pending autosave or confirm closing when there are unsaved changes."""
        self._cancel_autosave()
        if hasattr(self, "_batch_queue"):
            self._batch_queue.stop()
        if self.is_dirty and self.current_project_file:
            self._do_autosave()
            return True
        if self.is_dirty and self.view == "workspace" and self._window is not None:
            try:
                return bool(
                    self._window.create_confirmation_dialog(
                        "Chưa lưu dự án",
                        "Dự án hiện tại có thay đổi chưa được lưu vào file. Bạn vẫn muốn thoát?",
                    )
                )
            except Exception:
                return True
        return True

    def _push_undo(self) -> None:
        self._undo_stack.append(project_to_dict(self.project))
        if len(self._undo_stack) > self._max_undo:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _mark_dirty(self) -> None:
        with self._autosave_lock:
            self.is_dirty = True
            self._dirty_gen += 1
            if self.current_project_file:
                try:
                    self._pending_autosave_data = project_to_dict(self.project)
                except Exception:
                    logger.exception("Autosave snapshot failed")
                    self._pending_autosave_data = None
                if self._autosave_timer is not None:
                    self._autosave_timer.cancel()
                self._autosave_timer = threading.Timer(0.6, self._do_autosave)
                self._autosave_timer.daemon = True
                self._autosave_timer.start()

    def _create_rolling_backup(
        self,
        force: bool = False,
        snapshot: Optional[ProjectData] = None,
        target_file: Optional[Path] = None,
    ) -> None:
        proj_file = target_file or self.current_project_file
        if not proj_file:
            return
        now = time.monotonic()
        if not force and (now - self._last_backup_ts) < 15 * 60:
            return
        try:
            bdir = proj_file.parent / "backups"
            bdir.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^\w\-]+", "_", proj_file.stem).strip("_") or "project"
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            bpath = bdir / f"{stem}_{ts}.gpmb"
            save_project_to_file(snapshot or self.project, bpath, atomic=True)
            self._last_backup_ts = now
            existing = sorted(bdir.glob(f"{stem}_*.*"), key=lambda p: p.stat().st_mtime)
            while len(existing) > 10:
                oldest = existing.pop(0)
                try:
                    oldest.unlink()
                except OSError:
                    pass
        except Exception:
            logger.exception("Rolling backup failed")

    def _do_autosave(self) -> bool:
        with self._autosave_lock:
            target = self.current_project_file
            if not target:
                return True
            gen = self._dirty_gen
            snap_dict = self._pending_autosave_data
            if snap_dict is None:
                try:
                    snap_dict = project_to_dict(self.project)
                except Exception:
                    logger.exception("Autosave snapshot failed")
                    return False
        try:
            snapshot = project_from_dict(snap_dict)
            save_project_to_file(snapshot, target, atomic=True)
            self._create_rolling_backup(force=False, snapshot=snapshot, target_file=target)
            saved_ts = datetime.datetime.now().strftime("%H:%M:%S")
            notify_ui = False
            with self._autosave_lock:
                if self._dirty_gen == gen and self.current_project_file == target:
                    self.is_dirty = False
                    self._pending_autosave_data = None
                    self.last_saved_time = saved_ts
                    notify_ui = True
            if notify_ui and self._window is not None:
                try:
                    import json as _json
                    js_payload = _json.dumps(
                        {"file_name": target.name, "last_saved_time": saved_ts},
                        ensure_ascii=False,
                    )
                    with self._status_js_lock:
                        self._window.evaluate_js(
                            f"window.onAutosaveCompleted && window.onAutosaveCompleted({js_payload});"
                        )
                except Exception:
                    pass
            return True
        except Exception:
            logger.exception("Autosave failed")
            return False

    def new_project(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._cancel_autosave()
        self._scan_page_cache.clear()
        self._last_backup_ts = 0.0
        payload = payload or {}
        he_so = float(payload.get("he_so_nha_mac_dinh", 1.1) or 1.1)
        mode = 1 if int(payload.get("pricing_mode", 2) or 2) == 1 else 2
        self.project = ProjectData(
            ten_du_an=str(payload.get("ten_du_an") or "Dự án Bồi thường, hỗ trợ & TĐC tại tỉnh Hà Tĩnh").strip(),
            he_so_nha_mac_dinh=he_so,
            pricing_mode=mode,
        )
        self._ensure_active_household()
        self.current_project_file = None
        self.is_dirty = False
        self.last_saved_time = ""
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.view = "workspace"
        if hasattr(self, "_batch_queue"):
            self._batch_queue.set_project(None)
        return self._build_state()

    def open_project(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        target_path = file_path
        if not target_path and self._window is not None:
            import webview
            res = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=False,
                file_types=("Hồ sơ áp giá GPMB (*.gpmb;*.apgia;*.json)", "Tất cả file (*.*)"),
            )
            if not res:
                return {"cancelled": True, "state": self._build_state()}
            target_path = res[0]
        if not target_path:
            return {"cancelled": True, "state": self._build_state()}
        p = Path(target_path)
        if not p.exists():
            remove_recent_file(p)
            return {
                "cancelled": True,
                "error": f"File không còn tồn tại: {p.name} (đã gỡ khỏi danh sách gần đây).",
                "state": self._build_state(),
            }
        try:
            loaded = load_project_from_file(p)
        except (OSError, ValueError) as exc:
            logger.warning("Không mở được file dự án %s: %s", p, exc)
            return {
                "cancelled": True,
                "error": f"Không đọc được file dự án '{p.name}': {exc}",
                "state": self._build_state(),
            }
        self._cancel_autosave()
        self._scan_page_cache.clear()
        self._last_backup_ts = 0.0
        self.project = loaded
        self._ensure_active_household()
        self.current_project_file = p
        self.is_dirty = False
        self.last_saved_time = datetime.datetime.now().strftime("%H:%M:%S")
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.view = "workspace"
        self._add_recent_file(p, self.project.ten_du_an)
        if hasattr(self, "_batch_queue"):
            self._batch_queue.set_project(p)
        return {"cancelled": False, "state": self._build_state()}

    def remove_recent(self, file_path: str) -> Dict[str, Any]:
        remove_recent_file(file_path)
        return self._build_state()

    def save_project(self, save_as: bool = False, file_path: Optional[str] = None) -> Dict[str, Any]:
        target = Path(file_path) if file_path else (None if save_as else self.current_project_file)
        if target is None and self._window is not None:
            import webview
            default_name = f"{self.project.ten_du_an[:40] or 'DuAn_GPMB'}.gpmb".replace("/", "_").replace("\\", "_")
            res = self._window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename=default_name,
                file_types=("Hồ sơ áp giá GPMB (*.gpmb)", "Hồ sơ cũ (*.apgia)"),
            )
            if not res:
                return {"cancelled": True, "state": self._build_state()}
            target = Path(res if isinstance(res, str) else res[0])
        if target is None:
            return {"cancelled": True, "state": self._build_state()}
        if target.suffix.lower() not in (".gpmb", ".apgia", ".json"):
            target = target.with_suffix(".gpmb")
        self._cancel_autosave()
        if save_as:
            self._last_backup_ts = 0.0
        try:
            with self._autosave_lock:
                save_project_to_file(self.project, target, atomic=True)
        except (PermissionError, OSError, ValueError) as exc:
            logger.warning("Không lưu được file dự án %s: %s", target, exc)
            return {
                "cancelled": True,
                "error": f"Không lưu được file '{target.name}' (có thể file đang bị khóa): {exc}",
                "state": self._build_state(),
            }
        self.current_project_file = target
        self._create_rolling_backup(force=False)
        self.is_dirty = False
        self.last_saved_time = datetime.datetime.now().strftime("%H:%M:%S")
        self._add_recent_file(target, self.project.ten_du_an)
        return {"cancelled": False, "path": str(target), "state": self._build_state()}

    def close_project(self) -> Dict[str, Any]:
        self._cancel_autosave()
        self._scan_page_cache.clear()
        self._last_backup_ts = 0.0
        self.view = "start"
        return self._build_state()

    def set_pricing_mode(self, mode: int) -> Dict[str, Any]:
        new_mode = 2 if int(mode) == 2 else 1
        if self.project.pricing_mode != new_mode:
            self._push_undo()
            self.project.pricing_mode = new_mode
            self.project.sync_pricing_mode(refresh_names=True)
            self._mark_dirty()
        return self._build_state()

    def update_project_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._push_undo()
        p = self.project
        for k in (
            "ten_du_an", "co_quan_cap_tren", "don_vi_lap",
            "so_bbag_template", "so_bbkd_template", "council_name",
            "lanh_dao_phong", "giam_doc",
        ):
            if k in payload:
                setattr(p, k, str(payload[k] or "").strip())
        if "he_so_nha_mac_dinh" in payload:
            try:
                val = float(str(payload["he_so_nha_mac_dinh"]).replace(",", "."))
                if val > 0:
                    p.he_so_nha_mac_dinh = val
                    for hh in p.households:
                        hh.default_house_coefficient = val
            except (TypeError, ValueError):
                pass
        if "pricing_mode" in payload:
            p.pricing_mode = 2 if int(payload["pricing_mode"]) == 2 else 1
            p.sync_pricing_mode(refresh_names=True)
        if isinstance(payload.get("can_cu_phap_ly"), list):
            p.can_cu_phap_ly = [str(x).strip() for x in payload["can_cu_phap_ly"] if str(x).strip()]
        if isinstance(payload.get("members"), list):
            p.members = [str(x).strip() for x in payload["members"] if str(x).strip()]

        # Save Gemini model/fallback preferences if included (keys are managed via dedicated key endpoints)
        gem_updates: Dict[str, Any] = {}
        for gk in ("gemini_model", "gemini_fallback"):
            if gk in payload:
                gem_updates[gk] = payload[gk]
        if gem_updates:
            save_user_config(gem_updates)

        self._mark_dirty()
        return self._build_state()

    # ------------------------------------------------------------------
    # Undo / Redo
    # ------------------------------------------------------------------
    def undo(self) -> Dict[str, Any]:
        if not self._undo_stack:
            return self._build_state()
        self._redo_stack.append(project_to_dict(self.project))
        snap = self._undo_stack.pop()
        self.project = project_from_dict(snap)
        self._ensure_active_household()
        self._mark_dirty()
        return self._build_state()

    def redo(self) -> Dict[str, Any]:
        if not self._redo_stack:
            return self._build_state()
        self._undo_stack.append(project_to_dict(self.project))
        snap = self._redo_stack.pop()
        self.project = project_from_dict(snap)
        self._ensure_active_household()
        self._mark_dirty()
        return self._build_state()

    def open_file_in_os(self, path: str) -> Dict[str, Any]:
        try:
            os.startfile(path)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_user_guide(self) -> Dict[str, Any]:
        candidates = [
            get_application_dir() / "HUONG_DAN_SU_DUNG.txt",
            get_application_dir() / "docs" / "HUONG_DAN_SU_DUNG.txt",
            Path(__file__).resolve().parents[2] / "docs" / "HUONG_DAN_SU_DUNG.txt",
            get_resource_path("docs", "HUONG_DAN_SU_DUNG.txt"),
            get_resource_path("HUONG_DAN_SU_DUNG.txt"),
        ]
        for p in candidates:
            if p.exists():
                return self.open_file_in_os(str(p))
        return {"ok": False, "error": "Không tìm thấy file HUONG_DAN_SU_DUNG.txt"}
