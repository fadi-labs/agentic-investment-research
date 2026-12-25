"""One capped, recorded model call (spec 023, contracts/model-client.md).

Agents depend on the `ModelClient` port, never on the framework. Everything with
behaviour worth a test is here: the budget check, the retries, the outcome, the cost
and the record. The transport below it is the Phase 1 `ModelTransport` port, so the
replay client and the real one pass the same code.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.models.model_responses import (
    Classified,
    ToolRequest,
    classify,
)
from agentic_investment_research.application.settings.settings_models import (
    AgentSettings,
    Settings,
)
from agentic_investment_research.application.transport import (
    JsonValue,
    ModelRequest,
    ModelTransport,
    Response,
    TransportFailed,
    TransportRedirected,
    TransportSignInFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.model_calls import (
    CallCost,
    FailureReason,
    FxQuote,
    ModelOutcome,
    SafetyOutcome,
    TokenPrice,
    TokenUsage,
    call_cost,
)

_UNAUTHORIZED = 401  # not a setting: the HTTP status
_SPEND_WARNING = "model_spend_warning"  # not a setting: the name of a log event
_logger = logging.getLogger(__name__)

RunCommand = Literal["run", "allocate", "sell-check"]
RunStatus = Literal["running", "completed", "failed", "budget_reached"]


_DOUBLING = 2  # not a setting: the wait doubles after each retry (spec 023)
_MS_PER_SECOND = 1000  # not a setting: a unit


@dataclass(frozen=True)
class CallContext:
    """What the caller owns about one call. The model, the limits and the reasoning
    effort are never here: they come from `models.agents.<agent>`."""

    run_id: int
    agent: str
    agent_version: str
    instructions_hash: str
    schema_version: str | None = None


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ToolCallItem:
    """An earlier tool request of the model, sent back as input with its result."""

    call_id: str
    name: str
    arguments: str = field(repr=False)


@dataclass(frozen=True)
class ToolResultItem:
    """The answer to a tool request: the JSON text of a tool result."""

    call_id: str
    output: str = field(repr=False)


InputItem = ChatMessage | ToolCallItem | ToolResultItem


@dataclass(frozen=True)
class OutputSchema:
    """A strict JSON schema the answer must follow."""

    name: str
    schema: Mapping[str, JsonValue]


@dataclass(frozen=True)
class ModelCallRequest:
    """What the framework needs and nothing else."""

    agent: str  # a key of `models.agents`
    input: Sequence[InputItem]
    instructions: str | None = None
    # Declarations only: name, description and a JSON schema of the parameters
    tools: Sequence[Mapping[str, JsonValue]] = ()
    schema: OutputSchema | None = None


@dataclass(frozen=True)
class CallResult:
    outcome: ModelOutcome
    safety_outcome: SafetyOutcome = SafetyOutcome.PASSED
    categories: tuple[str, ...] = ()
    failure_reason: FailureReason | None = None
    # The answer: for `completed`, and for `incomplete` flagged by the outcome. It is
    # returned and never stored or logged, so it is left out of the `repr`
    text: str | None = None
    tool_calls: tuple[str, ...] = ()
    # What the model asked for, with the arguments, for the caller that runs the tools
    # (spec 027). Never stored, logged or shown in a `repr`
    requests: tuple[ToolRequest, ...] = field(default=(), repr=False)
    usage: TokenUsage | None = None
    cost: CallCost | None = None
    attempts: int = 0
    latency_ms: int = 0
    warning: str | None = None

    def __repr__(self) -> str:
        return (
            f"CallResult(outcome={self.outcome.value!r}, "
            f"safety_outcome={self.safety_outcome.value!r}, "
            f"failure_reason={self.failure_reason!r}, attempts={self.attempts})"
        )


@dataclass(frozen=True)
class RetryPolicy:
    """Built from the settings for one agent."""

    max_retries: int
    backoff_seconds: float
    timeout_seconds: float


@dataclass(frozen=True)
class CallRecord:
    """One `agent_calls` row: hashes, counts, names and numbers only."""

    run_id: int
    agent: str
    agent_version: str
    instructions_hash: str
    model: str
    schema_version: str | None
    input_hash: str
    tool_calls: tuple[str, ...]
    usage: TokenUsage | None
    cost_budget: Decimal | None
    price_currency: str
    budget_currency: str
    fx: FxQuote | None
    attempts: int
    latency_ms: int
    outcome: ModelOutcome
    failure_reason: FailureReason | None
    safety_outcome: SafetyOutcome
    safety_categories: tuple[str, ...]
    started_at: datetime


@dataclass(frozen=True)
class RunTotals:
    status: RunStatus
    cost: Decimal  # the sum of the costs of the run's calls, in the budget currency
    tokens: int  # the sum of their input and output tokens


class CallStore(Protocol):
    def open_run(
        self,
        command: RunCommand,
        started_at: datetime,
        settings_hash: str,
        settings_version: int,
    ) -> int: ...

    def run_is_open(self, run_id: int) -> bool: ...

    def record_call(self, record: CallRecord) -> None: ...

    def close_run(
        self, run_id: int, finished_at: datetime, *, failed: bool = False
    ) -> RunTotals: ...

    def month_spend(self, start: datetime, end: datetime) -> Decimal:
        """The sum of the cost of the calls that started in `[start, end)`."""
        ...


class RateSource(Protocol):
    def rate(self, base: str, quote: str, on_or_before: date) -> FxQuote | None:
        """The latest stored rate on or before the date for the pair, or for its
        opposite pair as an inverse. None when neither is stored."""
        ...


class ModelClient(Protocol):
    async def call(
        self, context: CallContext, request: ModelCallRequest
    ) -> CallResult: ...


class Sleep(Protocol):
    def __call__(self, seconds: float, /) -> Awaitable[None]: ...


# Why a token could not be acquired: the causes of contracts/health.md, named once
# here. The credentials produce them and `health` words them
NOT_SIGNED_IN = "not_signed_in"
CLI_MISSING = "cli_missing"
LOGIN_EXPIRED = "login_expired"
NO_ACCESS = "no_access"
TOKEN_TIMEOUT = "timeout"
UNKNOWN_CAUSE = "unknown"


@dataclass(frozen=True)
class TokenResult:
    ok: bool
    via: str | None = None  # the credential that answered
    cause: str | None = None  # one of the causes of contracts/health.md


class TokenCheck(Protocol):
    """Used by `health`: acquire a token and say who answered, never show it."""

    def acquire(self) -> TokenResult: ...


class TokenRefresh(Protocol):
    def refresh(self) -> None:
        """Drop the cached token, for the one more attempt after a 401."""
        ...


def canonical_hash(value: JsonValue) -> str:
    """SHA-256 of the canonical JSON: sorted keys, no spaces. One way."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def month_window(now: datetime, timezone: ZoneInfo) -> tuple[datetime, datetime]:
    """The start and end, in UTC, of the calendar month of `now` in `timezone`.

    A call counts in the month it started in, as `markets.timezone` sees it.
    """
    if now.tzinfo is None:
        raise ValueError("the time must be timezone-aware")
    local = now.astimezone(timezone)
    start = datetime(local.year, local.month, 1, tzinfo=timezone)
    if local.month == 12:  # not a setting: the calendar
        end = datetime(local.year + 1, 1, 1, tzinfo=timezone)
    else:
        end = datetime(local.year, local.month + 1, 1, tzinfo=timezone)
    return start.astimezone(UTC), end.astimezone(UTC)


class NoOpenRun(RuntimeError):
    """A call was made with no open run: a programming error, caught before any
    request is sent."""


_STEP_TEXT = {
    "store": "the call store could not be used, so the model call is not recorded",
    "rate": "the exchange rate could not be read, so no model request was sent",
}


class ModelUnavailable(Exception):
    """No answer can be given to a request, for example a replay with no recording for
    it. Raised on purpose by a client, never retried and never repaired; the research
    run ends the item as `model_failed` (spec 029, edge cases)."""


class ModelCallError(RuntimeError):
    """The store or the rate source failed (REQ-022).

    It is raised on purpose: a paid call that is not recorded would escape the
    monthly cap, so the failure is never hidden in a result. The message is fixed and
    names no prompt, answer, token or detail of the failure, which is dropped. When
    the call had completed, `result` keeps what the service answered, so the caller
    does not lose a paid answer; it is not part of the message or the `repr`.
    """

    def __init__(
        self, step: Literal["store", "rate"], result: "CallResult | None" = None
    ) -> None:
        super().__init__(_STEP_TEXT[step])
        self.step = step
        self.result = result


def _contained[T](step: Literal["store", "rate"], action: Callable[[], T]) -> T:
    """Run a store or rate step; any failure becomes a clear, content-free error."""
    try:
        return action()
    except Exception:
        raise ModelCallError(step) from None


@dataclass(frozen=True)
class GuardedCall:
    """The result of one guarded call, and the last raw answer for the framework's
    own client, which expects an HTTP response. None when nothing was sent."""

    result: CallResult
    response: Response | None


class ModelGuard:
    """The one place a model request passes: limits, price, rate, send, outcome, cost
    and the record. The framework client and the tests both go through it."""

    def __init__(
        self,
        settings: Settings,
        transport: ModelTransport,
        store: CallStore,
        rates: RateSource,
        clock: Clock,
        sleep: Sleep | None = None,
        tokens: TokenRefresh | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._store = store
        self._rates = rates
        self._clock = clock
        self._sleep: Sleep = sleep if sleep is not None else _asyncio_sleep
        self._tokens = tokens
        self._zone = ZoneInfo(settings.markets.timezone)

    async def send(
        self, context: CallContext, body: Mapping[str, JsonValue]
    ) -> GuardedCall:
        """Make one call: the sequence of `contracts/model-client.md`.

        Raises for a programming error (no open run, an unknown agent, a continuation
        field) and `ModelCallError` when the store or the rate source fails. A service
        problem is a result.
        """
        agent = self._agent(context.agent)
        if not _contained("store", lambda: self._store.run_is_open(context.run_id)):
            raise NoOpenRun("a model call needs an open run")
        sent = self._limited(body, agent)
        started = self._clock.now()
        refusal = self._refusal(agent.model, started)
        if isinstance(refusal, FailureReason):
            return self._finish(
                context,
                sent,
                agent.model,
                started,
                Classified(ModelOutcome.FAILED, failure_reason=refusal),
                None,
                attempts=0,
                response=None,
            )
        price, fx = refusal
        policy = self._policy(agent)
        done = await self._attempts(policy, agent, sent, started)
        return self._finish(
            context,
            sent,
            agent.model,
            started,
            done.classified,
            (price, fx),
            attempts=done.attempts,
            response=done.response,
            warning=done.warning,
        )

    def _policy(self, agent: AgentSettings) -> RetryPolicy:
        models = self._settings.models
        return RetryPolicy(
            max_retries=models.max_retries,
            backoff_seconds=float(models.retry_backoff_seconds),
            timeout_seconds=float(agent.timeout_seconds),
        )

    async def _attempts(
        self,
        policy: RetryPolicy,
        agent: AgentSettings,
        body: Mapping[str, JsonValue],
        started: datetime,
    ) -> "_Done":
        """Send until an answer that is not transient, the bound or the deadline.

        Only a timeout, a lost connection, 429 and 5xx are retried. A 401 gets one more
        attempt after the token is dropped, when there is a token to drop and the bound
        allows it.
        """
        deadline = started + timedelta(seconds=policy.timeout_seconds)
        attempts = 0
        refreshed = False
        warning: str | None = None
        while True:
            reached, noted = self._spend(started)
            warning = warning or noted
            if reached:
                return _Done(
                    None, Classified(ModelOutcome.BUDGET_REACHED), attempts, warning
                )
            remaining = (deadline - self._clock.now()).total_seconds()
            if remaining <= 0:
                # e.g. after the retry that follows a 401: never a zero or negative
                # timeout, and no attempt past the limit
                return _Done(None, _failed(FailureReason.TIMEOUT), attempts, warning)
            attempts += 1
            response, classified = await self._attempt(agent, body, remaining)
            if attempts > policy.max_retries:
                return _Done(response, classified, attempts, warning)
            if (
                response is not None
                and response.status == _UNAUTHORIZED
                and self._tokens is not None
                and not refreshed
            ):
                self._tokens.refresh()
                refreshed = True
                continue
            if not _transient(response, classified):
                return _Done(response, classified, attempts, warning)
            wait = max(
                policy.backoff_seconds * _DOUBLING ** (attempts - 1),
                _retry_after(response),
            )
            left = (deadline - self._clock.now()).total_seconds()
            if wait >= left:
                # The wait would end past the deadline: no other attempt is made
                return _Done(None, _failed(FailureReason.TIMEOUT), attempts, warning)
            await self._sleep(wait)

    def _spend(self, started: datetime) -> tuple[bool, str | None]:
        """Whether the cap is reached, and the warning at or above the warn level.

        The month is the one the call started in, as `markets.timezone` sees it.
        """
        budget = self._settings.budget
        start, end = month_window(started, self._zone)
        spend = _contained("store", lambda: self._store.month_spend(start, end))
        if spend < budget.model_monthly_warn_at:
            return False, None
        _logger.warning(_SPEND_WARNING)  # no amount: the result carries it
        text = (
            f"Model spend this month is {spend:f} {budget.currency}, "
            f"the cap is {budget.model_monthly_cap:f} {budget.currency}"
        )
        return spend >= budget.model_monthly_cap, text

    def _agent(self, name: str) -> AgentSettings:
        agents = self._settings.models.agents
        if name not in type(agents).model_fields:
            raise ValueError(f"unknown agent {name}")
        agent: AgentSettings = getattr(agents, name)
        return agent

    @staticmethod
    def _limited(
        body: Mapping[str, JsonValue], agent: AgentSettings
    ) -> dict[str, JsonValue]:
        """The body with the limits of the agent. A caller cannot raise one, and a
        call is never stored or continued on the service."""
        for forbidden in ("previous_response_id", "conversation"):
            if forbidden in body:
                raise ValueError(f"a call is stateless: {forbidden} is not allowed")
        return {
            **body,
            "model": agent.model,
            "max_output_tokens": agent.max_output_tokens,
            "store": False,
        }

    def _refusal(
        self, model: str, started: datetime
    ) -> FailureReason | tuple[TokenPrice, FxQuote | None]:
        """The price and rate to use, or why the call cannot be made."""
        models = self._settings.models
        prices = models.prices_per_million_tokens.get(model)
        if prices is None:
            return FailureReason.NO_PRICE
        price = TokenPrice(prices.input, prices.output)
        budget = self._settings.budget.currency
        if models.price_currency == budget:
            return price, None
        on = started.astimezone(self._zone).date()
        quote = _contained(
            "rate", lambda: self._rates.rate(models.price_currency, budget, on)
        )
        if quote is None:
            return FailureReason.NO_RATE
        return price, quote

    async def _attempt(
        self, agent: AgentSettings, body: Mapping[str, JsonValue], seconds: float
    ) -> tuple[Response | None, Classified]:
        request = ModelRequest(agent.model, body, seconds)
        try:
            # The limit covers the whole attempt, token acquisition included: the
            # library's own timeouts are per step, so they alone are not a bound
            response = await asyncio.wait_for(
                asyncio.to_thread(self._transport.send, request), seconds
            )
        except (TransportTimeout, TimeoutError):
            return None, _failed(FailureReason.TIMEOUT)
        except TransportSignInFailed:
            return None, _failed(FailureReason.SIGN_IN)
        except TransportRedirected:
            # Never followed, never retried, and the token is never sent again
            return None, _failed(FailureReason.REDIRECTED)
        except TransportFailed:
            return None, _failed(FailureReason.UNREACHABLE)
        return response, classify(response)

    def _finish(
        self,
        context: CallContext,
        body: Mapping[str, JsonValue],
        model: str,
        started: datetime,
        classified: Classified,
        costing: tuple[TokenPrice, FxQuote | None] | None,
        *,
        attempts: int,
        response: Response | None,
        warning: str | None = None,
    ) -> GuardedCall:
        models = self._settings.models
        budget = self._settings.budget.currency
        usage = classified.usage
        cost: CallCost | None = None
        if usage is not None and costing is not None:
            price, fx = costing
            cost = call_cost(usage, price, models.price_currency, budget, fx)
        latency = int((self._clock.now() - started).total_seconds() * _MS_PER_SECOND)
        row = CallRecord(
            run_id=context.run_id,
            agent=context.agent,
            agent_version=context.agent_version,
            instructions_hash=context.instructions_hash,
            model=model,
            schema_version=context.schema_version,
            input_hash=canonical_hash(body.get("input")),
            tool_calls=classified.tool_calls,
            usage=usage,
            cost_budget=None if cost is None else cost.amount,
            price_currency=models.price_currency,
            budget_currency=budget,
            fx=None if cost is None else cost.fx,
            attempts=attempts,
            latency_ms=latency,
            outcome=classified.outcome,
            failure_reason=classified.failure_reason,
            safety_outcome=classified.safety,
            safety_categories=classified.categories,
            started_at=started,
        )
        result = CallResult(
            outcome=classified.outcome,
            safety_outcome=classified.safety,
            categories=classified.categories,
            failure_reason=classified.failure_reason,
            text=classified.text,
            tool_calls=classified.tool_calls,
            requests=classified.requests,
            usage=usage,
            cost=cost,
            attempts=attempts,
            latency_ms=latency,
            warning=warning,
        )
        try:
            self._store.record_call(row)
        except Exception:
            # Raised on purpose, with the completed result kept: see ModelCallError
            raise ModelCallError("store", result) from None
        return GuardedCall(result, response)


@dataclass(frozen=True)
class _Done:
    """How the attempts ended."""

    response: Response | None
    classified: Classified
    attempts: int
    warning: str | None


def _transient(response: Response | None, classified: Classified) -> bool:
    """Whether a retry may help: no answer at all (a timeout or a lost connection), or
    HTTP 429 or 5xx. A failure to get a token is not."""
    if response is not None:
        return classified.transient
    return classified.failure_reason in (
        FailureReason.TIMEOUT,
        FailureReason.UNREACHABLE,
    )


def _retry_after(response: Response | None) -> float:
    """The seconds of a numeric `Retry-After`, else 0. A date is not read."""
    if response is None:
        return 0.0
    try:
        seconds = float(response.headers.get("retry-after", ""))
    except ValueError:
        return 0.0
    return seconds if seconds > 0 else 0.0


def _failed(reason: FailureReason) -> Classified:
    return Classified(ModelOutcome.FAILED, failure_reason=reason)


async def _asyncio_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)
