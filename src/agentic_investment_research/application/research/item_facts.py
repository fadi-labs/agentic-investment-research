"""The deterministic facts and source links of an item (spec 029, research R5).

One function builds them for every end of an item, a block and a budget cap included, so
the reader sees the same kinds of figures whatever happened. The six read-only research
tools are called by code with their default arguments, and the figures, links and gaps are
read from structured fields only. No model is involved and no text of a model or of a
document reaches a fact. It never raises: a failure becomes a gap and a log line.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.research.research_tool_evidence import (
    ResearchToolsPort,
    collect_evidence,
)
from agentic_investment_research.application.research.research_tools import ToolError
from agentic_investment_research.domain.research.item_results import (
    Fact,
    ItemFacts,
    SourceLink,
)
from agentic_investment_research.domain.research.research import (
    Gap,
    InstrumentProfile,
    Trigger,
)

_logger = logging.getLogger(__name__)
_UNEXPECTED: Event = "unexpected_error"
_ISIN = "isin"  # not a setting: the argument that names the instrument
# not a setting: an argument that is left to the tool's own default period
_DEFAULTED = frozenset({"days"})
# not a setting: the kind of source link that each document tool gives
_LINK_KINDS: Mapping[str, Literal["filing", "announcement", "news"]] = {
    "get_recent_filings": "filing",
    "get_announcements": "announcement",
    "get_news": "news",
}


class ItemFactsSource(Protocol):
    """What the workflow needs of the facts function."""

    def facts(self, trigger: Trigger, profile: InstrumentProfile) -> ItemFacts: ...


def _number(value: object) -> Decimal | str | None:
    """A decimal figure, or the label as the tool wrote it."""
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return value
    return number if number.is_finite() else None


def _instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _entries(value: object) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [each for each in value if isinstance(each, Mapping)]


def _fact(
    name: object, value: object, unit: object, as_of: object, source_ref: object
) -> Fact | None:
    shown = _number(value)
    if not isinstance(name, str) or shown is None or not isinstance(source_ref, str):
        return None
    return Fact(
        name,
        shown,
        unit if isinstance(unit, str) else None,
        _instant(as_of),
        source_ref,
    )


def _history_facts(history: object) -> list[Fact | None]:
    if not isinstance(history, Mapping):
        return []
    bars = _entries(history.get("bars"))
    if not bars:
        return []
    last = bars[-1]
    return [
        _fact(
            "close",
            last.get("close"),
            history.get("currency"),
            last.get("as_of"),
            last.get("source_ref"),
        )
    ]


def _indicator_name(each: Mapping[str, Any]) -> object:
    """`rsi(14)` or `macd.signal(12,26,9)`: the indicator, its component and parameters."""
    name = each.get("name")
    if not isinstance(name, str):
        return None
    component = each.get("component")
    if isinstance(component, str) and component:
        name = f"{name}.{component}"
    values = [
        entry["value"]
        for entry in _entries(each.get("parameters"))
        if isinstance(entry.get("value"), str)
    ]
    return f"{name}({','.join(values)})" if values else name


def _indicator_facts(items: object) -> list[Fact | None]:
    return [
        _fact(
            _indicator_name(each),
            each.get("value"),
            None,
            each.get("as_of"),
            each.get("source_ref"),
        )
        for each in _entries(items)
    ]


def _state_facts(structure: object) -> list[Fact | None]:
    state = structure.get("market_state") if isinstance(structure, Mapping) else None
    if not isinstance(state, Mapping):
        return []
    return [
        _fact(
            "market_state",
            state.get("label"),
            None,
            state.get("as_of"),
            state.get("source_ref"),
        )
    ]


def _fundamental_facts(fundamentals: object) -> list[Fact | None]:
    if not isinstance(fundamentals, Mapping):
        return []
    return [
        _fact(
            each.get("concept"),
            each.get("value"),
            each.get("unit"),
            each.get("published_at"),
            each.get("source_ref"),
        )
        for each in _entries(fundamentals.get("figures"))
    ]


def _facts_of(payload: Mapping[str, Any]) -> list[Fact]:
    """The figures of one tool result, from its structured fields."""
    body = payload.get("data")
    if not isinstance(body, Mapping):
        return []
    found = [
        *_history_facts(body.get("price_history")),
        *_indicator_facts(body.get("indicators")),
        *_state_facts(body.get("structure")),
        *_fundamental_facts(body.get("fundamentals")),
    ]
    return [each for each in found if each is not None]


def _links_of(tool: str, payload: Mapping[str, Any]) -> list[SourceLink]:
    kind = _LINK_KINDS.get(tool)
    body = payload.get("data")
    documents = body.get("documents") if isinstance(body, Mapping) else None
    if kind is None or not isinstance(documents, Mapping):
        return []
    return [
        SourceLink(kind, each["source_ref"], _instant(each.get("published_at")))
        for each in _entries(documents.get("items"))
        if isinstance(each.get("source_ref"), str)
    ]


def _trigger_facts(trigger: Trigger) -> list[Fact]:
    reference = f"trigger:{trigger.id}"
    return [
        Fact(key, value, "%", trigger.detected_at, reference)
        for key, value in trigger.values.items()
        if key.endswith("_pct") and isinstance(value, Decimal)
    ]


def _arguments(
    parameters: Mapping[str, Any], trigger: Trigger
) -> dict[str, Any] | None:
    """The default arguments, or None when a tool needs one that code cannot know."""
    properties = parameters.get("properties")
    arguments: dict[str, Any] = {}
    for name in properties if isinstance(properties, Mapping) else ():
        if name == _ISIN:
            arguments[name] = trigger.instrument
        elif name in _DEFAULTED:
            arguments[name] = None
        else:
            return None
    return arguments


class ItemFactsReader:
    """Builds `ItemFacts` from the read-only research tools. It keeps no state."""

    def __init__(self, tools: ResearchToolsPort) -> None:
        self._tools = tools

    def __repr__(self) -> str:
        return "ItemFactsReader()"

    def facts(self, trigger: Trigger, profile: InstrumentProfile) -> ItemFacts:
        facts = _trigger_facts(trigger)
        links: list[SourceLink] = []
        gaps: list[Gap] = []
        for definition in self._tools.definitions():
            arguments = _arguments(definition.parameters, trigger)
            if arguments is None:
                gaps.append(Gap(definition.name, "arguments", "missing"))
                continue
            payload = self._call(definition.name, arguments, gaps)
            if payload is None:
                continue
            facts.extend(_facts_of(payload))
            links.extend(_links_of(definition.name, payload))
            gaps.extend(self._gaps_of(payload))
        return ItemFacts(
            trigger=trigger,
            profile=profile,
            facts=tuple(facts),
            links=tuple(dict.fromkeys(links)),
            gaps=tuple(dict.fromkeys(gaps)),
        )

    def _call(
        self, name: str, arguments: dict[str, Any], gaps: list[Gap]
    ) -> Mapping[str, Any] | None:
        try:
            answer = self._tools.call(name, arguments)
        except Exception as error:  # a failed read is a gap, never an exception
            _logger.error(_UNEXPECTED, exc_info=error.with_traceback(None))
            gaps.append(Gap(name, "tool", "unavailable"))
            return None
        if isinstance(answer, ToolError):
            gaps.append(Gap(name, "tool", "unavailable"))
            return None
        payload: Mapping[str, Any] = answer.payload
        return payload

    @staticmethod
    def _gaps_of(payload: Mapping[str, Any]) -> list[Gap]:
        try:
            return list(collect_evidence(payload).gaps)
        except Exception as error:  # a conflict or a shape that the walker cannot read
            _logger.error(_UNEXPECTED, exc_info=error.with_traceback(None))
            return [Gap(str(payload.get("tool", "unknown")), "evidence", "unavailable")]
