"""
Headless Python <-> JavaScript bridge API for the pywebview Fluent UI.
Reuses 100% of core/, data/, export/, and persistence/ with zero PySide6 dependency.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.auto_matcher import MatchResult, synthesize_combined_item_name
from core.batch_scan_queue import BatchScanQueueManager
from core.gemini_client import GeminiApiClient
from core.matching.post_processors import append_display_suffixes
from core.models import AdjustmentItem, Household, MainItemBlock, ProjectData, is_sec_ii
from data.catalog_repo import CatalogRepository
from persistence.config_manager import add_recent_file
from persistence.paths import get_resource_path
from persistence.updater import UpdateManager
from web_ui.catalog_mixin import CatalogInspectorMixin
from web_ui.household_mixin import HouseholdAndRowsMixin
from web_ui.project_mixin import ProjectMixin
from web_ui.scan_mixin import ScanAndPdfMixin
from web_ui.settings_export_mixin import SettingsAndExportMixin
from web_ui.state_builder import StateBuilderMixin


def _default_catalog_path() -> str:
    return str(get_resource_path("data", "don_gia_2026.json"))


class WebViewBridge(
    StateBuilderMixin,
    ProjectMixin,
    HouseholdAndRowsMixin,
    CatalogInspectorMixin,
    ScanAndPdfMixin,
    SettingsAndExportMixin,
):
    """Exposed to JavaScript as `window.pywebview.api`."""

    def __init__(self, catalog_path: Optional[str] = None) -> None:
        self._window: Any = None
        self.repo = CatalogRepository(catalog_path or _default_catalog_path())
        self.project: ProjectData = ProjectData()
        self._ensure_active_household()
        self.current_project_file: Optional[Path] = None
        self.view: str = "start"  # "start" | "workspace"
        self.is_dirty: bool = False
        self.last_saved_time: str = ""
        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []
        self._max_undo: int = 60
        self._autosave_timer: Optional[threading.Timer] = None
        self._autosave_lock = threading.RLock()
        self._dirty_gen: int = 0
        self._pending_autosave_data: Optional[Dict[str, Any]] = None
        self._last_scan_results: List[MatchResult] = []
        self._last_scan_general_info: Dict[str, Any] = {}
        self._last_scan_file_path: Optional[Path] = None
        self._active_batch_item_id: str = ""
        self._scan_page_cache: OrderedDict[Tuple[str, int, int], str] = OrderedDict()
        self._pdf_page_count_cache: Dict[Tuple[str, int], int] = {}
        self._scan_cancel_event: threading.Event = threading.Event()
        self._active_gemini_client: Optional[GeminiApiClient] = None
        self._status_js_lock = threading.Lock()
        self._copied_block_dict: Optional[Dict[str, Any]] = None
        self._copied_adjs_list: List[Dict[str, Any]] = []
        self._last_backup_ts: float = 0.0
        self._updater = UpdateManager(on_status_change=self._push_update_status)
        self._batch_queue = BatchScanQueueManager(
            scan_fn=self._scan_single_file_for_batch,
            on_update=self._push_batch_queue_update,
        )

    def attach_window(self, window: Any) -> None:
        self._window = window

    def start_background_update_check(self, delay_sec: float = 5.0) -> None:
        self._updater.schedule_background_check(delay_sec=delay_sec)

    def _push_update_status(self, payload: Dict[str, Any]) -> None:
        if self._window is None:
            return
        try:
            js_payload = json.dumps(payload, ensure_ascii=False)
            with self._status_js_lock:
                self._window.evaluate_js(
                    f"window.onUpdateStatus && window.onUpdateStatus({js_payload});"
                )
        except Exception:
            pass

    def _push_batch_queue_update(self, snapshot: Dict[str, Any]) -> None:
        if self._window is None:
            return
        try:
            js_payload = json.dumps(snapshot, ensure_ascii=False)
            with self._status_js_lock:
                self._window.evaluate_js(
                    f"window.onBatchQueueUpdate && window.onBatchQueueUpdate({js_payload});"
                )
        except Exception:
            pass

    def _add_recent_file(self, path: Path, project_name: str) -> None:
        add_recent_file(path, project_name)

    def _ensure_active_household(self) -> Household:
        if not self.project.households:
            hh = Household(
                owner_name="Hộ dân số 1",
                owner_address="Tỉnh Hà Tĩnh",
                default_house_coefficient=self.project.he_so_nha_mac_dinh,
            )
            self.project.households.append(hh)
            self.project.active_household_id = hh.id
            return hh
        for hh in self.project.households:
            if hh.id == self.project.active_household_id:
                return hh
        self.project.active_household_id = self.project.households[0].id
        return self.project.households[0]

    @property
    def active_hh(self) -> Household:
        return self._ensure_active_household()

    def _find_block(self, block_id: str) -> Optional[MainItemBlock]:
        for b in self.active_hh.blocks:
            if b.id == block_id:
                return b
        return None

    def _find_adjustment(self, block: MainItemBlock, adj_id: str) -> Optional[AdjustmentItem]:
        try:
            idx = int(adj_id)
            if 0 <= idx < len(block.adjustments):
                return block.adjustments[idx]
        except (TypeError, ValueError):
            pass
        return None

    def _refresh_block_name_for_mode(self, block: MainItemBlock) -> None:
        if not is_sec_ii(block.section) or block.is_composite_parent:
            return
        if not isinstance(block.raw_item, dict) or not block.raw_item.get("name"):
            return
        base_name = str(block.raw_item["name"]).strip()
        if block.pricing_mode == 1:
            merged = [a for a in block.adjustments if block.is_adjustment_merged(a)]
            disp = synthesize_combined_item_name(block.raw_item, base_name, merged) if merged else base_name
            block.name = append_display_suffixes(block.code, disp, block.name, adjustments=block.adjustments)
        else:
            block.name = append_display_suffixes(block.code, base_name, block.name, adjustments=block.adjustments)
