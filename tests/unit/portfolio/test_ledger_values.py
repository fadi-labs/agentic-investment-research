"""The values of the rebuild and the reconciliation, and their own checks (spec 015, T005)."""

from dataclasses import replace
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
)
from typing import Any

import pytest

from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    CashBalance,
    CostAllocation,
    CostBasisMethod,
    Lot,
    NotAppliedReason,
    PositionState,
    Rebuild,
    RebuildConfig,
    Unavailable,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    HoldingFigure,
    NoSnapshot,
    ReconcileFlag,
    ReconcileLine,
)
from tests.support.ledger_helpers import A, B, D, entry

DKK = "DKK"


def test_the_methods_and_reasons_are_the_documented_ones() -> None:
    assert [m.value for m in CostBasisMethod] == ["average", "fifo"]
    assert [r.value for r in NotAppliedReason] == [
        "corporate_action",
        "unclassified",
        "instrument_unresolved",
        "unpaired_reversal",
        "unpaired_cancellation",
        "allocation_missing",
        "allocation_incomplete",
        "cost_unknown",
        "transferred_out",
        "history_incomplete",
        "fx_rate_missing",
        "currency_changed",
        "mixed_currency",
        "quantity_missing",
    ]
    assert [f.value for f in ReconcileFlag] == [
        "match",
        "quantity_difference",
        "value_difference",
        "held_without_history",
        "not_in_holdings",
        "instrument_unresolved",
        "cost_unavailable",
    ]


def test_the_working_context_is_exact_for_34_digits_with_traps() -> None:
    assert CONTEXT.prec == 34
    assert CONTEXT.rounding == ROUND_HALF_EVEN
    assert all(CONTEXT.traps[t] for t in (InvalidOperation, DivisionByZero, Overflow))


def test_a_figure_is_never_a_number_with_a_reason() -> None:
    gone = Unavailable(NotAppliedReason.COST_UNKNOWN)

    assert gone.reason is NotAppliedReason.COST_UNKNOWN
    assert vars(gone).keys() == {"reason"}
    with pytest.raises(ValueError, match="reason"):
        Unavailable("cost_unknown")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Unavailable(NotAppliedReason.COST_UNKNOWN, Decimal(1))  # type: ignore[call-arg]


def test_an_entry_never_has_an_instrument_and_an_unresolved_reason() -> None:
    assert entry("buy", "2026-01-05", "k1", instrument=A).instrument == A
    assert entry("deposit", "2026-01-05", "k2").unresolved is None
    with pytest.raises(ValueError, match="never both"):
        entry(
            "buy", "2026-01-05", "k3", instrument=A, unresolved=Unresolved.MISSING_ISIN
        )


@pytest.mark.parametrize("fraction", ["0", "1", "-0.1", "1.5"])
def test_a_cost_allocation_fraction_is_strictly_between_0_and_1(fraction: str) -> None:
    with pytest.raises(ValueError) as error:
        CostAllocation(
            position=1,
            isin=D.isin,
            original_isin=A.isin,
            on=date(2026, 4, 20),
            fraction=Decimal(fraction),
        )

    assert str(error.value) == "fraction must be above 0 and below 1"


def test_a_cost_allocation_keeps_its_exact_fraction() -> None:
    allocation = CostAllocation(
        position=2,
        isin=D.isin,
        original_isin=A.isin,
        on=date(2026, 4, 20),
        fraction=Decimal("0.10"),
    )

    assert str(allocation.fraction) == "0.10"
    assert RebuildConfig(CostBasisMethod.FIFO, (allocation,)).allocations == (
        allocation,
    )


def _lot(**changes: Any) -> Lot:
    values: dict[str, Any] = {
        "instrument": A,
        "source": "k1",
        "trade_date": date(2026, 1, 5),
        "quantity": Decimal(10),
        "price": Amount(Decimal(100), DKK),
        "fees": Amount(Decimal(29), DKK),
        "fx_rate": None,
        "fx_direction": None,
        "amount": Amount(Decimal(-1029), DKK),
        "cost_trading": Amount(Decimal(1029), DKK),
        "cost_settlement": Amount(Decimal(1029), DKK),
        "remaining_quantity": Decimal(10),
        "remaining_cost_trading": Amount(Decimal(1029), DKK),
        "remaining_cost_settlement": Amount(Decimal(1029), DKK),
    }
    return Lot(**{**values, **changes})


def test_a_lot_with_no_remaining_quantity_is_closed_but_valid() -> None:
    assert _lot(remaining_quantity=Decimal(0)).remaining_quantity == 0


def test_a_lot_refuses_a_negative_remaining_quantity_without_the_value() -> None:
    with pytest.raises(ValueError) as error:
        _lot(remaining_quantity=Decimal("-3.5"))

    assert "3.5" not in str(error.value)


def _state(on: str, quantity: str, instrument: Identity = A) -> PositionState:
    return PositionState(
        instrument=instrument,
        on=date.fromisoformat(on),
        quantity=Decimal(quantity),
        cost_trading=Amount(Decimal(0), DKK),
        cost_settlement=Amount(Decimal(0), DKK),
        average_cost_trading=Amount(Decimal(0), DKK),
    )


def _cash(on: str, balance: str, currency: str = DKK) -> CashBalance:
    return CashBalance(
        currency=currency, on=date.fromisoformat(on), balance=Decimal(balance)
    )


def _timeline() -> Rebuild:
    return Rebuild(
        method=CostBasisMethod.AVERAGE,
        until=date(2026, 12, 31),
        lots=(),
        realised=(),
        not_applied=(),
        allocation_gaps=(),
        used_allocations=frozenset(),
        applied_to_cash=(),
        position_timeline={
            A: (
                _state("2026-01-05", "10"),
                _state("2026-03-02", "6"),
                _state("2026-05-01", "0"),
            ),
            B: (_state("2026-02-01", "3", B),),
        },
        cash_timeline={
            DKK: (_cash("2026-01-02", "100"), _cash("2026-03-02", "50")),
            "USD": (_cash("2026-02-10", "7", "USD"),),
        },
    )


def test_a_position_is_nothing_before_its_first_change() -> None:
    assert _timeline().position_on(A, date(2026, 1, 4)) is None
    assert _timeline().position_on(D, date(2026, 12, 31)) is None


@pytest.mark.parametrize(
    ("day", "quantity"),
    [
        ("2026-01-05", "10"),  # the day of the change
        ("2026-03-01", "10"),  # the day before the next
        ("2026-03-02", "6"),
        ("2026-04-30", "6"),
        ("2026-05-01", "0"),  # closed: still a state, with no shares
        ("2026-12-31", "0"),
    ],
)
def test_a_position_is_the_last_change_on_or_before_the_date(
    day: str, quantity: str
) -> None:
    found = _timeline().position_on(A, date.fromisoformat(day))

    assert found is not None
    assert found.quantity == Decimal(quantity)


def test_positions_on_a_date_give_only_quantities_above_0_sorted_by_identity() -> None:
    held = _timeline().positions_on(date(2026, 3, 2))

    assert [(p.instrument, p.quantity) for p in held] == [
        (A, Decimal(6)),
        (B, Decimal(3)),
    ]  # A (DK...) sorts before B (US...)
    assert _timeline().positions_on(date(2026, 6, 1)) == (
        _timeline().position_on(B, date(2026, 6, 1)),
    )
    assert _timeline().positions_on(date(2026, 1, 1)) == ()


def test_cash_is_empty_before_the_first_row_and_sorted_by_currency_after() -> None:
    timeline = _timeline()

    assert timeline.cash_on(date(2026, 1, 1)) == ()
    assert [(c.currency, c.balance) for c in timeline.cash_on(date(2026, 2, 10))] == [
        ("DKK", Decimal(100)),
        ("USD", Decimal(7)),
    ]
    assert [(c.currency, c.balance) for c in timeline.cash_on(date(2026, 3, 2))] == [
        ("DKK", Decimal(50)),
        ("USD", Decimal(7)),
    ]


def test_a_rebuild_with_the_same_content_is_equal() -> None:
    assert _timeline() == _timeline()
    assert _timeline() != replace(_timeline(), until=date(2026, 12, 30))


def test_a_holding_never_has_an_instrument_and_an_unresolved_reason() -> None:
    figure = HoldingFigure(
        row_number=1,
        instrument=A,
        unresolved=None,
        quantity=Decimal(5),
        avg_cost=Amount(Decimal(10), DKK),
    )

    assert figure.instrument == A
    with pytest.raises(ValueError, match="never both"):
        replace(figure, unresolved=Unresolved.MISSING_ISIN)


def test_a_reconcile_line_and_the_no_snapshot_marker_exist() -> None:
    line = ReconcileLine(
        instrument=A,
        row_numbers=(1, 2),
        flag=ReconcileFlag.MATCH,
        rebuilt_quantity=Decimal(1),
        snapshot_quantity=Decimal(1),
        quantity_difference=Decimal(0),
        rebuilt_cost=None,
        snapshot_cost=None,
        value_difference_pct=None,
    )

    assert line.flag is ReconcileFlag.MATCH
    assert NoSnapshot() == NoSnapshot()
