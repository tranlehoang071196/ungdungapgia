"""Configuration constants, model pricing/thinking helpers, and usage tracking for Gemini API."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from data.catalog_repo import remove_accents

KHU_VUC_115: List[str] = [
    "Sông Trí",
    "Hải Ninh",
    "Hoành Sơn",
    "Vũng Áng",
    "Kỳ Hoa",
]

KHU_VUC_11: List[str] = [
    "Thành Sen",
    "Trần Phú",
    "Hà Huy Tập",
    "Thạch Lạc",
    "Đồng Tiến",
    "Thạch Khê",
    "Cẩm Bình",
]

# Điều 3 khoản 3 QĐ 99/2026/QĐ-UBND: các xã/thôn áp dụng hệ số 1,05
KHU_VUC_105_THONS: Dict[str, List[str]] = {
    "Sơn Kim 1": ["Trưng", "Khe Sú", "Kim Cương 2", "Kim Cương 1", "Hà Trai", "Vũng Tròn"],
    "Sơn Tây": ["Hà Tân", "Hoàng Nam", "Kim Thành", "Hà Chua", "Trung Tâm", "Tây Sơn", "Phố Tây"],
    "Sơn Kim 2": ["Quyết Thắng", "Hạ Vàng", "Chế Biến", "Làng Chè", "Tiền Phong"],
    "Vũ Quang": ["Hương Điền", "Bình Yên", "Sơn Thọ", "Tân Sơn", "Hương Đại", "Hòa Bình", "Hương Minh", "Hương Thọ", "Hương Quang"],
    "Sơn Hồng": ["Tây Hồng", "Trung Hồng", "Hồng Lĩnh", "Đông Hồng", "Trung Lĩnh"],
    "Phúc Trạch": ["La Khê", "Hương Trạch", "Nam Hương", "Hương Liên", "Bản Rào Tre"],
    "Hương Khê": ["Phú Lâm"],
    "Hương Xuân": ["Trường Sơn", "Hương Vĩnh", "Bản Giàng II", "Trường Giang", "Hương Lâm", "Thuận Hòa", "Chúc A"],
}

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

GEMINI_MODELS: List[Tuple[str, str]] = [
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite (mặc định, nhanh & ổn định)"),
    ("gemini-3-flash-preview", "Gemini 3 Flash Preview (cân bằng)"),
    ("gemini-3.1-flash-lite-preview", "Gemini 3.1 Flash-Lite Preview"),
    ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview (chính xác cao)"),
]

FALLBACK_MODELS: List[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-3-flash-preview",
]

DEPRECATED_MODEL_REPLACEMENTS: Dict[str, str] = {
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.1-pro-preview",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
}

# Reference pricing: USD per 1M tokens (input, output)
MODEL_PRICES_USD: Dict[str, Tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite-preview": (0.25, 1.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-flash-lite-latest": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
}

MAX_INLINE_B64_BYTES = 19 * 1024 * 1024
MAX_INLINE_BYTES = int(MAX_INLINE_B64_BYTES * 3 / 4)  # ~14.25 MB raw -> <= 19 MB base64
DEFAULT_SEED = 46


class GeminiCancelledError(Exception):
    """Raised when the user cancels an active Gemini API job."""


@dataclass
class UsageSummary:
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    vnd: float = 0.0
    model: str = ""
    elapsed_sec: float = 0.0

    def add(self, usage_meta: Dict[str, Any], model: str, usd_vnd_rate: float = 25500.0) -> None:
        inp = int(usage_meta.get("promptTokenCount") or 0)
        cached = int(usage_meta.get("cachedContentTokenCount") or 0)
        out = int(usage_meta.get("candidatesTokenCount") or 0) + int(usage_meta.get("thoughtsTokenCount") or 0)
        price_in, price_out = _lookup_model_price(model)
        cost_usd = ((max(0, inp - cached) * price_in) + (cached * price_in * 0.25) + (out * price_out)) / 1_000_000.0
        self.input_tokens += inp
        self.cached_tokens += cached
        self.output_tokens += out
        self.usd += cost_usd
        self.vnd = self.usd * float(usd_vnd_rate or 25500.0)
        if not self.model and model:
            self.model = model


def _thinking_config_for_model(model: str, level: Optional[str]) -> Optional[Dict[str, Any]]:
    """Return model-appropriate thinkingConfig to cut latency and thought-token cost."""
    if not level:
        return None
    lvl = level.upper()
    m = (model or "").lower()
    if m.startswith("gemini-3"):
        return {"thinkingLevel": lvl}
    if m.startswith("gemini-2.5"):
        return {"thinkingBudget": 512 if lvl == "LOW" else 0}
    return None


def _lookup_model_price(model: str) -> Tuple[float, float]:
    if model in MODEL_PRICES_USD:
        return MODEL_PRICES_USD[model]
    for prefix, prices in MODEL_PRICES_USD.items():
        if model.startswith(prefix):
            return prices
    return (0.30, 2.50)


def detect_khu_vuc_he_so(address: str = "", phuong_xa: str = "") -> Tuple[str, float]:
    """Detect Ha Tinh zone factor per Article 3 of QĐ 99/2026/QĐ-UBND (1.15, 1.1, 1.05, 1.0)."""
    combined = remove_accents(f"{phuong_xa} {address}")
    if not combined:
        return "", 1.0
    for kv in KHU_VUC_115:
        if remove_accents(kv) in combined:
            return kv, 1.15
    for kv in KHU_VUC_11:
        if remove_accents(kv) in combined:
            return kv, 1.1
    for xa, thons in KHU_VUC_105_THONS.items():
        if remove_accents(xa) in combined:
            for thon in thons:
                if remove_accents(thon) in combined:
                    return f"{xa} ({thon})", 1.05
    return "", 1.0
