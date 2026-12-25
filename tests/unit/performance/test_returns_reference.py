"""The reference cases of time-weighted return (spec 034, US2) and its edge cases,
worked out by hand."""

from datetime import date

import pytest

from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, C, D, entry
from tests.support.returns_helpers import holding, run, shown

CUSD = Identity(isin=C.isin, mic="XNAS", currency="USD")


def buy(key, on, instrument, quantity, price, amount, **more):  # type: ignore[no-untyped-def]
    return entry(
        "buy",
        on,
        key,
        instrument=instrument,
        quantity=quantity,
        price=price,
        amount=amount,
        **more,
    )


def test_money_added_does_not_change_the_time_weighted_return() -> None:
    # US2-AS1: 10 A at 100, 110 the day before 10 more are bought at 110, 121 at E
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        buy("b2", "2026-11-20", A, "10", "110 DKK", "-1100 DKK"),
    ]
    prices = {
        A: {
            "2026-11-11": "100",
            "2026-11-19": "110",
            "2026-11-20": "110",
            "2026-12-11": "121",
        }
    }

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "21.00"
    assert shown(holding(block, A).twr) == "21.00"
    assert (block.start, block.end) == (date(2026, 11, 11), date(2026, 12, 11))


def test_a_net_dividend_on_an_unchanged_price_is_return() -> None:
    # US2-AS2
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry("dividend", "2026-11-20", "d1", instrument=A, amount="60 DKK"),
        entry("tax_withheld", "2026-11-20", "d2", instrument=A, amount="-10 DKK"),
    ]

    (block,) = run(rows, {A: {"2026-05-01": "100"}}, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "5.00"
    assert shown(holding(block, A).twr) == "5.00"


def test_a_purchase_fee_on_the_first_day_reduces_the_return() -> None:
    # US2-AS3: 1029 paid, worth 1000 at the close
    rows = [buy("b1", "2026-12-11", A, "10", "100 DKK", "-1029 DKK", fees="29 DKK")]

    (block,) = run(rows, {A: {"2026-12-11": "100"}}, on="2026-12-11")

    assert shown(block.portfolio.twr) == "-2.82"
    assert shown(holding(block, A).twr) == "-2.82"
    assert not holding(block, A).partial


def test_a_position_sold_in_full_returns_the_proceeds_over_the_day_before() -> None:
    # US2-AS4: 1000 the day before, 1100 net
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry(
            "sell",
            "2026-12-11",
            "s1",
            instrument=A,
            quantity="-10",
            price="110 DKK",
            amount="1100 DKK",
        ),
    ]

    (block,) = run(rows, {A: {"2026-05-01": "100"}}, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "10.00"
    assert block.holdings == ()  # closed before E: no line, still in the portfolio


def test_the_currency_moves_count() -> None:
    # US2-AS5: 50 USD at 7.00 to 55 USD at 6.30 is 3465 / 3500
    rows = [
        buy("b1", "2026-05-01", CUSD, "10", "50 USD", "-3500 DKK", fx="7"),
    ]
    prices = {CUSD: {"2026-11-11": "50", "2026-12-11": "55"}}
    rates = {"USD": {"2026-11-11": "7.00", "2026-12-11": "6.30"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"], rates=rates)

    assert shown(block.portfolio.twr) == "-1.00"
    assert shown(holding(block, CUSD).twr) == "-1.00"


def test_a_split_is_no_flow_and_no_return() -> None:
    # US2-AS6: 10 shares at 100 become 20 at 50
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry("split", "2026-12-01", "s1", instrument=A, quantity="10", price="1 DKK"),
    ]
    prices = {A: {"2026-05-01": "100", "2026-12-01": "50"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "0.00"
    assert shown(holding(block, A).twr) == "0.00"


def test_a_share_exchange_is_no_flow_and_no_return() -> None:
    # US2-AS6: the old line leaves and the new one arrives with the same value
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry("transfer_out", "2026-12-01", "e1", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-12-01", "e2", instrument=D, quantity="20"),
    ]
    prices = {A: {"2026-05-01": "100"}, D: {"2026-12-01": "50"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "0.00"
    # The new line starts its own return at the close of the day it arrived
    assert shown(holding(block, D).twr) == "period_before_start"


def test_a_line_that_arrived_by_an_event_returns_from_that_days_close() -> None:
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry("transfer_out", "2026-12-01", "e1", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-12-01", "e2", instrument=D, quantity="20"),
    ]
    prices = {
        A: {"2026-05-01": "100"},
        D: {"2026-12-01": "50", "2026-12-11": "55"},
    }

    (block,) = run(rows, prices, on="2026-12-11")

    assert shown(holding(block, D).twr) == "10.00"
    assert shown(block.portfolio.twr) == "10.00"


def test_shares_moved_in_are_a_flow_at_market_value() -> None:
    # US2-AS7: cost unknown, and still a figure
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        entry("transfer_in", "2026-12-01", "t1", instrument=A, quantity="10"),
    ]
    prices = {A: {"2026-05-01": "100", "2026-12-11": "110"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "10.00"


def test_days_with_nothing_held_are_left_out_and_marked() -> None:
    # Bought at 100, sold at 110, bought again at 200, 220 at E: 1.10 x 1.10
    rows = [
        buy("b1", "2026-10-01", A, "10", "100 DKK", "-1000 DKK"),
        entry(
            "sell",
            "2026-11-02",
            "s1",
            instrument=A,
            quantity="-10",
            price="110 DKK",
            amount="1100 DKK",
        ),
        buy("b2", "2026-12-01", A, "10", "200 DKK", "-2000 DKK"),
    ]
    prices = {
        A: {
            "2026-10-01": "100",
            "2026-11-01": "100",
            "2026-11-02": "110",
            "2026-11-30": "150",
            "2026-12-01": "200",
            "2026-12-11": "220",
        }
    }

    (block,) = run(rows, prices, on="2026-12-11")

    assert shown(holding(block, A).twr) == "21.00"
    assert holding(block, A).partial
    assert shown(block.portfolio.twr) == "21.00"


def test_a_line_first_bought_inside_a_period_is_before_its_start() -> None:
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        buy("b2", "2026-12-01", D, "1", "50 DKK", "-50 DKK"),
    ]
    prices = {A: {"2026-05-01": "100"}, D: {"2026-12-01": "50", "2026-12-11": "60"}}

    blocks = run(rows, prices, on="2026-12-11", periods=["1m", "since_start"])

    assert shown(holding(blocks[0], D).twr) == "period_before_start"
    assert shown(holding(blocks[1], D).twr) == "20.00"
    assert holding(blocks[1], D).start == date(2026, 11, 30)
    assert blocks[1].start == date(2026, 4, 30)


def test_two_listings_of_one_isin_have_their_own_return() -> None:
    other = Identity(isin=A.isin, mic="XETR", currency="DKK")
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        buy("b2", "2026-05-01", other, "10", "100 DKK", "-1000 DKK"),
    ]
    prices = {
        A: {"2026-05-01": "100", "2026-12-11": "110"},
        other: {"2026-05-01": "100", "2026-12-11": "90"},
    }

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(holding(block, A).twr) == "10.00"
    assert shown(holding(block, other).twr) == "-10.00"
    assert shown(block.portfolio.twr) == "0.00"


def test_a_dividend_after_the_position_was_sold_counts_in_the_portfolio() -> None:
    rows = [
        buy("b1", "2026-05-01", A, "10", "100 DKK", "-1000 DKK"),
        buy("b2", "2026-05-01", D, "10", "100 DKK", "-1000 DKK"),
        entry(
            "sell",
            "2026-11-20",
            "s1",
            instrument=D,
            quantity="-10",
            price="100 DKK",
            amount="1000 DKK",
        ),
        entry("dividend", "2026-12-01", "d1", instrument=D, amount="100 DKK"),
    ]
    prices = {A: {"2026-05-01": "100"}, D: {"2026-05-01": "100"}}

    (block,) = run(rows, prices, on="2026-12-11", periods=["1m"])

    assert shown(block.portfolio.twr) == "10.00"


@pytest.mark.parametrize(
    ("proceeds", "expected"),
    [("0 DKK", "-100.00"), ("-28 DKK", "-102.80"), ("1 DKK", "-99.90")],
)
def test_a_sale_of_everything_for_nothing_or_less_is_a_loss(
    proceeds: str, expected: str
) -> None:
    # 10 bought for 1,000: (0 + out) / 1000 - 1, also when fees exceed the price
    rows = [
        buy("b1", "2026-10-01", A, "10", "100 DKK", "-1000 DKK"),
        entry(
            "sell",
            "2026-11-02",
            "s1",
            instrument=A,
            quantity="-10",
            price="0.10 DKK",
            amount=proceeds,
        ),
    ]
    prices = {A: {"2026-10-01": "100", "2026-11-01": "100"}}

    (block,) = run(rows, prices, on="2026-12-11")

    assert shown(block.portfolio.twr) == expected
