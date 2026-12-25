"""The budget rule of a run (spec 029, T014, REQ-014, US4-AS5 and AS6)."""

from typing import Any

import pytest

from agentic_investment_research.application.research.item_facts import ItemFactsReader
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemInsufficient,
    Stage,
)
from agentic_investment_research.domain.research.research import Reason
from tests.support.research_agent_cases import CASES, case_rig
from tests.support.research_agent_fakes import ended
from tests.support.research_run_cases import item, replay_run
from tests.support.research_run_fakes import (
    FakeFacts,
    Rigged,
    after_research,
    assessed,
    critic_says,
    research_script,
)

CAP = ended(ModelOutcome.BUDGET_REACHED)


def is_capped(result: Any) -> bool:
    return isinstance(result, ItemInsufficient) and [
        each.reason for each in result.reasons
    ] == [Reason.BUDGET_REACHED]


def no_call_after(count: int) -> Any:
    """A hook that fails the test when the client is called more than `count` times."""
    seen: list[int] = []

    def hook() -> None:
        seen.append(1)
        assert len(seen) <= count, "a model call was made after the cap"

    return hook


def test_a_cap_in_the_middle_of_a_list_ends_that_item_and_skips_the_rest() -> None:
    script = [*after_research(critic_says("accept"), assessed()), CAP]
    rigged = Rigged(script, on_call=no_call_after(5))

    results = rigged.go("t-1", "t-2", "t-3", "t-4")

    assert isinstance(results[0], ItemAccepted)
    assert [is_capped(each) for each in results] == [False, True, True, True]
    assert [each.item_id for each in results] == ["t-1", "t-2", "t-3", "t-4"]
    assert len(rigged.client.requests) == 5
    assert results[1].stage is Stage.RESEARCH  # type: ignore[union-attr]
    assert [each.stage for each in results[2:]] == [Stage.WORKFLOW] * 2  # type: ignore[union-attr]
    assert [each.calls for each in results[2:]] == [(), ()]  # type: ignore[union-attr]


def test_a_cap_on_the_first_item_skips_every_otheritem() -> None:
    rigged = Rigged([CAP], on_call=no_call_after(1))

    results = rigged.go("t-1", "t-2", "t-3")

    assert all(is_capped(each) for each in results)
    assert len(rigged.client.requests) == 1


def test_a_cap_at_the_critic_drops_the_unreviewed_research_result() -> None:
    rigged = Rigged([*research_script(), CAP], on_call=no_call_after(3))

    results = rigged.go("t-1", "t-2")

    first = results[0]
    assert is_capped(first)
    assert isinstance(first, ItemInsufficient)
    assert first.stage is Stage.CRITIC
    assert not hasattr(first, "result")
    assert [each.agent for each in first.calls] == ["research", "critic"]
    assert is_capped(results[1])
    assert len(rigged.client.requests) == 3


def test_a_cap_at_a_send_back_research_run_ends_the_item_with_the_cap() -> None:
    script = [
        *after_research(critic_says("revise", {"type": "other", "detail": "x"})),
        CAP,
    ]

    (only,) = Rigged(script).go()

    assert is_capped(only)
    assert isinstance(only, ItemInsufficient)
    assert only.stage is Stage.RESEARCH
    assert only.rounds == 1


def test_every_capped_item_holds_the_same_kinds_of_facts_and_links_as_an_accepted_one() -> (
    None
):
    reader = ItemFactsReader(case_rig(CASES["normal"]).tools)
    script = [*after_research(critic_says("accept"), assessed()), CAP]

    accepted, capped, skipped = Rigged(script, reader).go("t-1", "t-2", "t-3")

    def kinds(result: Any) -> tuple[list[str], list[str], int]:
        return (
            [each.name for each in result.facts.facts],
            [each.kind for each in result.facts.links],
            len(result.facts.gaps),
        )

    assert kinds(capped) == kinds(accepted) == kinds(skipped)
    assert accepted.facts.facts and accepted.facts.links


def test_the_facts_are_built_once_for_each_cappeditem() -> None:
    facts = FakeFacts()

    Rigged([CAP], facts).go("t-1", "t-2")

    assert facts.calls == ["t-1", "t-2"]


@pytest.mark.parametrize(
    ("name", "stage"),
    [("budget_at_research", Stage.RESEARCH), ("budget_at_critic", Stage.CRITIC)],
)
def test_the_real_guard_ends_an_item_at_the_cap_and_sends_nothing_more(
    name: str, stage: Stage
) -> None:
    harness = replay_run(name)

    first, second = harness.go([item("t-1"), item("t-2")]).results

    assert is_capped(first) and is_capped(second)
    assert isinstance(first, ItemInsufficient)
    assert first.stage is stage
    assert second.calls == ()  # type: ignore[union-attr]
    outcomes = [each.outcome for each in harness.model.store.records]
    assert outcomes.count(ModelOutcome.BUDGET_REACHED) == 1


def test_a_cap_at_the_assessor_ends_that_item_and_every_later_one() -> None:
    script = [*after_research(critic_says("accept")), CAP]
    rigged = Rigged(script, on_call=no_call_after(4))

    results = rigged.go("t-1", "t-2")

    assert [is_capped(each) for each in results] == [True, True]
    first = results[0]
    assert isinstance(first, ItemInsufficient)
    assert first.stage is Stage.ASSESSOR
    assert [each.agent for each in first.calls] == [
        "research",
        "critic",
        "portfolio_assessor",
    ]
    assert len(rigged.client.requests) == 4
