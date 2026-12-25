"""The one rule of the critic loop (spec 029, REQ-010, REQ-011).

Plain Python, standard library and the domain only. The workflow and any later replay or
simulation call `next_step`; nothing else decides whether an item goes back to research.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum, StrEnum

from agentic_investment_research.domain.research.research import Finding, Reason

_ISSUES_PATH = "issues"  # not a setting: the field of the schema that holds the issues


class Verdict(StrEnum):
    ACCEPT = "accept"
    REVISE = "revise"
    REJECT = "reject"


class IssueType(StrEnum):
    UNSUPPORTED_CLAIM = "unsupported_claim"
    OVERCONFIDENCE = "overconfidence"
    MISSING_BEAR_CASE = "missing_bear_case"
    STALE_DATA = "stale_data"
    OTHER = "other"


@dataclass(frozen=True)
class Issue:
    """One problem the critic found. `detail` is text that a model wrote: it lives in
    memory only and is never logged, recorded, spanned, matched as evidence or shown in a
    `repr`."""

    type: IssueType
    detail: str = field(repr=False)


class Step(Enum):
    ACCEPT = "accept"
    SEND_BACK = "send_back"
    REJECT = "reject"


def next_step(verdict: Verdict, rounds_used: int, max_rounds: int) -> Step:
    """What happens after a critic review.

    `rounds_used` counts the critic reviews, this one included. A `revise` sends the item
    back only while the send-backs already done (`rounds_used - 1`) are fewer than
    `max_rounds` (`policy.max_critic_rounds`); after that it counts as a `reject`.
    """
    if verdict is Verdict.ACCEPT:
        return Step.ACCEPT
    if verdict is Verdict.REVISE and rounds_used - 1 < max_rounds:
        return Step.SEND_BACK
    return Step.REJECT


def validate_issues(
    verdict: Verdict, issue_types: Sequence[IssueType]
) -> tuple[Finding, ...]:
    """A `revise` or a `reject` that names no issue is not a usable critique."""
    if verdict is not Verdict.ACCEPT and not issue_types:
        return (Finding(Reason.CRITIQUE_INVALID, _ISSUES_PATH),)
    return ()
