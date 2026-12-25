"""Which price and rate value each date (spec 034, research R4, REQ-005, REQ-006,
REQ-011). Made-up prices and rates."""

from datetime import date
from decimal import Decimal

from agentic_investment_research.application.performance.valuation import SnapshotPrice
from agentic_investment_research.domain.performance.returns import Gap, ReturnReason
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, B, entry
from tests.support.returns_app import NOW, Reader, moment, status
from tests.support.returns_helpers import holding, shown

# 1m from 2026-12-11 starts on Wednesday 2026-11-11
S = "2026-11-11"
E = "2026-12-11"


def bought(instrument: Identity = A, price: str = "100 DKK", amount: str = "-1000 DKK"):  # type: ignore[no-untyped-def]
    return entry(
        "buy",
        "2026-05-01",
        "b1",
        instrument=instrument,
        quantity="10",
        price=price,
        amount=amount,
    )


def reader(*prices: tuple[str, str]) -> Reader:
    found = Reader()
    found.add(A, "Synthetic A")
    for on, close in prices:
        found.price(A, on, close)
    return found


def test_the_newest_price_on_or_before_each_date_is_used() -> None:
    # A later price is never used for an earlier date
    prices = reader(("2026-11-10", "100"), ("2026-11-12", "500"), (E, "121"))

    found = status([bought()], prices)

    (block,) = found.blocks
    assert shown(block.portfolio.twr) == "21.00"
    assert found.names[A] == "Synthetic A"
    assert prices.asked_until == [date(2026, 12, 11)]


def test_a_stale_price_counts_as_missing() -> None:
    # Four sessions after 2026-11-05 had closed by the end of 2026-11-11 (max 3)
    found = status([bought()], reader(("2026-11-05", "100"), (E, "121")))

    gap = holding(found.blocks[0], A).twr
    assert isinstance(gap, Gap)
    assert (gap.reason, gap.on) == (ReturnReason.PRICE_MISSING, date(2026, 11, 11))


def test_three_closed_sessions_after_the_price_is_still_fresh() -> None:
    found = status([bought()], reader(("2026-11-06", "100"), (E, "121")))

    assert shown(holding(found.blocks[0], A).twr) == "21.00"


def test_a_market_without_a_calendar_needs_a_price_of_the_date() -> None:
    other = Identity(isin=A.isin, mic="XETR", currency="DKK")
    prices = Reader()
    prices.price(other, "2026-11-10", "100")
    prices.price(other, E, "121")

    found = status([bought(other)], prices)

    assert shown(holding(found.blocks[0], other).twr) == "price_missing"

    prices.price(other, S, "100")
    assert shown(holding(status([bought(other)], prices).blocks[0], other).twr) == (
        "21.00"
    )


def test_a_snapshot_price_of_a_holder_is_a_candidate() -> None:
    prices = reader((S, "100"))
    today = date(2026, 12, 11)
    prices.snapshots = [SnapshotPrice(A, Decimal("121"), "DKK", today, moment(today))]

    found = status([bought()], prices)

    assert shown(holding(found.blocks[0], A).twr) == "21.00"


def test_each_date_takes_its_own_rate() -> None:
    usd = Identity(isin=B.isin, mic="XNAS", currency="USD")
    prices = Reader()
    prices.price(usd, S, "50")
    prices.price(usd, E, "55")
    prices.rate("USD", S, "7.00")
    prices.rate("USD", E, "6.30")

    found = status([bought(usd, "50 USD", "-3500 DKK")], prices)

    assert shown(holding(found.blocks[0], usd).twr) == "-1.00"


def test_a_missing_or_stale_rate_names_the_pair() -> None:
    usd = Identity(isin=B.isin, mic="XNAS", currency="USD")
    prices = Reader()
    prices.price(usd, S, "50")
    prices.price(usd, E, "55")
    prices.rate("USD", "2026-11-04", "7.00")
    prices.rate("USD", E, "6.30")

    gap = holding(status([bought(usd, "50 USD")], prices).blocks[0], usd).twr

    assert isinstance(gap, Gap)
    assert (gap.reason, gap.pair, gap.on) == (
        ReturnReason.FX_RATE_MISSING,
        "USD/DKK",
        date(2026, 11, 11),
    )


def test_today_is_judged_at_now_like_the_valuation() -> None:
    # At 08:00 on E the closes of E have not happened: the price of the 7th is fresh
    prices = reader((S, "100"), ("2026-12-07", "121"))

    found = status([bought()], prices, now=NOW.replace(hour=8))

    assert shown(holding(found.blocks[0], A).twr) == "21.00"


def test_every_configured_period_is_computed_in_order() -> None:
    found = status(
        [bought()],
        reader((S, "100"), (E, "121")),
        periods=["1y", "ytd", "1m", "since_start"],
    )

    assert [block.period for block in found.blocks] == [
        "1y",
        "ytd",
        "1m",
        "since_start",
    ]


def test_nothing_that_ever_moved_is_nothing_to_measure() -> None:
    found = status([], Reader())

    assert found.empty and found.blocks == ()


def test_the_counts_name_figures_reasons_and_periods_only() -> None:
    found = status([bought()], reader((S, "100"), (E, "121")), periods=["1m", "1y"])

    assert found.counts["periods"] == 2
    assert found.counts["computed"] > 0
    assert found.counts["unavailable"] == sum(found.reasons.values())
    assert found.reasons[ReturnReason.PERIOD_BEFORE_START] > 0
