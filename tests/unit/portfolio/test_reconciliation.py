"""The reconciliation of rebuilt positions with a holdings snapshot (spec 015, US6).

Every instrument, quantity and price is made up. Expected values are worked out from the
spec (REQ-018, research R12).
"""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    LedgerEntry,
    NotAppliedReason,
    Rebuild,
    Unavailable,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    HoldingFigure,
    ReconcileFlag,
    ReconcileLine,
    Tolerance,
    reconcile,
)
from tests.support.ledger_helpers import A, B, C, build, day, entry

DKK = "DKK"
NONE = Tolerance(quantity=Decimal(0), value_pct=Decimal("0.5"))
AS_OF = date(2026, 3, 15)


def bought(key: str, on: str, quantity: str, price: str, instrument: Identity = A,
           ccy: str = DKK) -> LedgerEntry:  # fmt: skip
    amount = Decimal(quantity) * Decimal(price)
    return entry("buy", on, key, instrument=instrument, quantity=quantity,
                 price=f"{price} {ccy}", fees=f"0 {ccy}", amount=f"{-amount} {ccy}")  # fmt: skip


def held(row: int, instrument: Identity | None, quantity: str, price: str,
         ccy: str = DKK, unresolved: Unresolved | None = None) -> HoldingFigure:  # fmt: skip
    return HoldingFigure(row_number=row, instrument=instrument, unresolved=unresolved,
                         quantity=Decimal(quantity), avg_cost=Amount(Decimal(price), ccy))  # fmt: skip


def lines(rebuilt: Rebuild, holdings: list[HoldingFigure], tolerance: Tolerance = NONE,
          as_of: date = AS_OF) -> tuple[ReconcileLine, ...]:  # fmt: skip
    return reconcile(holdings, rebuilt, as_of, tolerance)


def only(found: tuple[ReconcileLine, ...]) -> ReconcileLine:
    (line,) = found
    return line


def test_a_matching_holding_is_a_match_with_its_figures() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100")])

    line = only(lines(rebuilt, [held(1, A, "10", "100")]))

    assert line.flag is ReconcileFlag.MATCH
    assert line.instrument == A
    assert line.row_numbers == (1,)
    assert (line.rebuilt_quantity, line.snapshot_quantity) == (10, 10)
    assert line.quantity_difference == 0
    assert line.rebuilt_cost == Amount(Decimal(1000), DKK)
    assert line.snapshot_cost == Amount(Decimal(1000), DKK)
    assert line.value_difference_pct == 0


def test_us6_as1_it_reads_the_rebuild_on_the_snapshots_date_not_today() -> None:
    rows = [
        bought("b1", "2026-03-01", "10", "100"),
        bought("b2", "2026-04-01", "5", "100"),
    ]
    rebuilt = build(rows, until="2026-12-31")

    line = only(lines(rebuilt, [held(1, A, "10", "100")]))

    assert line.flag is ReconcileFlag.MATCH
    assert line.rebuilt_quantity == 10  # the purchase of 1 April is after the snapshot


def test_us6_as2_a_quantity_difference_above_the_tolerance_is_flagged() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100")])

    line = only(lines(rebuilt, [held(1, A, "11", "100")]))

    assert line.flag is ReconcileFlag.QUANTITY_DIFFERENCE
    assert (line.rebuilt_quantity, line.snapshot_quantity) == (10, 11)
    assert line.quantity_difference == -1


def test_a_quantity_difference_within_the_tolerance_is_not_flagged() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100")])
    loose = Tolerance(quantity=Decimal(1), value_pct=Decimal(100))

    assert (
        only(lines(rebuilt, [held(1, A, "11", "100")], loose)).flag
        is ReconcileFlag.MATCH
    )
    assert only(lines(rebuilt, [held(1, A, "12", "100")], loose)).flag is (
        ReconcileFlag.QUANTITY_DIFFERENCE
    )


@pytest.mark.parametrize(
    ("price", "flag", "pct"),
    [
        ("100.40", ReconcileFlag.MATCH, "0.4"),
        ("100.60", ReconcileFlag.VALUE_DIFFERENCE, "0.6"),
        ("99.40", ReconcileFlag.MATCH, "-0.6"),
        ("100", ReconcileFlag.MATCH, "0"),
    ],
)
def test_us6_as3_the_value_tolerance_is_a_percent_of_the_snapshots_figure(
    price: str, flag: ReconcileFlag, pct: str
) -> None:
    if price == "99.40":
        flag = ReconcileFlag.VALUE_DIFFERENCE
    rebuilt = build([bought("b1", "2026-03-01", "10", price)])

    line = only(lines(rebuilt, [held(1, A, "10", "100")]))

    assert line.flag is flag
    assert line.value_difference_pct == Decimal(pct)
    assert line.rebuilt_cost == Amount(Decimal(10) * Decimal(price), DKK)
    assert line.snapshot_cost == Amount(Decimal(1000), DKK)


def test_us6_as4_holdings_with_no_history_and_positions_not_held_are_flagged() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100", C)])

    found = lines(rebuilt, [held(1, A, "5", "100")])

    assert [(ln.instrument, ln.flag) for ln in found] == [
        (A, ReconcileFlag.HELD_WITHOUT_HISTORY),
        (C, ReconcileFlag.NOT_IN_HOLDINGS),
    ]
    assert (found[0].rebuilt_quantity, found[0].snapshot_quantity) == (None, 5)
    assert (found[1].rebuilt_quantity, found[1].snapshot_quantity) == (10, None)


def test_a_closed_position_is_not_a_holding_missing_from_the_snapshot() -> None:
    rows = [bought("b1", "2026-03-01", "10", "100"),
            entry("sell", "2026-03-05", "s1", instrument=A, quantity="-10", price="110 DKK", amount="1100 DKK")]  # fmt: skip

    assert lines(build(rows), []) == ()


def test_an_empty_snapshot_flags_every_rebuilt_position() -> None:
    rebuilt = build(
        [
            bought("b1", "2026-03-01", "10", "100"),
            bought("b2", "2026-03-02", "3", "50", C),
        ]
    )

    found = lines(rebuilt, [])

    assert [(ln.instrument, ln.flag) for ln in found] == [
        (A, ReconcileFlag.NOT_IN_HOLDINGS),
        (C, ReconcileFlag.NOT_IN_HOLDINGS),
    ]


def test_us6_as5_an_unresolved_holding_is_flagged_and_not_compared() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100")])
    unresolved = held(2, None, "7", "50", unresolved=Unresolved.MISSING_ISIN)

    found = lines(rebuilt, [held(1, A, "10", "100"), unresolved])

    assert [(ln.flag, ln.row_numbers) for ln in found] == [
        (ReconcileFlag.INSTRUMENT_UNRESOLVED, (2,)),
        (ReconcileFlag.MATCH, (1,)),
    ]
    assert found[0].instrument is None
    assert found[0].rebuilt_quantity is None
    assert found[0].quantity_difference is None


def test_two_rows_of_one_instrument_are_summed_before_comparing() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "101")])

    line = only(lines(rebuilt, [held(1, A, "5", "100"), held(2, A, "5", "102")]))

    assert line.flag is ReconcileFlag.MATCH
    assert line.row_numbers == (1, 2)
    assert line.snapshot_quantity == 10
    assert line.snapshot_cost == Amount(Decimal(1010), DKK)
    assert line.rebuilt_cost == Amount(Decimal(1010), DKK)


def test_us6_as8_an_unavailable_rebuilt_cost_is_neither_a_match_nor_a_difference() -> (
    None
):
    moved_in = entry("transfer_in", "2026-03-01", "m1", instrument=A, quantity="10")

    line = only(lines(build([moved_in]), [held(1, A, "10", "100")]))

    assert line.flag is ReconcileFlag.COST_UNAVAILABLE
    assert line.rebuilt_cost == Unavailable(NotAppliedReason.COST_UNKNOWN)
    assert line.value_difference_pct is None
    assert line.quantity_difference == 0


def test_us6_as8_a_cost_in_another_currency_than_the_holdings_is_unavailable() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "50", B, "USD")])

    line = only(lines(rebuilt, [held(1, B, "10", "50", "DKK")]))

    assert line.flag is ReconcileFlag.COST_UNAVAILABLE
    assert line.rebuilt_cost == Amount(Decimal(500), "USD")


def test_a_snapshot_value_of_zero_is_flagged_unless_the_rebuilt_cost_is_zero_too() -> (
    None
):
    rebuilt = build([bought("b1", "2026-03-01", "10", "5")])
    free = build([bought("b2", "2026-03-01", "10", "0")])

    flagged = only(lines(rebuilt, [held(1, A, "10", "0")]))
    equal = only(lines(free, [held(1, A, "10", "0")]))

    assert flagged.flag is ReconcileFlag.VALUE_DIFFERENCE
    assert flagged.value_difference_pct is None
    assert equal.flag is ReconcileFlag.MATCH


def test_the_value_is_compared_only_when_the_quantities_agree() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "200")])

    line = only(lines(rebuilt, [held(1, A, "11", "100")]))

    assert line.flag is ReconcileFlag.QUANTITY_DIFFERENCE
    assert line.value_difference_pct is None


def test_the_comparison_uses_the_average_cost_whatever_the_method() -> None:
    rows = [bought("b1", "2026-01-05", "10", "100"), bought("b2", "2026-01-12", "10", "120"),
            entry("sell", "2026-02-02", "s1", instrument=A, quantity="-5", price="130 DKK", amount="650 DKK")]  # fmt: skip
    snapshot = [held(1, A, "15", "110")]

    average = lines(build(rows, "average"), snapshot)
    fifo = lines(build(rows, "fifo"), snapshot)

    assert average == fifo
    assert only(average).flag is ReconcileFlag.MATCH


def test_the_lines_put_the_flagged_first_then_by_flag_then_by_instrument() -> None:
    rows = [
        bought("b1", "2026-03-01", "10", "100", C),
        bought("b2", "2026-03-01", "10", "100", A),
        bought("b3", "2026-03-01", "10", "100", B, "USD"),
    ]
    holdings = [
        held(1, B, "10", "110", "USD"),  # a value difference
        held(2, A, "10", "100"),  # a match
        held(3, C, "9", "100"),  # a quantity difference
    ]

    found = lines(build(rows), holdings)

    assert [(ln.instrument, ln.flag) for ln in found] == [
        (C, ReconcileFlag.QUANTITY_DIFFERENCE),
        (B, ReconcileFlag.VALUE_DIFFERENCE),
        (A, ReconcileFlag.MATCH),
    ]


def test_a_snapshot_date_before_the_first_row_has_nothing_rebuilt() -> None:
    rebuilt = build([bought("b1", "2026-03-01", "10", "100")])

    line = only(lines(rebuilt, [held(1, A, "10", "100")], as_of=day("2026-02-01")))

    assert line.flag is ReconcileFlag.HELD_WITHOUT_HISTORY
