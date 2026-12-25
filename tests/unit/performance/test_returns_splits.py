"""Which dates are on another share basis than the quantity (spec 034, research R5,
REQ-006). Made-up splits."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from agentic_investment_research.application.market.market_data import FetchAttempt
from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.application.performance.valuation import SnapshotPrice
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.returns import splits_pending
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import A, D, entry
from tests.support.market_data_fakes import FakePriceHistoryStore, FakeStore
from tests.support.returns_app import NOW, Reader, moment, status, store_list
from tests.support.returns_helpers import holding, shown

EX = date(2026, 6, 10)
SPLIT = SplitEvent(EX, Decimal(2), Decimal(1))
HELD = ((date(2026, 1, 5), Decimal(10)),)


def day(offset: int) -> date:
    return EX + timedelta(days=offset)


def booked(offset: int):  # type: ignore[no-untyped-def]
    """The quantity timeline and share changes of a split booked at `offset` days."""
    return (*HELD, (day(offset), Decimal(20))), (day(offset),)


def pending(timeline, changes) -> list[int]:  # type: ignore[no-untyped-def]
    return [
        offset
        for offset in range(-12, 13)
        if splits_pending((SPLIT,), changes, timeline, day(offset))
    ]


def test_booked_on_the_ex_date_nothing_is_pending() -> None:
    assert pending(*booked(0)) == []


def test_booked_early_the_days_up_to_the_ex_date_are_pending() -> None:
    assert pending(*booked(-3)) == [-3, -2, -1]


def test_booked_late_the_days_from_the_ex_date_are_pending() -> None:
    assert pending(*booked(3)) == [0, 1, 2]


@pytest.mark.parametrize("offset", [8, -8])
def test_a_change_more_than_seven_days_away_is_not_the_split(offset: int) -> None:
    assert pending(*booked(offset)) == list(range(0, 13))


def test_not_booked_every_day_from_the_ex_date_while_held_is_pending() -> None:
    sold = (*HELD, (day(5), Decimal(0)), (day(9), Decimal(3)))

    assert pending(HELD, ()) == list(range(0, 13))
    assert pending(sold, ()) == [0, 1, 2, 3, 4]


def test_shares_bought_after_the_ex_date_are_on_the_new_basis() -> None:
    assert pending(((day(1), Decimal(10)),), ()) == []


# In the use case: the lists come from the stored histories (REQ-006, spec edge case)

LISTED = date(2026, 11, 20)


def _listed(history: FakePriceHistoryStore, number: int) -> None:
    store_list(history, number, events=[SplitEvent(LISTED, Decimal(2), Decimal(1))])


def _split_case(booked: str | None):  # type: ignore[no-untyped-def]
    rows = [
        entry(
            "buy",
            "2026-05-01",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            amount="-1000 DKK",
        )
    ]
    if booked:
        rows.append(
            entry("split", booked, "s1", instrument=A, quantity="10", price="1 DKK")
        )
    prices = Reader()
    number = prices.add(A)
    prices.price(A, "2026-11-11", "100")
    prices.price(A, "2026-11-19", "100")
    prices.price(A, LISTED.isoformat(), "50")
    prices.price(A, "2026-12-11", "55")
    history = FakePriceHistoryStore()
    _listed(history, number)
    return rows, prices, history


def test_a_split_booked_on_its_ex_date_is_a_plain_price_move() -> None:
    rows, prices, history = _split_case(LISTED.isoformat())

    found = status(rows, prices, history=history)

    assert shown(holding(found.blocks[0], A).twr) == "10.00"


def test_a_split_that_is_not_booked_is_pending() -> None:
    rows, prices, history = _split_case(None)

    found = status(rows, prices, history=history)

    assert shown(holding(found.blocks[0], A).twr) == "splits_pending"
    assert shown(found.blocks[0].portfolio.twr) == "splits_pending"


def test_a_price_before_the_ex_date_never_values_a_date_after_it() -> None:
    # Booked on time, but no price on or after the ex-date: never the old basis
    rows, prices, history = _split_case(LISTED.isoformat())
    prices.points = [p for p in prices.points if p.as_of < LISTED]

    found = status(rows, prices, history=history)

    assert shown(holding(found.blocks[0], A).twr) == "price_missing"


def test_a_split_list_that_was_asked_for_and_not_answered_is_pending() -> None:
    rows, prices, history = _split_case(LISTED.isoformat())
    market = FakeStore()
    number = prices.ids[A]
    market.save_attempt(
        FetchAttempt(
            f"splits:{number}",
            "eodhd",
            NOW,
            FetchState.NOT_FETCHED,
            Reason.RATE_LIMIT,
        )
    )

    found = status(rows, prices, history=history, market=market)

    assert shown(holding(found.blocks[0], A).twr) == "splits_pending"


def _failed_list(source: str, number: int) -> FetchAttempt:
    return FetchAttempt(
        f"splits:{number}", source, NOW, FetchState.FAILED, Reason.TIMEOUT
    )


@pytest.mark.parametrize(
    ("failed", "expected"), [("eodhd", "10.00"), ("massive", "splits_pending")]
)
def test_only_the_source_that_serves_the_instrument_can_leave_a_split_list_awaited(
    failed: str, expected: str
) -> None:
    # eodhd is asked first, and massive serves: only massive's own list counts
    rows, prices, history = _split_case(LISTED.isoformat())
    prices.points = [replace(p, source="massive") for p in prices.points]
    market = FakeStore()
    market.save_attempt(_failed_list(failed, prices.ids[A]))

    found = status(
        rows,
        prices,
        history=history,
        market=market,
        routing=("eodhd", "massive"),
    )

    assert shown(holding(found.blocks[0], A).twr) == expected
    assert shown(found.blocks[0].portfolio.twr) == expected


# No stored split list (US4-AS8): the price alone cannot tell a split from a fall

BOUGHT = entry(
    "buy",
    "2026-05-01",
    "b1",
    instrument=A,
    quantity="10",
    price="100 DKK",
    amount="-1000 DKK",
)


def _halved(source: str = "eodhd") -> Reader:
    """100 at S and 50 at E: a 2-for-1 split that the broker has not booked."""
    prices = Reader()
    prices.price(A, "2026-11-11", "100", source=source)
    prices.price(A, "2026-12-11", "50", source=source)
    return prices


def _figures(found: ReturnsStatus) -> tuple[str, str]:
    (block,) = found.blocks
    return shown(holding(block, A).twr), shown(block.portfolio.twr)


def test_a_holding_with_no_stored_list_is_pending() -> None:
    found = status([BOUGHT], _halved(), unlisted=[A])

    assert _figures(found) == ("splits_pending", "splits_pending")


def test_a_stored_list_with_no_splits_gives_a_figure() -> None:
    found = status([BOUGHT], _halved())

    assert _figures(found) == ("-50.00", "-50.00")


def test_a_source_without_a_split_list_leaves_the_holding_pending() -> None:
    # A list of a source that serves it no longer does not count
    prices = _halved("twelvedata")
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[A], "eodhd")

    found = status(
        [BOUGHT], prices, history=history, routing=("twelvedata",), unlisted=[A]
    )

    assert _figures(found) == ("splits_pending", "splits_pending")


def test_prices_from_the_holdings_export_only_are_pending() -> None:
    prices = Reader()
    prices.add(A)
    prices.snapshots = [
        SnapshotPrice(A, Decimal(close), "DKK", on, moment(on))
        for on, close in ((date(2026, 11, 11), "100"), (date(2026, 12, 11), "50"))
    ]

    found = status([BOUGHT], prices)

    assert _figures(found) == ("splits_pending", "splits_pending")


def test_no_price_at_all_is_still_a_missing_price() -> None:
    prices = Reader()
    prices.add(A)

    found = status([BOUGHT], prices)

    assert _figures(found) == ("price_missing", "price_missing")


# A source that cannot signal a split: its list has an age (US4-AS9)

TODAY = NOW  # E is the date of the status run
YESTERDAY = NOW - timedelta(days=1)


def _with_list(source: str, checked: datetime) -> tuple[Reader, FakePriceHistoryStore]:
    prices = _halved(source)
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[A], source, checked=checked)
    return prices, history


@pytest.mark.parametrize(
    ("source", "checked", "max_age", "expected"),
    [
        ("massive", YESTERDAY, 1, "splits_pending"),
        ("massive", TODAY, 1, "-50.00"),  # fetched again: shown
        ("massive", YESTERDAY, 2, "-50.00"),
        ("massive", NOW - timedelta(days=2), 2, "splits_pending"),
        # A source that signals a split keeps its list
        ("eodhd", NOW - timedelta(days=90), 1, "-50.00"),
    ],
)
def test_an_old_list_of_a_source_that_cannot_signal_a_split_is_not_used(
    source: str, checked: datetime, max_age: int, expected: str
) -> None:
    prices, history = _with_list(source, checked)

    found = status(
        [BOUGHT], prices, history=history, routing=(source,), max_age=max_age
    )

    assert _figures(found) == (expected, expected)


@pytest.mark.parametrize(
    ("checked", "expected"),
    [("2026-12-02", "20.00"), ("2026-11-30", "splits_pending")],
)
def test_a_sold_holding_needs_a_list_up_to_its_last_day(
    checked: str, expected: str
) -> None:
    # Sold on 2026-12-02: 2026-12-01 is the last date it is valued
    sold = entry(
        "sell",
        "2026-12-02",
        "s1",
        instrument=A,
        quantity="-10",
        price="120 DKK",
        amount="1200 DKK",
    )
    prices = Reader()
    prices.price(A, "2026-11-11", "100", source="massive")
    prices.price(A, "2026-12-01", "110", source="massive")
    history = FakePriceHistoryStore()
    fetched = datetime.fromisoformat(f"{checked}T12:00:00+00:00")
    store_list(history, prices.ids[A], "massive", checked=fetched)

    found = status([BOUGHT, sold], prices, history=history, routing=("massive",))

    (block,) = found.blocks  # a sold holding has no line of its own
    assert shown(block.portfolio.twr) == expected


# The age is counted from the newest price used, not from today (US4-AS9)

SUNDAY = datetime(2026, 12, 13, 12, tzinfo=UTC)
SATURDAY_NIGHT = datetime(2026, 12, 5, 20, tzinfo=UTC)


@pytest.mark.parametrize(
    ("checked", "expected"), [(TODAY, "-50.00"), (YESTERDAY, "splits_pending")]
)
def test_a_weekend_without_an_import_hides_no_figure(
    checked: datetime, expected: str
) -> None:
    # The newest price is Friday 2026-12-11; `status` runs on Sunday
    prices = Reader()
    prices.price(A, "2026-11-13", "100", source="massive")
    prices.price(A, "2026-12-11", "50", source="massive")
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[A], "massive", checked=checked)

    found = status([BOUGHT], prices, history=history, routing=("massive",), now=SUNDAY)

    assert _figures(found) == (expected, expected)


@pytest.mark.parametrize(
    ("checked", "expected"),
    [("2026-11-30", "20.00"), ("2026-11-29", "splits_pending")],
)
def test_a_sold_holdings_list_is_aged_from_its_newest_price(
    checked: str, expected: str
) -> None:
    # Sold on 2026-12-02. The newest price used is that of 2026-11-30
    sold = entry(
        "sell",
        "2026-12-02",
        "s1",
        instrument=A,
        quantity="-10",
        price="120 DKK",
        amount="1200 DKK",
    )
    prices = Reader()
    prices.price(A, "2026-11-11", "100", source="massive")
    prices.price(A, "2026-11-30", "110", source="massive")
    history = FakePriceHistoryStore()
    fetched = datetime.fromisoformat(f"{checked}T12:00:00+00:00")
    store_list(history, prices.ids[A], "massive", checked=fetched)

    found = status([BOUGHT, sold], prices, history=history, routing=("massive",))

    (block,) = found.blocks
    assert shown(block.portfolio.twr) == expected


# A share change in the ledger that no stored list has (REQ-006)

SPLIT_ROWS = [
    entry("split", "2026-12-11", "s1", instrument=A, quantity="10", price="1 DKK")
]
EVENT_ROWS = [
    entry("transfer_out", "2026-12-11", "e1", instrument=A, quantity="-10"),
    entry("transfer_in", "2026-12-11", "e2", instrument=A, quantity="20"),
]


def _unlisted(source: str) -> tuple[Reader, FakePriceHistoryStore]:
    """The newest close is that of the day before the change; the list lacks it."""
    prices = Reader()
    prices.price(A, "2026-11-11", "100", source=source)
    prices.price(A, "2026-12-10", "100", source=source)
    history = FakePriceHistoryStore()
    store_list(history, prices.ids[A], source)
    return prices, history


@pytest.mark.parametrize("change", [SPLIT_ROWS, EVENT_ROWS], ids=["split", "event"])
@pytest.mark.parametrize("source", ["eodhd", "massive"])
def test_a_booked_change_with_no_listed_split_waits_for_a_newer_price(
    source: str,
    change: list,  # type: ignore[type-arg]
) -> None:
    prices, history = _unlisted(source)
    rows = [BOUGHT, *change]

    found = status(rows, prices, history=history, routing=(source,))

    assert _figures(found) == ("splits_pending", "splits_pending")

    # A price of the booked date, on the new share basis
    prices.price(A, "2026-12-11", "50", source=source)
    found = status(rows, prices, history=history, routing=(source,))

    assert _figures(found) == ("0.00", "0.00")


def test_a_share_exchange_is_not_left_pending() -> None:
    # A merger into shares not held before: nothing was priced on another basis
    rows = [
        BOUGHT,
        entry("transfer_out", "2026-12-11", "e1", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-12-11", "e2", instrument=D, quantity="10"),
    ]
    prices = Reader()
    prices.price(A, "2026-11-11", "100")
    prices.price(D, "2026-12-10", "100")
    history = FakePriceHistoryStore()
    for instrument in (A, D):
        store_list(history, prices.ids[instrument])

    found = status(rows, prices, history=history)

    (block,) = found.blocks
    assert shown(block.portfolio.twr) == "0.00"


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (0, []),  # a price of the booked date is stored: cleared
        (-1, list(range(0, 13))),
    ],
)
def test_an_unlisted_change_is_pending_while_the_newest_price_is_older(
    offset: int, expected: list[int]
) -> None:
    timeline, changes = booked(0)

    assert [
        each
        for each in range(-12, 13)
        if splits_pending((), changes, timeline, day(each), newest=day(offset))
    ] == expected


# A change booked on a day with no close (Saturday 2026-12-05, a day without a price)


def _exchanged(on: str, into: Identity = A) -> list:  # type: ignore[type-arg]
    """10 A out and 10 `into` in, as a corporate event that no list has."""
    return [
        entry("transfer_out", on, "e1", instrument=A, quantity="-10"),
        entry("transfer_in", on, "e2", instrument=into, quantity="10"),
    ]


def _bought(on: str, instrument: Identity) -> LedgerEntry:
    return entry(
        "buy",
        on,
        "b2",
        instrument=instrument,
        quantity="5",
        price="100 DKK",
        amount="-500 DKK",
    )


def _flat(*days: str) -> tuple[Reader, FakePriceHistoryStore]:
    """A and D at 100 on each day, with a stored list that has no split."""
    prices = Reader()
    history = FakePriceHistoryStore()
    for instrument in (A, D):
        for on in days:
            prices.price(instrument, on, "100")
        store_list(history, prices.ids[instrument])
    return prices, history


@pytest.mark.parametrize(
    "rows",
    [
        # A buy on the Saturday of the change, and on the Monday after it
        [BOUGHT, *_exchanged("2026-12-05"), _bought("2026-12-05", A)],
        [BOUGHT, *_exchanged("2026-12-05"), _bought("2026-12-07", A)],
        # A flow in another instrument on that Saturday
        [BOUGHT, *_exchanged("2026-12-05"), _bought("2026-12-05", D)],
        # A merger into shares already held, on a Saturday
        [
            BOUGHT,
            _bought("2026-05-01", D),
            *_exchanged("2026-12-05", into=D),
            _bought("2026-12-07", D),
        ],
    ],
    ids=["saturday-buy", "monday-buy", "other-instrument", "merger"],
)
def test_a_change_on_a_day_with_no_close_clears_with_later_prices(
    rows: list,  # type: ignore[type-arg]
) -> None:
    prices, history = _flat("2026-11-11", "2026-12-04", "2026-12-10")

    found = status(rows, prices, history=history)

    (block,) = found.blocks
    assert shown(block.portfolio.twr) == "0.00"


def test_a_change_on_a_market_holiday_clears_with_later_prices() -> None:
    # Wednesday 2026-12-02 has no close
    rows = [BOUGHT, *_exchanged("2026-12-02"), _bought("2026-12-02", A)]
    prices, history = _flat("2026-11-11", "2026-12-01", "2026-12-03", "2026-12-10")

    found = status(rows, prices, history=history)

    assert _figures(found) == ("0.00", "0.00")


def test_a_change_on_a_saturday_waits_while_no_later_price_is_stored() -> None:
    rows = [BOUGHT, *_exchanged("2026-12-05"), _bought("2026-12-05", A)]
    prices, history = _flat("2026-11-11", "2026-12-04")

    found = status(rows, prices, history=history, now=SATURDAY_NIGHT)

    assert _figures(found) == ("splits_pending", "splits_pending")
