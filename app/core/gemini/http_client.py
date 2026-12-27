"""HTTP client for Gemini REST generateContent with retries, key rotation, fallback, and cancellation."""
from __future__ import annotations

import base64
import json
import logging
import mimetypes
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from core.auto_matcher import MatchResult
from core.calculator import format_quantity
from core.gemini.config import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_SEED,
    DEPRECATED_MODEL_REPLACEMENTS,
    FALLBACK_MODELS,
    GeminiCancelledError,
    MAX_INLINE_B64_BYTES,
    MAX_INLINE_BYTES,
    UsageSummary,
    _thinking_config_for_model,
)
from core.gemini.pdf_batches import (
    compress_pdf_bytes,
    merge_step1_batches,
    normalize_batch_page_num,
    same_boundary_item,
    split_pdf_into_batches,
)
from core.gemini.prompts import (
    SCHEMA_STEP1,
    SCHEMA_STEP2,
    SYSTEM_STEP1,
    SYSTEM_STEP2,
    build_catalog_prompt_text,
)
from data.catalog_repo import CatalogRepository

logger = logging.getLogger(__name__)


class GeminiApiClient:
    """HTTP client for Gemini REST generateContent with retries, key rotation, fallback, and cancellation."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        enable_fallback: bool = True,
        usd_vnd_rate: float = 25500.0,
        session: Optional[requests.Session] = None,
        api_keys: Optional[List[str]] = None,
    ) -> None:
        ordered_keys: List[str] = []
        for k in ([api_key] + list(api_keys or [])):
            ks = str(k or "").strip()
            if ks and ks not in ordered_keys:
                ordered_keys.append(ks)
        self._api_keys: List[str] = ordered_keys
        self._key_index: int = 0
        self.api_key = ordered_keys[0] if ordered_keys else ""
        raw_model = str(model or DEFAULT_GEMINI_MODEL).strip()
        self.model = DEPRECATED_MODEL_REPLACEMENTS.get(raw_model, raw_model)
        self.enable_fallback = bool(enable_fallback)
        self.usd_vnd_rate = float(usd_vnd_rate or 25500.0)
        self._owns_session = session is None
        self._session = session or requests.Session()
        self._key_lock = threading.Lock()
        self._sessions_lock = threading.Lock()
        self._active_sessions: set[requests.Session] = set()

    def _acquire_session(self) -> Tuple[requests.Session, bool]:
        if not self._owns_session:
            return self._session, False
        with self._sessions_lock:
            if self._session is None:
                self._session = requests.Session()
            self._active_sessions.add(self._session)
            return self._session, False

    def _release_session(self, sess: requests.Session, is_ephemeral: bool) -> None:
        if not is_ephemeral:
            return
        with self._sessions_lock:
            self._active_sessions.discard(sess)
        try:
            sess.close()
        except Exception:
            pass

    def abort(self) -> None:
        """Close any active HTTP sessions to help unblock in-flight requests on cancel."""
        with self._sessions_lock:
            sessions = list(self._active_sessions)
            self._active_sessions.clear()
            if self._owns_session:
                self._session = None
        for sess in sessions:
            try:
                sess.close()
            except Exception:
                pass

    def close(self) -> None:
        self.abort()
        if self._owns_session and self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass

    def __enter__(self) -> "GeminiApiClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _rotate_api_key(
        self,
        reason: str,
        on_status: Optional[Callable[[str], None]] = None,
        failed_key: Optional[str] = None,
    ) -> bool:
        with self._key_lock:
            if failed_key is not None and self.api_key != failed_key:
                # Another parallel worker already rotated away from the failed key.
                return True
            if self._key_index + 1 < len(self._api_keys):
                self._key_index += 1
                self.api_key = self._api_keys[self._key_index]
                idx_display = self._key_index + 1
                total_keys = len(self._api_keys)
            else:
                return False
        if on_status:
            on_status(f"{reason} — tự động chuyển sang API Key #{idx_display}/{total_keys}…")
        return True

    def _sleep_cancelable(self, seconds: float, cancel_event: Optional[threading.Event]) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cancel_event is not None and cancel_event.is_set():
                raise GeminiCancelledError("Đã dừng theo yêu cầu.")
            time.sleep(min(0.25, max(0.0, end - time.monotonic())))

    def call_generate_content(
        self,
        body: Dict[str, Any],
        on_status: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        task_label: str = "đang xử lý",
        thinking_level: Optional[str] = None,
        max_attempts: Optional[int] = None,
        max_elapsed_sec: float = 540.0,
        read_timeout: float = 120.0,
    ) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        if not self.api_key:
            raise ValueError("Chưa nhập API key Gemini (mở Cài đặt API Key để nhập).")

        chain = [self.model]
        if self.enable_fallback:
            chain.extend(m for m in FALLBACK_MODELS if m != self.model)

        mi = 0
        consecutive_errors = 0
        round_idx = 0
        attempt = 0
        attempt_limit = max_attempts if max_attempts is not None else max(12, 4 * max(1, len(self._api_keys)), 3 * len(chain))
        last_err: Optional[Exception] = None
        t_start = time.monotonic()

        while attempt < attempt_limit:
            if cancel_event is not None and cancel_event.is_set():
                raise GeminiCancelledError("Đã dừng theo yêu cầu.")
            remaining = max_elapsed_sec - (time.monotonic() - t_start)
            if remaining <= 1.0:
                break
            model = chain[mi]
            attempt += 1
            if on_status:
                msg = f"Đang thử lại với {model} (lần {attempt})…" if attempt > 1 else f"Gemini ({model}) {task_label}…"
                on_status(msg)

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            req_body = body
            t_cfg = _thinking_config_for_model(model, thinking_level)
            if t_cfg is not None:
                req_body = {
                    **body,
                    "generationConfig": {**body.get("generationConfig", {}), "thinkingConfig": t_cfg},
                }
            conn_timeout = min(15.0, max(3.0, remaining))
            eff_read_timeout = min(float(read_timeout), max(5.0, remaining))
            with self._key_lock:
                current_key = self.api_key
            sess, is_ephemeral = self._acquire_session()
            try:
                resp = sess.post(
                    url,
                    headers={"Content-Type": "application/json", "x-goog-api-key": current_key},
                    json=req_body,
                    timeout=(conn_timeout, eff_read_timeout),
                )
            except requests.RequestException as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise GeminiCancelledError("Đã dừng theo yêu cầu.") from exc
                last_err = RuntimeError(f"Không kết nối được tới Gemini ({model}): {exc}")
                rem_after = max_elapsed_sec - (time.monotonic() - t_start)
                if rem_after <= 1.0:
                    break
                if len(chain) > 1:
                    mi = (mi + 1) % len(chain)
                    if on_status:
                        on_status(f"{model} phản hồi chậm/lỗi mạng — chuyển sang {chain[mi]}…")
                    self._sleep_cancelable(min(1.5, rem_after), cancel_event)
                else:
                    self._sleep_cancelable(min(12.0, 3.0 * attempt, rem_after), cancel_event)
                continue
            finally:
                self._release_session(sess, is_ephemeral)

            if resp.status_code == 200:
                payload = resp.json()
                candidates = payload.get("candidates") or []
                cand = candidates[0] if candidates else {}
                parts = (cand.get("content") or {}).get("parts") or []
                text_out = "".join(p.get("text", "") for p in parts if p.get("text") and not p.get("thought")).strip()
                if text_out.startswith("```"):
                    text_out = re.sub(r"^```(?:json)?\s*", "", text_out)
                    text_out = re.sub(r"\s*```$", "", text_out).strip()
                if not text_out:
                    reason = cand.get("finishReason", "không rõ")
                    last_err = RuntimeError(f"Gemini không trả kết quả ({reason}).")
                    if attempt < attempt_limit and len(chain) > 1:
                        mi = (mi + 1) % len(chain)
                        if on_status:
                            on_status(f"{model} trả kết quả rỗng ({reason}) — thử lại với {chain[mi]}…")
                        continue
                    raise last_err
                try:
                    parsed = json.loads(text_out)
                except json.JSONDecodeError as exc:
                    last_err = RuntimeError(f"Gemini trả JSON không hợp lệ (có thể bị cắt do quá dài): {exc}")
                    if attempt < attempt_limit and len(chain) > 1:
                        mi = (mi + 1) % len(chain)
                        if on_status:
                            on_status(f"{model} trả JSON không hợp lệ — thử lại với {chain[mi]}…")
                        continue
                    raise last_err from exc
                usage = payload.get("usageMetadata") or {}
                used_model = str(payload.get("modelVersion") or model)
                return parsed, usage, used_model

            err_msg = resp.text[:400]
            try:
                err_msg = resp.json().get("error", {}).get("message", err_msg)
            except Exception:
                pass
            last_err = RuntimeError(f"Gemini báo lỗi {resp.status_code}: {err_msg}")

            if resp.status_code in (400, 401, 403):
                if re.search(r"api.?key|permission|quota", err_msg, re.IGNORECASE):
                    if self._rotate_api_key(f"Key lỗi ({resp.status_code})", on_status, failed_key=current_key):
                        consecutive_errors = 0
                        continue
                    raise RuntimeError(f"API key Gemini không hợp lệ hoặc chưa được cấp quyền.\n{err_msg}")
                raise last_err
            if resp.status_code == 404 and len(chain) > 1:
                chain.pop(mi)
                if mi >= len(chain):
                    mi = 0
                consecutive_errors = 0
                if on_status:
                    on_status(f"Model {model} không khả dụng (404) — chuyển sang {chain[mi]}…")
                continue
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise last_err

            if attempt >= attempt_limit:
                break
            rem_after = max_elapsed_sec - (time.monotonic() - t_start)
            if rem_after <= 2.0:
                break

            if resp.status_code == 429:
                if self._rotate_api_key("API Key hết hạn mức (429)", on_status, failed_key=current_key):
                    consecutive_errors = 0
                    continue
                if len(chain) > 1:
                    next_mi = (mi + 1) % len(chain)
                    if next_mi != 0:
                        mi = next_mi
                        consecutive_errors = 0
                        if on_status:
                            on_status(f"{model} hết hạn mức (HTTP 429) — chuyển sang {chain[mi]}…")
                        self._sleep_cancelable(min(1.0, rem_after), cancel_event)
                        continue
                    mi = 0
                    round_idx += 1
                    consecutive_errors = 0
                    wait_s = min(30.0, 10.0 * (2 ** (round_idx - 1))) + random.uniform(0.5, 1.5)
                    if wait_s >= rem_after - 1.0:
                        break
                    if on_status:
                        on_status(f"Tất cả model đều hết hạn mức tạm thời (429) — thử lại từ {chain[mi]} sau {int(round(wait_s))}s…")
                    self._sleep_cancelable(wait_s, cancel_event)
                    continue

            if len(chain) > 1:
                next_mi = (mi + 1) % len(chain)
                if next_mi != 0:
                    mi = next_mi
                    consecutive_errors = 0
                    if on_status:
                        on_status(f"{model} quá tải (HTTP {resp.status_code}) — chuyển ngay sang {chain[mi]}…")
                    self._sleep_cancelable(min(1.5, rem_after), cancel_event)
                    continue
                mi = 0
                round_idx += 1
                consecutive_errors = 0
                wait_s = min(30.0, 5.0 * (2 ** (round_idx - 1))) + random.uniform(0.5, 1.5)
                if wait_s >= rem_after - 1.0:
                    break
                if on_status:
                    on_status(f"Google đang quá tải ({model}, HTTP {resp.status_code}) — chờ {int(round(wait_s))}s rồi thử lại từ {chain[mi]}…")
                self._sleep_cancelable(wait_s, cancel_event)
                continue

            consecutive_errors += 1
            wait_s = min(30.0, 4.0 * (2 ** (consecutive_errors - 1))) + random.uniform(0.5, 1.5)
            if resp.status_code == 429:
                wait_s = max(wait_s, 10.0)
            if wait_s >= rem_after - 1.0:
                break
            if on_status:
                on_status(f"Google đang quá tải ({model}, HTTP {resp.status_code}) — thử lại sau {int(round(wait_s))}s…")
            self._sleep_cancelable(wait_s, cancel_event)

        raise last_err or RuntimeError("Không thể nhận phản hồi từ Gemini API.")

    def _compress_pdf_bytes(
        self,
        raw_bytes: bytes,
        dpi: int,
        jpg_quality: int,
        cancel_event: Optional[threading.Event] = None,
    ) -> bytes:
        return compress_pdf_bytes(raw_bytes, dpi=dpi, jpg_quality=jpg_quality, cancel_event=cancel_event)

    def _split_pdf_into_batches(
        self,
        raw_bytes: bytes,
        batch_pages: int = 4,
        dpi: int = 125,
        jpg_quality: int = 74,
        cancel_event: Optional[threading.Event] = None,
    ) -> List[Tuple[int, int, bool, bytes]]:
        return split_pdf_into_batches(
            raw_bytes,
            batch_pages=batch_pages,
            dpi=dpi,
            jpg_quality=jpg_quality,
            cancel_event=cancel_event,
        )

    @staticmethod
    def _normalize_batch_page_num(
        raw_page: Any, start_page: int, page_count: int, has_overlap: bool = False
    ) -> Optional[int]:
        return normalize_batch_page_num(raw_page, start_page, page_count, has_overlap=has_overlap)

    @staticmethod
    def _same_boundary_item(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        return same_boundary_item(a, b)

    def _merge_step1_batches(
        self,
        batch_outputs: List[Tuple[int, int, bool, Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Merge ordered (start_page, end_page, has_overlap, step1_dict) batches into one Step 1 payload."""
        return merge_step1_batches(batch_outputs)

    def extract_bbkd_from_file(
        self,
        file_path: Path,
        repo: CatalogRepository,
        on_status: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[Dict[str, Any], UsageSummary]:
        p = Path(file_path)
        if not p.exists():
            raise FileNotFoundError(f"Không tìm thấy file: {p}")
        orig_bytes = p.read_bytes()
        raw_bytes = orig_bytes
        catalog_text = build_catalog_prompt_text(repo)
        t0 = time.monotonic()

        if p.suffix.lower() == ".pdf" and len(raw_bytes) > MAX_INLINE_BYTES:
            # Estimate page count upfront to avoid rendering huge PDFs 2-3 times redundantly
            pdf_page_count = 0
            try:
                import fitz
                with fitz.open(stream=orig_bytes, filetype="pdf") as _doc:
                    pdf_page_count = len(_doc)
            except Exception:
                pdf_page_count = 0

            if pdf_page_count >= 22:
                tiers: Tuple[Tuple[int, int], ...] = ()  # Go straight to batch splitting
            elif len(orig_bytes) > 26 * 1024 * 1024 or pdf_page_count >= 14:
                tiers = ((115, 65),)
            else:
                tiers = ((150, 75), (115, 65))

            for tier_idx, (dpi, quality) in enumerate(tiers, start=1):
                if len(raw_bytes) <= MAX_INLINE_BYTES:
                    break
                try:
                    if on_status:
                        on_status(f"File PDF lớn — đang tự động nén mức {tier_idx} ({dpi} DPI) để gửi Gemini…")
                    raw_bytes = self._compress_pdf_bytes(orig_bytes, dpi=dpi, jpg_quality=quality, cancel_event=cancel_event)
                except GeminiCancelledError:
                    raise
                except Exception as exc:
                    logger.warning("Không nén được PDF mức %d: %s", tier_idx, exc)
                    break

        if p.suffix.lower() == ".pdf" and len(raw_bytes) > MAX_INLINE_BYTES:
            # Split from orig_bytes so handwritten scans are never lossily re-encoded multiple times
            batches = self._split_pdf_into_batches(
                orig_bytes, batch_pages=10, dpi=115, jpg_quality=65, cancel_event=cancel_event
            )
            if len(batches) > 1:
                max_workers = 1 if len(self._api_keys) <= 1 else min(len(self._api_keys), 3, len(batches))
                if on_status:
                    mode_txt = "tuần tự" if max_workers == 1 else "song song"
                    on_status(f"File PDF quá lớn sau khi nén — chia thành {len(batches)} lô ({mode_txt})…")
                summary = UsageSummary()
                lock = threading.Lock()
                done_cnt = [0]
                batch_results: List[Optional[Tuple[int, int, bool, Dict[str, Any]]]] = [None] * len(batches)

                def _run_batch(b_idx: int, start_p: int, end_p: int, has_overlap: bool, b_bytes: bytes) -> None:
                    if cancel_event is not None and cancel_event.is_set():
                        raise GeminiCancelledError("Đã dừng theo yêu cầu.")
                    if b_idx > 0:
                        self._sleep_cancelable(1.2, cancel_event)
                    b64_chunk = base64.b64encode(b_bytes).decode("ascii")
                    if len(b64_chunk) > MAX_INLINE_B64_BYTES:
                        raise ValueError(
                            f"Lô trang {start_p}-{end_p} vượt giới hạn 19 MB của Gemini — vui lòng giảm DPI scan."
                        )
                    pdf_pages = (end_p - start_p + 1) + (1 if has_overlap else 0)
                    if has_overlap:
                        page_hint = (
                            f"File đính kèm gồm {pdf_pages} trang (tương ứng trang {start_p - 1}..{end_p} của biên bản). "
                            f"CHÚ Ý: Trang 1 của file đính kèm chỉ là trang ngữ cảnh từ phần trước — KHÔNG trích xuất các mục đã trọn vẹn ở trang 1; "
                            f"chỉ trích xuất các mục ở trang 2..{pdf_pages}, hoặc nếu mục bắt đầu ở cuối trang 1 mà phần KT/khối lượng vắt sang trang 2 thì gộp đầy đủ nội dung và khối lượng. "
                            f"Trường 'trang' ghi số thứ tự trang trong file đính kèm này (1..{pdf_pages}). Trả về JSON theo schema."
                        )
                    else:
                        page_hint = (
                            f"File đính kèm gồm các trang 1 đến {pdf_pages} của biên bản kiểm đếm. "
                            f"Đọc toàn bộ hạng mục trong các trang này và ghi số trang (1..{pdf_pages}) vào trường 'trang'. "
                            f"Trả về JSON theo schema."
                        )
                    body = {
                        "systemInstruction": {"parts": [{"text": SYSTEM_STEP1}]},
                        "contents": [
                            {
                                "role": "user",
                                "parts": [
                                    {"text": catalog_text},
                                    {"inlineData": {"mimeType": "application/pdf", "data": b64_chunk}},
                                    {"text": page_hint},
                                ],
                            }
                        ],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "responseSchema": SCHEMA_STEP1,
                            "maxOutputTokens": 65536,
                            "seed": DEFAULT_SEED,
                        },
                    }
                    data, usage_meta, used_model = self.call_generate_content(
                        body,
                        on_status=lambda m: on_status(f"{m} (lô trang {start_p}-{end_p})") if on_status else None,
                        cancel_event=cancel_event,
                        task_label=f"đang đọc trang {start_p}-{end_p}",
                        thinking_level="MINIMAL",
                    )
                    with lock:
                        summary.add(usage_meta, used_model, self.usd_vnd_rate)
                        batch_results[b_idx] = (start_p, end_p, has_overlap, data)
                        done_cnt[0] += 1

                pool = ThreadPoolExecutor(max_workers=max_workers)
                futs = [
                    pool.submit(_run_batch, idx, sp, ep, ov, bb)
                    for idx, (sp, ep, ov, bb) in enumerate(batches)
                ]
                failed = False
                try:
                    for fut in futs:
                        fut.result()
                except Exception:
                    failed = True
                    raise
                finally:
                    pool.shutdown(wait=not failed, cancel_futures=True)

                summary.elapsed_sec = time.monotonic() - t0
                ordered = [r for r in batch_results if r is not None]
                return self._merge_step1_batches(ordered), summary

        mime, _ = mimetypes.guess_type(str(p))
        if not mime:
            mime = "application/pdf" if p.suffix.lower() == ".pdf" else "image/jpeg"
        b64_data = base64.b64encode(raw_bytes).decode("ascii")
        if len(b64_data) > MAX_INLINE_B64_BYTES:
            raise ValueError("File sau mã hóa vượt giới hạn 19 MB của Gemini — vui lòng nén PDF hoặc giảm DPI scan (150 DPI).")

        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_STEP1}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": catalog_text},
                        {"inlineData": {"mimeType": mime, "data": b64_data}},
                        {"text": "Đọc toàn bộ biên bản kiểm đếm ở file đính kèm và trả về JSON theo schema."},
                    ],
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": SCHEMA_STEP1,
                "maxOutputTokens": 65536,
                "seed": DEFAULT_SEED,
            },
        }
        data, usage_meta, used_model = self.call_generate_content(
            body,
            on_status=on_status,
            cancel_event=cancel_event,
            task_label="đang đọc biên bản & chọn mã",
            thinking_level="MINIMAL",
        )
        summary = UsageSummary(elapsed_sec=time.monotonic() - t0)
        summary.add(usage_meta, used_model, self.usd_vnd_rate)
        return data, summary

    def select_adjustments_batch(
        self,
        results: List[MatchResult],
        repo: CatalogRepository,
        on_status: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[Dict[int, List[Dict[str, Any]]], UsageSummary]:
        """Step 2: For items that have allowed DC* adjustments, ask Gemini (text-only) to pick exact DC codes."""
        eligible: List[Tuple[int, MatchResult, Dict[str, Any], List[Dict[str, Any]]]] = []
        for idx, res in enumerate(results):
            blk = res.block
            if not blk or not blk.code or blk.section == "I":
                continue
            cat_item = repo.get_item_by_code(blk.code)
            if not cat_item or cat_item.get("pl") == "PL02":
                continue
            avail = repo.adjs_by_item_code.get(blk.code, [])
            if avail:
                eligible.append((idx, res, cat_item, avail))

        summary = UsageSummary()
        adj_map: Dict[int, List[Dict[str, Any]]] = {}
        if not eligible:
            return adj_map, summary

        chunk_size = 35
        chunks = [eligible[i : i + chunk_size] for i in range(0, len(eligible), chunk_size)]
        t0 = time.monotonic()
        lock = threading.Lock()
        done_chunks = [0]

        def _run_chunk(
            chunk_idx: int,
            chunk: List[Tuple[int, MatchResult, Dict[str, Any], List[Dict[str, Any]]]],
        ) -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise GeminiCancelledError("Đã dừng theo yêu cầu.")
            blocks_txt: List[str] = []
            for local_i, (_, res, cat_item, avail) in enumerate(chunk, 1):
                raw = res.raw_item or {}
                ten = str(raw.get("ten_tai_san") or raw.get("noi_dung") or "").strip()
                qc = str(raw.get("quy_cach_kich_thuoc") or raw.get("kich_thuoc") or "").strip()
                kl_str = res.display_qty_expr or format_quantity(res.display_qty)
                lines = [
                    f"### HM {local_i}",
                    f"Biên bản ghi: {ten}" + (f" | Quy cách: {qc}" if qc else ""),
                    f"Khối lượng: {kl_str} {res.display_unit}",
                    f"Mã đơn giá: {cat_item['code']} — Mô tả gốc: {cat_item['name']} ({int(cat_item['price']):,} đ/{cat_item['unit']})",
                    "Điều chỉnh được phép:",
                ]
                for a in avail:
                    val_desc = a.get("raw_price") or f"{a.get('price', 0):,.0f}"
                    lines.append(f"  {a['code']} | {a['name']} | {val_desc}")
                blocks_txt.append("\n".join(lines))

            prompt_txt = "Danh sách hạng mục cần xét tăng/giảm:\n\n" + "\n\n".join(blocks_txt)
            body = {
                "systemInstruction": {"parts": [{"text": SYSTEM_STEP2}]},
                "contents": [{"role": "user", "parts": [{"text": prompt_txt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseSchema": SCHEMA_STEP2,
                    "maxOutputTokens": 32768,
                    "seed": DEFAULT_SEED,
                },
            }
            data, usage_meta, used_model = self.call_generate_content(
                body,
                on_status=lambda m: on_status(f"{m} (lô {chunk_idx + 1}/{len(chunks)})") if on_status else None,
                cancel_event=cancel_event,
                task_label="đang xét điều chỉnh tăng/giảm",
                thinking_level="LOW",
                max_attempts=4,
                max_elapsed_sec=90.0,
                read_timeout=45.0,
            )
            with lock:
                summary.add(usage_meta, used_model, self.usd_vnd_rate)
                for entry in data.get("ket_qua") or []:
                    hm_i = int(entry.get("hm") or 0) - 1
                    if 0 <= hm_i < len(chunk):
                        orig_idx = chunk[hm_i][0]
                        adj_map[orig_idx] = list(entry.get("dieu_chinh") or [])
                done_chunks[0] += 1

        max_workers = min(max(2, len(self._api_keys)), 3, len(chunks))
        pool = ThreadPoolExecutor(max_workers=max_workers)
        futs = [pool.submit(_run_chunk, idx, ch) for idx, ch in enumerate(chunks)]
        failed = False
        try:
            for fut in futs:
                fut.result()
        except Exception:
            failed = True
            raise
        finally:
            pool.shutdown(wait=not failed, cancel_futures=True)

        summary.elapsed_sec = time.monotonic() - t0
        return adj_map, summary
