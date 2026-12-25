"""The hand-calculated cases of spec 015 (US1 to US4), to the exact decimal.

The expected values are in `fixtures/synthetic/ledger/reference-cases.json`. They were
worked out by hand from the spec and research R8, R9 and R12, never from what the code
returns. Each case runs under each method it names (SC-002, SC-003).
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    Figure,
    NotAppliedReason,
    Rebuild,
    Unavailable,
    identity_key,
)
from tests.support.ledger_helpers import (
    INSTRUMENTS,
    build,
    case_allocations,
    case_entries,
    expected_for,
    load_cases,
    methods_of,
)

CASES = load_cases()
RUNS = [(name, method) for name, case in CASES.items() for method in methods_of(case)]


def same(figure: Figure | None, expected: str, where: str) -> None:
    """A figure is the decimal text exactly, or `unavailable:<reason>`."""
    if expected.startswith("unavailable:"):
        assert figure == Unavailable(NotAppliedReason(expected.split(":")[1])), where
        return
    assert isinstance(figure, Amount), f"{where}: {figure}"
    assert figure.value == Decimal(expected), f"{where}: {figure.value}"


def open_lots(result: Rebuild) -> list[Any]:
    return sorted(
        (lot for lot in result.lots if lot.remaining_quantity > 0),
        key=lambda lot: (identity_key(lot.instrument), lot.source),
    )


def check_lots(result: Rebuild, expected: list[dict[str, str]]) -> None:
    found = open_lots(result)
    wanted = sorted(
        expected,
        key=lambda e: (identity_key(INSTRUMENTS[e["instrument"]]), e["source"]),
    )
    assert [(lot.instrument, lot.source) for lot in found] == [
        (INSTRUMENTS[e["instrument"]], e["source"]) for e in wanted
    ]
    for lot, want in zip(found, wanted, strict=True):
        where = f"lot {lot.source}"
        if "trade_date" in want:
            assert lot.trade_date == date.fromisoformat(want["trade_date"]), where
        if "remaining_quantity" in want:
            assert lot.remaining_quantity == Decimal(want["remaining_quantity"]), where
        for name in (
            "cost_trading",
            "cost_settlement",
            "remaining_cost_trading",
            "remaining_cost_settlement",
        ):
            if name in want:
                same(getattr(lot, name), want[name], f"{where} {name}")


def check_positions(result: Rebuild, expected: list[dict[str, str]]) -> None:
    for want in expected:
        on = date.fromisoformat(want["on"])
        state = result.position_on(INSTRUMENTS[want["instrument"]], on)
        where = f"{want['instrument']} on {want['on']}"
        assert state is not None, where
        assert state.quantity == Decimal(want["quantity"]), where
        for name in ("cost_trading", "cost_settlement", "average_cost_trading"):
            if name in want:
                same(getattr(state, name), want[name], f"{where} {name}")
        for name, cost in (
            ("average_trading", state.average_cost_trading),
            ("average_settlement", state.cost_settlement),
        ):
            if name in want:
                assert isinstance(cost, Amount), where
                assert CONTEXT.divide(cost.value, state.quantity) == Decimal(
                    want[name]
                ), f"{where} {name}"


def check_cash(result: Rebuild, expected: list[dict[str, str]]) -> None:
    for want in expected:
        balances = {
            c.currency: c.balance
            for c in result.cash_on(date.fromisoformat(want["on"]))
        }
        where = f"{want['currency']} on {want['on']}"
        assert balances.get(want["currency"]) == Decimal(want["balance"]), where


def check_realised(result: Rebuild, expected: list[dict[str, str]]) -> None:
    assert [(r.source, r.instrument) for r in result.realised] == [
        (e["source"], INSTRUMENTS[e["instrument"]]) for e in expected
    ]
    for found, want in zip(result.realised, expected, strict=True):
        where = f"result {found.source}"
        assert found.quantity == Decimal(want["quantity"]), where
        for name in (
            "proceeds_trading",
            "proceeds_settlement",
            "cost_trading",
            "cost_settlement",
            "result_trading",
            "result_settlement",
        ):
            if name in want:
                same(getattr(found, name), want[name], f"{where} {name}")


@pytest.mark.parametrize(("name", "method"), RUNS)
def test_the_reference_case_matches_its_worked_values(name: str, method: str) -> None:
    case = CASES[name]
    result = build(case_entries(case), method, case_allocations(case))
    expected = expected_for(case, method)

    if "lots" in expected:
        check_lots(result, expected["lots"])
    for want in expected.get("no_position", []):
        assert (
            result.position_on(
                INSTRUMENTS[want["instrument"]], date.fromisoformat(want["on"])
            )
            is None
        ), want
    check_positions(result, expected.get("positions", []))
    check_cash(result, expected.get("cash", []))
    if "realised" in expected:
        check_realised(result, expected["realised"])
    if "not_applied" in expected:
        assert [(r.source, r.reason.value) for r in result.not_applied] == [
            (e["source"], e["reason"]) for e in expected["not_applied"]
        ]
    if "allocation_gaps" in expected:
        assert [(g.isin, g.original_isin, g.on) for g in result.allocation_gaps] == [
            (
                INSTRUMENTS[e["isin"]].isin,
                INSTRUMENTS[e["original_isin"]].isin,
                date.fromisoformat(e["on"]),
            )
            for e in expected["allocation_gaps"]
        ]
    if "used_allocations" in expected:
        assert result.used_allocations == frozenset(expected["used_allocations"])
    if "incomplete_allocations" in expected:
        assert [(g.original_isin, g.on) for g in result.incomplete_allocations] == [
            (INSTRUMENTS[e["original_isin"]].isin, date.fromisoformat(e["on"]))
            for e in expected["incomplete_allocations"]
        ]
