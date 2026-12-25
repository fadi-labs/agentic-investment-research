"""Twelve Data: symbol search by ISIN and the end-of-day history (spec 012 R6, spec 013
R3). It has no split list in this slice: no market is routed to it.

The adapter builds requests and reads answers. Sending, retrying and counting are done by
the use case, and the key is added by the real transport, so no request here holds one.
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
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.market_data.parsing import (
    as_date,
    as_positive,
    as_volume,
    read_json,
)

NAME = "twelvedata"
# Its free plan covers the US markets only (brd/05). It names a listing by the market
# segment (Nasdaq Global Select is XNGS), so each market maps to its exchange name, used
# in requests, and the segment codes its answers may give.
_LISTINGS = {
    "XNAS": ("NASDAQ", frozenset({"XNAS", "XNGS", "XNMS", "XNCM"})),
    "XNYS": ("NYSE", frozenset({"XNYS"})),
}  # not a setting: a provider fact
_MARKETS = frozenset(_LISTINGS)
# The most rows one request may return, so that the whole history window comes in one
# request. Today's bar while the market is open is among them: the newest closed one is
# the price (REQ-007)
_MAX_ROWS = "5000"  # not a setting: a provider fact
# The status inside an answer that says it failed, as the provider documents it
_BODY_REASONS = {
    401: Reason.UNAUTHORISED,
    403: Reason.UNAUTHORISED,
    404: Reason.NOT_FOUND,
    429: Reason.RATE_LIMIT,
}  # not a setting


class TwelveDataPrices:
    """A `PriceProvider`."""

    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = ProviderDescriptor(
            name=NAME,
            markets=_MARKETS,
            freshness="end_of_day",
            rate_limit=settings.rate_limit,
            volume_split_adjusted=False,  # not a setting: `adjust=none` gives raw volume
            has_split_list=False,  # not a setting: no split list in this slice
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def search(self, isin: str) -> ProviderRequest:
        return ProviderRequest(NAME, "GET", "/symbol_search", {"symbol": isin})

    def parse_search(
        self, response: Response, instrument: InstrumentRef
    ) -> SymbolResult:
        body = read_json(response.body)
        failure = _failure(body)
        if failure is not None:
            return SymbolResult(reason=failure)
        listings = body.get("data") if isinstance(body, dict) else None
        if not isinstance(listings, list):
            return SymbolResult(reason=Reason.INVALID_RESPONSE)
        symbols: set[str] = set()
        for listing in listings:
            if not isinstance(listing, dict):
                return SymbolResult(reason=Reason.INVALID_RESPONSE)
            symbol = listing.get("symbol")
            # Only the instrument's own exchange and currency: never the nearest listing
            if (
                isinstance(symbol, str)
                and symbol
                and _on_market(listing.get("mic_code"), instrument.market)
                and listing.get("currency") == instrument.currency
            ):
                symbols.add(symbol)
        if not symbols:
            return SymbolResult(reason=Reason.SYMBOL_NOT_FOUND)
        if len(symbols) > 1:
            return SymbolResult(reason=Reason.AMBIGUOUS_SYMBOL)
        return SymbolResult(symbol=symbols.pop(), listing_currency=instrument.currency)

    def latest(
        self, symbol: str, instrument: InstrumentRef, today: date, first: date
    ) -> ProviderRequest:
        return ProviderRequest(
            NAME,
            "GET",
            "/time_series",
            {
                "symbol": symbol,
                "exchange": _LISTINGS[instrument.market][0],
                "interval": "1day",
                "start_date": first.isoformat(),
                "outputsize": _MAX_ROWS,
                "adjust": "none",
            },
        )

    def parse_latest(
        self,
        response: Response,
        instrument: InstrumentRef,
        listing_currency: str | None,
        today: date,
    ) -> PriceResult:
        body = read_json(response.body)
        failure = _failure(body)
        if failure is not None:
            return PriceResult(reason=failure)
        if not isinstance(body, dict):
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        meta, values = body.get("meta"), body.get("values")
        if not isinstance(meta, dict) or not isinstance(values, list) or not values:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        mic_code = meta.get("mic_code")
        if not isinstance(mic_code, str) or not mic_code:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        # A symbol, an override's too, that the provider placed on another market
        if not _on_market(mic_code, instrument.market):
            return PriceResult(reason=Reason.SYMBOL_NOT_FOUND)
        bars: dict[date, ParsedBar] = {}
        for row in values:
            if not isinstance(row, dict):
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            as_of = as_date(row.get("datetime"))
            if as_of is None:
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            # A row after `today` is a session still open, or the provider's clock
            # ahead of ours: it is left out, and never stored under another date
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
        currency = meta.get("currency")
        if not isinstance(currency, str) or not currency:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        if currency != instrument.currency:
            return PriceResult(reason=Reason.CURRENCY_MISMATCH)
        return PriceResult(
            as_of=newest.as_of,
            close=newest.close,
            volume=newest.volume,
            currency=currency,
            adjusted=False,
            bars=ordered,
        )

    def splits(self, symbol: str, first: date) -> ProviderRequest:
        raise NotImplementedError("Twelve Data has no split list in this slice")

    def parse_splits(self, response: Response) -> SplitsResult:
        raise NotImplementedError("Twelve Data has no split list in this slice")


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


def _on_market(mic_code: Any, market: str) -> bool:
    """Whether a listing's market code is a segment of the instrument's market."""
    return market in _LISTINGS and mic_code in _LISTINGS[market][1]


def _failure(body: Any) -> Reason | None:
    """The reason when the answer says in its body that the request failed."""
    if isinstance(body, dict) and body.get("status") == "error":
        code = body.get("code")
        return (
            _BODY_REASONS.get(code, Reason.INVALID_RESPONSE)
            if isinstance(code, int)
            else Reason.INVALID_RESPONSE
        )
    return None
