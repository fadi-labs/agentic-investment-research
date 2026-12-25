"""The spans of a research run (spec 029, T016 and T017, REQ-019, REQ-021, REQ-022,
REQ-027, US5). Spans are read through the test sink, never a console or a network."""

import asyncio
import logging
from typing import Any

import pytest
from agent_framework.observability import OBSERVABILITY_SETTINGS
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan

from agentic_investment_research.application.log_fields import (
    deployment_names,
    safe_fields,
)
from agentic_investment_research.application.models.spans import SPAN_NAMES
from agentic_investment_research.application.models.traced import (
    RunAccumulator,
    TracedTools,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import LOG_FIELDS
from agentic_investment_research.domain.allowlist import NEVER_SENT
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemInsufficient,
    Stage,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.traces import CommandSpan
from agentic_investment_research.interfaces.composition import make_research_run
from agentic_investment_research.orchestration.research_run.run import ResearchRun
from tests.support.assessment_fakes import assessment_json, assessment_parts
from tests.support.market_data_harness import NOW
from tests.support.research_agent_cases import PROFILE
from tests.support.research_agent_fakes import ScriptedClient, text_result
from tests.support.research_fakes import ISIN, SENSITIVE, shipped_settings
from tests.support.research_run_cases import item, run_rig, traced_replay
from tests.support.research_run_fakes import (
    Rigged,
    Sink,
    after_research,
    assert_only_table_fields,
    command_span,
    critic_says,
    research_script,
    table_fields_of_records,
)


def test_spans_nest_through_the_current_context_across_await() -> None:
    sink = Sink()
    command = command_span(sink)

    async def work() -> None:
        with command.spans.span("workflow"):
            await asyncio.sleep(0)
            with command.spans.span("item"):
                await asyncio.sleep(0)
                await asyncio.gather(inner("research"), inner("critic"))

    async def inner(name: Any) -> None:
        with command.spans.span(name):
            await asyncio.sleep(0)

    with command.activate():
        asyncio.run(work())
    command.end("ok", None)

    root = sink.named("status")[0]
    (workflow,) = sink.named("workflow")
    (item,) = sink.named("item")
    assert sink.parent_of(workflow) is root
    assert sink.parent_of(item) is workflow
    for name in ("research", "critic"):
        (step,) = sink.named(name)
        assert sink.parent_of(step) is item


def test_a_span_ends_on_an_exception_and_the_exception_goes_on() -> None:
    sink = Sink()
    command = command_span(sink)

    with command.activate(), pytest.raises(RuntimeError):
        with command.spans.span("item"):
            raise RuntimeError("MADE-UP INTERNAL TEXT")

    (item,) = sink.named("item")
    assert item.end_time is not None
    assert item.status.status_code.name == "ERROR"
    assert item.status.description is None
    assert "MADE-UP INTERNAL TEXT" not in repr(item.to_json())
    assert not item.events


def test_an_unknown_span_name_becomes_library_span() -> None:
    sink = Sink()
    command = command_span(sink)

    with command.activate(), command.spans.span("Synthetic Bank A/S"):  # type: ignore[arg-type]
        pass

    assert [each.name for each in sink.spans] == ["library_span"]


def test_a_free_text_attribute_is_dropped_and_table_fields_are_kept() -> None:
    sink = Sink()
    command = command_span(sink)

    with command.activate():
        with command.spans.span(
            "item", item_result="accepted", prompt="MADE-UP PROMPT", round=2
        ) as item:
            item.set(verdict="made up verdict", reason="Free text", outcome="ok")

    (span,) = sink.named("item")
    kept = dict(span.attributes or {})
    assert kept["item_result"] == "accepted"
    assert kept["round"] == 2
    assert kept["outcome"] == "ok"
    for dropped in ("prompt", "verdict", "reason"):
        assert dropped not in kept
    assert "MADE-UP PROMPT" not in repr(span.to_json())


def test_an_exporter_that_fails_never_changes_the_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def failing(span: ReadableSpan) -> None:
        raise OSError("MADE-UP RECEIVER TEXT")

    loaded = LoadedSettings(settings=shipped_settings(), profile="dev")
    command = CommandSpan(loaded, "r" * 32, "status", failing)

    with caplog.at_level(logging.WARNING):
        with command.activate():
            with command.spans.span("item"):
                result = 41 + 1

    assert result == 42
    assert {each.getMessage() for each in caplog.records} == {"trace_export_failed"}


# -- A replayed run (T017) ---------------------------------------------------------------


def children(sink: Sink, parent: ReadableSpan) -> list[ReadableSpan]:
    found = [
        each
        for each in sink.spans
        if each.parent is not None and each.parent.span_id == parent.context.span_id
    ]
    return sorted(found, key=lambda each: each.start_time or 0)


def shape(sink: Sink, span: ReadableSpan) -> Any:
    kids = children(sink, span)
    return span.name if not kids else (span.name, [shape(sink, each) for each in kids])


def attrs(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def test_the_tree_is_command_workflow_item_steps_agent_calls_tool_calls_in_order() -> (
    None
):
    run = traced_replay("revise_then_accept")

    (root,) = [each for each in run.sink.spans if each.parent is None]
    assert root.name == "status"
    (workflow,) = children(run.sink, root)
    assert workflow.name == "workflow"
    (item,) = children(run.sink, workflow)
    assert item.name == "item"
    steps = [each.name for each in children(run.sink, item)]
    # Research, the critic, the research run after the send-back, the critic again, and
    # the six reads of the facts function under the item
    assert (
        steps
        == ["research", "critic", "send_back", "critic", "assessor"] + ["tool_call"] * 6
    )
    first, critic_one, send_back, critic_two = children(run.sink, item)[:4]
    # One agent_call span covers a whole agent run, so the four tool reads of a research
    # run are its children, not the step's (contracts/spans-and-fields.md)
    for step in (first, send_back):
        (call,) = children(run.sink, step)
        assert call.name == "agent_call"
        assert [each.name for each in children(run.sink, call)] == ["tool_call"] * 4
    for step in (critic_one, critic_two):
        (call,) = children(run.sink, step)
        assert call.name == "agent_call"
        assert not children(run.sink, call)
    assert attrs(send_back)["round"] == 2
    assert [attrs(critic_one)["round"], attrs(critic_two)["round"]] == [1, 2]
    assert (attrs(critic_one)["verdict"], attrs(critic_two)["verdict"]) == (
        "revise",
        "accept",
    )
    assert attrs(item)["item_result"] == "accepted"
    assert attrs(item)["round"] == 2


@pytest.mark.parametrize(
    "name",
    [
        "normal",
        "reject",
        "research_blocked",
        "critic_blocked",
        "critic_filtered",
        "budget_at_critic",
        "revise_twice",
    ],
)
def test_every_span_is_ended_on_every_path_and_the_context_is_clean(name: str) -> None:
    run = traced_replay(name)

    ids = {each.context.span_id for each in run.sink.spans}
    assert all(each.end_time is not None for each in run.sink.spans)
    for each in run.sink.spans:
        assert each.parent is None or each.parent.span_id in ids
    assert not trace.get_current_span().get_span_context().is_valid


def test_a_span_ends_when_a_step_fails_unexpectedly() -> None:
    sink = Sink()
    command = command_span(sink)
    rig = run_rig()
    boom = ScriptedClient(research_script(), on_call=lambda: 1 / 0)
    run = make_research_run(
        shipped_settings(),
        boom,
        rig.tools,
        assessment_parts().tools,
        assessment_parts().reader,
        FrozenClock(NOW),
        command.spans,
    )

    with command.activate():
        (result,) = asyncio.run(run.run([item()], 1)).results
    command.end("ok", None)

    assert isinstance(result, ItemInsufficient)
    assert result.stage is Stage.WORKFLOW
    assert all(each.end_time is not None for each in sink.spans)
    (item_span,) = sink.named("item")
    assert attrs(item_span)["reason"] == "workflow_failed"
    assert attrs(sink.named("workflow")[0])["failed"] == 1


def test_each_agent_span_holds_the_agent_model_tokens_cost_and_outcome_only() -> None:
    run = traced_replay("normal")

    calls = sorted(run.sink.named("agent_call"), key=lambda each: each.start_time or 0)
    records = run.model.store.records
    # Research asks the model twice (before and after its tools), the critic once and
    # the assessor twice
    assert [record.agent for record in records] == [
        "research",
        "research",
        "critic",
        "portfolio_assessor",
        "portfolio_assessor",
    ]
    assert len(calls) == 3
    settings = shipped_settings()
    agents = ("research", "critic", "portfolio_assessor")
    for span, agent in zip(calls, agents, strict=True):
        mine = [record for record in records if record.agent == agent]
        fields = attrs(span)
        assert fields["agent"] == agent
        assert fields["model"] == getattr(settings.models.agents, agent).model
        assert all(each.usage is not None and each.cost_budget for each in mine)
        assert fields["input_tokens"] == sum(
            each.usage.input_tokens for each in mine if each.usage
        )
        assert fields["output_tokens"] == sum(
            each.usage.output_tokens for each in mine if each.usage
        )
        assert fields["cost_micro"] == sum(
            int(each.cost_budget * 1_000_000) for each in mine if each.cost_budget
        )
        assert fields["outcome"] == "ok"
        assert set(fields) <= set(LOG_FIELDS)
        assert set(fields) - {"run_id", "correlation_id"} == {
            "agent",
            "model",
            "input_tokens",
            "output_tokens",
            "cost_micro",
            "duration_ms",
            "outcome",
        }


def test_each_tool_span_holds_the_tool_name_and_the_outcome_only() -> None:
    run = traced_replay("normal")

    tools = run.sink.named("tool_call")
    assert len(tools) == 4 + 1 + 6
    for span in tools:
        fields = attrs(span)
        assert set(fields) - {"run_id", "correlation_id", "shortened"} == {
            "tool",
            "outcome",
        }
        assert fields["tool"] in (*TOOL_NAMES, "get_exposure")


def test_the_workflow_span_and_the_summary_hold_equal_totals() -> None:
    run = traced_replay("revise_then_accept")

    summary = run.result.summary
    fields = attrs(run.sink.named("workflow")[0])
    records = run.model.store.records
    assert fields["items"] == summary.items == 1
    assert fields["model_calls"] == summary.model_calls == len(records) == 7
    assert fields["tool_calls"] == summary.tool_calls
    assert summary.tool_calls == 4 + 4 + 6  # two research runs and the facts function
    assert fields["input_tokens"] == summary.input_tokens
    assert fields["output_tokens"] == summary.output_tokens
    assert summary.input_tokens == sum(
        each.usage.input_tokens for each in records if each.usage
    )
    assert fields["cost_micro"] == summary.cost_micro
    assert fields["failed"] == summary.failures == 0
    assert fields["duration_ms"] == summary.duration_ms


def test_no_framework_span_is_exported_and_its_sensitive_switch_is_off() -> None:
    run = traced_replay("revise_then_accept")

    allowed = {"status", *SPAN_NAMES}
    assert {each.name for each in run.sink.spans} <= allowed
    assert OBSERVABILITY_SETTINGS.enable_sensitive_data is False


def test_seeded_sensitive_values_and_names_are_in_no_span_or_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        run = traced_replay("revise_then_accept")

    seeds = [
        *SENSITIVE.values(),
        "Synthetic Bank A/S",
        "SYNB",
        ISIN,
        "The confidence is too high.",
    ]
    exported = " ".join(each.to_json() for each in run.sink.spans)
    logged = " ".join(str(each.__dict__) for each in caplog.records)
    for seed in seeds:
        assert seed not in exported
        assert seed not in logged
    for name in NEVER_SENT["Identity"]:
        assert f'"{name}"' not in exported


def test_the_run_lines_hold_only_table_fields_with_accepted_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        traced_replay("reject")

    models = deployment_names(shipped_settings())
    lines = {
        record.getMessage(): record
        for record in caplog.records
        if record.getMessage() in ("research_run_item", "research_run_finished")
    }
    assert set(lines) == {"research_run_item", "research_run_finished"}
    plain = logging.LogRecord("", 0, "", 0, "", (), None).__dict__
    for message, record in lines.items():
        extras = {
            name: value for name, value in record.__dict__.items() if name not in plain
        }
        for name in ("taskName", "message"):
            extras.pop(name, None)
        kept = safe_fields({**extras, "event": message}, LOG_FIELDS, models)
        assert {name: kept[name] for name in extras} == extras, message
    item = lines["research_run_item"].__dict__
    assert (item["item_result"], item["reason"], item["round"]) == (
        "insufficient_evidence",
        "critic_rejected",
        1,
    )
    finished = lines["research_run_finished"].__dict__
    assert (finished["items"], finished["model_calls"]) == (1, 3)


def test_an_empty_list_gives_one_ended_workflow_span_and_nothing_else() -> None:
    sink = Sink()
    command = command_span(sink)
    run = make_research_run(
        shipped_settings(),
        ScriptedClient(research_script()),
        run_rig().tools,
        assessment_parts().tools,
        assessment_parts().reader,
        FrozenClock(NOW),
        command.spans,
    )

    with command.activate():
        result = asyncio.run(run.run([], 1))
    command.end("ok", None)

    assert result.results == ()
    assert sorted(each.name for each in sink.spans) == ["status", "workflow"]
    assert attrs(sink.named("workflow")[0])["items"] == 0
    assert all(each.end_time is not None for each in sink.spans)


def test_a_step_cancelled_by_a_timeout_leaves_no_span_open_and_no_call_running() -> (
    None
):
    sink = Sink()
    command = command_span(sink)
    state = {"started": False, "cancelled": False}

    class Hanging:
        async def call(self, context: Any, request: Any) -> Any:
            state["started"] = True
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise

    run = make_research_run(
        shipped_settings(),
        Hanging(),
        run_rig().tools,
        assessment_parts().tools,
        assessment_parts().reader,
        FrozenClock(NOW),
        command.spans,
    )

    async def bounded() -> None:
        await asyncio.wait_for(run.run([item()], 1), timeout=0.2)

    with command.activate(), pytest.raises(TimeoutError):
        asyncio.run(bounded())
    command.end("failed", None)

    assert state == {"started": True, "cancelled": True}
    names = {each.name for each in sink.spans}
    assert {"workflow", "item", "research", "agent_call"} <= names
    assert all(each.end_time is not None for each in sink.spans)
    assert not trace.get_current_span().get_span_context().is_valid


def test_the_table_check_refuses_a_name_outside_it_and_a_value_it_does_not_accept() -> (
    None
):
    models = deployment_names(shipped_settings())
    good = {"agent": "critic", "round": 1, "outcome": "ok", "run_id": "x"}

    assert assert_only_table_fields([good], models) == 1
    with pytest.raises(AssertionError, match="outside the table"):
        assert_only_table_fields([{**good, "prompt": "MADE-UP"}], models)
    for bad in ({"agent": "trader"}, {"round": 0}, {"model": "made-up-model"}):
        with pytest.raises(AssertionError, match="refused"):
            assert_only_table_fields([bad], models)


# -- Spec 039: the assessor's names -------------------------------------------------------


def test_an_assessor_tool_span_carries_its_tool_name() -> None:
    sink = Sink()
    command = command_span(sink)
    tools = assessment_parts().tools
    traced = TracedTools(tools, command.spans, RunAccumulator())

    with command.activate():
        with command.spans.span("assessor"):
            traced.call("get_exposure", {})
            traced.call("sell_all", {})
    command.end("ok", None)

    known, unknown = sink.named("tool_call")
    assert dict(known.attributes or {})["tool"] == "get_exposure"
    assert "tool" not in dict(unknown.attributes or {})
    assert sink.parent_of(known) == sink.named("assessor")[0]


def test_the_assessor_has_its_step_agent_and_tool_spans_under_the_item() -> None:
    run = traced_replay("normal")

    (item_span,) = run.sink.named("item")
    steps = [each.name for each in children(run.sink, item_span)]
    assert steps == ["research", "critic", "assessor"] + ["tool_call"] * 6
    (step,) = run.sink.named("assessor")
    (call,) = children(run.sink, step)
    assert call.name == "agent_call"
    assert attrs(call)["agent"] == "portfolio_assessor"
    (tool,) = children(run.sink, call)
    assert attrs(tool)["tool"] == "get_exposure"
    assert attrs(step)["outcome"] == "ok"
    assert attrs(step)["category"] == "watch"
    records = run.model.store.records
    assert [each.agent for each in records][-2:] == ["portfolio_assessor"] * 2
    summary = run.result.summary
    assert summary.model_calls == len(records) == 5
    assert summary.tool_calls == 4 + 1 + 6
    assert summary.input_tokens == sum(
        each.usage.input_tokens for each in records if each.usage
    )


def test_the_assessor_leaves_no_figure_name_or_model_text_in_spans_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sink = Sink()
    with caplog.at_level(logging.DEBUG):
        traced_replay("normal", sink)

    attributes = [str(value) for each in sink.spans for value in attrs(each).values()]
    lines = [
        str(value)
        for record in table_fields_of_records(caplog.records)
        for value in record.values()
    ]
    text = "\n".join([*attributes, *lines])
    # Weights, limits and the texts of the assessment are all in the run
    for hidden in (ISIN, "10.00", "7.00", "made up", "made-up condition"):
        assert hidden.lower() not in text.lower(), hidden
    assert_only_table_fields(
        (attrs(each) for each in sink.spans), deployment_names(shipped_settings())
    )


def test_a_failed_assessor_step_has_a_reason_and_no_category() -> None:
    sink = Sink()
    command = command_span(sink)
    rigged = Rigged(after_research(critic_says("accept"), text_result("not json")))
    run = ResearchRun(
        rigged.run._steps.research,
        rigged.run._steps.critic,
        rigged.run._steps.assessor,
        rigged.run._steps.context,
        rigged.facts,
        1,
        clock=FrozenClock(NOW),
        spans=command.spans,
    )

    with command.activate():
        asyncio.run(run.run([item()], 1))
    command.end("ok", None)

    (step,) = sink.named("assessor")
    fields = attrs(step)
    assert (fields["outcome"], fields["reason"]) == ("failed", "schema_invalid")
    assert "category" not in fields


def test_the_assessed_portfolio_reaches_no_span_and_no_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Values that no other number of the run can be, so a match is a leak
    quantity, cost = 73_913, 8_317
    parts = assessment_parts(held=(quantity, cost))
    seeds = [str(quantity), str(cost), str(quantity * cost)]
    stored = str(parts.rig.sources.positions.ledger_entries("nordnet"))
    assert all(seed in stored for seed in seeds)
    payload = parts.reader.context(PROFILE, None).payload
    sink = Sink()
    command = command_span(sink)
    rigged = Rigged(
        after_research(critic_says("accept"), text_result(assessment_json(payload))),
        parts=parts,
    )
    run = ResearchRun(
        rigged.run._steps.research,
        rigged.run._steps.critic,
        rigged.run._steps.assessor,
        rigged.run._steps.context,
        rigged.facts,
        1,
        clock=FrozenClock(NOW),
        spans=command.spans,
    )

    with caplog.at_level(logging.DEBUG), command.activate():
        (result,) = asyncio.run(run.run([item()], 1)).results
    command.end("ok", None)

    assert isinstance(result, ItemAccepted)
    exported = " ".join(each.to_json() for each in sink.spans)
    logged = " ".join(str(each.__dict__) for each in caplog.records)
    for seed in seeds:
        assert seed not in exported and seed not in logged, seed
