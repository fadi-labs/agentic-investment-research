"""Swing points, market state, zones and `unavailable` (spec 021, US1 to US3).

Every price is made up. The expected values follow from the definitions of the spec.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    StructureParameters,
    StructureReason,
    StructureResult,
    SwingPoint,
    compute_structure,
    find_swings,
    market_state,
    structure_parameters_key,
    structure_series_key,
)
from agentic_investment_research.domain.market.technicals import Bar, SplitEvent
from agentic_investment_research.domain.market.zone_strength import (
    CountedTouch,
    StrengthReason,
    StrengthRule,
    ZoneAssessment,
)

DEFAULTS = StructureParameters(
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


def settings(**changes: Any) -> StructureParameters:
    """Small windows, so that a short path holds its turning points."""
    small: dict[str, Any] = {"min_sessions": 5, "left_bars": 2, "right_bars": 2}
    return StructureParameters(**{**vars(DEFAULTS), **small, **changes})


def day(index: int) -> date:
    """The index-th weekday from Monday 2026-01-05."""
    weeks, rest = divmod(index, 5)
    return date(2026, 1, 5) + timedelta(days=weeks * 7 + rest)


def series(*prices: str) -> tuple[Bar, ...]:
    """Sessions whose high, low and close are the one price."""
    return tuple(
        Bar(day(i), Decimal(p), Decimal(p), Decimal(p)) for i, p in enumerate(prices)
    )


UP = "100 105 110 105 100 110 120 113 106 112 118".split()
BAND = "105 108 110 105 100 105 109.5 105 100.5 104 106".split()


def results(
    bars: tuple[Bar, ...],
    parameters: StructureParameters | None = None,
    **flags: bool,
) -> dict[str, StructureResult]:
    found = compute_structure(
        parameters or settings(),
        bars,
        splits_pending=flags.get("splits_pending", False),
        adjusted=flags.get("adjusted", True),
    )
    return {str(each.kind): each for each in found}


def state_of(bars: tuple[Bar, ...], **changes: Any) -> str | None:
    parameters = settings(**changes)
    found = market_state(parameters, find_swings(parameters, bars), bars[-1].close)
    return None if found is None else found.label


def zones_of(bars: tuple[Bar, ...], **changes: Any) -> tuple[PriceZone, ...]:
    content = results(bars, settings(**changes))["zones"].content
    assert isinstance(content, tuple)
    return content  # type: ignore[return-value]


def bands(zones: tuple[PriceZone, ...]) -> list[tuple[str, str, int]]:
    return [(str(z.bottom), str(z.top), len(z.touches)) for z in zones]


# The domain values (data-model.md)

POINT = SwingPoint("high", day(2), Decimal(110), day(4))


@pytest.mark.parametrize(
    "build",
    [
        lambda: SwingPoint("high", day(2), Decimal(0), day(4)),
        lambda: SwingPoint("high", day(4), Decimal(1), day(2)),
        lambda: SwingPoint("high", day(2), Decimal(1), day(4), "higher_low"),
        lambda: MarketState("undetermined", day(4), (day(2),)),
        lambda: MarketState("uptrend"),
        lambda: MarketState("range", day(4), (day(2),)),
        lambda: MarketState("uptrend", day(4), (day(2),), Decimal(2), Decimal(1)),
        lambda: PriceZone(Decimal(100), Decimal(111), (POINT,), "support", day(4)),
        lambda: StructureResult("swings"),
        lambda: StructureResult("swings", (), StructureReason.NO_HISTORY),
        lambda: StructureResult("market_state", ()),
        lambda: StructureResult("swings", reason=StructureReason.INSUFFICIENT_HISTORY),
        lambda: StructureResult(
            "swings", reason=StructureReason.NO_HISTORY, needed=60, available=1
        ),
        lambda: StructureResult("zones", reason=StructureReason.INSUFFICIENT_SWINGS),
    ],
)
def test_an_invalid_combination_is_refused(build: Any) -> None:
    with pytest.raises(ValueError):
        build()


def test_the_status_follows_from_the_reason() -> None:
    assert StructureResult("zones", ()).status == "ok"
    reason = StructureReason.NO_HISTORY
    assert StructureResult("zones", reason=reason).status == "unavailable"


# Swing points (T003, REQ-004 and REQ-005)


def test_a_swing_high_needs_all_following_sessions() -> None:
    # US1-AS6, with the default 5 and 5
    waiting = "100 101 102 103 104 110 105 104 103 102".split()
    parameters = settings(left_bars=5, right_bars=5)
    assert find_swings(parameters, series(*waiting)) == ()

    (found,) = find_swings(parameters, series(*waiting, "101"))

    assert (found.kind, found.session, found.price, found.confirmed) == (
        "high",
        day(5),
        Decimal(110),
        day(10),
    )


def test_of_equal_highs_inside_the_window_the_earlier_wins() -> None:
    # US1-AS7: 3 sessions apart, everything around them lower
    close = series(
        *"100 101 102 103 104 110 105 106 110 104 103 102 101 100 99".split()
    )

    found = find_swings(settings(left_bars=5, right_bars=5), close)

    assert [(p.kind, p.session) for p in found] == [("high", day(5))]


def test_equal_highs_further_apart_are_both_swings_and_the_second_equal() -> None:
    # US1-AS7: 6 sessions apart with lower highs between
    apart = series(
        *"100 101 102 103 104 110 104 103 102 103 104 110 104 103 102 101 100".split()
    )

    highs = [
        p
        for p in find_swings(settings(left_bars=5, right_bars=5), apart)
        if p.kind == "high"
    ]

    assert [(p.session, p.label) for p in highs] == [
        (day(5), None),
        (day(11), "equal_high"),
    ]


def test_one_wide_session_is_both_a_high_and_a_low() -> None:
    flat = list(series("100", "100", "100", "100", "100"))
    flat[2] = Bar(day(2), Decimal(100), Decimal(120), Decimal(80))

    found = find_swings(settings(), tuple(flat))

    assert [(p.kind, p.price) for p in found] == [
        ("high", Decimal(120)),
        ("low", Decimal(80)),
    ]


@pytest.mark.parametrize(
    ("second", "label"),
    [
        ("101", "equal_high"),  # exactly 1% of 100
        ("99", "equal_high"),
        ("101.0001", "higher_high"),
        ("98.9999", "lower_high"),
    ],
)
def test_a_difference_of_exactly_the_tolerance_is_equal(
    second: str, label: str
) -> None:
    bars = series("80", "90", "100", "90", "80", "90", second, "90", "80")

    highs = [p for p in find_swings(settings(), bars) if p.kind == "high"]

    assert highs[1].label == label


def test_missing_sessions_are_counted_as_stored_bars() -> None:
    # A halt: the windows count bars, and nothing is filled in
    halted = tuple(
        Bar(day(i * 7), bar.close, bar.high, bar.low)
        for i, bar in enumerate(series("100", "105", "110", "105", "100"))
    )

    (found,) = find_swings(settings(), halted)

    assert (found.session, found.confirmed) == (day(14), day(28))


# The market state (T004, REQ-006)


def test_an_uptrend_labels_its_swings_and_takes_the_newest_confirmation() -> None:
    # US1-AS1
    found = results(series(*UP))

    swings = found["swings"].content
    assert isinstance(swings, tuple)
    assert [p.label for p in swings if isinstance(p, SwingPoint)] == [
        None,
        None,
        "higher_high",
        "higher_low",
    ]
    assert found["market_state"].content == MarketState(
        "uptrend", day(10), (day(2), day(4), day(6), day(8))
    )


@pytest.mark.parametrize(
    ("last", "state"),
    [
        ("104.94", "uptrend"),  # 106 less 1% of 106, exactly at the tolerance
        ("104.9399", "undetermined"),
    ],
)
def test_a_close_exactly_at_the_tolerance_keeps_the_uptrend(
    last: str, state: str
) -> None:
    # US1-AS5
    assert state_of(series(*UP, "119", last)) == state


@pytest.mark.parametrize(
    ("last", "state"),
    [("115.14", "downtrend"), ("115.1401", "undetermined")],
)
def test_a_close_above_the_last_high_ends_a_downtrend(last: str, state: str) -> None:
    down = "120 115 110 115 120 110 100 107 114 108 102 101".split()

    assert state_of(series(*down, last)) == state


def test_two_comparisons_need_three_swings_of_each_kind() -> None:
    assert state_of(series(*UP), swing_comparisons=2) is None

    longer = series(*UP, *"124 130 122 114 120 126".split())

    assert state_of(longer, swing_comparisons=2) == "uptrend"


def test_every_one_of_the_newest_comparisons_must_agree() -> None:
    # Highs 110, 120, 130 rise; lows 100, 106, 104 do not
    mixed = series(*UP, *"124 130 118 104 110 116".split())

    assert state_of(mixed, swing_comparisons=2) == "undetermined"


@pytest.mark.parametrize(
    ("width", "state"), [("10", "range"), ("10.01", "undetermined")]
)
def test_a_band_narrower_than_the_minimum_is_no_range(width: str, state: str) -> None:
    assert state_of(series(*BAND), range_min_width_pct=Decimal(width)) == state


@pytest.mark.parametrize(
    ("last", "state"),
    [
        ("111.1", "range"),  # 1% above the top 110
        ("111.1001", "undetermined"),
        ("99", "range"),  # 1% below the bottom 100
        ("98.9999", "undetermined"),
    ],
)
def test_a_range_holds_while_the_close_is_near_its_band(last: str, state: str) -> None:
    # One higher session first, so that the earlier close does not become a swing high
    assert state_of(series(*BAND, "107", last)) == state


def test_a_range_holds_with_fewer_swings_than_a_trend_needs() -> None:
    assert state_of(series(*BAND), swing_comparisons=3) == "range"


# The three results and no look-ahead (T005, REQ-009)


def test_results_up_to_a_day_ignore_later_bars() -> None:
    # US1-AS8
    early = series(*UP)
    later = series(*UP, "200", "300", "50", "20", "10", "5")

    assert results(later[: len(early)]) == results(early)
    assert results(later) != results(early)


# Zones (T006, REQ-007 and REQ-008)


def test_two_lows_close_together_are_one_support_zone() -> None:
    # US2-AS1
    bars = series("120", "110", "100", "115", "130", "115", "101", "110", "120")

    (zone,) = zones_of(bars)

    assert (zone.bottom, zone.top, len(zone.touches), zone.role) == (
        Decimal(100),
        Decimal(101),
        2,
        "support",
    )
    assert [(t.kind, t.session, t.price, t.confirmed) for t in zone.touches] == [
        ("low", day(2), Decimal(100), day(4)),
        ("low", day(6), Decimal(101), day(8)),
    ]
    assert zone.confirmed == day(8)


@pytest.mark.parametrize(
    ("close", "role"),
    [
        ("120", "resistance"),
        ("129.9999", "resistance"),
        ("130", "at_price"),
        ("130.5", "at_price"),
        ("131", "at_price"),
    ],
)
def test_the_role_follows_the_latest_close(close: str, role: str) -> None:
    # US2-AS2
    bars = series("110", "120", "130", "120", "110", "120", "131", "125", close)

    (zone,) = zones_of(bars)

    assert zone.role == role


def test_a_zone_is_measured_from_its_lowest_price() -> None:
    # US2-AS4: 101.4 is within 1.5% of 100, 102.8 is not, though it is near 101.4
    bars = series(*"120 110 100 110 120 110 101.4 115 125 115 102.8 110 118".split())

    assert bands(zones_of(bars)) == [("100", "101.4", 2)]


def test_a_group_smaller_than_the_minimum_is_discarded() -> None:
    bars = series("120", "110", "100", "115", "130", "115", "101", "110", "120")

    assert zones_of(bars, zone_min_touches=3) == ()


def test_all_touches_at_one_price_give_an_equal_band() -> None:
    bars = series(*"100 105 110 105 110 105 100 105 110 105 100".split())

    assert bands(zones_of(bars)) == [("110", "110", 2)]


THREE_LOWS = "120 110 100 110 120 110 100.5 112 124 112 101 110 118".split()
# Short windows for the strength rule (spec 032): lows 4 apart are separate, the move
# away is over 2 sessions, and the ATR is the true range of the session before
SHORT_STRENGTH = {
    "strong_min_gap_sessions": 3,
    "strong_rejection_sessions": 2,
    "strong_atr_sessions": 1,
    "strong_rejection_min_atr": Decimal("1.0"),
}


@pytest.mark.parametrize(("age", "strength"), [(120, "strong"), (121, None)])
def test_a_strong_zone_has_a_recent_touch(age: int, strength: str | None) -> None:
    # US2-AS5: the newest touch is at index 10; the rising tail adds no swing
    rising = [str(118 + Decimal(n) / 100) for n in range(1, age - 1)]
    bars = series(*THREE_LOWS, *rising)
    assert len(bars) - 1 - 10 == age

    (zone,) = zones_of(bars, **SHORT_STRENGTH)

    assert (len(zone.touches), zone.strength) == (3, strength)


def test_the_shipped_gap_makes_touches_four_sessions_apart_not_strong() -> None:
    # The lows are 4 sessions apart: with a gap of 10 only the first counts
    (zone,) = zones_of(series(*THREE_LOWS))

    assert (len(zone.touches), zone.strength) == (3, None)
    assert zone.assessment is not None
    assert len(zone.assessment.counted) == 1


def test_two_touches_are_not_strong() -> None:
    (zone,) = zones_of(series(*THREE_LOWS[:9]), **SHORT_STRENGTH)

    assert (len(zone.touches), zone.strength) == (2, None)


def test_a_zone_keeps_its_touches_in_the_stored_order() -> None:
    # Spec 021 orders touches by session, a high before a low: the strength rule orders
    # its own copy and leaves the zone as it was
    (zone,) = zones_of(series(*THREE_LOWS), **SHORT_STRENGTH)

    order = [(each.session, each.kind) for each in zone.touches]

    assert order == sorted(order)


@pytest.mark.parametrize(("minimum", "confirmed"), [(2, 8), (3, 12)])
def test_a_zone_is_confirmed_by_its_minimum_touch(minimum: int, confirmed: int) -> None:
    (zone,) = zones_of(series(*THREE_LOWS), zone_min_touches=minimum)

    assert zone.confirmed == day(confirmed)


def test_no_swings_close_together_is_ok_with_no_zone() -> None:
    # US2-AS6
    found = results(series(*UP))["zones"]

    assert (found.status, found.content) == ("ok", ())


# Unavailable (T007, REQ-010)

FLAT = ["100"] * 60


def reasons(found: dict[str, StructureResult]) -> set[tuple[Any, ...]]:
    assert all(each.content is None for each in found.values())
    return {(each.reason, each.needed, each.available) for each in found.values()}


def test_one_session_short_of_the_minimum_is_unavailable() -> None:
    # US3-AS1
    found = results(series(*FLAT[:59]), DEFAULTS)

    assert reasons(found) == {(StructureReason.INSUFFICIENT_HISTORY, 60, 59)}
    exact = results(series(*FLAT), DEFAULTS)
    assert (exact["swings"].status, exact["zones"].status) == ("ok", "ok")


def test_too_few_swings_affect_only_the_state() -> None:
    # US3-AS2
    found = results(series(*FLAT), DEFAULTS)

    assert found["market_state"].reason is StructureReason.INSUFFICIENT_SWINGS
    assert found["market_state"].content is None
    assert found["swings"].content == () == found["zones"].content


@pytest.mark.parametrize("field", ["high", "low"])
def test_a_bar_without_high_or_low_makes_all_unavailable(field: str) -> None:
    # US3-AS3
    bars = list(series(*FLAT))
    bars[10] = Bar(
        day(10),
        Decimal(100),
        None if field == "high" else Decimal(100),
        None if field == "low" else Decimal(100),
    )

    found = results(tuple(bars), DEFAULTS)

    assert reasons(found) == {(StructureReason.MISSING_HIGH_LOW, None, None)}


@pytest.mark.parametrize(
    ("bars", "flags", "reason"),
    [
        ((), {}, StructureReason.NO_HISTORY),
        ((), {"splits_pending": True}, StructureReason.SPLITS_PENDING),
        ((), {"adjusted": False}, StructureReason.ADJUSTMENT_OFF),
        # Two causes at once: the first in the order of research R7
        (
            (),
            {"adjusted": False, "splits_pending": True},
            StructureReason.ADJUSTMENT_OFF,
        ),
        (
            (Bar(date(2026, 1, 5), Decimal(1)),),
            {},
            StructureReason.INSUFFICIENT_HISTORY,
        ),
    ],
)
def test_the_reason_of_a_series_that_cannot_support_structure(
    bars: tuple[Bar, ...], flags: dict[str, bool], reason: StructureReason
) -> None:
    # US3-AS4 and US3-AS5
    found = results(bars, DEFAULTS, **flags)

    assert {each.reason for each in found.values()} == {reason}
    assert all(each.content is None for each in found.values())


# The series and parameters keys (T008, research R4 and R6)

SPLIT = SplitEvent(date(2026, 1, 7), Decimal(2), Decimal(1))


def key(bars: Any = None, splits: Any = (), **changes: str) -> str:
    names = {"provider": "eodhd", "adjustment": "split", **changes}
    return structure_series_key(series(*UP) if bars is None else bars, splits, **names)


def changed_bar(**fields: Any) -> tuple[Bar, ...]:
    bars = list(series(*UP))
    bars[3] = Bar(**{**vars(bars[3]), **fields})
    return tuple(bars)


@pytest.mark.parametrize(
    "other",
    [
        lambda: key(provider="twelvedata"),
        lambda: key(adjustment="none"),
        lambda: key(splits=(SPLIT,)),
        lambda: key(changed_bar(as_of=date(2025, 12, 30))),
        lambda: key(changed_bar(close=Decimal(104))),
        lambda: key(changed_bar(high=Decimal(106))),
        lambda: key(changed_bar(low=Decimal(104))),
        lambda: key(changed_bar(high=None)),
    ],
)
def test_each_input_of_a_definition_changes_the_series_key(other: Any) -> None:
    assert len(key()) == 64
    assert other() != key()


def test_volume_and_order_do_not_change_the_series_key() -> None:
    assert key(changed_bar(volume=Decimal(5))) == key()
    assert key(tuple(reversed(series(*UP)))) == key()


def test_the_parameters_key_ignores_how_a_number_is_written() -> None:
    same = StructureParameters(
        **{**vars(DEFAULTS), "equal_tolerance_pct": Decimal("1")}
    )
    other = StructureParameters(
        **{**vars(DEFAULTS), "equal_tolerance_pct": Decimal("1.1")}
    )

    assert structure_parameters_key(same) == structure_parameters_key(DEFAULTS)
    assert structure_parameters_key(other) != structure_parameters_key(DEFAULTS)
    assert all(name in structure_parameters_key(DEFAULTS) for name in vars(DEFAULTS))


# The parameters of spec 032 (REQ-002, research R3)

NEW_NAMES = (
    "strong_min_gap_sessions",
    "strong_break_margin_pct",
    "strong_rejection_sessions",
    "strong_rejection_min_atr",
    "strong_atr_sessions",
)
WITHOUT_NEW = StructureParameters(**{**vars(DEFAULTS), **dict.fromkeys(NEW_NAMES)})
# The key as it was stored before spec 032, written out by hand
KEY_BEFORE_SPEC_032 = (
    '{"equal_tolerance_pct":"1","left_bars":5,"min_sessions":60,'
    '"range_min_touches":2,"range_min_width_pct":"3","right_bars":5,'
    '"strong_max_age_sessions":120,"strong_min_touches":3,"swing_comparisons":1,'
    '"zone_min_touches":2,"zone_width_pct":"1.5"}'
)


def test_the_key_without_the_new_values_is_the_one_stored_before() -> None:
    assert structure_parameters_key(WITHOUT_NEW) == KEY_BEFORE_SPEC_032


def test_the_key_with_the_new_values_lists_each_of_them() -> None:
    found = structure_parameters_key(DEFAULTS)

    assert found != KEY_BEFORE_SPEC_032
    assert all(f'"{name}"' in found for name in NEW_NAMES)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("strong_min_gap_sessions", 11),
        ("strong_break_margin_pct", Decimal("1.1")),
        ("strong_rejection_sessions", 11),
        ("strong_rejection_min_atr", Decimal("2.1")),
        ("strong_atr_sessions", 15),
    ],
)
def test_each_new_value_changes_the_key(name: str, value: object) -> None:
    other = StructureParameters(**{**vars(DEFAULTS), name: value})

    assert structure_parameters_key(other) != structure_parameters_key(DEFAULTS)


def test_the_new_values_have_no_default() -> None:
    with pytest.raises(TypeError):
        StructureParameters(
            **{k: v for k, v in vars(DEFAULTS).items() if k not in NEW_NAMES}
        )


def test_the_strength_rule_follows_the_parameters() -> None:
    assert DEFAULTS.strength_rule() == StrengthRule(
        min_touches=3,
        max_age_sessions=120,
        min_gap_sessions=10,
        break_margin_pct=Decimal("1.0"),
        rejection_sessions=10,
        rejection_min_atr=Decimal("2.0"),
        atr_sessions=14,
    )


@pytest.mark.parametrize("name", NEW_NAMES)
def test_the_strength_rule_fails_when_a_value_is_none(name: str) -> None:
    with pytest.raises(ValueError):
        StructureParameters(**{**vars(DEFAULTS), name: None}).strength_rule()


def zone_with(
    reasons: tuple[StrengthReason, ...], strength: Any, **more: Any
) -> PriceZone:
    assessment = ZoneAssessment(None, (CountedTouch(day(2)),), None, reasons)
    return PriceZone(
        Decimal(110),
        Decimal(110),
        (POINT,),
        "support",
        day(4),
        strength,
        assessment,
    )


def test_a_zone_is_strong_exactly_when_its_assessment_has_no_reason() -> None:
    assert zone_with((), "strong").strength == "strong"
    assert zone_with((StrengthReason.TOO_OLD,), None).strength is None
    for build in (
        lambda: zone_with((), None),
        lambda: zone_with((StrengthReason.TOO_OLD,), "strong"),
    ):
        with pytest.raises(ValueError):
            build()


def test_a_zone_without_an_assessment_keeps_its_strength_as_given() -> None:
    zone = PriceZone(Decimal(110), Decimal(110), (POINT,), "support", day(4), "strong")

    assert zone.assessment is None
    assert zone.strength == "strong"
