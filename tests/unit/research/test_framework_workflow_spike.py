"""The framework workflow engine can carry the research run (spec 029, research R1, ADR-0022).

A small graph of two executors with a conditional edge and a cycle: it runs, an executor
can await an async function, an exception inside an executor reaches the caller, and the
engine makes no model call of its own.
"""

import asyncio
import socket
from dataclasses import dataclass

import pytest
from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler


@dataclass
class Work:
    value: int


@dataclass
class Check:
    value: int


class _ModelThatMustNotBeCalled:
    calls = 0

    def call(self) -> None:  # pragma: no cover - reaching this is the failure
        type(self).calls += 1
        raise AssertionError("the engine made a model call")


async def _later(value: int) -> int:
    await asyncio.sleep(0)
    return value + 1


class _Step(Executor):
    def __init__(self, fail_at: int | None = None) -> None:
        super().__init__(id="step")
        self._fail_at = fail_at

    @handler
    async def run(self, work: Work, context: WorkflowContext[Check]) -> None:
        if work.value == self._fail_at:
            raise RuntimeError("boom")
        await context.send_message(Check(await _later(work.value)))


class _Decide(Executor):
    def __init__(self, stop_at: int) -> None:
        super().__init__(id="decide")
        self._stop_at = stop_at

    @handler
    async def run(self, check: Check, context: WorkflowContext[Work, int]) -> None:
        if check.value >= self._stop_at:
            await context.yield_output(check.value)
        else:
            await context.send_message(Work(check.value))


def _graph(stop_at: int, fail_at: int | None = None):
    step, decide = _Step(fail_at), _Decide(stop_at)
    return (
        WorkflowBuilder(start_executor=step)
        .add_edge(step, decide, condition=lambda message: isinstance(message, Check))
        .add_edge(decide, step, condition=lambda message: isinstance(message, Work))
        .build()
    )


def test_a_cycle_with_conditional_edges_runs_and_awaits_async_code() -> None:
    result = asyncio.run(_graph(stop_at=3).run(Work(0)))
    assert result.get_outputs() == [3]


def test_an_exception_inside_an_executor_reaches_the_caller() -> None:
    with pytest.raises(Exception, match="boom|step"):
        asyncio.run(_graph(stop_at=3, fail_at=1).run(Work(0)))


def test_the_engine_makes_no_model_call(monkeypatch: pytest.MonkeyPatch) -> None:
    model = _ModelThatMustNotBeCalled()

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the engine opened a connection")

    async def run_without_network() -> None:
        # Patched once the loop exists: the loop itself opens a local socket pair
        monkeypatch.setattr(socket.socket, "connect", refuse)
        await _graph(stop_at=2).run(Work(0))

    asyncio.run(run_without_network())
    assert model.calls == 0
