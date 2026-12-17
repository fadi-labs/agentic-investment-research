"""Current-policy terminal projection and deterministic display."""

from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import StringIO

from agentic_investment_research.application.valuation import PolicyStatus
from agentic_investment_research.domain.figures import PriceUsed
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluation,
    evaluate_policy,
)
from agentic_investment_research.domain.market_data import Freshness
from agentic_investment_research.interfaces.cli.render.policy import print_policy
from tests.unit.test_investment_policy_reference import ON, reference_input


def rendered(status: PolicyStatus) -> str:
    output = StringIO()
    with redirect_stdout(output):
        print_policy(status)
    return output.getvalue()


def test_current_policy_prints_values_limits_review_basis_and_above_cap_info() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    names = {identity: name for name, identity in identities.items()}

    text = rendered(PolicyStatus(evaluation, names, empty=False))

    assert "Current investment policy" in text
    assert "settings version 11" in text
    assert (
        "single_stock_cap 8.00%; limit 7.00%; over_limit_existing — info (above cap)"
        in text
    )
    assert "review_drop 20.00%; threshold 10.00%" in text
    assert "purchase_price" in text and "recent_high" in text
    assert "To fix" not in text
    assert "Consider reducing" not in text


def test_current_policy_displays_conflicting_classifications_and_selected_cap() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    identity = identities["S"]
    cap = next(
        result
        for result in evaluation.results
        if result.instrument == identity and result.rule == "single_stock_cap"
    )
    note = (
        "classification conflict [Synthetic S:stock, Synthetic S alternate:etf/broad]; "
        "applicable [single_stock_cap limit 0.07: breach, broad_etf_cap limit 0.08: ok]; "
        "selected single_stock_cap 0.07"
    )
    evaluation = replace(
        evaluation,
        results=tuple(
            replace(result, note=note) if result is cap else result
            for result in evaluation.results
        ),
    )

    text = rendered(PolicyStatus(evaluation, {identity: "Synthetic S"}, False))

    assert "classification conflict" in text
    assert "single_stock_cap limit 0.07: breach" in text
    assert "broad_etf_cap limit 0.08: ok" in text
    assert "selected single_stock_cap 0.07" in text


def test_stale_and_unavailable_results_keep_reason_and_incomplete_coverage() -> None:
    inputs, identities = reference_input()
    identity = identities["S"]
    cap = next(
        each
        for each in evaluate_policy(inputs).results
        if each.instrument == identity and each.rule == "single_stock_cap"
    )
    stale = replace(
        cap,
        stale=True,
        provenance=(PriceUsed(Decimal(1), "DKK", ON, "recorded", Freshness.STALE),),
    )
    evaluation = PolicyEvaluation(
        on=ON,
        settings_hash="synthetic-hash",
        settings_version=11,
        results=(stale,),
        incomplete=True,
        omitted_count=1,
        to_fix=("single_stock_cap:synthetic:price_missing",),
    )

    text = rendered(PolicyStatus(evaluation, {identity: "Synthetic S"}, empty=False))

    assert "[stale]" in text
    assert "recorded as of 2026-10-02" in text
    assert "Incomplete valuation: 1 holding(s) left out" in text
    assert "To fix:" in text and "price_missing" in text


def test_empty_policy_succeeds_with_nothing_to_check() -> None:
    evaluation = PolicyEvaluation(
        on=date(2026, 10, 2),
        settings_hash="synthetic-hash",
        settings_version=11,
        results=(),
    )

    assert "nothing to check" in rendered(PolicyStatus(evaluation, {}, empty=True))


def test_repeated_status_projection_is_byte_identical() -> None:
    inputs, identities = reference_input()
    evaluation = evaluate_policy(inputs)
    names = {identity: name for name, identity in identities.items()}
    status = PolicyStatus(evaluation, names, empty=False)
    first = rendered(status)
    second = rendered(status)

    assert first.encode() == second.encode()
