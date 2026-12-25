"""The valuation over generated portfolios (spec 016, US6, NFR-031, SC-002, SC-006).

Every portfolio is made up: 1 to 30 holdings in 1 to 3 accounts and 1 to 4 currencies,
with quantities, prices and rates of up to 6 decimals, missing prices and rates, and
duplicates on one date. Each property runs at least 200 examples. Expected values are
the invariants of the spec, never what the code returns.
"""

from dataclasses import replace
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.performance.conversion import RateBook
from agentic_investment_research.domain.performance.valuation import (
    Exposure,
    HoldingValue,
    Missing,
    Valuation,
    display_weights,
    group_exposures,
    value_portfolio,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.ledger import EXACT
from tests.support.valuation_helpers import (
    BASE,
    TOLERANCE,
    Scenario,
    V,
    decimals,
    fx,
    quotient,
    scenarios,
)

EXAMPLES = 200  # not a setting: the least that SC-002 and SC-006 ask for
RUN = settings(max_examples=EXAMPLES, deadline=None)


def total(values: list[Decimal]) -> Decimal:
    found = Decimal(0)
    for value in values:
        found = EXACT.add(found, value)
    return found


def weights_of(found: Valuation) -> list[Decimal]:
    return [h.weight for h in found.holdings if isinstance(h.weight, Decimal)]


@RUN
@given(scenarios())
def test_isin_grouping_conserves_weights_and_is_order_independent(
    scenario: Scenario,
) -> None:
    inputs = scenario.build()
    if len(inputs.holdings) < 2:
        return
    first, second = inputs.holdings[:2]
    mic = second.instrument.mic
    if mic == first.instrument.mic:
        mic = "XNAS" if mic != "XNAS" else "XCSE"
    joined_identity = replace(second.instrument, isin=first.instrument.isin, mic=mic)
    joined = replace(second, instrument=joined_identity)
    changed = replace(
        inputs, holdings=(*inputs.holdings[:1], joined, *inputs.holdings[2:])
    )

    found = value_portfolio(changed)
    reversed_found = value_portfolio(
        replace(changed, holdings=tuple(reversed(changed.holdings)))
    )
    groups = group_exposures(found.holdings)
    valued_weights = [
        group.weight for group in groups if isinstance(group.weight, Decimal)
    ]
    assert total(valued_weights) == total(weights_of(found))
    assert groups == group_exposures(reversed_found.holdings)
    assert found.concentration == reversed_found.concentration
    concentration = found.concentration
    if not isinstance(concentration, Missing):
        covered_groups = sum(isinstance(group.weight, Decimal) for group in groups)
        assert Decimal(1) <= concentration.effective_holdings <= covered_groups


@RUN
@given(scenarios())
def test_us2_as4_the_weights_sum_to_one_and_the_displayed_weights_to_exactly_100(
    scenario: Scenario,
) -> None:
    found = value_portfolio(scenario.build())

    weights = weights_of(found)
    if not weights:
        return  # nothing is valued: there are no weights
    assert abs(total(weights) - 1) <= TOLERANCE
    shown = display_weights(
        [
            (h.instrument, h.weight)
            for h in found.holdings
            if isinstance(h.weight, Decimal)
        ],
        key=lambda i: (i.isin, i.mic or "", i.currency),
    )
    assert total(list(shown.values())) == Decimal("100.00")
    for identity, percent in shown.items():
        exact = next(h.weight for h in found.holdings if h.instrument == identity)
        # No displayed weight is more than one hundredth away from its own
        assert abs(percent - EXACT.multiply(exact, 100)) < Decimal("0.0100000001")  # type: ignore[arg-type]


@RUN
@given(
    st.sampled_from(["USD", "EUR", "SEK", "DKK"]),
    st.sampled_from(["USD", "EUR", "SEK", "DKK"]),
    decimals("0.000001", "1000000000000", 6),
    decimals("0.01", "100", 6),
    decimals("0.01", "100", 6),
    decimals("0.01", "100", 6),
    st.lists(st.booleans(), min_size=3, max_size=3),
)
def test_us6_as2_a_round_trip_returns_the_amount_within_the_tolerance(
    start: str,
    end: str,
    value: Decimal,
    usd: Decimal,
    eur: Decimal,
    sek: Decimal,
    inverted: list[bool],
) -> None:
    rows = [
        fx(BASE if flip else code, code if flip else BASE, V, str(rate))
        for code, rate, flip in zip(
            ("USD", "EUR", "SEK"), (usd, eur, sek), inverted, strict=True
        )
    ]
    book = RateBook.from_rates(BASE, {"USD", "EUR", "SEK"}, "frankfurter", rows)
    original = Amount(value, start)

    there = book.convert(original, end, V)
    assert isinstance(there, Amount)
    back = book.convert(there, start, V)

    assert isinstance(back, Amount) and back.currency == start
    assert abs(back.value - original.value) <= abs(original.value) * TOLERANCE


def complete(found: Valuation) -> list[HoldingValue]:
    return [
        h
        for h in found.holdings
        if isinstance(h.price_effect, Amount) and isinstance(h.unrealised, Amount)
    ]


@RUN
@given(scenarios())
def test_us6_as5_the_effects_and_the_sums_are_exact(scenario: Scenario) -> None:
    found = value_portfolio(scenario.build())

    for h in complete(found):
        assert isinstance(h.price_effect, Amount)
        assert isinstance(h.currency_effect, Amount)
        assert isinstance(h.unrealised, Amount)
        assert isinstance(h.value_base, Amount) and isinstance(h.cost_base, Amount)
        # The two effects sum to the unrealised return exactly, which is value - cost
        assert (
            EXACT.add(h.price_effect.value, h.currency_effect.value)
            == h.unrealised.value
        )
        assert h.unrealised.value == EXACT.subtract(
            h.value_base.value, h.cost_base.value
        )
    valued = [
        h.value_base.value for h in found.holdings if isinstance(h.value_base, Amount)
    ]
    if valued:
        assert isinstance(found.portfolio.value, Amount)
        assert found.portfolio.value.value == total(valued)
    else:
        # Review finding 2 (REQ-006): nothing valued is unavailable, never 0
        assert isinstance(found.portfolio.value, Missing)


@RUN
@given(scenarios())
def test_us6_as5_the_currency_effect_follows_its_formula_within_the_tolerance(
    scenario: Scenario,
) -> None:
    found = value_portfolio(scenario.build())

    for h in complete(found):
        assert isinstance(h.currency_effect, Amount)
        assert isinstance(h.value_trading, Amount) and isinstance(h.value_base, Amount)
        assert isinstance(h.cost_trading, Amount) and isinstance(h.cost_base, Amount)
        if h.value_trading.currency == BASE:
            assert h.currency_effect.value == 0
            continue
        rate = quotient(h.value_base.value, h.value_trading.value)  # the rate used
        purchase = quotient(h.cost_base.value, h.cost_trading.value)
        formula = EXACT.multiply(h.value_trading.value, EXACT.subtract(rate, purchase))
        gap = abs(EXACT.subtract(h.currency_effect.value, formula))
        assert gap <= EXACT.multiply(abs(h.cost_trading.value), TOLERANCE)


def exposures(found: Valuation) -> tuple[Exposure, ...]:
    assert not isinstance(found.exposure, Missing)
    return found.exposure


@RUN
@given(scenarios())
def test_us6_as6_exposure_and_concentration_stay_within_their_bounds(
    scenario: Scenario,
) -> None:
    found = value_portfolio(scenario.build())

    weights = weights_of(found)
    if not weights:
        assert isinstance(found.exposure, Missing)
        assert isinstance(found.concentration, Missing)
        return
    for each in exposures(found):
        assert total([g.weight for g in each.groups]) == total(weights)
        assert sum(g.holdings for g in each.groups) == len(weights)
    concentration = found.concentration
    assert not isinstance(concentration, Missing)
    n = len(weights)
    top = concentration.top_n_weight
    effective = concentration.effective_holdings
    assert isinstance(top, Decimal) and isinstance(effective, Decimal)
    covered = min(scenario.top_n, n)
    assert concentration.covered == covered
    assert quotient(covered, n) <= top <= 1
    assert 1 <= effective <= n


@RUN
@given(scenarios(), st.integers(0, 10_000), st.integers(0, 10_000))
def test_us6_as7_shuffled_inputs_and_two_runs_give_the_same_valuation(
    scenario: Scenario, first: int, second: int
) -> None:
    plain = value_portfolio(scenario.build())

    assert value_portfolio(scenario.build()) == plain
    assert value_portfolio(scenario.build(first)) == plain
    assert value_portfolio(scenario.build(second)) == plain


@RUN
@given(scenarios(), st.integers(1, 10))
def test_the_top_n_setting_changes_only_the_concentration(
    scenario: Scenario, top_n: int
) -> None:
    built = scenario.build()

    base = value_portfolio(built)
    other = value_portfolio(replace(built, top_n=top_n))

    assert (
        replace(
            other,
            concentration=base.concentration,
            concentration_n=base.concentration_n,
        )
        == base
    )
