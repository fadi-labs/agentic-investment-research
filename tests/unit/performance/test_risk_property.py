"""The properties of REQ-015 (spec 035), on made-up generated series."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    risk_series,
)
from agentic_investment_research.application.policy.simulation import (
    simulate_sale_with_effect,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.domain.performance.risk import (
    RiskGap,
    RiskInput,
    RiskResult,
    RiskSeries,
    TradeEffect,
    holding_risk,
    risk_result,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import A, B, D
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, store_list
from tests.unit.policy.test_simulation_use_case import Positions, rows, sources

END = date(2026, 12, 11)  # a Friday
# The nine weekdays up to END
DAYS = tuple(
    day
    for day in (END - timedelta(days=n) for n in range(12, -1, -1))
    if day.weekday() < 5
)
TOLERANCE = Decimal("1e-20")  # not a setting: quotients round at 34 digits

price = st.integers(min_value=1, max_value=100_000).map(lambda n: Decimal(n) / 100)
prices = st.lists(price, min_size=len(DAYS), max_size=len(DAYS))
value = st.integers(min_value=1, max_value=1_000_000).map(Decimal)


def series(identity: Identity, values: list[Decimal]) -> RiskSeries:
    return RiskSeries(identity, dict(zip(DAYS, values, strict=True)))


def data(
    held: dict[Identity, list[Decimal]],
    weights: dict[Identity, Decimal],
    benchmark: list[Decimal],
) -> RiskInput:
    return RiskInput(
        on=END,
        window=8,
        min_history=4,
        series={each: series(each, values) for each, values in held.items()},
        weights=dict(weights),
        benchmarks={"XCSE": series(D, benchmark)},
    )


def figures(result: RiskResult) -> list[Any]:
    found: list[Any] = [
        result.portfolio.volatility,
        result.portfolio.max_drawdown,
        *(each.beta for each in result.portfolio.betas),
    ]
    for each in result.holdings:
        found += [each.volatility, each.max_drawdown, each.beta.beta, each.to_rest]
    found += [result.matrix.cells[key].figure for key in sorted_keys(result)]
    return found


def sorted_keys(result: RiskResult) -> list[tuple[Identity, Identity]]:
    order = result.matrix.instruments
    return [(first, second) for first in order for second in order]


@settings(max_examples=30)
@given(prices, prices, prices, value, value)
def test_correlations_are_symmetric_and_bounded_and_risk_is_not_negative(
    a: list[Decimal],
    b: list[Decimal],
    benchmark: list[Decimal],
    first: Decimal,
    second: Decimal,
) -> None:
    result = risk_result(data({A: a, B: b}, {A: first, B: second}, benchmark))

    for one, other in sorted_keys(result):
        cell = result.matrix.cells[(one, other)].figure
        mirrored = result.matrix.cells[(other, one)].figure
        assert cell == mirrored
        if not isinstance(cell, RiskGap):
            assert -1 <= cell <= 1
    for figure in (
        result.portfolio.volatility,
        result.portfolio.max_drawdown,
        *(each.volatility for each in result.holdings),
        *(each.max_drawdown for each in result.holdings),
    ):
        assert isinstance(figure, RiskGap) or figure >= 0


@settings(max_examples=30)
@given(prices, prices, prices, st.integers(2, 1000))
def test_scaling_a_price_series_changes_no_measure(
    a: list[Decimal], b: list[Decimal], benchmark: list[Decimal], factor: int
) -> None:
    weights = {A: Decimal(3), B: Decimal(1)}
    plain = risk_result(data({A: a, B: b}, weights, benchmark))
    scaled = risk_result(
        data(
            {A: [each * factor for each in a], B: b},
            weights,
            [each * factor for each in benchmark],
        )
    )

    for one, other in zip(figures(plain), figures(scaled), strict=True):
        if isinstance(one, RiskGap):
            assert isinstance(other, RiskGap) and one.reason is other.reason
        else:
            assert abs(one - other) < TOLERANCE


@settings(max_examples=30)
@given(prices, prices, prices)
def test_input_order_changes_nothing(
    a: list[Decimal], b: list[Decimal], benchmark: list[Decimal]
) -> None:
    weights = {A: Decimal(3), B: Decimal(1)}

    forward = risk_result(data({A: a, B: b}, weights, benchmark))
    backward = risk_result(
        data({B: b, A: a}, {B: weights[B], A: weights[A]}, benchmark)
    )

    assert forward == backward


@settings(max_examples=30, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    prices,
    st.integers(min_value=1, max_value=len(DAYS) - 2),
    st.booleans(),
)
def test_a_missing_close_or_rate_never_gives_a_number(
    documented: dict[str, dict[str, Any]],
    closes: list[Decimal],
    at: int,
    rate: bool,
) -> None:
    config = RiskConfig.from_settings(
        settings_with(documented, analytics__min_history_days=4), {}
    )
    usd = Identity(isin=B.isin, mic="XNAS", currency="USD")
    reader = Reader()
    reader.add(usd, "Synthetic")
    for number, (day, close) in enumerate(zip(DAYS, closes, strict=True)):
        if rate or number != at:
            reader.price(usd, day.isoformat(), str(close))
        # Without a rate on the date, and with none near enough to stand in for it
        if not rate or number < at - 4 or number > at:
            reader.rate("USD", day.isoformat(), "7")
    history = FakePriceHistoryStore()
    store_list(history, reader.ids[usd], "eodhd")

    found = risk_series(
        [],
        [usd],
        reader,
        history,
        FakeStore(),
        FakeCalendars(CALENDARS),
        config,
        FrozenClock(NOW),
    )[usd]
    if rate and found.gap is None:
        # The first dates had no rate at all: the series starts after them
        assert DAYS[at] not in found.values
        assert min(found.values) > DAYS[at]
        return
    assert found.gap is not None
    risk = holding_risk(
        RiskInput(
            on=END,
            window=config.window,
            min_history=config.min_history,
            series={usd: found},
            weights={usd: Decimal(1)},
            benchmarks={},
        ),
        usd,
    )
    for figure in (risk.volatility, risk.max_drawdown, risk.beta.beta, risk.to_rest):
        assert isinstance(figure, RiskGap)


@settings(max_examples=10, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.sampled_from([A, D]))
def test_selling_all_of_a_holding_equals_never_holding_it(
    documented: dict[str, dict[str, Any]], sold: Identity
) -> None:
    loaded = LoadedSettings(
        settings=settings_with(documented, analytics__min_history_days=4),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )
    (kept,) = [each for each in (A, D) if each != sold]
    both = simulate_sale_with_effect(loaded, sources(), sold, Decimal(1))
    never = sources()
    never = replace(
        never, positions=Positions(tuple(r for r in rows() if r.instrument == kept))
    )
    alone = simulate_sale_with_effect(loaded, never, kept, Decimal("0.5"))

    assert both.policy.after.results == alone.policy.before.results
    assert both.policy.after_concentration == alone.policy.before_concentration
    assert isinstance(both.effect, TradeEffect)
    assert isinstance(alone.effect, TradeEffect)
    for name in ("volatility", "top_n_weight", "effective_holdings"):
        assert getattr(both.effect.after, name) == getattr(alone.effect.before, name)
