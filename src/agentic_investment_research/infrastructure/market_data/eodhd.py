"""EODHD: symbol search by ISIN and the latest end-of-day price (research R6).

The answer to a price request has no currency, so it comes from the listing that the
search found. `adjusted_close` is ignored: prices are stored as the day's close.
"""

from datetime import date, timedelta
from typing import Any

from agentic_investment_research.application.market_data import (
    InstrumentRef,
    PriceResult,
    ProviderDescriptor,
    SymbolResult,
)
from agentic_investment_research.application.settings_models import ProviderSettings
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.market_data import Note, Reason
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
}  # not a setting: a provider fact
# Enough days back to cover the longest run of days without a session
_LOOKBACK = timedelta(days=10)  # not a setting


class EodhdPrices:
    """A `PriceProvider`."""

    def __init__(self, settings: ProviderSettings) -> None:
        markets = frozenset().union(*_MICS.values())
        self._descriptor = ProviderDescriptor(
            name=NAME,
            markets=markets,
            freshness="end_of_day",
            rate_limit=settings.rate_limit,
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
        self, symbol: str, instrument: InstrumentRef, today: date
    ) -> ProviderRequest:
        return ProviderRequest(
            NAME,
            "GET",
            f"/eod/{symbol}",
            {
                "fmt": "json",
                "order": "d",
                "from": (today - _LOOKBACK).isoformat(),
            },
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
        newest: tuple[date, dict[str, Any]] | None = None
        for row in rows:
            if not isinstance(row, dict):
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            as_of = as_date(row.get("date"))
            if as_of is None:
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            # A row after today is the clock of the provider ahead of ours: it is
            # left out, and is never stored under another date
            if as_of <= today and (newest is None or as_of > newest[0]):
                newest = (as_of, row)
        if newest is None:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        as_of, row = newest
        close = as_positive(row.get("close"))
        if close is None:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        if listing_currency is not None and listing_currency != instrument.currency:
            return PriceResult(reason=Reason.CURRENCY_MISMATCH)
        return PriceResult(
            as_of=as_of,
            close=close,
            volume=as_volume(row.get("volume")),
            currency=instrument.currency,
            adjusted=False,
            note=Note.CURRENCY_FROM_OVERRIDE if listing_currency is None else None,
        )
