"""The cost of a call (spec 023, T004; US4-AS1 to US4-AS3, SC-009).

Expected values are worked out by hand from the spec, never from what the code returns.
"""

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.model_calls import (
    CallCost,
    FailureReason,
    FxQuote,
    ModelOutcome,
    SafetyOutcome,
    TokenPrice,
    TokenUsage,
    call_cost,
    inverse_quote,
)

MINI = TokenPrice(Decimal("0.25"), Decimal("2.00"))
RATE = FxQuote(Decimal("7"), date(2026, 12, 14), "frankfurter")


def test_the_worked_example_is_exact() -> None:
    # (12,000 x 0.25 + 3,000 x 2.00) / 1,000,000 x 7 = 9,000 / 1,000,000 x 7 = 0.063
    cost = call_cost(TokenUsage(12_000, 3_000), MINI, "USD", "DKK", RATE)

    assert cost == CallCost(Decimal("0.063"), "USD", "DKK", RATE)
    assert cost.amount == Decimal("0.063")


def test_reasoning_tokens_are_not_added_a_second_time() -> None:
    with_detail = call_cost(TokenUsage(12_000, 3_000, 2_500), MINI, "USD", "DKK", RATE)
    without = call_cost(TokenUsage(12_000, 3_000), MINI, "USD", "DKK", RATE)

    assert with_detail.amount == without.amount == Decimal("0.063")


def test_equal_currencies_need_no_rate_and_the_factor_is_one() -> None:
    cost = call_cost(TokenUsage(12_000, 3_000), MINI, "USD", "USD", None)

    assert cost.amount == Decimal("0.009")
    assert cost.fx is None


def test_equal_currencies_ignore_a_rate_that_is_given() -> None:
    cost = call_cost(TokenUsage(12_000, 3_000), MINI, "USD", "USD", RATE)

    assert cost.amount == Decimal("0.009")
    assert cost.fx is None


def test_different_currencies_without_a_rate_are_refused_never_zero() -> None:
    with pytest.raises(ValueError, match="rate"):
        call_cost(TokenUsage(12_000, 3_000), MINI, "USD", "DKK", None)


def test_a_rate_that_is_not_positive_is_refused() -> None:
    zero = FxQuote(Decimal("0"), date(2026, 12, 14), "frankfurter")

    with pytest.raises(ValueError, match="rate"):
        call_cost(TokenUsage(1, 1), MINI, "USD", "DKK", zero)


def test_no_tokens_cost_nothing_when_usage_is_zero() -> None:
    assert call_cost(TokenUsage(0, 0), MINI, "USD", "DKK", RATE).amount == 0


def test_a_fractional_result_is_not_rounded() -> None:
    # 1 x 0.25 / 1,000,000 x 7 = 0.00000175
    cost = call_cost(TokenUsage(1, 0), MINI, "USD", "DKK", RATE)

    assert cost.amount == Decimal("0.00000175")


@pytest.mark.parametrize("bad", [-1, 1.5, True])
def test_token_counts_must_be_whole_and_not_negative(bad: object) -> None:
    with pytest.raises(ValueError, match="whole numbers"):
        TokenUsage(bad, 0)  # type: ignore[arg-type]


def test_the_inverse_of_a_rate_is_exact_when_it_can_be() -> None:
    stored = FxQuote(Decimal("0.125"), date(2026, 12, 14), "frankfurter")

    inverse = inverse_quote(stored)

    assert inverse.rate == Decimal("8")
    assert inverse.inverted is True
    assert (inverse.as_of, inverse.source) == (stored.as_of, stored.source)
    assert inverse_quote(inverse).inverted is False


def test_the_values_are_the_ones_of_the_data_model() -> None:
    assert [outcome.value for outcome in ModelOutcome] == [
        "completed",
        "blocked_input",
        "filtered_output",
        "refused",
        "incomplete",
        "failed",
        "budget_reached",
    ]
    assert [safety.value for safety in SafetyOutcome] == [
        "passed",
        "annotated",
        "blocked_input",
        "filtered_output",
    ]
    assert {reason.value for reason in FailureReason} == {
        "timeout",
        "rate_limit",
        "service_error",
        "sign_in",
        "permission",
        "bad_request",
        "unreadable_answer",
        "no_rate",
        "no_price",
        "unreachable",
        "redirected",
    }


tokens = st.integers(min_value=0, max_value=50_000_000)
prices = st.decimals(min_value=0, max_value=1000, places=4)
rates = st.decimals(min_value=Decimal("0.0001"), max_value=1000, places=6)


@given(tokens, tokens, prices, prices, rates)
def test_the_cost_is_never_negative(
    input_tokens: int, output_tokens: int, cheap: Decimal, dear: Decimal, rate: Decimal
) -> None:
    cost = call_cost(
        TokenUsage(input_tokens, output_tokens),
        TokenPrice(cheap, dear),
        "USD",
        "DKK",
        FxQuote(rate, date(2026, 12, 14), "frankfurter"),
    )

    assert cost.amount >= 0


@given(tokens, tokens, st.integers(min_value=1, max_value=1_000_000), rates)
def test_the_cost_grows_with_the_tokens(
    input_tokens: int, output_tokens: int, more: int, rate: Decimal
) -> None:
    fx = FxQuote(rate, date(2026, 12, 14), "frankfurter")
    base = call_cost(TokenUsage(input_tokens, output_tokens), MINI, "USD", "DKK", fx)

    assert (
        call_cost(
            TokenUsage(input_tokens + more, output_tokens), MINI, "USD", "DKK", fx
        ).amount
        > base.amount
    )
    assert (
        call_cost(
            TokenUsage(input_tokens, output_tokens + more), MINI, "USD", "DKK", fx
        ).amount
        > base.amount
    )


@given(tokens, tokens, prices, prices, rates)
def test_the_cost_equals_the_formula_in_decimal(
    input_tokens: int, output_tokens: int, cheap: Decimal, dear: Decimal, rate: Decimal
) -> None:
    fx = FxQuote(rate, date(2026, 12, 14), "frankfurter")
    cost = call_cost(
        TokenUsage(input_tokens, output_tokens),
        TokenPrice(cheap, dear),
        "USD",
        "DKK",
        fx,
    )

    exact = (
        (Decimal(input_tokens) * cheap + Decimal(output_tokens) * dear)
        / Decimal(1_000_000)
        * rate
    )
    assert cost.amount == pytest.approx(exact, rel=Decimal("1e-30"))


def test_the_module_uses_no_float() -> None:
    source = Path("src/agentic_investment_research/domain/model_calls.py")
    tree = ast.parse(source.read_text(encoding="utf-8"))

    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    floats = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, float)
    ]
    assert "float" not in names
    assert not floats
