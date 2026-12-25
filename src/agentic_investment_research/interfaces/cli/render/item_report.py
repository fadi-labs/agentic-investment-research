"""The report of one research item as lines (spec 039, contracts/workflow-report.md).

It returns the lines and writes nothing: no file, no printing. Every text that a model
wrote or that was retrieved is made plain before it is put in a line, so it can neither
control the terminal nor change the layout. Portfolio figures are percentages only: no
amount or quantity is held by an item result.
"""

import unicodedata
from collections.abc import Sequence

from agentic_investment_research.agents.portfolio_assessor.schema import (
    Assessment,
    Statement,
)
from agentic_investment_research.agents.research.schema import (
    Point,
    ResearchResult,
)
from agentic_investment_research.application.assessor.assessor_results import percent
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
    CategoryNote,
    CategoryReason,
)
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemFacts,
    ItemResult,
)
from agentic_investment_research.interfaces.cli.status_markdown import escaped

_CATEGORY_NAMES = {
    Category.NO_ACTION: "No action",
    Category.WATCH: "Watch",
    Category.REVIEW: "Review",
    Category.CONSIDER_BUYING: "Consider buying",
    Category.CONSIDER_REDUCING: "Consider reducing",
    Category.INSUFFICIENT_EVIDENCE: "Insufficient evidence",
}
_BLOCKED = "Blocked by safety filter"
_REASONS = {
    CategoryReason.STALE_DATA: "The stored data is older than the policy allows.",
    CategoryReason.MISSING_DATA: "Data that the category needs is missing.",
    CategoryReason.CAP_BLOCKS_PURCHASE: "A position or sleeve cap does not allow more.",
    CategoryReason.CAP_UNAVAILABLE: "A cap could not be worked out.",
    CategoryReason.PAPER_SLEEVE: "The opportunity sleeve is paper only.",
    CategoryReason.NO_SOURCED_REASON: "No sourced reason supports the proposal.",
    CategoryReason.NO_SOURCED_EVENT: "No sourced event supports the proposal.",
    CategoryReason.NO_FIRED_RULE: "No policy rule has fired.",
    CategoryReason.NOT_HELD: "The instrument is not held.",
    CategoryReason.RULE_FIRED: "A policy rule has fired, so the position needs a look.",
}
_NOTES = {
    CategoryNote.ABOVE_CAP: "The position is already above a cap.",
    CategoryNote.CAP_NOT_CHECKED_FOR_SIZE: (
        "No purchase size was given, so no cap was checked for a new position."
    ),
    CategoryNote.REVIEW_DROP_FIRED: (
        "The review drop rule has fired for this instrument."
    ),
}


def _plain(text: str) -> str:
    """Retrieved or model text on one line, without control characters or markup."""
    spaced = "".join(" " if each.isspace() else each for each in text)
    kept = "".join(c for c in spaced if not unicodedata.category(c).startswith("C"))
    return escaped(" ".join(kept.split()))


def _section(title: str, lines: Sequence[str]) -> list[str]:
    return [f"## {title}", *(lines or ["- none"]), ""]


def _instrument(facts: ItemFacts) -> list[str]:
    profile = facts.profile
    named = _plain(profile.name) if profile.name else "Unnamed instrument"
    where = ", ".join(
        _plain(each)
        for each in (profile.isin, profile.market, profile.currency)
        if each
    )
    return [f"# {named} ({where})", ""]


def _marks(claim_indexes: Sequence[int], result: ResearchResult) -> str:
    """What the claims of a statement are marked as, and the sources they rest on."""
    claims = [
        result.claims[index]
        for index in claim_indexes
        if 0 <= index < len(result.claims)
    ]
    marks = dict.fromkeys(each.basis for each in claims if each.basis)
    sources = dict.fromkeys(each.source_ref for each in claims if each.source_ref)
    text = "".join(f" ({each})" for each in marks)
    if sources:
        text += f" [{', '.join(_plain(each) for each in sources)}]"
    return text


def _points(points: Sequence[Point], result: ResearchResult) -> list[str]:
    return [
        f"- {_plain(each.text)}{_marks(each.claim_indexes, result)}" for each in points
    ]


def _statements(statements: Sequence[Statement], result: ResearchResult) -> list[str]:
    lines = []
    for each in statements:
        mark = (
            f" ({each.basis})"
            if each.basis is not None
            else _marks(each.claim_indexes, result)
        )
        lines.append(f"- {_plain(each.text)}{mark}")
    return lines


def _policy(result: PolicyResult) -> str:
    drop = result.rule is PolicyRule.REVIEW_DROP
    parts = [result.status.value]
    if result.value is not None:
        parts.append(f"{'drop' if drop else 'weight'} {percent(result.value)}%")
    if result.limit is not None:
        parts.append(f"limit {percent(result.limit)}%")
    if result.reason:
        parts.append(f"reason {_plain(result.reason)}")
    if result.stale:
        parts.append("stale")
    return f"- {result.rule.value}: {', '.join(parts)}"


def _reason(reason: CategoryReason, decision: CategoryDecision) -> str:
    text = _REASONS[reason]
    if reason is CategoryReason.STALE_DATA and decision.stale_data:
        dated = ", ".join(
            f"{each.name} as of {each.as_of.isoformat()}"
            for each in decision.stale_data
        )
        return f"{text.removesuffix('.')}: {dated}."
    return text


def _blocking(decision: CategoryDecision) -> list[str]:
    """The caps that stand against the proposal, named with their figures."""
    when = "After the proposed purchase" if decision.after_purchase else "Now"
    return [
        f"- {when}, {_policy(each).removeprefix('- ')}" for each in decision.blocking
    ]


def _sources(result: ResearchResult) -> list[str]:
    found = dict.fromkeys(
        [
            *((each.source_ref, each.as_of) for each in result.claims),
            *((each.source_ref, each.as_of) for each in result.key_metrics),
        ]
    )
    return [
        f"- {_plain(ref)}" + (f", as of {_plain(as_of)}" if as_of else "")
        for ref, as_of in found
        if ref
    ]


def _assessed(item: ItemAccepted[object]) -> list[str]:
    result, assessment = item.result, item.assessment
    if not isinstance(result, ResearchResult) or not isinstance(assessment, Assessment):
        raise TypeError("an accepted item holds a research result and an assessment")
    decision = item.decision
    category = [f"- {_CATEGORY_NAMES[decision.category]}"]
    if decision.proposed is not decision.category:
        category.append(f"- Proposed: {_CATEGORY_NAMES[decision.proposed]}")
    category += [f"- {_reason(each, decision)}" for each in decision.reasons]
    category += _blocking(decision)
    category += [f"- Note: {_NOTES[each]}" for each in decision.notes]
    return [
        *_section("Category", category),
        *_section("What happened", _points([result.what_happened], result)),
        *_section("Case for", _points(result.bull_points, result)),
        *_section("Case against", _points(result.bear_points, result)),
        *_section("Instrument view", _statements(assessment.instrument_view, result)),
        *_section("Portfolio fit", _statements(assessment.portfolio_fit, result)),
        *_section(
            f"Policy results, {item.assessed_on.isoformat()}",
            [_policy(each) for each in item.policy_results],
        ),
        *_section("Unknowns", [f"- {_plain(each)}" for each in result.unknowns]),
        *_section(
            "Invalidation conditions",
            [f"- {_plain(each)}" for each in assessment.invalidation_conditions],
        ),
        *_section("Sources", _sources(result)),
    ]


def _facts(facts: ItemFacts) -> list[str]:
    figures = []
    for fact in facts.facts:
        value = f"{_plain(str(fact.value))} {_plain(fact.unit or '')}".strip()
        when = f", as of {fact.as_of.isoformat()}" if fact.as_of else ""
        figures.append(
            f"- {_plain(fact.name)}: {value}{when} [{_plain(fact.source_ref)}]"
        )
    links = [
        f"- {link.kind}: {_plain(link.ref)}"
        + (f", {link.published_at.isoformat()}" if link.published_at else "")
        for link in facts.links
    ]
    return [*_section("Facts", figures), *_section("Source links", links)]


def item_report_lines(item: ItemResult, disclaimer: str) -> list[str]:
    """The report of one item, of any end."""
    facts = item.facts
    lines = _instrument(facts)
    if isinstance(item, ItemAccepted):
        lines += _assessed(item)
    elif isinstance(item, ItemBlocked):
        lines += _section(_BLOCKED, [f"- {_plain(each)}" for each in item.categories])
        lines += _facts(facts)
    else:
        reasons = [
            f"- {each.reason.value} at {_plain(each.path)}" for each in item.reasons
        ]
        reasons += [
            f"- gap: {_plain(gap.tool)} {_plain(gap.path)} ({gap.mark})"
            for gap in facts.gaps
        ]
        lines += _section(_CATEGORY_NAMES[Category.INSUFFICIENT_EVIDENCE], reasons)
        lines += _facts(facts)
    return [*lines, _plain(disclaimer)]
