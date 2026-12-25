"""Generated simulation invariants over 200 synthetic portfolios."""

from dataclasses import replace
from decimal import Decimal, localcontext

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import PriceUsed
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    value_portfolio,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluationInput,
    simulate_purchase,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import CONTEXT, PositionState
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import ON, policy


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


@settings(max_examples=200, deadline=None)
@given(scenario=portfolios())
def test_generated_alternate_listing_topups_recompute_isin_group_weight(
    scenario: tuple[PolicyEvaluationInput, tuple[int, ...], int],
) -> None:
    inputs, values, amount = scenario
    held = inputs.valuation.holdings[0]
    identity = held.instrument
    candidate = Identity(isin=identity.isin, mic="XNAS", currency="USD")
    assert isinstance(held.value_base, Amount)
    assert isinstance(inputs.valuation.portfolio.value, Amount)
    before_total = inputs.valuation.portfolio.value.value + held.value_base.value
    added_listing = replace(
        held,
        instrument=candidate,
        weight=CONTEXT.divide(held.value_base.value, before_total),
    )
    holdings = tuple(
        replace(
            each,
            weight=CONTEXT.divide(each.value_base.value, before_total),
        )
        if isinstance(each.value_base, Amount)
        else each
        for each in inputs.valuation.holdings
    )
    valuation = replace(
        inputs.valuation,
        holdings=(*holdings, added_listing),
        portfolio=replace(
            inputs.valuation.portfolio,
            value=Amount(before_total, "DKK"),
        ),
    )
    state = inputs.positions[0]
    changed = replace(
        inputs,
        valuation=valuation,
        positions=(*inputs.positions, replace(state, instrument=candidate)),
        reference_fields={
            **inputs.reference_fields,
            candidate: ReferenceFields(type="stock"),
        },
        sleeves={**inputs.sleeves, candidate: "core_stock"},
    )
    simulation_amount = Decimal(amount)

    simulation = simulate_purchase(
        changed,
        candidate,
        Amount(simulation_amount, "DKK"),
        candidate_price=PriceUsed(Decimal(50), "USD", ON, "recorded", Freshness.FRESH),
    )

    group = next(
        group
        for group in simulation.after.cap_groups
        if group.key.isin == identity.isin
    )
    assert simulation.kind == "top_up"
    assert len(group.listings) == 2
    assert group.governing_result.value == CONTEXT.divide(
        held.value_base.value * 2 + simulation_amount,
        before_total + simulation_amount,
    )
    assert tuple(listing[0] for listing in group.listings) == tuple(
        sorted(
            (identity, candidate), key=lambda each: (each.isin, each.mic, each.currency)
        )
    )
