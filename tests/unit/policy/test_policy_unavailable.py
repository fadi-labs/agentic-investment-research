"""Unavailable and incomplete policy evidence cases."""

from dataclasses import replace
from decimal import Decimal

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Coverage,
    Missing,
    PriceUsed,
    ValuationReason,
)
from agentic_investment_research.domain.policy.investment_policy import (
    evaluate_policy,
    simulate_purchase,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import (
    NotAppliedReason,
    Unavailable,
)
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import (
    reference_input,
    result_by_name,
)


def test_missing_price_is_unavailable_without_a_substitute_weight() -> None:
    inputs, identities = reference_input()
    valuation = inputs.valuation
    missing = Missing(ValuationReason.PRICE_MISSING)
    holdings = tuple(
        replace(each, price=missing, value_base=missing, weight=missing)
        if each.instrument == identities["S"]
        else each
        for each in valuation.holdings
    )
    portfolio = replace(
        valuation.portfolio,
        coverage=Coverage(left_out=1),
    )
    changed = replace(
        inputs,
        valuation=replace(valuation, holdings=holdings, portfolio=portfolio),
    )

    result = evaluate_policy(changed)
    cap = result_by_name(result.results, identities)["S"]
    assert cap.value is None
    assert cap.status == "unavailable"
    assert cap.reason == "price_missing"
    assert result.incomplete is True
    assert result.omitted_count == 1
    assert any("price_missing" in item for item in result.to_fix)


def test_missing_type_and_sleeve_leave_independent_rules_visible() -> None:
    inputs, identities = reference_input()
    references = dict(inputs.reference_fields)
    references[identities["S"]] = ReferenceFields()
    sleeves = dict(inputs.sleeves)
    sleeves[identities["S"]] = None
    sleeves[identities["D"]] = None

    result = evaluate_policy(
        replace(inputs, reference_fields=references, sleeves=sleeves)
    )
    by_name = result_by_name(result.results, identities)
    assert by_name["S"].reason == "missing_type"
    assert by_name["B"].status == "ok"
    review = next(
        each
        for each in result.results
        if each.instrument == identities["D"] and each.rule == "review_drop"
    )
    assert review.reason == "no_sleeve"
    assert by_name["opportunity"].reason == "no_sleeve"
    assert "2 valued holding" in (by_name["opportunity"].note or "")


def test_unknown_type_simulation_preserves_unavailable_cap() -> None:
    inputs, identities = reference_input()
    references = dict(inputs.reference_fields)
    references[identities["S"]] = ReferenceFields()

    simulation = simulate_purchase(
        replace(inputs, reference_fields=references),
        identities["S"],
        Amount(Decimal(800), "DKK"),
        candidate_price=PriceUsed(
            Decimal(80), "DKK", inputs.on, "recorded", Freshness.FRESH
        ),
    )
    cap = next(
        each
        for each in simulation.after.results
        if each.instrument == identities["S"] and each.rule == "single_stock_cap"
    )

    assert cap.status == "unavailable"
    assert cap.reason == "missing_type"


def test_missing_portfolio_denominator_still_returns_candidate_results() -> None:
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000031"), mic="XCSE", currency="DKK")
    valuation = replace(
        inputs.valuation,
        portfolio=replace(
            inputs.valuation.portfolio,
            value=Missing(ValuationReason.NO_PORTFOLIO_VALUE),
        ),
    )
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"

    simulation = simulate_purchase(
        replace(inputs, valuation=valuation),
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(
            Decimal(50), "DKK", inputs.on, "recorded", Freshness.FRESH
        ),
    )
    cap = next(
        each
        for each in simulation.after.results
        if each.instrument == candidate and each.rule == "single_stock_cap"
    )
    review = next(
        each
        for each in simulation.after.results
        if each.instrument == candidate and each.rule == "review_drop"
    )

    assert cap.value is None
    assert cap.reason == "portfolio_value_unavailable"
    assert review.value == Decimal(0)
    assert any(
        "portfolio_value_unavailable" in item for item in simulation.after.to_fix
    )


def test_empty_sleeveless_candidate_has_unavailable_dependent_results() -> None:
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000032"), mic="XCSE", currency="DKK")
    from agentic_investment_research.domain.performance.valuation import (
        ValuationInput,
        value_portfolio,
    )

    empty = replace(
        inputs,
        valuation=value_portfolio(ValuationInput(inputs.on, "DKK", 5, "hash", ())),
        positions=(),
        reference_fields={candidate: ReferenceFields(type="stock")},
        sleeves={candidate: None},
        recent_high_inputs={},
        open_lots={},
    )

    simulation = simulate_purchase(
        empty,
        candidate,
        Amount(Decimal(50), "DKK"),
        candidate_price=PriceUsed(
            Decimal(50), "DKK", inputs.on, "recorded", Freshness.FRESH
        ),
    )
    review = next(
        each for each in simulation.after.results if each.rule == "review_drop"
    )
    aggregate = next(
        each
        for each in simulation.after.results
        if each.rule == "opportunity_sleeve_cap"
    )

    assert review.status == "unavailable" and review.reason == "no_sleeve"
    assert aggregate.status == "unavailable" and aggregate.reason == "no_sleeve"
    assert aggregate.value is None


def test_unavailable_average_cost_retains_rebuild_reason() -> None:
    inputs, identities = reference_input()
    states = tuple(
        replace(
            state,
            average_cost_trading=Unavailable(NotAppliedReason.COST_UNKNOWN),
        )
        if state.instrument == identities["D"]
        else state
        for state in inputs.positions
    )

    result = evaluate_policy(replace(inputs, positions=states))
    review = next(
        each
        for each in result.results
        if each.instrument == identities["D"] and each.rule == "review_drop"
    )
    assert review.value is None
    assert review.reason == "cost_unavailable"
    assert "cost_unknown" in repr(review.provenance)


def test_non_positive_purchase_basis_is_invalid_basis() -> None:
    inputs, identities = reference_input()
    states = tuple(
        replace(state, average_cost_trading=Amount(Decimal(0), "DKK"))
        if state.instrument == identities["D"]
        else state
        for state in inputs.positions
    )

    result = evaluate_policy(replace(inputs, positions=states))
    review = next(
        each
        for each in result.results
        if each.instrument == identities["D"] and each.rule == "review_drop"
    )

    assert review.value is None
    assert review.reason == "invalid_basis"
