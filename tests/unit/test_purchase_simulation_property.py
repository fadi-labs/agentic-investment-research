"""Generated simulation invariants over 200 synthetic portfolios."""

from dataclasses import replace
from decimal import Decimal, localcontext

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import PriceUsed
from agentic_investment_research.domain.instruments import Identity, ReferenceFields
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluationInput,
    simulate_purchase,
)
from agentic_investment_research.domain.ledger import CONTEXT, PositionState
from agentic_investment_research.domain.market_data import Freshness
from agentic_investment_research.domain.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    value_portfolio,
)
from tests.market_data_harness import make_isin
from tests.unit.test_investment_policy_reference import ON, policy


@st.composite
def portfolios(draw: st.DrawFn) -> tuple[PolicyEvaluationInput, tuple[int, ...], int]:
    values = tuple(
        draw(
            st.lists(
                st.integers(min_value=1, max_value=10_000_000),
                min_size=1,
                max_size=20,
            )
        )
    )
    amount = draw(st.integers(min_value=1, max_value=10_000_000))
    states = []
    holdings = []
    references = {}
    sleeves = {}
    for number, figure in enumerate(values):
        identity = Identity(
            isin=make_isin(f"DK{number:09d}"), mic="XCSE", currency="DKK"
        )
        references[identity] = ReferenceFields(type="stock")
        sleeves[identity] = "core_stock"
        state = PositionState(
            instrument=identity,
            on=ON,
            quantity=Decimal(1),
            cost_trading=Amount(Decimal(figure), "DKK"),
            cost_settlement=Amount(Decimal(figure), "DKK"),
            average_cost_trading=Amount(Decimal(figure), "DKK"),
        )
        states.append(state)
        holdings.append(
            HoldingInput(
                instrument=identity,
                reference=references[identity],
                positions=(AccountPosition("synthetic", state),),
                price=PriceUsed(
                    Decimal(figure), "DKK", ON, "recorded", Freshness.FRESH
                ),
                rate=None,
            )
        )
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="generated-synthetic",
            holdings=tuple(holdings),
        )
    )
    return (
        PolicyEvaluationInput(
            on=ON,
            base_currency="DKK",
            policy=policy(),
            valuation=valuation,
            positions=tuple(states),
            reference_fields=references,
            sleeves=sleeves,
        ),
        values,
        amount,
    )


@settings(max_examples=200, deadline=None)
@given(scenario=portfolios())
def test_generated_portfolios_conserve_value_weights_and_order(
    scenario: tuple[PolicyEvaluationInput, tuple[int, ...], int],
) -> None:
    inputs, values, amount = scenario
    candidate = Identity(isin=make_isin("DK000000999"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"
    expected_total = Decimal(sum(values) + amount)
    price = PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH)

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(amount), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=price,
    )

    cap_results = {
        result.instrument: result.value
        for result in simulation.after.results
        if result.rule.value == "single_stock_cap"
    }
    assert cap_results[candidate] == CONTEXT.divide(Decimal(amount), expected_total)
    for state, value in zip(inputs.positions, values, strict=True):
        assert cap_results[state.instrument] == CONTEXT.divide(
            Decimal(value), expected_total
        )
    with localcontext(CONTEXT):
        assert abs(
            sum(v for v in cap_results.values() if v is not None) - 1
        ) <= Decimal("1e-30")

    reversed_input = replace(
        inputs,
        valuation=replace(
            inputs.valuation,
            holdings=tuple(reversed(inputs.valuation.holdings)),
        ),
        positions=tuple(reversed(inputs.positions)),
    )
    repeated = simulate_purchase(
        reversed_input,
        candidate,
        Amount(Decimal(amount), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=price,
    )
    assert repeated.after.results == simulation.after.results

    all_scope = replace(
        inputs,
        policy=replace(inputs.policy, limit_scope="all_positions"),
    )
    review_before = tuple(
        result
        for result in simulation.after.results
        if result.rule.value == "review_drop"
    )
    review_all = tuple(
        result
        for result in simulate_purchase(
            all_scope,
            candidate,
            Amount(Decimal(amount), "DKK"),
            reference_fields=references,
            sleeves=sleeves,
            candidate_price=price,
        ).after.results
        if result.rule.value == "review_drop"
    )
    assert review_before == review_all
