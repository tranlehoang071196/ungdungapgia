"""Data types for AutoPricingMatcher results."""
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from core.models import MainItemBlock


@dataclass
class MatchResult:
    raw_item: Dict[str, Any] = field(default_factory=dict)
    block: Optional[MainItemBlock] = None
    confidence: float = 0.0
    explanation: str = ""
    display_stt: str = ""
    display_name: str = ""
    display_unit: str = ""
    display_qty: float = 0.0
    display_qty_expr: str = ""
    display_price: float = 0.0
    display_line_amount: float = 0.0
    display_adjustment_amount: float = 0.0
    source_page: Optional[int] = None
    source_y: Optional[int] = None  # 0..1000 vertical center of the item's first row (main item + ĐVT)
    source_y_top: Optional[int] = None  # 0..1000 top edge of the item's first row
    source_y_bottom: Optional[int] = None  # 0..1000 bottom edge of the item's first row
    review_reason: str = ""
    reviewed: bool = False

    @property
    def display_amount(self) -> float:
        return self.display_line_amount + self.display_adjustment_amount

    @property
    def needs_review(self) -> bool:
        if self.reviewed:
            return False
        if self.review_reason:
            return True
        if self.block is not None and self.block.section == "I":
            return self.display_qty <= 0
        if self.block is not None and self.block.is_composite_parent and self.block.adjustments:
            if not all(a.price > 0 for a in self.block.adjustments):
                return True
            return self.confidence < 0.7
        return self.confidence < 0.7 or self.display_price <= 0 or self.display_qty <= 0
