"""EODHD: symbol search by ISIN, the end-of-day history and the split list (spec 012 R6,
spec 013 R2 and R3).

The answer to a price request has no currency, so it comes from the listing that the
search found. EODHD's prices are raw, as traded, and its volume is already adjusted for
splits. `adjusted_close` (adjusted for splits and dividends together) is ignored: the
split-only series is worked out from the raw bars and the split list.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.market.market_data import (
    InstrumentRef,
    ParsedBar,
    PriceResult,
    ProviderDescriptor,
    SplitsResult,
    SymbolResult,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.market.market_data import Note, Reason
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.infrastructure.market_data.parsing import (
    as_date,
    as_positive,
    as_volume,
    read_json,
)

NAME = "eodhd"
# EODHD's exchange codes and the markets (MICs) they stand for. A code that is not here
# never matches
_MICS: dict[str, frozenset[str]] = {
    "CO": frozenset({"XCSE"}),
    "US": frozenset({"XNYS", "XNAS", "ARCX", "XASE"}),
    "XETRA": frozenset({"XETR"}),
    "STO": frozenset({"XSTO"}),
}  # not a setting: a provider fact
_RATIO_PARTS = 2  # not a setting: the two parts of `new/old`


class EodhdPrices:
    """A `PriceProvider`."""

    def __init__(self, settings: ProviderSettings) -> None:
        markets = frozenset().union(*_MICS.values())
        self._descriptor = ProviderDescriptor(
            name=NAME,
            markets=markets,
            freshness="end_of_day",
            rate_limit=settings.rate_limit,
            volume_split_adjusted=True,  # not a setting: a provider fact (R2)
            has_split_list=True,  # not a setting: a provider fact (R2)
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def search(self, isin: str) -> ProviderRequest:
        return ProviderRequest(NAME, "GET", f"/search/{isin}", {"fmt": "json"})

    def parse_search(
        self, response: Response, instrument: InstrumentRef
    ) -> SymbolResult:
        listings = read_json(response.body)
        if not isinstance(listings, list):
            return SymbolResult(reason=Reason.INVALID_RESPONSE)
        found: dict[str, str] = {}  # symbol to currency
        for listing in listings:
            if not isinstance(listing, dict):
                return SymbolResult(reason=Reason.INVALID_RESPONSE)
            code, exchange = listing.get("Code"), listing.get("Exchange")
            currency = listing.get("Currency")
            if (
                isinstance(code, str)
                and code
                and isinstance(exchange, str)
                and instrument.market in _MICS.get(exchange, frozenset())
                and currency == instrument.currency
            ):
                found[f"{code}.{exchange}"] = instrument.currency
        if not found:
            return SymbolResult(reason=Reason.SYMBOL_NOT_FOUND)
        if len(found) > 1:
            return SymbolResult(reason=Reason.AMBIGUOUS_SYMBOL)
        ((symbol, currency),) = found.items()
        return SymbolResult(symbol=symbol, listing_currency=currency)

    def latest(
        self, symbol: str, instrument: InstrumentRef, today: date, first: date
    ) -> ProviderRequest:
        return ProviderRequest(
            NAME,
            "GET",
            f"/eod/{symbol}",
            {"fmt": "json", "order": "d", "from": first.isoformat()},
        )

    def parse_latest(
        self,
        response: Response,
        instrument: InstrumentRef,
        listing_currency: str | None,
        today: date,
    ) -> PriceResult:
        rows = read_json(response.body)
        if not isinstance(rows, list) or not rows:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        bars: dict[date, ParsedBar] = {}
        for row in rows:
            if not isinstance(row, dict):
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            as_of = as_date(row.get("date"))
            if as_of is None:
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            # A row after today is the clock of the provider ahead of ours: it is
            # left out, and is never stored under another date
            if as_of > today:
                continue
            found = _bar(as_of, row)
            if found is None or as_of in bars:  # an invalid bar, or two for one date
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            bars[as_of] = found
        if not bars:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        ordered = tuple(bars[day] for day in sorted(bars))
        newest = ordered[-1]
        if listing_currency is not None and listing_currency != instrument.currency:
            return PriceResult(reason=Reason.CURRENCY_MISMATCH)
        return PriceResult(
            as_of=newest.as_of,
            close=newest.close,
            volume=newest.volume,
            currency=instrument.currency,
            adjusted=False,
            note=Note.CURRENCY_FROM_OVERRIDE if listing_currency is None else None,
            bars=ordered,
        )

    def splits(self, symbol: str, first: date) -> ProviderRequest:
        return ProviderRequest(
            NAME,
            "GET",
            f"/splits/{symbol}",
            {"fmt": "json", "from": first.isoformat()},
        )

    def parse_splits(self, response: Response) -> SplitsResult:
        rows = read_json(response.body)
        if not isinstance(rows, list):
            return SplitsResult(reason=Reason.INVALID_RESPONSE)
        events: dict[date, SplitEvent] = {}
        for row in rows:
            if not isinstance(row, dict):
                return SplitsResult(reason=Reason.INVALID_RESPONSE)
            ex_date = as_date(row.get("date"))
            ratio = _ratio(row.get("split"))
            if ex_date is None or ratio is None or ex_date in events:
                return SplitsResult(reason=Reason.INVALID_RESPONSE)
            events[ex_date] = SplitEvent(ex_date, *ratio)
        return SplitsResult(events=tuple(events[day] for day in sorted(events)))


def _bar(as_of: date, row: dict[str, Any]) -> ParsedBar | None:
    """The bar of a row, or None when it is invalid: a close, high or low that is not a
    positive number, a high below the low, or a close outside them. A high, low or
    volume that is missing (absent or null) is left out."""
    close = as_positive(row.get("close"))
    if close is None:
        return None
    ends: dict[str, Decimal | None] = {}
    for key in ("high", "low"):
        value = row.get(key)
        found = None if value is None else as_positive(value)
        if value is not None and found is None:
            return None  # present, but not a positive number
        ends[key] = found
    high, low = ends["high"], ends["low"]
    if high is not None and (close > high or (low is not None and high < low)):
        return None
    if low is not None and close < low:
        return None
    return ParsedBar(
        as_of=as_of,
        close=close,
        high=high,
        low=low,
        volume=as_volume(row.get("volume")),
    )


def _ratio(text: object) -> tuple[Decimal, Decimal] | None:
    """`new/old` as two exact positive numbers, such as `4.000000/1.000000`."""
    if not isinstance(text, str):
        return None
    parts = text.split("/")
    if len(parts) != _RATIO_PARTS:
        return None
    new, old = as_positive(parts[0]), as_positive(parts[1])
    if new is None or old is None:
        return None
    return new, old
