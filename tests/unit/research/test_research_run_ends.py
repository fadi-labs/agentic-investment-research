"""How every end of an item is typed (spec 029, T013, REQ-012, REQ-013, REQ-015, REQ-017,
US4-AS1 to AS4, AS7 to AS9): one case for each row of the end-state matrix."""

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.agents.critic.agent import CriticAgent
from agentic_investment_research.agents.portfolio_assessor.agent import AssessorAgent
from agentic_investment_research.agents.research.agent import ResearchAgent
from agentic_investment_research.application.models.model_calls import ModelCallError
from agentic_investment_research.application.research.item_facts import ItemFactsReader
from agentic_investment_research.domain.model_calls import FailureReason, ModelOutcome
from agentic_investment_research.domain.research.critic_loop import IssueType
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemInsufficient,
    Stage,
)
from agentic_investment_research.domain.research.research import Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from agentic_investment_research.infrastructure.telemetry.logs import error_fields
from agentic_investment_research.orchestration.research_run.run import ResearchRun
from tests.support.assessment_fakes import assessment_parts
from tests.support.market_data_harness import NOW
from tests.support.research_agent_cases import (
    CASES,
    PROFILE,
    TRIGGER,
    case_rig,
)
from tests.support.research_agent_fakes import (
    blocked,
    ended,
    text_result,
    tools_result,
)
from tests.support.research_fakes import shipped_settings
from tests.support.research_run_cases import (
    RUN_RECORDINGS,
    item,
    replay_run,
    run_harness,
    run_rig,
)
from tests.support.research_run_fakes import (
    ISSUE_DETAIL,
    FakeFacts,
    Rigged,
    after_research,
    assessed,
    critic_says,
    issue,
    research_script,
)

SECRET = "MADE-UP MODEL TEXT 91c3"


def test_a_critic_accept_ends_accepted() -> None:
    (only,) = Rigged(after_research(critic_says("accept"), assessed())).go()

    assert isinstance(only, ItemAccepted)


def test_a_critic_reject_ends_insufficient_with_issue_types() -> None:
    (only,) = Rigged(after_research(critic_says("reject", issue("stale_data")))).go()

    assert isinstance(only, ItemInsufficient)
    assert (only.stage, only.issue_types) == (Stage.CRITIC, (IssueType.STALE_DATA,))
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]


def test_a_revise_at_the_limit_ends_insufficient_critic_rejected() -> None:
    (only,) = Rigged(
        after_research(critic_says("revise", issue("other"))), rounds=0
    ).go()

    assert isinstance(only, ItemInsufficient)
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (text_result("not json"), Reason.CRITIQUE_INVALID),
        (ended(ModelOutcome.REFUSED), Reason.REFUSED),
        (ended(ModelOutcome.INCOMPLETE, text="part"), Reason.OUTPUT_TRUNCATED),
        (ended(ModelOutcome.FILTERED_OUTPUT), Reason.SAFETY_FILTER),
        (ended(ModelOutcome.FAILED), Reason.MODEL_FAILED),
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.TIMEOUT),
            Reason.TIMEOUT,
        ),
    ],
)
def test_a_critic_end_without_a_verdict_ends_insufficient_with_its_reason(
    answer: Any, reason: Reason
) -> None:
    rigged = Rigged(after_research(answer))

    (only,) = rigged.go()

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.CRITIC
    assert [each.reason for each in only.reasons] == [reason]
    assert only.issue_types == ()
    assert only.facts.facts  # the same facts and links as an accepted item


def test_a_critic_block_ends_blocked_at_the_critic_stage_without_a_retry() -> None:
    rigged = Rigged(after_research(blocked("jailbreak")))

    (only,) = rigged.go()

    assert isinstance(only, ItemBlocked)
    assert (only.stage, only.categories) == (Stage.CRITIC, ("jailbreak",))
    assert len(rigged.client.requests) == 3  # two for research, one for the critic


def test_a_research_block_ends_blocked_at_the_research_stage_and_skips_the_critic() -> (
    None
):
    rigged = Rigged([blocked("jailbreak")])

    (only,) = rigged.go()

    assert isinstance(only, ItemBlocked)
    assert (only.stage, only.categories) == (Stage.RESEARCH, ("jailbreak",))
    assert len(rigged.client.requests) == 1
    assert [each.agent for each in only.calls] == ["research"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ended(ModelOutcome.REFUSED), Reason.REFUSED),
        (ended(ModelOutcome.FILTERED_OUTPUT), Reason.SAFETY_FILTER),
        (ended(ModelOutcome.INCOMPLETE, text="part"), Reason.OUTPUT_TRUNCATED),
        (ended(ModelOutcome.FAILED), Reason.MODEL_FAILED),
    ],
)
def test_a_research_end_without_a_result_skips_the_critic(
    answer: Any, reason: Reason
) -> None:
    rigged = Rigged([answer])

    (only,) = rigged.go()

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert [each.reason for each in only.reasons] == [reason]
    assert len(rigged.client.requests) == 1


def test_a_blocked_item_in_a_list_leaves_the_others_running_in_order() -> None:
    script = [
        blocked("jailbreak"),
        *after_research(critic_says("accept"), assessed(), identifier="t-2"),
    ]
    rigged = Rigged(script)

    results = rigged.go("t-1", "t-2")

    assert [type(each) for each in results] == [ItemBlocked, ItemAccepted]
    assert [each.item_id for each in results] == ["t-1", "t-2"]


def test_every_result_gets_the_facts_exactly_once() -> None:
    facts = FakeFacts()
    script = [
        blocked("jailbreak"),
        *after_research(critic_says("reject", issue()), identifier="t-2"),
        *after_research(critic_says("accept"), assessed(), identifier="t-3"),
    ]

    Rigged(script, facts).go("t-1", "t-2", "t-3")

    assert facts.calls == ["t-1", "t-2", "t-3"]


def test_an_unexpected_error_ends_only_that_item_workflow_failed_with_the_step(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom() -> None:
        if len(rigged.client.requests) == 3:  # the critic's call of the first item
            # The answers that the item would have taken: the critic's and the assessor's
            del rigged.client.script[:2]
            raise RuntimeError(SECRET)

    rigged = Rigged(
        [
            *after_research(critic_says("accept"), assessed()),
            *after_research(critic_says("accept"), assessed(), identifier="t-2"),
        ],
        on_call=boom,
    )

    with caplog.at_level(logging.DEBUG):
        first, second = rigged.go("t-1", "t-2")

    assert isinstance(first, ItemInsufficient)
    assert first.stage is Stage.WORKFLOW
    assert [(each.reason, each.path) for each in first.reasons] == [
        (Reason.WORKFLOW_FAILED, "critic")
    ]
    assert first.facts.facts
    assert isinstance(second, ItemAccepted)
    lines = [each for each in caplog.records if each.getMessage() == "unexpected_error"]
    (line,) = lines
    assert line.exc_info is not None
    fields = error_fields(line.exc_info[1])
    assert fields["error_type"] == "RuntimeError"
    assert fields["error_location"]
    assert SECRET not in repr(first)


def test_a_failure_of_the_call_record_stops_the_run() -> None:
    def cannot_record() -> None:
        raise ModelCallError("store")

    rigged = Rigged(research_script(), on_call=cannot_record)

    with pytest.raises(ModelCallError):
        rigged.go("t-1", "t-2")


def test_a_facts_reader_that_raises_still_gives_the_typed_end_with_a_gap() -> None:
    facts = FakeFacts(raises=RuntimeError(SECRET))

    (only,) = Rigged(after_research(critic_says("accept"), assessed()), facts).go()

    assert isinstance(only, ItemAccepted)
    assert only.facts.facts == () and only.facts.links == ()
    assert [(each.tool, each.mark) for each in only.facts.gaps] == [
        ("facts", "unavailable")
    ]
    assert len(facts.calls) == 1


def test_no_result_log_line_or_repr_holds_model_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    script = after_research(critic_says("reject", issue("other", ISSUE_DETAIL)))

    with caplog.at_level(logging.DEBUG):
        results = Rigged(script).go()

    shown = " ".join(repr(each) for each in results)
    logged = " ".join(str(each.__dict__) for each in caplog.records)
    assert ISSUE_DETAIL not in shown + logged


def test_the_real_facts_reader_gives_every_end_the_same_kinds_of_facts() -> None:
    rig = case_rig(CASES["normal"])
    reference = ItemFactsReader(rig.tools).facts(TRIGGER, PROFILE)
    rigged = Rigged([blocked()])
    rigged.run = ResearchRun(
        ResearchAgent(
            rigged.client,
            rig.tools,
            shipped_settings().models.agents.research,
            FrozenClock(NOW),
        ),
        CriticAgent(rigged.client, rig.tools.narrowing),
        AssessorAgent(
            rigged.client,
            assessment_parts().tools,
            shipped_settings().models.agents.portfolio_assessor,
            FrozenClock(NOW),
        ),
        assessment_parts().reader,
        ItemFactsReader(rig.tools),
        1,
        clock=FrozenClock(NOW),
    )

    (only,) = rigged.go()

    assert isinstance(only, ItemBlocked)
    assert only.facts == reference


def test_an_unexpected_error_in_a_send_back_names_the_send_back_step() -> None:
    def boom() -> None:
        if len(rigged.client.requests) == 4:  # the first request after the send-back
            raise RuntimeError(SECRET)

    rigged = Rigged(
        after_research(critic_says("revise", issue("overconfidence"))),
        on_call=boom,
    )

    (only,) = rigged.go()

    assert isinstance(only, ItemInsufficient)
    assert [(each.reason, each.path) for each in only.reasons] == [
        (Reason.WORKFLOW_FAILED, "send_back")
    ]
    assert only.rounds == 1


def test_an_empty_list_gives_an_empty_result_and_no_call() -> None:
    rigged = Rigged([])

    result = asyncio.run(rigged.run.run([], 1))

    assert result.results == ()
    assert result.summary.items == 0
    assert (result.summary.model_calls, result.summary.tool_calls) == (0, 0)
    assert rigged.client.requests == []


def test_the_same_item_twice_is_handled_as_given_each_time() -> None:
    facts = FakeFacts()
    script = [
        *after_research(critic_says("accept"), assessed()),
        *after_research(critic_says("accept"), assessed()),
    ]

    first, second = Rigged(script, facts).go("t-1", "t-1")

    assert isinstance(first, ItemAccepted) and isinstance(second, ItemAccepted)
    assert first.item_id == second.item_id == "t-1"
    assert facts.calls == ["t-1", "t-1"]


def test_a_missing_recording_ends_the_item_model_failed_at_the_research_stage() -> None:
    harness = replay_run("normal")
    sent = harness.model.store

    (only,) = harness.go([item("t-9")]).results  # no recording is made for t-9

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert [(each.reason, each.path) for each in only.reasons] == [
        (Reason.MODEL_FAILED, "outcome")
    ]
    assert only.facts.facts  # facts and links as for any other end
    assert sent.records == []  # nothing was sent anywhere else


def test_a_missing_recording_of_the_critic_ends_the_item_at_the_critic_stage() -> None:
    # The recordings of this case hold the research requests and no critic request
    harness = run_harness(
        ReplayModelTransport(RUN_RECORDINGS / "budget_at_critic"), run_rig()
    )

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.CRITIC
    assert [each.reason for each in only.reasons] == [Reason.MODEL_FAILED]
    assert only.calls  # the research call is kept


# -- Spec 039: the assessor step (US3-AS3 to AS6) -----------------------------------------


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ended(ModelOutcome.REFUSED), Reason.REFUSED),
        (ended(ModelOutcome.INCOMPLETE, text="part"), Reason.OUTPUT_TRUNCATED),
        (ended(ModelOutcome.FILTERED_OUTPUT), Reason.SAFETY_FILTER),
        (ended(ModelOutcome.FAILED), Reason.MODEL_FAILED),
        (
            ended(ModelOutcome.FAILED, failure_reason=FailureReason.TIMEOUT),
            Reason.TIMEOUT,
        ),
        (text_result("not json"), Reason.SCHEMA_INVALID),
        (assessed(policy_results=[]), Reason.POLICY_MISMATCH),
        (tools_result(("c1", "get_exposure", "{}")), Reason.TOOL_LIMIT),
    ],
)
def test_an_assessor_end_without_an_assessment_keeps_facts_and_links(
    answer: Any, reason: Reason
) -> None:
    rigged = Rigged(after_research(critic_says("accept"), answer))

    (only,) = rigged.go()

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.ASSESSOR
    assert [each.reason for each in only.reasons] == [reason]
    assert only.facts.facts and only.facts.links
    assert [each.agent for each in only.calls] == [
        "research",
        "critic",
        "portfolio_assessor",
    ]
    if reason is not Reason.TOOL_LIMIT:
        assert len(rigged.client.requests) == 4  # nothing is retried


def test_a_block_of_the_assessors_input_ends_blocked_with_categories() -> None:
    rigged = Rigged(after_research(critic_says("accept"), blocked("jailbreak")))

    (only,) = rigged.go()

    assert isinstance(only, ItemBlocked)
    assert (only.stage, only.categories) == (Stage.ASSESSOR, ("jailbreak",))
    assert only.facts.facts and only.facts.links
    assert len(rigged.client.requests) == 4


class FailingContext:
    """A context read that fails for the first item only."""

    def __init__(self) -> None:
        self.calls = 0

    def context(self, profile: Any, proposed_weight_pct: Any) -> Any:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(SECRET)
        return assessment_parts().reader.context(profile, proposed_weight_pct)


def test_a_failed_context_read_ends_only_that_item_as_workflow_failed() -> None:
    script = [
        *after_research(critic_says("accept")),
        *after_research(critic_says("accept"), assessed(), identifier="t-2"),
    ]

    first, second = Rigged(script, context=FailingContext()).go("t-1", "t-2")

    assert isinstance(first, ItemInsufficient)
    assert first.stage is Stage.WORKFLOW
    assert [(each.reason, each.path) for each in first.reasons] == [
        (Reason.WORKFLOW_FAILED, "assessor")
    ]
    assert first.facts.facts and SECRET not in repr(first)
    assert isinstance(second, ItemAccepted)


def test_a_missing_assessor_recording_ends_the_item_model_failed(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "normal"
    shutil.copytree(RUN_RECORDINGS / "normal", folder)
    recordings = sorted(folder.iterdir())
    for each in recordings[-2:]:  # the assessor's two requests
        each.unlink()
    harness = run_harness(ReplayModelTransport(folder), run_rig())

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.ASSESSOR
    assert [each.reason for each in only.reasons] == [Reason.MODEL_FAILED]
