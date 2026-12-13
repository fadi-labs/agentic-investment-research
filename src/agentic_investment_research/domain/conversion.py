"""Which price and which rate to use, and how to convert (spec 016, research R5, R6).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
A conversion uses stored rates only, and only the pairs that have the base currency on
one side. Between two other currencies it goes through the base currency, never through
a direct pair (REQ-004). Sums and products are exact; a quotient rounds once.
"""

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import (
    Missing,
    ValuationReason,
    apply_rate,
)
from agentic_investment_research.domain.ledger import CONTEXT, EXACT
from agentic_investment_research.domain.market_data import FxRate

# The source of a price that is not a provider's (a snapshot's last price)
HOLDINGS_EXPORT = "holdings_export"  # not a setting: the name of a source


@dataclass(frozen=True)
class PriceCandidate:
    """A price that may be used: a stored unadjusted price point, or the last price of a
    holding row in a current snapshot (`source` is then `holdings_export`)."""

    as_of: date
    close: Decimal
    currency: str
    source: str
    retrieved_at: datetime  # for a snapshot price, the snapshot's `imported_at`


def choose_price(
    candidates: Iterable[PriceCandidate],
    on: date,
    currency: str,
    routed: str,
) -> PriceCandidate | None:
    """The price to use on `on` in `currency`, or None (research R5).

    Candidates after `on` or in another currency are left out. The rest are ordered by
    this key, and the largest wins:

    1. the newest `as_of`;
    2. a provider before `holdings_export`;
    3. the routed source;
    4. the latest retrieval;
    5. the highest close;
    6. the source name.

    The key is a total order, so the result never depends on the order of `candidates`.
    """
    best: PriceCandidate | None = None
    best_key: tuple[date, bool, bool, datetime, Decimal, str] | None = None
    for each in candidates:
        if each.as_of > on or each.currency != currency:
            continue
        key = (
            each.as_of,
            each.source != HOLDINGS_EXPORT,
            each.source == routed,
            each.retrieved_at,
            each.close,
            each.source,
        )
        if best_key is None or key > best_key:
            best, best_key = each, key
    return best


@dataclass(frozen=True)
class RateQuote:
    """One stored rate with the base currency on one side.

    `currency` is the foreign one. `per_unit` is the base currency per 1 foreign, and is
    kept only for ordering. A conversion uses `stored` and `direct`: a direct pair
    multiplies, an inverted one divides (research R6).
    """

    currency: str
    as_of: date
    per_unit: Decimal
    direct: bool
    source: str
    retrieved_at: datetime
    stored: Decimal


@dataclass(frozen=True)
class RateBook:
    """Every stored rate with the base currency on one side, built once per valuation."""

    base: str
    configured: frozenset[str]
    fx_source: str
    quotes: Mapping[str, tuple[RateQuote, ...]] = field(default_factory=dict)

    @classmethod
    def from_rates(
        cls,
        base: str,
        configured: Iterable[str],
        fx_source: str,
        rates: Iterable[FxRate],
    ) -> "RateBook":
        found: dict[str, list[RateQuote]] = {}
        for rate in rates:
            if rate.quote == base:
                quote = RateQuote(
                    currency=rate.base,
                    as_of=rate.as_of,
                    per_unit=rate.rate,
                    direct=True,
                    source=rate.source,
                    retrieved_at=rate.retrieved_at,
                    stored=rate.rate,
                )
            elif rate.base == base:
                quote = RateQuote(
                    currency=rate.quote,
                    as_of=rate.as_of,
                    per_unit=CONTEXT.divide(Decimal(1), rate.rate),
                    direct=False,
                    source=rate.source,
                    retrieved_at=rate.retrieved_at,
                    stored=rate.rate,
                )
            else:
                continue  # never a cross pair
            found.setdefault(quote.currency, []).append(quote)
        return cls(
            base=base,
            configured=frozenset(configured),
            fx_source=fx_source,
            quotes={
                currency: tuple(sorted(quotes, key=lambda q: q.as_of))
                for currency, quotes in found.items()
            },
        )

    def rate(self, currency: str, on: date) -> RateQuote | Missing:
        """The rate of a foreign currency on `on`: the newest date on or before it, and
        on that date the best by the key of research R6. The base currency has no rate:
        callers handle it first."""
        if currency == self.base:
            raise ValueError("the base currency has no rate")
        if currency not in self.configured:
            return Missing(ValuationReason.CURRENCY_NOT_CONFIGURED)
        quotes = self.quotes.get(currency, ())
        stop = bisect_right(quotes, on, key=lambda q: q.as_of)
        if not stop:
            return Missing(ValuationReason.FX_RATE_MISSING)
        newest = quotes[stop - 1].as_of
        return max(
            (q for q in quotes[:stop] if q.as_of == newest),
            key=lambda q: (
                q.source == self.fx_source,
                q.retrieved_at,
                q.direct,
                q.per_unit,
                q.source,
            ),
        )

    def to_base(
        self, amount: Amount, on: date
    ) -> tuple[Amount, RateQuote | None] | Missing:
        """The amount in the base currency, with the rate used (None for the base
        currency itself). A direct pair multiplies exactly; an inverted one divides,
        which is one quotient."""
        if amount.currency == self.base:
            return amount, None
        quote = self.rate(amount.currency, on)
        if isinstance(quote, Missing):
            return quote
        value = apply_rate(amount.value, quote.stored, quote.direct)
        return Amount(value, self.base), quote

    def convert(self, amount: Amount, to: str, on: date) -> Amount | Missing:
        """The amount in currency `to`, through the base currency, with one quotient:
        `amount x r_X / r_Y` (US6-AS1). No direct X-Y pair is ever looked up."""
        if amount.currency == to:
            return amount
        numerator, denominator = amount.value, Decimal(1)
        if amount.currency != self.base:
            quote = self.rate(amount.currency, on)
            if isinstance(quote, Missing):
                return quote
            if quote.direct:
                numerator = EXACT.multiply(numerator, quote.stored)
            else:
                denominator = EXACT.multiply(denominator, quote.stored)
        if to != self.base:
            quote = self.rate(to, on)
            if isinstance(quote, Missing):
                return quote
            if quote.direct:
                denominator = EXACT.multiply(denominator, quote.stored)
            else:
                numerator = EXACT.multiply(numerator, quote.stored)
        if denominator == 1:
            return Amount(numerator, to)
        return Amount(CONTEXT.divide(numerator, denominator), to)
