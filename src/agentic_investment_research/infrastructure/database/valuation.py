"""The reads that the valuation and the returns need (spec 016, research R17; spec 034).

Each call reads in one read-only transaction and writes nothing. Prices and rates come
back as the same `Decimal`. Nothing here logs or traces.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date

from sqlalchemy import func, select

from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    SnapshotPrice,
)
from agentic_investment_research.domain.market.market_data import FxRate, PricePoint
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.infrastructure.database.market_data import (
    Connected,
    as_utc,
    fx_rate,
    price_point,
)
from agentic_investment_research.infrastructure.database.positions import account_id_of
from agentic_investment_research.infrastructure.database.tables import (
    benchmarks,
    fx_rates,
    instrument_links,
    instruments,
    portfolio_snapshots,
    price_points,
    snapshot_holdings,
)


class PostgresValuationReader(Connected):
    """A `ValuationReader` and a `ReturnsReader`. Each call has its own connection and
    read-only transaction."""

    def price_points(
        self, instrument_ids: Sequence[int], until: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        if not instrument_ids:
            return {}
        columns = price_points.c
        query = (
            select(price_points)
            .where(
                columns.instrument_id.in_(list(instrument_ids))
                & columns.adjusted.is_(False)
                & (columns.as_of <= until)
            )
            .order_by(columns.instrument_id, columns.as_of, columns.id)
        )
        found: dict[int, list[PricePoint]] = defaultdict(list)
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            for row in connection.execute(query):
                found[row.instrument_id].append(price_point(row))
        return {key: tuple(points) for key, points in found.items()}

    def benchmarks(self) -> Mapping[str, Identity]:
        query = select(
            benchmarks.c.market,
            instruments.c.isin,
            instruments.c.mic,
            instruments.c.currency,
        ).join(instruments, instruments.c.id == benchmarks.c.instrument_id)
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            return {
                row.market: Identity(isin=row.isin, mic=row.mic, currency=row.currency)
                for row in connection.execute(query)
            }

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            found = connection.execute(select(instruments).order_by(instruments.c.id))
            return {
                Identity(isin=row.isin, mic=row.mic, currency=row.currency): (
                    InstrumentInfo(
                        id=row.id,
                        name=row.name,
                        mic=row.mic,
                        reference=ReferenceFields(
                            type=row.type,
                            etf_kind=row.etf_kind,
                            sector=row.sector,
                            country=row.country,
                            tags=tuple(row.tags),
                        ),
                        sleeve=row.sleeve,
                    )
                )
                for row in found
            }

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        if not instrument_ids:
            return {}
        columns = price_points.c
        wanted = (
            (columns.instrument_id.in_(list(instrument_ids)))
            & (columns.adjusted.is_(False))
            & (columns.as_of <= on)
        )
        newest = (
            select(columns.instrument_id, func.max(columns.as_of).label("newest"))
            .where(wanted)
            .group_by(columns.instrument_id)
            .subquery()
        )
        query = (
            select(price_points)
            .join(
                newest,
                (newest.c.instrument_id == columns.instrument_id)
                & (newest.c.newest == columns.as_of),
            )
            .where(columns.adjusted.is_(False))
            .order_by(columns.instrument_id, columns.id)
        )
        found: dict[int, list[PricePoint]] = defaultdict(list)
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            for row in connection.execute(query):
                found[row.instrument_id].append(price_point(row))
        return {key: tuple(points) for key, points in found.items()}

    def snapshot_prices(self, broker: str) -> tuple[SnapshotPrice, ...]:
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            account_id = account_id_of(connection, broker)
            if account_id is None:
                return ()
            snapshots = portfolio_snapshots.c
            current = connection.execute(
                select(snapshots.id, snapshots.as_of, snapshots.imported_at)
                .where(snapshots.account_id == account_id)
                .order_by(
                    snapshots.as_of.desc(),
                    snapshots.imported_at.desc(),
                    snapshots.id.desc(),
                )
                .limit(1)
            ).first()
            if current is None:
                return ()
            query = (
                select(
                    snapshot_holdings.c.last_price,
                    snapshot_holdings.c.last_price_currency,
                    instruments.c.isin,
                    instruments.c.mic,
                    instruments.c.currency,
                )
                .select_from(
                    snapshot_holdings.join(
                        instrument_links,
                        (
                            instrument_links.c.snapshot_id
                            == snapshot_holdings.c.snapshot_id
                        )
                        & (
                            instrument_links.c.row_number
                            == snapshot_holdings.c.row_number
                        ),
                    ).join(
                        instruments,
                        instruments.c.id == instrument_links.c.instrument_id,
                    )
                )
                .where(
                    (snapshot_holdings.c.snapshot_id == current.id)
                    & snapshot_holdings.c.last_price.is_not(None)
                    & snapshot_holdings.c.last_price_currency.is_not(None)
                )
                .order_by(snapshot_holdings.c.row_number)
            )
            imported_at = as_utc(current.imported_at)
            return tuple(
                SnapshotPrice(
                    instrument=Identity(
                        isin=row.isin, mic=row.mic, currency=row.currency
                    ),
                    close=row.last_price,
                    currency=row.last_price_currency,
                    as_of=current.as_of,
                    imported_at=imported_at,
                )
                for row in connection.execute(query)
            )

    def base_rates(self, base: str, on: date) -> tuple[FxRate, ...]:
        columns = fx_rates.c
        query = (
            select(fx_rates)
            .where(
                ((columns.base == base) | (columns.quote == base))
                & (columns.as_of <= on)
            )
            .order_by(columns.id)
        )
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            return tuple(fx_rate(row) for row in connection.execute(query))
