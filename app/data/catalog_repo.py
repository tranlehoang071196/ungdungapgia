"""
Repository for the 2026 Ha Tinh Unit Price Catalog (don_gia_2026.json).
Every main item (PL*) and every adjustment (DC*) has a globally unique code,
eliminating any cross-category or cross-appendix scope leakage.
"""
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.calculator import format_expression_number, rounded_vnd
from persistence.paths import get_resource_path

logger = logging.getLogger(__name__)

DEFAULT_CATALOG_FILENAME = "don_gia_2026.json"

COMPOSITE_TREE_MAP = {
    "Na, mơ, đào, mận": {
        "options": ["Cây Na", "Cây Mơ", "Cây Đào", "Cây Mận"],
        "has_other": False,
    },
    "Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác": {
        "options": ["Cây Táo", "Cây Roi", "Cây Ổi", "Cây Khế", "Cây Dâu da", "Cây ăn quả khác (Hồng Xiêm)"],
        "has_other": True,
        "other_label": "Cây ăn quả khác",
    },
    "Xoài, nhãn, vải, vú sữa, hồng": {
        "options": ["Cây Xoài", "Cây Nhãn", "Cây Vải", "Cây Vú sữa", "Cây Hồng"],
        "has_other": False,
    },
    "Cây ăn quả có múi khác (chanh, quýt,…).": {
        "options": ["Cây Chanh", "Cây Quýt"],
        "has_other": True,
        "other_label": "Cây ăn quả có múi khác",
    },
    "Chanh dây, nho, gấc": {
        "options": ["Cây Chanh dây", "Cây Nho", "Cây Gấc"],
        "has_other": False,
    },
    "Tro, cọ": {
        "options": ["Cây Tro", "Cây Cọ"],
        "has_other": False,
    },
    "Bồ kết, tần bì": {
        "options": ["Cây Bồ kết", "Cây Tần bì"],
        "has_other": False,
    },
    "Tre, mét, trúc": {
        "options": ["Cây Tre", "Cây Mét", "Cây Trúc"],
        "has_other": False,
    },
    "Cây tre lấy măng(tre điền trúc, tre manh tông, tre bát độ, tre tàu)": {
        "options": ["Tre điền trúc", "Tre manh tông", "Tre bát độ", "Tre tàu"],
        "has_other": False,
    },
    "Các loại cây trồng rừng nguyên liệu, và một số cây lấy gỗ gồm: Bạch đàn, keo, phi lao, xoan đâu…": {
        "options": ["Cây Bạch đàn", "Cây Keo", "Cây Phi lao", "Cây Xoan đâu", "Cây Thầu dầu", "Cây Thâu dầu", "Cây lấy gỗ khác"],
        "has_other": True,
        "other_label": "Cây lấy gỗ khác",
    },
    "Cây mưng, bàng, phượng, bằng lăng, cây trứng cá, cây ngô đồng, cây hoa sữa, cây sung, cây sanh, trâm, bao báp, muồng hoàng yến (Osaka)…": {
        "options": ["Cây Mưng", "Cây Lộc vừng", "Cây Bàng", "Cây Phượng", "Cây Bằng lăng", "Cây Trứng cá", "Cây Ngô đồng", "Cây Hoa sữa", "Cây Sung", "Cây Sanh", "Cây Trâm", "Cây Bao báp", "Cây Muồng hoàng yến (Osaka)", "Cây Mừng", "Cây Mứng", "Cây Sang", "Cây Giới", "Cây Sấu"],
        "has_other": True,
        "other_label": "Cây bóng mát khác",
    },
    "Lát hoa, lim, dỗi, gõ, nao, sến, táu, sưa, sao, trắc, muồng đen, chò chỉ, chò nâu, trầm hương, kiền kiền…": {
        "options": ["Cây Lát hoa", "Cây Lim", "Cây Dỗi", "Cây Gõ", "Cây Nao", "Cây Sến", "Cây Táu", "Cây Sưa", "Cây Sao", "Cây Trắc", "Cây Muồng đen", "Cây Chò chỉ", "Cây Chò nâu", "Cây Trầm hương", "Cây Kiền kiền"],
        "has_other": True,
        "other_label": "Cây gỗ quý khác",
    },
    "Cây sú, cây bần": {
        "options": ["Cây Sú", "Cây Bần"],
        "has_other": False,
    },
    "Cây đước, vẹt, mắm": {
        "options": ["Cây Đước", "Cây Vẹt", "Cây Mắm"],
        "has_other": False,
    },
}


def remove_accents(s: str) -> str:
    """Remove Vietnamese diacritics and convert to lowercase."""
    if not s:
        return ""
    norm = unicodedata.normalize("NFD", str(s))
    res = "".join(c for c in norm if unicodedata.category(c) != "Mn")
    return res.replace("đ", "d").replace("Đ", "D").lower()


COMPOSITE_TREE_MAP_NORMALIZED = {
    remove_accents(k): v for k, v in COMPOSITE_TREE_MAP.items()
}


def normalize_catalog_code(code: Any) -> str:
    """Normalize a PL/DC code string (strip spaces, fix 'DC.2.3.11.1' -> 'DC2.3.11.1')."""
    if not code:
        return ""
    c = re.sub(r"\s+", "", str(code)).strip().rstrip(".").upper()
    c = re.sub(r"^(DC|PL)\.", r"\1", c)
    return c


def parse_step_adjustment(name: str, value_type: str = "", unit: str = "") -> Optional[Dict[str, Any]]:
    """
    Detect step-based adjustments (height/area/spacing deltas) in the 2026 catalog.
    Examples:
      - 'Khi chiều cao nhà khác với mức quy định, nếu tăng hoặc giảm 0,1m...'
      - 'Khi chiều cao chuồng trại khác với mức quy định, tăng 0,1m...'
      - 'Nếu khoảng hở tăng thêm từ 1 đến 10 cm' (value_type == 'percent_per_cm')
      - 'Nếu tiết diện lòng mương tăng, giảm 0,05m2...'
      - 'Trường chiều cao hàng rào dưới 1,5m độ giảm cho mỗi 0,5m'
    """
    text = str(name or "")
    if value_type == "percent_per_cm" or "%/cm" in str(unit or "").lower():
        return {
            "direction": "tăng",
            "step_val": 1.0,
            "unit_dim": "cm",
            "match": "1cm",
            "is_bidirectional": False,
        }

    # Bidirectional: "tăng hoặc giảm 0,1m" or "tăng, giảm 0,05m2"
    m_bi = re.search(
        r"(tăng\s*(?:hoặc|,|/)\s*giảm)\s+([0-9]+[.,][0-9]+|[0-9]+)\s*(m2|m²|m|cm|mm)\b",
        text,
        re.IGNORECASE,
    )
    if m_bi:
        val_str = m_bi.group(2).replace(",", ".")
        return {
            "direction": "tăng",
            "step_val": float(val_str),
            "unit_dim": m_bi.group(3).replace("m2", "m²"),
            "match": m_bi.group(0),
            "is_bidirectional": True,
        }

    # Unidirectional: "tăng 0,1m" / "giảm 0,1m"
    m = re.search(
        r"(tăng|giảm)\s+([0-9]+[.,][0-9]+|[0-9]+)\s*(m2|m²|m|cm|mm)\b",
        text,
        re.IGNORECASE,
    )
    if m:
        val_str = m.group(2).replace(",", ".")
        return {
            "direction": m.group(1).lower(),
            "step_val": float(val_str),
            "unit_dim": m.group(3).replace("m2", "m²"),
            "match": m.group(0),
            "is_bidirectional": False,
        }

    # "cho mỗi 0,5m" / "cho 0,1m tăng"
    m2 = re.search(
        r"(?:cho\s+mỗi|cho)\s+([0-9]+[.,][0-9]+|[0-9]+)\s*(m2|m²|m|cm|mm)\b",
        text,
        re.IGNORECASE,
    )
    if m2:
        val_str = m2.group(1).replace(",", ".")
        direction = "giảm" if "giảm" in text.lower() else "tăng"
        return {
            "direction": direction,
            "step_val": float(val_str),
            "unit_dim": m2.group(2).replace("m2", "m²"),
            "match": m2.group(0),
            "is_bidirectional": False,
        }

    return None


def format_step_adj_name(
    orig_name: str,
    direction: str,
    orig_step_val: float,
    unit_dim: str,
    step_count: float,
    new_price: float,
) -> str:
    """Format an adjustment description reflecting the actual delta and step multiplier."""
    from decimal import Decimal

    delta = Decimal(str(round(float(step_count), 10))) * Decimal(str(round(float(orig_step_val), 10)))
    delta_str = format_expression_number(delta) + unit_dim
    orig_str = format_expression_number(orig_step_val) + unit_dim
    times_str = format_expression_number(step_count)

    if "khoang ho" in remove_accents(orig_name):
        clean_base = re.sub(r"\s*\((?:tăng|giảm)\s+[\d,\.]+\s*(?:cm|m|mm)\)", "", orig_name, flags=re.I).strip()
        dir_cap = direction.capitalize() if direction else "Tăng"
        return f"{clean_base} ({dir_cap} {delta_str})"

    dir_word = "giảm" if new_price < 0 else (direction or "tăng")
    pattern = re.compile(rf"({re.escape(dir_word)})\s+{re.escape(orig_str)}", re.IGNORECASE)
    replacement = f"\\1 {delta_str} ({times_str} lần x {orig_str})"
    new_name = pattern.sub(replacement, orig_name)
    if new_name == orig_name:
        new_name = f"{orig_name} [{dir_word} {delta_str} - {times_str} lần]"
    price_formatted = f"{abs(rounded_vnd(new_price)):,}".replace(",", ".") + " đồng"
    new_name = re.sub(r"mức giá\s+[0-9.,]+(\s*đồng|\s*đ)", f"mức giá {price_formatted}", new_name)
    return new_name


def get_adj_prop_key(name: str) -> str:
    """Group mutually exclusive increase/decrease adjustment pairs on the same property."""
    clean = re.sub(r"(tăng|giảm)\s+[0-9.,]+\s*(m2|m²|m|cm|mm)?", "", str(name or ""), flags=re.IGNORECASE)
    clean = re.sub(r"điều chỉnh\s+(tăng|giảm)", "điều chỉnh", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[0-9.,]+\s*(đồng|đ)", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"[-\s]+", " ", clean).strip().lower()
    return clean


class CatalogRepository:
    """
    In-memory repository for don_gia_2026.json.
    Provides O(1) lookup by unique PL/DC code, exact per-code adjustment scoping,
    and fast accented/unaccented multi-keyword search.
    """

    def __init__(self, data_path: Optional[Path] = None) -> None:
        if data_path is None:
            data_path = get_resource_path("data", DEFAULT_CATALOG_FILENAME)
        self.data_path = Path(data_path)

        self.schema_version: int = 2
        self.source_document: str = ""
        self.decision_title: str = ""
        self.appendices: List[Dict[str, str]] = []

        self.main_catalog: List[Dict[str, Any]] = []
        self.main_items: List[Dict[str, Any]] = []
        self.raw_items: List[Dict[str, Any]] = []
        self.all_adjustments: List[Dict[str, Any]] = []

        self.items_by_code: Dict[str, Dict[str, Any]] = {}
        self.items_by_stt: Dict[str, List[Dict[str, Any]]] = {}
        self.adjs_by_code: Dict[str, Dict[str, Any]] = {}
        self.adjs_by_item_code: Dict[str, List[Dict[str, Any]]] = {}
        self.all_sizes: List[Dict[str, Any]] = []
        self.sizes_by_item_code: Dict[str, List[Dict[str, Any]]] = {}

        self.categories: List[str] = []
        self._composite_info_cache: Dict[tuple, Optional[Dict[str, Any]]] = {}
        self._search_index: List[Dict[str, Any]] = []
        self.load_error: Optional[str] = None
        self._load_data()

    def _load_data(self) -> None:
        if not self.data_path or not self.data_path.exists():
            fallback = Path(__file__).resolve().parent / DEFAULT_CATALOG_FILENAME
            if fallback.exists():
                self.data_path = fallback
            else:
                self.load_error = f"Không tìm thấy dữ liệu đơn giá tại {self.data_path}"
                logger.warning(self.load_error)
                return
        try:
            with self.data_path.open("r", encoding="utf-8") as f:
                data = json.load(f)

            self.schema_version = int(data.get("schema_version", 2))
            self.source_document = str(data.get("source_document", ""))
            self.decision_title = str(data.get("decision_title", ""))
            self.appendices = list(data.get("appendices", []))

            raw_items = data.get("items", [])
            raw_adjs = data.get("adjustments", [])
            raw_sizes = data.get("sizes", [])

            self.main_catalog = []
            self.items_by_code = {}
            self.items_by_stt = {}
            self.all_adjustments = []
            self.adjs_by_code = {}
            self.adjs_by_item_code = {}
            self.all_sizes = []
            self.sizes_by_item_code = {}

            for idx, it in enumerate(raw_items):
                code = normalize_catalog_code(it.get("code", ""))
                stt = str(it.get("stt", "")).strip().rstrip(".")
                item_dict = {
                    "id": idx,
                    "code": code,
                    "stt": stt,
                    "pl": str(it.get("pl", "PL1")),
                    "category": str(it.get("category", "")),
                    "group": str(it.get("group", "")),
                    "group_path": list(it.get("group_path", [])),
                    "parent_code": normalize_catalog_code(it.get("parent_code", "")),
                    "name": str(it.get("name", "")).strip(),
                    "raw_name": str(it.get("raw_name", "")).strip(),
                    "unit": str(it.get("unit", "")).strip(),
                    "price": float(it.get("price", 0.0) or 0.0),
                    "raw_price": str(it.get("raw_price", "")),
                    "adjustments": [],
                    "specific_adjs": [],
                    "specific_sizes": [],
                }
                self.main_catalog.append(item_dict)
                if code:
                    self.items_by_code[code] = item_dict
                    self.adjs_by_item_code[code] = []
                    self.sizes_by_item_code[code] = []
                if stt:
                    self.items_by_stt.setdefault(stt, []).append(item_dict)

            for adj in raw_adjs:
                acode = normalize_catalog_code(adj.get("code", ""))
                scope_codes = [normalize_catalog_code(sc) for sc in adj.get("scope_codes", []) if sc]
                adj_dict = {
                    "code": acode,
                    "raw_code": str(adj.get("raw_code", acode)),
                    "pl": str(adj.get("pl", "")),
                    "category": str(adj.get("category", "")),
                    "group": str(adj.get("group", "")),
                    "name": str(adj.get("name", "")).strip(),
                    "raw_name": str(adj.get("raw_name", "")).strip(),
                    "unit": str(adj.get("unit", "")).strip(),
                    "value_type": str(adj.get("value_type", "vnd")),
                    "value": float(adj.get("value", 0.0) or 0.0),
                    "price": float(adj.get("price", 0.0) or 0.0),
                    "raw_price": str(adj.get("raw_price", "")),
                    "scope_codes": scope_codes,
                    "scope": ", ".join(scope_codes),
                    "type": "Điều chỉnh",
                }
                self.all_adjustments.append(adj_dict)
                if acode:
                    self.adjs_by_code[acode] = adj_dict
                for sc in scope_codes:
                    if sc in self.items_by_code:
                        target_item = self.items_by_code[sc]
                        target_item["adjustments"].append(adj_dict)
                        target_item["specific_adjs"].append(adj_dict)
                        self.adjs_by_item_code[sc].append(adj_dict)

            for sz in raw_sizes:
                scode = normalize_catalog_code(sz.get("code", ""))
                scope_codes = [normalize_catalog_code(sc) for sc in sz.get("scope_codes", []) if sc]
                sz_dict = {
                    "code": scode,
                    "pl": str(sz.get("pl", "PL02")),
                    "category": str(sz.get("category", "")),
                    "group": str(sz.get("group", "")),
                    "name": str(sz.get("name", "")).strip(),
                    "raw_name": str(sz.get("raw_name", "")).strip(),
                    "unit": str(sz.get("unit", "cây")).strip(),
                    "price": float(sz.get("price", 0.0) or 0.0),
                    "scope_codes": scope_codes,
                    "scope": ", ".join(scope_codes),
                    "type": "Kích thước",
                }
                self.all_sizes.append(sz_dict)
                for sc in scope_codes:
                    if sc in self.items_by_code:
                        target_item = self.items_by_code[sc]
                        target_item["specific_sizes"].append(sz_dict)
                        target_item["adjustments"].append(sz_dict)
                        self.sizes_by_item_code[sc].append(sz_dict)

            self.main_items = self.main_catalog
            self.raw_items = self.main_catalog
            self.categories = [a["title"] for a in self.appendices] if self.appendices else sorted(
                {it["category"] for it in self.main_catalog if it.get("category")}
            )
            self._build_search_index()
        except Exception:
            logger.exception("Không thể đọc dữ liệu đơn giá tại %s", self.data_path)

    def _build_search_index(self) -> None:
        self._search_index = []
        self._composite_info_cache.clear()
        for item in self.main_catalog:
            name = item["name"]
            category = item["category"]
            group = item["group"]
            code = item["code"]
            stt = item["stt"]
            pl = item["pl"]

            name_clean = remove_accents(name).strip()
            cat_clean = remove_accents(category).strip()
            grp_clean = remove_accents(group).strip()
            code_clean = code.lower()
            stt_clean = stt.lower()
            tree_info = self.get_composite_tree_info(name, category)
            tree_options = tuple(
                remove_accents(opt)
                for opt in (tree_info.get("options", []) if tree_info else [])
            )
            haystack = f"{code_clean} {stt_clean} {pl.lower()} {name_clean} {grp_clean} {cat_clean}"
            if tree_options:
                haystack += " " + " ".join(tree_options)
                if tree_info and tree_info.get("has_other"):
                    haystack += " " + remove_accents(tree_info.get("other_label", ""))

            self._search_index.append({
                "item": item,
                "name": name,
                "name_clean": name_clean,
                "category_clean": cat_clean,
                "group_clean": grp_clean,
                "code_clean": code_clean,
                "stt_clean": stt_clean,
                "pl_clean": pl.lower(),
                "category_haystack": f"{pl.lower()} {cat_clean} {grp_clean} {name_clean}",
                "haystack": haystack,
                "title_part": re.split(r"[:;]", name_clean)[0].strip(),
                "section": self.get_section_of_item(item),
                "tree_info": tree_info,
                "tree_options": tree_options,
            })

    def get_section_of_item(self, it: Dict[str, Any]) -> str:
        """PL02 (QĐ46 trees/crops/aquaculture) -> Section III; PL1..PL5 (2026 construction) -> Section II."""
        pl = str(it.get("pl", "")).upper()
        if pl == "PL02":
            return "III"
        if pl in ("PL1", "PL2", "PL3", "PL4", "PL5"):
            return "II"
        cat_str = str(it.get("category", "")).lower()
        if cat_str.startswith("pl02") or "cây" in cat_str or "hoa màu" in cat_str or "thủy sản" in cat_str:
            return "III"
        if "đất" in cat_str and "đắp đất" not in cat_str and "đào đất" not in cat_str:
            return "I"
        return "II"

    def get_composite_tree_info(self, item_name: str, category: str = "") -> Optional[Dict[str, Any]]:
        if not item_name:
            return None
        name_strip = item_name.strip()
        cache_key = (name_strip, category or "")
        if cache_key in self._composite_info_cache:
            return self._composite_info_cache[cache_key]

        info = COMPOSITE_TREE_MAP.get(name_strip)
        if info is None:
            info = COMPOSITE_TREE_MAP_NORMALIZED.get(remove_accents(name_strip))
        if info is not None:
            self._composite_info_cache[cache_key] = info
            return info

        self._composite_info_cache[cache_key] = None
        return None

    def match_sub_option(
        self, query: str, options: List[str], fallback_empty: bool = False
    ) -> str:
        if not query or not options:
            return "" if fallback_empty else (options[0] if options else "")

        stop_words = {
            "cay", "loai", "khac", "qua", "an", "go", "bong", "mat",
            "kich", "thuoc", "than", "dk", "moi", "trong", "co", "duong", "kinh",
        }
        # Prioritize the main tree title before ':' / ';' / newline so size descriptions don't hijack matching
        title_part = re.split(r"[:;\n]", query)[0].strip()
        candidates = [title_part, query] if title_part and title_part != query else [query]

        for cand in candidates:
            q_clean = remove_accents(cand).strip()
            q_words = [w for w in re.findall(r"[a-z0-9]+", q_clean) if w not in stop_words]
            if not q_words:
                continue
            for opt in options:
                opt_clean = remove_accents(opt).strip()
                opt_words = [w for w in re.findall(r"[a-z0-9]+", opt_clean) if w not in stop_words]
                if opt_words and any(qw in opt_words for qw in q_words):
                    return opt
            for opt in options:
                opt_clean = remove_accents(opt).strip()
                opt_words = [w for w in re.findall(r"[a-z0-9]+", opt_clean) if w not in stop_words]
                if any(qw in opt_w or opt_w in qw for qw in q_words if len(qw) >= 3 for opt_w in opt_words if len(opt_w) >= 3):
                    return opt

        return "" if fallback_empty else options[0]

    def search(
        self,
        query: str = "",
        section_filter: str = "TẤT CẢ",
        max_results: int = 200,
        category_filter: str = "all",
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        if limit is not None:
            max_results = limit
        clean_q = remove_accents(query).strip()
        q_words = [w for w in re.findall(r"[\w.]+", clean_q) if w]
        clean_cat = remove_accents(category_filter).strip() if category_filter else "all"

        scored: List[Tuple[int, Dict[str, Any]]] = []
        filtered_entries: List[Dict[str, Any]] = []
        for entry in self._search_index:
            it = entry["item"]

            # Appendix/category filter (supports 'all', 'pl1'..'pl5', 'pl02', or Vietnamese keyword)
            if clean_cat and clean_cat != "all":
                if clean_cat in ("pl1", "pl2", "pl3", "pl4", "pl5", "pl02"):
                    if entry["pl_clean"] != clean_cat:
                        continue
                elif clean_cat not in entry["category_haystack"]:
                    continue

            # Section filter
            sec = entry["section"]
            if section_filter == "MỤC I (ĐẤT ĐAI)" and sec != "I":
                continue
            if section_filter in ("MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)", "MỤC II (VẬT KIẾN TRÚC)") and sec != "II":
                continue
            if section_filter == "MỤC III (CÂY CỐI, HOA MÀU)" and sec != "III":
                continue

            if not clean_q:
                scored.append((0, it))
                if len(scored) >= max_results:
                    break
                continue

            filtered_entries.append(entry)
            score = self._compute_relevance(clean_q, q_words, query, entry)
            if score > 0:
                scored.append((score, it))

        if clean_q and not scored and len(clean_q) >= 3:
            try:
                from rapidfuzz import fuzz

                sig_words = [w for w in q_words if len(w) >= 3]
                if sig_words:
                    for entry in filtered_entries:
                        name_tokens = re.findall(r"[\w.]+", entry["haystack"])
                        if not name_tokens:
                            continue
                        token_scores = []
                        ok = True
                        for w in sig_words:
                            best_tok = max((fuzz.ratio(w, nt) for nt in name_tokens), default=0.0)
                            if best_tok < 78.0:
                                ok = False
                                break
                            token_scores.append(best_tok)
                        if ok and token_scores:
                            avg_score = sum(token_scores) / len(token_scores)
                            scored.append((int(avg_score * 100), entry["item"]))
            except ImportError:
                pass

        if clean_q:
            scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:max_results]]

    def _compute_relevance(
        self,
        clean_query: str,
        words: List[str],
        query_raw: str,
        entry: Dict[str, Any],
    ) -> int:
        code_clean = entry["code_clean"]
        stt_clean = entry["stt_clean"]
        name_clean = entry["name_clean"]
        title_part = entry["title_part"]
        haystack = entry["haystack"]

        # Direct code match (e.g. 'PL2.3.1' or '2.3.1')
        q_code = normalize_catalog_code(clean_query).lower()
        if q_code and (q_code == code_clean or clean_query == stt_clean):
            return 1_000_000
        if q_code and code_clean.startswith(q_code + "."):
            return 400_000

        for w in words:
            if "." in w:
                if w not in haystack:
                    return 0
            elif len(w) <= 3:
                if not re.search(r"\b" + re.escape(w) + r"\b", haystack):
                    return 0
            else:
                if w not in haystack:
                    return 0

        score = 0
        if query_raw and entry["name"].strip().lower() == query_raw.strip().lower():
            score += 500_000
        if name_clean == clean_query:
            score += 100_000
        if title_part == clean_query:
            score += 80_000
        elif clean_query in title_part:
            score += 50_000
            if title_part.startswith(clean_query):
                score += 25_000
        if clean_query in name_clean:
            score += 35_000
            pos = name_clean.find(clean_query)
            score += 20_000 if pos == 0 else (10_000 if pos < 30 else max(0, 5_000 - pos * 10))
        if all(w in title_part for w in words):
            score += 18_000
        if q_code and q_code in code_clean:
            score += 15_000
        if clean_query in entry["group_clean"]:
            score += 6_000
        if clean_query in entry["category_clean"]:
            score += 3_000
        if name_clean:
            score += int(min(1.0, len(clean_query) / min(len(name_clean), 150)) * 3_000)
        if entry.get("tree_info"):
            for opt_clean in entry.get("tree_options", ()):
                if clean_query in opt_clean:
                    score += 65_000
                elif any(w in opt_clean.split() for w in words if w not in ("cay", "loai")):
                    score += 50_000
        return max(score, 1)

    def get_item_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        """Exact O(1) lookup by unique PL code (or unique STT like '2.3.1' -> 'PL2.3.1')."""
        norm = normalize_catalog_code(code)
        if not norm:
            return None
        if norm in self.items_by_code:
            return self.items_by_code[norm]
        if not norm.startswith("PL") and f"PL{norm}" in self.items_by_code:
            return self.items_by_code[f"PL{norm}"]
        stt_hits = self.items_by_stt.get(norm, [])
        if len(stt_hits) == 1:
            return stt_hits[0]
        return None

    def get_adjustment_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        """Exact O(1) lookup by unique DC code."""
        norm = normalize_catalog_code(code)
        return self.adjs_by_code.get(norm)

    def get_item_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """Lookup catalog item by exact or accent-insensitive name."""
        if not name:
            return None
        clean_n = remove_accents(str(name)).strip()
        if not clean_n:
            return None
        for it in self.main_catalog:
            if remove_accents(it["name"]).strip() == clean_n or remove_accents(it["raw_name"]).strip() == clean_n:
                return it
        return None

    def resolve_catalog_item(self, block_or_dict: Any) -> Optional[Dict[str, Any]]:
        """
        Resolve exact catalog item from a MainItemBlock or dict.
        Always prioritizes globally unique PL code so items from different appendices
        (e.g. Chuồng trại PL2.3.* vs Nhà ở PL1.*) can NEVER collide.
        """
        if not block_or_dict:
            return None

        if isinstance(block_or_dict, dict):
            code = block_or_dict.get("code") or block_or_dict.get("stt")
            if code:
                hit = self.get_item_by_code(str(code))
                if hit:
                    return hit
            name = block_or_dict.get("name")
            if name:
                hit = self.get_item_by_name(str(name))
                if hit:
                    return hit
            return None

        # MainItemBlock
        raw = getattr(block_or_dict, "raw_item", None)
        if isinstance(raw, dict):
            raw_code = raw.get("code")
            if raw_code:
                hit = self.get_item_by_code(str(raw_code))
                if hit:
                    return hit

        block_code = getattr(block_or_dict, "code", "")
        if block_code:
            hit = self.get_item_by_code(str(block_code))
            if hit:
                return hit

        if isinstance(raw, dict) and raw.get("name"):
            hit = self.get_item_by_name(str(raw.get("name")))
            if hit:
                return hit

        block_name = getattr(block_or_dict, "name", "")
        if block_name:
            hit = self.get_item_by_name(str(block_name))
            if hit:
                return hit
            # Match composite tree sub-option name (e.g. 'Cây Ổi', 'Cây Na')
            b_clean = remove_accents(str(block_name)).strip()
            for comp_name, info in COMPOSITE_TREE_MAP.items():
                opts = info.get("options", [])
                other_lbl = info.get("other_label", "")
                if (
                    block_name in opts
                    or any(remove_accents(o) == b_clean for o in opts)
                    or (other_lbl and remove_accents(other_lbl) in b_clean)
                ):
                    hit = self.get_item_by_name(comp_name)
                    if hit:
                        return hit

        return None

    def get_specific_sizes_and_adjs_for_block(self, parent_block: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Return (available_sizes, available_adjs) strictly for the resolved code.
        - PL02 (Section III trees/crops/aquaculture): returns (sizes, []) — ZERO Section II adjustments.
        - PL1..PL5 (Section II buildings/structures): returns ([], adjs) — ZERO Section III tree sizes.
        """
        if not parent_block:
            return [], []

        cat_item = self.resolve_catalog_item(parent_block)
        if not cat_item:
            return [], []

        code = cat_item["code"]
        if cat_item.get("pl") == "PL02":
            return list(self.sizes_by_item_code.get(code, [])), []
        return [], list(self.adjs_by_item_code.get(code, []))

    def get_adjustments_for_block(self, block: Any) -> List[Dict[str, Any]]:
        _, adjs = self.get_specific_sizes_and_adjs_for_block(block)
        return adjs

    def search_adjustments(self, query: str = "", section: str = "TẤT CẢ", limit: int = 200) -> List[Dict[str, Any]]:
        q_clean = remove_accents(query).strip()
        keywords = [w for w in q_clean.split() if w]
        results = []
        for adj in self.all_adjustments:
            if not keywords:
                results.append(adj)
                if len(results) >= limit:
                    break
                continue
            haystack = remove_accents(
                f"{adj['code']} {adj['name']} {adj['group']} {adj['category']} {adj['scope']}"
            )
            if all(kw in haystack for kw in keywords):
                results.append(adj)
                if len(results) >= limit:
                    break
        return results


# Backward-compatible alias during transition
QD46Repository = CatalogRepository
