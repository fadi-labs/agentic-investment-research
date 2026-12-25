"""The critic agent (spec 029, T006, REQ-001 to REQ-004, US2-AS1 and AS5)."""

import asyncio
import json
import logging
from enum import StrEnum
from typing import Any

import pytest

import agentic_investment_research.agents.critic.agent as critic_module
from agentic_investment_research.agents.critic.agent import (
    AGENT_NAME,
    CriticAgent,
    Critiqued,
    CritiqueOutcome,
)
from agentic_investment_research.agents.critic.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.critic.schema import SCHEMA_VERSION
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.application.research.critic_input import (
    cited_references,
)
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.model_calls import FailureReason, ModelOutcome
from agentic_investment_research.domain.research.critic_loop import IssueType, Verdict
from agentic_investment_research.domain.research.research import (
    Blocked,
    InsufficientEvidence,
    Reason,
)
from tests.support.research_agent_cases import SIX, normal_result, refs_of
from tests.support.research_agent_fakes import (
    ScriptedClient,
    blocked,
    ended,
    populated_rig,
    text_result,
    tool_payload,
)
from tests.support.research_run_cases import replay_critic
from tests.support.research_run_fakes import (
    ISSUE_DETAIL,
    critic_says,
    critique_json,
    issue,
)


def run(script: list[Any]) -> tuple[CritiqueOutcome, ScriptedClient]:
    rig = populated_rig()
    refs = refs_of(rig)
    result = ResearchResult.model_validate(normal_result(refs))
    payloads = [tool_payload(rig, name) for name in SIX]
    client = ScriptedClient(script)
    agent = CriticAgent(client, Narrowing())
    outcome = asyncio.run(agent.run(result, payloads, 1, "t-1"))
    return outcome, client


def test_the_request_holds_the_instructions_the_strict_schema_and_no_tools() -> None:
    outcome, client = run([critic_says()])

    assert isinstance(outcome, Critiqued)
    assert len(client.requests) == 1
    request, context = client.requests[0], client.contexts[0]
    assert request.agent == AGENT_NAME == "critic"
    assert request.instructions == instructions_text()
    assert list(request.tools) == []
    assert request.schema is not None
    assert request.schema.name == "CritiqueResult"
    assert request.schema.schema["additionalProperties"] is False
    assert (
        context.agent,
        context.agent_version,
        context.instructions_hash,
        context.schema_version,
    ) == ("critic", INSTRUCTIONS_VERSION, instructions_hash(), SCHEMA_VERSION)


def test_the_message_is_the_result_and_the_cited_evidence() -> None:
    _, client = run([critic_says()])
    rig = populated_rig()
    refs = refs_of(rig)

    message = json.loads(client.requests[0].input[0].content)  # type: ignore[union-attr]

    assert set(message) == {"research_result", "evidence"}
    cited = set(cited_references(normal_result(refs))) - {refs.trigger}
    assert {each["ref"] for each in message["evidence"]} == cited


def test_a_valid_critique_is_returned_with_the_call_metadata() -> None:
    outcome, _ = run([critic_says("revise", issue("overconfidence"), issue("other"))])

    assert isinstance(outcome, Critiqued)
    assert outcome.verdict is Verdict.REVISE
    assert outcome.issue_types == (IssueType.OVERCONFIDENCE, IssueType.OTHER)
    call = outcome.call
    assert (call.agent, call.version, call.schema_version) == (
        "critic",
        INSTRUCTIONS_VERSION,
        SCHEMA_VERSION,
    )
    assert call.instructions_hash == instructions_hash()
    assert (call.model_calls, call.tool_calls, call.outcome) == (1, 0, "completed")
    assert len(call.input_hash) == 64


@pytest.mark.parametrize(
    ("text", "paths"),
    [
        ("not json at all", {"output"}),
        (critique_json("accept", issue("tone")), {"issues[0].type"}),
        (critique_json("maybe"), {"verdict"}),
        (critique_json("accept", extra="MADE-UP-FIELD"), {"?"}),
        (critique_json("revise"), {"issues"}),
        (critique_json("reject"), {"issues"}),
        (critique_json("accept", issue(detail="x" * 501)), {"issues[0].detail"}),
    ],
)
def test_an_invalid_critique_ends_critique_invalid_with_field_names_only(
    text: str, paths: set[str]
) -> None:
    outcome, client = run([text_result(text)])

    assert isinstance(outcome, InsufficientEvidence)
    assert {each.reason for each in outcome.reasons} == {Reason.CRITIQUE_INVALID}
    assert {each.path for each in outcome.reasons} == paths
    assert "MADE-UP-FIELD" not in repr(outcome)
    assert len(client.requests) == 1  # nothing is re-asked or repaired


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ended(ModelOutcome.REFUSED), Reason.REFUSED),
        (ended(ModelOutcome.INCOMPLETE, text="partial"), Reason.OUTPUT_TRUNCATED),
        (ended(ModelOutcome.FILTERED_OUTPUT), Reason.SAFETY_FILTER),
        (ended(ModelOutcome.FAILED), Reason.MODEL_FAILED),
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.TIMEOUT),
            Reason.TIMEOUT,
        ),
        (ended(ModelOutcome.BUDGET_REACHED), Reason.BUDGET_REACHED),
    ],
)
def test_other_ends_map_as_in_the_end_state_matrix(answer: Any, reason: Reason) -> None:
    outcome, client = run([answer])

    assert isinstance(outcome, InsufficientEvidence)
    assert [each.reason for each in outcome.reasons] == [reason]
    assert len(client.requests) == 1


def test_a_blocked_input_ends_blocked_with_categories_only() -> None:
    outcome, client = run([blocked("jailbreak")])

    assert isinstance(outcome, Blocked)
    assert outcome.categories == ("jailbreak",)
    assert len(client.requests) == 1


def test_no_log_line_or_repr_holds_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        outcome, _ = run([critic_says("reject", issue())])

    assert isinstance(outcome, Critiqued)
    everything = " ".join(
        [repr(outcome), repr(outcome.call), *(r.getMessage() for r in caplog.records)]
    )
    assert ISSUE_DETAIL not in everything
    assert all(ISSUE_DETAIL not in str(r.__dict__) for r in caplog.records)


SEEDED = {
    "unsupported_claim": (Verdict.REVISE, IssueType.UNSUPPORTED_CLAIM),
    "overconfidence": (Verdict.REVISE, IssueType.OVERCONFIDENCE),
    "missing_bear_case": (Verdict.REVISE, IssueType.MISSING_BEAR_CASE),
    "stale_data": (Verdict.REJECT, IssueType.STALE_DATA),
    "accept_with_issues": (Verdict.ACCEPT, IssueType.OTHER),
}


@pytest.mark.parametrize("name", sorted(SEEDED))
def test_each_seeded_issue_is_read_from_the_recorded_critique(name: str) -> None:
    verdict, kind = SEEDED[name]

    outcome = replay_critic(name).go()

    assert isinstance(outcome, Critiqued)
    assert outcome.verdict is verdict
    assert outcome.issue_types == (kind,)


def test_a_recorded_accept_has_no_issue() -> None:
    outcome = replay_critic("accept").go()

    assert isinstance(outcome, Critiqued)
    assert (outcome.verdict, outcome.issue_types) == (Verdict.ACCEPT, ())


def test_figures_in_an_issue_detail_are_only_text_of_the_critique() -> None:
    outcome = replay_critic("issue_with_figures").go()

    assert isinstance(outcome, Critiqued)
    (found,) = outcome.result.issues
    assert "123.45" in found.detail and "200 DKK" in found.detail
    # Nothing but the in-memory critique holds them
    assert "123.45" not in repr(outcome) and "200 DKK" not in repr(outcome)


def test_a_type_the_domain_does_not_know_ends_critique_invalid_and_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Fewer(StrEnum):  # the domain after a drift: one type fewer than the schema
        OTHER = "other"

    monkeypatch.setattr(critic_module, "IssueType", Fewer)

    outcome, client = run([critic_says("revise", issue("stale_data"))])

    assert isinstance(outcome, InsufficientEvidence)
    assert [(each.reason, each.path) for each in outcome.reasons] == [
        (Reason.CRITIQUE_INVALID, "issues[0].type")
    ]
    assert len(client.requests) == 1
