"""The deterministic checks of a research result and the one end state (spec 027).

Pure functions over values: no model, no setting, no clock, no network. Each check takes
the checked view of the result (`ResultShape`) and the evidence that tools returned in
this call (`ToolEvidence`) and returns findings, each a reason code and the path of a
field, never a value or a text (REQ-022, REQ-023). `run_checks` runs every check, so one
failure never hides another, and a check that raises becomes `check_failed`.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, assert_never, get_args

from agentic_investment_research.domain.market.structure import (
    StateLabel,
    Strength,
    SwingLabel,
    ZoneRole,
)
from agentic_investment_research.domain.model_calls import FailureReason, ModelOutcome
from agentic_investment_research.domain.research.research import Finding, Gap, Reason
from agentic_investment_research.domain.research.written_figures import (
    PLAIN,
    RANGE_JOIN,
    Figure,
    Unit,
    fundamental_unit,
    is_price,
    matches,
    parse_dates,
    parse_figures,
    parse_instant,
    parse_period_years,
    without_invisible,
)

# -- The evidence of one call ---------------------------------------------------------


class EvidenceConflict(ValueError):
    """One reference came back with two different times: the evidence cannot be trusted.
    The message is the reference's tool name and nothing else."""


@dataclass(frozen=True)
class ReferenceInfo:
    tool: str
    as_of: str  # the as-of or publication time, as the tool wrote it


@dataclass(frozen=True)
class Evidenced:
    """One value that a tool returned."""

    value: Decimal
    unit: Unit
    tool: str
    source_ref: str
    as_of: str


@dataclass(frozen=True)
class ZoneEvidence:
    """The two bounds of one stored support or resistance zone."""

    bottom: Decimal
    top: Decimal
    unit: Unit
    as_of: str
    source_ref: str


@dataclass(frozen=True)
class ToolEvidence:
    """The references, times, numbers, labels and zones that tools returned in one
    call, with the marks of what was stale, missing or unavailable."""

    references: Mapping[str, ReferenceInfo] = field(default_factory=dict)
    numbers: tuple[Evidenced, ...] = ()
    # The as-of date of a label (`YYYY-MM-DD`) to the labels that hold on it
    labels: Mapping[str, frozenset[str]] = field(default_factory=dict)
    zones: tuple[ZoneEvidence, ...] = ()
    dates: frozenset[date] = frozenset()
    moments: frozenset[datetime] = frozenset()
    # A source reference to the mark a tool gave its value
    marks: Mapping[str, str] = field(default_factory=dict)
    gaps: tuple[Gap, ...] = ()

    def merge(self, other: "ToolEvidence") -> "ToolEvidence":
        """The evidence of two results of one item. A reference that comes back with
        another time raises `EvidenceConflict`."""
        references = dict(self.references)
        for name, info in other.references.items():
            known = references.get(name)
            if known is not None and known.as_of != info.as_of:
                raise EvidenceConflict(info.tool)
            references[name] = info
        labels: dict[str, frozenset[str]] = dict(self.labels)
        for day, names in other.labels.items():
            labels[day] = labels.get(day, frozenset()) | names
        return ToolEvidence(
            references=references,
            numbers=(*self.numbers, *other.numbers),
            labels=labels,
            zones=(*self.zones, *other.zones),
            dates=self.dates | other.dates,
            moments=self.moments | other.moments,
            marks={**self.marks, **other.marks},
            gaps=(*self.gaps, *other.gaps),
        )


# The vocabulary of structure labels, read once from the stored enums of the structure
# module (spec 021). Words that are plain English on their own are not scanned alone:
# `range`, `support`, `resistance` and `strong` would flag ordinary prose. A zone is
# checked by its bounds, and these words only count in the forms below.
LABELS: Final[tuple[str, ...]] = (
    *get_args(SwingLabel),
    *get_args(StateLabel),
    *get_args(ZoneRole),
    *get_args(Strength),
)
_PLAIN_WORDS: Final = frozenset(
    {"range", "support", "resistance", "strong", "at_price"}
)
# not a setting: the ways a range state is written in prose
_RANGE_FORMS = re.compile(
    r"\b(?:range[- ]bound|(?:in|within) (?:a |the )?(?:trading )?ranges?|trading ranges?)\b",
    re.IGNORECASE,
)
_SPLIT = re.compile(r"[_ -]+")


# -- The checked view of a result -----------------------------------------------------


@dataclass(frozen=True)
class ClaimShape:
    text: str
    source_ref: str | None
    as_of: str | None
    basis: str | None


@dataclass(frozen=True)
class PointShape:
    text: str
    claim_indexes: tuple[int, ...]


@dataclass(frozen=True)
class MetricShape:
    name: str
    value: str
    unit: str
    source_ref: str
    as_of: str


@dataclass(frozen=True)
class ResultShape:
    """The parts of a `ResearchResult` that the checks read, as plain values."""

    summary: str
    what_happened: PointShape
    why_it_matters: PointShape
    bull_points: tuple[PointShape, ...]
    bear_points: tuple[PointShape, ...]
    key_metrics: tuple[MetricShape, ...]
    unknowns: tuple[str, ...]
    claims: tuple[ClaimShape, ...]


def shape_of_nothing() -> ResultShape:
    """An empty result: for tests of the plumbing."""
    point = PointShape("", ())
    return ResultShape("", point, point, (), (), (), (), ())


# -- Running the checks ---------------------------------------------------------------

Check = Callable[[ResultShape, ToolEvidence], tuple[Finding, ...]]
# Each check is registered here by name, at the end of this module
CHECKS: list[tuple[str, Check]] = []


def run_checks(
    shape: ResultShape,
    evidence: ToolEvidence,
    checks: Sequence[tuple[str, Check]] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> tuple[Finding, ...]:
    """Every check, one after the other. A failure never stops another, and a check
    that raises is a finding named after the check: it never passes unchecked. The
    caller can see the error through `on_error` (to log it); the domain logs nothing."""
    found: list[Finding] = []
    for name, check in CHECKS if checks is None else checks:
        try:
            found.extend(check(shape, evidence))
        except Exception as error:
            found.append(Finding(Reason.CHECK_FAILED, name))
            if on_error is not None:
                on_error(error)
    return tuple(found)


# -- The end state --------------------------------------------------------------------


class EndKind(StrEnum):
    RESEARCHED = "researched"
    INSUFFICIENT = "insufficient"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class End:
    """How an item ends: a kind, the reasons and the gaps the tools reported."""

    kind: EndKind
    reasons: tuple[Finding, ...] = ()
    gaps: tuple[Gap, ...] = ()


_OUTCOME_PATH = "outcome"  # not a setting: the path of a reason that is not a field


def _outcome_reason(
    outcome: ModelOutcome, failure: FailureReason | None
) -> Reason | None:
    match outcome:
        case ModelOutcome.COMPLETED | ModelOutcome.BLOCKED_INPUT:
            return None
        case ModelOutcome.BUDGET_REACHED:
            return Reason.BUDGET_REACHED
        case ModelOutcome.REFUSED:
            return Reason.REFUSED
        case ModelOutcome.INCOMPLETE:
            return Reason.OUTPUT_TRUNCATED
        case ModelOutcome.FILTERED_OUTPUT:
            return Reason.SAFETY_FILTER
        case ModelOutcome.FAILED:
            return (
                Reason.TIMEOUT
                if failure is FailureReason.TIMEOUT
                else Reason.MODEL_FAILED
            )
    assert_never(outcome)


def end_state(
    outcome: ModelOutcome,
    findings: Sequence[Finding],
    *,
    gaps: Sequence[Gap] = (),
    failure: FailureReason | None = None,
    limit: Reason | None = None,
) -> End:
    """The one function that decides how an item ends (REQ-012, REQ-022).

    A limit of the agent wins and comes first. A block is reported as blocked, never as
    "Insufficient evidence". Anything else but a completed answer with no finding ends
    as "Insufficient evidence" with its reasons. Nothing is repaired.
    """
    reasons: list[Finding] = []
    if limit is not None:
        reasons.append(Finding(limit, _OUTCOME_PATH))
    elif outcome is ModelOutcome.BLOCKED_INPUT:
        return End(EndKind.BLOCKED, (), tuple(gaps))
    else:
        reason = _outcome_reason(outcome, failure)
        if reason is not None:
            reasons.append(Finding(reason, _OUTCOME_PATH))
    reasons.extend(findings)
    if not reasons:
        return End(EndKind.RESEARCHED, (), tuple(gaps))
    return End(EndKind.INSUFFICIENT, tuple(reasons), tuple(gaps))


# -- Claims (contracts/checks.md, "Claims") -----------------------------------------------

_BASES = frozenset({"inference", "unknown"})  # not a setting: the marks of a claim


def as_of_matches(written: str, returned: str) -> bool:
    """Whether a written as-of equals the one a tool returned, at the precision written:
    a date is compared with the date of a timestamp, a timestamp with the same instant.
    A time written for a value that a tool gave as a date does not match."""
    said, gave = parse_instant(written), parse_instant(returned)
    if said is None or gave is None:
        return False
    if isinstance(said, datetime):
        return isinstance(gave, datetime) and said == gave
    if isinstance(gave, datetime):
        return gave.astimezone(UTC).date() == said
    return gave == said


def _source_findings(
    ref: str, as_of: str, evidence: ToolEvidence, path: str
) -> tuple[Finding, ...]:
    known = evidence.references.get(ref)
    if known is None:
        return (Finding(Reason.UNSOURCED_CLAIM, f"{path}.source_ref"),)
    if not as_of_matches(as_of, known.as_of):
        return (Finding(Reason.AS_OF_MISMATCH, f"{path}.as_of"),)
    return ()


def _claim_findings(
    each: ClaimShape, evidence: ToolEvidence, path: str
) -> tuple[Finding, ...]:
    sourced = each.source_ref is not None and each.as_of is not None
    partly = (each.source_ref is None) != (each.as_of is None)
    marked = each.basis is not None
    if partly or sourced == marked or (marked and each.basis not in _BASES):
        return (Finding(Reason.BAD_CLAIM_SHAPE, path),)
    if each.source_ref is not None and each.as_of is not None:
        return _source_findings(each.source_ref, each.as_of, evidence, path)
    return ()


def _points(shape: ResultShape) -> list[tuple[str, PointShape]]:
    return [
        ("what_happened", shape.what_happened),
        ("why_it_matters", shape.why_it_matters),
        *((f"bull_points[{i}]", each) for i, each in enumerate(shape.bull_points)),
        *((f"bear_points[{i}]", each) for i, each in enumerate(shape.bear_points)),
    ]


def check_claims(shape: ResultShape, evidence: ToolEvidence) -> tuple[Finding, ...]:
    """Each claim is sourced by a reference a tool returned in this call, with its
    as-of, or is marked inference or unknown; each fact point names its claims; each
    key metric has a returned source. Exact comparison, never similarity."""
    found: list[Finding] = []
    for index, each in enumerate(shape.claims):
        found.extend(_claim_findings(each, evidence, f"claims[{index}]"))
    for path, fact in _points(shape):
        if not fact.claim_indexes:
            found.append(Finding(Reason.UNSOURCED_CLAIM, path))
        found.extend(
            Finding(Reason.BAD_CLAIM_SHAPE, f"{path}.claim_indexes[{position}]")
            for position, index in enumerate(fact.claim_indexes)
            if not 0 <= index < len(shape.claims)
        )
    for index, metric in enumerate(shape.key_metrics):
        found.extend(
            _source_findings(
                metric.source_ref, metric.as_of, evidence, f"key_metrics[{index}]"
            )
        )
    return tuple(found)


CHECKS.append(("claims", check_claims))


# -- Figures (contracts/checks.md, "Figures") ---------------------------------------------

# not a setting: the endings that make a label word plural or inflected (`highs`,
# `uptrending`): a label that is written inflected is still that label
_INFLECTION = r"(?:e?s|ed|ing)?"
_LABEL_PATTERNS: Final[dict[str, re.Pattern[str]]] = {
    label: re.compile(
        r"\b"
        + r"[_ -]+".join(re.escape(part) + _INFLECTION for part in label.split("_"))
        + r"\b",
        re.IGNORECASE,
    )
    for label in LABELS
    if label not in _PLAIN_WORDS
}
_LEVEL_WORD = re.compile(r"\b(?:support|resistance)\b[^.;\n]*$", re.IGNORECASE)
_LEVEL_REACH = 60  # not a setting: how far back a support or resistance word counts
_YEARS = range(1900, 2101)  # not a setting: what is read as a year, not a figure
# not a setting: the date context of a year (R6). A year is not a figure only when four
# plain digits follow a word that dates (`in 2026`, `since 2026`) or a period label
# (`Q3 2026`, `H1 2026`); `2026 stores`, `2,026 staff` and `mid-2026` are figures
_DATE_CONTEXT = re.compile(
    r"\b(?:in|since|during|until|from|by|Q[1-4]|H[12])\s+$", re.IGNORECASE
)
_FOUR_DIGITS = re.compile(r"\d{4}")


def label_hits(text: str) -> tuple[str, ...]:
    """The structure labels that the text names, in the forms of `_LABEL_PATTERNS`."""
    hits = [label for label, found in _LABEL_PATTERNS.items() if found.search(text)]
    if _RANGE_FORMS.search(text):
        hits.append("range")
    return tuple(hits)


def _day(value: date | datetime) -> date:
    return value.astimezone(UTC).date() if isinstance(value, datetime) else value


def days_of(*texts: str | None) -> frozenset[date]:
    """The days of the as-of texts that are dates or times."""
    found: set[date] = set()
    for text in texts:
        value = None if text is None else parse_instant(text)
        if value is not None:
            found.add(_day(value))
    return frozenset(found)


def _year_returned(year: Decimal | int, evidence: ToolEvidence) -> bool:
    """Whether a tool returned a date of that year: the one rule for a year written as a
    date (`in 2026`) and for the year inside a period label (`Q3-2025`, `FY2025`)."""
    return any(each.year == year for each in evidence.dates)


def _is_year(figure: Figure, evidence: ToolEvidence, text: str) -> bool:
    """A year written as a date, in a date context, of a year of a returned date."""
    return (
        figure.unit == PLAIN
        and figure.decimals == 0
        and figure.value in _YEARS
        and _FOUR_DIGITS.fullmatch(text[figure.position : figure.end]) is not None
        and _DATE_CONTEXT.search(text[: figure.position]) is not None
        and _year_returned(figure.value, evidence)
    )


def _number_matches(figure: Figure, evidence: ToolEvidence, text: str) -> bool:
    return any(
        matches(figure, each.value, each.unit) for each in evidence.numbers
    ) or _is_year(figure, evidence, text)


def _pairs(text: str, figures: tuple[Figure, ...]) -> list[tuple[int, int, Unit]]:
    """Neighbouring figures joined by a dash or `to` that form a price range: their
    positions and the price unit that either end carries."""
    found: list[tuple[int, int, Unit]] = []
    taken: set[int] = set()
    for index in range(len(figures) - 1):
        low, high = figures[index], figures[index + 1]
        if index in taken or not RANGE_JOIN.fullmatch(text[low.end : high.position]):
            continue
        # Either bound may carry the currency; two different ones are not a range
        units = {each.unit for each in (low, high) if is_price(each.unit)}
        if len(units) == 1:
            (unit,) = units
            found.append((index, index + 1, unit))
            taken.update((index, index + 1))
    return found


def _zones_of(
    evidence: ToolEvidence, days: frozenset[date]
) -> tuple[ZoneEvidence, ...]:
    """The stored zones whose own as-of is one of the days that the text is about: a zone
    with another as-of is not the returned one (REQ-009), as a label is judged."""
    return tuple(each for each in evidence.zones if days_of(each.as_of) & days)


def _is_zone(low: Figure, high: Figure, zones: Sequence[ZoneEvidence]) -> bool:
    return any(
        matches(low, zone.bottom, zone.unit) and matches(high, zone.top, zone.unit)
        for zone in zones
    )


def _is_level(figure: Figure, zones: Sequence[ZoneEvidence]) -> bool:
    return any(
        matches(figure, bound, zone.unit)
        for zone in zones
        for bound in (zone.bottom, zone.top)
    )


def _reference_pattern(name: str) -> str:
    """The pattern of one whole reference: not inside a longer word and not followed by
    more of an identifier (`evidence:10` is not `evidence:1`; `evidence:1.` is)."""
    return rf"(?<![\w:]){re.escape(name)}(?!\w|[:.-]\w)"


def _blank_references(text: str, evidence: ToolEvidence) -> str:
    """The text with each source reference that a tool returned in this call replaced by
    spaces: a returned reference is an identifier and not a figure. Only an exact whole
    reference counts, so `evidence:10` is not the returned `evidence:1`."""
    names = sorted(
        (name for name in evidence.references if name), key=len, reverse=True
    )
    for name in names:
        text = re.sub(
            _reference_pattern(name),
            lambda each: " " * len(each.group()),
            text,
        )
    return text


def _text_findings(
    path: str, source: str, evidence: ToolEvidence, cited: frozenset[date]
) -> list[Finding]:
    found: list[Finding] = []
    text = _blank_references(without_invisible(source), evidence)
    written = parse_dates(text)
    for moment in written:
        known = (
            moment.value.astimezone(UTC) in evidence.moments
            if isinstance(moment.value, datetime)
            else moment.value in evidence.dates
        )
        if not known:
            found.append(Finding(Reason.UNMATCHED_NUMBER, path))
    # The dates that the text writes decide; with none, the as-of that it cites
    days = frozenset(_day(moment.value) for moment in written) or cited
    zones = _zones_of(evidence, days)
    found.extend(
        Finding(Reason.UNMATCHED_NUMBER, path)
        for each in parse_period_years(text)
        if not _year_returned(each.year, evidence)
    )
    figures = parse_figures(text)
    consumed: set[int] = set()
    for first, second, unit in _pairs(text, figures):
        low, high = (
            replace(figures[first], unit=unit),
            replace(figures[second], unit=unit),
        )
        consumed.update((first, second))
        if not _is_zone(low, high, zones):
            found.append(Finding(Reason.UNMATCHED_ZONE, path))
    for index, written_figure in enumerate(figures):
        if index in consumed:
            continue
        reach = max(0, written_figure.position - _LEVEL_REACH)
        before = text[reach : written_figure.position]
        if is_price(written_figure.unit) and _LEVEL_WORD.search(before):
            if not _is_level(written_figure, zones):
                found.append(Finding(Reason.UNMATCHED_ZONE, path))
        elif not _number_matches(written_figure, evidence, text):
            found.append(Finding(Reason.UNMATCHED_NUMBER, path))
    for label in label_hits(text):
        if not any(label in evidence.labels.get(day.isoformat(), ()) for day in days):
            found.append(Finding(Reason.UNMATCHED_LABEL, path))
    return found


def check_texts(
    texts: Sequence[tuple[str, str, frozenset[date]]], evidence: ToolEvidence
) -> tuple[Finding, ...]:
    """Every number, date, structure label and price zone of each text is in the
    evidence. A text is given with its path and the days that it cites."""
    return tuple(
        dict.fromkeys(
            finding
            for path, text, cited in texts
            for finding in _text_findings(path, text, evidence, cited)
        )
    )


def _metric_findings(
    metric: MetricShape, evidence: ToolEvidence, path: str
) -> list[Finding]:
    figures = parse_figures(metric.value)
    if len(figures) != 1:
        return [Finding(Reason.UNMATCHED_NUMBER, f"{path}.value")]
    # The unit the tool states decides, through the one function that the evidence uses;
    # a unit that it does not know leaves the unit as written
    unit = fundamental_unit(metric.unit)
    figure = replace(figures[0], unit=unit) if unit != PLAIN else figures[0]
    same_source = [
        each for each in evidence.numbers if each.source_ref == metric.source_ref
    ]
    if any(matches(figure, each.value, each.unit) for each in same_source):
        return []
    return [Finding(Reason.UNMATCHED_NUMBER, f"{path}.value")]


def _texts(shape: ResultShape) -> list[tuple[str, str, frozenset[date]]]:
    """Each text of the result with the days that it cites: its own claim's as-of, the
    as-of of the claims a point lists, and for the free texts every as-of of the result."""
    every = days_of(
        *(each.as_of for each in shape.claims),
        *(each.as_of for each in shape.key_metrics),
    )

    def of_point(each: PointShape) -> frozenset[date]:
        return days_of(
            *(
                shape.claims[index].as_of
                for index in each.claim_indexes
                if 0 <= index < len(shape.claims)
            )
        )

    return [
        ("summary", shape.summary, every),
        *((f"{path}.text", each.text, of_point(each)) for path, each in _points(shape)),
        *(
            (f"claims[{i}].text", each.text, days_of(each.as_of))
            for i, each in enumerate(shape.claims)
        ),
        *((f"unknowns[{i}]", each, every) for i, each in enumerate(shape.unknowns)),
        *(
            (f"key_metrics[{i}].name", each.name, days_of(each.as_of))
            for i, each in enumerate(shape.key_metrics)
        ),
    ]


def check_figures(shape: ResultShape, evidence: ToolEvidence) -> tuple[Finding, ...]:
    """Every number, date, structure label and price zone in every text of the result
    matches a tool value under the one rule of `domain/research/written_figures.py`. No field is
    exempt, and the findings name the field and never the figure."""
    found: list[Finding] = list(check_texts(_texts(shape), evidence))
    for index, metric in enumerate(shape.key_metrics):
        found.extend(_metric_findings(metric, evidence, f"key_metrics[{index}]"))
    return tuple(dict.fromkeys(found))


CHECKS.append(("figures", check_figures))


# -- Technical-only basis (contracts/checks.md, "Technical-only") -------------------------

_FACT_POINTS = 2  # not a setting: what_happened and why_it_matters come first
_TECHNICALS_TOOL: Final = (
    "get_technicals"  # not a setting: the name of the tool (spec 026)
)


def check_technical_only(
    shape: ResultShape, evidence: ToolEvidence
) -> tuple[Finding, ...]:
    """A bull or bear point whose sourced claims all come from `get_technicals`, and
    that names no other sourced claim, is a technical-only argument. A claim marked
    inference or unknown has no source and does not count as another basis."""
    found: list[Finding] = []
    for path, each in _points(shape)[_FACT_POINTS:]:
        tools = {
            info.tool if info is not None else ""
            for index in each.claim_indexes
            if 0 <= index < len(shape.claims)
            and (ref := shape.claims[index].source_ref) is not None
            for info in (evidence.references.get(ref),)
        }
        if tools == {_TECHNICALS_TOOL}:
            found.append(Finding(Reason.TECHNICAL_ONLY_BASIS, path))
    return tuple(found)


CHECKS.append(("technical_only", check_technical_only))


# -- Forward-looking wording (contracts/checks.md, "Forward-looking") ---------------------

_MOVES = (
    "rise|fall|reach|climb|drop|increase|decrease|rebound|recover|hit|exceed|break"
    "|gain|lose|surge|plunge|go up|go down|double|halve"
)
# not a setting: the wording of a price prediction, which the product never writes
FORWARD_PATTERNS: Final = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bprice\s+targets?\b",
        r"\btarget\s+prices?\b",
        rf"\bwill\s+(?:{_MOVES})\b",
        rf"\bexpected\s+to\s+(?:{_MOVES})\b",
        r"\bforecast(?:s|ed|ing)?\b",
        r"\bpredict(?:s|ed|ing|ion|ions)?\b",
    )
)


def check_predictions(texts: Sequence[tuple[str, str]]) -> tuple[Finding, ...]:
    """A price prediction in any of the texts, each given with its path."""
    return tuple(
        Finding(Reason.PRICE_PREDICTION, path)
        for path, text in texts
        if any(pattern.search(text) for pattern in FORWARD_PATTERNS)
    )


def check_forward_looking(
    shape: ResultShape, evidence: ToolEvidence
) -> tuple[Finding, ...]:
    """A price prediction in the summary, a point or a claim."""
    del evidence
    prose = [
        ("summary", shape.summary),
        *((f"{path}.text", each.text) for path, each in _points(shape)),
        *((f"claims[{i}].text", each.text) for i, each in enumerate(shape.claims)),
    ]
    return check_predictions(prose)


CHECKS.append(("forward_looking", check_forward_looking))


# -- Stale or missing, stated as current (contracts/checks.md, "Stale or missing") ---------


def _reference_in(ref: str, text: str) -> bool:
    """Whether the whole reference is in the text: `evidence:10` is not `evidence:1`."""
    return re.search(_reference_pattern(ref), text) is not None


def _covering(ref: str, evidence: ToolEvidence) -> list[str]:
    """The references whose listing in the unknowns covers `ref`: itself, and the
    reference of a price history that it is a bar of (`prices:X` covers `prices:X:<date>`
    on a segment boundary: not `prices:XY`, and not a bar listed by its own date)."""
    parents = [
        ref[:cut]
        for cut, each in enumerate(ref)
        if each == ":" and cut > 0 and ref[:cut] in evidence.references
    ]
    return [ref, *parents]


def _listed(ref: str, shape: ResultShape, evidence: ToolEvidence) -> bool:
    return any(
        _reference_in(each, text)
        for each in _covering(ref, evidence)
        for text in shape.unknowns
    )


def _marked_figures(text: str, evidence: ToolEvidence) -> list[frozenset[str]]:
    """For each figure of the text that only marked sources hold, the references that
    hold it: it matches a number of a stale, missing or unavailable reference and no
    number of a healthy one."""
    found: list[frozenset[str]] = []
    for written in parse_figures(_blank_references(without_invisible(text), evidence)):
        held = [
            each for each in evidence.numbers if matches(written, each.value, each.unit)
        ]
        if held and all(each.source_ref in evidence.marks for each in held):
            found.append(frozenset(each.source_ref for each in held))
    return found


def _stale_statement(text: str, shape: ResultShape, evidence: ToolEvidence) -> bool:
    """Whether a text without a source of its own states a marked value as current. It
    is checked by the figures it states: each must list in the unknowns the reference
    that it rests on. A word (`stale`, `unknown`...) does not exempt a figure. A figure
    that a healthy source also holds is not stale."""
    return any(
        not any(_listed(ref, shape, evidence) for ref in refs)
        for refs in _marked_figures(text, evidence)
    )


def _statements(shape: ResultShape) -> list[tuple[str, str]]:
    """The texts that are checked by the figures they state, with the path of each
    finding: the summary, the points, the unknowns and the name of a key metric have no source of their
    own, and the
    text of a claim may state a value that its own source does not hold."""
    return [
        ("summary", shape.summary),
        *((f"{path}.text", each.text) for path, each in _points(shape)),
        *(
            (f"claims[{i}].text", each.text)
            for i, each in enumerate(shape.claims)
            if each.basis != "unknown"  # it already says that the value is not known
        ),
        *((f"unknowns[{i}]", each) for i, each in enumerate(shape.unknowns)),
        *(
            (f"key_metrics[{i}].name", each.name)
            for i, each in enumerate(shape.key_metrics)
        ),
    ]


def _value_path_of(path: str) -> str:
    """The path of the value of the key metric whose name is at `path`; any other path
    is returned as it is."""
    return path.removesuffix(".name") + ".value" if path.endswith(".name") else path


def check_stale_missing(
    shape: ResultShape, evidence: ToolEvidence
) -> tuple[Finding, ...]:
    """A claim, a key metric or a statement that rests on a value a tool marked stale,
    missing or unavailable must say so: as `basis: unknown` (a claim), or by its source
    in the unknowns. A claim and a key metric have a source, which is checked. The words
    `stale`, `unknown`, `missing` and `unavailable` exempt nothing.
    The summary, the points, the unknowns and the text of each claim are also checked by
    the figures they state, whatever source they cite."""
    found: list[Finding] = []
    for index, each in enumerate(shape.claims):
        ref = each.source_ref
        if ref is None or ref not in evidence.marks:
            continue
        said_so = each.basis == "unknown" or _listed(ref, shape, evidence)
        if not said_so:
            found.append(
                Finding(Reason.STALE_OR_MISSING_STATED, f"claims[{index}].text")
            )
    for index, metric in enumerate(shape.key_metrics):
        if metric.source_ref in evidence.marks and not _listed(
            metric.source_ref, shape, evidence
        ):
            found.append(
                Finding(Reason.STALE_OR_MISSING_STATED, f"key_metrics[{index}].value")
            )
    if evidence.marks:
        # A claim with a marked source has its finding already: one path, one finding
        stated = [
            Finding(Reason.STALE_OR_MISSING_STATED, path)
            for path, text in _statements(shape)
            if _stale_statement(text, shape, evidence)
        ]
        # One finding for each metric, at its first affected field (the value)
        found.extend(
            each
            for each in stated
            if each not in found
            and Finding(Reason.STALE_OR_MISSING_STATED, _value_path_of(each.path))
            not in found
        )
    return tuple(found)


CHECKS.append(("stale_missing", check_stale_missing))
