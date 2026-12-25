"""What `status` shows of prices and FX rates, on fakes and a frozen clock (spec 012, US3).

Every instrument, price and rate is made up. Nothing is fetched.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import (
    FetchAttempt,
    value_freshness,
)
from agentic_investment_research.application.market.market_status import (
    market_data_status,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Freshness,
    FxRate,
    Group,
    PricePoint,
    Reason,
)
from tests.support.market_data_fakes import FakeCalendars
from tests.support.market_data_harness import (
    BANK,
    NOW,
    TECH,
    THEME,
    TWELVEDATA_US,
    UNROUTED,
    World,
    euronext,
    instrument,
    overrides,
)

Documented = dict[str, dict[str, Any]]


def point(
    base: Any, as_of: date, source: str = "eodhd", close: str = "160.10"
) -> PricePoint:
    return PricePoint(
        instrument_id=base.instrument_id,
        as_of=as_of,
        close=Decimal(close),
        volume=None,
        currency=base.currency,
        adjusted=False,
        source=source,
        retrieved_at=NOW,
        published_at=datetime(as_of.year, as_of.month, as_of.day, 16, tzinfo=UTC),
    )


def rate(base: str, as_of: date) -> FxRate:
    return FxRate(
        base=base,
        quote="DKK",
        as_of=as_of,
        rate=Decimal("6.8123"),
        source="frankfurter",
        retrieved_at=NOW,
        published_at=datetime(as_of.year, as_of.month, as_of.day, 15, tzinfo=UTC),
    )


def attempt(
    subject: str, source: str, state: FetchState, reason: Reason | None = None
) -> FetchAttempt:
    return FetchAttempt(
        subject=subject,
        source=source,
        attempted_at=NOW,
        state=state,
        reason=reason,
        retrieved_at=None,
        overrides_hash=None,
    )


def status(w: World) -> Any:
    return market_data_status(
        store=w.store, calendars=w.calendars, clock=w.clock, config=w.config
    )


def row(found: Any, instrument_id: int) -> Any:
    (one,) = [r for r in found.prices if r.instrument_id == instrument_id]
    return one


THURSDAY = date(2026, 12, 10)


def test_a_price_is_fresh_while_the_latest_closed_session_is_its_own(
    documented: Documented,
) -> None:
    # US3-AS1: Friday 12:00 UTC is before the Friday close
    w = World(documented, inputs=[BANK])
    w.store.prices.append(point(BANK, THURSDAY))

    found = status(w)

    one = row(found, 1)
    assert (one.as_of, one.source, one.freshness) == (
        THURSDAY,
        "eodhd",
        Freshness.FRESH,
    )
    assert found.max_age_days == 1


def test_nyse_arca_and_american_are_judged_on_the_nyse_calendar(
    documented: Documented,
) -> None:
    # US1-AS7: Friday 12:00 UTC is before the NYSE close, so Thursday's close is fresh,
    # and Tuesday's is stale after two closes
    arca = instrument(BANK, instrument_id=5, mic="ARCX", currency="USD")
    american = instrument(BANK, instrument_id=6, mic="XASE", currency="USD")
    w = World(documented, inputs=[arca, american])
    w.store.prices.append(point(arca, THURSDAY))
    w.store.prices.append(point(american, date(2026, 12, 8)))

    found = status(w)

    assert row(found, 5).freshness is Freshness.FRESH
    assert row(found, 6).freshness is Freshness.STALE


def test_a_price_is_stale_after_two_closes(documented: Documented) -> None:
    # US3-AS2: Friday and Monday have closed
    w = World(documented, inputs=[BANK], now=datetime(2026, 12, 14, 19, 0, tzinfo=UTC))
    w.store.prices.append(point(BANK, THURSDAY))

    assert row(status(w), 1).freshness is Freshness.STALE


def test_holidays_do_not_count(documented: Documented) -> None:
    # US3-AS3: 24, 25 (and 26, a Saturday) are not sessions on the fake XCSE calendar
    w = World(documented, inputs=[BANK], now=datetime(2026, 12, 28, 9, 0, tzinfo=UTC))
    w.store.prices.append(point(BANK, date(2026, 12, 23)))

    assert row(status(w), 1).freshness is Freshness.FRESH


def test_each_price_is_judged_against_its_own_markets_close(
    documented: Documented,
) -> None:
    # US3-AS4: Friday 18:00 UTC, after XCSE closed (16:00) and before XNAS (21:00)
    w = World(
        documented,
        inputs=[BANK, TECH],
        now=datetime(2026, 12, 14, 18, 0, tzinfo=UTC),
    )
    w.store.prices.append(point(BANK, date(2026, 12, 11)))
    w.store.prices.append(point(TECH, date(2026, 12, 11), source="twelvedata"))

    found = status(w)

    # Monday's XCSE session has closed (1 since Friday); Monday's XNAS has not
    assert row(found, 1).freshness is Freshness.FRESH
    assert row(found, 2).freshness is Freshness.FRESH
    w.clock.advance(timedelta(days=1))  # Tuesday 18:00: two XCSE closes, one XNAS
    found = status(w)
    assert row(found, 1).freshness is Freshness.STALE
    assert row(found, 2).freshness is Freshness.FRESH


def test_no_price_is_missing(documented: Documented) -> None:
    w = World(documented, inputs=[BANK])

    one = row(status(w), 1)

    assert (one.as_of, one.source, one.freshness) == (None, None, Freshness.MISSING)


def test_a_stale_price_after_a_failed_attempt_shows_both(
    documented: Documented,
) -> None:
    # US3-AS5: stale with its own date, and the failure beside it
    w = World(documented, inputs=[BANK], now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC))
    w.store.prices.append(point(BANK, THURSDAY))
    w.store.stored_attempts[("instrument:1", "eodhd")] = attempt(
        "instrument:1", "eodhd", FetchState.FAILED, Reason.TIMEOUT
    )

    one = row(status(w), 1)

    assert (one.as_of, one.freshness) == (THURSDAY, Freshness.STALE)
    assert (one.attempt_state, one.attempt_reason) == (
        FetchState.FAILED,
        Reason.TIMEOUT,
    )


def test_an_attempt_that_answered_is_not_shown(documented: Documented) -> None:
    w = World(documented, inputs=[BANK])
    w.store.prices.append(point(BANK, THURSDAY))
    w.store.stored_attempts[("instrument:1", "eodhd")] = attempt(
        "instrument:1", "eodhd", FetchState.UNCHANGED
    )

    one = row(status(w), 1)

    assert (one.attempt_state, one.attempt_reason) == (None, None)


def test_a_missing_price_shows_why_it_was_not_fetched(documented: Documented) -> None:
    w = World(documented, inputs=[BANK])
    w.store.stored_attempts[("instrument:1", "eodhd")] = attempt(
        "instrument:1", "eodhd", FetchState.NOT_FETCHED, Reason.RATE_LIMIT
    )

    one = row(status(w), 1)

    assert (one.freshness, one.attempt_state, one.attempt_reason) == (
        Freshness.MISSING,
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
    )
    assert (one.routed_source, one.isin) == ("eodhd", "DK0000000019")


def test_a_value_of_another_source_is_shown_with_its_own_source(
    documented: Documented,
) -> None:
    w = World(documented, inputs=[UNROUTED], **euronext(documented))
    w.store.prices.append(point(UNROUTED, THURSDAY, source="holdings_export"))

    one = row(status(w), 3)

    assert (one.source, one.routed_source) == ("holdings_export", "holdings_export")


def test_a_market_with_no_calendar_is_never_shown_as_fresh(
    documented: Documented,
) -> None:
    unknown = instrument(BANK, mic="XSTO", currency="DKK")
    w = World(documented, inputs=[unknown])
    w.store.prices.append(point(unknown, THURSDAY))

    assert row(status(w), 1).freshness is Freshness.STALE


def test_rows_are_ordered_by_group_then_name(documented: Documented) -> None:
    benchmark = instrument(
        TECH,
        instrument_id=5,
        name="Alpha Index",
        held=False,
        benchmark_markets=("XNAS",),
    )
    watched = instrument(
        THEME, instrument_id=6, name="Beta Watch", held=False, on_watchlist=True
    )
    held_b = instrument(BANK, instrument_id=7, name="Zeta Held")
    held_a = instrument(BANK, instrument_id=8, name="Alpha Held")
    w = World(documented, inputs=[watched, benchmark, held_b, held_a])

    found = status(w)

    assert [(r.group, r.name) for r in found.prices] == [
        (Group.HOLDING, "Alpha Held"),
        (Group.HOLDING, "Zeta Held"),
        (Group.BENCHMARK, "Alpha Index"),
        (Group.WATCHLIST, "Beta Watch"),
    ]
    assert row(found, 5).benchmark_markets == ("XNAS",)


def test_a_past_instrument_is_not_listed(documented: Documented) -> None:
    past = instrument(BANK, held=False)
    w = World(documented, inputs=[past])

    assert status(w).prices == ()


def test_each_configured_pair_shows_its_date_source_and_freshness(
    documented: Documented,
) -> None:
    w = World(documented)
    w.store.rates.append(rate("USD", THURSDAY))

    found = status(w)

    pairs = {(r.base, r.quote): r for r in found.fx}
    assert set(pairs) == {("USD", "DKK"), ("EUR", "DKK")}
    usd = pairs[("USD", "DKK")]
    assert (usd.as_of, usd.source, usd.freshness) == (
        THURSDAY,
        "frankfurter",
        Freshness.FRESH,
    )
    eur = pairs[("EUR", "DKK")]
    assert (eur.as_of, eur.source, eur.freshness) == (None, None, Freshness.MISSING)


def test_a_rate_is_judged_against_the_fx_calendar(documented: Documented) -> None:
    # US3-AS7: the fake ECB calendar has no session on the weekend, so Friday's rate
    # is fresh on Sunday and stale on Tuesday afternoon
    w = World(documented, now=datetime(2026, 12, 13, 12, 0, tzinfo=UTC))
    w.store.rates.append(rate("USD", date(2026, 12, 11)))
    assert {r.freshness for r in status(w).fx if r.base == "USD"} == {Freshness.FRESH}

    w.clock.advance(timedelta(days=2, hours=4))  # Tuesday 16:00, after two closes
    assert {r.freshness for r in status(w).fx if r.base == "USD"} == {Freshness.STALE}


def test_a_failed_rate_attempt_is_shown_beside_the_pair(documented: Documented) -> None:
    w = World(documented)
    w.store.stored_attempts[("fx:USD/DKK", "frankfurter")] = attempt(
        "fx:USD/DKK", "frankfurter", FetchState.FAILED, Reason.TIMEOUT
    )

    usd = [r for r in status(w).fx if r.base == "USD"][0]

    assert (usd.attempt_state, usd.attempt_reason) == (
        FetchState.FAILED,
        Reason.TIMEOUT,
    )


def test_benchmarks_not_chosen_are_listed_in_the_settings_order(
    documented: Documented,
) -> None:
    w = World(documented)

    found = status(w)

    unset = [m for m, b in w.settings.markets.benchmark_per_market.items() if b is None]
    assert found.benchmarks_not_chosen == tuple(unset)


def test_currencies_without_a_configured_rate_count_their_instruments(
    documented: Documented,
) -> None:
    sek1 = instrument(BANK, instrument_id=10, currency="SEK")
    sek2 = instrument(BANK, instrument_id=11, currency="SEK")
    w = World(documented, inputs=[BANK, sek1, sek2])

    found = status(w)

    assert found.currencies_without_rate == (("SEK", 2),)


def test_a_missing_key_names_its_variable_and_counts_the_instruments(
    documented: Documented,
) -> None:
    # The US market is routed to twelvedata here, and Copenhagen to eodhd
    w = World(documented, inputs=[BANK, TECH], keys=("eodhd",), **TWELVEDATA_US)

    found = status(w)

    assert [(k.variable, k.instruments) for k in found.missing_keys] == [
        ("AIR_PROVIDERS__TWELVEDATA_API_KEY", 1)
    ]


def test_a_missing_key_of_a_provider_nothing_is_routed_to_is_not_reported(
    documented: Documented,
) -> None:
    # US1-AS7: with the documented routing, no instrument needs a Twelve Data key
    w = World(documented, inputs=[BANK, TECH], keys=("eodhd", "massive"))

    found = status(w)

    assert found.missing_keys == ()


def test_with_no_stored_data_and_no_targets_it_is_empty(documented: Documented) -> None:
    w = World(documented, keys=())
    w.config = w.config.__class__.from_settings(
        w.settings.model_copy(
            update={
                "portfolio": w.settings.portfolio.model_copy(
                    update={"currencies": ["DKK"]}
                )
            }
        )
    )

    found = status(w)

    assert found.prices == ()
    assert found.fx == ()
    assert found.empty is True


def test_status_sends_nothing_and_writes_nothing(documented: Documented) -> None:
    w = World(documented, inputs=[BANK, TECH])

    status(w)

    assert w.requests() == []
    assert w.store.saved_attempts == []
    assert w.store.prices == []
    assert w.budget.taken == []


def test_the_status_report_carries_the_market_data_part(documented: Documented) -> None:
    from agentic_investment_research.application.status.status import StatusReport

    w = World(documented, inputs=[BANK])

    report = StatusReport((), 0, market_data=status(w))

    assert report.market_data is not None
    assert StatusReport((), 0).market_data is None


def test_with_default_currencies_and_nothing_stored_it_is_still_empty(
    documented: Documented,
) -> None:
    assert status(World(documented, keys=())).empty is True


def test_a_stored_rate_makes_it_not_empty(documented: Documented) -> None:
    w = World(documented)
    w.store.rates.append(rate("USD", THURSDAY))

    assert status(w).empty is False


# A failure that waits names `import --retry-failed` (REQ-016d, REQ-016e)


def failed_attempt(w: World, reason: Reason, *, ago: timedelta, **changes: Any) -> None:
    w.store.stored_attempts[("instrument:1", "eodhd")] = replace(
        attempt("instrument:1", "eodhd", FetchState.FAILED, reason),
        **{
            "attempted_at": NOW - ago,
            "overrides_hash": w.config.overrides_hash,
            **changes,
        },
    )


def searched(documented: Documented, **edits: Any) -> World:
    return World(
        documented, inputs=[BANK], **{"instrument_overrides__instruments": [], **edits}
    )


@pytest.mark.parametrize("reason", [Reason.SYMBOL_NOT_FOUND, Reason.NOT_FOUND])
def test_a_waiting_failure_gives_the_day_its_wait_ends(
    documented: Documented, reason: Reason
) -> None:
    w = searched(documented)
    failed_attempt(w, reason, ago=timedelta(hours=2))

    one = row(status(w), 1)

    # Attempted 10:00 UTC on 11 December, and reference_data_days is 7
    assert w.config.reference_data_days == 7
    assert one.retry_after == date(2026, 12, 18)


def test_the_day_the_wait_ends_is_in_the_settings_time_zone(
    documented: Documented,
) -> None:
    w = searched(documented)
    # 23:30 UTC on 4 December is already 5 December in Copenhagen
    failed_attempt(
        w,
        Reason.SYMBOL_NOT_FOUND,
        ago=NOW - datetime(2026, 12, 4, 23, 30, tzinfo=UTC),
    )

    assert row(status(w), 1).retry_after == date(2026, 12, 12)


def test_a_failure_whose_wait_has_ended_gives_no_day(documented: Documented) -> None:
    w = searched(documented)
    failed_attempt(w, Reason.SYMBOL_NOT_FOUND, ago=timedelta(days=7))

    assert row(status(w), 1).retry_after is None


@pytest.mark.parametrize(
    "reason", [Reason.TIMEOUT, Reason.INVALID_RESPONSE, Reason.RATE_LIMIT]
)
def test_a_failure_that_never_waits_gives_no_day(
    documented: Documented, reason: Reason
) -> None:
    w = searched(documented)
    failed_attempt(w, reason, ago=timedelta(hours=2))

    assert row(status(w), 1).retry_after is None


def test_an_override_or_a_changed_override_ends_the_wait_of_a_failed_search(
    documented: Documented,
) -> None:
    w = searched(documented)
    failed_attempt(w, Reason.SYMBOL_NOT_FOUND, ago=timedelta(hours=2))
    assert row(status(w), 1).retry_after is not None

    changed = searched(
        documented, **{"instrument_overrides__instruments": SYMBOLS_BANK}
    )
    failed_attempt(changed, Reason.SYMBOL_NOT_FOUND, ago=timedelta(hours=2))
    assert row(status(changed), 1).retry_after is None

    stale = searched(documented)
    failed_attempt(
        stale,
        Reason.SYMBOL_NOT_FOUND,
        ago=timedelta(hours=2),
        overrides_hash="another",
    )
    assert row(status(stale), 1).retry_after is None


def test_changed_symbols_end_the_wait_of_a_price_that_was_not_found(
    documented: Documented,
) -> None:
    # REQ-016d: the same rule as the update uses, so `status` names no wait the
    # update would not keep
    w = searched(documented)
    failed_attempt(w, Reason.NOT_FOUND, ago=timedelta(hours=2), overrides_hash="old")

    assert row(status(w), 1).retry_after is None


def test_an_attempt_that_is_not_a_failure_gives_no_day(documented: Documented) -> None:
    w = searched(documented)
    w.store.stored_attempts[("instrument:1", "eodhd")] = attempt(
        "instrument:1", "eodhd", FetchState.NOT_FETCHED, Reason.RATE_LIMIT
    )

    assert row(status(w), 1).retry_after is None


SYMBOLS_BANK = overrides(("DK0000000019", {"eodhd": "SYN.CO"}))["instruments"]


# `value_freshness`: the one rule of prices and rates, judged at any moment (spec 016, T006)


def _calendars() -> FakeCalendars:
    return FakeCalendars(closes={"XCSE": (15, 0)})


def test_value_freshness_is_fresh_at_max_age_and_stale_one_session_after() -> None:
    # Thursday's value. Friday 2026-12-11 and Monday 2026-12-14 are the next sessions
    thursday = date(2026, 12, 10)

    after_one = value_freshness(
        _calendars(), "XCSE", thursday, datetime(2026, 12, 11, 20, 0, tzinfo=UTC), 1
    )
    after_two = value_freshness(
        _calendars(), "XCSE", thursday, datetime(2026, 12, 14, 20, 0, tzinfo=UTC), 1
    )

    assert after_one is Freshness.FRESH
    assert after_two is Freshness.STALE


def test_value_freshness_judges_at_the_end_of_a_trade_date_not_now() -> None:
    # A rate of Monday 2026-12-07, for a dividend of Friday 2026-12-11 (4 sessions later):
    # stale then, and fresh for the dividend of Tuesday 2026-12-08
    monday = date(2026, 12, 7)

    for_friday = value_freshness(
        _calendars(), "XCSE", monday, datetime(2026, 12, 11, 23, 59, 59, tzinfo=UTC), 1
    )
    for_tuesday = value_freshness(
        _calendars(), "XCSE", monday, datetime(2026, 12, 8, 23, 59, 59, tzinfo=UTC), 1
    )

    assert for_friday is Freshness.STALE
    assert for_tuesday is Freshness.FRESH


@pytest.mark.parametrize("calendar", [None, "NOPE"])
def test_value_freshness_without_a_known_calendar_is_stale(
    calendar: str | None,
) -> None:
    found = value_freshness(
        _calendars(),
        calendar,
        date(2026, 12, 10),
        datetime(2026, 12, 10, 20, 0, tzinfo=UTC),
        1,
    )

    assert found is Freshness.STALE


# Spec 028: the routing and the provider of the last attempt (contracts/cli.md)


def test_status_lists_the_routing_of_each_market_and_names_the_attempts_provider(
    documented: Documented,
) -> None:
    held = instrument(TECH, ticker=None)
    w = World(documented, inputs=[BANK, held])
    w.store.stored_attempts[("instrument:2", "massive")] = attempt(
        "instrument:2", "massive", FetchState.NOT_FETCHED, Reason.RATE_LIMIT
    )

    found = status(w)

    assert dict(found.routing) == {"XCSE": ("eodhd",), "XNAS": ("massive",)}
    one = row(found, 2)
    assert (one.attempt_state, one.attempt_reason, one.attempt_provider) == (
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
        "massive",
    )


def test_the_latest_attempt_across_the_list_is_the_one_shown(
    documented: Documented,
) -> None:
    held = instrument(TECH, ticker=None)
    w = World(
        documented,
        inputs=[held],
        providers__prices__routing={
            "XCSE": ["eodhd"],
            "XNAS": ["massive", "eodhd"],
            "fallback": ["holdings_export"],
        },
    )
    earlier = attempt("instrument:2", "massive", FetchState.FAILED, Reason.NOT_FOUND)
    w.store.stored_attempts[("instrument:2", "massive")] = replace(
        earlier, attempted_at=NOW - timedelta(minutes=1)
    )
    w.store.stored_attempts[("instrument:2", "eodhd")] = attempt(
        "instrument:2", "eodhd", FetchState.NOT_FETCHED, Reason.RATE_LIMIT
    )

    one = row(status(w), 2)

    assert (one.attempt_provider, one.attempt_reason) == ("eodhd", Reason.RATE_LIMIT)


def test_a_price_that_answered_has_no_attempt_provider(documented: Documented) -> None:
    w = World(documented, inputs=[BANK])
    w.store.prices.append(point(BANK, THURSDAY))

    assert row(status(w), 1).attempt_provider is None
