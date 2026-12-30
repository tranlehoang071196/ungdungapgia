"""Gemini API key management and Excel export endpoints for WebViewBridge."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from core.qc_checker import run_project_qc as _run_project_qc
from export.export_excel import (
    create_compensation_excel,
    create_project_multi_sheet_excel,
)
from persistence.config_manager import load_user_config, save_user_config

logger = logging.getLogger(__name__)


class SettingsAndExportMixin:
    """Gemini API key CRUD and single/multi-sheet Excel exports."""

    def add_gemini_api_key(self, label: str, api_key: str) -> Dict[str, Any]:
        key = str(api_key or "").strip()
        if not key:
            return {"error": "API Key không được để trống.", "state": self._build_state()}
        cfg = load_user_config()
        keys = list(cfg.get("gemini_api_keys") or [])
        lbl = str(label or "").strip() or f"Key {len(keys) + 1}"
        # Avoid duplicates
        keys = [k for k in keys if not (isinstance(k, dict) and str(k.get("key") or "").strip() == key)]
        keys.append({"label": lbl, "key": key})
        active_idx = len(keys) - 1
        save_user_config({
            "gemini_api_keys": keys,
            "gemini_active_key_index": active_idx,
            "gemini_api_key": key,
        })
        return {"ok": True, "state": self._build_state()}

    def set_active_gemini_api_key(self, idx: int) -> Dict[str, Any]:
        cfg = load_user_config()
        keys = list(cfg.get("gemini_api_keys") or [])
        if 0 <= idx < len(keys):
            active_key = str(keys[idx].get("key") or "") if isinstance(keys[idx], dict) else str(keys[idx])
            save_user_config({
                "gemini_active_key_index": idx,
                "gemini_api_key": active_key,
            })
        return self._build_state()

    def delete_gemini_api_key(self, idx: int) -> Dict[str, Any]:
        cfg = load_user_config()
        keys = list(cfg.get("gemini_api_keys") or [])
        if 0 <= idx < len(keys):
            keys.pop(idx)
            new_idx = min(int(cfg.get("gemini_active_key_index", 0) or 0), max(0, len(keys) - 1))
            active_key = str(keys[new_idx].get("key") or "") if keys and isinstance(keys[new_idx], dict) else ""
            save_user_config({
                "gemini_api_keys": keys,
                "gemini_active_key_index": new_idx,
                "gemini_api_key": active_key,
            })
        return self._build_state()

    def update_ai_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Save machine-local Gemini AI preferences without modifying project dirty state."""
        updates: Dict[str, Any] = {}
        for gk in ("gemini_model", "gemini_fallback"):
            if gk in payload:
                updates[gk] = payload[gk]
        if updates:
            save_user_config(updates)
        return self._build_state()

    def _ask_save_path(self, default_name: str, file_type_label: str, ext: str) -> Optional[str]:
        if self._window is None:
            return None
        import webview
        res = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=default_name,
            file_types=(f"{file_type_label} (*{ext})",),
        )
        if not res:
            return None
        p = Path(res if isinstance(res, str) else res[0])
        if p.suffix.lower() != ext.lower():
            p = p.with_suffix(ext)
        return str(p)

    def export_excel_single(self, output_path: Optional[str] = None) -> Dict[str, Any]:
        hh = self.active_hh
        out = output_path or self._ask_save_path(f"ApGia_{hh.owner_name or 'HoDan'}.xlsx", "Excel Workbook", ".xlsx")
        if not out:
            return {"cancelled": True}
        try:
            hh_dict = self._prepare_household_export_dict(hh)
            proj_dict = self._prepare_project_export_dict()
            saved = create_compensation_excel(hh_dict, out, proj_dict)
            return {"cancelled": False, "path": str(saved)}
        except PermissionError:
            return {"cancelled": False, "error": f"File '{Path(out).name}' đang được mở trong Excel. Vui lòng đóng file rồi xuất lại."}
        except (OSError, ValueError) as exc:
            logger.exception("Export Excel single failed")
            return {"cancelled": False, "error": f"Không thể xuất Excel: {exc}"}

    def set_auto_check_updates(self, enabled: bool) -> Dict[str, Any]:
        save_user_config({"auto_check_updates": bool(enabled)})
        return {"ok": True, "auto_check_updates": bool(enabled)}

    def check_for_updates_now(self) -> Dict[str, Any]:
        """Trigger a manual foreground update check + download in a background thread."""
        t = threading.Thread(
            target=self._updater.check_and_download,
            kwargs={"silent": False},
            daemon=True,
        )
        t.start()
        return {"ok": True, "status": self._updater.get_status()}

    def restart_to_update(self) -> Dict[str, Any]:
        """Flush active project, remember reopen path, launch verified updater, and exit."""
        if self.is_dirty and self.current_project_file:
            self._cancel_autosave()
            if not self._do_autosave():
                return {"ok": False, "error": "Không lưu được hồ sơ hiện tại trước khi cập nhật."}
        reopen_path = str(self.current_project_file) if self.current_project_file else ""
        if reopen_path:
            save_user_config({"pending_reopen_file": reopen_path})
        res = self._updater.launch_downloaded_update(reopen_file=reopen_path)
        if not res.get("ok"):
            if reopen_path:
                save_user_config({"pending_reopen_file": ""})
            return res
        self._updater.stop()
        win = self._window
        if win is not None:
            threading.Timer(0.25, lambda: win.destroy()).start()
        return res

    def export_excel_project(self, output_path: Optional[str] = None) -> Dict[str, Any]:
        out = output_path or self._ask_save_path("ApGia_ToanDuAn.xlsx", "Excel Workbook", ".xlsx")
        if not out:
            return {"cancelled": True}
        try:
            hh_dicts = [self._prepare_household_export_dict(h) for h in self.project.households]
            proj_dict = self._prepare_project_export_dict()
            saved = create_project_multi_sheet_excel(
                {"project_info": proj_dict, "households": hh_dicts}, out
            )
            return {"cancelled": False, "path": str(saved)}
        except PermissionError:
            return {"cancelled": False, "error": f"File '{Path(out).name}' đang được mở trong Excel. Vui lòng đóng file rồi xuất lại."}
        except (OSError, ValueError) as exc:
            logger.exception("Export Excel project failed")
            return {"cancelled": False, "error": f"Không thể xuất Excel toàn dự án: {exc}"}

    # ------------------------------------------------------------------
    # Project QC Checker (Soát lỗi toàn dự án)
    # ------------------------------------------------------------------
    def run_project_qc(self) -> Dict[str, Any]:
        """Run quality control checks across all households in the active project."""
        return _run_project_qc(self.project)

    def set_qc_issue_dismissed(self, issue_key: str, dismissed: bool = True) -> Dict[str, Any]:
        """Mark or unmark a specific QC issue key as acknowledged/dismissed."""
        key = str(issue_key or "").strip()
        if not key:
            return {"ok": False, "error": "Thiếu mã cảnh báo."}
        keys = [str(k) for k in (self.project.qc_dismissed_keys or []) if str(k).strip()]
        changed = False
        if dismissed:
            if key not in keys:
                keys.append(key)
                changed = True
        else:
            if key in keys:
                keys = [k for k in keys if k != key]
                changed = True
        if changed:
            self.project.qc_dismissed_keys = keys
            self._mark_dirty()
        return {
            "ok": True,
            "qc": _run_project_qc(self.project),
            "state": self._build_state(),
        }

    def clear_qc_dismissed(self) -> Dict[str, Any]:
        """Restore all previously dismissed QC issues."""
        if self.project.qc_dismissed_keys:
            self.project.qc_dismissed_keys = []
            self._mark_dirty()
        return {
            "ok": True,
            "qc": _run_project_qc(self.project),
            "state": self._build_state(),
        }
