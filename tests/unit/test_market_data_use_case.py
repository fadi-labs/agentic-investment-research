"""The market data update on fakes, with the real adapter parsers (spec 012, US1).

Every instrument, ISIN, price and rate is made up. Nothing here reads the network.
"""

import json
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    HoldingsPrice,
    MarketDataConfig,
    build_targets,
)
from agentic_investment_research.application.progress import Step
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Group,
    Reason,
)
from agentic_investment_research.domain.market.technicals import HistoryState
from tests.market_data_fakes import ok, status
from tests.market_data_harness import (
    BANK,
    MOTORS,
    NOW,
    SYMBOLS,
    TECH,
    THEME,
    TWELVEDATA_US,
    UNROUTED,
    World,
    eod_body,
    eod_search_body,
    euronext,
    fx_body,
    good_answers,
    instrument,
    settings_with,
    td_body,
    with_searches,
)

Documented = dict[str, dict[str, Any]]


def world(documented: Documented, *inputs: Any, **kwargs: Any) -> World:
    kwargs.setdefault("instrument_overrides__instruments", SYMBOLS["instruments"])
    return World(documented, inputs=inputs, **kwargs)


def test_the_documented_routing_prices_us_markets_at_massive_and_copenhagen_at_eodhd(
    documented: Documented,
) -> None:
    # Spec 028, US1-AS1: Massive prices both US markets and EODHD only Copenhagen, so
    # Twelve Data gets nothing and EODHD receives no US request
    w = world(documented, BANK, TECH, MOTORS)

    summary = w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]
    assert [r.path.split("/range/")[0] for r in w.price_requests("massive")] == [
        "/v2/aggs/ticker/SYNT",
        "/v2/aggs/ticker/SYNM",
    ]
    assert w.price_requests("twelvedata") == []
    assert summary.sources["eodhd"].fetched == 1
    assert summary.sources["massive"].fetched == 2
    assert {(p.instrument_id, p.source) for p in w.store.prices} == {
        (1, "eodhd"),
        (2, "massive"),
        (4, "massive"),
    }
    assert {p.close for p in w.store.prices if p.source == "massive"} == {
        Decimal("215.30")
    }


def test_each_step_is_reported_with_the_item_it_works_on(
    documented: Documented,
) -> None:
    w = world(documented, BANK, TECH)

    w.run()

    steps = [step for step, _, _ in w.steps]
    assert list(dict.fromkeys(steps)) == [
        Step.FX_RATES,
        Step.PRICES,
        Step.HISTORIES,
        Step.INDICATORS,
    ]
    assert [(n, of) for step, n, of in w.steps if step is Step.PRICES] == [
        (1, 2),
        (2, 2),
    ]


def test_nyse_arca_and_american_are_priced_by_massive_on_the_nyse_calendar(
    documented: Documented,
) -> None:
    # US1-AS7: the documented settings route both markets to massive and give them the
    # NYSE calendar; its freshness is checked in test_market_data_status.py
    arca = instrument(MOTORS, instrument_id=5, mic="ARCX", isin="US0000000028")
    american = instrument(MOTORS, instrument_id=6, mic="XASE", isin="US0000000010")
    w = world(
        documented,
        arca,
        american,
        instrument_overrides__instruments=[
            {"match": {"isin": "US0000000028"}, "symbols": {"massive": "SYNA"}},
            {"match": {"isin": "US0000000010"}, "symbols": {"massive": "SYNB"}},
        ],
    )

    summary = w.run()

    assert w.config.routes("ARCX") == ("massive",)
    assert w.config.routes("XASE") == ("massive",)
    assert w.config.calendars["ARCX"] == w.config.calendars["XASE"] == "XNYS"
    assert [r.path.split("/range/")[0] for r in w.price_requests("massive")] == [
        "/v2/aggs/ticker/SYNA",
        "/v2/aggs/ticker/SYNB",
    ]
    assert w.price_requests("twelvedata") == []
    assert w.price_requests("eodhd") == []
    assert summary.sources["massive"].fetched == 2
    assert {(p.instrument_id, p.source) for p in w.store.prices} == {
        (5, "massive"),
        (6, "massive"),
    }


def test_each_market_is_priced_by_its_routed_source(documented: Documented) -> None:
    # US1-AS3: with XNYS and XNAS routed to twelvedata, they are priced there
    w = world(documented, BANK, TECH, **TWELVEDATA_US)

    summary = w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]
    assert [r.path for r in w.price_requests("twelvedata")] == ["/time_series"]
    assert summary.sources["eodhd"].fetched == 1
    assert summary.sources["twelvedata"].fetched == 1
    prices = {p.instrument_id: p for p in w.store.prices}
    assert prices[1].close == Decimal("160.10")
    assert prices[1].source == "eodhd"
    assert prices[2].close == Decimal("215.30")
    assert prices[2].as_of == date(2026, 12, 10)


def test_a_market_not_in_the_routing_uses_fallback(documented: Documented) -> None:
    # The documented fallback is the holdings export, which makes no request
    w = world(documented, UNROUTED, **euronext(documented))
    w.store.holdings_prices[3] = HoldingsPrice(
        Decimal("101.25"), "EUR", date(2026, 12, 9), NOW
    )

    summary = w.run()

    assert w.config.routes("XPAR") == ("holdings_export",)
    assert w.config.primary("XPAR") == "holdings_export"
    assert [r for r in w.requests() if r.provider != "frankfurter"] == []
    assert summary.sources[HOLDINGS_EXPORT].fetched == 1


def test_a_changed_fallback_sends_the_unrouted_market_to_that_provider(
    documented: Documented,
) -> None:
    w = world(
        documented,
        THEME,
        providers__prices__routing={
            "XCSE": ["eodhd"],
            "fallback": ["eodhd"],
        },
        instrument_overrides__instruments=[
            {"match": {"isin": THEME.isin}, "symbols": {"eodhd": "SYNE.XETRA"}}
        ],
    )

    w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYNE.XETRA"]


def test_the_holdings_export_source_makes_no_request(documented: Documented) -> None:
    w = world(
        documented,
        BANK,
        providers__prices__routing={
            "XCSE": [HOLDINGS_EXPORT],
            "fallback": ["twelvedata"],
        },
    )
    w.store.holdings_prices[1] = HoldingsPrice(
        Decimal("159.50"), "DKK", date(2026, 12, 9), NOW
    )

    summary = w.run()

    assert [r for r in w.requests() if r.provider != "frankfurter"] == []
    assert summary.sources[HOLDINGS_EXPORT].fetched == 1
    (point,) = w.store.prices
    assert (point.source, point.close, point.as_of) == (
        HOLDINGS_EXPORT,
        Decimal("159.50"),
        date(2026, 12, 9),
    )


def test_holdings_export_without_a_price_is_not_fetched_for_no_source(
    documented: Documented,
) -> None:
    w = world(
        documented,
        BANK,
        providers__prices__routing={
            "XCSE": [HOLDINGS_EXPORT],
            "fallback": ["twelvedata"],
        },
    )

    summary = w.run()

    assert w.store.prices == []
    assert summary.sources[HOLDINGS_EXPORT].not_fetched == {Reason.NO_SOURCE: 1}


def test_holdings_export_in_another_currency_is_a_failure(
    documented: Documented,
) -> None:
    w = world(
        documented,
        BANK,
        providers__prices__routing={
            "XCSE": [HOLDINGS_EXPORT],
            "fallback": ["twelvedata"],
        },
    )
    w.store.holdings_prices[1] = HoldingsPrice(
        Decimal("21.4"), "EUR", date(2026, 12, 9), NOW
    )

    summary = w.run()

    assert w.store.prices == []
    assert summary.sources[HOLDINGS_EXPORT].failed == 1
    assert w.store.saved_attempts[-1].reason is Reason.CURRENCY_MISMATCH


def test_a_provider_without_a_key_gets_no_request(documented: Documented) -> None:
    w = world(documented, BANK, TECH, keys=("twelvedata",), **TWELVEDATA_US)

    summary = w.run()

    assert w.requests("eodhd") == []
    assert summary.sources["eodhd"].not_fetched == {Reason.NO_API_KEY: 1}
    assert summary.sources["twelvedata"].fetched == 1
    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        Reason.NO_API_KEY,
    )


def test_a_blank_key_counts_as_no_key(documented: Documented) -> None:
    w = world(documented, TECH, providers__twelvedata_api_key="   ", **TWELVEDATA_US)

    summary = w.run()

    assert summary.sources["twelvedata"].not_fetched == {Reason.NO_API_KEY: 1}
    assert w.requests("twelvedata") == []


def two_bars(request: ProviderRequest) -> Response:
    """Today's bar of a session that may still be open, then Thursday's close."""
    if request.provider == "twelvedata" and request.path == "/time_series":
        body = (
            '{"meta":{"mic_code":"XNGS","currency":"USD"},"values":['
            '{"datetime":"2026-12-11","close":"9.99","volume":"1"},'
            '{"datetime":"2026-12-10","close":"215.30","volume":"1234500"}],'
            '"status":"ok"}'
        )
        return ok(body)
    return good_answers(request)


def test_a_bar_of_a_session_still_open_is_never_stored_as_its_close(
    documented: Documented,
) -> None:
    # 20:00 UTC on Friday: Nasdaq closes at 21:00
    w = world(
        documented,
        TECH,
        answers=two_bars,
        now=datetime(2026, 12, 11, 20, 0, tzinfo=UTC),
        **TWELVEDATA_US,
    )

    w.run()

    (stored,) = w.store.prices
    assert (stored.as_of, stored.close) == (date(2026, 12, 10), Decimal("215.30"))


def test_the_bar_of_a_closed_session_is_stored(documented: Documented) -> None:
    w = world(
        documented,
        TECH,
        answers=two_bars,
        now=datetime(2026, 12, 11, 21, 0, tzinfo=UTC),
        **TWELVEDATA_US,
    )

    w.run()

    # The history window comes with the price (spec 013): the sessions up to the newest
    # closed one are stored, and the newest is the current price
    newest = max(w.store.prices, key=lambda p: p.as_of)
    assert (newest.as_of, newest.close) == (date(2026, 12, 11), Decimal("9.99"))
    assert date(2026, 12, 12) not in {p.as_of for p in w.store.prices}


def test_a_price_in_another_currency_is_stored_nowhere(documented: Documented) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "twelvedata":
            return ok(td_body(currency="EUR"))
        return good_answers(request)

    w = world(documented, TECH, answers=answers, **TWELVEDATA_US)

    summary = w.run()

    assert w.store.prices == []
    assert summary.sources["twelvedata"].failed == 1
    assert w.store.stored_attempts[("instrument:2", "twelvedata")].reason is (
        Reason.CURRENCY_MISMATCH
    )


def test_one_failing_target_never_stops_the_others(documented: Documented) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return status(500)
        return good_answers(request)

    w = world(documented, BANK, TECH, answers=answers, **TWELVEDATA_US)

    summary = w.run()

    assert summary.sources["eodhd"].failed == 1
    assert summary.sources["twelvedata"].fetched == 1
    assert [p.instrument_id for p in w.store.prices] == [2]


def test_a_timeout_is_a_failure_with_its_reason(documented: Documented) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            raise TransportTimeout("timeout")
        return good_answers(request)

    w = world(documented, BANK, answers=answers)

    summary = w.run()

    assert summary.sources["eodhd"].failed == 1
    assert w.store.stored_attempts[("instrument:1", "eodhd")].reason is Reason.TIMEOUT


def test_one_attempt_is_saved_per_target_and_source(documented: Documented) -> None:
    w = world(documented, BANK, TECH, MOTORS, **TWELVEDATA_US)

    w.run()

    prices = {
        (a.subject, a.source)
        for a in w.store.saved_attempts
        # Split lists have their own subject (spec 034: fetched for holdings)
        if a.source != "frankfurter" and not a.subject.startswith("splits:")
    }
    assert prices == {
        ("instrument:1", "eodhd"),
        ("instrument:2", "twelvedata"),
        ("instrument:4", "twelvedata"),
    }
    for attempt in w.store.saved_attempts:
        assert attempt.attempted_at == NOW


def test_a_value_is_stored_as_given_and_never_moved_to_another_date(
    documented: Documented,
) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return ok(eod_body("160.100", day="2026-12-08"))
        return good_answers(request)

    w = world(documented, BANK, answers=answers)

    w.run()

    (point,) = w.store.prices
    assert str(point.close) == "160.100"
    assert point.as_of == date(2026, 12, 8)
    assert point.retrieved_at == NOW
    assert point.adjusted is False


def test_the_same_answer_is_stored_once(documented: Documented) -> None:
    w = world(documented, BANK)
    w.run()
    w.clock.advance(timedelta(days=2))  # a session has closed since

    summary = w.run()

    assert len(w.store.prices) == 1
    assert summary.sources["eodhd"].unchanged == 1


def test_a_past_instrument_and_an_unused_one_get_no_request(
    documented: Documented,
) -> None:
    past = instrument(BANK, instrument_id=9, held=False)
    w = world(documented, past)

    w.run()

    assert w.requests("eodhd") == []
    assert w.store.prices == []


def test_build_targets_gives_each_instrument_once_in_its_group(
    documented: Documented,
) -> None:
    w = world(documented)
    benchmark = instrument(
        TECH, instrument_id=5, held=False, benchmark_markets=("XNAS",)
    )
    watched = instrument(THEME, instrument_id=6, held=False, on_watchlist=True)
    both = instrument(BANK, instrument_id=7, benchmark_markets=("XCSE",))

    targets = build_targets([watched, benchmark, both, BANK, TECH], w.config)

    groups = {t.instrument_id: t.group for t in targets}
    assert groups == {
        6: Group.WATCHLIST,
        5: Group.BENCHMARK,
        7: Group.HOLDING,
        1: Group.HOLDING,
        2: Group.HOLDING,
    }
    assert {t.instrument_id: t.source for t in targets}[1] == "eodhd"


def test_conflicting_overrides_make_a_conflict_and_give_no_symbol(
    documented: Documented,
) -> None:
    w = world(
        documented,
        instrument_overrides__instruments=[
            {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "A.CO"}},
            {"match": {"name": BANK.name}, "symbols": {"eodhd": "B.CO"}},
        ],
    )

    (target,) = build_targets([BANK], w.config)

    assert target.override_conflicts == {"eodhd"}
    assert target.override_for("eodhd") is None
    assert target.symbol_overrides == {}


def test_the_update_logs_counts_and_durations_only(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(documented, BANK, TECH, **TWELVEDATA_US)

    with caplog.at_level(logging.INFO):
        w.run()

    events = [r for r in caplog.records if r.getMessage() == "market_data_updated"]
    assert {r.provider for r in events} == {"frankfurter", "eodhd", "twelvedata"}  # type: ignore[attr-defined]
    for record in events:
        assert isinstance(record.fetched, int)  # type: ignore[attr-defined]
        assert isinstance(record.duration_ms, int)  # type: ignore[attr-defined]
        text = record.getMessage() + repr(vars(record))
        for private in (BANK.isin, "SYN.CO", "160.10", "215.30"):
            assert private not in text


# US10: each provider finds its own symbol

NO_OVERRIDES: dict[str, Any] = {"instrument_overrides__instruments": []}


def searched(documented: Documented, *inputs: Any, **kwargs: Any) -> World:
    return World(documented, inputs=inputs, **{**NO_OVERRIDES, **kwargs})


def test_a_search_gives_the_symbol_which_is_stored_and_used(
    documented: Documented,
) -> None:
    w = searched(
        documented,
        BANK,
        answers=with_searches({"eodhd": eod_search_body(("SYN", "CO", "DKK"))}),
    )

    summary = w.run()

    assert [r.path for r in w.price_requests("eodhd")] == [
        "/search/DK0000000019",
        "/eod/SYN.CO",
    ]
    stored = w.store.symbols[(1, "eodhd")]
    assert (stored.symbol, stored.listing_currency, stored.origin) == (
        "SYN.CO",
        "DKK",
        "search",
    )
    assert summary.sources["eodhd"].fetched == 1
    # The search is a request, and so is the split list of a holding (spec 034)
    assert summary.sources["eodhd"].requests == 3


def test_a_stored_symbol_is_used_without_a_search(documented: Documented) -> None:
    w = searched(documented, BANK)
    w.store.save_symbol(1, "eodhd", "SYN.CO", "DKK", "search", NOW)

    w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]


def test_an_override_beats_a_stored_symbol_and_no_search_is_sent(
    documented: Documented,
) -> None:
    w = world(documented, BANK)
    w.store.save_symbol(1, "eodhd", "OLD.CO", "DKK", "search", NOW)

    w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]


def test_removing_the_override_falls_back_to_the_stored_symbol(
    documented: Documented,
) -> None:
    w = searched(documented, BANK)
    w.store.save_symbol(1, "eodhd", "OLD.CO", "DKK", "search", NOW)

    w.run()

    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/OLD.CO"]


def test_listings_elsewhere_give_symbol_not_found_and_nothing_is_stored(
    documented: Documented,
) -> None:
    w = searched(
        documented,
        BANK,
        answers=with_searches(
            {"eodhd": eod_search_body(("SYN", "F", "EUR"), ("SYN", "CO", "EUR"))}
        ),
    )

    summary = w.run()

    assert w.store.symbols == {}
    assert w.store.prices == []
    assert summary.sources["eodhd"].failed == 1
    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert (attempt.state, attempt.reason) == (
        FetchState.FAILED,
        Reason.SYMBOL_NOT_FOUND,
    )
    assert [r.path for r in w.requests("eodhd")] == ["/search/DK0000000019"]


def test_two_matching_listings_are_ambiguous_and_nothing_is_guessed(
    documented: Documented,
) -> None:
    w = searched(
        documented,
        BANK,
        answers=with_searches(
            {"eodhd": eod_search_body(("SYN", "CO", "DKK"), ("SYNB", "CO", "DKK"))}
        ),
    )

    w.run()

    assert w.store.symbols == {}
    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert attempt.reason is Reason.AMBIGUOUS_SYMBOL


def test_two_overrides_with_different_symbols_are_ambiguous_with_no_request(
    documented: Documented,
) -> None:
    w = World(
        documented,
        inputs=[BANK],
        instrument_overrides__instruments=[
            {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "A.CO"}},
            {"match": {"name": BANK.name}, "symbols": {"eodhd": "B.CO"}},
        ],
    )

    w.run()

    assert w.requests("eodhd") == []
    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert attempt.reason is Reason.AMBIGUOUS_SYMBOL


def test_a_failed_search_is_not_repeated_until_the_reference_ttl_passes(
    documented: Documented,
) -> None:
    w = searched(documented, BANK, answers=with_searches({"eodhd": "[]"}))
    w.run()
    first = len(w.requests("eodhd"))

    w.clock.advance(timedelta(days=3))
    summary = w.run()

    assert len(w.requests("eodhd")) == first  # nothing sent
    assert summary.sources["eodhd"].failed == 1  # but still reported
    days = w.config.reference_data_days
    w.clock.advance(timedelta(days=days))
    w.run()
    assert len(w.requests("eodhd")) == first + 1  # a new search


def test_a_changed_override_ends_the_back_off(documented: Documented) -> None:
    w = searched(documented, BANK, answers=with_searches({"eodhd": "[]"}))
    w.run()
    sent = len(w.price_requests("eodhd"))
    w.config = MarketDataConfig.from_settings(
        settings_with(
            documented,
            instrument_overrides__instruments=[
                {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "SYN.CO"}}
            ],
        )
    )

    w.run()

    assert [r.path for r in w.price_requests("eodhd")][sent:] == ["/eod/SYN.CO"]


# `import --retry-failed` (REQ-016d, REQ-016e, US10-AS8 and US10-AS9)


def test_a_failed_search_waits_when_only_an_override_exchange_or_type_changed(
    documented: Documented,
) -> None:
    # US10-AS8: 2 hours after the failure, reference_data_days is 7
    w = searched(documented, BANK, answers=with_searches({"eodhd": "[]"}))
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))
    w.config = MarketDataConfig.from_settings(
        settings_with(
            documented,
            instrument_overrides__instruments=[
                {"match": {"isin": BANK.isin}, "exchange": "XCSE", "type": "stock"}
            ],
        )
    )

    summary = w.run()

    assert len(w.requests("eodhd")) == sent
    assert summary.sources["eodhd"].failed == 1  # still reported


def test_retry_failed_sends_the_failed_search_again_within_the_wait(
    documented: Documented,
) -> None:
    w = searched(documented, BANK, answers=with_searches({"eodhd": "[]"}))
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))

    summary = w.run(retry_failed=True)

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/search/DK0000000019"]
    assert summary.sources["eodhd"].failed == 1
    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert attempt.attempted_at == w.clock.now()  # the new attempt replaces the old
    assert attempt.reason is Reason.SYMBOL_NOT_FOUND


def test_retry_failed_is_for_one_run_and_the_next_run_waits_from_the_new_attempt(
    documented: Documented,
) -> None:
    w = searched(documented, BANK, answers=with_searches({"eodhd": "[]"}))
    w.run()
    w.clock.advance(timedelta(days=5))
    w.run(retry_failed=True)
    sent = len(w.requests("eodhd"))

    w.clock.advance(timedelta(days=3))  # 8 days after the first, 3 after the retry
    w.run()
    assert len(w.requests("eodhd")) == sent

    w.clock.advance(timedelta(days=w.config.reference_data_days))
    w.run()
    assert len(w.requests("eodhd")) == sent + 1


def test_retry_failed_sends_a_price_that_was_not_found_again(
    documented: Documented,
) -> None:
    def not_found(request: ProviderRequest) -> Response:
        return (
            status(404) if request.path.startswith("/eod/") else good_answers(request)
        )

    w = world(documented, BANK, answers=not_found)
    w.run()
    assert w.store.stored_attempts[("instrument:1", "eodhd")].reason is Reason.NOT_FOUND
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))
    w.run()
    assert len(w.requests("eodhd")) == sent  # waits

    w.run(retry_failed=True)

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/eod/SYN.CO"]


def test_retry_failed_leaves_the_cache_rule_alone(documented: Documented) -> None:
    w = world(documented, BANK)
    w.run()
    sent = len(w.requests())
    w.clock.advance(timedelta(hours=1))

    summary = w.run(retry_failed=True)

    assert len(w.requests()) == sent  # an answer within the TTL is not fetched again
    assert summary.sources["eodhd"].unchanged == 1


def test_retry_failed_with_no_failed_attempt_does_what_a_plain_run_does(
    documented: Documented,
) -> None:
    plain = world(documented, BANK, TECH, UNROUTED, **euronext(documented))
    plain.run()
    retried = world(documented, BANK, TECH, UNROUTED, **euronext(documented))

    summary = retried.run(retry_failed=True)

    assert [(r.provider, r.path) for r in retried.requests()] == [
        (r.provider, r.path) for r in plain.requests()
    ]
    assert summary.sources["eodhd"].fetched == 1  # Copenhagen
    assert summary.sources["massive"].fetched == 1  # the US instrument


def test_retry_failed_keeps_the_budget_the_order_and_the_symbols(
    documented: Documented,
) -> None:
    held = instrument(BANK, instrument_id=1)
    watched = instrument(
        BANK, instrument_id=8, isin="DK0000000027", held=False, on_watchlist=True
    )
    w = searched(
        documented,
        watched,
        held,
        answers=with_searches({"eodhd": "[]"}),
        providers__eodhd__rate_limit={"requests": 3, "per": "day"},
    )
    w.run()  # two searches, in the order held then watched
    w.store.save_symbol(8, "eodhd", "KEEP.CO", "DKK", "search", NOW)
    w.clock.advance(timedelta(hours=2))

    summary = w.run(retry_failed=True)

    # Only one request is left in the day's budget: the holding goes first
    assert [r.path for r in w.requests("eodhd")] == [
        "/search/DK0000000019",  # the first run
        "/search/DK0000000027",
        "/search/DK0000000019",  # the retry: the holding first, then the budget is out
    ]
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}
    stored = w.store.symbols[(8, "eodhd")]
    assert stored.symbol == "KEEP.CO"  # not replaced


def test_overrides_hash_changes_with_the_symbols_and_not_with_their_order(
    documented: Documented,
) -> None:
    def hash_of(entries: list[dict[str, Any]]) -> str:
        config = MarketDataConfig.from_settings(
            settings_with(documented, instrument_overrides__instruments=entries)
        )
        return config.overrides_hash

    a = {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "A.CO"}}
    b = {"match": {"isin": TECH.isin}, "symbols": {"twelvedata": "B"}}

    assert hash_of([a, b]) == hash_of([b, a])
    assert hash_of([a]) != hash_of([b])
    assert hash_of([a]) != hash_of([])


def test_a_small_budget_runs_search_and_price_in_priority_order(
    documented: Documented,
) -> None:
    held = instrument(BANK, instrument_id=1)
    watched = instrument(
        BANK, instrument_id=8, isin="DK0000000027", held=False, on_watchlist=True
    )
    w = searched(
        documented,
        watched,
        held,
        answers=with_searches({"eodhd": eod_search_body(("SYN", "CO", "DKK"))}),
        providers__eodhd__rate_limit={"requests": 3, "per": "day"},
    )

    summary = w.run()

    paths = [r.path for r in w.requests("eodhd")]
    assert paths[:2] == ["/search/DK0000000019", "/eod/SYN.CO"]  # the holding first
    assert paths[2] == "/search/DK0000000027"
    # The watched instrument's search ran, its price did not fit
    attempt = w.store.stored_attempts[("instrument:8", "eodhd")]
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
    )
    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}


# US2: daily FX rates


def test_one_rate_is_fetched_for_each_currency_but_the_base(
    documented: Documented,
) -> None:
    w = world(documented)

    summary = w.run()

    assert [dict(r.parameters) for r in w.requests("frankfurter")] == [
        {"base": "USD", "symbols": "DKK"},
        {"base": "EUR", "symbols": "DKK"},
    ]
    rates = {(r.base, r.quote): r for r in w.store.rates}
    assert set(rates) == {("USD", "DKK"), ("EUR", "DKK")}  # no DKK to DKK
    assert str(rates[("USD", "DKK")].rate) == "6.8123"
    assert rates[("USD", "DKK")].as_of == date(2026, 12, 10)
    assert rates[("USD", "DKK")].source == "frankfurter"
    assert summary.sources["frankfurter"].fetched == 2


def test_the_rate_is_published_at_the_calendar_close(documented: Documented) -> None:
    w = world(documented)

    w.run()

    published = {r.published_at for r in w.store.rates}
    assert published == {
        datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    }  # the fake ECB close


def test_no_rate_is_inverted_or_crossed_or_moved_to_another_date(
    documented: Documented,
) -> None:
    w = world(documented)

    w.run()

    assert {(r.base, r.quote) for r in w.store.rates} <= {
        ("USD", "DKK"),
        ("EUR", "DKK"),
    }
    assert {r.as_of for r in w.store.rates} == {date(2026, 12, 10)}


def test_an_instrument_currency_outside_the_configured_currencies_fetches_no_rate(
    documented: Documented,
) -> None:
    sek = instrument(BANK, currency="SEK")
    w = world(documented, sek)

    w.run()

    assert all(
        r.parameters["base"] in {"USD", "EUR"} for r in w.requests("frankfurter")
    )


def test_a_failing_rate_does_not_stop_the_prices(documented: Documented) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "frankfurter":
            return status(500)
        return good_answers(request)

    w = world(documented, BANK, TECH, answers=answers, **TWELVEDATA_US)

    summary = w.run()

    assert summary.sources["frankfurter"].failed == 2
    assert w.store.rates == []
    assert summary.sources["eodhd"].fetched == 1
    assert summary.sources["twelvedata"].fetched == 1


def test_a_rate_is_not_fetched_again_before_a_new_ecb_day(
    documented: Documented,
) -> None:
    w = world(documented)
    w.run()
    sent = len(w.requests("frankfurter"))

    w.clock.advance(timedelta(hours=1))  # 13:00, before the 15:00 close
    w.run()

    assert len(w.requests("frankfurter")) == sent


# US7: benchmarks and the watchlist


def test_benchmarks_and_the_watchlist_are_fetched_after_holdings(
    documented: Documented,
) -> None:
    benchmark = instrument(
        MOTORS, instrument_id=5, held=False, benchmark_markets=("XNYS",)
    )
    watched = instrument(
        TECH, instrument_id=6, isin="US0000000028", held=False, on_watchlist=True
    )
    w = world(
        documented,
        watched,
        benchmark,
        TECH,
        **TWELVEDATA_US,
        instrument_overrides__instruments=[
            {"match": {"isin": TECH.isin}, "symbols": {"twelvedata": "HELD"}},
            {"match": {"isin": MOTORS.isin}, "symbols": {"twelvedata": "BENCH"}},
            {"match": {"isin": "US0000000028"}, "symbols": {"twelvedata": "WATCH"}},
        ],
    )

    w.run()

    symbols = [r.parameters["symbol"] for r in w.requests("twelvedata")]
    assert symbols == ["HELD", "BENCH", "WATCH"]
    assert {p.instrument_id for p in w.store.prices} == {2, 5, 6}


def test_a_held_and_watched_instrument_is_one_holding_target(
    documented: Documented,
) -> None:
    both = instrument(TECH, on_watchlist=True, benchmark_markets=("XNAS",))
    w = world(documented)

    (target,) = build_targets([both], w.config)

    assert target.group is Group.HOLDING


def test_an_unheld_watchlist_instrument_on_an_unrouted_market_is_no_source(
    documented: Documented,
) -> None:
    watched = instrument(UNROUTED, held=False, on_watchlist=True)
    w = world(documented, watched, **euronext(documented))

    summary = w.run()

    assert summary.sources[HOLDINGS_EXPORT].not_fetched == {Reason.NO_SOURCE: 1}
    assert [r for r in w.requests() if r.provider != "frankfurter"] == []


# Review findings of 2026-12-11 (T037)


def failing_price(request: ProviderRequest) -> Response:
    return status(404) if request.path.startswith("/eod/") else good_answers(request)


def test_a_market_the_routed_provider_does_not_serve_is_not_fetched_and_the_rest_goes_on(  # noqa: E501
    documented: Documented,
) -> None:
    # REQ-021: Twelve Data lists only Nasdaq and NYSE, so NYSE Arca is not a listing
    # it can name, and no symbol override can help: the source is missing for it. The
    # Copenhagen target after it is still priced
    arca = instrument(MOTORS, instrument_id=5, mic="ARCX", isin="US0000000028")
    w = world(
        documented,
        arca,
        BANK,
        providers__prices__routing={
            "ARCX": ["twelvedata"],
            "XCSE": ["eodhd"],
            "fallback": ["holdings_export"],
        },
        instrument_overrides__instruments=[
            {"match": {"isin": "US0000000028"}, "symbols": {"twelvedata": "SYNA"}},
            *SYMBOLS["instruments"],
        ],
    )

    summary = w.run()

    assert w.price_requests("twelvedata") == []
    attempt = w.store.stored_attempts[("instrument:5", "twelvedata")]
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        Reason.NO_SOURCE,
    )
    assert summary.sources["twelvedata"].not_fetched == {Reason.NO_SOURCE: 1}
    assert [r.path for r in w.price_requests("eodhd")] == ["/eod/SYN.CO"]
    assert {p.instrument_id for p in w.store.prices} == {1}


def retry_with_no_budget(documented: Documented) -> World:
    """Two failed searches, then a run for `--retry-failed` that has a request for one."""
    held = instrument(BANK, instrument_id=1)
    watched = instrument(
        BANK, instrument_id=8, isin="DK0000000027", held=False, on_watchlist=True
    )
    w = searched(
        documented,
        watched,
        held,
        answers=with_searches({"eodhd": "[]"}),
        providers__eodhd__rate_limit={"requests": 3, "per": "day"},
    )
    w.run()
    w.clock.advance(timedelta(hours=2))
    return w


def test_retry_failed_keeps_the_stored_attempt_of_a_failure_that_was_not_sent(
    documented: Documented,
) -> None:
    # REQ-016d and REQ-016e: only one request is left, so the watched instrument is
    # counted as not fetched but keeps its failed search, and with it its wait
    w = retry_with_no_budget(documented)
    first = w.store.stored_attempts[("instrument:8", "eodhd")]

    summary = w.run(retry_failed=True)

    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}
    assert w.store.stored_attempts[("instrument:8", "eodhd")] == first
    assert w.store.stored_attempts[("instrument:1", "eodhd")].attempted_at == (
        w.clock.now()
    )


def test_a_plain_run_after_a_retry_that_was_not_sent_still_waits(
    documented: Documented,
) -> None:
    w = retry_with_no_budget(documented)
    w.run(retry_failed=True)
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(days=1))  # a new budget, and 3 days into a wait of 7

    summary = w.run()

    assert len(w.requests("eodhd")) == sent
    assert summary.sources["eodhd"].failed == 2


def test_retry_failed_keeps_a_price_that_was_not_found_when_the_budget_is_out(
    documented: Documented,
) -> None:
    w = world(
        documented,
        BANK,
        answers=failing_price,
        providers__eodhd__rate_limit={"requests": 1, "per": "day"},
    )
    w.run()
    first = w.store.stored_attempts[("instrument:1", "eodhd")]
    w.clock.advance(timedelta(hours=2))

    summary = w.run(retry_failed=True)

    assert summary.sources["eodhd"].not_fetched == {Reason.RATE_LIMIT: 1}
    assert w.store.stored_attempts[("instrument:1", "eodhd")] == first


def test_a_price_that_was_not_found_stores_the_overrides_hash(
    documented: Documented,
) -> None:
    w = world(documented, BANK, answers=failing_price)

    w.run()

    attempt = w.store.stored_attempts[("instrument:1", "eodhd")]
    assert attempt.reason is Reason.NOT_FOUND
    assert attempt.overrides_hash == w.config.overrides_hash


def test_changed_symbols_end_the_wait_of_a_price_that_was_not_found(
    documented: Documented,
) -> None:
    w = world(documented, BANK, answers=failing_price)
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))
    w.run()
    assert len(w.requests("eodhd")) == sent  # unchanged entries: it waits
    w.config = MarketDataConfig.from_settings(
        settings_with(
            documented,
            instrument_overrides__instruments=[
                {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "OTHER.CO"}}
            ],
        )
    )

    w.run()

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/eod/OTHER.CO"]


def test_an_instrument_that_gains_a_symbol_override_is_tried_again(
    documented: Documented,
) -> None:
    w = searched(documented, BANK, answers=failing_price)
    w.store.save_symbol(1, "eodhd", "OLD.CO", "DKK", "search", NOW)
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))
    w.config = MarketDataConfig.from_settings(
        settings_with(
            documented,
            instrument_overrides__instruments=[
                {"match": {"isin": BANK.isin}, "symbols": {"eodhd": "SYN.CO"}}
            ],
        )
    )

    w.run()

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/eod/SYN.CO"]


def test_an_override_that_was_there_when_the_price_failed_does_not_end_the_wait(
    documented: Documented,
) -> None:
    w = world(documented, BANK, answers=failing_price)  # BANK has an override
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.advance(timedelta(hours=2))

    w.run()

    assert len(w.requests("eodhd")) == sent


# The cache rule against the close (REQ-019)


def fx_on(day: str) -> Any:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "frankfurter":
            return ok(fx_body(request.parameters["base"], "6.8123", day=day))
        return good_answers(request)

    return answers


def test_a_rate_retrieved_before_the_ecb_close_is_fetched_again_after_it(
    documented: Documented,
) -> None:
    w = world(documented)  # 12:00 UTC, and the fake ECB closes at 15:00
    w.run()
    sent = len(w.requests("frankfurter"))

    w.clock.advance(timedelta(hours=3, minutes=30))  # 15:30, within the TTL of 12 hours
    w.run()

    assert len(w.requests("frankfurter")) == sent + 2  # both pairs


def test_a_rate_that_still_gives_the_previous_day_after_the_close_is_asked_again(
    documented: Documented,
) -> None:
    # "Provider late after the close": 16:30 UTC, the 11th is closed, the rate says 10th
    w = world(documented, now=datetime(2026, 12, 11, 16, 30, tzinfo=UTC))
    w.run()
    sent = len(w.requests("frankfurter"))

    w.clock.advance(timedelta(minutes=30))
    w.run()

    assert len(w.requests("frankfurter")) == sent + 2


def test_a_rate_that_gives_the_latest_session_is_not_asked_again(
    documented: Documented,
) -> None:
    w = world(
        documented,
        now=datetime(2026, 12, 11, 16, 30, tzinfo=UTC),
        answers=fx_on("2026-12-11"),
    )
    w.run()
    sent = len(w.requests("frankfurter"))

    w.clock.advance(timedelta(minutes=30))
    w.run()

    assert len(w.requests("frankfurter")) == sent


def price_on(day: str) -> Any:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(eod_body(day=day))
        return fx_on(day)(request)

    return answers


AFTER_CLOSE = datetime(2026, 12, 11, 16, 30, tzinfo=UTC)  # XCSE closed at 16:00


def test_a_price_that_still_gives_the_previous_session_is_asked_again(
    documented: Documented,
) -> None:
    w = world(documented, BANK, now=AFTER_CLOSE, answers=price_on("2026-12-10"))
    w.run()
    sent = len(w.requests("eodhd"))

    w.clock.advance(timedelta(minutes=30))  # within the TTL, and no new close
    summary = w.run()

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/eod/SYN.CO"]
    assert summary.sources["eodhd"].unchanged == 1  # the same value again


def test_a_price_that_gives_the_latest_session_is_not_asked_again(
    documented: Documented,
) -> None:
    w = world(documented, BANK, now=AFTER_CLOSE, answers=price_on("2026-12-11"))
    w.run()
    sent = len(w.requests("eodhd"))

    w.clock.advance(timedelta(minutes=30))
    w.run()

    assert len(w.requests("eodhd")) == sent


def test_a_weekend_after_a_friday_close_asks_for_nothing(
    documented: Documented,
) -> None:
    # The latest closed session is Friday's, which is what is stored
    w = world(documented, BANK, now=AFTER_CLOSE, answers=price_on("2026-12-11"))
    w.run()
    sent = len(w.requests())

    w.clock.advance(timedelta(hours=10))  # Saturday 02:30 UTC
    w.run()

    assert len(w.requests()) == sent


def without_xetr_calendar(documented: Documented) -> dict[str, Any]:
    """Settings in which Xetra has no calendar, and eodhd prices the unrouted markets,
    with a symbol for the made-up ETF."""
    calendars = dict(documented["markets"]["exchange_calendars"])
    del calendars["XETR"]
    return {
        "markets__exchange_calendars": calendars,
        "markets__tracked_only_markets": [],
        "providers__prices__routing": {"XCSE": ["eodhd"], "fallback": ["eodhd"]},
        "instrument_overrides__instruments": [
            {"match": {"isin": THEME.isin}, "symbols": {"eodhd": "SYNE.XETRA"}}
        ],
    }


def test_a_market_with_no_calendar_keeps_the_plain_ttl_rule(
    documented: Documented,
) -> None:
    w = world(
        documented,
        THEME,
        now=AFTER_CLOSE,
        answers=price_on("2026-12-10"),
        **without_xetr_calendar(documented),
    )
    w.run()
    sent = len(w.requests("eodhd"))

    w.clock.advance(timedelta(hours=1))
    w.run()

    assert len(w.requests("eodhd")) == sent


def test_a_market_with_no_calendar_takes_yesterday_as_the_newest_date(
    documented: Documented,
) -> None:
    # "A session still open": without a calendar the close cannot be known. 23:30 UTC
    # on 11 December is 00:30 on the 12th in Copenhagen, the settings' time zone, so
    # yesterday there is the 11th (in UTC it would be the 10th)
    def answers(request: ProviderRequest) -> Response:
        if request.path.startswith("/eod/"):
            return ok(
                '[{"date":"2026-12-10","close":160.10,"volume":1},'
                '{"date":"2026-12-11","close":9.99,"volume":1},'
                '{"date":"2026-12-12","close":1.00,"volume":1}]'
            )
        return good_answers(request)

    w = world(
        documented,
        THEME,
        now=datetime(2026, 12, 11, 23, 30, tzinfo=UTC),
        answers=answers,
        **without_xetr_calendar(documented),
    )

    w.run()

    newest = max(w.store.prices, key=lambda p: p.as_of)
    assert (newest.as_of, newest.close) == (date(2026, 12, 11), Decimal("9.99"))
    assert date(2026, 12, 12) not in {p.as_of for p in w.store.prices}


def test_a_newer_price_from_another_source_does_not_make_the_routed_one_current(
    documented: Documented,
) -> None:
    # REQ-019 counts the routed provider's own prices: a holdings-export point of the
    # latest session, from before a routing change, leaves the late provider due
    w = world(documented, BANK, now=AFTER_CLOSE, answers=price_on("2026-12-10"))
    w.run()
    sent = len(w.requests("eodhd"))
    (late,) = w.store.prices
    w.store.prices.append(
        replace(late, as_of=date(2026, 12, 11), source=HOLDINGS_EXPORT)
    )

    w.clock.advance(timedelta(minutes=30))  # within the TTL, and no new close
    w.run()

    assert [r.path for r in w.requests("eodhd")][sent:] == ["/eod/SYN.CO"]


# The price request asks for the whole history window (spec 013, T010)

RECORDINGS = Path(__file__).parents[1] / "fixtures/synthetic/recordings/providers/eodhd"
REFERENCE = (
    Path(__file__).parents[1] / "fixtures/synthetic/technicals/reference-series.json"
)
# The weekday of the reference series that had no session: a holiday of the calendar
MISSING_SESSION = date(2026, 4, 2)


def recorded(scenario: str) -> tuple[dict[str, str], str]:
    """The request parameters and the body of a recording of the window answer."""
    found = json.loads((RECORDINGS / scenario / "eod.json").read_text("utf-8"))
    return found["request"]["parameters"], found["responses"][0]["body"]


def window_answers(scenario: str) -> Any:
    _, body = recorded(scenario)

    def answers(request: ProviderRequest) -> Response:
        if request.path.startswith("/eod/"):
            return ok(body)
        return good_answers(request)

    return answers


def history_world(
    documented: Documented, scenario: str, *inputs: Any, **kwargs: Any
) -> World:
    kwargs.setdefault("holidays", {"XCSE": [MISSING_SESSION]})
    kwargs.setdefault("answers", window_answers(scenario))
    return world(documented, *inputs, **kwargs)


def test_a_full_history_stores_the_newest_260_sessions_as_given_and_is_complete(
    documented: Documented,
) -> None:
    # US1-AS1: 300 bars come back, and the window of 260 sessions is stored
    parameters, _ = recorded("history-full")
    w = history_world(documented, "history-full", BANK)

    summary = w.run()

    (request,) = w.price_requests("eodhd")
    assert dict(request.parameters) == parameters  # from the 260th session back
    stored = w.store.bars(1, "eodhd", None)
    assert len(stored) == 260
    assert stored[0].as_of == date.fromisoformat(parameters["from"])
    assert stored[-1].as_of == date(2026, 12, 10)
    assert all(p.source == "eodhd" for p in stored)
    assert all(p.retrieved_at == NOW for p in stored)
    assert all(p.high is not None and p.low is not None for p in stored)
    assert all(p.volume is not None and p.volume_adjusted for p in stored)
    assert all(p.adjusted is False for p in stored)
    assert summary.sources["eodhd"].fetched == 1
    state = w.history_store.states[(1, "eodhd")]
    assert (state.state, state.sessions, state.reason) == (
        HistoryState.COMPLETE,
        260,
        None,
    )
    assert (state.oldest, state.newest) == (stored[0].as_of, date(2026, 12, 10))
    assert state.asked_from == stored[0].as_of
    assert summary.history["eodhd"].backfilled == 1


def test_the_bars_are_stored_with_the_close_time_of_their_session(
    documented: Documented,
) -> None:
    w = history_world(documented, "history-full", BANK)

    w.run()

    by_day = {p.as_of: p for p in w.store.prices}
    assert by_day[date(2026, 12, 10)].published_at == datetime(
        2026, 12, 10, 16, 0, tzinfo=UTC
    )
    assert by_day[date(2026, 12, 9)].published_at == datetime(
        2026, 12, 9, 16, 0, tzinfo=UTC
    )


def test_the_same_answer_again_stores_nothing_and_asks_nothing(
    documented: Documented,
) -> None:
    w = history_world(documented, "history-full", BANK)
    w.run()
    stored = len(w.store.prices)

    summary = w.run()

    assert len(w.price_requests("eodhd")) == 1
    assert len(w.store.prices) == stored
    assert summary.sources["eodhd"].unchanged == 1
    assert summary.history["eodhd"].backfilled == 0


def test_a_short_history_is_limited_and_never_asked_for_again(
    documented: Documented,
) -> None:
    # US1-AS7: 249 bars for a 260-session request
    parameters, _ = recorded("history-short")
    w = history_world(documented, "history-short", BANK)

    summary = w.run()

    stored = w.store.bars(1, "eodhd", None)
    assert len(stored) == 249
    state = w.history_store.states[(1, "eodhd")]
    assert (state.state, state.sessions) == (HistoryState.LIMITED, 249)
    assert state.oldest == stored[0].as_of
    assert state.oldest > date.fromisoformat(parameters["from"])
    assert summary.history["eodhd"].backfilled == 1

    # Later: the price is not due, so nothing is sent for the older sessions
    w.run()
    assert len(w.price_requests("eodhd")) == 1

    # A later session asks for the whole window again, at the cost of the price request
    w.clock.advance(timedelta(days=3))
    w.run()
    later = w.price_requests("eodhd")[1:]
    assert len(later) == 1
    assert later[0].parameters["from"] > parameters["from"]
    state = w.history_store.states[(1, "eodhd")]
    assert state.state is HistoryState.LIMITED
    assert w.history_store.states[(1, "eodhd")].asked_from == date.fromisoformat(
        parameters["from"]
    )


def test_an_instrument_routed_to_the_holdings_export_gets_no_history_request(
    documented: Documented,
) -> None:
    # US1-AS8: Euronext has no price provider by default
    w = history_world(documented, "history-full", UNROUTED, **euronext(documented))
    w.store.holdings_prices[3] = HoldingsPrice(
        Decimal("101.25"), "EUR", date(2026, 12, 9), NOW
    )

    summary = w.run()

    assert [r for r in w.requests() if r.provider != "frankfurter"] == []
    state = w.history_store.states[(3, HOLDINGS_EXPORT)]
    assert (state.state, state.sessions) == (HistoryState.NO_SOURCE, 0)
    assert summary.history == {}  # not a provider


@pytest.mark.parametrize(
    ("answer", "state", "reason"),
    [
        (TransportTimeout(), HistoryState.FAILED, Reason.TIMEOUT),
        (status(500), HistoryState.FAILED, Reason.HTTP_ERROR),
        (status(401), HistoryState.FAILED, Reason.UNAUTHORISED),
        (status(404), HistoryState.FAILED, Reason.NOT_FOUND),
        (ok("not json"), HistoryState.FAILED, Reason.INVALID_RESPONSE),
        (
            ok('[{"date":"2026-12-10","close":5,"high":4,"low":3}]'),
            HistoryState.FAILED,
            Reason.INVALID_RESPONSE,
        ),
        (status(429), HistoryState.PENDING, Reason.RATE_LIMIT),
    ],
)
def test_a_failed_history_request_stores_no_bar_and_the_others_continue(
    documented: Documented, answer: Any, state: HistoryState, reason: Reason
) -> None:
    # US1-AS10: the slice 4 rules for each failure apply
    def answers(request: ProviderRequest) -> Response | Exception:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return answer
        return good_answers(request)

    w = world(documented, BANK, TECH, answers=answers, **TWELVEDATA_US)

    summary = w.run()

    assert [p.instrument_id for p in w.store.prices] != []
    assert {p.instrument_id for p in w.store.prices} == {2}  # TECH, at Twelve Data
    stored = w.history_store.states[(1, "eodhd")]
    assert (stored.state, stored.reason, stored.sessions) == (state, reason, 0)
    assert w.history_store.states[(2, "twelvedata")].state is HistoryState.LIMITED
    assert summary.sources["twelvedata"].fetched == 1


def test_a_provider_without_a_key_leaves_the_history_pending(
    documented: Documented,
) -> None:
    w = history_world(documented, "history-full", BANK, keys=("twelvedata",))

    summary = w.run()

    state = w.history_store.states[(1, "eodhd")]
    assert (state.state, state.reason) == (HistoryState.PENDING, Reason.NO_API_KEY)
    assert summary.history["eodhd"].pending == {Reason.NO_API_KEY: 1}


def test_a_market_the_provider_cannot_name_has_no_source(
    documented: Documented,
) -> None:
    w = history_world(
        documented,
        "history-full",
        THEME,
        providers__prices__routing={"XCSE": ["eodhd"], "fallback": ["twelvedata"]},
    )

    w.run()

    state = w.history_store.states[(3, "twelvedata")]
    assert (state.state, state.reason) == (HistoryState.NO_SOURCE, Reason.NO_SOURCE)


def test_a_market_with_no_calendar_asks_from_a_count_of_days(
    documented: Documented,
) -> None:
    w = world(documented, THEME, **without_xetr_calendar(documented))

    w.run()

    (request,) = w.price_requests("eodhd")
    # 260 sessions are at most 260 * 7 / 5 days and two weeks to spare
    assert date.fromisoformat(request.parameters["from"]) == date(
        2026, 12, 10
    ) - timedelta(days=260 * 7 // 5 + 14)


# The rate history step (spec 034, REQ-004)


def test_a_failing_rate_history_leaves_the_rest_of_the_update_and_no_attention(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    found = world(documented, BANK)

    def broken() -> date:
        raise RuntimeError("synthetic")

    found.store.first_transaction_date = broken

    with caplog.at_level(logging.INFO):
        summary = found.run()

    assert summary.rate_history_failed
    assert summary.rate_history == ()
    assert [f.source for f in found.store.prices] == ["eodhd"]
    assert not summary.needs_attention
