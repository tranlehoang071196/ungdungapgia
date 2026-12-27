"""Modular 2-step Gemini API package for BBKĐ extraction and adjustment selection."""
from __future__ import annotations

from core.gemini.config import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_SEED,
    DEPRECATED_MODEL_REPLACEMENTS,
    FALLBACK_MODELS,
    GEMINI_MODELS,
    GeminiCancelledError,
    KHU_VUC_105_THONS,
    KHU_VUC_11,
    KHU_VUC_115,
    MAX_INLINE_B64_BYTES,
    MAX_INLINE_BYTES,
    MODEL_PRICES_USD,
    UsageSummary,
    _lookup_model_price,
    _thinking_config_for_model,
    detect_khu_vuc_he_so,
)
from core.gemini.http_client import GeminiApiClient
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
    normalize_excel_formula,
)
from core.gemini.result_builder import (
    apply_step2_adjustments,
    build_results_from_step1,
)

__all__ = [
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_SEED",
    "DEPRECATED_MODEL_REPLACEMENTS",
    "FALLBACK_MODELS",
    "GEMINI_MODELS",
    "GeminiApiClient",
    "GeminiCancelledError",
    "KHU_VUC_105_THONS",
    "KHU_VUC_11",
    "KHU_VUC_115",
    "MAX_INLINE_B64_BYTES",
    "MAX_INLINE_BYTES",
    "MODEL_PRICES_USD",
    "SCHEMA_STEP1",
    "SCHEMA_STEP2",
    "SYSTEM_STEP1",
    "SYSTEM_STEP2",
    "UsageSummary",
    "_lookup_model_price",
    "_thinking_config_for_model",
    "apply_step2_adjustments",
    "build_catalog_prompt_text",
    "build_results_from_step1",
    "compress_pdf_bytes",
    "detect_khu_vuc_he_so",
    "merge_step1_batches",
    "normalize_batch_page_num",
    "normalize_excel_formula",
    "same_boundary_item",
    "split_pdf_into_batches",
]
