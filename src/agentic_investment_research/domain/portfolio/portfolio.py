"""The stored portfolio: accounts, imported files, snapshots and the ledger.

Plain values and the rules that need no files or database. A snapshot and a
transaction are never changed once stored; the ledger only grows.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from enum import StrEnum

from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    HoldingRow,
    RowError,
    RowWarning,
    TransactionRow,
)


class ImportStatus(StrEnum):
    IMPORTED = "imported"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class FailureReason(StrEnum):
    TOO_LARGE = "too_large"
    UNRECOGNISED = "unrecognised"
    INVALID_ROWS = "invalid_rows"
    # An unexpected error while handling the file. It keeps what was known by then
    INTERNAL_ERROR = "internal_error"


class AsOfSource(StrEnum):
    """Where a snapshot's date came from."""

    EXPORT = "export"
    FILE_TIME = "file_time"  # the file's modification date, accepted by the user
    USER = "user"  # typed, or given with --as-of


# Failures before the file is read past its header: no hash, broker, kind or version
_UNREAD = frozenset({FailureReason.TOO_LARGE, FailureReason.UNRECOGNISED})
_IDENTITY = ("broker", "kind", "mapping_version")


@dataclass(frozen=True, kw_only=True)
class Account:
    """The broker's one account. The id and type come from the settings."""

    id: str
    broker: str
    type: str
    account_ref: str | None  # the keyed hash of the account number, once seen


@dataclass(frozen=True, kw_only=True)
class ImportFile:
    """One file handled by `import`. It never holds the file's name or content."""

    broker: str | None
    kind: ExportKind | None
    mapping_version: int | None
    file_hash: str | None  # SHA-256 of the bytes read, in lower-case hex
    received_at: datetime  # UTC
    status: ImportStatus
    reason: FailureReason | None
    rows_new: int
    rows_duplicate: int
    error_count: int
    warnings: tuple[RowWarning, ...]
    id: int | None = None  # None until stored

    def __post_init__(self) -> None:
        failed = self.status is ImportStatus.FAILED
        if (self.reason is not None) != failed:
            raise ValueError("reason must be set exactly when the file failed")
        known = [getattr(self, n) is not None for n in _IDENTITY]
        if self.reason is FailureReason.INTERNAL_ERROR:
            # It may have failed at any step: known, read, or neither
            for name, there in zip(_IDENTITY, known, strict=True):
                if there != known[0]:
                    raise ValueError(f"{name} must be set exactly with the broker")
            if self.file_hash is not None and not known[0]:
                raise ValueError("file_hash needs the broker: a read file is known")
        else:
            unread = self.reason in _UNREAD
            if (self.file_hash is None) != unread:
                raise ValueError(
                    "file_hash must be set exactly when the whole file was read"
                )
            for name, there in zip(_IDENTITY, known, strict=True):
                if there == unread:
                    raise ValueError(
                        f"{name} must be set exactly when the file was known"
                    )
        for name in ("rows_new", "rows_duplicate", "error_count"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")
        if self.status is not ImportStatus.IMPORTED:
            for name in ("rows_new", "rows_duplicate"):
                if getattr(self, name):
                    raise ValueError(f"{name} must be 0 unless the file was imported")
        if (self.error_count > 0) != (self.reason is FailureReason.INVALID_ROWS):
            raise ValueError("error_count must be above 0 exactly for invalid rows")
        if self.received_at.utcoffset() != timedelta(0):
            raise ValueError("received_at must be a time in UTC")


@dataclass(frozen=True, kw_only=True)
class PortfolioSnapshot:
    """The holdings of an account on a day. May be empty: the account held nothing."""

    id: int | None
    account_broker: str
    as_of: date
    as_of_source: AsOfSource
    import_file_id: int | None
    imported_at: datetime  # UTC
    holdings: tuple[HoldingRow, ...]


@dataclass(frozen=True, kw_only=True)
class Transaction:
    """A ledger row. `row.dedup_key` is unique per account."""

    account_broker: str
    import_file_id: int | None
    row: TransactionRow


class AccountCheck(StrEnum):
    OK = "ok"
    OTHER_ACCOUNT = "other_account"


@dataclass(frozen=True)
class SetAccountRef:
    """The file is the account's, and its ref is the first one seen."""

    ref: str


def snapshot_as_of(rows: Sequence[HoldingRow]) -> date | None | RowError:
    """The one date of the rows, None when no row has one, or an error.

    The error is on the first row whose date differs from the first row's.
    """
    if not rows:
        return None
    first = rows[0].as_of
    for row in rows[1:]:
        if row.as_of != first:
            return RowError(
                ExportKind.HOLDINGS,
                row.row_number,
                "as_of",
                "differs from the date of the rows before it",
            )
    return first


def check_account(
    stored_ref: str | None, refs_in_file: Iterable[str | None]
) -> AccountCheck | SetAccountRef:
    """Tell whether a file belongs to the broker's one account."""
    refs = {ref for ref in refs_in_file if ref is not None}
    if not refs:
        return AccountCheck.OK
    if len(refs) > 1:
        return AccountCheck.OTHER_ACCOUNT
    (ref,) = refs
    if stored_ref is None:
        return SetAccountRef(ref)
    return AccountCheck.OK if ref == stored_ref else AccountCheck.OTHER_ACCOUNT


_COMPARED = tuple(f.name for f in fields(TransactionRow) if f.name != "row_number")


def changed_fields(stored: TransactionRow, new: TransactionRow) -> tuple[str, ...]:
    """The canonical fields that differ, by name only, never by value."""
    return tuple(
        sorted(
            name for name in _COMPARED if getattr(stored, name) != getattr(new, name)
        )
    )


def repeated_ids(rows: Iterable[TransactionRow]) -> tuple[RowError, ...]:
    """An error for each row whose de-duplication key came earlier in the file.

    A fingerprint key counts its occurrences, so only a repeated transaction id can
    repeat a key.
    """
    seen: set[str] = set()
    errors: list[RowError] = []
    for row in rows:
        if row.dedup_key in seen:
            errors.append(
                RowError(
                    ExportKind.TRANSACTIONS,
                    row.row_number,
                    "broker_txn_id",
                    "repeated transaction id",
                )
            )
        seen.add(row.dedup_key)
    return tuple(errors)


def current_snapshot(
    snapshots: Iterable[PortfolioSnapshot],
) -> PortfolioSnapshot | None:
    """The snapshot with the latest date; on the same date, the last imported."""
    return max(
        snapshots, key=lambda s: (s.as_of, s.imported_at, s.id or 0), default=None
    )


def is_expired(modified: datetime, now: datetime, days: int) -> bool:
    """Whether a file modified then is older than `days` days at `now`."""
    return now - modified > timedelta(days=days)
