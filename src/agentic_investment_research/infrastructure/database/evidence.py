"""Filings on PostgreSQL: evidence items, fundamentals, the company directory and the
matches (spec 024, data-model.md).

Nothing here logs or traces, and no error text is read. Evidence and fundamentals only
gain rows, and a row that is stored already is not stored again: the unique key and
`on conflict do nothing` make a rerun, and two runs at once, safe.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Connection, case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from agentic_investment_research.application.evidence.evidence_status import (
    ItemSummary,
    StoredAttempt,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.evidence.feeds import FeedAttempt
from agentic_investment_research.application.evidence.filings import (
    CompanyDirectory,
    DirectoryEntry,
    Section,
    SectionAttempt,
)
from agentic_investment_research.domain.evidence.filings import (
    CompanyMatch,
    Concept,
    EvidenceItem,
    FilingsReason,
    Fundamental,
    FundamentalKey,
    FundamentalValue,
    MatchBasis,
    PeriodType,
    fundamental_value,
    fundamentals_as_of,
)
from agentic_investment_research.domain.market.market_data import FetchState
from agentic_investment_research.infrastructure.database.market_data import Connected
from agentic_investment_research.infrastructure.database.tables import (
    company_directory,
    company_matches,
    evidence_items,
    fetch_attempts,
    fundamental_gaps,
    fundamentals,
)

_FILING = "filing"  # not a setting: the kind of evidence this store holds here
_FEED_KINDS = ("announcement", "news")  # not a setting: the kinds of the feed store
# The stored kind of evidence of each kind that `status` shows
_EVIDENCE_KINDS = {
    _FILING: EvidenceKind.FILINGS,
    "announcement": EvidenceKind.ANNOUNCEMENTS,
    "news": EvidenceKind.NEWS,
}


def _utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC)


def subject_of(attempt: SectionAttempt) -> str:
    """The `fetch_attempts` subject of a section, or of the company list."""
    if attempt.instrument_id is None:
        return f"{attempt.source}:company_list"
    return f"filings:{attempt.instrument_id}:{attempt.section.value}"


class PostgresFilingsStore(Connected):
    """A `FilingsStore`. Each call has its own connection and transaction."""

    # Directory and matches

    def directory(self, source: str) -> CompanyDirectory | None:
        query = select(company_directory).where(company_directory.c.source == source)
        with self._connect() as connection:
            rows = connection.execute(
                query.order_by(
                    company_directory.c.ticker, company_directory.c.company_id
                )
            ).all()
        if not rows:
            return None
        return CompanyDirectory(
            tuple(DirectoryEntry(r.ticker, r.company_id, r.company_name) for r in rows),
            fetched_at=_aware(rows[0].fetched_at),
        )

    def replace_directory(
        self, source: str, entries: Sequence[DirectoryEntry], fetched_at: datetime
    ) -> None:
        values = [
            {
                "source": source,
                "ticker": entry.ticker,
                "company_id": entry.company_id,
                "company_name": entry.company_name,
                "fetched_at": fetched_at,
            }
            for entry in entries
        ]
        with self._connect() as connection, connection.begin():
            connection.execute(
                delete(company_directory).where(company_directory.c.source == source)
            )
            if values:
                connection.execute(
                    insert(company_directory).values(values).on_conflict_do_nothing()
                )

    def match(self, instrument_id: int, source: str) -> CompanyMatch | None:
        query = select(company_matches).where(
            company_matches.c.instrument_id == instrument_id,
            company_matches.c.source == source,
        )
        with self._connect() as connection:
            row = connection.execute(query).first()
        if row is None:
            return None
        return CompanyMatch(
            instrument_id=row.instrument_id,
            source=row.source,
            company_id=row.company_id,
            company_name=row.company_name,
            basis=MatchBasis(row.basis),
            matched_at=_aware(row.matched_at),
            ticker=row.ticker,
        )

    def save_match(self, match: CompanyMatch) -> None:
        if match.company_id is None:
            raise ValueError("only a found match is stored")
        values = {
            "instrument_id": match.instrument_id,
            "source": match.source,
            "company_id": match.company_id,
            "company_name": match.company_name,
            "basis": None if match.basis is None else match.basis.value,
            "matched_at": match.matched_at,
            "ticker": match.ticker,
        }
        statement = insert(company_matches).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["instrument_id", "source"],
            set_={
                name: getattr(statement.excluded, name)
                for name in (
                    "company_id",
                    "company_name",
                    "basis",
                    "matched_at",
                    "ticker",
                )
            },
        )
        with self._connect() as connection, connection.begin():
            connection.execute(statement)

    # Evidence

    def filing_times(
        self, instrument_id: int, source: str
    ) -> Mapping[str, datetime | None]:
        query = select(
            evidence_items.c.provider_item_id, evidence_items.c.published_at
        ).where(
            evidence_items.c.instrument_id == instrument_id,
            evidence_items.c.source == source,
            evidence_items.c.kind == _FILING,
        )
        with self._connect() as connection:
            return {
                row.provider_item_id: _utc(row.published_at)
                for row in connection.execute(query)
            }

    def filing_ids(self, instrument_id: int, source: str) -> frozenset[str]:
        return frozenset(self.filing_times(instrument_id, source))

    def add_filing(self, item: EvidenceItem) -> bool:
        statement = (
            insert(evidence_items)
            .values(
                kind=item.kind,
                instrument_id=item.instrument_id,
                source=item.source,
                provider_item_id=item.provider_item_id,
                url=item.url,
                title=item.title,
                published_at=item.published_at,
                published_reason=_value(item.published_reason),
                retrieved_at=item.retrieved_at,
                content_hash=item.content_hash,
                filing_type=item.filing_type,
                text=item.text,
                text_reason=_value(item.text_reason),
                truncated=item.truncated,
                original_size=item.original_size,
            )
            .on_conflict_do_nothing()
            .returning(evidence_items.c.id)
        )
        with self._connect() as connection, connection.begin():
            return connection.execute(statement).first() is not None

    # Fundamentals

    def add_fundamentals(self, rows: Sequence[Fundamental]) -> int:
        added = 0
        with self._connect() as connection, connection.begin():
            for row in rows:
                statement = (
                    insert(fundamentals)
                    .values(
                        instrument_id=row.instrument_id,
                        source=row.source,
                        concept=row.concept.value,
                        value=row.value,
                        unit=row.unit,
                        source_tag=row.source_tag,
                        period_start=row.period_start,
                        period_end=row.period_end,
                        period_type=row.period_type.value,
                        fiscal_year=row.fiscal_year,
                        fiscal_period=row.fiscal_period,
                        provider_item_id=row.provider_item_id,
                        published_at=row.published_at,
                        published_reason=_value(row.published_reason),
                        retrieved_at=row.retrieved_at,
                    )
                    .on_conflict_do_nothing()
                    .returning(fundamentals.c.id)
                )
                if connection.execute(statement).first() is not None:
                    added += 1
        return added

    def fundamentals(
        self, instrument_id: int, as_of: datetime
    ) -> dict[FundamentalKey, Fundamental]:
        query = select(fundamentals).where(
            fundamentals.c.instrument_id == instrument_id,
            fundamentals.c.published_at.is_not(None),
            fundamentals.c.published_at <= as_of,
        )
        with self._connect() as connection:
            rows = [_fundamental(row) for row in connection.execute(query)]
        return fundamentals_as_of(rows, as_of)

    def save_unavailable(
        self,
        instrument_id: int,
        source: str,
        reasons: Mapping[Concept, FilingsReason],
        recorded_at: datetime,
    ) -> None:
        values = [
            {
                "instrument_id": instrument_id,
                "source": source,
                "concept": concept.value,
                "reason": reason.value,
                "recorded_at": recorded_at,
            }
            for concept, reason in reasons.items()
        ]
        with self._connect() as connection, connection.begin():
            connection.execute(
                delete(fundamental_gaps).where(
                    fundamental_gaps.c.instrument_id == instrument_id,
                    fundamental_gaps.c.source == source,
                )
            )
            if values:
                connection.execute(insert(fundamental_gaps).values(values))

    def fundamental(
        self,
        instrument_id: int,
        concept: Concept,
        period_type: PeriodType,
        period_end: date,
        as_of: datetime,
    ) -> FundamentalValue:
        rows_query = select(fundamentals).where(
            fundamentals.c.instrument_id == instrument_id,
            fundamentals.c.concept == concept.value,
        )
        gap_query = (
            select(fundamental_gaps.c.reason)
            .where(
                fundamental_gaps.c.instrument_id == instrument_id,
                fundamental_gaps.c.concept == concept.value,
            )
            .order_by(fundamental_gaps.c.recorded_at.desc())
            .limit(1)
        )
        with self._connect() as connection:
            rows = [_fundamental(row) for row in connection.execute(rows_query)]
            gap = connection.execute(gap_query).scalar()
        return fundamental_value(
            rows,
            None if gap is None else FilingsReason(gap),
            concept,
            period_type,
            period_end,
            as_of,
        )

    # Attempts

    def last_success(self, source: str, section: Section) -> Mapping[int, datetime]:
        with self._connect() as connection:
            return _last_success(connection, "filings", source, f":{section.value}")

    def save_attempt(self, attempt: SectionAttempt) -> None:
        with self._connect() as connection, connection.begin():
            _save_attempt(
                connection,
                subject_of(attempt),
                attempt.source,
                attempt.attempted_at,
                attempt.state,
                attempt.reason,
                attempt.retrieved_at,
            )


class PostgresFeedStore(Connected):
    """A `FeedStore` for announcements and news (spec 025). Items go into the table of
    filings, which refuses a change or a delete, and a stored item is not stored again."""

    def add_item(self, item: EvidenceItem) -> bool:
        statement = (
            insert(evidence_items)
            .values(
                kind=item.kind,
                instrument_id=item.instrument_id,
                source=item.source,
                provider_item_id=item.provider_item_id,
                url=item.url,
                title=item.title,
                published_at=item.published_at,
                published_reason=_value(item.published_reason),
                retrieved_at=item.retrieved_at,
                content_hash=item.content_hash,
                filing_type=item.filing_type,
                language=_value(item.language),
                text=item.text,
                text_reason=_value(item.text_reason),
                truncated=item.truncated,
                original_size=item.original_size,
            )
            .on_conflict_do_nothing()
            .returning(evidence_items.c.id)
        )
        with self._connect() as connection, connection.begin():
            return connection.execute(statement).first() is not None

    def item_hashes(self, instrument_id: int, source: str) -> Mapping[str, str]:
        query = select(
            evidence_items.c.provider_item_id, evidence_items.c.content_hash
        ).where(
            evidence_items.c.instrument_id == instrument_id,
            evidence_items.c.source == source,
            evidence_items.c.kind.in_(_FEED_KINDS),
        )
        with self._connect() as connection:
            return {
                row.provider_item_id: row.content_hash
                for row in connection.execute(query)
            }

    def last_success(self, kind: str, source: str) -> Mapping[int, datetime]:
        with self._connect() as connection:
            return _last_success(connection, kind, source, "")

    def save_attempt(self, attempt: FeedAttempt) -> None:
        with self._connect() as connection, connection.begin():
            _save_attempt(
                connection,
                attempt.subject,
                attempt.source,
                attempt.attempted_at,
                attempt.state,
                attempt.reason,
                attempt.retrieved_at,
            )


class PostgresEvidenceStatusReader(Connected):
    """An `EvidenceStatusReader` (spec 038): one query for each of its two reads."""

    def attempts(self) -> tuple[StoredAttempt, ...]:
        query = select(fetch_attempts).where(
            or_(
                *(
                    fetch_attempts.c.subject.like(f"{kind.value}:%")
                    for kind in EvidenceKind
                )
            )
        )
        with self._connect() as connection:
            return tuple(
                StoredAttempt(
                    subject=row.subject,
                    source=row.source,
                    attempted_at=_aware(row.attempted_at),
                    state=FetchState(row.state),
                    reason=row.reason,
                    retrieved_at=_utc(row.retrieved_at),
                )
                for row in connection.execute(query)
            )

    def item_summaries(self) -> dict[tuple[int, EvidenceKind], ItemSummary]:
        published = evidence_items.c.published_at
        query = (
            select(
                evidence_items.c.instrument_id,
                evidence_items.c.kind,
                func.count().label("items"),
                func.min(published).label("oldest"),
                func.max(published).label("newest"),
            )
            .where(
                evidence_items.c.instrument_id.is_not(None),
                evidence_items.c.kind.in_(_EVIDENCE_KINDS),
            )
            .group_by(evidence_items.c.instrument_id, evidence_items.c.kind)
        )
        with self._connect() as connection:
            return {
                (row.instrument_id, _EVIDENCE_KINDS[row.kind]): ItemSummary(
                    row.items, _day(row.oldest), _day(row.newest)
                )
                for row in connection.execute(query)
            }


def _last_success(
    connection: Connection, kind: str, source: str, suffix: str
) -> dict[int, datetime]:
    """The `retrieved_at` of the attempts `<kind>:<instrument id><suffix>` of the
    source. Other subjects, such as the feed of a provider, are left out."""
    query = select(fetch_attempts.c.subject, fetch_attempts.c.retrieved_at).where(
        fetch_attempts.c.source == source,
        fetch_attempts.c.subject.like(f"{kind}:%{suffix}"),
        fetch_attempts.c.retrieved_at.is_not(None),
    )
    found: dict[int, datetime] = {}
    for row in connection.execute(query):
        number = row.subject.removeprefix(f"{kind}:").removesuffix(suffix)
        if number.isdigit():
            found[int(number)] = _aware(row.retrieved_at)
    return found


def _save_attempt(
    connection: Connection,
    subject: str,
    source: str,
    attempted_at: datetime,
    state: FetchState,
    reason: Any,
    retrieved_at: datetime | None,
) -> None:
    """The latest attempt of a subject and source, replacing the earlier one."""
    values = {
        "subject": subject,
        "source": source,
        "attempted_at": attempted_at,
        "state": state.value,
        "reason": _value(reason),
        "retrieved_at": retrieved_at,
    }
    statement = insert(fetch_attempts).values(**values)
    excluded = statement.excluded
    answered = excluded.state.in_(
        [FetchState.FETCHED.value, FetchState.UNCHANGED.value]
    )
    statement = statement.on_conflict_do_update(
        index_elements=["subject", "source"],
        set_={
            "attempted_at": excluded.attempted_at,
            "state": excluded.state,
            "reason": excluded.reason,
            # A failure or a skip keeps the time of the last answer
            "retrieved_at": case(
                (answered, excluded.retrieved_at),
                else_=fetch_attempts.c.retrieved_at,
            ),
        },
    )
    connection.execute(statement)


def _aware(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _day(value: datetime | None) -> date | None:
    """The UTC day of a stored time."""
    return None if value is None else _aware(value).date()


def _value(reason: Any) -> str | None:
    return None if reason is None else str(reason.value)


def _fundamental(row: Any) -> Fundamental:
    return Fundamental(
        instrument_id=row.instrument_id,
        source=row.source,
        concept=Concept(row.concept),
        value=row.value,
        unit=row.unit,
        source_tag=row.source_tag,
        period_start=row.period_start,
        period_end=row.period_end,
        period_type=PeriodType(row.period_type),
        fiscal_year=row.fiscal_year,
        fiscal_period=row.fiscal_period,
        provider_item_id=row.provider_item_id,
        published_at=_utc(row.published_at),
        published_reason=(
            None
            if row.published_reason is None
            else FilingsReason(row.published_reason)
        ),
        retrieved_at=_aware(row.retrieved_at),
    )
