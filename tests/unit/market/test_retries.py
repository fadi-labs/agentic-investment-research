"""`send_with_retries`: slots, retries, waits and the failure kinds (R7, US6, US4-AS6).

Fakes only: no network, and the sleeper never sleeps.
"""

from datetime import UTC, datetime

import pytest

from agentic_investment_research.application.market.market_requests import (
    SendResult,
    send_with_retries,
)
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import (
    ProviderRequest,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.market_data_fakes import (
    FakeBudget,
    FakeTransport,
    RecordingSleeper,
    ok,
    status,
)

NOW = datetime(2026, 12, 11, 8, 0, 30, tzinfo=UTC)
REQUEST = ProviderRequest("eodhd", "GET", "/eod/SYN.CO", {"fmt": "json"})
DAY = RateLimit(requests=100, per="day")


class Observer:
    def __init__(self) -> None:
        self.seen: list[tuple[str, int, str, Reason | None]] = []

    def request_finished(
        self,
        provider: str,
        attempt: int,
        outcome: str,
        reason: Reason | None,
        duration_ms: int,
    ) -> None:
        assert duration_ms >= 0
        self.seen.append((provider, attempt, outcome, reason))


def send(
    transport: FakeTransport,
    *,
    budget: FakeBudget | None = None,
    sleeper: RecordingSleeper | None = None,
    limit: RateLimit = DAY,
    max_retries: int = 3,
    timeout_seconds: int = 15,
    clock: FrozenClock | None = None,
    observer: Observer | None = None,
    waited: list[tuple[str, int]] | None = None,
) -> SendResult:
    return send_with_retries(
        transport=transport,
        request=REQUEST,
        budget=budget or FakeBudget(),
        sleeper=sleeper or RecordingSleeper(),
        clock=clock or FrozenClock(NOW),
        limit=limit,
        max_retries=max_retries,
        timeout_seconds=timeout_seconds,
        observer=observer,
        on_wait=None if waited is None else lambda p, s: waited.append((p, s)),
    )


def test_a_good_answer_is_returned_after_one_request() -> None:
    transport = FakeTransport([ok('{"a":1}')])

    result = send(transport)

    assert result.response is not None
    assert (result.response.body, result.reason, result.attempts) == (
        '{"a":1}',
        None,
        1,
    )
    assert transport.sent == [REQUEST]


def test_timeouts_are_retried_with_growing_waits_up_to_one_plus_max_retries() -> None:
    # US6-AS1: 4 attempts for max_retries 3, each wait longer than the one before
    transport = FakeTransport([TransportTimeout("t")])
    sleeper = RecordingSleeper()

    result = send(transport, sleeper=sleeper, max_retries=3)

    assert (result.response, result.reason, result.attempts) == (
        None,
        Reason.TIMEOUT,
        4,
    )
    assert len(transport.sent) == 4
    assert sleeper.waits == [1, 2, 4]


def test_no_retries_means_one_attempt_and_no_wait() -> None:
    transport = FakeTransport([TransportTimeout("t")])
    sleeper = RecordingSleeper()

    result = send(transport, sleeper=sleeper, max_retries=0)

    assert (result.reason, result.attempts) == (Reason.TIMEOUT, 1)
    assert sleeper.waits == []


def test_each_wait_is_capped_at_the_timeout() -> None:
    transport = FakeTransport([TransportTimeout("t")])
    sleeper = RecordingSleeper()

    send(transport, sleeper=sleeper, max_retries=6, timeout_seconds=5)

    assert sleeper.waits == [1, 2, 4, 5, 5, 5]


def test_a_connection_failure_is_retried_and_ends_as_an_http_error() -> None:
    transport = FakeTransport([TransportFailed("down")])

    result = send(transport, max_retries=2)

    assert (result.reason, result.attempts) == (Reason.HTTP_ERROR, 3)


def test_a_server_error_then_a_good_answer_sends_two_requests() -> None:
    # US6-AS2
    transport = FakeTransport([status(500), ok("{}")])
    sleeper = RecordingSleeper()

    result = send(transport, sleeper=sleeper)

    assert result.response is not None
    assert (result.reason, result.attempts) == (None, 2)
    assert len(transport.sent) == 2
    assert sleeper.waits == [1]


def test_a_server_error_that_stays_ends_as_an_http_error() -> None:
    transport = FakeTransport([status(503)])

    result = send(transport, max_retries=1)

    assert (result.response, result.reason, result.attempts) == (
        None,
        Reason.HTTP_ERROR,
        2,
    )


def test_a_timeout_then_a_server_error_then_a_good_answer() -> None:
    transport = FakeTransport([TransportTimeout("t"), status(502), ok()])

    result = send(transport)

    assert result.response is not None
    assert result.attempts == 3


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (401, Reason.UNAUTHORISED),
        (403, Reason.UNAUTHORISED),
        (404, Reason.NOT_FOUND),
        (400, Reason.HTTP_ERROR),
        (422, Reason.HTTP_ERROR),
        (302, Reason.HTTP_ERROR),
    ],
)
def test_these_statuses_are_not_retried(code: int, reason: Reason) -> None:
    # US6-AS5
    transport = FakeTransport([status(code)])
    sleeper = RecordingSleeper()

    result = send(transport, sleeper=sleeper)

    assert (result.response, result.reason, result.attempts) == (None, reason, 1)
    assert len(transport.sent) == 1
    assert sleeper.waits == []


def test_a_429_is_not_retried_and_fills_the_window() -> None:
    # US6-AS3
    transport = FakeTransport([status(429)])
    budget = FakeBudget()
    limit = RateLimit(requests=20, per="day")

    result = send(transport, budget=budget, limit=limit)

    assert (result.response, result.reason, result.attempts) == (
        None,
        Reason.RATE_LIMIT,
        1,
    )
    assert len(transport.sent) == 1
    assert budget.used("eodhd", limit, NOW) == 20


def test_every_attempt_takes_a_slot_retries_included() -> None:
    # US4-AS6
    transport = FakeTransport([TransportTimeout("t"), status(500), ok()])
    budget = FakeBudget()

    send(transport, budget=budget)

    assert budget.taken == ["eodhd"] * 3
    assert budget.used("eodhd", DAY, NOW) == 3


def test_a_failed_request_counts_like_any_other() -> None:
    transport = FakeTransport([TransportFailed("down")])
    budget = FakeBudget()

    send(transport, budget=budget, max_retries=0)

    assert budget.used("eodhd", DAY, NOW) == 1


def test_a_full_day_budget_sends_nothing() -> None:
    # REQ-020: a per-day window is never waited out
    limit = RateLimit(requests=2, per="day")
    budget = FakeBudget()
    budget.exhaust("eodhd", limit, NOW)
    transport = FakeTransport([ok()])
    sleeper = RecordingSleeper()

    result = send(transport, budget=budget, limit=limit, sleeper=sleeper)

    assert (result.response, result.reason, result.attempts) == (
        None,
        Reason.RATE_LIMIT,
        0,
    )
    assert transport.sent == []
    assert sleeper.waits == []


def test_the_budget_runs_out_during_the_retries() -> None:
    limit = RateLimit(requests=2, per="day")
    transport = FakeTransport([TransportTimeout("t")])

    result = send(transport, limit=limit, max_retries=5)

    assert (result.reason, result.attempts) == (Reason.RATE_LIMIT, 2)
    assert len(transport.sent) == 2


def test_a_full_minute_window_waits_for_the_next_window_then_sends() -> None:
    # US4-AS5: never the 11th request in the same minute
    limit = RateLimit(requests=1, per="minute")
    clock = FrozenClock(NOW)
    sleeper = RecordingSleeper(clock)
    budget = FakeBudget()
    budget.take("eodhd", limit, NOW)
    transport = FakeTransport([ok()])
    waited: list[tuple[str, int]] = []

    result = send(
        transport,
        budget=budget,
        limit=limit,
        sleeper=sleeper,
        clock=clock,
        waited=waited,
    )

    assert result.response is not None
    assert sleeper.waits == [30]  # from 08:00:30 to 08:01:00
    assert waited == [("eodhd", 30)]
    assert clock.now() == datetime(2026, 12, 11, 8, 1, tzinfo=UTC)


def test_a_wait_that_does_not_open_the_window_gives_up_without_sending() -> None:
    limit = RateLimit(requests=1, per="second")
    budget = FakeBudget()
    budget.take("eodhd", limit, NOW)
    transport = FakeTransport([ok()])

    # The sleeper does not move the clock, so the window stays full
    result = send(transport, budget=budget, limit=limit)

    assert (result.reason, result.attempts) == (Reason.RATE_LIMIT, 0)
    assert transport.sent == []


def test_the_observer_hears_of_each_attempt_with_its_outcome_and_no_content() -> None:
    transport = FakeTransport([TransportTimeout("t"), ok()])
    observer = Observer()

    send(transport, observer=observer)

    assert observer.seen == [
        ("eodhd", 1, "failed", Reason.TIMEOUT),
        ("eodhd", 2, "ok", None),
    ]
