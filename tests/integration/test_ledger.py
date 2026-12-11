"""Migration 0002 and the ledger store against a real PostgreSQL (NFR-055).

Every account reference, amount and instrument is made up.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from psycopg.types.json import Jsonb
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from agentic_investment_research.application.importing import (
    ImportRunning,
    StoredAccount,
)
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.domain.broker_export import (
    Amount,
    ExportKind,
    FxDirection,
    HoldingRow,
    RowWarning,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.instruments import FillCandidate
from agentic_investment_research.domain.portfolio import (
    AsOfSource,
    FailureReason,
    ImportFile,
    ImportStatus,
    PortfolioSnapshot,
)
from agentic_investment_research.infrastructure.database.ledger import (
    PostgresLedger,
    PostgresSession,
)
from agentic_investment_research.infrastructure.database.startup import (
    MIGRATIONS,
    prepare_database,
)

type Query = Callable[..., list[tuple[object, ...]]]

NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
HASH = "a" * 64


@contextmanager
def connected(settings: DatabaseSettings) -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(
        host=settings.host,
        port=settings.port,
        user="test",
        password="test",
        dbname=settings.name,
        autocommit=True,
    ) as connection:
        yield connection


def insert(connection: psycopg.Connection[Any], table: str, **values: Any) -> Any:
    """Insert one row and return its id, if the table has one."""
    columns = sql.SQL(", ").join(map(sql.Identifier, values))
    placeholders = sql.SQL(", ").join(sql.Placeholder() * len(values))
    returning = (
        sql.SQL(" returning id") if table != "snapshot_holdings" else sql.SQL("")
    )
    statement = sql.SQL("insert into {} ({}) values ({}){}").format(
        sql.Identifier(table), columns, placeholders, returning
    )
    adapted = [
        Jsonb(v) if isinstance(v, list | dict) and k == "warnings" else v
        for k, v in values.items()
    ]
    cursor = connection.execute(statement, adapted)
    return cursor.fetchone()[0] if cursor.description else None  # type: ignore[index]


def account(**changes: Any) -> dict[str, Any]:
    return {"broker": "nordnet", "account_ref": None, "created_at": NOW, **changes}


def import_file(account_id: int | None, **changes: Any) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "broker": "nordnet",
        "kind": "transactions",
        "mapping_version": 1,
        "file_hash": HASH,
        "received_at": NOW,
        "status": "imported",
        "reason": None,
        "rows_new": 1,
        "rows_duplicate": 0,
        "error_count": 0,
        "warnings": [],
        **changes,
    }


def snapshot(account_id: int, file_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "import_file_id": file_id,
        "as_of": date(2026, 3, 31),
        "as_of_source": "export",
        "imported_at": NOW,
        **changes,
    }


def holding(snapshot_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "snapshot_id": snapshot_id,
        "row_number": 2,
        "name": "Synthetic Bank A/S",
        "isin": "DK0000000001",
        "ticker": None,
        "exchange": "Synthetic Copenhagen",
        "currency": "DKK",
        "quantity": Decimal("1250"),
        "avg_cost": Decimal("152.30"),
        "avg_cost_currency": "DKK",
        "last_price": Decimal("160.10"),
        "last_price_currency": "DKK",
        **changes,
    }


def transaction(account_id: int, file_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "import_file_id": file_id,
        "row_number": 2,
        "dedup_key": "nordnet:id:900000001",
        "broker_txn_id": "900000001",
        "trade_date": date(2026, 3, 2),
        "settle_date": date(2026, 3, 4),
        "booking_date": date(2026, 3, 2),
        "cancelled_on": None,
        "type": "buy",
        "reversal": False,
        "isin": "DK0000000001",
        "ticker": "SYNB",
        "name": None,
        "quantity": Decimal("10"),
        "amount": Decimal("-1552.00"),
        "amount_currency": "DKK",
        "price": Decimal("152.30"),
        "price_currency": "DKK",
        "fees": None,
        "fees_currency": None,
        "brokerage": Decimal("29"),
        "brokerage_currency": "DKK",
        "cost_basis": None,
        "cost_basis_currency": None,
        "realised_result": None,
        "realised_result_currency": None,
        "fx_rate": None,
        "fx_direction": None,
        "pair_ref": None,
        "text": "Synthetic purchase",
        **changes,
    }


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


class Stored:
    """One row in each table, as a base for bad rows."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.account = insert(connection, "accounts", **account())
        self.file = insert(connection, "import_files", **import_file(self.account))
        holdings_file = insert(
            connection,
            "import_files",
            **import_file(self.account, kind="holdings", file_hash="b" * 64),
        )
        self.snapshot = insert(
            connection, "portfolio_snapshots", **snapshot(self.account, holdings_file)
        )
        insert(connection, "snapshot_holdings", **holding(self.snapshot))
        self.transaction = insert(
            connection, "transactions", **transaction(self.account, self.file)
        )


def upgrade_to(settings: DatabaseSettings, revision: str) -> None:
    """Run Alembic directly, as a developer would."""
    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="test",
            password="test",
            host=settings.host,
            port=settings.port,
            database=settings.name,
        ),
        poolclass=NullPool,
    )
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


TABLES = """
    select tablename from pg_tables where schemaname = 'public' order by 1
"""
COLUMNS = {
    "accounts": {"id", "broker", "account_ref", "created_at"},
    "import_files": {
        "id",
        "account_id",
        "broker",
        "kind",
        "mapping_version",
        "file_hash",
        "received_at",
        "status",
        "reason",
        "rows_new",
        "rows_duplicate",
        "error_count",
        "warnings",
    },
    "portfolio_snapshots": {
        "id",
        "account_id",
        "import_file_id",
        "as_of",
        "as_of_source",
        "imported_at",
    },
    "snapshot_holdings": {
        "snapshot_id",
        "row_number",
        "name",
        "isin",
        "ticker",
        "exchange",
        "currency",
        "quantity",
        "avg_cost",
        "avg_cost_currency",
        "last_price",
        "last_price_currency",
    },
    "transactions": {
        "id",
        "account_id",
        "import_file_id",
        "row_number",
        "dedup_key",
        "broker_txn_id",
        "trade_date",
        "settle_date",
        "booking_date",
        "cancelled_on",
        "type",
        "reversal",
        "isin",
        "ticker",
        "name",
        "quantity",
        "amount",
        "amount_currency",
        "price",
        "price_currency",
        "fees",
        "fees_currency",
        "brokerage",
        "brokerage_currency",
        "cost_basis",
        "cost_basis_currency",
        "realised_result",
        "realised_result_currency",
        "fx_rate",
        "fx_direction",
        "pair_ref",
        "text",
    },
}


def test_migration_0002_applies_on_the_baseline(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0001")
    assert query(settings.name, "table alembic_version") == [("0001",)]

    upgrade_to(settings, "0002")

    assert query(settings.name, "table alembic_version") == [("0002",)]
    assert query(settings.name, TABLES) == [
        ("accounts",),
        ("alembic_version",),
        ("import_files",),
        ("portfolio_snapshots",),
        ("snapshot_holdings",),
        ("transactions",),
    ]


@pytest.mark.parametrize("table", sorted(COLUMNS))
def test_tables_have_exactly_the_planned_columns(
    migrated: DatabaseSettings, query: Query, table: str
) -> None:
    """No column for a file name, an account number or a file's content."""
    found = query(
        migrated.name,
        "select column_name from information_schema.columns "
        f"where table_schema = 'public' and table_name = '{table}'",
    )
    assert {name for (name,) in found} == COLUMNS[table]


def test_number_and_currency_columns_keep_any_scale(
    migrated: DatabaseSettings, query: Query
) -> None:
    found = query(
        migrated.name,
        "select table_name, column_name, data_type, numeric_precision, "
        "character_maximum_length from information_schema.columns "
        "where table_schema = 'public' and (data_type = 'numeric' "
        "or column_name like '%currency')",
    )
    for table, column, kind, precision, length in found:
        if kind == "numeric":
            assert precision is None, (table, column)
        else:
            assert (kind, length) == ("character", 3), (table, column)


def test_valid_rows_are_accepted(migrated: DatabaseSettings, query: Query) -> None:
    with connected(migrated) as connection:
        Stored(connection)

    assert query(migrated.name, "select count(*) from transactions") == [(1,)]
    assert query(migrated.name, "select count(*) from snapshot_holdings") == [(1,)]


# Each bad row, as (table, changes to a valid row)
BAD_ROWS: dict[str, tuple[str, dict[str, Any]]] = {
    "second account of a broker": ("accounts", {}),
    "status": ("import_files", {"status": "held"}),
    "reason": ("import_files", {"status": "failed", "reason": "other"}),
    "failed without a reason": ("import_files", {"status": "failed", "rows_new": 0}),
    "imported with a reason": ("import_files", {"reason": "invalid_rows"}),
    "kind": ("import_files", {"kind": "positions"}),
    "upper-case hash": ("import_files", {"file_hash": "A" * 64}),
    "short hash": ("import_files", {"file_hash": "a" * 63}),
    "imported without a hash": ("import_files", {"file_hash": None}),
    "too large with a hash": (
        "import_files",
        {
            "status": "failed",
            "reason": "too_large",
            "broker": None,
            "kind": None,
            "mapping_version": None,
            "rows_new": 0,
        },
    ),
    "unrecognised with a broker": (
        "import_files",
        {
            "status": "failed",
            "reason": "unrecognised",
            "file_hash": None,
            "rows_new": 0,
        },
    ),
    "imported without a broker": ("import_files", {"broker": None}),
    "imported without a kind": ("import_files", {"kind": None}),
    "imported without a mapping version": (
        "import_files",
        {"mapping_version": None},
    ),
    "same hash imported twice": ("import_files", {}),
    "negative count": ("import_files", {"rows_duplicate": -1}),
    "negative error count": ("import_files", {"error_count": -1}),
    "duplicate with new rows": ("import_files", {"status": "duplicate"}),
    "warnings not a list": ("import_files", {"warnings": {"row": 1}}),
    "as_of_source": ("portfolio_snapshots", {"as_of_source": "guess"}),
    "second snapshot of a file": ("portfolio_snapshots", {}),
    "last price without currency": (
        "snapshot_holdings",
        {"row_number": 3, "last_price_currency": None},
    ),
    "last price currency without price": (
        "snapshot_holdings",
        {"row_number": 3, "last_price": None},
    ),
    "lower-case currency": ("snapshot_holdings", {"row_number": 3, "currency": "dkk"}),
    "same holding row twice": ("snapshot_holdings", {}),
    "type": ("transactions", {"dedup_key": "k2", "type": "gift"}),
    "fx_direction without fx_rate": (
        "transactions",
        {"dedup_key": "k2", "fx_direction": "amount_per_price"},
    ),
    "fx_rate without fx_direction": (
        "transactions",
        {"dedup_key": "k2", "fx_rate": Decimal("7.4")},
    ),
    "fx_direction": (
        "transactions",
        {"dedup_key": "k2", "fx_rate": Decimal("7.4"), "fx_direction": "both"},
    ),
    "amount without currency": (
        "transactions",
        {"dedup_key": "k2", "amount_currency": None},
    ),
    **{
        f"{field} without currency": (
            "transactions",
            {"dedup_key": "k2", field: Decimal("1"), f"{field}_currency": None},
        )
        for field in ("price", "fees", "brokerage", "cost_basis", "realised_result")
    },
    **{
        f"{field} currency without {field}": (
            "transactions",
            {"dedup_key": "k2", field: None, f"{field}_currency": "DKK"},
        )
        for field in ("price", "fees", "brokerage", "cost_basis", "realised_result")
    },
    "currency with a digit": (
        "transactions",
        {"dedup_key": "k2", "amount_currency": "DK1"},
    ),
    "same dedup key in one account": ("transactions", {}),
    # Review finding 3: an internal error keeps the broker, kind and version together
    **{
        f"internal error without {field}": (
            "import_files",
            {
                "status": "failed",
                "reason": "internal_error",
                "rows_new": 0,
                "file_hash": "c" * 64,
                field: None,
            },
        )
        for field in ("broker", "kind", "mapping_version")
    },
    "internal error with a hash and no broker": (
        "import_files",
        {
            "status": "failed",
            "reason": "internal_error",
            "rows_new": 0,
            "file_hash": "c" * 64,
            "broker": None,
            "kind": None,
            "mapping_version": None,
        },
    ),
    "internal error with errors": (
        "import_files",
        {
            "status": "failed",
            "reason": "internal_error",
            "rows_new": 0,
            "file_hash": "c" * 64,
            "error_count": 1,
        },
    ),
}


@pytest.mark.parametrize("case", sorted(BAD_ROWS))
def test_bad_row_is_refused(migrated: DatabaseSettings, case: str) -> None:
    table, changes = BAD_ROWS[case]
    with connected(migrated) as connection:
        stored = Stored(connection)
        valid = {
            "accounts": lambda: account(**changes),
            "import_files": lambda: import_file(stored.account, **changes),
            "portfolio_snapshots": lambda: snapshot(
                stored.account,
                connection.execute(
                    "select import_file_id from portfolio_snapshots"
                ).fetchone()[0]  # type: ignore[index]
                if not changes
                else insert(
                    connection,
                    "import_files",
                    **import_file(stored.account, file_hash="c" * 64),
                ),
                **changes,
            ),
            "snapshot_holdings": lambda: holding(stored.snapshot, **changes),
            "transactions": lambda: transaction(stored.account, stored.file, **changes),
        }[table]()

        with pytest.raises(psycopg.errors.IntegrityError):
            insert(connection, table, **valid)


def test_the_same_dedup_key_is_accepted_in_another_account(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        stored = Stored(connection)
        other = insert(connection, "accounts", **account(broker="examplebroker"))

        insert(connection, "transactions", **transaction(other, stored.file))


def test_a_hash_may_repeat_on_duplicate_and_failed_files(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        stored = Stored(connection)

        insert(
            connection,
            "import_files",
            **import_file(stored.account, status="duplicate", rows_new=0),
        )
        insert(
            connection,
            "import_files",
            **import_file(
                stored.account,
                status="failed",
                reason="invalid_rows",
                rows_new=0,
                error_count=2,
            ),
        )


IMMUTABLE = {
    "import_files": "rows_new = 5",
    "portfolio_snapshots": "as_of = date '2026-04-01'",
    "snapshot_holdings": "quantity = 1",
    "transactions": "amount = 1",
}


@pytest.mark.parametrize("table", sorted(IMMUTABLE))
@pytest.mark.parametrize("change", ["update", "delete", "truncate"])
def test_stored_rows_cannot_change(
    migrated: DatabaseSettings, query: Query, table: str, change: str
) -> None:
    with connected(migrated) as connection:
        Stored(connection)
    before = query(migrated.name, f"select * from {table}")
    statement = {
        "update": f"update {table} set {IMMUTABLE[table]}",
        "delete": f"delete from {table}",
        "truncate": f"truncate {table} cascade",
    }[change]

    with pytest.raises(psycopg.errors.RaiseException, match="cannot be changed"):
        query(migrated.name, statement)

    assert query(migrated.name, f"select * from {table}") == before


def test_account_ref_is_set_once_from_null(
    migrated: DatabaseSettings, query: Query
) -> None:
    with connected(migrated) as connection:
        stored = Stored(connection)
    where = f"where id = {stored.account}"

    query(migrated.name, f"update accounts set account_ref = 'ref-1' {where}")

    assert query(migrated.name, f"select account_ref from accounts {where}") == [
        ("ref-1",)
    ]
    for statement in (
        f"update accounts set account_ref = 'ref-2' {where}",
        f"update accounts set account_ref = null {where}",
        f"update accounts set broker = 'other' {where}",
        f"delete from accounts {where}",
        "truncate accounts cascade",
    ):
        with pytest.raises(psycopg.errors.RaiseException, match="cannot be changed"):
            query(migrated.name, statement)
    assert query(migrated.name, "select broker, account_ref from accounts") == [
        ("nordnet", "ref-1")
    ]


def test_other_account_columns_cannot_change_while_the_ref_is_null(
    migrated: DatabaseSettings, query: Query
) -> None:
    with connected(migrated) as connection:
        Stored(connection)

    with pytest.raises(psycopg.errors.RaiseException, match="cannot be changed"):
        query(migrated.name, "update accounts set broker = 'other'")


# The store


def record(**changes: Any) -> ImportFile:
    values: dict[str, Any] = {
        "broker": "nordnet",
        "kind": ExportKind.TRANSACTIONS,
        "mapping_version": 1,
        "file_hash": HASH,
        "received_at": NOW,
        "status": ImportStatus.IMPORTED,
        "reason": None,
        "rows_new": 2,
        "rows_duplicate": 1,
        "error_count": 0,
        "warnings": (),
    }
    values.update(changes)
    return ImportFile(**values)


FULL_HOLDING = HoldingRow(
    row_number=2,
    account_ref=None,
    name="Synthetic Bank A/S",
    isin="DK0000000001",
    ticker="SYNB",
    exchange="Synthetic Copenhagen",
    currency="DKK",
    quantity=Decimal("1250.000"),
    avg_cost=Amount(Decimal("152.30"), "DKK"),
    last_price=Amount(Decimal("160.1"), "DKK"),
    as_of=None,
)
BARE_HOLDING = HoldingRow(
    row_number=3,
    account_ref=None,
    name="Synthetic Tech Inc",
    isin=None,
    ticker=None,
    exchange=None,
    currency="USD",
    quantity=Decimal("20"),
    avg_cost=Amount(Decimal("150.25"), "USD"),
    last_price=None,
    as_of=None,
)
FULL_TRANSACTION = TransactionRow(
    row_number=4,
    dedup_key="nordnet:id:900000001",
    broker_txn_id="900000001",
    account_ref=None,
    trade_date=date(2026, 3, 2),
    settle_date=date(2026, 3, 4),
    booking_date=date(2026, 3, 3),
    type=TransactionType.BUY,
    reversal=True,
    isin="US0000000002",
    ticker="SYNT",
    name="Synthetic Tech Inc",
    quantity=Decimal("-15.50"),
    price=Amount(Decimal("171.020"), "USD"),
    fees=Amount(Decimal("1.50"), "DKK"),
    brokerage=Amount(Decimal("29.00"), "EUR"),
    cost_basis=Amount(Decimal("-2400.10"), "SEK"),
    realised_result=Amount(Decimal("0.00"), "NOK"),
    amount=Amount(Decimal("-18003.4500"), "DKK"),
    fx_rate=Decimal("6.8512"),
    fx_direction=FxDirection.AMOUNT_PER_PRICE,
    cancelled_on=date(2026, 3, 5),
    pair_ref=("71000001", "", "81000001"),
    text='Synthetic; text with "quotes" and æøå',
)
BARE_TRANSACTION = TransactionRow(
    row_number=5,
    dedup_key="nordnet:fp:" + "b" * 64 + ":1",
    broker_txn_id=None,
    account_ref=None,
    trade_date=date(2026, 3, 6),
    settle_date=None,
    booking_date=None,
    type=TransactionType.UNCLASSIFIED,
    reversal=False,
    isin=None,
    ticker=None,
    name=None,
    quantity=None,
    price=None,
    fees=None,
    brokerage=None,
    cost_basis=None,
    realised_result=None,
    amount=Amount(Decimal("0"), "EUR"),
    fx_rate=None,
    fx_direction=None,
    cancelled_on=None,
    pair_ref=None,
    text=None,
)


@pytest.fixture
def ledger(migrated: DatabaseSettings) -> PostgresLedger:
    return PostgresLedger(migrated)


def new_account(session: PostgresSession, ref: str | None = None) -> StoredAccount:
    stored = session.create_account("nordnet", NOW)
    return stored if ref is None else session.set_account_ref(stored, ref)


def test_accounts_are_created_found_and_get_their_ref_once(
    ledger: PostgresLedger,
) -> None:
    with ledger.unit_of_work() as session:
        assert session.account("nordnet") is None
        created = session.create_account("nordnet", NOW)
        assert created.account_ref is None

        with_ref = session.set_account_ref(created, "ref-1")

    with ledger.unit_of_work() as session:
        assert (
            session.account("nordnet")
            == with_ref
            == replace(created, account_ref="ref-1")
        )
        assert session.account("examplebroker") is None


def test_holdings_round_trip_exactly(ledger: PostgresLedger) -> None:
    with ledger.unit_of_work() as session:
        account = new_account(session)
        file_id = session.add_import_file(
            record(kind=ExportKind.HOLDINGS, rows_duplicate=0), account
        )
        snapshot = PortfolioSnapshot(
            id=None,
            account_broker="nordnet",
            as_of=date(2026, 3, 31),
            as_of_source=AsOfSource.FILE_TIME,
            import_file_id=file_id,
            imported_at=NOW,
            holdings=(FULL_HOLDING, BARE_HOLDING),
        )
        snapshot_id = session.add_snapshot(account, snapshot)

    with ledger.unit_of_work() as session:
        (stored,) = session.snapshots(account)
        current = session.current_snapshot(account)

    assert repr(stored) == repr(replace(snapshot, id=snapshot_id))
    assert current == replace(snapshot, id=snapshot_id, holdings=())


def test_transactions_round_trip_exactly(ledger: PostgresLedger) -> None:
    with ledger.unit_of_work() as session:
        account = new_account(session)
        file_id = session.add_import_file(record(), account)
        session.add_transactions(account, file_id, [FULL_TRANSACTION, BARE_TRANSACTION])

    with ledger.unit_of_work() as session:
        stored = session.transactions(account)
        found = session.stored_transactions(
            account, [FULL_TRANSACTION.dedup_key, "nordnet:id:unknown"]
        )

    # repr shows each Decimal's scale, so 1.50 and 1.5 differ
    assert [repr(t.row) for t in stored] == [
        repr(FULL_TRANSACTION),
        repr(BARE_TRANSACTION),
    ]
    assert {(t.account_broker, t.import_file_id) for t in stored} == {
        ("nordnet", file_id)
    }
    assert repr(found) == repr({FULL_TRANSACTION.dedup_key: FULL_TRANSACTION})


def test_import_files_round_trip(ledger: PostgresLedger) -> None:
    warnings = (
        RowWarning(ExportKind.TRANSACTIONS, 7, "type Gave is not in the mapping"),
        RowWarning(ExportKind.TRANSACTIONS, 9, "changed row: cancelled_on"),
        # A warning about the whole file has no row
        RowWarning(ExportKind.TRANSACTIONS, None, "a warning about the file"),
    )
    records = [
        record(warnings=warnings),
        record(status=ImportStatus.DUPLICATE, rows_new=0, rows_duplicate=0),
        record(
            status=ImportStatus.FAILED,
            reason=FailureReason.INVALID_ROWS,
            rows_new=0,
            rows_duplicate=0,
            error_count=3,
            kind=ExportKind.HOLDINGS,
            mapping_version=2,
        ),
        record(
            broker=None,
            kind=None,
            mapping_version=None,
            file_hash=None,
            status=ImportStatus.FAILED,
            reason=FailureReason.TOO_LARGE,
            rows_new=0,
            rows_duplicate=0,
        ),
    ]
    with ledger.unit_of_work() as session:
        account = new_account(session)
        ids = [
            session.add_import_file(r, None if r.broker is None else account)
            for r in records
        ]

    with ledger.unit_of_work() as session:
        stored = session.import_files()

    assert stored == tuple(replace(r, id=i) for r, i in zip(records, ids, strict=True))
    assert all(r.received_at.utcoffset() is not None for r in stored)


def test_a_unit_of_work_that_raises_stores_nothing(
    ledger: PostgresLedger, query: Query, migrated: DatabaseSettings
) -> None:
    with pytest.raises(RuntimeError), ledger.unit_of_work() as session:
        account = new_account(session, "ref-1")
        file_id = session.add_import_file(record(), account)
        session.add_transactions(account, file_id, [FULL_TRANSACTION])
        raise RuntimeError

    for table in COLUMNS:
        assert query(migrated.name, f"select count(*) from {table}") == [(0,)]


def test_only_imported_files_count_as_imported_hashes(ledger: PostgresLedger) -> None:
    failed_hash, duplicate_hash = "c" * 64, "d" * 64
    with ledger.unit_of_work() as session:
        account = new_account(session)
        session.add_import_file(record(), account)
        session.add_import_file(
            record(
                file_hash=failed_hash,
                status=ImportStatus.FAILED,
                reason=FailureReason.INVALID_ROWS,
                rows_new=0,
                rows_duplicate=0,
                error_count=1,
            ),
            account,
        )
        session.add_import_file(
            record(
                file_hash=duplicate_hash,
                status=ImportStatus.DUPLICATE,
                rows_new=0,
                rows_duplicate=0,
            ),
            account,
        )

    with ledger.unit_of_work() as session:
        assert session.imported_hash_exists(HASH)
        assert not session.imported_hash_exists(failed_hash)
        assert not session.imported_hash_exists(duplicate_hash)
        assert not session.imported_hash_exists("e" * 64)


def test_the_current_snapshot_is_the_latest_date_then_the_last_imported(
    ledger: PostgresLedger,
) -> None:
    dates = [date(2026, 3, 31), date(2026, 2, 28), date(2026, 3, 31)]
    ids = []
    with ledger.unit_of_work() as session:
        account = new_account(session)
        assert session.current_snapshot(account) is None
        for number, as_of in enumerate(dates):
            file_id = session.add_import_file(
                record(
                    kind=ExportKind.HOLDINGS,
                    file_hash=f"{number:064x}",
                    rows_duplicate=0,
                ),
                account,
            )
            snapshot = PortfolioSnapshot(
                id=None,
                account_broker="nordnet",
                as_of=as_of,
                as_of_source=AsOfSource.EXPORT,
                import_file_id=file_id,
                imported_at=NOW,
                holdings=(),
            )
            ids.append(session.add_snapshot(account, snapshot))

    with ledger.unit_of_work() as session:
        current = session.current_snapshot(account)

    assert current is not None
    assert current.id == ids[2]


def test_a_second_import_cannot_take_the_lock(migrated: DatabaseSettings) -> None:
    first, second = PostgresLedger(migrated), PostgresLedger(migrated)

    with first.exclusive():
        with pytest.raises(ImportRunning), second.exclusive():
            pass
        # The first still works while it holds the lock
        with first.unit_of_work() as session:
            assert session.account("nordnet") is None

    with second.exclusive():
        pass


# T017: the reads behind `status`


def test_status_reads_the_last_import_failures_since_and_the_current_date(
    ledger: PostgresLedger,
) -> None:
    earlier, later = NOW - timedelta(days=2), NOW - timedelta(days=1)
    with ledger.unit_of_work() as session:
        assert session.last_imported("nordnet", ExportKind.TRANSACTIONS) is None
        assert session.last_imported_at() is None
        assert session.current_as_of("nordnet") is None
        account = new_account(session)
        for number, (at, status) in enumerate(
            [
                (earlier, ImportStatus.FAILED),
                (earlier, ImportStatus.IMPORTED),
                (later, ImportStatus.IMPORTED),
                (later, ImportStatus.DUPLICATE),
                (NOW, ImportStatus.FAILED),
            ]
        ):
            failed = status is ImportStatus.FAILED
            session.add_import_file(
                record(
                    file_hash=f"{number:064x}",
                    received_at=at,
                    status=status,
                    reason=FailureReason.INVALID_ROWS if failed else None,
                    error_count=1 if failed else 0,
                    rows_new=number if status is ImportStatus.IMPORTED else 0,
                    rows_duplicate=0,
                ),
                account,
            )
        holdings_file = session.add_import_file(
            record(kind=ExportKind.HOLDINGS, file_hash="f" * 64, received_at=earlier),
            account,
        )
        session.add_snapshot(
            account,
            PortfolioSnapshot(
                id=None,
                account_broker="nordnet",
                as_of=date(2026, 12, 7),
                as_of_source=AsOfSource.EXPORT,
                import_file_id=holdings_file,
                imported_at=earlier,
                holdings=(),
            ),
        )
        # A file of no broker, before and after the last import
        for at in (earlier, NOW):
            session.add_import_file(
                record(
                    broker=None,
                    kind=None,
                    mapping_version=None,
                    file_hash=None,
                    received_at=at,
                    status=ImportStatus.FAILED,
                    reason=FailureReason.UNRECOGNISED,
                    rows_new=0,
                    rows_duplicate=0,
                ),
                None,
            )

    with ledger.unit_of_work() as session:
        last = session.last_imported("nordnet", ExportKind.TRANSACTIONS)
        assert last is not None
        assert (last.received_at, last.rows_new) == (later, 2)
        assert session.failed_since("nordnet", ExportKind.TRANSACTIONS, later) == 1
        assert session.failed_since("nordnet", ExportKind.TRANSACTIONS, None) == 2
        assert session.failed_since("nordnet", ExportKind.HOLDINGS, None) == 0
        assert session.current_as_of("nordnet") == date(2026, 12, 7)
        assert session.current_as_of("examplebroker") is None
        assert session.last_imported_at() == later
        assert session.unknown_failed_since(later) == 1
        assert session.unknown_failed_since(None) == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"broker": None, "kind": None, "mapping_version": None, "file_hash": None},
        {"file_hash": None},
        {},
    ],
    ids=["before recognition", "recognised, not read", "read"],
)
def test_an_internal_error_record_is_accepted(
    migrated: DatabaseSettings, changes: dict[str, Any]
) -> None:
    """Review finding 3: it keeps what was known when the error came."""
    with connected(migrated) as connection:
        stored = Stored(connection)

        insert(
            connection,
            "import_files",
            **import_file(
                stored.account,
                status="failed",
                reason="internal_error",
                rows_new=0,
                **{"file_hash": "c" * 64, **changes},
            ),
        )


def test_status_counts_every_failure_of_no_broker(ledger: PostgresLedger) -> None:
    """Too large, unrecognised, and an internal error before recognition: no failure
    is hidden (spec review decision). One of a known broker counts on its kind."""
    with ledger.unit_of_work() as session:
        account = new_account(session)
        for reason in (
            FailureReason.TOO_LARGE,
            FailureReason.UNRECOGNISED,
            FailureReason.INTERNAL_ERROR,
        ):
            session.add_import_file(
                record(
                    broker=None,
                    kind=None,
                    mapping_version=None,
                    file_hash=None,
                    status=ImportStatus.FAILED,
                    reason=reason,
                    rows_new=0,
                    rows_duplicate=0,
                ),
                None,
            )
        session.add_import_file(
            record(
                file_hash=None,
                status=ImportStatus.FAILED,
                reason=FailureReason.INTERNAL_ERROR,
                rows_new=0,
                rows_duplicate=0,
            ),
            account,
        )

    with ledger.unit_of_work() as session:
        assert session.unknown_failed_since(None) == 3
        assert session.failed_since("nordnet", ExportKind.TRANSACTIONS, None) == 1


# Review finding 6: PostgreSQL takes at most 65,535 parameters in one statement

MANY = 70_000


def test_more_keys_than_one_statement_can_take(ledger: PostgresLedger) -> None:
    rows = [
        replace(BARE_TRANSACTION, row_number=n + 2, dedup_key=f"nordnet:id:{n}")
        for n in range(MANY)
    ]
    with ledger.unit_of_work() as session:
        account = new_account(session)
        file_id = session.add_import_file(record(rows_new=MANY), account)
        session.add_transactions(account, file_id, rows[: MANY // 2])

    with ledger.unit_of_work() as session:
        found = session.stored_transactions(account, [r.dedup_key for r in rows])
        session.add_transactions(account, file_id, rows[MANY // 2 :])
        everything = session.stored_transactions(account, [r.dedup_key for r in rows])

    assert sorted(found) == sorted(r.dedup_key for r in rows[: MANY // 2])
    assert len(everything) == MANY
    assert everything[rows[-1].dedup_key] == rows[-1]


# Fill candidates (spec 011, research R5)


def test_fill_candidates_are_the_accounts_transactions_with_a_valid_isin(
    ledger: PostgresLedger,
) -> None:
    valid = replace(
        FULL_TRANSACTION,
        dedup_key="nordnet:id:900000010",
        isin="US0000000010",
        ticker="SYNT",
        name="Synthetic Tech Inc",
        price=Amount(Decimal("171.020"), "USD"),
    )
    no_price = replace(
        BARE_TRANSACTION,
        dedup_key="nordnet:id:900000011",
        isin="DK0000000019",
        ticker=None,
        name="Synthetic Bank A/S",
        price=None,
    )
    invalid = replace(
        FULL_TRANSACTION, dedup_key="nordnet:id:900000012", isin="US0000000011"
    )
    without = replace(BARE_TRANSACTION, dedup_key="nordnet:id:900000013")
    other = replace(valid, dedup_key="examplebroker:id:1", isin="IE0000000012")
    with ledger.unit_of_work() as session:
        nordnet = new_account(session)
        file_id = session.add_import_file(record(), nordnet)
        session.add_transactions(nordnet, file_id, [valid, no_price, invalid, without])
        examplebroker = session.create_account("examplebroker", NOW)
        other_file = session.add_import_file(
            record(broker="examplebroker", file_hash="c" * 64), examplebroker
        )
        session.add_transactions(examplebroker, other_file, [other])
        empty = session.create_account("emptybroker", NOW)

    with ledger.unit_of_work() as session:
        found = session.fill_candidates(nordnet)
        others = session.fill_candidates(examplebroker)
        none = session.fill_candidates(empty)

    assert sorted(found, key=lambda c: c.isin) == [
        FillCandidate(
            name="Synthetic Bank A/S",
            ticker=None,
            isin="DK0000000019",
            price_currency=None,
        ),
        FillCandidate(
            name="Synthetic Tech Inc",
            ticker="SYNT",
            isin="US0000000010",
            price_currency="USD",
        ),
    ]
    assert [c.isin for c in others] == ["IE0000000012"]
    assert none == ()
