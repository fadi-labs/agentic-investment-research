"""Numbers, dates and currency codes from export text, and sign rules (research R8).

Each function returns None for text it does not accept. A number goes from text to
`Decimal` through one pattern check, so a binary floating-point number never appears.
"""

import re
from datetime import date
from decimal import Decimal
from functools import cache
from typing import Literal

SignRule = Literal["as_is", "negate", "positive", "negative"]

_ISO = re.compile(r"(?P<Y>[0-9]{4})-(?P<m>[0-9]{2})-(?P<d>[0-9]{2})")
_PARTS = {"d": "[0-9]{2}", "m": "[0-9]{2}", "Y": "[0-9]{4}"}
_CURRENCY = re.compile(r"[A-Z]{3}")


@cache
def _number_pattern(decimal: str, thousands: str | None) -> re.Pattern[str]:
    whole = "[0-9]+"
    if thousands is not None:
        # The separator only between groups of three
        whole = f"[0-9]{{1,3}}(?:{re.escape(thousands)}[0-9]{{3}})+|{whole}"
    return re.compile(rf"[-+]?(?:{whole})(?:{re.escape(decimal)}[0-9]+)?")


def parse_number(text: str, decimal: str, thousands: str | None) -> Decimal | None:
    """Read a number in the mapping's style, exactly as written."""
    if not _number_pattern(decimal, thousands).fullmatch(text):
        return None
    if thousands is not None:
        text = text.replace(thousands, "")
    return Decimal(text.replace(decimal, "."))


@cache
def _date_pattern(date_format: str) -> re.Pattern[str]:
    if date_format == "iso":
        return _ISO
    # The mapping allows only %d, %m and %Y, once each, with one separator
    pattern = re.sub(
        r"%([dmY])|(.)",
        lambda part: (
            f"(?P<{part[1]}>{_PARTS[part[1]]})" if part[1] else re.escape(part[2])
        ),
        date_format,
    )
    return re.compile(pattern)


def parse_date(text: str, date_format: str) -> date | None:
    """Read a date without a time, or None if it is in another form or impossible."""
    parts = _date_pattern(date_format).fullmatch(text)
    if parts is None:
        return None
    try:
        return date(int(parts["Y"]), int(parts["m"]), int(parts["d"]))
    except ValueError:  # such as 30 February
        return None


def parse_currency(text: str) -> str | None:
    """Accept three capital letters A to Z."""
    return text if _CURRENCY.fullmatch(text) else None


def apply_sign(value: Decimal, rule: SignRule) -> Decimal:
    """Apply a sign rule exactly. Zero stays zero, never -0."""
    if rule == "as_is" or not value:
        return value
    if rule == "negate":
        return value.copy_negate()
    if rule == "positive":
        return value.copy_abs()
    return value.copy_abs().copy_negate()
