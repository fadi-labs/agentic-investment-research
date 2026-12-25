"""The shared values of the valuation: a figure that is a number or `Missing`, and the
price and rate that a value rests on (spec 016, data-model.md).

Plain values on `Decimal`: no I/O, no clock, no float, no logging. `domain/performance/valuation.py`
re-exports these names. They live here so that `conversion`, `income` and `valuation`
can each use them without importing one another.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    NotAppliedReason,
)


class ValuationReason(StrEnum):
    """Why a figure is unavailable. Declared in the order `status` lists them (R14)."""

    PRICE_MISSING = "price_missing"
    FX_RATE_MISSING = "fx_rate_missing"
    CURRENCY_NOT_CONFIGURED = "currency_not_configured"
    COST_UNAVAILABLE = "cost_unavailable"
    COST_NOT_IN_BASE = "cost_not_in_base"
    MIXED_CURRENCY = "mixed_currency"
    NO_PORTFOLIO_VALUE = "no_portfolio_value"


@dataclass(frozen=True)
class Missing:
    """A figure that cannot be known, with why. Never a number with a flag.

    `detail` is the rebuild's reason, set only with `cost_unavailable`.
    """

    reason: ValuationReason
    detail: NotAppliedReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reason, ValuationReason):
            raise ValueError("reason must be a valuation reason")
        if self.detail is not None:
            if not isinstance(self.detail, NotAppliedReason):
                raise ValueError("detail must be a not-applied reason")
            if self.reason is not ValuationReason.COST_UNAVAILABLE:
                # Never the value: it is a reason, but a message names no figure
                raise ValueError("detail is allowed only with cost_unavailable")


# A figure with no currency (a quantity, a weight, a percentage), and one in a currency
type Num = Decimal | Missing
type Money = Amount | Missing


@dataclass(frozen=True)
class Coverage:
    """What an aggregate leaves out, and how many of its values are stale (REQ-005,
    REQ-007)."""

    left_out: int = 0
    stale: int = 0

    @property
    def incomplete(self) -> bool:
        return self.left_out > 0


@dataclass(frozen=True)
class PriceUsed:
    """The chosen price, with its freshness from the application (research R7)."""

    close: Decimal
    currency: str
    as_of: date
    source: str
    freshness: Freshness


@dataclass(frozen=True)
class RateUsed:
    """The chosen stored rate of one foreign currency, with its freshness.

    `stored` is the rate as stored. `direct` is true when the pair is foreign to base
    (a conversion multiplies) and false when stored the other way round (it divides).
    """

    currency: str
    as_of: date
    source: str
    direct: bool
    stored: Decimal
    freshness: Freshness


def apply_rate(value: Decimal, stored: Decimal, direct: bool) -> Decimal:
    """A foreign amount in the base currency: a direct pair multiplies exactly, one
    stored the other way round divides, which is one quotient (research R6). The only
    place a stored rate is applied, so every conversion follows the same rule."""
    if direct:
        return EXACT.multiply(value, stored)
    return CONTEXT.divide(value, stored)


def to_base(value: Money, rate: RateUsed | Missing | None, base: str) -> Money:
    """The amount in the base currency: a direct rate multiplies exactly, an inverted
    one divides, which is one quotient (research R6). The base currency needs no rate."""
    if isinstance(value, Missing):
        return value
    if value.currency == base:
        return value
    if rate is None:
        return Missing(ValuationReason.FX_RATE_MISSING)
    if isinstance(rate, Missing):
        return rate
    return Amount(apply_rate(value.value, rate.stored, rate.direct), base)
