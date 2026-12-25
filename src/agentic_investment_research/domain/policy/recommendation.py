"""The category of a recommendation (spec 039, contracts/category-rules.md; brd/02).

One pure function, `decide_category`, turns what the assessor proposed into the category
that the minimum evidence of brd/02 and the policy results allow. Nothing else changes a
category, and any later simulated or replayed evaluation calls the same function. The
rules only keep or lower a proposal, with one exception: a fired rule raises "No action"
or "Watch" to "Review".

Plain values, standard library and the domain only: no I/O, no setting is read, no text
of a model is taken.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyResult,
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research_checks import (
    PointShape,
    ResultShape,
    ToolEvidence,
)


class Category(StrEnum):
    NO_ACTION = "no_action"
    WATCH = "watch"
    REVIEW = "review"
    CONSIDER_BUYING = "consider_buying"
    CONSIDER_REDUCING = "consider_reducing"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class CategoryReason(StrEnum):
    """Why the final category is what it is."""

    STALE_DATA = "stale_data"
    MISSING_DATA = "missing_data"
    CAP_BLOCKS_PURCHASE = "cap_blocks_purchase"
    CAP_UNAVAILABLE = "cap_unavailable"
    PAPER_SLEEVE = "paper_sleeve"
    NO_SOURCED_REASON = "no_sourced_reason"
    NO_SOURCED_EVENT = "no_sourced_event"
    NO_FIRED_RULE = "no_fired_rule"
    NOT_HELD = "not_held"
    RULE_FIRED = "rule_fired"


class CategoryNote(StrEnum):
    """What the investor should know that changes no category."""

    ABOVE_CAP = "above_cap"
    CAP_NOT_CHECKED_FOR_SIZE = "cap_not_checked_for_size"
    REVIEW_DROP_FIRED = "review_drop_fired"


@dataclass(frozen=True)
class StaleData:
    """A stored value that is too old: what it is and the date it is of."""

    name: str
    as_of: date


@dataclass(frozen=True)
class CategoryInputs:
    """What the rules read. `current` is the policy as the portfolio is and `after` as it
    would be with a proposed size, else None. The reference sets name the sources that
    count (`claim_refs`); `has_gap` says that a tool or the research listed a gap."""

    proposed: Category
    held: bool
    sleeve: str | None
    current: PolicyEvaluation
    after: PolicyEvaluation | None
    listing: Identity
    stale: bool
    price_missing: bool
    event_refs: frozenset[str]
    buy_reason_refs: frozenset[str]
    reduce_reason_refs: frozenset[str]
    min_sources: int
    opportunity_mode: str
    has_gap: bool
    size_given: bool = False  # a purchase size was set, simulated or not
    stale_data: tuple[StaleData, ...] = ()


@dataclass(frozen=True)
class CategoryDecision:
    proposed: Category
    category: Category
    reasons: tuple[CategoryReason, ...]
    notes: tuple[CategoryNote, ...]
    rules: tuple[PolicyRule, ...]  # the fired or blocking rules
    # The cap results that blocked the proposal, for the report
    blocking: tuple[PolicyResult, ...] = field(default=(), repr=False)
    after_purchase: bool = False  # `blocking` is the policy after the purchase
    stale_data: tuple[StaleData, ...] = ()


# not a setting: the sleeve and mode that the rules of brd/02 name
_OPPORTUNITY = "opportunity"
_PAPER = "paper"
_POSITION_CAPS = frozenset(
    {
        PolicyRule.SINGLE_STOCK_CAP,
        PolicyRule.BROAD_ETF_CAP,
        PolicyRule.NARROW_ETF_CAP,
    }
)
# The results a lowered proposal can have, lowest first
_LOWEST_FIRST = (Category.INSUFFICIENT_EVIDENCE, Category.NO_ACTION, Category.WATCH)


def results_for(evaluation: PolicyEvaluation, isin: str) -> tuple[PolicyResult, ...]:
    """The results that concern an instrument, and the portfolio-wide ones."""
    return tuple(
        each
        for each in evaluation.results
        if each.instrument is None or each.instrument.isin == isin
    )


@dataclass(frozen=True)
class _Caps:
    """The applicable caps: the instrument's position cap and, for an opportunity
    instrument, the sleeve cap."""

    position: tuple[PolicyResult, ...]
    sleeve: tuple[PolicyResult, ...]

    @property
    def every(self) -> tuple[PolicyResult, ...]:
        return (*self.position, *self.sleeve)


def _caps(evaluation: PolicyEvaluation, data: CategoryInputs) -> _Caps:
    found = results_for(evaluation, data.listing.isin or "")
    return _Caps(
        tuple(
            each
            for each in found
            if each.rule in _POSITION_CAPS and each.instrument is not None
        ),
        tuple(
            each
            for each in found
            if each.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP
            and data.sleeve == _OPPORTUNITY
        ),
    )


def _fired(data: CategoryInputs, current: _Caps) -> tuple[PolicyResult, ...]:
    """The current results that ask the investor to look: the review drop, or a cap
    breach (only `all_positions` gives one). The sleeve cap concerns a held one."""
    drops = tuple(
        each
        for each in results_for(data.current, data.listing.isin or "")
        if each.rule is PolicyRule.REVIEW_DROP
        and each.instrument is not None
        and each.status is PolicyStatus.WARN
    )
    caps = (*current.position, *(current.sleeve if data.held else ()))
    return (*drops, *(each for each in caps if each.status is PolicyStatus.BREACH))


def _expects_a_cap(data: CategoryInputs) -> bool:
    return data.held or data.size_given or data.after is not None


def _cap_unavailable(data: CategoryInputs, caps: _Caps) -> bool:
    """A cap that is unavailable, or one that should exist and does not. A new position
    with no size has no position cap to read; then the portfolio must still be one that
    a cap could be worked out for, which an empty or unvalued one is not."""
    if any(each.status is PolicyStatus.UNAVAILABLE for each in caps.every):
        return True
    if _expects_a_cap(data):
        return not caps.position or (data.sleeve == _OPPORTUNITY and not caps.sleeve)
    return not any(
        each.value is not None
        for each in data.current.results
        if each.rule is not PolicyRule.REVIEW_DROP
    )


type _Failure = tuple[Category, CategoryReason, tuple[PolicyResult, ...]]


def _failures(
    data: CategoryInputs, caps: _Caps, current: _Caps, fired: bool
) -> list[_Failure]:
    """Every minimum of the proposal that is not met, each with the result it gives."""
    events = len(data.event_refs) >= data.min_sources
    fallback = Category.WATCH if events else Category.NO_ACTION
    found: list[_Failure] = []
    match data.proposed:
        case Category.CONSIDER_BUYING:
            if len(data.buy_reason_refs) < data.min_sources:
                found.append((fallback, CategoryReason.NO_SOURCED_REASON, ()))
            over = tuple(
                each
                for each in caps.every
                if each.status in (PolicyStatus.WARN, PolicyStatus.BREACH)
            )
            if over:
                found.append((Category.WATCH, CategoryReason.CAP_BLOCKS_PURCHASE, over))
            if data.sleeve == _OPPORTUNITY and data.opportunity_mode == _PAPER:
                found.append((Category.WATCH, CategoryReason.PAPER_SLEEVE, ()))
            if _cap_unavailable(data, caps):
                unavailable = tuple(
                    each
                    for each in caps.every
                    if each.status is PolicyStatus.UNAVAILABLE
                )
                found.append(
                    (
                        Category.INSUFFICIENT_EVIDENCE,
                        CategoryReason.CAP_UNAVAILABLE,
                        unavailable,
                    )
                )
        case Category.CONSIDER_REDUCING:
            if not data.held:
                found.append((fallback, CategoryReason.NOT_HELD, ()))
            breach = data.held and any(
                each.status is PolicyStatus.BREACH for each in current.every
            )
            if not breach and len(data.reduce_reason_refs) < data.min_sources:
                found.append((fallback, CategoryReason.NO_SOURCED_REASON, ()))
        case Category.REVIEW:
            if not fired:
                found.append((fallback, CategoryReason.NO_FIRED_RULE, ()))
        case Category.WATCH:
            if not events:
                found.append((Category.NO_ACTION, CategoryReason.NO_SOURCED_EVENT, ()))
        case Category.NO_ACTION | Category.INSUFFICIENT_EVIDENCE:
            pass
    return found


def _notes(data: CategoryInputs, caps: _Caps) -> list[CategoryNote]:
    notes: list[CategoryNote] = []
    if any(each.status is PolicyStatus.OVER_LIMIT_EXISTING for each in caps.every):
        notes.append(CategoryNote.ABOVE_CAP)
    if (
        not data.held
        and not data.size_given
        and data.after is None
        and data.proposed is Category.CONSIDER_BUYING
    ):
        notes.append(CategoryNote.CAP_NOT_CHECKED_FOR_SIZE)
    return notes


def decide_category(data: CategoryInputs) -> CategoryDecision:
    """The final category of a proposal, with its reasons, notes and rules."""
    current = _caps(data.current, data)
    caps = current if data.after is None else _caps(data.after, data)
    notes = _notes(data, caps)
    if data.stale or data.price_missing:
        reasons = [
            reason
            for wanted, reason in (
                (data.stale, CategoryReason.STALE_DATA),
                (data.price_missing, CategoryReason.MISSING_DATA),
            )
            if wanted
        ]
        return CategoryDecision(
            data.proposed,
            Category.INSUFFICIENT_EVIDENCE,
            tuple(reasons),
            tuple(notes),
            (),
            stale_data=data.stale_data,
        )

    fired = _fired(data, current)
    failures = _failures(data, caps, current, bool(fired))
    category = data.proposed
    if failures:
        category = min((result for result, _, _ in failures), key=_LOWEST_FIRST.index)
    reasons = [reason for _, reason, _ in failures]
    if data.proposed is Category.INSUFFICIENT_EVIDENCE and data.has_gap:
        reasons.append(CategoryReason.MISSING_DATA)
    if fired and category in (Category.NO_ACTION, Category.WATCH):
        category = Category.REVIEW
        reasons.append(CategoryReason.RULE_FIRED)
    rules = [each.rule for _, _, blocking in failures for each in blocking]
    rules += [each.rule for each in fired]
    # A category that stands says nothing about a drop in its reasons, so a note does
    if category is Category.CONSIDER_BUYING and any(
        each.rule is PolicyRule.REVIEW_DROP for each in fired
    ):
        notes.append(CategoryNote.REVIEW_DROP_FIRED)
    blocking = tuple(each for _, _, found in failures for each in found)
    return CategoryDecision(
        data.proposed,
        category,
        tuple(dict.fromkeys(reasons)),
        tuple(notes),
        tuple(dict.fromkeys(rules)),
        blocking=blocking,
        after_purchase=bool(blocking) and data.after is not None,
    )


# -- The sourced events and reasons (research R6) ------------------------------------------

# not a setting: the names of the tools (spec 026) whose sources make an event, and a
# reason. The trigger, price history, technicals and instrument identity never count
_EVENT_TOOLS = frozenset({"get_recent_filings", "get_announcements", "get_news"})
_REASON_TOOLS = _EVENT_TOOLS | {"get_fundamentals_summary"}


def claim_refs(
    shape: ResultShape, evidence: ToolEvidence
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """The references of a research result that make a sourced event, a reason for
    buying (cited by bull points) and a reason for reducing (cited by bear points).
    A claim marked inference or unknown has no source and counts for none."""

    def of(indexes: range | set[int], tools: frozenset[str]) -> frozenset[str]:
        found: set[str] = set()
        for index in indexes:
            if not 0 <= index < len(shape.claims):
                continue
            claim = shape.claims[index]
            if claim.source_ref is None or claim.basis is not None:
                continue
            info = evidence.references.get(claim.source_ref)
            if info is not None and info.tool in tools:
                found.add(claim.source_ref)
        return frozenset(found)

    def cited(points: tuple[PointShape, ...]) -> set[int]:
        return {index for each in points for index in each.claim_indexes}

    return (
        of(range(len(shape.claims)), _EVENT_TOOLS),
        of(cited(shape.bull_points), _REASON_TOOLS),
        of(cited(shape.bear_points), _REASON_TOOLS),
    )
