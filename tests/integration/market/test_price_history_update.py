"""Histories and split lists through the market data update on a real PostgreSQL, with
recorded answers and a frozen clock (spec 013, US1).

Every instrument, symbol, price and split is made up. Nothing here reads the network.
"""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import FetchAttempt
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    PricePoint,
    Reason,
)
from agentic_investment_research.domain.market.technicals import (
    HistoryState,
    IndicatorSpec,
)
from agentic_investment_research.infrastructure.database.price_history import (
    PostgresPriceHistoryStore,
)
from tests.integration.market.test_market_data_update import (
    base,  # noqa: F401  (a fixture)
    seed,
    symbols_for,
    world,
)
from tests.integration.portfolio.test_ledger import connected
from tests.paths import TESTS
from tests.support.market_data_fakes import ok
from tests.support.market_data_harness import NOW, World, good_answers

RECORDINGS = TESTS / "fixtures/synthetic/recordings/providers/eodhd"
THURSDAY = date(2026, 12, 10)


def body_of(scenario: str, name: str) -> str:
    found = json.loads((RECORDINGS / scenario / name).read_text("utf-8"))
    return str(found["responses"][0]["body"])


def recorded_answers(history: str, splits: str = "splits-empty") -> Any:
    """Every EODHD instrument gets the same recorded window and split list."""
    window = body_of(history, "eod.json")
    listed = body_of(splits, "splits.json")

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(window)
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(listed)
        return good_answers(request)

    return answers


def limit(requests: int) -> dict[str, Any]:
    return {"providers__eodhd__rate_limit": {"requests": requests, "per": "day"}}


def adjusted(**kwargs: Any) -> dict[str, Any]:
    return {"technicals__use_adjusted_prices": True, **kwargs}


def paths(w: World) -> list[str]:
    return [r.path for r in w.requests("eodhd")]


def bars_of(db: DatabaseSettings, instrument_id: int) -> list[tuple[date, bool]]:
    with connected(db) as connection:
        return [
            (row[0], row[1])
            for row in connection.execute(
                "select as_of, volume_adjusted from price_points "
                "where instrument_id = %s order by as_of",
                (instrument_id,),
            ).fetchall()
        ]


def states(db: DatabaseSettings) -> dict[int, Any]:
    return {
        number: found
        for (number, _), found in PostgresPriceHistoryStore(db).history_states().items()
    }


def split_events(db: DatabaseSettings) -> list[tuple[int, date]]:
    with connected(db) as connection:
        return [
            (row[0], row[1])
            for row in connection.execute(
                "select l.instrument_id, e.ex_date from split_events e "
                "join split_lists l on l.id = e.split_list_id order by 1, 2"
            ).fetchall()
        ]


def make_current(w: World, ids: list[int]) -> None:
    """After slice 4: the latest session's price fetched an hour ago, nothing else."""
    before = NOW - timedelta(hours=1)
    for number in ids:
        w.store.add_price(
            PricePoint(
                instrument_id=number,
                as_of=THURSDAY,
                close=Decimal("154.88"),
                volume=4014,  # as the recorded bar of the day has it: no split
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=before,
                published_at=datetime(2026, 12, 10, 16, 0, tzinfo=UTC),
            )
        )
        w.store.save_attempt(
            FetchAttempt(
                f"instrument:{number}",
                "eodhd",
                before,
                FetchState.FETCHED,
                None,
                before,
            )
        )


def test_a_first_update_stores_the_window_and_the_split_list(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS1: 300 bars come back, the newest 260 sessions are stored, and the split
    # list comes with one more request
    ids = seed(settings, held=1)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full", "splits-forward"),
        **symbols_for(1),
        **adjusted(),
    )

    w.run()

    assert paths(w) == ["/eod/S1.CO", "/splits/S1.CO"]
    stored = bars_of(settings, ids["holding"][0])
    assert len(stored) == 260
    assert stored[-1][0] == THURSDAY
    assert all(adjusted_volume for _, adjusted_volume in stored)
    state = states(settings)[ids["holding"][0]]
    assert (state.state, state.sessions) == (HistoryState.COMPLETE, 260)
    assert state.oldest == stored[0][0]
    assert split_events(settings) == [(ids["holding"][0], date(2026, 7, 24))]


def test_twenty_requests_for_ten_instruments_fill_every_history(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS2: 10 prices with their windows, then 10 split lists
    ids = seed(settings, held=10)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(10),
        **adjusted(**limit(20)),
    )

    summary = w.run()

    assert len(paths(w)) == 20
    assert paths(w)[:10] == [f"/eod/S{n}.CO" for n in range(1, 11)]
    assert paths(w)[10:] == [f"/splits/S{n}.CO" for n in range(1, 11)]
    found = states(settings)
    assert {found[each].state for each in ids["holding"]} == {HistoryState.COMPLETE}
    assert summary.history["eodhd"].pending == {}


def test_fifteen_instruments_leave_ten_pending_and_never_pass_the_limit(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS3 and SC-001: the request count never goes above the limit
    ids = seed(settings, held=15)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(15),
        **adjusted(**limit(20)),
    )

    summary = w.run()

    assert len(paths(w)) == 20
    assert paths(w)[15:] == [f"/splits/S{n}.CO" for n in range(1, 6)]
    found = states(settings)
    pending = [
        each for each in ids["holding"] if found[each].state is HistoryState.PENDING
    ]
    assert len(pending) == 10
    assert {found[each].reason for each in pending} == {Reason.RATE_LIMIT}
    assert summary.history["eodhd"].pending == {Reason.RATE_LIMIT: 10}
    assert summary.needs_attention


def test_after_slice_4_the_budget_goes_to_holdings_and_the_benchmark_first(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS4 and US1-AS5: 8 requests, then the Saturday finishes the rest
    ids = seed(settings, held=3, benchmark=1, watch=2)
    everyone = [n for group in ids.values() for n in group]
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(6),
        **adjusted(**limit(8)),
    )
    make_current(w, everyone)

    summary = w.run()

    assert paths(w) == [
        path for n in (1, 2, 3, 4) for path in (f"/eod/S{n}.CO", f"/splits/S{n}.CO")
    ]
    found = states(settings)
    assert {found[each].state for each in everyone[:4]} == {HistoryState.COMPLETE}
    assert {found[each].state for each in everyone[4:]} == {HistoryState.PENDING}
    assert summary.history["eodhd"].pending == {Reason.RATE_LIMIT: 2}
    sent = len(paths(w))

    # Saturday: Friday's close is stored for everyone, so no price is due
    w.clock.set(datetime(2026, 12, 12, 12, 0, tzinfo=UTC))
    after = datetime(2026, 12, 12, 8, 0, tzinfo=UTC)
    for number in everyone:
        w.store.add_price(
            PricePoint(
                instrument_id=number,
                as_of=date(2026, 12, 11),
                close=Decimal("101"),
                volume=4000,
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=after,
                published_at=datetime(2026, 12, 11, 16, 0, tzinfo=UTC),
            )
        )
        w.store.save_attempt(
            FetchAttempt(
                f"instrument:{number}", "eodhd", after, FetchState.FETCHED, None, after
            )
        )

    again = w.run()

    assert paths(w)[sent:] == [
        path for n in (5, 6) for path in (f"/eod/S{n}.CO", f"/splits/S{n}.CO")
    ]
    assert {found.state for found in states(settings).values()} == {
        HistoryState.COMPLETE
    }
    assert again.history["eodhd"].pending == {}


def test_a_short_answer_is_stored_as_limited_and_not_asked_for_again(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS7: 249 bars for 260 sessions
    ids = seed(settings, held=1)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-short"),
        **symbols_for(1),
        **adjusted(),
    )

    w.run()

    found = states(settings)[ids["holding"][0]]
    assert (found.state, found.sessions) == (HistoryState.LIMITED, 249)
    assert len(bars_of(settings, ids["holding"][0])) == 249
    sent = len(paths(w))

    w.run()  # the same day: nothing is due

    assert len(paths(w)) == sent


def test_an_update_that_stopped_resumes_with_what_is_left(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US1-AS9: the budget ended the first update after 4 of 5 prices
    ids = seed(settings, held=5)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(5),
        **adjusted(**limit(4)),
    )
    w.run()
    first = paths(w)
    assert first == [f"/eod/S{n}.CO" for n in range(1, 5)]
    found = states(settings)
    assert {found[each].state for each in ids["holding"]} == {HistoryState.PENDING}
    assert len(bars_of(settings, ids["holding"][0])) == 260  # kept while pending

    # A new window of the budget, as a later run has: the 4 prices are current, so only
    # the fifth is asked for, then the split lists in the priority order, 3 of them
    with connected(settings) as connection:
        connection.execute("delete from request_windows")
    w.run()

    later = paths(w)[len(first) :]
    assert later == ["/eod/S5.CO"] + [f"/splits/S{n}.CO" for n in range(1, 4)]
    found = states(settings)
    assert {found[each].state for each in ids["holding"][:3]} == {HistoryState.COMPLETE}
    assert {found[each].state for each in ids["holding"][3:]} == {HistoryState.PENDING}


@pytest.mark.parametrize("scenario", ["history-full", "history-short"])
def test_the_stored_bars_are_never_changed_by_a_second_answer(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
    scenario: str,
) -> None:
    ids = seed(settings, held=1)
    w = world(
        base,
        settings,
        answers=recorded_answers(scenario),
        **symbols_for(1),
        **adjusted(),
    )
    w.run()
    first = bars_of(settings, ids["holding"][0])
    w.clock.set(NOW + timedelta(days=2))
    w.run()

    assert bars_of(settings, ids["holding"][0])[: len(first)] == first


def test_a_complete_history_costs_one_request_a_day_as_in_slice_4(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US2-AS2 and SC-009: backfill adds one request, the split list; later days none
    ids = seed(settings, held=2)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(2),
        **adjusted(),
    )
    w.run()
    assert len(paths(w)) == 4  # 2 prices and 2 split lists
    sent = len(paths(w))

    w.clock.set(datetime(2026, 12, 11, 17, 0, tzinfo=UTC))  # Friday has closed
    w.run()

    assert paths(w)[sent:] == ["/eod/S1.CO", "/eod/S2.CO"]  # slice 4's count
    assert len(bars_of(settings, ids["holding"][0])) == 260  # nothing stored twice


def test_a_planted_split_is_caught_with_one_split_list_request(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # SC-008: the provider rewrites the volumes before the ex-date; one request follows
    ids = seed(settings, held=1)
    window = [
        body_of("history-full", "eod.json"),
        body_of("history-after-split", "eod.json"),
    ]
    lists = [
        body_of("splits-empty", "splits.json"),
        body_of("splits-forward", "splits.json"),
    ]

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(window[0] if len(window) == 2 else window[-1])
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(lists[0] if len(lists) == 2 else lists[-1])
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(1), **adjusted())
    w.run()
    assert split_events(settings) == []
    window.pop(0)
    lists.pop(0)
    sent = len(paths(w))
    w.clock.set(datetime(2026, 12, 11, 17, 0, tzinfo=UTC))

    w.run()

    assert paths(w)[sent:] == ["/eod/S1.CO", "/splits/S1.CO"]
    assert split_events(settings) == [(ids["holding"][0], date(2026, 7, 24))]
    with connected(settings) as connection:
        row = connection.execute(
            "select count(*) from price_points where instrument_id = %s and as_of = %s",
            (ids["holding"][0], date(2026, 7, 23)),
        ).fetchone()
    assert row is not None and row[0] == 2  # the old bar and the rewritten one


def test_every_stored_unavailable_value_has_no_number(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US4-AS9: after a full update on short histories, nothing unavailable has a value
    seed(settings, held=2)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-short"),
        **symbols_for(2),
        **adjusted(technicals__history_days=260),
    )

    summary = w.run()

    with connected(settings) as connection:
        unavailable = connection.execute(
            "select count(*), count(value), count(reason) from indicator_values "
            "where status = 'unavailable'"
        ).fetchone()
        ok = connection.execute(
            "select count(*), count(reason) from indicator_values where status = 'ok'"
        ).fetchone()
    assert unavailable is not None and ok is not None
    assert unavailable[0] > 0
    assert unavailable[1] == 0  # no number, not even 0
    assert unavailable[2] == unavailable[0]  # each has its reason
    assert ok[0] > 0 and ok[1] == 0
    assert summary.indicators["eodhd"].unavailable == unavailable[0]


def indicator_rows(db: DatabaseSettings) -> int:
    with connected(db) as connection:
        row = connection.execute("select count(*) from indicator_values").fetchone()
    assert row is not None
    return int(row[0])


def test_computing_again_adds_nothing_and_a_new_parameter_adds_only_itself(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US6-AS1 and US6-AS2: RSI 14, then RSI 10
    seed(settings, held=1)
    w = world(
        base,
        settings,
        answers=recorded_answers("history-full"),
        **symbols_for(1),
        **adjusted(),
    )
    w.run()
    first = indicator_rows(settings)
    before = PostgresPriceHistoryStore(settings).current_indicators(adjusted=True)

    again = w.run()

    assert indicator_rows(settings) == first
    assert (
        PostgresPriceHistoryStore(settings).current_indicators(adjusted=True) == before
    )
    assert again.indicators["eodhd"].computed == 0
    assert again.indicators["eodhd"].already_stored == 14

    w.config = replace_rsi(w.config, 10)
    w.run()

    assert indicator_rows(settings) == first + 1  # RSI 10 only
    found = {
        (row.result.name, row.result.parameters)
        for row in PostgresPriceHistoryStore(settings).current_indicators(adjusted=True)
    }
    assert ("rsi", (("period", 14),)) in found
    assert ("rsi", (("period", 10),)) in found


def replace_rsi(config: Any, period: int) -> Any:
    """The configuration with RSI of another period, as a changed setting gives."""
    specs = tuple(
        IndicatorSpec("rsi", (("period", period),)) if each.name == "rsi" else each
        for each in config.indicators
    )
    return replace(config, indicators=specs)


def test_a_new_split_list_adds_values_beside_the_old_and_the_current_follows(
    base: Settings,  # noqa: F811
    settings: DatabaseSettings,
) -> None:
    # US6-AS3 and SC-008: the values after the split come from the new series only
    ids = seed(settings, held=1)
    window = [
        body_of("history-full", "eod.json"),
        body_of("history-after-split", "eod.json"),
    ]
    lists = [
        body_of("splits-empty", "splits.json"),
        body_of("splits-forward", "splits.json"),
    ]

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(window[0])
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(lists[0])
        return good_answers(request)

    w = world(base, settings, answers=answers, **symbols_for(1), **adjusted())
    w.run()
    before = indicator_rows(settings)
    window.pop(0)
    lists.pop(0)
    w.clock.set(datetime(2026, 12, 11, 17, 0, tzinfo=UTC))

    w.run()

    after = PostgresPriceHistoryStore(settings).current_indicators(adjusted=True)
    assert indicator_rows(settings) > before  # new values; the old ones are kept
    keys = {row.series_key for row in after}
    assert len(keys) <= 2
    one = ids["holding"][0]
    sma = [
        row for row in after if row.result.name == "sma" and row.instrument_id == one
    ]
    assert {row.source_series["split_list_id"] for row in sma} == {2}
    assert {row.as_of for row in sma} == {THURSDAY}
