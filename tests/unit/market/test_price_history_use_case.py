"""The history pass of the market data update, on fakes (spec 013, US1 and US2).

Every instrument, symbol, price and split is made up. Nothing here reads the network.
"""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import (
    FetchAttempt,
    HoldingsPrice,
    TargetInput,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    PricePoint,
    Reason,
)
from agentic_investment_research.domain.market.technicals import HistoryState
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.market_data_fakes import FakeTransport, ok, status
from tests.support.market_data_harness import (
    NOW,
    SYMBOLS,
    TECH,
    TWELVEDATA_US,
    World,
    good_answers,
)

Documented = dict[str, dict[str, Any]]
ADJUSTED = {"technicals__use_adjusted_prices": True}
THURSDAY = date(2026, 12, 10)


def isin(number: int) -> str:
    """A made-up Danish ISIN with a valid check digit."""
    body = f"DK{number:09d}"
    digits = "".join(str(int(ch, 36)) for ch in body)
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if position % 2 == 0 else 1)
        total += value // 10 + value % 10
    return f"{body}{(10 - total % 10) % 10}"


def listed(count: int, *, first: int = 1, **flags: Any) -> list[TargetInput]:
    """Made-up Copenhagen instruments, held unless the flags say otherwise."""
    held = flags.pop("held", True)
    return [
        TargetInput(
            instrument_id=number,
            isin=isin(number),
            mic="XCSE",
            currency="DKK",
            name=f"Synthetic Company {number}",
            ticker=None,
            held=held,
            benchmark_markets=flags.get("benchmark_markets", ()),
            on_watchlist=flags.get("on_watchlist", False),
            current_as_of=None,
        )
        for number in range(first, first + count)
    ]


def symbols(*groups: list[TargetInput]) -> dict[str, Any]:
    return {
        "instrument_overrides__instruments": [
            {
                "match": {"isin": each.isin},
                "symbols": {"eodhd": f"SYN{each.instrument_id}.CO"},
            }
            for group in groups
            for each in group
        ]
    }


def limit(requests: int) -> dict[str, Any]:
    return {"providers__eodhd__rate_limit": {"requests": requests, "per": "day"}}


def build(documented: Documented, *groups: list[TargetInput], **kwargs: Any) -> World:
    inputs = [each for group in groups for each in group]
    kwargs = {**ADJUSTED, **symbols(*groups), **kwargs}
    return World(documented, inputs=inputs, **kwargs)


def paths(w: World) -> list[str]:
    return [r.path for r in w.requests("eodhd")]


def make_current(w: World, ids: list[int]) -> None:
    """The state after slice 4: the price of the latest session was fetched an hour ago
    and nothing else is stored, so no price is due and no window was ever asked for."""
    before = NOW - timedelta(hours=1)
    for number in ids:
        w.store.add_price(
            PricePoint(
                instrument_id=number,
                as_of=THURSDAY,
                close=Decimal("100"),
                volume=654300,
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


def test_prices_go_first_then_split_lists_in_the_priority_order(
    documented: Documented,
) -> None:
    # US1-AS2: 20 requests: 10 prices with their windows, then 10 split lists
    held = listed(10)
    w = build(documented, held, **limit(20))

    summary = w.run()

    numbers = range(1, 11)
    assert paths(w) == [f"/eod/SYN{n}.CO" for n in numbers] + [
        f"/splits/SYN{n}.CO" for n in numbers
    ]
    for number in numbers:
        state = w.history_store.states[(number, "eodhd")]
        assert state.state in (HistoryState.COMPLETE, HistoryState.LIMITED)
        assert state.split_list_id is not None
    assert summary.history["eodhd"].split_lists == 10
    assert summary.history["eodhd"].pending == {}
    assert summary.sources["eodhd"].fetched == 10  # prices only
    assert summary.sources["eodhd"].requests == 20


def test_a_budget_that_ends_leaves_the_other_split_lists_pending(
    documented: Documented,
) -> None:
    # US1-AS3: 15 prices, 5 split lists, 10 pending for the rate limit
    held = listed(15)
    w = build(documented, held, **limit(20))

    summary = w.run()

    assert paths(w) == [f"/eod/SYN{n}.CO" for n in range(1, 16)] + [
        f"/splits/SYN{n}.CO" for n in range(1, 6)
    ]
    pending = [
        number
        for number in range(1, 16)
        if w.history_store.states[(number, "eodhd")].state is HistoryState.PENDING
    ]
    assert pending == list(range(6, 16))
    for number in pending:
        state = w.history_store.states[(number, "eodhd")]
        assert state.reason is Reason.RATE_LIMIT
        assert state.sessions == 1  # the bars are kept
    assert summary.history["eodhd"].pending == {Reason.RATE_LIMIT: 10}
    assert summary.needs_attention


def test_histories_after_slice_4_go_by_group_with_a_history_and_a_split_list_each(
    documented: Documented,
) -> None:
    # US1-AS4: 8 requests, 3 holdings and the benchmark first; the 2 watched are pending
    held = listed(3)
    benchmark = listed(1, first=4, held=False, benchmark_markets=("XCSE",))
    watched = listed(2, first=5, held=False, on_watchlist=True)
    w = build(documented, held, benchmark, watched, **limit(8))
    make_current(w, [1, 2, 3, 4, 5, 6])

    summary = w.run()

    assert paths(w) == [
        path
        for number in (1, 2, 3, 4)
        for path in (f"/eod/SYN{number}.CO", f"/splits/SYN{number}.CO")
    ]
    for number in (1, 2, 3, 4):
        state = w.history_store.states[(number, "eodhd")]
        assert state.split_list_id is not None
        assert state.state is not HistoryState.PENDING
    for number in (5, 6):
        state = w.history_store.states[(number, "eodhd")]
        assert (state.state, state.reason) == (HistoryState.PENDING, Reason.RATE_LIMIT)
    assert summary.history["eodhd"].pending == {Reason.RATE_LIMIT: 2}
    assert summary.history["eodhd"].requests == 8


def test_the_target_with_fewer_stored_sessions_is_asked_first_in_its_group(
    documented: Documented,
) -> None:
    # REQ-002: within a group, the fewest sessions first, then the lower id
    held = listed(2)
    w = build(documented, held, **limit(1))
    make_current(w, [1, 2])
    for day in (date(2026, 12, 9), date(2026, 12, 8)):  # two more bars for the first
        w.store.add_price(
            PricePoint(
                instrument_id=1,
                as_of=day,
                close=Decimal("100"),
                volume=654300,
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=NOW - timedelta(hours=1),
                published_at=datetime(day.year, day.month, day.day, 16, 0, tzinfo=UTC),
            )
        )

    w.run()

    assert paths(w) == ["/eod/SYN2.CO"]


def test_the_next_day_without_a_due_price_fetches_the_rest(
    documented: Documented,
) -> None:
    # US1-AS5: the Saturday after: 4 requests for the 2 pending, none for the others
    held = listed(3)
    benchmark = listed(1, first=4, held=False, benchmark_markets=("XCSE",))
    watched = listed(2, first=5, held=False, on_watchlist=True)
    w = build(documented, held, benchmark, watched, **limit(8))
    make_current(w, [1, 2, 3, 4, 5, 6])
    w.run()
    sent = len(w.requests("eodhd"))
    # Friday's session closed at 16:00 UTC; Saturday is a day with no session. The
    # prices of the 4 are answered after that close, so none is due on Saturday
    w.clock.set(datetime(2026, 12, 12, 12, 0, tzinfo=UTC))
    for number in (1, 2, 3, 4):
        w.store.add_price(
            PricePoint(
                instrument_id=number,
                as_of=date(2026, 12, 11),
                close=Decimal("101"),
                volume=654300,
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
                published_at=datetime(2026, 12, 11, 16, 0, tzinfo=UTC),
            )
        )
        w.store.save_attempt(
            FetchAttempt(
                f"instrument:{number}",
                "eodhd",
                datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
                FetchState.FETCHED,
                None,
                datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
            )
        )
    for number in (5, 6):  # the watched prices are as Thursday's, which is stale
        w.store.save_attempt(
            FetchAttempt(
                f"instrument:{number}",
                "eodhd",
                datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
                FetchState.FETCHED,
                None,
                datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
            )
        )
        w.store.add_price(
            PricePoint(
                instrument_id=number,
                as_of=date(2026, 12, 11),
                close=Decimal("101"),
                volume=654300,
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=datetime(2026, 12, 12, 8, 0, tzinfo=UTC),
                published_at=datetime(2026, 12, 11, 16, 0, tzinfo=UTC),
            )
        )
    w.budget.counts.clear()  # a new day

    summary = w.run()

    assert paths(w)[sent:] == [
        path
        for number in (5, 6)
        for path in (f"/eod/SYN{number}.CO", f"/splits/SYN{number}.CO")
    ]
    assert summary.history["eodhd"].pending == {}
    assert {w.history_store.states[(n, "eodhd")].state for n in range(1, 7)}.isdisjoint(
        {HistoryState.PENDING, HistoryState.FAILED}
    )


def test_a_history_never_takes_budget_from_a_price_that_is_due(
    documented: Documented,
) -> None:
    # US1-AS6: 3 left, 3 prices due, 2 more with current prices and no history
    due = listed(3)
    current = listed(2, first=4, held=False, on_watchlist=True)
    w = build(documented, due, current, **limit(3))
    make_current(w, [4, 5])

    summary = w.run()

    assert paths(w) == ["/eod/SYN1.CO", "/eod/SYN2.CO", "/eod/SYN3.CO"]
    assert summary.sources["eodhd"].fetched == 3
    for number in (4, 5):
        state = w.history_store.states[(number, "eodhd")]
        assert (state.state, state.reason) == (HistoryState.PENDING, Reason.RATE_LIMIT)
    assert [a for a in w.store.saved_attempts if a.subject.startswith("history:")][
        0
    ].state is not FetchState.FETCHED


def test_an_update_that_stopped_resumes_with_the_histories_left(
    documented: Documented,
) -> None:
    # US1-AS9: 2 of 5 stored, then the update runs again
    held = listed(5)
    w = build(documented, held, **limit(4))

    first = w.run()

    assert paths(w) == [f"/eod/SYN{n}.CO" for n in range(1, 5)]
    assert first.sources["eodhd"].fetched == 4
    sent = len(w.requests("eodhd"))

    w.budget.counts.clear()
    w.run()

    # 1, 2, 3 and 4 have their prices; the fifth is asked, then the split lists
    again = paths(w)[sent:]
    assert again[0] == "/eod/SYN5.CO"
    assert [p for p in again if p.startswith("/eod/")] == ["/eod/SYN5.CO"]
    assert again[1:] == [f"/splits/SYN{n}.CO" for n in range(1, 4)]


@pytest.mark.parametrize(
    ("answer", "state", "reason"),
    [
        (TransportTimeout(), HistoryState.FAILED, Reason.TIMEOUT),
        (status(500), HistoryState.FAILED, Reason.HTTP_ERROR),
        (status(401), HistoryState.FAILED, Reason.UNAUTHORISED),
        (status(404), HistoryState.FAILED, Reason.NOT_FOUND),
        (ok("not json"), HistoryState.FAILED, Reason.INVALID_RESPONSE),
        (status(429), HistoryState.PENDING, Reason.RATE_LIMIT),
    ],
)
def test_a_failed_history_only_request_follows_the_slice_4_rules(
    documented: Documented, answer: Any, state: HistoryState, reason: Reason
) -> None:
    # US1-AS10 for the history-only request: the others continue
    held = listed(2)

    def answers(request: ProviderRequest) -> Response | Exception:
        if request.path == "/eod/SYN1.CO":
            return answer
        return good_answers(request)

    w = build(documented, held, answers=answers)
    make_current(w, [1, 2])

    w.run()

    first = w.history_store.states[(1, "eodhd")]
    assert (first.state, first.reason, first.sessions) == (state, reason, 1)
    second = w.history_store.states[(2, "eodhd")]
    attempt = w.store.stored_attempts[("history:1", "eodhd")]
    if reason is Reason.RATE_LIMIT:
        # A 429 ends the provider's window: the other waits for the next update
        assert attempt.state is FetchState.NOT_FETCHED
        assert (second.state, second.reason) == (HistoryState.PENDING, reason)
        assert "/eod/SYN2.CO" not in paths(w)
    else:
        assert second.split_list_id is not None
        assert (attempt.state, attempt.reason) == (FetchState.FAILED, reason)
        assert "/splits/SYN1.CO" not in paths(w)  # no list for a history that failed


def test_a_failed_split_list_leaves_the_history_failed_with_its_reason(
    documented: Documented,
) -> None:
    held = listed(2)

    def answers(request: ProviderRequest) -> Response:
        if request.path == "/splits/SYN1.CO":
            return status(404)
        return good_answers(request)

    w = build(documented, held, answers=answers)

    summary = w.run()

    one = w.history_store.states[(1, "eodhd")]
    assert (one.state, one.reason) == (HistoryState.FAILED, Reason.NOT_FOUND)
    assert w.history_store.states[(2, "eodhd")].split_list_id is not None
    assert summary.history["eodhd"].failed == 1
    assert summary.needs_attention
    assert w.store.stored_attempts[("splits:1", "eodhd")].state is FetchState.FAILED


def test_a_failed_request_is_not_repeated_until_retry_failed(
    documented: Documented,
) -> None:
    held = listed(1)

    def answers(request: ProviderRequest) -> Response:
        if request.path == "/splits/SYN1.CO":
            return status(404)
        return good_answers(request)

    w = build(documented, held, answers=answers)
    w.run()
    sent = len(w.requests("eodhd"))

    w.run()
    assert paths(w)[sent:] == []  # waiting: nothing is sent

    w.run(retry_failed=True)
    assert paths(w)[sent:] == ["/splits/SYN1.CO"]
    assert w.store.stored_attempts[("splits:1", "eodhd")].state is FetchState.FAILED


def test_adjusted_prices_off_sends_no_split_list_for_the_watchlist(
    documented: Documented,
) -> None:
    watched = listed(2, held=False, on_watchlist=True)
    w = build(documented, watched, technicals__use_adjusted_prices=False)

    w.run()

    assert paths(w) == ["/eod/SYN1.CO", "/eod/SYN2.CO"]
    assert w.history_store.states[(1, "eodhd")].state is HistoryState.LIMITED


def test_adjusted_prices_off_still_sends_the_lists_of_holdings_and_benchmarks(
    documented: Documented,
) -> None:
    # Spec 034, REQ-014: a split is never read as a price move in the returns
    held = listed(1)
    index = listed(1, first=2, held=False, benchmark_markets=("XCSE",))
    w = build(documented, held, index, technicals__use_adjusted_prices=False)

    w.run()

    assert paths(w)[2:] == ["/splits/SYN1.CO", "/splits/SYN2.CO"]
    for number in (1, 2):
        # An answer with no split is a stored list too
        found = w.history_store.states[(number, "eodhd")]
        assert found.split_list_id is not None
        assert w.history_store.split_list(found.split_list_id) is not None
        assert found.state is HistoryState.LIMITED


def test_a_provider_without_a_split_list_gets_none_and_waits_for_splits(
    documented: Documented,
) -> None:
    # US2-AS5: Twelve Data's history is stored and no split list is asked; the
    # indicators, not the history, show `splits_pending` (REQ-005)
    held = [
        TargetInput(
            instrument_id=2,
            isin="US0000000010",
            mic="XNAS",
            currency="USD",
            name="Synthetic Tech Inc",
            ticker="SYNT",
            held=True,
            benchmark_markets=(),
            on_watchlist=False,
            current_as_of=None,
        )
    ]
    w = World(
        documented,
        inputs=held,
        instrument_overrides__instruments=SYMBOLS["instruments"],
        technicals__use_adjusted_prices=True,
        **TWELVEDATA_US,
    )

    summary = w.run()

    assert [r.path for r in w.requests("twelvedata")] == ["/time_series"]
    assert [r for r in w.requests() if "splits" in r.path] == []
    state = w.history_store.states[(2, "twelvedata")]
    assert state.state is HistoryState.LIMITED  # the indicators say `splits_pending`
    assert state.split_list_id is None
    assert state.sessions == 1
    assert summary.history["twelvedata"].split_lists == 0
    assert summary.history["twelvedata"].pending == {}


# Keeping a history current, and the split signal (US2)


def eod_rows(*rows: tuple[str, int]) -> str:
    """A window answer, newest first, with the volume of each session."""
    return (
        "["
        + ",".join(
            f'{{"date":"{day}","close":160.10,"high":161.00,"low":159.00,"volume":{volume}}}'
            for day, volume in rows
        )
        + "]"
    )


def scripted(window: list[str], splits: list[str]) -> Any:
    """Answers that take the next body of each kind: the last one repeats."""

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(window.pop(0) if len(window) > 1 else window[0])
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok(splits.pop(0) if len(splits) > 1 else splits[0])
        return good_answers(request)

    return answers


AFTER_FRIDAY_CLOSE = datetime(2026, 12, 11, 17, 0, tzinfo=UTC)
FIRST_DAY = eod_rows(("2026-12-10", 1000), ("2026-12-09", 1000), ("2026-12-08", 1000))
SPLIT_DAY = eod_rows(
    ("2026-12-11", 500),
    ("2026-12-10", 2000),
    ("2026-12-09", 2000),
    ("2026-12-08", 2000),
)
NO_SPLIT_DAY = eod_rows(
    ("2026-12-11", 1000),
    ("2026-12-10", 1000),
    ("2026-12-09", 1000),
    ("2026-12-08", 1000),
)
TWO_FOR_ONE = '[{"date":"2026-12-11","split":"2.000000/1.000000"}]'


def test_a_changed_volume_asks_for_the_split_list_and_keeps_the_old_bars(
    documented: Documented,
) -> None:
    # US2-AS4: the provider doubled the volume of the stored sessions
    held = listed(1)
    w = build(
        documented, held, answers=scripted([FIRST_DAY, SPLIT_DAY], ["[]", TWO_FOR_ONE])
    )
    w.run()
    sent = len(w.requests("eodhd"))
    before = list(w.store.prices)
    w.clock.set(AFTER_FRIDAY_CLOSE)

    summary = w.run()

    assert paths(w)[sent:] == ["/eod/SYN1.CO", "/splits/SYN1.CO"]
    assert summary.history["eodhd"].splits_signalled == 1
    assert summary.history["eodhd"].split_lists == 1
    assert all(point in w.store.prices for point in before)  # none was changed
    volumes = sorted(
        point.volume
        for point in w.store.prices
        if point.as_of == date(2026, 12, 10) and point.volume is not None
    )
    assert volumes == [1000, 2000]  # the old bar and the new one, side by side
    assert len(w.history_store.lists) == 2
    state = w.history_store.states[(1, "eodhd")]
    assert state.split_list_id == 2
    assert state.state in (HistoryState.COMPLETE, HistoryState.LIMITED)
    assert state.sessions == 4


def test_a_split_that_could_not_be_asked_for_stays_wanted(
    documented: Documented,
) -> None:
    # US2-AS4, resumed: the budget ended before the list; the next update asks for it
    held = listed(1)
    w = build(
        documented,
        held,
        answers=scripted([FIRST_DAY, SPLIT_DAY], ["[]", TWO_FOR_ONE]),
        **limit(3),
    )
    w.run()  # a price and a split list: 2 of 3
    w.clock.set(AFTER_FRIDAY_CLOSE)

    summary = w.run()  # the price takes the last, so the list is pending

    state = w.history_store.states[(1, "eodhd")]
    assert (state.state, state.reason) == (HistoryState.PENDING, Reason.RATE_LIMIT)
    assert summary.history["eodhd"].pending == {Reason.RATE_LIMIT: 1}
    sent = len(w.requests("eodhd"))

    w.budget.counts.clear()  # the next window of the budget, with no new session
    w.run()

    assert paths(w)[sent:] == ["/splits/SYN1.CO"]
    assert w.history_store.states[(1, "eodhd")].split_list_id == 2


def test_unchanged_sessions_send_no_split_list_request_and_store_no_bar_twice(
    documented: Documented,
) -> None:
    # US2-AS6 and the count of REQ-004: one request, the price's
    held = listed(1)
    w = build(documented, held, answers=scripted([FIRST_DAY, NO_SPLIT_DAY], ["[]"]))
    w.run()
    sent = len(w.requests("eodhd"))
    stored = len(w.store.prices)
    w.clock.set(AFTER_FRIDAY_CLOSE)

    summary = w.run()

    assert paths(w)[sent:] == ["/eod/SYN1.CO"]
    assert len(w.store.prices) == stored + 1  # only Friday's session is new
    assert summary.history["eodhd"].splits_signalled == 0
    assert summary.history["eodhd"].extended == 1


def test_a_gap_of_weeks_is_filled_by_the_one_price_request(
    documented: Documented,
) -> None:
    # US2-AS3: the update did not run for 3 weeks
    held = listed(1)
    later = eod_rows(
        ("2027-01-01", 1000),
        ("2026-12-31", 1000),
        ("2026-12-10", 1000),
        ("2026-12-09", 1000),
        ("2026-12-08", 1000),
    )
    w = build(documented, held, answers=scripted([FIRST_DAY, later], ["[]"]))
    w.run()
    sent = len(w.requests("eodhd"))
    w.clock.set(datetime(2027, 1, 4, 12, 0, tzinfo=UTC))

    w.run()

    assert paths(w)[sent:] == ["/eod/SYN1.CO"]
    days = {point.as_of for point in w.store.prices}
    assert {date(2026, 12, 31), date(2027, 1, 1)} <= days


def test_new_values_after_switching_off_adjusted_prices_are_stored_as_none(
    documented: Documented,
) -> None:
    # US2-AS7: the earlier values are kept
    held = listed(1)
    w = build(documented, held, answers=scripted([daily(260)], ["[]"]))
    w.run()
    adjusted = list(w.history_store.indicators)
    w.config = replace(w.config, use_adjusted_prices=False)

    w.run()

    stored = w.history_store.indicators
    assert stored[: len(adjusted)] == adjusted  # none was changed or removed
    new = stored[len(adjusted) :]
    assert new
    assert {row.source_series["adjustment"] for row in adjusted} == {"split"}
    assert {row.source_series["adjustment"] for row in new} == {"none"}


def test_switching_off_adjusted_prices_sends_no_request(documented: Documented) -> None:
    # US2-AS7: the stored bars and split list serve both; nothing is fetched
    held = listed(1)
    w = build(documented, held)
    w.run()
    sent = len(w.requests("eodhd"))
    w.config = replace(w.config, use_adjusted_prices=False)

    w.run()

    assert len(w.requests("eodhd")) == sent


def test_the_split_list_is_asked_from_a_fixed_early_date(
    documented: Documented,
) -> None:
    # REQ-005: the whole list, not the list since the window start
    held = listed(1)
    w = build(documented, held)

    w.run()

    (request,) = [r for r in w.requests("eodhd") if r.path.startswith("/splits/")]
    assert request.parameters["from"] == "1990-01-01"


def test_a_bar_older_than_the_window_start_is_adjusted_for_a_split_before_it(
    documented: Documented,
) -> None:
    # REQ-005: the provider honours `from`, so a list asked from the window start would
    # miss the split of 2026-01-02. The 200 newest bars reach back to 2025-12-31
    window = daily(199)  # weekdays up to the 10th, a close of 100 + n % 9 each
    closes = {
        date.fromisoformat(row["date"]): Decimal(str(row["close"]))
        for row in json.loads(window)
    }
    split = [
        {"date": "2026-01-02", "split": "2.000000/1.000000"},
        {"date": "2025-06-01", "split": "3.000000/1.000000"},
    ]

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            since = request.parameters["from"]
            rows = [each for each in split if each["date"] >= since]
            return ok(json.dumps(rows))
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(window)
        return good_answers(request)

    held = listed(1)
    w = build(
        documented,
        held,
        answers=answers,
        technicals__history_days=200,
    )
    w.store.add_price(
        PricePoint(
            instrument_id=1,
            as_of=date(2025, 12, 31),
            close=Decimal("100"),
            volume=1000,
            currency="DKK",
            adjusted=False,
            source="eodhd",
            retrieved_at=NOW - timedelta(days=60),
            published_at=datetime(2025, 12, 31, 16, 0, tzinfo=UTC),
        )
    )

    w.run()

    found = values(w, 1)[("sma", "", (("period", 200),))]
    assert found.source_series["adjustment"] == "split"
    assert found.source_series["first"] == "2025-12-31"
    assert found.result.value is not None
    # The close of 2025-12-31 is halved by the 2:1 split of 2026-01-02; the 3:1 of
    # 2025-06-01 is before every bar
    expected = (Decimal("100") / 2 + sum(closes.values())) / 200
    assert abs(found.result.value - expected) < Decimal("0.0001")


# The indicator step (US3, US4-AS8)

from agentic_investment_research.domain.market.technicals import Unavailable  # noqa: E402


def values(
    w: World, instrument_id: int
) -> dict[tuple[str, str, tuple[tuple[str, int], ...]], Any]:
    return {
        (row.result.name, row.result.component, row.result.parameters): row
        for row in w.history_store.indicators
        if row.instrument_id == instrument_id
    }


def daily(count: int, *, last: date = THURSDAY) -> str:
    """A window answer of `count` weekday sessions ending on `last`, newest first."""
    days: list[date] = []
    day = last
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    rows = [
        f'{{"date":"{each.isoformat()}","close":{100 + n % 9},"high":{102 + n % 9},'
        f'"low":{98 + n % 9},"volume":{1000 + n}}}'
        for n, each in enumerate(days)
    ]
    return "[" + ",".join(rows) + "]"


def test_every_default_indicator_is_stored_with_its_as_of_and_series(
    documented: Documented,
) -> None:
    # US3-AS1 and SC-003: 14 values with as-of date, parameters and the source series
    held = listed(1)
    w = build(documented, held, answers=scripted([daily(260)], ["[]"]))

    summary = w.run()

    found = values(w, 1)
    assert len(found) == 14
    assert {row.as_of for row in found.values()} == {THURSDAY}
    assert {row.result.status for row in found.values()} == {"ok", "unavailable"}
    sma20 = found[("sma", "", (("period", 20),))]
    assert sma20.result.value is not None
    assert sma20.computed_at == NOW
    series = sma20.source_series
    assert series["provider"] == "eodhd"
    assert series["adjustment"] == "split"
    assert series["last"] == "2026-12-10"
    assert series["split_list_id"] == 1
    assert series["retrieved_at"] == NOW.isoformat()
    assert len(sma20.series_key) == 64
    # No benchmark is configured, so relative strength says so
    rs = found[("relative_strength", "", (("lookback_days", 63),))]
    assert rs.result.reason is Unavailable.NO_BENCHMARK
    # 260 weekday sessions reach back 363 days, one short of the 52 weeks, as the
    # calendar here has no holiday (US4-AS2); the benchmark is not set
    assert found[("range_52w", "from_high", ())].result.reason is (
        Unavailable.INSUFFICIENT_HISTORY
    )
    assert summary.indicators["eodhd"].computed == 11
    assert summary.indicators["eodhd"].unavailable == 3


def test_a_second_update_with_the_same_inputs_adds_nothing(
    documented: Documented,
) -> None:
    # US6-AS1 in miniature: the values are found already stored
    held = listed(1)
    w = build(documented, held, answers=scripted([daily(260)], ["[]"]))
    w.run()
    count = len(w.history_store.indicators)

    summary = w.run()

    assert len(w.history_store.indicators) == count
    assert summary.indicators["eodhd"].already_stored == 14
    assert summary.indicators["eodhd"].computed == 0


def test_a_short_history_stores_unavailable_with_no_number(
    documented: Documented,
) -> None:
    # US4-AS1 through the update: 25 sessions
    held = listed(1)
    w = build(documented, held, answers=scripted([daily(25)], ["[]"]))

    w.run()

    found = values(w, 1)
    sma50 = found[("sma", "", (("period", 50),))]
    assert (sma50.result.status, sma50.result.reason, sma50.result.value) == (
        "unavailable",
        Unavailable.INSUFFICIENT_HISTORY,
        None,
    )
    assert (sma50.result.needed, sma50.result.available) == (50, 25)
    assert found[("sma", "", (("period", 20),))].result.value is not None


def test_settings_alone_choose_the_indicators(documented: Documented) -> None:
    # US3-AS2 and US3-AS3, SC-002: other periods, a switch off, no code change
    held = listed(1)
    w = build(
        documented,
        held,
        answers=scripted([daily(260)], ["[]"]),
        technicals__indicators={
            "sma": [10, 200],
            "ema": [5],
            "macd": {"fast": 12, "slow": 26, "signal": 9},
            "rsi": {"period": 7},
            "atr": {"period": 14},
            "range_52w": False,
            "volume_ratio": {"period": 20},
            "relative_strength": {"lookback_days": 63},
        },
    )

    w.run()

    names = {
        (name, component, parameters) for name, component, parameters in values(w, 1)
    }
    assert ("sma", "", (("period", 10),)) in names
    assert ("rsi", "", (("period", 7),)) in names
    assert not [n for n in names if n[0] == "range_52w"]
    assert not [
        n
        for n in names
        if n[0] == "sma" and n[2] not in ((("period", 10),), (("period", 200),))
    ]


def test_every_group_gets_values_and_a_target_with_no_bars_gets_no_history(
    documented: Documented,
) -> None:
    # US3-AS5 and US4-AS8: held, benchmark and watched; the last has no source
    held = listed(1)
    benchmark = listed(1, first=2, held=False, benchmark_markets=("XCSE",))
    watched = listed(1, first=3, held=False, on_watchlist=True)
    w = build(
        documented,
        held,
        benchmark,
        watched,
        answers=scripted([daily(260)], ["[]"]),
        **limit(2),
    )

    w.run()

    assert {row.instrument_id for row in w.history_store.indicators} == {1, 2, 3}
    third = values(w, 3)
    assert {row.result.reason for row in third.values()} == {Unavailable.NO_HISTORY}
    first = values(w, 1)
    rs = first[("relative_strength", "", (("lookback_days", 63),))]
    # its benchmark has no bars either, so there is no history to compare with
    assert rs.result.status == "unavailable"
    own = values(w, 2)[("relative_strength", "", (("lookback_days", 63),))]
    assert own.result.reason is Unavailable.OWN_BENCHMARK


def test_a_benchmark_set_later_without_bars_replaces_no_benchmark(
    documented: Documented,
) -> None:
    # US4-AS3: once a benchmark is set, its missing history is the reason, even when an
    # earlier `no_benchmark` value has the same bars
    held = listed(1)
    first = build(documented, held, answers=scripted([daily(260)], ["[]"]))
    first.run()
    key = ("relative_strength", "", (("lookback_days", 63),))
    assert values(first, 1)[key].result.reason is Unavailable.NO_BENCHMARK

    benchmark = listed(1, first=2, held=False, benchmark_markets=("XCSE",))
    later = build(
        documented,
        held,
        benchmark,
        answers=scripted([daily(260)], ["[]"]),
        history_store=first.history_store,
        **limit(2),
    )
    later.run()

    reasons = [
        row.result.reason
        for row in later.history_store.indicators
        if row.instrument_id == 1 and row.result.name == "relative_strength"
    ]
    assert reasons == [Unavailable.NO_BENCHMARK, Unavailable.BENCHMARK_HISTORY]
    current = [
        row
        for row in later.history_store.current_indicators(adjusted=True)
        if row.instrument_id == 1 and row.result.name == "relative_strength"
    ]
    assert [row.result.reason for row in current] == [Unavailable.BENCHMARK_HISTORY]


def test_a_split_list_that_was_never_fetched_gives_splits_pending(
    documented: Documented,
) -> None:
    # US2-AS5 and REQ-005: with the budget gone before the list, nothing is guessed
    held = listed(1)
    w = build(documented, held, answers=scripted([daily(260)], ["[]"]), **limit(1))

    w.run()

    found = values(w, 1)
    assert len(found) == 14
    assert {row.result.reason for row in found.values()} == {Unavailable.SPLITS_PENDING}
    assert all(row.result.value is None for row in found.values())


def test_a_provider_without_a_split_list_is_splits_pending_until_adjusting_is_off(
    documented: Documented,
) -> None:
    # US2-AS5
    tech = TargetInput(
        instrument_id=2,
        isin="US0000000010",
        mic="XNAS",
        currency="USD",
        name="Synthetic Tech Inc",
        ticker="SYNT",
        held=True,
        benchmark_markets=(),
        on_watchlist=False,
        current_as_of=None,
    )
    twelve = [
        (
            '{"meta":{"mic_code":"XNGS","currency":"USD"},"values":['
            + ",".join(
                f'{{"datetime":"{day}","close":"10","high":"11","low":"9","volume":"5"}}'
                for day in ("2026-12-10", "2026-12-09", "2026-12-08")
            )
            + '],"status":"ok"}'
        )
    ]

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "twelvedata" and request.path == "/time_series":
            return ok(twelve[0])
        return good_answers(request)

    for adjust, reason in ((True, Unavailable.SPLITS_PENDING), (False, None)):
        w = World(
            documented,
            inputs=[tech],
            instrument_overrides__instruments=SYMBOLS["instruments"],
            technicals__use_adjusted_prices=adjust,
            answers=answers,
            **TWELVEDATA_US,
        )
        w.run()
        found = values(w, 2)
        sma20 = found[("sma", "", (("period", 20),))].result
        assert sma20.status == "unavailable"
        expected = reason or Unavailable.INSUFFICIENT_HISTORY
        assert sma20.reason is expected
        if reason is None:
            assert (
                found[("sma", "", (("period", 20),))].source_series["adjustment"]
                == "none"
            )


# Spec 034, REQ-014: lists for the returns


def _massive_lists(w: World) -> int:
    return sum(r.path == "/v3/reference/splits" for r in w.requests("massive"))


def _days_later(w: World, days: int) -> None:
    w.clock = FrozenClock(NOW + timedelta(days=days))


def _newer_price(w: World, as_of: date, instrument: int = TECH.instrument_id) -> None:
    w.store.add_price(
        PricePoint(
            instrument_id=instrument,
            as_of=as_of,
            close=Decimal("100"),
            volume=None,
            currency="USD",
            adjusted=False,
            source="massive",
            retrieved_at=w.clock.now(),
            published_at=w.clock.now(),
        )
    )


@pytest.mark.parametrize(("max_age", "lists"), [(1, 2), (3, 2), (4, 1)])
def test_an_old_list_of_a_source_that_cannot_signal_a_split_is_fetched_again(
    documented: Documented, max_age: int, lists: int
) -> None:
    w = World(
        documented,
        inputs=[TECH],
        instrument_overrides__instruments=SYMBOLS["instruments"],
        technicals__use_adjusted_prices=False,
        providers__prices__split_list_max_age_days=max_age,
    )
    w.run()  # the list is retrieved on Friday 2026-12-11

    # A weekend and a Monday with no newer price: nothing is too old
    _days_later(w, 3)
    w.run()
    assert _massive_lists(w) == 1

    # A price of 2026-12-14, three days after the list was retrieved
    _days_later(w, 4)
    _newer_price(w, date(2026, 12, 14))
    w.run()
    w.run()
    assert _massive_lists(w) == lists


def test_a_newer_price_of_the_holdings_export_ages_the_list_too(
    documented: Documented,
) -> None:
    # The returns may use it, so an update has to satisfy them
    w = World(
        documented,
        inputs=[TECH],
        instrument_overrides__instruments=SYMBOLS["instruments"],
        technicals__use_adjusted_prices=False,
    )
    w.run()
    _days_later(w, 1)
    w.store.holdings_prices[TECH.instrument_id] = HoldingsPrice(
        close=Decimal("100"),
        currency="USD",
        as_of=date(2026, 12, 12),
        retrieved_at=w.clock.now(),
    )

    w.run()

    assert _massive_lists(w) == 2


def test_a_sold_instruments_list_older_than_its_newest_price_is_fetched_once(
    documented: Documented,
) -> None:
    w = World(
        documented,
        inputs=[TECH],
        instrument_overrides__instruments=SYMBOLS["instruments"],
        technicals__use_adjusted_prices=False,
    )
    w.run()
    w.store.inputs = []
    w.store.past = [replace(TECH, held=False, last_moved=date(2026, 12, 16))]
    w.store.first_transaction = date(2025, 1, 2)
    _days_later(w, 6)
    _newer_price(w, date(2026, 12, 15))

    w.run()
    w.run()

    assert _massive_lists(w) == 2


def test_a_list_of_a_source_that_signals_a_split_is_not_fetched_by_age(
    documented: Documented,
) -> None:
    w = build(documented, listed(1), technicals__use_adjusted_prices=False)
    w.run()

    _days_later(w, 5)
    w.run()

    assert paths(w).count("/splits/SYN1.CO") == 1


def _with_sold(documented: Documented, last_moved: date, **kwargs: Any) -> World:
    """One holding, and one instrument sold on `last_moved` with one stored price."""
    held, sold = listed(1), listed(1, first=2, held=False)
    w = build(documented, held, sold, technicals__use_adjusted_prices=False, **kwargs)
    w.store.inputs = list(held)
    w.store.past = [replace(sold[0], last_moved=last_moved)]
    w.store.first_transaction = date(2025, 1, 2)
    w.store.add_price(
        PricePoint(
            instrument_id=2,
            as_of=date(2026, 6, 1),
            close=Decimal("100"),
            volume=None,
            currency="DKK",
            adjusted=False,
            source="eodhd",
            retrieved_at=NOW - timedelta(days=190),
            published_at=datetime(2026, 6, 1, 16, 0, tzinfo=UTC),
        )
    )
    return w


def test_a_holding_sold_inside_a_period_gets_a_list_and_no_price(
    documented: Documented,
) -> None:
    # US4-AS10: sold in June 2026, inside `1y`
    w = _with_sold(documented, date(2026, 6, 2))

    w.run()

    assert [p for p in paths(w) if "SYN2" in p] == ["/splits/SYN2.CO"]
    assert w.history_store.states[(2, "eodhd")].split_list_id is not None
    sent = len(paths(w))
    w.run()
    assert len(paths(w)) == sent  # once is enough


def test_an_instrument_sold_before_every_period_gets_no_list(
    documented: Documented,
) -> None:
    w = _with_sold(documented, date(2026, 6, 2), analytics__return_periods=["1m", "3m"])

    w.run()

    assert not [p for p in paths(w) if "SYN2" in p]


# An old list still serves the indicators (spec 013, REQ-005; spec 034, REQ-014)


def _adjusted_massive(documented: Documented) -> World:
    return World(
        documented,
        inputs=[TECH],
        instrument_overrides__instruments=SYMBOLS["instruments"],
        technicals__use_adjusted_prices=True,
    )


def _lists_fail(request: ProviderRequest) -> Any:
    if request.path == "/v3/reference/splits":
        return status(500)
    return good_answers(request)


def _pending_values(w: World) -> int:
    return sum(
        row.result.reason is Unavailable.SPLITS_PENDING
        for row in w.history_store.indicators
    )


@pytest.mark.parametrize("over_budget", [False, True])
def test_a_refetch_by_age_that_fails_leaves_the_stored_list_to_the_indicators(
    documented: Documented, over_budget: bool
) -> None:
    w = _adjusted_massive(documented)
    w.run()
    listed_before = w.history_store.states[(TECH.instrument_id, "massive")]
    _days_later(w, 3)
    _newer_price(w, date(2026, 12, 14))
    if over_budget:
        w.budget.exhaust(
            "massive", w.config.providers["massive"].rate_limit, w.clock.now()
        )
    else:
        w.transport = FakeTransport(_lists_fail)

    w.run()
    w.run()  # the unanswered attempt is still stored in the next run

    attempt = w.store.stored_attempts[(f"splits:{TECH.instrument_id}", "massive")]
    assert attempt.state in (FetchState.FAILED, FetchState.NOT_FETCHED)
    assert _pending_values(w) == 0
    state = w.history_store.states[(TECH.instrument_id, "massive")]
    assert state.state is listed_before.state
    assert state.split_list_id == listed_before.split_list_id


def test_a_list_that_was_never_stored_is_still_awaited_at_that_source(
    documented: Documented,
) -> None:
    w = _adjusted_massive(documented)
    w.transport = FakeTransport(_lists_fail)

    w.run()

    assert _pending_values(w) > 0
    state = w.history_store.states[(TECH.instrument_id, "massive")]
    assert state.state is HistoryState.FAILED


def test_a_sold_instrument_on_the_watchlist_keeps_the_state_of_this_run(
    documented: Documented,
) -> None:
    held = listed(1)
    watched = listed(1, first=2, held=False, on_watchlist=True)
    w = build(documented, held, watched, technicals__use_adjusted_prices=False)
    w.store.past = [replace(watched[0], last_moved=date(2026, 6, 2))]
    w.store.first_transaction = date(2025, 1, 2)

    w.run()

    state = w.history_store.states[(2, "eodhd")]
    assert state.split_list_id is not None
    assert (state.sessions, state.newest) == (1, THURSDAY)
