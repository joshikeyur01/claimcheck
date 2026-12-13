"""Grade a number printed in a document against the value an artifact holds.

A document that prints ``17.37`` is claiming the value to within ±0.005. That printed
precision is the contract, so it is what the comparison honours:

- ``ok``    the artifact rounds to what the doc prints;
- ``warn``  the artifact rounds to one unit off in the last printed digit, which is
  usually a rounding path
  (a mean of rounded values against a rounded mean), not a stale number;
- ``error`` anything wider, or a count that is not exactly equal.
"""

from __future__ import annotations

import math
import re
from typing import Any

OK = "ok"
WARN = "warn"
ERROR = "error"

_SEVERITY_ORDER = {OK: 0, WARN: 1, ERROR: 2}

MINUS = "\u2212"  # typographic minus, common in tables

#: One numeric literal as people write them in prose and tables: optional sign (ASCII or
#: typographic minus), thousands groups of exactly three, decimals, scientific exponent.
NUMBER = r"[-+\u2212]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
_NUMBER_RX = re.compile(NUMBER)


def worst(*severities: str) -> str:
    return max(severities, key=lambda s: _SEVERITY_ORDER[s], default=OK)


def numbers_in(text: str) -> list[str]:
    """Every numeric literal in ``text``, in order, exactly as written."""
    return _NUMBER_RX.findall(text)


def to_float(literal: str) -> float:
    return float(literal.replace(",", "").replace(MINUS, "-"))


def last_digit_unit(literal: str) -> float:
    """The value of one unit in the last printed digit.

    ``17.37`` -> 0.01, ``1,200`` -> 1, ``3e-4`` -> 1e-4, ``2.5e3`` -> 100.
    """
    body = literal.replace(",", "").lstrip("+-" + MINUS)
    mantissa, _, exponent = body.lower().partition("e")
    _, _, frac = mantissa.partition(".")
    exp = int(exponent) if exponent else 0
    return 10.0 ** (exp - len(frac))


def is_integer_literal(literal: str) -> bool:
    body = literal.lower()
    return "." not in body and "e" not in body


def compare_number(
    expected: float | int,
    literal: str,
    *,
    tolerance: float | None = None,
) -> str:
    """Grade ``literal`` (as printed) against ``expected`` (as computed).

    An integer artifact value printed without decimals is a count and must match exactly.
    An explicit absolute ``tolerance`` replaces the printed-precision rule.
    """
    actual = to_float(literal)
    if isinstance(expected, float) and math.isnan(expected):
        return ERROR
    diff = abs(float(expected) - actual)
    if tolerance is not None:
        return OK if diff <= tolerance + 1e-12 else ERROR
    if isinstance(expected, int) and not isinstance(expected, bool) and is_integer_literal(literal):
        return OK if diff == 0 else ERROR
    # Work in units of the last printed digit: 17.3712 printed as "17.36" is 1.12 units
    # away, which rounds to one unit off (a rounding path); "17.35" is two (drift).
    units = diff / last_digit_unit(literal)
    if units <= 0.5 + 1e-9:
        return OK
    if units < 1.5 - 1e-9:
        return WARN
    return ERROR


def compare_value(
    expected: Any,
    text: str,
    *,
    tolerance: float | None = None,
) -> tuple[str, str]:
    """Grade the text a document shows against an artifact value.

    Returns ``(severity, what_the_doc_says)``. Numbers use the first numeric literal in
    ``text``; strings and booleans compare case-insensitively after whitespace folding.
    """
    shown = " ".join(text.split())
    if isinstance(expected, (bool, str)):
        want = str(expected).strip().lower()
        return (OK if shown.lower() == want else ERROR), shown or "(empty)"
    if isinstance(expected, (int, float)):
        literals = numbers_in(shown)
        if not literals:
            return ERROR, shown or "(empty)"
        return compare_number(expected, literals[0], tolerance=tolerance), literals[0]
    return ERROR, f"unsupported artifact value type {type(expected).__name__}"


def format_expected(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)
