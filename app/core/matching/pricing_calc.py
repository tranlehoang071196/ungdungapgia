"""Catalog adjustment pricing calculations."""
from typing import Any, Dict, Tuple

from core.calculator import (
    compute_adjustment_price,
    format_expression_number,
    rounded_vnd,
)


def compute_catalog_adjustment_value(
    adj: Dict[str, Any],
    base_price: float,
    step_count: float = 1.0,
    is_negative_step: bool = False,
) -> Tuple[float, str]:
    """
    Compute the exact VND unit price delta and formula expression for a catalog adjustment
    using its structured `value_type` and `value`.
    """
    vtype = str(adj.get("value_type", "vnd"))
    val = float(adj.get("value", adj.get("price", 0.0)) or 0.0)
    bp = float(base_price or 0.0)

    if vtype == "vnd":
        if step_count != 1.0 or is_negative_step:
            unit_p = -abs(val) if is_negative_step else val
            total_p = float(rounded_vnd(unit_p * step_count))
            expr = f"{format_expression_number(unit_p)}*{format_expression_number(step_count)}"
            return total_p, expr
        return float(val), ""

    if vtype == "k_factor":
        if bp > 0 and val > 0:
            delta_k = val - 1.0
            delta_p = float(rounded_vnd(bp * delta_k))
            expr = f"{rounded_vnd(bp):d}*{format_expression_number(delta_k)}"
            return delta_p, expr
        return 0.0, ""

    if vtype == "percent":
        if bp > 0 and val != 0:
            pct = val * step_count
            if is_negative_step and pct > 0:
                pct = -pct
            delta_p = float(rounded_vnd(bp * (pct / 100.0)))
            pct_str = format_expression_number(abs(pct))
            sign_str = "-" if pct < 0 else ""
            expr = f"{sign_str}{rounded_vnd(bp):d}*{pct_str}%"
            return delta_p, expr
        return 0.0, ""

    if vtype == "percent_per_cm":
        if bp > 0 and val != 0:
            pct = val * step_count
            delta_p = float(rounded_vnd(bp * (pct / 100.0)))
            pct_str = format_expression_number(abs(pct))
            sign_str = "-" if pct < 0 else ""
            expr = f"{sign_str}{rounded_vnd(bp):d}*{pct_str}%"
            return delta_p, expr
        return 0.0, ""

    # Note or fallback
    return compute_adjustment_price(adj.get("name", ""), float(adj.get("price", 0.0) or 0.0), bp)
