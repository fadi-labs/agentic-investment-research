"""Helpers for the tests of the returns (spec 034). Every instrument, quantity, price,
rate and amount is made up, and expected values are worked out by hand.

`run` computes the domain over a ledger with plain price and rate tables: the newest
price or rate on or before a date, with no freshness rule (that is the application's).
"""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from agentic_investment_research.domain.performance.returns import (
    Gap,
    PeriodBlock,
    PeriodReturn,
    ReturnReason,
    ReturnsInput,
    build_flows,
    compute_returns,
    ledger_gaps,
    round_return,
    timelines,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import build, day

BASE = "DKK"

Table = Mapping[str, str]  # date to number
Prices = Mapping[Identity, Table]
Rates = Mapping[str, Table]


def latest(table: Table, on: date) -> Decimal | None:
    found = [key for key in table if date.fromisoformat(key) <= on]
    return Decimal(table[max(found)]) if found else None


def benchmark_none(exchange: str, start: date, end: date) -> Decimal | Gap:
    raise AssertionError("no benchmark expected")


def inputs(
    entries: Sequence[LedgerEntry],
    prices: Prices,
    *,
    on: str,
    periods: Sequence[str] = ("since_start",),
    rates: Rates | None = None,
) -> ReturnsInput:
    end = day(on)
    rebuilt = build(entries, until=end)
    tables = rates or {}

    def convert(amount: Amount, when: date) -> Decimal | Gap:
        if amount.currency == BASE:
            return amount.value
        rate = latest(tables.get(amount.currency, {}), when)
        if rate is None:
            pair = f"{amount.currency}/{BASE}"
            return Gap(ReturnReason.FX_RATE_MISSING, when, pair)
        return amount.value * rate

    def unit_value(instrument: Identity, when: date) -> Decimal | Gap:
        price = latest(prices.get(instrument, {}), when)
        if price is None:
            return Gap(ReturnReason.PRICE_MISSING, when)
        return convert(Amount(price, instrument.currency), when)

    return ReturnsInput(
        on=end,
        periods=tuple(periods),
        timelines=timelines([rebuilt]),
        flows=build_flows(entries, rebuilt, unit_value, convert),
        blocked=ledger_gaps(entries, rebuilt),
        unit_value=unit_value,
        benchmark=benchmark_none,
        benchmark_markets=frozenset(),
    )


def run(
    entries: Sequence[LedgerEntry],
    prices: Prices,
    *,
    on: str,
    periods: Sequence[str] = ("since_start",),
    rates: Rates | None = None,
) -> tuple[PeriodBlock, ...]:
    return compute_returns(inputs(entries, prices, on=on, periods=periods, rates=rates))


def holding(block: PeriodBlock, instrument: Identity) -> PeriodReturn:
    (found,) = [each for each in block.holdings if each.instrument == instrument]
    return found


def shown(figure: Decimal | Gap) -> str:
    """A figure as text to two decimals, or its reason."""
    if isinstance(figure, Gap):
        return figure.reason.value
    return str(round_return(figure))
