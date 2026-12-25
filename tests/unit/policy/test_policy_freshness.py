"""Dependency-specific freshness propagation in policy and simulation."""

from dataclasses import replace
from decimal import Decimal

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import PriceUsed, RateUsed
from agentic_investment_research.domain.policy.investment_policy import (
    HoldingEvidence,
    evaluate_policy,
    simulate_purchase,
    stale_sources,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import ON, reference_input


def _result(evaluation: object, rule: str, identity: Identity | None = None) -> object:
    return next(
        each
        for each in evaluation.results
        if each.rule == rule and each.instrument == identity
    )


def test_stale_price_propagates_to_caps_but_not_other_holding_review() -> None:
    inputs, identities = reference_input()
    valuation = inputs.valuation
    holdings = tuple(
        replace(
            holding,
            price=replace(holding.price, freshness=Freshness.STALE),
            stale=True,
        )
        if holding.instrument == identities["D"]
        else holding
        for holding in valuation.holdings
    )
    stale_inputs = replace(inputs, valuation=replace(valuation, holdings=holdings))

    result = evaluate_policy(stale_inputs)

    cap_results = [each for each in result.results if each.rule != "review_drop"]
    assert cap_results and all(each.stale for each in cap_results)
    stale_price = next(
        each.price for each in holdings if each.instrument == identities["D"]
    )
    evidence = HoldingEvidence(identities["D"], stale_price, None)
    assert all(evidence in each.provenance for each in cap_results)
    assert _result(result, "review_drop", identities["D"]).stale
    assert not _result(result, "review_drop", identities["S"]).stale


def test_new_candidate_stale_price_marks_review_not_amount_based_cap() -> None:
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000016"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.STALE),
    )

    assert not _result(simulation.after, "single_stock_cap", candidate).stale
    assert _result(simulation.after, "review_drop", candidate).stale


def test_stale_non_opportunity_denominator_marks_simulated_opportunity_cap() -> None:
    inputs, identities = reference_input()
    candidate = Identity(isin=make_isin("DK000000017"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "opportunity"
    valuation = inputs.valuation
    holdings = tuple(
        replace(
            each,
            price=replace(each.price, freshness=Freshness.STALE),
            stale=True,
        )
        if each.instrument == identities["D"]
        else each
        for each in valuation.holdings
    )
    stale_inputs = replace(inputs, valuation=replace(valuation, holdings=holdings))

    simulation = simulate_purchase(
        stale_inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH),
    )

    before = _result(simulation.before, "opportunity_sleeve_cap")
    after = _result(simulation.after, "opportunity_sleeve_cap")
    assert before.stale
    assert after.stale
    assert [each.instruments for each in stale_sources(after.provenance)] == [
        (identities["D"],)
    ]


def test_new_candidate_unused_stale_fx_does_not_stale_its_review() -> None:
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("US000000008"), mic="XNAS", currency="USD")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"
    stale_rate = RateUsed("USD", ON, "recorded", True, Decimal(7), Freshness.STALE)

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(Decimal(50), "USD", ON, "recorded", Freshness.FRESH),
        candidate_rate=stale_rate,
    )

    assert not _result(simulation.after, "single_stock_cap", candidate).stale
    assert not _result(simulation.after, "review_drop", candidate).stale


def test_missing_candidate_price_keeps_amount_based_cap_and_review_unavailable() -> (
    None
):
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000018"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
    )

    cap = _result(simulation.after, "single_stock_cap", candidate)
    review = _result(simulation.after, "review_drop", candidate)
    assert cap.value is not None
    assert cap.status == "ok"
    assert review.value is None
    assert review.reason == "price_missing"


def test_historical_high_age_alone_does_not_make_review_stale() -> None:
    inputs, identities = reference_input()

    result = evaluate_policy(inputs)

    review = _result(result, "review_drop", identities["O1"])
    assert review.stale is False
    assert review.review_basis is not None
    assert review.review_basis.basis_date is not None
    assert review.review_basis.basis_date < ON
