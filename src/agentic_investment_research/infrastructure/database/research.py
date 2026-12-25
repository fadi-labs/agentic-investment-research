"""The research reader on PostgreSQL (spec 026, research R5).

Every connection is read only: PostgreSQL itself refuses an insert, an update or a
delete on it. Nothing here logs, traces or reads an error text.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, func, select

from agentic_investment_research.application.evidence.feeds import (
    announcement_region_of,
)
from agentic_investment_research.application.research.research_reader import (
    CoverageNote,
    EvidenceKind,
    EvidencePage,
    FundamentalGap,
    InstrumentIdentity,
    StoredEvidence,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    EvidenceItem,
    FeedReason,
    FilingsReason,
    Language,
)
from agentic_investment_research.domain.market.market_data import FetchState
from agentic_investment_research.infrastructure.database.market_data import Connected
from agentic_investment_research.infrastructure.database.tables import (
    evidence_items,
    fetch_attempts,
    fundamental_gaps,
    instruments,
)

_FILING = "filing"  # not a setting: the kind of evidence of a filing


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


class PostgresResearchReader(Connected):
    """A `ResearchReader`. Each call has its own read-only connection."""

    def __init__(
        self, settings: DatabaseSettings, announcements: Mapping[str, str]
    ) -> None:
        super().__init__(settings)
        self._announcements = dict(announcements)  # region to provider name

    def read_only_connection(self) -> Connection:
        """A connection on which PostgreSQL refuses every write."""
        return self._connect().execution_options(postgresql_readonly=True)

    def instrument(self, isin: str) -> InstrumentIdentity | None:
        return next(iter(self.listings(isin)), None)

    def listings(self, isin: str) -> tuple[InstrumentIdentity, ...]:
        """Every listing of the ISIN (spec 036): a listed one (it has an exchange)
        first, then the oldest."""
        query = (
            select(instruments)
            .where(instruments.c.isin == isin)
            .order_by(instruments.c.mic.is_(None), instruments.c.id)
        )
        with self.read_only_connection() as connection:
            rows = connection.execute(query).all()
        return tuple(
            InstrumentIdentity(
                instrument_id=row.id,
                isin=row.isin,
                name=row.name,
                ticker=row.ticker,
                exchange=row.mic,
                instrument_type=row.type,
                sector=row.sector,
                country=row.country,
                currency=row.currency,
                updated_at=_utc(row.updated_at),
            )
            for row in rows
        )

    def evidence(
        self,
        instrument_id: int,
        kind: EvidenceKind,
        since: datetime,
        limit: int,
    ) -> EvidencePage:
        window = (
            evidence_items.c.instrument_id == instrument_id,
            evidence_items.c.kind == kind,
            # An item with no publication time is in every window
            (evidence_items.c.published_at.is_(None))
            | (evidence_items.c.published_at >= since),
        )
        query = (
            select(evidence_items)
            .where(*window)
            .order_by(
                evidence_items.c.published_at.desc().nulls_last(), evidence_items.c.id
            )
            .limit(limit)
        )
        with self.read_only_connection() as connection:
            rows = connection.execute(query).all()
            total = connection.execute(
                select(func.count()).select_from(evidence_items).where(*window)
            ).scalar_one()
        return EvidencePage(tuple(_stored(row) for row in rows), int(total))

    def coverage(self, instrument_id: int, kind: EvidenceKind) -> CoverageNote:
        with self.read_only_connection() as connection:
            subject = self._subject(connection, instrument_id, kind)
            if subject is None:
                return CoverageNote(
                    FetchState.NOT_FETCHED,
                    FeedReason.NO_ANNOUNCEMENTS_SOURCE.value,
                    None,
                    None,
                )
            row = connection.execute(
                select(fetch_attempts)
                .where(fetch_attempts.c.subject == subject)
                .order_by(fetch_attempts.c.attempted_at.desc(), fetch_attempts.c.source)
                .limit(1)
            ).first()
        if row is None:
            return CoverageNote(None, None, None, subject)
        return CoverageNote(
            FetchState(row.state), row.reason, _utc(row.attempted_at), subject
        )

    def _subject(
        self, connection: Connection, instrument_id: int, kind: EvidenceKind
    ) -> str | None:
        """The `fetch_attempts` subject of the kind, or `None` when an announcements
        provider does not serve the market of the instrument."""
        if kind == "filing":
            return f"filings:{instrument_id}:filings"
        if kind == "news":
            return f"news:{instrument_id}"
        mic = connection.execute(
            select(instruments.c.mic).where(instruments.c.id == instrument_id)
        ).scalar()
        region = None if mic is None else announcement_region_of(mic)
        provider = None if region is None else self._announcements.get(region)
        return None if provider is None else f"announcements:{provider}:feed"

    def fundamental_gaps(self, instrument_id: int) -> Mapping[Concept, FundamentalGap]:
        query = (
            select(fundamental_gaps)
            .where(fundamental_gaps.c.instrument_id == instrument_id)
            .order_by(fundamental_gaps.c.recorded_at, fundamental_gaps.c.source)
        )
        with self.read_only_connection() as connection:
            rows = connection.execute(query).all()
        # The newest record of a concept wins
        return {
            Concept(row.concept): FundamentalGap(
                FilingsReason(row.reason), _utc(row.recorded_at)
            )
            for row in rows
        }


def _stored(r: Any) -> StoredEvidence:
    """One row of `evidence_items`."""
    item = EvidenceItem(
        kind=r.kind,
        instrument_id=r.instrument_id,
        source=r.source,
        provider_item_id=r.provider_item_id,
        url=r.url,
        title=r.title,
        published_at=None if r.published_at is None else _utc(r.published_at),
        published_reason=_published_reason(r.kind, r.published_reason),
        retrieved_at=_utc(r.retrieved_at),
        content_hash=r.content_hash,
        text=r.text,
        text_reason=None if r.text_reason is None else FilingsReason(r.text_reason),
        truncated=r.truncated,
        original_size=r.original_size,
        filing_type=r.filing_type,
        language=None if r.language is None else Language(r.language),
    )
    return StoredEvidence(r.id, item)


def _published_reason(
    kind: str, value: str | None
) -> FilingsReason | FeedReason | None:
    if value is None:
        return None
    return FilingsReason(value) if kind == _FILING else FeedReason(value)
