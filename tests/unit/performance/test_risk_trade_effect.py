"""Risk and concentration before and after a trade (spec 035, US4-AS1 to AS7; REQ-012;
research R6). Made-up series; every expected value is worked out by hand."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from agentic_investment_research.domain.performance.risk import (
    RiskGap,
    RiskInput,
    RiskReason,
    RiskSeries,
    trade_effect,
)
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import CONTEXT
from tests.support.ledger_helpers import A, B, C, D
from tests.support.market_data_harness import make_isin

FIRST = date(2026, 1, 5)
# +1%, -1%, +1%, -1%: volatility 18.33%
ONE_PERCENT = ("100", "101", "99.99", "100.9899", "99.980001")
# +2%, -2%, +2%, -2%: twice the one percent swing
TWO_PERCENT = ("100", "102", "99.96", "101.9592", "99.920016")
# +10%, -10%, +10%, -10%
SWING = ("100", "110", "99", "108.9", "98.01")
# +10%, +10%, -10%, -10%: uncorrelated with the swing
OTHER = ("100", "110", "121", "108.9", "98.01")
A2 = Identity(isin=A.isin, mic="XNYS", currency="USD")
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
    found: dict[Identity, RiskSeries],
    weights: dict[Identity, Decimal | None],
    *,
    min_history: int = 4,
    window: int = 252,
) -> RiskInput:
    return RiskInput(
        on=days(5)[-1],
        window=window,
        min_history=min_history,
        series=found,
        weights=weights,
        benchmarks={},
    )


def shown(figure: Decimal | RiskGap) -> str:
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return str(round_percent(figure))


def shown_weight(figure: Decimal | RiskGap) -> str:
    """A weight as the terminal shows it: a percentage with two decimals."""
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return f"{round_percent(figure * 100)}%"


def test_a_correlated_purchase_raises_the_portfolio_volatility() -> None:
    # US4-AS1: 18.33% to 27.50%
    before = data({B: series(B, ONE_PERCENT)}, {B: Decimal(1000)})
    after = data(
        {B: series(B, ONE_PERCENT), C: series(C, TWO_PERCENT)},
        {B: Decimal(1000), C: Decimal(1000)},
    )

    found = trade_effect(before, after, C, 5)

    assert found.instrument == C
    assert shown(found.before.volatility) == "18.33"
    assert shown(found.after.volatility) == "27.50"
    assert found.window is not None and found.window.returns_used == 4


def test_a_full_sale_leaves_three_of_four_holdings() -> None:
    # US4-AS2: top-5 weight stays 100.00%, effective holdings 4.00 to 3.00
    held = {each: series(each, SWING) for each in (A, B, C, D)}
    before = data(held, {each: Decimal(250) for each in held})
    after = data(
        {each: held[each] for each in (A, B, C)},
        {each: Decimal(250) for each in (A, B, C)},
    )

    found = trade_effect(before, after, D, 5)

    assert shown_weight(found.before.top_n_weight) == "100.00%"
    assert shown_weight(found.after.top_n_weight) == "100.00%"
    assert shown(found.before.effective_holdings) == "4.00"
    assert shown(found.after.effective_holdings) == "3.00"


def test_half_a_sale_gives_3_77_effective_holdings() -> None:
    # US4-AS3
    held = {each: series(each, SWING) for each in (A, B, C, D)}
    before = data(held, {each: Decimal(250) for each in held})
    after = data(held, {**{each: Decimal(250) for each in (A, B, C)}, D: Decimal(125)})

    found = trade_effect(before, after, D, 5)

    assert shown(found.after.effective_holdings) == "3.77"


def test_the_correlation_is_against_the_whole_portfolio_of_each_side() -> None:
    # US4-AS4: before against B and D as held, after a full sale against D alone
    held = {B: series(B, SWING), D: series(D, OTHER)}
    before = data(held, {B: Decimal(1), D: Decimal(1)})
    after = data({D: held[D]}, {D: Decimal(1)})

    found = trade_effect(before, after, B, 5)

    # B against 0.5 x (B + D) is 0.71; B against D alone is 0.00
    assert shown(found.before.to_portfolio) == "0.71"
    assert shown(found.after.to_portfolio) == "0.00"


def test_a_candidate_with_too_few_returns_leaves_the_after_figures_unavailable() -> (
    None
):
    # US4-AS5
    before = data({B: series(B, ONE_PERCENT)}, {B: Decimal(1000)})
    after = data(
        {B: series(B, ONE_PERCENT), C: series(C, TWO_PERCENT[:3])},
        {B: Decimal(1000), C: Decimal(1000)},
    )

    found = trade_effect(before, after, C, 5)

    assert shown(found.before.volatility) == "18.33"
    assert shown(found.after.volatility) == "insufficient_history"
    assert shown(found.before.to_portfolio) == "insufficient_history"
    assert shown(found.after.to_portfolio) == "insufficient_history"
    # The concentration is given all the same
    assert shown(found.after.effective_holdings) == "2.00"


def test_a_second_listing_of_a_held_isin_counts_once() -> None:
    # US4-AS6: 1,000 of A and 1,000 of its other listing are one holding of 2,000
    held = {A: series(A, SWING), D: series(D, OTHER)}
    before = data(held, {A: Decimal(1000), D: Decimal(1000)})
    after = data(
        {**held, A2: series(A2, SWING)},
        {A: Decimal(1000), D: Decimal(1000), A2: Decimal(1000)},
    )

    found = trade_effect(before, after, A2, 5)

    assert shown(found.before.effective_holdings) == "2.00"
    assert found.after.effective_holdings == CONTEXT.divide(
        Decimal(9_000_000), Decimal(5_000_000)
    )


def test_a_holding_without_a_usable_series_is_left_out_of_both_sides() -> None:
    # US4-AS7
    broken = RiskSeries(X, {}, gap=RiskGap(RiskReason.SPLITS_PENDING))
    before = data(
        {B: series(B, SWING), D: series(D, OTHER), X: broken},
        {B: Decimal(250), D: Decimal(250), X: Decimal(500)},
    )
    after = data(
        {B: series(B, SWING), D: series(D, OTHER), X: broken},
        {B: Decimal(250), D: Decimal(250), X: Decimal(500)},
    )

    found = trade_effect(before, after, B, 5)

    assert isinstance(found.before.volatility, Decimal)
    assert isinstance(found.after.volatility, Decimal)
    assert isinstance(found.before.to_portfolio, Decimal)
    assert isinstance(found.after.to_portfolio, Decimal)
    assert found.before.weight_left_out == Decimal("0.5")
    assert found.after.weight_left_out == Decimal("0.5")


def test_both_sides_use_one_set_of_dates() -> None:
    # The candidate is not held before: the window is the same for both figures
    before = data({B: series(B, ONE_PERCENT)}, {B: Decimal(1000)})
    after = data(
        {B: series(B, ONE_PERCENT), C: series(C, TWO_PERCENT)},
        {B: Decimal(1000), C: Decimal(1000)},
    )

    found = trade_effect(before, after, C, 5)

    assert found.window is not None
    assert found.window.first == days(5)[0]
    assert found.window.last == days(5)[4]


def test_a_sale_that_leaves_one_holding_has_no_rest() -> None:
    # The last holding has nothing to be compared with after the trade
    before = data(
        {B: series(B, SWING), D: series(D, OTHER)}, {B: Decimal(1), D: Decimal(1)}
    )
    after = data({D: series(D, OTHER)}, {D: Decimal(1)})

    found = trade_effect(before, after, B, 5)

    assert shown(found.after.volatility) == "183.30"
    assert shown(found.after.to_portfolio) == "0.00"


def test_an_empty_portfolio_after_the_trade_has_no_figures() -> None:
    before = data({B: series(B, SWING)}, {B: Decimal(1)})
    after = data({}, {})

    found = trade_effect(before, after, B, 5)

    assert shown(found.before.volatility) == "183.30"
    assert shown(found.after.volatility) == "no_covered_holdings"
    assert shown(found.after.top_n_weight) == "no_portfolio_value"


def test_a_traded_listing_without_a_value_never_looks_unchanged() -> None:
    held = {B: series(B, SWING), D: series(D, OTHER)}
    before = data(held, {B: None, D: Decimal(1)})

    found = trade_effect(before, before, B, 5)

    assert shown(found.before.volatility) != "no_portfolio_value"
    for figure in (
        found.before.to_portfolio,
        found.after.to_portfolio,
        found.after.volatility,
        found.after.top_n_weight,
        found.after.effective_holdings,
    ):
        assert shown(figure) == "no_portfolio_value"


def test_each_side_carries_the_incomplete_and_stale_marks() -> None:
    held = {B: replace(series(B, SWING), stale=True)}
    before = replace(data(held, {B: Decimal(1)}), incomplete=True, omitted_count=2)
    after = data(held, {B: Decimal(1)})

    found = trade_effect(before, after, B, 5)

    assert (found.before.incomplete, found.before.omitted_count) == (True, 2)
    assert (found.after.incomplete, found.after.omitted_count) == (False, 0)
    assert found.before.stale and found.after.stale


def test_an_uncovered_candidate_still_shows_the_dates_of_the_before_figure() -> None:
    before = data({B: series(B, ONE_PERCENT)}, {B: Decimal(1000)})
    after = data(
        {B: series(B, ONE_PERCENT), C: series(C, TWO_PERCENT[:3])},
        {B: Decimal(1000), C: Decimal(1000)},
    )

    window = trade_effect(before, after, C, 5).window

    assert window is not None
    assert (window.returns_used, window.first, window.last) == (
        4,
        days(5)[0],
        days(5)[-1],
    )
