"""
Calculator utilities for expression evaluation and formatting.
"""
import math
import re
import ast
from decimal import Decimal, DecimalException
from fractions import Fraction
from typing import Any, Optional, Tuple, Union


def finite_number(value: Any, field: str = "giá trị") -> float:
    """Convert an input to float and reject null, booleans and non-finite values."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field} phải là số hữu hạn")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} không hợp lệ") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} phải là số hữu hạn")
    return number


def amount_vnd(quantity: Any, unit_price: Any, coefficient: Any = 1) -> int:
    """Calculate one reportable row and round it to whole VND using approved HALF_UP."""
    values = []
    for value, field in ((quantity, "Khối lượng"), (unit_price, "Đơn giá"), (coefficient, "Hệ số")):
        if value is None or isinstance(value, bool):
            raise ValueError(f"{field} phải là số hữu hạn")
        if isinstance(value, Fraction):
            values.append(value)
            continue
        try:
            number = Decimal(str(value))
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ValueError(f"{field} không hợp lệ") from exc
        if not number.is_finite():
            raise ValueError(f"{field} phải là số hữu hạn")
        values.append(Fraction(number))
    amount = values[0] * values[1] * values[2]
    sign = -1 if amount < 0 else 1
    whole, remainder = divmod(abs(amount.numerator), amount.denominator)
    if remainder * 2 >= amount.denominator:
        whole += 1
    return sign * whole


def rounded_vnd(value: Any) -> int:
    """Round a finite monetary amount to whole VND using HALF_UP."""
    return amount_vnd(1, value, 1)

def _normalize_expr_text(expr_str: str) -> Optional[str]:
    """Normalize a Vietnamese arithmetic expression into a safe Python math string."""
    if expr_str is None:
        return None
    clean = str(expr_str).strip()
    if not clean:
        return ""
    if clean.startswith('='):
        clean = clean[1:].strip()
    # Strip any leading dimension prefix e.g. 'KT:', 'kt:', 'Kích thước:'
    clean = re.sub(r'^(?:KT|kt|Kt|Kích thước|Kich thuoc|KTH|kth)\s*[:=]\s*', '', clean).strip()
    clean = clean.replace('đ', '').replace('Đ', '')

    # Strip specific trailing tags in parentheses (e.g. '(-24%)', '(x 3 lần)')
    # Only if NOT preceded by a mathematical operator (+, -, *, /, x, X, ^)
    clean = re.sub(r'(?<![\+\-\*\/\^xX\s])\s*\([+-]?\d+(?:[.,]\d+)?%\)\s*$', '', clean)
    clean = re.sub(r'(?<![\+\-\*\/\^xX\s])\s*\(x\s*\d+.*?\)\s*$', '', clean)

    # Replace brackets '[' and ']' or '{' and '}' with standard parentheses '(' and ')'
    clean = clean.replace('[', '(').replace(']', ')').replace('{', '(').replace('}', ')')
    clean = clean.replace('²', '**2').replace('³', '**3').replace('^', '**')
    clean = clean.replace('×', '*').replace('÷', '/')
    clean = re.sub(r'(?<=\d|\))\s*:\s*(?=\d|\()', '/', clean)
    clean = re.sub(r'(?<=\d|\))\s*[xX]\s*(?=\d|\()', '*', clean)
    clean = re.sub(r'\s*[xX]\s*', '*', clean)
    # Vietnamese display formatting uses dots for groups and commas for decimals.
    # Require non-zero leading digit so English 3-decimal floats like 0.125 / 0.250 are never stripped.
    clean = re.sub(r'(?<![\d.])[1-9]\d{0,2}(?:\.\d{3})+(?![\d.])', lambda m: m.group(0).replace('.', ''), clean)
    # Support percentage like '24%' or '3,5%' -> '(24/100)'
    clean = re.sub(r'(\d+(?:[.,]\d+)?)\s*%', lambda m: '(' + m.group(1).replace(',', '.') + '/100)', clean)
    clean = clean.replace(',', '.')
    if len(clean) > 1000 or not re.fullmatch(r'[\d\.\+\-\*\/\(\)\s]+', clean):
        return None
    if re.search(r'\*\*\s*(?![0-3]\b)\d+', clean):
        return None
    return clean


def try_eval_expr(expr_str: str) -> Optional[float]:
    """Return a numeric result, or None when the expression is invalid."""
    exact = try_eval_expr_fraction(expr_str)
    if exact is None:
        return None
    try:
        value = float(exact)
        return value if math.isfinite(value) else None
    except (OverflowError, ValueError):
        return None


def try_eval_expr_fraction(expr_str: str) -> Optional[Fraction]:
    """Evaluate the supported arithmetic grammar exactly as a rational number."""
    clean = _normalize_expr_text(expr_str)
    if clean is None:
        return None
    if not clean:
        return Fraction(0)
    try:
        tree = ast.parse(clean, mode="eval")

        def evaluate(node):
            if isinstance(node, ast.Expression):
                return evaluate(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return Fraction(Decimal(str(node.value)))
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                operand = evaluate(node.operand)
                return operand if isinstance(node.op, ast.UAdd) else -operand
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
                left = evaluate(node.left)
                right = evaluate(node.right)
                if isinstance(node.op, ast.Add):
                    return left + right
                if isinstance(node.op, ast.Sub):
                    return left - right
                if isinstance(node.op, ast.Mult):
                    return left * right
                if isinstance(node.op, ast.Div):
                    return left / right
                if right.denominator != 1 or abs(right.numerator) > 3:
                    raise ValueError("Số mũ ngoài phạm vi")
                return left ** right.numerator
            raise ValueError("Biểu thức không được hỗ trợ")

        result = evaluate(tree)
        if result.numerator.bit_length() > 16384 or result.denominator.bit_length() > 16384:
            return None
        return result
    except (ArithmeticError, DecimalException, RecursionError, SyntaxError, TypeError, ValueError, OverflowError):
        return None


def expression_value_or_number(value: Any, expression: str = "") -> Any:
    """Use an exact expression value when available, otherwise the stored numeric value."""
    if expression:
        exact_value = try_eval_expr_fraction(expression)
        if exact_value is not None:
            return exact_value
    return value


def format_excel_formula(expr_str: str) -> Optional[str]:
    """
    Converts a human-entered expression into a valid Excel formula.
    - Strips 'KT:', 'kt:', 'Kích thước:', etc.
    - Converts brackets '[' and ']' to '(' and ')' (Excel does not support '[' for math; produces #REF!)
    - Converts braces '{' and '}' to '(' and ')'
    - Converts 'x' and 'X' to '*'
    - Strips Vietnamese thousand-separator dots: e.g. 610.000 -> 610000, 5.700.000 -> 5700000
    - Converts scientific notation e.g. 1.52e+06 -> 1520000
    - Converts ',' to '.'
    - Converts '²' to '^2', '³' to '^3'
    - Ensures valid arithmetic expression before returning =...
    """
    if not expr_str:
        return None
    clean = str(expr_str).strip()
    if clean.startswith('='):
        clean = clean[1:].strip()
    clean = re.sub(r'^(?:KT|kt|Kt|Kích thước|Kich thuoc|KTH|kth)\s*[:=]\s*', '', clean).strip()
    clean = clean.replace('[', '(').replace(']', ')').replace('{', '(').replace('}', ')')
    clean = clean.replace('²', '^2').replace('³', '^3')
    clean = clean.replace('×', '*').replace('÷', '/')
    clean = re.sub(r'(?<=\d|\))\s*:\s*(?=\d|\()', '/', clean)
    clean = re.sub(r'(?<=\d|\))\s*[xX*]\s*(?=\d|\()', '*', clean)
    clean = re.sub(r'\s*[xX]\s*', '*', clean)

    # 1. Convert scientific notation e.g. 1.52e+06 -> 1520000, 1,1e+06 -> 1100000
    clean = re.sub(r'(?<![a-zA-Z])([+-]?\d+(?:[\.,]\d+)?)[eE]([+-]?\d+)', lambda m: format(Decimal(m.group(0).replace(',', '.')), 'f'), clean)

    # 2. Strip Vietnamese thousand-separator dots: e.g. 610.000 -> 610000, 5.700.000 -> 5700000
    # Require non-zero leading digit so 0.125 / 0.500 are preserved as decimals.
    clean = re.sub(r'(?<![\d.])[1-9]\d{0,2}(?:\.\d{3})+(?![\d.])', lambda m: m.group(0).replace('.', ''), clean)

    # 3. Convert decimal comma to dot: e.g. 1,1 -> 1.1, 144,27 -> 144.27
    clean = clean.replace(',', '.')

    if not any(op in clean for op in ['*', '+', '/', '-', '^', '%']):
        return None

    # Check if formula is mathematically sound
    val = try_eval_expr(clean.replace('^', '**'))
    if val is not None:
        return f"={clean}"
    return None

def clean_stt(val: Any) -> str:
    """Normalize and clean STT value from handwritten scan or user input."""
    if val is None:
        return ""
    s = str(val).strip()
    s = re.sub(r'[\.\:\;\,\s]+$', '', s).strip()
    if s == "0":
        return ""
    if re.match(r'^0+[1-9]\d*$', s):
        s = s.lstrip('0')
    return s

UNIT_PATTERN = r'(?:m2|m3|m²|m³|md|m|cm|mm|km|cây|cay|chậu|chau|cái|cai|con|bộ|bo|viên|vien|lô|lo|kg|tấn|tan|tạ|ta|yến|yen|sào|sao|gốc|goc|bụi|bui|mét|met|mét dài|mét vuông|mét khối)'
PREFIX_PATTERN = r'^(?:KT|KTH|Kích thước|Kich thuoc|KL|Khối lượng|Khoi luong|SL|Số lượng|So luong|DT|Diện tích|Dien tich|S|V|L|D|R|C|H|Dài|Rộng|Cao|Sâu|Đường kính)\b\s*[:=]?\s*'

def _is_pure_qty_or_formula(text: str, qty_expr: str = "") -> bool:
    if not text:
        return True
    s = str(text).strip()
    if not s:
        return True

    # 1. Match with qty_expr
    clean_qty = str(qty_expr or "").strip()
    if clean_qty:
        if s == clean_qty:
            return True
        if re.sub(r'\s+', '', s).lower() == re.sub(r'\s+', '', clean_qty).lower():
            return True
        stripped_p = re.sub(PREFIX_PATTERN, '', s, flags=re.IGNORECASE).strip()
        if stripped_p == clean_qty or re.sub(r'\s+', '', stripped_p).lower() == re.sub(r'\s+', '', clean_qty).lower():
            return True
        v_qty = try_eval_expr(clean_qty)
        v_s = try_eval_expr(stripped_p)
        if v_qty is not None and v_s is not None and abs(v_qty - v_s) < 1e-4:
            return True

    # 2. Check pure number or number with unit (with or without brackets/prefix)
    unbracketed = re.sub(r'^[\(\[\{]\s*', '', s)
    unbracketed = re.sub(r'\s*[\)\]\}]$', '', unbracketed).strip()
    stripped_p = re.sub(PREFIX_PATTERN, '', unbracketed, flags=re.IGNORECASE).strip()

    if re.match(r'^[0-9]+(?:[\.,][0-9]+)?(?:\s*' + UNIT_PATTERN + r')?$', stripped_p, flags=re.IGNORECASE):
        return True
    if re.match(r'^[0-9\.,\s]+$', stripped_p):
        return True

    # 3. Pure math/dimension formula: e.g. '2,2 x 5', '5m x 4m', 'D=5m, R=4m', 'KT: [(1,5 + 0,3) x 0,12]'
    temp = re.sub(PREFIX_PATTERN, '', unbracketed, flags=re.IGNORECASE).strip()
    temp = re.sub(r'\b(?:Dài|Rộng|Cao|Sâu|Đường kính|Dai|Rong|Cao|Sau|Duong kinh|D|R|C|H|L|W)\b\s*[:=]?', '', temp, flags=re.IGNORECASE)
    # Remove units attached to numbers e.g. 5m, 4m2, 2.5m, 10cm
    temp = re.sub(r'(?<=[0-9\s\(\)\[\]])(?:m2|m3|m²|m³|md|cm|mm|km|m)\b', '', temp, flags=re.IGNORECASE)
    temp = re.sub(r'\b' + UNIT_PATTERN + r'\b', '', temp, flags=re.IGNORECASE)
    leftover = re.sub(r'[0-9\.,\+\-\*\/\(\)\[\]\{\}\s xX²³\^\:;=]', '', temp)
    if not leftover and re.search(r'[0-9]', unbracketed):
        return True

    return False

def filter_export_note(note_str: str, qty_expr: str = "") -> str:
    """
    Filters out quantity formulas, dimension calculations, pure numbers,
    and quantity/dimension prefixes from notes so the 'Ghi chú' column remains clean.
    - If note matches qty_expr or prefixed qty_expr, returns empty string.
    - If note is purely a number, number with unit, or math/dimension formula, returns empty string.
    - If note has mixed text and formula (e.g. 'Nhà cấp 4, KT: 4 x 5'), keeps 'Nhà cấp 4'.
    - If note is regular text, keeps it unchanged.
    """
    if not note_str:
        return ""
    raw_note = str(note_str).strip()
    if not raw_note:
        return ""

    # If the entire note is a formula or quantity, return empty string
    if _is_pure_qty_or_formula(raw_note, qty_expr):
        return ""

    cleaned = raw_note

    # 1. Remove parenthesized formulas or dimension/quantity expressions: e.g. '(5 x 10)', '(SL: 5 cây)', '(Dài 20m, Cao 1.5m)'
    def remove_bracket_expr(m):
        inner = m.group(1).strip()
        if _is_pure_qty_or_formula(inner, qty_expr):
            return ""
        return m.group(0)

    cleaned = re.sub(r'\(([^\)]+)\)', remove_bracket_expr, cleaned)
    cleaned = re.sub(r'\[([^\]]+)\]', remove_bracket_expr, cleaned)
    cleaned = cleaned.strip()

    if not cleaned or _is_pure_qty_or_formula(cleaned, qty_expr):
        return ""

    # 2. Strip trailing or leading prefixed formula/dimensions e.g. 'Nhà cấp 4 KT 4x5' or 'Móng đá KL: 15 m3'
    m_tail = re.search(r'([\,;\-\s]*\b(?:KT|KTH|Kích thước|Kich thuoc|KL|Khối lượng|Khoi luong|SL|Số lượng|So luong|DT|Diện tích|Dien tich)\b\s*[:=]?\s*.*)$', cleaned, flags=re.IGNORECASE)
    if m_tail:
        tail_cand = m_tail.group(1).strip()
        if _is_pure_qty_or_formula(re.sub(r'^[\,;\-\s]+', '', tail_cand), qty_expr):
            cleaned = cleaned[:m_tail.start()].strip()

    if not cleaned or _is_pure_qty_or_formula(cleaned, qty_expr):
        return ""

    # 3. Split clauses by comma / semicolon / newline and remove any pure formula/quantity clauses while preserving delimiters
    parts = re.split(r'([,;\n]+)', cleaned)
    surviving = []
    for i in range(0, len(parts), 2):
        text = parts[i].strip()
        delim = parts[i-1] if i > 0 else ""
        if not text:
            continue
        if _is_pure_qty_or_formula(text, qty_expr):
            continue
        surviving.append((delim, text))

    if not surviving:
        return ""

    res = surviving[0][1]
    for delim, text in surviving[1:]:
        d = delim.strip()
        sep = f"{d} " if d in [',', ';'] else (delim if '\n' in delim else ", ")
        res += sep + text

    res = re.sub(r'[\,\;\-\:\+\=\*\/\s]+$', '', res).strip()
    res = re.sub(r'\b(?:KT|KTH|Kích thước|Kich thuoc|KL|Khối lượng|Khoi luong|SL|Số lượng|So luong|DT|Diện tích|Dien tich)\b\s*[:=]?\s*[\,\;\-\:\+\=\*\/\s]*$', '', res, flags=re.IGNORECASE).strip()
    res = re.sub(r'^[\,\;\-\:\+\=\*\/\s]+', '', res).strip()
    res = re.sub(r'[\,\;\-\:\+\=\*\/\s]+$', '', res).strip()
    return res

def eval_expr(expr_str: str) -> Tuple[float, str]:
    """
    Evaluates math expressions like '5*6', '12.5*2', '60x2', '10+5', '100/2'.
    Supports comma as decimal separator ('12,5*2').
    Returns (calculated_float_value, sanitized_expression_string).
    If invalid or empty, returns (0.0, expr_str).
    """
    if not expr_str:
        return 0.0, ""

    clean = str(expr_str).strip()
    val = try_eval_expr(clean)
    return (val if val is not None else 0.0), clean

def format_currency(amount: Union[int, float]) -> str:
    """Format numeric amount into Vietnamese currency format: '1.244.250.000 đ'."""
    if amount is None or amount == "":
        return ""
    try:
        val = rounded_vnd(amount)
        return f"{val:,}".replace(',', '.') + " đ"
    except Exception:
        return str(amount)

def format_quantity(qty: Union[int, float]) -> str:
    """Format quantity with Vietnamese separators: '15,5' or '1.200,25'."""
    if qty is None or qty == "":
        return ""
    try:
        # Arithmetic on binary floats can leave insignificant trailing digits.
        val = Decimal(format(qty, ".15g") if isinstance(qty, float) else str(qty))
        if not val.is_finite():
            return str(qty)
        if val == 0:
            return "0"
        whole, dot, fraction = format(val, "f").partition(".")
        sign = "-" if whole.startswith('-') else ""
        whole = whole.lstrip('-')
        whole = f"{int(whole):,}".replace(',', '.')
        fraction = fraction.rstrip('0')
        return f"{sign}{whole},{fraction}" if dot and fraction else f"{sign}{whole}"
    except Exception:
        return str(qty)

def format_coefficient(hs: Union[int, float, None]) -> str:
    """Format coefficient with a Vietnamese decimal separator."""
    if hs is None or hs == "":
        return ""
    try:
        val = Decimal(str(hs))
        if not val.is_finite():
            return str(hs)
        if val == 0:
            return "0"
        text = format(val, "f")
        if "." in text:
            text = text.rstrip('0').rstrip('.')
        return text.replace('.', ',')
    except Exception:
        return str(hs)

def format_expression_number(value: Any) -> str:
    """Format a numeric literal for a comma-decimal expression without binary float noise."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Biểu thức chỉ nhận số hữu hạn")
        number = Decimal(str(round(value, 10)))
    else:
        number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Biểu thức chỉ nhận số hữu hạn")
    text = format(number, "f")
    if "." in text:
        text = text.rstrip('0').rstrip('.')
    return text.replace('.', ',')

def num_to_words_vn(n: Union[int, float, str]) -> str:
    """Convert number to Vietnamese currency words according to administrative accounting standards."""
    if n is None or n == "":
        return ""
    try:
        val = float(n)
    except (ValueError, TypeError):
        return str(n)

    if val == 0:
        return "Không đồng chẵn."
    if val < 0:
        return "Âm " + num_to_words_vn(-val).lower()

    units = ["", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
    scales = ["", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ"]

    def read_triplet(num, show_zero_hundred=False):
        h = num // 100
        t = (num % 100) // 10
        u = num % 10
        res = []
        if h > 0:
            res.append(f"{units[h]} trăm")
        elif show_zero_hundred:
            res.append("không trăm")

        if t == 0:
            if (h > 0 or show_zero_hundred) and u > 0:
                res.append("lẻ")
        elif t == 1:
            res.append("mười")
        else:
            res.append(f"{units[t]} mươi")

        if t > 0 and u == 1 and t != 1:
            res.append("mốt")
        elif t > 0 and u == 5:
            res.append("lăm")
        elif u > 0:
            res.append(units[u])
        return " ".join(res)

    chunks = []
    temp = rounded_vnd(val)
    while temp > 0:
        chunks.append(temp % 1000)
        temp //= 1000

    parts = []
    for idx, chunk in enumerate(chunks):
        if chunk > 0:
            show_zero = (idx < len(chunks) - 1)
            chunk_str = read_triplet(chunk, show_zero_hundred=show_zero and chunk < 100)
            if idx < len(scales):
                scale_str = scales[idx]
            else:
                extra_ty = (idx - 3) // 3
                rem_idx = (idx - 3) % 3
                base_unit = ["", "nghìn", "triệu"][rem_idx]
                ty_chain = " ".join(["tỷ"] * (extra_ty + 1))
                scale_str = f"{base_unit} {ty_chain}".strip()
            parts.append(f"{chunk_str} {scale_str}".strip())

    res = " ".join(reversed(parts)).strip()
    res = re.sub(r'\s+', ' ', res)
    return res.capitalize() + " đồng chẵn."

def resolve_adjustment_price_info(adj_name: str, adj_price: float, parent_price: float = 0.0, current_price_expr: str = "") -> dict:
    """
    Analyzes adjustment name and prices to deduce and format detailed calculation expression,
    display string (e.g. '-175.200 đ (-24%)'), formula string for fx bar, and rich tooltip.
    """
    clean_name = str(adj_name or "").strip()
    p_val = float(adj_price or 0.0)
    p_parent = float(parent_price or 0.0)
    cur_expr = str(current_price_expr or "").strip()

    res = {
        "display_text": format_currency(p_val),
        "formula_str": cur_expr or (f"{p_val:,.0f}".replace(',', '.') if p_val != 0 else ""),
        "math_expr": cur_expr or (f"{p_val:,.0f}".replace(',', '.') if p_val != 0 else ""),
        "tooltip_str": "",
        "tag": "",
        "has_calculation": False
    }

    if p_val == 0:
        return res

    norm_name = re.sub(r'\s+', ' ', clean_name).lower()
    sign_str = "-" if p_val < 0 else "+"

    # 1. Step-based adjustment (e.g. 'tăng 0,3m (3 lần x 0,1m)' or '3 lần x 0,1m')
    m_step = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*lần\s*x\s*([0-9.,]+)\s*(m|cm|mm)?', norm_name)
    if m_step:
        try:
            steps = float(m_step.group(1).replace(',', '.'))
            if steps > 0:
                step_p = rounded_vnd(p_val / steps)
                step_p_num = f"{step_p:,.0f}".replace(',', '.')
                step_p_str = format_currency(step_p)
                times_tag = f"(x {steps:g} lần)"
                res["tag"] = times_tag
                res["display_text"] = f"{format_currency(p_val)} {times_tag}"
                res["formula_str"] = f"{step_p_num} x {steps:g}"
                res["math_expr"] = f"{rounded_vnd(step_p):d}*{format_expression_number(steps)}"
                res["tooltip_str"] = f"💰 Phép tính đơn giá:\n{step_p_str} × {steps:g} lần ({m_step.group(0)}) = {format_currency(p_val)}"
                res["has_calculation"] = True
                return res
        except Exception:
            pass

    # 2. Percentage of parent price (e.g. 'Giảm 3% đơn giá trên cho 1cm Tăng', 'Giảm 40% đơn giá trên')
    has_pct_keyword = any(k in norm_name for k in ["% đơn giá", "% don gia", "% của đơn giá", "đơn giá trên cho 1cm", "k=1,12", "k=1.12", "hệ số k="])
    if p_parent > 0:
        pct_calc = round(abs(p_val) / p_parent * 100, 2)
        p_parent_num = f"{rounded_vnd(p_parent):,}".replace(',', '.')
        p_parent_int = rounded_vnd(p_parent)

        # Rate per cm
        m_rate_cm = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*%\s*(?:đơn giá|don gia|của đơn giá)?.*(?:cho|mỗi)\s*1\s*cm', norm_name)
        if m_rate_cm:
            try:
                rate_per_cm = float(m_rate_cm.group(1).replace(',', '.'))
                if rate_per_cm > 0:
                    delta_cm = round(pct_calc / rate_per_cm, 1)
                    cm_int = int(delta_cm) if delta_cm.is_integer() else delta_cm
                    pct_int = int(pct_calc) if pct_calc.is_integer() else pct_calc
                    tag = f"({sign_str}{pct_int:g}%)"
                    res["tag"] = tag
                    res["display_text"] = f"{format_currency(p_val)} {tag}"
                    res["formula_str"] = f"{sign_str}{p_parent_num} x {pct_int:g}% ({rate_per_cm:g}%/cm x {cm_int}cm)"
                    res["math_expr"] = f"{sign_str}{p_parent_int:d}*{pct_int:g}%"
                    res["tooltip_str"] = (
                        f"💰 Phép tính đơn giá điều chỉnh:\n"
                        f"{sign_str}{format_currency(p_parent)} (đơn giá mục chính) × {rate_per_cm:g}%/cm × {cm_int}cm tăng = {sign_str}{format_currency(p_parent)} × {pct_int:g}% = {format_currency(p_val)}"
                    )
                    res["has_calculation"] = True
                    return res
            except Exception:
                pass

        # Explicit percentage
        m_pct = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*%', norm_name)
        if m_pct or has_pct_keyword:
            parsed_pct = float(m_pct.group(1).replace(',', '.')) if m_pct else None
            pct_val = parsed_pct if (parsed_pct is not None and abs(parsed_pct - pct_calc) < 0.5) else pct_calc
            pct_int = int(pct_val) if pct_val.is_integer() else pct_val
            tag = f"({sign_str}{pct_int:g}%)"
            res["tag"] = tag
            res["display_text"] = f"{format_currency(p_val)} {tag}"
            res["formula_str"] = f"{sign_str}{p_parent_num} x {pct_int:g}%"
            res["math_expr"] = f"{sign_str}{p_parent_int:d}*{pct_int:g}%"
            res["tooltip_str"] = (
                f"💰 Phép tính đơn giá điều chỉnh:\n"
                f"{sign_str}{format_currency(p_parent)} (đơn giá mục chính) × {pct_int:g}% = {format_currency(p_val)}"
            )
            res["has_calculation"] = True
            return res

    # 3. Existing calculation formula in current_price_expr
    clean_expr = cur_expr.strip()
    has_op = any(op in clean_expr for op in ['*', '/', 'x', 'X', '%']) or ('+' in clean_expr.lstrip('+-')) or ('-' in clean_expr.lstrip('+-'))
    if clean_expr and has_op:
        res["formula_str"] = clean_expr
        res["math_expr"] = clean_expr
        res["tooltip_str"] = f"💰 Phép tính đơn giá: {clean_expr} = {format_currency(p_val)}"
        if len(clean_expr) <= 15:
            res["display_text"] = f"{format_currency(p_val)} ({clean_expr})"
        res["has_calculation"] = True
        return res

    return res


def compute_adjustment_price(adj_name: str, raw_price: float, parent_base_price: float) -> Tuple[float, str]:
    """
    Computes real adjustment unit price and its formula string.
    If the adjustment is a percentage of parent base price (e.g. '+5% đơn giá gốc', '-5%', or raw_price is 5/-5/10),
    calculates: computed_price = sign * ROUND_HALF_UP(parent_base_price * pct / 100)
    and formula: '{sign_str}{parent_base_price}*{pct}%'.
    Otherwise returns (raw_price, "").
    """
    if not adj_name and raw_price == 0:
        return 0.0, ""

    norm = str(adj_name or "").lower()
    m_pct = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*%', norm)

    is_pct = False
    pct_val = 0.0
    if m_pct:
        try:
            pct_val = float(m_pct.group(1).replace(',', '.'))
            is_pct = True
        except ValueError:
            pass
    elif 0 < abs(raw_price) < 100 and any(k in norm for k in ["đơn giá", "don gia", "hệ số", "he so", "k="]):
        pct_val = abs(raw_price)
        is_pct = True
    elif 0 < abs(raw_price) <= 50 and raw_price == int(raw_price) and any(k in norm for k in ["tăng", "tang", "giảm", "giam", "khoảng cách", "tiết diện", "dây"]):
        pct_val = abs(raw_price)
        is_pct = True

    if is_pct and parent_base_price > 0 and pct_val > 0:
        is_neg = (
            raw_price < 0
            or any(k in norm for k in ["giảm", "giam", "bớt", "bot", "hạ", "ha", "trừ", "tru"])
        )
        if any(k in norm for k in ["tăng", "tang", "thêm", "them", "+"]) and raw_price > 0:
            is_neg = False

        sign = -1.0 if is_neg else 1.0
        sign_str = "-" if is_neg else ""
        calc_p = rounded_vnd(sign * parent_base_price * (pct_val / 100.0))
        p_int = rounded_vnd(parent_base_price)
        pct_str = f"{pct_val:g}".replace('.', ',')
        price_expr = f"{sign_str}{p_int}*{pct_str}%"
        return float(calc_p), price_expr

    return float(raw_price), ""
