"""One series per instrument, from stored closes, split lists and rates (spec 035,
US1-AS3 and AS8; REQ-001; research R3). Made-up prices, rates and splits."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    risk_series,
)
from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
)
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.risk import (
    RiskGap,
    RiskInput,
    RiskReason,
    RiskSeries,
    daily_returns,
    holding_risk,
    volatility,
)
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.ledger_helpers import A, B, entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.returns_app import CALENDARS, NOW, Reader, account, store_list

# Five weekdays from Monday 2026-12-07
DAYS = tuple(date(2026, 12, 7) + timedelta(days=n) for n in range(5))
BOUGHT = [
    entry(
        "buy",
        "2026-11-02",
        "b1",
        instrument=A,
        quantity="10",
        price="100 DKK",
        amount="-1000 DKK",
    )
]
# The same purchase, with the 2-for-1 split of the fourth date booked on its ex-date
SPLIT_BOOKED = [
    *BOUGHT,
    entry(
        "split",
        DAYS[3].isoformat(),
        "s1",
        instrument=A,
        quantity="10",
        price="1 DKK",
    ),
]


def config(
    *,
    window: int = 252,
    min_history: int = 4,
    routing: tuple[str, ...] = ("eodhd",),
    split_list_max_age: int = 1,
    max_age: int = 3,
) -> RiskConfig:
    return RiskConfig(
        valuation=ValuationConfig(
            base="DKK",
            currencies=("DKK", "USD", "EUR"),
            fx_source="frankfurter",
            fx_calendar="ECB",
            calendars={"XCSE": "XCSE", "XNAS": "XNAS", "XNYS": "XNYS"},
            routing={"fallback": routing},
            max_age=max_age,
            top_n=5,
            zone=ZoneInfo("Europe/Copenhagen"),
        ),
        window=window,
        min_history=min_history,
        split_list_max_age=split_list_max_age,
        unsignalled=frozenset({"massive"}),
    )


def closes(reader: Reader, instrument: Identity, values: tuple[str, ...]) -> None:
    for day, value in zip(DAYS, values, strict=True):
        reader.price(instrument, day.isoformat(), value)


def series_of(
    reader: Reader,
    history: FakePriceHistoryStore | None = None,
    *,
    instrument: Identity = A,
    market: FakeStore | None = None,
    calendars: FakeCalendars | None = None,
    entries: list | None = None,  # type: ignore[type-arg]
    **more: object,
) -> RiskSeries:
    found = risk_series(
        [account(BOUGHT if entries is None else entries)],
        [instrument],
        reader,
        history if history is not None else FakePriceHistoryStore(),
        market or FakeStore(),
        calendars or FakeCalendars(CALENDARS),
        config(**more),  # type: ignore[arg-type]
        FrozenClock(NOW),
    )
    return found[instrument]


def listed(
    reader: Reader, instrument: Identity = A, **more: object
) -> FakePriceHistoryStore:
    history = FakePriceHistoryStore()
    store_list(history, reader.ids[instrument], "eodhd", **more)  # type: ignore[arg-type]
    return history


def risk_of(series: RiskSeries, min_history: int = 4) -> str:
    """The holding's volatility as text, or why there is none."""
    found = holding_risk(
        RiskInput(
            on=DAYS[-1],
            window=252,
            min_history=min_history,
            series={series.instrument: series},
            weights={series.instrument: Decimal(1)},
            benchmarks={},
        ),
        series.instrument,
    )
    if isinstance(found.volatility, RiskGap):
        return found.volatility.reason.value
    return str(round_percent(found.volatility))


def test_a_constant_price_in_usd_moves_with_the_rate() -> None:
    # US1-AS3: the volatility is that of the rate, and above zero
    reader = Reader()
    closes(reader, B, ("100",) * 5)
    rates = {
        day: Decimal(rate)
        for day, rate in zip(DAYS, ("7", "7.7", "6.93", "7.623", "6.8607"), strict=True)
    }
    for day, rate in rates.items():
        reader.rate("USD", day.isoformat(), f"{rate:f}")

    found = series_of(reader, listed(reader, B), instrument=B)

    assert found.values == {day: Decimal("100") * rate for day, rate in rates.items()}
    assert risk_of(found) == "183.30"
    assert str(round_percent(volatility(daily_returns(rates)))) == "183.30"


def test_a_split_inside_the_window_with_no_change_in_value_is_no_return() -> None:
    # US1-AS8: 2-for-1 on the fourth date, the same value on both sides
    reader = Reader()
    closes(reader, A, ("100", "100", "100", "50", "50"))

    found = series_of(
        reader,
        listed(reader, A, events=[SplitEvent(DAYS[3], Decimal(2), Decimal(1))]),
        entries=SPLIT_BOOKED,
    )

    assert [found.values[day] for day in DAYS] == [Decimal(50)] * 5
    assert risk_of(found) == "0.00"


def test_without_a_stored_split_list_the_holding_is_pending() -> None:
    # US1-AS8
    reader = Reader()
    closes(reader, A, ("100", "100", "100", "50", "50"))

    found = series_of(reader, entries=SPLIT_BOOKED)

    assert found.gap is not None and found.gap.reason is RiskReason.SPLITS_PENDING


def test_a_session_without_a_close_is_incomplete_and_a_closed_day_is_not() -> None:
    reader = Reader()
    for day, value in zip(DAYS, ("100", "110", "99", "108.9", "98.01"), strict=True):
        if day != DAYS[2]:
            reader.price(A, day.isoformat(), value)

    found = series_of(reader, listed(reader))

    assert found.gap is not None
    assert found.gap.reason is RiskReason.HISTORY_INCOMPLETE
    assert found.gap.on == DAYS[2]

    # The same dates with that day a holiday of the exchange: no gap
    holiday = series_of(
        reader, listed(reader), calendars=FakeCalendars(CALENDARS, {"XCSE": [DAYS[2]]})
    )

    assert holiday.gap is None
    assert sorted(holiday.values) == [DAYS[0], DAYS[1], DAYS[3], DAYS[4]]


def test_a_date_without_a_fresh_rate_is_missing_and_a_later_rate_is_never_used() -> (
    None
):
    reader = Reader()
    closes(reader, B, ("100",) * 5)
    # The rate of the first date only arrives later: the leading date is dropped
    for day in DAYS[1:]:
        reader.rate("USD", day.isoformat(), "7")

    found = series_of(reader, listed(reader, B), instrument=B)

    assert sorted(found.values) == list(DAYS[1:])
    assert found.gap is None

    # A rate that is too old for the date it would convert
    stale = Reader()
    closes(stale, B, ("100",) * 5)
    for day in DAYS:
        stale.rate("USD", (day - timedelta(days=30)).isoformat(), "7")

    gone = series_of(stale, listed(stale, B), instrument=B)

    assert gone.gap is not None
    assert gone.gap.reason is RiskReason.FX_RATE_MISSING
    assert gone.gap.on == DAYS[0]


def test_a_market_without_fetched_prices_has_no_history() -> None:
    reader = Reader()
    reader.add(A)

    found = series_of(reader)

    assert found.gap is not None and found.gap.reason is RiskReason.INSUFFICIENT_HISTORY
    assert found.values == {}


def test_only_the_source_that_serves_the_instrument_counts() -> None:
    reader = Reader()
    closes(reader, A, ("100", "110", "99", "108.9", "98.01"))
    for day in DAYS:
        reader.price(A, day.isoformat(), "1", source="massive")

    found = series_of(reader, listed(reader), routing=("eodhd", "massive"))

    assert [str(found.values[day]) for day in DAYS] == [
        "100",
        "110",
        "99",
        "108.9",
        "98.01",
    ]


def test_the_newest_close_older_than_the_freshness_limit_is_stale() -> None:
    reader = Reader()
    for day, value in zip(DAYS[:2], ("100", "110"), strict=True):
        reader.price(A, day.isoformat(), value)

    found = series_of(reader, listed(reader), max_age=1)

    assert found.stale
    assert not series_of(reader, listed(reader), max_age=3).stale


def test_a_gap_older_than_the_window_does_not_matter() -> None:
    reader = Reader()
    # The second date has no close; the window of two returns starts later
    for day, value in zip(DAYS, ("100", "110", "99", "108.9", "98.01"), strict=True):
        if day != DAYS[1]:
            reader.price(A, day.isoformat(), value)

    found = series_of(reader, listed(reader), window=2)

    assert found.gap is None
    assert sorted(found.values) == [DAYS[2], DAYS[3], DAYS[4]]


def test_the_series_is_repeatable() -> None:
    reader = Reader()
    closes(reader, A, ("100", "110", "99", "108.9", "98.01"))

    assert series_of(reader, listed(reader)) == series_of(reader, listed(reader))


def test_an_instrument_that_is_not_stored_has_no_series() -> None:
    reader = Reader()
    other = Identity(isin=A.isin, mic="XNYS", currency="USD")

    found = series_of(reader, instrument=other)

    assert found.gap is not None and found.gap.reason is RiskReason.INSUFFICIENT_HISTORY


def test_a_source_that_was_asked_for_its_list_and_did_not_answer_is_pending() -> None:
    from agentic_investment_research.application.market.market_data import FetchAttempt
    from agentic_investment_research.domain.market.market_data import FetchState, Reason

    reader = Reader()
    closes(reader, A, ("100", "110", "99", "108.9", "98.01"))
    market = FakeStore()
    market.save_attempt(
        FetchAttempt(
            f"splits:{reader.ids[A]}",
            "eodhd",
            datetime(2026, 12, 10, tzinfo=UTC),
            FetchState.FAILED,
            Reason.TIMEOUT,
        )
    )

    found = series_of(reader, listed(reader), market=market)

    assert found.gap is not None and found.gap.reason is RiskReason.SPLITS_PENDING


def test_the_series_ends_at_the_window_so_no_older_gap_is_bridged() -> None:
    reader = Reader()
    # An older date without a session close: it is outside the window of two returns
    for day, value in zip(DAYS, ("100", "110", "99", "108.9", "98.01"), strict=True):
        if day != DAYS[1]:
            reader.price(A, day.isoformat(), value)

    found = series_of(reader, listed(reader), window=2)

    assert sorted(found.values) == [DAYS[2], DAYS[3], DAYS[4]]


def test_an_older_date_without_a_rate_is_not_read() -> None:
    reader = Reader()
    closes(reader, B, ("100",) * 5)
    # A rate on the first date only and from the third on; the second has none that is
    # fresh enough
    for day in (DAYS[0] - timedelta(days=30), DAYS[0], *DAYS[2:]):
        reader.rate("USD", day.isoformat(), "7")

    found = series_of(reader, listed(reader, B), instrument=B, window=2, max_age=0)

    assert found.gap is None
    assert sorted(found.values) == list(DAYS[2:])
