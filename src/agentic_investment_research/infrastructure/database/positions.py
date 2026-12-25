"""The reads that the ledger rebuild and the reconciliation need (spec 015, research R14).

Each call reads in one read-only transaction and writes nothing. Amounts come back as the
same `Decimal`, each with its currency. Nothing here logs or traces.
"""

from collections.abc import Mapping

from sqlalchemy import Connection, Row, select

from agentic_investment_research.application.portfolio.positions import SnapshotHoldings
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from agentic_investment_research.domain.portfolio.reconciliation import HoldingFigure
from agentic_investment_research.infrastructure.database.ledger import transaction_row
from agentic_investment_research.infrastructure.database.market_data import Connected
from agentic_investment_research.infrastructure.database.tables import (
    accounts,
    instrument_links,
    instruments,
    portfolio_snapshots,
    snapshot_holdings,
    transactions,
)


class PostgresPositionsReader(Connected):
    """A `PositionsReader`. Each call has its own connection and read-only transaction."""

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            account_id = account_id_of(connection, broker)
            if account_id is None:
                return ()
            query = (
                select(
                    transactions,
                    instruments.c.isin.label("link_isin"),
                    instruments.c.mic.label("link_mic"),
                    instruments.c.currency.label("link_currency"),
                    instrument_links.c.reason.label("link_reason"),
                )
                .select_from(
                    transactions.outerjoin(
                        instrument_links,
                        instrument_links.c.transaction_id == transactions.c.id,
                    ).outerjoin(
                        instruments,
                        instruments.c.id == instrument_links.c.instrument_id,
                    )
                )
                .where(transactions.c.account_id == account_id)
                .order_by(transactions.c.id)
            )
            return tuple(_entry(row) for row in connection.execute(query))

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            account_id = account_id_of(connection, broker)
            if account_id is None:
                return None
            snapshots = portfolio_snapshots.c
            current = connection.execute(
                select(snapshots.id, snapshots.as_of)
                .where(snapshots.account_id == account_id)
                .order_by(
                    snapshots.as_of.desc(),
                    snapshots.imported_at.desc(),
                    snapshots.id.desc(),
                )
                .limit(1)
            ).first()
            if current is None:
                return None
            query = (
                select(
                    snapshot_holdings,
                    instruments.c.isin.label("link_isin"),
                    instruments.c.mic.label("link_mic"),
                    instruments.c.currency.label("link_currency"),
                    instrument_links.c.reason.label("link_reason"),
                )
                .select_from(
                    snapshot_holdings.outerjoin(
                        instrument_links,
                        (
                            instrument_links.c.snapshot_id
                            == snapshot_holdings.c.snapshot_id
                        )
                        & (
                            instrument_links.c.row_number
                            == snapshot_holdings.c.row_number
                        ),
                    ).outerjoin(
                        instruments,
                        instruments.c.id == instrument_links.c.instrument_id,
                    )
                )
                .where(snapshot_holdings.c.snapshot_id == current.id)
                .order_by(snapshot_holdings.c.row_number)
            )
            held = tuple(_holding(row) for row in connection.execute(query))
            return SnapshotHoldings(current.id, current.as_of, held)

    def instrument_names(self) -> Mapping[Identity, str]:
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            found = connection.execute(
                select(
                    instruments.c.isin,
                    instruments.c.mic,
                    instruments.c.currency,
                    instruments.c.name,
                ).order_by(instruments.c.id)
            )
            return {
                Identity(isin=row.isin, mic=row.mic, currency=row.currency): row.name
                for row in found
                if row.name is not None
            }


def account_id_of(connection: Connection, broker: str) -> int | None:
    found = connection.execute(
        select(accounts.c.id).where(accounts.c.broker == broker)
    ).scalar_one_or_none()
    return None if found is None else int(found)


def _link(row: Row[tuple[object, ...]]) -> tuple[Identity | None, Unresolved | None]:
    """The instrument of a row's link, or the reason it has none. A row without a link
    has neither."""
    if row.link_isin is not None:
        return (
            Identity(isin=row.link_isin, mic=row.link_mic, currency=row.link_currency),
            None,
        )
    if row.link_reason is not None:
        return None, Unresolved(row.link_reason)
    return None, None


def _entry(row: Row[tuple[object, ...]]) -> LedgerEntry:
    instrument, unresolved = _link(row)
    return LedgerEntry(
        row=transaction_row(row), instrument=instrument, unresolved=unresolved
    )


def _holding(row: Row[tuple[object, ...]]) -> HoldingFigure:
    instrument, unresolved = _link(row)
    return HoldingFigure(
        row_number=row.row_number,
        instrument=instrument,
        unresolved=unresolved,
        quantity=row.quantity,
        avg_cost=Amount(row.avg_cost, row.avg_cost_currency),
        name=row.name,
    )
