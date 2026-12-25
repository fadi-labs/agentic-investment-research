"""Money-weighted return of the portfolio (spec 034, US3, REQ-013), by hand."""

from agentic_investment_research.domain.performance.returns import (
    Gap,
    ReturnReason,
    Xirr,
)
from tests.support.ledger_helpers import A, B, entry
from tests.support.returns_helpers import run, shown

_B = B.__class__(isin=B.isin, mic="XCSE", currency="DKK")


def buy(key, on, amount, quantity="10", price="100 DKK"):  # type: ignore[no-untyped-def]
    return entry(
        "buy",
        on,
        key,
        instrument=A,
        quantity=quantity,
        price=price,
        amount=amount,
    )


def money_weighted(block):  # type: ignore[no-untyped-def]
    found = block.portfolio.xirr
    if isinstance(found, Gap):
        return found.reason.value
    assert isinstance(found, Xirr)
    return shown(found.value), found.per_year


def test_two_purchases_over_two_years() -> None:
    # US3-AS1: 1000 on 2021-01-01, 1000 on 2022-01-01, 2310 on 2023-01-01
    rows = [
        buy("b1", "2021-01-01", "-1000 DKK"),
        buy("b2", "2022-01-01", "-1000 DKK"),
    ]
    prices = {
        A: {"2021-01-01": "100", "2023-01-01": "115.50"},
    }

    (block,) = run(rows, prices, on="2023-01-01")

    assert money_weighted(block) == ("10.00", True)
    assert shown(block.portfolio.twr) == "15.50"


def test_a_period_shorter_than_a_year_is_not_scaled_up() -> None:
    # US3-AS2: 10% over one month is 10%, not 214% a year
    rows = [buy("b1", "2026-05-01", "-1000 DKK")]
    prices = {A: {"2026-05-01": "100", "2026-12-11": "110"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert money_weighted(block) == ("10.00", False)


def test_a_span_of_exactly_a_year_is_per_year() -> None:
    rows = [buy("b1", "2024-12-31", "-1000 DKK")]
    prices = {A: {"2024-12-31": "100", "2025-12-31": "110"}}

    (block,) = run(rows, prices, on="2025-12-31", periods=["1y"])

    assert money_weighted(block) == ("10.00", True)


def test_flows_that_two_rates_balance_have_no_solution_and_keep_the_twr() -> None:
    # US3-AS3: -100, +230 half way, -132 at the end: growth 1.21 and 1.44 both fit
    rows = [
        buy("b1", "2026-01-01", "-100 DKK", quantity="1"),
        entry(
            "sell",
            "2026-01-31",
            "s1",
            instrument=A,
            quantity="-1",
            price="230 DKK",
            amount="230 DKK",
        ),
        buy("b2", "2026-03-02", "-264 DKK", quantity="1", price="264 DKK"),
    ]
    prices = {A: {"2026-01-01": "100", "2026-03-02": "132"}}

    (block,) = run(rows, prices, on="2026-03-02")

    assert money_weighted(block) == ReturnReason.NO_SOLUTION.value
    assert shown(block.portfolio.twr) not in ("no_solution",)
    assert not isinstance(block.portfolio.twr, Gap)


def test_a_span_of_no_days_has_no_solution() -> None:
    rows = [buy("b1", "2026-12-11", "-1000 DKK")]

    (block,) = run(rows, {A: {"2026-12-11": "100"}}, on="2026-12-11")

    assert money_weighted(block) == ReturnReason.NO_SOLUTION.value


def test_a_holding_has_no_money_weighted_return() -> None:
    rows = [buy("b1", "2026-05-01", "-1000 DKK")]
    prices = {A: {"2026-05-01": "100"}}

    (block,) = run(rows, prices, on="2026-12-11")

    assert block.holdings[0].xirr is None
