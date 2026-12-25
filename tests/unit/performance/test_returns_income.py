"""A dividend or fee paid on a day with nothing to earn it on (spec 034, REQ-008,
US2-AS8, US4-AS7). Made-up rows, worked out by hand.

10 A bought for 1,000 and sold for 1,000 on 2026-06-15; 100 is paid on 2026-07-01.
"""

from decimal import Decimal

import pytest

from agentic_investment_research.domain.performance.returns import (
    Flow,
    ReturnsInput,
    Xirr,
    compute_returns,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import A, D, day, entry
from tests.support.returns_helpers import benchmark_none, holding, run, shown


def buy(key: str, on: str, instrument: Identity = A) -> LedgerEntry:
    return entry(
        "buy",
        on,
        key,
        instrument=instrument,
        quantity="10",
        price="100 DKK",
        amount="-1000 DKK",
    )


def sale(on: str = "2026-06-15") -> LedgerEntry:
    return entry(
        "sell",
        on,
        "s1",
        instrument=A,
        quantity="-10",
        price="100 DKK",
        amount="1000 DKK",
    )


def paid(
    kind: str, amount: str, instrument: Identity | None = A, key: str = "d1"
) -> LedgerEntry:
    return entry(kind, "2026-07-01", key, instrument=instrument, amount=amount)


SOLD = [buy("b1", "2026-05-01"), sale()]
PRICES = {A: {"2026-05-01": "100"}, D: {"2026-05-01": "100"}}


@pytest.mark.parametrize(
    ("rows", "expected", "money"),
    [
        ([paid("dividend", "100 DKK")], "10.00", "17.22"),
        (
            [paid("dividend", "100 DKK"), paid("tax_withheld", "-15 DKK", key="t1")],
            "8.50",
            "14.56",
        ),
        ([paid("fee", "-100 DKK", None)], "-10.00", "-16.10"),
    ],
)
def test_money_paid_after_the_sale_counts_on_the_last_day_held(
    rows: list[LedgerEntry], expected: str, money: str
) -> None:
    # US2-AS8. XIRR over the 75 days from the purchase, the money back with 45 of
    # them gone: 1.1 to the power 75/45 is 17.22% (1.085: 14.56%, 0.9: -16.10%)
    (block,) = run([*SOLD, *rows], PRICES, on="2026-07-15")

    assert shown(block.portfolio.twr) == expected
    xirr = block.portfolio.xirr
    assert isinstance(xirr, Xirr)
    assert shown(xirr.value) == money


@pytest.mark.parametrize("sold", ["2026-06-15", "2026-06-01"])
def test_a_period_starting_on_or_after_that_day_is_unavailable(sold: str) -> None:
    # US4-AS7: the 1 month period starts at the end of 2026-06-15
    rows = [
        buy("b1", "2026-05-01"),
        sale(sold),
        paid("dividend", "100 DKK"),
        buy("b2", "2026-07-10"),
    ]

    month, start = run(rows, PRICES, on="2026-07-15", periods=["1m", "since_start"])

    assert shown(month.portfolio.twr) == "income_not_held"
    assert shown(month.portfolio.xirr) == "income_not_held"  # type: ignore[arg-type]
    assert shown(holding(month, A).twr) == "income_not_held"
    assert shown(start.portfolio.twr) == "10.00"
    assert shown(holding(start, A).twr) == "10.00"


def test_a_period_without_the_payment_is_not_affected() -> None:
    rows = [*SOLD, paid("dividend", "100 DKK"), buy("b2", "2026-07-10")]

    (month,) = run(rows, PRICES, on="2026-08-15", periods=["1m"])

    assert shown(month.portfolio.twr) == "0.00"


def test_the_holding_and_the_portfolio_are_judged_separately() -> None:
    # D is held throughout: the portfolio has something to earn the dividend on the day
    # it is paid, A has not
    rows = [
        *SOLD,
        buy("b3", "2026-05-01", D),
        paid("dividend", "100 DKK"),
        buy("b2", "2026-07-10"),
    ]

    (month,) = run(rows, PRICES, on="2026-07-15", periods=["1m"])

    assert shown(month.portfolio.twr) == "10.00"
    assert shown(holding(month, A).twr) == "income_not_held"
    assert shown(holding(month, D).twr) == "0.00"


def test_money_moved_to_a_day_whose_shares_left_for_nothing_still_counts() -> None:
    # The shares left with no money on 06-01: that day is no return, the dividend is
    flows = (
        Flow(day("2026-05-01"), True, Decimal(1000), A, "b1"),
        Flow(day("2026-07-01"), False, Decimal(100), A, "d1", income=True),
    )
    data = ReturnsInput(
        on=day("2026-07-15"),
        periods=("since_start",),
        timelines={
            A: ((day("2026-05-01"), Decimal(10)), (day("2026-06-01"), Decimal(0)))
        },
        flows=flows,
        blocked=(),
        unit_value=lambda instrument, on: Decimal(100),
        benchmark=benchmark_none,
        benchmark_markets=frozenset(),
    )

    (block,) = compute_returns(data)

    assert shown(block.portfolio.twr) == "10.00"
