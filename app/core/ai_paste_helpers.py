"""Normalization helpers for inventory data pasted from AI web tools."""

import re
from typing import Any, Dict, List, Optional


def _is_page_continuation(item: Dict[str, Any]) -> bool:
    """Return True for a wrapped table row emitted at the top of the next page."""
    name = str(item.get("ten_tai_san", "") or "").strip()
    stt = str(item.get("stt", "") or "").strip()
    spec = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
    formula = str(item.get("phep_tinh", "") or item.get("phep_tinh_khoi_luong", "") or "").strip()

    def looks_like_formula(value: str) -> bool:
        value_clean = re.sub(r"\s+", " ", value.lower()).strip()
        if re.match(r"^(?:kt|kích\s*thước|kich\s*thuoc)\s*[:=]", value_clean):
            return True
        return bool(re.search(r"\d\s*[+x*/]\s*\d", value_clean)) and not re.search(r"[a-zà-ỹ]{3,}\s+[a-zà-ỹ]{3,}", value_clean)

    is_formula_line = looks_like_formula(name) or looks_like_formula(spec) or looks_like_formula(formula)
    return (is_formula_line and (not name or looks_like_formula(name))) or (not name and not stt and bool(spec or formula))


def _merge_page_continuations(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge rows split across pages into the preceding inventory item."""
    merged: List[Dict[str, Any]] = []
    for raw_item in items:
        item = dict(raw_item)
        if not merged or not _is_page_continuation(item):
            merged.append(item)
            continue

        previous = merged[-1]
        previous_spec = str(previous.get("quy_cach_kich_thuoc", "") or "").strip()
        current_spec = str(item.get("quy_cach_kich_thuoc", "") or "").strip()
        current_name = str(item.get("ten_tai_san", "") or "").strip()
        for part in (current_spec, current_name):
            if part and part not in previous_spec:
                previous_spec = f"{previous_spec} {part}".strip()
        if previous_spec:
            previous["quy_cach_kich_thuoc"] = previous_spec

        current_formula = str(item.get("phep_tinh", "") or item.get("phep_tinh_khoi_luong", "") or "").strip()
        if current_formula:
            prev_formula = str(previous.get("phep_tinh", "") or "").strip()
            if not prev_formula:
                previous["phep_tinh"] = current_formula
            elif current_formula not in prev_formula:
                if current_formula.startswith(("+", "-", "*", "/", "x", "X", "×", "÷")):
                    previous["phep_tinh"] = f"{prev_formula} {current_formula}".strip()
                else:
                    previous["phep_tinh"] = f"{prev_formula} + {current_formula}".strip()

        if not previous.get("dvt") and item.get("dvt"):
            previous["dvt"] = item.get("dvt")
        current_note = str(item.get("ghi_chu", "") or "").strip()
        previous_note = str(previous.get("ghi_chu", "") or "").strip()
        if current_note:
            if not previous_note:
                previous["ghi_chu"] = current_note
            elif current_note not in previous_note:
                previous["ghi_chu"] = f"{previous_note}; {current_note}"

        current_qty = item.get("so_luong")
        previous_qty = previous.get("so_luong")
        try:
            if current_qty not in (None, "", 0, 0.0) and float(previous_qty or 0) in (0.0, 1.0) and float(current_qty) not in (0.0, 1.0):
                previous["so_luong"] = current_qty
        except (TypeError, ValueError):
            pass

    return merged


_GENERAL_INFO_ALIASES = {
    "chu_ho": ("chu_ho", "ho_ten", "ten_chu_ho", "ho_va_ten"),
    "cccd": ("cccd", "so_cccd", "cmnd", "so_cmnd"),
    "so_dien_thoai": (
        "so_dien_thoai", "so_dt", "sdt", "dien_thoai", "phone", "mobile",
        "so_dien_thoai_lien_he", "dien_thoai_lien_he",
    ),
    "ngay_cap_cccd": (
        "ngay_cap_cccd", "cccd_ngay_cap", "ngay_cap_cmnd", "ngay_cap_can_cuoc",
        "ngay_cap", "cccd_issue_date",
    ),
    "dia_chi": ("dia_chi", "dia_chi_thu_hoi", "dia_chi_noi_thu_hoi_dat"),
    "so_bien_ban": ("so_bien_ban", "so_bbkd", "so_bien_ban_kiem_dem"),
    "ngay_lap": ("ngay_lap", "ngay_lap_bien_ban", "ngay_kiem_dem"),
}


def normalize_general_info(info: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize common field-name variants into the app's stable schema."""
    source = info if isinstance(info, dict) else {}
    normalized = dict(source)
    for canonical, aliases in _GENERAL_INFO_ALIASES.items():
        value = ""
        for alias in aliases:
            candidate = source.get(alias)
            if candidate not in (None, ""):
                value = str(candidate).strip()
                if value:
                    break
        if value:
            normalized[canonical] = value
    return normalized
