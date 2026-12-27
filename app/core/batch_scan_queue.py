"""
Batch Scan Queue manager for multi-household BBKĐ scanning.

Processes a queue of PDF/image files sequentially (1 file at a time) in a
background thread with atomic JSON checkpoint persistence per project so
interrupted runs (network loss, API quota exhaustion, app restart) resume
seamlessly without re-scanning completed households.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.auto_matcher import MatchResult
from core.gemini_client import GeminiCancelledError
from core.models import MainItemBlock
from core.serializers import atomic_replace_with_retry
from persistence.paths import get_user_data_dir

logger = logging.getLogger(__name__)


def _serialize_match_result(res: MatchResult) -> Dict[str, Any]:
    return {
        "raw_item": dict(res.raw_item or {}),
        "block": res.block.to_dict() if res.block is not None else None,
        "confidence": float(res.confidence or 0.0),
        "explanation": str(res.explanation or ""),
        "review_reason": str(res.review_reason or ""),
        "needs_review": bool(res.needs_review),
        "reviewed": bool(res.reviewed),
        "display_stt": str(res.display_stt or ""),
        "display_name": str(res.display_name or ""),
        "display_unit": str(res.display_unit or ""),
        "display_qty": float(res.display_qty or 0.0),
        "display_qty_expr": str(res.display_qty_expr or ""),
        "display_price": float(res.display_price or 0.0),
        "display_line_amount": float(res.display_line_amount or 0.0),
        "display_adjustment_amount": float(res.display_adjustment_amount or 0.0),
        "source_page": res.source_page,
        "source_y": res.source_y,
        "source_y_top": res.source_y_top,
        "source_y_bottom": res.source_y_bottom,
    }


def deserialize_match_results(
    items_data: List[Dict[str, Any]],
    default_house_coefficient: float = 1.1,
) -> List[MatchResult]:
    results: List[MatchResult] = []
    for entry in items_data or []:
        if not isinstance(entry, dict):
            continue
        blk_dict = entry.get("block")
        blk = MainItemBlock.from_dict(blk_dict, default_house_coefficient) if isinstance(blk_dict, dict) else None
        results.append(
            MatchResult(
                raw_item=dict(entry.get("raw_item") or {}),
                block=blk,
                confidence=float(entry.get("confidence", 0.0) or 0.0),
                explanation=str(entry.get("explanation") or ""),
                review_reason=str(entry.get("review_reason") or ""),
                reviewed=bool(entry.get("reviewed", False)),
                display_stt=str(entry.get("display_stt") or ""),
                display_name=str(entry.get("display_name") or ""),
                display_unit=str(entry.get("display_unit") or ""),
                display_qty=float(entry.get("display_qty", 0.0) or 0.0),
                display_qty_expr=str(entry.get("display_qty_expr") or ""),
                display_price=float(entry.get("display_price", 0.0) or 0.0),
                display_line_amount=float(entry.get("display_line_amount", 0.0) or 0.0),
                display_adjustment_amount=float(entry.get("display_adjustment_amount", 0.0) or 0.0),
                source_page=entry.get("source_page"),
                source_y=entry.get("source_y"),
                source_y_top=entry.get("source_y_top"),
                source_y_bottom=entry.get("source_y_bottom"),
            )
        )
    return results


@dataclass
class BatchQueueItem:
    file_path: str
    file_name: str = ""
    item_id: str = field(default_factory=lambda: f"bq_{uuid.uuid4().hex[:10]}")
    status: str = "pending"  # pending | scanning | ready | applied | error | cancelled
    status_message: str = "Chờ quét"
    owner_name: str = ""
    general_info: Dict[str, Any] = field(default_factory=dict)
    results_data: List[Dict[str, Any]] = field(default_factory=list)
    item_count: int = 0
    needs_review_count: int = 0
    usage_vnd: int = 0
    applied_household_id: str = ""
    applied_household_name: str = ""
    updated_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        if not self.file_name and self.file_path:
            self.file_name = Path(self.file_path).name

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "file_path": self.file_path,
            "file_name": self.file_name,
            "status": self.status,
            "status_message": self.status_message,
            "owner_name": self.owner_name or Path(self.file_path).stem,
            "item_count": self.item_count,
            "needs_review_count": self.needs_review_count,
            "usage_vnd": self.usage_vnd,
            "applied_household_id": self.applied_household_id,
            "applied_household_name": self.applied_household_name,
        }

    def to_checkpoint_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "file_path": self.file_path,
            "file_name": self.file_name,
            "status": self.status,
            "status_message": self.status_message,
            "owner_name": self.owner_name,
            "general_info": self.general_info,
            "results_data": self.results_data,
            "item_count": self.item_count,
            "needs_review_count": self.needs_review_count,
            "usage_vnd": self.usage_vnd,
            "applied_household_id": self.applied_household_id,
            "applied_household_name": self.applied_household_name,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_checkpoint_dict(cls, data: Dict[str, Any]) -> "BatchQueueItem":
        status = str(data.get("status") or "pending")
        status_msg = str(data.get("status_message") or "")
        # Recover interrupted scans cleanly as pending so user can resume
        if status == "scanning":
            status = "pending"
            status_msg = "Tạm dừng trước đó — sẵn sàng quét tiếp"
        return cls(
            item_id=str(data.get("item_id") or f"bq_{uuid.uuid4().hex[:10]}"),
            file_path=str(data.get("file_path") or ""),
            file_name=str(data.get("file_name") or ""),
            status=status,
            status_message=status_msg,
            owner_name=str(data.get("owner_name") or ""),
            general_info=dict(data.get("general_info") or {}),
            results_data=list(data.get("results_data") or []),
            item_count=int(data.get("item_count", 0) or 0),
            needs_review_count=int(data.get("needs_review_count", 0) or 0),
            usage_vnd=int(data.get("usage_vnd", 0) or 0),
            applied_household_id=str(data.get("applied_household_id") or ""),
            applied_household_name=str(data.get("applied_household_name") or ""),
            updated_at=float(data.get("updated_at", time.time()) or time.time()),
        )


ScanFn = Callable[
    [Path, Callable[[str], None], threading.Event],
    Tuple[Dict[str, Any], List[MatchResult], int],
]


class BatchScanQueueManager:
    """Thread-safe sequential batch scanner with atomic per-project checkpointing."""

    def __init__(
        self,
        scan_fn: ScanFn,
        on_update: Optional[Callable[[Dict[str, Any]], None]] = None,
        checkpoint_dir: Optional[Path] = None,
    ) -> None:
        self._scan_fn = scan_fn
        self._on_update = on_update
        self._checkpoint_dir = Path(checkpoint_dir) if checkpoint_dir else (get_user_data_dir() / "batch_queues")
        self._lock = threading.RLock()
        self._project_key: str = "unsaved_default"
        self._items: List[BatchQueueItem] = []
        self._running: bool = False
        self._cancel_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

    @staticmethod
    def compute_project_key(project_file: Optional[Path]) -> str:
        if not project_file:
            return "unsaved_default"
        try:
            norm = str(Path(project_file).resolve()).lower()
        except OSError:
            norm = str(project_file).lower()
        digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
        return f"proj_{digest}"

    def _checkpoint_path(self, key: Optional[str] = None) -> Path:
        return self._checkpoint_dir / f"{key or self._project_key}.json"

    def set_project(self, project_file: Optional[Path]) -> Dict[str, Any]:
        """Switch active checkpoint to match the currently open project."""
        new_key = self.compute_project_key(project_file)
        with self._lock:
            if new_key == self._project_key and self._items:
                return self.get_snapshot()
            self._cancel_event.set()
            self._project_key = new_key
            self._items = []
            self._load_checkpoint_locked()
            return self.get_snapshot()

    def _load_checkpoint_locked(self) -> None:
        p = self._checkpoint_path()
        if not p.exists():
            return
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("items"), list):
                self._items = [
                    BatchQueueItem.from_checkpoint_dict(d)
                    for d in raw["items"]
                    if isinstance(d, dict) and d.get("file_path")
                ]
        except Exception:
            logger.warning("Could not load batch queue checkpoint %s", p, exc_info=True)
            self._items = []

    def _save_checkpoint_locked(self) -> None:
        p = self._checkpoint_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "project_key": self._project_key,
                "updated_at": time.time(),
                "items": [it.to_checkpoint_dict() for it in self._items],
            }
            raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            fd, temp_name = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}-", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw_bytes)
                    f.flush()
                    os.fsync(f.fileno())
                atomic_replace_with_retry(temp_name, p)
            finally:
                if os.path.exists(temp_name):
                    try:
                        os.remove(temp_name)
                    except OSError:
                        pass
        except Exception:
            logger.warning("Could not save batch queue checkpoint %s", p, exc_info=True)

    def _emit_update(self) -> None:
        if self._on_update is None:
            return
        try:
            self._on_update(self.get_snapshot())
        except Exception:
            pass

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            counts = {"pending": 0, "scanning": 0, "ready": 0, "applied": 0, "error": 0, "cancelled": 0}
            total_vnd = 0
            for it in self._items:
                counts[it.status] = counts.get(it.status, 0) + 1
                total_vnd += int(it.usage_vnd or 0)
            return {
                "project_key": self._project_key,
                "running": self._running,
                "total": len(self._items),
                "counts": counts,
                "total_usage_vnd": total_vnd,
                "items": [it.to_summary_dict() for it in self._items],
            }

    def add_files(self, file_paths: List[str]) -> Dict[str, Any]:
        with self._lock:
            existing_paths = {str(Path(it.file_path)).lower() for it in self._items}
            added = 0
            for fp in file_paths or []:
                s = str(fp or "").strip()
                if not s:
                    continue
                norm = str(Path(s)).lower()
                if norm in existing_paths:
                    continue
                self._items.append(BatchQueueItem(file_path=s))
                existing_paths.add(norm)
                added += 1
            if added:
                self._save_checkpoint_locked()
            snap = self.get_snapshot()
            snap["added"] = added
        self._emit_update()
        return snap

    def remove_item(self, item_id: str) -> Dict[str, Any]:
        with self._lock:
            self._items = [it for it in self._items if not (it.item_id == item_id and it.status != "scanning")]
            self._save_checkpoint_locked()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def clear_completed(self) -> Dict[str, Any]:
        with self._lock:
            self._items = [it for it in self._items if it.status != "applied"]
            self._save_checkpoint_locked()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def clear_all(self) -> Dict[str, Any]:
        with self._lock:
            if self._running:
                self._cancel_event.set()
            self._items = [it for it in self._items if it.status == "scanning"]
            self._save_checkpoint_locked()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def retry_failed(self) -> Dict[str, Any]:
        with self._lock:
            for it in self._items:
                if it.status in ("error", "cancelled"):
                    it.status = "pending"
                    it.status_message = "Chờ quét lại"
                    it.updated_at = time.time()
            self._save_checkpoint_locked()
        return self.start()

    def get_item(self, item_id: str) -> Optional[BatchQueueItem]:
        with self._lock:
            for it in self._items:
                if it.item_id == item_id:
                    return it
            return None

    def mark_applied(
        self,
        item_id: str,
        household_id: str,
        household_name: str,
        updated_results: Optional[List[MatchResult]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            for it in self._items:
                if it.item_id == item_id:
                    it.status = "applied"
                    it.applied_household_id = household_id
                    it.applied_household_name = household_name
                    it.status_message = f"Đã áp vào hộ: {household_name}"
                    if updated_results is not None:
                        it.results_data = [_serialize_match_result(r) for r in updated_results]
                        it.item_count = len(updated_results)
                    it.updated_at = time.time()
                    break
            self._save_checkpoint_locked()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def start(self) -> Dict[str, Any]:
        with self._lock:
            if self._running:
                return self.get_snapshot()
            has_pending = any(it.status == "pending" for it in self._items)
            if not has_pending:
                return self.get_snapshot()
            self._cancel_event.clear()
            self._running = True
            self._worker_thread = threading.Thread(
                target=self._run_worker,
                name="BatchScanQueueWorker",
                daemon=True,
            )
            self._worker_thread.start()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._cancel_event.set()
            snap = self.get_snapshot()
        self._emit_update()
        return snap

    def wait_until_idle(self, timeout: float = 10.0) -> bool:
        t = self._worker_thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        with self._lock:
            return not self._running

    def _run_worker(self) -> None:
        try:
            while True:
                if self._cancel_event.is_set():
                    break
                with self._lock:
                    target = next((it for it in self._items if it.status == "pending"), None)
                    if target is None:
                        break
                    target.status = "scanning"
                    target.status_message = "Đang khởi tạo quét AI…"
                    target.updated_at = time.time()
                    self._save_checkpoint_locked()
                    item_id = target.item_id
                    file_path = Path(target.file_path)
                self._emit_update()

                def _on_status(msg: str, _iid: str = item_id) -> None:
                    with self._lock:
                        cur = next((x for x in self._items if x.item_id == _iid), None)
                        if cur and cur.status == "scanning":
                            cur.status_message = str(msg or "")
                    self._emit_update()

                try:
                    if not file_path.exists():
                        raise FileNotFoundError(f"Không tìm thấy file: {file_path.name}")
                    general_info, results, usage_vnd = self._scan_fn(file_path, _on_status, self._cancel_event)
                    owner = str((general_info or {}).get("chu_ho") or "").strip() or file_path.stem
                    needs_rev = sum(
                        1
                        for r in results
                        if not r.reviewed and (r.needs_review or not (r.block and (r.block.code or r.block.price != 0)))
                    )
                    serialized = [_serialize_match_result(r) for r in results]
                    with self._lock:
                        cur = next((x for x in self._items if x.item_id == item_id), None)
                        if cur:
                            cur.status = "ready"
                            cur.owner_name = owner
                            cur.general_info = dict(general_info or {})
                            cur.results_data = serialized
                            cur.item_count = len(results)
                            cur.needs_review_count = needs_rev
                            cur.usage_vnd = int(usage_vnd or 0)
                            cur.status_message = f"Xong — {len(results)} mục ({needs_rev} cần soát)"
                            cur.updated_at = time.time()
                            self._save_checkpoint_locked()
                except GeminiCancelledError:
                    with self._lock:
                        cur = next((x for x in self._items if x.item_id == item_id), None)
                        if cur:
                            cur.status = "cancelled"
                            cur.status_message = "Đã tạm dừng bởi người dùng"
                            cur.updated_at = time.time()
                            self._save_checkpoint_locked()
                    self._emit_update()
                    break
                except Exception as exc:
                    logger.warning("Batch scan failed for %s: %s", file_path, exc)
                    with self._lock:
                        cur = next((x for x in self._items if x.item_id == item_id), None)
                        if cur:
                            cur.status = "error"
                            cur.status_message = str(exc) or "Lỗi quét không xác định"
                            cur.updated_at = time.time()
                            self._save_checkpoint_locked()
                self._emit_update()
        finally:
            with self._lock:
                self._running = False
            self._emit_update()
