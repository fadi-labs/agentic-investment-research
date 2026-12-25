"""The exchange-rate history of the market data update (spec 034, US1), on fakes with the
real adapter parser. Every date and rate is made up.

NOW is Friday 2026-12-11; weekdays are sessions of the ECB calendar.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.market.market_data import RateHistory
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.interfaces.cli.render.import_summary import (
    rate_history_line,
)
from tests.support.market_data_fakes import ok, status
from tests.support.market_data_harness import NOW, World, fx_body, good_answers

Documented = dict[str, dict[str, Any]]


def series(request: ProviderRequest) -> Response:
    """The first and last day asked for, moved back to a weekday, as published days."""
    first, last = (date.fromisoformat(d) for d in request.path.strip("/").split(".."))
    rows = {}
    for day in (first, last - timedelta(days=1)):
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        rows[day.isoformat()] = {"DKK": 6.5}
    return ok(json.dumps({"base": request.parameters["base"], "rates": rows}))


def answers(day: str = "2026-12-10") -> Callable[[ProviderRequest], Response]:
    def answer(request: ProviderRequest) -> Response:
        if request.provider == "frankfurter" and ".." in request.path:
            return series(request)
        if request.provider == "frankfurter":
            base = request.parameters["base"]
            return ok(fx_body(base, "6.5", day=day))
        return good_answers(request)

    return answer


def world(
    documented: Documented,
    first: date | None = date(2025, 3, 14),
    periods: list[str] | None = None,
    answer: Callable[[ProviderRequest], Any] | None = None,
    **edits: Any,
) -> World:
    if periods is not None:
        edits["analytics__return_periods"] = periods
    found = World(documented, answers=answer or answers(), **edits)
    found.store.first_transaction = first
    return found


def history_requests(found: World) -> list[tuple[str, str]]:
    return [
        (r.parameters["base"], r.path)
        for r in found.requests("frankfurter")
        if ".." in r.path
    ]


def test_the_history_needed_is_fetched_once_with_its_provenance(
    documented: Documented,
) -> None:
    # US1-AS1
    found = world(documented)

    summary = found.run()

    assert history_requests(found) == [
        ("USD", "/2025-01-01..2025-12-31"),
        ("USD", "/2026-01-01..2026-12-11"),
        ("EUR", "/2025-01-01..2025-12-31"),
        ("EUR", "/2026-01-01..2026-12-11"),
    ]
    assert all(
        set(r.parameters) == {"base", "symbols"} for r in found.requests("frankfurter")
    )
    old = [r for r in found.store.rates if r.base == "USD" and r.as_of.year == 2025]
    (first, last) = sorted(old, key=lambda r: r.as_of)
    assert (first.source, first.retrieved_at, first.quote) == (
        "frankfurter",
        NOW,
        "DKK",
    )
    # The close of the FX calendar on that day, as for a latest rate
    assert first.published_at == datetime(2025, 1, 1, 15, tzinfo=UTC)
    assert first.rate == Decimal("6.5")
    assert summary.rate_history == (RateHistory("USD", 2), RateHistory("EUR", 2))
    rows = [(f.base, f.year, f.complete, f.last_as_of) for f in found.store.fetches]
    assert rows[:2] == [
        ("USD", 2025, True, date(2025, 12, 30)),
        ("USD", 2026, False, date(2026, 12, 10)),
    ]


def test_a_second_run_the_same_day_stores_and_asks_nothing(
    documented: Documented,
) -> None:
    # US1-AS2
    found = world(documented)
    found.run()
    stored = list(found.store.rates)
    sent = len(history_requests(found))

    summary = found.run()

    assert len(history_requests(found)) == sent
    assert found.store.rates == stored
    assert summary.rate_history == ()


def test_only_the_days_since_the_last_history_are_fetched(
    documented: Documented,
) -> None:
    # US1-AS3: five business days later, with a single daily rate stored in between
    found = world(documented)
    found.run()
    found.clock.advance(timedelta(days=7))
    found.transport._answers = answers("2026-12-17")
    sent = len(history_requests(found))

    found.run()

    assert history_requests(found)[sent:] == [
        ("USD", "/2026-12-10..2026-12-18"),
        ("EUR", "/2026-12-10..2026-12-18"),
    ]


def test_a_year_that_has_ended_is_finished_once(documented: Documented) -> None:
    found = world(documented, date(2026, 12, 1), ["since_start"])
    found.run()
    found.clock.advance(timedelta(days=31))  # 2027-01-11
    found.transport._answers = answers("2027-01-08")
    sent = len(history_requests(found))

    found.run()

    assert history_requests(found)[sent:] == [
        ("USD", "/2026-12-10..2026-12-31"),
        ("USD", "/2027-01-01..2027-01-11"),
        ("EUR", "/2026-12-10..2026-12-31"),
        ("EUR", "/2027-01-01..2027-01-11"),
    ]
    assert [f.complete for f in found.store.fetches if f.year == 2026][-1]


def test_a_failed_currency_is_reported_and_asked_again(
    documented: Documented,
) -> None:
    # US1-AS4
    def failing(request: ProviderRequest) -> Response:
        if ".." in request.path and request.parameters["base"] == "USD":
            raise TransportTimeout()
        return answers()(request)

    found = world(documented, date(2026, 6, 1), answer=failing)

    summary = found.run()

    assert summary.rate_history == (
        RateHistory("USD", 0, failed=True, reason=Reason.TIMEOUT),
        RateHistory("EUR", 2),
    )
    assert {f.base for f in found.store.fetches} == {"EUR"}
    assert not summary.rate_history_failed
    assert rate_history_line(summary) == (
        "  Rate history: USD failed (timeout); EUR 2 years fetched"
    )

    found.transport._answers = answers()
    sent = len(history_requests(found))
    again = found.run()

    assert history_requests(found)[sent:] == [
        ("USD", "/2025-01-01..2025-12-31"),
        ("USD", "/2026-01-01..2026-12-11"),
    ]
    assert again.rate_history == (RateHistory("USD", 2),)


def test_an_invalid_answer_stores_nothing_from_it(documented: Documented) -> None:
    def wrong(request: ProviderRequest) -> Response:
        if ".." in request.path:
            return ok('{"base":"SEK","rates":{"2026-12-09":{"DKK":1}}}')
        return answers()(request)

    found = world(documented, date(2026, 6, 1), answer=wrong)

    summary = found.run()

    assert [r.reason for r in summary.rate_history] == [Reason.INVALID_RESPONSE] * 2
    assert found.store.fetches == []
    assert {r.as_of for r in found.store.rates} == {date(2026, 12, 10)}


def test_a_rate_limit_leaves_the_years_due(documented: Documented) -> None:
    def limited(request: ProviderRequest) -> Response:
        if ".." in request.path:
            return status(429)
        return answers()(request)

    found = world(documented, date(2025, 3, 14), answer=limited)

    summary = found.run()

    assert history_requests(found) == [("USD", "/2025-01-01..2025-12-31")]
    assert [r.reason for r in summary.rate_history] == [Reason.RATE_LIMIT] * 2
    assert found.store.fetches == []


def test_no_transaction_means_no_history(documented: Documented) -> None:
    found = world(documented, None)

    summary = found.run()

    assert history_requests(found) == []
    assert summary.rate_history == ()
    assert rate_history_line(summary) is None


def test_short_periods_need_no_older_year(documented: Documented) -> None:
    # Only the risk window reaches back; with a short one, nothing before this year
    found = world(
        documented,
        date(2020, 1, 1),
        ["1m", "3m"],
        technicals__history_days=200,
        analytics__risk_window_days=20,
        analytics__min_history_days=4,
    )

    found.run()

    assert [path for base, path in history_requests(found) if base == "USD"] == [
        "/2026-01-01..2026-12-11"
    ]


def test_the_history_reaches_back_for_the_risk_window(documented: Documented) -> None:
    # REQ-004: a year of rates is needed for the risk window, also before the first
    # transaction, which is in the last month of the year
    found = world(documented, date(2026, 12, 1), ["1m"])

    found.run()

    assert [path for base, path in history_requests(found) if base == "USD"] == [
        "/2025-01-01..2025-12-31",
        "/2026-01-01..2026-12-11",
    ]


def test_a_shorter_risk_window_asks_for_less(documented: Documented) -> None:
    # The window is the longer of `technicals.history_days` and the risk window plus one
    found = world(
        documented,
        date(2026, 12, 1),
        ["1m"],
        technicals__history_days=200,
        analytics__risk_window_days=20,
        analytics__min_history_days=4,
    )

    found.run()

    assert [path for base, path in history_requests(found) if base == "USD"] == [
        "/2026-01-01..2026-12-11"
    ]


def test_the_risk_window_reaches_further_than_the_price_history(
    documented: Documented,
) -> None:
    found = world(documented, date(2026, 12, 1), ["1m"], technicals__history_days=200)

    found.run()

    assert [path for base, path in history_requests(found) if base == "USD"] == [
        "/2025-01-01..2025-12-31",
        "/2026-01-01..2026-12-11",
    ]


def test_the_risk_window_asks_nothing_without_a_transaction(
    documented: Documented,
) -> None:
    found = world(documented, None)

    summary = found.run()

    assert history_requests(found) == []
    assert summary.rate_history == ()


def test_the_margin_before_the_start_may_reach_the_year_before(
    documented: Documented,
) -> None:
    # Three trading days before Friday 2026-01-02 is in 2025
    for periods in (["since_start"], ["ytd"]):
        first = date(2026, 1, 2) if periods == ["since_start"] else date(2020, 1, 1)
        found = world(documented, first, periods)

        found.run()

        assert [path for base, path in history_requests(found) if base == "USD"] == [
            "/2025-01-01..2025-12-31",
            "/2026-01-01..2026-12-11",
        ]


def test_no_year_before_the_margin_of_the_first_transaction(
    documented: Documented,
) -> None:
    # The periods never reach before the first transaction; only the risk window may
    found = world(
        documented,
        date(2026, 6, 1),
        ["1y", "since_start"],
        technicals__history_days=200,
        analytics__risk_window_days=20,
        analytics__min_history_days=4,
    )

    found.run()

    assert [path for base, path in history_requests(found) if base == "USD"] == [
        "/2026-01-01..2026-12-11"
    ]
