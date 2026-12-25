"""The research run (spec 029, T008 and following). Recordings over the replay client."""

import asyncio
import dataclasses
import inspect
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import agentic_investment_research.agents.critic.agent as critic_module
import agentic_investment_research.orchestration.research_run.steps as steps_module
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
    CategoryInputs,
    CategoryNote,
    decide_category,
)
from agentic_investment_research.domain.research.critic_loop import IssueType
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemInsufficient,
    RunResult,
    RunSummary,
    Stage,
)
from agentic_investment_research.domain.research.research import Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.interfaces.composition import make_research_run
from tests.network_guard import attempts
from tests.support.assessment_fakes import assessment_json, assessment_parts
from tests.support.market_data_harness import NOW
from tests.support.research_agent_cases import (
    PROFILE,
    SIX,
    Answer,
    Capture,
    ask,
    filtered,
    normal_result,
    refs_of,
    refusal,
    says_result,
)
from tests.support.research_agent_fakes import (
    FakeTools,
    ScriptedClient,
    blocked,
    ended,
    text_result,
)
from tests.support.research_fakes import shipped_settings
from tests.support.research_run_cases import (
    CRITIC_RECORDINGS,
    RUN_RECORDINGS,
    RunHarness,
    assessed_answer,
    critic_answer,
    item,
    replay_run,
    run_harness,
    run_rig,
    write_all,
)
from tests.support.research_run_fakes import (
    ISSUE_DETAIL,
    Rigged,
    after_research,
    assessed,
    critic_says,
    issue,
)


def test_research_then_critic_end_accepted_with_both_agents_call_metadata_and_facts() -> (
    None
):
    harness = replay_run("normal")

    result = harness.go()

    (only,) = result.results
    assert isinstance(only, ItemAccepted)
    assert [(each.agent, each.model_calls) for each in only.calls] == [
        ("research", 2),
        ("critic", 1),
        ("portfolio_assessor", 2),
    ]
    assert only.rounds == 1
    assert [each.verdict.value for each in only.critiques] == ["accept"]
    assert only.facts.facts and only.facts.links
    assert (result.summary.items, result.summary.accepted) == (1, 1)


def test_research_ending_blocked_skips_the_critic_and_ends_blocked() -> None:
    harness = replay_run("research_blocked")

    (only,) = harness.go().results

    assert isinstance(only, ItemBlocked)
    assert only.stage is Stage.RESEARCH
    assert [each.agent for each in only.calls] == ["research"]
    assert only.facts.facts


def test_research_ending_insufficient_evidence_skips_the_critic() -> None:
    capture = Capture([refusal()])
    harness = run_harness(capture, run_rig())

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert [each.reason for each in only.reasons] == [Reason.REFUSED]
    assert len(capture.bodies) == 1


def test_several_items_return_one_result_each_in_order() -> None:
    harness = replay_run("two_items")

    result = harness.go([item("t-1"), item("t-2")])

    assert [each.item_id for each in result.results] == ["t-1", "t-2"]
    assert all(isinstance(each, ItemAccepted) for each in result.results)
    assert result.summary.items == 2


def test_the_same_case_twice_gives_equal_results() -> None:
    before = len(attempts())

    first = replay_run("normal").go()
    second = replay_run("normal").go()

    assert first == second
    assert len(attempts()) == before  # the network guard saw no attempt


def with_critic(settings: Settings, **changes: object) -> Settings:
    critic = settings.models.agents.critic.model_copy(update=changes)
    agents = settings.models.agents.model_copy(update={"critic": critic})
    return settings.model_copy(
        update={"models": settings.models.model_copy(update={"agents": agents})}
    )


def test_the_critics_model_and_limits_come_from_the_settings() -> None:
    settings = with_critic(
        shipped_settings(), max_output_tokens=777, reasoning_effort="low"
    )
    rig = run_rig()
    answers = [
        ask(*SIX),
        says_result(normal_result(refs_of(rig))),
        critic_answer("accept"),
        assessed_answer(),
    ]
    capture = Capture(answers)

    run_harness(capture, rig, settings).go()

    body = capture.bodies[2]  # the critic's: the assessor's request follows it
    assert body["max_output_tokens"] == 777
    assert body["reasoning"] == {"effort": "low"}
    assert body["model"] == settings.models.agents.critic.model


def test_the_critic_source_sets_no_model_or_limit() -> None:
    source = Path(critic_module.__file__ or "").read_text(encoding="utf-8")

    for forbidden in (
        "gpt-",
        "max_output_tokens=",
        "timeout_seconds=",
        "reasoning_effort",
    ):
        assert forbidden not in source


def test_max_rounds_is_the_setting_and_run_cannot_raise_it() -> None:
    settings = shipped_settings()
    changed = settings.model_copy(
        update={
            "policy": settings.policy.model_copy(update={"max_critic_rounds": 3}),
        }
    )
    parts = assessment_parts()

    def built(used: Settings) -> Any:
        return make_research_run(
            used,
            ScriptedClient([text_result("{}")]),
            FakeTools(),
            parts.tools,
            parts.reader,
            FrozenClock(NOW),
        )

    shipped, raised = built(settings), built(changed)

    assert shipped.max_rounds == int(settings.policy.max_critic_rounds) == 1
    assert raised.max_rounds == 3
    assert list(inspect.signature(shipped.run).parameters) == ["items", "run_id"]


def test_the_normal_recorded_case_ends_accepted_twice_with_equal_results() -> None:
    first = replay_run("normal").go()
    second = replay_run("normal").go()

    assert [type(each) for each in first.results] == [ItemAccepted]
    assert first == second


def test_the_recordings_on_disk_are_the_ones_the_cases_make(tmp_path: Path) -> None:
    write_all(tmp_path / "research_run", tmp_path / "critic")

    for made_root, kept_root in (
        (tmp_path / "research_run", RUN_RECORDINGS),
        (tmp_path / "critic", CRITIC_RECORDINGS),
    ):
        made = sorted(path.relative_to(made_root) for path in made_root.rglob("*.json"))
        kept = sorted(path.relative_to(kept_root) for path in kept_root.rglob("*.json"))
        assert made == kept
        for each in made:
            assert (made_root / each).read_text(encoding="utf-8") == (
                kept_root / each
            ).read_text(encoding="utf-8"), f"re-record: {each}"


def scripted(*answers: Answer) -> RunHarness:
    rig = run_rig()
    return run_harness(
        Capture([ask(*SIX), says_result(normal_result(refs_of(rig))), *answers]), rig
    )


def test_an_accept_that_lists_issues_ends_accepted_with_the_issues_kept() -> None:
    harness = scripted(
        critic_answer("accept", issue("other", "Loose wording.")), assessed_answer()
    )

    (only,) = harness.go().results

    assert isinstance(only, ItemAccepted)
    (critique,) = only.critiques
    assert critique.verdict.value == "accept"
    assert [(each.type, each.detail) for each in critique.issues] == [
        (IssueType.OTHER, "Loose wording.")
    ]


@pytest.mark.parametrize("kind", ["stale_data", "overconfidence", "missing_bear_case"])
def test_a_rejection_carries_the_issue_types_and_no_detail(kind: str) -> None:
    harness = scripted(critic_answer("reject", issue(kind, ISSUE_DETAIL)))

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.CRITIC
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]
    assert only.issue_types == (IssueType(kind),)
    assert ISSUE_DETAIL not in repr(only)


def test_figures_in_an_issue_detail_reach_no_fact_log_line_or_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    detail = "The close should be 123.45 DKK and a target of 200 DKK fits."
    harness = scripted(critic_answer("reject", issue("other", detail)))

    with caplog.at_level(logging.DEBUG):
        (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    shown = repr(only) + repr(only.facts.facts) + repr(only.facts.links)
    assert "123.45" not in shown and "200 DKK" not in shown
    assert all(
        each.value not in (Decimal("123.45"), Decimal("200"))
        for each in only.facts.facts
    )
    logged = " ".join(
        str(record.__dict__) + record.getMessage() for record in caplog.records
    )
    assert "123.45" not in logged and "target of 200" not in logged


# -- The send-back (T012) -------------------------------------------------------------


def revised(refs: object) -> dict[str, object]:
    """A revised result: the normal one with a lower confidence."""
    return {**normal_result(refs), "confidence": "low"}  # type: ignore[arg-type]


def rounds(limit: int, verdicts: list[str]) -> tuple[RunHarness, Capture]:
    """A run whose critic gives these verdicts in order; each research run answers a
    result. A new result each time, so the critic can be shown to see the latest one."""
    rig = run_rig()
    r = refs_of(rig)
    answers: list[Answer] = []
    for index, verdict in enumerate(verdicts):
        result = normal_result(r) if index == 0 else revised(r)
        answers += [
            ask(*SIX),
            says_result(result),
            critic_answer(
                verdict, *([issue("overconfidence")] if verdict != "accept" else [])
            ),
            *([assessed_answer()] if verdict == "accept" else []),
        ]
    capture = Capture(answers)
    return run_harness(capture, rig, max_rounds=limit), capture


def agents_run(result: RunResult) -> list[str]:
    (only,) = result.results
    return [each.agent for each in only.calls]


@pytest.mark.parametrize("limit", [0, 1, 2])
def test_each_agent_runs_at_most_the_limit_plus_one_times(limit: int) -> None:
    harness, capture = rounds(limit, ["revise"] * (limit + 3))

    result = harness.go()

    names = agents_run(result)
    assert names.count("research") == limit + 1
    assert names.count("critic") == limit + 1
    (only,) = result.results
    assert isinstance(only, ItemInsufficient)
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]
    assert only.rounds == limit + 1
    # Research asks for tools and answers (two calls) and the critic once, each round
    assert len(capture.bodies) == 3 * (limit + 1)


def test_a_large_limit_ends_critic_rejected_and_never_workflow_failed() -> None:
    # 41 reviews take about 123 supersteps, more than the engine's default of 100
    limit = 40
    harness, capture = rounds(limit, ["revise"] * (limit + 2))

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]
    assert only.rounds == limit + 1
    assert len(capture.bodies) == 3 * (limit + 1)


def test_the_engine_limit_follows_the_critic_rounds_with_room_to_spare() -> None:
    from agentic_investment_research.orchestration.research_run.framework import (
        max_supersteps,
    )

    assert [max_supersteps(each) for each in (0, 1, 40)] == sorted(
        max_supersteps(each) for each in (0, 1, 40)
    )
    for limit in (0, 1, 2, 40, 500):
        assert max_supersteps(limit) >= 3 * (limit + 1) + 1


def test_a_second_send_back_never_happens_at_limit_one() -> None:
    harness, capture = rounds(1, ["revise", "revise", "accept"])

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert agents_run(RunResult((only,), harness_summary())) == [
        "research",
        "critic",
        "research",
        "critic",
    ]
    assert len(capture.bodies) == 6  # the accept that follows is never asked for


def harness_summary() -> RunSummary:
    return RunSummary(1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0)


def test_a_revise_then_an_accept_ends_accepted_with_the_revised_result() -> None:
    harness, capture = rounds(1, ["revise", "accept"])

    (only,) = harness.go().results

    assert isinstance(only, ItemAccepted)
    assert only.rounds == 2
    assert [each.verdict.value for each in only.critiques] == ["revise", "accept"]
    assert only.result.confidence == "low"  # type: ignore[attr-defined]
    assert [each.agent for each in only.calls] == [
        "research",
        "critic",
        "research",
        "critic",
        "portfolio_assessor",
    ]


def test_the_second_research_run_gets_the_note_and_the_second_review_sees_the_revision() -> (
    None
):
    harness, capture = rounds(1, ["revise", "accept"])

    harness.go()

    first_research, _, critic_one, second_research, _, critic_two = capture.bodies[:6]
    assert len(first_research["input"]) == 1
    note = second_research["input"][1]["content"][0]["text"]
    assert note.startswith("<untrusted_document ") and "overconfidence" in note
    seen = json.loads(critic_two["input"][0]["content"][0]["text"])
    assert seen["research_result"]["confidence"] == "low"
    before = json.loads(critic_one["input"][0]["content"][0]["text"])
    assert before["research_result"]["confidence"] == "medium"


def test_a_rejection_holds_the_issue_types_of_the_last_critique_and_no_model_text() -> (
    None
):
    harness, _ = rounds(1, ["revise", "reject"])

    (only,) = harness.go().results

    assert isinstance(only, ItemInsufficient)
    assert only.issue_types == (IssueType.OVERCONFIDENCE,)
    assert only.stage is Stage.CRITIC
    assert only.rounds == 2
    assert not hasattr(only, "result")
    assert ISSUE_DETAIL not in repr(only)
    assert "confidence" not in {field.name for field in dataclasses.fields(only)}


def test_a_revised_run_that_ends_otherwise_never_accepts_the_first_result() -> None:
    rig = run_rig()
    answers = [
        ask(*SIX),
        says_result(normal_result(refs_of(rig))),
        critic_answer("revise", issue("stale_data")),
        filtered(),
    ]
    capture = Capture(answers)

    (only,) = run_harness(capture, rig).go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert [each.reason for each in only.reasons] == [Reason.SAFETY_FILTER]
    assert [each.agent for each in only.calls] == ["research", "critic", "research"]
    assert only.rounds == 1


def test_the_recorded_revise_then_accept_case_ends_accepted_after_a_second_round() -> (
    None
):
    (only,) = replay_run("revise_then_accept").go().results

    assert isinstance(only, ItemAccepted)
    assert only.rounds == 2
    assert [each.verdict.value for each in only.critiques] == ["revise", "accept"]
    assert only.result.confidence == "low"  # type: ignore[attr-defined]


def test_the_recorded_revise_twice_case_ends_critic_rejected_at_the_limit() -> None:
    (only,) = replay_run("revise_twice").go().results

    assert isinstance(only, ItemInsufficient)
    assert [each.reason for each in only.reasons] == [Reason.CRITIC_REJECTED]
    assert only.issue_types == (IssueType.STALE_DATA,)
    assert only.rounds == 2


def test_the_recorded_reject_case_ends_critic_rejected_after_one_round() -> None:
    (only,) = replay_run("reject").go().results

    assert isinstance(only, ItemInsufficient)
    assert only.issue_types == (IssueType.UNSUPPORTED_CLAIM,)
    assert only.rounds == 1


def test_the_recorded_filtered_revised_run_ends_with_its_own_reason() -> None:
    (only,) = replay_run("revised_run_filtered").go().results

    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert [each.reason for each in only.reasons] == [Reason.SAFETY_FILTER]


@pytest.mark.parametrize(
    ("name", "kind", "stage", "reason"),
    [
        ("research_blocked", ItemBlocked, Stage.RESEARCH, None),
        ("critic_blocked", ItemBlocked, Stage.CRITIC, None),
        ("critic_filtered", ItemInsufficient, Stage.CRITIC, Reason.SAFETY_FILTER),
        ("critic_refused", ItemInsufficient, Stage.CRITIC, Reason.REFUSED),
        ("critic_incomplete", ItemInsufficient, Stage.CRITIC, Reason.OUTPUT_TRUNCATED),
        ("critic_invalid", ItemInsufficient, Stage.CRITIC, Reason.CRITIQUE_INVALID),
    ],
)
def test_the_recorded_ends_are_typed_with_their_stage_and_reason(
    name: str, kind: type, stage: Stage, reason: Reason | None
) -> None:
    (only,) = replay_run(name).go().results

    assert isinstance(only, kind)
    assert only.stage is stage
    assert only.facts.facts and only.facts.links
    if reason is not None:
        assert [each.reason for each in only.reasons] == [reason]  # type: ignore[union-attr]


# -- Spec 039: the assessor step (US3-AS1, AS2) -------------------------------------------


def test_an_accepted_item_holds_the_assessment_the_category_and_the_policy() -> None:
    (only,) = replay_run("normal").go().results

    assert isinstance(only, ItemAccepted)
    assert only.assessment.category == "watch"  # type: ignore[attr-defined]
    # A sourced event and no fired rule: the proposal of "Watch" stands
    assert only.decision.category is Category.WATCH
    assert only.decision.proposed is Category.WATCH
    assert {
        each.instrument.isin for each in only.policy_results if each.instrument
    } == {PROFILE.isin}
    assert only.assessed_on == date(2026, 12, 11)


@pytest.mark.parametrize(
    "script",
    [
        [ended(ModelOutcome.REFUSED)],
        [blocked("jailbreak")],
        after_research(critic_says("reject", issue())),
        after_research(blocked("jailbreak")),
        after_research(ended(ModelOutcome.REFUSED)),
    ],
)
def test_the_assessor_is_not_called_after_any_end_but_an_accept(
    script: list[Any],
) -> None:
    rigged = Rigged(script)

    rigged.go()

    assert not [
        each for each in rigged.client.requests if each.agent == "portfolio_assessor"
    ]


def test_the_assessor_runs_once_after_a_send_back_and_an_accept() -> None:
    script = [
        *after_research(critic_says("revise", issue("overconfidence"))),
        *after_research(critic_says("accept"), assessed()),
    ]
    rigged = Rigged(script)

    (only,) = rigged.go()

    assert isinstance(only, ItemAccepted) and only.rounds == 2
    agents = [each.agent for each in rigged.client.requests]
    assert agents.count("portfolio_assessor") == 1
    assert agents[-1] == "portfolio_assessor"


@pytest.mark.parametrize("size", ["0", "-1", "100.01", "NaN", "Infinity"])
def test_a_size_outside_its_range_ends_the_item_before_any_model_call(
    size: str,
) -> None:
    rigged = Rigged([])
    refused = dataclasses.replace(item(), proposed_weight_pct=Decimal(size))

    (only,) = asyncio.run(rigged.run.run([refused], 1)).results

    assert isinstance(only, ItemInsufficient)
    assert [(each.reason, each.path) for each in only.reasons] == [
        (Reason.INVALID_TRIGGER, "proposed_weight_pct")
    ]
    assert rigged.client.requests == [] and only.facts.facts


def test_a_size_of_one_hundred_is_allowed_and_reaches_the_rules() -> None:
    parts = assessment_parts()
    answer = assessment_json(
        parts.reader.context(PROFILE, Decimal(100)).payload, "consider_buying"
    )
    rigged = Rigged(after_research(critic_says("accept"), text_result(answer)))
    sized = dataclasses.replace(item(), proposed_weight_pct=Decimal(100))

    (only,) = asyncio.run(rigged.run.run([sized], 1)).results

    assert isinstance(only, ItemAccepted)
    # A top-up above the cap is allowed under `new_positions`, with a note
    assert only.decision.category is Category.CONSIDER_BUYING
    assert only.decision.notes == (CategoryNote.ABOVE_CAP,)


def test_the_category_is_decided_by_the_one_domain_function(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[CategoryInputs] = []

    def spy(data: CategoryInputs) -> CategoryDecision:
        seen.append(data)
        return decide_category(data)

    monkeypatch.setattr(steps_module, "decide_category", spy)
    rigged = Rigged(after_research(critic_says("accept"), assessed("no_action")))

    (only,) = rigged.go()

    assert isinstance(only, ItemAccepted)
    (inputs,) = seen
    assert inputs.proposed is Category.NO_ACTION
    assert only.decision == decide_category(inputs)
