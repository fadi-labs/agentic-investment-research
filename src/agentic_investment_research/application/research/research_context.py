"""What the research tools share: their names, size limits, the narrow read protocols they
use and the small helpers that build values (spec 026).

The tools read stored data only. The protocols below list the read methods of the
existing stores that a tool may call, and nothing else, so no tool can reach a method
that writes (REQ-001, research R5).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Protocol

from agentic_investment_research.application.market.market_data import (
    MarketCalendars,
    MarketDataConfig,
    value_freshness,
)
from agentic_investment_research.application.market.price_history import IndicatorRow
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.research.research_reader import (
    InstrumentIdentity,
    ResearchReader,
)
from agentic_investment_research.application.research_tool_names import ErrorCode
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.evidence.filings import (
    Fundamental,
    FundamentalKey,
)
from agentic_investment_research.domain.market.market_data import Freshness, PricePoint
from agentic_investment_research.domain.market.technicals import canonical_number

type Json = dict[str, Any]


class BarReads(Protocol):
    def bars(
        self, instrument_id: int, source: str, since: date | None
    ) -> tuple[PricePoint, ...]: ...


class IndicatorReads(Protocol):
    def current_indicators(self, *, adjusted: bool) -> tuple[IndicatorRow, ...]: ...


class StructureReads(Protocol):
    def current_structure(
        self, *, adjusted: bool, parameters_key: str
    ) -> tuple[StructureRow, ...]: ...


class FundamentalReads(Protocol):
    def fundamentals(
        self, instrument_id: int, as_of: datetime
    ) -> dict[FundamentalKey, Fundamental]: ...


@dataclass(frozen=True)
class ResearchLimits:
    """`research_tools.*` as values."""

    max_price_bars: int
    max_documents: int
    max_fundamental_periods: int
    max_document_chars: int
    default_period_days: int
    max_period_days: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "ResearchLimits":
        limits = settings.research_tools
        return cls(
            max_price_bars=limits.max_price_bars,
            max_documents=limits.max_documents,
            max_fundamental_periods=limits.max_fundamental_periods,
            max_document_chars=limits.max_document_chars,
            default_period_days=limits.default_period_days,
            max_period_days=limits.max_period_days,
        )


@dataclass(frozen=True)
class ToolContext:
    """What one call reads from. `now` is read once per call."""

    reader: ResearchReader
    bars: BarReads
    indicators: IndicatorReads
    structure: StructureReads
    fundamentals: FundamentalReads
    calendars: MarketCalendars
    config: MarketDataConfig
    limits: ResearchLimits
    now: datetime


class ToolFailure(Exception):
    """A call that cannot be answered, with the tool error it becomes. The message names
    the argument or the condition and never holds a value."""

    def __init__(
        self, code: ErrorCode, message: str, argument: str | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.argument = argument


@dataclass(frozen=True)
class Output:
    """What a tool returns before it is wrapped and checked."""

    data: Json
    notes: list[str] = field(default_factory=list)
    shortened: Json | None = None


def period_days(days: int | None, limits: ResearchLimits) -> int:
    """The period of a call: the default for none, and a tool error above the largest."""
    if days is None:
        return limits.default_period_days
    if days > limits.max_period_days:
        raise ToolFailure(
            "limit_exceeded",
            f"days is above the largest period, research_tools.max_period_days "
            f"({limits.max_period_days})",
            "days",
        )
    return days


def iso(value: datetime | date | None) -> str | None:
    """A date, or a time in UTC, as text."""
    if isinstance(value, datetime):
        value = value.astimezone(UTC)
    return None if value is None else value.isoformat()


def number(value: Decimal | None) -> str | None:
    """A decimal as text in the way the stores write it: no float, no exponent."""
    return canonical_number(value)


def judged(
    ctx: ToolContext, identity: InstrumentIdentity, as_of: date
) -> tuple[str, int]:
    """`current` or `stale`, by the rule of the market data specs, and the age in days."""
    calendar = (
        None
        if identity.exchange is None
        else ctx.config.calendars.get(identity.exchange)
    )
    state = value_freshness(
        ctx.calendars, calendar, as_of, ctx.now, ctx.config.max_age_days
    )
    age = max((ctx.now.date() - as_of).days, 0)
    return ("current" if state is Freshness.FRESH else "stale"), age


@dataclass(frozen=True)
class Unavailable:
    """A result with no value, and the reason that was stored. Never an estimate."""

    reason: str
    needed: int | None = None
    available: int | None = None

    def json(self) -> Json:
        return {
            "reason": self.reason,
            "needed": self.needed,
            "available": self.available,
        }


@dataclass(frozen=True)
class Sourced:
    """Where a value came from and when it is true or became public (REQ-003)."""

    source_ref: str
    freshness: str  # current, stale or missing
    as_of: date | None = None
    published_at: datetime | None = None
    age_days: int | None = None

    def json(self) -> Json:
        return {
            "as_of": iso(self.as_of),
            "published_at": iso(self.published_at),
            "source_ref": self.source_ref,
            "freshness": self.freshness,
            "age_days": self.age_days,
        }


def missing(reason: str) -> Json:
    """A value that was never stored: marked, never left out."""
    return {"freshness": "missing", "unavailable": Unavailable(reason).json()}


def shortened(left_out: int, limit: int, unit: str) -> Json | None:
    """The note of a result that was cut, or none when nothing was left out."""
    if left_out <= 0:
        return None
    return {"left_out": left_out, "limit": limit, "unit": unit}


def parameters_of(
    items: Mapping[str, object] | tuple[tuple[str, object], ...],
) -> list[Json]:
    pairs = items.items() if isinstance(items, Mapping) else items
    return [{"name": name, "value": _text(value)} for name, value in pairs]


def _text(value: object) -> str:
    if isinstance(value, Decimal):
        return canonical_number(value) or "0"
    return str(value)
