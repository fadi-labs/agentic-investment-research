"""The properties of REQ-017, on made-up generated ledgers and prices."""

import random
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.performance.returns import Gap
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import A, D, entry
from tests.support.returns_helpers import holding, run

END = date(2026, 12, 11)
START = date(2026, 11, 11)  # 1m before END
TOLERANCE = Decimal("1e-20")  # not a setting: quotients round at 34 digits

price = st.integers(min_value=1, max_value=100_000).map(lambda n: Decimal(n) / 100)
days = st.integers(min_value=1, max_value=29)
trades = st.lists(st.tuples(days, st.integers(1, 50), price), max_size=4)


def table(prices: list[Decimal]) -> dict[str, str]:
    """A price on every day from START - 1 to END."""
    first = START - timedelta(days=1)
    return {
        (first + timedelta(days=n)).isoformat(): str(prices[n % len(prices)])
        for n in range((END - first).days + 1)
    }


def ledger(
    bought: list[tuple[int, int, Decimal]], scale: Decimal = Decimal(1)
) -> list[LedgerEntry]:
    rows = [
        entry(
            "buy",
            "2026-05-01",
            "b0",
            instrument=A,
            quantity=str(10 * scale),
            price="100 DKK",
            amount=f"{-1000 * scale} DKK",
        )
    ]
    for number, (offset, quantity, paid) in enumerate(bought, start=1):
        rows.append(
            entry(
                "buy",
                START + timedelta(days=offset),
                f"b{number}",
                instrument=A,
                quantity=str(quantity * scale),
                price=f"{paid} DKK",
                amount=f"{-paid * quantity * scale} DKK",
            )
        )
    return rows


def one(rows: list[LedgerEntry], prices: dict[str, str], on: date = END):  # type: ignore[no-untyped-def]
    (block,) = run(rows, {A: prices}, on=on.isoformat(), periods=["1m"])
    return block


@settings(max_examples=50)
@given(st.lists(price, min_size=1, max_size=40))
def test_with_no_flows_the_return_is_the_change_in_value(
    prices: list[Decimal],
) -> None:
    found = table(prices)
    block = one(ledger([]), found)

    first = Decimal(found[START.isoformat()])
    last = Decimal(found[END.isoformat()])
    assert isinstance(block.portfolio.twr, Decimal)
    assert abs(block.portfolio.twr - (last / first - 1) * 100) < TOLERANCE


@settings(max_examples=50)
@given(st.lists(price, min_size=1, max_size=40), trades, st.integers(1, 29))
def test_a_period_split_at_a_date_chains_to_the_same_return(
    prices: list[Decimal], bought: list[tuple[int, int, Decimal]], at: int
) -> None:
    # With the split date valued as a flow day of its own: a fee of 0
    found = table(prices)
    rows = ledger(bought)
    cut = START + timedelta(days=at)
    marked = [*rows, entry("fee", cut, "zz", amount="0 DKK")]

    whole = one(rows, found).portfolio.twr
    split = one(marked, found).portfolio.twr

    assert isinstance(whole, Decimal) and isinstance(split, Decimal)
    assert abs(whole - split) < TOLERANCE * 1000


@settings(max_examples=50)
@given(st.lists(price, min_size=1, max_size=40), trades, st.integers(2, 1000))
def test_scaling_every_amount_changes_no_return(
    prices: list[Decimal], bought: list[tuple[int, int, Decimal]], factor: int
) -> None:
    found = table(prices)
    plain = one(ledger(bought), found)
    scaled = one(ledger(bought, Decimal(factor)), found)

    for a, b in (
        (plain.portfolio.twr, scaled.portfolio.twr),
        (holding(plain, A).twr, holding(scaled, A).twr),
    ):
        assert isinstance(a, Decimal) and isinstance(b, Decimal)
        assert abs(a - b) < TOLERANCE * 1000
    x, y = plain.portfolio.xirr, scaled.portfolio.xirr
    assert isinstance(x, Gap) == isinstance(y, Gap)
    if not isinstance(x, Gap):
        assert abs(x.value - y.value) < Decimal("0.000001")  # type: ignore[union-attr]


@settings(max_examples=30)
@given(st.lists(price, min_size=1, max_size=40), trades, st.randoms())
def test_storage_order_changes_nothing(
    prices: list[Decimal],
    bought: list[tuple[int, int, Decimal]],
    shuffle: random.Random,
) -> None:
    found = table(prices)
    rows = ledger(bought)
    mixed = list(rows)
    shuffle.shuffle(mixed)
    keys = list(found)
    shuffle.shuffle(keys)

    assert one(rows, found) == one(mixed, {key: found[key] for key in keys})


@settings(max_examples=50)
@given(
    st.lists(price, min_size=1, max_size=40),
    st.sampled_from([START, END]),
    st.booleans(),
)
def test_a_missing_price_or_rate_never_gives_a_number(
    prices: list[Decimal], gone: date, rate: bool
) -> None:
    usd = D.__class__(isin=D.isin, mic="XNAS", currency="USD")
    rows = [
        entry(
            "buy",
            "2026-05-01",
            "b1",
            instrument=usd,
            quantity="10",
            price="100 USD",
            amount="-7000 DKK",
            fx="7",
        )
    ]
    found = table(prices)
    rates = dict.fromkeys(found, "7")
    # Drop the input on the date, and every earlier one that could stand in for it
    missing = rates if rate else found
    for key in list(missing):
        if date.fromisoformat(key) <= gone:
            del missing[key]

    (block,) = run(
        rows,
        {usd: found},
        on=END.isoformat(),
        periods=["1m"],
        rates={"USD": rates},
    )

    for figure in (
        block.portfolio.twr,
        block.portfolio.xirr,
        holding(block, usd).twr,
    ):
        assert isinstance(figure, Gap)
