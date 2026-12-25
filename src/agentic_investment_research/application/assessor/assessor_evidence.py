"""What the assessor's tools and the research result give as evidence (spec 039, R5).

`assessor_evidence` walks the structured fields of an assessor tool result, or of the
assessor's input, which is built from them. A field with `pct` in its name is a
percentage, a beta and a correlation are plain numbers, a count is a count and a date is
a date. Names, notes and `generated_at` are not evidence. What a result marks stale,
missing or unavailable is a gap.

`cited_evidence` cuts the research tools' evidence to the references that the accepted
research result cites, so the assessor cannot state a figure it never saw.
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from agentic_investment_research.application.research.research_tool_evidence import (
    collect_evidence,
    trigger_evidence,
)
from agentic_investment_research.domain.research.research import Gap, Mark, Trigger
from agentic_investment_research.domain.research.research_checks import (
    Evidenced,
    ToolEvidence,
    days_of,
)
from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
    Unit,
    parse_instant,
)

_INPUT = "input"  # not a setting: the name of the evidence of the assessor's input
# not a setting: the fields of an assessor result that hold figures (spec 036)
_PERCENT_PART = "pct"
_PLAIN_FIELDS = frozenset(
    {"beta", "value", "to_rest", "to_portfolio", "effective_holdings"}
)
_COUNT_FIELDS = frozenset(
    {"returns_used", "window_asked", "top_n", "omitted_count", "left_out", "limit"}
)
_DATE_FIELDS = frozenset({"as_of", "first", "last"})
# not a setting: where a result holds figures
_SECTIONS = ("portfolio", "journeys", "shortened")


class _Walker:
    def __init__(self, tool: str, as_of: str) -> None:
        self.tool = tool
        self.as_of = as_of
        self.numbers: list[Evidenced] = []
        self.dates: set[date] = set(days_of(as_of))
        self.gaps: list[Gap] = []

    def gap(self, path: str, mark: Mark) -> None:
        self.gaps.append(Gap(self.tool, path, mark))

    def number(self, value: object, unit: Unit) -> None:
        if isinstance(value, bool) or not isinstance(value, str | int):
            return
        try:
            number = Decimal(value)
        except InvalidOperation:
            return
        if number.is_finite():
            source = f"tool:{self.tool}"
            self.numbers.append(Evidenced(number, unit, self.tool, source, self.as_of))

    def marks(self, node: Mapping[str, Any], path: str) -> None:
        unavailable = node.get("unavailable")
        if unavailable:
            self.gap(f"{path}.unavailable", "unavailable")
        if node.get("status") == "unavailable":
            self.gap(path, "unavailable")
        if node.get("stale") is True:
            self.gap(path, "stale")
        if node.get("incomplete") is True or node.get("failed") is True:
            self.gap(path, "missing")
        # A listing without a figure says why in `reason`
        if node.get("held") is True and node.get("reason"):
            self.gap(path, "missing")
        elif set(node) == {"reason"} and node.get("reason"):
            self.gap(path, "unavailable")

    def walk(self, node: object, path: str) -> None:
        if isinstance(node, list):
            for child in node:
                self.walk(child, f"{path}[]")
            return
        if not isinstance(node, Mapping):
            return
        self.marks(node, path)
        for name, value in node.items():
            if isinstance(value, Mapping | list):
                self.walk(value, f"{path}.{name}")
            elif _PERCENT_PART in name.split("_"):
                self.number(value, PERCENT)
            elif name in _PLAIN_FIELDS:
                self.number(value, PLAIN)
            elif name in _COUNT_FIELDS:
                self.number(value, COUNT)
            elif name in _DATE_FIELDS:
                self.dates |= days_of(value if isinstance(value, str) else None)


def assessor_evidence(payload: Mapping[str, Any]) -> ToolEvidence:
    """The evidence of one assessor tool result, or of the assessor's input."""
    tool = payload.get("tool")
    as_of = payload.get("as_of")
    walker = _Walker(
        tool if isinstance(tool, str) else _INPUT,
        as_of if isinstance(as_of, str) else "",
    )
    for name in _SECTIONS:
        walker.walk(payload.get(name), name)
    if isinstance(payload.get("shortened"), Mapping):
        walker.gap("shortened", "shortened")
    return ToolEvidence(
        numbers=tuple(walker.numbers),
        dates=frozenset(walker.dates),
        gaps=tuple(dict.fromkeys(walker.gaps)),
    )


def research_evidence(
    trigger: Trigger, payloads: Sequence[Mapping[str, Any]]
) -> ToolEvidence:
    """The evidence of a research run: the trigger and the tool results about the item's
    instrument, which the research agent already merged without a conflict."""
    evidence = trigger_evidence(trigger)
    for payload in payloads:
        evidence = evidence.merge(collect_evidence(payload))
    return evidence


def cited_evidence(evidence: ToolEvidence, refs: Collection[str]) -> ToolEvidence:
    """The part of the evidence that rests on the cited references."""
    references = {
        name: info for name, info in evidence.references.items() if name in refs
    }
    times = [info.as_of for info in references.values()]
    days = days_of(*times)
    moments = frozenset(
        value.astimezone(UTC)
        for value in (parse_instant(each) for each in times)
        if isinstance(value, datetime)
    )
    return ToolEvidence(
        references=references,
        numbers=tuple(e for e in evidence.numbers if e.source_ref in references),
        labels={
            day: names
            for day, names in evidence.labels.items()
            if date.fromisoformat(day) in days
        },
        zones=tuple(e for e in evidence.zones if e.source_ref in references),
        dates=days,
        moments=moments,
        marks={ref: mark for ref, mark in evidence.marks.items() if ref in references},
        gaps=evidence.gaps,
    )
