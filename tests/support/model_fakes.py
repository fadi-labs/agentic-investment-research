"""Shared helpers of the model client tests (spec 023, T006 onward).

Everything is made up. The recordings of a scenario live in
`tests/fixtures/synthetic/recordings/models/<scenario>/`, one folder for each, because a
replay client refuses two recordings of one request.
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallRecord,
    CallResult,
    GuardedCall,
    ModelGuard,
    RunCommand,
    RunStatus,
    RunTotals,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import (
    JsonValue,
    ModelRequest,
    ModelTransport,
    Response,
)
from agentic_investment_research.domain.model_calls import (
    FxQuote,
    ModelOutcome,
    inverse_quote,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.paths import TESTS

MODELS = TESTS / "fixtures/synthetic/recordings/models"

# The agent the recordings are made for: models.agents.critic in config/models.yaml
AGENT = "critic"
DEPLOYMENT = "gpt-5-mini"
MAX_OUTPUT_TOKENS = 4000


def call_body(
    text: str,
    *,
    model: str = DEPLOYMENT,
    max_output_tokens: int = MAX_OUTPUT_TOKENS,
) -> dict[str, JsonValue]:
    """The body that the framework builds for a plain call of the `critic` agent
    (specs/023-model-client-call-records/research.md, "Spike results")."""
    return {
        "model": model,
        "stream": False,
        "include": ["reasoning.encrypted_content"],
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": text}],
            }
        ],
        "max_output_tokens": max_output_tokens,
        "reasoning": {"effort": "medium"},
        "store": False,
    }


def scenario_text(name: str) -> str:
    """The made-up prompt of a scenario's recording."""
    return f"Made-up prompt of the scenario {name}."


def scenario_body(name: str) -> dict[str, JsonValue]:
    return call_body(scenario_text(name))


def scenario_folder(name: str) -> Path:
    return MODELS / name


def sequence(*names: str) -> Mapping[str, Path]:
    return {name: scenario_folder(name) for name in names}


# ---------------------------------------------------------------------------
# Fakes of the ports of `application/models/model_calls.py`
# ---------------------------------------------------------------------------
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


class FakeCallStore:
    """An in-memory `CallStore` that keeps the rows it was given."""

    def __init__(self, spend: Decimal = Decimal(0)) -> None:
        self.records: list[CallRecord] = []
        self.runs: dict[int, RunStatus] = {}
        self.spend = spend
        # When set, each read of the spend takes the next value (the last one repeats)
        self.spend_script: list[Decimal] = []
        self.spend_reads: list[tuple[datetime, datetime]] = []

    def open_run(
        self,
        command: RunCommand,
        started_at: datetime,
        settings_hash: str,
        settings_version: int,
    ) -> int:
        run_id = len(self.runs) + 1
        self.runs[run_id] = "running"
        return run_id

    def run_is_open(self, run_id: int) -> bool:
        return self.runs.get(run_id) == "running"

    def record_call(self, record: CallRecord) -> None:
        self.records.append(record)

    def close_run(
        self, run_id: int, finished_at: datetime, *, failed: bool = False
    ) -> RunTotals:
        mine = [r for r in self.records if r.run_id == run_id]
        status: RunStatus = "completed"
        if failed:
            status = "failed"
        elif any(r.outcome is ModelOutcome.BUDGET_REACHED for r in mine):
            status = "budget_reached"
        self.runs[run_id] = status
        costs = [r.cost_budget for r in mine if r.cost_budget is not None]
        tokens = [r.usage for r in mine if r.usage is not None]
        return RunTotals(
            status,
            sum(costs, Decimal(0)),
            sum(u.input_tokens + u.output_tokens for u in tokens),
        )

    def month_spend(self, start: datetime, end: datetime) -> Decimal:
        self.spend_reads.append((start, end))
        if self.spend_script:
            value = self.spend_script[0]
            if len(self.spend_script) > 1:
                self.spend_script.pop(0)
            return value
        return self.spend + sum(
            (
                r.cost_budget
                for r in self.records
                if r.cost_budget is not None and start <= r.started_at < end
            ),
            Decimal(0),
        )


class FakeRates:
    """A `RateSource` over a list of stored rates, as the database one answers."""

    def __init__(self, *stored: tuple[str, str, FxQuote]) -> None:
        self.stored = list(stored)
        self.asked: list[tuple[str, str, date]] = []

    def rate(self, base: str, quote: str, on_or_before: date) -> FxQuote | None:
        self.asked.append((base, quote, on_or_before))
        direct = [q for b, c, q in self.stored if (b, c) == (base, quote)]
        opposite = [
            inverse_quote(q) for b, c, q in self.stored if (b, c) == (quote, base)
        ]
        found = [q for q in (*direct, *opposite) if q.as_of <= on_or_before]
        return max(found, key=lambda q: q.as_of, default=None)


def usd_dkk(rate: str = "7", as_of: date = date(2026, 12, 17)) -> FakeRates:
    return FakeRates(("USD", "DKK", FxQuote(Decimal(rate), as_of, "frankfurter")))


class RecordingSleep:
    """A `Sleep` that waits for nothing, and advances the clock, so a call's latency
    and deadline see the wait."""

    def __init__(self, clock: FrozenClock | None = None) -> None:
        self.waits: list[float] = []
        self._clock = clock

    async def __call__(self, seconds: float, /) -> None:
        self.waits.append(seconds)
        if self._clock is not None:
            self._clock.advance(timedelta(seconds=seconds))
        await asyncio.sleep(0)


class FakeTokenSource:
    """A `TokenRefresh` that counts the refreshes."""

    def __init__(self) -> None:
        self.refreshes = 0

    def refresh(self) -> None:
        self.refreshes += 1


@dataclass
class Scripted:
    """A `ModelTransport` that gives a scripted answer or raises a scripted error for
    each request, and keeps the requests."""

    script: list[Response | BaseException]
    received: list[ModelRequest] = field(default_factory=list)
    on_send: Callable[[ModelRequest], None] | None = None

    def send(self, request: ModelRequest) -> Response:
        self.received.append(request)
        if self.on_send is not None:
            self.on_send(request)
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, BaseException):
            raise item
        return item


def answer(
    status: int = 200,
    body: str = '{"status":"completed","output":[]}',
    **headers: str,
) -> Response:
    return Response(status, {k.replace("_", "-"): v for k, v in headers.items()}, body)


@dataclass
class Rig:
    guard: ModelGuard
    store: FakeCallStore
    rates: FakeRates
    sleep: RecordingSleep
    clock: FrozenClock
    tokens: FakeTokenSource
    transport: Any
    run_id: int

    def context(self, agent: str = AGENT) -> CallContext:
        return CallContext(self.run_id, agent, "1", "a" * 64, None)

    # The tests are plain functions (the project has no async test plugin), so each
    # call runs its own event loop
    def send(self, body: Mapping[str, JsonValue], agent: str = AGENT) -> CallResult:
        return self.send_guarded(body, agent).result

    def send_guarded(
        self, body: Mapping[str, JsonValue], agent: str = AGENT
    ) -> GuardedCall:
        return asyncio.run(self.guard.send(self.context(agent), body))


def make_rig(
    settings: Settings,
    transport: ModelTransport,
    *,
    rates: FakeRates | None = None,
    store: FakeCallStore | None = None,
    open_run: bool = True,
    with_tokens: bool = True,
) -> Rig:
    clock = FrozenClock(NOW)
    store = store or FakeCallStore()
    rates = rates if rates is not None else usd_dkk()
    sleep = RecordingSleep(clock)
    tokens = FakeTokenSource()
    run_id = store.open_run("run", NOW, "h" * 64, 15) if open_run else 99
    guard = ModelGuard(
        settings, transport, store, rates, clock, sleep, tokens if with_tokens else None
    )
    return Rig(guard, store, rates, sleep, clock, tokens, transport, run_id)


def settings_from(documented: dict[str, dict[str, Any]]) -> Settings:
    return Settings.model_validate(documented)
