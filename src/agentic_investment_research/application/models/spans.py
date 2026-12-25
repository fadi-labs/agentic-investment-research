"""The port for spans of a research run (spec 029, research R3).

`application` and `orchestration` open spans through this port and never import
OpenTelemetry. `infrastructure/telemetry/traces.py` implements it. A span name comes from
the fixed list `SpanName`, and its fields are those of the field table (`log_fields.py`);
the implementation copies only table fields, so no free text can reach an export.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Literal, Protocol, get_args

SpanName = Literal[
    "workflow",
    "item",
    "research",
    "send_back",
    "critic",
    "assessor",
    "agent_call",
    "tool_call",
]
SPAN_NAMES: tuple[SpanName, ...] = get_args(SpanName)
type FieldValue = str | int


class SpanHandle(Protocol):
    """An open span: fields can be added until it ends."""

    def set(self, **fields: FieldValue) -> None: ...


class Spans(Protocol):
    """Opens a span as a context manager. A span ends on every path, an exception
    included, and a span opened inside another is its child, also across `await`."""

    def span(
        self, name: SpanName, **fields: FieldValue
    ) -> AbstractContextManager[SpanHandle]: ...


class _NoSpan:
    def set(self, **fields: FieldValue) -> None:
        return None


class NoSpans:
    """Spans that go nowhere, for a run without tracing."""

    @contextmanager
    def span(self, name: SpanName, **fields: FieldValue) -> Iterator[SpanHandle]:
        yield _NoSpan()


class AgentRuns(Protocol):
    """Opens the `agent_call` span of one whole agent run, so that the tool calls of the
    run are its children. `agent` is a value of `AgentName`."""

    def agent_run(self, agent: str) -> AbstractContextManager[None]: ...


class NoAgentRuns:
    """Agent runs without a span, for a run without tracing."""

    def agent_run(self, agent: str) -> AbstractContextManager[None]:
        return nullcontext()
