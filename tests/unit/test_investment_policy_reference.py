"""Hand-calculated policy checks for synthetic reference portfolio R."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    value_portfolio,
)
from agentic_investment_research.domain.policy.investment_policy import (
    InvestmentPolicy,
    PolicyEvaluationInput,
    PolicyRule,
    PolicyStatus,
    RecentHighInput,
    evaluate_policy,
    simulate_purchase,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    Lot,
    PositionState,
)
from tests.market_data_harness import make_isin

FIXTURE = Path(__file__).parents[1] / "fixtures/synthetic/policy/reference.json"
ON = date(2026, 10, 2)


def fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_reference_fixture_documents_candidates_fx_boundaries_and_history_inputs() -> (
    None
):
    reference = fixture()

    assert set(reference["candidates"]) == {"C", "P"}
    assert reference["candidates"]["C"]["after_weight"].startswith("0.074074")
    assert reference["candidates"]["P"]["after_opportunity_weight"].startswith(
        "0.188118"
    )
    assert reference["foreign_top_up"]["after_drop"] == "1/12"
    assert reference["boundaries"]["expected_cap_status"] == "ok"
    assert reference["history_cases"]["core_stock_recent_high_override"]["drop"] == (
        "0.11"
    )
    assert reference["history_cases"]["post_as_of_split"]["drop"] == "0.2"


def test_reference_fixture_has_hand_calculated_expected_values_for_every_acceptance() -> (
    None
):
    cases = fixture()["acceptance_cases"]
    expected_ids = {
        f"US{story}-AS{scenario}"
        for story, count in ((1, 6), (2, 7), (3, 8), (4, 6), (5, 4), (6, 8))
        for scenario in range(1, count + 1)
    }

    assert {case["id"] for case in cases} == expected_ids
    assert all(case.get("input") and case.get("expected") for case in cases)
    by_id = {case["id"]: case["expected"] for case in cases}
    assert by_id["US2-AS5"]["drop"] == "1/9"
    assert by_id["US3-AS6"]["after_drop"] == "1/12"
    assert by_id["US4-AS6"]["reasons"][-1] == "invalid_basis"
    assert by_id["US6-AS2"]["portfolio"] == "103088.4921"


def policy(
    *, limit_scope: str = "new_positions", broad: str | None = None
) -> InvestmentPolicy:
    return InvestmentPolicy(
        max_single_stock_weight=Decimal("0.07"),
        max_broad_etf_weight=None if broad is None else Decimal(broad),
        max_narrow_etf_weight=Decimal("0.15"),
        opportunity_sleeve_cap=Decimal("0.15"),
        opportunity_sleeve_mode="paper",
        review_drop_threshold=Decimal("0.10"),
        review_drop_basis={
            "core": "purchase_price",
            "core_stock": "purchase_price",
            "opportunity": "recent_high",
        },
        max_data_age_trading_days=1,
        limit_scope=limit_scope,  # type: ignore[arg-type]
        settings_hash="synthetic-policy-hash",
        settings_version=11,
    )


def reference_input(
    *,
    limit_scope: str = "new_positions",
    broad: str | None = None,
    rows_override: list[dict[str, Any]] | None = None,
) -> tuple[PolicyEvaluationInput, dict[str, Identity]]:
    data = fixture()
    identities: dict[str, Identity] = {}
    holdings = []
    positions = []
    references = {}
    sleeves = {}
    open_lots = {}
    high_inputs = {}
    for row in rows_override or data["holdings"]:
        identity = Identity(
            isin=make_isin(row["isin_body"]), mic="XCSE", currency="DKK"
        )
        identities[row["name"]] = identity
        references[identity] = ReferenceFields(
            type=row["type"], etf_kind=row.get("etf_kind")
        )
        sleeves[identity] = row["sleeve"]
        quantity, cost, price = (
            Decimal(row[key]) for key in ("quantity", "average_cost", "price")
        )
        state = PositionState(
            instrument=identity,
            on=ON,
            quantity=quantity,
            cost_trading=Amount(quantity * cost, "DKK"),
            cost_settlement=Amount(quantity * cost, "DKK"),
            average_cost_trading=Amount(quantity * cost, "DKK"),
        )
        positions.append(state)
        open_lots[identity] = (
            Lot(
                instrument=identity,
                source=f"synthetic-{row['name']}",
                trade_date=date(2026, 9, 28),
                quantity=quantity,
                price=Amount(cost, "DKK"),
                fees=Amount(Decimal(0), "DKK"),
                fx_rate=None,
                fx_direction=None,
                amount=Amount(-quantity * cost, "DKK"),
                cost_trading=Amount(quantity * cost, "DKK"),
                cost_settlement=Amount(quantity * cost, "DKK"),
                remaining_quantity=quantity,
                remaining_cost_trading=Amount(quantity * cost, "DKK"),
                remaining_cost_settlement=Amount(quantity * cost, "DKK"),
            ),
        )
        if row["name"] in {"O1", "O2"}:
            sessions = (
                date(2026, 9, 28),
                date(2026, 9, 29),
                date(2026, 9, 30),
                date(2026, 10, 1),
                ON,
            )
            high_inputs[identity] = RecentHighInput(
                source="recorded",
                closes=tuple(
                    (day, Decimal("100") if day != ON else price) for day in sessions
                ),
                sessions=sessions,
            )
        holdings.append(
            HoldingInput(
                instrument=identity,
                reference=references[identity],
                positions=(AccountPosition("synthetic", state),),
                price=PriceUsed(price, "DKK", ON, "recorded", Freshness.FRESH),
                rate=None,
            )
        )
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="synthetic-policy-hash",
            holdings=tuple(holdings),
        )
    )
    return PolicyEvaluationInput(
        on=ON,
        base_currency="DKK",
        policy=policy(limit_scope=limit_scope, broad=broad),
        valuation=valuation,
        positions=tuple(positions),
        reference_fields=references,
        sleeves=sleeves,
        recent_high_inputs=high_inputs,
        open_lots=open_lots,
    ), identities


def result_by_name(
    results: tuple[Any, ...], identities: dict[str, Identity]
) -> dict[str, Any]:
    names = {identity: name for name, identity in identities.items()}
    return {
        "opportunity" if result.instrument is None else names[result.instrument]: result
        for result in results
        if result.rule != "review_drop"
    }


def test_reference_caps_match_hand_calculated_results_under_each_scope() -> None:
    data = fixture()
    for scope in ("new_positions", "all_positions"):
        inputs, identities = reference_input(limit_scope=scope)
        evaluation = evaluate_policy(inputs)
        by_name = result_by_name(evaluation.results, identities)
        assert {name: result.status for name, result in by_name.items()} == data[
            "expected"
        ][scope]
        assert {name: result.value for name, result in by_name.items()} == {
            name: Decimal(value) for name, value in data["expected"]["weights"].items()
        }
        assert by_name["B"].limit is None
        assert by_name["B"].rule == "broad_etf_cap"
        assert by_name["opportunity"].value == Decimal("0.18")
        assert by_name["opportunity"].limit == Decimal("0.15")
        assert all(
            result.severity == "info"
            for name, result in by_name.items()
            if result.status == "over_limit_existing"
        )


def test_broad_etf_cap_is_optional_and_obeys_scope() -> None:
    inputs, identities = reference_input(broad="0.40")
    default = result_by_name(evaluate_policy(inputs).results, identities)["B"]
    assert (default.value, default.limit, default.status) == (
        Decimal("0.48"),
        Decimal("0.40"),
        "over_limit_existing",
    )
    all_scope, identities = reference_input(limit_scope="all_positions", broad="0.40")
    broad = result_by_name(evaluate_policy(all_scope).results, identities)["B"]
    assert broad.status == "breach"


def test_unknown_etf_kind_uses_narrow_cap_and_unknown_type_is_unavailable() -> None:
    inputs, identities = reference_input()
    refs = dict(inputs.reference_fields)
    refs[identities["B"]] = ReferenceFields(type="etf")
    result = evaluate_policy(replace(inputs, reference_fields=refs))
    unknown_etf = result_by_name(result.results, identities)["B"]
    assert unknown_etf.rule == "narrow_etf_cap"
    assert unknown_etf.limit == Decimal("0.15")


def test_unknown_type_has_an_unavailable_position_rule() -> None:
    inputs, identities = reference_input()
    references = dict(inputs.reference_fields)
    references[identities["S"]] = ReferenceFields()

    result = evaluate_policy(replace(inputs, reference_fields=references))
    stock = result_by_name(result.results, identities)["S"]

    assert stock.status == "unavailable"
    assert stock.reason == "missing_type"


def test_isin_cap_group_uses_combined_weight_and_strictest_conflicting_cap() -> None:
    reference = fixture()["multi_listing_caps"]
    inputs, identities = reference_input(broad="0.08")
    held = identities["S"]
    candidate = Identity(isin=held.isin, mic="XNAS", currency="USD")
    source = next(h for h in inputs.valuation.holdings if h.instrument == held)
    candidate_value = source.value_base
    assert isinstance(candidate_value, Amount)
    total = inputs.valuation.portfolio.value
    assert isinstance(total, Amount)
    new_total = total.value + candidate_value.value
    candidate_holding = replace(
        source,
        instrument=candidate,
        value_base=candidate_value,
        weight=CONTEXT.divide(candidate_value.value, new_total),
        reference=ReferenceFields(type="etf", etf_kind="broad"),
    )
    reweighted = tuple(
        replace(
            holding,
            weight=CONTEXT.divide(holding.value_base.value, new_total),
        )
        if isinstance(holding.value_base, Amount)
        else holding
        for holding in inputs.valuation.holdings
    )
    valuation = replace(
        inputs.valuation,
        holdings=(*reweighted, candidate_holding),
        portfolio=replace(inputs.valuation.portfolio, value=Amount(new_total, "DKK")),
    )
    state = next(state for state in inputs.positions if state.instrument == held)
    references = {
        **inputs.reference_fields,
        candidate: ReferenceFields(type="etf", etf_kind="broad"),
    }
    grouped = replace(
        inputs,
        valuation=valuation,
        positions=(*inputs.positions, replace(state, instrument=candidate)),
        reference_fields=references,
        sleeves={**inputs.sleeves, candidate: "core"},
    )

    evaluation = evaluate_policy(grouped)

    cap_group = next(
        group for group in evaluation.cap_groups if group.key.isin == held.isin
    )
    assert cap_group.classification_conflict is True
    assert {item[1] for item in cap_group.listings} == {"stock", "etf"}
    assert [result.rule for result in cap_group.applicable_results] == [
        PolicyRule.SINGLE_STOCK_CAP,
        PolicyRule.BROAD_ETF_CAP,
    ]
    assert (
        cap_group.governing_result.rule.value == reference["expected"]["governing_rule"]
    )
    numerator, denominator = reference["group_weight"].split("/")
    assert cap_group.governing_result.value == CONTEXT.divide(
        Decimal(numerator), Decimal(denominator)
    )
    assert cap_group.governing_result.limit == Decimal(
        reference["expected"]["governing_limit"]
    )
    assert (
        cap_group.governing_result.status.value
        == reference["expected"]["new_positions_status"]
    )
    assert "classification conflict" in (cap_group.governing_result.note or "")
    assert "broad_etf_cap" in (cap_group.governing_result.note or "")
    assert "selected single_stock_cap" in (cap_group.governing_result.note or "")
    all_positions = evaluate_policy(
        replace(grouped, policy=replace(grouped.policy, limit_scope="all_positions"))
    )
    all_group = next(
        group for group in all_positions.cap_groups if group.key.isin == held.isin
    )
    assert (
        all_group.governing_result.status.value
        == reference["expected"]["all_positions_status"]
    )

    unavailable_member = replace(
        candidate_holding,
        value_base=Missing(ValuationReason.FX_RATE_MISSING),
        weight=Missing(ValuationReason.FX_RATE_MISSING),
    )
    incomplete_valuation = replace(
        valuation, holdings=(*reweighted, unavailable_member)
    )
    incomplete = evaluate_policy(replace(grouped, valuation=incomplete_valuation))
    incomplete_group = next(
        group for group in incomplete.cap_groups if group.key.isin == held.isin
    )
    assert incomplete_group.governing_result.value is None
    assert incomplete_group.governing_result.status is PolicyStatus.UNAVAILABLE
    assert incomplete_group.governing_result.reason == "fx_rate_missing"


def test_isin_cap_group_checks_broad_and_narrow_etf_rules_together() -> None:
    inputs, identities = reference_input(broad="0.08")
    held = identities["S"]
    candidates = (
        (Identity(isin=held.isin, mic="XNAS", currency="USD"), "broad"),
        (Identity(isin=held.isin, mic="XLON", currency="EUR"), "narrow"),
    )
    source = next(h for h in inputs.valuation.holdings if h.instrument == held)
    assert isinstance(source.value_base, Amount)
    assert isinstance(inputs.valuation.portfolio.value, Amount)
    denominator = inputs.valuation.portfolio.value.value + 2 * source.value_base.value
    original = tuple(
        replace(
            holding,
            weight=CONTEXT.divide(holding.value_base.value, denominator),
        )
        if isinstance(holding.value_base, Amount)
        else holding
        for holding in inputs.valuation.holdings
    )
    new_holdings = tuple(
        replace(
            source,
            instrument=identity,
            weight=CONTEXT.divide(source.value_base.value, denominator),
            reference=ReferenceFields(type="etf", etf_kind=kind),
        )
        for identity, kind in candidates
    )
    valuation = replace(
        inputs.valuation,
        holdings=(*original, *new_holdings),
        portfolio=replace(
            inputs.valuation.portfolio,
            value=Amount(denominator, "DKK"),
        ),
    )
    state = next(state for state in inputs.positions if state.instrument == held)
    references = dict(inputs.reference_fields)
    sleeves = dict(inputs.sleeves)
    for identity, kind in candidates:
        references[identity] = ReferenceFields(type="etf", etf_kind=kind)
        sleeves[identity] = "core"
    result = evaluate_policy(
        replace(
            inputs,
            valuation=valuation,
            positions=(
                *inputs.positions,
                *(replace(state, instrument=identity) for identity, _ in candidates),
            ),
            reference_fields=references,
            sleeves=sleeves,
        )
    )

    group = next(each for each in result.cap_groups if each.key.isin == held.isin)

    assert {classification[2] for classification in group.listings} == {
        None,
        "broad",
        "narrow",
    }
    assert [each.rule for each in group.applicable_results] == [
        PolicyRule.SINGLE_STOCK_CAP,
        PolicyRule.NARROW_ETF_CAP,
        PolicyRule.BROAD_ETF_CAP,
    ]
    assert group.governing_result.rule is PolicyRule.SINGLE_STOCK_CAP


def test_exact_stock_narrow_and_opportunity_limits_are_ok_under_both_scopes() -> None:
    rows = [
        {
            "name": "Stock",
            "isin_body": "DK000000007",
            "type": "stock",
            "sleeve": "core_stock",
            "quantity": "70",
            "average_cost": "100",
            "price": "100",
        },
        {
            "name": "Narrow",
            "isin_body": "DK000000008",
            "type": "etf",
            "etf_kind": "narrow",
            "sleeve": "core",
            "quantity": "150",
            "average_cost": "100",
            "price": "100",
        },
        {
            "name": "Opp",
            "isin_body": "DK000000009",
            "type": "stock",
            "sleeve": "opportunity",
            "quantity": "150",
            "average_cost": "100",
            "price": "100",
        },
        {
            "name": "Broad",
            "isin_body": "DK000000010",
            "type": "etf",
            "etf_kind": "broad",
            "sleeve": "core",
            "quantity": "630",
            "average_cost": "100",
            "price": "100",
        },
    ]
    for scope in ("new_positions", "all_positions"):
        inputs, identities = reference_input(limit_scope=scope, rows_override=rows)
        results = result_by_name(evaluate_policy(inputs).results, identities)
        assert results["Stock"].value == Decimal("0.07")
        assert results["Stock"].status == "ok"
        assert results["Narrow"].value == Decimal("0.15")
        assert results["Narrow"].status == "ok"
        assert results["opportunity"].value == Decimal("0.15")
        assert results["opportunity"].status == "ok"


def test_missing_sleeve_only_unavailable_rules_that_depend_on_sleeve() -> None:
    inputs, identities = reference_input()
    sleeves = dict(inputs.sleeves)
    sleeves[identities["S"]] = None

    result = evaluate_policy(replace(inputs, sleeves=sleeves))
    stock_cap = result_by_name(result.results, identities)["S"]
    stock_review = next(
        entry
        for entry in result.results
        if entry.instrument == identities["S"] and entry.rule == "review_drop"
    )
    opportunity = result_by_name(result.results, identities)["opportunity"]
    assert stock_cap.status == "over_limit_existing"
    assert stock_review.reason == "no_sleeve"
    assert opportunity.reason == "no_sleeve"


def test_review_drops_use_the_sleeve_basis_and_ignore_limit_scope() -> None:
    default, identities = reference_input()
    all_positions, _ = reference_input(limit_scope="all_positions")

    first = evaluate_policy(default)
    second = evaluate_policy(all_positions)
    by_name = {
        name: next(
            result
            for result in first.results
            if result.instrument == identity and result.rule == "review_drop"
        )
        for name, identity in identities.items()
    }

    assert by_name["D"].value == Decimal("0.2")
    assert by_name["D"].status == "warn"
    assert by_name["D"].review_basis is not None
    assert by_name["D"].review_basis.basis == "purchase_price"
    assert by_name["D"].review_basis.basis_price == Decimal("100")
    assert by_name["O1"].value == Decimal("0.2")
    assert by_name["O1"].status == "warn"
    assert by_name["O1"].review_basis is not None
    assert by_name["O1"].review_basis.basis == "recent_high"
    assert by_name["O1"].review_basis.basis_price == Decimal("100")
    assert by_name["O1"].review_basis.entry_date == date(2026, 9, 28)

    def review_results(results: tuple[Any, ...]) -> tuple[Any, ...]:
        return tuple(result for result in results if result.rule == "review_drop")

    assert review_results(first.results) == review_results(second.results)


def test_recent_high_adjusts_pre_split_closes_and_keeps_high_date() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    history = RecentHighInput(
        source="recorded",
        closes=(
            (date(2026, 9, 28), Decimal("200")),
            (date(2026, 9, 29), Decimal("200")),
            (date(2026, 9, 30), Decimal("200")),
            (date(2026, 10, 1), Decimal("100")),
            (ON, Decimal("80")),
        ),
        sessions=(
            date(2026, 9, 28),
            date(2026, 9, 29),
            date(2026, 9, 30),
            date(2026, 10, 1),
            ON,
        ),
        split_events=(SplitEvent(date(2026, 10, 1), Decimal(2), Decimal(1)),),
        split_list_id=7,
    )
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = history

    found = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    result = next(
        result
        for result in found.results
        if result.instrument == identity and result.rule == "review_drop"
    )

    assert result.review_basis is not None
    assert result.review_basis.basis_price == Decimal("100")
    assert result.review_basis.basis_date == date(2026, 10, 1)
    assert result.review_basis.current_as_of == ON
    assert result.review_basis.split_list_id == 7


def test_split_after_current_as_of_does_not_change_recent_high_drop() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    history = replace(
        inputs.recent_high_inputs[identity],
        split_events=(SplitEvent(date(2026, 10, 5), Decimal(2), Decimal(1)),),
    )
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = history

    result = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    review = next(
        each
        for each in result.results
        if each.instrument == identity and each.rule == "review_drop"
    )

    assert review.value == Decimal("0.2")
    assert review.status == "warn"
    assert review.review_basis is not None
    assert review.review_basis.basis_price == Decimal("100")


def test_core_stock_recent_high_override_uses_high_not_average_cost() -> None:
    inputs, identities = reference_input()
    identity = identities["D"]
    policy_with_override = replace(
        inputs.policy,
        review_drop_basis={
            **inputs.policy.review_drop_basis,
            "core_stock": "recent_high",
        },
    )
    valuation = replace(
        inputs.valuation,
        holdings=tuple(
            replace(
                holding,
                price=PriceUsed(Decimal("89"), "DKK", ON, "recorded", Freshness.FRESH),
            )
            if holding.instrument == identity
            else holding
            for holding in inputs.valuation.holdings
        ),
    )
    positions = tuple(
        replace(state, average_cost_trading=Amount(Decimal("10000"), "DKK"))
        if state.instrument == identity
        else state
        for state in inputs.positions
    )
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = RecentHighInput(
        source="recorded",
        closes=tuple(
            (day, Decimal("100") if day < ON else Decimal("89"))
            for day in (
                date(2026, 9, 28),
                date(2026, 9, 29),
                date(2026, 9, 30),
                date(2026, 10, 1),
                ON,
            )
        ),
        sessions=(
            date(2026, 9, 28),
            date(2026, 9, 29),
            date(2026, 9, 30),
            date(2026, 10, 1),
            ON,
        ),
    )

    result = evaluate_policy(
        replace(
            inputs,
            policy=policy_with_override,
            valuation=valuation,
            positions=positions,
            recent_high_inputs=histories,
        )
    )
    review = next(
        each
        for each in result.results
        if each.instrument == identity and each.rule == "review_drop"
    )

    assert review.value == Decimal("0.11")
    assert review.status == "warn"
    assert review.review_basis is not None
    assert review.review_basis.basis == "recent_high"
    assert review.review_basis.basis_price == Decimal("100")


def test_review_threshold_is_inclusive_and_positive_prices_clamp_at_zero() -> None:
    inputs, identities = reference_input()
    identity = identities["D"]

    def review_at(price: str) -> Any:
        valuation = replace(
            inputs.valuation,
            holdings=tuple(
                replace(
                    holding,
                    price=PriceUsed(
                        Decimal(price), "DKK", ON, "recorded", Freshness.FRESH
                    ),
                )
                if holding.instrument == identity
                else holding
                for holding in inputs.valuation.holdings
            ),
        )
        result = evaluate_policy(replace(inputs, valuation=valuation))
        return next(
            each
            for each in result.results
            if each.instrument == identity and each.rule == "review_drop"
        )

    at_threshold = review_at("90")
    just_above = review_at("90.01")
    above_basis = review_at("110")

    assert at_threshold.value == Decimal("0.1")
    assert at_threshold.status == "warn"
    assert just_above.value == Decimal("0.0999")
    assert just_above.status == "ok"
    assert above_basis.value == Decimal(0)
    assert above_basis.status == "ok"


def test_top_up_does_not_move_recent_high_entry_and_reopened_lots_do() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    before = evaluate_policy(inputs)
    first = next(
        each
        for each in before.results
        if each.instrument == identity and each.rule == "review_drop"
    )
    simulation = simulate_purchase(
        inputs,
        identity,
        Amount(Decimal(1000), "DKK"),
        candidate_price=PriceUsed(Decimal(80), "DKK", ON, "recorded", Freshness.FRESH),
    )
    after = next(
        each
        for each in simulation.after.results
        if each.instrument == identity and each.rule == "review_drop"
    )
    assert first.review_basis is not None
    assert after.review_basis == first.review_basis

    closed = replace(
        inputs.open_lots[identity][0],
        trade_date=date(2026, 9, 28),
        remaining_quantity=Decimal(0),
    )
    reopened = replace(
        inputs.open_lots[identity][0],
        trade_date=date(2026, 10, 1),
    )
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = replace(
        histories[identity],
        closes=(
            (date(2026, 9, 28), Decimal(100)),
            (date(2026, 9, 29), Decimal(98)),
            (date(2026, 9, 30), Decimal(95)),
            (date(2026, 10, 1), Decimal(90)),
            (ON, Decimal(80)),
        ),
    )
    reopened_result = evaluate_policy(
        replace(
            inputs,
            open_lots={**inputs.open_lots, identity: (closed, reopened)},
            recent_high_inputs=histories,
        )
    )
    review = next(
        each
        for each in reopened_result.results
        if each.instrument == identity and each.rule == "review_drop"
    )
    assert review.review_basis is not None
    assert review.review_basis.entry_date == date(2026, 10, 1)
    assert review.review_basis.basis_price == Decimal("90")


def test_recent_high_includes_current_price_even_when_history_ends_lower() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = replace(
        histories[identity],
        closes=tuple(
            (day, Decimal("70")) for day in histories[identity].sessions if day != ON
        ),
    )

    result = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    review = next(
        each
        for each in result.results
        if each.instrument == identity and each.rule == "review_drop"
    )

    assert review.value == Decimal(0)
    assert review.review_basis is not None
    assert review.review_basis.basis_price == Decimal("80")
    assert review.review_basis.basis_date == ON
