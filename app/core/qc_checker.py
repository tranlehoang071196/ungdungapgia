"""
Project-wide Quality Control (QC) Checker for Compensation Appraisal.

Audits all households and items in a ProjectData instance across 3 rule groups:
1. Administrative & Duplicate Checks (admin)
2. Quantity, Unit Price & Expression Checks (pricing)
3. QĐ 99/2026 & QĐ 46 Business Rule Checks (rules)

Pure domain module — zero GUI or WebView dependencies.
"""
from __future__ import annotations

import ast
import re
import unicodedata
from typing import Any, Dict, List, Optional, Set

from core.calculator import (
    _normalize_expr_text,
    format_coefficient,
    format_currency,
    format_quantity,
    try_eval_expr,
)
from core.models import Household, ProjectData, is_sec_i, is_sec_ii, is_sec_iii

CATEGORY_LABELS: Dict[str, str] = {
    "admin": "Hành chính & Trùng lặp",
    "pricing": "Khối lượng & Đơn giá",
    "rules": "Nghiệp vụ QĐ 99/46",
}

_PLACEHOLDER_OWNER_RE = re.compile(r"^h[ộo]\s*d[âa]n\s*(?:s[ốo]\s*)?\d*$", re.IGNORECASE)
_GENERIC_ADDRESSES = {"tinh ha tinh", "ha tinh", ""}
_PLAIN_NUMBER_RE = re.compile(r"^\s*[+-]?\d+(?:[.,]\d+)?\s*$")

_LENGTH_UNITS = {"md", "m", "m dai", "met", "met dai"}
_COUNT_UNITS = {
    "cai", "cay", "bui", "con", "ho", "bo", "he thong",
    "chiec", "tru", "coc", "1 camera", "camera", "qua", "diem",
}
_DEDUCT_PHRASES = (
    "khong co",
    "khong trat",
    "khong son",
    "khong quet",
    "khong lop",
    "khong do",
    "khong dap",
    "khong trang",
    "khong dan",
    "giam ",
)
_BIDIRECTIONAL_PHRASES = ("tang hoac giam", "tang, giam", "chenh lech")


def _is_expr_invalid(expr: str) -> bool:
    s = str(expr or "").strip()
    if not s or _PLAIN_NUMBER_RE.match(s):
        return False
    return try_eval_expr(s) is None


def _is_area_unit(unit_norm: str) -> bool:
    return unit_norm == "m2" or unit_norm.startswith("m2 ") or unit_norm.startswith("m2xd") or unit_norm.startswith("m2mai")


def _is_volume_unit(unit_norm: str) -> bool:
    return unit_norm == "m3" or unit_norm.startswith("m3 ") or unit_norm.startswith("m3cot")


def _eval_ast_node(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        val = _eval_ast_node(node.operand)
        if val is None:
            return None
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return None if right == 0 else left / right
        if isinstance(node.op, ast.Pow):
            if abs(right) > 3:
                return None
            return left ** right
    return None


def _collect_mult_factors(node: ast.AST) -> List[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _collect_mult_factors(node.left) + _collect_mult_factors(node.right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _collect_mult_factors(node.operand)
    return [node]


def _analyze_qty_expr(expr: str) -> Optional[Dict[str, Any]]:
    """Inspect multiplicative structure of a valid quantity expression."""
    s = str(expr or "").strip()
    if not s or _PLAIN_NUMBER_RE.match(s):
        return None
    clean = _normalize_expr_text(s)
    if not clean:
        return None
    try:
        tree = ast.parse(clean, mode="eval")
    except SyntaxError:
        return None

    has_mult = False
    has_mult_decimal = False
    max_mult_factors = 0
    max_decimal_factors = 0

    def walk_terms(node: ast.AST) -> None:
        nonlocal has_mult, has_mult_decimal, max_mult_factors, max_decimal_factors
        if isinstance(node, ast.Expression):
            walk_terms(node.body)
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            walk_terms(node.left)
            walk_terms(node.right)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            walk_terms(node.operand)
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            # e.g. (a + b) / 2 * h or (a * b) / 2
            walk_terms(node.left)
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            has_mult = True
            factors = _collect_mult_factors(node)
            factor_count = 0
            decimal_count = 0
            for f in factors:
                if isinstance(f, ast.BinOp) and isinstance(f.op, ast.Pow):
                    exp_val = _eval_ast_node(f.right)
                    base_val = _eval_ast_node(f.left)
                    power_n = int(round(exp_val)) if exp_val is not None and exp_val >= 1 else 1
                    factor_count += power_n
                    if base_val is not None and abs(base_val - round(base_val)) > 1e-6:
                        decimal_count += power_n
                else:
                    factor_count += 1
                    val = _eval_ast_node(f)
                    if val is not None and abs(val - round(val)) > 1e-6:
                        decimal_count += 1
            if decimal_count >= 1:
                has_mult_decimal = True
            if factor_count > max_mult_factors:
                max_mult_factors = factor_count
            if decimal_count > max_decimal_factors:
                max_decimal_factors = decimal_count

    walk_terms(tree)
    return {
        "has_mult": has_mult,
        "has_mult_decimal": has_mult_decimal,
        "max_mult_factors": max_mult_factors,
        "max_decimal_factors": max_decimal_factors,
    }


def _check_unit_and_expr_contradictions(
    *,
    hh: Household,
    hh_index: int,
    row_type: str,
    block_id: str,
    adj_id: str,
    item_label: str,
    unit: str,
    qty: float,
    qty_expr: str,
    dismissed_set: Set[str],
    issues: List[Dict[str, Any]],
) -> None:
    """Detect contradictions between unit of measurement, quantity value, and formula structure."""
    unit_norm = _norm_unit(unit)
    qty_val = float(qty or 0.0)
    expr_str = str(qty_expr or "").strip()

    # 1. Stored qty disagrees with valid qty_expr
    if expr_str and not _PLAIN_NUMBER_RE.match(expr_str):
        eval_val = try_eval_expr(expr_str)
        if eval_val is not None and qty_val > 0 and abs(eval_val - qty_val) > 1e-3:
            issues.append(_make_issue(
                rule_id="EXPR_QTY_MISMATCH",
                severity="error",
                category="pricing",
                hh=hh,
                hh_index=hh_index,
                row_type=row_type,
                block_id=block_id,
                adj_id=adj_id,
                item_name=item_label,
                title="Khối lượng lệch so với biểu thức",
                detail=(
                    f"Mục '{item_label[:55]}' có biểu thức '{expr_str}' = {format_quantity(eval_val)}, "
                    f"nhưng khối lượng đang lưu là {format_quantity(qty_val)}."
                ),
                dismissed_set=dismissed_set,
            ))

    # 2. Integer-count unit with decimal quantity
    if unit_norm in _COUNT_UNITS and qty_val > 0 and abs(qty_val - round(qty_val)) > 1e-6:
        issues.append(_make_issue(
            rule_id="UNIT_COUNT_DECIMAL_QTY",
            severity="warning",
            category="pricing",
            hh=hh,
            hh_index=hh_index,
            row_type=row_type,
            block_id=block_id,
            adj_id=adj_id,
            item_name=item_label,
            title="ĐVT đếm nguyên nhưng khối lượng là số thập phân",
            detail=(
                f"Mục '{item_label[:55]}' có ĐVT '{unit}' nhưng khối lượng là {format_quantity(qty_val)} — "
                "kiểm tra xem có nhập nhầm kích thước thay vì số lượng không."
            ),
            dismissed_set=dismissed_set,
        ))

    analysis = _analyze_qty_expr(expr_str)
    if not analysis or not analysis["has_mult"]:
        return

    # 3. Length unit (md / m) with decimal multiplication (suspect m² formula like dài * cao)
    if unit_norm in _LENGTH_UNITS and analysis["has_mult_decimal"]:
        issues.append(_make_issue(
            rule_id="UNIT_MD_MULT_DECIMAL",
            severity="warning",
            category="pricing",
            hh=hh,
            hh_index=hh_index,
            row_type=row_type,
            block_id=block_id,
            adj_id=adj_id,
            item_name=item_label,
            title="ĐVT mét dài nhưng công thức nhân có số thập phân",
            detail=(
                f"Mục '{item_label[:55]}' có ĐVT '{unit}' nhưng biểu thức '{expr_str}' chứa phép nhân số thập phân "
                "(nghi tính nhầm theo m² dài × cao/rộng)."
            ),
            dismissed_set=dismissed_set,
        ))

    # 4. Volume unit (m3) with only 2 multiplicative factors (suspect missing 3rd dimension)
    if _is_volume_unit(unit_norm) and analysis["max_mult_factors"] == 2:
        issues.append(_make_issue(
            rule_id="UNIT_M3_UNDER_DIM",
            severity="warning",
            category="pricing",
            hh=hh,
            hh_index=hh_index,
            row_type=row_type,
            block_id=block_id,
            adj_id=adj_id,
            item_name=item_label,
            title="ĐVT m³ nhưng công thức chỉ nhân 2 chiều",
            detail=(
                f"Mục '{item_label[:55]}' có ĐVT '{unit}' nhưng biểu thức '{expr_str}' chỉ nhân 2 thừa số "
                "(nghi thiếu chiều cao/dày, tính nhầm thành m²)."
            ),
            dismissed_set=dismissed_set,
        ))

    # 5. Area unit (m2) with >= 3 decimal multiplicative factors (suspect volume formula m3)
    if _is_area_unit(unit_norm) and analysis["max_decimal_factors"] >= 3:
        issues.append(_make_issue(
            rule_id="UNIT_M2_OVER_DIM",
            severity="warning",
            category="pricing",
            hh=hh,
            hh_index=hh_index,
            row_type=row_type,
            block_id=block_id,
            adj_id=adj_id,
            item_name=item_label,
            title="ĐVT m² nhưng công thức nhân ≥ 3 số thập phân",
            detail=(
                f"Mục '{item_label[:55]}' có ĐVT '{unit}' nhưng biểu thức '{expr_str}' nhân từ 3 số thập phân trở lên "
                "(nghi tính nhầm thể tích m³)."
            ),
            dismissed_set=dismissed_set,
        ))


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
            is_diff_item = (
                "chenh lech" in _norm_text(f"{blk.name} {blk.notes}")
                or "tru cho" in _norm_text(blk.notes)
                or bool(str(blk.price_expr or "").strip())
            )
            if float(shown_price or 0.0) == 0 and not is_sec_i(sec) and not is_diff_item:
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
            if direct_amt < 0 and not is_diff_item:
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

            # Rule: Unit vs quantity/formula contradictions on main block
            _check_unit_and_expr_contradictions(
                hh=hh,
                hh_index=hh_index,
                row_type="MAIN",
                block_id=blk.id,
                adj_id="",
                item_label=item_label,
                unit=blk.unit,
                qty=float(blk.qty or 0.0),
                qty_expr=blk.qty_expr or "",
                dismissed_set=dismissed_set,
                issues=issues,
            )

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

            # Skip cascading child QTY_INVALID when the parent block already has qty <= 0
            if float(adj.qty or 0.0) <= 0 and (is_comp or main_qty > 0):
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

            # Rule: Unit vs quantity/formula contradictions on child row
            # Skip duplicate formula warnings when child inherits the exact same unit & qty_expr from parent
            same_parent_expr = (
                not is_comp
                and bool((adj.qty_expr or "").strip())
                and (adj.qty_expr or "").strip() == (blk.qty_expr or "").strip()
                and _norm_unit(adj.unit) == main_unit_norm
            )
            if not same_parent_expr:
                _check_unit_and_expr_contradictions(
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_label=adj_label,
                    unit=adj.unit,
                    qty=float(adj.qty or 0.0),
                    qty_expr=adj.qty_expr or "",
                    dismissed_set=dismissed_set,
                    issues=issues,
                )

            # Rule: Deduction adjustment with positive unit price
            adj_norm = _norm_text(adj_label)
            if (
                (adj.item_type or "Điều chỉnh") == "Điều chỉnh"
                and float(adj.price or 0.0) > 0
                and not any(p in adj_norm for p in _BIDIRECTIONAL_PHRASES)
                and any(p in adj_norm for p in _DEDUCT_PHRASES)
            ):
                issues.append(_make_issue(
                    rule_id="ADJ_SIGN_MISMATCH",
                    severity="warning",
                    category="rules",
                    hh=hh,
                    hh_index=hh_index,
                    row_type="ADJ",
                    block_id=blk.id,
                    adj_id=adj_id,
                    item_name=adj_label,
                    title="Điều chỉnh giảm trừ nhưng đơn giá đang dương",
                    detail=(
                        f"Dòng '{adj_label[:55]}' mang nghĩa giảm trừ nhưng đơn giá là "
                        f"+{format_currency(adj.price)} — kiểm tra xem có quên dấu âm (-) không."
                    ),
                    dismissed_set=dismissed_set,
                ))

            # Rule: Adjustment in Section II with same unit as main block but different qty
            # Allow legitimate partial-roof / per-floor adjustments (0 < adj_qty < main_qty)
            adj_code_u = str(adj.code or "").strip().upper()
            is_partial_floor_or_roof = (
                float(adj.qty or 0.0) < main_qty
                and (
                    adj_code_u in (
                        "DC1.2.10", "DC1.2.11", "DC1.2.39",
                        "DC1.3.10", "DC1.3.11", "DC1.3.39",
                        "DC1.4.2.10", "DC1.4.2.11", "DC1.4.2.12",
                    )
                    or any(k in _norm_text(adj_label) for k in ("chieu cao tang", "san mai", "lop mai", "lop fibro", "lop ton"))
                )
            )
            if (
                is_sec_ii(sec)
                and not is_comp
                and not is_partial_floor_or_roof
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
