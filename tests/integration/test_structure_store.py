"""Migration 0006 and the structure store on a real PostgreSQL (spec 021, NFR-055).

Every instrument, ISIN and price is made up.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.application.structure import StructureRow
from agentic_investment_research.domain.structure import (
    MarketState,
    PriceZone,
    StructureParameters,
    StructureReason,
    StructureResult,
    SwingPoint,
    structure_parameters_key,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from agentic_investment_research.infrastructure.database.structure import (
    PostgresStructureStore,
)
from tests.integration.test_instrument_store import add, instrument, refused
from tests.integration.test_ledger import NOW, Query, connected, upgrade_to

PARAMETERS = StructureParameters(
    min_sessions=60,
    left_bars=5,
    right_bars=5,
    equal_tolerance_pct=Decimal("1.0"),
    swing_comparisons=1,
    range_min_touches=2,
    range_min_width_pct=Decimal("3.0"),
    zone_width_pct=Decimal("1.5"),
    zone_min_touches=2,
    strong_min_touches=3,
    strong_max_age_sessions=120,
)
KEY = structure_parameters_key(PARAMETERS)
DAY = date(2026, 12, 10)
# More digits than a float holds
PRICE = Decimal("101.0000000000000000000000000001")
POINT = SwingPoint(
    "low", date(2026, 11, 2), PRICE, date(2026, 11, 9), label="equal_low"
)
ZONE = PriceZone(PRICE, PRICE, (POINT, POINT), "support", POINT.confirmed, "strong")
RESULTS = (
    StructureResult("swings", (POINT,)),
    StructureResult(
        "market_state",
        MarketState("range", DAY, (POINT.session,), top=PRICE * 2, bottom=PRICE),
    ),
    StructureResult("zones", (ZONE,)),
)


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def an_instrument(db: DatabaseSettings) -> int:
    with connected(db) as connection:
        return int(add(connection, "instruments", **instrument()))


def row(owner: int, result: StructureResult = RESULTS[0], **changes: Any) -> Any:
    values: dict[str, Any] = {
        "instrument_id": owner,
        "as_of": DAY,
        "result": result,
        "parameters": PARAMETERS,
        "source_series": {"provider": "eodhd", "adjustment": "split"},
        "series_key": "a" * 64,
        "computed_at": NOW,
    }
    return StructureRow(**{**values, **changes})


def current(store: PostgresStructureStore, **changes: Any) -> dict[str, StructureRow]:
    arguments = {"adjusted": True, "parameters_key": KEY, **changes}
    return {each.result.kind: each for each in store.current_structure(**arguments)}


def test_migration_0006_applies_on_slice_5_rows(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0005")
    an_instrument(settings)

    prepare_database(settings)

    assert query(settings.name, "table alembic_version") == [("0010",)]
    assert query(settings.name, "select count(*) from instruments") == [(1,)]
    assert query(settings.name, "select count(*) from structure_results") == [(0,)]


def test_each_result_comes_back_with_its_exact_decimals(
    migrated: DatabaseSettings, query: Query
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    rows = [row(owner, result) for result in RESULTS]

    assert store.add_structure_results(rows) == 3

    found = current(store)
    assert {kind: found[kind] for kind in found} == {
        each.result.kind: each for each in rows
    }
    # A price is stored as a string, never as a JSON number
    assert query(
        migrated.name,
        "select jsonb_typeof(content->0->'price'), content->0->>'price' "
        "from structure_results where kind = 'swings'",
    ) == [("string", str(PRICE))]


def test_an_unavailable_result_has_no_content_in_sql(
    migrated: DatabaseSettings, query: Query
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    result = StructureResult(
        "swings",
        reason=StructureReason.INSUFFICIENT_HISTORY,
        needed=60,
        available=59,
    )

    store.add_structure_results([row(owner, result)])

    assert query(
        migrated.name,
        "select status, content is null, needed, available from structure_results",
    ) == [("unavailable", True, 60, 59)]
    assert current(store)["swings"].result == result


def test_the_same_result_is_stored_once(
    migrated: DatabaseSettings, query: Query
) -> None:
    # US4-AS1, REQ-012
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    rows = [row(owner, result) for result in RESULTS]
    store.add_structure_results(rows)
    before = query(migrated.name, "select * from structure_results order by id")

    again = [replace(each, computed_at=NOW + timedelta(days=1)) for each in rows]

    assert store.add_structure_results(again) == 0
    assert query(migrated.name, "select * from structure_results order by id") == before


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "patterns"},
        {"status": "maybe"},
        {"status": "unavailable", "reason": "because", "content": None},
        {"content": None},  # `ok` without content
        {"reason": "no_history"},  # `ok` with a reason
        {"status": "unavailable", "reason": "no_history"},  # with content
        {"status": "unavailable", "content": None},  # no reason
        {"needed": 60, "available": 59},  # counts without a short history
        {"status": "unavailable", "content": None, "reason": "insufficient_history"},
        {
            "status": "unavailable",
            "content": None,
            "reason": "insufficient_history",
            "needed": 60,
        },
        {"series_key": "short"},
    ],
)
def test_each_check_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    owner = an_instrument(migrated)
    values: dict[str, Any] = {
        "instrument_id": owner,
        "as_of": DAY,
        "kind": "swings",
        "status": "ok",
        "parameters": Jsonb({}),
        "parameters_key": "{}",
        "content": Jsonb([]),
        "source_series": Jsonb({}),
        "series_key": "a" * 64,
        "computed_at": NOW,
        **bad,
    }

    with connected(migrated) as connection, pytest.raises(errors.CheckViolation):
        add(connection, "structure_results", **values)


@pytest.mark.parametrize(
    "statement",
    [
        "update structure_results set series_key = series_key",
        "delete from structure_results",
        "truncate structure_results",
    ],
)
def test_stored_results_are_never_changed_or_deleted(
    migrated: DatabaseSettings, statement: str
) -> None:
    owner = an_instrument(migrated)
    PostgresStructureStore(migrated).add_structure_results([row(owner)])

    with connected(migrated) as connection:
        assert "cannot be changed" in str(refused(connection, statement))


def test_the_current_result_is_the_newest_as_of_then_the_latest_computed(
    migrated: DatabaseSettings,
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    later = NOW + timedelta(hours=1)
    store.add_structure_results(
        [
            row(owner, as_of=DAY - timedelta(days=1), computed_at=later),
            row(owner, series_key="b" * 64),
            row(owner, series_key="c" * 64, computed_at=later),
        ]
    )

    found = current(store)["swings"]

    assert (found.as_of, found.series_key) == (DAY, "c" * 64)
    assert found.computed_at == later
    assert found.computed_at.tzinfo is not None


def test_the_current_result_matches_the_adjustment_and_the_settings(
    migrated: DatabaseSettings,
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    other = replace(PARAMETERS, zone_width_pct=Decimal("2.5"))
    off = StructureResult("swings", reason=StructureReason.ADJUSTMENT_OFF)
    later = datetime(2027, 1, 1, tzinfo=UTC)
    store.add_structure_results(
        [
            row(owner),
            row(owner, parameters=other, computed_at=later),
            row(
                owner,
                off,
                source_series={"provider": "eodhd", "adjustment": "none"},
                series_key="d" * 64,
                computed_at=later,
            ),
        ]
    )

    # A setting changed and then changed back: the result of the current settings
    assert current(store)["swings"].parameters == PARAMETERS
    changed = current(store, parameters_key=structure_parameters_key(other))
    assert changed["swings"].parameters == other
    assert current(store, adjusted=False)["swings"].result == off
