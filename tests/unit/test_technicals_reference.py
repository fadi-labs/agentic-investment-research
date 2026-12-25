"""The indicators against references that did not come from the code under test
(spec 013, REQ-020, US5).

`reference-series.json` holds values made by TA-Lib (sma, ema, macd, rsi, atr) and by
`fractions.Fraction` (the rest) on a made-up series with two splits, a missing session,
a flat stretch and a zero-volume day. `hand-worked.json` holds small cases whose steps
are written out. TA-Lib is not a dependency of the project: the values were made by
`scripts/make_indicator_references.py`.
"""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.technicals import (
    Bar,
    IndicatorResult,
    SplitEvent,
    atr,
    ema,
    macd,
    range_52w,
    relative_strength,
    rsi,
    sma,
    split_adjust,
    volume_ratio,
)

FIXTURES = Path(__file__).parents[1] / "fixtures/synthetic/technicals"
REFERENCE = json.loads((FIXTURES / "reference-series.json").read_text("utf-8"))
HAND = json.loads((FIXTURES / "hand-worked.json").read_text("utf-8"))
LIBRARY_PLACES = Decimal("0.000001")  # a library reference is compared at 6 decimals
EXACT_PLACES = Fraction(1, 10**30)  # a hand-worked value is compared to 30 decimals


def bars_of(rows: Sequence[Sequence[Any]]) -> list[Bar]:
    """Rows are [date, high, low, close, volume]."""
    return [
        Bar(
            as_of=date.fromisoformat(row[0]),
            close=Decimal(str(row[3])),
            high=Decimal(str(row[1])),
            low=Decimal(str(row[2])),
            volume=Decimal(str(row[4])),
        )
        for row in rows
    ]


def run(
    name: str,
    parameters: dict[str, int],
    bars: list[Bar],
    benchmark: list[Bar],
) -> dict[str, IndicatorResult]:
    """The results of one indicator, by component."""
    if name == "sma":
        found: tuple[IndicatorResult, ...] = (sma(bars, parameters["period"]),)
    elif name == "ema":
        found = (ema(bars, parameters["period"]),)
    elif name == "macd":
        found = macd(bars, parameters["fast"], parameters["slow"], parameters["signal"])
    elif name == "rsi":
        found = (rsi(bars, parameters["period"]),)
    elif name == "atr":
        found = (atr(bars, parameters["period"]),)
    elif name == "range_52w":
        found = range_52w(bars)
    elif name == "volume_ratio":
        found = (volume_ratio(bars, parameters["period"]),)
    else:
        found = (relative_strength(bars, benchmark, parameters["lookback_days"]),)
    return {each.component: each for each in found}


LIBRARY = {"sma", "ema", "macd", "rsi", "atr"}


def reference_id(case: dict[str, Any]) -> str:
    parameters = "-".join(str(v) for v in case["parameters"].values())
    return f"{case['name']}-{case['component'] or 'value'}-{parameters}-{case['bars']}"


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=reference_id)
def test_each_indicator_matches_its_reference_on_the_series(
    case: dict[str, Any],
) -> None:
    # US5-AS1: the last `bars` bars of the window; null is one bar too few
    window = bars_of(REFERENCE["window"])[-case["bars"] :]
    benchmark = bars_of(REFERENCE["benchmark_window"])[-case["bars"] :]

    result = run(case["name"], case["parameters"], window, benchmark)[case["component"]]

    if case["value"] is None:
        assert result.status == "unavailable"
        assert result.value is None
        return
    assert result.value is not None
    places = LIBRARY_PLACES if case["name"] in LIBRARY else Decimal("0.0000001")
    assert abs(result.value - Decimal(case["value"])) <= places


def hand_id(case: dict[str, Any]) -> str:
    return f"{case['name']}-{case['component'] or 'value'}"


@pytest.mark.parametrize("case", HAND["cases"], ids=hand_id)
def test_each_hand_worked_case_is_exact(case: dict[str, Any]) -> None:
    # US5-AS2
    window = bars_of(HAND["bars"])[-case["bars"] :]
    benchmark = bars_of(HAND["benchmark"])[-case["bars"] :]

    result = run(case["name"], case["parameters"], window, benchmark)[case["component"]]

    assert result.value is not None
    expected = Fraction(case["value"])
    assert abs(Fraction(result.value) - expected) <= EXACT_PLACES
    assert case["steps"], "a hand-worked case writes out its steps"


@pytest.mark.parametrize("path", ["reference-series.json", "hand-worked.json"])
def test_each_fixture_names_its_source_version_and_method(path: str) -> None:
    # US5-AS3 (REQ-020)
    document = json.loads((FIXTURES / path).read_text("utf-8"))
    header = document.get("header") or document["provenance"]
    text = json.dumps(header).lower()
    assert document.get("header", {}).get("synthetic") or header["synthetic"] is True
    if path == "reference-series.json":
        assert header["talib"]["library"] == "TA-Lib"
        assert header["talib"]["version"]
        assert header["fractions"]["used_for"]
        assert "convention" in header["talib"]
    else:
        assert header["source"] and header["version"] and header["method"]
    assert "source" in text or "library" in text


def test_the_split_adjusted_window_matches_the_fixture() -> None:
    # US5-AS1: the raw bars and the splits of the fixture give its `window`
    points = [
        PricePoint(
            instrument_id=1,
            as_of=date.fromisoformat(row[0]),
            close=Decimal(str(row[3])),
            volume=int(row[4]),
            currency="DKK",
            adjusted=False,
            source="eodhd",
            retrieved_at=datetime(2026, 12, 11, tzinfo=UTC),
            published_at=datetime(2026, 12, 11, tzinfo=UTC),
            high=Decimal(str(row[1])),
            low=Decimal(str(row[2])),
            volume_adjusted=True,  # the fixture's volume is already adjusted
        )
        for row in REFERENCE["raw_bars"]
    ]
    events = [
        SplitEvent(
            date.fromisoformat(each["date"]), Decimal(each["new"]), Decimal(each["old"])
        )
        for each in REFERENCE["splits"]
    ]

    adjusted = split_adjust(points, events)

    expected = bars_of(REFERENCE["window"])
    assert adjusted[-len(expected) :] == tuple(expected)
