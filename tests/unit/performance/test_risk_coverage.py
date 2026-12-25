"""Coverage and the portfolio series (spec 035, US2-AS8 and AS9; REQ-009). Made-up
series; every expected value is worked out by hand."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from agentic_investment_research.domain.performance.risk import (
    LeftOut,
    RiskGap,
    RiskInput,
    RiskReason,
    RiskSeries,
    Window,
    holding_risk,
    portfolio_risk,
)
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, B, D
from tests.support.market_data_harness import make_isin

FIRST = date(2026, 1, 5)
# +10%, -10%, +10%, -10%: volatility 183.30%, maximum drawdown 10.90%
SWING = ("100", "110", "99", "108.9", "98.01")
# +20%, -20%, +20%, -20%: exactly twice the swing
DOUBLE = ("100", "120", "96", "115.2", "92.16")
# +5%, -5%, +5%, -5%: half the swing
HALF = ("100", "105", "99.75", "104.7375", "99.500625")
X = Identity(isin=make_isin("DK000000099"), mic="XCSE", currency="DKK")


def days(count: int) -> tuple[date, ...]:
    return tuple(FIRST + timedelta(days=n) for n in range(count))


def series(instrument: Identity, values: Sequence[str]) -> RiskSeries:
    return RiskSeries(
        instrument,
        {
            day: Decimal(value)
            for day, value in zip(days(len(values)), values, strict=True)
        },
    )


def data(
    series_by_instrument: dict[Identity, RiskSeries],
    weights: dict[Identity, Decimal | None],
    *,
    benchmarks: dict[str, RiskSeries] | None = None,
    window: int = 252,
    min_history: int = 4,
    incomplete: bool = False,
    omitted_count: int = 0,
) -> RiskInput:
    return RiskInput(
        on=days(5)[-1],
        window=window,
        min_history=min_history,
        series=series_by_instrument,
        weights=weights,
        benchmarks=benchmarks or {},
        incomplete=incomplete,
        omitted_count=omitted_count,
    )


def shown(figure: Decimal | RiskGap) -> str:
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return str(round_percent(figure))


def test_the_portfolio_is_the_covered_holdings_at_rescaled_weights() -> None:
    # US2-AS8: A 30%, D 30% and X 40%, where X has no usable series
    found = portfolio_risk(
        data(
            {
                A: series(A, SWING),
                D: series(D, SWING),
                X: RiskSeries(X, {}, gap=RiskGap(RiskReason.SPLITS_PENDING)),
            },
            {A: Decimal(30), D: Decimal(30), X: Decimal(40)},
        )
    )

    # A and D at 50% each move as one: the swing of the reference case
    assert shown(found.volatility) == "183.30"
    assert shown(found.max_drawdown) == "10.90"
    assert found.weight_left_out == Decimal("0.4")
    assert found.left_out == (LeftOut(X, RiskReason.SPLITS_PENDING),)
    assert not found.incomplete and found.omitted_count == 0


def test_the_left_out_holding_has_that_reason_on_its_own_measures() -> None:
    # US2-AS8: X's own measures are unavailable with the reason
    everything = data(
        {
            A: series(A, SWING),
            X: RiskSeries(X, {}, gap=RiskGap(RiskReason.SPLITS_PENDING)),
        },
        {A: Decimal(50), X: Decimal(50)},
    )

    found = holding_risk(everything, X)

    assert shown(found.volatility) == "splits_pending"
    assert shown(found.max_drawdown) == "splits_pending"
    assert shown(found.beta.beta) == "splits_pending"
    assert shown(found.to_rest) == "splits_pending"


def test_a_holding_with_too_few_returns_is_left_out_with_that_reason() -> None:
    found = portfolio_risk(
        data(
            {A: series(A, SWING), X: series(X, SWING[:3])},
            {A: Decimal(60), X: Decimal(40)},
        )
    )

    assert shown(found.volatility) == "183.30"
    assert found.weight_left_out == Decimal("0.4")
    assert found.left_out == (LeftOut(X, RiskReason.INSUFFICIENT_HISTORY),)


def test_without_a_covered_holding_the_portfolio_figures_say_so() -> None:
    # US2-AS9
    found = portfolio_risk(
        data(
            {X: RiskSeries(X, {}, gap=RiskGap(RiskReason.HISTORY_INCOMPLETE))},
            {X: Decimal(100)},
        )
    )

    assert shown(found.volatility) == "no_covered_holdings"
    assert shown(found.max_drawdown) == "no_covered_holdings"
    assert [shown(each.beta) for each in found.betas] == ["no_covered_holdings"]
    assert found.weight_left_out == Decimal(1)
    assert found.left_out == (LeftOut(X, RiskReason.HISTORY_INCOMPLETE),)


def test_rescaled_weights_follow_the_covered_values() -> None:
    # 25 and 75 of the covered total: 0.25 x r + 0.75 x 2r = 1.75 r
    found = portfolio_risk(
        data(
            {A: series(A, SWING), D: series(D, DOUBLE)},
            {A: Decimal(25), D: Decimal(75)},
        )
    )

    assert shown(found.volatility) == "320.78"
    assert found.weight_left_out == Decimal(0)


def test_a_holding_without_a_value_is_left_out_and_keeps_the_valuation_marks() -> None:
    found = portfolio_risk(
        data(
            {A: series(A, SWING), X: series(X, SWING)},
            {A: Decimal(100), X: None},
            incomplete=True,
            omitted_count=1,
        )
    )

    assert shown(found.volatility) == "183.30"
    assert found.left_out == (LeftOut(X, RiskReason.NO_PORTFOLIO_VALUE),)
    assert found.incomplete and found.omitted_count == 1
    assert found.weight_left_out == Decimal(0)


def test_the_portfolio_beta_is_beside_each_benchmark_with_no_blend() -> None:
    # The portfolio moves as the swing: 1.00 against it, 2.00 against half of it
    found = portfolio_risk(
        data(
            {A: series(A, SWING), B: series(B, SWING)},
            {A: Decimal(50), B: Decimal(50)},
            benchmarks={"XCSE": series(D, SWING), "XNAS": series(D, HALF)},
        )
    )

    assert [(each.exchange, shown(each.beta)) for each in found.betas] == [
        ("XCSE", "1.00"),
        ("XNAS", "2.00"),
    ]


def test_an_exchange_without_a_benchmark_and_one_with_too_little_history() -> None:
    short = RiskSeries(D, {days(5)[0]: Decimal("100"), days(5)[1]: Decimal("110")})
    found = portfolio_risk(
        data(
            {A: series(A, SWING), B: series(B, SWING)},
            {A: Decimal(50), B: Decimal(50)},
            benchmarks={"XNAS": short},
        )
    )

    assert [(each.exchange, shown(each.beta)) for each in found.betas] == [
        ("XCSE", "no_benchmark"),
        ("XNAS", "benchmark_history"),
    ]


def test_a_short_window_names_the_holding_that_limits_it() -> None:
    long_series = series(A, tuple(str(100 + n) for n in range(11)))
    short_series = series(D, SWING)
    found = portfolio_risk(
        data(
            {A: long_series, D: short_series},
            {A: Decimal(50), D: Decimal(50)},
            window=252,
        )
    )

    assert found.window == Window(4, 252, days(5)[0], days(5)[4], D)
    assert shown(found.volatility) != "insufficient_history"


def test_the_portfolio_is_stale_when_a_covered_holding_is() -> None:
    stale = RiskSeries(A, series(A, SWING).values, stale=True)

    found = portfolio_risk(data({A: stale}, {A: Decimal(1)}))

    assert found.stale


def test_a_holding_with_a_full_window_limits_nothing() -> None:
    # Each exchange has its own holiday: one return fewer, though neither is short
    days = tuple(date(2026, 1, 5) + timedelta(days=n) for n in range(7))
    held = {
        each: RiskSeries(each, {day: Decimal(100 + n) for n, day in enumerate(found)})
        for each, found in (
            (A, days[:2] + days[3:]),
            (D, days[:4] + days[5:]),
        )
    }

    found = portfolio_risk(
        RiskInput(
            on=days[-1],
            window=5,
            min_history=4,
            series=held,
            weights={A: Decimal(1), D: Decimal(1)},
            benchmarks={},
        )
    )

    assert found.window is not None and found.window.returns_used == 4
    assert found.window.limited_by is None
