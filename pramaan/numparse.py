"""Deterministic parsing of numbers, Indian units, dates and credit ratings.

The language model never supplies a value: it only points at the text. Every value is parsed
here, from the exact characters on the source page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, getcontext

getcontext().prec = 40

UNIT_WORDS = {
    "crore": Decimal(10) ** 7, "crores": Decimal(10) ** 7, "cr": Decimal(10) ** 7, "cr.": Decimal(10) ** 7,
    "lakh": Decimal(10) ** 5, "lakhs": Decimal(10) ** 5, "lac": Decimal(10) ** 5, "lacs": Decimal(10) ** 5,
    "million": Decimal(10) ** 6, "millions": Decimal(10) ** 6, "mn": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9, "billions": Decimal(10) ** 9, "bn": Decimal(10) ** 9,
    "thousand": Decimal(10) ** 3, "thousands": Decimal(10) ** 3,
}

_UNIT_ALT = r"crores?|cr\.?(?![a-z])|lakhs?|lacs?|millions?|mn(?![a-z])|billions?|bn(?![a-z])|thousands?"

NUM_RE = re.compile(
    r"(?<![\w.,/])"
    r"(?P<open>\()?"
    r"(?P<cur>₹|rs\.?|inr)?\s?"
    r"(?P<neg>-(?=\d))?"
    r"(?P<int>\d{1,3}(?:,\d{2,3})+(?![\d,])|\d+)(?P<dec>\.\d+)?(?![\d/])"
    r"(?P<close>\))?"
    r"(?P<pct>\s?%)?"
    r"(?:\s*(?P<unit>" + _UNIT_ALT + r"))?",
    re.IGNORECASE,
)

UNIT_STATEMENT_RES = [
    re.compile(r"(?:₹|rs\.?|inr)\s*in\s+(" + _UNIT_ALT + r")", re.IGNORECASE),
    re.compile(r"in\s+(?:₹|rs\.?|inr)\s*(" + _UNIT_ALT + r")", re.IGNORECASE),
]


@dataclass
class NumToken:
    start: int
    end: int
    raw: str            # characters exactly as on the page
    number: str         # the bare numeric characters, e.g. "4,000.00"
    value: Decimal      # signed numeric value as written (no unit applied)
    is_pct: bool
    unit_word: str | None
    decimals: int


def find_numbers(text: str) -> list[NumToken]:
    out = []
    for m in NUM_RE.finditer(text):
        intpart = m.group("int")
        dec = m.group("dec") or ""
        digits = intpart.replace(",", "") + dec
        val = Decimal(digits)
        negative = bool(m.group("neg")) or (bool(m.group("open")) and bool(m.group("close")))
        if negative:
            val = -val
        unit = m.group("unit")
        out.append(NumToken(
            start=m.start(), end=m.end(), raw=m.group(0).strip(), number=intpart + dec, value=val,
            is_pct=bool(m.group("pct")), unit_word=unit.lower().rstrip(".") if unit else None,
            decimals=len(dec) - 1 if dec else 0,
        ))
    return out


def unit_multiplier(word: str | None) -> Decimal | None:
    if not word:
        return None
    w = word.lower().strip().rstrip(".")
    return UNIT_WORDS.get(w) or UNIT_WORDS.get(w + ".")


def detect_unit_statement(text: str) -> tuple[Decimal | None, str | None]:
    """Find a page-level unit statement such as '(₹ in million)' or 'Amount in ₹ crore'."""
    best = None
    for rx in UNIT_STATEMENT_RES:
        m = rx.search(text)
        if m and (best is None or m.start() < best.start()):
            best = m
    if not best:
        return None, None
    return unit_multiplier(best.group(1)), best.group(0)


def to_canonical(token: NumToken, dimension: str, page_multiplier: Decimal | None) -> tuple[Decimal, str, bool]:
    """Convert a token to the canonical unit for its dimension.

    Returns (value, unit_as_written, unit_uncertain).
    """
    v = token.value
    if dimension == "pct":
        return v / Decimal(100), "%", False
    if dimension == "inr":
        mult = unit_multiplier(token.unit_word)
        if mult is not None:
            return v * mult, f"₹ {token.unit_word}", False
        if page_multiplier is not None:
            word = next((k for k, m in UNIT_WORDS.items() if m == page_multiplier), "?")
            return v * page_multiplier, f"₹ {word} (page statement)", False
        return v, "₹ (no unit statement found)", True
    if dimension == "shares":
        mult = unit_multiplier(token.unit_word)
        if mult is not None:
            return v * mult, f"shares ({token.unit_word})", False
        return v, "shares", False
    if dimension == "inr_per_share":
        return v, "₹ per share", False
    return v, dimension, False


def precision_of(token: NumToken, dimension: str, page_multiplier: Decimal | None) -> Decimal:
    """Half a unit in the last written decimal place, in canonical units: the rounding tolerance."""
    step = Decimal(1).scaleb(-token.decimals)
    if dimension == "pct":
        step = step / Decimal(100)
    elif dimension in ("inr", "shares"):
        mult = unit_multiplier(token.unit_word) or (page_multiplier if dimension == "inr" else None) or Decimal(1)
        step = step * mult
    return step / 2


# ---------------- dates ----------------
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

_M = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DATE_RES = [
    (re.compile(_M + r"\.?\s+(\d{1,2}),?\s+(\d{4})", re.I), ("m", "d", "y")),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?[\s\-]+" + _M + r"\.?,?[\s\-]+(\d{4})", re.I), ("d", "m", "y")),
    (re.compile(r"(\d{4})-(\d{2})-(\d{2})"), ("y", "mn", "d")),
    (re.compile(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})"), ("d", "mn", "y")),
]


def find_date(text: str) -> tuple[date, str] | None:
    best = None
    for rx, order in DATE_RES:
        m = rx.search(text)
        if not m:
            continue
        parts = dict(zip(order, m.groups()))
        try:
            month = MONTHS[parts["m"].lower()[:3]] if "m" in parts else int(parts["mn"])
            d = date(int(parts["y"]), int(month), int(parts["d"]))
        except (KeyError, ValueError):
            continue
        if best is None or m.start() < best[2]:
            best = (d, m.group(0), m.start())
    return (best[0], best[1]) if best else None


# ---------------- credit ratings ----------------
RATING_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-",
                "B+", "B", "B-", "C", "D"]
RATING_RE = re.compile(r"(?<![A-Za-z])(AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|C|D)(?![A-Za-z+-])")
OUTLOOK_RE = re.compile(r"\b(Stable|Positive|Negative|Developing|Rating Watch[\w ]*)\b", re.I)


def find_rating(text: str) -> tuple[str, str | None, str] | None:
    """Return (grade, outlook, matched_text)."""
    for m in RATING_RE.finditer(text):
        grade = m.group(1)
        if grade in ("C", "D") and len(text) > 40:
            continue  # avoid stray capital letters in long text
        o = OUTLOOK_RE.search(text, m.end())
        outlook = o.group(1).title() if o else None
        return grade, outlook, text[m.start(): (o.end() if o else m.end())]
    return None


def rating_rank(grade: str) -> int:
    return RATING_SCALE.index(grade) if grade in RATING_SCALE else len(RATING_SCALE)


# ---------------- formatting ----------------
def indian_group(n: Decimal | int, decimals: int = 0) -> str:
    q = Decimal(n).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP) if decimals else \
        Decimal(n).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    neg = q < 0
    s = f"{abs(q):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    out = whole + ("." + frac if frac else "")
    return ("-" if neg else "") + out


def fmt_value(value, unit: str, kind: str = "number") -> str:
    if value is None:
        return "—"
    if kind in ("text", "enum", "rating", "date", "list") or not isinstance(value, Decimal):
        if isinstance(value, list):
            return f"{len(value)} items"
        return str(value)
    if unit == "inr":
        return f"₹ {indian_group(value / Decimal(10) ** 7, 2)} crore"
    if unit == "inr_per_share":
        return f"₹ {indian_group(value, 2)}"
    if unit == "shares":
        return indian_group(value, 0)
    if unit == "count":
        return indian_group(value, 0)
    if unit == "pct":
        return f"{(value * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}%"
    if unit == "ratio":
        return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}x"
    return str(value)
