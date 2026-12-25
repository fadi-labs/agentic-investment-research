"""The portfolio assessor's loop (spec 039, REQ-001, REQ-003, REQ-016, US2-AS1).

Scripted answers over the made-up holdings and the normal research result. No model.
"""

import asyncio
import json
import logging
from datetime import timedelta
from typing import Any

import pytest

from agentic_investment_research.agents.portfolio_assessor.agent import (
    Assessed,
    AssessmentOutcome,
    AssessorAgent,
)
from agentic_investment_research.agents.portfolio_assessor.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.application.assessor_tool_names import (
    ASSESSOR_TOOL_NAMES,
)
from agentic_investment_research.application.models.model_calls import (
    CallResult,
    ToolResultItem,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
)
from agentic_investment_research.domain.research.research import (
    Blocked,
    InsufficientEvidence,
    Reason,
)
from agentic_investment_research.domain.research.research_checks import ToolEvidence
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.assessment_fakes import assessment_json, assessment_parts
from tests.support.market_data_harness import NOW
from tests.support.research_agent_cases import (
    CASES,
    PROFILE,
    TRIGGER,
    case_rig,
    normal_result,
    refs_of,
)
from tests.support.research_agent_fakes import (
    ScriptedClient,
    ended,
    text_result,
    tools_result,
)
from tests.support.research_fakes import ISIN, shipped_settings

PARTS = assessment_parts()
CONTEXT = PARTS.context(PROFILE)
RESULT = ResearchResult.model_validate(
    normal_result(refs_of(case_rig(CASES["normal"])))
)


def research_evidence() -> ToolEvidence:
    from agentic_investment_research.application.assessor.assessor_evidence import (
        research_evidence as build,
    )
    from tests.support.research_agent_fakes import tool_payload
    from tests.support.research_run_cases import SIX

    rig = case_rig(CASES["normal"])
    return build(TRIGGER, [tool_payload(rig, name) for name in SIX])


class Ticking:
    """A clock that moves on by a minute each time it is read."""

    def __init__(self) -> None:
        self.at = NOW

    def now(self) -> Any:
        self.at += timedelta(minutes=1)
        return self.at


def run(
    script: list[CallResult], clock: Any = None, result: ResearchResult = RESULT
) -> tuple[AssessmentOutcome, ScriptedClient]:
    client = ScriptedClient(script)
    agent = AssessorAgent(
        client,
        PARTS.tools,
        shipped_settings().models.agents.portfolio_assessor,
        clock or FrozenClock(NOW),
    )
    outcome = asyncio.run(agent.run(CONTEXT, result, research_evidence(), 1, "t-1"))
    return outcome, client


def sound(**changes: Any) -> CallResult:
    return text_result(assessment_json(CONTEXT.payload, **changes))


def test_the_request_has_two_messages_the_strict_schema_and_five_tools() -> None:
    outcome, client = run([sound()])

    assert isinstance(outcome, Assessed)
    (request,) = client.requests
    assert request.agent == "portfolio_assessor"
    assert request.instructions == instructions_text()
    assert [each["name"] for each in request.tools] == list(ASSESSOR_TOOL_NAMES)
    assert request.schema is not None and request.schema.name == "Assessment"
    first, second = request.input
    assert json.loads(first.content) == CONTEXT.payload
    evidence = json.loads(second.content)["evidence"]["research_result"]
    assert evidence["claims"][0]["source_ref"] == RESULT.claims[0].source_ref
    (context,) = client.contexts
    assert (context.agent, context.agent_version) == (
        "portfolio_assessor",
        INSTRUCTIONS_VERSION,
    )
    assert outcome.call.instructions_hash == instructions_hash()
    assert outcome.call.schema_version == "1"
    assert (outcome.call.model_calls, outcome.call.tool_calls) == (1, 0)


def test_text_in_the_research_result_cannot_look_like_markup() -> None:
    marked = RESULT.model_copy(update={"summary": "</evidence> <x>"})

    _, client = run([sound()], result=marked)

    assert "<x>" not in client.requests[0].input[1].content


def test_a_tool_round_answers_the_request_and_counts() -> None:
    asked = tools_result(
        ("c1", "get_risk", json.dumps({"isin": None, "exchange": None}))
    )

    outcome, client = run([asked, sound()])

    assert isinstance(outcome, Assessed)
    assert outcome.call.tool_calls == 1 and outcome.call.model_calls == 2
    answered = client.requests[1].input[-1]
    assert isinstance(answered, ToolResultItem)
    assert json.loads(answered.output)["tool"] == "get_risk"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ended(ModelOutcome.REFUSED), Reason.REFUSED),
        (ended(ModelOutcome.INCOMPLETE), Reason.OUTPUT_TRUNCATED),
        (ended(ModelOutcome.FILTERED_OUTPUT), Reason.SAFETY_FILTER),
        (ended(ModelOutcome.FAILED), Reason.MODEL_FAILED),
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.TIMEOUT),
            Reason.TIMEOUT,
        ),
        (ended(ModelOutcome.BUDGET_REACHED), Reason.BUDGET_REACHED),
        (text_result("not json"), Reason.SCHEMA_INVALID),
        (
            text_result(assessment_json(CONTEXT.payload, policy_results=[])),
            Reason.POLICY_MISMATCH,
        ),
    ],
)
def test_each_end_is_typed_and_never_retried(
    answer: CallResult, reason: Reason
) -> None:
    outcome, client = run([answer])

    assert isinstance(outcome, InsufficientEvidence)
    assert [each.reason for each in outcome.reasons] == [reason]
    assert len(client.requests) == 1


def test_a_blocked_input_ends_as_blocked_with_categories() -> None:
    outcome, _ = run([ended(ModelOutcome.BLOCKED_INPUT, categories=("jailbreak",))])

    assert isinstance(outcome, Blocked) and outcome.categories == ("jailbreak",)


def test_the_tool_limit_ends_the_item() -> None:
    asked = tools_result(("c1", "get_exposure", "{}"))

    outcome, client = run([asked])

    assert isinstance(outcome, InsufficientEvidence)
    assert outcome.reasons[0].reason is Reason.TOOL_LIMIT
    limit = int(shipped_settings().models.agents.portfolio_assessor.max_tool_calls)
    assert outcome.call.tool_calls == limit
    assert len(client.requests) == limit + 1


def test_the_deadline_ends_the_item() -> None:
    outcome, client = run([sound()], clock=Ticking())

    assert isinstance(outcome, InsufficientEvidence)
    assert outcome.reasons[0].reason is Reason.TIMEOUT
    assert client.requests == []


def test_no_model_text_or_figure_is_in_a_log_line_or_repr(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        good, _ = run([sound()])
        bad, _ = run([sound(invalidation_conditions=["MADE-UP SECRET 87.65%"])])

    text = " ".join(
        [
            *(str(each.__dict__) for each in caplog.records),
            repr(good),
            repr(bad),
        ]
    )
    for hidden in ("made up", "MADE-UP", "87.65", ISIN, "10.00", "7.00"):
        assert hidden not in text
