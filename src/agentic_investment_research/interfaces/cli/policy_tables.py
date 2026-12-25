"""The current investment policy as two tables, each with one row per holding.

The terminal output and the Markdown report both show these, so that they never word a
result differently. A cap asks whether a position is too large, a review drop whether a
price fell far enough to look at the holding again: two questions, so two tables.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyResult,
    PolicyRule,
    PolicyStatus,
    StaleSource,
    own_provenance,
    stale_in_total,
    stale_sources,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.interfaces.cli import formatting as fmt

type Name = Callable[[Identity], str]


@dataclass(frozen=True)
class PolicyTable:
    title: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    note: str | None = None  # a line below the table


_TYPES = {
    PolicyRule.SINGLE_STOCK_CAP: "stock",
    PolicyRule.BROAD_ETF_CAP: "broad ETF",
    PolicyRule.NARROW_ETF_CAP: "narrow ETF",
    PolicyRule.OPPORTUNITY_SLEEVE_CAP: "sleeve",
}
_CAP_STATUS = {
    PolicyStatus.OK: "ok",
    PolicyStatus.WARN: "above limit (flag)",
    PolicyStatus.BREACH: "above limit (breach)",
    PolicyStatus.OVER_LIMIT_EXISTING: "above limit (info)",
}
# "review flag", not "review": that is a recommendation category, which no policy
# result gives
_DROP_STATUS = {PolicyStatus.OK: "ok", PolicyStatus.WARN: "review flag"}


def policy_tables(evaluation: PolicyEvaluation, name: Name) -> list[PolicyTable]:
    """The tables that have a row. In each, the results that are not `ok` come first,
    and otherwise the order of the evaluation is kept."""
    ordered = sorted(evaluation.results, key=lambda r: r.status is PolicyStatus.OK)
    caps = [r for r in ordered if r.rule is not PolicyRule.REVIEW_DROP]
    drops = [r for r in ordered if r.rule is PolicyRule.REVIEW_DROP]
    tables = [
        PolicyTable(
            "Position size: is any holding too large?",
            ("Instrument", "Type", "Weight", "Limit", "Status", "Note"),
            tuple(_cap_row(r, name) for r in caps),
            _old_weights(evaluation, name),
        ),
        PolicyTable(
            "Price drop: does any holding need a review?",
            ("Instrument", "Drop", "Review at", "Status", "Compared with", "Price now"),
            tuple(_drop_row(r, name) for r in drops),
        ),
    ]
    return [table for table in tables if table.rows]


def _status(result: PolicyResult, words: dict[PolicyStatus, str]) -> str:
    if result.status is PolicyStatus.UNAVAILABLE:
        return f"unavailable ({result.reason})"
    return words.get(result.status, result.status.value)


def _cap_row(result: PolicyResult, name: Name) -> tuple[str, ...]:
    kind = "unknown" if result.reason == "missing_type" else _TYPES[result.rule]
    limit = "none" if result.limit is None else fmt.policy_pct(result.limit)
    notes = [] if result.note is None else [result.note]
    if result.stale:
        own = stale_sources(own_provenance(result))
        if own:
            dates = "; ".join(_source_date(each) for each in own)
            notes.append(f"own price or rate is old: {dates}")
        elif not stale_sources(result.provenance):
            notes.append("stale")  # with no evidence to name
        # Otherwise only other holdings are stale, which the line below the table says
    return (
        "Opportunity sleeve, all holdings"
        if result.instrument is None
        else name(result.instrument),
        kind,
        fmt.NO_DATE if result.value is None else fmt.policy_pct(result.value),
        fmt.NO_DATE if kind == "unknown" else limit,
        _status(result, _CAP_STATUS),
        "; ".join(notes),
    )


def _drop_row(result: PolicyResult, name: Name) -> tuple[str, ...]:
    assert result.instrument is not None
    basis = result.review_basis
    compared = now = fmt.NO_DATE
    if basis is not None and basis.basis_price is not None:
        compared = f"{fmt.n(basis.basis_price)} ({_basis_text(result)})"
    if basis is not None and basis.current_price is not None:
        when = [] if basis.current_as_of is None else [basis.current_as_of.isoformat()]
        now = fmt.n(basis.current_price)
        if result.stale:
            sources = dict.fromkeys(s.source for s in stale_sources(result.provenance))
            when.append(f"old: {', '.join(sources)}" if sources else "old")
        if when:
            now += f" ({', '.join(when)})"
    elif result.stale:
        now = "old"
    return (
        name(result.instrument),
        fmt.NO_DATE if result.value is None else fmt.policy_pct(result.value),
        fmt.NO_DATE if result.limit is None else fmt.policy_pct(result.limit),
        _status(result, _DROP_STATUS),
        compared,
        now,
    )


def _basis_text(result: PolicyResult) -> str:
    """What the price is compared with, in words."""
    basis = result.review_basis
    assert basis is not None
    if basis.basis == "purchase_price":
        return "average cost"
    if basis.basis != "recent_high":
        return basis.basis or "no basis"
    text = "highest close"
    if basis.basis_date is not None:
        text += f" {basis.basis_date.isoformat()}"
    if basis.entry_date is not None:
        text += f", held since {basis.entry_date.isoformat()}"
    return text


def _source_date(each: StaleSource) -> str:
    return f"{each.source} as of {each.as_of.isoformat()}"


def _old_weights(evaluation: PolicyEvaluation, name: Name) -> str | None:
    """The holdings whose old price or rate is in the portfolio total, in one line."""
    parts = [
        f"{', '.join(dict.fromkeys(name(i) for i in each.instruments))} "
        f"({_source_date(each)})"
        for each in stale_in_total(evaluation)
    ]
    if not parts:
        return None
    return (
        f"Weights use old prices or rates for: {'; '.join(parts)}. "
        "Every weight above is affected until these are updated."
    )


def rows_with_header(table: PolicyTable) -> Sequence[Sequence[str]]:
    return (table.headers, *table.rows)
