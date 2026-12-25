"""The wait allowance of `send_with_retries` (spec 028, REQ-009, REQ-010, US3-AS1 to AS4).

Fakes only: the sleeper moves a frozen clock, and nothing sleeps.
"""

from datetime import UTC, datetime

import pytest

from agentic_investment_research.application.market.market_requests import (
    WaitAllowance,
    send_with_retries,
)
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import ProviderRequest
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.market_data_fakes import (
    FakeBudget,
    FakeTransport,
    RecordingSleeper,
    ok,
    status,
)

START = datetime(2026, 12, 21, 14, 0, 0, tzinfo=UTC)
REQUEST = ProviderRequest("massive", "GET", "/v2/aggs/ticker/SYN", {})
PER_MINUTE = RateLimit(requests=5, per="minute")
PER_DAY = RateLimit(requests=5, per="day")


class Run:
    """12 requests one after another against one budget, as an update would send them."""

    def __init__(self, limit: RateLimit, cap: int | None) -> None:
        self.clock = FrozenClock(START)
        self.sleeper = RecordingSleeper(self.clock)
        self.budget = FakeBudget()
        self.transport = FakeTransport([ok()])
        self.limit = limit
        self.allowance = None if cap is None else WaitAllowance(cap)
        self.waited: list[tuple[str, int]] = []
        self.per_minute: dict[datetime, int] = {}

    def send(self) -> Reason | None:
        before = len(self.transport.sent)
        result = send_with_retries(
            transport=self.transport,
            request=REQUEST,
            budget=self.budget,
            sleeper=self.sleeper,
            clock=self.clock,
            limit=self.limit,
            max_retries=0,
            timeout_seconds=15,
            on_wait=lambda provider, seconds: self.waited.append((provider, seconds)),
            allowance=self.allowance,
        )
        if len(self.transport.sent) > before:
            minute = self.clock.now().replace(second=0, microsecond=0)
            self.per_minute[minute] = self.per_minute.get(minute, 0) + 1
        return result.reason

    def send_many(self, count: int) -> list[Reason | None]:
        return [self.send() for _ in range(count)]


def test_twelve_requests_at_five_a_minute_with_a_cap_of_600_all_go_out() -> None:
    run = Run(PER_MINUTE, 600)

    reasons = run.send_many(12)

    assert reasons == [None] * 12
    assert len(run.transport.sent) == 12
    assert run.sleeper.waits == [60, 60]  # send 5, wait, 5, wait, 2
    assert sorted(run.per_minute.values()) == [2, 5, 5]
    assert max(run.per_minute.values()) <= PER_MINUTE.requests
    assert run.allowance is not None
    assert run.allowance.spent == 120
    assert run.allowance.left == 480


def test_a_cap_of_60_sends_five_waits_once_and_refuses_the_rest() -> None:
    run = Run(PER_MINUTE, 60)

    reasons = run.send_many(12)

    assert reasons == [None] * 10 + [Reason.RATE_LIMIT] * 2
    assert len(run.transport.sent) == 10
    assert run.sleeper.waits == [60]
    assert run.allowance is not None
    assert run.allowance.left == 0
    assert run.allowance.refused is True


def test_a_wait_over_what_is_left_is_not_started() -> None:
    run = Run(PER_MINUTE, 59)

    reasons = run.send_many(7)

    assert reasons == [None] * 5 + [Reason.RATE_LIMIT] * 2
    assert run.sleeper.waits == []
    assert run.waited == []  # not even announced
    assert run.allowance is not None
    assert (run.allowance.left, run.allowance.spent) == (59, 0)


def test_a_cap_of_zero_never_waits() -> None:
    run = Run(PER_MINUTE, 0)

    reasons = run.send_many(6)

    assert reasons == [None] * 5 + [Reason.RATE_LIMIT]
    assert run.sleeper.waits == []


def test_a_day_limit_is_never_waited_for_whatever_the_allowance() -> None:
    run = Run(PER_DAY, 10**6)

    reasons = run.send_many(6)

    assert reasons == [None] * 5 + [Reason.RATE_LIMIT]
    assert run.sleeper.waits == []
    assert run.waited == []


def test_each_wait_is_announced_with_its_seconds_and_spent() -> None:
    run = Run(PER_MINUTE, 600)
    run.clock.set(START.replace(second=40))

    run.send_many(6)

    assert run.waited == [("massive", 20)]
    assert run.allowance is not None
    assert run.allowance.spent == 20


def test_a_429_still_fills_the_window_and_the_next_request_waits_for_the_next() -> None:
    run = Run(PER_MINUTE, 600)
    run.transport = FakeTransport([status(429)])

    assert run.send() is Reason.RATE_LIMIT
    assert run.budget.remaining("massive", PER_MINUTE, run.clock.now()) == 0
    run.transport = FakeTransport([ok()])

    assert run.send() is None
    assert run.sleeper.waits == [60]


@pytest.mark.parametrize(
    ("left", "seconds", "allowed"),
    [(10, 10, True), (10, 11, False), (0, 0, True), (0, 0.5, False)],
)
def test_try_spend_allows_up_to_what_is_left(
    left: float, seconds: float, allowed: bool
) -> None:
    allowance = WaitAllowance(left)

    assert allowance.try_spend(seconds) is allowed
    assert allowance.spent == (seconds if allowed else 0)
    assert allowance.left == (left - seconds if allowed else left)


def test_without_an_allowance_one_window_is_waited_for_with_no_total() -> None:
    # Filings, announcements and news pass none: the old behaviour stays
    run = Run(PER_MINUTE, None)

    reasons = run.send_many(12)

    assert reasons == [None] * 12
    assert run.sleeper.waits == [60, 60]
