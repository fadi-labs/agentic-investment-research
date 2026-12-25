"""Shared fakes and builders of the research agent tests (spec 027).

A rig of slice 5's real `ResearchTools` over in-memory stores, a fake `ResearchToolsPort`
that returns made-up `ToolResult` and `ToolError` objects, a scripted `ModelClient`, and
the payload builders. Every name, number and text is made up.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.market.market_data import MarketDataConfig
from agentic_investment_research.application.market.price_history import IndicatorRow
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ModelCallRequest,
)
from agentic_investment_research.application.models.model_responses import ToolRequest
from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    Fundamental,
    PeriodType,
)
from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    StructureResult,
    SwingPoint,
)
from agentic_investment_research.domain.market.technicals import (
    IndicatorResult,
    Unavailable,
)
from agentic_investment_research.domain.model_calls import ModelOutcome, SafetyOutcome
from tests.support.market_data_harness import NOW
from tests.support.research_fakes import (
    DAY,
    ISIN,
    Rig,
    bar,
    build_rig,
    evidence_item,
    identity,
    shipped_settings,
)

LAST_SESSION = date(2026, 12, 10)  # the newest closed session at NOW
SERIES = {
    "provider": "eodhd",
    "adjustment": "split",
    "first": "2026-06-01",
    "last": "2026-12-10",
    "retrieved_at": "2026-12-10T22:00:00+00:00",
    "split_list_id": 7,
}
SMA_20 = Decimal("101.43219876543")
RSI_14 = Decimal("57.123456789012")
ZONE_BOTTOM = Decimal("98.7654321")
ZONE_TOP = Decimal("99.9876543")
SERIES_KEY = hashlib.sha256(b"a").hexdigest()


def weekdays(last: date, count: int) -> list[date]:
    days: list[date] = []
    day = last
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= DAY
    return sorted(days)


def populated_rig(
    settings: Settings | None = None,
    *,
    narrowing: Narrowing | None = None,
    technicals: bool = True,
    documents: tuple[str, ...] = ("filing", "announcement", "news"),
) -> Rig:
    """The real tools over in-memory stores holding prices, indicators, structure,
    documents and fundamentals of one made-up instrument."""
    settings = settings or shipped_settings()
    rig = build_rig(settings, identity(), narrowing=narrowing)
    for index, day in enumerate(weekdays(LAST_SESSION, 40)):
        close = str(Decimal("90") + Decimal(index) / Decimal(10))
        rig.prices.add_bars([bar(day, close, source="eodhd")])
    if technicals:
        add_technicals(rig, settings)
    for kind in documents:
        for index in range(2):
            rig.reader.add(
                evidence_item(
                    kind,  # type: ignore[arg-type]
                    key=f"{kind}-{index}",
                    title=f"Synthetic {kind} {index}",
                    text=f"Plain text {index} of the {kind}.",
                    published_at=NOW - DAY * (index + 1),
                )
            )
    rig.filings.add_fundamentals(
        [
            Fundamental(
                instrument_id=1,
                source="sec_edgar",
                concept=Concept.REVENUE,
                value=Decimal("1234567.5"),
                unit="USD",
                source_tag="Revenues",
                period_start=date(2025, 1, 1),
                period_end=date(2025, 12, 31),
                period_type=PeriodType.ANNUAL,
                fiscal_year=2025,
                fiscal_period="FY",
                provider_item_id="0000000001-26-000001",
                published_at=NOW - 60 * DAY,
                published_reason=None,
                retrieved_at=NOW - 59 * DAY,
            )
        ]
    )
    return rig


def add_technicals(rig: Rig, settings: Settings) -> None:
    results = [
        IndicatorResult("sma", (("period", 20),), value=SMA_20),
        IndicatorResult("rsi", (("period", 14),), value=RSI_14),
        IndicatorResult(
            "sma",
            (("period", 200),),
            reason=Unavailable.INSUFFICIENT_HISTORY,
            needed=200,
            available=140,
        ),
    ]
    rig.history.add_indicator_values(
        [
            IndicatorRow(
                instrument_id=1,
                as_of=LAST_SESSION,
                result=result,
                source_series=SERIES,
                series_key=SERIES_KEY,
                computed_at=NOW,
            )
            for result in results
        ]
    )
    low = SwingPoint(
        "low", date(2026, 11, 2), ZONE_BOTTOM, date(2026, 11, 9), "equal_low"
    )
    high = SwingPoint(
        "high", date(2026, 11, 20), ZONE_TOP, date(2026, 11, 27), "higher_high"
    )
    zone = PriceZone(
        ZONE_BOTTOM, ZONE_TOP, (low, high), "support", high.confirmed, "strong"
    )
    parameters = MarketDataConfig.from_settings(settings).structure
    every = (
        StructureResult("swings", (low, high)),
        StructureResult(
            "market_state",
            MarketState("uptrend", high.confirmed, (low.session, high.session)),
        ),
        StructureResult("zones", (zone,)),
    )
    rig.structure.add_structure_results(
        [
            StructureRow(
                instrument_id=1,
                as_of=LAST_SESSION,
                result=result,
                parameters=parameters,
                source_series=SERIES,
                series_key=SERIES_KEY,
                computed_at=NOW,
            )
            for result in every
        ]
    )


def tool_payload(rig: Rig, name: str, **arguments: Any) -> dict[str, Any]:
    """The payload of one real tool call over the rig."""
    args: dict[str, Any] = {"isin": ISIN, **arguments}
    if name not in ("get_technicals", "get_fundamentals_summary"):
        args.setdefault("days", None)
    result = rig.tools.call(name, args)
    assert isinstance(result, ToolResult), result
    payload: dict[str, Any] = result.payload
    return payload


@dataclass
class FakeTools:
    """A `ResearchToolsPort` that answers from a script and keeps what it was asked."""

    answers: dict[str, ToolResult | ToolError] = field(default_factory=dict)
    narrowing: Narrowing = field(default_factory=Narrowing)
    calls: list[tuple[object, object]] = field(default_factory=list)
    on_call: Callable[[], None] | None = None
    names: tuple[str, ...] = (
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_recent_filings",
        "get_announcements",
        "get_news",
    )

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(
            ToolDefinition(
                name,
                f"Made-up tool {name}.",
                {
                    "type": "object",
                    "properties": {"isin": {"type": "string"}},
                    "required": ["isin"],
                    "additionalProperties": False,
                },
            )
            for name in self.names
        )

    def call(self, name: object, arguments: object) -> ToolResult | ToolError:
        self.calls.append((name, arguments))
        if self.on_call is not None:
            self.on_call()
        if isinstance(name, str) and name in self.answers:
            return self.answers[name]
        return ToolError(
            "unknown_tool", "No tool has this name. Use one of the listed tools."
        )


@dataclass
class ScriptedClient:
    """A `ModelClient` that answers each call with the next scripted result and keeps
    every request it received."""

    script: list[CallResult]
    requests: list[ModelCallRequest] = field(default_factory=list)
    contexts: list[CallContext] = field(default_factory=list)
    on_call: Callable[[], None] | None = None

    async def call(self, context: CallContext, request: ModelCallRequest) -> CallResult:
        self.requests.append(request)
        self.contexts.append(context)
        if self.on_call is not None:
            self.on_call()
        if len(self.script) > 1:
            return self.script.pop(0)
        return self.script[0]


def text_result(text: str, **changes: Any) -> CallResult:
    return CallResult(ModelOutcome.COMPLETED, text=text, **changes)


def tools_result(
    *requests: tuple[str, str, str], text: str | None = None
) -> CallResult:
    """A completed answer that asks for tools: `(call_id, name, argument text)`."""
    return CallResult(
        ModelOutcome.COMPLETED,
        text=text,
        tool_calls=tuple(name for _, name, _ in requests),
        requests=tuple(ToolRequest(*each) for each in requests),
    )


def ended(outcome: ModelOutcome, **changes: Any) -> CallResult:
    return CallResult(outcome, **changes)


def blocked(*categories: str) -> CallResult:
    return CallResult(
        ModelOutcome.BLOCKED_INPUT,
        safety_outcome=SafetyOutcome.BLOCKED_INPUT,
        categories=tuple(categories),
    )
