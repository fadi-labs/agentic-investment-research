"""The routing lists in the market data update (spec 028): the order across providers,
the fallback, the wait for a window and the report of it.

Every instrument, ISIN, price and rate is made up. Nothing here reads the network.
"""

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    build_targets,
)
from agentic_investment_research.application.market.market_fetch import FetchRun
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.domain.market.technicals import HistoryState
from tests.support.market_data_fakes import ok, status
from tests.support.market_data_harness import (
    BANK,
    MOTORS,
    SYMBOLS,
    TECH,
    World,
    eod_search_body,
    good_answers,
    instrument,
    make_isin,
    massive_body,
    massive_search_body,
    overrides,
    with_searches,
)
from tests.support.returns_app import store_list

Documented = dict[str, dict[str, Any]]
US = {"XNYS": ["massive", "eodhd"], "XNAS": ["massive", "eodhd"]}


def routing(**lists: list[str]) -> dict[str, Any]:
    return {
        "providers__prices__routing": {
            "XCSE": ["eodhd"],
            "fallback": ["holdings_export"],
            **lists,
        }
    }


def us_names(count: int, **changes: Any) -> list[Any]:
    """`count` made-up US instruments with ids from 10, and their symbols."""
    return [
        instrument(
            TECH,
            instrument_id=10 + n,
            isin=make_isin(f"US{n:09d}"),
            name=f"Synthetic US {n}",
            ticker=None,
            **changes,
        )
        for n in range(count)
    ]


def symbols_of(names: list[Any]) -> dict[str, Any]:
    return overrides(
        *(
            (
                each.isin,
                {
                    "massive": f"M{each.instrument_id}",
                    "eodhd": f"E{each.instrument_id}.US",
                },
            )
            for each in names
        )
    )


def world(documented: Documented, *inputs: Any, **kwargs: Any) -> World:
    kwargs.setdefault("instrument_overrides__instruments", SYMBOLS["instruments"])
    return World(documented, inputs=inputs, **kwargs)


def us_world(documented: Documented, names: list[Any], **kwargs: Any) -> World:
    return world(
        documented,
        *names,
        instrument_overrides__instruments=symbols_of(names)["instruments"],
        **kwargs,
    )


def fetched_ids(w: World) -> set[int]:
    return {point.instrument_id for point in w.store.prices}


# Availability of a provider for a target (T009)


def fetch_run(w: World) -> FetchRun:
    return FetchRun(
        store=w.store,
        history_store=w.history_store,
        budget=w.budget,
        calendars=w.calendars,
        transport=w.transport,
        sleeper=w.sleeper,
        clock=w.clock,
        config=w.config,
        price_providers=w.price_providers,
    )


def first_target(w: World) -> Any:
    return build_targets(w.store.target_inputs(), w.config)[0]


def test_a_provider_without_a_key_is_skipped_for_it(documented: Documented) -> None:
    w = us_world(documented, us_names(1), keys=("eodhd",))

    found = fetch_run(w).availability("massive", first_target(w))

    assert (found.skip, found.remaining) == (Reason.NO_API_KEY, 0)


def test_a_provider_that_does_not_cover_the_market_is_skipped_for_it(
    documented: Documented,
) -> None:
    w = world(documented, BANK)

    assert fetch_run(w).availability("massive", first_target(w)).skip is (
        Reason.NO_SOURCE
    )
    assert fetch_run(w).availability("nobody", first_target(w)).skip is (
        Reason.NO_SOURCE
    )


def test_a_provider_with_budget_gives_its_remaining_requests(
    documented: Documented,
) -> None:
    w = us_world(documented, us_names(1))
    run = fetch_run(w)
    target = first_target(w)

    assert run.availability("massive", target).remaining == 5
    w.budget.take("massive", w.config.providers["massive"].rate_limit, w.clock.now())
    assert run.availability("massive", target).remaining == 4


def test_a_spent_day_limit_has_no_wait(documented: Documented) -> None:
    w = us_world(
        documented,
        us_names(1),
        providers__massive__rate_limit={"requests": 1, "per": "day"},
    )
    w.budget.take("massive", w.config.providers["massive"].rate_limit, w.clock.now())

    found = fetch_run(w).availability("massive", first_target(w))

    assert (found.skip, found.remaining, found.wait_seconds) == (None, 0, None)


def test_a_spent_minute_limit_gives_the_seconds_to_the_next_window(
    documented: Documented,
) -> None:
    w = us_world(
        documented,
        us_names(1),
        providers__massive__rate_limit={"requests": 1, "per": "minute"},
    )
    w.clock.advance(timedelta(seconds=20))  # 12:00:20
    w.budget.take("massive", w.config.providers["massive"].rate_limit, w.clock.now())

    found = fetch_run(w).availability("massive", first_target(w))

    assert (found.skip, found.remaining, found.wait_seconds) == (None, 0, 40)
    # What fits the allowance is the next provider's decision: the allowance is 300
    run = fetch_run(w)
    assert run.allowance.left == 300


def test_a_blocked_provider_is_skipped_as_rate_limited(documented: Documented) -> None:
    w = us_world(documented, us_names(1))
    run = fetch_run(w)
    run.blocked.add("massive")

    assert run.availability("massive", first_target(w)).skip is Reason.RATE_LIMIT


def test_a_provider_whose_answer_is_current_needs_no_request(
    documented: Documented,
) -> None:
    w = us_world(
        documented,
        us_names(1),
        providers__massive__rate_limit={"requests": 1, "per": "day"},
    )
    w.run()
    w.clock.advance(timedelta(minutes=5))
    run = fetch_run(w)
    target = build_targets(w.store.target_inputs(), w.config)[0]

    found = run.availability("massive", target)

    assert found.cached is True


# The global fetch order across providers (REQ-007, US2-AS4, US2-AS5)


def test_holdings_are_served_before_the_watchlist_when_a_shared_budget_binds(
    documented: Documented,
) -> None:
    held = us_names(2)
    benchmark = [
        instrument(
            each,
            instrument_id=20,
            isin=make_isin("US000000020"),
            held=False,
            benchmark_markets=("XNAS",),
        )
        for each in held[:1]
    ]
    watched = [
        instrument(
            each,
            instrument_id=30 + n,
            isin=make_isin(f"US00000003{n}"),
            held=False,
            on_watchlist=True,
        )
        for n, each in enumerate(us_names(3))
    ]
    names = [*watched, *benchmark, *held]  # in no useful order
    w = us_world(
        documented,
        names,
        # 2 + 1 requests a day across both providers: 3 in all
        providers__massive__rate_limit={"requests": 2, "per": "day"},
        providers__eodhd__rate_limit={"requests": 1, "per": "day"},
        **routing(XNAS=["massive", "eodhd"], XNYS=["massive", "eodhd"]),
    )

    summary = w.run()

    assert fetched_ids(w) == {10, 11, 20}  # the 2 held and the benchmark
    assert {p.source for p in w.store.prices if p.instrument_id < 20} == {"massive"}
    assert {p.source for p in w.store.prices if p.instrument_id == 20} == {"eodhd"}
    for each in watched:
        attempt = [
            a
            for (subject, _), a in w.store.stored_attempts.items()
            if subject == f"instrument:{each.instrument_id}"
        ]
        assert [(a.state, a.reason) for a in attempt][-1] == (
            FetchState.NOT_FETCHED,
            Reason.RATE_LIMIT,
        )
    not_fetched = sum(
        found.not_fetched.get(Reason.RATE_LIMIT, 0)
        for found in summary.sources.values()
    )
    # The 3 watchlist names, and Massive for the benchmark that Eodhd then served
    # (REQ-013)
    assert not_fetched == 4


def test_the_oldest_or_missing_watchlist_price_is_served_first_on_the_next_day(
    documented: Documented,
) -> None:
    names = [instrument(each, held=False, on_watchlist=True) for each in us_names(3)]
    w = us_world(
        documented,
        names,
        providers__massive__rate_limit={"requests": 1, "per": "day"},
    )

    order = []
    for _ in range(3):
        before = fetched_ids(w)
        w.run()
        order.append(fetched_ids(w) - before)
        w.clock.advance(timedelta(days=1))

    # Each day one more instrument that had no price is fetched
    assert [len(day) for day in order] == [1, 1, 1]
    assert fetched_ids(w) == {10, 11, 12}


def test_the_default_lists_send_no_us_request_to_eodhd_and_no_copenhagen_to_massive(
    documented: Documented,
) -> None:
    w = world(documented, BANK, TECH, MOTORS)

    w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]
    massive = w.price_requests("massive")
    assert all("SYNT" in r.path or "SYNM" in r.path for r in massive)
    assert len(massive) == 2


# The fallback (US2, REQ-013)


def massive_fails(answer: Any, search: str | None = None) -> Any:
    """Massive gives `answer` to its requests; the rest is answered as usual."""

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "massive":
            if request.path == "/v3/reference/tickers" and search is not None:
                return ok(search)
            if isinstance(answer, Exception):
                raise answer
            return answer  # type: ignore[no-any-return]
        return good_answers(request)

    return answers


def fall_back_world(
    documented: Documented, answers: Any, *, overrides_for: bool = True, **more: Any
) -> World:
    held = [instrument(TECH, ticker=None)]
    if overrides_for:
        return world(
            documented,
            *held,
            answers=answers,
            instrument_overrides__instruments=overrides(
                (TECH.isin, {"massive": "SYNT", "eodhd": "SYNT.US"})
            )["instruments"],
            **routing(XNAS=["massive", "eodhd"]),
            **more,
        )
    return world(
        documented,
        *held,
        answers=answers,
        instrument_overrides__instruments=overrides((TECH.isin, {"eodhd": "SYNT.US"}))[
            "instruments"
        ],
        **routing(XNAS=["massive", "eodhd"]),
        **more,
    )


FALLS = [
    ("not_found", status(404), True, Reason.NOT_FOUND, "failed"),
    ("timeout", TransportTimeout(), True, Reason.TIMEOUT, "failed"),
    ("rate_limit", status(429), True, Reason.RATE_LIMIT, "not_fetched"),
    ("http_error", status(400), True, Reason.HTTP_ERROR, "failed"),
    (
        "invalid_response",
        ok('{"status":"OK","results":[]}'),
        True,
        Reason.INVALID_RESPONSE,
        "failed",
    ),
]


@pytest.mark.parametrize(
    ("name", "answer", "_", "reason", "state"), FALLS, ids=[f[0] for f in FALLS]
)
def test_a_failure_of_the_first_provider_falls_to_the_next_and_keeps_its_reason(
    documented: Documented,
    name: str,
    answer: Any,
    _: bool,
    reason: Reason,
    state: str,
) -> None:
    w = fall_back_world(documented, massive_fails(answer))

    summary = w.run()

    (point,) = w.store.prices
    assert (point.source, point.close) == ("eodhd", Decimal("160.10"))
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state.value, attempt.reason) == (state, reason)
    assert w.store.stored_attempts[("instrument:2", "eodhd")].state is (
        FetchState.FETCHED
    )
    assert summary.sources["eodhd"].fetched == 1
    assert w.requests("eodhd")  # the later provider was asked


def test_a_symbol_that_massive_does_not_know_falls_to_eodhd(
    documented: Documented,
) -> None:
    empty = massive_search_body()
    w = fall_back_world(
        documented, massive_fails(ok("{}"), search=empty), overrides_for=False
    )

    w.run()

    (point,) = w.store.prices
    assert point.source == "eodhd"
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state, attempt.reason) == (
        FetchState.FAILED,
        Reason.SYMBOL_NOT_FOUND,
    )


def test_a_listing_in_another_currency_stores_nothing_and_falls_to_eodhd(
    documented: Documented,
) -> None:
    answers = with_searches(
        {"massive": massive_search_body(("SYNT", "XNAS", "EUR"))},
        massive_fails(ok(massive_body())),
    )
    w = fall_back_world(documented, answers, overrides_for=False)

    w.run()

    assert {p.source for p in w.store.prices} == {"eodhd"}
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state, attempt.reason) == (
        FetchState.FAILED,
        Reason.CURRENCY_MISMATCH,
    )


def test_unauthorised_does_not_fall_back(documented: Documented) -> None:
    w = fall_back_world(documented, massive_fails(status(401)))

    summary = w.run()

    assert w.store.prices == []
    assert w.requests("eodhd") == []
    assert summary.sources["massive"].failed == 1
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state, attempt.reason) == (
        FetchState.FAILED,
        Reason.UNAUTHORISED,
    )


def test_a_missing_key_skips_that_provider(documented: Documented) -> None:
    w = fall_back_world(documented, good_answers, keys=("eodhd",))

    w.run()

    assert w.requests("massive") == []
    assert {p.source for p in w.store.prices} == {"eodhd"}


def test_a_cached_massive_answer_ends_the_target_as_unchanged_with_no_call_to_eodhd(
    documented: Documented,
) -> None:
    w = fall_back_world(documented, good_answers)
    w.run()
    sent = len(w.requests())
    w.clock.advance(timedelta(hours=1))

    summary = w.run()

    assert len(w.requests()) == sent
    assert w.requests("eodhd") == []
    assert summary.sources["massive"].unchanged == 1
    assert "eodhd" not in summary.sources


def test_a_cached_answer_still_counts_when_the_budget_is_spent(
    documented: Documented,
) -> None:
    w = fall_back_world(
        documented,
        good_answers,
        providers__massive__rate_limit={"requests": 1, "per": "day"},
    )
    w.run()
    w.clock.advance(timedelta(hours=1))

    summary = w.run()

    assert summary.sources["massive"].unchanged == 1
    assert summary.sources["massive"].not_fetched == {}
    assert w.requests("eodhd") == []


def test_nothing_left_after_a_rate_limit_is_not_fetched_with_that_reason(
    documented: Documented,
) -> None:
    w = fall_back_world(
        documented,
        good_answers,
        providers__massive__rate_limit={"requests": 1, "per": "day"},
        providers__eodhd__rate_limit={"requests": 1, "per": "day"},
    )
    w.budget.exhaust("massive", w.config.providers["massive"].rate_limit, w.clock.now())
    w.budget.exhaust("eodhd", w.config.providers["eodhd"].rate_limit, w.clock.now())

    summary = w.run()

    assert w.store.prices == []
    assert w.requests("massive") == [] and w.requests("eodhd") == []
    assert sum(summary.sources["eodhd"].not_fetched.values()) == 1
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}


def spent_massive_world(documented: Documented) -> World:
    w = fall_back_world(
        documented,
        good_answers,
        providers__massive__rate_limit={"requests": 1, "per": "minute"},
        providers__prices__max_wait_seconds=0,
    )
    w.budget.exhaust("massive", w.config.providers["massive"].rate_limit, w.clock.now())
    return w


def test_a_skipped_provider_with_a_spent_window_is_recorded_when_a_later_one_serves(
    documented: Documented,
) -> None:
    w = spent_massive_world(documented)

    summary = w.run()

    assert {p.source for p in w.store.prices} == {"eodhd"}
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
    )
    assert summary.sources["massive"].not_fetched == {Reason.RATE_LIMIT: 1}
    assert summary.sources["eodhd"].fetched == 1
    assert w.requests("massive") == []


def test_a_skipped_provider_without_a_key_is_recorded_when_a_later_one_serves(
    documented: Documented,
) -> None:
    w = fall_back_world(documented, good_answers, keys=("eodhd",))

    summary = w.run()

    assert {p.source for p in w.store.prices} == {"eodhd"}
    attempt = w.store.stored_attempts[("instrument:2", "massive")]
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        Reason.NO_API_KEY,
    )
    assert summary.sources["massive"].not_fetched == {Reason.NO_API_KEY: 1}
    assert summary.sources["eodhd"].fetched == 1


def test_a_skip_is_counted_once_when_the_later_provider_fails_too(
    documented: Documented,
) -> None:
    def eodhd_times_out(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            raise TransportTimeout()
        return good_answers(request)

    w = fall_back_world(
        documented,
        eodhd_times_out,
        keys=("eodhd",),
    )

    summary = w.run()

    assert summary.sources["massive"].not_fetched == {Reason.NO_API_KEY: 1}


def test_a_wait_that_did_not_fit_is_not_refused_when_a_later_provider_serves(
    documented: Documented,
) -> None:
    w = spent_massive_world(documented)

    summary = w.run()

    assert fetched_ids(w) == {2}
    assert summary.wait_refused is False


def test_a_wait_in_a_request_that_did_not_fit_is_not_refused_when_a_later_provider_serves(
    documented: Documented,
) -> None:
    # Massive's one request of the minute goes to the symbol lookup; the price request
    # needs a wait that does not fit the cap of zero; EODHD then serves the target
    answers = with_searches(
        {
            "massive": massive_search_body(("SYNT", "XNAS", "USD")),
            "eodhd": eod_search_body(("SYNT", "US", "USD")),
        }
    )
    w = fall_back_world(
        documented,
        answers,
        overrides_for=False,
        providers__massive__rate_limit={"requests": 1, "per": "minute"},
        providers__prices__max_wait_seconds=0,
    )

    summary = w.run()

    assert {p.source for p in w.store.prices} == {"eodhd"}
    assert [r.path for r in w.requests("massive")] == ["/v3/reference/tickers"]
    assert w.waited == []
    assert summary.wait_refused is False


def test_a_wait_in_a_request_that_did_not_fit_is_refused_when_the_target_stays_unfetched(
    documented: Documented,
) -> None:
    answers = with_searches({"massive": massive_search_body(("SYNT", "XNAS", "USD"))})
    w = world(
        documented,
        instrument(TECH, ticker=None),
        answers=answers,
        instrument_overrides__instruments=[],
        **routing(XNAS=["massive"]),
        providers__massive__rate_limit={"requests": 1, "per": "minute"},
        providers__prices__max_wait_seconds=0,
    )

    summary = w.run()

    assert w.store.prices == []
    assert summary.wait_refused is True


def test_a_target_served_by_a_later_provider_reads_its_history_from_it(
    documented: Documented,
) -> None:
    # R3: `source` is the provider that served, so the history is that provider's
    w = fall_back_world(
        documented,
        massive_fails(status(404)),
        technicals__use_adjusted_prices=True,
    )

    w.run()

    assert (2, "eodhd") in w.history_store.states
    assert (2, "massive") not in w.history_store.states


# US1: the default routing, history and splits from the same provider (T011)


def test_the_default_lists_serve_each_market_and_ask_history_and_splits_of_the_same(
    documented: Documented,
) -> None:
    arca = instrument(MOTORS, instrument_id=5, mic="ARCX", isin="US0000000028")
    w = world(
        documented,
        BANK,
        MOTORS,
        arca,
        instrument_overrides__instruments=[
            *SYMBOLS["instruments"],
            {"match": {"isin": "US0000000028"}, "symbols": {"massive": "SYNA"}},
        ],
        technicals__use_adjusted_prices=True,
    )

    summary = w.run()

    assert {(p.instrument_id, p.source) for p in w.store.prices} == {
        (1, "eodhd"),
        (4, "massive"),
        (5, "massive"),
    }
    assert [r.path for r in w.requests("massive") if "splits" in r.path] == [
        "/v3/reference/splits",
        "/v3/reference/splits",
    ]
    assert [r.path for r in w.requests("eodhd")] == ["/eod/SYN.CO", "/splits/SYN.CO"]
    assert {key for key in w.history_store.states} == {
        (1, "eodhd"),
        (4, "massive"),
        (5, "massive"),
    }
    assert {each.source for each in w.history_store.lists.values()} == {
        "eodhd",
        "massive",
    }
    assert summary.history["massive"].split_lists == 2
    assert w.requests("twelvedata") == []


def test_a_second_run_the_same_day_sends_nothing(documented: Documented) -> None:
    w = world(documented, BANK, TECH, MOTORS)
    w.run()
    sent = len(w.requests())

    w.run()

    assert len(w.requests()) == sent


def test_an_instrument_priced_by_eodhd_one_day_and_massive_the_next_reads_the_newer_source(
    documented: Documented,
) -> None:
    held = instrument(TECH, ticker=None)
    day_one = world(
        documented,
        held,
        instrument_overrides__instruments=overrides(
            (TECH.isin, {"massive": "SYNT", "eodhd": "SYNT.US"})
        )["instruments"],
        **routing(XNAS=["eodhd", "massive"]),
        providers__eodhd__rate_limit={"requests": 20, "per": "day"},
    )
    day_one.run()
    assert {p.source for p in day_one.store.prices} == {"eodhd"}
    # The next day EODHD is down, and Massive gives a newer session
    day_one.clock.advance(timedelta(days=1))
    day_one.transport = type(day_one.transport)(
        lambda r: (
            status(500) if r.provider == "eodhd" else good_answers_on(r, "2026-12-11")
        )
    )

    day_one.run()

    sources = {p.source: p.as_of for p in day_one.store.prices}
    assert sources == {"eodhd": date(2026, 12, 10), "massive": date(2026, 12, 11)}
    rows = [
        each
        for each in day_one.history_store.indicators
        if each.as_of == date(2026, 12, 11)
    ]
    assert rows
    assert {each.source_series["provider"] for each in rows} == {"massive"}
    assert (2, "massive") in day_one.history_store.states
    assert day_one.history_store.states[(2, "massive")].state in (
        HistoryState.LIMITED,
        HistoryState.PENDING,
        HistoryState.COMPLETE,
    )


def good_answers_on(request: ProviderRequest, day: str) -> Response:
    from tests.support.market_data_harness import answers_for_day

    return answers_for_day(day)(request)  # type: ignore[no-any-return]


# US3: the wait for a window, and what is left (T013, T014)

WAIT = {"providers__massive__rate_limit": {"requests": 5, "per": "minute"}}


def twelve(documented: Documented, cap: int, **more: Any) -> World:
    names = us_names(12)
    found = us_world(documented, names, providers__prices__max_wait_seconds=cap, **more)
    # Their split lists are stored already, so only prices take requests. Holdings get
    # lists whatever the adjusted prices setting says (spec 034, REQ-014)
    for each in names:
        store_list(found.history_store, each.instrument_id, "massive")
    return found


def test_twelve_names_at_five_a_minute_with_a_cap_of_600_are_all_fetched_with_two_waits(
    documented: Documented,
) -> None:
    w = twelve(documented, 600)

    summary = w.run()

    assert summary.sources["massive"].fetched == 12
    assert w.waited == [("massive", 60), ("massive", 60)]
    assert summary.waited_seconds == 120
    assert summary.wait_cap_seconds == 600
    assert summary.wait_refused is False
    assert max(w.budget.counts[k] for k in w.budget.counts if k[0] == "massive") <= 5
    assert w.requests("eodhd") == []


def test_a_cap_of_60_leaves_seven_not_fetched_and_eodhd_gets_nothing(
    documented: Documented,
) -> None:
    w = twelve(documented, 60)

    summary = w.run()

    assert summary.sources["massive"].fetched == 10
    assert summary.sources["massive"].not_fetched == {Reason.RATE_LIMIT: 2}
    assert summary.waited_seconds == 60
    assert summary.wait_refused is True
    assert w.requests("eodhd") == []
    assert "eodhd" not in summary.sources
    assert summary.needs_attention


def test_a_cap_of_zero_never_waits_and_counts_the_rest_under_massive(
    documented: Documented,
) -> None:
    w = twelve(documented, 0)

    summary = w.run()

    assert summary.sources["massive"].fetched == 5
    assert summary.sources["massive"].not_fetched == {Reason.RATE_LIMIT: 7}
    assert w.waited == []
    assert w.sleeper.waits == []
    assert summary.waited_seconds == 0


def test_a_day_limit_is_never_waited_for(documented: Documented) -> None:
    w = twelve(
        documented,
        600,
        providers__massive__rate_limit={"requests": 5, "per": "day"},
    )

    summary = w.run()

    assert summary.sources["massive"].fetched == 5
    assert summary.sources["massive"].not_fetched == {Reason.RATE_LIMIT: 7}
    assert w.waited == []
    assert summary.waited_seconds == 0


def test_the_wait_is_said_before_the_sleep(documented: Documented) -> None:
    w = twelve(documented, 600)
    events: list[str] = []

    class Said(list[tuple[str, int]]):
        def append(self, item: tuple[str, int]) -> None:
            events.append(f"said {item[1]}")
            super().append(item)

    real = w.sleeper.sleep

    def sleep(seconds: float) -> None:
        events.append(f"slept {seconds:.0f}")
        real(seconds)

    w.waited = Said()
    w.sleeper.sleep = sleep  # type: ignore[method-assign]

    w.run()

    assert events == ["said 60", "slept 60", "said 60", "slept 60"]


def test_the_update_event_has_the_waited_time_and_no_instrument_symbol_or_key(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    w = twelve(documented, 600)

    with caplog.at_level(logging.INFO):
        w.run()

    (event,) = [
        r
        for r in caplog.records
        if r.getMessage() == "market_data_updated"
        and getattr(r, "provider", None) == "massive"
    ]
    assert event.waited_ms == 120_000  # type: ignore[attr-defined]
    text = repr(vars(event))
    for private in ("M10", "E10", "US000", "key-for-massive", "Synthetic US"):
        assert private not in text


class Interrupted(KeyboardInterrupt):
    pass


def test_an_interrupt_during_a_wait_stops_the_run_and_a_rerun_adds_nothing_twice(
    documented: Documented,
) -> None:
    w = twelve(documented, 600)
    real = w.sleeper.sleep

    def interrupt(seconds: float) -> None:
        raise Interrupted

    w.sleeper.sleep = interrupt  # type: ignore[method-assign]

    with pytest.raises(Interrupted):
        w.run()

    stored = list(w.store.prices)
    assert len(stored) == 5
    assert len({(p.instrument_id, p.as_of, p.source) for p in stored}) == 5
    # The requests that were sent stay counted in the budget
    assert sum(w.budget.counts[k] for k in w.budget.counts if k[0] == "massive") == 5
    w.sleeper.sleep = real

    summary = w.run()

    assert len(w.store.prices) == 12
    assert len({(p.instrument_id, p.as_of, p.source) for p in w.store.prices}) == 12
    assert summary.sources["massive"].unchanged == 5
    assert summary.sources["massive"].fetched == 7
    assert HOLDINGS_EXPORT not in summary.sources
