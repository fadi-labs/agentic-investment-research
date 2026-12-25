"""Migration 0004, the market data store and the request budget on a real PostgreSQL
(NFR-055).

Every instrument, ISIN and price is made up. ISINs have valid check digits.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from psycopg import errors

from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.portfolio.test_instrument_store import add, instrument, refused
from tests.integration.portfolio.test_ledger import NOW, Query, connected, upgrade_to

NEW_TABLES = [
    "fetch_attempts",
    "fx_rates",
    "price_points",
    "provider_symbols",
    "request_windows",
]
COLUMNS = {
    "price_points": {
        "id",
        "instrument_id",
        "as_of",
        "close",
        "volume",
        "currency",
        "adjusted",
        "source",
        "retrieved_at",
        "published_at",
        "note",
        "high",
        "low",
        "volume_adjusted",
    },
    "fx_rates": {
        "id",
        "base",
        "quote",
        "as_of",
        "rate",
        "source",
        "retrieved_at",
        "published_at",
    },
    "fetch_attempts": {
        "subject",
        "source",
        "attempted_at",
        "state",
        "reason",
        "retrieved_at",
        "overrides_hash",
    },
    "provider_symbols": {
        "instrument_id",
        "provider",
        "symbol",
        "listing_currency",
        "origin",
        "found_at",
    },
    "request_windows": {"provider", "window_start", "requests"},
}


def price(instrument_id: int, **changes: Any) -> dict[str, Any]:
    """The columns of a price point, as a base for bad rows."""
    return {
        "instrument_id": instrument_id,
        "as_of": date(2026, 12, 10),
        "close": Decimal("101.25"),
        "volume": None,
        "currency": "DKK",
        "adjusted": False,
        "source": "eodhd",
        "retrieved_at": NOW,
        "published_at": NOW,
        "volume_adjusted": False,
        **changes,
    }


def rate(**changes: Any) -> dict[str, Any]:
    return {
        "base": "USD",
        "quote": "DKK",
        "as_of": date(2026, 12, 10),
        "rate": Decimal("6.8123"),
        "source": "frankfurter",
        "retrieved_at": NOW,
        "published_at": NOW,
        **changes,
    }


def an_instrument(connection: psycopg.Connection[Any]) -> int:
    return int(add(connection, "instruments", **instrument()))


# Migration 0004 (T005)


def test_migration_0004_applies_on_the_instrument_migration(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0003")
    assert query(settings.name, "table alembic_version") == [("0003",)]

    prepare_database(settings)

    # Slice 5 added 0005, which has its own tests; spec 023 added 0007
    assert query(settings.name, "table alembic_version") == [("0012",)]
    tables = query(
        settings.name,
        "select tablename from pg_tables where schemaname = 'public' order by 1",
    )
    assert {name for (name,) in tables} >= set(NEW_TABLES)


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


@pytest.mark.parametrize(
    "bad",
    [
        {"close": Decimal(0)},
        {"close": Decimal("-1.5")},
        {"close": Decimal("NaN")},
        {"close": Decimal("Infinity")},
        {"volume": -1},
        {"currency": "dkk"},
        {"currency": "DK"},
        {"source": ""},
        {"note": "other"},
        {"close": None},
        {"published_at": None},
        {"adjusted": None},
    ],
)
def test_each_check_of_price_points_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "price_points", **price(key, **bad))


def test_a_price_point_needs_a_stored_instrument(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.ForeignKeyViolation):
            add(connection, "price_points", **price(999))


@pytest.mark.parametrize(
    "bad",
    [
        {"rate": Decimal(0)},
        {"rate": Decimal("-6.8")},
        {"rate": Decimal("NaN")},
        {"rate": Decimal("Infinity")},
        {"base": "DKK"},  # the same as the quote
        {"base": "usd"},
        {"quote": "DK"},
        {"source": ""},
        {"rate": None},
    ],
)
def test_each_check_of_fx_rates_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "fx_rates", **rate(**bad))


def test_valid_rows_of_every_new_table_are_accepted(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "price_points", **price(key))
        add(
            connection,
            "price_points",
            **price(key, volume=0, adjusted=True, note="not_a_session"),
        )
        add(connection, "fx_rates", **rate())
        for subject, state, reason in [
            (f"instrument:{key}", "fetched", None),
            ("fx:USD/DKK", "unchanged", None),
            (f"instrument:{key + 1}", "failed", "timeout"),
            (f"instrument:{key + 2}", "not_fetched", "rate_limit"),
        ]:
            add(
                connection,
                "fetch_attempts",
                subject=subject,
                source="eodhd",
                attempted_at=NOW,
                state=state,
                reason=reason,
            )
        add(
            connection,
            "provider_symbols",
            instrument_id=key,
            provider="eodhd",
            symbol="SYN.CO",
            listing_currency="DKK",
            origin="search",
            found_at=NOW,
        )
        add(
            connection,
            "request_windows",
            provider="eodhd",
            window_start=NOW,
            requests=0,
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"state": "done"},
        {"state": "fetched", "reason": "timeout"},  # a reason only with a failure
        {"state": "failed", "reason": None},
        {"state": "failed", "reason": "other"},
        {"subject": "instrument:abc"},
        {"subject": "fx:USD-DKK"},
        {"subject": "isin:DK0000000001"},
        {"attempted_at": None},
    ],
)
def test_each_check_of_fetch_attempts_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    row = {
        "subject": "instrument:1",
        "source": "eodhd",
        "attempted_at": NOW,
        "state": "failed",
        "reason": "timeout",
        **bad,
    }
    with connected(migrated) as connection:
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "fetch_attempts", **row)


def test_an_attempt_is_kept_once_per_subject_and_source(
    migrated: DatabaseSettings,
) -> None:
    row = {
        "subject": "fx:USD/DKK",
        "source": "frankfurter",
        "attempted_at": NOW,
        "state": "fetched",
    }
    with connected(migrated) as connection:
        add(connection, "fetch_attempts", **row)
        add(connection, "fetch_attempts", **{**row, "source": "other"})
        with pytest.raises(errors.UniqueViolation):
            add(connection, "fetch_attempts", **row)


@pytest.mark.parametrize(
    "bad",
    [
        {"origin": "guess"},
        {"symbol": ""},
        {"listing_currency": "dk"},
        {"instrument_id": 999},
    ],
)
def test_each_check_of_provider_symbols_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        row = {
            "instrument_id": key,
            "provider": "eodhd",
            "symbol": "SYN.CO",
            "listing_currency": "DKK",
            "origin": "search",
            "found_at": NOW,
            **bad,
        }
        with pytest.raises(
            (errors.CheckViolation, errors.NotNullViolation, errors.ForeignKeyViolation)
        ):
            add(connection, "provider_symbols", **row)


def test_a_symbol_is_kept_once_per_instrument_and_provider(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        row = {
            "instrument_id": key,
            "provider": "eodhd",
            "symbol": "SYN.CO",
            "origin": "search",
            "found_at": NOW,
        }
        add(connection, "provider_symbols", **row)
        add(connection, "provider_symbols", **{**row, "provider": "twelvedata"})
        with pytest.raises(errors.UniqueViolation):
            add(connection, "provider_symbols", **row)


def test_a_request_count_is_never_negative(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.CheckViolation):
            add(
                connection,
                "request_windows",
                provider="eodhd",
                window_start=NOW,
                requests=-1,
            )


@pytest.mark.parametrize("table", ["price_points", "fx_rates"])
def test_the_trigger_refuses_update_delete_and_truncate(
    migrated: DatabaseSettings, table: str
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        if table == "price_points":
            add(connection, table, **price(key))
            column, value = "close", "1"
        else:
            add(connection, table, **rate())
            column, value = "rate", "1"
        for statement in (
            f"update {table} set {column} = {value}",
            f"delete from {table}",
            f"truncate {table}",
        ):
            error = refused(connection, statement)
            assert "cannot be changed" in str(error), statement
        assert connection.execute(f"select count(*) from {table}").fetchone() == (1,)


def test_a_duplicate_under_the_unique_key_is_refused(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "price_points", **price(key))
        add(connection, "fx_rates", **rate())

        with pytest.raises(errors.UniqueViolation):
            add(
                connection, "price_points", **price(key, retrieved_at=datetime.now(UTC))
            )
        with pytest.raises(errors.UniqueViolation):
            add(connection, "fx_rates", **rate(retrieved_at=datetime.now(UTC)))


def test_a_null_volume_counts_as_a_value_of_its_own(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "price_points", **price(key))
        add(connection, "price_points", **price(key, volume=0))
        add(connection, "price_points", **price(key, volume=1200))

        with pytest.raises(errors.UniqueViolation):
            add(connection, "price_points", **price(key, volume=1200))
        with pytest.raises(errors.UniqueViolation):
            add(connection, "price_points", **price(key, volume=None))


@pytest.mark.parametrize(
    "changes",
    [
        {"as_of": date(2026, 12, 9)},
        {"close": Decimal("101.26")},
        {"source": "twelvedata"},
        {"currency": "EUR"},
        {"adjusted": True},
    ],
)
def test_a_changed_value_is_a_new_row(
    migrated: DatabaseSettings, changes: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "price_points", **price(key))

        add(connection, "price_points", **price(key, **changes))

        assert connection.execute("select count(*) from price_points").fetchone() == (
            2,
        )


def test_a_close_written_with_another_scale_is_the_same_value(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "price_points", **price(key, close=Decimal("101.25")))

        with pytest.raises(errors.UniqueViolation):
            add(connection, "price_points", **price(key, close=Decimal("101.250")))


# The store (T006)

from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from datetime import timedelta  # noqa: E402

from agentic_investment_research.application.market.market_data import (  # noqa: E402
    FetchAttempt,
    TargetInput,
)
from agentic_investment_research.application.settings.settings_models import (  # noqa: E402
    RateLimit,
)
from agentic_investment_research.domain.market.market_data import (  # noqa: E402
    FetchState,
    FxRate,
    Note,
    PricePoint,
    Reason,
)
from agentic_investment_research.infrastructure.database.market_data import (  # noqa: E402
    PostgresMarketDataStore,
    PostgresRequestBudget,
)
from tests.integration.portfolio.test_ledger import (  # noqa: E402
    account,
    holding,
    import_file,
    insert,
    snapshot,
    transaction,
)


def point(instrument_id: int, **changes: Any) -> PricePoint:
    values: dict[str, Any] = {
        "instrument_id": instrument_id,
        "as_of": date(2026, 12, 10),
        "close": Decimal("101.25"),
        "volume": None,
        "currency": "DKK",
        "adjusted": False,
        "source": "eodhd",
        "retrieved_at": NOW,
        "published_at": NOW,
    }
    return PricePoint(**{**values, **changes})


def fx(**changes: Any) -> FxRate:
    values: dict[str, Any] = {
        "base": "USD",
        "quote": "DKK",
        "as_of": date(2026, 12, 10),
        "rate": Decimal("6.8123"),
        "source": "frankfurter",
        "retrieved_at": NOW,
        "published_at": NOW,
    }
    return FxRate(**{**values, **changes})


def test_a_price_point_makes_a_round_trip_with_every_field(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)
    stored = point(
        key,
        close=Decimal("101.2500"),
        volume=1200,
        adjusted=True,
        note=Note.NOT_A_SESSION,
        published_at=NOW - timedelta(hours=3),
    )

    assert store.add_price(stored)

    assert store.current_prices({key: "eodhd"}) == {key: stored}
    # The scale as received, never rounded
    assert str(store.current_prices({key: "eodhd"})[key].close) == "101.2500"


def test_a_rate_makes_a_round_trip_with_the_exact_decimal(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)

    assert store.add_rate(fx())

    (found,) = store.current_rates("frankfurter").values()
    assert found == fx()
    assert found.rate == Decimal("6.8123")
    assert str(found.rate) == "6.8123"


def test_the_same_point_twice_adds_one_row(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)

    first = store.add_price(point(key))
    again = store.add_price(point(key, retrieved_at=NOW + timedelta(hours=5)))
    rate_first = store.add_rate(fx())
    rate_again = store.add_rate(fx(retrieved_at=NOW + timedelta(hours=5)))

    assert (first, again, rate_first, rate_again) == (True, False, True, False)
    with connected(migrated) as connection:
        for table in ("price_points", "fx_rates"):
            assert connection.execute(f"select count(*) from {table}").fetchone() == (
                1,
            )


def test_a_changed_close_adds_a_second_row_and_the_first_is_unchanged(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)
    first = point(key, close=Decimal("101.25"))
    correction = point(
        key, close=Decimal("101.30"), retrieved_at=NOW + timedelta(hours=14)
    )

    assert store.add_price(first)
    assert store.add_price(correction)

    with connected(migrated) as connection:
        rows = connection.execute(
            "select close, retrieved_at from price_points order by id"
        ).fetchall()
    assert rows == [
        (Decimal("101.25"), first.retrieved_at),
        (Decimal("101.30"), correction.retrieved_at),
    ]
    # What was known at each time stays visible, and the newer one is current
    assert store.current_prices({key: "eodhd"}) == {key: correction}


def test_the_current_price_follows_the_rule_for_dates_sources_and_retrievals(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)
        other = int(add(connection, "instruments", **instrument(currency="EUR")))
    older = point(key, as_of=date(2026, 12, 9), close=Decimal(1))
    from_export = point(
        key,
        source="holdings_export",
        close=Decimal(2),
        retrieved_at=NOW + timedelta(hours=1),
    )
    routed = point(key, source="eodhd", close=Decimal(3))
    for each in (older, from_export, routed):
        store.add_price(each)

    assert store.current_prices({key: "eodhd"})[key] == routed
    assert store.current_prices({key: "holdings_export"})[key] == from_export
    # A later date wins over the routed source (a routing change)
    later = point(
        key, source="holdings_export", as_of=date(2026, 12, 11), close=Decimal(4)
    )
    store.add_price(later)
    assert store.current_prices({key: "eodhd"})[key] == later
    # An instrument without a price has no current value
    assert other not in store.current_prices({})


def test_the_current_rate_follows_the_latest_date(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    store.add_rate(fx(as_of=date(2026, 12, 9), rate=Decimal("6.7")))
    store.add_rate(fx(as_of=date(2026, 12, 10), rate=Decimal("6.8")))
    store.add_rate(fx(base="EUR", rate=Decimal("7.46")))

    rates = store.current_rates("frankfurter")

    assert {pair: rate.rate for pair, rate in rates.items()} == {
        ("USD", "DKK"): Decimal("6.8"),
        ("EUR", "DKK"): Decimal("7.46"),
    }


def attempt(subject: str, state: FetchState, **changes: Any) -> FetchAttempt:
    values: dict[str, Any] = {
        "subject": subject,
        "source": "eodhd",
        "attempted_at": NOW,
        "state": state,
    }
    return FetchAttempt(**{**values, **changes})


def test_an_attempt_is_replaced_and_a_failure_keeps_the_last_retrieval(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    answered = NOW - timedelta(days=1)
    store.save_attempt(
        attempt("instrument:1", FetchState.FETCHED, retrieved_at=answered)
    )

    store.save_attempt(
        attempt(
            "instrument:1",
            FetchState.FAILED,
            reason=Reason.TIMEOUT,
            attempted_at=NOW,
            retrieved_at=None,
        )
    )

    (found,) = store.attempts().values()
    assert (found.state, found.reason) == (FetchState.FAILED, Reason.TIMEOUT)
    assert found.attempted_at == NOW
    assert found.retrieved_at == answered

    store.save_attempt(
        attempt(
            "instrument:1",
            FetchState.NOT_FETCHED,
            reason=Reason.RATE_LIMIT,
            retrieved_at=None,
        )
    )
    assert store.attempts()[("instrument:1", "eodhd")].retrieved_at == answered

    # An answer sets it, also an unchanged one
    later = NOW + timedelta(hours=2)
    store.save_attempt(
        attempt("instrument:1", FetchState.UNCHANGED, retrieved_at=later)
    )
    again = store.attempts()[("instrument:1", "eodhd")]
    assert (again.state, again.reason, again.retrieved_at) == (
        FetchState.UNCHANGED,
        None,
        later,
    )


def test_attempts_are_kept_per_subject_and_source(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    store.save_attempt(attempt("instrument:1", FetchState.FETCHED, retrieved_at=NOW))
    store.save_attempt(
        attempt(
            "instrument:1",
            FetchState.FETCHED,
            source="holdings_export",
            retrieved_at=NOW,
        )
    )
    store.save_attempt(
        attempt(
            "fx:USD/DKK",
            FetchState.FAILED,
            source="frankfurter",
            reason=Reason.HTTP_ERROR,
            overrides_hash="abc",
        )
    )

    found = store.attempts()

    assert sorted(found) == [
        ("fx:USD/DKK", "frankfurter"),
        ("instrument:1", "eodhd"),
        ("instrument:1", "holdings_export"),
    ]
    assert found[("fx:USD/DKK", "frankfurter")].overrides_hash == "abc"


def test_symbols_save_and_load(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)
    assert store.symbol(key, "eodhd") is None

    store.save_symbol(key, "eodhd", "SYN.CO", "DKK", "search", NOW)

    found = store.symbol(key, "eodhd")
    assert found is not None
    assert (found.symbol, found.listing_currency, found.origin, found.found_at) == (
        "SYN.CO",
        "DKK",
        "search",
        NOW,
    )
    assert store.symbol(key, "twelvedata") is None
    store.save_symbol(key, "eodhd", "SYN2.CO", "DKK", "search", NOW + timedelta(days=1))
    again = store.symbol(key, "eodhd")
    assert again is not None
    assert again.symbol == "SYN2.CO"


def holding_of(
    connection: psycopg.Connection[Any],
    held: int,
    *,
    as_of: date,
    last_price: Decimal | None = Decimal("160.10"),
    last_price_currency: str | None = "DKK",
    imported_at: datetime = NOW,
    account_id: int | None = None,
    filename: str = "a",
) -> int:
    """A holdings snapshot with one row, linked to the instrument. Returns its id."""
    owner = account_id or insert(connection, "accounts", **account())
    file = insert(
        connection,
        "import_files",
        **import_file(owner, kind="holdings", file_hash=(filename * 64)[:64]),
    )
    shot = insert(
        connection,
        "portfolio_snapshots",
        **snapshot(owner, file, as_of=as_of, imported_at=imported_at),
    )
    insert(
        connection,
        "snapshot_holdings",
        # A price and its currency come together
        **holding(
            shot,
            last_price=last_price,
            last_price_currency=None if last_price is None else last_price_currency,
        ),
    )
    add(
        connection,
        "instrument_links",
        snapshot_id=shot,
        row_number=2,
        instrument_id=held,
    )
    return int(owner)


def test_the_holdings_export_price_comes_from_the_latest_snapshot(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        key = an_instrument(connection)
        owner = holding_of(
            connection, key, as_of=date(2026, 12, 1), last_price=Decimal(1)
        )
        holding_of(
            connection,
            key,
            as_of=date(2026, 12, 9),
            last_price=Decimal("101.2500"),
            last_price_currency="EUR",
            account_id=owner,
            filename="b",
        )

    found = store.holdings_export_price(key)

    assert found is not None
    assert (found.close, found.currency, found.as_of) == (
        Decimal("101.2500"),
        "EUR",
        date(2026, 12, 9),
    )
    assert found.retrieved_at == NOW


def test_the_holdings_export_has_no_price_for_an_unheld_instrument_or_a_missing_price(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        unheld = an_instrument(connection)
        without = int(add(connection, "instruments", **instrument(currency="EUR")))
        holding_of(connection, without, as_of=date(2026, 12, 9), last_price=None)

    assert store.holdings_export_price(unheld) is None
    assert store.holdings_export_price(without) is None


def test_the_targets_are_held_benchmark_and_watchlist_instruments_with_an_exchange(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        held = an_instrument(connection)
        old_held = int(
            add(connection, "instruments", **instrument(isin="DK0000000027"))
        )
        bench = int(add(connection, "instruments", **instrument(isin="DK0000000035")))
        watched = int(
            add(
                connection,
                "instruments",
                **instrument(
                    isin="IE0000000012",
                    mic="XETR",
                    currency="EUR",
                    on_watchlist=True,
                    type="etf",
                ),
            )
        )
        past = int(
            add(
                connection,
                "instruments",
                **instrument(isin="US0000000010", mic=None, exchange_source=None),
            )
        )
        add(
            connection,
            "instruments",
            **instrument(isin="US0000000036", mic="XNYS", currency="USD"),
        )
        owner = holding_of(connection, held, as_of=date(2026, 12, 9))
        # Only the latest snapshot of an account counts as held
        holding_of(
            connection,
            old_held,
            as_of=date(2026, 11, 1),
            account_id=owner,
            filename="c",
        )
        add(connection, "benchmarks", market="XCSE", instrument_id=bench)
        add(connection, "benchmarks", market="XNYS", instrument_id=bench)
        # A past instrument is never a target, even when it is on the watchlist
        add(connection, "benchmarks", market="XNAS", instrument_id=past)
    store.add_price(point(held, as_of=date(2026, 12, 8)))
    store.add_price(point(held, as_of=date(2026, 12, 9), source="holdings_export"))

    found = {t.instrument_id: t for t in store.target_inputs()}

    assert sorted(found) == [held, bench, watched]
    assert found[held] == TargetInput(
        instrument_id=held,
        isin="DK0000000019",
        mic="XCSE",
        currency="DKK",
        name="Synthetic Bank A/S",
        ticker=None,
        held=True,
        benchmark_markets=(),
        on_watchlist=False,
        current_as_of=date(2026, 12, 9),
        # The newest date per source, for the cache rule (REQ-019)
        as_of_by_source={
            "eodhd": date(2026, 12, 8),
            "holdings_export": date(2026, 12, 9),
        },
    )
    assert found[bench].benchmark_markets == ("XCSE", "XNYS")
    assert not found[bench].held
    assert found[watched].on_watchlist
    # The stored type, for the filings rule of spec 038
    assert (found[watched].type, found[held].type) == ("etf", None)
    assert found[watched].current_as_of is None
    assert found[watched].as_of_by_source == {}


# The request budget (T007)

PER_DAY = RateLimit(requests=3, per="day")
PER_MINUTE = RateLimit(requests=2, per="minute")
PER_SECOND = RateLimit(requests=2, per="second")


def count(settings: DatabaseSettings) -> list[tuple[str, datetime, int]]:
    with connected(settings) as connection:
        return connection.execute(
            "select provider, window_start, requests from request_windows "
            "order by provider, window_start"
        ).fetchall()


def test_take_refuses_at_the_limit(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)

    taken = [budget.take("eodhd", PER_DAY, NOW) for _ in range(5)]

    assert taken == [True, True, True, False, False]
    assert count(migrated) == [("eodhd", datetime(2026, 12, 9, tzinfo=UTC), 3)]


def test_each_provider_has_its_own_count(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)
    for _ in range(3):
        budget.take("eodhd", PER_DAY, NOW)

    assert budget.take("twelvedata", PER_DAY, NOW)


@pytest.mark.parametrize(
    ("limit", "next_start"),
    [
        (PER_SECOND, datetime(2026, 12, 9, 20, 15, 30, tzinfo=UTC)),
        (PER_MINUTE, datetime(2026, 12, 9, 20, 16, tzinfo=UTC)),
        (PER_DAY, datetime(2026, 12, 10, tzinfo=UTC)),
    ],
)
def test_a_new_utc_window_starts_empty(
    migrated: DatabaseSettings, limit: RateLimit, next_start: datetime
) -> None:
    budget = PostgresRequestBudget(migrated)
    now = datetime(2026, 12, 9, 20, 15, 29, 400_000, tzinfo=UTC)
    for _ in range(limit.requests):
        assert budget.take("eodhd", limit, now)
    assert not budget.take("eodhd", limit, now)

    assert budget.next_window(limit, now) == next_start
    assert not budget.take("eodhd", limit, next_start - timedelta(microseconds=1))
    assert budget.take("eodhd", limit, next_start)


def test_windows_start_at_whole_utc_boundaries_whatever_the_input_zone(
    migrated: DatabaseSettings,
) -> None:
    budget = PostgresRequestBudget(migrated)
    copenhagen = datetime.fromisoformat(
        "2026-12-10T00:30:00+01:00"
    )  # 23:30 UTC on the 9th

    budget.take("eodhd", PER_DAY, copenhagen)

    assert count(migrated)[0][1] == datetime(2026, 12, 9, tzinfo=UTC)


def test_a_limit_lowered_below_the_count_refuses(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)
    for _ in range(3):
        assert budget.take("eodhd", PER_DAY, NOW)

    assert not budget.take("eodhd", RateLimit(requests=1, per="day"), NOW)
    assert not budget.take("eodhd", RateLimit(requests=3, per="day"), NOW)
    assert count(migrated)[0][2] == 3  # a refusal counts nothing


def test_exhaust_fills_the_window(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)
    budget.take("eodhd", PER_DAY, NOW)

    budget.exhaust("eodhd", PER_DAY, NOW)

    assert count(migrated)[0][2] == 3
    assert not budget.take("eodhd", PER_DAY, NOW)
    # It also fills a window that has no row yet, and never lowers a higher count
    budget.exhaust("twelvedata", PER_DAY, NOW)
    assert not budget.take("twelvedata", PER_DAY, NOW)
    budget.exhaust("eodhd", RateLimit(requests=1, per="day"), NOW)
    assert count(migrated)[0][2] == 3


def test_two_connections_taking_at_once_never_exceed_the_limit(
    migrated: DatabaseSettings,
) -> None:
    limit = RateLimit(requests=15, per="day")

    def worker() -> int:
        budget = PostgresRequestBudget(migrated)
        return sum(budget.take("eodhd", limit, NOW) for _ in range(20))

    with ThreadPoolExecutor(max_workers=4) as pool:
        taken = sum(pool.map(lambda _: worker(), range(4)))

    assert taken == 15
    assert count(migrated)[0][2] == 15


def test_remaining_falls_with_each_take_and_is_zero_after_exhaust(
    migrated: DatabaseSettings,
) -> None:
    budget = PostgresRequestBudget(migrated)

    seen = [budget.remaining("massive", PER_DAY, NOW)]
    for _ in range(3):
        budget.take("massive", PER_DAY, NOW)
        seen.append(budget.remaining("massive", PER_DAY, NOW))

    assert seen == [3, 2, 1, 0]
    assert budget.remaining("eodhd", PER_DAY, NOW) == 3  # its own count
    budget.exhaust("twelvedata", PER_DAY, NOW)
    assert budget.remaining("twelvedata", PER_DAY, NOW) == 0
    # A refused take counts nothing, and a lowered limit never gives a negative number
    assert budget.remaining("massive", RateLimit(requests=1, per="day"), NOW) == 0


def test_remaining_is_full_again_in_the_next_window(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)
    for _ in range(PER_MINUTE.requests):
        budget.take("massive", PER_MINUTE, NOW)
    assert budget.remaining("massive", PER_MINUTE, NOW) == 0

    later = budget.next_window(PER_MINUTE, NOW)

    assert budget.remaining("massive", PER_MINUTE, later) == PER_MINUTE.requests


def test_two_sessions_that_take_at_once_never_take_more_than_the_limit(
    migrated: DatabaseSettings,
) -> None:
    """US3-AS7, SC-002: two commands at once, 12 requests needed, 5 a minute."""
    limit = RateLimit(requests=5, per="minute")

    def run(_: int) -> int:
        budget = PostgresRequestBudget(migrated)
        return sum(budget.take("massive", limit, NOW) for _ in range(6))

    with ThreadPoolExecutor(max_workers=2) as pool:
        taken = sum(pool.map(run, range(2)))

    assert taken == 5
    assert PostgresRequestBudget(migrated).remaining("massive", limit, NOW) == 0
    assert count(migrated)[0][2] == 5


def test_prune_removes_windows_older_than_two_days(migrated: DatabaseSettings) -> None:
    budget = PostgresRequestBudget(migrated)
    for days in (5, 3, 2, 1, 0):
        budget.take("eodhd", PER_DAY, NOW - timedelta(days=days))

    budget.prune(NOW)

    kept = [start for _, start, _ in count(migrated)]
    # The window of 7 December began more than 2 days before `NOW`
    assert kept == [
        datetime(2026, 12, 8, tzinfo=UTC),
        datetime(2026, 12, 9, tzinfo=UTC),
    ]


def test_past_inputs_are_the_instruments_with_a_transaction_and_no_holding(
    migrated: DatabaseSettings,
) -> None:
    # Spec 034, REQ-014: sold instruments get a split list
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        held = an_instrument(connection)
        sold = int(add(connection, "instruments", **instrument(isin="DK0000000027")))
        no_market = int(
            add(
                connection,
                "instruments",
                **instrument(isin="US0000000010", mic=None, exchange_source=None),
            )
        )
        owner = holding_of(connection, held, as_of=date(2026, 12, 9))
        imported = insert(
            connection, "import_files", **import_file(owner, file_hash="b" * 64)
        )
        for number, (found, on) in enumerate(
            (
                (held, date(2026, 5, 1)),
                (sold, date(2026, 3, 2)),
                (sold, date(2026, 6, 2)),
                (no_market, date(2026, 6, 2)),
            ),
            start=1,
        ):
            row = insert(
                connection,
                "transactions",
                **transaction(
                    owner,
                    imported,
                    row_number=number,
                    dedup_key=f"k{number}",
                    broker_txn_id=f"k{number}",
                    trade_date=on,
                ),
            )
            add(
                connection,
                "instrument_links",
                transaction_id=row,
                instrument_id=found,
            )
    store.add_price(point(sold, as_of=date(2026, 6, 1)))

    (past,) = store.past_inputs()

    assert (past.instrument_id, past.held, past.last_moved) == (
        sold,
        False,
        date(2026, 6, 2),
    )
    assert past.as_of_by_source == {"eodhd": date(2026, 6, 1)}
