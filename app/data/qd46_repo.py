"""
Repository for QĐ 46/2025/QĐ-UBND catalog data.
Loads JSON in-memory and provides ultra-fast accented & unaccented multi-keyword search.
"""
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import List, Dict, Any, Optional
from core.calculator import rounded_vnd, format_expression_number
from persistence.paths import get_application_dir, get_resource_path

logger = logging.getLogger(__name__)

def remove_accents(s: str) -> str:
    """Removes Vietnamese diacritics and converts to lowercase."""
    if not s:
        return ""
    norm = unicodedata.normalize('NFD', str(s))
    res = ''.join(c for c in norm if unicodedata.category(c) != 'Mn')
    return res.replace('đ', 'd').replace('Đ', 'D').lower()

COMPOSITE_TREE_MAP = {
    "Na, mơ, đào, mận": {
        "options": ["Cây Na", "Cây Mơ", "Cây Đào", "Cây Mận"],
        "has_other": False
    },
    "Táo, roi, ổi, khế, dâu da và một số cây ăn quả khác": {
        "options": ["Cây Táo", "Cây Roi", "Cây Ổi", "Cây Khế", "Cây Dâu da", "Cây ăn quả khác (Hồng Xiêm)"],
        "has_other": True,
        "other_label": "Cây ăn quả khác"
    },
    "Xoài, nhãn, vải, vú sữa, hồng": {
        "options": ["Cây Xoài", "Cây Nhãn", "Cây Vải", "Cây Vú sữa", "Cây Hồng"],
        "has_other": False
    },
    "Cây ăn quả có múi khác (chanh, quýt,…).": {
        "options": ["Cây Chanh", "Cây Quýt"],
        "has_other": True,
        "other_label": "Cây ăn quả có múi khác"
    },
    "Chanh dây, nho, gấc": {
        "options": ["Cây Chanh dây", "Cây Nho", "Cây Gấc"],
        "has_other": False
    },
    "Tro, cọ": {
        "options": ["Cây Tro", "Cây Cọ"],
        "has_other": False
    },
    "Bồ kết, tần bì": {
        "options": ["Cây Bồ kết", "Cây Tần bì"],
        "has_other": False
    },
    "Tre, mét, trúc": {
        "options": ["Cây Tre", "Cây Mét", "Cây Trúc"],
        "has_other": False
    },
    "Cây tre lấy măng(tre điền trúc, tre manh tông, tre bát độ, tre tàu)": {
        "options": ["Tre điền trúc", "Tre manh tông", "Tre bát độ", "Tre tàu"],
        "has_other": False
    },
    "Các loại cây trồng rừng nguyên liệu, và một số cây lấy gỗ gồm: Bạch đàn, keo, phi lao, xoan đâu…": {
        "options": ["Cây Bạch đàn", "Cây Keo", "Cây Phi lao", "Cây Xoan đâu", "Cây Thầu dầu", "Cây Thâu dầu", "Cây lấy gỗ khác"],
        "has_other": True,
        "other_label": "Cây lấy gỗ khác"
    },
    "Cây mưng, bàng, phượng, bằng lăng, cây trứng cá, cây ngô đồng, cây hoa sữa, cây sung, cây sanh, trâm, bao báp, muồng hoàng yến (Osaka)…": {
        "options": ["Cây Mưng", "Cây Lộc vừng", "Cây Bàng", "Cây Phượng", "Cây Bằng lăng", "Cây Trứng cá", "Cây Ngô đồng", "Cây Hoa sữa", "Cây Sung", "Cây Sanh", "Cây Trâm", "Cây Bao báp", "Cây Muồng hoàng yến (Osaka)", "Cây Mừng", "Cây Mứng", "Cây Sang", "Cây Giới", "Cây Sấu"],
        "has_other": True,
        "other_label": "Cây bóng mát khác"
    },
    "Lát hoa, lim, dỗi, gõ, nao, sến, táu, sưa, sao, trắc, muồng đen, chò chỉ, chò nâu, trầm hương, kiền kiền…": {
        "options": ["Cây Lát hoa", "Cây Lim", "Cây Dỗi", "Cây Gõ", "Cây Nao", "Cây Sến", "Cây Táu", "Cây Sưa", "Cây Sao", "Cây Trắc", "Cây Muồng đen", "Cây Chò chỉ", "Cây Chò nâu", "Cây Trầm hương", "Cây Kiền kiền"],
        "has_other": True,
        "other_label": "Cây gỗ quý khác"
    },
    "Cây sú, cây bần": {
        "options": ["Cây Sú", "Cây Bần"],
        "has_other": False
    },
    "Cây đước, vẹt, mắm": {
        "options": ["Cây Đước", "Cây Vẹt", "Cây Mắm"],
        "has_other": False
    }
}

COMPOSITE_TREE_MAP_NORMALIZED = {}
for _tree_name, _tree_info in COMPOSITE_TREE_MAP.items():
    COMPOSITE_TREE_MAP_NORMALIZED.setdefault(remove_accents(_tree_name), _tree_info)


def get_scope_tokens(scope_str) -> set:
    if not scope_str:
        return set()
    parts = re.split(r'[,;\s]+', str(scope_str).strip())
    tokens = set()
    for p in parts:
        p = p.strip().rstrip('.')
        if p:
            tokens.add(p)
    return tokens

def parse_step_adjustment(name: str):
    m = re.search(r'(tăng|giảm)\s+([0-9]+[.,][0-9]+|[0-9]+)\s*(m2|m|cm|mm)\b', name, re.IGNORECASE)
    if m:
        direction = m.group(1).lower()
        val_str = m.group(2).replace(',', '.')
        step_val = float(val_str)
        unit_dim = m.group(3)
        return {
            "direction": direction,
            "step_val": step_val,
            "unit_dim": unit_dim,
            "match": m.group(0)
        }
    m2 = re.search(r'cho\s+([0-9]+[.,][0-9]+|[0-9]+)\s*(m2|m|cm|mm)\s*(tăng|giảm)', name, re.IGNORECASE)
    if m2:
        val_str = m2.group(1).replace(',', '.')
        step_val = float(val_str)
        unit_dim = m2.group(2)
        direction = m2.group(3).lower()
        return {
            "direction": direction,
            "step_val": step_val,
            "unit_dim": unit_dim,
            "match": m2.group(0)
        }
    return None

def format_step_adj_name(orig_name: str, direction: str, orig_step_val: float, unit_dim: str, step_count: float, new_price: float) -> str:
    delta = step_count * orig_step_val
    delta_str = format_expression_number(delta) + unit_dim
    orig_str = format_expression_number(orig_step_val) + unit_dim
    times_str = format_expression_number(step_count)

    if "khoang ho" in remove_accents(orig_name).lower():
        clean_base = re.sub(r'\s*\((?:tăng|giảm)\s+[\d,\.]+\s*(?:cm|m|mm)\)', '', orig_name, flags=re.I).strip()
        dir_cap = direction.capitalize() if direction else "Tăng"
        return f"{clean_base} ({dir_cap} {delta_str})"

    pattern = re.compile(rf'({re.escape(direction)})\s+{re.escape(orig_str)}', re.IGNORECASE)
    replacement = f"\\1 {delta_str} ({times_str} lần x {orig_str})"
    new_name = pattern.sub(replacement, orig_name)
    if new_name == orig_name:
        new_name = f"{orig_name} [{direction} {delta_str} - {times_str} lần]"
    price_formatted = f"{abs(rounded_vnd(new_price)):,}".replace(',', '.') + " đồng"
    new_name = re.sub(r'mức giá\s+[0-9.,]+(\s*đồng|\s*đ)', f'mức giá {price_formatted}', new_name)
    return new_name

def get_adj_prop_key(name: str) -> str:
    clean = re.sub(r'(tăng|giảm)\s+[0-9.,]+\s*(m2|m|cm|mm)?', '', name, flags=re.IGNORECASE)
    clean = re.sub(r'điều chỉnh\s+(tăng|giảm)', 'điều chỉnh', clean, flags=re.IGNORECASE)
    clean = re.sub(r'[0-9.,]+\s*(đồng|đ)', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'[-\s]+', ' ', clean).strip().lower()
    return clean

class QD46Repository:
    def __init__(self, data_path: Optional[Path] = None) -> None:
        if data_path is None:
            data_path = get_resource_path("data", "du_lieu_qd46.json")
            if not data_path.exists():
                alt = get_application_dir() / "all_parsed_official_qd46.json"
                if alt.exists():
                    data_path = alt

        self.data_path = Path(data_path)
        self.raw_database: List[Dict[str, Any]] = []
        self.main_catalog: List[Dict[str, Any]] = []
        self.adj_by_scope: Dict[tuple, List[Dict[str, Any]]] = {}
        self.sizes_by_scope: Dict[tuple, List[Dict[str, Any]]] = {}
        self.all_adjustments: List[Dict[str, Any]] = []
        self.scope_map: Dict[str, List[Dict[str, Any]]] = {}
        self.raw_items: List[Dict[str, Any]] = []
        self.categories: List[str] = []
        self._composite_info_cache: Dict[tuple, Optional[Dict[str, Any]]] = {}
        self._search_index: List[Dict[str, Any]] = []
        self._load_data()

    def _load_data(self) -> None:
        if not self.data_path or not self.data_path.exists():
            logger.warning("Không tìm thấy dữ liệu áp giá tại %s", self.data_path)
            return
        try:
            with self.data_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)

            self.raw_database = raw
            self.main_catalog = []
            self.adj_by_scope = {}
            self.sizes_by_scope = {}
            self.all_adjustments = []
            self.scope_map = {}

            current_main = None
            for it in raw:
                itype = it.get("type", "Mục chính")
                if itype == "Mục chính":
                    raw_name = it.get("name", "").strip()
                    if raw_name.startswith("Đường kính đo bình quân"):
                        continue
                    cleaned_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', raw_name).strip()
                    if it.get("category") == "PL01 - V. CÔNG TRÌNH XÂY DỰNG, VẬT KIẾN TRÚC KHÁC":
                        stt_val = str(it.get("stt", "")).strip()
                        if stt_val.startswith("4.") and stt_val != "4.10":
                            if not cleaned_name.lower().startswith("chuồng"):
                                cleaned_name = f"Chuồng trại chăn nuôi: {cleaned_name}"
                    item_dict = {
                        "id": len(self.main_catalog),
                        "stt": str(it.get("stt", "")).strip().rstrip('.'),
                        "code": it.get("code") or str(it.get("stt", "")),
                        "name": cleaned_name,
                        "unit": it.get("unit", ""),
                        "price": float(it.get("price", 0)),
                        "pl": it.get("pl", "PL01"),
                        "category": it.get("category", ""),
                        "raw": it,
                        "adjustments": [],
                        "specific_adjs": [],
                        "specific_sizes": []
                    }
                    self.main_catalog.append(item_dict)
                    current_main = item_dict
                elif itype == "Điều chỉnh":
                    self.all_adjustments.append(it)
                    cat = it.get("category", "")
                    tokens = get_scope_tokens(it.get("scope"))
                    for tok in tokens:
                        key = (cat, tok)
                        if key not in self.adj_by_scope:
                            self.adj_by_scope[key] = []
                        self.adj_by_scope[key].append(it)
                        if tok not in self.scope_map:
                            self.scope_map[tok] = []
                        self.scope_map[tok].append(it)
                    if current_main and current_main.get("code") != "HTDD":
                        current_main["specific_adjs"].append(it)
                        current_main["adjustments"].append(it)
                elif itype == "Kích thước":
                    self.all_adjustments.append(it)
                    cat = it.get("category", "")
                    tokens = get_scope_tokens(it.get("scope"))
                    for tok in tokens:
                        key = (cat, tok)
                        if key not in self.sizes_by_scope:
                            self.sizes_by_scope[key] = []
                        self.sizes_by_scope[key].append(it)
                        if tok not in self.scope_map:
                            self.scope_map[tok] = []
                        self.scope_map[tok].append(it)
                    if current_main:
                        current_main["specific_sizes"].append(it)
                        current_main["adjustments"].append(it)

            # Ensure items from PL02 - VI (Rau củ quả, lúa, ngô, mía...) are present in main_catalog
            existing_main_names = {it.get("name") for it in self.main_catalog}
            for it in raw:
                if it.get("category") == "PL02 - VI. CÂY TRỒNG HÀNG NĂM" and it.get("name") not in existing_main_names:
                    cleaned_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', it.get("name", "")).strip()
                    item_dict = {
                        "id": len(self.main_catalog),
                        "stt": str(it.get("stt", "")).strip().rstrip('.'),
                        "code": it.get("code") or str(it.get("stt", "")),
                        "name": cleaned_name,
                        "unit": it.get("unit", "m²"),
                        "price": float(it.get("price", 0)),
                        "pl": "PL02",
                        "category": it.get("category", ""),
                        "raw": it,
                        "adjustments": [],
                        "specific_adjs": [],
                        "specific_sizes": []
                    }
                    self.main_catalog.append(item_dict)
                    existing_main_names.add(cleaned_name)

            # Ensure relocation equipment (HTDD items: Điều hòa, Xí bệt, Bình nóng lạnh, Bồn nước...) are searchable in main_catalog
            for it in raw:
                code_str = str(it.get("code") or "")
                if code_str.startswith("HTDD.") and it.get("name") not in existing_main_names:
                    cleaned_name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', it.get("name", "")).strip()
                    item_dict = {
                        "id": len(self.main_catalog),
                        "stt": str(it.get("stt", "")).strip().rstrip('.'),
                        "code": code_str,
                        "name": cleaned_name,
                        "unit": it.get("unit", "cái"),
                        "price": float(it.get("price", 0)),
                        "pl": "PL01",
                        "category": it.get("category", "PL01 - V. CÔNG TRÌNH XÂY DỰNG, VẬT KIẾN TRÚC KHÁC"),
                        "raw": it,
                        "adjustments": [],
                        "specific_adjs": [],
                        "specific_sizes": [],
                        "is_htdd_device": True
                    }
                    self.main_catalog.append(item_dict)
                    existing_main_names.add(cleaned_name)

            # Ensure adjustments for Item 4 Chuồng trại chăn nuôi (Mục 4.2 - 4.9)
            chuong_adjs = []
            for it in self.main_catalog:
                if str(it.get("stt", "")).strip() == "4.8" and "CÔNG TRÌNH XÂY DỰNG" in it.get("category", ""):
                    chuong_adjs = list(it.get("adjustments", []))
                    break
            if chuong_adjs:
                for it in self.main_catalog:
                    stt = str(it.get("stt", "")).strip()
                    if stt in ["4.2", "4.3", "4.4", "4.5", "4.6", "4.7", "4.9"] and "CÔNG TRÌNH XÂY DỰNG" in it.get("category", ""):
                        if not it.get("adjustments"):
                            it["adjustments"] = list(chuong_adjs)
                            it["specific_adjs"] = list(chuong_adjs)

            # Post-process: Gán đầy đủ adjustments và sizes cho TẤT CẢ items dựa trên scope và category
            for it in self.main_catalog:
                cat = it.get("category", "")
                stt = str(it.get("stt", "")).strip().rstrip('.')
                code = str(it.get("code", "")).strip()

                scoped_adjs = []
                if (cat, stt) in self.adj_by_scope:
                    scoped_adjs.extend(self.adj_by_scope[(cat, stt)])
                elif (cat, code) in self.adj_by_scope:
                    scoped_adjs.extend(self.adj_by_scope[(cat, code)])
                
                existing_adj_names = {a.get("name") for a in it.get("adjustments", [])}
                for adj in scoped_adjs:
                    if adj.get("name") not in existing_adj_names:
                        it["adjustments"].append(adj)
                        it["specific_adjs"].append(adj)
                        existing_adj_names.add(adj.get("name"))

                scoped_sizes = []
                if (cat, stt) in self.sizes_by_scope:
                    scoped_sizes.extend(self.sizes_by_scope[(cat, stt)])
                elif (cat, code) in self.sizes_by_scope:
                    scoped_sizes.extend(self.sizes_by_scope[(cat, code)])

                existing_size_names = {s.get("name") for s in it.get("specific_sizes", [])}
                for sz in scoped_sizes:
                    if sz.get("name") not in existing_size_names:
                        it["specific_sizes"].append(sz)
                        it["adjustments"].append(sz)
                        existing_size_names.add(sz.get("name"))

            self.main_items = self.main_catalog
            self.raw_items = self.main_catalog

            # Extract categories
            cats = set()
            for it in self.main_catalog:
                c = it.get("category")
                if c:
                    cats.add(c.strip())
            self.categories = sorted(list(cats))
            self._build_search_index()
        except Exception:
            logger.exception("Không thể đọc dữ liệu áp giá tại %s", self.data_path)

    def _build_search_index(self) -> None:
        """Normalize catalog fields once so each keystroke only scores cached text."""
        self._search_index = []
        self._composite_info_cache.clear()

        for item in self.raw_items:
            name = str(item.get("name", ""))
            category = str(item.get("category", ""))
            code = str(item.get("code", ""))
            name_clean = remove_accents(name).strip().lower()
            category_clean = remove_accents(category).strip().lower()
            code_clean = remove_accents(code).strip().lower()
            tree_info = self.get_composite_tree_info(name, category)
            tree_options = tuple(
                remove_accents(option)
                for option in (tree_info.get("options", []) if tree_info else [])
            )

            haystack = f"{code_clean} {name_clean} {category_clean}"
            if tree_options:
                haystack += " " + " ".join(tree_options)
                if tree_info.get("has_other"):
                    haystack += " " + remove_accents(tree_info.get("other_label", ""))

            self._search_index.append({
                "item": item,
                "name": name,
                "name_clean": name_clean,
                "category_clean": category_clean,
                "category_haystack": remove_accents(f"{category} {name}").lower(),
                "code_clean": code_clean,
                "haystack": haystack,
                "title_part": re.split(r"[:;]", name_clean)[0].strip(),
                "section": self.get_section_of_item(item),
                "tree_info": tree_info,
                "tree_options": tree_options,
            })

    def get_section_of_item(self, it: Dict[str, Any]) -> str:
        cat_str = str(it.get("category", "")).lower()
        pl_str = str(it.get("code", "")).lower() + " " + str(it.get("pl", "")).lower() + " " + cat_str
        name_str = str(it.get("name", "")).lower()

        if "pl02" in pl_str or it.get("pl") == "PL02" or "hoa mau" in cat_str or cat_str.startswith("pl02"):
            return "III"
        elif "đất" in cat_str or ("đất" in name_str and not any(k in name_str for k in ["gạch đá", "nền", "đào", "đất nung", "trên đất", "cây"])):
            return "I"
        elif "cây" in cat_str:
            return "III"
        else:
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

        if ("cây" in category.lower() or "hoa màu" in category.lower()) and ("," in name_strip or ";" in name_strip):
            parts = [p.strip() for p in re.split(r'[,;]', name_strip) if p.strip()]
            if len(parts) >= 2 and not any(k in name_strip.lower() for k in ["chi phí", "công chăm", "trang thiết bị"]):
                opts = []
                has_other = False
                other_lbl = "Cây khác"
                for p in parts:
                    if "khác" in p.lower() or "…" in p or "..." in p:
                        has_other = True
                        clean_other = re.sub(r'[…\.]', '', p).strip()
                        if clean_other:
                            other_lbl = clean_other
                    else:
                        opt = p.strip()
                        if not opt.lower().startswith("cây "):
                            opt = "Cây " + opt
                        opts.append(opt)
                if opts:
                    info = {
                        "options": opts,
                        "has_other": has_other,
                        "other_label": other_lbl
                    }
                    self._composite_info_cache[cache_key] = info
                    return info

        self._composite_info_cache[cache_key] = None
        return None

    def match_sub_option(self, query: str, options: List[str]) -> str:
        if not query or not options:
            return options[0] if options else ""
        q_clean = remove_accents(query).strip().lower()
        q_words = [w for w in q_clean.split() if w not in ["cay", "loai"]]
        if not q_words:
            return options[0]

        # Pass 1: exact word match in option words
        for opt in options:
            opt_words = remove_accents(opt).strip().lower().split()
            if any(qw in opt_words for qw in q_words):
                return opt

        # Pass 2: substring match (for query words with length >= 3)
        for opt in options:
            opt_clean = remove_accents(opt).strip().lower()
            if any(qw in opt_clean for qw in q_words if len(qw) >= 3):
                return opt

        return options[0]

    def search(self, query: str = "", section_filter: str = "TẤT CẢ", max_results: int = 200, category_filter: str = "all", limit: Optional[int] = None) -> List[Dict[str, Any]]:
        if limit is not None:
            max_results = limit
        clean_q = remove_accents(query).strip().lower()
        q_words = [w for w in re.findall(r'[\w]+', clean_q) if w]
        clean_cat_filter = remove_accents(category_filter).strip().lower() if category_filter else "all"

        scored_results = []
        for search_entry in self._search_index:
            it = search_entry["item"]
            # Category filter
            if clean_cat_filter and clean_cat_filter != "all":
                if clean_cat_filter not in search_entry["category_haystack"]:
                    continue

            # Section filter
            sec = search_entry["section"]
            if section_filter == "MỤC I (ĐẤT ĐAI)" and sec != "I":
                continue
            if section_filter == "MỤC II (NHÀ CỬA, VẬT KIẾN TRÚC)" and sec != "II":
                continue
            if section_filter == "MỤC III (CÂY CỐI, HOA MÀU)" and sec != "III":
                continue

            if not clean_q:
                scored_results.append((0, it))
                if len(scored_results) >= max_results:
                    break
                continue

            score = self._compute_relevance(
                it,
                clean_q,
                q_words,
                query_raw=query,
                search_entry=search_entry,
            )
            if score > 0:
                scored_results.append((score, it))

        if clean_q:
            scored_results.sort(key=lambda x: x[0], reverse=True)

        return [item for score, item in scored_results[:max_results]]

    def _compute_relevance(
        self,
        it: Dict[str, Any],
        clean_query: str,
        words: List[str],
        query_raw: str = "",
        search_entry: Optional[Dict[str, Any]] = None,
    ) -> int:
        if search_entry is None:
            name = it.get("name", "")
            name_clean = remove_accents(name).strip().lower()
            cat_clean = remove_accents(it.get("category", "")).strip().lower()
            code_clean = remove_accents(it.get("code", "")).strip().lower()
            tree_info = self.get_composite_tree_info(name, it.get("category", ""))
            tree_options = tuple(
                remove_accents(option)
                for option in (tree_info.get("options", []) if tree_info else [])
            )
            haystack = f"{code_clean} {name_clean} {cat_clean}"
            if tree_options:
                haystack += " " + " ".join(tree_options)
                if tree_info.get("has_other"):
                    haystack += " " + remove_accents(tree_info.get("other_label", ""))
            title_part = re.split(r"[:;]", name_clean)[0].strip()
        else:
            name = search_entry["name"]
            name_clean = search_entry["name_clean"]
            cat_clean = search_entry["category_clean"]
            code_clean = search_entry["code_clean"]
            haystack = search_entry["haystack"]
            title_part = search_entry["title_part"]
            tree_info = search_entry["tree_info"]
            tree_options = search_entry["tree_options"]

        for w in words:
            if len(w) <= 4:
                if not re.search(r'\b' + re.escape(w) + r'\b', haystack):
                    return 0
            else:
                if w not in haystack:
                    return 0

        score = 0
        if query_raw and name.strip().lower() == query_raw.strip().lower():
            score += 500000

        if name_clean == clean_query:
            score += 100000

        if title_part == clean_query:
            score += 80000
        elif clean_query in title_part:
            score += 50000
            if title_part.startswith(clean_query):
                score += 25000

        if clean_query in name_clean:
            score += 35000
            pos = name_clean.find(clean_query)
            if pos == 0:
                score += 20000
            elif pos < 30:
                score += 10000
            else:
                score += max(0, 5000 - pos * 10)

        if all(w in title_part for w in words):
            score += 18000

        positions = [name_clean.find(w) for w in words if name_clean.find(w) >= 0]
        if len(positions) == len(words):
            span = max(positions) - min(positions)
            score += max(0, 8000 - span * 25)
            score += max(0, 5000 - min(positions) * 20)

        if clean_query == code_clean:
            score += 90000
        elif clean_query in code_clean:
            score += 15000

        if clean_query in cat_clean:
            score += 3000

        if len(name_clean) > 0:
            coverage = min(1.0, len(clean_query) / min(len(name_clean), 150))
            score += int(coverage * 3000)

        # Boost for composite tree sub-options
        if tree_info:
            for opt_clean in tree_options:
                if clean_query in opt_clean:
                    score += 65000
                elif any(w in opt_clean.split() for w in words if w not in ["cay", "loai"]):
                    score += 50000

        return score

    def get_adjustments_for_block(self, block: Any) -> List[Dict[str, Any]]:
        """Returns the best matching specifications/adjustments for a MainItemBlock."""
        if not block:
            return []

        # 1. From raw_item adjustments
        raw = getattr(block, "raw_item", {}) or {}
        if isinstance(raw, dict) and raw.get("adjustments"):
            return list(raw["adjustments"])

        block_name = getattr(block, "name", "")
        block_sec = getattr(block, "section", "II")
        block_clean = remove_accents(block_name).strip().lower()

        if "ho tro di doi" in block_clean or getattr(block, "code", "") == "HTDD":
            return []

        # 2. If Tree (Section III)
        if block_sec == "III":
            # Check composite map
            for comp_name, info in COMPOSITE_TREE_MAP.items():
                opts = info.get("options", [])
                other_lbl = info.get("other_label", "")
                if (block_name in opts or 
                    any(remove_accents(o) in block_clean for o in opts) or 
                    block_clean in remove_accents(comp_name).lower() or
                    (other_lbl and remove_accents(other_lbl).lower() in block_clean)):
                    for m in self.main_items:
                        if m.get("name") == comp_name and m.get("adjustments"):
                            return list(m["adjustments"])
            # Direct tree matching
            for m in self.main_items:
                if self.get_section_of_item(m) == "III":
                    m_clean = remove_accents(m.get("name", "")).strip().lower()
                    if block_clean and (block_clean in m_clean or m_clean in block_clean):
                        if m.get("adjustments"):
                            return list(m["adjustments"])

        # 3. If Building / Structure (Section II)
        if block_sec == "II":
            # Match by name in main_items
            for m in self.main_items:
                if self.get_section_of_item(m) == "II":
                    m_clean = remove_accents(m.get("name", "")).strip().lower()
                    if block_clean and len(block_clean) >= 6 and (block_clean in m_clean or m_clean in block_clean):
                        if m.get("adjustments"):
                            return list(m["adjustments"])
            # Match by STT or scope
            stt = str(getattr(block, "stt", "")).strip()
            if stt and stt in self.scope_map:
                return list(self.scope_map[stt])

        # 4. Fallback by Category in all_adjustments
        cat_str = raw.get("category", "") if isinstance(raw, dict) else ""
        if cat_str:
            matched_cat_adjs = [a for a in self.all_adjustments if a.get("category") == cat_str]
            if matched_cat_adjs:
                return list(matched_cat_adjs[:40])

        # 5. Fallback: return general adjustments matching the section
        sec_adjs = [a for a in self.all_adjustments if self.get_section_of_item(a) == block_sec]
        if sec_adjs:
            return list(sec_adjs[:30])

        return list(self.all_adjustments[:30])

    def search_adjustments(self, query: str = "", section: str = "TẤT CẢ", limit: int = 200) -> List[Dict[str, Any]]:
        """Fast multi-keyword search across all 1,133 adjustments and specifications."""
        q_clean = remove_accents(query).strip().lower()
        keywords = [w for w in q_clean.split() if w]

        results = []
        for adj in self.all_adjustments:
            # Section filter
            if section != "TẤT CẢ":
                adj_sec = self.get_section_of_item(adj)
                if adj_sec != section:
                    continue

            if not keywords:
                results.append(adj)
                if len(results) >= limit:
                    break
                continue

            # Search in name, category, note, scope
            name_clean = remove_accents(adj.get("name", "")).lower()
            cat_clean = remove_accents(adj.get("category", "")).lower()
            note_clean = remove_accents(adj.get("note", "")).lower()
            scope_clean = remove_accents(adj.get("scope", "")).lower()
            haystack = f"{name_clean} {cat_clean} {note_clean} {scope_clean}"

            if all(kw in haystack for kw in keywords):
                results.append(adj)
                if len(results) >= limit:
                    break

        return results

    def get_specific_sizes_and_adjs_for_block(self, parent_block: Any) -> tuple:
        """Resolves exact sizes and adjustments for a parent block matching the original logic in gui.py."""
        if not parent_block:
            return [], []

        raw_item = getattr(parent_block, "raw_item", {}) or {}
        stt_token = str(raw_item.get("stt", "")).strip().rstrip('.') or getattr(parent_block, "code", "")
        cat = raw_item.get("category", "")
        block_name = getattr(parent_block, "name", "").strip()
        block_sec = getattr(parent_block, "section", "II")
        clean_block_name = remove_accents(block_name).lower().strip()

        raw_cat = str(raw_item.get("category", "")).strip()
        raw_pl = str(raw_item.get("pl", "")).strip()
        bld_kws = ["nha", "mai", "cot", "mong", "tuong", "chuong", "hang rao", "cong", "san", "be ", "gieng", "muong", "kenh", "duong", "ranh", "tran", "cua", "vach", "lop", "khung", "sat", "thep", "ton", "fibro", "ximang", "gach", "da hoc", "da dam", "btct", "be tong", "op lat", "lang", "cau thang", "quat", "bo cua"]
        has_bld = any(k in clean_block_name for k in bld_kws)
        tree_starters = ["cay ", "buoi ", "cam ", "dao ", "man ", "mit ", "chuoi ", "keo ", "tram ", "hoa mau ", "lua ", "rau ", "oi ", "xoai ", "nhan ", "vai ", "thong ", "chanh "]
        is_tree_block = (
            str(block_sec).startswith("III")
            or raw_pl == "PL02"
            or "pl02" in raw_cat.lower()
            or "cây" in raw_cat.lower()
            or "hoa màu" in raw_cat.lower()
            or getattr(parent_block, "unit", "") in ["cây", "gốc", "bụi"]
            or (not has_bld and any(clean_block_name.startswith(s) for s in tree_starters))
        )
        target_pl_sec = "III" if is_tree_block else ("I" if str(block_sec) == "I" or "đất" in clean_block_name else "II")
        if is_tree_block and not str(block_sec).startswith("III"):
            try:
                parent_block.section = "III"
            except Exception:
                pass

        # Check Hỗ trợ di dời (Relocation Equipment)
        if "ho tro di doi" in clean_block_name or getattr(parent_block, "code", "") == "HTDD":
            for item in self.main_catalog:
                if item.get("code") == "HTDD" or "ho tro di doi" in remove_accents(item.get("name", "")).lower():
                    return list(item.get("specific_sizes") or []), []
            return list(raw_item.get("specific_sizes") or []), []

        # 1. Lookup catalog item reference
        raw_catalog_item = None

        # Priority 0: Exact match via raw_item reference (when block.name displays scanned survey text)
        raw_cat_name = raw_item.get("name")
        raw_cat_code = raw_item.get("code")
        raw_cat_id = raw_item.get("id")
        if raw_cat_name:
            for item in self.main_catalog:
                if item.get("name") == raw_cat_name:
                    if self.get_section_of_item(item) == target_pl_sec:
                        raw_catalog_item = item
                        break
        if not raw_catalog_item and raw_cat_code and raw_cat_code != "HTDD":
            for item in self.main_catalog:
                if item.get("code") == raw_cat_code:
                    if self.get_section_of_item(item) == target_pl_sec:
                        raw_catalog_item = item
                        break
        if not raw_catalog_item and raw_cat_id is not None:
            for item in self.main_catalog:
                if item.get("id") == raw_cat_id:
                    if self.get_section_of_item(item) == target_pl_sec:
                        raw_catalog_item = item
                        break

        # Priority 1: Exact name match with catalog
        if not raw_catalog_item and block_name:
            for item in self.main_catalog:
                if item.get("name") == block_name:
                    if self.get_section_of_item(item) == target_pl_sec:
                        raw_catalog_item = item
                        break

        # Priority 2: Accent-free / case-insensitive name match
        if not raw_catalog_item and clean_block_name:
            for item in self.main_catalog:
                if remove_accents(item.get("name", "")).lower().strip() == clean_block_name:
                    if self.get_section_of_item(item) == target_pl_sec:
                        raw_catalog_item = item
                        break

        # Priority 3: Check composite tree variety (e.g. Cây Đào from "Na, mơ, đào, mận")
        if not raw_catalog_item and target_pl_sec == "III":
            for comp_name, info in COMPOSITE_TREE_MAP.items():
                opts = info.get("options", [])
                other_lbl = info.get("other_label", "")
                if (block_name in opts or 
                    any(remove_accents(o).lower() == clean_block_name for o in opts) or 
                    clean_block_name in remove_accents(comp_name).lower() or
                    (other_lbl and remove_accents(other_lbl).lower() in clean_block_name)):
                    for item in self.main_catalog:
                        if item.get("name") == comp_name:
                            raw_catalog_item = item
                            break
                    if raw_catalog_item:
                        break

        # Priority 4: Verify raw_id ONLY IF the catalog name is consistent with block_name and section
        if not raw_catalog_item:
            raw_id = raw_item.get("id")
            if raw_id is not None:
                for item in self.main_catalog:
                    if item.get("id") == raw_id and self.get_section_of_item(item) == target_pl_sec:
                        it_clean = remove_accents(item.get("name", "")).lower().strip()
                        # Strictly verify name compatibility to prevent index-shift mismatches
                        if not clean_block_name or it_clean == clean_block_name or clean_block_name in it_clean or it_clean in clean_block_name:
                            raw_catalog_item = item
                        break

        # Priority 5: Fallback search if still not found
        if not raw_catalog_item and block_name:
            sec_filter = "MỤC III (CÂY CỐI, HOA MÀU)" if target_pl_sec == "III" else ("MỤC I (BỒI THƯỜNG ĐẤT)" if target_pl_sec == "I" else "MỤC II (VẬT KIẾN TRÚC)")
            search_res = self.search(block_name, section_filter=sec_filter, limit=5)
            if search_res:
                raw_catalog_item = search_res[0]

        if raw_catalog_item:
            cat = raw_catalog_item.get("category", "") or cat
            stt_token = str(raw_catalog_item.get("stt", "")).strip().rstrip('.') or stt_token
            specific_sizes = raw_catalog_item.get("specific_sizes") or []
            specific_adjs = raw_catalog_item.get("specific_adjs") or []
        else:
            specific_sizes = raw_item.get("specific_sizes") or []
            specific_adjs = raw_item.get("specific_adjs") or []

        # Sizes: Prioritize exact sizes directly under this main item in QĐ 46
        available_sizes = list(specific_sizes)
        if not available_sizes and cat and stt_token:
            available_sizes = list(self.sizes_by_scope.get((cat, stt_token), []))

        # Adjustments: Prioritize specific adjustments, merge with category-scoped adjustments
        if target_pl_sec == "III":
            # Trees/crops strictly have NO Section II building adjustments
            available_adjs = []
        else:
            available_adjs = list(specific_adjs)
            if cat and stt_token:
                scoped_adjs = self.adj_by_scope.get((cat, stt_token), [])
                existing_names = {a.get("name") for a in available_adjs}
                for a in scoped_adjs:
                    if a.get("name") not in existing_names:
                        available_adjs.append(a)
                        existing_names.add(a.get("name"))

        return available_sizes, available_adjs

    def get_item_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        """Lookup catalog item by code or STT."""
        clean_code = str(code or "").strip().rstrip('.')
        if not clean_code:
            return None
        for it in self.main_catalog:
            if str(it.get("code", "")).strip().rstrip('.') == clean_code or str(it.get("stt", "")).strip().rstrip('.') == clean_code:
                return it
        return None

    def get_item_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """Lookup catalog item by exact or accent-insensitive name."""
        if not name:
            return None
        clean_n = remove_accents(str(name)).strip().lower()
        if not clean_n:
            return None
        for it in self.main_catalog:
            if remove_accents(it.get("name", "")).strip().lower() == clean_n:
                return it
        return None

    def resolve_catalog_item(self, block_or_dict: Any) -> Optional[Dict[str, Any]]:
        """Robustly resolve catalog item from a MainItemBlock or dict, checking raw_item, code, and name."""
        if not block_or_dict:
            return None

        # 1. If already a valid catalog dict with name and price
        if isinstance(block_or_dict, dict) and block_or_dict.get("name") and "price" in block_or_dict:
            # Verify if this dict is an actual catalog item (has id or adjustments or matching name in catalog)
            name_check = block_or_dict.get("name")
            matched = self.get_item_by_name(name_check)
            if matched:
                return matched
            if "category" in block_or_dict or "pl" in block_or_dict:
                return block_or_dict

        # 2. If it's a MainItemBlock
        raw = getattr(block_or_dict, "raw_item", None)
        if isinstance(raw, dict) and raw.get("name") and ("category" in raw or "pl" in raw or "specific_adjs" in raw):
            matched = self.get_item_by_name(raw.get("name"))
            if matched:
                return matched
            return raw

        # 3. Check code
        code = getattr(block_or_dict, "code", "") or (block_or_dict.get("code") if isinstance(block_or_dict, dict) else "")
        if code:
            matched_code = self.get_item_by_code(code)
            if matched_code:
                return matched_code

        # 4. Check name
        b_name = getattr(block_or_dict, "name", "") or (block_or_dict.get("name") if isinstance(block_or_dict, dict) else "")
        if b_name:
            matched_name = self.get_item_by_name(b_name)
            if matched_name:
                return matched_name

        # 5. Fuzzy match from repository search
        if b_name:
            res = self.search(b_name, limit=1)
            if res:
                return res[0]

        return None
