"""Cleans the values chains publish so the same product looks the same in every chain."""

import re
from decimal import Decimal, InvalidOperation

_SPACES = re.compile(r"\s+")
_DIGITS = re.compile(r"^\d{1,14}$")

# Values chains put in a field when they have nothing to say.
_PLACEHOLDERS = {"", "לא ידוע", "כללי", "לא מוגדר", "אחר", "unknown", "null", "none", "-", "--",
                 "---", ",", ".", "0"}

# Price sanity: a price must be positive and below this (in shekels) to be believed.
MAX_PRICE_SHEKELS = Decimal("20000")


def text(value):
    """Collapses whitespace; returns '' for empty values."""
    if value is None:
        return ""
    return _SPACES.sub(" ", value).strip()


def meaningful(value):
    cleaned = text(value)
    return "" if cleaned.lower() in _PLACEHOLDERS else cleaned


def barcode_key(code):
    """The barcode as we store and look it up: digits only, leading zeros removed (chains differ
    on leading zeros, e.g. a UPC-A published with or without its first 0). '' if not usable."""
    code = text(code)
    if not _DIGITS.match(code):
        return ""
    stripped = code.lstrip("0")
    # Real GTINs have 8-14 digits; after removing zeros at least 6 remain. Shorter codes are a
    # chain's own internal numbers (e.g. "142" for a pita) and mean nothing across chains.
    return stripped if len(stripped) >= 6 else ""


def agorot(value):
    """'16.90' -> 1690. None for empty, invalid, zero, negative or absurd prices.
    We never guess a price: anything doubtful is dropped."""
    cleaned = text(value).replace(",", "")
    if not cleaned:
        return None
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not number.is_finite() or number <= 0 or number > MAX_PRICE_SHEKELS:
        return None
    return int((number * 100).quantize(Decimal("1")))


_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{1,2}):(\d{2})")


def timestamp(value):
    """'2026-03-10T12:50:24.000' or '2026-03-10 12:50' -> '2026-03-10T12:50'; '' if unreadable."""
    m = _TIME.match(text(value))
    if not m:
        return ""
    y, mo, d, h, mi = m.groups()
    return f"{y}-{mo}-{d}T{int(h):02d}:{mi}"


# Quantity units -> one short code. Anything unknown is kept as published.
_UNITS = {
    "g": ["גרם", "גרמים", "גר", "גר'", "ג'", "גר.", "gr", "g"],
    "kg": ['ק"ג', "קג", "ק``ג", "קילו", "קילוגרם", "קילוגרמים", "kg"],
    "ml": ['מ"ל', "מל", "מיליליטר", "מיליליטרים", "מ``ל", "ml"],
    "l": ["ליטר", "ליטרים", "ל'", "lt", "l", "liter"],
    "unit": ["יחידה", "יחידות", "יח'", "יח", "unit", "units", "יחי"],
    "m": ["מטר", "מטרים", "מ'", "m"],
}
_UNIT_LOOKUP = {alias.lower(): code for code, aliases in _UNITS.items() for alias in aliases}


def unit(value):
    cleaned = meaningful(value)
    return _UNIT_LOOKUP.get(cleaned.lower(), cleaned)


def quantity(value):
    """'600.00' -> '600', '1.50' -> '1.5'; '' when empty or zero."""
    cleaned = text(value)
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return ""
    if not number.is_finite() or number <= 0:
        return ""
    normalized = format(number.normalize(), "f")
    return normalized


_COMPANY_SUFFIX = re.compile(r'\s*(בע"מ|בעמ|בע״מ|ltd\.?|inc\.?)\s*$', re.IGNORECASE)


def manufacturer(value):
    cleaned = meaningful(value)
    return _COMPANY_SUFFIX.sub("", cleaned).strip()


def name_key(value):
    """Loose form of a product name, used only to decide whether two chains disagree."""
    cleaned = text(value).replace('"', "").replace("'", "").replace("״", "").replace("׳", "")
    return _SPACES.sub(" ", cleaned).strip().lower()
