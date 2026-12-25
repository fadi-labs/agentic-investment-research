"""Positions and reconciliation for `status` (spec 015).

The rebuild itself is pure domain code. This module reads an account's ledger through a
port, runs the rebuild and the reconciliation, and shapes what `status` prints. It logs
nothing: the caller logs counts only (research R18).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.application.portfolio.instruments import StatusFiles
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
    Settings,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CostAllocation,
    CostBasisMethod,
    LedgerEntry,
    NotAppliedReason,
    Rebuild,
    RebuildConfig,
    rebuild,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    HoldingFigure,
    NoSnapshot,
    ReconcileFlag,
    Reconciliation,
    Tolerance,
    reconcile,
)


@dataclass(frozen=True)
class SnapshotHoldings:
    """The current snapshot of an account, with the link of each holding row."""

    snapshot_id: int
    as_of: date
    holdings: tuple[HoldingFigure, ...]


class PositionsReader(Protocol):
    """Reads what the rebuild and the reconciliation need. Reads only."""

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        """The account's transactions with their instrument links, in a fixed order."""
        ...

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        """The current snapshot's holdings, or None without a snapshot."""
        ...

    def instrument_names(self) -> Mapping[Identity, str]:
        """The names of stored instruments, for the terminal only."""
        ...


@dataclass(frozen=True)
class PositionsConfig:
    """What the rebuild and the reconciliation read from the settings."""

    method: CostBasisMethod
    allocations: tuple[CostAllocation, ...]
    tolerance: Tolerance
    zone: ZoneInfo

    @classmethod
    def from_settings(cls, settings: Settings) -> "PositionsConfig":
        analytics = settings.analytics
        return cls(
            method=CostBasisMethod(analytics.cost_basis_method),
            allocations=tuple(
                CostAllocation(
                    position=number,
                    isin=entry.isin,
                    original_isin=entry.original_isin,
                    on=entry.date,
                    fraction=entry.cost_fraction,
                )
                for number, entry in enumerate(
                    settings.cost_allocations.entries, start=1
                )
            ),
            tolerance=Tolerance(
                quantity=analytics.reconcile_tolerance.quantity,
                value_pct=analytics.reconcile_tolerance.value_pct,
            ),
            zone=ZoneInfo(settings.markets.timezone),
        )

    @property
    def rebuild(self) -> RebuildConfig:
        return RebuildConfig(self.method, self.allocations)


def rebuild_account(
    reader: PositionsReader, broker: str, config: PositionsConfig, today: date
) -> Rebuild:
    """The account's ledger rebuilt up to and including `today`."""
    return rebuild(reader.ledger_entries(broker), config.rebuild, today)


def reconcile_account(
    reader: PositionsReader,
    broker: str,
    config: PositionsConfig,
    rebuilt: Rebuild,
    clock: Clock,
    fee_exclusive_rebuilt: Rebuild | None = None,
) -> Reconciliation | NoSnapshot:
    """The rebuild against the account's current snapshot, on the snapshot's date.

    An account without a snapshot gives `NoSnapshot`, not an error (US6.7).
    """
    snapshot = reader.current_holdings(broker)
    if snapshot is None:
        return NoSnapshot()
    lines = reconcile(
        snapshot.holdings,
        rebuilt,
        snapshot.as_of,
        config.tolerance,
        fee_exclusive_rebuilt,
    )
    return Reconciliation(
        snapshot_id=snapshot.snapshot_id,
        as_of=snapshot.as_of,
        quantity_tolerance=config.tolerance.quantity,
        value_pct_tolerance=config.tolerance.value_pct,
        rebuilt_at=clock.now(),
        lines=lines,
    )


def today_in(clock: Clock, config: PositionsConfig) -> date:
    """Today's date in `markets.timezone`."""
    return local_date(clock, config.zone)


NOT_TAX = "not a tax calculation"  # not a setting: required label (REQ-016)


class FixKind(StrEnum):
    """What `status` asks the investor to fix, in the order it is shown (REQ-021)."""

    ALLOCATION_MISSING = "allocation_missing"
    ALLOCATION_INCOMPLETE = "allocation_incomplete"
    HELD_WITHOUT_HISTORY = "held_without_history"
    COST_UNKNOWN = "cost_unknown"
    HISTORY_INCOMPLETE = "history_incomplete"


@dataclass(frozen=True)
class FixItem:
    kind: FixKind
    instrument: Identity | None
    name: str | None  # for the terminal only
    on: date | None
    entry: str | None  # the allocation entry to copy, without `cost_fraction`
    # An event with two or more incoming lines without an entry: one carries on
    several: bool = False
    # For `allocation_incomplete`: the sum of the fractions entered for the line
    total: Decimal | None = None


@dataclass(frozen=True)
class NotAppliedDetail:
    """A row the rebuild did not fully apply, as the report lists it. Holds real
    portfolio data: never logged."""

    trade_date: date
    type: TransactionType
    reversal: bool
    reason: NotAppliedReason
    instrument: Identity | None
    name: str | None  # of the instrument, or what the broker's row calls it
    quantity: Decimal | None
    amount: Amount


@dataclass(frozen=True)
class AccountReconciliation:
    id: str
    label: str
    broker: str
    reconciliation: Reconciliation | NoSnapshot
    not_applied_counts: Mapping[NotAppliedReason, int]
    to_fix: tuple[FixItem, ...]
    transactions: int = 0  # how many rows the ledger holds, for the counts in the log
    not_applied: tuple[NotAppliedDetail, ...] = ()  # in trade date order


@dataclass(frozen=True)
class ReconciliationStatus:
    method: CostBasisMethod
    accounts: tuple[AccountReconciliation, ...]
    unused_allocations: tuple[int, ...]  # positions of entries that matched no event
    empty: bool  # no account has a transaction or a snapshot
    failed: bool = False
    allocations_file: str = ""  # where an entry is added, as the settings are read
    names: Mapping[Identity, str] = field(default_factory=dict)  # terminal only

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line and the span: counts only (research R18)."""
        lines = [
            line
            for account in self.accounts
            if isinstance(account.reconciliation, Reconciliation)
            for line in account.reconciliation.lines
        ]
        matched = sum(line.flag is ReconcileFlag.MATCH for line in lines)
        return {
            "accounts": len(self.accounts),
            "transactions": sum(a.transactions for a in self.accounts),
            "not_applied": sum(
                sum(a.not_applied_counts.values()) for a in self.accounts
            ),
            "flagged": len(lines) - matched,
            "matched": matched,
        }


def _entry_text(isin: str, original_isin: str | None, on: date) -> str:
    """The entry to copy into `cost_allocations.yaml`, with `cost_fraction` left empty
    and `original_isin` too when it is not known."""
    return (
        f"- {{isin: {isin}, original_isin: {original_isin or ''}, "
        f"date: {on.isoformat()}, cost_fraction: }}"
    )


def _fix_items(
    entries: Sequence[LedgerEntry],
    rebuilt: Rebuild,
    reconciliation: Reconciliation | NoSnapshot,
    names: Mapping[Identity, str],
) -> tuple[FixItem, ...]:
    by_key = {e.row.dedup_key: e.instrument for e in entries}
    by_isin = {e.instrument.isin: e.instrument for e in entries if e.instrument}
    found: dict[tuple[FixKind, str, str, str], FixItem] = {}

    def add(
        kind: FixKind,
        instrument: Identity | None,
        on: date | None,
        entry: str | None = None,
        isin: str = "",
        several: bool = False,
        total: Decimal | None = None,
    ) -> None:
        item = FixItem(
            kind,
            instrument,
            names.get(instrument) if instrument else None,
            on,
            entry,
            several,
            total,
        )
        key = (
            kind,
            isin or (instrument.isin if instrument else ""),
            str(on),
            entry or "",
        )
        found.setdefault(key, item)

    for gap in rebuilt.allocation_gaps:
        add(
            FixKind.ALLOCATION_MISSING,
            by_isin.get(gap.isin),
            gap.on,
            _entry_text(gap.isin, gap.original_isin, gap.on),
            gap.isin,
            several=gap.several,
        )
    for incomplete in rebuilt.incomplete_allocations:
        add(
            FixKind.ALLOCATION_INCOMPLETE,
            by_isin.get(incomplete.original_isin),
            incomplete.on,
            isin=incomplete.original_isin,
            total=incomplete.total,
        )
    if isinstance(reconciliation, Reconciliation):
        for line in reconciliation.lines:
            if line.flag is ReconcileFlag.HELD_WITHOUT_HISTORY:
                add(FixKind.HELD_WITHOUT_HISTORY, line.instrument, None)
    for row in rebuilt.not_applied:
        if row.reason is NotAppliedReason.COST_UNKNOWN:
            add(FixKind.COST_UNKNOWN, by_key.get(row.source), row.trade_date)
        elif row.reason is NotAppliedReason.HISTORY_INCOMPLETE:
            add(FixKind.HISTORY_INCOMPLETE, by_key.get(row.source), row.trade_date)
    order = list(FixKind)
    return tuple(
        sorted(
            found.values(),
            key=lambda i: (
                order.index(i.kind),
                i.name or "",
                i.instrument.isin if i.instrument else "",
                i.on or date.min,
                i.entry or "",
            ),
        )
    )


def _not_applied(
    entries: Sequence[LedgerEntry],
    rebuilt: Rebuild,
    names: Mapping[Identity, str],
) -> tuple[NotAppliedDetail, ...]:
    by_key = {e.row.dedup_key: e for e in entries}
    found = []
    for listed in rebuilt.not_applied:
        entry = by_key[listed.source]
        row, instrument = entry.row, entry.instrument
        stored = names.get(instrument) if instrument else None
        found.append(
            NotAppliedDetail(
                trade_date=listed.trade_date,
                type=listed.type,
                reversal=row.reversal,
                reason=listed.reason,
                instrument=instrument,
                name=stored
                or row.name
                or row.ticker
                or row.isin
                or (instrument.isin if instrument else None),
                quantity=row.quantity,
                amount=row.amount,
            )
        )
    return tuple(found)


@dataclass(frozen=True)
class AccountRebuild:
    """One configured account whose broker is enabled, with its ledger and the rebuild
    of it, which the reconciliation and the valuation share (spec 016, research R8)."""

    account: AccountSettings
    entries: tuple[LedgerEntry, ...]
    rebuilt: Rebuild
    fee_exclusive_rebuilt: Rebuild | None = None


def rebuild_accounts(
    reader: PositionsReader,
    accounts: Sequence[AccountSettings],
    mappings: Sequence[LoadedMapping],
    config: PositionsConfig,
    today: date,
) -> tuple[AccountRebuild, ...]:
    """Rebuild each configured account whose broker is enabled, once, in the order of
    `Imports`, up to and including `today`. Reads only."""
    enabled = {loaded.broker: loaded.mapping for loaded in mappings}
    rebuilds = []
    for account in accounts:
        mapping = enabled.get(account.broker)
        if mapping is None:
            continue
        entries = reader.ledger_entries(account.broker)
        fee_exclusive_rebuilt = None
        if (
            mapping.reconciliation is not None
            and mapping.reconciliation.accept_fee_excluded_cost
            and any(
                entry.row.type is TransactionType.BUY
                and (fee := (entry.row.fees or entry.row.brokerage)) is not None
                and fee.value != 0
                for entry in entries
            )
        ):
            without_fees = tuple(
                replace(
                    entry,
                    row=replace(entry.row, fees=None, brokerage=None),
                )
                for entry in entries
            )
            fee_exclusive_rebuilt = rebuild(without_fees, config.rebuild, today)
        rebuilds.append(
            AccountRebuild(
                account=account,
                entries=entries,
                rebuilt=rebuild(entries, config.rebuild, today),
                fee_exclusive_rebuilt=fee_exclusive_rebuilt,
            )
        )
    return tuple(rebuilds)


def reconciliation_status(
    reader: PositionsReader,
    rebuilds: Sequence[AccountRebuild],
    config: PositionsConfig,
    clock: Clock,
    files: StatusFiles,
) -> ReconciliationStatus:
    """Reconcile each rebuilt account with its current snapshot. Reads only."""
    names = reader.instrument_names()
    shown: list[AccountReconciliation] = []
    used: set[int] = set()
    for each in rebuilds:
        account, entries, rebuilt = each.account, each.entries, each.rebuilt
        reconciled = reconcile_account(
            reader,
            account.broker,
            config,
            rebuilt,
            clock,
            each.fee_exclusive_rebuilt,
        )
        used |= rebuilt.used_allocations
        counts = Counter(row.reason for row in rebuilt.not_applied)
        shown.append(
            AccountReconciliation(
                id=account.id,
                label=account.label,
                broker=account.broker,
                reconciliation=reconciled,
                not_applied_counts={
                    reason: counts[reason]
                    for reason in NotAppliedReason
                    if counts[reason]
                },
                to_fix=_fix_items(entries, rebuilt, reconciled, names),
                transactions=len(entries),
                not_applied=_not_applied(entries, rebuilt, names),
            )
        )
    unused = tuple(a.position for a in config.allocations if a.position not in used)
    return ReconciliationStatus(
        method=config.method,
        accounts=tuple(shown),
        unused_allocations=unused,
        empty=all(
            a.transactions == 0 and isinstance(a.reconciliation, NoSnapshot)
            for a in shown
        ),
        allocations_file=files.cost_allocations,
        names=names,
    )
