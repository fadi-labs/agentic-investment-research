"""Properties of `domain/market/technicals.py` on generated series (spec 013, US5-AS4).

Every price and volume is made up.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.technicals import (
    Bar,
    SplitEvent,
    split_adjust,
)

START = date(2026, 1, 5)
# Ratio parts whose quotients end in a few digits, so that nothing is rounded
PARTS = st.sampled_from([1, 2, 4, 5, 8, 10])


def as_points(bars: tuple[Bar, ...], *, volume_adjusted: bool) -> list[PricePoint]:
    return [
        PricePoint(
            instrument_id=1,
            as_of=each.as_of,
            close=each.close,
            volume=None if each.volume is None else int(each.volume),
            currency="DKK",
            adjusted=False,
            source="eodhd",
            retrieved_at=datetime(2026, 12, 11, tzinfo=UTC),
            published_at=datetime(2026, 12, 10, tzinfo=UTC),
            high=each.high,
            low=each.low,
            volume_adjusted=volume_adjusted,
        )
        for each in bars
    ]


@st.composite
def series(draw: st.DrawFn) -> list[PricePoint]:
    count = draw(st.integers(2, 12))
    points = []
    for n in range(count):
        cents = draw(st.integers(1_000, 90_000))
        spread = draw(st.integers(0, 500))
        points.append(
            PricePoint(
                instrument_id=1,
                as_of=START + timedelta(days=n),
                close=Decimal(cents) / 100,
                volume=draw(st.none() | st.integers(0, 10_000).map(lambda v: v * 40)),
                currency="DKK",
                adjusted=False,
                source="eodhd",
                retrieved_at=datetime(2026, 12, 11, tzinfo=UTC),
                published_at=datetime(2026, 12, 10, tzinfo=UTC),
                high=Decimal(cents + spread) / 100,
                low=Decimal(cents - spread) / 100,
            )
        )
    return points


@given(series(), st.integers(0, 13), PARTS, PARTS, st.booleans())
def test_adjusting_by_a_split_and_then_by_its_inverse_gives_the_input_back(
    points: list[PricePoint], ex_offset: int, new: int, old: int, adjusted: bool
) -> None:
    ex_date = START + timedelta(days=ex_offset)
    split = SplitEvent(ex_date, Decimal(new), Decimal(old))
    inverse = SplitEvent(ex_date, Decimal(old), Decimal(new))

    once = split_adjust(points, [split], volume_adjusted=adjusted)
    back = split_adjust(
        as_points(once, volume_adjusted=adjusted), [inverse], volume_adjusted=adjusted
    )

    assert back == split_adjust(points, [], volume_adjusted=adjusted)


# Bounds that hold on any series (US5-AS4)

from hypothesis import settings as hypothesis_settings  # noqa: E402

from agentic_investment_research.domain.market.technicals import (  # noqa: E402
    atr,
    range_52w,
    rsi,
    sma,
)

CLOSES = st.integers(min_value=1, max_value=10_000)


@st.composite
def windows(draw: st.DrawFn) -> list[Bar]:
    """Bars a day apart, 400 days at most, each with a high and low around its close."""
    closes = draw(st.lists(CLOSES, min_size=2, max_size=400))
    spreads = draw(
        st.lists(
            st.tuples(st.integers(0, 50), st.integers(0, 50)),
            min_size=len(closes),
            max_size=len(closes),
        )
    )
    return [
        Bar(
            as_of=START + timedelta(days=n),
            close=Decimal(close),
            high=Decimal(close + up),
            low=Decimal(max(close - down, 1)),
            volume=Decimal(100),
        )
        for n, (close, (up, down)) in enumerate(zip(closes, spreads, strict=True))
    ]


@hypothesis_settings(max_examples=60, deadline=None)
@given(windows(), st.integers(1, 30))
def test_the_sma_lies_between_the_lowest_and_highest_close_it_averages(
    bars: list[Bar], period: int
) -> None:
    found = sma(bars, period)

    if found.value is None:
        assert len(bars) < period
        return
    used = [each.close for each in bars[-period:]]
    assert min(used) <= found.value <= max(used)


@hypothesis_settings(max_examples=60, deadline=None)
@given(windows(), st.integers(1, 30))
def test_rsi_stays_between_0_and_100(bars: list[Bar], period: int) -> None:
    found = rsi(bars, period)

    if found.value is not None:
        assert Decimal(0) <= found.value <= Decimal(100)


@hypothesis_settings(max_examples=60, deadline=None)
@given(windows(), st.integers(1, 30))
def test_atr_is_never_negative(bars: list[Bar], period: int) -> None:
    found = atr(bars, period)

    if found.value is not None:
        assert found.value >= 0


@hypothesis_settings(max_examples=60, deadline=None)
@given(windows())
def test_the_close_is_never_above_the_52_week_high_or_below_the_low(
    bars: list[Bar],
) -> None:
    high, low = range_52w(bars)

    if high.value is not None and low.value is not None:
        assert high.value <= 0
        assert low.value >= 0
