"""Reading provider answers into values, strictly (research R6).

Every JSON number becomes a `Decimal` from its own text, so a close of 6.8123 stays
6.8123 and no float is ever involved. Anything that is not as expected gives None, and
the adapter reports `invalid_response`: nothing is repaired or guessed.
"""

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from agentic_investment_research.application.market.market_data import ParsedBar

_ISO_DATE_LENGTH = 10  # not a setting: the length of YYYY-MM-DD


def _no_constant(name: str) -> Any:
    raise ValueError(name)


def read_json(body: str) -> Any:
    """The parsed body, or None if it is not valid JSON. The value None itself is also
    returned for the text `null`, which no adapter accepts."""
    try:
        return json.loads(body, parse_float=Decimal, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return None


def as_decimal(value: object) -> Decimal | None:
    """A number or the text of one, as a finite `Decimal`. Booleans are not numbers."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            return None
    else:
        return None
    return number if number.is_finite() else None


def as_positive(value: object) -> Decimal | None:
    number = as_decimal(value)
    return number if number is not None and number > 0 else None


def as_volume(value: object) -> int | None:
    """A whole, non-negative number of shares, or None when it is missing or odd. A
    volume that cannot be read is left out: it is never a reason to refuse the price."""
    number = as_decimal(value)
    if number is None or number < 0 or number != number.to_integral_value():
        return None
    return int(number)


def as_rounded_volume(value: object) -> int | None:
    """A non-negative number of shares rounded half up to a whole number, or None when it
    is missing or odd. For a provider whose volumes carry fractions (Massive, spec 028)."""
    number = as_decimal(value)
    if number is None or number < 0:
        return None
    return int(number.to_integral_value(rounding=ROUND_HALF_UP))


def as_date(value: object) -> date | None:
    """A date written exactly as YYYY-MM-DD."""
    if not isinstance(value, str) or len(value) != _ISO_DATE_LENGTH:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parsed_bar(
    as_of: date,
    close: object,
    high: object,
    low: object,
    volume: object,
    *,
    round_volume: bool = False,
) -> ParsedBar | None:
    """The bar of one session, or None when it is invalid: a close, high or low that is
    not a positive number, a high below the low, or a close outside them. A high, low or
    volume that is missing (absent or null) is left out."""
    closing = as_positive(close)
    if closing is None:
        return None
    ends: dict[str, Decimal | None] = {}
    for key, value in (("high", high), ("low", low)):
        found = None if value is None else as_positive(value)
        if value is not None and found is None:
            return None  # present, but not a positive number
        ends[key] = found
    top, bottom = ends["high"], ends["low"]
    if top is not None and (closing > top or (bottom is not None and top < bottom)):
        return None
    if bottom is not None and closing < bottom:
        return None
    return ParsedBar(
        as_of=as_of,
        close=closing,
        high=top,
        low=bottom,
        volume=as_rounded_volume(volume) if round_volume else as_volume(volume),
    )
