"""Migration 0005 and the price history store on a real PostgreSQL (spec 013, NFR-055).

Every instrument, ISIN, price and split is made up. ISINs have valid check digits.
"""

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.test_instrument_store import add, instrument, refused
from tests.integration.test_ledger import NOW, Query, connected, upgrade_to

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
    "split_lists": {"id", "instrument_id", "source", "retrieved_at", "content_key"},
    "split_events": {"split_list_id", "ex_date", "ratio_new", "ratio_old"},
    "price_histories": {
        "instrument_id",
        "source",
        "state",
        "reason",
        "oldest",
        "newest",
        "sessions",
        "asked_from",
        "split_list_id",
        "splits_checked_at",
        "updated_at",
    },
    "indicator_values": {
        "id",
        "instrument_id",
        "as_of",
        "name",
        "component",
        "parameters",
        "parameters_key",
        "status",
        "reason",
        "needed",
        "available",
        "value",
        "source_series",
        "series_key",
        "computed_at",
    },
}


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def key_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def price(instrument_id: int, **changes: Any) -> dict[str, Any]:
    """The columns of a price point, as a base for rows."""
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
        "high": None,
        "low": None,
        "volume_adjusted": False,
        **changes,
    }


def split_list(instrument_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "instrument_id": instrument_id,
        "source": "eodhd",
        "retrieved_at": NOW,
        "content_key": key_of("none"),
        **changes,
    }


def history(instrument_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "instrument_id": instrument_id,
        "source": "eodhd",
        "state": "complete",
        "reason": None,
        "oldest": date(2025, 12, 11),
        "newest": date(2026, 12, 10),
        "sessions": 260,
        "asked_from": date(2025, 12, 11),
        "split_list_id": None,
        "splits_checked_at": None,
        "updated_at": NOW,
        **changes,
    }


def indicator(instrument_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "instrument_id": instrument_id,
        "as_of": date(2026, 12, 10),
        "name": "sma",
        "component": "",
        "parameters": Jsonb({"period": 20}),
        "parameters_key": '{"period":20}',
        "status": "ok",
        "reason": None,
        "needed": None,
        "available": None,
        "value": Decimal("148.785"),
        "source_series": Jsonb({"provider": "eodhd", "adjustment": "split"}),
        "series_key": key_of("series"),
        "computed_at": NOW,
        **changes,
    }


def an_instrument(connection: psycopg.Connection[Any]) -> int:
    return int(add(connection, "instruments", **instrument()))


# Migration 0005 (T005)


def test_migration_0005_applies_on_slice_4_rows_and_sets_volume_adjusted(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0004")
    with connected(settings) as connection:
        owner = an_instrument(connection)
        # Rows as slice 4 stored them, with no high, low or `volume_adjusted`
        for source, volume in (
            ("eodhd", 5),
            ("twelvedata", 6),
            ("holdings_export", None),
        ):
            add(
                connection,
                "price_points",
                instrument_id=owner,
                as_of=date(2026, 12, 10),
                close=Decimal("101.25"),
                volume=volume,
                currency="DKK",
                adjusted=False,
                source=source,
                retrieved_at=NOW,
                published_at=NOW,
            )
    assert query(settings.name, "table alembic_version") == [("0004",)]

    prepare_database(settings)

    assert query(settings.name, "table alembic_version") == [("0005",)]
    assert query(
        settings.name,
        "select source, volume_adjusted, high, low, close, volume "
        "from price_points order by source",
    ) == [
        ("eodhd", True, None, None, Decimal("101.25"), 5),
        ("holdings_export", False, None, None, Decimal("101.25"), None),
        ("twelvedata", False, None, None, Decimal("101.25"), 6),
    ]
    # The rows are still append-only after the one backfill of the column
    with connected(settings) as connection:
        error = refused(connection, "update price_points set close = 1")
        assert "cannot be changed" in str(error)


@pytest.mark.parametrize("table", sorted(COLUMNS))
def test_the_tables_have_exactly_the_planned_columns(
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
        {"high": Decimal(0)},
        {"high": Decimal("-1")},
        {"high": Decimal("NaN")},
        {"low": Decimal(0)},
        {"low": Decimal("Infinity")},
        {"high": Decimal("100"), "low": Decimal("101")},  # high below low
        {"high": Decimal("101"), "low": Decimal("100")},  # close above high
        {"high": Decimal("103"), "low": Decimal("102")},  # close below low
        {"high": Decimal("101")},
        {"low": Decimal("102")},
        {"volume_adjusted": None},
    ],
)
def test_each_new_check_of_price_points_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "price_points", **price(owner, **bad))


def test_a_bar_with_a_high_and_a_low_around_the_close_is_accepted(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(
            connection,
            "price_points",
            **price(
                owner, high=Decimal("102"), low=Decimal("100"), volume_adjusted=True
            ),
        )
        add(
            connection,
            "price_points",
            **price(
                owner,
                as_of=date(2026, 12, 9),
                high=Decimal("101.25"),
                low=Decimal("101.25"),
            ),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"high": Decimal("102")},
        {"low": Decimal("100")},
        {"volume_adjusted": True},
    ],
)
def test_a_bar_that_differs_in_high_low_or_volume_adjusted_is_a_new_row(
    migrated: DatabaseSettings, changes: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(connection, "price_points", **price(owner))

        add(connection, "price_points", **price(owner, **changes))

        assert connection.execute("select count(*) from price_points").fetchone() == (
            2,
        )


def test_the_same_bar_twice_is_refused_by_the_unique_key(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        bar = price(owner, high=Decimal("102"), low=Decimal("100"), volume=5)
        add(connection, "price_points", **bar)

        with pytest.raises(errors.UniqueViolation):
            add(
                connection,
                "price_points",
                **{**bar, "retrieved_at": datetime.now(UTC)},
            )


@pytest.mark.parametrize(
    "bad",
    [
        {"source": ""},
        {"content_key": "abc"},
        {"content_key": key_of("x").upper()},
        {"instrument_id": 999_999},
    ],
)
def test_each_check_of_split_lists_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        row = split_list(owner)
        row.update(bad)
        with pytest.raises(
            (errors.CheckViolation, errors.ForeignKeyViolation, errors.NotNullViolation)
        ):
            add(connection, "split_lists", **row)


def test_a_split_list_is_kept_once_per_instrument_source_and_content(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(connection, "split_lists", **split_list(owner))

        add(connection, "split_lists", **split_list(owner, content_key=key_of("other")))
        add(connection, "split_lists", **split_list(owner, source="twelvedata"))
        with pytest.raises(errors.UniqueViolation):
            add(
                connection,
                "split_lists",
                **split_list(owner, retrieved_at=datetime.now(UTC)),
            )


@pytest.mark.parametrize(
    "bad",
    [
        {"ratio_new": Decimal(0)},
        {"ratio_old": Decimal(0)},
        {"ratio_new": Decimal("-2")},
        {"ratio_old": Decimal("-1")},
        {"ratio_new": Decimal("NaN")},
        {"ratio_old": Decimal("Infinity")},
        {"ratio_new": None},
    ],
)
def test_each_check_of_split_events_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        listed = add(connection, "split_lists", **split_list(owner))
        row = {
            "split_list_id": listed,
            "ex_date": date(2026, 7, 24),
            "ratio_new": Decimal("2"),
            "ratio_old": Decimal("1"),
            **bad,
        }
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "split_events", **row)


def test_split_events_keep_exact_non_standard_ratios_once_per_ex_date(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        listed = add(connection, "split_lists", **split_list(owner))
        add(
            connection,
            "split_events",
            split_list_id=listed,
            ex_date=date(2026, 7, 24),
            ratio_new=Decimal("104.000000"),
            ratio_old=Decimal("100.000000"),
        )

        with pytest.raises(errors.UniqueViolation):
            add(
                connection,
                "split_events",
                split_list_id=listed,
                ex_date=date(2026, 7, 24),
                ratio_new=Decimal("2"),
                ratio_old=Decimal("1"),
            )
        assert connection.execute(
            "select ratio_new, ratio_old from split_events"
        ).fetchall() == [(Decimal("104.000000"), Decimal("100.000000"))]


@pytest.mark.parametrize(
    "bad",
    [
        {"state": "done"},
        {"reason": "other"},
        {"sessions": -1},
        {"source": ""},
        {"oldest": date(2026, 12, 11), "newest": date(2026, 12, 10)},
        {"updated_at": None},
        {"sessions": None},
    ],
)
def test_each_check_of_price_histories_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "price_histories", **history(owner, **bad))


def test_a_history_state_is_kept_once_per_instrument_and_source_and_can_change(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(connection, "price_histories", **history(owner))
        add(connection, "price_histories", **history(owner, source="twelvedata"))

        with pytest.raises(errors.UniqueViolation):
            add(connection, "price_histories", **history(owner))
        connection.execute("update price_histories set state = 'limited'")


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "stochastic"},
        {"component": "other"},
        {"status": "unknown"},
        {"reason": "other", "status": "unavailable", "value": None},
        {"series_key": "abc"},
        {"needed": 20},  # needed goes with available
        {"needed": -1, "available": 1},
        {"value": Decimal("NaN")},
        {"value": Decimal("Infinity")},
        {"parameters": None},
        {"source_series": None},
        {"computed_at": None},
    ],
)
def test_each_check_of_indicator_values_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "indicator_values", **indicator(owner, **bad))


@pytest.mark.parametrize(
    "bad",
    [
        # An ok value has a number and no reason
        {"status": "ok", "value": None},
        {"status": "ok", "value": Decimal(1), "reason": "no_history"},
        {"status": "ok", "value": None, "reason": "no_history"},
        # An unavailable value has a reason and no number, not even 0 (US4-AS9)
        {"status": "unavailable", "value": Decimal(0), "reason": "no_history"},
        {"status": "unavailable", "value": Decimal("148.785"), "reason": "no_history"},
        {"status": "unavailable", "value": None, "reason": None},
        {"status": "unavailable", "value": Decimal(0), "reason": None},
    ],
)
def test_the_status_of_an_indicator_value_must_match_its_value_and_reason(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        with pytest.raises(errors.CheckViolation, match="status_matches_value"):
            add(connection, "indicator_values", **indicator(owner, **bad))


def test_valid_indicator_values_are_accepted_and_keep_their_exact_decimals(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(connection, "indicator_values", **indicator(owner))
        add(
            connection,
            "indicator_values",
            **indicator(
                owner,
                parameters=Jsonb({"period": 200}),
                parameters_key='{"period":200}',
                status="unavailable",
                reason="insufficient_history",
                value=None,
                needed=200,
                available=199,
            ),
        )
        add(
            connection,
            "indicator_values",
            **indicator(owner, name="macd", component="line", value=Decimal("-0.5")),
        )

        assert connection.execute(
            "select value from indicator_values where name = 'sma' and status = 'ok'"
        ).fetchone() == (Decimal("148.785"),)


def test_an_indicator_value_is_kept_once_per_its_inputs(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        add(connection, "indicator_values", **indicator(owner))

        add(
            connection, "indicator_values", **indicator(owner, series_key=key_of("new"))
        )
        add(connection, "indicator_values", **indicator(owner, as_of=date(2026, 12, 9)))
        add(
            connection,
            "indicator_values",
            **indicator(owner, parameters_key='{"period":21}'),
        )
        add(connection, "indicator_values", **indicator(owner, component="line"))
        with pytest.raises(errors.UniqueViolation):
            add(
                connection,
                "indicator_values",
                **indicator(owner, computed_at=datetime.now(UTC), value=Decimal("1")),
            )


def test_attempts_may_name_a_history_and_a_split_list(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        for subject in ("history:7", "splits:7", "instrument:7", "fx:USD/DKK"):
            add(
                connection,
                "fetch_attempts",
                subject=subject,
                source="eodhd",
                attempted_at=NOW,
                state="fetched",
            )
        for subject in ("history:x", "splits:", "bars:7", "history:7:1"):
            with pytest.raises(errors.CheckViolation):
                add(
                    connection,
                    "fetch_attempts",
                    subject=subject,
                    source="eodhd",
                    attempted_at=NOW,
                    state="fetched",
                )


@pytest.mark.parametrize("table", ["split_lists", "split_events", "indicator_values"])
def test_the_trigger_refuses_update_delete_and_truncate(
    migrated: DatabaseSettings, table: str
) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        listed = add(connection, "split_lists", **split_list(owner))
        if table == "split_events":
            add(
                connection,
                table,
                split_list_id=listed,
                ex_date=date(2026, 7, 24),
                ratio_new=Decimal("2"),
                ratio_old=Decimal("1"),
            )
            column, value = "ratio_new", "1"
        elif table == "indicator_values":
            add(connection, table, **indicator(owner))
            column, value = "value", "1"
        else:
            column, value = "source", "'x'"
        for statement in (
            f"update {table} set {column} = {value}",
            f"delete from {table}",
            f"truncate {table}",
        ):
            error = str(refused(connection, statement))
            # A list that events point to cannot be truncated at all, which also holds
            # it: PostgreSQL says so before the trigger runs
            referenced = "cannot truncate a table referenced" in error
            assert "cannot be changed" in error or (
                referenced and statement.startswith("truncate")
            ), statement
        assert connection.execute(f"select count(*) from {table}").fetchone() == (1,)


def test_a_stored_unavailable_value_has_no_number(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        for number, reason in enumerate(
            ("no_history", "splits_pending", "no_benchmark", "own_benchmark")
        ):
            add(
                connection,
                "indicator_values",
                **indicator(
                    owner,
                    parameters_key=f'{{"period":{number}}}',
                    status="unavailable",
                    reason=reason,
                    value=None,
                ),
            )

        assert connection.execute(
            "select count(*) from indicator_values "
            "where status = 'unavailable' and value is not null"
        ).fetchone() == (0,)


# The stores (T006)


from agentic_investment_research.application.price_history import (  # noqa: E402
    IndicatorRow,
    StoredHistory,
)
from agentic_investment_research.domain.market_data import (  # noqa: E402
    PricePoint,
    Reason,
)
from agentic_investment_research.domain.technicals import (  # noqa: E402
    HistoryState,
    IndicatorResult,
    SplitEvent,
    Unavailable,
)
from agentic_investment_research.infrastructure.database.market_data import (  # noqa: E402
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.price_history import (  # noqa: E402
    PostgresPriceHistoryStore,
)


def bar(instrument_id: int, as_of: date, **changes: Any) -> PricePoint:
    values: dict[str, Any] = {
        "instrument_id": instrument_id,
        "as_of": as_of,
        "close": Decimal("101.25"),
        "volume": 12_000,
        "currency": "DKK",
        "adjusted": False,
        "source": "eodhd",
        "retrieved_at": NOW,
        "published_at": NOW,
        "high": Decimal("102.50"),
        "low": Decimal("100.10"),
        "volume_adjusted": True,
    }
    return PricePoint(**{**values, **changes})


def test_bars_make_a_round_trip_with_exact_decimals(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    sent = [
        bar(
            owner, date(2026, 12, 9), close=Decimal("101.250"), high=Decimal("102.5000")
        ),
        bar(owner, date(2026, 12, 10), volume=None, high=None, low=None),
    ]

    assert store.add_bars(sent) == 2

    found = store.bars(owner, "eodhd", None)
    assert [(b.as_of, b.close, b.high, b.low, b.volume) for b in found] == [
        (
            date(2026, 12, 9),
            Decimal("101.25"),
            Decimal("102.5"),
            Decimal("100.10"),
            12_000,
        ),
        (date(2026, 12, 10), Decimal("101.25"), None, None, None),
    ]
    # The digits are kept as received
    assert str(found[0].close) == "101.250"
    assert str(found[0].high) == "102.5000"
    assert found[0] == sent[0]
    assert found[1] == sent[1]
    assert found[0].volume_adjusted is True


def test_the_same_bar_twice_adds_one_row(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    first = [bar(owner, date(2026, 12, 10)), bar(owner, date(2026, 12, 9))]

    assert store.add_bars(first) == 2
    again = [replace_time(each, NOW + timedelta(days=1)) for each in first]
    assert store.add_bars(again) == 0
    assert store.add_bars([*again, bar(owner, date(2026, 12, 8))]) == 1

    with connected(migrated) as connection:
        assert connection.execute("select count(*) from price_points").fetchone() == (
            3,
        )
    assert store.add_bars([]) == 0


def replace_time(point: PricePoint, when: datetime) -> PricePoint:
    from dataclasses import replace

    return replace(point, retrieved_at=when)


def test_bars_returns_the_latest_retrieval_per_date_and_never_a_snapshot_price(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    day = date(2026, 12, 10)
    store.add_bars(
        [
            bar(owner, day, volume=5_000, retrieved_at=NOW),
            # A later answer: the provider rewrote the volume after a split
            bar(owner, day, volume=10_000, retrieved_at=NOW + timedelta(days=1)),
            bar(owner, date(2026, 12, 9), volume=7_000, retrieved_at=NOW),
            bar(owner, day, source="twelvedata", volume=1, volume_adjusted=False),
            bar(owner, day, source="holdings_export", volume=None, high=None, low=None),
        ]
    )

    found = store.bars(owner, "eodhd", None)

    assert [(b.as_of, b.volume) for b in found] == [
        (date(2026, 12, 9), 7_000),
        (day, 10_000),
    ]
    assert [(b.as_of, b.source) for b in store.bars(owner, "twelvedata", None)] == [
        (day, "twelvedata")
    ]
    # A snapshot price is not a bar, even when asked for by its source name
    assert store.bars(owner, "holdings_export", None) == ()
    assert store.bars(owner, "frankfurter", None) == ()


def test_bars_since_a_date_leaves_out_older_ones(migrated: DatabaseSettings) -> None:
    store = PostgresMarketDataStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
        other = int(add(connection, "instruments", **instrument(isin="DK0000000027")))
    store.add_bars([bar(owner, date(2026, 12, n)) for n in (7, 8, 9, 10)])
    store.add_bars([bar(other, date(2026, 12, 10))])

    found = store.bars(owner, "eodhd", date(2026, 12, 9))

    assert [b.as_of for b in found] == [date(2026, 12, 9), date(2026, 12, 10)]
    assert {b.instrument_id for b in found} == {owner}


def test_an_unchanged_split_list_adds_no_list_and_returns_the_existing_id(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    events = [
        SplitEvent(date(2026, 7, 24), Decimal("2.000000"), Decimal("1.000000")),
        SplitEvent(date(2026, 2, 19), Decimal("1"), Decimal("4")),
    ]

    first = store.add_split_list(owner, "eodhd", events, NOW)
    again = store.add_split_list(owner, "eodhd", events[::-1], NOW + timedelta(days=1))

    assert again == first
    with connected(migrated) as connection:
        assert connection.execute("select count(*) from split_lists").fetchone() == (1,)
        assert connection.execute("select count(*) from split_events").fetchone() == (
            2,
        )
    found = store.split_list(first)
    assert found is not None
    assert found.retrieved_at == NOW  # the first retrieval is kept
    assert found.events == (
        SplitEvent(date(2026, 2, 19), Decimal("1"), Decimal("4")),
        SplitEvent(date(2026, 7, 24), Decimal("2.000000"), Decimal("1.000000")),
    )
    assert str(found.events[1].new) == "2.000000"


def test_a_changed_split_list_adds_a_new_list_and_keeps_the_old_one(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    reverse = SplitEvent(date(2026, 2, 19), Decimal("1"), Decimal("4"))
    forward = SplitEvent(date(2026, 7, 24), Decimal("2"), Decimal("1"))

    first = store.add_split_list(owner, "eodhd", [reverse], NOW)
    second = store.add_split_list(owner, "eodhd", [reverse, forward], NOW)
    other_source = store.add_split_list(owner, "twelvedata", [reverse], NOW)

    assert len({first, second, other_source}) == 3
    old, new = store.split_list(first), store.split_list(second)
    assert old is not None and new is not None
    assert old.events == (reverse,)
    assert new.events == (reverse, forward)
    assert store.split_list(999_999) is None


def test_an_empty_split_list_is_stored_once_and_has_no_events(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)

    first = store.add_split_list(owner, "eodhd", [], NOW)

    assert store.add_split_list(owner, "eodhd", [], NOW) == first
    found = store.split_list(first)
    assert found is not None
    assert found.events == ()
    # A list that gains an event is another list
    added = SplitEvent(date(2026, 7, 24), Decimal("2"), Decimal("1"))
    assert store.add_split_list(owner, "eodhd", [added], NOW) != first


def test_history_states_are_inserted_and_replaced(migrated: DatabaseSettings) -> None:
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    listed = store.add_split_list(owner, "eodhd", [], NOW)
    state = StoredHistory(
        instrument_id=owner,
        source="eodhd",
        state=HistoryState.LIMITED,
        reason=None,
        oldest=date(2025, 12, 22),
        newest=date(2026, 12, 10),
        sessions=249,
        asked_from=date(2025, 12, 11),
        split_list_id=listed,
        splits_checked_at=NOW,
        updated_at=NOW,
    )

    assert store.history_states() == {}
    store.save_history_state(state)
    assert store.history_states() == {(owner, "eodhd"): state}

    later = StoredHistory(
        instrument_id=owner,
        source="eodhd",
        state=HistoryState.FAILED,
        reason=Reason.RATE_LIMIT,
        oldest=None,
        newest=None,
        sessions=0,
        asked_from=None,
        split_list_id=None,
        splits_checked_at=None,
        updated_at=NOW + timedelta(days=1),
    )
    store.save_history_state(later)
    store.save_history_state(
        StoredHistory(**{**vars(state), "source": "twelvedata"})  # type: ignore[arg-type]
    )

    found = store.history_states()
    assert found[(owner, "eodhd")] == later
    assert found[(owner, "twelvedata")].sessions == 249
    assert len(found) == 2


# Indicator values (T020)


def value_row(
    instrument_id: int,
    *,
    as_of: date = date(2026, 12, 10),
    value: str | None = "10",
    series: str = "a",
    computed_at: datetime = NOW,
    period: int = 14,
    adjustment: str = "split",
) -> IndicatorRow:
    result = (
        IndicatorResult("rsi", (("period", period),), value=Decimal(value))
        if value is not None
        else IndicatorResult(
            "rsi",
            (("period", period),),
            reason=Unavailable.INSUFFICIENT_HISTORY,
            needed=15,
            available=3,
        )
    )
    return IndicatorRow(
        instrument_id=instrument_id,
        as_of=as_of,
        result=result,
        source_series={"provider": "eodhd", "adjustment": adjustment},
        series_key=hashlib.sha256(series.encode()).hexdigest(),
        computed_at=computed_at,
    )


def test_an_indicator_value_is_stored_once_per_series(
    migrated: DatabaseSettings,
) -> None:
    # US6-AS1: the same value again adds nothing
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)

    first = store.add_indicator_values([value_row(owner), value_row(owner, period=10)])
    again = store.add_indicator_values(
        [value_row(owner, computed_at=NOW + timedelta(days=1))]
    )

    assert (first, again) == (2, 0)
    with connected(migrated) as connection:
        assert connection.execute(
            "select count(*) from indicator_values"
        ).fetchone() == (2,)


def test_the_current_value_is_the_newest_as_of_then_the_latest_computed(
    migrated: DatabaseSettings,
) -> None:
    # REQ-016 and US6-AS3: a new series for the same date follows the older one
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    store.add_indicator_values(
        [
            value_row(owner, as_of=date(2026, 12, 9), value="1", series="old-day"),
            value_row(owner, value="2", series="before-split"),
            value_row(
                owner,
                value="3",
                series="after-split",
                computed_at=NOW + timedelta(days=1),
            ),
            value_row(owner, value="4", series="other-period", period=10),
        ]
    )

    current = store.current_indicators(adjusted=True)

    by_period = {dict(row.result.parameters)["period"]: row for row in current}
    assert set(by_period) == {10, 14}
    assert by_period[14].result.value == Decimal("3")
    assert by_period[14].series_key == hashlib.sha256(b"after-split").hexdigest()
    assert by_period[14].as_of == date(2026, 12, 10)
    assert by_period[14].source_series["provider"] == "eodhd"
    assert by_period[10].result.value == Decimal("4")
    with connected(migrated) as connection:
        assert connection.execute(
            "select count(*) from indicator_values"
        ).fetchone() == (4,)  # the older ones are kept


def test_the_current_value_follows_the_current_adjusted_prices_setting(
    migrated: DatabaseSettings,
) -> None:
    # REQ-016: adjusted on, off, then on again within one day
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    store.add_indicator_values(
        [value_row(owner, value="1", series="adjusted", adjustment="split")]
    )
    store.add_indicator_values(
        [
            value_row(
                owner,
                value="2",
                series="raw",
                adjustment="none",
                computed_at=NOW + timedelta(hours=1),
            )
        ]
    )

    (on_again,) = store.current_indicators(adjusted=True)
    (off,) = store.current_indicators(adjusted=False)

    assert on_again.result.value == Decimal("1")
    assert on_again.source_series["adjustment"] == "split"
    assert off.result.value == Decimal("2")
    assert off.source_series["adjustment"] == "none"


def test_an_unavailable_value_is_read_back_with_its_reason_and_no_number(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresPriceHistoryStore(migrated)
    with connected(migrated) as connection:
        owner = an_instrument(connection)
    store.add_indicator_values([value_row(owner, value=None)])

    (row,) = store.current_indicators(adjusted=True)

    assert row.result.value is None
    assert row.result.status == "unavailable"
    assert (row.result.reason, row.result.needed, row.result.available) == (
        Unavailable.INSUFFICIENT_HISTORY,
        15,
        3,
    )
