"""The ledger on PostgreSQL: accounts, imported files, snapshots and transactions.

Rows are only added. Amounts go to `numeric` and come back as the same `Decimal`,
with their scale, and each with its currency. Nothing here logs or traces.
"""

from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Connection, Row, func, insert, select, text, update

from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.application.update.importing import (
    ImportRunning,
    StoredAccount,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    FxDirection,
    HoldingRow,
    RowWarning,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    FillCandidate,
    isin_is_valid,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    AsOfSource,
    FailureReason,
    ImportFile,
    ImportStatus,
    PortfolioSnapshot,
    Transaction,
)
from agentic_investment_research.infrastructure.database.connection import connect
from agentic_investment_research.infrastructure.database.tables import (
    TRANSACTION_AMOUNTS,
    accounts,
    import_files,
    portfolio_snapshots,
    snapshot_holdings,
    transactions,
)

# Any number, other than the start-up step's. Advisory locks belong to one database
_LOCK = 9_0002  # not a setting: identifies the import's lock

# Not settings: PostgreSQL takes at most 65,535 parameters in one statement, and a
# transaction row has about 30 columns
_KEYS_PER_QUERY = 10_000
_ROWS_PER_INSERT = 1_000


class PostgresLedger:
    """A `LedgerStore`. Each unit of work has its own connection."""

    def __init__(self, settings: DatabaseSettings) -> None:
        self._settings = settings

    def _connect(self) -> Connection:
        settings = self._settings
        return connect(settings, settings.name, settings.connect_timeout_seconds)

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Hold the import lock for the block. Closing the connection releases it."""
        with self._connect() as connection:
            taken = connection.execute(
                text("select pg_try_advisory_lock(:key)"), {"key": _LOCK}
            ).scalar_one()
            connection.commit()  # the lock belongs to the session, not the transaction
            if not taken:
                raise ImportRunning
            yield

    @contextmanager
    def unit_of_work(self) -> Iterator["PostgresSession"]:
        with self._connect() as connection, connection.begin():
            yield PostgresSession(connection)


class PostgresSession:
    """A `LedgerSession`, and the reads that tests and `status` need."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    # Accounts

    def account(self, broker: str) -> StoredAccount | None:
        found = self._connection.execute(
            select(accounts).where(accounts.c.broker == broker)
        ).first()
        return None if found is None else _account(found)

    def create_account(self, broker: str, created_at: datetime) -> StoredAccount:
        created = self._connection.execute(
            insert(accounts)
            .values(broker=broker, created_at=created_at)
            .returning(*accounts.c)
        ).one()
        return _account(created)

    def set_account_ref(self, account: StoredAccount, ref: str) -> StoredAccount:
        changed = self._connection.execute(
            update(accounts)
            .where(accounts.c.id == account.key, accounts.c.account_ref.is_(None))
            .values(account_ref=ref)
            .returning(*accounts.c)
        ).one()
        return _account(changed)

    # Imported files

    def imported_hash_exists(self, file_hash: str) -> bool:
        found = self._connection.execute(
            select(import_files.c.id).where(
                import_files.c.file_hash == file_hash,
                import_files.c.status == ImportStatus.IMPORTED.value,
            )
        ).first()
        return found is not None

    def add_import_file(self, record: ImportFile, account: StoredAccount | None) -> int:
        values = {
            "account_id": None if account is None else account.key,
            "broker": record.broker,
            "kind": None if record.kind is None else record.kind.value,
            "mapping_version": record.mapping_version,
            "file_hash": record.file_hash,
            "received_at": record.received_at,
            "status": record.status.value,
            "reason": None if record.reason is None else record.reason.value,
            "rows_new": record.rows_new,
            "rows_duplicate": record.rows_duplicate,
            "error_count": record.error_count,
            "warnings": [{"row": w.row, "reason": w.reason} for w in record.warnings],
        }
        return int(
            self._connection.execute(
                insert(import_files).values(values).returning(import_files.c.id)
            ).scalar_one()
        )

    def import_files(self) -> tuple[ImportFile, ...]:
        found = self._connection.execute(
            select(import_files).order_by(import_files.c.id)
        )
        return tuple(_import_file(row) for row in found)

    # Snapshots

    def add_snapshot(self, account: StoredAccount, snapshot: PortfolioSnapshot) -> int:
        snapshot_id = int(
            self._connection.execute(
                insert(portfolio_snapshots)
                .values(
                    account_id=account.key,
                    import_file_id=snapshot.import_file_id,
                    as_of=snapshot.as_of,
                    as_of_source=snapshot.as_of_source.value,
                    imported_at=snapshot.imported_at,
                )
                .returning(portfolio_snapshots.c.id)
            ).scalar_one()
        )
        if snapshot.holdings:
            self._connection.execute(
                insert(snapshot_holdings),
                [_holding_values(snapshot_id, h) for h in snapshot.holdings],
            )
        return snapshot_id

    def current_snapshot(self, account: StoredAccount) -> PortfolioSnapshot | None:
        snapshots = portfolio_snapshots.c
        found = self._connection.execute(
            select(portfolio_snapshots)
            .where(snapshots.account_id == account.key)
            .order_by(
                snapshots.as_of.desc(),
                snapshots.imported_at.desc(),
                snapshots.id.desc(),
            )
            .limit(1)
        ).first()
        return None if found is None else _snapshot(found, account.broker, ())

    def snapshots(self, account: StoredAccount) -> tuple[PortfolioSnapshot, ...]:
        """Every snapshot of the account, with its holdings, in the order stored."""
        found = self._connection.execute(
            select(portfolio_snapshots)
            .where(portfolio_snapshots.c.account_id == account.key)
            .order_by(portfolio_snapshots.c.id)
        ).all()
        holdings: dict[int, list[HoldingRow]] = {row.id: [] for row in found}
        rows = self._connection.execute(
            select(snapshot_holdings)
            .where(snapshot_holdings.c.snapshot_id.in_(list(holdings)))
            .order_by(snapshot_holdings.c.snapshot_id, snapshot_holdings.c.row_number)
        )
        for row in rows:
            holdings[row.snapshot_id].append(_holding(row))
        return tuple(
            _snapshot(row, account.broker, tuple(holdings[row.id])) for row in found
        )

    # Transactions

    def stored_transactions(
        self, account: StoredAccount, keys: Collection[str]
    ) -> dict[str, TransactionRow]:
        listed = list(keys)
        stored: dict[str, TransactionRow] = {}
        # In batches: one statement takes at most 65,535 parameters
        for start in range(0, len(listed), _KEYS_PER_QUERY):
            found = self._connection.execute(
                select(transactions).where(
                    transactions.c.account_id == account.key,
                    transactions.c.dedup_key.in_(
                        listed[start : start + _KEYS_PER_QUERY]
                    ),
                )
            )
            stored.update((row.dedup_key, transaction_row(row)) for row in found)
        return stored

    def add_transactions(
        self,
        account: StoredAccount,
        import_file_id: int,
        rows: Sequence[TransactionRow],
    ) -> None:
        # In batches, so that no statement nears the parameter limit
        for start in range(0, len(rows), _ROWS_PER_INSERT):
            self._connection.execute(
                insert(transactions),
                [
                    _transaction_values(account, import_file_id, row)
                    for row in rows[start : start + _ROWS_PER_INSERT]
                ],
            )

    def transactions(self, account: StoredAccount) -> tuple[Transaction, ...]:
        """The account's ledger, in the order stored."""
        found = self._connection.execute(
            select(transactions)
            .where(transactions.c.account_id == account.key)
            .order_by(transactions.c.id)
        )
        return tuple(
            Transaction(
                account_broker=account.broker,
                import_file_id=row.import_file_id,
                row=transaction_row(row),
            )
            for row in found
        )

    def fill_candidates(self, account: StoredAccount) -> tuple[FillCandidate, ...]:
        """The name, ticker, ISIN and price currency of the account's transactions
        that have a valid ISIN, each combination once (spec 011, research R5)."""
        columns = transactions.c
        found = self._connection.execute(
            select(columns.name, columns.ticker, columns.isin, columns.price_currency)
            .where(columns.account_id == account.key, columns.isin.is_not(None))
            .order_by(columns.id)
        )
        distinct = dict.fromkeys(
            (row.name, row.ticker, row.isin, row.price_currency)
            for row in found
            if isin_is_valid(row.isin)
        )
        return tuple(
            FillCandidate(name=n, ticker=t, isin=i, price_currency=c)
            for n, t, i, c in distinct
        )

    # Status

    def last_imported(self, broker: str, kind: ExportKind) -> ImportFile | None:
        files = import_files.c
        found = self._connection.execute(
            select(import_files)
            .where(
                files.broker == broker,
                files.kind == kind.value,
                files.status == ImportStatus.IMPORTED.value,
            )
            .order_by(files.received_at.desc(), files.id.desc())
            .limit(1)
        ).first()
        return None if found is None else _import_file(found)

    def failed_since(
        self, broker: str, kind: ExportKind, since: datetime | None
    ) -> int:
        files = import_files.c
        query = select(func.count()).where(
            files.broker == broker,
            files.kind == kind.value,
            files.status == ImportStatus.FAILED.value,
        )
        if since is not None:
            query = query.where(files.received_at > since)
        return int(self._connection.execute(query).scalar_one())

    def current_as_of(self, broker: str) -> date | None:
        account = self.account(broker)
        current = None if account is None else self.current_snapshot(account)
        return None if current is None else current.as_of

    def last_imported_at(self) -> datetime | None:
        found = self._connection.execute(
            select(func.max(import_files.c.received_at)).where(
                import_files.c.status == ImportStatus.IMPORTED.value
            )
        ).scalar_one()
        return None if found is None else _utc(found)

    def unknown_failed_since(self, since: datetime | None) -> int:
        files = import_files.c
        # Too large, unrecognised, or an internal error before recognition
        query = select(func.count()).where(
            files.status == ImportStatus.FAILED.value, files.broker.is_(None)
        )
        if since is not None:
            query = query.where(files.received_at > since)
        return int(self._connection.execute(query).scalar_one())

    def count(self, table: str) -> int:
        """The number of rows in one of the ledger's tables."""
        chosen = {
            t.name: t
            for t in (
                accounts,
                import_files,
                portfolio_snapshots,
                snapshot_holdings,
                transactions,
            )
        }[table]
        return int(
            self._connection.execute(
                select(func.count()).select_from(chosen)
            ).scalar_one()
        )


def _account(row: Row[Any]) -> StoredAccount:
    return StoredAccount(key=row.id, broker=row.broker, account_ref=row.account_ref)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _import_file(row: Row[Any]) -> ImportFile:
    kind = None if row.kind is None else ExportKind(row.kind)
    warnings: list[Mapping[str, Any]] = row.warnings
    return ImportFile(
        id=row.id,
        broker=row.broker,
        kind=kind,
        mapping_version=row.mapping_version,
        file_hash=row.file_hash,
        received_at=_utc(row.received_at),
        status=ImportStatus(row.status),
        reason=None if row.reason is None else FailureReason(row.reason),
        rows_new=row.rows_new,
        rows_duplicate=row.rows_duplicate,
        error_count=row.error_count,
        warnings=tuple(
            RowWarning(
                kind,
                None if w["row"] is None else int(w["row"]),
                str(w["reason"]),
            )
            for w in warnings
            if kind is not None
        ),
    )


def _snapshot(
    row: Row[Any], broker: str, holdings: tuple[HoldingRow, ...]
) -> PortfolioSnapshot:
    return PortfolioSnapshot(
        id=row.id,
        account_broker=broker,
        as_of=row.as_of,
        as_of_source=AsOfSource(row.as_of_source),
        import_file_id=row.import_file_id,
        imported_at=_utc(row.imported_at),
        holdings=holdings,
    )


def _holding_values(snapshot_id: int, holding: HoldingRow) -> dict[str, object]:
    last = holding.last_price
    return {
        "snapshot_id": snapshot_id,
        "row_number": holding.row_number,
        "name": holding.name,
        "isin": holding.isin,
        "ticker": holding.ticker,
        "exchange": holding.exchange,
        "currency": holding.currency,
        "quantity": holding.quantity,
        "avg_cost": holding.avg_cost.value,
        "avg_cost_currency": holding.avg_cost.currency,
        "last_price": None if last is None else last.value,
        "last_price_currency": None if last is None else last.currency,
    }


def _holding(row: Row[Any]) -> HoldingRow:
    """A stored holding. Its account and date are on the account and snapshot."""
    return HoldingRow(
        row_number=row.row_number,
        account_ref=None,
        name=row.name,
        isin=row.isin,
        ticker=row.ticker,
        exchange=row.exchange,
        currency=row.currency,
        quantity=row.quantity,
        avg_cost=Amount(row.avg_cost, row.avg_cost_currency),
        last_price=_amount(row, "last_price"),
        as_of=None,
    )


def _amount(row: Row[Any], field: str) -> Amount | None:
    mapping = row._mapping
    value = mapping[field]
    return None if value is None else Amount(value, mapping[f"{field}_currency"])


def _transaction_values(
    account: StoredAccount, import_file_id: int, row: TransactionRow
) -> dict[str, object]:
    values: dict[str, object] = {
        "account_id": account.key,
        "import_file_id": import_file_id,
        "row_number": row.row_number,
        "dedup_key": row.dedup_key,
        "broker_txn_id": row.broker_txn_id,
        "trade_date": row.trade_date,
        "settle_date": row.settle_date,
        "booking_date": row.booking_date,
        "cancelled_on": row.cancelled_on,
        "type": row.type.value,
        "reversal": row.reversal,
        "isin": row.isin,
        "ticker": row.ticker,
        "name": row.name,
        "quantity": row.quantity,
        "amount": row.amount.value,
        "amount_currency": row.amount.currency,
        "fx_rate": row.fx_rate,
        "fx_direction": None if row.fx_direction is None else row.fx_direction.value,
        "pair_ref": None if row.pair_ref is None else list(row.pair_ref),
        "text": row.text,
    }
    for field in TRANSACTION_AMOUNTS:
        amount: Amount | None = getattr(row, field)
        values[field] = None if amount is None else amount.value
        values[f"{field}_currency"] = None if amount is None else amount.currency
    return values


def transaction_row(row: Row[Any]) -> TransactionRow:
    """A stored transaction. Its account reference is on the account."""
    amounts = {field: _amount(row, field) for field in TRANSACTION_AMOUNTS}
    return TransactionRow(
        row_number=row.row_number,
        dedup_key=row.dedup_key,
        broker_txn_id=row.broker_txn_id,
        account_ref=None,
        trade_date=row.trade_date,
        settle_date=row.settle_date,
        booking_date=row.booking_date,
        type=TransactionType(row.type),
        reversal=row.reversal,
        isin=row.isin,
        ticker=row.ticker,
        name=row.name,
        quantity=row.quantity,
        price=amounts["price"],
        fees=amounts["fees"],
        brokerage=amounts["brokerage"],
        cost_basis=amounts["cost_basis"],
        realised_result=amounts["realised_result"],
        amount=Amount(row.amount, row.amount_currency),
        fx_rate=row.fx_rate,
        fx_direction=None
        if row.fx_direction is None
        else FxDirection(row.fx_direction),
        cancelled_on=row.cancelled_on,
        pair_ref=None if row.pair_ref is None else tuple(row.pair_ref),
        text=row.text,
    )
