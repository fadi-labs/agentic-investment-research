"""The positions and reconciliation section of `status`."""

from collections.abc import Mapping

from agentic_investment_research.application.portfolio.positions import (
    NOT_TAX,
    AccountReconciliation,
    FixItem,
    FixKind,
    ReconciliationStatus,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    ReconcileFeeBasis,
    ReconcileFlag,
    Reconciliation,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say

_NO_ORIGINAL = "fill in original_isin and cost_fraction"


_FIX_HELP = {
    FixKind.HELD_WITHOUT_HISTORY: (
        "the holdings show it but the ledger never bought it: export the account's "
        "transactions from its start and import them"
    ),
    FixKind.COST_UNKNOWN: (
        "shares moved in from another broker: their cost is unknown, so cost basis "
        "and realised results for this instrument stay unavailable"
    ),
    FixKind.HISTORY_INCOMPLETE: (
        "a sale of more shares than the ledger holds: export the account's "
        "transactions from its start and import them"
    ),
}


def _say_not_applied(account: AccountReconciliation) -> None:
    counts = ", ".join(
        f"{count} {reason.value}"
        for reason, count in account.not_applied_counts.items()
    )
    say(f"    not applied: {counts or 0}")


def _reconcile_lines(
    account: AccountReconciliation, names: Mapping[Identity, str]
) -> None:
    found = account.reconciliation
    if not isinstance(found, Reconciliation):
        say(
            f"  {fmt.text(account.label)} ({fmt.text(account.broker)})  "
            "no holdings snapshot: nothing to reconcile"
        )
        _say_not_applied(account)
        return
    say(
        f"  {fmt.text(account.label)} ({fmt.text(account.broker)})  "
        f"reconciled with holdings of {found.as_of.isoformat()}"
    )
    compared = [
        line
        for line in found.lines
        if line.flag is not ReconcileFlag.INSTRUMENT_UNRESOLVED
    ]
    matched = sum(line.flag is ReconcileFlag.MATCH for line in compared)
    say(f"    {matched} of {len(compared)} holdings match")
    fee_summary = fmt.reconcile_fee_summary(compared)
    if fee_summary is not None:
        say(f"    {fee_summary}")
    for line in found.lines:
        if (
            line.flag is ReconcileFlag.MATCH
            and line.fee_basis is not ReconcileFeeBasis.FEES_EXCLUDED
        ):
            continue
        mic = (
            fmt.NO_DATE
            if line.instrument is None
            else line.instrument.mic or fmt.NO_DATE
        )
        market = "" if line.instrument is None else f"{fmt.text(mic)}  "
        say(
            f"    {fmt.line_name(line, names)}  {market}{line.flag.value}  "
            f"{fmt.flag_figures(line)}"
        )
    _say_not_applied(account)


def _print_fix(lines: list[str], item: FixItem, allocations_file: str) -> None:
    name = "".join(fmt.quoted(item.name)) or (
        fmt.text(item.instrument.isin) if item.instrument else fmt.NO_DATE
    )
    when = "" if item.on is None else f"  {item.on.isoformat()}"
    lines.append(f"    {name}  {item.kind.value}{when}")
    if item.kind is FixKind.ALLOCATION_MISSING:
        assert item.entry is not None
        fill = (
            "filling in cost_fraction"
            if "original_isin: ," not in item.entry
            else _NO_ORIGINAL
        )
        carry_on = (
            "; add an entry for each except the line that carries on, which keeps "
            "the rest"
            if item.several
            else ""
        )
        lines.append(
            "      the cost of the original line cannot be split without the "
            f"fraction; add to {allocations_file}, {fill}{carry_on}:"
        )
        lines.append(f"        {item.entry}")
    elif item.kind is FixKind.ALLOCATION_INCOMPLETE:
        original = "" if item.instrument is None else fmt.text(item.instrument.isin)
        total = "" if item.total is None else f" {item.total:f}"
        lines.append(
            f"      the fractions from {original} sum to{total}: they must sum to "
            "exactly 1 when every incoming line has an entry, and to less than 1 "
            "otherwise, so the line without an entry keeps the rest "
            f"(in {allocations_file})"
        )
    else:
        lines.append(f"      {_FIX_HELP[item.kind]}")


def print_reconciliation(found: ReconciliationStatus) -> None:
    say(f"Positions and reconciliation (cost basis: {found.method}; {NOT_TAX})")
    if found.failed:
        say("  Reconciliation could not be computed.")
        return
    if found.empty:
        say("  nothing to reconcile")
        return
    for account in found.accounts:
        _reconcile_lines(account, found.names)
    for line in reconciliation_fix_lines(found):
        say(line)


def reconciliation_fix_lines(found: ReconciliationStatus) -> list[str]:
    lines: list[str] = []
    items = sorted(
        (item for account in found.accounts for item in account.to_fix),
        key=lambda item: list(FixKind).index(item.kind),
    )
    if not items and not found.unused_allocations:
        return []
    lines.append("  To fix")
    for item in items:
        _print_fix(lines, item, found.allocations_file)
    for position in found.unused_allocations:
        lines.append(f"    cost_allocations entry {position} matches no event")
    return lines
