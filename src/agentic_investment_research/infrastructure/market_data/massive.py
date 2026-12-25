"""Massive: the US end-of-day history and the split list (spec 028, contracts/massive.md).

A listing is found by the CUSIP inside a US ISIN, never by the ISIN itself. The bars are
raw, as traded, and their volume is not adjusted for splits: the split-only series is
worked out from the raw bars and the split list, as for every provider. The session date
is the UTC date of the bar's time (research R5).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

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
    as_decimal,
    as_positive,
    parsed_bar,
    read_json,
)

NAME = "massive"
_MARKETS = frozenset({"XNYS", "XNAS", "ARCX", "XASE"})  # not a setting: a provider fact
# The statuses of an answer that carries data (`DELAYED` is the free plan's)
_DATA_STATUSES = frozenset({"OK", "DELAYED"})  # not a setting: a provider fact
# The CUSIP is the 9 characters after the country code of a US ISIN
_CUSIP_START = 2  # not a setting: the length of the country code
_CUSIP_END = 11  # not a setting: the end of the 9 characters of a CUSIP
# The most bars one request may return, so that the whole window comes in one request
_MAX_BARS = "50000"  # not a setting: a provider fact
_MAX_SPLITS = "1000"  # not a setting: a provider fact
# A bar's time is midnight in New York, which is 04:00 or 05:00 UTC; an earlier
# 02:00 UTC was also seen. A time from this hour on could be the evening before
_LATEST_HOUR = 12  # not a setting: the UTC hour from which a bar time is refused
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)  # not a setting: the origin of `t`


class MassivePrices:
    """A `PriceProvider`."""

    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = ProviderDescriptor(
            name=NAME,
            markets=_MARKETS,
            freshness="end_of_day",
            rate_limit=settings.rate_limit,
            volume_split_adjusted=False,  # not a setting: a provider fact (R2)
            has_split_list=True,  # not a setting: a provider fact (R2)
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def search(self, isin: str) -> ProviderRequest:
        # An ISIN that is not American has no CUSIP: the whole of it is sent and matches
        # nothing, so the answer is `symbol_not_found` (research R6). The ISIN itself is
        # never what the request carries for a US one
        cusip = isin[_CUSIP_START:_CUSIP_END] if isin.startswith("US") else isin
        return ProviderRequest(
            NAME,
            "GET",
            "/v3/reference/tickers",
            {"cusip": cusip, "active": "true"},
        )

    def parse_search(
        self, response: Response, instrument: InstrumentRef
    ) -> SymbolResult:
        body = read_json(response.body)
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            if isinstance(body, dict) and body.get("status") in _DATA_STATUSES:
                return SymbolResult(
                    reason=Reason.SYMBOL_NOT_FOUND
                )  # no `results`: none
            return SymbolResult(reason=Reason.INVALID_RESPONSE)
        found: dict[str, str] = {}  # symbol to currency
        for listing in results:
            if not isinstance(listing, dict):
                return SymbolResult(reason=Reason.INVALID_RESPONSE)
            if listing.get("primary_exchange") != instrument.market:
                continue
            ticker, currency = listing.get("ticker"), listing.get("currency_name")
            if not (isinstance(ticker, str) and ticker):
                return SymbolResult(reason=Reason.INVALID_RESPONSE)
            if not (isinstance(currency, str) and currency):
                return SymbolResult(reason=Reason.INVALID_RESPONSE)
            found[ticker] = currency.upper()
        if not found:
            return SymbolResult(reason=Reason.SYMBOL_NOT_FOUND)
        if len(found) > 1:
            return SymbolResult(reason=Reason.AMBIGUOUS_SYMBOL)
        ((symbol, listing_currency),) = found.items()
        return SymbolResult(symbol=symbol, listing_currency=listing_currency)

    def latest(
        self, symbol: str, instrument: InstrumentRef, today: date, first: date
    ) -> ProviderRequest:
        return ProviderRequest(
            NAME,
            "GET",
            f"/v2/aggs/ticker/{symbol}/range/1/day/{first.isoformat()}/"
            f"{today.isoformat()}",
            {"adjusted": "false", "sort": "asc", "limit": _MAX_BARS},
        )

    def parse_latest(
        self,
        response: Response,
        instrument: InstrumentRef,
        listing_currency: str | None,
        today: date,
    ) -> PriceResult:
        body = read_json(response.body)
        if not isinstance(body, dict) or body.get("status") not in _DATA_STATUSES:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        rows = body.get("results")
        if not isinstance(rows, list) or not rows:
            return PriceResult(reason=Reason.INVALID_RESPONSE)
        bars: dict[date, ParsedBar] = {}
        for row in rows:
            if not isinstance(row, dict):
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            as_of = _session_date(row.get("t"))
            if as_of is None:
                return PriceResult(reason=Reason.INVALID_RESPONSE)
            # A bar after today is the clock of the provider ahead of ours: it is left
            # out, and is never stored under another date
            if as_of > today:
                continue
            found = parsed_bar(
                as_of,
                row.get("c"),
                row.get("h"),
                row.get("l"),
                row.get("v"),
                round_volume=True,  # its volumes carry fractions (research R2)
            )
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
        # The whole list: `first` is not a parameter of the request
        return ProviderRequest(
            NAME,
            "GET",
            "/v3/reference/splits",
            {"ticker": symbol, "limit": _MAX_SPLITS},
        )

    def parse_splits(self, response: Response) -> SplitsResult:
        body = read_json(response.body)
        if not isinstance(body, dict) or body.get("status") not in _DATA_STATUSES:
            return SplitsResult(reason=Reason.INVALID_RESPONSE)
        rows = body.get("results")
        # A list with more pages is refused, never followed: none is expected
        if not isinstance(rows, list) or body.get("next_url") is not None:
            return SplitsResult(reason=Reason.INVALID_RESPONSE)
        events: dict[date, SplitEvent] = {}
        for row in rows:
            if not isinstance(row, dict):
                return SplitsResult(reason=Reason.INVALID_RESPONSE)
            ex_date = as_date(row.get("execution_date"))
            new, old = (
                as_positive(row.get("split_to")),
                as_positive(row.get("split_from")),
            )
            if ex_date is None or new is None or old is None or ex_date in events:
                return SplitsResult(reason=Reason.INVALID_RESPONSE)
            events[ex_date] = SplitEvent(ex_date, new, old)
        return SplitsResult(events=tuple(events[day] for day in sorted(events)))


def _session_date(milliseconds: object) -> date | None:
    """The UTC date of a bar's time, or None when it is not a whole number of
    milliseconds or falls at or after 12:00 UTC (research R5)."""
    number: Decimal | None = as_decimal(milliseconds)
    if (
        number is None
        or isinstance(milliseconds, str)
        or number < 0
        or number != number.to_integral_value()
    ):
        return None
    try:
        moment = _EPOCH + timedelta(milliseconds=int(number))
    except OverflowError:
        return None
    return None if moment.hour >= _LATEST_HOUR else moment.date()
