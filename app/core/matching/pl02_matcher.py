"""PL02 (trees / crops / aquaculture) size specification matcher."""
import re
from typing import Any, Dict, Optional

from core.calculator import format_quantity
from core.models import AdjustmentItem
from data.catalog_repo import CatalogRepository, remove_accents


def match_pl02_size(
    repo: CatalogRepository,
    cat_item: Dict[str, Any],
    combined_clean: str,
    qty: float,
    qty_expr: str,
) -> Optional[AdjustmentItem]:
    """Automatically select the matching QC02.* size for trees (diameter cm) or aquaculture (days)."""
    sizes = repo.sizes_by_item_code.get(cat_item["code"], [])
    if not sizes:
        return None

    m_cm_rng = re.search(
        r"([0-9]+(?:[.,][0-9]+)?)\s*(?:cm)?\s*(?:<|–|—|-|den)\s*(?:(?:dk|duong\s*kinh|d|[øφ])\s*)?(?:<=|≤)?\s*([0-9]+(?:[.,][0-9]+)?)\s*cm\b",
        combined_clean,
    )
    if not m_cm_rng:
        m_cm_rng = re.search(
            r"(?:\b(?:dk|duong\s*kinh)|[øφ]|\bd(?=\s*(?:<=|>=|≤|≥|<|>|=|:|tu\b|\d)))[^0-9]{0,10}([0-9]+(?:[.,][0-9]+)?)\s*(?:cm)?\s*(?:<|–|—|-|den)\s*(?:(?:dk|duong\s*kinh|d|[øφ])[^0-9]*)?(?:<=|≤)?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm)?\b",
            combined_clean,
        )
    m_cm_dk = re.search(
        r"(?:\b(?:dk|duong\s*kinh)|[øφ]|\bd(?=\s*(?:goc|than|tan|<=|>=|≤|≥|<|>|=|:|tren|duoi|tu|\d)))\s*(?:goc|than|tan)?\s*[:=]?\s*(<=|>=|≤|≥|<|>|tren|duoi|tu)?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:cm)?\b",
        combined_clean,
    )
    m_cm = None if m_cm_dk else re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*cm\b", combined_clean)
    if m_cm_rng:
        lo_r = float(m_cm_rng.group(1).replace(",", "."))
        hi_r = float(m_cm_rng.group(2).replace(",", "."))
        val_cm = (lo_r + hi_r) / 2.0
    elif m_cm_dk:
        cmp_op = (m_cm_dk.group(1) or "").strip()
        val_cm = float(m_cm_dk.group(2).replace(",", "."))
        if cmp_op in (">", "tren"):
            val_cm += 0.5
        elif cmp_op in ("<", "duoi"):
            val_cm = max(0.1, val_cm - 0.5)
    elif m_cm:
        val_cm = float(m_cm.group(1).replace(",", "."))
        # Handle "> 30cm" / "tren 25cm" / "< 3cm" by nudging slightly past threshold
        if re.search(r"(?:>|tren)\s*" + re.escape(m_cm.group(1)), combined_clean):
            val_cm += 0.5
        elif re.search(r"(?:<|duoi)\s*" + re.escape(m_cm.group(1)), combined_clean):
            val_cm = max(0.1, val_cm - 0.5)
    else:
        val_cm = None

    m_m_rng = re.search(
        r"(?:cao[^0-9]{0,10})?([0-9]+(?:[.,][0-9]+)?)\s*(?:m)?\s*(?:–|—|-|den)\s*([0-9]+(?:[.,][0-9]+)?)\s*m\b",
        combined_clean,
    )
    m_m = re.search(r"(?:cao|chieu\s*cao)[^0-9]{0,12}([0-9]+(?:[.,][0-9]+)?)\s*m\b", combined_clean)
    if not m_m:
        m_m = re.search(r"([<>]|lon\s+hon|duoi)\s*([0-9]+(?:[.,][0-9]+)?)\s*m\b", combined_clean)
    if m_m_rng:
        val_m = (float(m_m_rng.group(1).replace(",", ".")) + float(m_m_rng.group(2).replace(",", "."))) / 2.0
    elif m_m:
        num_str = m_m.group(2) if m_m.lastindex and m_m.lastindex >= 2 else m_m.group(1)
        val_m = float(num_str.replace(",", "."))
        if re.search(r"(?:>|lon\s+hon|tren)\s*" + re.escape(num_str), combined_clean):
            val_m += 0.2
        elif re.search(r"(?:<|duoi)\s*" + re.escape(num_str), combined_clean):
            val_m = max(0.05, val_m - 0.1)
    else:
        val_m = None

    m_days = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*ngay\b", combined_clean)
    val_days = float(m_days.group(1).replace(",", ".")) if m_days else None

    def _num_in_range(val: float, text: str, unit_kw: str) -> bool:
        t = remove_accents(text)
        m_rng = re.search(
            rf"(tren\s*)?([0-9]+(?:[.,][0-9]+)?)\s*(?:{unit_kw})?\s*(?:<|–|—|-|den)\s*(?:[^0-9<>≤=]{{0,16}})?(?:<=|≤)?\s*([0-9]+(?:[.,][0-9]+)?)\s*{unit_kw}",
            t,
        )
        if m_rng:
            is_strict_lo = bool(m_rng.group(1)) or (
                "<" in m_rng.group(0) and "≤" not in m_rng.group(0) and "<=" not in m_rng.group(0)
            )
            lo = float(m_rng.group(2).replace(",", "."))
            hi = float(m_rng.group(3).replace(",", "."))
            return (lo < val <= hi) if is_strict_lo else (lo <= val <= hi)
        m_le = re.search(rf"(?:<=|≤|duoi|<|den)\s*([0-9]+(?:[.,][0-9]+)?)\s*{unit_kw}", t)
        if m_le:
            hi = float(m_le.group(1).replace(",", "."))
            return val < hi if ("duoi" in m_le.group(0) or ("<" in m_le.group(0) and "=" not in m_le.group(0))) else val <= hi
        m_gt = re.search(rf"(?:>=|≥|>|tren|lon\s+hon|tu)\s*([0-9]+(?:[.,][0-9]+)?)\s*{unit_kw}", t)
        if m_gt:
            lo = float(m_gt.group(1).replace(",", "."))
            return val >= lo if ("=" in m_gt.group(0) or "≥" in m_gt.group(0) or "tu" in m_gt.group(0)) else val > lo
        return False

    chosen = None
    if val_cm is not None:
        for sz in sizes:
            if _num_in_range(val_cm, sz["name"], "cm"):
                chosen = sz
                break
    if chosen is None and val_m is not None:
        for sz in sizes:
            if _num_in_range(val_m, sz["name"], "m"):
                chosen = sz
                break
    if chosen is None and val_days is not None:
        for sz in sizes:
            if _num_in_range(val_days, sz["name"], "ngay"):
                chosen = sz
                break
    # Stage / state matching (e.g. Cây chuối, Đu đủ: mới trồng / phát triển ổn định / có buồng / có quả)
    if chosen is None:
        has_neg_fruit = any(
            neg in combined_clean for neg in ["chua co qua", "chua cho qua", "chua co hoa", "chua co buong"]
        )
        has_pos_fruit = (
            any(k in combined_clean for k in ["co buong", "co qua", "da co qua"]) and not has_neg_fruit
        )
        for sz in sizes:
            sz_clean = remove_accents(sz["name"])
            if "moi trong" in combined_clean and "moi trong" in sz_clean:
                chosen = sz
                break
            if (
                any(
                    k in combined_clean
                    for k in [
                        "phat trien on dinh",
                        "phat trien binh thuong",
                        "sinh truong phat trien",
                        "sinh truong",
                        "ptod",
                        "ptos",
                        "pt0d",
                        "pt0s",
                        "ptbt",
                        "stptod",
                        "stptbt",
                        "chua co qua",
                        "chua cho qua",
                        "chua co hoa",
                        "chua co buong",
                    ]
                )
                and "moi trong" not in combined_clean
                and not has_pos_fruit
                and any(k in sz_clean for k in ["on dinh", "chua co qua", "chua cho qua", "chua co hoa", "chua cho thu"])
            ):
                chosen = sz
                break
            if (
                "co hoa" in combined_clean
                and "chua co hoa" not in combined_clean
                and "co hoa" in sz_clean
                and "chua co hoa" not in sz_clean
            ):
                chosen = sz
                break
            if (
                has_pos_fruit
                and any(k in sz_clean for k in ["co buong", "co qua", "cho thu hoach"])
                and not any(neg in sz_clean for neg in ["chua co qua", "chua cho qua", "chua co hoa", "chua co buong"])
            ):
                chosen = sz
                break

    if chosen is None:
        return None

    return AdjustmentItem(
        name=chosen["name"],
        code=chosen["code"],
        unit=chosen.get("unit") or cat_item.get("unit") or "cây",
        qty=qty,
        price=float(chosen["price"]),
        qty_expr=qty_expr or (format_quantity(qty) if qty > 0 else ""),
        price_expr="",
        scope=chosen.get("scope", ""),
        he_so=1.0,
        he_so_expr="",
        item_type="Quy cách",
    )
