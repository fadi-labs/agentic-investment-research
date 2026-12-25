"""Sending one provider request, with the same timeout, retry and budget rules for every
provider (spec 012, research R7)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Literal, Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.market.market_data import (
    RequestBudget,
    Sleeper,
)
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
    Response,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.market.market_data import Reason

MILLISECONDS = 1000  # not a setting: seconds to milliseconds
_BACKOFF_BASE = 2  # not a setting: the retry wait doubles


_FIRST_WAIT_SECONDS = 1  # not a setting: the wait before the first retry; it doubles
_OK_FIRST = 200  # not a setting: HTTP status classes
_OK_LAST = 299  # not a setting: HTTP status classes
_UNAUTHORISED = (401, 403)  # not a setting: HTTP status codes
_NOT_FOUND = 404  # not a setting: HTTP status codes
_TOO_MANY = 429  # not a setting: HTTP status codes
_SERVER_ERROR = 500  # not a setting: HTTP status codes


class RequestObserver(Protocol):
    """Told of each request that was sent, with no content (research R16)."""

    def request_finished(
        self,
        provider: str,
        attempt: int,
        outcome: Literal["ok", "failed"],
        reason: Reason | None,
        duration_ms: int,
    ) -> None: ...


@dataclass
class WaitAllowance:
    """The seconds a run may still spend waiting for per-second and per-minute windows
    (spec 028, REQ-009). One is shared by every request of an update."""

    left: float
    spent: float = 0.0
    refused: bool = False  # a wait was not started because it did not fit
    # While a price target is served, a wait that did not fit is held here, and counts as
    # refused only if the target ends unfetched (`end_target`)
    holding: bool = False
    held: bool = False

    def begin_target(self) -> None:
        self.holding = True
        self.held = False

    def end_target(self, served: bool) -> None:
        """Count the waits that did not fit since `begin_target` as refused, unless a
        provider served the target."""
        if self.held and not served:
            self.refused = True
        self.holding = False
        self.held = False

    def try_spend(self, seconds: float) -> bool:
        """Spend the seconds of a wait, unless more than what is left."""
        if seconds > self.left:
            if self.holding:
                self.held = True
            else:
                self.refused = True
            return False
        self.left -= seconds
        self.spent += seconds
        return True


@dataclass(frozen=True)
class SendResult:
    """The answer of a send, or why there is none."""

    response: Response | None = None
    reason: Reason | None = None
    attempts: int = 0  # requests that were sent, each counted against the limit
    # The last answer of a request that failed on its status. Phase 2 reads only the
    # reason of it; an adapter that reads a status as more (a 403 as a plan that does not
    # serve a market) reads it here. Never logged
    failed: Response | None = field(default=None, compare=False)


def _failure_of(status: int) -> tuple[Reason, bool]:
    """The reason of a bad status, and whether it is worth another try."""
    if status in _UNAUTHORISED:
        return Reason.UNAUTHORISED, False
    if status == _NOT_FOUND:
        return Reason.NOT_FOUND, False
    return Reason.HTTP_ERROR, status >= _SERVER_ERROR


def send_with_retries(
    *,
    transport: ProviderTransport,
    request: ProviderRequest,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    limit: RateLimit,
    max_retries: int,
    timeout_seconds: int,
    observer: RequestObserver | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    allowance: WaitAllowance | None = None,
) -> SendResult:
    """Send one request. Every attempt first takes a slot of the provider's budget.

    With an `allowance`, a wait for the next window that is longer than what is left is
    not started and the request ends as `rate_limit`. With none, one window is waited for
    each time, with no total.

    A timeout, a connection failure and a 5xx are tried again, up to `max_retries`
    times, after 1, 2, 4 seconds and so on, each capped at `timeout_seconds`. A 429
    fills the window and stops. Other bad statuses are not tried again.
    """
    provider = request.provider
    attempts = 0
    retries = 0
    failed: Response | None = None
    while True:
        if not budget.take(provider, limit, clock.now()):
            if not _wait_for_window(
                provider, budget, sleeper, clock, limit, on_wait, allowance
            ):
                return SendResult(reason=Reason.RATE_LIMIT, attempts=attempts)
        attempts += 1
        failed = None
        started = perf_counter()
        reason: Reason
        try:
            response = transport.send(request)
        except TransportTimeout:
            reason, retry = Reason.TIMEOUT, True
        except TransportFailed:
            reason, retry = Reason.HTTP_ERROR, True
        else:
            if _OK_FIRST <= response.status <= _OK_LAST:
                _observe(observer, provider, attempts, None, started)
                return SendResult(response=response, attempts=attempts)
            if response.status == _TOO_MANY:
                budget.exhaust(provider, limit, clock.now())
                _observe(observer, provider, attempts, Reason.RATE_LIMIT, started)
                return SendResult(reason=Reason.RATE_LIMIT, attempts=attempts)
            reason, retry = _failure_of(response.status)
            failed = response
        _observe(observer, provider, attempts, reason, started)
        if not retry or retries >= max_retries:
            return SendResult(reason=reason, attempts=attempts, failed=failed)
        sleeper.sleep(
            min(_FIRST_WAIT_SECONDS * _BACKOFF_BASE**retries, timeout_seconds)
        )  # not a setting: the doubling of the retry wait
        retries += 1


def _wait_for_window(
    provider: str,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    limit: RateLimit,
    on_wait: Callable[[str, int], None] | None,
    allowance: WaitAllowance | None,
) -> bool:
    """Wait for the next second or minute window and take a slot in it. A day window is
    never waited out (REQ-018). Whether a slot was taken."""
    if limit.per == "day":
        return False
    now = clock.now()
    seconds = max(0.0, (budget.next_window(limit, now) - now).total_seconds())
    if allowance is not None and not allowance.try_spend(seconds):
        return False
    if on_wait is not None:
        on_wait(provider, round(seconds))
    sleeper.sleep(seconds)
    return budget.take(provider, limit, clock.now())


def _observe(
    observer: RequestObserver | None,
    provider: str,
    attempt: int,
    reason: Reason | None,
    started: float,
) -> None:
    if observer is not None:
        observer.request_finished(
            provider,
            attempt,
            "ok" if reason is None else "failed",
            reason,
            round((perf_counter() - started) * MILLISECONDS),
        )
