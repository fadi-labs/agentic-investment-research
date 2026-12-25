"""Helpers for the tests of the ledger rebuild and the reconciliation (spec 015).

Every instrument, ISIN, quantity, price and amount is made up. A case reads like the
spec: type, date, instrument, quantity, price, fees, amount and FX.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Context, Decimal
from pathlib import Path
from typing import Any

from hypothesis import strategies as st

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
from agentic_investment_research.domain.portfolio.ledger import (
    CostAllocation,
    CostBasisMethod,
    LedgerEntry,
    Rebuild,
    RebuildConfig,
    Unavailable,
    rebuild,
)

CASES = Path(__file__).parent / "fixtures/synthetic/ledger/reference-cases.json"

# Made-up instruments with valid check digits
A = Identity(isin="DK0000000019", mic="XCSE", currency="DKK")
B = Identity(isin="US0000000010", mic="XNAS", currency="USD")
C = Identity(isin="DK0000000027", mic="XCSE", currency="DKK")
D = Identity(isin="DK0000000035", mic="XCSE", currency="DKK")
D2 = Identity(isin="DK0000000043", mic="XCSE", currency="DKK")
E = Identity(isin="DK0000000050", mic="XCSE", currency="DKK")
R = Identity(isin="DK0000000068", mic="XCSE", currency="DKK")
R2 = Identity(isin="DK0000000076", mic="XCSE", currency="DKK")
R3 = Identity(isin="DK0000000100", mic="XCSE", currency="DKK")
M = Identity(isin="DK0000000118", mic="XCSE", currency="DKK")
S = Identity(isin="DK0000000126", mic="XCSE", currency="DKK")
INSTRUMENTS: dict[str, Identity] = {
    "A": A,
    "B": B,
    "C": C,
    "D": D,
    "D2": D2,
    "E": E,
    "R": R,
    "R2": R2,
    "R3": R3,
    "M": M,
    "S": S,
}


def day(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def money(text: str | None) -> Amount | None:
    """`"100 DKK"` as an amount, `None` as none."""
    if text is None:
        return None
    value, currency = text.split()
    return Amount(Decimal(value), currency)


_NUMBER = [0]


def entry(
    type: str,
    on: str | date,
    key: str,
    *,
    instrument: Identity | None = None,
    unresolved: Unresolved | None = None,
    quantity: str | None = None,
    price: str | None = None,
    fees: str | None = None,
    brokerage: str | None = None,
    amount: str = "0 DKK",
    fx: str | None = None,
    direction: FxDirection | None = None,
    reversal: bool = False,
    cancelled_on: str | date | None = None,
    pair_ref: tuple[str, ...] | None = None,
) -> LedgerEntry:
    """One stored transaction with its link. `key` is the `dedup_key`."""
    _NUMBER[0] += 1
    row = TransactionRow(
        row_number=_NUMBER[0],
        dedup_key=key,
        broker_txn_id=None,
        account_ref=None,
        trade_date=day(on),
        settle_date=None,
        booking_date=None,
        type=TransactionType(type),
        reversal=reversal,
        isin=None if instrument is None else instrument.isin,
        ticker=None,
        name=None,
        quantity=None if quantity is None else Decimal(quantity),
        price=money(price),
        fees=money(fees),
        brokerage=money(brokerage),
        cost_basis=None,
        realised_result=None,
        amount=money(amount) or Amount(Decimal(0), "DKK"),
        fx_rate=None if fx is None else Decimal(fx),
        fx_direction=(
            FxDirection.AMOUNT_PER_PRICE
            if fx is not None and direction is None
            else direction
        ),
        cancelled_on=None if cancelled_on is None else day(cancelled_on),
        pair_ref=pair_ref,
        text=None,
    )
    return LedgerEntry(row=row, instrument=instrument, unresolved=unresolved)


def config(
    method: CostBasisMethod | str = CostBasisMethod.AVERAGE,
    allocations: Sequence[CostAllocation] = (),
) -> RebuildConfig:
    return RebuildConfig(CostBasisMethod(method), tuple(allocations))


def build(
    entries: Sequence[LedgerEntry],
    method: CostBasisMethod | str = CostBasisMethod.AVERAGE,
    allocations: Sequence[CostAllocation] = (),
    until: str | date = "2030-12-31",
) -> Rebuild:
    return rebuild(entries, config(method, allocations), day(until))


def reasons(result: Rebuild) -> list[tuple[str, str]]:
    """The not-applied rows as (source, reason) text."""
    return [(row.source, row.reason.value) for row in result.not_applied]


def figure(value: object) -> object:
    """A figure as text, as the reference cases write it: `1029` or `unavailable:x`."""
    if isinstance(value, Unavailable):
        return f"unavailable:{value.reason.value}"
    if isinstance(value, Amount):
        return value.value
    return value


# The reference cases


def load_cases() -> dict[str, dict[str, Any]]:
    return json.loads(CASES.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def case_entries(case: Mapping[str, Any]) -> list[LedgerEntry]:
    entries = []
    for row in case["rows"]:
        name = row.get("instrument")
        entries.append(
            entry(
                row["type"],
                row["date"],
                row["key"],
                instrument=None if name is None else INSTRUMENTS[name],
                quantity=row.get("quantity"),
                price=row.get("price"),
                fees=row.get("fees"),
                brokerage=row.get("brokerage"),
                amount=row.get("amount", "0 DKK"),
                fx=row.get("fx"),
                direction=(
                    None if "direction" not in row else FxDirection(row["direction"])
                ),
                reversal=row.get("reversal", False),
                cancelled_on=row.get("cancelled_on"),
                pair_ref=None if "pair_ref" not in row else tuple(row["pair_ref"]),
            )
        )
    return entries


def case_allocations(case: Mapping[str, Any]) -> list[CostAllocation]:
    return [
        CostAllocation(
            position=number,
            isin=INSTRUMENTS[each["isin"]].isin,
            original_isin=INSTRUMENTS[each["original_isin"]].isin,
            on=day(each["date"]),
            fraction=Decimal(each["fraction"]),
        )
        for number, each in enumerate(case.get("allocations", []), 1)
    ]


def methods_of(case: Mapping[str, Any]) -> list[str]:
    return ["average", "fifo"] if case["method"] == "both" else [case["method"]]


def expected_for(case: Mapping[str, Any], method: str) -> Mapping[str, Any]:
    """The expected values under one method: its own block, else the shared one."""
    blocks = case["expected"]
    return blocks.get(method) or blocks["both"]  # type: ignore[no-any-return]


_EXACT = Context(prec=1000)


def exact_sum(values: Sequence[Decimal]) -> Decimal:
    """A sum with no rounding, as the rebuild keeps its totals."""
    total = Decimal(0)
    for value in values:
        total = _EXACT.add(total, value)
    return total


# Generated ledgers (spec 015, T014). Everything comes from small pools of made-up
# values, so that rows often meet: the same instrument on one date, a sale of more than
# was bought, a split of nothing, a redemption without its arrival

BASE = date(2026, 1, 1)
QUANTITIES = ["1", "2", "2.5", "3", "7", "10", "0.333", "12.5"]
PRICES = ["10", "25.5", "100", "7.77"]
FEES = ["0", "5", "29", "1.25"]
RATES = ["6.5", "6.8", "7"]
SIMPLE_ACTIONS = [
    "buy", "buy", "buy", "sell", "sell", "deposit", "withdrawal", "dividend",
    "interest", "fee", "tax_withheld", "cancelled_buy", "cancelled_sell",
]  # fmt: skip
COMPLEX_ACTIONS = [
    *SIMPLE_ACTIONS, "corporate_action", "unclassified", "split", "move_in",
    "move_out", "event", "event", "event", "redemption", "unpaired", "spin_off",
]  # fmt: skip


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _buy_sell(
    kind: str, key: str, on: date, instrument: Identity, quantity: str,
    price: str, fees: str, rate: str, **extra: Any,
) -> LedgerEntry:  # fmt: skip
    q, p, f = Decimal(quantity), Decimal(price), Decimal(fees)
    trading = instrument.currency
    factor = Decimal(rate) if trading != "DKK" else Decimal(1)
    gross = _cents(q * p * factor)
    amount = -(gross + f) if kind == "buy" else gross - f
    return entry(
        kind, on, key, instrument=instrument,
        quantity=quantity if kind == "buy" else f"-{quantity}",
        price=f"{price} {trading}", fees=f"{fees} DKK", amount=f"{amount} DKK",
        fx=None if trading == "DKK" else rate, **extra,
    )  # fmt: skip


def held_on(entries: Sequence[LedgerEntry], instrument: Identity, on: date) -> Decimal:
    """About what the rows so far leave held of an instrument when an event runs on a
    date. Purchases, incoming shares and splits count up to that date, sales and
    outgoing shares before it (events run before them), cancelled rows never. It is a
    guide for drawing a ledger, not the rebuild."""
    total = Decimal(0)
    for each in entries:
        row = each.row
        if (
            each.instrument != instrument
            or row.quantity is None
            or row.reversal
            or row.cancelled_on is not None
            or row.type not in _SHARE_ROWS
        ):
            continue
        if row.quantity > 0 and row.trade_date <= on:
            total += row.quantity
        elif row.quantity < 0 and row.trade_date < on:
            total += row.quantity
    return max(total, Decimal(0))


_SHARE_ROWS = frozenset(
    {
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.TRANSFER_IN,
        TransactionType.TRANSFER_OUT,
        TransactionType.SPLIT,
    }
)
EVENT_POOL = [A, B, C, D, D2]


TIDY_ACTIONS = [
    "buy", "buy", "buy", "sell", "deposit", "withdrawal", "dividend", "interest",
    "fee", "tax_withheld", "event", "event", "event", "event", "spin_off",
]  # fmt: skip


@st.composite
def ledgers(
    draw: st.DrawFn,
    *,
    simple: bool = False,
    tidy: bool = False,
    max_actions: int = 14,
) -> list[LedgerEntry]:
    """A made-up ledger of one account, rows in any order of dates. With `simple`,
    only buys, sales, cancellations and cash rows: the cost invariants hold exactly.
    With `tidy`, only what a broker could book: sales and events move shares that are
    held, so most figures stay available."""
    actions = SIMPLE_ACTIONS if simple else TIDY_ACTIONS if tidy else COMPLEX_ACTIONS
    entries: list[LedgerEntry] = []

    def next_key() -> str:
        return f"k{len(entries):03}"

    def draw_day(low: int = 0) -> date:
        return BASE + timedelta(days=draw(st.integers(low, 30)))

    def pick(pool: Sequence[Identity]) -> Identity:
        return draw(st.sampled_from(pool))

    for _ in range(draw(st.integers(8 if tidy else 1, max_actions))):
        action = draw(st.sampled_from(actions))
        on = draw_day()
        instrument = pick([A, B, C])
        quantity = draw(st.sampled_from(QUANTITIES))
        price = draw(st.sampled_from(PRICES))
        fees = draw(st.sampled_from(FEES))
        rate = draw(st.sampled_from(RATES))
        amount = f"{draw(st.sampled_from(['12.5', '40', '3']))} DKK"
        if tidy and action == "sell":
            held_now = [i for i in (A, B, C) if held_on(entries, i, on) > 0]
            if not held_now:
                continue
            instrument = pick(held_now)
            quantity = format(held_on(entries, instrument, on) / 2, "f")
        if action in ("buy", "sell"):
            entries.append(
                _buy_sell(
                    action, next_key(), on, instrument, quantity, price, fees, rate
                )
            )
        elif action in ("deposit", "interest"):
            entries.append(entry(action, on, next_key(), amount=amount))
        elif action in ("withdrawal", "fee"):
            entries.append(entry(action, on, next_key(), amount=f"-{amount}"))
        elif action in ("dividend", "tax_withheld"):
            entries.append(
                entry(
                    action,
                    on,
                    next_key(),
                    instrument=instrument,
                    quantity=quantity,
                    amount=amount,
                )
            )
        elif action in ("cancelled_buy", "cancelled_sell"):
            kind = action.removeprefix("cancelled_")
            ref = (f"N{len(entries)}",)
            back = on + timedelta(days=draw(st.integers(0, 5)))
            original = _buy_sell(kind, next_key(), on, instrument, quantity, price, fees, rate, cancelled_on=back, pair_ref=ref)  # fmt: skip
            entries.append(original)
            mirror = _buy_sell(kind, next_key(), back, instrument, quantity, price, fees, rate, reversal=True, cancelled_on=back, pair_ref=ref)  # fmt: skip
            entries.append(
                replace(
                    mirror,
                    row=replace(
                        mirror.row,
                        amount=replace(
                            mirror.row.amount, value=-mirror.row.amount.value
                        ),
                    ),
                )
            )
        elif action == "unpaired":
            entries.append(
                _buy_sell(
                    "buy",
                    next_key(),
                    on,
                    instrument,
                    quantity,
                    price,
                    fees,
                    rate,
                    reversal=draw(st.booleans()),
                    cancelled_on=on,
                    pair_ref=(f"M{len(entries)}",),
                )  # fmt: skip
            )
        elif action in ("corporate_action", "unclassified"):
            entries.append(
                entry(
                    action,
                    on,
                    next_key(),
                    instrument=instrument,
                    quantity=quantity,
                    amount=amount,
                )
            )
        elif action == "split":
            entries.append(
                entry(
                    "split",
                    on,
                    next_key(),
                    instrument=instrument,
                    quantity=draw(st.sampled_from(["-3", "5", "10"])),
                )  # fmt: skip
            )
        elif action in ("move_in", "move_out"):
            cash = draw(st.sampled_from(["0 DKK", "5 DKK"]))
            sign = "" if action == "move_in" else "-"
            entries.append(
                entry(
                    "transfer_in" if action == "move_in" else "transfer_out",
                    on,
                    next_key(),
                    instrument=instrument,
                    quantity=f"{sign}{quantity}",
                    amount=cash,
                )  # fmt: skip
            )
        elif action == "event":
            # Mostly an event that moves what is held: the outgoing quantity is drawn
            # from the position, and the incoming line is of the same currency
            buys = [
                e
                for e in entries
                if e.row.type is TransactionType.BUY
                and e.instrument is not None
                and not e.row.reversal
                and e.row.cancelled_on is None
            ]
            if buys and draw(st.sampled_from([True, True, True, False])):
                bought = draw(st.sampled_from(buys))
                assert bought.instrument is not None
                instrument = bought.instrument
                on = bought.row.trade_date + timedelta(days=draw(st.integers(0, 5)))
                held = held_on(entries, instrument, on)
                if held > 0:
                    share = draw(
                        st.sampled_from([Decimal(1), Decimal(1), Decimal("0.5")])
                    )
                    quantity = format(held * share, "f")
            if tidy and held_on(entries, instrument, on) == 0:
                continue
            same = [i for i in EVENT_POOL if i.currency == instrument.currency]
            into = pick(same if draw(st.sampled_from([True, True, True, False])) else EVENT_POOL)  # fmt: skip
            second = draw(st.sampled_from(QUANTITIES))
            entries.append(entry("transfer_out", on, next_key(), instrument=instrument, quantity=f"-{quantity}"))  # fmt: skip
            entries.append(entry("transfer_in", on, next_key(), instrument=into, quantity=second))  # fmt: skip
            if draw(st.sampled_from([False, False, True])):
                # a second incoming line: a split with a spin-off
                entries.append(entry("transfer_in", on, next_key(), instrument=R, quantity=quantity))  # fmt: skip
        elif action == "spin_off":
            # Shares received with no cash: `corporate_action`, a quantity above 0 and
            # an amount of 0 (REQ-024). They arrive on or after a purchase of the
            # original line, which is what the entry names (see `ledgers_with_entries`)
            held_lines = [i for i in (A, B, C) if held_on(entries, i, on) > 0]
            if tidy and not held_lines:
                continue
            entries.append(entry("corporate_action", on, next_key(), instrument=pick([R, D2, D]), quantity=quantity))  # fmt: skip
        elif action == "redemption":
            later = on + timedelta(days=draw(st.integers(0, 4)))
            cash = f"{draw(st.sampled_from(['600', '1200']))} DKK"
            if draw(st.booleans()):
                entries.append(entry("transfer_in", on, next_key(), instrument=R, quantity=quantity))  # fmt: skip
            entries.append(entry("transfer_out", later, next_key(), instrument=R, quantity=f"-{quantity}", amount=cash))  # fmt: skip
            entries.append(entry("corporate_action", later, next_key(), instrument=R, quantity=quantity, amount=cash))  # fmt: skip
    return entries


@st.composite
def allocations(draw: st.DrawFn) -> list[CostAllocation]:
    """A few entries that may or may not match an event of a generated ledger."""
    found = []
    for number in range(1, draw(st.integers(0, 2)) + 1):
        incoming = draw(st.sampled_from([R, D2, D]))
        original = draw(st.sampled_from([A, B, C, D, E]))
        if incoming.isin == original.isin:
            continue
        found.append(
            CostAllocation(
                position=number,
                isin=incoming.isin,
                original_isin=original.isin,
                on=BASE + timedelta(days=draw(st.integers(0, 30))),
                fraction=Decimal(
                    draw(st.sampled_from(["0.1", "0.25", "0.5", "0.999"]))
                ),
            )
        )
    return found


# Fractions that sum to exactly 1 for two and three incoming lines
WHOLE_SPLITS = {
    2: [("0.25", "0.75"), ("0.5", "0.5"), ("0.1", "0.9")],
    3: [("0.5", "0.25", "0.25"), ("0.2", "0.3", "0.5")],
}


@st.composite
def ledgers_with_entries(
    draw: st.DrawFn, *, max_actions: int = 16
) -> tuple[list[LedgerEntry], list[CostAllocation]]:
    """A complex ledger and cost allocations that match its events and redemption
    arrivals. For each event: no entry, entries for every line but one (the rest stays
    with the line without one), entries for every line whose fractions sum to exactly
    1, or entries at random (they may not fit)."""
    # Most ledgers are tidy, so that the events in them reach the exact check
    tidy = draw(st.sampled_from([True, True, False]))
    entries = draw(ledgers(tidy=tidy, max_actions=max_actions))
    outgoing: dict[date, list[Identity]] = {}
    incoming: dict[date, list[Identity]] = {}
    for each in entries:
        row = each.row
        if each.instrument is None or row.amount.value != 0:
            continue
        if row.type is TransactionType.TRANSFER_OUT:
            found = outgoing.setdefault(row.trade_date, [])
        elif row.type is TransactionType.TRANSFER_IN:
            found = incoming.setdefault(row.trade_date, [])
        else:
            continue
        if each.instrument not in found:
            found.append(each.instrument)

    spin_offs = [
        each
        for each in entries
        if each.instrument is not None
        and each.row.type is TransactionType.CORPORATE_ACTION
        and each.row.amount.value == 0
        and each.row.quantity is not None
        and each.row.quantity > 0
    ]
    found_entries: list[CostAllocation] = []
    taken: set[tuple[str, str, date]] = set()

    def add(incoming_isin: str, original: str, on: date, fraction: str) -> None:
        key = (incoming_isin, original, on)
        if original == incoming_isin or key in taken:
            return
        taken.add(key)
        found_entries.append(
            CostAllocation(
                position=len(found_entries) + 1,
                isin=incoming_isin,
                original_isin=original,
                on=on,
                fraction=Decimal(fraction),
            )
        )

    # A spin-off arrives alone: with an entry (2 in 3) it names a line that is held
    for spin in spin_offs:
        assert spin.instrument is not None
        on = spin.row.trade_date
        if draw(st.sampled_from([True, True, False])):
            held_lines = [i for i in (A, B, C) if held_on(entries, i, on) > 0]
            origin = draw(st.sampled_from(held_lines or [A, B, C]))
            add(spin.instrument.isin, origin.isin, on, draw(st.sampled_from(["0.1", "0.25", "0.5", "0.75", "0.9"])))  # fmt: skip

    for on in sorted(incoming):
        lines = incoming[on]
        origins = outgoing.get(on)
        if not origins:
            # Redemption shares that arrive alone: an entry names any line
            pool = [A.isin, B.isin, C.isin]
            for line in lines:
                if draw(st.booleans()):
                    add(line.isin, draw(st.sampled_from(pool)), on, draw(st.sampled_from(["0.1", "0.25", "0.5", "0.75", "0.9"])))  # fmt: skip
            continue
        mode = draw(st.sampled_from(["none", "none", "rest", "rest", "all", "all", "random"]))  # fmt: skip
        everyone = {o.isin for o in origins}
        if mode == "all" and (
            len(lines) not in WHOLE_SPLITS or any(i.isin in everyone for i in lines)
        ):
            mode = "rest"  # no way to give every line an entry that sums to 1
        if mode == "all":
            fractions = draw(st.sampled_from(WHOLE_SPLITS[len(lines)]))
            for line, fraction in zip(lines, fractions, strict=True):
                for origin in origins:
                    add(line.isin, origin.isin, on, fraction)
        elif mode == "rest":
            running = Decimal(0)
            for line in lines[:-1]:  # the last line keeps the rest
                fraction = draw(st.sampled_from(["0.1", "0.2"]))
                if running + Decimal(fraction) >= 1:
                    break
                running += Decimal(fraction)
                for origin in origins:
                    add(line.isin, origin.isin, on, fraction)
        elif mode == "random":
            for line in lines:
                if draw(st.booleans()):
                    origin = draw(st.sampled_from(origins))
                    add(line.isin, origin.isin, on, draw(st.sampled_from(["0.1", "0.25", "0.5", "0.75", "0.9"])))  # fmt: skip
    return entries, found_entries
