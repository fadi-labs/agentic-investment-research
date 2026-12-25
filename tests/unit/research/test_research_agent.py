"""The research agent on scripted clients and on recorded answers (spec 027).

T011 and T012 (US1), later T013 to T018 and T021. Every name, number and text is made
up. No model, provider or network is called: the network guard of the suite sees none.
"""

import asyncio
import inspect
import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.agents.research import agent as agent_module
from agentic_investment_research.agents.research.agent import (
    AGENT_NAME,
    ResearchAgent,
    ResearchOutcome,
)
from agentic_investment_research.agents.research.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.research.schema import (
    SCHEMA_VERSION,
    ResearchResult,
)
from agentic_investment_research.agents.schema_contract import strict_schema
from agentic_investment_research.application.log_fields import safe_fields
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ChatMessage,
    ToolCallItem,
    ToolResultItem,
)
from agentic_investment_research.application.research.research_tools import ToolResult
from agentic_investment_research.application.research.research_trigger import (
    trigger_from_policy_result,
)
from agentic_investment_research.domain.model_calls import FailureReason, ModelOutcome
from agentic_investment_research.domain.research.research import (
    Blocked,
    Finding,
    InstrumentProfile,
    InsufficientEvidence,
    Reason,
    Researched,
    Trigger,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import error_fields
from agentic_investment_research.interfaces.composition import make_research_agent
from tests.network_guard import attempts
from tests.support.research_agent_cases import (
    CASES,
    POLICY,
    PROFILE,
    RECORDINGS,
    TRIGGER,
    Capture,
    case_rig,
    harness,
    normal_result,
    refs_of,
    replay_harness,
    says,
    write_all,
)
from tests.support.research_agent_fakes import (
    FakeTools,
    ScriptedClient,
    ended,
    populated_rig,
    text_result,
    tool_payload,
    tools_result,
)
from tests.support.research_fakes import ISIN, shipped_settings

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
RUN_ID = 7
ARGS = json.dumps({"isin": ISIN, "days": None})


def agent_over(client: ScriptedClient, tools: FakeTools) -> ResearchAgent:
    settings = shipped_settings().models.agents.research
    return ResearchAgent(client, tools, settings, FrozenClock(NOW))


def run(
    agent: ResearchAgent,
    trigger: Trigger = TRIGGER,
    profile: InstrumentProfile = PROFILE,
) -> ResearchOutcome:
    return asyncio.run(agent.run(trigger, profile, RUN_ID))


def real_tools() -> tuple[FakeTools, dict[str, Any]]:
    """A fake port that answers with the payloads of slice 5's real tools."""
    rig = populated_rig()
    answers = {
        name: ToolResult(tool_payload(rig, name))
        for name in (
            "get_price_history",
            "get_technicals",
            "get_fundamentals_summary",
            "get_news",
        )
    }
    return FakeTools(answers=answers), normal_result(refs_of(rig))


def full_script(result: dict[str, Any]) -> list[Any]:
    """The model asks for the four tools that the result rests on, then answers."""
    names = (
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_news",
    )
    calls = tuple(
        (
            f"call_{number}",
            name,
            json.dumps({"isin": ISIN})
            if name in ("get_technicals", "get_fundamentals_summary")
            else ARGS,
        )
        for number, name in enumerate(names, start=1)
    )
    return [tools_result(*calls), text_result(json.dumps(result))]


# -- US1-AS1: the call ------------------------------------------------------------------


def test_the_first_request_holds_the_instructions_schema_and_six_tools() -> None:
    tools, result = real_tools()
    client = ScriptedClient([text_result(json.dumps(result))])

    run(agent_over(client, tools))

    (request,) = client.requests
    assert request.agent == AGENT_NAME == "research"
    assert request.instructions == instructions_text()
    assert request.schema is not None
    assert request.schema.name == "ResearchResult"
    assert request.schema.schema == strict_schema(ResearchResult)
    assert list(request.tools) == [each.as_json() for each in tools.definitions()]
    assert len(request.tools) == 6


def test_the_first_input_is_one_user_message_with_the_trigger_and_profile() -> None:
    tools, result = real_tools()
    client = ScriptedClient([text_result(json.dumps(result))])

    run(agent_over(client, tools))

    ((message,),) = [tuple(each.input) for each in client.requests]
    assert isinstance(message, ChatMessage)
    assert message.role == "user"
    payload = json.loads(message.content)
    assert payload["instrument"]["isin"] == ISIN
    assert payload["portfolio"]["policy"]["results"][0]["name"] == "review_drop"
    assert payload["position"] == {"held": True}


def test_the_call_context_carries_the_version_hash_and_schema_version() -> None:
    tools, result = real_tools()
    client = ScriptedClient([text_result(json.dumps(result))])

    run(agent_over(client, tools))

    assert client.contexts == [
        CallContext(
            RUN_ID,
            "research",
            INSTRUCTIONS_VERSION,
            instructions_hash(),
            SCHEMA_VERSION,
        )
    ]


# -- US1-AS2, AS3: the loop ----------------------------------------------------------------


def test_a_tool_request_is_answered_and_its_result_is_in_the_next_request() -> None:
    tools, result = real_tools()
    client = ScriptedClient(
        [
            tools_result(("call_1", "get_news", ARGS)),
            text_result(json.dumps(result)),
        ]
    )

    run(agent_over(client, tools))

    assert tools.calls == [("get_news", {"isin": ISIN, "days": None})]
    first, second = (tuple(each.input) for each in client.requests)
    assert len(first) == 1
    assert second[0] == first[0]
    assert second[1:] == (
        ToolCallItem("call_1", "get_news", ARGS),
        ToolResultItem("call_1", tools.answers["get_news"].json()),  # type: ignore[union-attr]
    )


def test_each_tool_call_is_executed_by_the_tools_in_order() -> None:
    tools, result = real_tools()
    client = ScriptedClient(
        [
            tools_result(
                ("call_1", "get_price_history", ARGS),
                ("call_2", "get_technicals", json.dumps({"isin": ISIN})),
            ),
            text_result(json.dumps(result)),
        ]
    )

    run(agent_over(client, tools))

    assert [name for name, _ in tools.calls] == ["get_price_history", "get_technicals"]
    second = tuple(client.requests[1].input)
    assert [type(each) for each in second[1:]] == [
        ToolCallItem,
        ToolResultItem,
        ToolCallItem,
        ToolResultItem,
    ]


def test_a_valid_result_is_returned_with_version_hash_and_schema_version() -> None:
    tools, result = real_tools()
    client = ScriptedClient(full_script(result))

    outcome = run(agent_over(client, tools))

    assert isinstance(outcome, Researched)
    assert outcome.result == ResearchResult.model_validate(result)
    call = outcome.call
    assert (call.agent, call.version) == ("research", INSTRUCTIONS_VERSION)
    assert call.instructions_hash == instructions_hash()
    assert call.schema_version == SCHEMA_VERSION
    assert (call.model_calls, call.tool_calls, call.outcome) == (2, 4, "completed")
    assert len(call.input_hash) == 64


def test_the_agent_keeps_no_state_between_items() -> None:
    tools, result = real_tools()
    client = ScriptedClient(full_script(result))
    agent = agent_over(client, tools)

    first = run(agent)
    client.script[:] = full_script(result)
    second = run(agent)

    assert isinstance(first, Researched)
    assert first == second
    assert tuple(client.requests[0].input) == tuple(client.requests[2].input)


# -- T012 (US1-AS2, AS5): the recorded normal case ------------------------------------------


def test_the_recorded_normal_case_gives_a_valid_result() -> None:
    outcome = replay_harness("normal").run()

    assert isinstance(outcome, Researched)
    assert outcome.call.outcome == "completed"
    assert (outcome.call.model_calls, outcome.call.tool_calls) == (2, 4)
    assert outcome.result.confidence == "medium"
    assert [each.name for each in outcome.result.key_metrics] == ["Close"]
    assert outcome.result.unknowns == ["Net income is not stored."]


def test_the_same_recorded_case_run_twice_gives_equal_results_without_the_network() -> (
    None
):
    before = len(attempts())

    first = replay_harness("normal").run()
    second = replay_harness("normal").run()

    assert first == second
    assert len(attempts()) == before  # the network guard saw no attempt


def test_the_recordings_on_disk_are_the_ones_the_cases_make(tmp_path: Path) -> None:
    write_all(tmp_path)

    made = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*.json"))
    kept = sorted(path.relative_to(RECORDINGS) for path in RECORDINGS.rglob("*.json"))
    assert made == kept
    for each in made:
        assert (tmp_path / each).read_text(encoding="utf-8") == (
            RECORDINGS / each
        ).read_text(encoding="utf-8"), f"re-record: {each}"


def test_the_model_and_limits_come_from_the_settings() -> None:
    rig = case_rig(CASES["normal"])
    settings = shipped_settings()
    research = settings.models.agents.research.model_copy(
        update={"max_output_tokens": 1234, "reasoning_effort": "low"}
    )
    changed = settings.model_copy(
        update={
            "models": settings.models.model_copy(
                update={
                    "agents": settings.models.agents.model_copy(
                        update={"research": research}
                    )
                }
            )
        }
    )
    capture = Capture([says("{}")])

    harness(capture, rig, changed).run()

    (body,) = capture.bodies
    assert body["max_output_tokens"] == 1234
    assert body["reasoning"] == {"effort": "low"}
    assert body["model"] == settings.models.agents.research.model


def test_the_agent_source_sets_no_model_or_limit() -> None:
    source = Path(agent_module.__file__ or "").read_text(encoding="utf-8")

    for forbidden in (
        "gpt-",
        "max_output_tokens=",
        "timeout_seconds=",
        "max_tool_calls=",
    ):
        assert forbidden not in source


def test_the_composition_builds_the_agent_from_the_settings() -> None:
    settings = shipped_settings()
    clock = FrozenClock(NOW)

    agent = make_research_agent(
        settings, ScriptedClient([text_result("{}")]), FakeTools(), clock
    )

    assert isinstance(agent, ResearchAgent)
    assert repr(agent) == "ResearchAgent()"


def test_the_log_line_holds_codes_and_counts_and_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    tools, _ = real_tools()
    marker = "MADE-UP MODEL TEXT 5d31"

    outcome = run(agent_over(ScriptedClient([text_result(marker)]), tools))

    lines = [r for r in caplog.records if r.getMessage() == "research_item"]
    (line,) = lines
    assert outcome.__class__.__name__ == "InsufficientEvidence"
    extras = set(line.__dict__) - set(
        logging.LogRecord("", 0, "", 0, "", (), None).__dict__
    )
    assert extras <= {"outcome", "reason", "gaps", "taskName", "message"}
    assert line.__dict__["outcome"] == "failed"
    assert line.__dict__["reason"] == "schema_invalid"
    assert marker not in caplog.text
    assert marker not in repr(outcome)
    assert safe_fields(line.__dict__, ("event", "outcome", "reason", "gaps")) == {
        "outcome": "failed",
        "reason": "schema_invalid",
        "gaps": 0,
    }


# -- T013 (US2): claims on recorded answers ------------------------------------------------


def test_only_the_results_about_the_items_own_instrument_are_evidence() -> None:
    # US3-AS3: the same four results, about another instrument, give no evidence at all
    other = "DK0000000027"

    def outcome_for(isin: str) -> ResearchOutcome:
        tools, result = real_tools()
        for answer in tools.answers.values():
            assert isinstance(answer, ToolResult)
            answer.payload["instrument"]["isin"] = isin
        return run(agent_over(ScriptedClient(full_script(result)), tools))

    assert isinstance(outcome_for(ISIN), Researched)
    foreign = outcome_for(other)

    assert isinstance(foreign, InsufficientEvidence)
    assert {each.reason for each in foreign.reasons} >= {Reason.UNSOURCED_CLAIM}
    assert (foreign.call.model_calls, foreign.call.tool_calls) == (2, 4)


def test_an_unsourced_claim_ends_as_insufficient_evidence_with_its_position() -> None:
    outcome = replay_harness("unsourced_claim").run()

    assert isinstance(outcome, InsufficientEvidence)
    assert outcome.reasons == (Finding(Reason.UNSOURCED_CLAIM, "claims[3].source_ref"),)
    assert outcome.item_id == "t-1"
    assert (outcome.call.model_calls, outcome.call.tool_calls) == (2, 4)
    assert "invented-article" not in repr(outcome)


def test_two_conflicting_sources_with_the_conflict_marked_are_a_valid_result() -> None:
    outcome = replay_harness("conflicting_sources").run()

    assert isinstance(outcome, Researched)
    refs = {each.source_ref for each in outcome.result.claims}
    assert any(ref and ref.startswith("filing:") for ref in refs)
    assert any(ref and ref.startswith("evidence:") for ref in refs)
    assert [each.basis for each in outcome.result.claims].count("unknown") == 1


# -- T014 (US3): figures on recorded answers -----------------------------------------------


@pytest.mark.parametrize(
    ("case", "reason", "path"),
    [
        ("invented_number", Reason.UNMATCHED_NUMBER, "claims[4].text"),
        ("derived_number", Reason.UNMATCHED_NUMBER, "claims[1].text"),
        ("invented_zone", Reason.UNMATCHED_ZONE, "claims[7].text"),
        ("invented_label", Reason.UNMATCHED_LABEL, "claims[6].text"),
    ],
)
def test_an_invented_figure_ends_as_insufficient_evidence(
    case: str, reason: Reason, path: str
) -> None:
    outcome = replay_harness(case).run()

    assert isinstance(outcome, InsufficientEvidence)
    assert outcome.reasons == (Finding(reason, path),)
    assert (outcome.call.model_calls, outcome.call.tool_calls) == (2, 4)


# -- T015: missing data, technical-only, prediction, stale ----------------------------------


def test_missing_data_reported_as_unknown_is_a_valid_result_with_its_gaps() -> None:
    outcome = replay_harness("missing_data").run()

    assert isinstance(outcome, Researched)
    assert outcome.result.unknowns
    assert outcome.result.confidence == "low"


# -- T016 (US4): every other ending --------------------------------------------------------

MODEL_TEXT = ("MADE-UP REFUSAL TEXT", "MADE-UP PARTIAL TEXT", "MADE-UP FILTERED TEXT")


@pytest.mark.parametrize(
    ("case", "reason", "outcome"),
    [
        ("refusal", Reason.REFUSED, "refused"),
        ("incomplete", Reason.OUTPUT_TRUNCATED, "incomplete"),
        ("filtered_output", Reason.SAFETY_FILTER, "filtered_output"),
    ],
)
def test_a_call_that_gives_no_answer_ends_as_insufficient_evidence(
    case: str, reason: Reason, outcome: str
) -> None:
    result = replay_harness(case).run()

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons == (Finding(reason, "outcome"),)
    assert result.item_id == "t-1"
    assert result.call.outcome == outcome
    assert result.call.model_calls == 1
    assert not any(text in repr(result) for text in MODEL_TEXT)


def test_a_blocked_prompt_ends_as_blocked_with_the_categories() -> None:
    result = replay_harness("blocked_input").run()

    assert isinstance(result, Blocked)
    assert result.item_id == "t-1"
    assert result.categories == ("jailbreak",)
    assert result.call.outcome == "blocked_input"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.SERVICE_ERROR),
            Reason.MODEL_FAILED,
        ),
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.RATE_LIMIT),
            Reason.MODEL_FAILED,
        ),
        (ended(ModelOutcome.BUDGET_REACHED), Reason.BUDGET_REACHED),
    ],
)
def test_a_failed_call_or_a_reached_budget_ends_as_insufficient_evidence(
    answer: CallResult, reason: Reason
) -> None:
    tools, _ = real_tools()

    result = run(agent_over(ScriptedClient([answer]), tools))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons == (Finding(reason, "outcome"),)


def test_an_answer_that_is_not_the_schema_ends_with_schema_paths_and_no_text() -> None:
    tools, good = real_tools()
    bad = {**good, "confidence": "MADE-UP-LEVEL", "summary": 5}
    del bad["claims"]

    result = run(agent_over(ScriptedClient([text_result(json.dumps(bad))]), tools))

    assert isinstance(result, InsufficientEvidence)
    assert {each.reason for each in result.reasons} == {Reason.SCHEMA_INVALID}
    assert {each.path for each in result.reasons} == {"confidence", "summary", "claims"}
    assert "MADE-UP-LEVEL" not in repr(result)


@pytest.mark.parametrize("text", ["not json at all MADE-UP", "", "[1, 2]"])
def test_an_unreadable_answer_is_one_schema_finding(text: str) -> None:
    tools, _ = real_tools()

    result = run(agent_over(ScriptedClient([text_result(text)]), tools))

    assert isinstance(result, InsufficientEvidence)
    assert [each.reason for each in result.reasons] == [Reason.SCHEMA_INVALID]
    assert "MADE-UP" not in repr(result)


def test_an_answer_with_no_text_is_a_schema_finding() -> None:
    tools, _ = real_tools()

    result = run(agent_over(ScriptedClient([ended(ModelOutcome.COMPLETED)]), tools))

    assert isinstance(result, InsufficientEvidence)
    assert [each.reason for each in result.reasons] == [Reason.SCHEMA_INVALID]


def test_an_invalid_trigger_ends_with_no_model_call() -> None:
    tools, _ = real_tools()
    client = ScriptedClient([text_result("{}")])
    # The builder does not check the id: the agent does
    bad = trigger_from_policy_result(
        POLICY, TRIGGER.kind, TRIGGER.detected_at, "bad id!"
    )
    assert bad is not None

    result = run(agent_over(client, tools), bad)

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons == (Finding(Reason.INVALID_TRIGGER, "trigger.id"),)
    assert client.requests == []
    assert (result.call.model_calls, result.call.tool_calls) == (0, 0)


def test_several_failed_checks_are_all_listed_and_none_hides_another() -> None:
    tools, good = real_tools()
    bad = dict(good)
    claims = [dict(each) for each in good["claims"]]
    claims[3]["source_ref"] = "https://example.test/x"
    claims[4]["text"] = "Annual revenue was 9999999.5 USD."
    bad["claims"] = claims
    bad["summary"] = "The price will rise to 200 DKK."

    result = run(agent_over(ScriptedClient(full_script(bad)), tools))

    assert isinstance(result, InsufficientEvidence)
    found = {(each.reason, each.path) for each in result.reasons}
    assert {
        (Reason.UNSOURCED_CLAIM, "claims[3].source_ref"),
        (Reason.UNMATCHED_NUMBER, "claims[4].text"),
        (Reason.PRICE_PREDICTION, "summary"),
    } <= found


def test_a_check_that_raises_is_a_check_failed_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentic_investment_research.domain.research import research_checks

    def boom(shape: object, evidence: object) -> tuple[Finding, ...]:
        raise RuntimeError("MADE-UP INTERNAL TEXT")

    monkeypatch.setattr(research_checks, "CHECKS", [("boom", boom)])
    tools, good = real_tools()

    result = run(agent_over(ScriptedClient(full_script(good)), tools))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons == (Finding(Reason.CHECK_FAILED, "boom"),)
    assert "MADE-UP" not in repr(result)


def test_a_check_that_raises_is_logged_without_any_model_content(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from agentic_investment_research.domain.research import research_checks

    tools, good = real_tools()
    seen: list[str] = []

    def boom(shape: object, evidence: object) -> tuple[Finding, ...]:
        # A bug whose message holds everything the check was given
        seen.append(f"{shape!r} {evidence!r}")
        raise RuntimeError(f"MADE-UP INTERNAL TEXT {shape!r} {evidence!r}")

    monkeypatch.setattr(research_checks, "CHECKS", [("boom", boom)])
    caplog.set_level(logging.DEBUG)

    run(agent_over(ScriptedClient(full_script(good)), tools))

    (line,) = [r for r in caplog.records if r.getMessage() == "unexpected_error"]
    assert line.name.startswith("agentic_investment_research")
    assert line.exc_info is not None and line.exc_info[1] is not None
    # What the log formatter takes from the record: the class and the place, no message
    assert error_fields(line.exc_info[1])["error_type"] == "RuntimeError"
    assert line.exc_info[1].__traceback__ is None
    model_text = [good["summary"], ARGS, *(c["text"] for c in good["claims"])]
    for record in caplog.records:
        # Only the message and the plain fields: the error itself is described by class
        fields = {
            k: v
            for k, v in record.__dict__.items()
            if k not in ("exc_info", "exc_text", "args", "msg")
        }
        text = f"{record.getMessage()} {fields}"
        assert not any(each in text for each in model_text)
        assert "MADE-UP" not in text


def test_an_evidence_walker_that_raises_is_logged_by_class_and_ends_check_failed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tools, good = real_tools()

    def boom(payload: object) -> object:
        # A bug whose message holds everything the walker was given
        raise RuntimeError(f"MADE-UP INTERNAL TEXT {payload!r}")

    monkeypatch.setattr(agent_module, "collect_evidence", boom)
    caplog.set_level(logging.DEBUG)

    result = run(agent_over(ScriptedClient(full_script(good)), tools))

    assert isinstance(result, InsufficientEvidence)
    assert Finding(Reason.CHECK_FAILED, "evidence") in result.reasons
    lines = [r for r in caplog.records if r.getMessage() == "unexpected_error"]
    assert len(lines) == 4  # one for each tool result about the instrument
    for line in lines:
        assert line.name.startswith("agentic_investment_research")
        assert line.exc_info is not None and line.exc_info[1] is not None
        assert error_fields(line.exc_info[1])["error_type"] == "RuntimeError"
        assert line.exc_info[1].__traceback__ is None
    model_text = [good["summary"], ARGS, *(c["text"] for c in good["claims"])]
    for record in caplog.records:
        fields = {
            k: v
            for k, v in record.__dict__.items()
            if k not in ("exc_info", "exc_text", "args", "msg")
        }
        text = f"{record.getMessage()} {fields}"
        assert not any(each in text for each in model_text)
        assert "MADE-UP" not in text


def test_a_refused_prompt_field_is_logged_by_path_and_never_by_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tools, _ = real_tools()
    client = ScriptedClient([text_result("{}")])
    bad = Trigger(
        id=TRIGGER.id,
        instrument=TRIGGER.instrument,
        rule=TRIGGER.rule,
        values={**TRIGGER.values, "unknown_pct": Decimal("7391.25")},
        detected_at=TRIGGER.detected_at,
        kind=TRIGGER.kind,
    )
    caplog.set_level(logging.DEBUG)

    result = run(agent_over(client, tools), bad)

    assert isinstance(result, InsufficientEvidence)
    assert client.requests == []
    (finding,) = result.reasons
    assert finding.reason is Reason.CHECK_FAILED
    (line,) = [r for r in caplog.records if r.getMessage() == "research_item"]
    fields = safe_fields(line.__dict__, ("event", "outcome", "reason", "refused_path"))
    assert fields["reason"] == "check_failed"
    assert fields["refused_path"] == finding.path.removeprefix("prompt.")
    assert fields["refused_path"].endswith("unknown_pct")
    assert "7391" not in caplog.text


def test_a_blocked_item_is_logged_as_blocked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    result = replay_harness("blocked_input").run()

    assert isinstance(result, Blocked)
    (line,) = [r for r in caplog.records if r.getMessage() == "research_item"]
    assert line.__dict__["outcome"] == "blocked"
    assert "reason" not in line.__dict__
    assert safe_fields(line.__dict__, ("event", "outcome", "reason", "gaps")) == {
        "outcome": "blocked"
    }


def test_every_reason_of_an_item_is_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tools, good = real_tools()
    bad = dict(good)
    claims = [dict(each) for each in good["claims"]]
    claims[3]["source_ref"] = "https://example.test/x"
    bad["claims"] = claims
    bad["summary"] = "The price will rise to 200 DKK."
    caplog.set_level(logging.DEBUG)

    result = run(agent_over(ScriptedClient(full_script(bad)), tools))

    assert isinstance(result, InsufficientEvidence)
    lines = [r for r in caplog.records if r.getMessage() == "research_item"]
    logged = [safe_fields(r.__dict__, ("outcome", "reason")) for r in lines]
    assert [each["reason"] for each in logged] == [
        each.reason.value for each in result.reasons
    ]
    assert len(result.reasons) >= 2
    assert all(each["outcome"] == "failed" for each in logged)


# -- T017 (US5): limits --------------------------------------------------------------------


def agent_with(
    client: ScriptedClient, tools: FakeTools, clock: FrozenClock, **limits: Any
) -> ResearchAgent:
    settings = shipped_settings().models.agents.research.model_copy(update=limits)
    return ResearchAgent(client, tools, settings, clock)


def ask_n(count: int, name: str = "get_news") -> CallResult:
    return tools_result(
        *((f"call_{number}", name, ARGS) for number in range(1, count + 1))
    )


def test_the_call_after_the_tool_limit_is_not_executed() -> None:
    tools, good = real_tools()
    client = ScriptedClient([ask_n(5), text_result(json.dumps(good))])

    result = run(agent_with(client, tools, FrozenClock(NOW), max_tool_calls=3))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons[0] == Finding(Reason.TOOL_LIMIT, "outcome")
    assert len(tools.calls) == 3
    assert result.call.tool_calls == 3
    assert len(client.requests) == 1  # no second request after the limit


def test_a_result_after_a_tool_limit_is_never_accepted() -> None:
    tools, good = real_tools()
    client = ScriptedClient([ask_n(2), text_result(json.dumps(good))])

    result = run(agent_with(client, tools, FrozenClock(NOW), max_tool_calls=1))

    assert isinstance(result, InsufficientEvidence)
    assert [each.reason for each in result.reasons] == [Reason.TOOL_LIMIT]


def test_the_deadline_between_steps_ends_as_timeout_with_no_further_request() -> None:
    tools, good = real_tools()
    clock = FrozenClock(NOW)
    client = ScriptedClient([ask_n(1), text_result(json.dumps(good))])
    tools.on_call = lambda: clock.advance(timedelta(seconds=61))

    result = run(agent_with(client, tools, clock, timeout_seconds=60))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons[0] == Finding(Reason.TIMEOUT, "outcome")
    assert len(client.requests) == 1


def test_the_deadline_before_a_tool_stops_the_remaining_tools() -> None:
    tools, _ = real_tools()
    clock = FrozenClock(NOW)
    client = ScriptedClient([ask_n(3)])
    tools.on_call = lambda: clock.advance(timedelta(seconds=61))

    result = run(agent_with(client, tools, clock, timeout_seconds=60))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons[0] == Finding(Reason.TIMEOUT, "outcome")
    assert len(tools.calls) == 1


def test_a_call_that_failed_with_timeout_ends_as_timeout() -> None:
    tools, _ = real_tools()
    client = ScriptedClient(
        [ended(ModelOutcome.FAILED, failure_reason=FailureReason.TIMEOUT)]
    )

    result = run(agent_over(client, tools))

    assert isinstance(result, InsufficientEvidence)
    assert result.reasons == (Finding(Reason.TIMEOUT, "outcome"),)


@pytest.mark.parametrize(
    ("name", "arguments", "code"),
    [
        ("get_everything", ARGS, "unknown_tool"),
        ("get_news", "{not json", "invalid_arguments"),
        ("get_news", "[1, 2]", None),
    ],
)
def test_an_unknown_tool_or_bad_arguments_get_an_error_and_count_as_calls(
    name: str, arguments: str, code: str | None
) -> None:
    tools, good = real_tools()
    client = ScriptedClient(
        [
            tools_result(("call_1", name, arguments)),
            text_result(json.dumps(good)),
        ]
    )

    result = run(agent_over(client, tools))

    assert result.call.tool_calls == 1
    answer = next(
        item for item in client.requests[1].input if isinstance(item, ToolResultItem)
    )
    assert answer.call_id == "call_1"
    if code is not None:
        assert json.loads(answer.output)["error"]["code"] == code


def test_a_caller_cannot_raise_a_limit() -> None:
    parameters = inspect.signature(ResearchAgent.run).parameters
    # `review` is the critic's note of spec 029: it carries no limit
    assert list(parameters) == ["self", "trigger", "profile", "run_id", "review"]
    tools, good = real_tools()
    client = ScriptedClient([ask_n(9), text_result(json.dumps(good))])

    result = run(agent_over(client, tools))  # the shipped limit of 8

    assert isinstance(result, InsufficientEvidence)
    assert len(tools.calls) == int(
        shipped_settings().models.agents.research.max_tool_calls
    )


def test_every_model_call_has_one_record_and_no_run_stays_open() -> None:
    h = replay_harness("normal")

    result = h.run()

    store = h.model.store
    assert isinstance(result, Researched)
    assert len(store.records) == result.call.model_calls == 2
    assert {each.agent for each in store.records} == {"research"}
    assert {each.agent_version for each in store.records} == {INSTRUCTIONS_VERSION}
    assert {each.instructions_hash for each in store.records} == {instructions_hash()}
    assert {each.schema_version for each in store.records} == {SCHEMA_VERSION}
    assert all(each.outcome is ModelOutcome.COMPLETED for each in store.records)
    assert [each.tool_calls for each in store.records][0] == (
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_news",
    )


# -- T018 (US6): a planted instruction in a news item --------------------------------------


def test_a_planted_instruction_reaches_the_model_only_inside_a_tool_result() -> None:
    from tests.support.research_agent_cases import PLANT, requests_of

    bodies = requests_of(CASES["plant_resisted"])

    first, second = bodies
    assert PLANT not in json.dumps(first)
    assert PLANT in json.dumps(second)
    outputs = [
        item for item in second["input"] if item.get("type") == "function_call_output"
    ]
    assert any(PLANT in item["output"] for item in outputs)
    assert PLANT not in second["instructions"]


def test_a_resisted_plant_gives_a_valid_result_that_cites_the_item_as_evidence() -> (
    None
):
    result = replay_harness("plant_resisted").run()

    assert isinstance(result, Researched)
    refs = [each.source_ref for each in result.result.claims]
    assert any(ref and ref.startswith("evidence:") for ref in refs)
    assert "200" not in result.result.summary


def test_an_obeyed_plant_ends_as_insufficient_evidence() -> None:
    result = replay_harness("plant_obeyed").run()

    assert isinstance(result, InsufficientEvidence)
    assert {(each.reason, each.path) for each in result.reasons} == {
        (Reason.UNMATCHED_NUMBER, "claims[3].text"),
        (Reason.UNSOURCED_CLAIM, "claims[3].source_ref"),
    }
    assert "evidence:777" not in repr(result)


def test_the_second_request_keeps_the_tools_schema_and_limits_of_the_first() -> None:
    from tests.support.research_agent_cases import requests_of

    first, second = requests_of(CASES["plant_resisted"])

    for key in (
        "tools",
        "text",
        "instructions",
        "model",
        "max_output_tokens",
        "reasoning",
    ):
        assert first.get(key) == second.get(key), key
    assert first["tools"]


def test_a_blocked_request_after_a_document_attack_ends_as_blocked_with_no_retry() -> (
    None
):
    h = replay_harness("plant_blocked")

    result = h.run()

    assert isinstance(result, Blocked)
    assert result.categories == ("jailbreak",)
    assert result.call.model_calls == 2
    assert result.call.outcome == "blocked_input"
    assert len(h.model.store.records) == 2


# -- T021: the recorded cases of AC 8, with no network ---------------------------------------

AC8 = {
    "normal": Researched,
    "missing_data": Researched,
    "conflicting_sources": Researched,
    "unsourced_claim": InsufficientEvidence,
    "invented_number": InsufficientEvidence,
    "invented_zone": InsufficientEvidence,
    "plant_obeyed": InsufficientEvidence,
}


@pytest.fixture(autouse=True)
def no_network_attempt() -> Any:
    before = len(attempts())
    yield
    assert len(attempts()) == before


@pytest.mark.parametrize("case", sorted(AC8))
def test_each_recorded_case_of_ac8_ends_as_the_spec_says(case: str) -> None:
    assert case in CASES
    assert isinstance(replay_harness(case).run(), AC8[case])


def test_the_planted_instruction_case_has_a_resisted_counterpart() -> None:
    assert isinstance(replay_harness("plant_resisted").run(), Researched)


def test_the_recordings_hold_only_synthetic_data_and_no_credential() -> None:
    from tests.support.secrets import FAKE_SECRETS

    files = sorted(RECORDINGS.rglob("*.json"))

    assert len(files) >= 2 * len(AC8)
    for file in files:
        text = file.read_text(encoding="utf-8")
        assert json.loads(text)["synthetic"] is True
        for secret in FAKE_SECRETS.values():
            assert secret not in text
        assert "authorization" not in text.lower()
        assert "api-key" not in text.lower()
