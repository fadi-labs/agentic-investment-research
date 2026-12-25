"""Hand-calculated purchase simulations for synthetic reference portfolio R."""

from dataclasses import replace
from decimal import Decimal

import pytest

from agentic_investment_research.application.policy.policy import (
    StoredCandidateEvidence,
)
from agentic_investment_research.application.policy.policy import (
    simulate_purchase as simulate_purchase_application,
)
from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import PriceUsed, RateUsed
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    value_portfolio,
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
from agentic_investment_research.domain.portfolio.ledger import CONTEXT, PositionState
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import (
    ON,
    reference_input,
)


def _named(
    evaluation: object, identities: dict[str, Identity], name: str, rule: str
) -> object:
    return next(
        result
        for result in evaluation.results
        if result.instrument == identities[name] and result.rule == rule
    )


def test_new_stock_purchase_returns_complete_before_after_evaluations() -> None:
    inputs, identities = reference_input()
    candidate = Identity(isin=make_isin("DK000000011"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal("8000"), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH),
    )

    assert simulation.kind == "new_position"
    assert simulation.before == evaluate_policy(inputs)
    assert simulation.after.results
    assert simulation.after.on == ON
    new_cap = next(
        result
        for result in simulation.after.results
        if result.instrument == candidate and result.rule == "single_stock_cap"
    )
    assert new_cap.value == CONTEXT.divide(Decimal(8000), Decimal(108000))
    assert new_cap.status == "warn"
    assert _named(simulation.after, identities, "N", "narrow_etf_cap").status == "ok"


def test_top_up_is_allowed_above_cap_by_default_but_breaches_all_positions() -> None:
    inputs, identities = reference_input()
    candidate = identities["S"]
    state = next(state for state in inputs.positions if state.instrument == candidate)
    references = dict(inputs.reference_fields)
    sleeves = dict(inputs.sleeves)
    price = PriceUsed(Decimal(80), "DKK", ON, "recorded", Freshness.FRESH)

    default = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(800), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=price,
    )
    all_positions = simulate_purchase(
        replace_policy(inputs, "all_positions"),
        candidate,
        Amount(Decimal(800), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=price,
    )

    assert state.quantity == Decimal(100)
    assert default.kind == "top_up"
    top_up = next(
        result
        for result in default.after.results
        if result.instrument == candidate and result.rule == "single_stock_cap"
    )
    assert top_up.value == CONTEXT.divide(Decimal("8800"), Decimal("100800"))
    assert top_up.status == "over_limit_existing"
    assert "allowed" in (top_up.note or "")
    assert (
        next(
            result
            for result in all_positions.after.results
            if result.instrument == candidate and result.rule == "single_stock_cap"
        ).status
        == "breach"
    )


def test_candidate_on_another_listing_of_held_isin_is_a_top_up() -> None:
    inputs, identities = reference_input()
    held = identities["S"]
    candidate = Identity(isin=held.isin, mic="XNAS", currency="USD")
    held_state = next(state for state in inputs.positions if state.instrument == held)
    inputs = replace(
        inputs,
        positions=(
            *inputs.positions,
            replace(held_state, instrument=candidate),
        ),
    )

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(100), "DKK"),
        reference_fields={
            **inputs.reference_fields,
            candidate: ReferenceFields(type="stock"),
        },
        sleeves={**inputs.sleeves, candidate: "core_stock"},
        candidate_price=PriceUsed(Decimal(80), "USD", ON, "recorded", Freshness.FRESH),
    )

    assert simulation.kind == "top_up"


def test_second_listing_top_up_recomputes_group_cap_on_after_weight() -> None:
    inputs, identities = reference_input()
    held = identities["S"]
    candidate = Identity(isin=held.isin, mic="XNAS", currency="USD")
    source = next(h for h in inputs.valuation.holdings if h.instrument == held)
    assert isinstance(source.value_base, Amount)
    assert isinstance(inputs.valuation.portfolio.value, Amount)
    denominator = inputs.valuation.portfolio.value.value + source.value_base.value
    new_listing = replace(
        source,
        instrument=candidate,
        weight=CONTEXT.divide(source.value_base.value, denominator),
    )
    holdings = tuple(
        replace(
            holding,
            weight=CONTEXT.divide(holding.value_base.value, denominator),
        )
        if isinstance(holding.value_base, Amount)
        else holding
        for holding in inputs.valuation.holdings
    )
    valuation = replace(
        inputs.valuation,
        holdings=(*holdings, new_listing),
        portfolio=replace(inputs.valuation.portfolio, value=Amount(denominator, "DKK")),
    )
    state = next(state for state in inputs.positions if state.instrument == held)
    inputs = replace(
        inputs,
        valuation=valuation,
        positions=(*inputs.positions, replace(state, instrument=candidate)),
        reference_fields={
            **inputs.reference_fields,
            candidate: ReferenceFields(type="stock"),
        },
        sleeves={**inputs.sleeves, candidate: "core_stock"},
    )
    amount = Decimal(1000)

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(amount, "DKK"),
        candidate_price=PriceUsed(Decimal(80), "USD", ON, "recorded", Freshness.FRESH),
    )

    group = next(
        each for each in simulation.after.cap_groups if each.key.isin == held.isin
    )
    assert simulation.kind == "top_up"
    assert group.governing_result.value == CONTEXT.divide(
        source.value_base.value * 2 + amount, denominator + amount
    )
    values_by_isin: dict[str, Decimal] = {}
    for holding in valuation.holdings:
        if not isinstance(holding.value_base, Amount):
            continue
        values_by_isin[holding.instrument.isin] = (
            values_by_isin.get(holding.instrument.isin, Decimal(0))
            + holding.value_base.value
        )
    square_sum = sum(value**2 for value in values_by_isin.values())
    before_group_value = values_by_isin[held.isin]
    after_group_value = before_group_value + amount
    assert simulation.before_concentration == valuation.concentration
    assert simulation.after_concentration.effective_holdings == CONTEXT.divide(
        (denominator + amount) ** 2,
        square_sum - before_group_value**2 + after_group_value**2,
    )
    all_scope = simulate_purchase(
        replace_policy(inputs, "all_positions"),
        candidate,
        Amount(amount, "DKK"),
        candidate_price=PriceUsed(Decimal(80), "USD", ON, "recorded", Freshness.FRESH),
    )
    all_group = next(
        each for each in all_scope.after.cap_groups if each.key.isin == held.isin
    )
    assert all_group.governing_result.status.value == "breach"


def replace_policy(inputs: object, scope: str) -> object:

    return replace(inputs, policy=replace(inputs.policy, limit_scope=scope))


@pytest.mark.parametrize(
    ("amount", "currency"),
    [(Decimal(0), "DKK"), (Decimal(-1), "DKK"), (Decimal(1), "USD")],
)
def test_invalid_amount_is_refused_before_simulation(
    amount: Decimal, currency: str
) -> None:
    inputs, identities = reference_input()
    with pytest.raises(ValueError, match="amount"):
        simulate_purchase(
            inputs,
            identities["S"],
            Amount(amount, currency),
            reference_fields=inputs.reference_fields,
            sleeves=inputs.sleeves,
        )


def test_foreign_currency_top_up_uses_exact_fx_average_and_drop_formulas() -> None:
    other = Identity(isin=make_isin("DK000000012"), mic="XCSE", currency="DKK")
    foreign = Identity(isin=make_isin("US000000007"), mic="XNAS", currency="USD")
    other_state = PositionState(
        other,
        ON,
        Decimal(1),
        Amount(Decimal(6850), "DKK"),
        Amount(Decimal(6850), "DKK"),
        Amount(Decimal(6850), "DKK"),
    )
    foreign_state = PositionState(
        foreign,
        ON,
        Decimal(10),
        Amount(Decimal(500), "USD"),
        Amount(Decimal(3500), "DKK"),
        Amount(Decimal(500), "USD"),
    )
    rate = RateUsed("USD", ON, "recorded", True, Decimal(7), Freshness.FRESH)
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="synthetic-policy-hash",
            holdings=(
                HoldingInput(
                    other,
                    ReferenceFields(type="stock"),
                    (AccountPosition("synthetic", other_state),),
                    PriceUsed(Decimal(6850), "DKK", ON, "recorded", Freshness.FRESH),
                    None,
                ),
                HoldingInput(
                    foreign,
                    ReferenceFields(type="stock"),
                    (AccountPosition("synthetic", foreign_state),),
                    PriceUsed(Decimal(45), "USD", ON, "recorded", Freshness.FRESH),
                    rate,
                ),
            ),
        )
    )
    inputs = replace_policy(reference_input()[0], "new_positions")

    inputs = replace(
        inputs,
        valuation=valuation,
        positions=(other_state, foreign_state),
        reference_fields={
            other: ReferenceFields(type="stock"),
            foreign: ReferenceFields(type="stock"),
        },
        sleeves={other: "core_stock", foreign: "core_stock"},
        open_lots={},
    )
    original = inputs

    simulation = simulate_purchase(
        inputs,
        foreign,
        Amount(Decimal(700), "DKK"),
        candidate_price=PriceUsed(Decimal(45), "USD", ON, "recorded", Freshness.FRESH),
        candidate_rate=rate,
    )
    result = next(
        each
        for each in simulation.after.results
        if each.instrument == foreign and each.rule == "review_drop"
    )

    assert simulation.kind == "top_up"
    assert result.value == CONTEXT.divide(Decimal(1), Decimal(12))
    assert result.status == "ok"
    assert result.review_basis is not None
    assert result.review_basis.basis_price == CONTEXT.divide(Decimal(540), Decimal(11))
    held = next(
        each
        for each in simulation.after.results
        if each.instrument == foreign and each.rule == "single_stock_cap"
    )
    assert held.value == CONTEXT.divide(Decimal(3850), Decimal(10700))
    assert inputs == original

    stale_rate = replace(rate, freshness=Freshness.STALE)
    stale_holdings = tuple(
        replace(each, rate=stale_rate, stale=True)
        if each.instrument == foreign
        else each
        for each in valuation.holdings
    )
    stale_inputs = replace(
        inputs,
        valuation=replace(valuation, holdings=stale_holdings),
    )
    stale_before = evaluate_policy(stale_inputs)
    assert next(
        each
        for each in stale_before.results
        if each.instrument == foreign and each.rule == "single_stock_cap"
    ).stale
    assert not next(
        each
        for each in stale_before.results
        if each.instrument == foreign and each.rule == "review_drop"
    ).stale
    stale_simulation = simulate_purchase(
        stale_inputs,
        foreign,
        Amount(Decimal(700), "DKK"),
        candidate_price=PriceUsed(Decimal(45), "USD", ON, "recorded", Freshness.FRESH),
        candidate_rate=stale_rate,
    )
    assert next(
        each
        for each in stale_simulation.after.results
        if each.instrument == foreign and each.rule == "review_drop"
    ).stale


def test_top_up_drop_uses_direct_single_quotient_at_working_precision() -> None:
    identity = Identity(isin=make_isin("DK000000021"), mic="XCSE", currency="DKK")
    other = Identity(isin=make_isin("DK000000022"), mic="XCSE", currency="DKK")
    state = PositionState(
        identity,
        ON,
        Decimal(3),
        Amount(Decimal(100), "DKK"),
        Amount(Decimal(100), "DKK"),
        Amount(Decimal(100), "DKK"),
    )
    other_state = PositionState(
        other,
        ON,
        Decimal(1),
        Amount(Decimal(910), "DKK"),
        Amount(Decimal(910), "DKK"),
        Amount(Decimal(910), "DKK"),
    )
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="synthetic-policy-hash",
            holdings=(
                HoldingInput(
                    identity,
                    ReferenceFields(type="stock"),
                    (AccountPosition("synthetic", state),),
                    PriceUsed(Decimal(30), "DKK", ON, "recorded", Freshness.FRESH),
                    None,
                ),
                HoldingInput(
                    other,
                    ReferenceFields(type="stock"),
                    (AccountPosition("synthetic", other_state),),
                    PriceUsed(Decimal(910), "DKK", ON, "recorded", Freshness.FRESH),
                    None,
                ),
            ),
        )
    )
    inputs = replace_policy(reference_input()[0], "new_positions")
    inputs = replace(
        inputs,
        valuation=valuation,
        positions=(state, other_state),
        reference_fields={
            identity: ReferenceFields(type="stock"),
            other: ReferenceFields(type="stock"),
        },
        sleeves={identity: "core_stock", other: "core_stock"},
        open_lots={},
    )

    simulation = simulate_purchase(
        inputs,
        identity,
        Amount(Decimal(7), "DKK"),
        candidate_price=PriceUsed(Decimal(30), "DKK", ON, "recorded", Freshness.FRESH),
    )
    review = next(
        each
        for each in simulation.after.results
        if each.instrument == identity and each.rule == "review_drop"
    )

    assert review.value == CONTEXT.divide(Decimal(10), Decimal(107))
    assert review.review_basis is not None
    assert review.review_basis.basis_price == CONTEXT.divide(Decimal(3210), Decimal(97))


def test_empty_portfolio_can_simulate_new_position_without_dividing_by_zero() -> None:

    inputs, _ = reference_input()
    empty_valuation = value_portfolio(
        ValuationInput(ON, "DKK", 5, "synthetic-policy-hash", ())
    )
    candidate = Identity(isin=make_isin("DK000000013"), mic="XCSE", currency="DKK")
    empty = replace(
        inputs,
        valuation=empty_valuation,
        positions=(),
        reference_fields={candidate: ReferenceFields(type="stock")},
        sleeves={candidate: "core_stock"},
        recent_high_inputs={},
        open_lots={},
    )

    simulation = simulate_purchase(
        empty,
        candidate,
        Amount(Decimal(50), "DKK"),
        candidate_price=PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH),
    )

    assert simulation.kind == "new_position"
    cap = next(
        each for each in simulation.after.results if each.rule == "single_stock_cap"
    )
    assert cap.value == Decimal(1)
    assert cap.status == "warn"
    review = next(
        each for each in simulation.after.results if each.rule == "review_drop"
    )
    assert review.value == Decimal(0)


def test_new_opportunity_candidate_warns_on_aggregate_cap_even_when_own_cap_is_ok() -> (
    None
):
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000014"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "opportunity"

    simulation = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH),
    )
    own = next(
        each
        for each in simulation.after.results
        if each.instrument == candidate and each.rule == "single_stock_cap"
    )
    aggregate = next(
        each
        for each in simulation.after.results
        if each.rule == "opportunity_sleeve_cap"
    )

    assert own.value == CONTEXT.divide(Decimal(1000), Decimal(101000))
    assert own.status == "ok"
    assert aggregate.value == CONTEXT.divide(Decimal(19000), Decimal(101000))
    assert aggregate.status == "warn"


def test_opportunity_top_up_preserves_recent_high_and_scope_specific_cap() -> None:
    inputs, identities = reference_input()
    candidate = identities["O1"]
    price = PriceUsed(Decimal(80), "DKK", ON, "recorded", Freshness.FRESH)
    default = simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        candidate_price=price,
    )
    all_positions = simulate_purchase(
        replace_policy(inputs, "all_positions"),
        candidate,
        Amount(Decimal(1000), "DKK"),
        candidate_price=price,
    )

    def aggregate(simulation: object) -> object:
        return next(
            each
            for each in simulation.after.results
            if each.rule == "opportunity_sleeve_cap"
        )

    def review(simulation: object) -> object:
        return next(
            each
            for each in simulation.after.results
            if each.instrument == candidate and each.rule == "review_drop"
        )

    assert default.kind == "top_up"
    assert aggregate(default).value == CONTEXT.divide(Decimal(19000), Decimal(101000))
    assert aggregate(default).status == "over_limit_existing"
    assert "allowed" in (aggregate(default).note or "")
    assert aggregate(all_positions).status == "breach"
    assert review(default).value == Decimal("0.2")
    assert review(all_positions).value == Decimal("0.2")
    assert review(default) == review(all_positions)


def test_application_simulation_uses_effective_settings_and_rejects_malformed_input(
    documented: dict[str, object],
) -> None:
    from agentic_investment_research.application.settings.settings_models import (
        Settings,
    )

    settings = Settings.model_validate(documented)
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000015"), mic="XCSE", currency="DKK")
    snapshot = inputs
    reads: list[tuple[Identity, object]] = []

    class Reader:
        def candidate_evidence(
            self, identity: Identity, on: object
        ) -> StoredCandidateEvidence:
            reads.append((identity, on))
            return StoredCandidateEvidence(
                ReferenceFields(type="stock"),
                "core_stock",
                PriceUsed(Decimal(50), "DKK", ON, "recorded", Freshness.FRESH),
                None,
            )

    result = simulate_purchase_application(
        settings,
        inputs,
        candidate,
        Amount(Decimal(1000), "DKK"),
        candidate_reader=Reader(),
    )

    assert result.before == evaluate_policy(inputs)
    assert reads == [(candidate, ON)]
    assert inputs == snapshot
    with pytest.raises(ValueError, match="amount"):
        simulate_purchase_application(
            settings,
            inputs,
            candidate,
            "not-an-amount",  # type: ignore[arg-type]
            candidate_reader=Reader(),
        )
    assert reads == [(candidate, ON)]
