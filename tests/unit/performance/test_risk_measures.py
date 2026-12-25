"""The risk of one holding: the window, volatility, maximum drawdown and beta (spec 035,
US1-AS1, AS2 and AS4 to AS7; REQ-003, REQ-005, REQ-006, REQ-008). Made-up series; every
expected value is worked out by hand."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest

from agentic_investment_research.domain.performance.risk import (
    RiskGap,
    RiskInput,
    RiskReason,
    RiskSeries,
    Window,
    correlation,
    daily_returns,
    holding_risk,
    max_drawdown,
    volatility,
)
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, C

FIRST = date(2026, 1, 5)
# +10%, -10%, +10%, -10%
SWING = ("100", "110", "99", "108.9", "98.01")
# +20%, -20%, +20%, -20%: exactly twice the benchmark's returns
DOUBLE = ("100", "120", "96", "115.2", "92.16")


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
    instrument: Identity,
    values: Sequence[str],
    *,
    window: int = 252,
    min_history: int = 4,
    benchmarks: dict[str, RiskSeries] | None = None,
) -> RiskInput:
    return RiskInput(
        on=days(len(values))[-1] if values else FIRST,
        window=window,
        min_history=min_history,
        series={instrument: series(instrument, values)},
        weights={instrument: Decimal(1)},
        benchmarks=benchmarks or {},
    )


def shown(figure: Decimal | RiskGap) -> str:
    """A figure to two decimals, or its reason."""
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return str(round_percent(figure))


def test_volatility_and_maximum_drawdown_of_the_reference_swing() -> None:
    # US1-AS1: 183.30% and 10.90%
    found = holding_risk(data(A, SWING), A)

    assert shown(found.volatility) == "183.30"
    assert shown(found.max_drawdown) == "10.90"


def test_the_measures_are_the_ones_of_the_daily_returns() -> None:
    own = daily_returns(series(A, SWING).values)

    assert shown(volatility(own)) == "183.30"
    assert shown(max_drawdown(own)) == "10.90"


def test_three_returns_below_the_minimum_leave_every_measure_unavailable() -> None:
    # US1-AS4
    found = holding_risk(data(A, SWING[:4], min_history=4), A)

    assert shown(found.volatility) == "insufficient_history"
    assert shown(found.max_drawdown) == "insufficient_history"
    assert shown(found.beta.beta) == "insufficient_history"
    assert shown(found.to_rest) == "insufficient_history"
    assert shown(holding_risk(data(A, SWING, min_history=4), A).volatility) == "183.30"


def test_a_series_with_a_gap_leaves_every_measure_unavailable() -> None:
    broken = RiskSeries(
        A,
        {day: Decimal(value) for day, value in zip(days(5), SWING, strict=True)},
        gap=RiskGap(RiskReason.HISTORY_INCOMPLETE, on=days(5)[2]),
    )
    found = holding_risk(
        RiskInput(
            on=days(5)[-1],
            window=252,
            min_history=4,
            series={A: broken},
            weights={A: Decimal(1)},
            benchmarks={},
        ),
        A,
    )

    assert found.window is None
    assert shown(found.volatility) == "history_incomplete"
    assert shown(found.max_drawdown) == "history_incomplete"
    assert shown(found.beta.beta) == "history_incomplete"
    assert shown(found.to_rest) == "history_incomplete"


def test_a_short_history_is_used_and_says_how_many_returns_and_which_dates() -> None:
    # US1-AS5: 100 returns, min_history 60, window 252
    values = tuple(str(100 + n) for n in range(101))
    found = holding_risk(data(A, values, window=252, min_history=60), A)

    assert found.window == Window(100, 252, days(101)[0], days(101)[-1], None)
    assert isinstance(found.volatility, Decimal)
    assert isinstance(found.max_drawdown, Decimal)


def test_only_the_newest_returns_of_the_window_count() -> None:
    # US1-AS6: 300 returns, the newest 252
    values = tuple(str(100 + n) for n in range(301))
    found = holding_risk(data(A, values), A)

    assert found.window == Window(252, 252, days(301)[48], days(301)[300], None)


def test_a_holding_twice_the_benchmark_has_beta_two_and_correlation_one() -> None:
    # US1-AS2
    found = holding_risk(
        data(A, DOUBLE, benchmarks={"XCSE": series(C, SWING)}),
        A,
    )

    assert found.beta.exchange == "XCSE"
    assert shown(found.beta.beta) == "2.00"
    assert (
        shown(
            correlation(
                daily_returns(series(A, DOUBLE).values),
                daily_returns(series(C, SWING).values),
            )
        )
        == "1.00"
    )


def test_beta_uses_the_dates_both_series_have() -> None:
    # The benchmark has no value on the third date: that date is part of the next
    # return, so the three returns 0→1, 1→3 and 3→4 are the ones compared
    benchmark = RiskSeries(
        C,
        {
            day: Decimal(value)
            for day, value in zip(
                (days(5)[0], days(5)[1], days(5)[3], days(5)[4]),
                ("100", "110", "108.9", "98.01"),
                strict=True,
            )
        },
    )
    found = holding_risk(
        data(A, SWING, min_history=3, benchmarks={"XCSE": benchmark}), A
    )

    assert found.beta.window == Window(3, 252, days(5)[0], days(5)[4], None)
    assert shown(found.beta.beta) == "1.00"


def test_without_a_benchmark_the_beta_says_so_and_the_rest_is_shown() -> None:
    # US1-AS7
    found = holding_risk(data(A, SWING), A)

    assert found.beta.exchange == "XCSE"
    assert shown(found.beta.beta) == "no_benchmark"
    assert shown(found.volatility) == "183.30"
    assert shown(found.max_drawdown) == "10.90"


def test_too_few_aligned_returns_leave_the_beta_unavailable() -> None:
    benchmark = RiskSeries(C, {days(5)[0]: Decimal("100"), days(5)[1]: Decimal("110")})

    found = holding_risk(
        data(A, SWING, min_history=4, benchmarks={"XCSE": benchmark}), A
    )

    assert shown(found.beta.beta) == "benchmark_history"


def test_a_benchmark_that_never_changes_leaves_the_beta_unavailable() -> None:
    flat = series(C, ("100", "100", "100", "100", "100"))

    found = holding_risk(data(A, SWING, benchmarks={"XCSE": flat}), A)

    assert shown(found.beta.beta) == "no_variation"


def test_a_holding_without_an_exchange_has_no_benchmark() -> None:
    past = Identity(isin=A.isin, mic=None, currency="DKK")

    found = holding_risk(data(past, SWING), past)

    assert found.beta.exchange is None
    assert shown(found.beta.beta) == "no_benchmark"


@pytest.mark.parametrize(
    ("values", "used"), [((), 0), (("100",), 0), (("100", "110"), 1)]
)
def test_a_series_without_enough_returns_has_no_measure(
    values: Sequence[str], used: int
) -> None:
    found = holding_risk(data(A, values), A)

    assert shown(found.volatility) == "insufficient_history"
    assert shown(found.max_drawdown) == "insufficient_history"
    assert found.window is not None and found.window.returns_used == used


def test_a_benchmark_without_any_close_is_benchmark_history() -> None:
    empty = RiskSeries(C, {}, gap=RiskGap(RiskReason.INSUFFICIENT_HISTORY))

    found = holding_risk(data(A, SWING, benchmarks={"XCSE": empty}), A)

    assert shown(found.beta.beta) == "benchmark_history"
