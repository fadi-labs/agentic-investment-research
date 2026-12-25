"""The values of the valuation and their display rounding (spec 016, T004).

Every number is made up. Expected values are worked out by hand.
"""

from decimal import Decimal

import pytest

from agentic_investment_research.domain.performance.valuation import (
    Coverage,
    Missing,
    ValuationReason,
    round_money,
    round_percent,
)
from agentic_investment_research.domain.portfolio.ledger import NotAppliedReason


def test_missing_with_a_detail_is_allowed_only_for_cost_unavailable() -> None:
    found = Missing(ValuationReason.COST_UNAVAILABLE, NotAppliedReason.COST_UNKNOWN)

    assert found.detail is NotAppliedReason.COST_UNKNOWN
    assert Missing(ValuationReason.PRICE_MISSING).detail is None


@pytest.mark.parametrize(
    "reason", [r for r in ValuationReason if r is not ValuationReason.COST_UNAVAILABLE]
)
def test_missing_refuses_a_detail_with_any_other_reason(
    reason: ValuationReason,
) -> None:
    with pytest.raises(
        ValueError, match="detail is allowed only with cost_unavailable"
    ) as e:
        Missing(reason, NotAppliedReason.COST_UNKNOWN)

    # The message names no figure
    assert not any(ch.isdigit() for ch in str(e.value))


def test_missing_refuses_a_reason_that_is_not_a_valuation_reason() -> None:
    with pytest.raises(ValueError, match="reason must be a valuation reason"):
        Missing("price_missing")  # type: ignore[arg-type]


def test_the_reasons_are_declared_in_the_order_status_lists_them() -> None:
    assert [r.value for r in ValuationReason] == [
        "price_missing",
        "fx_rate_missing",
        "currency_not_configured",
        "cost_unavailable",
        "cost_not_in_base",
        "mixed_currency",
        "no_portfolio_value",
    ]


def test_coverage_is_incomplete_when_it_leaves_something_out() -> None:
    assert not Coverage().incomplete
    assert not Coverage(stale=2).incomplete
    assert Coverage(left_out=1).incomplete


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("0.125", "0.12"),  # a tie goes to the even hundredth
        ("0.135", "0.14"),
        ("-0.125", "-0.12"),
        ("-0.135", "-0.14"),
        ("2.675", "2.68"),
        ("1234567.894999", "1234567.89"),
        ("0", "0.00"),
    ],
)
def test_money_and_percent_round_half_even_to_two_decimals(
    value: str, shown: str
) -> None:
    assert round_money(Decimal(value)) == Decimal(shown)
    assert str(round_money(Decimal(value))) == shown
    assert str(round_percent(Decimal(value))) == shown


@pytest.mark.parametrize("value", ["-0.004", "-0.0049", "-0.00", "-1E-30"])
def test_a_small_negative_value_shows_as_zero_without_a_sign(value: str) -> None:
    assert str(round_money(Decimal(value))) == "0.00"
    assert str(round_percent(Decimal(value))) == "0.00"
