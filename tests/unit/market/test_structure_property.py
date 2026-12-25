"""Properties of `domain/market/structure.py` on generated series (spec 021, US5-AS3, US1-AS8).

Every price is made up.
"""

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.structure import (
    PriceZone,
    StructureParameters,
    SwingPoint,
    compute_structure,
)
from agentic_investment_research.domain.market.technicals import (
    Bar,
    SplitEvent,
    split_adjust,
)
from tests.unit.market.test_technicals_property import as_points

START = date(2026, 1, 5)
# Narrow price steps, so that swings, equal prices and zones all occur
CENTS = st.integers(9_500, 10_500)


@st.composite
def parameters(draw: st.DrawFn) -> StructureParameters:
    percent = st.integers(0, 40).map(lambda n: Decimal(n) / 10)
    return StructureParameters(
        min_sessions=draw(st.integers(3, 8)),
        left_bars=draw(st.integers(1, 3)),
        right_bars=draw(st.integers(1, 3)),
        equal_tolerance_pct=draw(percent),
        swing_comparisons=draw(st.integers(1, 2)),
        range_min_touches=2,
        range_min_width_pct=draw(percent),
        zone_width_pct=draw(percent),
        zone_min_touches=2,
        strong_min_touches=3,
        strong_max_age_sessions=draw(st.integers(1, 20)),
        strong_min_gap_sessions=draw(st.integers(1, 6)),
        strong_break_margin_pct=draw(percent),
        strong_rejection_sessions=draw(st.integers(1, 4)),
        strong_rejection_min_atr=Decimal(draw(st.integers(1, 30))) / 10,
        strong_atr_sessions=draw(st.integers(1, 4)),
    )


@st.composite
def series(draw: st.DrawFn) -> tuple[Bar, ...]:
    found = []
    for n in range(draw(st.integers(8, 40))):
        low = Decimal(draw(CENTS)) / 100
        spread = Decimal(draw(st.integers(0, 100))) / 100
        found.append(
            Bar(START + timedelta(days=n), low + spread / 2, low + spread, low)
        )
    return tuple(found)


def swings_of(values: StructureParameters, bars: tuple[Bar, ...]) -> list[SwingPoint]:
    content = compute_structure(values, bars, splits_pending=False, adjusted=True)[
        0
    ].content
    return [each for each in content or () if isinstance(each, SwingPoint)]


@given(parameters(), series())
def test_a_swing_is_confirmed_exactly_right_bars_sessions_later(
    values: StructureParameters, bars: tuple[Bar, ...]
) -> None:
    index = {bar.as_of: n for n, bar in enumerate(bars)}

    for each in swings_of(values, bars):
        assert index[each.confirmed] - index[each.session] == values.right_bars


@given(parameters(), series())
def test_zones_are_no_wider_than_the_width_and_share_no_swing(
    values: StructureParameters, bars: tuple[Bar, ...]
) -> None:
    content = compute_structure(values, bars, splits_pending=False, adjusted=True)[
        2
    ].content
    zones = [each for each in content or () if isinstance(each, PriceZone)]

    touched = [(t.kind, t.session) for zone in zones for t in zone.touches]
    assert len(touched) == len(set(touched))
    for zone in zones:
        assert (zone.top - zone.bottom) * 100 <= values.zone_width_pct * zone.bottom


def zones_of(values: StructureParameters, bars: tuple[Bar, ...]) -> list[PriceZone]:
    content = compute_structure(values, bars, splits_pending=False, adjusted=True)[
        2
    ].content
    return [each for each in content or () if isinstance(each, PriceZone)]


@given(parameters(), series())
def test_strong_exactly_when_there_is_no_reason_and_the_counted_touches_are_apart(
    values: StructureParameters, bars: tuple[Bar, ...]
) -> None:
    # SC-001 and REQ-004: nothing counts on or before the last break, and counted
    # touches are at least the gap apart in stored bars
    index = {bar.as_of: n for n, bar in enumerate(bars)}

    for zone in zones_of(values, bars):
        found = zone.assessment
        assert found is not None
        assert (zone.strength == "strong") == (not found.reasons)
        counted = [index[each.session] for each in found.counted]
        if found.last_break is not None:
            assert all(each > index[found.last_break] for each in counted)
        assert all(
            later - earlier >= values.strong_min_gap_sessions
            for earlier, later in zip(counted, counted[1:], strict=False)
        )
        touched = {index[each.session] for each in zone.touches}
        assert set(counted) <= touched


@st.composite
def cut_series(draw: st.DrawFn) -> tuple[list[PricePoint], int, date]:
    points = as_points(draw(series()), volume_adjusted=True)
    end = draw(st.integers(1, len(points)))
    later = points[end - 1].as_of + timedelta(days=draw(st.integers(1, 5)))
    return points, end, later


@given(parameters(), cut_series())
def test_later_bars_and_splits_change_no_result(
    values: StructureParameters, case: tuple[list[PricePoint], int, date]
) -> None:
    points, end, ex_date = case
    day = points[end - 1].as_of
    events = (SplitEvent(ex_date, Decimal(4), Decimal(1)),)

    def computed(bars: tuple[Bar, ...]) -> object:
        return compute_structure(values, bars, splits_pending=False, adjusted=True)

    # As computed on that day, before the later bars and the split existed
    then = computed(split_adjust(points[:end], ()))
    # As cut from everything known later, with the split events up to the day
    known = [each for each in events if each.ex_date <= day]
    now = computed(split_adjust(points, known)[:end])

    assert then == now
    # SC-004: and so is each zone's assessment, break date and rejections included
    assert [
        each.assessment for each in zones_of(values, split_adjust(points[:end], ()))
    ] == [
        each.assessment for each in zones_of(values, split_adjust(points, known)[:end])
    ]
