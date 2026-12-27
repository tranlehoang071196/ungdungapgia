"""Shared matching rules & post-processors used by both Gemini API and Web-paste pipelines."""
from core.matching.post_processors import (
    append_display_suffixes,
    apply_door_diff_adjustments,
    balance_formula_parentheses,
    derive_cylinder_or_depth_qty,
    expand_stone_dug_well_results,
    is_count_unit,
    is_stone_dug_well,
    is_uncatalogued_loose_item,
    resolve_house_baseline_door_code,
    sanitize_ai_code,
    sanitize_step2_adjustments,
)

__all__ = [
    "append_display_suffixes",
    "apply_door_diff_adjustments",
    "balance_formula_parentheses",
    "derive_cylinder_or_depth_qty",
    "expand_stone_dug_well_results",
    "is_count_unit",
    "is_stone_dug_well",
    "is_uncatalogued_loose_item",
    "resolve_house_baseline_door_code",
    "sanitize_ai_code",
    "sanitize_step2_adjustments",
]
