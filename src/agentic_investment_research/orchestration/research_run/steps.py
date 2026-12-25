"""The steps of one item, with no framework in them (spec 029, contracts/workflow.md).

Each function does one step and holds all of its behaviour: the executors of
`framework.py` only call them. The rule that decides what follows a critic review is
`domain.critic_loop.next_step`; this module never decides it a second time.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from agentic_investment_research.agents.critic.agent import (
    CriticAgent,
    Critiqued,
    CritiqueOutcome,
)
from agentic_investment_research.agents.portfolio_assessor.agent import (
    Assessed,
    AssessorAgent,
)
from agentic_investment_research.agents.portfolio_assessor.schema import Assessment
from agentic_investment_research.agents.research.agent import (
    ResearchAgent,
    ResearchOutcome,
)
from agentic_investment_research.agents.research.review import ReviewNote
from agentic_investment_research.agents.research.schema import (
    ResearchResult,
    result_shape,
)
from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContextSource,
    category_inputs,
)
from agentic_investment_research.application.assessor.assessor_evidence import (
    research_evidence,
)
from agentic_investment_research.application.log_fields import (
    AgentName,
    Event,
    ItemResultName,
    Outcome,
)
from agentic_investment_research.application.models.spans import (
    AgentRuns,
    NoAgentRuns,
    NoSpans,
    SpanName,
    Spans,
)
from agentic_investment_research.application.research.item_facts import ItemFactsSource
from agentic_investment_research.domain.policy.investment_policy import PolicyResult
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
    decide_category,
    results_for,
)
from agentic_investment_research.domain.research.critic_loop import Issue as DomainIssue
from agentic_investment_research.domain.research.critic_loop import (
    IssueType,
    Step,
    next_step,
)
from agentic_investment_research.domain.research.item_results import (
    Critique,
    ItemAccepted,
    ItemBlocked,
    ItemFacts,
    ItemInsufficient,
    ItemResult,
    Stage,
)
from agentic_investment_research.domain.research.research import (
    Blocked,
    CallMeta,
    Finding,
    Gap,
    InstrumentProfile,
    InsufficientEvidence,
    Reason,
    Researched,
    Trigger,
)

_logger = logging.getLogger(__name__)
_UNEXPECTED: Event = "unexpected_error"
_OUTCOME_PATH = "outcome"  # not a setting: the path of an end that is not a field
_VERDICT_PATH = "verdict"  # not a setting: the field of the critique that was refused
_FACTS_GAP = Gap("facts", "reader", "unavailable")  # not a setting: a name and a mark
_SIZE_PATH = "proposed_weight_pct"  # not a setting: the field of an item
_WHOLE_PORTFOLIO = Decimal(100)  # not a setting: a unit, the largest possible weight


@dataclass(frozen=True)
class ResearchItem:
    """One item to research: why, and about which instrument."""

    trigger: Trigger
    profile: InstrumentProfile
    # The size of a proposed purchase in percent of the portfolio, set by code
    proposed_weight_pct: Decimal | None = None


@dataclass
class ItemState:
    """What one item has collected so far. A new one for each item."""

    item: ResearchItem
    run_id: int
    rounds_used: int = 0  # the critic reviews that ended with a verdict
    research_runs: int = 0  # the research runs of the item, the first included
    calls: list[CallMeta] = field(default_factory=list)
    critiques: list[Critique] = field(default_factory=list)
    step: str = "research"  # the step that is running, for a failure's report
    review: ReviewNote | None = None  # the note of a send-back, for the next research
    facts: ItemFacts | None = None  # built once, for whatever end the item has


@dataclass(frozen=True)
class Steps:
    """The agents, the facts function and the one limit, as the steps need them."""

    research: ResearchAgent
    critic: CriticAgent
    assessor: AssessorAgent
    context: AssessmentContextSource
    facts: ItemFactsSource
    max_rounds: int  # `policy.max_critic_rounds`
    spans: Spans = field(default_factory=NoSpans)
    agent_runs: AgentRuns = field(default_factory=NoAgentRuns)


@dataclass(frozen=True)
class Accept:
    """The critic accepted the result."""

    result: ResearchResult


@dataclass(frozen=True)
class Reject:
    """The critic rejected the result, or asked for more revisions than allowed."""

    issue_types: tuple[IssueType, ...]


@dataclass(frozen=True)
class SendBack:
    """The critic asked for a revision and the limit allows one."""

    note: ReviewNote


@dataclass(frozen=True)
class Recommended:
    """An accepted result that was assessed, and the category the rules decided."""

    result: ResearchResult
    assessment: Assessment = field(repr=False)
    decision: CategoryDecision
    policy_results: tuple[PolicyResult, ...] = field(repr=False)
    assessed_on: date


type Ended = Recommended | Reject | InsufficientEvidence | Blocked


def _end_fields(outcome: object) -> dict[str, str]:
    """The `outcome` and `reason` of a step's span: codes only."""
    ended: Outcome
    if isinstance(outcome, Blocked):
        ended = "blocked"
        return {"outcome": ended}
    if isinstance(outcome, InsufficientEvidence):
        ended = "failed"
        return {"outcome": ended, "reason": outcome.reasons[0].reason.value}
    ended = "ok"
    return {"outcome": ended}


async def research_step(steps: Steps, state: ItemState) -> ResearchOutcome:
    state.step = "research" if state.research_runs == 0 else "send_back"
    name: SpanName = "research" if state.research_runs == 0 else "send_back"
    fields = {} if name == "research" else {"round": state.rounds_used + 1}
    state.research_runs += 1
    with steps.spans.span(name, **fields) as span:
        with steps.agent_runs.agent_run(AgentName.RESEARCH.value):
            outcome = await steps.research.run(
                state.item.trigger, state.item.profile, state.run_id, state.review
            )
        span.set(**_end_fields(outcome))
    state.calls.append(outcome.call)
    return outcome


async def critic_step(
    steps: Steps, state: ItemState, researched: Researched[ResearchResult]
) -> CritiqueOutcome:
    state.step = "critic"
    with steps.spans.span("critic", round=state.rounds_used + 1) as span:
        with steps.agent_runs.agent_run(AgentName.CRITIC.value):
            outcome = await steps.critic.run(
                researched.result,
                researched.evidence_items,
                state.run_id,
                state.item.trigger.id,
            )
        span.set(**_end_fields(outcome))
        if isinstance(outcome, Critiqued):
            span.set(verdict=outcome.verdict.value)
    state.calls.append(outcome.call)
    if isinstance(outcome, Critiqued):
        state.rounds_used += 1
        state.critiques.append(
            Critique(
                outcome.verdict,
                tuple(
                    DomainIssue(IssueType(each.type), each.detail)
                    for each in outcome.result.issues
                ),
            )
        )
    return outcome


def decide_step(
    steps: Steps,
    state: ItemState,
    critiqued: Critiqued,
    researched: Researched[ResearchResult],
) -> Accept | Reject | SendBack:
    state.step = "decide"
    step = next_step(critiqued.verdict, state.rounds_used, steps.max_rounds)
    if step is Step.ACCEPT:
        return Accept(researched.result)
    if step is Step.SEND_BACK:
        issues = state.critiques[-1].issues
        state.review = ReviewNote(state.rounds_used + 1, issues)
        return SendBack(state.review)
    return Reject(critiqued.issue_types)


async def assess_step(
    steps: Steps,
    state: ItemState,
    accepted: Accept,
    researched: Researched[ResearchResult],
) -> Recommended | InsufficientEvidence | Blocked:
    """Assess an accepted result, once, and let the rules decide its category."""
    state.step = "assessor"
    item = state.item
    with steps.spans.span("assessor") as span:
        context = steps.context.context(item.profile, item.proposed_weight_pct)
        evidence = research_evidence(item.trigger, researched.evidence_items)
        with steps.agent_runs.agent_run(AgentName.PORTFOLIO_ASSESSOR.value):
            outcome = await steps.assessor.run(
                context, accepted.result, evidence, state.run_id, item.trigger.id
            )
        state.calls.append(outcome.call)
        span.set(**_end_fields(outcome))
        if not isinstance(outcome, Assessed):
            return outcome
        decision = decide_category(
            category_inputs(
                context,
                Category(outcome.assessment.category),
                result_shape(accepted.result),
                evidence,
                outcome.has_gap,
            )
        )
        span.set(category=decision.category.value)
    return Recommended(
        accepted.result,
        outcome.assessment,
        decision,
        results_for(context.current, context.listing.isin),
        context.as_of,
    )


def refused(steps: Steps, state: ItemState) -> ItemResult | None:
    """An item whose proposed size is not a weight: it ends before any model call."""
    size = state.item.proposed_weight_pct
    if size is None or (size.is_finite() and 0 < size <= _WHOLE_PORTFOLIO):
        return None
    return ItemInsufficient(
        state.item.trigger.id,
        Stage.WORKFLOW,
        (Finding(Reason.INVALID_TRIGGER, _SIZE_PATH),),
        (),
        0,
        (),
        _facts(steps, state),
    )


def _facts(steps: Steps, state: ItemState) -> ItemFacts:
    """The facts and links of the item, built once. A reader that fails gives no figures
    and one gap: the typed end of the item is never hidden by it."""
    if state.facts is None:
        item = state.item
        try:
            state.facts = steps.facts.facts(item.trigger, item.profile)
        except Exception as error:
            _logger.error(_UNEXPECTED, exc_info=error)
            state.facts = ItemFacts(item.trigger, item.profile, (), (), (_FACTS_GAP,))
    return state.facts


def finish(steps: Steps, state: ItemState, end: Ended, stage: Stage) -> ItemResult:
    """The typed result of an item, with its facts and links, built once."""
    state.step = "finish"
    facts = _facts(steps, state)
    calls = tuple(state.calls)
    item_id = state.item.trigger.id
    match end:
        case Recommended(result, assessment, decision, policy_results, assessed_on):
            return ItemAccepted(
                item_id,
                result,
                tuple(state.critiques),
                state.rounds_used,
                calls,
                facts,
                assessment,
                decision,
                policy_results,
                assessed_on,
            )
        case Reject(issue_types):
            reasons = (Finding(Reason.CRITIC_REJECTED, _VERDICT_PATH),)
            return ItemInsufficient(
                item_id,
                Stage.CRITIC,
                reasons,
                issue_types,
                state.rounds_used,
                calls,
                facts,
            )
        case InsufficientEvidence(_, reasons, _, _):
            return ItemInsufficient(
                item_id, stage, reasons, (), state.rounds_used, calls, facts
            )
        case Blocked(_, categories, _):
            return ItemBlocked(item_id, stage, categories, calls, facts)
    raise AssertionError("unreachable")  # pragma: no cover


def skipped(steps: Steps, state: ItemState) -> ItemResult:
    """An item that no agent ran for, because the budget cap was reached earlier in the
    run: "Insufficient evidence" with `budget_reached` and the same facts and links."""
    state.step = "skipped"
    return ItemInsufficient(
        state.item.trigger.id,
        Stage.WORKFLOW,
        (Finding(Reason.BUDGET_REACHED, _OUTCOME_PATH),),
        (),
        0,
        (),
        _facts(steps, state),
    )


def reached_budget(result: ItemResult) -> bool:
    """Whether a model call of this item ended at the budget cap."""
    return isinstance(result, ItemInsufficient) and any(
        each.reason is Reason.BUDGET_REACHED for each in result.reasons
    )


def failed(steps: Steps, state: ItemState, error: Exception) -> ItemResult:
    """An item whose step raised unexpectedly: "Insufficient evidence" with the name of
    the step. The log line holds the class and the place of the error and no message."""
    step = state.step
    _logger.error(_UNEXPECTED, exc_info=error)
    return ItemInsufficient(
        state.item.trigger.id,
        Stage.WORKFLOW,
        (Finding(Reason.WORKFLOW_FAILED, step),),
        (),
        state.rounds_used,
        tuple(state.calls),
        _facts(steps, state),
    )


def unavailable(steps: Steps, state: ItemState, error: Exception) -> ItemResult:
    """An item whose model call had no answer to give (a replay with no recording):
    "Insufficient evidence" with `model_failed` and the stage of the step. Nothing falls
    back to another call. The log line holds the class and the place, no message."""
    _logger.error(_UNEXPECTED, exc_info=error)
    stages = {"critic": Stage.CRITIC, "assessor": Stage.ASSESSOR}
    stage = stages.get(state.step, Stage.RESEARCH)
    return ItemInsufficient(
        state.item.trigger.id,
        stage,
        (Finding(Reason.MODEL_FAILED, _OUTCOME_PATH),),
        (),
        state.rounds_used,
        tuple(state.calls),
        _facts(steps, state),
    )


__all__ = [
    "Accept",
    "Ended",
    "ItemState",
    "Recommended",
    "Reject",
    "SendBack",
    "ResearchItem",
    "Steps",
    "assess_step",
    "critic_step",
    "failed",
    "reached_budget",
    "refused",
    "skipped",
    "unavailable",
    "decide_step",
    "finish",
    "research_step",
]


def item_result_name(result: ItemResult) -> ItemResultName:
    """The value of the `item_result` field."""
    if isinstance(result, ItemAccepted):
        return "accepted"
    if isinstance(result, ItemBlocked):
        return "blocked"
    return "insufficient_evidence"


def result_reasons(result: ItemResult) -> tuple[str, ...]:
    """The reason codes of an item that was not accepted."""
    if isinstance(result, ItemInsufficient):
        return tuple(each.reason.value for each in result.reasons)
    return ()
