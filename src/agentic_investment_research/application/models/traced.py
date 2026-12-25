"""Spans and totals around the model client and the tools (spec 029, research R3).

`TracedModelClient` and `TracedTools` wrap the ports that the agents already use, so the
agents stay as they are. The client opens one span for each agent run and the tools one
for each call, through the `Spans` port, and both add to the run's accumulator. Both read only names, counts and outcomes: never a prompt, an answer, an
argument, a tool result or a model's text. The model name comes from the settings, never
from the call.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from agentic_investment_research.application.assessor_tool_names import (
    ASSESSOR_TOOL_NAMES,
)
from agentic_investment_research.application.log_fields import AGENT_NAMES, Outcome
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ModelCallRequest,
    ModelClient,
)
from agentic_investment_research.application.models.spans import SpanHandle, Spans
from agentic_investment_research.application.research.research_tool_evidence import (
    ResearchToolsPort,
)
from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.model_calls import ModelOutcome

_MICRO = Decimal(1_000_000)  # not a setting: millionths of the budget currency
_BLOCKED: Outcome = "blocked"  # not a setting: values of the `outcome` field
_OK: Outcome = "ok"
_FAILED: Outcome = "failed"


@dataclass
class RunAccumulator:
    """The totals of one research run, added to by the wrappers."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_micro: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    failures: int = 0

    def reset(self) -> None:
        self.input_tokens = self.output_tokens = self.cost_micro = 0
        self.model_calls = self.tool_calls = self.failures = 0


def micro(amount: Decimal) -> int:
    """A cost in millionths of the budget currency, rounded half up."""
    return int((amount * _MICRO).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def call_outcome(outcome: ModelOutcome) -> Outcome:
    """The value of the `outcome` field for a model call."""
    if outcome is ModelOutcome.COMPLETED:
        return _OK
    if outcome is ModelOutcome.BLOCKED_INPUT:
        return _BLOCKED
    return _FAILED


class _AgentRun:
    """The totals of the model requests of one agent run, for its one `agent_call` span."""

    def __init__(self, span: SpanHandle) -> None:
        self.span = span
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_micro = 0
        self.duration_ms = 0
        self.outcome: str | None = None
        self.has_usage = False
        self.has_cost = False

    def add(self, result: CallResult) -> None:
        self.requests += 1
        self.outcome = call_outcome(result.outcome)
        self.duration_ms += result.latency_ms
        if result.usage is not None:
            self.has_usage = True
            self.input_tokens += result.usage.input_tokens
            self.output_tokens += result.usage.output_tokens
        if result.cost is not None:
            self.has_cost = True
            self.cost_micro += micro(result.cost.amount)

    def close(self) -> None:
        if self.outcome is not None:
            self.span.set(outcome=self.outcome, duration_ms=self.duration_ms)
        if self.has_usage:
            self.span.set(
                input_tokens=self.input_tokens, output_tokens=self.output_tokens
            )
        if self.has_cost:
            self.span.set(cost_micro=self.cost_micro)


class TracedModelClient:
    """A `ModelClient` that adds each call to the totals of the run and, inside an
    `agent_run`, to the one `agent_call` span of that agent run. The span covers the whole
    run of an agent, so the tool calls of the run are its children (contracts/
    spans-and-fields.md); its tokens and cost are the sums of the run's requests."""

    def __init__(
        self,
        client: ModelClient,
        spans: Spans,
        accumulator: RunAccumulator,
        models: Mapping[str, str],
    ) -> None:
        self._client = client
        self._spans = spans
        self._accumulator = accumulator
        self._models = models  # the agent's name to its deployment, from the settings
        self._current: ContextVar[_AgentRun | None] = ContextVar(
            "agent_run", default=None
        )

    def __repr__(self) -> str:
        return "TracedModelClient()"

    @contextmanager
    def agent_run(self, agent: str) -> Iterator[None]:
        """Open the `agent_call` span of one agent run, until the block ends."""
        fields: dict[str, str | int] = {}
        if agent in AGENT_NAMES:
            fields["agent"] = agent
        model = self._models.get(agent)
        if model is not None:
            fields["model"] = model
        with self._spans.span("agent_call", **fields) as span:
            run = _AgentRun(span)
            token = self._current.set(run)
            try:
                yield
            finally:
                self._current.reset(token)
                run.close()

    async def call(self, context: CallContext, request: ModelCallRequest) -> CallResult:
        result = await self._client.call(context, request)
        self._record(result)
        return result

    def _record(self, result: CallResult) -> None:
        self._accumulator.model_calls += 1
        if result.outcome is ModelOutcome.FAILED:
            self._accumulator.failures += 1
        if result.usage is not None:
            self._accumulator.input_tokens += result.usage.input_tokens
            self._accumulator.output_tokens += result.usage.output_tokens
        if result.cost is not None:
            self._accumulator.cost_micro += micro(result.cost.amount)
        run = self._current.get()
        if run is not None:
            run.add(result)


class TracedTools:
    """A `ResearchToolsPort` that opens one `tool_call` span for each call."""

    def __init__(
        self, tools: ResearchToolsPort, spans: Spans, accumulator: RunAccumulator
    ) -> None:
        self._tools = tools
        self._spans = spans
        self._accumulator = accumulator

    def __repr__(self) -> str:
        return "TracedTools()"

    @property
    def narrowing(self) -> Narrowing:
        return self._tools.narrowing

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return self._tools.definitions()

    def call(self, name: object, arguments: object) -> ToolResult | ToolError:
        fields: dict[str, str | int] = {}
        if isinstance(name, str) and name in (*TOOL_NAMES, *ASSESSOR_TOOL_NAMES):
            fields["tool"] = name
        with self._spans.span("tool_call", **fields) as span:
            self._accumulator.tool_calls += 1
            answer = self._tools.call(name, arguments)
            if isinstance(answer, ToolError):
                span.set(outcome=_FAILED)
            else:
                span.set(outcome=_OK)
                left_out = _left_out(answer.payload)
                if left_out is not None:
                    span.set(shortened=left_out)
        return answer


def _left_out(payload: Mapping[str, Any]) -> int | None:
    shortened = payload.get("shortened")
    count = shortened.get("left_out") if isinstance(shortened, Mapping) else None
    return count if type(count) is int else None
