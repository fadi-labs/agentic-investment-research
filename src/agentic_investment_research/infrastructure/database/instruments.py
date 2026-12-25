"""The instruments on PostgreSQL: the sources to read and the difference to write.

Nothing here logs or traces, and no error text is read. The ledger tables are only
read; the four instrument tables are the only ones written, in one transaction.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update

from agentic_investment_research.application.portfolio.instruments import (
    RunMarker,
    WriteResult,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    INSTRUMENT_FIELDS,
    NEEDS_INSTRUMENT,
)
from agentic_investment_research.domain.portfolio.instruments import (
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    ReferenceFields,
    Resolution,
    SleeveProblem,
    Source,
    SourceRef,
    TransactionRef,
    TransactionSource,
    Unresolved,
)
from agentic_investment_research.infrastructure.database.connection import connect
from agentic_investment_research.infrastructure.database.tables import (
    accounts,
    benchmarks,
    import_files,
    instrument_links,
    instrument_resolution,
    instruments,
    portfolio_snapshots,
    snapshot_holdings,
    transactions,
)

_MARKER_ID = 1  # not a setting: the one row of the run marker

type _LinkKey = tuple[str, int, int]


class PostgresInstrumentStore:
    """An `InstrumentStore`. Each read has its own connection; a write has one
    transaction, which commits only when everything in it was written."""

    def __init__(self, settings: DatabaseSettings) -> None:
        self._settings = settings

    def _connect(self) -> Connection:
        settings = self._settings
        return connect(settings, settings.name, settings.connect_timeout_seconds)

    # Reads

    def holding_sources(self) -> tuple[HoldingSource, ...]:
        with self._connect() as connection:
            return _holding_sources(connection)

    def transaction_sources(self) -> tuple[TransactionSource, ...]:
        needs = [t.value for t in NEEDS_INSTRUMENT]
        columns = transactions.c
        carries = [columns[name].is_not(None) for name in INSTRUMENT_FIELDS]
        query = (
            select(transactions, accounts.c.broker)
            .join(accounts, accounts.c.id == columns.account_id)
            .where(columns.type.in_(needs) | _any(carries))
            .order_by(columns.id)
        )
        with self._connect() as connection:
            return tuple(
                TransactionSource(
                    ref=TransactionRef(transaction_id=row.id),
                    broker=row.broker,
                    account_id=row.account_id,
                    type=row.type,
                    name=row.name,
                    isin=row.isin,
                    ticker=row.ticker,
                    price_currency=row.price_currency,
                )
                for row in connection.execute(query)
            )

    def instruments(self) -> tuple[Instrument, ...]:
        with self._connect() as connection:
            return _stored_instruments(connection)

    def links(self) -> tuple[Link, ...]:
        with self._connect() as connection:
            by_id = _identities(connection)
            return tuple(
                _link(row, by_id) for row in connection.execute(_links_query())
            )

    def benchmarks(self) -> dict[str, Identity]:
        with self._connect() as connection:
            by_id = _identities(connection)
            return {
                row.market: by_id[row.instrument_id]
                for row in connection.execute(select(benchmarks))
            }

    def run_marker(self) -> RunMarker | None:
        with self._connect() as connection:
            return _stored_marker(connection)

    def latest_import_file_id(self) -> int | None:
        with self._connect() as connection:
            found = connection.execute(select(func.max(import_files.c.id))).scalar()
            return None if found is None else int(found)

    # Write

    def write(self, resolution: Resolution, marker: RunMarker) -> WriteResult:
        with self._connect() as connection, connection.begin():
            return _Write(connection, resolution, marker).run()


def _any(conditions: list[Any]) -> Any:
    wanted = conditions[0]
    for condition in conditions[1:]:
        wanted = wanted | condition
    return wanted


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _holding_sources(connection: Connection) -> tuple[HoldingSource, ...]:
    # The current snapshot of an account is the one with the latest date, and on the
    # same date the last imported, as in the ledger
    ranked = (
        select(
            portfolio_snapshots.c.id,
            func.row_number()
            .over(
                partition_by=portfolio_snapshots.c.account_id,
                order_by=[
                    portfolio_snapshots.c.as_of.desc(),
                    portfolio_snapshots.c.imported_at.desc(),
                    portfolio_snapshots.c.id.desc(),
                ],
            )
            .label("rank"),
        )
    ).subquery()
    query = (
        select(
            snapshot_holdings,
            portfolio_snapshots.c.account_id,
            accounts.c.broker,
            (ranked.c.rank == 1).label("is_current"),
        )
        .join(
            portfolio_snapshots,
            portfolio_snapshots.c.id == snapshot_holdings.c.snapshot_id,
        )
        .join(accounts, accounts.c.id == portfolio_snapshots.c.account_id)
        .join(ranked, ranked.c.id == snapshot_holdings.c.snapshot_id)
        .order_by(snapshot_holdings.c.snapshot_id, snapshot_holdings.c.row_number)
    )
    return tuple(
        HoldingSource(
            ref=HoldingRef(snapshot_id=row.snapshot_id, row_number=row.row_number),
            broker=row.broker,
            account_id=row.account_id,
            name=row.name,
            isin=row.isin,
            ticker=row.ticker,
            market_text=row.exchange,
            currency=row.currency,
            is_current=row.is_current,
        )
        for row in connection.execute(query)
    )


def _identity(row: Row[Any]) -> Identity:
    return Identity(isin=row.isin, mic=row.mic, currency=row.currency)


def _instrument(row: Row[Any]) -> Instrument:
    return Instrument(
        id=row.id,
        identity=_identity(row),
        name=row.name,
        ticker=row.ticker,
        reference=ReferenceFields(
            type=row.type,
            etf_kind=row.etf_kind,
            sector=row.sector,
            country=row.country,
            tags=tuple(row.tags),
        ),
        isin_source=None if row.isin_source is None else Source(row.isin_source),
        exchange_source=(
            None if row.exchange_source is None else Source(row.exchange_source)
        ),
        tracked_only=row.tracked_only,
        on_watchlist=row.on_watchlist,
        sleeve=row.sleeve,
        sleeve_problem=(
            None if row.sleeve_problem is None else SleeveProblem(row.sleeve_problem)
        ),
    )


def _stored_instruments(connection: Connection) -> tuple[Instrument, ...]:
    found = connection.execute(select(instruments).order_by(instruments.c.id))
    return tuple(_instrument(row) for row in found)


def _identities(connection: Connection) -> dict[int, Identity]:
    return {row.id: _identity(row) for row in connection.execute(select(instruments))}


def _values(instrument: Instrument) -> dict[str, Any]:
    """The columns that may change after the instrument is stored."""
    reference = instrument.reference
    return {
        "name": instrument.name,
        "ticker": instrument.ticker,
        "type": reference.type,
        "etf_kind": reference.etf_kind,
        "sector": reference.sector,
        "country": reference.country,
        "tags": list(reference.tags),
        "isin_source": None
        if instrument.isin_source is None
        else instrument.isin_source.value,
        "exchange_source": (
            None
            if instrument.exchange_source is None
            else instrument.exchange_source.value
        ),
        "tracked_only": instrument.tracked_only,
        "on_watchlist": instrument.on_watchlist,
        "sleeve": instrument.sleeve,
        "sleeve_problem": (
            None
            if instrument.sleeve_problem is None
            else instrument.sleeve_problem.value
        ),
    }


def _links_query() -> Any:
    return select(instrument_links).order_by(instrument_links.c.id)


def _source(row: Row[Any]) -> SourceRef:
    if row.transaction_id is not None:
        return TransactionRef(transaction_id=row.transaction_id)
    return HoldingRef(snapshot_id=row.snapshot_id, row_number=row.row_number)


def _link(row: Row[Any], identities: Mapping[int, Identity]) -> Link:
    return Link(
        source=_source(row),
        identity=None if row.instrument_id is None else identities[row.instrument_id],
        reason=None if row.reason is None else Unresolved(row.reason),
        isin_source=None if row.isin_source is None else Source(row.isin_source),
        exchange_source=(
            None if row.exchange_source is None else Source(row.exchange_source)
        ),
    )


def _link_key(source: SourceRef) -> _LinkKey:
    if isinstance(source, TransactionRef):
        return ("transaction", source.transaction_id, 0)
    return ("holding", source.snapshot_id, source.row_number)


def _stored_marker(connection: Connection) -> RunMarker | None:
    row = connection.execute(select(instrument_resolution)).first()
    if row is None:
        return None
    return RunMarker(
        inputs_hash=row.inputs_hash,
        last_import_file_id=row.last_import_file_id,
        resolved_at=_utc(row.resolved_at),
        markets={broker: dict(table) for broker, table in row.markets.items()},
    )


@dataclass
class _Counts:
    new_ids: list[int]
    completed_ids: list[int]
    instruments_changed: int = 0
    links_changed: int = 0
    benchmarks_changed: int = 0
    marker_written: bool = False


class _Write:
    """One write, inside the caller's transaction."""

    def __init__(
        self, connection: Connection, resolution: Resolution, marker: RunMarker
    ) -> None:
        self._connection = connection
        self._resolution = resolution
        self._marker = marker
        self._counts = _Counts([], [])
        self._ids: dict[Identity, int] = {}

    def run(self) -> WriteResult:
        self._instruments()
        self._links()
        self._benchmarks()
        self._write_marker()
        counts = self._counts
        return WriteResult(
            new_ids=tuple(counts.new_ids),
            completed_ids=tuple(counts.completed_ids),
            instruments_changed=counts.instruments_changed,
            links_changed=counts.links_changed,
            benchmarks_changed=counts.benchmarks_changed,
            marker_written=counts.marker_written,
        )

    def _instruments(self) -> None:
        connection = self._connection
        stored = {i.id: i for i in _stored_instruments(connection)}
        for wanted in self._resolution.instruments:
            if wanted.id is None:
                self._ids[wanted.identity] = self._add(wanted)
                continue
            found = stored.get(wanted.id)
            if found is None:
                raise ValueError("an instrument to change is not stored")
            self._ids[wanted.identity] = wanted.id
            self._change(found, wanted)

    def _add(self, wanted: Instrument) -> int:
        identity = wanted.identity
        now = _utc(self._marker.resolved_at)
        key = self._connection.execute(
            insert(instruments)
            .values(
                isin=identity.isin,
                mic=identity.mic,
                currency=identity.currency,
                created_at=now,
                updated_at=now,
                **_values(wanted),
            )
            .returning(instruments.c.id)
        ).scalar_one()
        self._counts.new_ids.append(int(key))
        return int(key)

    def _change(self, stored: Instrument, wanted: Instrument) -> None:
        assert stored.id is not None
        completed = stored.identity.is_past and not wanted.identity.is_past
        if not (stored.identity == wanted.identity or completed):
            raise ValueError("the identity of a stored instrument cannot change")
        if completed and not _same_listing(stored, wanted):
            raise ValueError("the identity of a stored instrument cannot change")
        values = _values(wanted)
        if not completed and _values(stored) == values:
            return
        if completed:
            values["mic"] = wanted.identity.mic
        self._connection.execute(
            update(instruments)
            .where(instruments.c.id == stored.id)
            .values(updated_at=_utc(self._marker.resolved_at), **values)
        )
        if completed:
            self._counts.completed_ids.append(stored.id)
        else:
            self._counts.instruments_changed += 1

    def _links(self) -> None:
        connection = self._connection
        stored = {
            _link_key(_source(row)): row for row in connection.execute(_links_query())
        }
        wanted_keys: set[_LinkKey] = set()
        for link in self._resolution.links:
            key = _link_key(link.source)
            wanted_keys.add(key)
            values = self._link_values(link)
            row = stored.get(key)
            if row is None:
                connection.execute(insert(instrument_links).values(**values))
            elif _link_values_of(row) != values:
                connection.execute(
                    update(instrument_links)
                    .where(instrument_links.c.id == row.id)
                    .values(**values)
                )
            else:
                continue
            self._counts.links_changed += 1
        for key, row in stored.items():
            if key not in wanted_keys:
                connection.execute(
                    delete(instrument_links).where(instrument_links.c.id == row.id)
                )
                self._counts.links_changed += 1

    def _link_values(self, link: Link) -> dict[str, Any]:
        source = link.source
        instrument_id = None
        if link.identity is not None:
            instrument_id = self._ids.get(link.identity)
            if instrument_id is None:
                raise ValueError("a link needs an instrument that is wanted")
        return {
            "snapshot_id": None
            if isinstance(source, TransactionRef)
            else source.snapshot_id,
            "row_number": None
            if isinstance(source, TransactionRef)
            else source.row_number,
            "transaction_id": source.transaction_id
            if isinstance(source, TransactionRef)
            else None,
            "instrument_id": instrument_id,
            "reason": None if link.reason is None else link.reason.value,
            "isin_source": None if link.isin_source is None else link.isin_source.value,
            "exchange_source": (
                None if link.exchange_source is None else link.exchange_source.value
            ),
        }

    def _benchmarks(self) -> None:
        connection = self._connection
        stored = {
            row.market: row.instrument_id
            for row in connection.execute(select(benchmarks))
        }
        wanted: dict[str, int] = {}
        for market, identity in self._resolution.benchmarks.items():
            instrument_id = self._ids.get(identity)
            if instrument_id is None:
                raise ValueError("a benchmark needs an instrument that is wanted")
            wanted[market] = instrument_id
        for market, instrument_id in wanted.items():
            if market not in stored:
                connection.execute(
                    insert(benchmarks).values(
                        market=market, instrument_id=instrument_id
                    )
                )
            elif stored[market] != instrument_id:
                connection.execute(
                    update(benchmarks)
                    .where(benchmarks.c.market == market)
                    .values(instrument_id=instrument_id)
                )
            else:
                continue
            self._counts.benchmarks_changed += 1
        for market in stored.keys() - wanted.keys():
            connection.execute(delete(benchmarks).where(benchmarks.c.market == market))
            self._counts.benchmarks_changed += 1

    def _write_marker(self) -> None:
        connection = self._connection
        marker = self._marker
        stored = _stored_marker(connection)
        values = {
            "inputs_hash": marker.inputs_hash,
            "last_import_file_id": marker.last_import_file_id,
            "resolved_at": _utc(marker.resolved_at),
            "markets": {b: dict(t) for b, t in marker.markets.items()},
        }
        if stored is None:
            connection.execute(
                insert(instrument_resolution).values(id=_MARKER_ID, **values)
            )
        elif (stored.inputs_hash, stored.last_import_file_id, stored.markets) != (
            marker.inputs_hash,
            marker.last_import_file_id,
            marker.markets,
        ):
            connection.execute(
                update(instrument_resolution)
                .where(instrument_resolution.c.id == _MARKER_ID)
                .values(**values)
            )
        else:
            return
        self._counts.marker_written = True


def _same_listing(stored: Instrument, wanted: Instrument) -> bool:
    """A past instrument becomes a listing with its own ISIN and currency."""
    return (stored.identity.isin, stored.identity.currency) == (
        wanted.identity.isin,
        wanted.identity.currency,
    )


def _link_values_of(row: Row[Any]) -> dict[str, Any]:
    return {
        "snapshot_id": row.snapshot_id,
        "row_number": row.row_number,
        "transaction_id": row.transaction_id,
        "instrument_id": row.instrument_id,
        "reason": row.reason,
        "isin_source": row.isin_source,
        "exchange_source": row.exchange_source,
    }
