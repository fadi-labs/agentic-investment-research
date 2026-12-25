"""The `import` use case and its ports (spec 009, research R2 and R4; spec 011).

Each file in the import folder is checked by size, recognised from its header row,
read and hashed, parsed and checked against its broker's one account. Only when every
file of the batch has been read are the ISIN gaps looked for (spec 011, research R1),
because a transactions file of the batch can give a holding its ISIN. Then each file
without a gap is stored in one unit of work before it moves to `processed/`. A bad file
moves to `failed/` with an error report; a file with a setup problem or an ISIN gap
stays where it is, nothing stored. Logs hold only events and outcomes, never a file
name, hash, account reference or cell.
"""

import hashlib
import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from functools import partial
from typing import Literal, Protocol, cast
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceSummary,
)
from agentic_investment_research.application.health import variable_name
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import MarketDataSummary
from agentic_investment_research.application.portfolio.instruments import (
    ResolutionSummary,
)
from agentic_investment_research.application.progress import Progress, Step, no_progress
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    HoldingRow,
    ParseResult,
    RowError,
    RowWarning,
    TransactionRow,
)
from agentic_investment_research.domain.portfolio.instruments import (
    FillCandidate,
    IsinGap,
    OverrideEntry,
    holding_gaps,
    isin_is_valid,
    transaction_gaps,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    AccountCheck,
    AsOfSource,
    FailureReason,
    ImportFile,
    ImportStatus,
    PortfolioSnapshot,
    SetAccountRef,
    changed_fields,
    check_account,
    repeated_ids,
    snapshot_as_of,
)

_logger = logging.getLogger(__name__)

type Destination = Literal["processed", "failed"]


class ImportRunning(Exception):
    """Another `import` holds the lock."""


class HashKeyMissing(Exception):
    """An enabled mapping hashes a column, and the key is not set (spec 008)."""

    def __init__(self) -> None:
        name = variable_name("brokers", "account_hash_key")
        super().__init__(f"{name} must be set to hash account numbers.")


def hash_key_missing(mappings: Sequence[LoadedMapping], key: object | None) -> bool:
    """Whether an enabled mapping hashes a column while the key is not set."""
    return key is None and any(
        section.sensitive is not None and section.sensitive.hash
        for loaded in mappings
        for kind in ExportKind
        if (section := loaded.mapping.section(kind)) is not None
    )


# Ports


class ImportFolder(Protocol):
    """The import folder and its `processed/` and `failed/` folders."""

    def prepare(self) -> bool:
        """Create the missing folders. True when the import folder itself was missing."""
        ...

    def files(self) -> list[str]:
        """The names of the files directly in the import folder, in name order."""
        ...

    def size(self, name: str) -> int: ...

    def prefix(self, name: str, size: int) -> bytes:
        """At most the first `size` bytes."""
        ...

    def read(self, name: str) -> bytes: ...

    def modified(self, name: str) -> datetime:
        """The modification time, in UTC."""
        ...

    def move(self, name: str, to: Destination) -> str:
        """Move the file without overwriting another, and return its new name.

        The move sets the file's modification time to now, so its age starts then.
        """
        ...

    def write_report(self, moved: str, text: str) -> str:
        """Write the error report beside a file in `failed/`, and return its place."""
        ...

    def delete_old(
        self, now: datetime, days: int, moved: Collection[tuple[Destination, str]]
    ) -> "RetentionResult":
        """Delete the files directly in `processed/` and `failed/` older than `days`.

        Never the files in `moved`, which this run moved there, nor their error
        reports, whatever their time: a move whose time could not be set leaves the
        file's old one.
        """
        ...


class ExportReader(Protocol):
    """Recognises and parses exports through the enabled mappings."""

    prefix_size: int  # how much of a file `detect` needs

    def detect(self, prefix: bytes) -> tuple[str, ExportKind] | None:
        """The broker and kind of exactly one enabled mapping whose signature the
        header row contains, or None."""
        ...

    def checked(self) -> list[tuple[str, ExportKind]]:
        """Every enabled broker and kind that `detect` checks."""
        ...

    def mapping_version(self, broker: str) -> int: ...

    def column_label(self, broker: str, kind: ExportKind, field: str) -> str | None:
        """How errors name the column a canonical field is read from: its header in
        the mapping, or `position <n>` where the header repeats."""
        ...

    def parse(self, broker: str, kind: ExportKind, data: bytes) -> ParseResult: ...


@dataclass(frozen=True)
class StoredAccount:
    """The stored row of a broker's account."""

    key: int  # the database id
    broker: str
    account_ref: str | None


class LedgerSession(Protocol):
    """Reads and writes inside one unit of work."""

    def account(self, broker: str) -> StoredAccount | None: ...

    def create_account(self, broker: str, created_at: datetime) -> StoredAccount: ...

    def set_account_ref(self, account: StoredAccount, ref: str) -> StoredAccount: ...

    def imported_hash_exists(self, file_hash: str) -> bool:
        """Whether a file with this hash has an `imported` record."""
        ...

    def add_import_file(
        self, record: ImportFile, account: StoredAccount | None
    ) -> int: ...

    def add_snapshot(self, account: StoredAccount, snapshot: PortfolioSnapshot) -> int:
        """Store the snapshot with its holdings, and return its id."""
        ...

    def current_snapshot(self, account: StoredAccount) -> PortfolioSnapshot | None:
        """The current snapshot, without its holdings."""
        ...

    def stored_transactions(
        self, account: StoredAccount, keys: Collection[str]
    ) -> dict[str, TransactionRow]:
        """The stored rows of the account whose `dedup_key` is one of `keys`."""
        ...

    def add_transactions(
        self,
        account: StoredAccount,
        import_file_id: int,
        rows: Sequence[TransactionRow],
    ) -> None: ...

    def fill_candidates(self, account: StoredAccount) -> tuple[FillCandidate, ...]:
        """The name, ticker, ISIN and price currency of the account's stored
        transactions that have a valid ISIN (spec 011, research R5)."""
        ...


class LedgerStore(Protocol):
    def exclusive(self) -> AbstractContextManager[None]:
        """Hold the one-import lock, or raise `ImportRunning`."""
        ...

    def unit_of_work(self) -> AbstractContextManager[LedgerSession]:
        """One database transaction: committed when the block ends, else rolled back."""
        ...


# Results


class Outcome(StrEnum):
    IMPORTED = "imported"
    DUPLICATE = "duplicate"
    FAILED = "failed"
    HELD = "held"  # left in the import folder for a setup problem


class HeldReason(StrEnum):
    NO_ACCOUNT = "no_account"
    OTHER_ACCOUNT = "other_account"
    NO_SNAPSHOT_DATE = "no_snapshot_date"
    UNREADABLE = "unreadable"  # the file system refused, such as a file still open
    ISIN_GAPS = "isin_gaps"  # a row must carry an ISIN and has none (spec 011)


class Note(StrEnum):
    """Something to say about a handled file."""

    NOT_CURRENT = "not_current"  # a snapshot with a later date exists
    NOT_MOVED = "not_moved"  # recorded, but the move failed; the file is still there
    NO_REPORT = "no_report"  # moved to `failed/`, but its report could not be written


@dataclass(frozen=True, kw_only=True)
class FileOutcome:
    """What happened to one file. Only the terminal shows its name."""

    name: str
    outcome: Outcome
    broker: str | None = None
    kind: ExportKind | None = None
    rows_new: int = 0
    rows_duplicate: int = 0
    warnings: tuple[RowWarning, ...] = ()
    reason: FailureReason | None = None
    error_count: int = 0
    report: str | None = None  # the error report's place, for a failed file
    held: HeldReason | None = None
    account_id: str | None = None  # the settings id, for a held file
    notes: tuple[Note, ...] = ()
    # The rows that need an ISIN, only for a file held with `isin_gaps`
    isin_gaps: tuple[IsinGap, ...] = ()


@dataclass(frozen=True)
class RetentionResult:
    deleted: int
    not_deleted: int


@dataclass(frozen=True)
class ImportSummary:
    outcomes: tuple[FileOutcome, ...]
    folder_created: bool = False
    retention: RetentionResult | None = None
    # What resolution found after the files (spec 010), None where it was not run
    instruments: ResolutionSummary | None = None
    instruments_failed: bool = False
    # What the market data update did (spec 012), None where it was not run. A failure
    # of the update does not change `succeeded` (REQ-024)
    market_data: MarketDataSummary | None = None
    market_data_failed: bool = False
    evidence: EvidenceSummary | None = None

    @property
    def succeeded(self) -> bool:
        """Every file was imported or a duplicate, or there was none, and the
        instruments could be resolved."""
        return not self.instruments_failed and all(
            o.outcome in (Outcome.IMPORTED, Outcome.DUPLICATE) for o in self.outcomes
        )

    def count(self, outcome: Outcome) -> int:
        return sum(1 for o in self.outcomes if o.outcome is outcome)


@dataclass(frozen=True)
class AsOfAnswer:
    """The snapshot date the user gave or accepted for a holdings export."""

    as_of: date
    source: AsOfSource  # file_time when the offered date was accepted, else user


# Asked with the file name, shown only in the terminal, and its local modification date.
# None when no answer can be given, such as without a terminal.
type ConfirmAsOf = Callable[[str, date], AsOfAnswer | None]

# A holdings export with a header row only: the account holds nothing
EMPTY_SNAPSHOT = "no holdings: the snapshot is empty, so the account holds nothing"
_MEGABYTE = 1024 * 1024  # not a setting: bytes in a megabyte


def error_report(
    reason: FailureReason,
    *,
    max_file_mb: int,
    checked: Sequence[tuple[str, ExportKind]] = (),
    broker: str | None = None,
    kind: ExportKind | None = None,
    mapping_version: int | None = None,
    errors: Sequence[RowError] = (),
) -> str:
    """The text of an error report (contracts/error-report.md).

    Every line is fixed text, the mapping's identity or a `RowError`, which never
    holds a cell's content.
    """
    if reason is FailureReason.TOO_LARGE:
        text = f"larger than {max_file_mb} MB (brokers.max_file_mb); not read"
    elif reason is FailureReason.UNRECOGNISED:
        listed = ", ".join(f"{b} {k}" for b, k in checked) or "nothing is enabled"
        text = f"matched no enabled mapping. Checked: {listed}"
    elif reason is FailureReason.INTERNAL_ERROR:
        text = "internal error; nothing was stored"
    else:
        text = f"{_plural(len(errors), 'error')}; nothing was stored"
    lines = [f"Import failed: {text}"]
    if broker is not None:
        lines += [
            f"Broker: {broker}",
            f"Kind: {kind}",
            f"Mapping version: {mapping_version}",
        ]
    if reason is FailureReason.INVALID_ROWS:
        lines += [f"Errors: {len(errors)}", *map(str, errors)]
    return "".join(f"{line}\n" for line in lines)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def import_exports(
    *,
    folder: ImportFolder,
    reader: ExportReader,
    store: LedgerStore,
    clock: Clock,
    zone: ZoneInfo,
    confirm_as_of: ConfirmAsOf,
    accounts: Sequence[AccountSettings],
    max_file_mb: int,
    imports_days: int,
    overrides: Sequence[OverrideEntry],
    markets: Mapping[str, Mapping[str, str]],
    on_progress: Progress = no_progress,
) -> ImportSummary:
    """Import every file in the import folder, each in its own unit of work, then
    delete old exports (research R4, R12). Call it while holding `store.exclusive()`.

    Every file is read first. A file with a row that must carry an ISIN and has none,
    after the `overrides` and the ISIN fill, is held back and nothing of it is stored
    (spec 011). `markets` is each broker's market text to MIC map.
    """
    created = folder.prepare()
    importer = _Importer(
        folder,
        reader,
        store,
        clock,
        zone,
        confirm_as_of,
        accounts,
        max_file_mb,
        overrides,
        markets,
        on_progress,
    )
    outcomes = importer.run(folder.files())
    retention = folder.delete_old(clock.now(), imports_days, importer.moved)
    _logger.info("import_retention_finished", extra={"outcome": "ok"})
    if retention.not_deleted:
        _logger.warning("import_retention_failed", extra={"outcome": "failed"})
    return ImportSummary(outcomes, folder_created=created, retention=retention)


@dataclass(frozen=True)
class _Read:
    """A recognised file, read whole."""

    name: str
    broker: str
    kind: ExportKind
    mapping_version: int
    file_hash: str
    data: bytes


@dataclass(frozen=True)
class _Parsed:
    """A recognised, valid file of a known broker's account, read but not stored.

    `result` is None for a file whose hash was imported before: it is not parsed, and
    it is a duplicate when its turn comes."""

    read: _Read
    result: ParseResult | None
    settings: AccountSettings


@dataclass(frozen=True)
class _Known:
    """What is known of a failed file: its mapping once recognised, its hash once
    read."""

    broker: str | None = None
    kind: ExportKind | None = None
    mapping_version: int | None = None
    file_hash: str | None = None


@dataclass(frozen=True)
class _Ended:
    """A file whose read ended it. What that does, such as recording a failure and
    moving the file, waits for its turn, so that files are handled in folder order."""

    name: str
    known: "_Known"
    finish: Callable[[], FileOutcome]


class _HeldBack(Exception):
    """Ends a unit of work without storing anything, for a setup problem."""


class _Unreadable(Exception):
    """The file system refused to give the file's size, bytes or time."""


_EVENTS: dict[Outcome, Event] = {
    Outcome.IMPORTED: "import_file_imported",
    Outcome.DUPLICATE: "import_file_duplicate",
    Outcome.FAILED: "import_file_failed",
    Outcome.HELD: "import_file_held",
}
_SUCCEEDED = (Outcome.IMPORTED, Outcome.DUPLICATE)


class _Importer:
    def __init__(
        self,
        folder: ImportFolder,
        reader: ExportReader,
        store: LedgerStore,
        clock: Clock,
        zone: ZoneInfo,
        confirm_as_of: ConfirmAsOf,
        accounts: Sequence[AccountSettings],
        max_file_mb: int,
        overrides: Sequence[OverrideEntry],
        markets: Mapping[str, Mapping[str, str]],
        on_progress: Progress,
    ) -> None:
        self._folder = folder
        self._reader = reader
        self._store = store
        self._clock = clock
        self._zone = zone
        self._confirm_as_of = confirm_as_of
        self._accounts = accounts
        self._max_file_mb = max_file_mb
        self._overrides = overrides
        self._markets = markets
        self._on_progress = on_progress
        self._known = _Known()
        # Where each file this run moved went, and its name there
        self.moved: list[tuple[Destination, str]] = []

    def run(self, names: Sequence[str]) -> tuple[FileOutcome, ...]:
        """Read every file, find the ISIN gaps of the batch, then store the rest."""
        # 1. Each file on its own up to its parsed rows. Nothing is written
        slots = []
        for number, name in enumerate(names, start=1):
            self._on_progress(Step.READING_FILES, number, len(names))
            slots.append(self._read_guarded(name))
        # 2. The gaps of every parsed file, as a batch
        gaps = self._isin_gaps([s for s in slots if isinstance(s, _Parsed)])
        # 3. In folder order: hold the files with gaps and settle the others
        outcomes = []
        for number, slot in enumerate(slots, start=1):
            self._on_progress(Step.SAVING_FILES, number, len(slots))
            found = gaps.get(slot.read.name) if isinstance(slot, _Parsed) else None
            if found:
                assert isinstance(slot, _Parsed)
                outcome = _held_for_isin_gaps(slot.read, found)
            else:
                outcome = self._settle(slot)
            self._log(outcome)
            outcomes.append(outcome)
        return tuple(outcomes)

    def _read_guarded(self, name: str) -> _Parsed | _Ended:
        self._known = _Known()
        try:
            return self._read(name)
        except _Unreadable:
            known = self._known
            return _Ended(name, known, lambda: _unreadable(name, known))
        except Exception:  # noqa: BLE001 - the last resort: only this file fails
            # Its text may quote the file, so it is neither logged nor shown
            return _Ended(name, self._known, lambda: self._internal_failure(name))

    def _settle(self, slot: _Parsed | _Ended) -> FileOutcome:
        """Store the file, or do what its read ended with. An unexpected error fails
        only this file."""
        if isinstance(slot, _Parsed):
            name = slot.read.name
            read = slot.read
            self._known = _Known(
                read.broker, read.kind, read.mapping_version, read.file_hash
            )
            step: Callable[[], FileOutcome] = partial(self._store_file, slot)
        else:
            name = slot.name
            self._known = slot.known
            step = slot.finish
        try:
            return step()
        except _Unreadable:
            return _unreadable(name, self._known)
        except Exception:  # noqa: BLE001 - the last resort: only this file fails
            # Its text may quote the file, so it is neither logged nor shown
            return self._internal_failure(name)

    def _log(self, outcome: FileOutcome) -> None:
        # The event and outcome only: no name, hash or account reaches the log, and
        # the only count is that of the rows held for an ISIN gap
        extra: dict[str, object] = {
            "outcome": "ok" if outcome.outcome in _SUCCEEDED else "failed"
        }
        if outcome.isin_gaps:
            extra["isin_gaps"] = len(outcome.isin_gaps)
        _logger.info(_EVENTS[outcome.outcome], extra=extra)

    def _read(self, name: str) -> _Parsed | _Ended:
        # 1. Too large: not a byte is read
        size = _readable(lambda: self._folder.size(name))
        if size > self._max_file_mb * _MEGABYTE:
            return self._ended(name, lambda: self._fail(name, FailureReason.TOO_LARGE))
        # 2. Recognised from the header row, reading no further
        prefix = _readable(lambda: self._folder.prefix(name, self._reader.prefix_size))
        recognised = self._reader.detect(prefix)
        if recognised is None:
            return self._ended(
                name, lambda: self._fail(name, FailureReason.UNRECOGNISED)
            )
        broker, kind = recognised
        self._known = _Known(broker, kind, self._reader.mapping_version(broker))
        # 3. The broker's one account in the settings
        settings = next((a for a in self._accounts if a.broker == broker), None)
        if settings is None:
            held = FileOutcome(
                name=name,
                outcome=Outcome.HELD,
                broker=broker,
                kind=kind,
                held=HeldReason.NO_ACCOUNT,
            )
            return self._ended(name, lambda: held)
        # 4. Read whole; the hash is of the bytes that are parsed
        data = _readable(lambda: self._folder.read(name))
        read = _Read(
            name,
            broker,
            kind,
            self._reader.mapping_version(broker),
            hashlib.sha256(data).hexdigest(),
            data,
        )
        self._known = replace(self._known, file_hash=read.file_hash)
        # 5. Imported before, perhaps by a run that stopped before the move. It is
        # recorded when its turn comes, and its rows are not parsed or checked
        if self._is_duplicate(read):
            return _Parsed(read, None, settings)
        # 6. Parsed, and every row valid
        result = self._reader.parse(broker, kind, data)
        errors = self._errors(read, result)
        if errors:
            return self._ended(
                name,
                lambda: self._fail(name, FailureReason.INVALID_ROWS, read, errors),
            )
        # 7. The broker's account, by the account references in the file
        if self._other_account(broker, [row.account_ref for row in result.rows]):
            held = self._held_for_other_account(read, settings)
            return self._ended(name, lambda: held)
        return _Parsed(read, result, settings)

    def _ended(self, name: str, finish: Callable[[], FileOutcome]) -> _Ended:
        return _Ended(name, self._known, finish)

    def _store_file(self, parsed: _Parsed) -> FileOutcome:
        read, settings = parsed.read, parsed.settings
        # Imported before, or by an identical file earlier in this batch
        if self._record_if_duplicate(read):
            notes = self._move(read.name, "processed")
            return self._outcome(read, Outcome.DUPLICATE, notes=notes)
        result = parsed.result
        assert result is not None  # a duplicate stops above
        # An earlier file of this batch may have set another account's reference
        refs = [row.account_ref for row in result.rows]
        if self._other_account(read.broker, refs):
            return self._held_for_other_account(read, settings)
        if read.kind is ExportKind.HOLDINGS:
            return self._holdings(read, result, settings)
        return self._transactions(read, result, settings)

    def _isin_gaps(self, parsed: Sequence[_Parsed]) -> dict[str, tuple[IsinGap, ...]]:
        """The gaps of each file that has any, by file name (research R2, R4).

        Transactions first: a file with a gap is held, so its rows fill nothing. The
        holdings are then checked against the stored transactions of their account and
        the rows of the batch's transactions files that will be stored.
        """
        found: dict[str, tuple[IsinGap, ...]] = {}
        batch: dict[str, list[FillCandidate]] = {}
        for item in parsed:
            if item.result is None or item.read.kind is not ExportKind.TRANSACTIONS:
                continue
            rows = cast(tuple[TransactionRow, ...], item.result.rows)
            gaps = transaction_gaps(rows, self._overrides)
            if gaps:
                found[item.read.name] = gaps
            elif not self._of_another_account(item, parsed):
                batch.setdefault(item.read.broker, []).extend(_candidates(rows))
        stored: dict[str, tuple[FillCandidate, ...]] = {}
        for item in parsed:
            if item.result is None or item.read.kind is not ExportKind.HOLDINGS:
                continue
            broker = item.read.broker
            held_rows = cast(tuple[HoldingRow, ...], item.result.rows)
            if broker not in stored and any(
                row.isin is None or not isin_is_valid(row.isin) for row in held_rows
            ):
                stored[broker] = self._stored_candidates(broker)
            gaps = holding_gaps(
                held_rows,
                self._overrides,
                (*stored.get(broker, ()), *batch.get(broker, ())),
                self._markets.get(broker, {}),
            )
            if gaps:
                found[item.read.name] = gaps
        return found

    def _of_another_account(self, item: _Parsed, parsed: Sequence[_Parsed]) -> bool:
        """Whether the file's account references disagree with the broker's stored one
        or with those of another file of the batch. It then may not be stored as the
        account's, so it fills nothing (spec 011, research R4)."""
        assert item.result is not None
        own = [row.account_ref for row in item.result.rows]
        if all(ref is None for ref in own):
            return False
        others = [
            row.account_ref
            for other in parsed
            if other is not item
            and other.result is not None
            and other.read.broker == item.read.broker
            for row in other.result.rows
        ]
        with self._store.unit_of_work() as session:
            account = session.account(item.read.broker)
        stored = None if account is None else account.account_ref
        found = check_account(stored, [*own, *others])
        return found is AccountCheck.OTHER_ACCOUNT

    def _stored_candidates(self, broker: str) -> tuple[FillCandidate, ...]:
        with self._store.unit_of_work() as session:
            account = session.account(broker)
            return () if account is None else session.fill_candidates(account)

    def _errors(self, read: _Read, result: ParseResult) -> tuple[RowError, ...]:
        """The parser's errors and the import's own, in row order, those of the
        whole file first. The import's checks run on every row read without error,
        so that one report lists every error."""
        rows = result.rows or result.readable_rows
        own: tuple[RowError, ...]
        if read.kind is ExportKind.HOLDINGS:
            found = snapshot_as_of(cast(tuple[HoldingRow, ...], rows))
            own = (found,) if isinstance(found, RowError) else ()
        else:
            own = repeated_ids(cast(tuple[TransactionRow, ...], rows))
        errors = result.errors + tuple(self._labelled(read, e) for e in own)
        return tuple(sorted(errors, key=lambda e: (e.row is not None, e.row or 0)))

    def _labelled(self, read: _Read, error: RowError) -> RowError:
        """Name the column by its header in the mapping, not the canonical field."""
        assert error.column is not None
        label = self._reader.column_label(read.broker, read.kind, error.column)
        return error if label is None else replace(error, column=label)

    def _other_account(self, broker: str, refs: Sequence[str | None]) -> bool:
        with self._store.unit_of_work() as session:
            stored = session.account(broker)
        found = check_account(None if stored is None else stored.account_ref, refs)
        return found is AccountCheck.OTHER_ACCOUNT

    def _held_for_other_account(
        self, read: _Read, settings: AccountSettings
    ) -> FileOutcome:
        return FileOutcome(
            name=read.name,
            outcome=Outcome.HELD,
            broker=read.broker,
            kind=read.kind,
            held=HeldReason.OTHER_ACCOUNT,
            account_id=settings.id,
        )

    def _is_duplicate(self, read: _Read) -> bool:
        with self._store.unit_of_work() as session:
            return session.imported_hash_exists(read.file_hash)

    def _record_if_duplicate(self, read: _Read) -> bool:
        with self._store.unit_of_work() as session:
            if not session.imported_hash_exists(read.file_hash):
                return False
            account = self._account(session, read.broker)
            session.add_import_file(
                self._record(read, ImportStatus.DUPLICATE, 0, 0, ()), account
            )
        return True

    def _holdings(
        self, read: _Read, result: ParseResult, settings: AccountSettings
    ) -> FileOutcome:
        rows = cast(tuple[HoldingRow, ...], result.rows)
        found = snapshot_as_of(rows)
        assert not isinstance(found, RowError)  # an error fails the file
        if found is not None:
            answer: AsOfAnswer | None = AsOfAnswer(found, AsOfSource.EXPORT)
        else:
            modified = _readable(lambda: self._folder.modified(read.name))
            # Asked before the unit of work, so that no transaction waits for the user
            answer = self._confirm_as_of(
                read.name, modified.astimezone(self._zone).date()
            )
        if answer is None:
            return FileOutcome(
                name=read.name,
                outcome=Outcome.HELD,
                broker=read.broker,
                kind=read.kind,
                held=HeldReason.NO_SNAPSHOT_DATE,
            )
        warnings = result.warnings
        if not rows:
            warnings += (RowWarning(ExportKind.HOLDINGS, None, EMPTY_SNAPSHOT),)
        now = self._clock.now()
        try:
            with self._store.unit_of_work() as session:
                account = self._checked_account(session, read.broker, rows)
                file_id = session.add_import_file(
                    self._record(read, ImportStatus.IMPORTED, len(rows), 0, warnings),
                    account,
                )
                snapshot_id = session.add_snapshot(
                    account,
                    PortfolioSnapshot(
                        id=None,
                        account_broker=read.broker,
                        as_of=answer.as_of,
                        as_of_source=answer.source,
                        import_file_id=file_id,
                        imported_at=now,
                        holdings=rows,
                    ),
                )
                current = session.current_snapshot(account)
        except _HeldBack:
            return self._held_for_other_account(read, settings)
        notes = [] if current and current.id == snapshot_id else [Note.NOT_CURRENT]
        notes += self._move(read.name, "processed")
        return self._outcome(
            read,
            Outcome.IMPORTED,
            rows_new=len(rows),
            warnings=warnings,
            notes=tuple(notes),
        )

    def _transactions(
        self, read: _Read, result: ParseResult, settings: AccountSettings
    ) -> FileOutcome:
        rows = cast(tuple[TransactionRow, ...], result.rows)
        try:
            with self._store.unit_of_work() as session:
                account = self._checked_account(session, read.broker, rows)
                stored = session.stored_transactions(
                    account, [row.dedup_key for row in rows]
                )
                new = [row for row in rows if row.dedup_key not in stored]
                warnings = result.warnings + tuple(
                    RowWarning(
                        ExportKind.TRANSACTIONS,
                        row.row_number,
                        f"changed row: {', '.join(fields)}",
                    )
                    for row in rows
                    if row.dedup_key in stored
                    and (fields := _changed(stored[row.dedup_key], row))
                )
                duplicates = len(rows) - len(new)
                file_id = session.add_import_file(
                    self._record(
                        read, ImportStatus.IMPORTED, len(new), duplicates, warnings
                    ),
                    account,
                )
                session.add_transactions(account, file_id, new)
        except _HeldBack:
            return self._held_for_other_account(read, settings)
        return self._outcome(
            read,
            Outcome.IMPORTED,
            rows_new=len(new),
            rows_duplicate=duplicates,
            warnings=warnings,
            notes=self._move(read.name, "processed"),
        )

    def _account(self, session: LedgerSession, broker: str) -> StoredAccount:
        """The stored row of the broker's account, created on first use."""
        return session.account(broker) or session.create_account(
            broker, self._clock.now()
        )

    def _checked_account(
        self,
        session: LedgerSession,
        broker: str,
        rows: Sequence[HoldingRow] | Sequence[TransactionRow],
    ) -> StoredAccount:
        """The account, with the file's ref stored if it is the first one seen."""
        account = self._account(session, broker)
        found = check_account(account.account_ref, [row.account_ref for row in rows])
        if found is AccountCheck.OTHER_ACCOUNT:
            raise _HeldBack
        if isinstance(found, SetAccountRef):
            account = session.set_account_ref(account, found.ref)
        return account

    def _record(
        self,
        read: _Read,
        status: ImportStatus,
        rows_new: int,
        rows_duplicate: int,
        warnings: tuple[RowWarning, ...],
    ) -> ImportFile:
        return ImportFile(
            broker=read.broker,
            kind=read.kind,
            mapping_version=read.mapping_version,
            file_hash=read.file_hash,
            received_at=self._clock.now(),
            status=status,
            reason=None,
            rows_new=rows_new,
            rows_duplicate=rows_duplicate,
            error_count=0,
            warnings=warnings,
        )

    def _fail(
        self,
        name: str,
        reason: FailureReason,
        read: _Read | None = None,
        errors: tuple[RowError, ...] = (),
    ) -> FileOutcome:
        """Record the failure, move the file to `failed/` and write its report."""
        known = (
            _Known()
            if read is None
            else _Known(read.broker, read.kind, read.mapping_version, read.file_hash)
        )
        self._record_failure(known, reason, len(errors))
        return self._set_aside(name, known, reason, errors)

    def _internal_failure(self, name: str) -> FileOutcome:
        """Fail the file for an unexpected error, keeping what was known.

        Its unit of work, if any, has rolled back. If even the failure cannot be
        recorded, such as when the database is gone, the file stays where it is.
        """
        known, reason = self._known, FailureReason.INTERNAL_ERROR
        try:
            self._record_failure(known, reason, 0)
        except Exception:  # noqa: BLE001 - the file stays for the next import
            return FileOutcome(
                name=name,
                outcome=Outcome.FAILED,
                broker=known.broker,
                kind=known.kind,
                reason=reason,
                notes=(Note.NOT_MOVED,),
            )
        return self._set_aside(name, known, reason, ())

    def _record_failure(
        self, known: _Known, reason: FailureReason, error_count: int
    ) -> None:
        record = ImportFile(
            broker=known.broker,
            kind=known.kind,
            mapping_version=known.mapping_version,
            file_hash=known.file_hash,
            received_at=self._clock.now(),
            status=ImportStatus.FAILED,
            reason=reason,
            rows_new=0,
            rows_duplicate=0,
            error_count=error_count,
            warnings=(),
        )
        with self._store.unit_of_work() as session:
            account = (
                None if known.broker is None else self._account(session, known.broker)
            )
            session.add_import_file(record, account)

    def _set_aside(
        self,
        name: str,
        known: _Known,
        reason: FailureReason,
        errors: tuple[RowError, ...],
    ) -> FileOutcome:
        """Move the file to `failed/` and write its report beside it."""
        text = error_report(
            reason,
            max_file_mb=self._max_file_mb,
            checked=self._reader.checked(),
            broker=known.broker,
            kind=known.kind,
            mapping_version=known.mapping_version,
            errors=errors,
        )
        report: str | None = None
        notes: tuple[Note, ...] = ()
        try:
            moved = self._folder.move(name, "failed")
        except OSError:
            notes = (Note.NOT_MOVED,)
        else:
            self.moved.append(("failed", moved))
            try:
                report = self._folder.write_report(moved, text)
            except OSError:
                notes = (Note.NO_REPORT,)
        return FileOutcome(
            name=name,
            outcome=Outcome.FAILED,
            broker=known.broker,
            kind=known.kind,
            reason=reason,
            error_count=len(errors),
            report=report,
            notes=notes,
        )

    def _move(self, name: str, to: Destination) -> tuple[Note, ...]:
        """Move after the commit. If it fails, the next run finds the file's hash."""
        try:
            moved = self._folder.move(name, to)
        except OSError:
            return (Note.NOT_MOVED,)
        self.moved.append((to, moved))
        return ()

    def _outcome(
        self,
        read: _Read,
        outcome: Outcome,
        *,
        rows_new: int = 0,
        rows_duplicate: int = 0,
        warnings: tuple[RowWarning, ...] = (),
        notes: tuple[Note, ...] = (),
    ) -> FileOutcome:
        return FileOutcome(
            name=read.name,
            outcome=outcome,
            broker=read.broker,
            kind=read.kind,
            rows_new=rows_new,
            rows_duplicate=rows_duplicate,
            warnings=warnings,
            notes=notes,
        )


def _candidates(rows: Sequence[TransactionRow]) -> list[FillCandidate]:
    """The rows of a transactions file that can give a holding its ISIN."""
    return [
        FillCandidate(
            name=row.name,
            ticker=row.ticker,
            isin=row.isin,
            price_currency=row.price.currency if row.price else None,
        )
        for row in rows
        if row.isin is not None and isin_is_valid(row.isin)
    ]


def _unreadable(name: str, known: _Known) -> FileOutcome:
    return FileOutcome(
        name=name,
        outcome=Outcome.HELD,
        broker=known.broker,
        kind=known.kind,
        held=HeldReason.UNREADABLE,
    )


def _held_for_isin_gaps(read: _Read, gaps: tuple[IsinGap, ...]) -> FileOutcome:
    return FileOutcome(
        name=read.name,
        outcome=Outcome.HELD,
        broker=read.broker,
        kind=read.kind,
        held=HeldReason.ISIN_GAPS,
        isin_gaps=gaps,
    )


def _changed(stored: TransactionRow, new: TransactionRow) -> tuple[str, ...]:
    """The canonical fields that differ. The account ref is kept on the account, and
    checked there, so a stored row does not repeat it."""
    return tuple(f for f in changed_fields(stored, new) if f != "account_ref")


def _readable[T](operation: Callable[[], T]) -> T:
    """Run a file system read; a refusal holds the file back."""
    try:
        return operation()
    except OSError:
        raise _Unreadable from None
