"""Zone strength (spec 032): values, breaks, counted touches, rejections, conditions.

Every price is made up. Each expected value is worked out by hand in a comment from the
definitions of the spec, never from what the code returns.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.domain.market.technicals import Bar
from agentic_investment_research.domain.market.zone_strength import (
    CountedTouch,
    StrengthReason,
    StrengthRule,
    Touch,
    ZoneAssessment,
    assess_zone,
)

D = Decimal
R = StrengthReason


def day(index: int) -> date:
    """The index-th weekday from Monday 2026-01-05."""
    weeks, rest = divmod(index, 5)
    return date(2026, 1, 5) + timedelta(days=weeks * 7 + rest)


# The values (data-model.md)


def test_the_default_rule_values_are_valid() -> None:
    RULE = StrengthRule(3, 120, 10, D("1.0"), 10, D("2.0"), 14)

    assert RULE.min_gap_sessions == 10


@pytest.mark.parametrize(
    "build",
    [
        lambda: StrengthRule(0, 120, 10, D(1), 10, D(2), 14),
        lambda: StrengthRule(3, 120, 0, D(1), 10, D(2), 14),
        lambda: StrengthRule(3, 120, 10, D(1), 0, D(2), 14),
        lambda: StrengthRule(3, 120, 10, D(1), 10, D(2), 0),
        lambda: StrengthRule(3, 120, 10, D("-0.1"), 10, D(2), 14),
        lambda: StrengthRule(3, 120, 10, D(1), 10, D(0), 14),
        lambda: CountedTouch(day(1), D("NaN")),
        lambda: CountedTouch(day(1), D("Infinity")),
        # not in the order of the rule
        lambda: ZoneAssessment(None, (), None, (R.TOO_OLD, R.TOO_FEW_TOUCHES)),
        lambda: ZoneAssessment(None, (), None, (R.TOO_OLD, R.TOO_OLD)),
        # an unknown rejection with another reason about rejection
        lambda: ZoneAssessment(
            None, (), None, (R.TOO_FEW_TOUCHES, R.REJECTION_UNKNOWN)
        ),
        lambda: ZoneAssessment(None, (), D(1), (R.REJECTION_UNKNOWN, R.WEAK_REJECTION)),
        # a weak rejection needs a typical rejection
        lambda: ZoneAssessment(None, (), None, (R.WEAK_REJECTION,)),
        lambda: ZoneAssessment(None, (), D("NaN"), ()),
        # a counted touch on or before the last break, and counted touches out of order
        lambda: ZoneAssessment(day(5), (CountedTouch(day(5)),), None, ()),
        lambda: ZoneAssessment(day(5), (CountedTouch(day(4)),), None, ()),
        lambda: ZoneAssessment(
            None, (CountedTouch(day(8)), CountedTouch(day(4))), None, ()
        ),
        lambda: ZoneAssessment(
            None, (CountedTouch(day(4)), CountedTouch(day(4))), None, ()
        ),
    ],
)
def test_an_invalid_value_is_refused(build: Any) -> None:
    with pytest.raises(ValueError):
        build()


def test_valid_assessments_are_accepted() -> None:
    ZoneAssessment(day(5), (CountedTouch(day(6), D("2.5")),), D("2.5"), ())
    ZoneAssessment(None, (), None, (R.TOO_FEW_TOUCHES, R.TOO_OLD))
    ZoneAssessment(None, (), D(1), (R.TOO_OLD, R.WEAK_REJECTION))
    ZoneAssessment(None, (), None, (R.TOO_OLD, R.REJECTION_UNKNOWN))


# Series and touches. The band is 100 to 101. With a margin of 1% a close is below the
# zone under 99.00 and above it over 102.01 (101 * 1.01). Closes are flat at 100.5, inside
# the band, unless a test names them; high and low of a session equal its close.

RULE = StrengthRule(3, 120, 10, D("1.0"), 10, D("2.0"), 14)
BOTTOM, TOP = D(100), D(101)
INSIDE = "100.5"


def bars_of(
    closes: dict[int, str] | None = None, *, count: int = 130, step: int = 1
) -> tuple[Bar, ...]:
    """`count` sessions, `step` days apart (weekdays when 1)."""
    closes = closes or {}
    found = []
    for index in range(count):
        close = D(closes.get(index, INSIDE))
        when = (
            day(index) if step == 1 else date(2026, 1, 5) + timedelta(days=index * step)
        )
        found.append(Bar(when, close, close, close))
    return tuple(found)


def low(position: int) -> Touch:
    return Touch(position, "low", BOTTOM)


def high(position: int) -> Touch:
    return Touch(position, "high", TOP)


def judged(
    touches: list[Touch],
    closes: dict[int, str] | None = None,
    rule: StrengthRule = RULE,
    **more: Any,
) -> ZoneAssessment:
    return assess_zone(rule, BOTTOM, TOP, touches, bars_of(closes, **more))


def sessions(found: ZoneAssessment) -> list[date]:
    return [each.session for each in found.counted]


# US1: the last break (REQ-003)


def test_a_close_below_the_zone_breaks_it_and_no_earlier_touch_counts() -> None:
    # US1-AS1: lows at 20, 40, 60 and a close of 98.50 (< 99.00) at 70
    found = judged([low(20), low(40), low(60)], {70: "98.50"}, count=80)

    assert found.last_break == day(70)
    assert found.counted == ()
    assert found.reasons == (R.TOO_FEW_TOUCHES,)


def test_without_a_break_every_separate_touch_counts() -> None:
    # US1-AS2: the lowest later close is 99.50, above 99.00; 40 - 20 and 60 - 40 are 20
    found = judged([low(20), low(40), low(60)], {70: "99.50"}, count=80)

    assert found.last_break is None
    assert sessions(found) == [day(20), day(40), day(60)]


def test_a_fall_and_a_recovery_are_two_breaks() -> None:
    # US1-AS3: 98.50 at 70 breaks down, 103.00 (> 102.01) at 75 breaks up
    found = judged([low(20), low(40), low(60)], {70: "98.50", 75: "103"}, count=80)

    assert found.last_break == day(75)


def test_former_resistance_becomes_support_after_a_break() -> None:
    # US1-AS4: highs at 20 and 40 (below the zone first), 103.00 at 50 breaks up, then
    # lows at 70, 90 and 110 are 20 apart and all count
    found = judged(
        [high(20), high(40), low(70), low(90), low(110)], {50: "103"}, count=120
    )

    assert found.last_break == day(50)
    assert sessions(found) == [day(70), day(90), day(110)]
    assert found.reasons == (R.REJECTION_UNKNOWN,)


def test_closes_before_the_first_touch_are_no_breaks() -> None:
    # US1-AS5: 98 at 5, 98.5 at 10 and 103 at 20 are before the first touch, at 30
    found = judged(
        [low(30), low(50), low(70)], {5: "98", 10: "98.5", 20: "103"}, count=80
    )

    assert found.last_break is None
    assert sessions(found) == [day(30), day(50), day(70)]


@pytest.mark.parametrize(
    ("touches", "close", "broken"),
    [
        # a zone first touched from above breaks down: 99.00 is at the margin, not beyond
        ([low(10)], "99.00", False),
        ([low(10)], "98.99", True),
        # a zone first touched from below breaks up: 102.01 is at the margin
        ([high(10)], "102.01", False),
        ([high(10)], "102.02", True),
        # a close on the side it is already on is no break
        ([low(10)], "150", False),
        ([high(10)], "50", False),
    ],
)
def test_the_margin_is_not_beyond_and_a_cent_further_is(
    touches: list[Touch], close: str, broken: bool
) -> None:
    found = judged(touches, {50: close}, count=60)

    assert found.last_break == (day(50) if broken else None)


def test_closes_inside_the_band_or_the_margin_leave_the_side_unchanged() -> None:
    # down at 50 (98.50), then 99.50, 100.50 and 101.50 (inside the margin, 102.01 is
    # the edge) and 98.60 (the same side again): the side is still below, so the last
    # break is 50 and no close of the sequence is another one
    closes = {50: "98.50", 55: "99.50", 60: "101.50", 65: "98.60", 70: "100.50"}
    found = judged([low(10)], closes, count=80)

    assert found.last_break == day(50)
    # still below after 101.50: 102.02 is now a break, 102.01 is not
    assert judged([low(10)], closes | {75: "102.01"}, count=80).last_break == day(50)
    assert judged([low(10)], closes | {75: "102.02"}, count=80).last_break == day(75)


def test_a_touch_in_the_session_of_the_break_does_not_count() -> None:
    # lows at 20, 40 and 50, and the close of 98.50 is in session 50
    found = judged([low(20), low(40), low(50)], {50: "98.50"}, count=60)

    assert found.last_break == day(50)
    assert found.counted == ()


@pytest.mark.parametrize(
    "touches",
    [[high(30), low(30)], [low(30), high(30)]],
    ids=["high first", "low first"],
)
def test_a_first_session_with_a_high_and_a_low_starts_above(
    touches: list[Touch],
) -> None:
    # It starts as a swing low, so the side is above and 103 at 40 is no break
    found = judged(touches, {40: "103"}, count=50)

    assert found.last_break is None


def test_a_first_session_with_only_a_high_starts_below() -> None:
    assert judged([high(30)], {40: "103"}, count=50).last_break == day(40)


# US2: the counted touches (REQ-004)


def test_touches_close_together_count_once() -> None:
    # US2-AS1: 26 is 6 after 20, 32 is 12 after 20
    found = judged([low(20), low(26), low(32)])

    assert sessions(found) == [day(20), day(32)]


def test_a_gap_of_exactly_the_limit_counts_and_one_below_does_not() -> None:
    # US2-AS2
    assert sessions(judged([low(20), low(30)])) == [day(20), day(30)]
    assert sessions(judged([low(20), low(29)])) == [day(20)]


def test_the_gap_is_from_the_last_counted_touch_not_the_last_touch() -> None:
    # 26 is skipped, and 30 is 10 after 20 though 4 after 26
    assert sessions(judged([low(20), low(26), low(30)])) == [day(20), day(30)]


def test_counting_starts_again_after_a_break() -> None:
    # US2-AS3: 28 is 8 after 20, but the break at 25 (98.50) restarts the count
    found = judged([low(20), low(28)], {25: "98.50"})

    assert found.last_break == day(25)
    assert sessions(found) == [day(28)]


@pytest.mark.parametrize(
    "touches",
    [[high(30), low(30)], [low(30), high(30)]],
    ids=["high first", "low first"],
)
def test_a_high_and_a_low_in_one_session_count_once(touches: list[Touch]) -> None:
    assert sessions(judged(touches)) == [day(30)]


def test_gaps_are_counted_in_stored_bars_whatever_the_dates() -> None:
    # Sessions are 3 days apart here: 20 and 29 are 9 stored sessions (27 days), and 20
    # and 30 are 10 (30 days)
    assert sessions(judged([low(20), low(29)], step=3)) == [
        date(2026, 1, 5) + timedelta(days=60)
    ]
    assert len(judged([low(20), low(30)], step=3).counted) == 2


# US3: the rejection (REQ-005). Sessions of these series close at 100.5 with a high 1
# above and a low 1 below, so each true range is 2 and the ATR is 2, unless a test says
# otherwise. A close named in a test is a spike: its high and low are 1 beyond it.


def ranged(
    closes: dict[int, str] | None = None, *, count: int = 130
) -> tuple[Bar, ...]:
    closes = closes or {}
    found = []
    for index in range(count):
        close = D(closes.get(index, INSIDE))
        found.append(Bar(day(index), close, close + 1, close - 1))
    return tuple(found)


def rejections(
    touches: list[Touch],
    closes: dict[int, str] | None = None,
    rule: StrengthRule = RULE,
    **more: Any,
) -> list[Decimal | None]:
    found = assess_zone(rule, BOTTOM, TOP, touches, ranged(closes, **more))
    return [each.rejection for each in found.counted]


def test_the_rejection_of_a_low_is_the_move_up_in_atrs() -> None:
    # US3-AS1: low 100, highest close 105 in the 10 sessions after, ATR 2:
    # (105 - 100) * 14 / (14 * 2) = 2.5
    assert rejections([low(20)], {30: "105"}, count=31) == [D("2.5")]


def test_the_rejection_of_a_high_is_the_move_down_in_atrs() -> None:
    # (101 - 96) * 14 / 28 = 2.5; a mirror of the low
    assert rejections([high(20)], {23: "96"}, count=31) == [D("2.5")]


def test_the_best_close_of_the_window_counts_and_later_ones_do_not() -> None:
    # 103 at 22, 105 at 26, 104 at 28; 120 at 31 is the 11th session after
    closes = {22: "103", 26: "105", 28: "104", 31: "120"}

    assert rejections([low(20)], closes, count=32) == [D("2.5")]


def test_a_move_that_goes_the_wrong_way_is_a_negative_rejection() -> None:
    # highest close 99.50: (99.5 - 100) * 14 / 28 = -0.25
    assert rejections([low(20)], dict.fromkeys(range(21, 31), "99.5"), count=31) == [
        D("-0.25")
    ]


def test_the_rejection_is_unknown_with_9_sessions_after_and_known_with_10() -> None:
    # US3-AS3
    assert rejections([low(20)], {29: "105"}, count=30) == [None]
    assert rejections([low(20)], {30: "105"}, count=31) == [D("2.5")]


def test_the_rejection_is_unknown_with_14_sessions_before_and_known_with_15() -> None:
    # US3-AS5: a true range needs the session before it, so 14 true ranges need 15
    assert rejections([low(14)], {24: "105"}, count=40) == [None]
    # 14 true ranges of 2, move 105 - 100 = 5: 5 * 14 / 28
    assert rejections([low(15)], {25: "105"}, count=40) == [D("2.5")]


def test_a_gap_from_the_previous_close_is_part_of_the_true_range() -> None:
    # Close 115.5 at 10 (a jump of 15): the true ranges of sessions 10 and 11 are 16 each
    # (|116.5 - 100.5| and |99.5 - 115.5|). Window 6 to 19: 12 * 2 + 2 * 16 = 56, and
    # 5 * 14 / 56 = 1.25. Without the gap it would be 2.5
    assert rejections([low(20)], {10: "115.5", 30: "105"}, count=31) == [D("1.25")]


def test_a_zero_atr_leaves_the_rejection_unknown() -> None:
    # Flat sessions: high = low = close, every true range is 0
    found = judged([low(20)], {30: "105"}, count=31)

    assert [each.rejection for each in found.counted] == [None]


def test_a_move_of_exactly_the_minimum_counts_when_the_atr_does_not_divide() -> None:
    # 3 sessions of true range 0.1, 0.2 and 0.2 (sum 0.5, ATR 0.1666...) before a low of
    # 100 at 10; the highest close in the next 2 sessions is 100.5, a move of 0.5.
    # 0.5 * 3 / 0.5 = 3 exactly. Dividing the ATR first rounds it up to 0.1666...667, and
    # 0.5 over that is 2.999...: just under the minimum
    rule = StrengthRule(1, 120, 10, D("1.0"), 2, D(3), 3)

    def made(top_close: str) -> tuple[Bar, ...]:
        highs = {7: "100.1", 8: "100.2", 9: "100.2"}
        return tuple(
            Bar(
                day(index),
                D(top_close) if index == 12 else D(100),
                D(highs.get(index, "100")),
                D(100),
            )
            for index in range(13)
        )

    exact = assess_zone(rule, BOTTOM, TOP, [low(10)], made("100.5"))
    below = assess_zone(rule, BOTTOM, TOP, [low(10)], made("100.49"))

    assert [each.rejection for each in exact.counted] == [D(3)]
    assert exact.reasons == ()
    # 0.49 * 3 / 0.5 = 2.94
    assert [each.rejection for each in below.counted] == [D("2.94")]
    assert below.reasons == (R.WEAK_REJECTION,)


@pytest.mark.parametrize(
    ("price", "high_before", "top_close", "expected"),
    [
        # The move has 29 digits: 101.5 - (100 + 1e-28) = 1.5 - 1e-28. The true ranges are
        # 1 each, so the rejection is the move * 3 / 3. In 28 digits it would be 1.5
        (
            "100.0000000000000000000000000001",
            "101",
            "101.5",
            "1.4999999999999999999999999999",
        ),
        # The sum has 29 digits: 3 * (1 + 1e-28) = 3 + 3e-28. The move is 3, and
        # 3 * 3 / (3 + 3e-28) = 3 - 3e-28 to 34 digits. In 28 digits it would be 3
        (
            "100",
            "101.0000000000000000000000000001",
            "103",
            "2.9999999999999999999999999997",
        ),
    ],
    ids=["the move", "the sum of the true ranges"],
)
def test_a_rejection_keeps_the_digits_of_long_prices(
    price: str, high_before: str, top_close: str, expected: str
) -> None:
    # Research R2: every step uses the 34 digits of the indicators, not the default 28
    rule = StrengthRule(1, 120, 10, D("1.0"), 2, D(1), 3)
    bars = tuple(
        Bar(
            day(index),
            D(top_close) if index == 12 else D(100),
            D(high_before) if index in (7, 8, 9) else D(100),
            D(100),
        )
        for index in range(13)
    )

    found = assess_zone(rule, BOTTOM, TOP, [Touch(10, "low", D(price))], bars)

    assert [each.rejection for each in found.counted] == [D(expected)]


# US3: the conditions and the reasons (REQ-006, REQ-007). Three lows 40 sessions apart,
# at 20, 60 and 100, each followed by a spike 10 sessions later, at 30, 70 and 110. A
# spike to 104 is a move of 4 over an ATR of 2: a rejection of 2.0. The windows of the
# true ranges (6 to 19, 46 to 59, 86 to 99) hold no spike, and the spikes' own sessions
# are not in them.

LOWS = [low(20), low(60), low(100)]


def spikes(*closes: str) -> dict[int, str]:
    return dict(zip((30, 70, 110, 150), closes, strict=False))


def strength(
    touches: list[Touch],
    closes: dict[int, str] | None = None,
    rule: StrengthRule = RULE,
    count: int = 130,
) -> ZoneAssessment:
    return assess_zone(rule, BOTTOM, TOP, touches, ranged(closes, count=count))


def test_a_zone_that_meets_every_condition_is_strong() -> None:
    found = strength(LOWS, spikes("104", "104", "104"))

    assert found.reasons == ()
    assert found.strong
    assert [each.rejection for each in found.counted] == [D(2)] * 3
    assert found.typical_rejection == D(2)


def test_too_few_counted_touches_is_the_only_reason_when_it_fails_alone() -> None:
    found = strength(LOWS[:2], spikes("104", "104"))

    assert found.reasons == (R.TOO_FEW_TOUCHES,)
    assert found.typical_rejection is None


def test_a_newest_touch_120_sessions_old_is_not_too_old_and_121_is() -> None:
    # The newest touch is at 100: 221 sessions give an age of 120, 222 give 121
    closes = spikes("104", "104", "104")

    assert strength(LOWS, closes, count=221).reasons == ()
    assert strength(LOWS, closes, count=222).reasons == (R.TOO_OLD,)


def test_the_age_is_taken_from_the_newest_touch_even_when_it_is_not_counted() -> None:
    # A touch at 105 is 5 after the one at 100 and is not counted. 226 sessions give it
    # an age of 120, but the one at 100 an age of 125
    found = strength([*LOWS, low(105)], spikes("104", "104", "104"), count=226)

    assert sessions(found) == [day(20), day(60), day(100)]
    assert found.reasons == ()
    assert strength(
        [*LOWS, low(105)], spikes("104", "104", "104"), count=227
    ).reasons == (R.TOO_OLD,)


def test_a_touch_without_a_known_rejection_is_the_only_reason_when_it_fails_alone() -> (
    None
):
    # US3-AS4: 105 sessions leave the touch at 100 with 4 sessions after it; two of three
    # are known, and a rejection that is unknown is never weak
    found = strength(LOWS, spikes("104", "104"), count=105)

    assert found.reasons == (R.REJECTION_UNKNOWN,)
    assert [each.rejection for each in found.counted] == [D(2), D(2), None]
    assert found.typical_rejection is None


def test_a_typical_rejection_under_the_minimum_is_weak() -> None:
    # 103 gives a move of 3 and a rejection of 1.5, three times
    found = strength(LOWS, spikes("103", "103", "103"))

    assert found.reasons == (R.WEAK_REJECTION,)
    assert found.typical_rejection == D("1.5")


def test_the_median_of_an_odd_count_is_the_middle_value() -> None:
    # US3-AS2: moves 2, 4 and 8 give 1.0, 2.0 and 4.0; the median 2.0 is enough
    found = strength(LOWS, spikes("102", "104", "108"))

    assert [each.rejection for each in found.counted] == [D(1), D(2), D(4)]
    assert found.typical_rejection == D(2)
    assert found.reasons == ()
    # 1.0, 1.9 and 4.0: the median 1.9 is not
    weak = strength(LOWS, spikes("102", "103.8", "108"))

    assert weak.typical_rejection == D("1.9")
    assert weak.reasons == (R.WEAK_REJECTION,)


def test_the_median_of_an_even_count_is_the_mean_of_the_middle_two() -> None:
    # Four lows with rejections 1.0, 2.0, 3.0 and 4.0: (2.0 + 3.0) / 2 = 2.5
    touches = [*LOWS, low(140)]
    found = strength(touches, spikes("102", "104", "106", "108"), count=170)

    assert [each.rejection for each in found.counted] == [D(1), D(2), D(3), D(4)]
    assert found.typical_rejection == D("2.5")
    assert found.reasons == ()


def test_the_median_uses_the_known_rejections_when_there_are_enough_of_them() -> None:
    # Four counted touches, the last with 4 sessions after it: known 1.0, 2.0 and 4.0
    touches = [*LOWS, low(140)]
    found = strength(touches, spikes("102", "104", "108"), count=145)

    assert [each.rejection for each in found.counted][-1] is None
    assert found.typical_rejection == D(2)
    assert found.reasons == ()


def test_several_reasons_come_in_the_order_of_the_rule() -> None:
    # Two touches only, the newest 161 sessions old
    assert strength(LOWS[:2], spikes("104", "104"), count=222).reasons == (
        R.TOO_FEW_TOUCHES,
        R.TOO_OLD,
    )
    # Too old with a weak rejection
    assert strength(LOWS, spikes("103", "103", "103"), count=222).reasons == (
        R.TOO_OLD,
        R.WEAK_REJECTION,
    )
    # Touches at 3, 13 and 23 have fewer than 15 sessions before them, except the last:
    # one known rejection of three, and the newest touch is 126 sessions old
    found = strength([low(3), low(13), low(23)], count=150)
    assert found.reasons == (R.TOO_OLD, R.REJECTION_UNKNOWN)


def test_no_touch_after_the_last_break_gives_too_few_touches_only() -> None:
    # Break at 110 (98.50); the touches are before it, and 300 sessions would make any
    # touch too old
    found = strength(LOWS, {110: "98.50"}, count=300)

    assert found.last_break == day(110)
    assert found.counted == ()
    assert found.reasons == (R.TOO_FEW_TOUCHES,)


def test_the_window_moving_on_drops_the_break_and_the_touch_that_left() -> None:
    # A high at 20 (the side starts below), a break upward at 40 (103 is over 102.01; the
    # spike of 102 at 30 is not), then lows at 60, 100 and 140
    closes = {40: "103"} | spikes("102", "104", "108")
    series = ranged(closes, count=170)
    touches = [high(20), low(60), low(100), low(140)]

    whole = assess_zone(RULE, BOTTOM, TOP, touches, series)

    assert whole.last_break == day(40)
    assert sessions(whole) == [day(60), day(100), day(140)]
    # Without the 50 oldest bars the break and the touch at 20 are gone; the others are
    # 10, 50 and 90
    later = assess_zone(RULE, BOTTOM, TOP, [low(10), low(50), low(90)], series[50:])

    assert later.last_break is None
    assert sessions(later) == sessions(whole)
    # Without the 30 oldest bars of a series without a break, the touch at 20 is gone
    plain = ranged(spikes("104", "104", "104"))
    assert len(assess_zone(RULE, BOTTOM, TOP, LOWS, plain).counted) == 3
    cut = assess_zone(RULE, BOTTOM, TOP, [low(30), low(70)], plain[30:])
    assert [each.session for each in cut.counted] == [day(60), day(100)]
    assert cut.reasons == (R.TOO_FEW_TOUCHES,)


def test_touches_in_the_stored_order_are_judged_low_first_and_not_reordered() -> None:
    # Stored order is session, then high before low; the rule puts the low first, so the
    # side starts above and 103 at 40 is no break
    touches = [high(30), low(30)]

    found = judged(touches, {40: "103"}, count=50)

    assert found.last_break is None
    assert touches == [high(30), low(30)]


def test_a_zone_needs_a_touch() -> None:
    with pytest.raises(ValueError):
        judged([])
