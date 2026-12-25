"""`fetch_order` over generated targets (US4-AS4, REQ-017).

The order is total and does not depend on the order of the input. Holdings come before
benchmarks, and benchmarks before the watchlist. Every instrument is made up.
"""

import random
from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.market.market_data import (
    Group,
    Target,
    fetch_order,
)

_DAY = date(2026, 12, 1)


@st.composite
def target_lists(draw: st.DrawFn) -> list[Target]:
    ids = draw(st.lists(st.integers(1, 40), unique=True, max_size=25))
    return [
        Target(
            instrument_id=instrument_id,
            isin="DK0000000001",
            group=draw(st.sampled_from(list(Group))),
            market="XCSE",
            currency="DKK",
            source="eodhd",
            current_as_of=draw(
                st.none() | st.integers(0, 9).map(lambda n: _DAY + timedelta(days=n))
            ),
        )
        for instrument_id in ids
    ]


@given(target_lists(), st.randoms(use_true_random=False))
def test_the_order_is_total_and_stable(
    targets: list[Target], rng: random.Random
) -> None:
    shuffled = targets[:]
    rng.shuffle(shuffled)

    ordered = fetch_order(targets)

    assert ordered == fetch_order(shuffled)
    assert sorted(t.instrument_id for t in ordered) == sorted(
        t.instrument_id for t in targets
    )
    assert fetch_order(ordered) == ordered


@given(target_lists())
def test_holdings_come_before_benchmarks_and_benchmarks_before_the_watchlist(
    targets: list[Target],
) -> None:
    groups = [t.group for t in fetch_order(targets)]

    assert groups == sorted(groups)


@given(target_lists())
def test_within_a_group_a_missing_value_comes_first_then_the_oldest(
    targets: list[Target],
) -> None:
    for group in Group:
        values = [t.current_as_of for t in fetch_order(targets) if t.group is group]
        missing = [v for v in values if v is None]
        dated = [v for v in values if v is not None]

        assert values == missing + sorted(dated)
