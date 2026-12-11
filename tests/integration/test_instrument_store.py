"""Migration 0003 and the instrument store against a real PostgreSQL (NFR-055).

Every ISIN, name and instrument is made up. ISINs have valid check digits (research R6).
"""

import dataclasses
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest
import sqlalchemy.exc
from psycopg import errors, sql
from psycopg.types.json import Jsonb

from agentic_investment_research.application.instruments import (
    ResolutionConfig,
    RunMarker,
    resolve_instruments,
)
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.domain.instruments import (
    BenchmarkEntry,
    HoldingRef,
    Identity,
    Instrument,
    Link,
    ListedInstrument,
    ReferenceFields,
    Resolution,
    SleeveProblem,
    Source,
    TransactionRef,
    Unresolved,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.instruments import (
    PostgresInstrumentStore,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.test_ledger import (
    NOW,
    Query,
    Stored,
    connected,
    holding,
    import_file,
    insert,
    snapshot,
    transaction,
    upgrade_to,
)

ISIN = "DK0000000019"


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def instrument(**changes: Any) -> dict[str, Any]:
    """The columns of a listed instrument, as a base for bad rows."""
    return {
        "isin": ISIN,
        "mic": "XCSE",
        "currency": "DKK",
        "name": "Synthetic Bank A/S",
        "ticker": None,
        "isin_source": "broker",
        "exchange_source": "mapping",
        "tracked_only": False,
        "on_watchlist": False,
        "created_at": NOW,
        "updated_at": NOW,
        **changes,
    }


def past(**changes: Any) -> dict[str, Any]:
    return instrument(**{"mic": None, "exchange_source": None, **changes})


def add(connection: psycopg.Connection[Any], table: str, **values: Any) -> Any:
    """Insert a row and return its `id`, or its key for a table without one."""
    columns = sql.SQL(", ").join(map(sql.Identifier, values))
    placeholders = sql.SQL(", ").join(sql.Placeholder() * len(values))
    statement = sql.SQL("insert into {} ({}) values ({}) returning *").format(
        sql.Identifier(table), columns, placeholders
    )
    row = connection.execute(statement, list(values.values())).fetchone()
    assert row is not None
    return row[0]


def refused(
    connection: psycopg.Connection[Any], statement: str, *args: Any
) -> psycopg.Error:
    with pytest.raises(psycopg.Error) as raised:
        connection.execute(statement, args)  # type: ignore[arg-type]
    return raised.value


NEW_TABLES = [
    "benchmarks",
    "instrument_links",
    "instrument_resolution",
    "instruments",
]
LEDGER = [
    "accounts",
    "import_files",
    "portfolio_snapshots",
    "snapshot_holdings",
    "transactions",
]
COLUMNS = {
    "instruments": {
        "id",
        "isin",
        "mic",
        "currency",
        "name",
        "ticker",
        "type",
        "etf_kind",
        "sector",
        "country",
        "tags",
        "isin_source",
        "exchange_source",
        "tracked_only",
        "on_watchlist",
        "sleeve",
        "sleeve_problem",
        "created_at",
        "updated_at",
    },
    "instrument_links": {
        "id",
        "snapshot_id",
        "row_number",
        "transaction_id",
        "instrument_id",
        "reason",
        "isin_source",
        "exchange_source",
    },
    "benchmarks": {"market", "instrument_id"},
    "instrument_resolution": {
        "id",
        "inputs_hash",
        "last_import_file_id",
        "resolved_at",
        "markets",
    },
}


def test_migration_0003_applies_on_the_ledger_migration(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0002")
    assert query(settings.name, "table alembic_version") == [("0002",)]

    upgrade_to(settings, "0003")

    assert query(settings.name, "table alembic_version") == [("0003",)]
    tables = query(
        settings.name,
        "select tablename from pg_tables where schemaname = 'public' order by 1",
    )
    assert [name for (name,) in tables] == sorted(
        ["alembic_version", *LEDGER, *NEW_TABLES]
    )


@pytest.mark.parametrize("table", sorted(COLUMNS))
def test_the_new_tables_have_exactly_the_planned_columns(
    migrated: DatabaseSettings, query: Query, table: str
) -> None:
    found = query(
        migrated.name,
        "select column_name from information_schema.columns "
        f"where table_schema = 'public' and table_name = '{table}'",
    )

    assert {name for (name,) in found} == COLUMNS[table]


def test_the_ledger_tables_are_unchanged(
    settings: DatabaseSettings, query: Query
) -> None:
    listed = ", ".join(f"'{name}'" for name in LEDGER)
    columns = (
        "select table_name, column_name, data_type, is_nullable "
        "from information_schema.columns where table_schema = 'public' "
        f"and table_name in ({listed}) order by 1, ordinal_position"
    )
    constraints = (
        "select conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
        "from pg_constraint where connamespace = 'public'::regnamespace "
        f"and conrelid::regclass::text in ({listed}) order by 1, 2"
    )
    triggers = (
        "select tgrelid::regclass::text, tgname from pg_trigger "
        f"where not tgisinternal and tgrelid::regclass::text in ({listed}) order by 1, 2"
    )
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0002")
    before = [query(settings.name, text) for text in (columns, constraints, triggers)]
    assert all(before)

    prepare_database(settings)

    after = [query(settings.name, text) for text in (columns, constraints, triggers)]
    assert after == before


def test_defaults_of_a_new_instrument(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())
        row = connection.execute(
            "select tags, type, etf_kind, sleeve, sleeve_problem from instruments "
            "where id = %s",
            [key],
        ).fetchone()

    assert row == ([], None, None, None, None)


def test_instrument_ids_are_never_given_by_the_caller(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        first = add(connection, "instruments", **instrument())
        second = add(connection, "instruments", **instrument(currency="EUR"))
        error = refused(
            connection,
            "insert into instruments (id, isin, mic, currency, isin_source, "
            "exchange_source, tracked_only, on_watchlist, created_at, updated_at) "
            "values (99, %s, 'XETR', 'EUR', 'broker', 'mapping', false, false, %s, %s)",
            ISIN,
            NOW,
            NOW,
        )

    assert second > first
    assert isinstance(error, errors.GeneratedAlways)


@pytest.mark.parametrize(
    "bad",
    [
        {"isin": "dk0000000019"},
        {"isin": "DK000000001"},
        {"isin": "DK000000001X"},
        {"mic": "xcse"},
        {"mic": "XCS"},
        {"currency": "dkk"},
        {"currency": "DK"},
        {"type": "bond"},
        {"etf_kind": "medium", "type": "etf"},
        {"etf_kind": "broad", "type": "stock"},
        {"etf_kind": "broad"},  # an etf_kind needs the type etf
        {"isin_source": "guess"},
        {"exchange_source": "guess"},
        {"exchange_source": None},  # a listed instrument has one
        {"sleeve": "growth"},
        {"sleeve_problem": "other"},
        {"sleeve": "core", "sleeve_problem": "no_sleeve_rule"},
        {"name": None, "tags": None},
    ],
)
def test_each_check_of_instruments_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "instruments", **instrument(**bad))


@pytest.mark.parametrize(
    "bad",
    [
        {"exchange_source": "mapping"},  # a past instrument has no exchange source
        {"tracked_only": True},
        {"sleeve": "core"},
        {"sleeve_problem": "missing_type"},
    ],
)
def test_a_past_instrument_has_no_exchange_source_sleeve_or_mark(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.CheckViolation):
            add(connection, "instruments", **past(**bad))


def test_valid_rows_of_every_kind_are_accepted(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        add(connection, "instruments", **instrument(type="etf", etf_kind="broad"))
        add(connection, "instruments", **instrument(currency="EUR", type="stock"))
        add(
            connection,
            "instruments",
            **instrument(
                currency="USD",
                sleeve="core_stock",
                tags=["ai", "energy"],
                sector="Software",
                country="US",
                tracked_only=True,
                on_watchlist=True,
            ),
        )
        add(
            connection,
            "instruments",
            **instrument(mic="XETR", sleeve_problem="missing_type"),
        )
        add(connection, "instruments", **past())


def test_two_instruments_never_share_an_identity(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        add(connection, "instruments", **instrument())
        with pytest.raises(errors.UniqueViolation):
            add(connection, "instruments", **instrument(name="Other"))
        # Another exchange or currency is another instrument
        add(connection, "instruments", **instrument(mic="XETR"))
        add(connection, "instruments", **instrument(currency="EUR"))


def test_two_past_instruments_never_share_an_isin_and_currency(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        add(connection, "instruments", **past())
        with pytest.raises(errors.UniqueViolation):
            add(connection, "instruments", **past(name="Other"))
        add(connection, "instruments", **past(currency="EUR"))
        # A past instrument and a listing may have the same ISIN and currency
        add(connection, "instruments", **instrument())


def test_the_trigger_refuses_delete_and_truncate(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())

        delete = refused(connection, "delete from instruments where id = %s", key)
        truncate = refused(connection, "truncate instruments cascade")
        count = connection.execute("select count(*) from instruments").fetchone()

    assert "cannot be changed" in str(delete)
    assert "cannot be changed" in str(truncate)
    assert count == (1,)


@pytest.mark.parametrize(
    "change",
    [
        "isin = 'DK0000000027'",
        "currency = 'EUR'",
        "mic = 'XETR'",  # a set mic never changes
        "mic = null",
    ],
)
def test_the_trigger_refuses_a_change_of_identity(
    migrated: DatabaseSettings, change: str
) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())

        error = refused(
            connection, f"update instruments set {change} where id = %s", key
        )
        row = connection.execute(
            "select isin, mic, currency from instruments where id = %s", [key]
        ).fetchone()

    assert "cannot be changed" in str(error)
    assert row == (ISIN, "XCSE", "DKK")


def test_an_id_cannot_be_changed(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())

        # The identity column is generated always, so even the trigger is not needed
        error = refused(
            connection, "update instruments set id = id + 1000 where id = %s", key
        )
        row = connection.execute("select id from instruments").fetchone()

    assert isinstance(error, errors.GeneratedAlways)
    assert row == (key,)


def test_the_trigger_allows_the_exchange_of_a_past_instrument_once(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **past())

        connection.execute(
            "update instruments set mic = 'XCSE', exchange_source = 'override' "
            "where id = %s",
            [key],
        )
        error = refused(
            connection, "update instruments set mic = 'XETR' where id = %s", key
        )
        row = connection.execute(
            "select id, isin, mic, currency, exchange_source from instruments"
        ).fetchone()

    assert "cannot be changed" in str(error)
    assert row == (key, ISIN, "XCSE", "DKK", "override")


def test_a_past_instrument_stays_past_when_its_mic_is_set_to_null_again(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **past())

        # Not a change of the identity: the same null, so the row may be updated
        connection.execute("update instruments set name = 'New' where id = %s", [key])
        row = connection.execute("select name, mic from instruments").fetchone()

    assert row == ("New", None)


def test_the_trigger_allows_everything_else_to_change(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())

        connection.execute(
            "update instruments set name = 'Renamed', ticker = 'SYNB', type = 'etf', "
            "etf_kind = 'narrow', sector = 'Energy', country = 'DK', "
            "tags = '{ai}', tracked_only = true, on_watchlist = true, "
            "sleeve = 'opportunity', isin_source = 'override', updated_at = now() "
            "where id = %s",
            [key],
        )
        row = connection.execute(
            "select name, ticker, type, etf_kind, sector, country, tags, "
            "tracked_only, on_watchlist, sleeve, isin_source from instruments"
        ).fetchone()

    assert row == (
        "Renamed",
        "SYNB",
        "etf",
        "narrow",
        "Energy",
        "DK",
        ["ai"],
        True,
        True,
        "opportunity",
        "override",
    )


# Links


class Sources:
    """A holding row, a transaction and an instrument to link."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        stored = Stored(connection)
        self.account = stored.account
        self.snapshot = stored.snapshot
        self.transaction = stored.transaction
        self.file = stored.file
        self.instrument = add(connection, "instruments", **instrument())


def link(sources: Sources, **changes: Any) -> dict[str, Any]:
    """A link of the stored holding row to the instrument."""
    return {
        "snapshot_id": sources.snapshot,
        "row_number": 2,
        "instrument_id": sources.instrument,
        "isin_source": "broker",
        "exchange_source": "mapping",
        **changes,
    }


def test_a_link_points_a_holding_row_or_a_transaction_to_an_instrument(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)

        add(connection, "instrument_links", **link(sources))
        add(
            connection,
            "instrument_links",
            transaction_id=sources.transaction,
            instrument_id=sources.instrument,
            isin_source="broker",
            exchange_source="listing",
        )
        count = connection.execute("select count(*) from instrument_links").fetchone()

    assert count == (2,)


def test_an_unresolved_source_has_a_reason_and_no_instrument(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)

        add(
            connection,
            "instrument_links",
            snapshot_id=sources.snapshot,
            row_number=2,
            reason="unknown_market",
        )
        add(
            connection,
            "instrument_links",
            transaction_id=sources.transaction,
            reason="missing_isin",
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"snapshot_id": None},  # a row number without a snapshot
        {"row_number": None},  # a snapshot without a row number
        {"snapshot_id": None, "row_number": None},  # no source
        {"transaction_id": 1},  # two sources
        {"instrument_id": None},  # neither an instrument nor a reason
        {"reason": "missing_isin"},  # both
        {"isin_source": "guess"},
        {"exchange_source": "guess"},
    ],
)
def test_each_check_of_links_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)
        values = link(sources, **bad)
        if bad.get("transaction_id") == 1:
            values["transaction_id"] = sources.transaction

        with pytest.raises(errors.CheckViolation):
            add(connection, "instrument_links", **values)


def test_a_reason_is_one_of_the_unresolved_reasons(migrated: DatabaseSettings) -> None:
    reasons = [
        "missing_isin",
        "ambiguous_isin",
        "missing_market",
        "unknown_market",
        "ambiguous_exchange",
        "missing_currency",
        "conflicting_overrides",
    ]
    with connected(migrated) as connection:
        sources = Sources(connection)
        with pytest.raises(errors.CheckViolation):
            add(
                connection,
                "instrument_links",
                transaction_id=sources.transaction,
                reason="other",
            )
        for number, reason in enumerate(reasons):
            key = insert(
                connection,
                "transactions",
                **transaction(
                    sources.account,
                    sources.file,
                    row_number=100 + number,
                    dedup_key=f"nordnet:id:{900000100 + number}",
                    broker_txn_id=str(900000100 + number),
                ),
            )
            add(connection, "instrument_links", transaction_id=key, reason=reason)


def test_a_source_has_one_link(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)
        add(connection, "instrument_links", **link(sources))
        add(
            connection,
            "instrument_links",
            transaction_id=sources.transaction,
            reason="missing_isin",
        )

        with pytest.raises(errors.UniqueViolation):
            add(connection, "instrument_links", **link(sources))
        with pytest.raises(errors.UniqueViolation):
            add(
                connection,
                "instrument_links",
                transaction_id=sources.transaction,
                instrument_id=sources.instrument,
                isin_source="broker",
                exchange_source="mapping",
            )


def test_a_link_needs_a_stored_source_and_instrument(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)

        with pytest.raises(errors.ForeignKeyViolation):
            add(connection, "instrument_links", **link(sources, row_number=99))
        with pytest.raises(errors.ForeignKeyViolation):
            add(connection, "instrument_links", **link(sources, instrument_id=9999))
        with pytest.raises(errors.ForeignKeyViolation):
            add(
                connection,
                "instrument_links",
                transaction_id=9999,
                reason="missing_isin",
            )


def test_links_may_be_changed_and_removed_unlike_the_ledger(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)
        key = add(connection, "instrument_links", **link(sources))
        other = add(connection, "instruments", **instrument(currency="EUR"))

        connection.execute(
            "update instrument_links set instrument_id = %s where id = %s",
            [other, key],
        )
        connection.execute("delete from instrument_links where id = %s", [key])
        count = connection.execute("select count(*) from instrument_links").fetchone()

    assert count == (0,)


def test_the_ledger_rows_stay_immutable_after_a_link(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)
        add(connection, "instrument_links", **link(sources))

        error = refused(
            connection, "update snapshot_holdings set isin = null where row_number = 2"
        )

    assert "cannot be changed" in str(error)


# Benchmarks and the run marker


def test_a_benchmark_is_an_instrument_of_a_market(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = add(connection, "instruments", **instrument())

        add(connection, "benchmarks", market="XCSE", instrument_id=key)
        with pytest.raises(errors.UniqueViolation):
            add(connection, "benchmarks", market="XCSE", instrument_id=key)
        with pytest.raises(errors.CheckViolation):
            add(connection, "benchmarks", market="xnys", instrument_id=key)
        with pytest.raises(errors.ForeignKeyViolation):
            add(connection, "benchmarks", market="XNYS", instrument_id=9999)
        with pytest.raises(errors.NotNullViolation):
            add(connection, "benchmarks", market="XNAS", instrument_id=None)
        # The same instrument may be the benchmark of two markets
        add(connection, "benchmarks", market="XNAS", instrument_id=key)


def test_the_run_marker_is_one_row(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        add(
            connection,
            "instrument_resolution",
            id=1,
            inputs_hash="a" * 64,
            last_import_file_id=None,
            resolved_at=NOW,
            markets=Jsonb({}),
        )

        for bad in (
            {"id": 2, "inputs_hash": "a" * 64},
            {"id": 1, "inputs_hash": "b" * 64},  # the same row again
        ):
            with pytest.raises((errors.CheckViolation, errors.UniqueViolation)):
                add(
                    connection,
                    "instrument_resolution",
                    last_import_file_id=None,
                    resolved_at=NOW,
                    markets=Jsonb({}),
                    **bad,
                )
        with pytest.raises(errors.CheckViolation):
            connection.execute("update instrument_resolution set inputs_hash = 'x'")
        with pytest.raises(errors.CheckViolation):  # the maps are an object
            connection.execute("update instrument_resolution set markets = '[]'")
        with pytest.raises(errors.NotNullViolation):
            connection.execute("update instrument_resolution set markets = null")
        with pytest.raises(errors.NotNullViolation):
            connection.execute("update instrument_resolution set resolved_at = null")


def test_the_run_marker_may_name_the_last_import(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        sources = Sources(connection)

        add(
            connection,
            "instrument_resolution",
            id=1,
            inputs_hash=None,
            last_import_file_id=sources.file,
            resolved_at=NOW,
            markets=Jsonb({}),
        )
        with pytest.raises(errors.ForeignKeyViolation):
            connection.execute(
                "update instrument_resolution set last_import_file_id = 9999"
            )


# The store (spec 010, research R2 and R11)

MARKER = RunMarker(inputs_hash="a" * 64, last_import_file_id=None, resolved_at=NOW)
LISTED = Identity(isin=ISIN, mic="XCSE", currency="DKK")
OTHER = Identity(isin="IE0000000012", mic="XETR", currency="EUR")
PAST = Identity(isin="DK0000000092", mic=None, currency="DKK")


def made(identity: Identity, **changes: Any) -> Instrument:
    values: dict[str, Any] = {
        "id": None,
        "identity": identity,
        "name": "Synthetic Bank A/S",
        "ticker": None,
        "reference": ReferenceFields(),
        "isin_source": Source.BROKER,
        "exchange_source": None if identity.is_past else Source.MAPPING,
        "tracked_only": False,
        "on_watchlist": False,
        "sleeve": None,
        "sleeve_problem": None,
    }
    return Instrument(**{**values, **changes})


FULL = made(
    LISTED,
    ticker="SYNB",
    reference=ReferenceFields(
        type="etf",
        etf_kind="broad",
        sector="Diversified",
        country="DK",
        tags=("ai", "energy"),
    ),
    tracked_only=True,
    on_watchlist=True,
    sleeve="core",
)
PROBLEM = made(
    OTHER, sleeve_problem=SleeveProblem.MISSING_TYPE, isin_source=Source.OVERRIDE
)
PAST_INSTRUMENT = made(PAST, name=None, isin_source=Source.TRANSACTIONS)


class Ledger:
    """What the instruments are linked from: rows of the ledger."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        stored = Stored(connection)
        self.account = stored.account
        self.snapshot = stored.snapshot
        self.transaction = stored.transaction
        self.file = stored.file
        # An older snapshot of the same account, with its own row
        older_file = insert(
            connection,
            "import_files",
            **import_file(
                stored.account, kind="holdings", file_hash="c" * 64, received_at=NOW
            ),
        )
        self.older = insert(
            connection,
            "portfolio_snapshots",
            **snapshot(
                stored.account,
                older_file,
                as_of=date(2026, 1, 31),
                imported_at=NOW - timedelta(days=60),
            ),
        )
        insert(
            connection,
            "snapshot_holdings",
            **holding(self.older, name="Synthetic Old A/S", isin=None, exchange=None),
        )
        self.sale = self._transaction(
            connection, 2, type="sell", isin="DK0000000092", ticker=None
        )
        self.dividend = self._transaction(
            connection,
            3,
            type="dividend",
            isin=None,
            ticker=None,
            name="Synthetic Bank A/S",
            price=None,
            price_currency=None,
        )
        # Needs no instrument: no ISIN, ticker or name, and not a buy or sell
        self.deposit = self._transaction(
            connection,
            4,
            type="deposit",
            isin=None,
            ticker=None,
            name=None,
            quantity=None,
            price=None,
            price_currency=None,
        )
        # Needs one only because it carries an ISIN
        self.interest = self._transaction(
            connection,
            5,
            type="interest",
            isin="DK0000000092",
            ticker=None,
            quantity=None,
            price=None,
            price_currency=None,
        )

    def _transaction(
        self, connection: psycopg.Connection[Any], number: int, **changes: Any
    ) -> int:
        key = 900000000 + number
        return int(
            insert(
                connection,
                "transactions",
                **transaction(
                    self.account,
                    self.file,
                    row_number=number,
                    dedup_key=f"nordnet:id:{key}",
                    broker_txn_id=str(key),
                    **changes,
                ),
            )
        )


def resolution(**changes: Any) -> Resolution:
    values: dict[str, Any] = {
        "instruments": (FULL, PROBLEM, PAST_INSTRUMENT),
        "links": (),
        "held": frozenset(),
        "benchmarks": {},
        "notes": (),
    }
    return Resolution(**{**values, **changes})


def links_of(ledger: Ledger) -> tuple[Link, ...]:
    return (
        Link(
            source=HoldingRef(snapshot_id=ledger.snapshot, row_number=2),
            identity=LISTED,
            isin_source=Source.BROKER,
            exchange_source=Source.MAPPING,
        ),
        Link(
            source=HoldingRef(snapshot_id=ledger.older, row_number=2),
            reason=Unresolved.MISSING_ISIN,
        ),
        Link(
            source=TransactionRef(transaction_id=ledger.transaction),
            identity=LISTED,
            isin_source=Source.BROKER,
            exchange_source=Source.LISTING,
        ),
        Link(
            source=TransactionRef(transaction_id=ledger.sale),
            identity=PAST,
            isin_source=Source.BROKER,
        ),
        Link(
            source=TransactionRef(transaction_id=ledger.dividend),
            reason=Unresolved.MISSING_ISIN,
        ),
    )


@pytest.fixture
def store(migrated: DatabaseSettings) -> PostgresInstrumentStore:
    return PostgresInstrumentStore(migrated)


@pytest.fixture
def ledger(migrated: DatabaseSettings) -> Ledger:
    with connected(migrated) as connection:
        return Ledger(connection)


def test_the_store_reads_every_holding_row_with_its_account_and_currentness(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    rows = store.holding_sources()

    assert {r.ref: r for r in rows}.keys() == {
        HoldingRef(snapshot_id=ledger.snapshot, row_number=2),
        HoldingRef(snapshot_id=ledger.older, row_number=2),
    }
    current = next(r for r in rows if r.ref.snapshot_id == ledger.snapshot)
    assert (current.broker, current.name, current.isin) == (
        "nordnet",
        "Synthetic Bank A/S",
        "DK0000000001",
    )
    assert (current.ticker, current.market_text, current.currency) == (
        None,
        "Synthetic Copenhagen",
        "DKK",
    )
    assert current.is_current
    assert current.account_id == ledger.account
    older = next(r for r in rows if r.ref.snapshot_id == ledger.older)
    assert not older.is_current
    assert (older.isin, older.market_text) == (None, None)


def test_the_newest_snapshot_is_the_current_one_whatever_the_order_of_ids(
    migrated: DatabaseSettings, store: PostgresInstrumentStore
) -> None:
    with connected(migrated) as connection:
        ledger = Ledger(connection)
        # Imported last, but an earlier date: it is not the current snapshot
        late_file = insert(
            connection,
            "import_files",
            **import_file(
                ledger.account, kind="holdings", file_hash="d" * 64, received_at=NOW
            ),
        )
        stale = insert(
            connection,
            "portfolio_snapshots",
            **snapshot(
                ledger.account,
                late_file,
                as_of=date(2025, 12, 31),
                imported_at=NOW + timedelta(days=1),
            ),
        )
        insert(connection, "snapshot_holdings", **holding(stale))

    current = {r.ref.snapshot_id for r in store.holding_sources() if r.is_current}

    assert current == {ledger.snapshot}


def test_the_store_reads_the_transactions_that_need_an_instrument(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    rows = {r.ref.transaction_id: r for r in store.transaction_sources()}

    assert set(rows) == {
        ledger.transaction,
        ledger.sale,
        ledger.dividend,
        ledger.interest,
    }
    assert ledger.deposit not in rows
    buy = rows[ledger.transaction]
    assert (buy.broker, buy.type, buy.isin, buy.ticker, buy.name) == (
        "nordnet",
        "buy",
        "DK0000000001",
        "SYNB",
        None,
    )
    assert buy.price_currency == "DKK"
    assert buy.account_id == ledger.account
    dividend = rows[ledger.dividend]
    assert (dividend.isin, dividend.name, dividend.price_currency) == (
        None,
        "Synthetic Bank A/S",
        None,
    )
    assert rows[ledger.interest].type == "interest"


def test_the_store_is_empty_before_the_first_run(
    store: PostgresInstrumentStore,
) -> None:
    assert store.instruments() == ()
    assert store.links() == ()
    assert store.benchmarks() == {}
    assert store.run_marker() is None
    assert store.holding_sources() == ()
    assert store.transaction_sources() == ()


def test_every_field_of_an_instrument_a_link_and_a_benchmark_round_trips(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    wanted = resolution(links=links_of(ledger), benchmarks={"XCSE": LISTED})

    written = store.write(wanted, MARKER)

    stored = store.instruments()
    assert len(written.new_ids) == 3
    assert [i.id for i in stored] == sorted(written.new_ids)
    by_identity = {i.identity: i for i in stored}
    for instrument in wanted.instruments:
        found = by_identity[instrument.identity]
        assert found == replace(instrument, id=found.id)
    assert by_identity[LISTED] == replace(FULL, id=by_identity[LISTED].id)
    assert by_identity[LISTED].reference.tags == ("ai", "energy")
    assert set(store.links()) == set(wanted.links)
    assert store.benchmarks() == {"XCSE": LISTED}
    assert store.run_marker() == MARKER
    assert written.marker_written
    assert (written.completed_ids, written.instruments_changed) == ((), 0)
    assert written.links_changed == 5
    assert written.benchmarks_changed == 1


def stored_state(connection: psycopg.Connection[Any]) -> list[Any]:
    """Every row of the four tables, with PostgreSQL's own version of each row."""
    state = []
    for table, order in (
        ("instruments", "id"),
        ("instrument_links", "id"),
        ("benchmarks", "market"),
        ("instrument_resolution", "id"),
    ):
        state.append(
            connection.execute(
                f"select xmin::text, * from {table} order by {order}"  # noqa: S608
            ).fetchall()
        )
    return state


def test_writing_the_same_resolution_twice_changes_nothing(
    migrated: DatabaseSettings, store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    wanted = resolution(links=links_of(ledger), benchmarks={"XCSE": LISTED})
    store.write(wanted, MARKER)
    again = replace(wanted, instruments=store.instruments())
    with connected(migrated) as connection:
        before = stored_state(connection)

    result = store.write(again, replace(MARKER, resolved_at=NOW + timedelta(days=1)))

    assert result.is_empty
    assert result == type(result)()
    with connected(migrated) as connection:
        assert stored_state(connection) == before
    assert store.run_marker() == MARKER


def test_the_marker_is_replaced_only_when_the_inputs_changed(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    wanted = resolution()
    store.write(wanted, MARKER)
    later = NOW + timedelta(days=1)

    same = store.write(
        replace(wanted, instruments=store.instruments()),
        replace(MARKER, resolved_at=later),
    )
    other_hash = replace(MARKER, inputs_hash="b" * 64, resolved_at=later)
    changed = store.write(replace(wanted, instruments=store.instruments()), other_hash)

    assert not same.marker_written
    assert changed.marker_written
    assert changed.new_ids == ()
    assert store.run_marker() == other_hash

    with_file = replace(other_hash, last_import_file_id=ledger.file)
    store.write(replace(wanted, instruments=store.instruments()), with_file)
    assert store.run_marker() == with_file


def test_the_marker_keeps_the_market_maps_and_replaces_them_when_they_change(
    store: PostgresInstrumentStore,
) -> None:
    wanted = resolution()
    maps = {
        "nordnet": {"Synthetic Copenhagen": "XCSE", "Nasdaq Ø": "XNAS"},
        "examplebroker": {},
    }
    first = replace(MARKER, markets=maps)
    store.write(wanted, first)
    marker = store.run_marker()
    assert marker is not None
    assert marker.markets == maps
    assert marker == first

    # The same maps with a later time: nothing is written
    same = store.write(
        replace(wanted, instruments=store.instruments()),
        replace(first, resolved_at=NOW + timedelta(days=1)),
    )
    assert not same.marker_written

    # Only a map differs, with the same hash and import: the marker is replaced
    other = replace(first, markets={"nordnet": {"Synthetic Copenhagen": "XCSE"}})
    changed = store.write(replace(wanted, instruments=store.instruments()), other)
    assert changed.marker_written
    assert store.run_marker() == other


def test_a_changed_field_changes_only_that_instrument(
    migrated: DatabaseSettings, store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    store.write(resolution(links=links_of(ledger)), MARKER)
    first, second, third = store.instruments()
    with connected(migrated) as connection:
        before = stored_state(connection)[0]
    wanted = [
        replace(first, name="Renamed", sleeve="opportunity", tracked_only=False),
        second,
        third,
    ]

    result = store.write(
        resolution(instruments=tuple(wanted), links=links_of(ledger)), MARKER
    )

    assert (result.new_ids, result.completed_ids) == ((), ())
    assert result.instruments_changed == 1
    assert result.links_changed == 0
    after = store.instruments()
    assert after[0].name == "Renamed"
    assert after[0].sleeve == "opportunity"
    assert after[1:] == (second, third)
    with connected(migrated) as connection:
        rows = stored_state(connection)[0]
    # The other rows were not rewritten
    assert [r[0] for r in rows[1:]] == [r[0] for r in before[1:]]
    assert rows[0][0] != before[0][0]


def test_a_past_instrument_is_completed_with_the_same_id(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    store.write(
        resolution(instruments=(PAST_INSTRUMENT,), links=links_of(ledger)[3:4]), MARKER
    )
    (stored_past,) = store.instruments()
    assert stored_past.identity == PAST
    completed = replace(
        stored_past,
        identity=Identity(isin=PAST.isin, mic="XCSE", currency=PAST.currency),
        exchange_source=Source.OVERRIDE,
    )
    link = Link(
        source=TransactionRef(transaction_id=ledger.sale),
        identity=completed.identity,
        isin_source=Source.BROKER,
        exchange_source=Source.OVERRIDE,
    )

    result = store.write(resolution(instruments=(completed,), links=(link,)), MARKER)

    assert result.completed_ids == (stored_past.id,)
    assert result.new_ids == ()
    assert result.instruments_changed == 0
    assert store.instruments() == (completed,)
    assert store.links() == (link,)


def test_a_link_changes_when_its_source_moves_to_another_instrument(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    store.write(resolution(links=links_of(ledger)), MARKER)
    instruments = store.instruments()
    moved = replace(
        links_of(ledger)[0],
        identity=OTHER,
        isin_source=Source.OVERRIDE,
        exchange_source=Source.OVERRIDE,
    )

    result = store.write(
        resolution(instruments=instruments, links=(moved, *links_of(ledger)[1:])),
        MARKER,
    )

    assert result.links_changed == 1
    assert result.instruments_changed == 0
    assert set(store.links()) == {moved, *links_of(ledger)[1:]}
    # The old instrument stays
    assert {i.identity for i in store.instruments()} == {LISTED, OTHER, PAST}


def test_links_and_benchmarks_that_no_longer_hold_are_removed(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    store.write(
        resolution(links=links_of(ledger), benchmarks={"XCSE": LISTED, "XNYS": OTHER}),
        MARKER,
    )
    kept = links_of(ledger)[:2]

    result = store.write(
        resolution(
            instruments=store.instruments(),
            links=kept,
            benchmarks={"XCSE": OTHER},
        ),
        MARKER,
    )

    assert result.links_changed == 3
    assert result.benchmarks_changed == 2  # one replaced, one removed
    assert set(store.links()) == set(kept)
    assert store.benchmarks() == {"XCSE": OTHER}
    assert len(store.instruments()) == 3  # an instrument is never removed


def test_a_failed_write_leaves_nothing(
    migrated: DatabaseSettings, store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    broken = Link(
        source=HoldingRef(snapshot_id=999999, row_number=1),
        identity=LISTED,
        isin_source=Source.BROKER,
        exchange_source=Source.MAPPING,
    )
    wanted = resolution(links=(*links_of(ledger), broken), benchmarks={"XCSE": LISTED})

    with pytest.raises(sqlalchemy.exc.IntegrityError):
        store.write(wanted, MARKER)

    assert store.instruments() == ()
    assert store.links() == ()
    assert store.benchmarks() == {}
    assert store.run_marker() is None


def test_a_link_to_an_instrument_that_is_not_wanted_is_refused_and_leaves_nothing(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    link = Link(
        source=HoldingRef(snapshot_id=ledger.snapshot, row_number=2),
        identity=OTHER,
        isin_source=Source.BROKER,
        exchange_source=Source.MAPPING,
    )

    with pytest.raises(ValueError, match="instrument"):
        store.write(resolution(instruments=(FULL,), links=(link,)), MARKER)

    assert store.instruments() == ()


LEDGER_ORDER = {
    "accounts": "id",
    "import_files": "id",
    "portfolio_snapshots": "id",
    "snapshot_holdings": "snapshot_id, row_number",
    "transactions": "id",
}


def ledger_rows(connection: psycopg.Connection[Any]) -> dict[str, list[Any]]:
    return {
        table: connection.execute(
            f"select * from {table} order by {order}"  # noqa: S608
        ).fetchall()
        for table, order in LEDGER_ORDER.items()
    }


def test_no_ledger_row_changes_when_instruments_are_written(
    migrated: DatabaseSettings, store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    with connected(migrated) as connection:
        before = ledger_rows(connection)
        assert all(before.values())

    wanted = resolution(links=links_of(ledger), benchmarks={"XCSE": LISTED})
    store.write(wanted, MARKER)
    store.write(replace(wanted, instruments=store.instruments(), links=()), MARKER)

    with connected(migrated) as connection:
        assert ledger_rows(connection) == before


def test_amounts_and_quantities_are_not_read_by_the_store(
    store: PostgresInstrumentStore, ledger: Ledger
) -> None:
    for source in (*store.holding_sources(), *store.transaction_sources()):
        values = repr(dataclasses.asdict(source))
        for number in (Decimal("152.30"), Decimal("1250"), Decimal("-1552.00")):
            assert str(number) not in values


def test_a_benchmark_follows_the_setting_and_its_instrument_is_kept(
    store: PostgresInstrumentStore,
) -> None:
    def config(*benchmarks: tuple[str, Identity]) -> ResolutionConfig:
        return ResolutionConfig(
            benchmarks=tuple(
                BenchmarkEntry(
                    market=market,
                    instrument=ListedInstrument(name="Synthetic Index", identity=it),
                )
                for market, it in benchmarks
            )
        )

    clock = FrozenClock(NOW)

    first = resolve_instruments(
        store, clock, markets={}, config=config(("XCSE", LISTED))
    )
    assert store.benchmarks() == {"XCSE": LISTED}
    assert (first.new, first.in_use) == (1, 1)
    kept = {i.identity: i.id for i in store.instruments()}

    # The setting changes to another instrument: the row is replaced
    replaced = resolve_instruments(
        store, clock, markets={}, config=config(("XCSE", OTHER))
    )
    assert store.benchmarks() == {"XCSE": OTHER}
    assert replaced.new == 1
    assert {i.identity: i.id for i in store.instruments()}[LISTED] == kept[LISTED]

    # The setting becomes null: the row goes, and both instruments stay
    removed = resolve_instruments(store, clock, markets={}, config=config())
    assert store.benchmarks() == {}
    assert removed.changed
    assert {i.identity for i in store.instruments()} == {LISTED, OTHER}

    # Nothing changed: nothing is written
    again = resolve_instruments(store, clock, markets={}, config=config())
    assert again.changed is False
