"""The read-only port of the research tools over stored evidence and instruments
(spec 026, data-model.md, research R5).

It has no method that writes. The tools read prices, indicators, structure and
fundamentals through the existing stores, but only through the narrow read protocols of
`research_tools`; evidence, identity and coverage come through this port. Nothing here
sends a request or computes a value.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from agentic_investment_research.domain.evidence.filings import (
    Concept,
    EvidenceItem,
    FilingsReason,
)
from agentic_investment_research.domain.market.market_data import FetchState

EvidenceKind = Literal["filing", "announcement", "news"]
EVIDENCE_KINDS: tuple[EvidenceKind, ...] = ("filing", "announcement", "news")


@dataclass(frozen=True)
class InstrumentIdentity:
    """The stored identity of an instrument: only fields that brd/09 allows, and the
    id that the stores are read by. A field that is not stored is `None`."""

    instrument_id: int
    isin: str
    name: str | None
    ticker: str | None
    exchange: str | None
    instrument_type: str | None
    sector: str | None
    country: str | None
    currency: str
    updated_at: datetime
    # The calendar and source of the market are looked up by the exchange code


@dataclass(frozen=True)
class StoredEvidence:
    """One stored evidence item and its id, which is its source reference."""

    id: int
    item: EvidenceItem


@dataclass(frozen=True)
class EvidencePage:
    """The newest items of a period, and how many the period holds in all."""

    items: tuple[StoredEvidence, ...]
    total: int


@dataclass(frozen=True)
class CoverageNote:
    """The latest stored attempt of a kind: its state and reason as stored. With no
    attempt, `state` is `None` ("never fetched"). No new reason is made up here."""

    state: FetchState | None
    reason: str | None
    attempted_at: datetime | None
    subject: str | None


@dataclass(frozen=True)
class FundamentalGap:
    """Why the last fetch found no figure of a concept, as stored."""

    reason: FilingsReason
    recorded_at: datetime


class ResearchReader(Protocol):
    def instrument(self, isin: str) -> InstrumentIdentity | None:
        """The instrument with this ISIN: a listed one before a past one, then the
        oldest. `None` when the app does not know it."""
        ...

    def evidence(
        self,
        instrument_id: int,
        kind: EvidenceKind,
        since: datetime,
        limit: int,
    ) -> EvidencePage:
        """The items of the kind published at or after `since`, newest first, then the
        items without a publication time, at most `limit`. Equal times keep the order of
        their ids. `total` counts every item of the window, cut or not."""
        ...

    def coverage(self, instrument_id: int, kind: EvidenceKind) -> CoverageNote:
        """The latest stored attempt for the kind of the instrument."""
        ...

    def fundamental_gaps(self, instrument_id: int) -> Mapping[Concept, FundamentalGap]:
        """Why the last fetch found no figure, per concept."""
        ...
