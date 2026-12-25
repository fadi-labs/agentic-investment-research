"""Rebuild one account's positions, cash, lots and realised results from its ledger.

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging. The
method and the cost allocations come in as values, so nothing here is a business value.
The rules are in specs/015-ledger-rebuild-cost-basis (research R1 to R13).

Nothing is stored. A rebuild is a function of the stored rows, their instrument links and
the settings, so it can be repeated at any time (REQ-006).
"""

from bisect import bisect_right
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from enum import StrEnum

from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    FxDirection,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)

# Exact decimal arithmetic at a fixed precision, rounded half to even, with traps. The
# same as `domain/market/technicals.py` (spec 013, research R8). Nothing is rounded except the
# one quotient that moves (research R3)
_PRECISION = 34  # not a setting: decimal digits of the arithmetic (research R3)
CONTEXT = Context(
    prec=_PRECISION,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)


def _refuse(name: str, expected: str) -> ValueError:
    # Never the value: it can be a holding, a quantity or an amount
    return ValueError(f"{name} must be {expected}")


class CostBasisMethod(StrEnum):
    AVERAGE = "average"
    FIFO = "fifo"


class NotAppliedReason(StrEnum):
    """Why a row was not fully applied. Declared in the order `status` counts them."""

    CORPORATE_ACTION = "corporate_action"
    UNCLASSIFIED = "unclassified"
    INSTRUMENT_UNRESOLVED = "instrument_unresolved"
    UNPAIRED_REVERSAL = "unpaired_reversal"
    UNPAIRED_CANCELLATION = "unpaired_cancellation"
    ALLOCATION_MISSING = "allocation_missing"
    ALLOCATION_INCOMPLETE = "allocation_incomplete"
    COST_UNKNOWN = "cost_unknown"
    TRANSFERRED_OUT = "transferred_out"
    HISTORY_INCOMPLETE = "history_incomplete"
    FX_RATE_MISSING = "fx_rate_missing"
    CURRENCY_CHANGED = "currency_changed"
    MIXED_CURRENCY = "mixed_currency"
    QUANTITY_MISSING = "quantity_missing"


@dataclass(frozen=True)
class Unavailable:
    """A figure that cannot be known, with why. Never a number with a flag (R10)."""

    reason: NotAppliedReason

    def __post_init__(self) -> None:
        if not isinstance(self.reason, NotAppliedReason):
            raise _refuse("reason", "a not-applied reason")


type Figure = Amount | Unavailable


def identity_key(identity: Identity) -> tuple[str, str, str]:
    """The order of instruments everywhere: ISIN, exchange (none first), currency."""
    return identity.isin, identity.mic or "", identity.currency


@dataclass(frozen=True)
class LedgerEntry:
    """One stored transaction as the rebuild reads it, with its instrument link."""

    row: TransactionRow
    instrument: Identity | None = None
    # The link's reason. Both are None for a row with no instrument field
    unresolved: Unresolved | None = None

    def __post_init__(self) -> None:
        if self.instrument is not None and self.unresolved is not None:
            raise _refuse("instrument and unresolved", "never both set")


@dataclass(frozen=True)
class CostAllocation:
    """One entry of `cost_allocations.yaml`, as a value."""

    position: int  # in the file, from 1
    isin: str  # the redemption shares
    original_isin: str  # the line whose cost is split
    on: date  # the trade date the redemption shares came in
    fraction: Decimal

    def __post_init__(self) -> None:
        if not (Decimal(0) < self.fraction < Decimal(1)):
            raise _refuse("fraction", "above 0 and below 1")


@dataclass(frozen=True)
class RebuildConfig:
    method: CostBasisMethod
    allocations: tuple[CostAllocation, ...] = ()


@dataclass(frozen=True)
class Lot:
    """One purchase, or one block of shares received (REQ-012)."""

    instrument: Identity
    source: str  # `dedup_key` of the row it came from; a carried lot keeps its first
    trade_date: date  # the original purchase date, also after an event
    quantity: Decimal
    price: Amount | None
    fees: Amount | None
    fx_rate: Decimal | None
    fx_direction: FxDirection | None
    amount: Amount
    cost_trading: Figure  # the cost of the lot as acquired
    cost_settlement: Figure
    remaining_quantity: Decimal  # in today's shares
    remaining_cost_trading: Figure  # the lot book's cost of the remaining shares
    remaining_cost_settlement: Figure

    def __post_init__(self) -> None:
        if self.remaining_quantity < 0:
            raise _refuse("remaining_quantity", "0 or more")


@dataclass(frozen=True)
class PositionState:
    """One instrument at the end of one date. `cost_*` follow the configured method;
    `average_cost_trading` is always the average book's total cost."""

    instrument: Identity
    on: date
    quantity: Decimal
    cost_trading: Figure
    cost_settlement: Figure
    average_cost_trading: Figure


@dataclass(frozen=True)
class CashBalance:
    currency: str
    on: date
    balance: Decimal


@dataclass(frozen=True)
class RealisedResult:
    """What a sale or a redemption gave, net of fees, less the cost that left."""

    instrument: Identity
    source: str  # the sale's `dedup_key`; for a redemption, the cash row's
    trade_date: date
    quantity: Decimal  # shares that left
    proceeds_trading: Figure  # net of fees
    proceeds_settlement: Figure
    cost_trading: Figure  # the cost that left, by the method
    cost_settlement: Figure
    result_trading: Figure
    result_settlement: Figure
    method: CostBasisMethod


@dataclass(frozen=True)
class NotAppliedRow:
    source: str  # `dedup_key`
    type: TransactionType
    trade_date: date
    reason: NotAppliedReason


@dataclass(frozen=True)
class AllocationGap:
    """An event that needs a cost allocation entry (`allocation_missing`)."""

    isin: str  # the redemption shares
    original_isin: str | None  # None when the original line is unknown
    on: date
    # Two or more incoming lines of the event have no entry: one carries on (REQ-011)
    several: bool = False


@dataclass(frozen=True)
class IncompleteAllocation:
    """An event whose entries for one original line do not sum to 1
    (`allocation_incomplete`)."""

    original_isin: str
    on: date
    total: Decimal  # the sum of the fractions entered for that line


@dataclass(frozen=True)
class CostLeft:
    """Cost that left a position without a sale and without carrying over (US5-AS1):
    a move out, shares an event or a split asked for that were not held."""

    source: str  # the row's `dedup_key`
    instrument: Identity
    on: date
    reason: NotAppliedReason  # `transferred_out` or `history_incomplete`
    cost_trading: Figure
    cost_settlement: Figure


@dataclass(frozen=True)
class Move:
    """Shares that arrived from outside, or left to outside, without a corporate event,
    redemption, split or spin-off (spec 034, data-model.md "Move")."""

    source: str  # the row's `dedup_key`
    instrument: Identity
    on: date
    quantity: Decimal  # the shares applied, above 0
    incoming: bool


@dataclass(frozen=True)
class Rebuild:
    """The result of `rebuild(entries, config, until)`."""

    method: CostBasisMethod
    until: date
    lots: tuple[Lot, ...]
    realised: tuple[RealisedResult, ...]
    not_applied: tuple[NotAppliedRow, ...]
    allocation_gaps: tuple[AllocationGap, ...]
    used_allocations: frozenset[int]  # entry positions that matched an event
    applied_to_cash: tuple[str, ...]  # `dedup_key`s, for the cash property
    incomplete_allocations: tuple[IncompleteAllocation, ...] = ()
    cost_left: tuple[CostLeft, ...] = ()  # in application order
    # The end-of-date figure on each date it changed (research R11)
    position_timeline: Mapping[Identity, tuple[PositionState, ...]] = field(
        default_factory=dict
    )
    cash_timeline: Mapping[str, tuple[CashBalance, ...]] = field(default_factory=dict)
    # The `dedup_key`s of the rows the pairing pre-pass applied to cash only: the paired
    # and the unpaired cancellations (spec 016, research R9)
    cash_only: frozenset[str] = frozenset()
    moves: tuple[Move, ...] = ()  # in application order

    def position_on(self, instrument: Identity, day: date) -> PositionState | None:
        """The last change on or before `day`; None before the first (US1.6)."""
        timeline = self.position_timeline.get(instrument, ())
        found = bisect_right(timeline, day, key=lambda state: state.on)
        return timeline[found - 1] if found else None

    def positions_on(self, day: date) -> tuple[PositionState, ...]:
        """The positions with shares at the end of `day`, sorted by identity."""
        states = (self.position_on(i, day) for i in self.position_timeline)
        return tuple(
            sorted(
                (s for s in states if s is not None and s.quantity > 0),
                key=lambda s: identity_key(s.instrument),
            )
        )

    def cash_on(self, day: date) -> tuple[CashBalance, ...]:
        """The balance of each currency at the end of `day`, sorted by currency. Before
        the first row it is empty, which means 0."""
        balances = []
        for currency in sorted(self.cash_timeline):
            timeline = self.cash_timeline[currency]
            found = bisect_right(timeline, day, key=lambda balance: balance.on)
            if found:
                balances.append(timeline[found - 1])
        return tuple(balances)


# The rebuild (research R2 to R13)

# Sums and differences are exact, so that quantities and costs add up to the digit. Only
# a product or a quotient rounds, and it is always the part that moves (research R3)
EXACT = Context(
    prec=1000,  # not a setting: wide enough that no sum or difference rounds
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)
_ZERO = Decimal(0)
# The order within a date (research R5)
_PHASE_IN, _PHASE_EVENT, _PHASE_OUT = 1, 2, 3  # not a setting: the order within a date

_SHARE_TYPES = frozenset(
    {
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.TRANSFER_IN,
        TransactionType.TRANSFER_OUT,
        TransactionType.SPLIT,
    }
)


def _plus(a: Decimal, b: Decimal) -> Decimal:
    return EXACT.add(a, b)


def _minus(a: Decimal, b: Decimal) -> Decimal:
    return EXACT.subtract(a, b)


def _times(a: Decimal, b: Decimal) -> Decimal:
    return CONTEXT.multiply(a, b)


def _over(value: Decimal, numerator: Decimal, denominator: Decimal) -> Decimal:
    """`value × numerator ÷ denominator`: the one place a quotient is taken."""
    if numerator == denominator:
        return value
    return CONTEXT.divide(CONTEXT.multiply(value, numerator), denominator)


def _add(a: Figure, b: Figure) -> Figure:
    if isinstance(a, Unavailable):
        return a
    if isinstance(b, Unavailable):
        return b
    if a.currency != b.currency:
        # A zero has no currency of its own to speak of: nothing was held or taken
        if a.value == 0:
            return b
        if b.value == 0:
            return a
        return Unavailable(NotAppliedReason.MIXED_CURRENCY)
    return Amount(_plus(a.value, b.value), a.currency)


def _sub(a: Figure, b: Figure) -> Figure:
    if isinstance(a, Unavailable):
        return a
    if isinstance(b, Unavailable):
        return b
    if a.currency != b.currency:
        if b.value == 0:
            return a
        if a.value == 0:
            return Amount(EXACT.minus(b.value), b.currency)
        return Unavailable(NotAppliedReason.MIXED_CURRENCY)
    return Amount(_minus(a.value, b.value), a.currency)


def _scaled(figure: Figure, numerator: Decimal, denominator: Decimal) -> Figure:
    if isinstance(figure, Unavailable):
        return figure
    return Amount(_over(figure.value, numerator, denominator), figure.currency)


def _fraction_of(figure: Figure, fraction: Decimal) -> Figure:
    if isinstance(figure, Unavailable):
        return figure
    return Amount(_times(figure.value, fraction), figure.currency)


def _sum(figures: Sequence[Figure]) -> Figure | None:
    """The figures added in order, as `_add` would: the first one that is unavailable,
    or that cannot be added across currencies, is the answer. A loop of its own, because
    `fifo` adds every open lot at the end of each date."""
    total = _ZERO
    currency: str | None = None
    for figure in figures:
        if isinstance(figure, Unavailable):
            return figure
        if currency is None or total == 0:
            currency = figure.currency
        elif figure.currency != currency:
            if figure.value == 0:
                continue
            return Unavailable(NotAppliedReason.MIXED_CURRENCY)
        total = _plus(total, figure.value)
    return None if currency is None else Amount(total, currency)


def _spread(total: Decimal, weights: Sequence[Decimal]) -> list[Decimal]:
    """Share `total` in proportion to the weights. Every part but the last is a quotient;
    the last takes the remainder, so that the parts add up exactly."""
    if len(weights) == 1:
        return [total]
    whole = _ZERO
    for weight in weights:
        whole = _plus(whole, weight)
    parts: list[Decimal] = []
    given = _ZERO
    for weight in weights[:-1]:
        part = _over(total, weight, whole)
        parts.append(part)
        given = _plus(given, part)
    parts.append(_minus(total, given))
    return parts


def _zeroed(figure: Figure) -> Figure:
    return Amount(_ZERO, figure.currency) if isinstance(figure, Amount) else figure


@dataclass
class _Lot:
    instrument: Identity
    source: str
    trade_date: date
    quantity: Decimal
    price: Amount | None
    fees: Amount | None
    fx_rate: Decimal | None
    fx_direction: FxDirection | None
    amount: Amount
    cost_trading: Figure
    cost_settlement: Figure
    remaining_quantity: Decimal
    remaining_trading: Figure
    remaining_settlement: Figure

    def close(self) -> None:
        self.remaining_quantity = _ZERO
        self.remaining_trading = _zeroed(self.remaining_trading)
        self.remaining_settlement = _zeroed(self.remaining_settlement)

    def frozen(self) -> Lot:
        return Lot(
            instrument=self.instrument,
            source=self.source,
            trade_date=self.trade_date,
            quantity=self.quantity,
            price=self.price,
            fees=self.fees,
            fx_rate=self.fx_rate,
            fx_direction=self.fx_direction,
            amount=self.amount,
            cost_trading=self.cost_trading,
            cost_settlement=self.cost_settlement,
            remaining_quantity=self.remaining_quantity,
            remaining_cost_trading=self.remaining_trading,
            remaining_cost_settlement=self.remaining_settlement,
        )


@dataclass
class _Book:
    """What is held of one instrument: the average book and the lot book."""

    instrument: Identity
    quantity: Decimal = _ZERO
    avg_trading: Figure = field(default_factory=lambda: Amount(_ZERO, ""))
    avg_settlement: Figure = field(default_factory=lambda: Amount(_ZERO, ""))
    lots: deque[_Lot] = field(default_factory=deque)
    trading_currency: str = ""
    settlement_currency: str = ""

    def __post_init__(self) -> None:
        self.trading_currency = self.instrument.currency
        self.settlement_currency = self.instrument.currency
        self.reset()

    def reset(self) -> None:
        """A position that closes forgets its average (research R10)."""
        self.quantity = _ZERO
        self.avg_trading = Amount(_ZERO, self.trading_currency)
        self.avg_settlement = Amount(_ZERO, self.settlement_currency)
        self.lots.clear()

    def receive(
        self,
        lots: Sequence[_Lot],
        quantity: Decimal,
        trading: Figure,
        settlement: Figure,
    ) -> None:
        """Take lots, their shares and the average book's cost. The lots stay in
        trade-date order, oldest first."""
        if self.quantity == 0:
            self.avg_trading, self.avg_settlement = trading, settlement
        else:
            self.avg_trading = _add(self.avg_trading, trading)
            self.avg_settlement = _add(self.avg_settlement, settlement)
        if isinstance(trading, Amount):
            self.trading_currency = trading.currency
        if isinstance(settlement, Amount):
            self.settlement_currency = settlement.currency
        self.quantity = _plus(self.quantity, quantity)
        last = self.lots[-1].trade_date if self.lots else None
        self.lots.extend(lots)
        if len(lots) > 1 or (last is not None and lots[0].trade_date < last):
            self.lots = deque(sorted(self.lots, key=lambda lot: lot.trade_date))


@dataclass
class _Piece:
    """Shares taken from one lot, with the cost that left with them."""

    lot: _Lot
    quantity: Decimal
    trading: Figure
    settlement: Figure


@dataclass
class _Taken:
    quantity: Decimal  # what was taken, never more than held
    wanted: Decimal
    pieces: list[_Piece]
    avg_trading: Figure
    avg_settlement: Figure

    @property
    def short(self) -> bool:
        return self.quantity < self.wanted


@dataclass
class _Pool:
    """What an event takes out of one instrument, to carry to the incoming shares."""

    pieces: list[_Piece] = field(default_factory=list)
    avg_trading: Figure | None = None
    avg_settlement: Figure | None = None
    short: bool = False

    def add(self, taken: _Taken) -> None:
        self.pieces.extend(taken.pieces)
        self.short = self.short or taken.short
        if self.avg_trading is None or self.avg_settlement is None:
            self.avg_trading, self.avg_settlement = (
                taken.avg_trading,
                taken.avg_settlement,
            )
        else:
            self.avg_trading = _add(self.avg_trading, taken.avg_trading)
            self.avg_settlement = _add(self.avg_settlement, taken.avg_settlement)


@dataclass
class _Share:
    """The part of one carried lot that goes to one incoming instrument."""

    piece: _Piece
    trading: Figure
    settlement: Figure


@dataclass
class _Operation:
    on: date
    phase: int
    key: str
    kind: str  # buy, sell, move_in, move_out, event, split, redeem, spin_off
    entries: tuple[LedgerEntry, ...]
    second: LedgerEntry | None = None  # the cash row of a redemption


class _Rebuilder:
    def __init__(
        self, entries: Sequence[LedgerEntry], config: RebuildConfig, until: date
    ) -> None:
        self._config = config
        self._until = until
        self._entries = sorted(entries, key=lambda e: e.row.dedup_key)
        self._books: dict[Identity, _Book] = {}
        self._all_lots: list[_Lot] = []
        self._listed: set[tuple[str, TransactionType, date, NotAppliedReason]] = set()
        self._realised: list[RealisedResult] = []
        self._left: list[CostLeft] = []
        self._moves: list[Move] = []
        self._gaps: set[AllocationGap] = set()
        self._incomplete: set[IncompleteAllocation] = set()
        self._used: set[int] = set()
        self._touched: set[Identity] = set()
        self._positions: dict[Identity, list[PositionState]] = {}
        self._redeemed: dict[Identity, list[date]] = {}

    def run(self) -> Rebuild:
        live = [e for e in self._entries if e.row.trade_date <= self._until]
        cash_only = self._pair_cancellations()
        redemptions = self._find_redemptions(cash_only)
        operations = self._classify(live, cash_only, redemptions)
        operations.sort(key=lambda o: (o.on, o.phase, o.key))
        self._apply_all(operations)
        applied, cash = self._cash(live, redemptions)
        lots = sorted(
            (lot.frozen() for lot in self._all_lots),
            key=lambda lot: (identity_key(lot.instrument), lot.trade_date, lot.source),
        )
        not_applied = sorted(
            (
                NotAppliedRow(source, kind, on, reason)
                for source, kind, on, reason in self._listed
            ),
            key=lambda r: (r.trade_date, r.source, r.reason.value),
        )
        gaps = sorted(self._gaps, key=lambda g: (g.on, g.isin, g.original_isin or ""))
        return Rebuild(
            method=self._config.method,
            until=self._until,
            lots=tuple(lots),
            realised=tuple(self._realised),
            not_applied=tuple(not_applied),
            allocation_gaps=tuple(gaps),
            incomplete_allocations=tuple(
                sorted(self._incomplete, key=lambda g: (g.on, g.original_isin))
            ),
            cost_left=tuple(self._left),
            used_allocations=frozenset(self._used),
            applied_to_cash=tuple(sorted(applied)),
            position_timeline={
                identity: tuple(states)
                for identity, states in sorted(
                    self._positions.items(), key=lambda item: identity_key(item[0])
                )
            },
            cash_timeline=cash,
            cash_only=frozenset(cash_only),
            moves=tuple(self._moves),
        )

    # Pre-passes over the whole ledger

    def _pair_cancellations(self) -> dict[str, NotAppliedReason | None]:
        """Rows that count in cash only: the paired cancellations (None) and the
        unpaired ones, with their reason (research R6)."""
        type Group = tuple[TransactionType, tuple[str, ...]]
        originals: dict[Group, list[LedgerEntry]] = {}
        reversals: dict[Group, list[LedgerEntry]] = {}
        cash_only: dict[str, NotAppliedReason | None] = {}
        for entry in self._entries:
            row = entry.row
            if row.reversal:
                reason = NotAppliedReason.UNPAIRED_REVERSAL
                groups = reversals
            elif row.cancelled_on is not None:
                reason = NotAppliedReason.UNPAIRED_CANCELLATION
                groups = originals
            else:
                continue
            cash_only[row.dedup_key] = reason  # until it is paired
            if row.pair_ref is not None:
                groups.setdefault((row.type, row.pair_ref), []).append(entry)
        for group, first in originals.items():
            for left, right in zip(first, reversals.get(group, []), strict=False):
                cash_only[left.row.dedup_key] = None
                cash_only[right.row.dedup_key] = None
        return cash_only

    def _find_redemptions(
        self, cash_only: Mapping[str, NotAppliedReason | None]
    ) -> dict[str, tuple[LedgerEntry, LedgerEntry]]:
        """The `transfer_out` and `corporate_action` pair of one instrument, date and
        non-zero amount, by the cash row's key (research R8)."""
        type Key = tuple[Identity, date, Decimal, str]
        outs: dict[Key, list[LedgerEntry]] = {}
        cash_rows: dict[Key, list[LedgerEntry]] = {}
        for entry in self._entries:
            row = entry.row
            if (
                entry.instrument is None
                or row.dedup_key in cash_only
                or row.amount.value == 0
            ):
                continue
            key = (
                entry.instrument,
                row.trade_date,
                row.amount.value,
                row.amount.currency,
            )
            if row.type is TransactionType.TRANSFER_OUT and row.quantity is not None:
                outs.setdefault(key, []).append(entry)
            elif row.type is TransactionType.CORPORATE_ACTION:
                cash_rows.setdefault(key, []).append(entry)
        found: dict[str, tuple[LedgerEntry, LedgerEntry]] = {}
        for key, sent in outs.items():
            for out, cash_row in zip(sent, cash_rows.get(key, []), strict=False):
                found[cash_row.row.dedup_key] = (out, cash_row)
                assert out.instrument is not None
                self._redeemed.setdefault(out.instrument, []).append(key[1])
        return found

    def _classify(
        self,
        live: Sequence[LedgerEntry],
        cash_only: Mapping[str, NotAppliedReason | None],
        redemptions: Mapping[str, tuple[LedgerEntry, LedgerEntry]],
    ) -> list[_Operation]:
        operations: list[_Operation] = []
        out_keys = {out.row.dedup_key for out, _ in redemptions.values()}
        transfers: dict[date, tuple[list[LedgerEntry], list[LedgerEntry]]] = {}
        for entry in live:
            row = entry.row
            key = row.dedup_key
            if key in cash_only:
                reason = cash_only[key]
                if reason is not None:
                    self._list(entry, reason)
                continue
            if key in out_keys:
                continue
            if key in redemptions:
                out, cash_row = redemptions[key]
                operations.append(
                    _Operation(
                        row.trade_date,
                        _PHASE_OUT,
                        out.row.dedup_key,
                        "redeem",
                        (out,),
                        cash_row,
                    )
                )
                continue
            if row.type is TransactionType.CORPORATE_ACTION:
                if self._is_spin_off(entry):
                    if entry.instrument is None:
                        # REQ-004: only the unresolved link is listed
                        self._list(entry, NotAppliedReason.INSTRUMENT_UNRESOLVED)
                        continue
                    operations.append(
                        _Operation(
                            row.trade_date, _PHASE_EVENT, key, "spin_off", (entry,)
                        )
                    )
                else:
                    self._list(entry, NotAppliedReason.CORPORATE_ACTION)
                continue
            if row.type is TransactionType.UNCLASSIFIED:
                self._list(entry, NotAppliedReason.UNCLASSIFIED)
                continue
            if row.type not in _SHARE_TYPES:
                continue
            if entry.instrument is None:
                self._list(entry, NotAppliedReason.INSTRUMENT_UNRESOLVED)
                continue
            if row.quantity is None:
                self._list(entry, NotAppliedReason.QUANTITY_MISSING)
                continue
            if row.type is TransactionType.BUY:
                operations.append(
                    _Operation(row.trade_date, _PHASE_IN, key, "buy", (entry,))
                )
            elif row.type is TransactionType.SELL:
                operations.append(
                    _Operation(row.trade_date, _PHASE_OUT, key, "sell", (entry,))
                )
            elif row.type is TransactionType.SPLIT:
                operations.append(
                    _Operation(row.trade_date, _PHASE_EVENT, key, "split", (entry,))
                )
            elif row.amount.value == 0:
                ins, outs = transfers.setdefault(row.trade_date, ([], []))
                (ins if row.type is TransactionType.TRANSFER_IN else outs).append(entry)
            else:
                operations.append(self._move(entry))
        for on, (ins, outs) in transfers.items():
            if ins and outs:
                operations.append(
                    _Operation(on, _PHASE_EVENT, "", "event", (*outs, *ins))
                )
            else:
                operations.extend(self._move(entry) for entry in (*ins, *outs))
        return operations

    @staticmethod
    def _is_spin_off(entry: LedgerEntry) -> bool:
        """A `corporate_action` row with a positive quantity and no cash that is not
        part of a redemption: shares received in a spin-off (REQ-024). The shape is
        checked whether or not the instrument is resolved (REQ-004)."""
        row = entry.row
        return row.quantity is not None and row.quantity > 0 and row.amount.value == 0

    @staticmethod
    def _move(entry: LedgerEntry) -> _Operation:
        incoming = entry.row.type is TransactionType.TRANSFER_IN
        return _Operation(
            entry.row.trade_date,
            _PHASE_IN if incoming else _PHASE_OUT,
            entry.row.dedup_key,
            "move_in" if incoming else "move_out",
            (entry,),
        )

    def _cash(
        self,
        live: Sequence[LedgerEntry],
        redemptions: Mapping[str, tuple[LedgerEntry, LedgerEntry]],
    ) -> tuple[list[str], dict[str, tuple[CashBalance, ...]]]:
        """Cash per currency. Every row counts its amount, except the `transfer_out` of a
        redemption, whose cash is the `corporate_action` row's (research R8)."""
        skipped = {out.row.dedup_key for out, _ in redemptions.values()}
        balances: dict[str, Decimal] = {}
        timeline: dict[str, list[CashBalance]] = {}
        applied: list[str] = []
        by_date: dict[date, list[TransactionRow]] = {}
        for entry in live:
            if entry.row.dedup_key not in skipped:
                by_date.setdefault(entry.row.trade_date, []).append(entry.row)
        for on in sorted(by_date):
            touched: set[str] = set()
            for row in by_date[on]:
                currency = row.amount.currency
                balances[currency] = _plus(
                    balances.get(currency, _ZERO), row.amount.value
                )
                touched.add(currency)
                applied.append(row.dedup_key)
            for currency in touched:
                timeline.setdefault(currency, []).append(
                    CashBalance(currency, on, balances[currency])
                )
        return applied, {c: tuple(t) for c, t in sorted(timeline.items())}

    # Listing and timelines

    def _list(self, entry: LedgerEntry, reason: NotAppliedReason) -> None:
        row = entry.row
        self._listed.add((row.dedup_key, row.type, row.trade_date, reason))

    def _book(self, instrument: Identity) -> _Book:
        book = self._books.get(instrument)
        if book is None:
            book = self._books[instrument] = _Book(instrument)
        return book

    def _position(self, book: _Book, on: date) -> PositionState:
        if self._config.method is CostBasisMethod.AVERAGE or book.quantity == 0:
            trading, settlement = book.avg_trading, book.avg_settlement
        else:
            trading = (
                _sum([lot.remaining_trading for lot in book.lots]) or book.avg_trading
            )
            settlement = (
                _sum([lot.remaining_settlement for lot in book.lots])
                or book.avg_settlement
            )
        return PositionState(
            instrument=book.instrument,
            on=on,
            quantity=book.quantity,
            cost_trading=trading,
            cost_settlement=settlement,
            average_cost_trading=book.avg_trading,
        )

    def _flush(self, on: date) -> None:
        for instrument in sorted(self._touched, key=identity_key):
            self._positions.setdefault(instrument, []).append(
                self._position(self._books[instrument], on)
            )
        self._touched.clear()

    def _apply_all(self, operations: Sequence[_Operation]) -> None:
        current: date | None = None
        for operation in operations:
            if current is not None and operation.on != current:
                self._flush(current)
            current = operation.on
            getattr(self, f"_apply_{operation.kind}")(operation)
        if current is not None:
            self._flush(current)

    # Costs (research R9)

    def _to_trading(
        self, value: Decimal, row: TransactionRow, trading: str, settlement: str
    ) -> Figure:
        """A figure in the settlement currency, in the trading currency: by the row's own
        rate and nothing else."""
        if settlement == trading:
            return Amount(value, trading)
        if row.fx_rate is None or row.fx_direction is None or row.fx_rate == 0:
            return Unavailable(NotAppliedReason.FX_RATE_MISSING)
        if row.fx_direction is FxDirection.AMOUNT_PER_PRICE:
            return Amount(CONTEXT.divide(value, row.fx_rate), trading)
        return Amount(_times(value, row.fx_rate), trading)

    def _fees_trading(
        self, row: TransactionRow, trading: str, settlement: str
    ) -> Figure:
        fees = row.fees or row.brokerage
        if fees is None:
            return Amount(_ZERO, trading)
        if fees.currency == trading or fees.value == 0:
            # A fee of 0 needs no conversion, in any currency
            return Amount(fees.value, trading)
        if fees.currency == settlement:
            return self._to_trading(fees.value, row, trading, settlement)
        return Unavailable(NotAppliedReason.FX_RATE_MISSING)

    @staticmethod
    def _currencies(entry: LedgerEntry) -> tuple[str, str]:
        assert entry.instrument is not None
        row = entry.row
        trading = row.price.currency if row.price else entry.instrument.currency
        return trading, row.amount.currency

    def _purchase_cost(self, entry: LedgerEntry) -> tuple[Figure, Figure]:
        row = entry.row
        assert row.quantity is not None
        trading, settlement = self._currencies(entry)
        paid = Amount(EXACT.minus(row.amount.value), settlement)
        if row.price is None:
            return self._to_trading(paid.value, row, trading, settlement), paid
        gross = Amount(_times(abs(row.quantity), row.price.value), trading)
        return _add(gross, self._fees_trading(row, trading, settlement)), paid

    def _proceeds(self, entry: LedgerEntry, quantity: Decimal) -> tuple[Figure, Figure]:
        row = entry.row
        trading, settlement = self._currencies(entry)
        received = Amount(row.amount.value, settlement)
        if row.price is None:
            return self._to_trading(received.value, row, trading, settlement), received
        gross = Amount(_times(quantity, row.price.value), trading)
        return _sub(gross, self._fees_trading(row, trading, settlement)), received

    # Taking shares out of both books

    def _take(self, book: _Book, wanted: Decimal) -> _Taken:
        taken = min(wanted, book.quantity)
        pieces: list[_Piece] = []
        left = taken
        while left > 0:
            lot = book.lots[0]
            if lot.remaining_quantity <= left:
                pieces.append(
                    _Piece(
                        lot,
                        lot.remaining_quantity,
                        lot.remaining_trading,
                        lot.remaining_settlement,
                    )
                )
                left = _minus(left, lot.remaining_quantity)
                lot.close()
                book.lots.popleft()
            else:
                trading = _scaled(lot.remaining_trading, left, lot.remaining_quantity)
                settlement = _scaled(
                    lot.remaining_settlement, left, lot.remaining_quantity
                )
                pieces.append(_Piece(lot, left, trading, settlement))
                lot.remaining_trading = _sub(lot.remaining_trading, trading)
                lot.remaining_settlement = _sub(lot.remaining_settlement, settlement)
                lot.remaining_quantity = _minus(lot.remaining_quantity, left)
                left = _ZERO
        if taken == 0:
            avg_trading: Figure = Amount(_ZERO, book.trading_currency)
            avg_settlement: Figure = Amount(_ZERO, book.settlement_currency)
        elif taken == book.quantity:
            avg_trading, avg_settlement = book.avg_trading, book.avg_settlement
            book.reset()
        else:
            avg_trading = _scaled(book.avg_trading, taken, book.quantity)
            avg_settlement = _scaled(book.avg_settlement, taken, book.quantity)
            book.avg_trading = _sub(book.avg_trading, avg_trading)
            book.avg_settlement = _sub(book.avg_settlement, avg_settlement)
            book.quantity = _minus(book.quantity, taken)
        self._touched.add(book.instrument)
        return _Taken(taken, wanted, pieces, avg_trading, avg_settlement)

    def _cost_left(self, book: _Book, taken: _Taken) -> tuple[Figure, Figure]:
        """The cost that left, by the configured method."""
        if self._config.method is CostBasisMethod.AVERAGE:
            return taken.avg_trading, taken.avg_settlement
        trading = _sum([piece.trading for piece in taken.pieces])
        settlement = _sum([piece.settlement for piece in taken.pieces])
        return (
            trading or Amount(_ZERO, book.trading_currency),
            settlement or Amount(_ZERO, book.settlement_currency),
        )

    @staticmethod
    def _result(proceeds: Figure, cost: Figure, short: bool) -> Figure:
        if short:
            return Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
        if isinstance(cost, Unavailable):
            return cost
        return _sub(proceeds, cost)

    def _realise(
        self,
        instrument: Identity,
        row: TransactionRow,
        listed: LedgerEntry,
        book: _Book,
        taken: _Taken,
        proceeds: tuple[Figure, Figure],
    ) -> None:
        """Record what a sale or redemption gave. `row` is the row the result is
        sourced from, `listed` the one named if shares were missing."""
        cost_trading, cost_settlement = self._cost_left(book, taken)
        if taken.short:
            self._list(listed, NotAppliedReason.HISTORY_INCOMPLETE)
        self._realised.append(
            RealisedResult(
                instrument=instrument,
                source=row.dedup_key,
                trade_date=row.trade_date,
                quantity=taken.quantity,
                proceeds_trading=proceeds[0],
                proceeds_settlement=proceeds[1],
                cost_trading=cost_trading,
                cost_settlement=cost_settlement,
                result_trading=self._result(proceeds[0], cost_trading, taken.short),
                result_settlement=self._result(
                    proceeds[1], cost_settlement, taken.short
                ),
                method=self._config.method,
            )
        )

    # Applying one operation

    def _new_lot(
        self, entry: LedgerEntry, quantity: Decimal, trading: Figure, settlement: Figure
    ) -> _Lot:
        row = entry.row
        assert entry.instrument is not None
        lot = _Lot(
            instrument=entry.instrument,
            source=row.dedup_key,
            trade_date=row.trade_date,
            quantity=quantity,
            price=row.price,
            fees=row.fees or row.brokerage,
            fx_rate=row.fx_rate,
            fx_direction=row.fx_direction,
            amount=row.amount,
            cost_trading=trading,
            cost_settlement=settlement,
            remaining_quantity=quantity,
            remaining_trading=trading,
            remaining_settlement=settlement,
        )
        self._all_lots.append(lot)
        return lot

    def _join(self, book: _Book, lot: _Lot) -> bool:
        """Add a lot to both books. True when its settlement currency is not that of the
        lots held."""
        mixed = isinstance(lot.remaining_settlement, Amount) and any(
            isinstance(held.remaining_settlement, Amount)
            and held.remaining_settlement.currency != lot.remaining_settlement.currency
            for held in book.lots
        )
        book.receive(
            [lot],
            lot.remaining_quantity,
            lot.remaining_trading,
            lot.remaining_settlement,
        )
        self._touched.add(book.instrument)
        return mixed

    def _apply_buy(self, operation: _Operation) -> None:
        (entry,) = operation.entries
        assert entry.instrument is not None and entry.row.quantity is not None
        trading, settlement = self._purchase_cost(entry)
        lot = self._new_lot(entry, abs(entry.row.quantity), trading, settlement)
        if self._join(self._book(entry.instrument), lot):
            self._list(entry, NotAppliedReason.MIXED_CURRENCY)
        if trading == Unavailable(NotAppliedReason.FX_RATE_MISSING):
            self._list(entry, NotAppliedReason.FX_RATE_MISSING)

    def _apply_sell(self, operation: _Operation) -> None:
        (entry,) = operation.entries
        assert entry.instrument is not None and entry.row.quantity is not None
        book = self._book(entry.instrument)
        wanted = abs(entry.row.quantity)
        taken = self._take(book, wanted)
        proceeds = self._proceeds(entry, wanted)
        if proceeds[0] == Unavailable(NotAppliedReason.FX_RATE_MISSING):
            self._list(entry, NotAppliedReason.FX_RATE_MISSING)
        self._realise(entry.instrument, entry.row, entry, book, taken, proceeds)

    def _apply_move_in(self, operation: _Operation) -> None:
        (entry,) = operation.entries
        assert entry.instrument is not None and entry.row.quantity is not None
        if entry.row.amount.value == 0 and self._is_arrival(entry):
            self._apply_arrival(entry)
            return
        unknown = Unavailable(NotAppliedReason.COST_UNKNOWN)
        lot = self._new_lot(entry, abs(entry.row.quantity), unknown, unknown)
        self._join(self._book(entry.instrument), lot)
        self._list(entry, NotAppliedReason.COST_UNKNOWN)
        self._moved(entry, entry.instrument, abs(entry.row.quantity), incoming=True)

    def _moved(
        self,
        entry: LedgerEntry,
        instrument: Identity,
        quantity: Decimal,
        *,
        incoming: bool,
    ) -> None:
        self._moves.append(
            Move(
                entry.row.dedup_key,
                instrument,
                entry.row.trade_date,
                quantity,
                incoming,
            )
        )

    def _leave(
        self,
        entry: LedgerEntry,
        book: _Book,
        taken: _Taken,
        reason: NotAppliedReason,
    ) -> None:
        """Record the cost of shares that left with no result and no carrying over."""
        if taken.quantity == 0:
            return
        trading, settlement = self._cost_left(book, taken)
        self._left.append(
            CostLeft(
                source=entry.row.dedup_key,
                instrument=book.instrument,
                on=entry.row.trade_date,
                reason=reason,
                cost_trading=trading,
                cost_settlement=settlement,
            )
        )

    def _apply_move_out(self, operation: _Operation) -> None:
        (entry,) = operation.entries
        assert entry.instrument is not None and entry.row.quantity is not None
        book = self._book(entry.instrument)
        taken = self._take(book, abs(entry.row.quantity))
        self._leave(entry, book, taken, NotAppliedReason.TRANSFERRED_OUT)
        self._list(entry, NotAppliedReason.TRANSFERRED_OUT)
        if taken.quantity:
            self._moved(entry, entry.instrument, taken.quantity, incoming=False)
        if taken.short:
            self._list(entry, NotAppliedReason.HISTORY_INCOMPLETE)

    def _apply_split(self, operation: _Operation) -> None:
        (entry,) = operation.entries
        assert entry.instrument is not None and entry.row.quantity is not None
        book = self._book(entry.instrument)
        if book.quantity == 0:
            self._list(entry, NotAppliedReason.HISTORY_INCOMPLETE)
            return
        target = _plus(book.quantity, entry.row.quantity)
        if target <= 0:
            # A split never ends a position: rows are missing
            self._list(entry, NotAppliedReason.HISTORY_INCOMPLETE)
            target = _ZERO
        if target == 0:
            held = self._position(book, entry.row.trade_date)
            self._left.append(
                CostLeft(
                    source=entry.row.dedup_key,
                    instrument=book.instrument,
                    on=entry.row.trade_date,
                    reason=NotAppliedReason.HISTORY_INCOMPLETE,
                    cost_trading=held.cost_trading,
                    cost_settlement=held.cost_settlement,
                )
            )
            for lot in book.lots:
                lot.close()
            book.reset()
        else:
            lots = list(book.lots)
            shares = _spread(target, [lot.remaining_quantity for lot in lots])
            for lot, share in zip(lots, shares, strict=True):
                lot.remaining_quantity = share
            book.quantity = target
        self._touched.add(book.instrument)

    def _apply_redeem(self, operation: _Operation) -> None:
        (out,) = operation.entries
        cash_row = operation.second
        assert cash_row is not None and out.instrument is not None
        assert out.row.quantity is not None
        book = self._book(out.instrument)
        taken = self._take(book, abs(out.row.quantity))
        amount = cash_row.row.amount
        trading = out.instrument.currency
        proceeds_trading = self._to_trading(
            amount.value, cash_row.row, trading, amount.currency
        )
        if isinstance(proceeds_trading, Unavailable):
            self._list(cash_row, NotAppliedReason.FX_RATE_MISSING)
        self._realise(
            out.instrument,
            cash_row.row,
            out,
            book,
            taken,
            (proceeds_trading, Amount(amount.value, amount.currency)),
        )

    # Corporate events and redemption shares (research R7, R8)

    def _allocation_for(
        self, instrument: Identity, original_isin: str | None, on: date
    ) -> CostAllocation | None:
        """The entry for the incoming ISIN, the original ISIN and the date. Without an
        original ISIN (shares that arrive alone), the first entry of that ISIN and
        date."""
        for allocation in self._config.allocations:
            if (
                allocation.isin == instrument.isin
                and allocation.on == on
                and (original_isin is None or allocation.original_isin == original_isin)
            ):
                return allocation
        return None

    def _carry(
        self,
        incoming: Identity,
        shares: Sequence[_Share],
        quantity: Decimal,
        source: LedgerEntry,
        avg: tuple[Figure, Figure],
    ) -> list[str]:
        """Give the incoming instrument its carried lots and its average cost. Returns
        the reasons that its cost is limited, if any."""
        reasons: list[NotAppliedReason] = []

        def fitted(trading: Figure) -> Figure:
            # The trading cost is in the outgoing line's currency (R7)
            if isinstance(trading, Amount) and trading.currency != incoming.currency:
                reasons.append(NotAppliedReason.CURRENCY_CHANGED)
                return Unavailable(NotAppliedReason.CURRENCY_CHANGED)
            return trading

        book = self._book(incoming)
        weights = [share.piece.quantity for share in shares]
        lots: list[_Lot] = []
        if shares and any(weight > 0 for weight in weights):
            for share, part in zip(shares, _spread(quantity, weights), strict=True):
                trading, settlement = fitted(share.trading), share.settlement
                lots.append(
                    _Lot(
                        instrument=incoming,
                        source=share.piece.lot.source,
                        trade_date=share.piece.lot.trade_date,
                        quantity=part,
                        price=None,
                        fees=None,
                        fx_rate=None,
                        fx_direction=None,
                        amount=share.piece.lot.amount,
                        cost_trading=trading,
                        cost_settlement=settlement,
                        remaining_quantity=part,
                        remaining_trading=trading,
                        remaining_settlement=settlement,
                    )
                )
        else:
            unknown = Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
            lots.append(
                _Lot(
                    instrument=incoming,
                    source=source.row.dedup_key,
                    trade_date=source.row.trade_date,
                    quantity=quantity,
                    price=None,
                    fees=None,
                    fx_rate=None,
                    fx_direction=None,
                    amount=source.row.amount,
                    cost_trading=unknown,
                    cost_settlement=unknown,
                    remaining_quantity=quantity,
                    remaining_trading=unknown,
                    remaining_settlement=unknown,
                )
            )
            avg = (unknown, unknown)
        self._all_lots.extend(lots)
        book.receive(lots, quantity, fitted(avg[0]), avg[1])
        self._touched.add(incoming)
        return [reason.value for reason in reasons]

    def _apply_event(self, operation: _Operation) -> None:
        outs = [
            e for e in operation.entries if e.row.type is TransactionType.TRANSFER_OUT
        ]
        ins = [
            e for e in operation.entries if e.row.type is TransactionType.TRANSFER_IN
        ]
        on = operation.on
        pools: dict[Identity, _Pool] = {}
        takes: list[tuple[LedgerEntry, _Taken]] = []
        for out in outs:
            assert out.instrument is not None and out.row.quantity is not None
            taken = self._take(self._book(out.instrument), abs(out.row.quantity))
            pools.setdefault(out.instrument, _Pool()).add(taken)
            takes.append((out, taken))
            if taken.short:
                self._list(out, NotAppliedReason.HISTORY_INCOMPLETE)
        # A pool that was short gives its incoming shares no cost, so what it took
        # is cost that left
        for out, taken in takes:
            assert out.instrument is not None
            if pools[out.instrument].short:
                self._leave(
                    out,
                    self._book(out.instrument),
                    taken,
                    NotAppliedReason.HISTORY_INCOMPLETE,
                )
        arrivals: dict[Identity, list[LedgerEntry]] = {}
        for entry in ins:
            assert entry.instrument is not None
            arrivals.setdefault(entry.instrument, []).append(entry)
        pool_order = sorted(pools, key=identity_key)
        arrival_order = sorted(arrivals, key=identity_key)

        # Entries of the cost allocations: the incoming instrument takes its fraction of
        # the original line's carried cost
        # (one incoming line may take fractions from several original lines)
        allocated: dict[Identity, dict[Identity, CostAllocation]] = {}
        for incoming in arrival_order:
            matched: set[str] = set()
            for origin in pool_order:
                if origin.isin in matched:
                    continue
                allocation = self._allocation_for(incoming, origin.isin, on)
                if allocation is not None:
                    matched.add(origin.isin)
                    allocated.setdefault(incoming, {})[origin] = allocation
                    self._used.add(allocation.position)
        rest = [i for i in arrival_order if i not in allocated]
        original_isin = pool_order[0].isin if len(pool_order) == 1 else None
        # Two or more instruments without an entry: the rest cannot be split by guessing
        missing = len(rest) > 1
        # With an entry for every incoming instrument nothing keeps the rest, so the
        # fractions from one original line must sum to exactly 1. With any instrument
        # without an entry they must sum to less than 1: a rest of zero or less is
        # never a number. Whatever the number of instruments without an entry (REQ-007)
        incomplete: dict[Identity, Decimal] = {}
        for origin in pool_order:
            total = _ZERO
            for taken_from in allocated.values():
                if origin in taken_from:
                    total = _plus(total, taken_from[origin].fraction)
            if (total >= 1) if rest else (total != 1):
                incomplete[origin] = total
                self._incomplete.add(IncompleteAllocation(origin.isin, on, total))

        takers = {
            origin: [i for i in arrival_order if origin in allocated.get(i, {})]
            for origin in pool_order
        }
        for incoming in arrival_order:
            entries = arrivals[incoming]
            quantity = _ZERO
            for entry in entries:
                assert entry.row.quantity is not None
                quantity = _plus(quantity, abs(entry.row.quantity))
            shares: list[_Share] = []
            avg_trading: Figure | None = None
            avg_settlement: Figure | None = None
            for origin in pool_order:
                pool = pools[origin]
                fractions = [
                    taken_from[origin].fraction
                    for other, taken_from in allocated.items()
                    if origin in taken_from and other != incoming
                ]
                blocked = NotAppliedReason.ALLOCATION_MISSING
                if origin in incomplete:
                    take: Decimal | None = None
                    blocked = NotAppliedReason.ALLOCATION_INCOMPLETE
                elif incoming in allocated:
                    if origin not in allocated[incoming]:
                        continue
                    take = allocated[incoming][origin].fraction
                    if not rest and incoming == takers[origin][-1]:
                        # Every line has an entry and nothing keeps the rest: the
                        # last one takes what the others leave, so that the parts
                        # add up to the carried cost exactly (research R3)
                        take = _ZERO
                elif missing:
                    take = None
                else:
                    take = _ZERO  # the rest: the carried cost less what others take
                for piece in pool.pieces:
                    trading = piece.trading
                    settlement = piece.settlement
                    if take is None:
                        trading = settlement = Unavailable(blocked)
                    elif take == 0:
                        for fraction in fractions:
                            trading = _sub(
                                trading, _fraction_of(piece.trading, fraction)
                            )
                            settlement = _sub(
                                settlement, _fraction_of(piece.settlement, fraction)
                            )
                    else:
                        trading = _fraction_of(piece.trading, take)
                        settlement = _fraction_of(piece.settlement, take)
                    if pool.short:
                        trading = settlement = Unavailable(
                            NotAppliedReason.HISTORY_INCOMPLETE
                        )
                    shares.append(_Share(piece, trading, settlement))
                assert pool.avg_trading is not None and pool.avg_settlement is not None
                part_t, part_s = pool.avg_trading, pool.avg_settlement
                if take is None:
                    part_t = part_s = Unavailable(blocked)
                elif take == 0:
                    for fraction in fractions:
                        part_t = _sub(part_t, _fraction_of(pool.avg_trading, fraction))
                        part_s = _sub(
                            part_s, _fraction_of(pool.avg_settlement, fraction)
                        )
                else:
                    part_t = _fraction_of(pool.avg_trading, take)
                    part_s = _fraction_of(pool.avg_settlement, take)
                if pool.short:
                    part_t = part_s = Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
                avg_trading = (
                    part_t if avg_trading is None else _add(avg_trading, part_t)
                )
                avg_settlement = (
                    part_s if avg_settlement is None else _add(avg_settlement, part_s)
                )
            zero = Amount(_ZERO, incoming.currency)
            limited = self._carry(
                incoming,
                shares,
                quantity,
                entries[0],
                (avg_trading or zero, avg_settlement or zero),
            )
            for reason in limited:
                for entry in entries:
                    self._list(entry, NotAppliedReason(reason))
            if incomplete:
                for entry in entries:
                    self._list(entry, NotAppliedReason.ALLOCATION_INCOMPLETE)
            if (
                missing
                and incoming in rest
                and incoming.isin not in {p.isin for p in pool_order}
                and any(origin not in incomplete for origin in pool_order)
            ):
                self._gaps.add(
                    AllocationGap(incoming.isin, original_isin, on, several=True)
                )
                for entry in entries:
                    self._list(entry, NotAppliedReason.ALLOCATION_MISSING)

    def _apply_spin_off(self, operation: _Operation) -> None:
        """Shares received in a spin-off arrive alone, like redemption shares (R8)."""
        (entry,) = operation.entries
        self._apply_arrival(entry)

    def _is_arrival(self, entry: LedgerEntry) -> bool:
        """Shares of an instrument that is redeemed on or after this date, arriving alone
        (research R8)."""
        assert entry.instrument is not None
        return any(
            when >= entry.row.trade_date
            for when in self._redeemed.get(entry.instrument, [])
        )

    def _apply_arrival(self, entry: LedgerEntry) -> None:
        """Redemption shares that arrive alone: with an entry they take their fraction
        of the original line's cost, one lot per open lot of it; without one, their cost
        is unavailable and no other line is touched."""
        incoming, row = entry.instrument, entry.row
        assert incoming is not None and row.quantity is not None
        quantity = abs(row.quantity)
        allocation = self._allocation_for(incoming, None, row.trade_date)
        if allocation is None:
            unknown = Unavailable(NotAppliedReason.ALLOCATION_MISSING)
            self._join(
                self._book(incoming), self._new_lot(entry, quantity, unknown, unknown)
            )
            self._list(entry, NotAppliedReason.ALLOCATION_MISSING)
            self._gaps.add(AllocationGap(incoming.isin, None, row.trade_date))
            return
        self._used.add(allocation.position)
        origins = sorted(
            (
                b
                for b in self._books.values()
                if b.instrument.isin == allocation.original_isin and b.quantity > 0
            ),
            key=lambda b: identity_key(b.instrument),
        )
        if not origins:
            unknown = Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
            self._join(
                self._book(incoming), self._new_lot(entry, quantity, unknown, unknown)
            )
            self._list(entry, NotAppliedReason.HISTORY_INCOMPLETE)
            return
        origin = origins[0]
        fraction = allocation.fraction
        shares: list[_Share] = []
        for lot in origin.lots:
            trading = _fraction_of(lot.remaining_trading, fraction)
            settlement = _fraction_of(lot.remaining_settlement, fraction)
            lot.remaining_trading = _sub(lot.remaining_trading, trading)
            lot.remaining_settlement = _sub(lot.remaining_settlement, settlement)
            piece = _Piece(lot, lot.remaining_quantity, trading, settlement)
            shares.append(_Share(piece, trading, settlement))
        avg_trading = _fraction_of(origin.avg_trading, fraction)
        avg_settlement = _fraction_of(origin.avg_settlement, fraction)
        origin.avg_trading = _sub(origin.avg_trading, avg_trading)
        origin.avg_settlement = _sub(origin.avg_settlement, avg_settlement)
        self._touched.add(origin.instrument)
        limited = self._carry(
            incoming, shares, quantity, entry, (avg_trading, avg_settlement)
        )
        for reason in limited:
            self._list(entry, NotAppliedReason(reason))


def rebuild(
    entries: Sequence[LedgerEntry], config: RebuildConfig, until: date
) -> Rebuild:
    """Rebuild an account from its ledger up to and including `until`.

    The same entries and settings always give the same result, in any order of the
    entries. Nothing is stored, logged or guessed: a row that is not fully applied is
    listed with its reason (REQ-005).
    """
    with localcontext(CONTEXT):
        return _Rebuilder(entries, config, until).run()
