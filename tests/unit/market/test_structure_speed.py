"""Structure for 100 instruments of 260 sessions is fast (spec 021, SC-008).

Skipped unless asked for: `uv run pytest -m slow tests/unit/market/test_structure_speed.py`.
"""

import random
from datetime import date, timedelta
from decimal import Decimal
from time import perf_counter

import pytest

from agentic_investment_research.domain.market.structure import (
    StructureParameters,
    compute_structure,
    structure_series_key,
)
from agentic_investment_research.domain.market.technicals import Bar

pytestmark = pytest.mark.slow

INSTRUMENTS = 100
SESSIONS = 260
SECONDS = 5  # the budget of SC-008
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


def bars(seed: int) -> tuple[Bar, ...]:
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
            )
        )
    return tuple(found)


def test_structure_for_100_instruments_takes_under_5_seconds() -> None:
    windows = [bars(seed) for seed in range(INSTRUMENTS)]

    started = perf_counter()
    for window in windows:
        found = compute_structure(DEFAULTS, window, splits_pending=False, adjusted=True)
        structure_series_key(window, (), provider="eodhd", adjustment="split")
    taken = perf_counter() - started

    assert found[0].status == "ok"
    assert taken < SECONDS
