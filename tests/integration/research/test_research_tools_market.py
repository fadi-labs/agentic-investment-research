"""Price history and technicals from stored rows (spec 026, T009, T010, US2, SC-002,
SC-003). Every name and value is made up; the values are chosen so that no code of the
app could compute them from the bars: a tool that computed would give something else."""

import json
from datetime import date
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import MarketDataConfig
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.market.structure import (
    PriceZone,
    StructureResult,
    SwingPoint,
)
from agentic_investment_research.domain.market.technicals import result_keys
from agentic_investment_research.domain.market.zone_strength import (
    CountedTouch,
    StrengthReason,
    ZoneAssessment,
)
from agentic_investment_research.infrastructure.database.structure import (
    PostgresStructureStore,
)
from tests.integration.market.test_structure_store import seed_old_row
from tests.support.market_data_harness import NOW
from tests.support.research_fakes import ISIN, OTHER_ISIN, shipped_settings
from tests.support.research_seed import (
    RSI_14,
    SMA_20,
    ZONE_BOTTOM,
    ZONE_TOP,
    add_bars,
    add_indicators,
    add_instrument,
    add_structure,
)
from tests.support.research_support import (
    make_tools,
    result_of,
)


def structure_parameters() -> Any:
    return MarketDataConfig.from_settings(shipped_settings()).structure


def data_of(db: DatabaseSettings, name: str = "get_technicals", **kwargs: Any) -> Any:
    return result_of(make_tools(db), name, **kwargs).payload["data"]  # type: ignore[arg-type]


# get_price_history (US2-AS1, AS4)


def test_the_price_history_returns_the_stored_bars_with_source_and_time(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_bars(migrated, key)

    payload = result_of(make_tools(migrated), "get_price_history").payload

    history = payload["data"]["price_history"]
    assert payload["tool"] == "get_price_history"
    assert payload["generated_at"] == NOW.isoformat()
    assert payload["shortened"] is None
    assert payload["instrument"]["isin"] == ISIN
    assert history["provider"] == "eodhd"  # providers.prices.routing for XCSE
    assert history["adjustment"] == "unadjusted"
    assert history["currency"] == "DKK"
    assert history["as_of"] == "2026-12-10"
    assert history["last_as_of"] == "2026-12-10"
    assert (
        history["first_as_of"] == "2026-05-29"
    )  # the whole stored history, 140 weekdays
    assert history["freshness"] == "current"
    assert history["age_days"] == 1
    assert history["source_ref"] == f"price:eodhd:{ISIN}"
    bars = history["bars"]
    # The default period is 30 days: the weekdays from 2026-11-11 on
    assert (bars[0]["as_of"], bars[-1]["as_of"], len(bars)) == (
        "2026-11-11",
        "2026-12-10",
        22,
    )
    # The stored values, unchanged: the newest of 140 bars is 90 + 139/10
    assert bars[-1] == {
        "as_of": "2026-12-10",
        "high": "105.4",
        "low": "102.4",
        "close": "103.9",
        "volume": "1139",
        "source_ref": f"price:eodhd:{ISIN}:2026-12-10",
    }
    assert [b["as_of"] for b in bars] == sorted(b["as_of"] for b in bars)


def test_days_choose_the_period(migrated: DatabaseSettings) -> None:  # noqa: F811
    key = add_instrument(migrated)
    add_bars(migrated, key)

    bars = result_of(make_tools(migrated), "get_price_history", days=7).payload["data"][
        "price_history"
    ]["bars"]

    assert [b["as_of"] for b in bars] == [
        "2026-12-04",
        "2026-12-07",
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
    ]


def test_a_period_outside_the_stored_history_states_the_range_that_exists(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_bars(migrated, key, count=20, last=date(2026, 10, 1))

    payload = result_of(make_tools(migrated), "get_price_history").payload

    history = payload["data"]["price_history"]
    assert history["bars"] == []
    assert (history["first_as_of"], history["last_as_of"]) == (
        "2026-09-04",
        "2026-10-01",
    )
    assert payload["notes"] == [
        "No stored bar lies in the last 30 days. Stored bars run from 2026-09-04 to 2026-10-01."
    ]
    # And what is stored is old: marked stale, with its age
    assert (history["freshness"], history["age_days"]) == ("stale", 71)


def test_an_instrument_with_no_bars_is_marked_missing_not_left_out(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    add_instrument(migrated)

    payload = result_of(make_tools(migrated), "get_price_history").payload

    assert payload["data"]["price_history"] == {
        "freshness": "missing",
        "unavailable": {"reason": "no_stored_bars", "needed": None, "available": None},
        "provider": "eodhd",
    }


def test_the_bars_of_another_instrument_or_source_are_not_returned(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    other = add_instrument(migrated, OTHER_ISIN, mic="XNYS", currency="USD")
    add_bars(migrated, other)
    add_bars(migrated, key, count=3, source="twelvedata")

    payload = result_of(make_tools(migrated), "get_price_history").payload

    assert payload["data"]["price_history"]["freshness"] == "missing"


# get_technicals (US2-AS2, AS3, AS4, SC-002)


def test_technicals_come_back_as_stored_with_their_dates_and_sources(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_indicators(migrated, key)
    add_structure(migrated, key, structure_parameters())

    data = data_of(migrated)

    indicators = {
        (
            each["name"],
            each["component"],
            tuple(p["value"] for p in each["parameters"]),
        ): each
        for each in data["indicators"]
    }
    sma = indicators[("sma", "", ("20",))]
    # Seeded values that the code could not compute from any bars
    assert sma["value"] == str(SMA_20)
    assert indicators[("rsi", "", ("14",))]["value"] == str(RSI_14)
    assert sma["parameters"] == [{"name": "period", "value": "20"}]
    assert sma["as_of"] == "2026-12-10"
    assert sma["freshness"] == "current"
    assert sma["age_days"] == 1
    assert sma["source_ref"] == f"indicator:sma::eodhd:{ISIN}:2026-12-10"
    assert sma["series"] == {
        "provider": "eodhd",
        "adjustment": "split",
        "first": "2026-06-01",
        "last": "2026-12-10",
        "retrieved_at": "2026-12-10T22:00:00+00:00",
    }
    assert "unavailable" not in sma

    state = data["structure"]["market_state"]
    assert (state["label"], state["confirmed"]) == ("uptrend", "2026-11-27")
    assert state["sessions"] == ["2026-11-02", "2026-11-20"]
    assert state["as_of"] == "2026-12-10"
    assert {"name": "left_bars", "value": "5"} in state["parameters"]
    assert {"name": "equal_tolerance_pct", "value": "1"} in state["parameters"]
    swings = data["structure"]["swings"]["points"]
    assert [(p["kind"], p["label"], p["price"]) for p in swings] == [
        ("low", "equal_low", str(ZONE_BOTTOM)),
        ("high", "higher_high", str(ZONE_TOP)),
    ]
    (zone,) = data["zones"]["items"]
    assert (zone["bottom"], zone["top"]) == (str(ZONE_BOTTOM), str(ZONE_TOP))
    assert (zone["role"], zone["strength"], zone["confirmed"]) == (
        "support",
        "strong",
        "2026-11-27",
    )
    assert len(zone["touches"]) == 2
    assert zone["touches"][0]["confirmed"] == "2026-11-09"
    assert data["zones"]["source_ref"] == f"structure:zones:eodhd:{ISIN}:2026-12-10"


def test_a_zone_item_has_the_six_fields_and_none_of_the_assessment(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    # REQ-012: the break date, the rejections and the reasons stay out of the tool
    key = add_instrument(migrated)
    low = SwingPoint("low", date(2026, 11, 2), ZONE_BOTTOM, date(2026, 11, 9))
    assessment = ZoneAssessment(
        last_break=date(2026, 10, 14),
        counted=(CountedTouch(date(2026, 11, 2), None),),
        typical_rejection=None,
        reasons=(StrengthReason.TOO_FEW_TOUCHES,),
    )
    zone = PriceZone(
        ZONE_BOTTOM, ZONE_BOTTOM, (low,), "support", date(2026, 11, 9), None, assessment
    )
    result = StructureResult("zones", (zone,))
    PostgresStructureStore(migrated).add_structure_results(
        [
            StructureRow(
                instrument_id=key,
                as_of=date(2026, 12, 10),
                result=result,
                parameters=structure_parameters(),
                source_series={"provider": "eodhd", "adjustment": "split"},
                series_key="f" * 64,
                computed_at=NOW,
            )
        ]
    )

    data = data_of(migrated)

    (item,) = data["zones"]["items"]
    assert set(item) == {"bottom", "top", "role", "strength", "confirmed", "touches"}
    assert item["strength"] is None
    text = json.dumps(data)
    for word in ("2026-10-14", "too_few_touches", "typical_rejection", "reasons"):
        assert word not in text
    # The five new settings are listed among the parameters of the result
    names = {each["name"] for each in data["zones"]["parameters"]}
    assert {
        "strong_min_gap_sessions",
        "strong_break_margin_pct",
        "strong_rejection_sessions",
        "strong_rejection_min_atr",
        "strong_atr_sessions",
    } <= names


def test_a_result_of_the_old_rule_is_reported_as_not_stored(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    # REQ-012: it is never returned as current
    key = add_instrument(migrated)
    seed_old_row(migrated, key)

    data = data_of(migrated)

    assert data["zones"] == {
        "freshness": "missing",
        "unavailable": {"reason": "not_stored", "needed": None, "available": None},
    }


def test_an_indicator_with_too_little_history_is_unavailable_beside_the_others(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_indicators(migrated, key)

    indicators = data_of(migrated)["indicators"]

    sma_200 = next(
        each
        for each in indicators
        if each["name"] == "sma"
        and each["parameters"] == [{"name": "period", "value": "200"}]
    )
    assert "value" not in sma_200
    assert sma_200["unavailable"] == {
        "reason": "insufficient_history",
        "needed": 200,
        "available": 140,
    }
    assert sma_200["as_of"] == "2026-12-10"
    # The others of the same call are returned
    assert any(each.get("value") == str(SMA_20) for each in indicators)


def test_a_structure_result_with_too_little_history_is_unavailable_with_its_reason(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_structure(
        migrated,
        key,
        structure_parameters(),
        kinds=("market_state",),
        unavailable=("zones",),
    )

    data = data_of(migrated)

    assert data["zones"]["unavailable"] == {
        "reason": "insufficient_history",
        "needed": 60,
        "available": 40,
    }
    assert "items" not in data["zones"]
    assert data["structure"]["market_state"]["label"] == "uptrend"
    assert data["structure"]["swings"]["freshness"] == "missing"


def test_nothing_stored_is_marked_missing_for_every_configured_result(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    add_instrument(migrated)
    config = MarketDataConfig.from_settings(shipped_settings())

    data = data_of(migrated)

    expected = [
        (name, component)
        for spec in config.indicators
        for name, component in result_keys([spec])
    ]
    assert [
        (each["name"], each["component"]) for each in data["indicators"]
    ] == expected
    for each in data["indicators"]:
        assert each["freshness"] == "missing"
        assert each["unavailable"]["reason"] == "not_stored"
        assert "value" not in each
    missing = {
        "freshness": "missing",
        "unavailable": {"reason": "not_stored", "needed": None, "available": None},
    }
    assert data["structure"] == {"market_state": missing, "swings": missing}
    assert data["zones"] == missing


def test_an_old_result_is_marked_stale_with_its_age(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_indicators(migrated, key, as_of=date(2026, 11, 2))
    add_structure(migrated, key, structure_parameters(), as_of=date(2026, 11, 2))

    data = data_of(migrated)

    sma = next(each for each in data["indicators"] if each.get("value") == str(SMA_20))
    assert (sma["freshness"], sma["age_days"]) == ("stale", 39)
    # The value is returned as stored, and not hidden because it is old
    assert data["zones"]["freshness"] == "stale"
    assert data["zones"]["age_days"] == 39


def test_the_results_of_another_instrument_are_not_returned(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    add_instrument(migrated)
    other = add_instrument(migrated, OTHER_ISIN, mic="XNYS", currency="USD")
    add_indicators(migrated, other)
    add_structure(migrated, other, structure_parameters())

    data = data_of(migrated)

    assert all(each["freshness"] == "missing" for each in data["indicators"])
    assert data["zones"]["freshness"] == "missing"


@pytest.mark.parametrize("name", ["get_price_history", "get_technicals"])
def test_every_value_has_a_source_and_a_time(
    migrated: DatabaseSettings,  # noqa: F811
    name: str,
) -> None:
    # SC-003: each stored value carries a source reference and an as-of time
    key = add_instrument(migrated)
    add_bars(migrated, key)
    add_indicators(migrated, key)
    add_structure(migrated, key, structure_parameters())

    data = data_of(migrated, name)

    def stored_values(value: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(value, dict):
            if "source_ref" in value or "freshness" in value:
                found.append(value)
            for each in value.values():
                found.extend(stored_values(each))
        elif isinstance(value, list):
            for each in value:
                found.extend(stored_values(each))
        return found

    values = stored_values(data)
    assert values
    for each in values:
        if each.get("freshness") != "missing":
            assert each["source_ref"]
            assert each["as_of"]
