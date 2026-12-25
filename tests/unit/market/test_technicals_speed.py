"""Every default indicator for 100 instruments of 260 sessions is fast (spec 013, SC-011).

Skipped unless asked for: `uv run pytest -m slow tests/unit/market/test_technicals_speed.py`.
"""

import random
from datetime import date, timedelta
from decimal import Decimal
from time import perf_counter

import pytest

from agentic_investment_research.domain.market.technicals import (
    Bar,
    IndicatorSpec,
    compute_indicators,
)

pytestmark = pytest.mark.slow

INSTRUMENTS = 100
SESSIONS = 260
SECONDS = 5  # the budget of SC-011
DEFAULTS = (
    *(IndicatorSpec("sma", (("period", n),)) for n in (20, 50, 200)),
    *(IndicatorSpec("ema", (("period", n),)) for n in (12, 26)),
    IndicatorSpec("macd", (("fast", 12), ("slow", 26), ("signal", 9))),
    IndicatorSpec("rsi", (("period", 14),)),
    IndicatorSpec("atr", (("period", 14),)),
    IndicatorSpec("range_52w"),
    IndicatorSpec("volume_ratio", (("period", 20),)),
    IndicatorSpec("relative_strength", (("lookback_days", 63),)),
)


def bars(seed: int) -> list[Bar]:
    random.seed(seed)
    close = Decimal(100)
    found = []
    for n in range(SESSIONS):
        close = max(Decimal(1), close + Decimal(random.randint(-300, 300)) / 100)
        found.append(
            Bar(
                date(2025, 12, 12) + timedelta(days=n * 7 // 5),
                close,
                close + 1,
                close - Decimal("0.5"),
                Decimal(random.randint(1000, 9000)),
            )
        )
    return found


def test_every_default_indicator_for_100_instruments_takes_under_5_seconds() -> None:
    benchmark = bars(0)
    windows = [bars(seed) for seed in range(1, INSTRUMENTS + 1)]

    started = perf_counter()
    for window in windows:
        results = compute_indicators(DEFAULTS, window, benchmark)
    elapsed = perf_counter() - started

    assert len(results) == 14
    assert elapsed < SECONDS
