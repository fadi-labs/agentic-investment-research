"""The typed end of one research item and of a run (spec 029, data-model.md).

Plain Python, standard library and the domain only. Every item ends as one of three
results, each with the same deterministic facts and links. A result holds codes, paths,
counts and names; the one place for text that a model wrote is `Issue.detail` of an
accepted item's critiques, in memory, never in a `repr`, log, span or record (REQ-015,
REQ-027).
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from agentic_investment_research.domain.policy.investment_policy import PolicyResult
from agentic_investment_research.domain.policy.recommendation import CategoryDecision
from agentic_investment_research.domain.research.critic_loop import (
    Issue,
    IssueType,
    Verdict,
)
from agentic_investment_research.domain.research.research import (
    CallMeta,
    Finding,
    Gap,
    InstrumentProfile,
    Trigger,
)


class Stage(StrEnum):
    """Where an item ended."""

    RESEARCH = "research"
    CRITIC = "critic"
    ASSESSOR = "assessor"
    WORKFLOW = "workflow"


@dataclass(frozen=True)
class Fact:
    """A figure of a tool, with its unit, as-of time and source. Never model text."""

    name: str
    value: Decimal | str
    unit: str | None
    as_of: datetime | None
    source_ref: str


@dataclass(frozen=True)
class SourceLink:
    """A stored source reference of a filing, an announcement or a news item."""

    kind: Literal["filing", "announcement", "news"]
    ref: str
    published_at: datetime | None


@dataclass(frozen=True)
class ItemFacts:
    """What is known about an item without a model, built by one function for every end.

    The repr shows counts only: the instrument and the figures are not for a log.
    """

    trigger: Trigger = field(repr=False)
    profile: InstrumentProfile = field(repr=False)
    facts: tuple[Fact, ...] = field(repr=False)
    links: tuple[SourceLink, ...] = field(repr=False)
    gaps: tuple[Gap, ...] = field(repr=False)

    def __repr__(self) -> str:
        return (
            f"ItemFacts(facts={len(self.facts)}, links={len(self.links)}, "
            f"gaps={len(self.gaps)})"
        )


@dataclass(frozen=True)
class Critique:
    """One critic review: its verdict and issues (`detail` is model text)."""

    verdict: Verdict
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class ItemAccepted[T]:
    item_id: str
    result: T = field(repr=False)
    critiques: tuple[Critique, ...]
    rounds: int
    calls: tuple[CallMeta, ...]
    facts: ItemFacts
    # The assessment as the assessor gave it (model text) and what the rules made of it
    assessment: object = field(repr=False)
    decision: CategoryDecision
    policy_results: tuple[PolicyResult, ...] = field(repr=False)
    assessed_on: date


@dataclass(frozen=True)
class ItemInsufficient:
    item_id: str
    stage: Stage
    reasons: tuple[Finding, ...]
    issue_types: tuple[IssueType, ...]
    rounds: int
    calls: tuple[CallMeta, ...]
    facts: ItemFacts


@dataclass(frozen=True)
class ItemBlocked:
    """Shown as "Blocked by safety filter"."""

    item_id: str
    stage: Stage
    categories: tuple[str, ...]
    calls: tuple[CallMeta, ...]
    facts: ItemFacts


type ItemResult = ItemAccepted[object] | ItemInsufficient | ItemBlocked


@dataclass(frozen=True)
class RunSummary:
    items: int
    accepted: int
    insufficient: int
    blocked: int
    duration_ms: int
    input_tokens: int
    output_tokens: int
    cost_micro: int  # millionths of `budget.currency`
    model_calls: int
    tool_calls: int
    failures: int


@dataclass(frozen=True)
class RunResult:
    results: tuple[ItemResult, ...]
    summary: RunSummary
