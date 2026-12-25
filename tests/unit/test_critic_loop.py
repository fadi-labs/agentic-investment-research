"""The critic loop rule (spec 029, REQ-010, REQ-011, US3-AS7). Table-driven."""

import pytest

from agentic_investment_research.domain.research.critic_loop import (
    IssueType,
    Step,
    Verdict,
    next_step,
    validate_issues,
)
from agentic_investment_research.domain.research.research import Finding, Reason


@pytest.mark.parametrize("rounds_used", [1, 2, 3, 4])
@pytest.mark.parametrize("max_rounds", [0, 1, 2, 3])
def test_accept_and_reject_never_depend_on_the_round(
    rounds_used: int, max_rounds: int
) -> None:
    assert next_step(Verdict.ACCEPT, rounds_used, max_rounds) is Step.ACCEPT
    assert next_step(Verdict.REJECT, rounds_used, max_rounds) is Step.REJECT


@pytest.mark.parametrize("rounds_used", [1, 2, 3, 4])
@pytest.mark.parametrize("max_rounds", [0, 1, 2, 3])
def test_revise_sends_back_only_while_send_backs_done_are_below_the_limit(
    rounds_used: int, max_rounds: int
) -> None:
    expected = Step.SEND_BACK if rounds_used - 1 < max_rounds else Step.REJECT
    assert next_step(Verdict.REVISE, rounds_used, max_rounds) is expected


def test_the_default_limit_of_one_allows_one_send_back() -> None:
    assert next_step(Verdict.REVISE, 1, 1) is Step.SEND_BACK
    assert next_step(Verdict.REVISE, 2, 1) is Step.REJECT


def test_a_limit_of_zero_turns_the_first_revise_into_a_reject() -> None:
    assert next_step(Verdict.REVISE, 1, 0) is Step.REJECT


@pytest.mark.parametrize("max_rounds", [0, 1, 2, 3])
def test_no_sequence_of_revises_sends_back_more_than_the_limit(
    max_rounds: int,
) -> None:
    send_backs = 0
    rounds_used = 0
    while True:
        rounds_used += 1
        step = next_step(Verdict.REVISE, rounds_used, max_rounds)
        if step is not Step.SEND_BACK:
            break
        send_backs += 1
        assert send_backs <= max_rounds
    assert send_backs == max_rounds


@pytest.mark.parametrize("verdict", [Verdict.REVISE, Verdict.REJECT])
def test_revise_and_reject_need_an_issue(verdict: Verdict) -> None:
    assert validate_issues(verdict, ()) == (Finding(Reason.CRITIQUE_INVALID, "issues"),)
    assert validate_issues(verdict, (IssueType.STALE_DATA,)) == ()


def test_accept_may_have_no_issue_or_some() -> None:
    assert validate_issues(Verdict.ACCEPT, ()) == ()
    assert validate_issues(Verdict.ACCEPT, (IssueType.OTHER,)) == ()


def test_the_closed_sets_are_the_contract() -> None:
    assert {each.value for each in Verdict} == {"accept", "revise", "reject"}
    assert {each.value for each in IssueType} == {
        "unsupported_claim",
        "overconfidence",
        "missing_bear_case",
        "stale_data",
        "other",
    }
    assert {each.name for each in Step} == {"ACCEPT", "SEND_BACK", "REJECT"}
