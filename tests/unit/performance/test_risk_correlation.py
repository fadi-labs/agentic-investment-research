"""Correlations: the matrix and each holding's correlation to the rest of the portfolio
(spec 035, US2-AS1 to AS7; REQ-002, REQ-007). Made-up series; every expected value is
worked out by hand."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from agentic_investment_research.domain.performance.risk import (
    CorrelationCell,
    RiskGap,
    RiskInput,
    RiskReason,
    RiskSeries,
    correlation_matrix,
    holding_risk,
    portfolio_risk,
)
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.ledger_helpers import A, C, D

FIRST = date(2026, 1, 5)
# +10%, -10%, +10%, -10%
SWING = ("100", "110", "99", "108.9", "98.01")
# -10%, +10%, -10%, +10%: the negative of the swing
MIRROR = ("100", "90", "99", "89.1", "98.01")
# A second listing of the ISIN of A
A2 = Identity(isin=A.isin, mic="XNYS", currency="USD")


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
    found: dict[Identity, RiskSeries],
    weights: dict[Identity, Decimal] | None = None,
    *,
    min_history: int = 4,
    window: int = 252,
) -> RiskInput:
    return RiskInput(
        on=days(5)[-1],
        window=window,
        min_history=min_history,
        series=found,
        weights=weights or {each: Decimal(1) for each in found},
        benchmarks={},
    )


def shown(figure: Decimal | RiskGap) -> str:
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return str(round_percent(figure))


def test_opposite_series_correlate_minus_one_and_the_matrix_is_symmetric() -> None:
    # US2-AS1
    found = correlation_matrix(data({A: series(A, SWING), D: series(D, MIRROR)}))

    assert shown(found.cells[(A, D)].figure) == "-1.00"
    assert found.cells[(A, D)] == found.cells[(D, A)]
    assert shown(found.cells[(A, A)].figure) == "1.00"
    assert shown(found.cells[(D, D)].figure) == "1.00"
    assert found.instruments == (A, D)


def test_two_opposite_holdings_at_equal_weight_cancel() -> None:
    # US2-AS2
    found = portfolio_risk(data({A: series(A, SWING), D: series(D, MIRROR)}))

    assert shown(found.volatility) == "0.00"
    assert shown(found.max_drawdown) == "0.00"


def test_a_pair_uses_the_dates_both_have() -> None:
    # US2-AS4: A is open on four dates, D on three of them
    own = series(A, ("100", "110", "99", "108.9"))
    other = RiskSeries(
        D,
        {
            day: Decimal(value)
            for day, value in zip(
                (days(4)[0], days(4)[1], days(4)[3]),
                ("100", "90", "99"),
                strict=True,
            )
        },
    )

    found = correlation_matrix(data({A: own, D: other}, min_history=2))

    cell = found.cells[(A, D)]
    assert cell.returns_used == 2
    assert shown(cell.figure) == "-1.00"


def test_a_series_that_never_changes_has_no_correlation() -> None:
    # US2-AS6
    flat = series(D, ("100",) * 5)

    found = correlation_matrix(data({A: series(A, SWING), D: flat}))

    assert shown(found.cells[(A, D)].figure) == "no_variation"
    assert shown(found.cells[(A, A)].figure) == "1.00"


def test_too_few_aligned_returns_leave_a_pair_unavailable() -> None:
    short = RiskSeries(D, {days(5)[0]: Decimal("100"), days(5)[1]: Decimal("90")})

    found = correlation_matrix(data({A: series(A, SWING), D: short}))

    assert shown(found.cells[(A, D)].figure) == "insufficient_history"


def test_a_short_pair_names_the_holding_that_limits_it() -> None:
    long_series = series(A, tuple(str(100 + n) for n in range(11)))

    found = correlation_matrix(data({A: long_series, D: series(D, SWING)}))

    assert found.cells[(A, D)].limited_by == D
    assert found.cells[(A, D)].returns_used == 4
    # A window that is filled names nobody
    filled = correlation_matrix(
        data({A: series(A, SWING), D: series(D, MIRROR)}, window=4)
    )
    assert filled.cells[(A, D)].limited_by is None


def test_the_matrix_of_one_holding_is_its_diagonal() -> None:
    found = correlation_matrix(data({A: series(A, SWING)}))

    assert found.instruments == (A,)
    assert shown(found.cells[(A, A)].figure) == "1.00"


def test_a_holding_alone_has_no_rest() -> None:
    # US2-AS5
    found = holding_risk(data({A: series(A, SWING)}), A)

    assert shown(found.to_rest) == "no_other_holdings"


def test_the_rest_is_the_other_holdings_at_rescaled_weights() -> None:
    # US2-AS3: the rest of A is D and C at 1 and 3, so 0.25 r - 0.75 r = -0.5 r
    everything = data(
        {A: series(A, SWING), D: series(D, SWING), C: series(C, MIRROR)},
        {A: Decimal(1), D: Decimal(1), C: Decimal(3)},
    )

    found = holding_risk(everything, A)

    assert shown(found.to_rest) == "-1.00"
    assert found.to_rest_window is not None
    assert found.to_rest_window.returns_used == 4
    assert (found.to_rest_window.first, found.to_rest_window.last) == (
        days(5)[0],
        days(5)[4],
    )


def test_the_other_listing_of_an_isin_is_not_part_of_the_rest() -> None:
    # US2-AS7
    everything = data(
        {A: series(A, SWING), A2: series(A2, SWING), D: series(D, MIRROR)}
    )

    found = holding_risk(everything, A)

    assert shown(found.to_rest) == "-1.00"
    assert shown(holding_risk(everything, A2).to_rest) == "-1.00"


def test_a_rest_without_variation_has_no_correlation() -> None:
    everything = data({A: series(A, SWING), D: series(D, SWING), C: series(C, MIRROR)})

    found = holding_risk(everything, A)

    assert shown(found.to_rest) == "no_variation"


def test_a_short_rest_names_the_holding_that_limits_it() -> None:
    long_series = series(A, tuple(str(100 + n) for n in range(11)))

    found = holding_risk(data({A: long_series, D: series(D, SWING)}), A)

    assert found.to_rest_window is not None
    assert found.to_rest_window.limited_by == D
    assert found.to_rest_window.returns_used == 4


def test_the_rest_uses_the_dates_it_shares_with_the_holding() -> None:
    # The rest has no value on the third date: three returns are compared
    own = series(A, SWING)
    other = RiskSeries(
        D,
        {
            day: Decimal(value)
            for day, value in zip(
                (days(5)[0], days(5)[1], days(5)[3], days(5)[4]),
                ("100", "90", "90.9", "99.99"),
                strict=True,
            )
        },
    )

    found = holding_risk(data({A: own, D: other}, min_history=3), A)

    assert found.to_rest_window is not None
    assert found.to_rest_window.returns_used == 3
    assert shown(found.to_rest) == "-1.00"


def test_a_holding_with_a_gap_has_no_correlation_to_the_rest() -> None:
    everything = data(
        {
            A: RiskSeries(A, {}, gap=RiskGap(RiskReason.SPLITS_PENDING)),
            D: series(D, SWING),
        }
    )

    found = holding_risk(everything, A)

    assert shown(found.to_rest) == "splits_pending"
    assert correlation_matrix(everything).cells[(A, D)] == CorrelationCell(
        RiskGap(RiskReason.SPLITS_PENDING), 0, None
    )


def test_a_listing_without_a_usable_series_has_no_diagonal() -> None:
    days = tuple(date(2026, 1, 5) + timedelta(days=n) for n in range(5))
    found = correlation_matrix(
        RiskInput(
            on=days[-1],
            window=252,
            min_history=4,
            series={A: RiskSeries(A, {}, gap=RiskGap(RiskReason.SPLITS_PENDING))},
            weights={A: Decimal(1)},
            benchmarks={},
        )
    )

    figure = found.cells[(A, A)].figure

    assert isinstance(figure, RiskGap) and figure.reason is RiskReason.SPLITS_PENDING


def test_a_cell_says_which_dates_its_returns_run_between() -> None:
    days = tuple(date(2026, 1, 5) + timedelta(days=n) for n in range(5))
    values = dict(zip(days, map(Decimal, (100, 110, 99, 108, 98)), strict=True))
    found = correlation_matrix(
        RiskInput(
            on=days[-1],
            window=252,
            min_history=4,
            series={A: RiskSeries(A, values), D: RiskSeries(D, values)},
            weights={A: Decimal(1), D: Decimal(1)},
            benchmarks={},
        )
    )

    cell = found.cells[(A, D)]

    assert (cell.returns_used, cell.first, cell.last) == (4, days[0], days[-1])
