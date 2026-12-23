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
from agentic_investment_research.domain.zone_strength import (
    CountedTouch,
    StrengthReason,
    ZoneAssessment,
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
    strong_min_gap_sessions=10,
    strong_break_margin_pct=Decimal("1.0"),
    strong_rejection_sessions=10,
    strong_rejection_min_atr=Decimal("2.0"),
    strong_atr_sessions=14,
)
KEY = structure_parameters_key(PARAMETERS)
DAY = date(2026, 12, 10)
# More digits than a float holds
PRICE = Decimal("101.0000000000000000000000000001")
POINT = SwingPoint(
    "low", date(2026, 11, 2), PRICE, date(2026, 11, 9), label="equal_low"
)
# More digits than a float holds, a known rejection and an unknown one (spec 032)
REJECTION = Decimal("2.5000000000000000000000000000001")
ASSESSMENT = ZoneAssessment(
    last_break=date(2026, 10, 14),
    counted=(
        CountedTouch(date(2026, 11, 2), REJECTION),
        CountedTouch(date(2026, 11, 20), None),
    ),
    typical_rejection=REJECTION,
    reasons=(),
)
ZONE = PriceZone(
    PRICE, PRICE, (POINT, POINT), "support", POINT.confirmed, "strong", ASSESSMENT
)
NOT_STRONG = PriceZone(
    PRICE,
    PRICE,
    (POINT,),
    "support",
    POINT.confirmed,
    None,
    ZoneAssessment(None, (), None, (StrengthReason.TOO_FEW_TOUCHES,)),
)
RESULTS = (
    StructureResult("swings", (POINT,)),
    StructureResult(
        "market_state",
        MarketState("range", DAY, (POINT.session,), top=PRICE * 2, bottom=PRICE),
    ),
    StructureResult("zones", (ZONE, NOT_STRONG)),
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


# Spec 032: the assessment is stored inside the zone, and the old shape stays readable


def test_the_assessment_is_stored_as_text_and_null_never_as_a_json_number(
    migrated: DatabaseSettings, query: Query
) -> None:
    owner = an_instrument(migrated)
    PostgresStructureStore(migrated).add_structure_results([row(owner, RESULTS[2])])

    assert query(
        migrated.name,
        "select content->0->'assessment'->>'last_break', "
        "jsonb_typeof(content->0->'assessment'->'counted'->0->'rejection'), "
        "content->0->'assessment'->'counted'->0->>'rejection', "
        "jsonb_typeof(content->0->'assessment'->'counted'->1->'rejection'), "
        "content->0->'assessment'->>'typical_rejection', "
        "content->0->'assessment'->'reasons', "
        "content->1->'assessment'->'reasons', "
        "jsonb_typeof(content->1->'assessment'->'last_break') "
        "from structure_results where kind = 'zones'",
    ) == [
        (
            "2026-10-14",
            "string",
            str(REJECTION),
            "null",
            str(REJECTION),
            [],
            ["too_few_touches"],
            "null",
        )
    ]


def test_the_zone_comes_back_with_its_assessment_and_exact_rejections(
    migrated: DatabaseSettings,
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    store.add_structure_results([row(owner, RESULTS[2])])

    (found,) = store.current_structure(adjusted=True, parameters_key=KEY)

    assert found.result.content == (ZONE, NOT_STRONG)
    assert isinstance(found.result.content, tuple)
    zone = found.result.content[0]
    assert isinstance(zone, PriceZone)
    assert zone.assessment == ASSESSMENT
    assert zone.assessment is not None
    assert zone.assessment.counted[0].rejection == REJECTION
    assert zone.assessment.counted[1].rejection is None


# The key as stored before spec 032: the parameters had only the eleven first values
OLD_PARAMETERS = {
    "min_sessions": 60,
    "left_bars": 5,
    "right_bars": 5,
    "equal_tolerance_pct": "1",
    "swing_comparisons": 1,
    "range_min_touches": 2,
    "range_min_width_pct": "3",
    "zone_width_pct": "1.5",
    "zone_min_touches": 2,
    "strong_min_touches": 3,
    "strong_max_age_sessions": 120,
}
OLD_KEY = (
    '{"equal_tolerance_pct":"1","left_bars":5,"min_sessions":60,'
    '"range_min_touches":2,"range_min_width_pct":"3","right_bars":5,'
    '"strong_max_age_sessions":120,"strong_min_touches":3,"swing_comparisons":1,'
    '"zone_min_touches":2,"zone_width_pct":"1.5"}'
)
OLD_ZONE = {
    "bottom": "101",
    "top": "101",
    "touch_count": 1,
    "role": "support",
    "strength": "strong",
    "confirmed": "2026-11-09",
    "touches": [
        {
            "kind": "low",
            "session": "2026-11-02",
            "price": "101",
            "confirmed": "2026-11-09",
            "label": "equal_low",
        }
    ],
}


def seed_old_row(db: DatabaseSettings, owner: int) -> None:
    with connected(db) as connection:
        add(
            connection,
            "structure_results",
            instrument_id=owner,
            as_of=DAY,
            kind="zones",
            status="ok",
            parameters=Jsonb(OLD_PARAMETERS),
            parameters_key=OLD_KEY,
            content=Jsonb([OLD_ZONE]),
            source_series=Jsonb({"provider": "eodhd", "adjustment": "split"}),
            series_key="e" * 64,
            computed_at=NOW,
        )


def test_a_row_of_the_old_rule_reads_with_no_assessment_under_its_own_key(
    migrated: DatabaseSettings,
) -> None:
    owner = an_instrument(migrated)
    seed_old_row(migrated, owner)
    store = PostgresStructureStore(migrated)

    (found,) = store.current_structure(adjusted=True, parameters_key=OLD_KEY)

    assert found.parameters == replace(
        PARAMETERS,
        strong_min_gap_sessions=None,
        strong_break_margin_pct=None,
        strong_rejection_sessions=None,
        strong_rejection_min_atr=None,
        strong_atr_sessions=None,
    )
    assert structure_parameters_key(found.parameters) == OLD_KEY
    assert isinstance(found.result.content, tuple)
    (zone,) = found.result.content
    assert isinstance(zone, PriceZone)
    assert (zone.strength, zone.assessment) == ("strong", None)
    assert zone.touches[0].price == Decimal(101)


def test_a_row_of_the_old_rule_is_never_the_current_result(
    migrated: DatabaseSettings,
) -> None:
    owner = an_instrument(migrated)
    seed_old_row(migrated, owner)

    assert current(PostgresStructureStore(migrated)) == {}


def test_new_results_leave_a_row_of_the_old_rule_byte_for_byte_the_same(
    migrated: DatabaseSettings, query: Query
) -> None:
    owner = an_instrument(migrated)
    seed_old_row(migrated, owner)
    select = (
        "select id, instrument_id, as_of, kind, status, parameters::text, "
        "parameters_key, content::text, source_series::text, series_key, computed_at "
        "from structure_results where series_key = '" + "e" * 64 + "'"
    )
    before = query(migrated.name, select)
    store = PostgresStructureStore(migrated)

    assert store.add_structure_results([row(owner, result) for result in RESULTS]) == 3

    assert query(migrated.name, select) == before
    assert query(migrated.name, "select count(*) from structure_results") == [(4,)]
    # Both are readable, each under its own key
    assert set(current(store)) == {"swings", "market_state", "zones"}
    assert set(
        each.result.kind
        for each in store.current_structure(adjusted=True, parameters_key=OLD_KEY)
    ) == {"zones"}


def test_a_result_with_the_new_assessment_is_stored_once(
    migrated: DatabaseSettings, query: Query
) -> None:
    owner = an_instrument(migrated)
    store = PostgresStructureStore(migrated)
    rows = [row(owner, RESULTS[2])]
    assert store.add_structure_results(rows) == 1

    again = [replace(each, computed_at=NOW + timedelta(days=1)) for each in rows]

    assert store.add_structure_results(again) == 0
    assert query(migrated.name, "select count(*) from structure_results") == [(1,)]
