"""What the research tools returned in one call, as evidence for the checks (spec 027).

`collect_evidence` walks the structured fields of a tool result by a fixed table of field
names and nothing else. It never reads the `text` or `title` of a document, the `notes`
or `generated_at`: a number, a reference or a label written inside retrieved text is not
evidence, whatever it looks like (R5, REQ-015). A number is evidence only when its entry
has a source reference and a time; otherwise it is left out and a gap is recorded.

The module is named `research_tool_evidence` because `research_evidence` is the document
builder of spec 026.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
    ToolError,
    ToolResult,
)
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.market.technicals import INDICATOR_NAMES
from agentic_investment_research.domain.research.research import Gap, Mark, Trigger
from agentic_investment_research.domain.research.research_checks import (
    EvidenceConflict,
    Evidenced,
    ReferenceInfo,
    ToolEvidence,
    ZoneEvidence,
)
from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
    Unit,
    fundamental_unit,
    parse_instant,
    price_unit,
)

type Json = Mapping[str, Any]

TRIGGER_TOOL = (
    "trigger"  # not a setting: the name of the evidence of the trigger itself
)

# The unit of each indicator's value (spec 021): a price, a percentage or a plain number.
# One row for each indicator name; a test lists every name of the app and the configured
# ones, so a new indicator fails there until it has a row
INDICATOR_UNITS: Mapping[str, str] = {
    "sma": "price",
    "ema": "price",
    "macd": "price",
    "atr": "price",
    "rsi": "plain",
    "range_52w": "percent",
    "volume_ratio": "plain",
    "relative_strength": "percent",
}
assert set(INDICATOR_UNITS) == set(INDICATOR_NAMES)  # not a setting


class ResearchToolsPort(Protocol):
    """What the agent needs of the research tools; `ResearchTools` satisfies it."""

    @property
    def narrowing(self) -> Narrowing: ...

    def definitions(self) -> tuple[ToolDefinition, ...]: ...

    def call(self, name: object, arguments: object) -> ToolResult | ToolError: ...


def payload_isin(payload: Json) -> str | None:
    """The ISIN that a tool result is about."""
    instrument = payload.get("instrument")
    isin = instrument.get("isin") if isinstance(instrument, Mapping) else None
    return isin if isinstance(isin, str) else None


def _decimal(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _day(text: str) -> date | None:
    value = parse_instant(text)
    if isinstance(value, datetime):
        return value.astimezone(UTC).date()
    return value


class _Collector:
    def __init__(self, tool: str) -> None:
        self.tool = tool
        self.currency: str | None = None
        self.references: dict[str, ReferenceInfo] = {}
        self.numbers: list[Evidenced] = []
        self.labels: dict[str, set[str]] = {}
        self.zones: list[ZoneEvidence] = []
        self.dates: set[date] = set()
        self.moments: set[datetime] = set()
        self.gaps: list[Gap] = []
        self.healthy: set[str] = set()
        self.marked: dict[str, str] = {}

    # -- small helpers --------------------------------------------------------------

    def gap(self, path: str, mark: Mark) -> None:
        self.gaps.append(Gap(self.tool, path, mark))

    def when(self, text: object) -> None:
        if not isinstance(text, str):
            return
        value = parse_instant(text)
        if isinstance(value, datetime):
            self.moments.add(value.astimezone(UTC))
            self.dates.add(value.astimezone(UTC).date())
        elif value is not None:
            self.dates.add(value)

    def price(self) -> Unit:
        return price_unit(self.currency) if self.currency else PLAIN

    def source(
        self, entry: Json, path: str, *, note_gap: bool = True
    ) -> tuple[str, str] | None:
        """The reference and time of an entry, registered; None when it has no source.
        The state of the entry (stale, missing, unavailable) is recorded as a mark, and
        as a gap unless `note_gap` is off (a bar repeats the gap of its history)."""
        ref = entry.get("source_ref")
        when = entry.get("as_of") or entry.get("published_at")
        freshness = entry.get("freshness")
        unavailable = entry.get("unavailable")
        if note_gap and freshness == "missing":
            self.gap(path, "missing")
        elif note_gap and unavailable:
            self.gap(path, "unavailable")
        elif note_gap and freshness == "stale":
            self.gap(path, "stale")
        if not isinstance(ref, str) or not isinstance(when, str):
            return None
        existing = self.references.get(ref)
        if existing is not None and existing.as_of != when:
            raise EvidenceConflict(self.tool)
        self.references.setdefault(ref, ReferenceInfo(self.tool, when))
        self.when(when)
        if freshness == "missing":
            self.marked.setdefault(ref, "missing")
        elif unavailable:
            self.marked.setdefault(ref, "unavailable")
        elif freshness == "stale":
            self.marked.setdefault(ref, "stale")
        else:
            self.healthy.add(ref)
        return ref, when

    def number(
        self, path: str, value: object, unit: Unit, source: tuple[str, str] | None
    ) -> None:
        if value is None:
            return
        parsed = _decimal(value)
        if source is None or parsed is None:
            self.gap(path, "missing")
            return
        self.numbers.append(Evidenced(parsed, unit, self.tool, source[0], source[1]))

    def label(self, as_of: str, value: object) -> None:
        if isinstance(value, str) and value:
            day = _day(as_of)
            if day is not None:
                self.labels.setdefault(day.isoformat(), set()).add(value)

    # -- the sections ---------------------------------------------------------------

    def run(self, payload: Json) -> ToolEvidence:
        instrument = payload.get("instrument")
        if isinstance(instrument, Mapping):
            currency = instrument.get("currency")
            self.currency = currency if isinstance(currency, str) else None
            self.source(
                {
                    "source_ref": instrument.get("source_ref"),
                    "as_of": instrument.get("as_of"),
                },
                "instrument",
            )
        data = payload.get("data")
        if isinstance(data, Mapping):
            self.price_history(data.get("price_history"))
            self.indicators(data.get("indicators"))
            self.structure(data.get("structure"))
            self.zone_group(data.get("zones"))
            self.fundamentals(data.get("fundamentals"))
            self.documents(data.get("documents"))
        self.shortened(payload.get("shortened"))
        marks = {
            ref: mark for ref, mark in self.marked.items() if ref not in self.healthy
        }
        return ToolEvidence(
            references=dict(self.references),
            numbers=tuple(self.numbers),
            labels={day: frozenset(names) for day, names in self.labels.items()},
            zones=tuple(self.zones),
            dates=frozenset(self.dates),
            moments=frozenset(self.moments),
            marks=marks,
            gaps=tuple(self.gaps),
        )

    def price_history(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        path = "data.price_history"
        currency = section.get("currency")
        if isinstance(currency, str):
            self.currency = currency
        source = self.source(section, path)
        if source is None:
            return
        for name in ("first_as_of", "last_as_of"):
            self.when(section.get(name))
        bars = section.get("bars")
        for index, each in enumerate(bars if isinstance(bars, list) else []):
            if not isinstance(each, Mapping):
                continue
            where = f"{path}.bars[{index}]"
            # A bar is as fresh as the history it came from (REQ-011)
            inherited = {
                **each,
                "freshness": section.get("freshness"),
                "unavailable": section.get("unavailable"),
            }
            bar = self.source(inherited, where, note_gap=False)
            for name in ("high", "low", "close"):
                self.number(f"{where}.{name}", each.get(name), self.price(), bar)
            self.number(f"{where}.volume", each.get("volume"), COUNT, bar)

    def indicators(self, items: object) -> None:
        for index, each in enumerate(items if isinstance(items, list) else []):
            if not isinstance(each, Mapping):
                continue
            path = f"data.indicators[{index}]"
            source = self.source(each, path)
            kind = INDICATOR_UNITS.get(str(each.get("name")), "plain")
            unit = (
                self.price()
                if kind == "price"
                else PERCENT
                if kind == "percent"
                else PLAIN
            )
            self.number(f"{path}.value", each.get("value"), unit, source)
            parameters = each.get("parameters")
            for parameter in parameters if isinstance(parameters, list) else []:
                if isinstance(parameter, Mapping) and source is not None:
                    self.number(path, parameter.get("value"), PLAIN, source)

    def swing(self, point: object, where: str, source: tuple[str, str] | None) -> None:
        if not isinstance(point, Mapping):
            return
        self.number(f"{where}.price", point.get("price"), self.price(), source)
        self.when(point.get("session"))
        self.when(point.get("confirmed"))
        if source is not None:
            self.label(source[1], point.get("label"))

    def structure(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        state = section.get("market_state")
        if isinstance(state, Mapping):
            path = "data.structure.market_state"
            source = self.source(state, path)
            if source is not None:
                self.label(source[1], state.get("label"))
                self.number(f"{path}.top", state.get("top"), self.price(), source)
                self.number(f"{path}.bottom", state.get("bottom"), self.price(), source)
                self.when(state.get("confirmed"))
                sessions = state.get("sessions")
                for each in sessions if isinstance(sessions, list) else []:
                    self.when(each)
        swings = section.get("swings")
        if isinstance(swings, Mapping):
            path = "data.structure.swings"
            source = self.source(swings, path)
            points = swings.get("points")
            for index, point in enumerate(points if isinstance(points, list) else []):
                self.swing(point, f"{path}.points[{index}]", source)

    def zone_group(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        path = "data.zones"
        source = self.source(section, path)
        items = section.get("items")
        for index, zone in enumerate(items if isinstance(items, list) else []):
            if not isinstance(zone, Mapping) or source is None:
                continue
            where = f"{path}.items[{index}]"
            bottom, top = _decimal(zone.get("bottom")), _decimal(zone.get("top"))
            # The bounds are not added as numbers: a bound counts only as a pair of one
            # zone or as a level named support or resistance (spec 027, US3-AS4)
            if bottom is not None and top is not None:
                self.zones.append(
                    ZoneEvidence(bottom, top, self.price(), source[1], source[0])
                )
            self.label(source[1], zone.get("role"))
            self.label(source[1], zone.get("strength"))
            self.when(zone.get("confirmed"))
            touches = zone.get("touches")
            touch_list = touches if isinstance(touches, list) else []
            self.numbers.append(
                Evidenced(
                    Decimal(len(touch_list)), COUNT, self.tool, source[0], source[1]
                )
            )
            for number, touch in enumerate(touch_list):
                self.swing(touch, f"{where}.touches[{number}]", source)

    def fundamentals(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        figures = section.get("figures")
        for index, each in enumerate(figures if isinstance(figures, list) else []):
            if not isinstance(each, Mapping):
                continue
            path = f"data.fundamentals.figures[{index}]"
            source = self.source(each, path)
            unit = fundamental_unit(str(each.get("unit")))
            self.number(f"{path}.value", each.get("value"), unit, source)
            self.when(each.get("period_end"))
        unavailable = section.get("unavailable")
        for index, each in enumerate(
            unavailable if isinstance(unavailable, list) else []
        ):
            if not isinstance(each, Mapping):
                continue
            path = f"data.fundamentals.unavailable[{index}]"
            self.gap(path, "unavailable")
            ref, when = each.get("source_ref"), each.get("as_of")
            if isinstance(ref, str) and isinstance(when, str):
                self.references.setdefault(ref, ReferenceInfo(self.tool, when))
                self.when(when)
                self.marked.setdefault(ref, "unavailable")

    def documents(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        items = section.get("items")
        found = items if isinstance(items, list) else []
        for index, each in enumerate(found):
            if not isinstance(each, Mapping):
                continue
            path = f"data.documents.items[{index}]"
            ref, when = each.get("source_ref"), each.get("published_at")
            if not isinstance(ref, str):
                continue
            if isinstance(when, str):
                self.references.setdefault(ref, ReferenceInfo(self.tool, when))
                self.when(when)
                self.healthy.add(ref)
            else:
                self.references.setdefault(ref, ReferenceInfo(self.tool, ""))
                self.marked.setdefault(ref, "missing")
                self.gap(path, "missing")
        # The count is the tool's own: the pseudo reference names the tool, not a document
        self.numbers.append(
            Evidenced(
                Decimal(len(found)),
                COUNT,
                self.tool,
                f"tool:{self.tool}",
                "",
            )
        )

    def shortened(self, section: object) -> None:
        if not isinstance(section, Mapping):
            return
        self.gap("shortened", "shortened")
        for name in ("left_out", "limit"):
            value = section.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                self.numbers.append(
                    Evidenced(Decimal(value), COUNT, self.tool, f"tool:{self.tool}", "")
                )


def collect_evidence(payload: Json) -> ToolEvidence:
    """The evidence of one tool result, from its structured fields only."""
    tool = payload.get("tool")
    return _Collector(tool if isinstance(tool, str) else "unknown").run(payload)


def trigger_evidence(trigger: Trigger) -> ToolEvidence:
    """The trigger's own values, under the reference `trigger:<id>`."""
    reference = f"trigger:{trigger.id}"
    when = trigger.detected_at.astimezone(UTC)
    numbers = tuple(
        Evidenced(value, PERCENT, TRIGGER_TOOL, reference, when.isoformat())
        for key, value in trigger.values.items()
        if key.endswith("_pct") and isinstance(value, Decimal)
    )
    return ToolEvidence(
        references={reference: ReferenceInfo(TRIGGER_TOOL, when.isoformat())},
        numbers=numbers,
        dates=frozenset({when.date()}),
        moments=frozenset({when}),
    )
