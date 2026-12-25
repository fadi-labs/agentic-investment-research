"""The period dates and the reasons of returns (spec 034, the "period" term, data-model
"Reasons"). Dates are made up."""

from datetime import date

import pytest

from agentic_investment_research.domain.performance.returns import (
    Gap,
    ReturnReason,
    first_gap,
    period_start,
)

FIRST = date(2025, 3, 14)


@pytest.mark.parametrize(
    ("period", "end", "start"),
    [
        ("1m", date(2026, 12, 11), date(2026, 11, 11)),
        ("3m", date(2026, 12, 11), date(2026, 9, 11)),
        ("1y", date(2026, 12, 11), date(2025, 12, 11)),
        ("ytd", date(2026, 12, 11), date(2025, 12, 31)),
        ("ytd", date(2026, 1, 1), date(2025, 12, 31)),
        ("since_start", date(2026, 12, 11), date(2025, 3, 13)),
        # The month's last day when the day does not exist
        ("1m", date(2026, 3, 31), date(2026, 2, 28)),
        ("1m", date(2028, 3, 30), date(2028, 2, 29)),
        ("3m", date(2026, 5, 31), date(2026, 2, 28)),
        ("1y", date(2028, 2, 29), date(2027, 2, 28)),
        ("1m", date(2026, 1, 15), date(2025, 12, 15)),
        ("3m", date(2026, 2, 28), date(2025, 11, 28)),
    ],
)
def test_the_start_of_each_period(period: str, end: date, start: date) -> None:
    assert period_start(period, end, FIRST) == start


@pytest.mark.parametrize(
    "order",
    [
        (
            ReturnReason.PERIOD_BEFORE_START,
            ReturnReason.LEDGER_INCOMPLETE,
            ReturnReason.INCOME_NOT_HELD,
            ReturnReason.SPLITS_PENDING,
            ReturnReason.PRICE_MISSING,
            ReturnReason.FX_RATE_MISSING,
        )
    ],
)
def test_the_first_reason_in_the_order_wins(order: tuple[ReturnReason, ...]) -> None:
    for position, reason in enumerate(order):
        later = [Gap(each, date(2020, 1, 1)) for each in order[position + 1 :]]
        chosen = first_gap([*later, Gap(reason, date(2026, 1, 1))])
        assert chosen.reason is reason


def test_within_one_reason_the_earliest_date_wins() -> None:
    gaps = [
        Gap(ReturnReason.PRICE_MISSING, date(2026, 5, 2)),
        Gap(ReturnReason.PRICE_MISSING, date(2026, 5, 1)),
    ]

    assert first_gap(gaps).on == date(2026, 5, 1)
    assert first_gap(list(reversed(gaps))).on == date(2026, 5, 1)


def test_the_reasons_of_the_data_model() -> None:
    assert [reason.value for reason in ReturnReason] == [
        "period_before_start",
        "ledger_incomplete",
        "income_not_held",
        "splits_pending",
        "price_missing",
        "fx_rate_missing",
        "no_solution",
        "no_portfolio_value",
        "no_benchmark",
        "benchmark_history",
    ]
