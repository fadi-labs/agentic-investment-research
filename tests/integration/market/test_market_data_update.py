"""The market data update on a real PostgreSQL, with replayed and scripted answers
(spec 012, US4, US5 and US6).

Every instrument, ISIN, price and rate is made up. The clock is frozen, and nothing sleeps.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
)
from agentic_investment_research.application.market.market_status import (
    market_data_status,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Freshness,
    Reason,
)
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
    PostgresRequestBudget,
)
from agentic_investment_research.infrastructure.database.price_history import (
    PostgresPriceHistoryStore,
)
from agentic_investment_research.infrastructure.database.structure import (
    PostgresStructureStore,
)
from agentic_investment_research.interfaces import composition
from tests.integration.portfolio.test_import import use
from tests.integration.portfolio.test_instrument_store import add, instrument
from tests.integration.portfolio.test_ledger import (
    account,
    connected,
    holding,
    import_file,
    insert,
    snapshot,
)
from tests.support.market_data_contract import replay
from tests.support.market_data_fakes import ok, status
from tests.support.market_data_harness import (
    NOW,
    SYMBOLS,
    TWELVEDATA_US,
    World,
    answers_for_day,
    eod_body,
    good_answers,
    make_isin,
    td_body,
)

EODHD_LIMIT = "providers__eodhd__rate_limit"


@pytest.fixture
def base(
    root: Path,
    migrated: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> Settings:
    """The real default settings, in a temporary folder, with the test database."""
    monkeypatch.chdir(root)
    use(migrated, monkeypatch)
    composition.prepare_database(composition.load_settings())
    return composition.load_settings().settings


def isin_of(number: int) -> str:
    return make_isin(f"DK{number:09d}")


def hold(connection: Any, instruments: list[int]) -> None:
    """One snapshot that holds all of them, as only the latest of an account counts."""
    owner = insert(connection, "accounts", **account())
    file = insert(connection, "import_files", **import_file(owner, kind="holdings"))
    shot = insert(
        connection,
        "portfolio_snapshots",
        **snapshot(owner, file, as_of=date(2026, 12, 9)),
    )
    for row, found in enumerate(instruments, start=2):
        insert(connection, "snapshot_holdings", **holding(shot, row_number=row))
        add(
            connection,
            "instrument_links",
            snapshot_id=shot,
            row_number=row,
            instrument_id=found,
        )


def seed(
    db: DatabaseSettings, *, held: int = 0, benchmark: int = 0, watch: int = 0
) -> dict[str, list[int]]:
    """Copenhagen instruments in DKK: the first are held, then a benchmark, then watched.
    Returns the ids by group. An instrument is number n, whose ISIN is `isin_of(n)`."""
    ids: dict[str, list[int]] = {"holding": [], "benchmark": [], "watchlist": []}
    number = 0
    with connected(db) as connection:
        for group, count in (
            ("holding", held),
            ("benchmark", benchmark),
            ("watchlist", watch),
        ):
            for _ in range(count):
                number += 1
                found = int(
                    add(
                        connection,
                        "instruments",
                        **instrument(
                            isin=isin_of(number),
                            name=f"Synthetic Company {number}",
                            on_watchlist=group == "watchlist",
                        ),
                    )
                )
                if group == "holding":
                    pass
                elif group == "benchmark":
                    add(connection, "benchmarks", market="XCSE", instrument_id=found)
                ids[group].append(found)
        hold(connection, ids["holding"])
    return ids


def symbols_for(count: int) -> dict[str, Any]:
    """Overrides that give the Copenhagen instruments 1..count an EODHD symbol."""
    return {
        "instrument_overrides__instruments": [
            {"match": {"isin": isin_of(n)}, "symbols": {"eodhd": f"S{n}.CO"}}
            for n in range(1, count + 1)
        ]
    }


# The weekday of the reference series that had no session: the recordings of the window
# ask from the 260th session back with it closed (spec 013)
NO_SESSION = date(2026, 4, 2)


def world(base: Settings, db: DatabaseSettings, **kwargs: Any) -> World:
    kwargs.setdefault(
        "holidays", {market: [NO_SESSION] for market in ("XCSE", "XNYS", "XNAS")}
    )
    return World(
        base,
        store=PostgresMarketDataStore(db),
        budget=PostgresRequestBudget(db),
        history_store=PostgresPriceHistoryStore(db),
        structure_store=PostgresStructureStore(db),
        **kwargs,
    )


def at(w: World, moment: datetime) -> None:
    w.clock.set(moment)


def eodhd_paths(w: World) -> list[str]:
    return [r.path for r in w.requests("eodhd")]


def stored_prices(db: DatabaseSettings) -> list[tuple[Any, ...]]:
    with connected(db) as connection:
        return connection.execute(
            "select instrument_id, as_of, close, source from price_points "
            "order by instrument_id, as_of, retrieved_at"
        ).fetchall()


def stored_rates(db: DatabaseSettings) -> int:
    with connected(db) as connection:
        row = connection.execute("select count(*) from fx_rates").fetchone()
    assert row is not None
    return int(row[0])


# US4: free rate limits, across commands (T021)


def test_a_small_daily_limit_fetches_holdings_then_benchmarks_then_the_watchlist(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS1: 2 held, 1 benchmark and 2 watched instruments, 3 requests a day
    ids = seed(settings, held=2, benchmark=1, watch=2)
    w = world(
        base, settings, **symbols_for(5), **{EODHD_LIMIT: {"requests": 3, "per": "day"}}
    )

    summary = w.run()

    assert eodhd_paths(w) == ["/eod/S1.CO", "/eod/S2.CO", "/eod/S3.CO"]
    found = summary.sources["eodhd"]
    assert (found.fetched, found.not_fetched) == (3, {Reason.RATE_LIMIT: 2})
    for watched in ids["watchlist"]:
        attempt = w.store.attempts()[(f"instrument:{watched}", "eodhd")]
        assert (attempt.state, attempt.reason) == (
            FetchState.NOT_FETCHED,
            Reason.RATE_LIMIT,
        )
    assert {row[0] for row in stored_prices(settings)} == {
        *ids["holding"],
        *ids["benchmark"],
    }


def test_a_second_run_the_same_day_sends_nothing_to_that_provider(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS2, and across commands: a new World shares only the database
    seed(settings, held=2, benchmark=1, watch=2)
    options = {**symbols_for(5), EODHD_LIMIT: {"requests": 3, "per": "day"}}
    world(base, settings, **options).run()
    second = world(base, settings, **options)

    summary = second.run()

    assert eodhd_paths(second) == []
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 2}


def test_the_next_utc_day_has_a_new_budget(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS3
    seed(settings, held=2, benchmark=1, watch=2)
    options = {**symbols_for(5), EODHD_LIMIT: {"requests": 3, "per": "day"}}
    world(base, settings, **options).run()
    nextday = world(base, settings, now=NOW + timedelta(days=1), **options)

    nextday.run()

    assert len(eodhd_paths(nextday)) == 3


def test_the_watchlist_rotates_over_days(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS4: one request a day, three watched instruments, oldest or missing first
    seed(settings, watch=3)
    options = {**symbols_for(3), EODHD_LIMIT: {"requests": 1, "per": "day"}}
    sent = []
    for day in range(3):
        w = world(base, settings, now=NOW + timedelta(days=day), **options)
        w.run()
        sent += eodhd_paths(w)

    assert sent == ["/eod/S1.CO", "/eod/S2.CO", "/eod/S3.CO"]
    assert len({row[0] for row in stored_prices(settings)}) == 3


def test_a_minute_limit_waits_for_the_next_window_and_never_sends_more_than_it_allows(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS5: 12 requests are needed, 10 are allowed in a minute
    seed(settings, watch=12)
    start = NOW.replace(second=5)
    w = world(
        base,
        settings,
        now=start,
        **symbols_for(12),
        **{EODHD_LIMIT: {"requests": 10, "per": "minute"}},
    )

    summary = w.run()

    assert len(eodhd_paths(w)) == 12
    assert summary.sources["eodhd"].fetched == 12
    assert w.sleeper.waits == [55]  # to the start of the next minute
    assert w.waited == [("eodhd", 55)]
    with connected(settings) as connection:
        rows = connection.execute(
            "select requests from request_windows where provider = 'eodhd' "
            "order by window_start"
        ).fetchall()
    assert [r[0] for r in rows] == [10, 2]


def test_a_429_in_the_middle_ends_that_providers_requests_for_the_update(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US6-AS3
    seed(settings, held=3)

    def answers(request: ProviderRequest) -> Response:
        if request.path == "/eod/S2.CO":
            return status(429)
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(3))

    summary = w.run()

    assert eodhd_paths(w) == ["/eod/S1.CO", "/eod/S2.CO"]
    assert summary.sources["eodhd"].fetched == 1
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 2}
    # The window is used up for later commands too
    later = world(base, settings, **symbols_for(3))
    later.run()
    assert eodhd_paths(later) == []


def test_a_timeout_and_its_retries_count_against_the_limit(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US4-AS6: 1 attempt and 3 retries
    seed(settings, held=1)

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            raise TransportTimeout
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(1))

    w.run()

    assert len(eodhd_paths(w)) == 4
    with connected(settings) as connection:
        row = connection.execute(
            "select sum(requests) from request_windows where provider = 'eodhd'"
        ).fetchone()
    assert row is not None
    assert row[0] == 4


# US5: do not fetch what is already known (T022)

FRIDAY = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)  # the fake XCSE closes at 16:00 UTC
# After the closes of Friday, the providers give Friday's session (a provider that is
# late gives Thursday's, and the price stays due: REQ-019)
FRIDAY_ANSWERS = answers_for_day("2026-12-11")


def one_held(
    base: Settings, db: DatabaseSettings, moment: datetime, **more: Any
) -> World:
    return world(base, db, now=moment, **symbols_for(1), **more)


def test_a_price_retrieved_after_todays_close_is_not_fetched_again_within_the_ttl(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS1
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=17), answers=FRIDAY_ANSWERS).run()
    again = one_held(base, settings, FRIDAY.replace(hour=19))

    summary = again.run()

    assert again.requests("eodhd") == []
    assert summary.sources["eodhd"].unchanged == 1


def test_a_close_since_the_retrieval_makes_a_new_fetch_due(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS2: retrieved before the close, and 5 hours later the close has passed
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=12)).run()
    again = one_held(base, settings, FRIDAY.replace(hour=17))

    again.run()

    assert eodhd_paths(again) == ["/eod/S1.CO"]


def test_a_price_older_than_the_ttl_is_fetched_again(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS3: 13 hours with a TTL of 12, and no close in between
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=17)).run()
    again = one_held(base, settings, FRIDAY.replace(hour=17) + timedelta(hours=13))

    again.run()

    assert eodhd_paths(again) == ["/eod/S1.CO"]


def test_the_same_answer_is_not_stored_again_and_the_retrieval_time_moves(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS4
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=12)).run()
    again = one_held(base, settings, FRIDAY.replace(hour=17))

    summary = again.run()

    assert summary.sources["eodhd"].unchanged == 1
    assert len(stored_prices(settings)) == 1
    attempt = again.store.attempts()[("instrument:1", "eodhd")]
    assert (attempt.state, attempt.retrieved_at) == (
        FetchState.UNCHANGED,
        FRIDAY.replace(hour=17),
    )


def test_a_corrected_close_is_stored_beside_the_old_one(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS5, and ADR-0013: what was known at each time stays visible
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=12)).run()

    def corrected(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return ok(eod_body("161.00"))
        return good_answers(request)

    again = one_held(base, settings, FRIDAY.replace(hour=17), answers=corrected)
    again.run()

    assert [(r[2], r[3]) for r in stored_prices(settings)] == [
        (Decimal("160.10"), "eodhd"),
        (Decimal("161.00"), "eodhd"),
    ]
    store = PostgresMarketDataStore(settings)
    current = store.current_prices({1: "eodhd"})[1]
    assert current.close == Decimal("161.00")


def test_a_second_update_with_nothing_new_stores_nothing_and_sends_nothing(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS6 and SC-005
    seed(settings, held=2, benchmark=1)
    options = symbols_for(3)
    world(
        base, settings, now=FRIDAY.replace(hour=17), answers=FRIDAY_ANSWERS, **options
    ).run()
    before = (stored_prices(settings), stored_rates(settings))
    again = world(base, settings, now=FRIDAY.replace(hour=18), **options)

    again.run()

    assert again.requests() == []
    assert (stored_prices(settings), stored_rates(settings)) == before


def test_a_weekend_run_sends_nothing_within_the_ttl(
    base: Settings, settings: DatabaseSettings
) -> None:
    seed(settings, held=1)
    one_held(base, settings, FRIDAY.replace(hour=17), answers=FRIDAY_ANSWERS).run()
    saturday = one_held(base, settings, FRIDAY.replace(hour=17) + timedelta(hours=11))

    saturday.run()

    assert saturday.requests() == []


def test_a_holdings_snapshot_used_as_a_price_is_stored_once(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US5-AS7
    seed(settings, held=1)
    options = {
        **symbols_for(1),
        "providers__prices__routing": {
            "XCSE": [HOLDINGS_EXPORT],
            "fallback": [HOLDINGS_EXPORT],
        },
    }
    world(base, settings, now=FRIDAY.replace(hour=12), **options).run()
    again = world(base, settings, now=FRIDAY.replace(hour=13), **options)

    summary = again.run()

    assert [(r[1], r[3]) for r in stored_prices(settings)] == [
        (date(2026, 12, 9), HOLDINGS_EXPORT)
    ]
    assert summary.sources[HOLDINGS_EXPORT].unchanged == 1
    assert [r for r in again.requests() if r.provider != "frankfurter"] == []


# US6: fail visibly, never invent (T023)

FAILURES = {
    "twelvedata": [
        ("price-timeout", Reason.TIMEOUT, FetchState.FAILED),
        ("price-malformed", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-empty", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-future", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-other-currency", Reason.CURRENCY_MISMATCH, FetchState.FAILED),
        ("price-429", Reason.RATE_LIMIT, FetchState.NOT_FETCHED),
        ("price-401", Reason.UNAUTHORISED, FetchState.FAILED),
        ("price-404", Reason.NOT_FOUND, FetchState.FAILED),
    ],
    "eodhd": [
        ("price-timeout", Reason.TIMEOUT, FetchState.FAILED),
        ("price-malformed", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-empty", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-future", Reason.INVALID_RESPONSE, FetchState.FAILED),
        ("price-429", Reason.RATE_LIMIT, FetchState.NOT_FETCHED),
        ("price-401", Reason.UNAUTHORISED, FetchState.FAILED),
        ("price-404", Reason.NOT_FOUND, FetchState.FAILED),
    ],
}
CASES = [
    (provider, scenario, reason, state)
    for provider, cases in FAILURES.items()
    for scenario, reason, state in cases
]


def recorded(provider: str, scenario: str) -> Any:
    """Answers the failing provider from its recording and everything else healthily."""
    transport = replay(provider, scenario)

    def answers(request: ProviderRequest) -> Response:
        if request.provider != provider:
            return good_answers(request)
        return transport.send(request)

    return answers


@pytest.mark.parametrize(("provider", "scenario", "reason", "state"), CASES)
def test_each_failure_recording_leaves_its_state_and_no_value_and_the_rest_goes_on(
    base: Settings,
    settings: DatabaseSettings,
    provider: str,
    scenario: str,
    reason: Reason,
    state: FetchState,
) -> None:
    # One target of each provider: the recordings are of SYNT on XNAS and SYN.CO on XCSE
    with connected(settings) as connection:
        found_ids = []
        for isin, mic, currency, name in [
            ("DK0000000019", "XCSE", "DKK", "Synthetic Bank A/S"),
            ("US0000000010", "XNAS", "USD", "Synthetic Tech Inc"),
        ]:
            found = int(
                add(
                    connection,
                    "instruments",
                    **instrument(isin=isin, mic=mic, currency=currency, name=name),
                )
            )
            found_ids.append(found)
        hold(connection, found_ids)
    # SYNT is on a US market, so it is routed to Twelve Data here, which keeps the
    # recordings of both adapters in use
    w = world(
        base,
        settings,
        answers=recorded(provider, scenario),
        **SYMBOL_OVERRIDES,
        **TWELVEDATA_US,
    )

    summary = w.run()

    failing, healthy = (
        (1, 2) if provider == "eodhd" else (2, 1)
    )  # the instruments of the failing provider and of the other
    attempt = w.store.attempts()[(f"instrument:{failing}", provider)]
    assert (attempt.state, attempt.reason) == (state, reason)
    stored = {row[0] for row in stored_prices(settings)}
    assert failing not in stored
    assert healthy in stored
    assert summary.sources["frankfurter"].fetched == 2


SYMBOL_OVERRIDES = {"instrument_overrides__instruments": SYMBOLS["instruments"]}


def test_a_stale_value_keeps_its_date_and_shows_the_failed_attempt(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US3-AS5 through the real status, over days
    with connected(settings) as connection:
        hold(connection, [int(add(connection, "instruments", **instrument()))])
    first = world(base, settings, now=FRIDAY.replace(hour=12), **SYMBOL_OVERRIDES)
    first.run()
    later_time = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

    def times_out(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            raise TransportTimeout
        return good_answers(request)

    later = world(base, settings, now=later_time, answers=times_out, **SYMBOL_OVERRIDES)

    summary = later.run()

    assert summary.sources["eodhd"].failed == 1
    shown = market_data_status(
        store=later.store,
        calendars=later.calendars,
        clock=later.clock,
        config=later.config,
    )
    (row,) = shown.prices
    assert (row.as_of, row.freshness) == (date(2026, 12, 10), Freshness.STALE)
    assert (row.attempt_state, row.attempt_reason) == (
        FetchState.FAILED,
        Reason.TIMEOUT,
    )
    assert [r[1] for r in stored_prices(settings)] == [date(2026, 12, 10)]


def test_a_failed_fx_rate_leaves_no_rate_and_the_prices_are_still_fetched(
    base: Settings, settings: DatabaseSettings
) -> None:
    # US6-AS7
    seed(settings, held=1)
    transport = replay("frankfurter", "timeout")

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "frankfurter":
            if request.parameters["base"] == "USD":
                return transport.send(request)
            return good_answers(request)
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(1))

    summary = w.run()

    assert (
        summary.sources["frankfurter"].failed,
        summary.sources["frankfurter"].fetched,
    ) == (1, 1)
    assert stored_rates(settings) == 1
    assert summary.sources["eodhd"].fetched == 1
    attempt = w.store.attempts()[("fx:USD/DKK", "frankfurter")]
    assert (attempt.state, attempt.reason) == (FetchState.FAILED, Reason.TIMEOUT)


def test_an_unrelated_failure_never_stores_anything_for_a_target(
    base: Settings, settings: DatabaseSettings
) -> None:
    seed(settings, held=2)

    def answers(request: ProviderRequest) -> Response:
        if request.path == "/eod/S1.CO":
            return ok(td_body())  # the wrong shape for EODHD
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(2))

    w.run()

    assert [r[0] for r in stored_prices(settings)] == [2]


# `import --retry-failed` (REQ-016d, REQ-016e, US10-AS9)


def waiting_failures(
    base: Settings, db: DatabaseSettings, **more: Any
) -> tuple[list[int], dict[str, Any]]:
    """Three held Copenhagen instruments, first run 2 hours before NOW: the first has no
    symbol and its search finds nothing, the second's price is not found, and the third's
    price is retrieved. Returns the ids and the options of the later runs."""
    ids = seed(db, held=3)["holding"]

    def answers(request: ProviderRequest) -> Response:
        if request.path.startswith("/search/"):
            return ok("[]")
        if request.path == "/eod/S2.CO":
            return status(404)
        return good_answers(request)

    options: dict[str, Any] = {
        "instrument_overrides__instruments": symbols_for(3)[
            "instrument_overrides__instruments"
        ][1:],
        "answers": answers,
        **more,
    }
    world(base, db, now=NOW - timedelta(hours=2), **options).run()
    return ids, options


def test_retry_failed_sends_the_failed_search_and_price_but_not_a_fresh_price(
    base: Settings, settings: DatabaseSettings
) -> None:
    ids, options = waiting_failures(base, settings)
    first, second = ids[0], ids[1]
    before = stored_prices(settings)

    plain = world(base, settings, now=NOW - timedelta(hours=1), **options)
    plain.run()
    assert plain.requests("eodhd") == []  # both wait, and the price is within the TTL

    retry = world(base, settings, **options)
    retry.run(retry_failed=True)

    assert eodhd_paths(retry) == [f"/search/{isin_of(1)}", "/eod/S2.CO"]
    attempts = retry.store.attempts()
    for found, reason in ((first, Reason.SYMBOL_NOT_FOUND), (second, Reason.NOT_FOUND)):
        attempt = attempts[(f"instrument:{found}", "eodhd")]
        assert (attempt.state, attempt.reason) == (FetchState.FAILED, reason)
        assert attempt.attempted_at == NOW  # the new attempt replaces the old one
    assert stored_prices(settings) == before  # nothing stored that was not fetched

    # The next import without the option waits again, from the new attempts
    later = world(base, settings, now=NOW + timedelta(days=3), **options)
    later.run()
    assert f"/search/{isin_of(1)}" not in eodhd_paths(later)
    assert "/eod/S2.CO" not in eodhd_paths(later)


def test_retry_failed_keeps_the_rate_limit_and_the_priority_order(
    base: Settings, settings: DatabaseSettings
) -> None:
    ids, options = waiting_failures(
        base, settings, **{EODHD_LIMIT: {"requests": 5, "per": "day"}}
    )

    retry = world(base, settings, **options)
    summary = retry.run(retry_failed=True)

    # The first run used 4 of the 5 requests of the day, one of them for the split list
    # of the holding (spec 034): one is left, for the first target
    assert eodhd_paths(retry) == [f"/search/{isin_of(1)}"]
    # The price that was not found was not sent: it is counted as not fetched, and its
    # stored attempt, with its wait, stays (REQ-016d and REQ-016e)
    attempt = retry.store.attempts()[(f"instrument:{ids[1]}", "eodhd")]
    assert (attempt.state, attempt.reason) == (FetchState.FAILED, Reason.NOT_FOUND)
    assert attempt.attempted_at == NOW - timedelta(hours=2)
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}

    plain = world(base, settings, now=NOW + timedelta(days=1), **options)
    plain.run()
    assert "/eod/S2.CO" not in eodhd_paths(plain)  # still waiting
