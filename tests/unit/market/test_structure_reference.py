"""Market structure against hand-worked reference fixtures (spec 021, US5, REQ-016).

Each file in `tests/fixtures/synthetic/structure/` holds its bars, its settings, the
expected values and the steps that give them from the definitions of the spec. No
expected value comes from the code under test.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    StructureParameters,
    StructureResult,
    SwingPoint,
    compute_structure,
)
from agentic_investment_research.domain.market.technicals import Bar
from agentic_investment_research.domain.market.zone_strength import ZoneAssessment
from tests.paths import TESTS

FOLDER = TESTS / "fixtures/synthetic/structure"
FILES = sorted(FOLDER.glob("*.json"))


def parameters_of(values: dict[str, Any]) -> StructureParameters:
    return StructureParameters(
        **{
            name: Decimal(value) if isinstance(value, str) else value
            for name, value in values.items()
        }
    )


def bars_of(rows: list[list[str]]) -> tuple[Bar, ...]:
    return tuple(
        Bar(date.fromisoformat(day), Decimal(close), Decimal(high), Decimal(low))
        for day, high, low, close in rows
    )


def swing_of(point: SwingPoint) -> dict[str, Any]:
    return {
        "kind": point.kind,
        "session": point.session.isoformat(),
        "price": point.price,
        "confirmed": point.confirmed.isoformat(),
        "label": point.label,
    }


def expected_swing(found: dict[str, Any]) -> dict[str, Any]:
    return {**found, "price": Decimal(found["price"])}


def assessment_of(found: ZoneAssessment | None) -> dict[str, Any] | None:
    if found is None:
        return None
    return {
        "last_break": None
        if found.last_break is None
        else found.last_break.isoformat(),
        "counted": [
            {"session": each.session.isoformat(), "rejection": each.rejection}
            for each in found.counted
        ],
        "typical_rejection": found.typical_rejection,
        "reasons": [reason.value for reason in found.reasons],
    }


def expected_assessment(found: dict[str, Any]) -> dict[str, Any]:
    def number(value: str | None) -> Decimal | None:
        return None if value is None else Decimal(value)

    return {
        **found,
        "counted": [
            {**each, "rejection": number(each["rejection"])}
            for each in found["counted"]
        ],
        "typical_rejection": number(found["typical_rejection"]),
    }


def zone_of(zone: PriceZone) -> dict[str, Any]:
    return {
        "assessment": assessment_of(zone.assessment),
        "bottom": zone.bottom,
        "top": zone.top,
        "role": zone.role,
        "strength": zone.strength,
        "confirmed": zone.confirmed.isoformat(),
        "touches": [swing_of(point) for point in zone.touches],
    }


def shown(result: StructureResult) -> Any:
    """A result as the fixtures write it."""
    if result.reason is not None:
        found: dict[str, Any] = {"unavailable": result.reason.value}
        if result.needed is not None:
            found |= {"needed": result.needed, "available": result.available}
        return found
    content = result.content
    if isinstance(content, MarketState):
        return {
            "label": content.label,
            "confirmed": None
            if content.confirmed is None
            else content.confirmed.isoformat(),
            "sessions": [each.isoformat() for each in content.sessions],
            "top": content.top,
            "bottom": content.bottom,
        }
    assert content is not None
    return [
        swing_of(each) if isinstance(each, SwingPoint) else zone_of(each)
        for each in content
    ]


def expected_of(kind: str, found: Any) -> Any:
    if isinstance(found, dict) and "unavailable" in found:
        return found
    if kind == "swings":
        return [expected_swing(each) for each in found]
    if kind == "market_state":
        band = {
            name: None if found[name] is None else Decimal(found[name])
            for name in ("top", "bottom")
        }
        return {**found, **band}
    return [
        {
            **zone,
            "bottom": Decimal(zone["bottom"]),
            "top": Decimal(zone["top"]),
            "touches": [expected_swing(each) for each in zone["touches"]],
            "assessment": expected_assessment(zone["assessment"]),
        }
        for zone in found
    ]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_the_structure_matches_the_hand_worked_values(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))

    results = compute_structure(
        parameters_of(case["parameters"]),
        bars_of(case["bars"]),
        splits_pending=False,
        adjusted=True,
    )

    assert [result.kind for result in results] == ["swings", "market_state", "zones"]
    for result in results:
        if result.kind not in case["expected"]:
            # A case of spec 032 lists only the zones, the kind it works out by hand
            assert case["expected"].keys() == {"zones"}
            continue
        assert shown(result) == expected_of(
            result.kind, case["expected"][result.kind]
        ), result.kind


# The cases that US5-AS1 names, and the files that show each
REQUIRED = {
    "uptrend": ["uptrend"],
    "downtrend": ["downtrend"],
    "trading range": ["range"],
    "support and resistance zones": ["support", "resistance"],
    "strength rule": ["strong_zone"],
    "every strength condition met": ["strength_all_met", "strength_even_count"],
    "too few counted touches": ["strength_gap_below_limit"],
    "a touch too old": ["strength_weak_and_old"],
    "a rejection not yet known": ["strength_rejection_unknown"],
    "a rejection too weak": ["strength_weak_and_old"],
    "a gap at and below the limit": ["strength_all_met", "strength_gap_below_limit"],
    "an even count of rejections": ["strength_even_count"],
    "a break in both directions": [
        "strength_fall_and_recovery",
        "strength_role_reversal",
    ],
    "a role reversal": ["strength_role_reversal"],
    "ties": ["ties"],
    "confirmation delay": ["confirmation_pending", "confirmation_done"],
    "insufficient history": ["insufficient_history"],
}


def missing_cases(folder: Path) -> list[str]:
    """The required cases with no file, or with a file that does not show how its
    values were made."""
    missing = []
    for case, names in REQUIRED.items():
        for name in names:
            path = folder / f"{name}.json"
            found = (
                json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            )
            if not (found.get("steps") and found.get("made_by")):
                missing.append(case)
    return missing


def test_every_required_case_has_a_fixture_that_shows_its_steps() -> None:
    # US5-AS1 and US5-AS2
    assert missing_cases(FOLDER) == []
    assert all(
        json.loads(path.read_text(encoding="utf-8")).get("steps") for path in FILES
    )


def test_a_missing_case_or_missing_steps_are_found(tmp_path: Path) -> None:
    for path in FILES:
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), "utf-8")
    (tmp_path / "ties.json").unlink()
    range_case = json.loads((tmp_path / "range.json").read_text(encoding="utf-8"))
    del range_case["steps"]
    (tmp_path / "range.json").write_text(json.dumps(range_case), "utf-8")

    assert missing_cases(tmp_path) == ["trading range", "ties"]


def test_a_missing_strength_case_is_found(tmp_path: Path) -> None:
    for path in FILES:
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), "utf-8")
    (tmp_path / "strength_even_count.json").unlink()

    assert missing_cases(tmp_path) == [
        "every strength condition met",
        "an even count of rejections",
    ]
