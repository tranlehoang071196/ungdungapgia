"""
Project-wide Quality Control (QC) Checker for Compensation Appraisal.

Audits all households and items in a ProjectData instance across 3 rule groups:
1. Administrative & Duplicate Checks (admin)
2. Quantity, Unit Price & Expression Checks (pricing)
3. QĐ 99/2026 & QĐ 46 Business Rule Checks (rules)

Pure domain module — zero GUI or WebView dependencies.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Set

from core.calculator import format_coefficient, format_currency, format_quantity, try_eval_expr
from core.models import Household, ProjectData, is_sec_i, is_sec_ii, is_sec_iii

CATEGORY_LABELS: Dict[str, str] = {
    "admin": "Hành chính & Trùng lặp",
    "pricing": "Khối lượng & Đơn giá",
    "rules": "Nghiệp vụ QĐ 99/46",
}

_PLACEHOLDER_OWNER_RE = re.compile(r"^h[ộo]\s*d[âa]n\s*(?:s[ốo]\s*)?\d*$", re.IGNORECASE)
_GENERIC_ADDRESSES = {"tinh ha tinh", "ha tinh", ""}
_PLAIN_NUMBER_RE = re.compile(r"^\s*[+-]?\d+(?:[.,]\d+)?\s*$")


def _is_expr_invalid(expr: str) -> bool:
    s = str(expr or "").strip()
    if not s or _PLAIN_NUMBER_RE.match(s):
        return False
    return try_eval_expr(s) is None


_LARGE_AMOUNT_THRESHOLD = 50_000_000_000  # 50 tỷ đồng


def _norm_text(text: str) -> str:
    raw = str(text or "").strip()
    norm = unicodedata.normalize("NFD", raw)
    stripped = "".join(c for c in norm if unicodedata.category(c) != "Mn")
    stripped = stripped.replace("đ", "d").replace("Đ", "D")
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _norm_cccd(text: str) -> str:
    return re.sub(r"[\s.\-]", "", str(text or "").strip())


def _norm_unit(unit: str) -> str:
    u = _norm_text(unit)
    u = u.replace("²", "2").replace("³", "3").replace("m2", "m2").replace("m3", "m3")
    return u


def _make_issue(
    *,
    rule_id: str,
    severity: str,
    category: str,
    hh: Household,
    hh_index: int,
    row_type: str = "HH",
    block_id: str = "",
    adj_id: str = "",
    item_name: str = "",
    title: str,
    detail: str,
    dismissed_set: Set[str],
) -> Dict[str, Any]:
    issue_key = f"{rule_id}:{hh.id}:{block_id}:{adj_id}"
    return {
        "issue_key": issue_key,
        "rule_id": rule_id,
        "severity": severity,
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, category),
        "household_id": hh.id,
        "household_index": hh_index,
        "household_name": (hh.owner_name or "").strip() or f"Hộ dân số {hh_index}",
        "row_type": row_type,
        "block_id": block_id,
        "adj_id": adj_id,
        "item_name": item_name,
        "title": title,
        "detail": detail,
        "dismissed": issue_key in dismissed_set,
    }


def _check_household_blocks(
    project: ProjectData,
    hh: Household,
    hh_index: int,
    dismissed_set: Set[str],
    issues: List[Dict[str, Any]],
) -> None:
    proj_k = float(project.he_so_nha_mac_dinh or 1.1)

    for blk in hh.blocks:
        sec = str(blk.section or "II.a")
        is_comp = blk.is_composite_parent
        item_label = (blk.name or "").strip() or "(Dòng chưa đặt tên)"

        # Check invalid expressions on main block
        if blk.qty_expr and _is_expr_invalid(blk.qty_expr):
            issues.append(_make_issue(
                rule_id="EXPR_INVALID_QTY",
                severity="error",
                category="pricing",
                hh=hh,
                hh_index=hh_index,
                row_type="MAIN",
                block_id=blk.id,
                item_name=item_label,
                title="Biểu thức khối lượng lỗi",
                detail=f"Biểu thức '{blk.qty_expr}' tại mục '{item_label[:60]}' không tính được.",
                dismissed_set=dismissed_set,
            ))

        if blk.price_expr and _is_expr_invalid(blk.price_expr):
            issues.append(_make_issue(
                rule_id="EXPR_INVALID_PRICE",
                severity="error",
                category="pricing",
                hh=hh,
                hh_index=hh_index,
                row_type="MAIN",
                block_id=blk.id,
                item_name=item_label,
                title="Biểu thức đơn giá lỗi",
                detail=f"Biểu thức đơn giá '{blk.price_expr}' tại mục '{item_label[:60]}' không tính được.",
                dismissed_set=dismissed_set,
            ))

        if blk.he_so_expr and _is_expr_invalid(blk.he_so_expr):
            issues.append(_make_issue(
                rule_id="EXPR_INVALID_HS",
                severity="error",
                category="pricing",
                hh=hh,
                hh_index=hh_index,
                row_type="MAIN",
                block_id=blk.id,
                item_name=item_label,
                title="Biểu thức hệ số lỗi",
                detail=f"Biểu thức hệ số '{blk.he_so_expr}' tại mục '{item_label[:60]}' không tính được.",
                dismissed_set=dismissed_set,
            ))

        if not is_comp:
            if float(blk.qty or 0.0) <= 0:
                issues.append(_make_issue(
                    rule_id="QTY_INVALID",
                    severity="error",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="MAIN",
                    block_id=blk.id,
                    item_name=item_label,
                    title="Thiếu khối lượng (KL ≤ 0)",
                    detail=f"Mục '{item_label[:60]}' đang có khối lượng {format_quantity(blk.qty)}.",
                    dismissed_set=dismissed_set,
                ))

            has_merged = any(blk.is_adjustment_merged(a) for a in blk.adjustments)
            shown_price = (
                blk.net_unit_price
                if (blk.pricing_mode == 1 and is_sec_ii(sec) and has_merged)
                else blk.price
            )
            if float(shown_price or 0.0) == 0 and not is_sec_i(sec):
                issues.append(_make_issue(
                    rule_id="PRICE_ZERO",
                    severity="error",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="MAIN",
                    block_id=blk.id,
                    item_name=item_label,
                    title="Chưa có đơn giá (= 0 đ)",
                    detail=f"Mục '{item_label[:60]}' đang có đơn giá 0 đ.",
                    dismissed_set=dismissed_set,
                ))

            direct_amt = float(blk.direct_amount or 0.0)
            if direct_amt < 0:
                issues.append(_make_issue(
                    rule_id="AMOUNT_NEGATIVE",
                    severity="warning",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="MAIN",
                    block_id=blk.id,
                    item_name=item_label,
                    title="Thành tiền mục chính âm",
                    detail=f"Mục '{item_label[:60]}' có thành tiền âm ({format_currency(direct_amt)}).",
                    dismissed_set=dismissed_set,
                ))
            elif direct_amt >= _LARGE_AMOUNT_THRESHOLD:
                issues.append(_make_issue(
                    rule_id="AMOUNT_ANOMALY",
                    severity="warning",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="MAIN",
                    block_id=blk.id,
                    item_name=item_label,
                    title="Thành tiền lớn bất thường",
                    detail=f"Mục '{item_label[:60]}' đạt {format_currency(direct_amt)} — cần kiểm tra lại khối lượng/đơn giá.",
                    dismissed_set=dismissed_set,
                ))

            # Rule: Missing catalog code for Sec II / III non-composite items
            if (is_sec_ii(sec) or is_sec_iii(sec)) and not str(blk.code or "").strip():
                issues.append(_make_issue(
                    rule_id="MISSING_CATALOG_CODE",
                    severity="warning",
                    category="rules",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="MAIN",
                    block_id=blk.id,
                    item_name=item_label,
                    title="Mục ngoài danh mục chuẩn (chưa có mã)",
                    detail=f"Mục '{item_label[:60]}' chưa gắn mã QĐ 99/2026 hoặc PL02 QĐ 46.",
                    dismissed_set=dismissed_set,
                ))

            # Rule: Section II Trong mốc coefficient vs Project default K
            if sec in ("II", "II.a"):
                eff_hs = float(blk.he_so if blk.he_so is not None else hh.default_house_coefficient)
                if abs(eff_hs - proj_k) > 1e-4:
                    issues.append(_make_issue(
                        rule_id="COEFF_MISMATCH_PROJECT",
                        severity="warning",
                        category="rules",
                        hh=hh,
                        hh_index=hh_index,
                        row_type="MAIN",
                        block_id=blk.id,
                        item_name=item_label,
                        title="Hệ số K lệch chuẩn dự án",
                        detail=(
                            f"Mục '{item_label[:55]}' đang dùng hệ số {format_coefficient(eff_hs)}, "
                            f"khác hệ số khu vực mặc định của dự án ({format_coefficient(proj_k)})."
                        ),
                        dismissed_set=dismissed_set,
                    ))

        # Check child adjustments / specs
        main_unit_norm = _norm_unit(blk.unit)
        main_qty = float(blk.qty or 0.0)
        for a_idx, adj in enumerate(blk.adjustments):
            adj_id = str(a_idx)
            adj_label = (adj.name or "").strip() or "(Điều chỉnh chưa đặt tên)"

            if adj.qty_expr and _is_expr_invalid(adj.qty_expr):
                issues.append(_make_issue(
                    rule_id="EXPR_INVALID_QTY",
                    severity="error",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_name=adj_label,
                    title="Biểu thức khối lượng điều chỉnh lỗi",
                    detail=f"Biểu thức '{adj.qty_expr}' tại dòng '{adj_label[:60]}' không tính được.",
                    dismissed_set=dismissed_set,
                ))

            if float(adj.qty or 0.0) <= 0:
                issues.append(_make_issue(
                    rule_id="QTY_INVALID",
                    severity="error",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_name=adj_label,
                    title="Dòng con thiếu khối lượng (KL ≤ 0)",
                    detail=f"Dòng '{adj_label[:60]}' đang có khối lượng {format_quantity(adj.qty)}.",
                    dismissed_set=dismissed_set,
                ))

            if float(adj.price or 0.0) == 0:
                issues.append(_make_issue(
                    rule_id="PRICE_ZERO",
                    severity="error",
                    category="pricing",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_name=adj_label,
                    title="Dòng con chưa có đơn giá (= 0 đ)",
                    detail=f"Dòng '{adj_label[:60]}' đang có đơn giá 0 đ.",
                    dismissed_set=dismissed_set,
                ))

            # Rule: Adjustment in Section II with same unit as main block but different qty
            if (
                is_sec_ii(sec)
                and not is_comp
                and (adj.item_type or "Điều chỉnh") == "Điều chỉnh"
                and main_qty > 0
                and float(adj.qty or 0.0) > 0
                and main_unit_norm
                and _norm_unit(adj.unit) == main_unit_norm
                and abs(float(adj.qty or 0.0) - main_qty) > 1e-6
            ):
                issues.append(_make_issue(
                    rule_id="ADJ_QTY_MISMATCH",
                    severity="warning",
                    category="rules",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_name=adj_label,
                    title="Điều chỉnh lệch khối lượng mục chính",
                    detail=(
                        f"Dòng '{adj_label[:50]}' có KL {format_quantity(adj.qty)} {adj.unit}, "
                        f"khác mục chính ({format_quantity(main_qty)} {blk.unit})."
                    ),
                    dismissed_set=dismissed_set,
                ))


def run_project_qc(project: ProjectData) -> Dict[str, Any]:
    """Run all QC checks across every household in the project."""
    project.sync_pricing_mode()
    dismissed_set: Set[str] = {str(k) for k in (project.qc_dismissed_keys or []) if str(k).strip()}
    issues: List[Dict[str, Any]] = []

    # Pre-index duplicates across households
    cccd_map: Dict[str, List[int]] = {}
    name_map: Dict[str, List[int]] = {}
    for idx, hh in enumerate(project.households, 1):
        cccd_norm = _norm_cccd(hh.owner_cccd)
        if cccd_norm:
            cccd_map.setdefault(cccd_norm, []).append(idx)
        raw_name = (hh.owner_name or "").strip()
        if raw_name and not _PLACEHOLDER_OWNER_RE.match(raw_name):
            name_map.setdefault(_norm_text(raw_name), []).append(idx)

    for idx, hh in enumerate(project.households, 1):
        raw_owner = (hh.owner_name or "").strip()
        if not raw_owner:
            issues.append(_make_issue(
                rule_id="MISSING_OWNER_NAME",
                severity="error",
                category="admin",
                hh=hh,
                hh_index=idx,
                title="Thiếu họ tên chủ hộ",
                detail=f"Hộ #{idx} chưa nhập họ tên chủ hộ.",
                dismissed_set=dismissed_set,
            ))
        elif _PLACEHOLDER_OWNER_RE.match(raw_owner) and hh.blocks:
            issues.append(_make_issue(
                rule_id="PLACEHOLDER_OWNER_NAME",
                severity="warning",
                category="admin",
                hh=hh,
                hh_index=idx,
                title="Chưa đổi tên chủ hộ mặc định",
                detail=f"Hộ #{idx} đã có {len(hh.blocks)} hạng mục nhưng vẫn để tên '{raw_owner}'.",
                dismissed_set=dismissed_set,
            ))

        if _norm_text(hh.owner_address) in _GENERIC_ADDRESSES and hh.blocks:
            issues.append(_make_issue(
                rule_id="MISSING_ADDRESS",
                severity="warning",
                category="admin",
                hh=hh,
                hh_index=idx,
                title="Thiếu địa chỉ / thửa đất cụ thể",
                detail=f"Hộ '{raw_owner or f'#{idx}'}' chưa ghi rõ thôn/xã hoặc số thửa đất.",
                dismissed_set=dismissed_set,
            ))

        cccd_norm = _norm_cccd(hh.owner_cccd)
        if cccd_norm and len(cccd_map.get(cccd_norm, [])) > 1:
            others = [str(i) for i in cccd_map[cccd_norm] if i != idx]
            issues.append(_make_issue(
                rule_id="DUPLICATE_CCCD",
                severity="error",
                category="admin",
                hh=hh,
                hh_index=idx,
                title="Trùng số CCCD với hộ khác",
                detail=f"Số CCCD '{hh.owner_cccd.strip()}' bị trùng với hộ #{', #'.join(others)}.",
                dismissed_set=dismissed_set,
            ))

        if raw_owner and not _PLACEHOLDER_OWNER_RE.match(raw_owner):
            norm_owner = _norm_text(raw_owner)
            if len(name_map.get(norm_owner, [])) > 1:
                others = [str(i) for i in name_map[norm_owner] if i != idx]
                issues.append(_make_issue(
                    rule_id="DUPLICATE_OWNER_NAME",
                    severity="warning",
                    category="admin",
                    hh=hh,
                    hh_index=idx,
                    title="Trùng họ tên chủ hộ",
                    detail=f"Tên '{raw_owner}' trùng với hộ #{', #'.join(others)} — kiểm tra xem có bị nhập trùng hộ không.",
                    dismissed_set=dismissed_set,
                ))

        if not hh.blocks:
            issues.append(_make_issue(
                rule_id="EMPTY_HOUSEHOLD",
                severity="warning",
                category="admin",
                hh=hh,
                hh_index=idx,
                title="Hộ chưa có hạng mục tài sản",
                detail=f"Hộ '{raw_owner or f'#{idx}'}' hiện chưa có dòng tài sản nào (tổng tiền 0 đ).",
                dismissed_set=dismissed_set,
            ))

        # Check Ngoài mốc section coefficients
        for nm_sec in hh.get_active_ngoai_moc_sections():
            rate = float(hh.section_coefficients.get(nm_sec, 0.7) or 0.0)
            if rate <= 0 or rate > 1.0:
                issues.append(_make_issue(
                    rule_id="NGOAI_MOC_RATE_UNUSUAL",
                    severity="warning",
                    category="rules",
                    hh=hh,
                    hh_index=idx,
                    item_name=hh.get_section_name(nm_sec),
                    title=f"Tỷ lệ hỗ trợ Ngoài mốc ({nm_sec}) bất thường",
                    detail=f"Phân nhóm {nm_sec} đang đặt tỷ lệ {round(rate * 100, 2)}% (thông thường nằm trong khoảng 1%–100%).",
                    dismissed_set=dismissed_set,
                ))

        _check_household_blocks(project, hh, idx, dismissed_set, issues)

    # Sort: active errors first, then active warnings, then dismissed; preserve household order
    severity_rank = {"error": 0, "warning": 1}
    issues.sort(key=lambda it: (1 if it["dismissed"] else 0, severity_rank.get(it["severity"], 2), it["household_index"]))

    active_errors = 0
    active_warnings = 0
    dismissed_count = 0
    by_household: Dict[str, Dict[str, int]] = {}
    for it in issues:
        if it["dismissed"]:
            dismissed_count += 1
            continue
        hh_bucket = by_household.setdefault(it["household_id"], {"errors": 0, "warnings": 0})
        if it["severity"] == "error":
            active_errors += 1
            hh_bucket["errors"] += 1
        else:
            active_warnings += 1
            hh_bucket["warnings"] += 1

    return {
        "issues": issues,
        "active_error_count": active_errors,
        "active_warning_count": active_warnings,
        "dismissed_count": dismissed_count,
        "total_active": active_errors + active_warnings,
        "households_checked": len(project.households),
        "by_household": by_household,
    }


def summarize_project_qc(project: ProjectData) -> Dict[str, Any]:
    """Return lightweight QC summary counters for state payloads."""
    report = run_project_qc(project)
    return {
        "active_error_count": report["active_error_count"],
        "active_warning_count": report["active_warning_count"],
        "dismissed_count": report["dismissed_count"],
        "total_active": report["total_active"],
        "households_checked": report["households_checked"],
        "by_household": report["by_household"],
    }
