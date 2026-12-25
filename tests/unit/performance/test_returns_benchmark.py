"""The benchmarks beside the returns (spec 034, US5-AS2 to AS4, REQ-014), by hand."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.application.market.market_data import FetchAttempt
from agentic_investment_research.application.market.price_history import (
    subject_of_splits,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Reason,
)
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.returns import Gap, ReturnReason
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, B, entry
from tests.support.market_data_fakes import FakePriceHistoryStore, FakeStore
from tests.support.returns_app import NOW, Reader, status, store_list
from tests.support.returns_helpers import holding, shown

S, E = "2026-11-11", "2026-12-11"
TECH = Identity(isin=B.isin, mic="XNAS", currency="USD")
INDEX = Identity(isin="US0000000028", mic="XNAS", currency="USD")
LOCAL = Identity(isin="DK0000000084", mic="XCSE", currency="DKK")


def buy(key: str, instrument: Identity, price: str, amount: str):  # type: ignore[no-untyped-def]
    return entry(
        "buy",
        "2026-05-01",
        key,
        instrument=instrument,
        quantity="10",
        price=price,
        amount=amount,
    )


def reader() -> Reader:
    """A held flat at 100, the benchmark 200 USD at 7.00 and 210 USD at 6.30."""
    found = Reader()
    for on, close in ((S, "100"), (E, "100")):
        found.price(TECH, on, close)
    found.price(INDEX, S, "200")
    found.price(INDEX, E, "210")
    found.rate("USD", S, "7.00")
    found.rate("USD", E, "6.30")
    found.marks = {"XNAS": INDEX}
    return found


ROWS = [buy("b1", TECH, "100 USD", "-7000 DKK")]


def test_the_benchmark_return_is_in_the_base_currency() -> None:
    # US5-AS2: 1323 / 1400 - 1 = -5.50%; the holding lost 10.00%
    found = status(ROWS, reader())

    (block,) = found.blocks
    (own,) = holding(block, TECH).benchmarks
    assert (own.exchange, shown(own.value)) == ("XNAS", "-5.50")
    assert shown(own.difference) == "-4.50"  # type: ignore[arg-type]
    assert shown(block.portfolio.benchmarks[0].value) == "-5.50"


def test_no_benchmark_set_leaves_the_holdings_own_return() -> None:
    # US5-AS3
    prices = reader()
    prices.marks = {}

    found = status(ROWS, prices)

    (block,) = found.blocks
    (own,) = holding(block, TECH).benchmarks
    assert isinstance(own.value, Gap)
    assert own.value.reason is ReturnReason.NO_BENCHMARK
    assert shown(holding(block, TECH).twr) == "-10.00"
    assert block.portfolio.benchmarks[0].exchange is None


def test_too_little_benchmark_history_has_its_own_reason() -> None:
    prices = reader()
    prices.points = [p for p in prices.points if p.as_of == date(2026, 12, 11)]
    prices.price(TECH, S, "100")

    found = status(ROWS, prices)

    (own,) = holding(found.blocks[0], TECH).benchmarks
    assert isinstance(own.value, Gap)
    assert own.value.reason is ReturnReason.BENCHMARK_HISTORY


def test_two_exchanges_give_two_comparisons_and_no_blend() -> None:
    # US5-AS4: the local benchmark rises 2.00%, the US one falls 5.50%
    other = Identity(isin="DK0000000092", mic="XCSE", currency="DKK")
    prices = reader()
    for on in (S, E):
        prices.price(A, on, "100")
    prices.price(other, S, "300")
    prices.price(other, E, "306")
    prices.marks["XCSE"] = other

    found = status([*ROWS, buy("b2", A, "100 DKK", "-1000 DKK")], prices)

    (block,) = found.blocks
    compared = block.portfolio.benchmarks
    assert [(c.exchange, shown(c.value)) for c in compared] == [
        ("XCSE", "2.00"),
        ("XNAS", "-5.50"),
    ]
    twr = block.portfolio.twr
    assert isinstance(twr, Decimal)
    for each in compared:
        assert isinstance(each.value, Decimal)
        assert each.difference == twr - each.value


def test_a_split_of_the_benchmark_is_adjusted() -> None:
    prices = reader()
    prices.points = [p for p in prices.points if p.as_of != date(2026, 12, 11)]
    prices.price(TECH, E, "100")
    prices.price(INDEX, E, "105")  # 210 before a 2-for-1 split
    history = FakePriceHistoryStore()
    split = SplitEvent(date(2026, 12, 1), Decimal(2), Decimal(1))
    store_list(history, prices.ids[INDEX], events=[split])

    found = status(ROWS, prices, history=history)

    (own,) = holding(found.blocks[0], TECH).benchmarks
    assert shown(own.value) == "-5.50"


@pytest.mark.parametrize("answered", [True, False])
def test_a_benchmark_split_is_never_a_price_move(answered: bool) -> None:
    # REQ-014: with its list applied, else pending. 200, 2-for-1, 105 is +5.00%
    prices = reader()
    prices.points = [p for p in prices.points if p.as_of != date(2026, 12, 11)]
    prices.rates = []
    prices.rate("USD", S, "7.00")
    prices.rate("USD", E, "7.00")
    prices.price(TECH, E, "100")
    prices.price(INDEX, E, "105")
    history = FakePriceHistoryStore()
    if answered:
        split = SplitEvent(date(2026, 12, 1), Decimal(2), Decimal(1))
        store_list(history, prices.ids[INDEX], events=[split])

    found = status(ROWS, prices, history=history, unlisted=[] if answered else [INDEX])

    (own,) = holding(found.blocks[0], TECH).benchmarks
    assert shown(own.value) == ("5.00" if answered else "splits_pending")


def test_a_benchmark_whose_list_was_not_answered_again_is_pending() -> None:
    # REQ-014: the older list is kept, but it may lack the newest split
    prices = reader()
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[INDEX])
    market = FakeStore()
    subject = subject_of_splits(prices.ids[INDEX])
    market.save_attempt(
        FetchAttempt(subject, "eodhd", NOW, FetchState.FAILED, Reason.TIMEOUT)
    )

    found = status(ROWS, prices, history=history, market=market)

    (own,) = holding(found.blocks[0], TECH).benchmarks
    assert shown(own.value) == "splits_pending"


@pytest.mark.parametrize(("checked_day", "expected"), [(11, "-5.50"), (10, None)])
def test_a_benchmarks_list_is_aged_from_its_newest_price(
    checked_day: int, expected: str | None
) -> None:
    # REQ-014: the newest prices are of Friday 2026-12-11; `status` runs on Sunday
    prices = reader()
    prices.points, prices.rates = [], []
    for on, index, rate in (("2026-11-13", "200", "7.00"), (E, "210", "6.30")):
        prices.price(TECH, on, "100", source="massive")
        prices.price(INDEX, on, index, source="massive")
        prices.rate("USD", on, rate)
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[TECH], "massive")
    checked = datetime(2026, 12, checked_day, 18, tzinfo=UTC)
    store_list(history, prices.ids[INDEX], "massive", checked=checked)

    found = status(
        ROWS,
        prices,
        history=history,
        routing=("massive",),
        now=datetime(2026, 12, 13, 12, tzinfo=UTC),
    )

    (own,) = holding(found.blocks[0], TECH).benchmarks
    assert shown(own.value) == (expected or "splits_pending")
