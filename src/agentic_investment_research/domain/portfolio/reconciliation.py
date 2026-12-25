"""Compare rebuilt positions with the current holdings snapshot (spec 015, research R12).

Plain values and a pure function on `Decimal`. The tolerance comes in as values.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext
from enum import StrEnum

from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    Figure,
    NotAppliedReason,
    Rebuild,
    Unavailable,
    identity_key,
)


class ReconcileFlag(StrEnum):
    MATCH = "match"
    QUANTITY_DIFFERENCE = "quantity_difference"
    VALUE_DIFFERENCE = "value_difference"
    HELD_WITHOUT_HISTORY = "held_without_history"
    NOT_IN_HOLDINGS = "not_in_holdings"
    INSTRUMENT_UNRESOLVED = "instrument_unresolved"
    COST_UNAVAILABLE = "cost_unavailable"


class ReconcileFeeBasis(StrEnum):
    FEES_INCLUDED = "fees_included"
    FEES_EXCLUDED = "fees_excluded"
    EITHER = "either"


@dataclass(frozen=True, kw_only=True)
class Tolerance:
    """`analytics.reconcile_tolerance`: shares, and a percent of the snapshot's value."""

    quantity: Decimal
    value_pct: Decimal


@dataclass(frozen=True, kw_only=True)
class HoldingFigure:
    """One holding row of the current snapshot, with the link of its instrument."""

    row_number: int
    instrument: Identity | None
    unresolved: Unresolved | None
    quantity: Decimal
    avg_cost: Amount  # in the holding's trading currency
    name: str | None = None  # for the terminal: shown for an unresolved row only

    def __post_init__(self) -> None:
        if self.instrument is not None and self.unresolved is not None:
            raise ValueError("instrument and unresolved must be never both set")


@dataclass(frozen=True)
class NoSnapshot:
    """An account without a snapshot: not an error (US6.7)."""


@dataclass(frozen=True, kw_only=True)
class ReconcileLine:
    instrument: Identity | None  # None for an unresolved holding row
    row_numbers: tuple[int, ...]  # the snapshot's holding rows summed here
    flag: ReconcileFlag
    rebuilt_quantity: Decimal | None
    snapshot_quantity: Decimal | None
    quantity_difference: Decimal | None  # rebuilt minus snapshot
    rebuilt_cost: Figure | None  # trading currency, average book
    snapshot_cost: Figure | None
    value_difference_pct: Decimal | None
    name: str | None = None  # of an unresolved holding row, for the terminal
    fee_exclusive_cost: Figure | None = None
    fee_basis: ReconcileFeeBasis | None = None


@dataclass(frozen=True, kw_only=True)
class Reconciliation:
    snapshot_id: int
    as_of: date
    quantity_tolerance: Decimal
    value_pct_tolerance: Decimal
    rebuilt_at: datetime  # UTC, from the clock: provenance
    lines: tuple[ReconcileLine, ...]  # flagged lines first, by flag, then identity


_PERCENT = Decimal(100)  # not a setting: a percent is per hundred
_ORDER = {flag: number for number, flag in enumerate(ReconcileFlag)}


def _snapshot_figures(rows: list[HoldingFigure]) -> tuple[Decimal, Figure]:
    """The quantity and the value (`quantity × avg_cost`) of rows of one instrument,
    summed. Rows in two currencies have no value to compare."""
    quantity = Decimal(0)
    value = Decimal(0)
    currency = rows[0].avg_cost.currency
    mixed = False
    for row in rows:
        quantity += row.quantity
        value += row.quantity * row.avg_cost.value
        mixed = mixed or row.avg_cost.currency != currency
    if mixed:
        return quantity, Unavailable(NotAppliedReason.MIXED_CURRENCY)
    return quantity, Amount(value, currency)


def _compare(
    instrument: Identity,
    rows: list[HoldingFigure] | None,
    rebuilt: Rebuild,
    as_of: date,
    tolerance: Tolerance,
    fee_exclusive_rebuilt: Rebuild | None = None,
) -> ReconcileLine:
    state = rebuilt.position_on(instrument, as_of)
    held = state.quantity if state is not None and state.quantity > 0 else None
    numbers = tuple(sorted(row.row_number for row in rows)) if rows else ()
    if rows is None:
        assert state is not None
        return ReconcileLine(
            instrument=instrument,
            row_numbers=(),
            flag=ReconcileFlag.NOT_IN_HOLDINGS,
            rebuilt_quantity=held,
            snapshot_quantity=None,
            quantity_difference=None,
            rebuilt_cost=state.average_cost_trading,
            snapshot_cost=None,
            value_difference_pct=None,
        )
    quantity, value = _snapshot_figures(rows)
    if held is None or state is None:
        return ReconcileLine(
            instrument=instrument,
            row_numbers=numbers,
            flag=ReconcileFlag.HELD_WITHOUT_HISTORY,
            rebuilt_quantity=None,
            snapshot_quantity=quantity,
            quantity_difference=None,
            rebuilt_cost=None,
            snapshot_cost=value,
            value_difference_pct=None,
        )
    difference = held - quantity
    cost = state.average_cost_trading
    fee_exclusive_state = (
        None
        if fee_exclusive_rebuilt is None
        else fee_exclusive_rebuilt.position_on(instrument, as_of)
    )
    fee_exclusive_cost = (
        None
        if fee_exclusive_state is None
        else fee_exclusive_state.average_cost_trading
    )

    def line(
        flag: ReconcileFlag,
        pct: Decimal | None = None,
        fee_basis: ReconcileFeeBasis | None = None,
    ) -> ReconcileLine:
        return ReconcileLine(
            instrument=instrument,
            row_numbers=numbers,
            flag=flag,
            rebuilt_quantity=held,
            snapshot_quantity=quantity,
            quantity_difference=difference,
            rebuilt_cost=cost,
            snapshot_cost=value,
            value_difference_pct=pct,
            fee_exclusive_cost=fee_exclusive_cost,
            fee_basis=fee_basis,
        )

    if abs(difference) > tolerance.quantity:
        return line(ReconcileFlag.QUANTITY_DIFFERENCE)
    if isinstance(value, Unavailable):
        return line(ReconcileFlag.COST_UNAVAILABLE)
    primary_valid = isinstance(cost, Amount) and cost.currency == value.currency
    alternate_valid = (
        isinstance(fee_exclusive_cost, Amount)
        and fee_exclusive_cost.currency == value.currency
    )
    if not primary_valid and not alternate_valid:
        return line(ReconcileFlag.COST_UNAVAILABLE)
    if primary_valid and value.value == 0:
        assert isinstance(cost, Amount)
        pct = Decimal(0) if cost.value == 0 else None
    elif primary_valid:
        assert isinstance(cost, Amount)
        pct = (cost.value - value.value) * _PERCENT / value.value
    else:
        pct = None
    primary_matches = pct is not None and abs(pct) <= tolerance.value_pct
    alternate_pct: Decimal | None = None
    alternate_matches = False
    if alternate_valid:
        assert isinstance(fee_exclusive_cost, Amount)
        if value.value == 0:
            alternate_pct = Decimal(0) if fee_exclusive_cost.value == 0 else None
        else:
            alternate_pct = (
                (fee_exclusive_cost.value - value.value) * _PERCENT / value.value
            )
        alternate_matches = (
            alternate_pct is not None and abs(alternate_pct) <= tolerance.value_pct
        )

    fee_basis = None
    if primary_matches and alternate_matches:
        fee_basis = ReconcileFeeBasis.EITHER
    elif primary_matches:
        fee_basis = ReconcileFeeBasis.FEES_INCLUDED
    elif alternate_matches:
        fee_basis = ReconcileFeeBasis.FEES_EXCLUDED

    if fee_basis is not None:
        return line(ReconcileFlag.MATCH, pct, fee_basis)
    if not primary_valid:
        return line(ReconcileFlag.COST_UNAVAILABLE, pct)
    if pct is None or abs(pct) > tolerance.value_pct:
        return line(ReconcileFlag.VALUE_DIFFERENCE, pct)
    return line(ReconcileFlag.MATCH, pct)


def reconcile(
    holdings: Sequence[HoldingFigure],
    rebuilt: Rebuild,
    as_of: date,
    tolerance: Tolerance,
    fee_exclusive_rebuilt: Rebuild | None = None,
) -> tuple[ReconcileLine, ...]:
    """Compare the rebuild at the end of `as_of` with a snapshot's holding rows, always
    by the average book (research R12). Cash is never compared."""
    with localcontext(CONTEXT):
        rows: dict[Identity, list[HoldingFigure]] = {}
        lines: list[ReconcileLine] = []
        for holding in holdings:
            if holding.instrument is None:
                lines.append(
                    ReconcileLine(
                        instrument=None,
                        row_numbers=(holding.row_number,),
                        flag=ReconcileFlag.INSTRUMENT_UNRESOLVED,
                        rebuilt_quantity=None,
                        snapshot_quantity=holding.quantity,
                        quantity_difference=None,
                        rebuilt_cost=None,
                        snapshot_cost=Amount(
                            holding.quantity * holding.avg_cost.value,
                            holding.avg_cost.currency,
                        ),
                        value_difference_pct=None,
                        name=holding.name,
                    )
                )
            else:
                rows.setdefault(holding.instrument, []).append(holding)
        for instrument, found in rows.items():
            lines.append(
                _compare(
                    instrument,
                    found,
                    rebuilt,
                    as_of,
                    tolerance,
                    fee_exclusive_rebuilt,
                )
            )
        for state in rebuilt.positions_on(as_of):
            if state.instrument not in rows:
                lines.append(
                    _compare(
                        state.instrument,
                        None,
                        rebuilt,
                        as_of,
                        tolerance,
                        fee_exclusive_rebuilt,
                    )
                )

    def order(
        line: ReconcileLine,
    ) -> tuple[bool, int, tuple[str, ...], tuple[int, ...]]:
        key = identity_key(line.instrument) if line.instrument is not None else ()
        return (
            line.flag is ReconcileFlag.MATCH,
            _ORDER[line.flag],
            key,
            line.row_numbers,
        )

    return tuple(sorted(lines, key=order))
