"""
Clean, code-driven AutoPricingMatcher and combined item name synthesizer
for the 2026 Ha Tinh Unit Price Catalog (don_gia_2026.json).

Key guarantees:
1. Every matched main item carries its globally unique PL code (PL1.*, PL2.*, PL3.*, PL4.*, PL5.*).
2. Adjustments are ONLY ever selected from repo.adjs_by_item_code[cat_item["code"]],
   making cross-category leakage (e.g. Chuồng trại getting Nhà adjustments) impossible.
3. Supports both Pricing Mode 1 (adjustments synthesize/modify main item) and
   Pricing Mode 2 (main item keeps exact catalog name & price; adjustments stay separate).
"""
import re
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import (
    eval_expr,
    format_expression_number,
    format_quantity,
)
from core.matching.adjustment_matcher import match_adjustments_for_item
from core.matching.catalog_router import (
    detect_appendix_hint,
    find_best_catalog_item,
    is_land_item,
)
from core.matching.name_synthesizer import synthesize_combined_item_name
from core.matching.pl02_matcher import match_pl02_size
from core.matching.post_processors import (
    append_display_suffixes,
    apply_door_diff_adjustments as _apply_door_diff_adjustments,
    balance_formula_parentheses,
    derive_cylinder_or_depth_qty,
    detect_formula_anomalies,
    expand_stone_dug_well_results,
    format_tum_display_name,
    is_count_unit,
    merge_same_stt_pl02_results,
    normalize_results_bbkd_stts,
    sanitize_step2_adjustments,
    sanitize_stt_and_content,
)
from core.matching.pricing_calc import compute_catalog_adjustment_value
from core.matching.types import MatchResult
from core.models import AdjustmentItem, MainItemBlock
from data.catalog_repo import CatalogRepository, remove_accents

__all__ = [
    "AutoPricingMatcher",
    "MatchResult",
    "synthesize_combined_item_name",
    "compute_catalog_adjustment_value",
]


class AutoPricingMatcher:
    """Matches parsed BBKĐ/AI inventory rows against the 2026 unit price catalog."""

    def __init__(self, repo: CatalogRepository, default_he_so_nha: float = 1.0, pricing_mode: int = 2):
        self.repo = repo
        self.default_he_so_nha = float(default_he_so_nha or 1.0)
        self.pricing_mode = 1 if pricing_mode == 1 else 2

    def _is_land_item(self, ten_clean: str, combined_clean: str) -> bool:
        """Detect Section I Land items so they are never mispriced as construction."""
        return is_land_item(ten_clean, combined_clean)

    def _detect_appendix_hint(self, title_clean: str, combined_clean: str) -> Optional[str]:
        """Classify primarily by the item's subject/title so interior spec words don't hijack the appendix."""
        return detect_appendix_hint(title_clean, combined_clean)

    def _find_best_catalog_item(self, raw_item: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], float, str]:
        return find_best_catalog_item(self.repo, raw_item)

    def _match_pl02_size(
        self,
        cat_item: Dict[str, Any],
        combined_clean: str,
        qty: float,
        qty_expr: str,
    ) -> Optional[AdjustmentItem]:
        """Automatically select the matching QC02.* size for trees (diameter cm) or aquaculture (days)."""
        return match_pl02_size(self.repo, cat_item, combined_clean, qty, qty_expr)

    def _match_adjustments_for_item(
        self,
        cat_item: Dict[str, Any],
        combined_clean: str,
        qty: float,
        qty_expr: str,
        he_so: float,
        explicit_dc_codes: Optional[List[str]] = None,
    ) -> List[AdjustmentItem]:
        """Match adjustments strictly from repo.adjs_by_item_code[cat_item['code']]."""
        return match_adjustments_for_item(
            self.repo,
            cat_item,
            combined_clean,
            qty,
            qty_expr,
            he_so,
            explicit_dc_codes=explicit_dc_codes,
        )

    def match_item(self, raw_item: Dict[str, Any]) -> MatchResult:
        stt, ten = sanitize_stt_and_content(
            raw_item.get("stt", ""),
            raw_item.get("ten_tai_san") or raw_item.get("name") or "",
        )
        qc = str(raw_item.get("quy_cach_kich_thuoc") or raw_item.get("quy_cach") or "").strip()
        gc = str(raw_item.get("ghi_chu") or raw_item.get("notes") or "").strip()
        dvt = str(raw_item.get("dvt") or raw_item.get("unit") or "").strip()
        phep_tinh = str(raw_item.get("phep_tinh") or "").strip()
        raw_qty = raw_item.get("khoi_luong") or raw_item.get("qty") or raw_item.get("so_luong") or ""
        explicit_dcs = raw_item.get("ma_dieu_chinh") if isinstance(raw_item.get("ma_dieu_chinh"), list) else None

        review_reasons: List[str] = []
        if phep_tinh:
            phep_tinh, ct_unbalanced = balance_formula_parentheses(phep_tinh)
            if ct_unbalanced:
                review_reasons.append(f"Công thức thiếu/dư ngoặc ({phep_tinh})")
            # For discrete count units (Cái/Con/Bộ...) with explicit count in raw_qty,
            # do not let a simple 'Dài x Rộng' dimension overwrite the count quantity.
            norm_pt = re.sub(r"\s+", "", phep_tinh).replace("x", "*").replace("X", "*").replace("×", "*").replace(",", ".")
            if is_count_unit(dvt) and str(raw_qty).strip() and re.fullmatch(r"\d+(?:\.\d+)?\*\d+(?:\.\d+)?", norm_pt):
                if phep_tinh not in qc:
                    qc = f"{qc} {phep_tinh}".strip()
                phep_tinh = ""

        if phep_tinh:
            qty_val, _ = eval_expr(phep_tinh)
            if qty_val <= 0 and str(raw_qty).strip():
                qty_val, _ = eval_expr(str(raw_qty))
                qty_expr = format_quantity(qty_val) if qty_val > 0 else ""
                review_reasons.append(f"Không tính được công thức '{phep_tinh}' — dùng KL {qty_expr or '0'}")
            else:
                qty_expr = phep_tinh
                if str(raw_qty).strip():
                    rq_val, _ = eval_expr(str(raw_qty))
                    if rq_val > 0 and abs(qty_val - rq_val) > max(0.05, 0.02 * rq_val):
                        review_reasons.append(
                            f"KL công thức ({format_quantity(qty_val)}) ≠ KL biên bản ({format_quantity(rq_val)})"
                        )
                review_reasons.extend(detect_formula_anomalies(phep_tinh))
        elif str(raw_qty).strip():
            qty_val, qty_expr = eval_expr(str(raw_qty))
        else:
            qty_val, qty_expr = 0.0, ""
        if qty_val < 0:
            qty_val = 0.0

        ten_clean = remove_accents(ten)
        combined_clean = remove_accents(f"{ten} {qc} {gc} {phep_tinh}")

        # Auto-derive cylinder volume (m3) or well depth (m) when BBKĐ only writes ĐK & cao/sâu
        if qty_val <= 0:
            qty_val, qty_expr = derive_cylinder_or_depth_qty(ten_clean, combined_clean, dvt)

        # Section I: Land items (either explicit muc=="I" from AI or land keyword detection)
        muc_in = str(raw_item.get("muc") or raw_item.get("section") or "").strip().upper()
        if muc_in == "I" or self._is_land_item(ten_clean, combined_clean):
            land_block = MainItemBlock(
                stt=stt,
                name=ten,
                code="",
                unit=dvt or "m²",
                qty=qty_val,
                qty_expr=qty_expr or (format_quantity(qty_val) if qty_val > 0 else ""),
                price=0.0,
                base_price=0.0,
                raw_item={},
                section="I",
                he_so=1.0,
                he_so_expr="",
                notes=gc,
                adjustments=[],
                pricing_mode=1,
            )
            return MatchResult(
                raw_item=raw_item,
                block=land_block,
                confidence=1.0,
                explanation="Đất đai (Mục I) — nhập đơn giá đất theo bảng giá địa phương",
                display_stt=stt,
                display_name=land_block.name,
                display_unit=land_block.unit,
                display_qty=land_block.qty,
                display_qty_expr=land_block.qty_expr,
                display_price=0.0,
                display_line_amount=0.0,
                display_adjustment_amount=0.0,
            )

        cat_item, conf, explanation = self._find_best_catalog_item(raw_item)

        if cat_item:
            is_pl02 = cat_item.get("pl") == "PL02"
            he_so = 1.0 if is_pl02 else self.default_he_so_nha
            base_price = float(cat_item["price"])
            sec = "III.a" if is_pl02 else "II.a"

            if is_pl02:
                tree_info = self.repo.get_composite_tree_info(cat_item["name"], cat_item.get("category", ""))
                if tree_info:
                    has_other = bool(tree_info.get("has_other"))
                    matched_opt = self.repo.match_sub_option(ten, tree_info["options"], fallback_empty=has_other)
                    if matched_opt:
                        disp_name = matched_opt
                    else:
                        raw_tree_name = re.split(r"[:;\n]", ten)[0].strip() if ten else ""
                        disp_name = raw_tree_name or tree_info.get("other_label") or tree_info["options"][0]
                else:
                    disp_name = cat_item["name"]
                matched_sz = self._match_pl02_size(cat_item, combined_clean, qty_val, qty_expr)
                adjs = [matched_sz] if matched_sz else []
            else:
                adjs = self._match_adjustments_for_item(
                    cat_item, combined_clean, qty_val, qty_expr, he_so, explicit_dc_codes=explicit_dcs
                )
                if self.pricing_mode == 2:
                    disp_name = cat_item["name"]
                else:
                    disp_name = synthesize_combined_item_name(cat_item, cat_item["name"], adjs, raw_item=raw_item)
                disp_name = append_display_suffixes(cat_item["code"], disp_name, ten, qc, adjustments=adjs)

            eff_price = base_price
            price_expr = ""
            if cat_item["code"].startswith("PL1.") and re.search(r"\btum\b", ten_clean):
                disp_name = format_tum_display_name(disp_name)
                if base_price > 0:
                    eff_price = round(base_price * 0.7)
                    price_expr = f"{int(round(base_price))}*0.7"
                explanation = f"{explanation} • 70% theo khoản 10 Điều 1 QĐ 99"
            elif cat_item["code"].startswith("PL1.4.4.") and any(
                k in combined_clean for k in ("tuong thu hoi", "khong hoan chinh", "khong co vi go")
            ):
                if base_price > 0:
                    eff_price = round(base_price * 0.65)
                    price_expr = f"{int(round(base_price))}*0.65"
                explanation = f"{explanation} • 65% (nhà gỗ không hoàn chỉnh, điểm d khoản 11 Điều 1 QĐ 99)"
            elif cat_item["code"] in ("PL4.12.10", "PL4.12.11", "PL4.12.12") and base_price > 0:
                has_tu_tren = "tu tren" in combined_clean
                has_tu_duoi = "tu duoi" in combined_clean
                if has_tu_tren and not has_tu_duoi:
                    eff_price = round(base_price * 0.6)
                    price_expr = f"{int(round(base_price))}*0.6"
                    explanation = f"{explanation} • Tủ trên 60% theo QĐ 99"
                elif has_tu_duoi and not has_tu_tren:
                    eff_price = round(base_price * 0.4)
                    price_expr = f"{int(round(base_price))}*0.4"
                    explanation = f"{explanation} • Tủ dưới 40% theo QĐ 99"

            block = MainItemBlock(
                stt=stt,
                name=disp_name,
                code=cat_item["code"],
                unit=cat_item["unit"] or dvt or ("cây" if is_pl02 else "m²"),
                qty=qty_val,
                qty_expr=qty_expr or (format_quantity(qty_val) if qty_val > 0 else ""),
                price=eff_price,
                price_expr=price_expr,
                base_price=eff_price,
                raw_item=dict(cat_item),
                section=sec,
                he_so=he_so,
                he_so_expr=format_expression_number(he_so) if he_so != 1.0 else "",
                notes=gc,
                adjustments=adjs,
                pricing_mode=self.pricing_mode,
            )
            if block.is_composite_parent and adjs:
                disp_price = adjs[0].price if len(adjs) == 1 else 0.0
                disp_line_amt = sum(a.amount for a in adjs)
                adj_amt = 0.0
            else:
                disp_price = block.net_unit_price
                disp_line_amt = block.direct_amount
                adj_amt = sum(a.amount for a in adjs if not block.is_adjustment_merged(a))
            review_msg = ""
            if is_pl02 and not adjs and qty_val > 0:
                review_msg = "Chưa chọn được quy cách/đơn giá cây cối — cần chọn quy cách"
            return MatchResult(
                raw_item=raw_item,
                block=block,
                confidence=conf,
                explanation=explanation,
                display_stt=stt,
                display_name=block.name,
                display_unit=block.unit,
                display_qty=block.qty,
                display_qty_expr=block.qty_expr,
                display_price=disp_price,
                display_line_amount=disp_line_amt,
                display_adjustment_amount=adj_amt,
                review_reason="; ".join(p for p in ([review_msg] + review_reasons) if p),
            )

        # Unmatched fallback block
        fallback_block = MainItemBlock(
            stt=stt,
            name=ten or "Hạng mục chưa áp giá",
            code="",
            unit=dvt or "m²",
            qty=qty_val,
            qty_expr=qty_expr or (format_quantity(qty_val) if qty_val > 0 else ""),
            price=0.0,
            base_price=0.0,
            raw_item={},
            section="II.a",
            he_so=self.default_he_so_nha,
            he_so_expr=format_expression_number(self.default_he_so_nha) if self.default_he_so_nha != 1.0 else "",
            notes=gc,
            adjustments=[],
            pricing_mode=self.pricing_mode,
        )
        return MatchResult(
            raw_item=raw_item,
            block=fallback_block,
            confidence=0.0,
            explanation=explanation,
            display_stt=stt,
            display_name=fallback_block.name,
            display_unit=fallback_block.unit,
            display_qty=fallback_block.qty,
            display_qty_expr=fallback_block.qty_expr,
            display_price=0.0,
            display_line_amount=0.0,
            display_adjustment_amount=0.0,
            review_reason="; ".join(review_reasons),
        )

    def apply_door_diff_adjustments(
        self,
        raw_items: List[Dict[str, Any]],
        results: List[MatchResult],
    ) -> List[MatchResult]:
        return _apply_door_diff_adjustments(self.repo, raw_items, results)

    def match_all_items(self, raw_items: List[Dict[str, Any]]) -> List[MatchResult]:
        results: List[MatchResult] = [self.match_item(it) for it in raw_items]
        results = self.apply_door_diff_adjustments(raw_items, results)
        results = merge_same_stt_pl02_results(results)
        results = expand_stone_dug_well_results(results, self.repo, pricing_mode=self.pricing_mode)
        results = normalize_results_bbkd_stts(results)
        sanitize_step2_adjustments(results, self.repo, pricing_mode=self.pricing_mode)
        return results
