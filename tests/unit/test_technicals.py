"""The values and helpers of `domain/market/technicals.py` (spec 013, data-model.md).

Every instrument, price and volume is made up. Indicator formulas have their own
sections below, in the order of the tasks.
"""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.technicals import (
    Bar,
    HistoryState,
    IndicatorResult,
    IndicatorSpec,
    SplitEvent,
    Unavailable,
    history_state,
    history_window,
    needs,
    series_key,
    split_adjust,
)

D = Decimal
START = date(2026, 1, 5)


def day(n: int) -> date:
    return START + timedelta(days=n)


def point(
    n: int,
    close: str = "100",
    *,
    high: str | None = None,
    low: str | None = None,
    volume: int | None = 1000,
    volume_adjusted: bool = False,
) -> PricePoint:
    return PricePoint(
        instrument_id=1,
        as_of=day(n),
        close=D(close),
        volume=volume,
        currency="DKK",
        adjusted=False,
        source="eodhd",
        retrieved_at=datetime(2026, 12, 11, 8, tzinfo=UTC),
        published_at=datetime(2026, 12, 10, 15, tzinfo=UTC),
        high=None if high is None else D(high),
        low=None if low is None else D(low),
        volume_adjusted=volume_adjusted,
    )


def bar(n: int, close: str = "100", **more: str | int | None) -> Bar:
    return Bar(
        as_of=day(n),
        close=D(close),
        high=None if more.get("high") is None else D(str(more["high"])),
        low=None if more.get("low") is None else D(str(more["low"])),
        volume=None if more.get("volume") is None else D(str(more["volume"])),
    )


def split(n: int, new: str, old: str) -> SplitEvent:
    return SplitEvent(ex_date=day(n), new=D(new), old=D(old))


# The values


def test_a_split_needs_two_positive_ratio_parts() -> None:
    for new, old in (
        ("0", "1"),
        ("2", "0"),
        ("-2", "1"),
        ("2", "NaN"),
        ("Infinity", "1"),
    ):
        with pytest.raises(ValueError, match="ratio"):
            split(1, new, old)


def test_the_words_of_unavailable_and_the_history_states_are_the_documented_ones() -> (
    None
):
    assert {u.value for u in Unavailable} == {
        "insufficient_history",
        "no_history",
        "splits_pending",
        "no_benchmark",
        "benchmark_history",
        "own_benchmark",
        "missing_volume",
        "no_volume",
        "missing_high_low",
        "no_price_change",
    }
    assert {s.value for s in HistoryState} == {
        "complete",
        "limited",
        "pending",
        "failed",
        "no_source",
    }


def test_a_result_is_ok_with_a_value_and_no_reason() -> None:
    result = IndicatorResult(name="sma", parameters=(("period", 20),), value=D("1.5"))

    assert (result.status, result.reason, result.value) == ("ok", None, D("1.5"))


def test_a_result_is_unavailable_with_a_reason_and_no_value() -> None:
    result = IndicatorResult(
        name="sma",
        parameters=(("period", 200),),
        reason=Unavailable.INSUFFICIENT_HISTORY,
        needed=200,
        available=199,
    )

    assert (result.status, result.value) == ("unavailable", None)
    assert (result.needed, result.available) == (200, 199)


def test_a_result_with_both_a_value_and_a_reason_is_refused() -> None:
    # US4-AS9: an unavailable value never carries a number, not even 0
    for value in (D("0"), D("1")):
        with pytest.raises(ValueError, match="value"):
            IndicatorResult(
                name="sma",
                parameters=(("period", 20),),
                value=value,
                reason=Unavailable.NO_HISTORY,
            )


def test_a_result_with_neither_a_value_nor_a_reason_is_refused() -> None:
    with pytest.raises(ValueError, match="value or a reason"):
        IndicatorResult(name="sma", parameters=(("period", 20),))


def test_a_value_must_be_finite() -> None:
    with pytest.raises(ValueError, match="finite"):
        IndicatorResult(name="sma", parameters=(("period", 20),), value=D("NaN"))


def test_the_sessions_needed_and_available_go_with_a_short_history_only() -> None:
    with pytest.raises(ValueError, match="needed"):
        IndicatorResult(
            name="sma",
            parameters=(("period", 20),),
            value=D(1),
            needed=20,
            available=20,
        )
    with pytest.raises(ValueError, match="needed"):
        IndicatorResult(
            name="sma",
            parameters=(("period", 20),),
            reason=Unavailable.NO_HISTORY,
            needed=20,
            available=0,
        )


def test_a_spec_keeps_its_parameters_sorted() -> None:
    found = IndicatorSpec("macd", (("slow", 26), ("fast", 12), ("signal", 9)))

    assert found.parameters == (("fast", 12), ("signal", 9), ("slow", 26))
    assert found.value("slow") == 26


# needs (REQ-012)


@pytest.mark.parametrize(
    ("name", "parameters", "expected"),
    [
        ("sma", {"period": 200}, 200),
        ("ema", {"period": 26}, 26),
        ("macd", {"fast": 12, "slow": 26, "signal": 9}, 34),
        ("rsi", {"period": 14}, 15),
        ("atr", {"period": 14}, 15),
        ("volume_ratio", {"period": 20}, 21),
        ("relative_strength", {"lookback_days": 63}, 64),
        ("range_52w", {}, None),
    ],
)
def test_the_bars_an_indicator_needs(
    name: str, parameters: dict[str, int], expected: int | None
) -> None:
    assert needs(IndicatorSpec(name, tuple(parameters.items()))) == expected


def test_a_spec_with_an_unknown_name_is_refused() -> None:
    with pytest.raises(ValueError, match="indicator"):
        IndicatorSpec("stochastic", (("period", 5),))


# split_adjust (REQ-005, research R2)


def test_a_forward_split_divides_the_prices_before_its_ex_date_and_multiplies_volume() -> (
    None
):
    points = [
        point(0, "200", high="204", low="196", volume=1000),
        point(1, "202", high="206", low="198", volume=1100),
        point(2, "101", high="103", low="99", volume=2400),  # the ex-date
        point(3, "102", high="104", low="100", volume=2500),
    ]

    found = split_adjust(points, [split(2, "2", "1")], volume_adjusted=False)

    assert [b.close for b in found] == [D("100"), D("101"), D("101"), D("102")]
    assert [b.high for b in found] == [D("102"), D("103"), D("103"), D("104")]
    assert [b.low for b in found] == [D("98"), D("99"), D("99"), D("100")]
    assert [b.volume for b in found] == [D("2000"), D("2200"), D("2400"), D("2500")]
    assert [b.as_of for b in found] == [day(n) for n in range(4)]


def test_a_reverse_split_multiplies_the_prices_before_its_ex_date() -> None:
    points = [point(0, "25", high="26", low="24", volume=4000), point(1, "100")]

    found = split_adjust(points, [split(1, "1", "4")], volume_adjusted=False)

    assert (found[0].close, found[0].high, found[0].low) == (D(100), D(104), D(96))
    assert found[0].volume == D(1000)
    assert found[1].close == D(100)


def test_a_non_standard_ratio_is_exact_where_it_can_be() -> None:
    points = [point(0, "104"), point(1, "100")]

    found = split_adjust(points, [split(1, "104", "100")], volume_adjusted=False)

    assert found[0].close == D(100)


def test_a_ratio_that_does_not_end_is_rounded_at_the_working_precision() -> None:
    found = split_adjust(
        [point(0, "100"), point(1, "100")], [split(1, "3", "1")], volume_adjusted=False
    )

    assert found[0].close == D("33.33333333333333333333333333333333")


def test_two_splits_apply_their_product_to_the_bars_before_both() -> None:
    points = [point(0, "400"), point(1, "200"), point(2, "100")]

    found = split_adjust(
        points, [split(1, "2", "1"), split(2, "2", "1")], volume_adjusted=False
    )

    assert [b.close for b in found] == [D(100), D(100), D(100)]


def test_the_order_of_the_splits_does_not_matter() -> None:
    points = [point(0, "400"), point(1, "200"), point(2, "100")]
    splits = [split(1, "2", "1"), split(2, "2", "1")]

    assert split_adjust(points, splits, volume_adjusted=False) == split_adjust(
        points, splits[::-1], volume_adjusted=False
    )


def test_a_volume_that_the_provider_adjusted_is_left_alone() -> None:
    points = [point(0, "200", volume=2000), point(1, "100", volume=2100)]

    found = split_adjust(points, [split(1, "2", "1")], volume_adjusted=True)

    assert [b.close for b in found] == [D(100), D(100)]
    assert [b.volume for b in found] == [D(2000), D(2100)]


def test_each_bar_says_whether_its_volume_was_adjusted_when_no_flag_is_given() -> None:
    points = [
        point(0, "200", volume=2000, volume_adjusted=True),
        point(1, "200", volume=2000, volume_adjusted=False),
        point(2, "100"),
    ]

    found = split_adjust(points, [split(2, "2", "1")])

    assert [b.volume for b in found] == [D(2000), D(4000), D(1000)]


def test_raw_bars_across_a_four_to_one_split_adjust_prices_and_volume_by_the_ratio() -> (
    None
):
    # A provider with raw prices and raw volume (spec 028, REQ-018, US1-AS9): each bar
    # says its volume is not adjusted, and no flag is given for the series
    points = [
        point(0, "400", high="408", low="392", volume=1000),
        point(1, "404", high="410", low="396", volume=1200),
        point(2, "101", high="103", low="99", volume=4400),  # the ex-date
        point(3, "102", high="104", low="100", volume=4000),
    ]

    found = split_adjust(points, [split(2, "4", "1")])

    assert [b.close for b in found] == [D(100), D(101), D(101), D(102)]
    assert [b.high for b in found] == [D(102), D("102.5"), D(103), D(104)]
    assert [b.low for b in found] == [D(98), D(99), D(99), D(100)]
    assert [b.volume for b in found] == [D(4000), D(4800), D(4400), D(4000)]


def test_bars_whose_volume_is_adjusted_keep_their_volume_across_a_four_to_one_split() -> (
    None
):
    points = [
        point(0, "400", volume=4000, volume_adjusted=True),
        point(1, "101", volume=4400, volume_adjusted=True),
    ]

    found = split_adjust(points, [split(1, "4", "1")])

    assert [b.close for b in found] == [D(100), D(101)]
    assert [b.volume for b in found] == [D(4000), D(4400)]


def test_a_split_after_the_window_changes_every_bar_and_one_before_it_none() -> None:
    points = [point(5, "100"), point(6, "100")]

    after = split_adjust(points, [split(9, "2", "1")], volume_adjusted=False)
    before = split_adjust(points, [split(1, "2", "1")], volume_adjusted=False)

    assert [b.close for b in after] == [D(50), D(50)]
    assert [b.close for b in before] == [D(100), D(100)]


def test_no_split_leaves_the_bars_as_they_are() -> None:
    points = [point(0, "100.10", high="101", low="99.5"), point(1, "100", volume=None)]

    found = split_adjust(points, [], volume_adjusted=False)

    assert found == (
        Bar(day(0), D("100.10"), D("101"), D("99.5"), D(1000)),
        Bar(day(1), D(100), None, None, None),
    )


def test_a_missing_high_low_or_volume_stays_missing() -> None:
    found = split_adjust([point(0, "200", volume=None)], [split(1, "2", "1")])

    assert (found[0].high, found[0].low, found[0].volume) == (None, None, None)
    assert found[0].close == D(100)


def test_the_bars_come_back_oldest_first_whatever_the_order_given() -> None:
    points = [point(2), point(0), point(1)]

    assert [b.as_of for b in split_adjust(points, [])] == [day(0), day(1), day(2)]


def test_one_bar_per_date_is_required() -> None:
    with pytest.raises(ValueError, match="date"):
        split_adjust([point(0), point(0, "101")], [])


# history_window


def test_the_window_holds_the_newest_bars_oldest_first() -> None:
    bars = [bar(n) for n in (3, 0, 4, 1, 2)]

    assert [b.as_of for b in history_window(bars, 3)] == [day(2), day(3), day(4)]


def test_a_window_of_fewer_bars_than_asked_holds_what_there_is() -> None:
    bars = [bar(n) for n in range(3)]

    assert history_window(bars, 260) == tuple(bars)


# series_key (REQ-016, US6-AS4)


def test_the_same_inputs_in_any_order_have_the_same_key() -> None:
    bars = [bar(n, str(100 + n), high=str(101 + n), low=str(99 + n)) for n in range(30)]
    splits = [split(5, "2", "1"), split(9, "1", "4")]
    shuffled = bars[:]
    random.Random(7).shuffle(shuffled)

    assert series_key(bars, splits) == series_key(shuffled, splits[::-1])


def test_the_key_does_not_depend_on_how_a_number_is_written() -> None:
    assert series_key([bar(0, "100.50")], []) == series_key([bar(0, "100.5000")], [])
    assert series_key([bar(0, "100")], []) == series_key([bar(0, "1E+2")], [])


@pytest.mark.parametrize(
    "changed",
    [
        bar(0, "100.01"),
        bar(0, "100", high="101"),
        bar(0, "100", low="99"),
        bar(0, "100", volume=5),
        bar(1, "100"),
    ],
)
def test_the_key_changes_when_one_value_of_one_bar_changes(changed: Bar) -> None:
    assert series_key([bar(0, "100")], []) != series_key([changed], [])


def test_the_key_changes_with_the_splits_the_bars_or_the_benchmark() -> None:
    bars = [bar(0), bar(1)]

    plain = series_key(bars, [])

    assert plain != series_key(bars, [split(1, "2", "1")])
    assert plain != series_key(bars, [], [bar(0)])
    assert series_key(bars, [], [bar(0)]) != series_key(bars, [], [bar(0, "101")])


def test_the_key_changes_with_the_adjustment() -> None:
    bars = [bar(0)]

    assert series_key(bars, []) != series_key(bars, [], adjustment="none")


def test_the_key_is_a_sha256_in_hexadecimal() -> None:
    key = series_key([bar(0)], [])

    assert len(key) == 64
    assert int(key, 16) >= 0


# history_state (data-model.md, "State transitions of a history")


def state(**changes: object) -> HistoryState:
    values: dict[str, object] = {
        "has_source": True,
        "sessions": 260,
        "history_days": 260,
        "oldest": day(0),
        "asked_from": day(0),
        "failed": False,
        "waiting": False,
        "splits_pending": False,
    }
    return history_state(**{**values, **changes})  # type: ignore[arg-type]


def test_a_full_window_is_complete() -> None:
    assert state() is HistoryState.COMPLETE


def test_a_window_that_starts_after_the_first_session_is_limited() -> None:
    assert (
        state(sessions=249, oldest=day(11), asked_from=day(0)) is HistoryState.LIMITED
    )


def test_a_window_short_of_sessions_that_starts_at_the_first_session_is_complete() -> (
    None
):
    # A session that the provider has no bar for does not make the history limited
    assert (
        state(sessions=259, oldest=day(0), asked_from=day(0)) is HistoryState.COMPLETE
    )


def test_a_history_grows_to_complete() -> None:
    assert state(sessions=250, oldest=day(10)) is HistoryState.LIMITED
    assert state(sessions=260, oldest=day(10)) is HistoryState.COMPLETE


def test_a_history_that_is_not_fetched_is_pending() -> None:
    assert state(sessions=0, oldest=None, asked_from=None) is HistoryState.PENDING


def test_a_history_waiting_for_budget_is_pending_even_with_some_bars() -> None:
    assert state(sessions=3, oldest=day(250), waiting=True) is HistoryState.PENDING


def test_a_history_waiting_for_its_split_list_is_pending() -> None:
    assert state(splits_pending=True) is HistoryState.PENDING


def test_a_failed_attempt_is_failed_whatever_is_stored() -> None:
    assert state(failed=True) is HistoryState.FAILED
    assert state(failed=True, sessions=0, oldest=None) is HistoryState.FAILED


def test_an_instrument_with_no_source_has_no_source() -> None:
    assert state(has_source=False, sessions=0, oldest=None) is HistoryState.NO_SOURCE
    assert state(has_source=False, failed=True) is HistoryState.NO_SOURCE


# The indicators (spec 013, REQ-012 to REQ-014; T014 to T016)

from agentic_investment_research.domain.market.technicals import (  # noqa: E402
    atr,
    ema,
    macd,
    range_52w,
    relative_strength,
    rsi,
    sma,
    true_range,
    volume_ratio,
)


def series(
    closes: list[int],
    *,
    high: int | None = 1,
    low: int | None = 1,
    volume: int | None = 100,
    start: date = START,
    step: int = 1,
) -> list[Bar]:
    """Bars oldest first; high and low are `close` plus and minus the given amounts."""
    return [
        Bar(
            as_of=start + timedelta(days=step * n),
            close=D(close),
            high=None if high is None else D(close + high),
            low=None if low is None else D(close - low),
            volume=None if volume is None else D(volume),
        )
        for n, close in enumerate(closes)
    ]


def same(found: Decimal | None, expected: Decimal | Fraction) -> bool:
    """Equal to 25 decimals: the expected value is worked out here to fewer digits than
    the 34 that the indicators use."""
    return found is not None and abs(Fraction(found) - Fraction(expected)) < Fraction(
        1, 10**25
    )


def rising(count: int) -> list[Bar]:
    return series([100 + n % 7 + n // 3 for n in range(count)])


def test_sma_is_the_mean_of_the_last_n_closes() -> None:
    found = sma(series([1, 2, 3, 4, 10]), 3)

    assert same(found.value, Fraction(17, 3))
    assert (found.name, found.parameters, found.status) == (
        "sma",
        (("period", 3),),
        "ok",
    )


@pytest.mark.parametrize(
    ("call", "need"),
    [
        (lambda bars: sma(bars, 5), 5),
        (lambda bars: ema(bars, 5), 5),
        (lambda bars: macd(bars, 3, 5, 3)[0], 7),
        (lambda bars: macd(bars, 3, 5, 3)[1], 7),
        (lambda bars: macd(bars, 3, 5, 3)[2], 7),
        (lambda bars: rsi(bars, 5), 6),
        (lambda bars: atr(bars, 5), 6),
        (lambda bars: volume_ratio(bars, 5), 6),
    ],
)
def test_exactly_the_need_is_ok_and_one_bar_short_says_what_was_needed(
    call: object, need: int
) -> None:
    # US4-AS1
    assert callable(call)
    ok = call(rising(need))
    short = call(rising(need - 1))

    assert ok.status == "ok"
    assert short.status == "unavailable"
    assert short.value is None
    assert short.reason is Unavailable.INSUFFICIENT_HISTORY
    assert (short.needed, short.available) == (need, need - 1)


def test_the_macd_components_are_line_signal_and_histogram() -> None:
    line, signal, histogram = macd(rising(20), 3, 5, 3)

    assert [each.component for each in (line, signal, histogram)] == [
        "line",
        "signal",
        "histogram",
    ]
    assert line.value is not None and signal.value is not None
    assert same(histogram.value, Fraction(line.value) - Fraction(signal.value))
    assert line.parameters == (("fast", 3), ("signal", 3), ("slow", 5))


def test_ema_is_seeded_with_the_mean_of_the_first_n_closes() -> None:
    # 3 closes: the seed alone; a 4th moves it by alpha = 2/(3+1) of the difference
    assert ema(series([2, 4, 6]), 3).value == D(4)
    assert ema(series([2, 4, 6, 10]), 3).value == D(4) + D(1) / D(2) * D(6)


def test_rsi_is_100_when_there_is_no_loss() -> None:
    found = rsi(series([1, 2, 3, 4, 5, 6, 7]), 5)

    assert found.value == D(100)


def test_rsi_of_no_gain_is_0() -> None:
    assert rsi(series([7, 6, 5, 4, 3, 2, 1]), 5).value == D(0)


def test_rsi_of_closes_that_never_change_is_unavailable() -> None:
    # US4-AS7
    found = rsi(series([5] * 20), 14)

    assert (found.status, found.reason, found.value) == (
        "unavailable",
        Unavailable.NO_PRICE_CHANGE,
        None,
    )


def test_a_missing_high_or_low_in_the_atr_window_is_unavailable() -> None:
    # US4-AS6
    no_high = atr(series(list(range(1, 21)), high=None), 5)
    no_low = atr(series(list(range(1, 21)), low=None), 5)

    for found in (no_high, no_low):
        assert found.reason is Unavailable.MISSING_HIGH_LOW
        assert found.value is None


def test_atr_uses_the_previous_close_for_a_gap() -> None:
    bars = series(
        [10, 10, 10, 10, 10, 20], high=0, low=0
    )  # true range of the last is 10

    assert atr(bars, 5).value == (D(0) * 4 + D(10)) / D(5)


@pytest.mark.parametrize(
    ("before_close", "high", "low", "expected"),
    [
        # inside the previous close: high - low = 4 beats |12 - 10| = 2 and |8 - 10| = 2
        ("10", "12", "8", "4"),
        # a gap up: |30 - 10| = 20 beats high - low = 2 and |28 - 10| = 18
        ("10", "30", "28", "20"),
        # a gap down from 22: |10 - 22| = 12 beats |12 - 22| = 10 and high - low = 2
        ("22", "12", "10", "12"),
    ],
)
def test_the_true_range_is_the_largest_of_its_three_distances(
    before_close: str, high: str, low: str, expected: str
) -> None:
    found = true_range(
        bar(0, before_close),
        bar(1, "11", high=high, low=low),  # the close is no input
    )

    assert found == D(expected)


def test_the_52_week_range_needs_a_bar_on_or_before_364_days_back() -> None:
    # US4-AS2: 20 bars a week apart reach back 133 days only
    short = range_52w(series(list(range(1, 21)), step=7))

    assert [each.component for each in short] == ["from_high", "from_low"]
    for each in short:
        assert each.reason is Unavailable.INSUFFICIENT_HISTORY
        assert each.value is None


def test_the_52_week_range_includes_the_bar_exactly_364_days_back() -> None:
    bars = series([10, 12, 11], step=182)  # day 0, 182 and 364

    high, low = range_52w(bars)

    assert (high.component, low.component) == ("from_high", "from_low")
    assert same(high.value, (Fraction(11, 13) - 1) * 100)  # highest high is 12 + 1
    assert same(low.value, (Fraction(11, 9) - 1) * 100)  # lowest low is 10 - 1


def test_the_52_week_range_ignores_bars_older_than_364_days() -> None:
    bars = series([1000, 12, 11], step=183)  # the first is 366 days back

    high, low = range_52w(bars)

    assert same(high.value, (Fraction(11, 13) - 1) * 100)
    assert same(low.value, 10)  # the lowest low inside is 10, not 999


def test_a_missing_high_in_the_52_week_window_is_unavailable() -> None:
    found = range_52w(series([10, 12, 11], step=182, high=None))

    assert {each.reason for each in found} == {Unavailable.MISSING_HIGH_LOW}


def test_the_volume_ratio_is_the_last_volume_over_the_mean_before() -> None:
    bars = series([1] * 6)
    bars = [
        Bar(each.as_of, each.close, each.high, each.low, D(volume))
        for each, volume in zip(bars, [10, 20, 30, 40, 50, 60], strict=True)
    ]

    assert volume_ratio(bars, 5).value == D(60) / D(30)


def test_a_missing_volume_makes_the_volume_ratio_unavailable() -> None:
    # US4-AS5
    bars = series([1] * 6)
    bars[2] = Bar(bars[2].as_of, bars[2].close, bars[2].high, bars[2].low, None)

    found = volume_ratio(bars, 5)

    assert (found.reason, found.value) == (Unavailable.MISSING_VOLUME, None)


def test_a_zero_average_volume_makes_the_volume_ratio_unavailable() -> None:
    found = volume_ratio(series([1] * 6, volume=0), 5)

    assert found.reason is Unavailable.NO_VOLUME


def test_a_zero_volume_today_is_a_ratio_of_zero() -> None:
    bars = series([1] * 6)
    bars[-1] = Bar(bars[-1].as_of, bars[-1].close, bars[-1].high, bars[-1].low, D(0))

    assert volume_ratio(bars, 5).value == D(0)


def test_relative_strength_is_in_percent() -> None:
    # US3-AS4: +10% against +5% is (1.10 / 1.05 - 1) x 100
    own = series([100, 100, 110])
    benchmark = series([200, 200, 210])

    found = relative_strength(own, benchmark, 2)

    assert same(found.value, (Fraction(11, 10) / Fraction(21, 20) - 1) * 100)


def test_relative_strength_without_a_benchmark_is_unavailable() -> None:
    # US4-AS3
    found = relative_strength(series([1, 2, 3]), None, 2)

    assert (found.reason, found.value) == (Unavailable.NO_BENCHMARK, None)


def test_a_short_benchmark_history_is_named() -> None:
    found = relative_strength(series([1, 2, 3, 4]), series([1, 2]), 3)

    assert found.reason is Unavailable.BENCHMARK_HISTORY
    assert (found.needed, found.available) == (4, 2)


def test_a_short_own_history_is_insufficient() -> None:
    found = relative_strength(series([1, 2]), series([1, 2, 3, 4]), 3)

    assert found.reason is Unavailable.INSUFFICIENT_HISTORY
    assert (found.needed, found.available) == (4, 2)


def test_relative_strength_uses_the_benchmark_bar_on_or_before_the_as_of_date() -> None:
    own = series([100, 100, 110], start=day(0))
    benchmark = series([200, 200, 210, 999], start=day(0))  # a later bar is ignored

    found = relative_strength(own, benchmark, 2)

    assert same(found.value, (Fraction(11, 10) / Fraction(21, 20) - 1) * 100)


def test_a_benchmark_older_than_the_previous_bar_is_not_used() -> None:
    # the benchmark stopped three sessions ago
    own = series([100, 100, 110, 111, 112, 113])
    benchmark = series([200, 200, 210])

    found = relative_strength(own, benchmark, 2)

    assert found.reason is Unavailable.BENCHMARK_HISTORY


# `compute_indicators`: every configured indicator for one instrument (T017)

from agentic_investment_research.domain.market.technicals import (  # noqa: E402
    compute_indicators,
    result_keys,
)

SPECS = (
    IndicatorSpec("sma", (("period", 3),)),
    IndicatorSpec("macd", (("fast", 3), ("slow", 5), ("signal", 3))),
    IndicatorSpec("rsi", (("period", 5),)),
    IndicatorSpec("range_52w"),
    IndicatorSpec("relative_strength", (("lookback_days", 5),)),
)


def test_every_spec_gives_one_result_for_each_component_in_order() -> None:
    found = compute_indicators(SPECS, rising(60), rising(60))

    assert [(each.name, each.component) for each in found] == [
        ("sma", ""),
        ("macd", "line"),
        ("macd", "signal"),
        ("macd", "histogram"),
        ("rsi", ""),
        ("range_52w", "from_high"),
        ("range_52w", "from_low"),
        ("relative_strength", ""),
    ]
    assert result_keys(SPECS) == [(each.name, each.component) for each in found]


def test_no_bars_makes_every_indicator_unavailable_for_no_history() -> None:
    # US4-AS8
    found = compute_indicators(SPECS, [], None)

    assert {each.reason for each in found} == {Unavailable.NO_HISTORY}
    assert all(each.value is None for each in found)


def test_pending_splits_make_every_indicator_unavailable_for_it() -> None:
    found = compute_indicators(SPECS, rising(60), rising(60), splits_pending=True)

    assert {each.reason for each in found} == {Unavailable.SPLITS_PENDING}


def test_the_benchmark_has_no_relative_strength_of_its_own() -> None:
    # US4-AS4
    found = compute_indicators(SPECS, rising(60), rising(60), own_benchmark=True)

    assert found[-1].reason is Unavailable.OWN_BENCHMARK
    assert found[0].status == "ok"


def test_without_a_benchmark_only_relative_strength_is_unavailable() -> None:
    found = compute_indicators(SPECS, rising(60), None)

    assert found[-1].reason is Unavailable.NO_BENCHMARK
    assert all(
        each.status == "ok"
        for each in found[:-1]
        if each.component != "from_high" and each.component != "from_low"
    )


# The boundary of every need (US4-AS1, SC-004; T018)


def varied(count: int) -> list[Bar]:
    """Bars whose closes move up and down, so that no indicator sees a flat series."""
    return series([100 + (n * 7) % 11 + n // 5 for n in range(count)])


def second_configuration() -> tuple[IndicatorSpec, ...]:
    return (
        IndicatorSpec("sma", (("period", 2),)),
        IndicatorSpec("ema", (("period", 7),)),
        IndicatorSpec("macd", (("fast", 4), ("slow", 9), ("signal", 5))),
        IndicatorSpec("rsi", (("period", 3),)),
        IndicatorSpec("atr", (("period", 6),)),
        IndicatorSpec("volume_ratio", (("period", 4),)),
        IndicatorSpec("relative_strength", (("lookback_days", 8),)),
    )


def default_configuration() -> tuple[IndicatorSpec, ...]:
    import yaml

    root = Path(__file__).parents[2]
    found = yaml.safe_load((root / "config/technicals.yaml").read_text("utf-8"))[
        "indicators"
    ]
    return (
        *(IndicatorSpec("sma", (("period", n),)) for n in found["sma"]),
        *(IndicatorSpec("ema", (("period", n),)) for n in found["ema"]),
        IndicatorSpec("macd", tuple(found["macd"].items())),
        IndicatorSpec("rsi", tuple(found["rsi"].items())),
        IndicatorSpec("atr", tuple(found["atr"].items())),
        IndicatorSpec("volume_ratio", tuple(found["volume_ratio"].items())),
        IndicatorSpec("relative_strength", tuple(found["relative_strength"].items())),
    )


@pytest.mark.parametrize(
    "spec",
    [*default_configuration(), *second_configuration()],
    ids=lambda spec: f"{spec.name}-{'-'.join(str(v) for _, v in spec.parameters)}",
)
def test_one_bar_short_is_insufficient_and_exactly_the_need_is_ok(
    spec: IndicatorSpec,
) -> None:
    need = needs(spec)
    assert need is not None

    short = compute_indicators([spec], varied(need - 1), varied(need - 1))
    exact = compute_indicators([spec], varied(need), varied(need))

    for each in short:
        assert each.status == "unavailable"
        assert each.value is None
        assert each.reason in (
            Unavailable.INSUFFICIENT_HISTORY,
            Unavailable.BENCHMARK_HISTORY,
        )
        assert (each.needed, each.available) == (need, need - 1)
    for each in exact:
        assert each.status == "ok", (each.name, each.reason)
        assert each.value is not None


def test_the_52_week_range_has_no_count_need() -> None:
    assert needs(IndicatorSpec("range_52w")) is None
