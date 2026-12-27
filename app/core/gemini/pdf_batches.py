"""PDF compression, batch splitting, page normalization, and Step 1 batch merging helpers."""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Tuple

from core.gemini.config import GeminiCancelledError, MAX_INLINE_BYTES
from data.catalog_repo import remove_accents


def compress_pdf_bytes(
    raw_bytes: bytes,
    dpi: int,
    jpg_quality: int,
    cancel_event: Optional[threading.Event] = None,
) -> bytes:
    import fitz  # PyMuPDF

    src_doc = fitz.open(stream=raw_bytes, filetype="pdf")
    dst_doc = fitz.open()
    try:
        for page in src_doc:
            if cancel_event is not None and cancel_event.is_set():
                raise GeminiCancelledError("Đã dừng theo yêu cầu.")
            pix = page.get_pixmap(dpi=dpi)
            img_bytes = pix.tobytes("jpeg", jpg_quality=jpg_quality)
            new_page = dst_doc.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(page.rect, stream=img_bytes)
        return dst_doc.tobytes(deflate=True)
    finally:
        try:
            src_doc.close()
        except Exception:
            pass
        try:
            dst_doc.close()
        except Exception:
            pass


def split_pdf_into_batches(
    raw_bytes: bytes,
    batch_pages: int = 4,
    dpi: int = 125,
    jpg_quality: int = 74,
    cancel_event: Optional[threading.Event] = None,
) -> List[Tuple[int, int, bool, bytes]]:
    """Split a multi-page PDF into JPEG-PDF batches of (start_page, end_page, has_overlap, bytes).
    Batches after the first include 1 preceding context page so items split across a page break keep their qty.
    """
    import fitz  # PyMuPDF

    try:
        src_doc = fitz.open(stream=raw_bytes, filetype="pdf")
    except Exception:
        return []
    try:
        total_pages = len(src_doc)
        if total_pages <= batch_pages:
            return []
        batches: List[Tuple[int, int, bool, bytes]] = []
        for start_idx in range(0, total_pages, batch_pages):
            end_idx = min(total_pages, start_idx + batch_pages)
            has_overlap = start_idx > 0
            render_start = start_idx - 1 if has_overlap else start_idx
            dst_doc = fitz.open()
            try:
                for page_idx in range(render_start, end_idx):
                    if cancel_event is not None and cancel_event.is_set():
                        raise GeminiCancelledError("Đã dừng theo yêu cầu.")
                    page = src_doc[page_idx]
                    pix = page.get_pixmap(dpi=dpi)
                    img_bytes = pix.tobytes("jpeg", jpg_quality=jpg_quality)
                    new_page = dst_doc.new_page(width=page.rect.width, height=page.rect.height)
                    new_page.insert_image(page.rect, stream=img_bytes)
                batch_bytes = dst_doc.tobytes(deflate=True)
            finally:
                try:
                    dst_doc.close()
                except Exception:
                    pass
            if len(batch_bytes) > MAX_INLINE_BYTES:
                batch_bytes = compress_pdf_bytes(
                    batch_bytes, dpi=110, jpg_quality=65, cancel_event=cancel_event
                )
            batches.append((start_idx + 1, end_idx, has_overlap, batch_bytes))
        return batches
    finally:
        try:
            src_doc.close()
        except Exception:
            pass


def normalize_batch_page_num(
    raw_page: Any, start_page: int, page_count: int, has_overlap: bool = False
) -> Optional[int]:
    if not isinstance(raw_page, (int, float)):
        return None
    p_num = int(raw_page)
    if p_num <= 0:
        return None
    pdf_start = (start_page - 1) if (has_overlap and start_page > 1) else start_page
    pdf_count = page_count + (1 if (has_overlap and start_page > 1) else 0)
    if pdf_start > 1 and 1 <= p_num <= pdf_count:
        return pdf_start + p_num - 1
    return p_num


def same_boundary_item(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    tt_a = str(a.get("tt") or "").strip()
    tt_b = str(b.get("tt") or "").strip()
    nd_a = remove_accents(str(a.get("noi_dung") or "")).strip()
    nd_b = remove_accents(str(b.get("noi_dung") or "")).strip()
    if tt_a and tt_b and tt_a == tt_b:
        if not nd_a or not nd_b:
            return True
        return nd_a[:12] == nd_b[:12] or nd_a in nd_b or nd_b in nd_a
    if nd_a and nd_b and len(nd_a) >= 12 and len(nd_b) >= 12:
        return nd_a[:18] == nd_b[:18]
    return False


def merge_step1_batches(
    batch_outputs: List[Tuple[int, int, bool, Dict[str, Any]]],
) -> Dict[str, Any]:
    """Merge ordered (start_page, end_page, has_overlap, step1_dict) batches into one Step 1 payload."""
    merged: Dict[str, Any] = {"hang_muc": []}
    meta_fields = (
        "ho_ten",
        "cccd",
        "so_dien_thoai",
        "ngay_cap_cccd",
        "dia_chi",
        "phuong_xa",
        "so_bien_ban",
        "ngay_kiem_dem",
    )
    for batch_entry in batch_outputs:
        if len(batch_entry) == 3:
            start_page, end_page, data = batch_entry  # backward-compatible 3-tuple
            has_overlap = False
        else:
            start_page, end_page, has_overlap, data = batch_entry
        page_count = end_page - start_page + 1
        for mf in meta_fields:
            if not merged.get(mf) and data.get(mf):
                merged[mf] = data[mf]
        gcn = data.get("giay_cn")
        if isinstance(gcn, dict) and gcn.get("co") and not isinstance(merged.get("giay_cn"), dict):
            gcn_copy = dict(gcn)
            norm_gcn_p = normalize_batch_page_num(
                gcn_copy.get("trang"), start_page, page_count, has_overlap=has_overlap
            )
            if norm_gcn_p is not None:
                gcn_copy["trang"] = norm_gcn_p
            merged["giay_cn"] = gcn_copy

        overlap_page = start_page - 1 if has_overlap else -1
        for hm in data.get("hang_muc") or []:
            hm_copy = dict(hm)
            norm_p = normalize_batch_page_num(
                hm_copy.get("trang"), start_page, page_count, has_overlap=has_overlap
            )
            hm_copy["trang"] = norm_p if norm_p is not None else start_page

            if has_overlap:
                # Check if this item duplicates/completes an item from the tail of the previous batch
                matched_idx = None
                for idx in range(len(merged["hang_muc"]) - 1, -1, -1):
                    prev = merged["hang_muc"][idx]
                    if prev.get("trang") not in (overlap_page, start_page):
                        if int(prev.get("trang") or 0) < overlap_page:
                            break
                        continue
                    if same_boundary_item(prev, hm_copy):
                        matched_idx = idx
                        break
                if matched_idx is not None:
                    prev = merged["hang_muc"][matched_idx]
                    new_has_qty = hm_copy.get("khoi_luong") is not None or bool(str(hm_copy.get("cong_thuc") or "").strip())
                    prev_has_qty = prev.get("khoi_luong") is not None or bool(str(prev.get("cong_thuc") or "").strip())
                    merged_item = dict(prev)
                    if len(str(hm_copy.get("noi_dung") or "")) > len(str(prev.get("noi_dung") or "")):
                        merged_item["noi_dung"] = hm_copy.get("noi_dung")
                    if new_has_qty and not prev_has_qty:
                        if hm_copy.get("khoi_luong") is not None:
                            merged_item["khoi_luong"] = hm_copy.get("khoi_luong")
                        if str(hm_copy.get("cong_thuc") or "").strip():
                            merged_item["cong_thuc"] = hm_copy.get("cong_thuc")
                    for fld in ("ma_qd", "dvt", "ghi_chu"):
                        if not str(merged_item.get(fld) or "").strip() and str(hm_copy.get(fld) or "").strip():
                            merged_item[fld] = hm_copy.get(fld)
                    merged["hang_muc"][matched_idx] = merged_item
                    continue
                if hm_copy["trang"] == overlap_page:
                    # Skip already-covered items from the context-only overlap page
                    continue

            merged["hang_muc"].append(hm_copy)
    return merged
