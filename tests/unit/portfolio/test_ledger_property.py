"""The rebuild over generated ledgers (spec 015, US5, NFR-031, SC-006).

Every ledger is made up from small pools of values, so that rows meet often: a sale of
more than was bought, a split of nothing, a redemption without its arrival, several rows
of one instrument on one date. Each property runs at least 200 examples.
"""

import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    CostAllocation,
    Figure,
    LedgerEntry,
    NotAppliedReason,
    Rebuild,
    Unavailable,
)
from tests.support.ledger_helpers import (
    BASE,
    allocations,
    build,
    exact_sum,
    ledgers,
    ledgers_with_entries,
)

EXAMPLES = 200  # not a setting: the least that SC-006 asks for
METHODS = st.sampled_from(["average", "fifo"])
DAYS = st.integers(0, 40).map(lambda n: BASE + timedelta(days=n))
_EXACT_RELATIVE = Decimal(10) ** -(CONTEXT.prec - 1)  # one unit in the last digit


def dates_of(entries: list[LedgerEntry]) -> list[date]:
    return sorted({e.row.trade_date for e in entries})


def open_quantity(result: Rebuild, instrument: Identity) -> Decimal:
    return exact_sum(
        [lot.remaining_quantity for lot in result.lots if lot.instrument == instrument]
    )


def same(a: Figure | None, b: Figure | None) -> bool:
    """Equal figures; two unavailable ones agree whatever their reasons."""
    if isinstance(a, Unavailable) and isinstance(b, Unavailable):
        return True
    return a == b


def total(figures: list[Figure]) -> Figure | None:
    """The sum of figures as the rebuild keeps it: unavailable if any is, and never
    across currencies. None for no figure."""
    found: Figure | None = None
    for figure in figures:
        if found is None:
            found = figure
        elif isinstance(found, Unavailable):
            continue
        elif isinstance(figure, Unavailable):
            found = figure
        elif found.currency != figure.currency and figure.value == 0:
            continue  # a zero has no currency of its own: nothing was held or taken
        elif found.currency != figure.currency and found.value == 0:
            found = figure
        elif found.currency != figure.currency:
            found = Unavailable(NotAppliedReason.MIXED_CURRENCY)
        else:
            found = Amount(exact_sum([found.value, figure.value]), found.currency)
    return found


# US5-AS1: positions are the open lots, and the cost adds up


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(), method=METHODS, extra=allocations())
def test_positions_equal_the_open_lots_on_every_date(
    entries: list[LedgerEntry], method: str, extra: list[CostAllocation]
) -> None:
    for day in dates_of(entries):
        result = build(entries, method, extra, until=day)

        for state in result.position_timeline:
            held = result.position_on(state, day)
            assert held is not None
            assert held.quantity >= 0
            assert held.quantity == open_quantity(result, state), (state, day)
        for lot in result.lots:
            assert lot.remaining_quantity >= 0


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(), extra=allocations())
def test_under_fifo_the_cost_is_the_remaining_cost_of_the_lots(
    entries: list[LedgerEntry], extra: list[CostAllocation]
) -> None:
    result = build(entries, "fifo", extra, until=BASE + timedelta(days=60))

    for instrument in result.position_timeline:
        state = result.position_on(instrument, result.until)
        assert state is not None
        if state.quantity == 0:
            continue
        lots = [
            lot
            for lot in result.lots
            if lot.instrument == instrument and lot.remaining_quantity > 0
        ]
        for name, found in (
            ("remaining_cost_trading", state.cost_trading),
            ("remaining_cost_settlement", state.cost_settlement),
        ):
            expected = total([getattr(lot, name) for lot in lots])
            assert same(found, expected), (instrument, name)


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(), extra=allocations())
def test_under_average_the_average_times_the_quantity_is_the_cost(
    entries: list[LedgerEntry], extra: list[CostAllocation]
) -> None:
    result = build(entries, "average", extra, until=BASE + timedelta(days=60))

    for instrument in result.position_timeline:
        state = result.position_on(instrument, result.until)
        assert state is not None
        if state.quantity == 0 or not isinstance(state.cost_trading, Amount):
            continue
        cost = state.cost_trading.value
        average = CONTEXT.divide(cost, state.quantity)
        rebuilt = CONTEXT.multiply(average, state.quantity)
        assert abs(rebuilt - cost) <= abs(cost) * _EXACT_RELATIVE, instrument


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(simple=True), method=METHODS)
def test_the_cost_held_plus_the_cost_that_left_is_the_cost_of_all_lots(
    entries: list[LedgerEntry], method: str
) -> None:
    result = build(entries, method)

    by_instrument: dict[Identity, list[Figure]] = defaultdict(list)
    for lot in result.lots:
        by_instrument[lot.instrument].append(lot.cost_trading)
    for instrument, costs in by_instrument.items():
        state = result.position_on(instrument, result.until)
        assert state is not None
        left = [r.cost_trading for r in result.realised if r.instrument == instrument]
        everything = total(costs)
        held_and_left = total([state.cost_trading, *left])
        assert same(everything, held_and_left), instrument


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(simple=True), method=METHODS)
def test_the_settlement_cost_held_plus_the_cost_that_left_is_the_cost_of_all_lots(
    entries: list[LedgerEntry], method: str
) -> None:
    result = build(entries, method)

    by_instrument: dict[Identity, list[Figure]] = defaultdict(list)
    for lot in result.lots:
        by_instrument[lot.instrument].append(lot.cost_settlement)
    for instrument, costs in by_instrument.items():
        state = result.position_on(instrument, result.until)
        assert state is not None
        left = [
            r.cost_settlement for r in result.realised if r.instrument == instrument
        ]
        assert same(total(costs), total([state.cost_settlement, *left])), instrument


# US5-AS2 and US5-AS3: the same ledger, the same result


@settings(max_examples=EXAMPLES, deadline=None)
@given(
    entries=ledgers(),
    method=METHODS,
    extra=allocations(),
    seed=st.integers(0, 10_000),
)
def test_any_order_of_the_rows_gives_the_same_result(
    entries: list[LedgerEntry], method: str, extra: list[CostAllocation], seed: int
) -> None:
    first = build(entries, method, extra)
    shuffled = list(entries)
    random.Random(seed).shuffle(shuffled)

    assert build(shuffled, method, extra) == first


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(), method=METHODS, extra=allocations(), until=DAYS)
def test_rebuilding_twice_gives_the_same_result_including_the_list_order(
    entries: list[LedgerEntry], method: str, extra: list[CostAllocation], until: date
) -> None:
    first = build(entries, method, extra, until=until)
    second = build(entries, method, extra, until=until)

    assert first == second
    assert first.not_applied == second.not_applied
    assert first.realised == second.realised


# US5-AS4: cash is the sum of what was applied to it


@settings(max_examples=EXAMPLES, deadline=None)
@given(entries=ledgers(), method=METHODS, extra=allocations(), until=DAYS)
def test_cash_in_each_currency_is_the_sum_of_the_rows_applied_to_it(
    entries: list[LedgerEntry], method: str, extra: list[CostAllocation], until: date
) -> None:
    result = build(entries, method, extra, until=until)

    applied = set(result.applied_to_cash)
    amounts: dict[str, list[Decimal]] = defaultdict(list)
    for each in entries:
        if each.row.dedup_key in applied:
            assert each.row.trade_date <= until
            amounts[each.row.amount.currency].append(each.row.amount.value)
    balances = {c.currency: c.balance for c in result.cash_on(until)}
    assert balances == {c: exact_sum(v) for c, v in amounts.items()}


@settings(max_examples=EXAMPLES, deadline=None)
@given(
    fraction=st.sampled_from(["0.1", "0.25", "0.333", "0.999"]),
    quantity=st.sampled_from(["100", "7", "12.5"]),
    price=st.sampled_from(["100", "33.33", "7.77"]),
    method=METHODS,
)
def test_a_redemption_with_an_entry_keeps_the_whole_cost_between_the_two_lines(
    fraction: str, quantity: str, price: str, method: str
) -> None:
    """US4-AS3 for any fraction: the original line's cost plus the redemption shares'
    cost is what the original line cost before the event."""
    from tests.support.ledger_helpers import E, R, day, entry

    rows = [
        entry(
            "buy",
            "2026-04-01",
            "p1",
            instrument=E,
            quantity=quantity,
            price=f"{price} DKK",
            fees="0 DKK",
            amount=f"-{Decimal(quantity) * Decimal(price)} DKK",
        ),  # fmt: skip
        entry(
            "transfer_out", "2026-04-20", "g1", instrument=E, quantity=f"-{quantity}"
        ),
        entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity=quantity),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity=quantity),
        entry(
            "transfer_out",
            "2026-04-21",
            "h1",
            instrument=R,
            quantity=f"-{quantity}",
            amount="1200 DKK",
        ),  # fmt: skip
        entry(
            "corporate_action",
            "2026-04-21",
            "h2",
            instrument=R,
            quantity=quantity,
            amount="1200 DKK",
        ),  # fmt: skip
    ]
    given_entry = CostAllocation(position=1, isin=R.isin, original_isin=E.isin, on=day("2026-04-20"), fraction=Decimal(fraction))  # fmt: skip
    before = Decimal(quantity) * Decimal(price)

    result = build(rows, method, [given_entry])

    after = result.position_on(E, day("2026-12-31"))
    assert after is not None
    assert isinstance(after.cost_trading, Amount)
    (realised,) = result.realised
    assert isinstance(realised.cost_trading, Amount)
    assert exact_sum([after.cost_trading.value, realised.cost_trading.value]) == before
    assert result.used_allocations == frozenset({1})
    assert result.not_applied == ()


# US5-AS1 and US5-AS4 on full ledgers: cost is neither made nor lost
#
# Per account and currency, the cost of the shares bought equals the cost held plus the
# cost that left: through sales and redemptions (`realised`), and through moves out,
# shortfalls and splits to 0 (`cost_left`). Only the affected currency of the affected
# book is skipped, when a figure in it is unavailable or an event could not carry its
# cost into it. The trading book is by the currency of the instrument, the settlement
# book by the currency of the amounts paid.

EVENT_GAPS = frozenset(
    {NotAppliedReason.ALLOCATION_MISSING, NotAppliedReason.ALLOCATION_INCOMPLETE}
)
BOOKS = ("trading", "settlement")


def paid_in(result: Rebuild, instrument: Identity) -> set[str]:
    """The settlement currencies of an instrument: those of the amounts of its lots."""
    return {lot.amount.currency for lot in result.lots if lot.instrument == instrument}


def currencies_of(book: str, result: Rebuild, instrument: Identity) -> set[str]:
    return {instrument.currency} if book == "trading" else paid_in(result, instrument)


def put(
    book: str,
    result: Rebuild,
    skipped: set[str],
    into: dict[str, list[Decimal]],
    figure: Figure,
    instrument: Identity,
) -> None:
    """Add a figure to a book, or skip its currency when the figure is unavailable."""
    if isinstance(figure, Unavailable):
        skipped |= currencies_of(book, result, instrument)
    else:
        into[figure.currency].append(figure.value)


def skipped_by_events(
    book: str,
    entries: list[LedgerEntry],
    extra: list[CostAllocation],
    result: Rebuild,
) -> set[str]:
    """The currencies of the lines of an event that could not carry its whole cost: its
    cost was shared with nothing to keep the rest (the carried cost is unavailable), or
    the incoming shares trade in another currency (the trading cost is not carried; the
    settlement cost is)."""
    reasons = EVENT_GAPS | (
        {NotAppliedReason.CURRENCY_CHANGED} if book == "trading" else set()
    )
    dates = {r.trade_date for r in result.not_applied if r.reason in reasons}
    lines = {
        e.instrument
        for e in entries
        if e.instrument is not None
        and e.row.trade_date in dates
        and e.row.amount.value == 0
        and e.row.type.value in ("transfer_in", "transfer_out", "corporate_action")
    }
    # The original line of shares that arrive alone is named by the entry only
    named = {a.original_isin for a in extra if a.on in dates}
    lines |= {lot.instrument for lot in result.lots if lot.instrument.isin in named}
    found: set[str] = set()
    for line in lines:
        found |= currencies_of(book, result, line)
    return found


def cost_books(
    entries: list[LedgerEntry], extra: list[CostAllocation], result: Rebuild
) -> dict[str, tuple[dict[str, Decimal], set[str]]]:
    """For each book (`trading`, `settlement`), the cost of the shares bought less the
    cost held and the cost that left, by currency, and the currencies skipped."""
    buys = {e.row.dedup_key for e in entries if e.row.type.value == "buy"}
    books: dict[str, tuple[dict[str, Decimal], set[str]]] = {}
    for book in BOOKS:
        bought: dict[str, list[Decimal]] = defaultdict(list)
        held: dict[str, list[Decimal]] = defaultdict(list)
        left: dict[str, list[Decimal]] = defaultdict(list)
        skipped: set[str] = set()

        for lot in result.lots:
            if lot.source in buys and lot.price is not None:
                cost = getattr(lot, f"cost_{book}")
                put(book, result, skipped, bought, cost, lot.instrument)
        for instrument in result.position_timeline:
            state = result.position_on(instrument, result.until)
            assert state is not None
            cost = getattr(state, f"cost_{book}")
            put(book, result, skipped, held, cost, instrument)
        for gone in (*result.realised, *result.cost_left):
            cost = getattr(gone, f"cost_{book}")
            put(book, result, skipped, left, cost, gone.instrument)
        skipped |= skipped_by_events(book, entries, extra, result)
        gaps: dict[str, Decimal] = {}
        for currency in set(bought) | set(held) | set(left):
            gaps[currency] = exact_sum(bought[currency]) - exact_sum(
                held[currency] + left[currency]
            )
        books[book] = (gaps, skipped)
    return books


@dataclass
class Checked:
    """What one ledger gave: the currencies compared exactly and skipped in each book,
    and whether the cost carried by an event was among what was compared."""

    compared: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    carried: dict[str, bool] = field(default_factory=dict)


def check_cost_conserved(
    entries: list[LedgerEntry], extra: list[CostAllocation], result: Rebuild
) -> Checked:
    """Assert exact equality in every currency that is not skipped."""
    checked = Checked()
    for book, (gaps, skipped) in cost_books(entries, extra, result).items():
        checked.compared[book] = checked.skipped[book] = 0
        for currency, gap in gaps.items():
            if currency in skipped:
                checked.skipped[book] += 1
                continue
            checked.compared[book] += 1
            assert gap == 0, (book, currency)
        # A lot an event gave (no price, from a purchase) with a cost, in a currency
        # that was compared
        checked.carried[book] = any(
            isinstance(cost, Amount)
            and cost.value != 0
            and (cost.currency if book == "trading" else lot.amount.currency) in gaps
            and (cost.currency if book == "trading" else lot.amount.currency)
            not in skipped
            for lot in result.lots
            if lot.price is None
            and lot.source
            in {
                e.row.dedup_key for e in entries if e.row.type.value == "buy"
            }  # fmt: skip
            for cost in [getattr(lot, f"cost_{book}")]
        )
    return checked


@settings(max_examples=EXAMPLES, deadline=None)
@given(found=ledgers_with_entries(), method=METHODS)
def test_cost_bought_is_cost_held_plus_cost_that_left(
    found: tuple[list[LedgerEntry], list[CostAllocation]], method: str
) -> None:
    entries, extra = found
    result = build(entries, method, extra, until=BASE + timedelta(days=60))

    check_cost_conserved(entries, extra, result)


# The exact check must not be skipped away. Over the generated ledgers, the cost that an
# event carried must be among what is compared exactly in at least this share of them.
# The derandomized run below measures 33 in 200 (16.5%) in the trading book and 36 in the
# settlement book. Before the generator drew events from what is held, it was under 1%.

CARRIED_SHARE_MINIMUM = Decimal("0.10")  # not a setting: the least the test accepts


def test_the_cost_carried_by_events_is_compared_exactly_in_enough_ledgers() -> None:
    seen = {
        "examples": 0,
        "with_cost": 0,
        "carried_trading": 0,
        "carried_settlement": 0,
    }

    @settings(
        max_examples=EXAMPLES,
        deadline=None,
        derandomize=True,
        suppress_health_check=list(HealthCheck),
    )
    @given(found=ledgers_with_entries(), method=METHODS)
    def run(found: tuple[list[LedgerEntry], list[CostAllocation]], method: str) -> None:
        entries, extra = found
        result = build(entries, method, extra, until=BASE + timedelta(days=60))
        checked = check_cost_conserved(entries, extra, result)
        seen["examples"] += 1
        seen["with_cost"] += any(checked.compared.values())
        seen["carried_trading"] += checked.carried["trading"]
        seen["carried_settlement"] += checked.carried["settlement"]

    run()

    print(f"exact check of an event's carried cost: {seen}")  # shown with `pytest -s`
    assert seen["with_cost"] > 0
    assert Decimal(seen["carried_trading"]) >= CARRIED_SHARE_MINIMUM * seen["examples"], seen  # fmt: skip
    assert Decimal(seen["carried_settlement"]) >= CARRIED_SHARE_MINIMUM * seen["examples"], seen  # fmt: skip
