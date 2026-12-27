"""
Core domain models for Compensation Appraisal (QĐ 46 Hà Tĩnh).
Decoupled from any GUI framework.
"""
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional
from core.calculator import amount_vnd, finite_number, format_expression_number, expression_value_or_number


def _text_value(value: Any, field_name: str = "Trường văn bản") -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        raise ValueError(f"{field_name} phải là văn bản")
    return str(value)

def is_sec_i(sec: Any) -> bool:
    s = str(sec or "").strip()
    return s == "I" or s.startswith("I.")

def is_sec_ii(sec: Any) -> bool:
    s = str(sec or "").strip()
    return s == "II" or s.startswith("II.")

def is_sec_iii(sec: Any) -> bool:
    s = str(sec or "").strip()
    return s == "III" or s.startswith("III.")

@dataclass
class AdjustmentItem:
    name: str = ""
    code: str = ""
    unit: str = ""
    qty: float = 0.0
    qty_expr: str = ""
    price: float = 0.0
    price_expr: str = ""
    scope: str = ""
    he_so: float = 1.0
    he_so_expr: str = ""
    notes: str = ""
    item_type: str = "Điều chỉnh"  # "Điều chỉnh" hoặc "Quy cách"

    def __post_init__(self):
        if self.name:
            import re
            self.name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(self.name)).strip()

    @property
    def amount(self) -> float:
        hs = self.he_so if self.he_so is not None else 1.0
        qty = expression_value_or_number(self.qty, self.qty_expr)
        coefficient = expression_value_or_number(hs, self.he_so_expr)
        return amount_vnd(qty, self.price, coefficient)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "code": self.code,
            "unit": self.unit,
            "qty": self.qty,
            "qty_expr": self.qty_expr,
            "price": self.price,
            "price_expr": self.price_expr,
            "scope": self.scope,
            "he_so": self.he_so,
            "he_so_expr": self.he_so_expr,
            "notes": self.notes,
            "item_type": self.item_type,
            "type": self.item_type
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_he_so: float = 1.0) -> "AdjustmentItem":
        itype = data.get("item_type") or data.get("type", "Điều chỉnh")
        raw_hs = data.get("he_so")
        hs = finite_number(raw_hs, "Hệ số điều chỉnh") if raw_hs is not None and str(raw_hs).strip() not in ("", "None") else finite_number(default_he_so, "Hệ số điều chỉnh")
        if hs <= 0:
            raise ValueError("Hệ số điều chỉnh phải lớn hơn 0")
        hs_expr = _text_value(data.get("he_so_expr", ""), "Biểu thức hệ số").strip()
        if not hs_expr and hs != 1.0:
            hs_expr = format_expression_number(hs)
        return cls(
            name=_text_value(data.get("name", ""), "Tên điều chỉnh"),
            code=_text_value(data.get("code", ""), "Mã điều chỉnh"),
            unit=_text_value(data.get("unit", ""), "Đơn vị điều chỉnh"),
            qty=finite_number(data.get("qty", 0.0), "Khối lượng điều chỉnh"),
            qty_expr=_text_value(data.get("qty_expr", ""), "Biểu thức khối lượng"),
            price=finite_number(data.get("price", 0.0), "Đơn giá điều chỉnh"),
            price_expr=_text_value(data.get("price_expr", ""), "Biểu thức đơn giá"),
            scope=_text_value(data.get("scope", ""), "Phạm vi điều chỉnh"),
            he_so=hs,
            he_so_expr=hs_expr,
            notes=_text_value(data.get("notes", ""), "Ghi chú điều chỉnh"),
            item_type=_text_value(itype, "Loại điều chỉnh")
        )

@dataclass
class MainItemBlock:
    stt: Any = ""
    name: str = ""
    code: str = ""
    unit: str = ""
    qty: float = 0.0
    qty_expr: str = ""
    price: float = 0.0
    price_expr: str = ""
    base_price: Optional[float] = None
    raw_item: Dict[str, Any] = field(default_factory=dict)
    section: str = "II.a"  # "I": Đất đai, "II.a": VKT Trong mốc, "II.b": VKT Ngoài mốc, "III.a": Cây Trong mốc, "III.b": Cây Ngoài mốc
    he_so: Optional[float] = 1.0
    he_so_expr: str = ""
    base_he_so: Optional[float] = None
    notes: str = ""
    adjustments: List[AdjustmentItem] = field(default_factory=list)
    custom_stt: bool = False
    pricing_mode: int = 2
    source_page: Optional[int] = None
    source_y: Optional[int] = None
    source_y_top: Optional[int] = None
    source_y_bottom: Optional[int] = None
    id: str = field(default_factory=lambda: f"blk_{uuid.uuid4().hex[:10]}")

    def __post_init__(self):
        if self.name:
            import re
            self.name = re.sub(r'^[\s\-\–\—\•\*\+]+', '', str(self.name)).strip()
        if self.base_price is None and self.price != 0:
            self.base_price = self.price
        if self.base_he_so is None and self.he_so is not None:
            self.base_he_so = self.he_so

    @property
    def is_composite_parent(self) -> bool:
        """True if composite category parent with zero unit price (Trees in Sec III, Aquaculture, or Relocation Support)."""
        if self.price == 0 and len(self.adjustments) > 0:
            if self.section.startswith("III"):
                return True
            import unicodedata
            norm = unicodedata.normalize('NFD', str(self.name))
            clean_name = ''.join(c for c in norm if unicodedata.category(c) != 'Mn').replace('đ', 'd').replace('Đ', 'D').lower()
            if self.code == "HTDD" or any(k in clean_name for k in ["ho tro di doi", "di doi", "nuoi", "thuy san", "ca", "tom", "cua", "ngheu"]):
                return True
        return False

    @property
    def is_composite_tree_parent(self) -> bool:
        return self.is_composite_parent

    def is_adjustment_merged(self, adj: AdjustmentItem) -> bool:
        """In Mode 1 (Section II, non-composite), only merge adjustments with the same quantity as the main item."""
        if self.pricing_mode != 1 or not is_sec_ii(self.section) or self.is_composite_parent:
            return False
        try:
            main_qty = float(expression_value_or_number(self.qty, self.qty_expr))
            adj_qty = float(expression_value_or_number(adj.qty, adj.qty_expr))
            return abs(main_qty - adj_qty) < 1e-6
        except (TypeError, ValueError):
            return False

    @property
    def net_unit_price(self) -> float:
        """Unit price after adding/subtracting merged same-quantity child adjustments (for Section II Mode 1)."""
        base = self.base_price if self.base_price is not None else self.price
        merged_adjs = [adj for adj in self.adjustments if self.is_adjustment_merged(adj)]
        if merged_adjs:
            exact_base = Decimal(str(finite_number(base, "Đơn giá gốc")))
            exact_adjustments = sum((Decimal(str(finite_number(adj.price, "Đơn giá điều chỉnh"))) for adj in merged_adjs), Decimal("0"))
            return float(exact_base + exact_adjustments)
        return finite_number(self.price, "Đơn giá")

    @property
    def direct_amount(self) -> float:
        """Amount of the main row itself (including only merged same-quantity adjustments in Mode 1)."""
        if self.is_composite_parent:
            return 0.0
        hs = self.he_so if self.he_so is not None else (self.base_he_so if self.base_he_so is not None else 1.0)
        merged_adjs = [adj for adj in self.adjustments if self.is_adjustment_merged(adj)]
        if merged_adjs:
            base = self.base_price if self.base_price is not None else self.price
            net_price = Decimal(str(finite_number(base, "Đơn giá gốc"))) + sum(
                (Decimal(str(finite_number(adj.price, "Đơn giá điều chỉnh"))) for adj in merged_adjs),
                Decimal("0")
            )
            qty = expression_value_or_number(self.qty, self.qty_expr)
            coefficient = expression_value_or_number(hs, self.he_so_expr)
            return amount_vnd(qty, net_price, coefficient)
        qty = expression_value_or_number(self.qty, self.qty_expr)
        coefficient = expression_value_or_number(hs, self.he_so_expr)
        return amount_vnd(qty, self.price, coefficient)

    @property
    def amount(self) -> float:
        """Total amount of the main block including all child adjustments/specifications."""
        if self.is_composite_parent:
            return sum(adj.amount for adj in self.adjustments)
        standalone_adj_total = sum(adj.amount for adj in self.adjustments if not self.is_adjustment_merged(adj))
        return self.direct_amount + standalone_adj_total

    def to_dict(self) -> Dict[str, Any]:
        slim_raw: Dict[str, Any] = {}
        if isinstance(self.raw_item, dict) and self.raw_item:
            for k in ("code", "name", "pl", "unit", "price", "category", "group"):
                if k in self.raw_item and self.raw_item[k] not in (None, ""):
                    slim_raw[k] = self.raw_item[k]
        return {
            "id": self.id,
            "stt": self.stt,
            "name": self.name,
            "code": self.code,
            "unit": self.unit,
            "qty": self.qty,
            "qty_expr": self.qty_expr,
            "price": self.price,
            "price_expr": self.price_expr,
            "base_price": self.base_price,
            "raw_item": slim_raw,
            "section": self.section,
            "he_so": self.he_so,
            "he_so_expr": self.he_so_expr,
            "base_he_so": self.base_he_so,
            "notes": self.notes,
            "adjustments": [adj.to_dict() for adj in self.adjustments],
            "custom_stt": self.custom_stt,
            "source_page": self.source_page,
            "source_y": self.source_y,
            "source_y_top": self.source_y_top,
            "source_y_bottom": self.source_y_bottom,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_house_he_so: float = 1.1, section_rate: float = 1.0) -> "MainItemBlock":
        if not isinstance(data, dict):
            raise ValueError("Hạng mục phải là object")
        raw_adjustments = data.get("adjustments", [])
        if not isinstance(raw_adjustments, list) or any(not isinstance(a, dict) for a in raw_adjustments):
            raise ValueError("Danh sách điều chỉnh không hợp lệ")
        adjs = [AdjustmentItem.from_dict(a) for a in raw_adjustments]
        raw_hs = data.get("he_so")
        hs = finite_number(raw_hs, "Hệ số") if raw_hs is not None and str(raw_hs).strip() not in ("", "None") else None
        raw_base_hs = data.get("base_he_so")
        base_hs = finite_number(raw_base_hs, "Hệ số gốc") if raw_base_hs is not None and str(raw_base_hs).strip() not in ("", "None") else None
        if hs is not None and hs <= 0:
            raise ValueError("Hệ số phải lớn hơn 0")
        if base_hs is not None and base_hs <= 0:
            raise ValueError("Hệ số gốc phải lớn hơn 0")
        raw_bp = data.get("base_price")
        bp = finite_number(raw_bp, "Đơn giá gốc") if raw_bp is not None and str(raw_bp).strip() not in ("", "None") else None
        sec = _text_value(data.get("section", "II.a"), "Phân nhóm") or "II.a"
        if sec == "II":
            sec = "II.a"
        elif sec == "III":
            sec = "III.a"

        is_comp = bool(data.get("is_composite_parent"))
        hs_expr = _text_value(data.get("he_so_expr", ""), "Biểu thức hệ số").strip()
        if is_sec_ii(sec) and not is_comp:
            if base_hs is None:
                if hs is not None:
                    if section_rate <= 0:
                        raise ValueError("Hệ số phân nhóm phải lớn hơn 0 để nạp hệ số hiệu lực")
                    base_hs = hs / section_rate
                else:
                    base_hs = finite_number(default_house_he_so, "Hệ số mặc định nhà")
            if hs is None:
                hs = base_hs * section_rate
                hs_expr = f"{format_expression_number(base_hs)}*{format_expression_number(section_rate)}" if section_rate != 1.0 else (format_expression_number(base_hs) if base_hs != 1.0 else "")
            for a in adjs:
                if a.he_so is None:
                    a.he_so = hs
                    a.he_so_expr = hs_expr
        elif is_sec_iii(sec) and not is_comp:
            if hs is None:
                hs = 1.0
            if base_hs is None:
                base_hs = 1.0

        return cls(
            stt=data.get("stt", ""),
            name=_text_value(data.get("name", ""), "Tên hạng mục"),
            code=_text_value(data.get("code", ""), "Mã hạng mục"),
            unit=_text_value(data.get("unit", ""), "Đơn vị hạng mục"),
            qty=finite_number(data.get("qty", 0.0), "Khối lượng"),
            qty_expr=_text_value(data.get("qty_expr", ""), "Biểu thức khối lượng"),
            price=finite_number(data.get("price", 0.0), "Đơn giá"),
            price_expr=_text_value(data.get("price_expr", ""), "Biểu thức đơn giá"),
            base_price=bp,
            raw_item=data.get("raw_item") if isinstance(data.get("raw_item"), dict) else {},
            section=sec,
            he_so=hs,
            he_so_expr=hs_expr,
            base_he_so=base_hs,
            notes=_text_value(data.get("notes", ""), "Ghi chú hạng mục"),
            adjustments=adjs,
            custom_stt=bool(data.get("custom_stt", False)),
            source_page=int(data["source_page"]) if data.get("source_page") not in (None, "") else None,
            source_y=int(data["source_y"]) if data.get("source_y") not in (None, "") else None,
            source_y_top=int(data["source_y_top"]) if data.get("source_y_top") not in (None, "") else None,
            source_y_bottom=int(data["source_y_bottom"]) if data.get("source_y_bottom") not in (None, "") else None,
            id=_text_value(data.get("id", ""), "Mã định danh hạng mục").strip() or f"blk_{uuid.uuid4().hex[:10]}",
        )

@dataclass
class Household:
    id: str = field(default_factory=lambda: f"hh_{uuid.uuid4().hex}")
    owner_name: str = ""
    owner_cccd: str = ""
    owner_cccd_issue_date: str = ""
    owner_address: str = ""
    land_plot: str = ""
    owner_phone: str = ""
    so_bbkd: str = ""
    so_bbag: str = ""
    calc_date: str = ""
    notes: str = ""
    blocks: List[MainItemBlock] = field(default_factory=list)
    has_ngoai_moc: bool = False
    default_house_coefficient: float = 1.1
    section_coefficients: Dict[str, float] = field(default_factory=lambda: {
        "II.a": 1.0,
        "II.b": 0.7,
        "II.b.2": 0.5,
        "III.a": 1.0,
        "III.b": 0.7,
        "III.b.2": 0.5
    })
    section_names: Dict[str, str] = field(default_factory=lambda: {
        "I": "Đất đai",
        "II": "Nhà cửa, vật kiến trúc",
        "II.a": "Nhà cửa, vật kiến trúc (Trong mốc)",
        "II.b": "Nhà cửa, vật kiến trúc (Ngoài mốc - Hỗ trợ 70%)",
        "II.b.2": "Nhà cửa, vật kiến trúc (Ngoài mốc - Hỗ trợ 50%)",
        "III": "Cây cối, hoa màu",
        "III.a": "Cây cối, hoa màu (Trong mốc)",
        "III.b": "Cây cối, hoa màu (Ngoài mốc - Hỗ trợ 70%)",
        "III.b.2": "Cây cối, hoa màu (Ngoài mốc - Hỗ trợ 50%)"
    })

    active_ngoai_moc_sections: List[str] = field(default_factory=list)
    source_pdf_path: str = ""

    def get_active_ngoai_moc_sections(self, sec_prefix: str = "") -> List[str]:
        """Returns unique list of active out-of-boundary section codes (e.g. II.b, II.c, III.b)."""
        secs = list(self.active_ngoai_moc_sections)
        # Also include any section that currently has blocks assigned to it
        for b in self.blocks:
            s = str(b.section)
            if (s.startswith("II.") and s != "II.a") or (s.startswith("III.") and s != "III.a"):
                if s not in secs:
                    secs.append(s)
        if sec_prefix:
            secs = [s for s in secs if s.startswith(f"{sec_prefix}.")]
        return sorted(secs)

    def is_ngoai_moc_active(self, sec_prefix: str = "") -> bool:
        """Returns True if out-of-boundary sections exist, optionally filtered by section prefix."""
        active_secs = self.get_active_ngoai_moc_sections(sec_prefix)
        return len(active_secs) > 0

    def get_active_sections(self) -> List[str]:
        """Returns ordered list of active sections to display on spreadsheet & exports."""
        result = ["I"]

        # Section II
        ngoai_moc_ii = self.get_active_ngoai_moc_sections("II")
        if ngoai_moc_ii:
            result.append("II")
            result.append("II.a")
            result.extend(ngoai_moc_ii)
        else:
            result.append("II")

        # Section III
        ngoai_moc_iii = self.get_active_ngoai_moc_sections("III")
        if ngoai_moc_iii:
            result.append("III")
            result.append("III.a")
            result.extend(ngoai_moc_iii)
        else:
            result.append("III")

        return result

    def add_ngoai_moc_section(self, sec_code: str, name: str, coeff: float):
        """Adds or updates a custom out-of-boundary section."""
        rate = finite_number(coeff, f"Hệ số phân nhóm {sec_code}")
        if rate <= 0:
            raise ValueError(f"Hệ số phân nhóm {sec_code} phải lớn hơn 0")
        if sec_code not in self.active_ngoai_moc_sections:
            self.active_ngoai_moc_sections.append(sec_code)
        self.section_names[sec_code] = name.strip()
        self.section_coefficients[sec_code] = rate
        self.has_ngoai_moc = True

        # Migrate legacy/in-boundary items without sub-section code
        if is_sec_ii(sec_code):
            for b in self.blocks:
                if b.section == "II":
                    b.section = "II.a"
        elif is_sec_iii(sec_code):
            for b in self.blocks:
                if b.section == "III":
                    b.section = "III.a"

    def remove_ngoai_moc_section(self, sec_code: str):
        """Removes a custom out-of-boundary section, moving its items back to in-boundary."""
        if sec_code in self.active_ngoai_moc_sections:
            self.active_ngoai_moc_sections.remove(sec_code)
        target_in = "II.a" if is_sec_ii(sec_code) else "III.a"
        for b in self.blocks:
            if b.section == sec_code:
                self.update_block_for_section(b, target_in)
        if not self.get_active_ngoai_moc_sections():
            self.has_ngoai_moc = False

    def get_section_name(self, sec_code: str) -> str:
        prefix = "II" if is_sec_ii(sec_code) else ("III" if is_sec_iii(sec_code) else "")
        if prefix and not self.is_ngoai_moc_active(prefix):
            if sec_code in ("II", "II.a"):
                return self.section_names.get("II", "Nhà cửa, vật kiến trúc")
            if sec_code in ("III", "III.a"):
                return self.section_names.get("III", "Cây cối, hoa màu")
        return self.section_names.get(sec_code, sec_code)

    def set_section_name(self, sec_code: str, name: str):
        self.section_names[sec_code] = str(name).strip()
        prefix = "II" if is_sec_ii(sec_code) else ("III" if is_sec_iii(sec_code) else "")
        if prefix and not self.is_ngoai_moc_active(prefix):
            if sec_code == "II.a":
                self.section_names["II"] = str(name).strip()
            elif sec_code == "III.a":
                self.section_names["III"] = str(name).strip()

    @property
    def total_amount(self) -> float:
        return sum(b.amount for b in self.blocks)

    def get_section_coefficient(self, sec_code: str) -> float:
        if sec_code in self.section_coefficients:
            return float(self.section_coefficients[sec_code])
        if sec_code in ("II.b.2", "III.b.2") or sec_code.endswith(".b.2"):
            return 0.5
        if sec_code in ("II.b", "III.b") or sec_code.endswith(".b"):
            return 0.7
        return 1.0

    def set_section_coefficient(self, sec_code: str, val: float):
        section_value = finite_number(val, f"Hệ số phân nhóm {sec_code}")
        if section_value <= 0:
            raise ValueError(f"Hệ số phân nhóm {sec_code} phải lớn hơn 0")
        self.section_coefficients[sec_code] = section_value
        self.apply_section_coefficient(sec_code)

    def apply_section_coefficient(self, sec_code: str):
        sec_hs = self.get_section_coefficient(sec_code)
        for b in self.blocks:
            b_sec = "II.a" if b.section == "II" else ("III.a" if b.section == "III" else b.section)
            if b_sec == sec_code:
                base = b.base_he_so if b.base_he_so is not None else (self.default_house_coefficient if is_sec_ii(b_sec) else 1.0)
                b.base_he_so = base
                eff_hs = base * sec_hs
                b.he_so = eff_hs
                if sec_hs != 1.0:
                    b.he_so_expr = f"{format_expression_number(base)}*{format_expression_number(sec_hs)}"
                else:
                    b.he_so_expr = format_expression_number(base) if base != 1.0 else ""
                for adj in b.adjustments:
                    adj.he_so = eff_hs
                    adj.he_so_expr = b.he_so_expr

    def update_block_for_section(self, block: MainItemBlock, new_sec: str):
        """Update block's section and recalculate effective coefficient based on section coefficient."""
        if new_sec == "II": new_sec = "II.a"
        if new_sec == "III": new_sec = "III.a"
        old_is_ii = is_sec_ii(block.section)
        new_is_ii = is_sec_ii(new_sec)
        if old_is_ii != new_is_ii:
            block.base_he_so = self.default_house_coefficient if new_is_ii else 1.0
        elif not new_is_ii:
            block.base_he_so = 1.0
        block.section = new_sec

        # Determine appropriate base_he_so if not set or moving between sections
        if block.base_he_so is None:
            if is_sec_ii(new_sec):
                block.base_he_so = self.default_house_coefficient
            else:
                block.base_he_so = 1.0

        sec_hs = self.get_section_coefficient(new_sec)
        eff_hs = block.base_he_so * sec_hs
        block.he_so = eff_hs
        if sec_hs != 1.0:
            block.he_so_expr = f"{format_expression_number(block.base_he_so)}*{format_expression_number(sec_hs)}"
        else:
            block.he_so_expr = format_expression_number(block.base_he_so) if block.base_he_so != 1.0 else ""

        for adj in block.adjustments:
            adj.he_so = eff_hs
            adj.he_so_expr = block.he_so_expr

    def consolidate_relocation_blocks(self):
        """No-op per user requirement: keep relocation items as independent main items."""
        return

    @staticmethod
    def _has_preserved_stt(b: MainItemBlock) -> bool:
        s = str(b.stt or "").strip()
        if not s:
            return False
        if getattr(b, "custom_stt", False):
            return True
        return not s.isdigit()

    def renumber_section_i(self):
        """Automatically renumbers all main items in Section I sequentially: 1, 2, 3... preserving custom labels."""
        m_counter = 0
        for b in self.blocks:
            if is_sec_i(b.section):
                m_counter += 1
                if not self._has_preserved_stt(b):
                    b.stt = str(m_counter)

    def renumber_section_ii(self):
        """Automatically renumbers all main items in Section II sequentially: 1, 2, 3... preserving custom labels."""
        active_secs = self.get_active_sections()
        sec_ii_list = [s for s in active_secs if is_sec_ii(s) and s != "II"]
        if not sec_ii_list:
            sec_ii_list = ["II"]
        for target_sec in sec_ii_list:
            m_counter = 0
            for b in self.blocks:
                b_sec = "II.a" if (b.section == "II" and self.is_ngoai_moc_active("II")) else b.section
                if b_sec == target_sec:
                    m_counter += 1
                    if not self._has_preserved_stt(b):
                        b.stt = str(m_counter)

    def renumber_section_iii(self):
        """Automatically renumbers all main items in Section III sequentially: 1, 2, 3... preserving custom labels."""
        active_secs = self.get_active_sections()
        sec_iii_list = [s for s in active_secs if is_sec_iii(s) and s != "III"]
        if not sec_iii_list:
            sec_iii_list = ["III"]
        for target_sec in sec_iii_list:
            m_counter = 0
            for b in self.blocks:
                b_sec = "III.a" if (b.section == "III" and self.is_ngoai_moc_active("III")) else b.section
                if b_sec == target_sec:
                    m_counter += 1
                    if not self._has_preserved_stt(b):
                        b.stt = str(m_counter)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "owner_name": self.owner_name,
            "owner_cccd": self.owner_cccd,
            "owner_cccd_issue_date": self.owner_cccd_issue_date,
            "owner_address": self.owner_address,
            "land_plot": self.land_plot,
            "owner_phone": self.owner_phone,
            "so_bbkd": self.so_bbkd,
            "so_bbag": self.so_bbag,
            "calc_date": self.calc_date,
            "notes": self.notes,
            "blocks": [b.to_dict() for b in self.blocks],
            "has_ngoai_moc": self.is_ngoai_moc_active(),
            "default_house_coefficient": self.default_house_coefficient,
            "active_ngoai_moc_sections": self.get_active_ngoai_moc_sections(),
            "section_coefficients": self.section_coefficients,
            "section_names": self.section_names,
            "source_pdf_path": self.source_pdf_path,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_house_coefficient: float = 1.1) -> "Household":
        if not isinstance(data, dict):
            raise ValueError("Thông tin hộ phải là object")
        sec_hs = {
            "II.a": 1.0,
            "II.b": 0.7,
            "II.b.2": 0.5,
            "III.a": 1.0,
            "III.b": 0.7,
            "III.b.2": 0.5
        }
        raw_section_coefficients = data.get("section_coefficients", {})
        if raw_section_coefficients is not None:
            if not isinstance(raw_section_coefficients, dict):
                raise ValueError("Hệ số phân nhóm không hợp lệ")
            for code, raw_rate in raw_section_coefficients.items():
                section_code = _text_value(code, "Mã phân nhóm")
                rate = finite_number(raw_rate, f"Hệ số phân nhóm {section_code}")
                if rate <= 0:
                    raise ValueError(f"Hệ số phân nhóm {section_code} phải lớn hơn 0")
                sec_hs[section_code] = rate

        blocks_data = data.get("blocks", [])
        if not isinstance(blocks_data, list):
            raise ValueError("Danh sách hạng mục của hộ không hợp lệ")
        blks = []
        for raw_block in blocks_data:
            if not isinstance(raw_block, dict):
                raise ValueError("Hạng mục của hộ phải là object")
            section = _text_value(raw_block.get("section", "II.a"), "Phân nhóm") or "II.a"
            section = {"II": "II.a", "III": "III.a"}.get(section, section)
            rate = finite_number(sec_hs.get(section, 1.0), f"Hệ số phân nhóm {section}")
            blks.append(MainItemBlock.from_dict(raw_block, default_house_coefficient, rate))

        sec_names = {
            "I": "Đất đai",
            "II": "Nhà cửa, vật kiến trúc",
            "II.a": "Nhà cửa, vật kiến trúc (Trong mốc)",
            "II.b": "Nhà cửa, vật kiến trúc (Ngoài mốc - Hỗ trợ 70%)",
            "II.b.2": "Nhà cửa, vật kiến trúc (Ngoài mốc - Hỗ trợ 50%)",
            "III": "Cây cối, hoa màu",
            "III.a": "Cây cối, hoa màu (Trong mốc)",
            "III.b": "Cây cối, hoa màu (Ngoài mốc - Hỗ trợ 70%)",
            "III.b.2": "Cây cối, hoa màu (Ngoài mốc - Hỗ trợ 50%)"
        }
        raw_section_names = data.get("section_names", {})
        if raw_section_names is not None:
            if not isinstance(raw_section_names, dict):
                raise ValueError("Tên phân nhóm không hợp lệ")
            sec_names.update({
                _text_value(code, "Mã phân nhóm"): _text_value(name, "Tên phân nhóm")
                for code, name in raw_section_names.items()
            })
        active_sections = data.get("active_ngoai_moc_sections", [])
        if active_sections is None:
            active_sections = []
        if not isinstance(active_sections, list):
            raise ValueError("Danh sách phân nhóm ngoài mốc không hợp lệ")
        hh = cls(
            id=_text_value(data.get("id"), "Mã hộ") or f"hh_{uuid.uuid4().hex}",
            owner_name=_text_value(data.get("owner_name", ""), "Tên chủ hộ"),
            owner_cccd=_text_value(data.get("owner_cccd", ""), "Số CCCD"),
            owner_cccd_issue_date=_text_value(data.get("owner_cccd_issue_date", ""), "Ngày cấp CCCD"),
            owner_address=_text_value(data.get("owner_address", ""), "Địa chỉ"),
            land_plot=_text_value(data.get("land_plot", ""), "Thửa đất"),
            owner_phone=_text_value(data.get("owner_phone", ""), "Số điện thoại"),
            so_bbkd=_text_value(data.get("so_bbkd", ""), "Số biên bản kiểm đếm"),
            so_bbag=_text_value(data.get("so_bbag", ""), "Số biên bản áp giá"),
            calc_date=_text_value(data.get("calc_date", ""), "Ngày áp giá"),
            notes=_text_value(data.get("notes", ""), "Ghi chú hộ"),
            blocks=blks,
            has_ngoai_moc=bool(data.get("has_ngoai_moc", False)),
            default_house_coefficient=finite_number(data.get("default_house_coefficient", default_house_coefficient), "Hệ số mặc định nhà"),
            active_ngoai_moc_sections=[_text_value(code, "Mã phân nhóm") for code in active_sections],
            section_coefficients=sec_hs,
            section_names=sec_names,
            source_pdf_path=_text_value(data.get("source_pdf_path", ""), "Đường dẫn PDF kiểm đếm"),
        )
        if hh.default_house_coefficient <= 0:
            raise ValueError("Hệ số mặc định nhà của hộ phải lớn hơn 0")
        hh.renumber_section_i()
        hh.renumber_section_ii()
        hh.renumber_section_iii()
        return hh

@dataclass
class ProjectData:
    ten_du_an: str = "Dự án Bồi thường, hỗ trợ & TĐC trên địa bàn tỉnh Hà Tĩnh"
    co_quan_cap_tren: str = "UBND TỈNH HÀ TĨNH"
    don_vi_lap: str = "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH"
    so_bbag_template: str = ".../BBAG-HHT"
    so_bbkd_template: str = ".../BBKĐ-HHT ngày .../..."
    council_name: str = "Trung tâm Phát triển quỹ đất tỉnh"
    he_so_nha_mac_dinh: float = 1.1
    footer_mode: str = "signatures"
    pricing_mode: int = 2
    can_cu_phap_ly: List[str] = field(default_factory=lambda: [
        "Căn cứ Luật Đất đai số 31/2024/QH15 ngày 18 tháng 01 năm 2024;",
        "Căn cứ Nghị định số 88/2024/NĐ-CP ngày 15/7/2024 của Chính phủ quy định về bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất;",
        "Căn cứ Nghị định số 102/2024/NĐ-CP ngày 30/7/2024 của Chính phủ quy định chi tiết thi hành một số điều của Luật Đất đai;",
        "Căn cứ Nghị định số 30/2020/NĐ-CP ngày 05/3/2020 của Chính phủ về công tác văn thư;",
        "Căn cứ Quyết định số 99/2026/QĐ-UBND ngày 08/12/2026 của UBND tỉnh Hà Tĩnh ban hành Đơn giá bồi thường thiệt hại thực tế về nhà, nhà ở, công trình xây dựng để làm căn cứ tính bồi thường khi Nhà nước thu hồi đất trên địa bàn tỉnh Hà Tĩnh;",
        "Căn cứ Quyết định số 46/2025/QĐ-UBND ngày 14/8/2025 của UBND tỉnh Hà Tĩnh ban hành Bảng đơn giá bồi thường thiệt hại về nhà, nhà ở, công trình xây dựng, cây trồng, vật nuôi khi Nhà nước thu hồi đất trên địa bàn tỉnh Hà Tĩnh (phần cây trồng, vật nuôi);",
        "Căn cứ Quyết định phê duyệt dự án và Kế hoạch thu hồi đất, giải phóng mặt bằng của cấp có thẩm quyền;"
    ])
    members: List[str] = field(default_factory=list)
    lanh_dao_phong: str = "Nguyễn Chí Công"
    giam_doc: str = "Thân Viết Văn"
    active_household_id: str = ""
    households: List[Household] = field(default_factory=list)
    qc_dismissed_keys: List[str] = field(default_factory=list)

    def sync_pricing_mode(self, refresh_names: bool = False):
        synthesize_fn = None
        append_suffix_fn = None
        if refresh_names:
            from core.auto_matcher import synthesize_combined_item_name
            from core.matching.post_processors import append_display_suffixes
            synthesize_fn = synthesize_combined_item_name
            append_suffix_fn = append_display_suffixes
        suffix_re = re.compile(
            r"(\s*\((?:cửa\s+sổ|có\s+khung\s+xương|\d+(?:[.,]\d+)?\s*[x×]\s*\d+(?:[.,]\d+)?)\))+\s*$",
            re.IGNORECASE,
        )
        for hh in self.households:
            for block in hh.blocks:
                block.pricing_mode = self.pricing_mode
                if (
                    refresh_names
                    and synthesize_fn is not None
                    and is_sec_ii(block.section)
                    and not block.is_composite_parent
                    and block.adjustments
                    and isinstance(block.raw_item, dict)
                    and block.raw_item.get("name")
                ):
                    base_name = str(block.raw_item["name"]).strip()
                    cur_name = str(block.name or "").strip()
                    m_suf = suffix_re.search(cur_name)
                    preserved_suffix = m_suf.group(0).strip() if m_suf else ""
                    cur_core = cur_name[:m_suf.start()].strip() if m_suf else cur_name
                    # Preserve user's completely custom-renamed items
                    base_prefix = base_name[:12].lower()
                    if cur_core and base_prefix and not cur_core.lower().startswith(base_prefix):
                        continue
                    if self.pricing_mode == 1:
                        merged = [a for a in block.adjustments if block.is_adjustment_merged(a)]
                        new_core = synthesize_fn(block.raw_item, base_name, merged) if merged else base_name
                    else:
                        new_core = base_name
                    if preserved_suffix and preserved_suffix.lower() not in new_core.lower():
                        new_name = f"{new_core} {preserved_suffix}"
                    else:
                        new_name = new_core
                    if append_suffix_fn is not None:
                        new_name = append_suffix_fn(block.code, new_name, cur_name, adjustments=block.adjustments)
                    block.name = new_name

    @property
    def grand_total(self) -> float:
        self.sync_pricing_mode()
        return sum(hh.total_amount for hh in self.households)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ten_du_an": self.ten_du_an,
            "co_quan_cap_tren": self.co_quan_cap_tren,
            "don_vi_lap": self.don_vi_lap,
            "so_bbag_template": self.so_bbag_template,
            "so_bbkd_template": self.so_bbkd_template,
            "council_name": self.council_name,
            "he_so_nha_mac_dinh": self.he_so_nha_mac_dinh,
            "footer_mode": self.footer_mode,
            "pricing_mode": self.pricing_mode,
            "can_cu_phap_ly": self.can_cu_phap_ly,
            "members": self.members,
            "lanh_dao_phong": self.lanh_dao_phong,
            "giam_doc": self.giam_doc,
            "active_household_id": self.active_household_id,
            "households": [hh.to_dict() for hh in self.households],
            "qc_dismissed_keys": list(self.qc_dismissed_keys),
        }
