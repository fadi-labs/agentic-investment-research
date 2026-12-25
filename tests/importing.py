"""In-memory fakes of the import's ports (research R2), for unit and property tests.

Every file, account reference, amount and instrument is made up.
"""

import copy
import hashlib
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from agentic_investment_research.application.update.importing import (
    Destination,
    ImportRunning,
    RetentionResult,
    StoredAccount,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    HoldingRow,
    ParseResult,
    RowError,
    RowWarning,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    FillCandidate,
    isin_is_valid,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    ImportFile,
    PortfolioSnapshot,
    Transaction,
    current_snapshot,
)


@dataclass
class FakeFile:
    data: bytes
    modified: datetime


@dataclass
class FakeFolder:
    """The three folders as maps of name to file. Counts the bytes it hands out."""

    now: datetime
    imports: dict[str, FakeFile] = field(default_factory=dict)
    processed: dict[str, FakeFile] = field(default_factory=dict)
    failed: dict[str, FakeFile] = field(default_factory=dict)
    reports: dict[str, str] = field(default_factory=dict)
    missing: bool = False
    bytes_read: dict[str, int] = field(default_factory=dict)
    fail_moves: bool = False
    fail_reports: bool = False
    # Files that cannot be read, by the first operation that fails on them
    unreadable: dict[str, str] = field(default_factory=dict)

    def _check(self, name: str, operation: str) -> None:
        if self.unreadable.get(name) == operation:
            raise PermissionError("synthetic: open in another program")

    def put(self, name: str, data: bytes, modified: datetime | None = None) -> None:
        self.imports[name] = FakeFile(data, modified or self.now)

    def prepare(self) -> bool:
        missing, self.missing = self.missing, False
        return missing

    def files(self) -> list[str]:
        return sorted(self.imports)

    def size(self, name: str) -> int:
        self._check(name, "size")
        return len(self.imports[name].data)

    def _hand_out(self, name: str, data: bytes) -> bytes:
        self.bytes_read[name] = max(self.bytes_read.get(name, 0), len(data))
        return data

    def prefix(self, name: str, size: int) -> bytes:
        self._check(name, "prefix")
        return self._hand_out(name, self.imports[name].data[:size])

    def read(self, name: str) -> bytes:
        self._check(name, "read")
        return self._hand_out(name, self.imports[name].data)

    def modified(self, name: str) -> datetime:
        self._check(name, "modified")
        return self.imports[name].modified

    def move(self, name: str, to: Destination) -> str:
        if self.fail_moves:
            raise OSError("synthetic move failure")
        target = self.processed if to == "processed" else self.failed
        moved, number = name, 0
        while moved in target:
            number += 1
            moved = f"{name} ({number})"
        target[moved] = replace(self.imports.pop(name), modified=self.now)
        return moved

    def write_report(self, moved: str, text: str) -> str:
        if self.fail_reports:
            raise OSError("synthetic report failure")
        place = f"failed/{moved}.error.txt"
        self.reports[place] = text
        return place

    retention: RetentionResult = field(default_factory=lambda: RetentionResult(0, 0))
    retention_calls: list[tuple[datetime, int]] = field(default_factory=list)

    retention_moved: list[tuple[Destination, str]] = field(default_factory=list)

    def delete_old(
        self,
        now: datetime,
        days: int,
        moved: Collection[tuple[Destination, str]] = (),
    ) -> RetentionResult:
        self.retention_calls.append((now, days))
        self.retention_moved = list(moved)
        return self.retention


class FakeReader:
    """Recognises a file by its first bytes, and returns the result planted for it."""

    prefix_size = 16

    def __init__(self) -> None:
        self.results: dict[bytes, ParseResult] = {}
        self.versions: dict[str, int] = {"nordnet": 1, "examplebroker": 1}
        self.parsed: list[bytes] = []
        # Files whose parse raises an unexpected error, with its message
        self.raising: dict[bytes, str] = {}

    def plant(self, result: ParseResult, tag: str) -> bytes:
        """Return the bytes of a file that parses to `result`."""
        data = f"{tag:<16}".encode()[:16] + f"|{len(self.results)}".encode()
        self.results[data] = result
        return data

    def detect(self, prefix: bytes) -> tuple[str, ExportKind] | None:
        assert len(prefix) <= self.prefix_size
        found = [r for d, r in self.results.items() if d[: self.prefix_size] == prefix]
        return (found[0].broker, found[0].kind) if len(found) == 1 else None

    def checked(self) -> list[tuple[str, ExportKind]]:
        return [(b, k) for b in self.versions for k in ExportKind]

    def mapping_version(self, broker: str) -> int:
        return self.versions[broker]

    # The headers of the canonical fields, as a mapping names them
    labels: dict[str, str] = {"broker_txn_id": "Id", "as_of": "Valuation date"}

    def column_label(self, broker: str, kind: ExportKind, field: str) -> str | None:
        return self.labels.get(field)

    def parse(self, broker: str, kind: ExportKind, data: bytes) -> ParseResult:
        self.parsed.append(data)
        if data in self.raising:
            raise RuntimeError(self.raising[data])
        result = self.results[data]
        assert (result.broker, result.kind) == (broker, kind)
        return result


@dataclass
class _State:
    accounts: list[StoredAccount] = field(default_factory=list)
    files: list[ImportFile] = field(default_factory=list)
    file_accounts: list[str | None] = field(default_factory=list)
    snapshots: list[PortfolioSnapshot] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)


class FakeSession:
    def __init__(self, state: _State, store: "FakeStore") -> None:
        self._state = state
        self._store = store

    def _write(self) -> None:
        if self._store.failing_writes:
            raise RuntimeError("synthetic failure while storing")

    def account(self, broker: str) -> StoredAccount | None:
        return next((a for a in self._state.accounts if a.broker == broker), None)

    def create_account(self, broker: str, created_at: datetime) -> StoredAccount:
        assert self.account(broker) is None
        account = StoredAccount(len(self._state.accounts) + 1, broker, None)
        self._state.accounts.append(account)
        return account

    def set_account_ref(self, account: StoredAccount, ref: str) -> StoredAccount:
        index = self._state.accounts.index(account)
        assert account.account_ref is None
        changed = replace(account, account_ref=ref)
        self._state.accounts[index] = changed
        return changed

    def imported_hash_exists(self, file_hash: str) -> bool:
        return any(
            f.file_hash == file_hash and f.status == "imported"
            for f in self._state.files
        )

    def add_import_file(self, record: ImportFile, account: StoredAccount | None) -> int:
        if self._store.failing_records:
            raise RuntimeError("synthetic failure while recording")
        file_id = len(self._state.files) + 1
        assert not (
            record.status == "imported"
            and self.imported_hash_exists(record.file_hash or "")
        )
        self._state.files.append(replace(record, id=file_id))
        self._state.file_accounts.append(None if account is None else account.broker)
        return file_id

    def add_snapshot(self, account: StoredAccount, snapshot: PortfolioSnapshot) -> int:
        self._write()
        snapshot_id = len(self._state.snapshots) + 1
        assert snapshot.account_broker == account.broker
        self._state.snapshots.append(replace(snapshot, id=snapshot_id))
        return snapshot_id

    def current_snapshot(self, account: StoredAccount) -> PortfolioSnapshot | None:
        found = current_snapshot(
            s for s in self._state.snapshots if s.account_broker == account.broker
        )
        return None if found is None else replace(found, holdings=())

    def stored_transactions(
        self, account: StoredAccount, keys: Collection[str]
    ) -> dict[str, TransactionRow]:
        return {
            t.row.dedup_key: t.row
            for t in self._state.transactions
            if t.account_broker == account.broker and t.row.dedup_key in keys
        }

    def fill_candidates(self, account: StoredAccount) -> tuple[FillCandidate, ...]:
        return tuple(
            FillCandidate(
                name=t.row.name,
                ticker=t.row.ticker,
                isin=t.row.isin,
                price_currency=t.row.price.currency if t.row.price else None,
            )
            for t in self._state.transactions
            if t.account_broker == account.broker
            and t.row.isin is not None
            and isin_is_valid(t.row.isin)
        )

    def add_transactions(
        self,
        account: StoredAccount,
        import_file_id: int,
        rows: Sequence[TransactionRow],
    ) -> None:
        self._write()
        stored = self.stored_transactions(account, {r.dedup_key for r in rows})
        # The unique key of the table
        assert not stored
        assert len({r.dedup_key for r in rows}) == len(rows)
        self._state.transactions += [
            Transaction(
                account_broker=account.broker, import_file_id=import_file_id, row=r
            )
            for r in rows
        ]


class FakeStore:
    """Commits a unit of work only when its block ends without an error."""

    def __init__(self) -> None:
        self.state = _State()
        self.locked = False
        self.units = 0
        self.failing_writes = False  # set to make each snapshot or ledger write fail
        self.failing_records = False  # set to make each import record fail

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        if self.locked:
            raise ImportRunning
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    @contextmanager
    def unit_of_work(self) -> Iterator[FakeSession]:
        self.units += 1
        working = copy.deepcopy(self.state)
        yield FakeSession(working, self)
        self.state = working

    # Reads for tests

    @property
    def files(self) -> list[ImportFile]:
        return self.state.files

    @property
    def snapshots(self) -> list[PortfolioSnapshot]:
        return self.state.snapshots

    @property
    def transactions(self) -> list[Transaction]:
        return self.state.transactions

    @property
    def accounts(self) -> list[StoredAccount]:
        return self.state.accounts


def holdings_result(
    rows: Sequence[HoldingRow],
    broker: str = "nordnet",
    warnings: Sequence[RowWarning] = (),
    errors: Sequence[RowError] = (),
    readable: Sequence[HoldingRow] = (),
) -> ParseResult:
    return ParseResult(
        broker=broker,
        kind=ExportKind.HOLDINGS,
        mapping_version=1,
        rows=tuple(rows),
        warnings=tuple(warnings),
        errors=tuple(errors),
        readable_rows=tuple(readable),
    )


def transactions_result(
    rows: Sequence[TransactionRow],
    broker: str = "nordnet",
    warnings: Sequence[RowWarning] = (),
    errors: Sequence[RowError] = (),
    readable: Sequence[TransactionRow] = (),
) -> ParseResult:
    return ParseResult(
        broker=broker,
        kind=ExportKind.TRANSACTIONS,
        mapping_version=1,
        rows=tuple(rows),
        warnings=tuple(warnings),
        errors=tuple(errors),
        readable_rows=tuple(readable),
    )


def holding(row: int, **changes: object) -> HoldingRow:
    values: dict[str, object] = {
        "row_number": row,
        "account_ref": None,
        "name": f"Synthetic Holding {row}",
        # Valid, so that the holding needs no override (spec 011); tests of a gap
        # pass `isin=None`
        "isin": "DK0000000019",
        "ticker": None,
        "exchange": None,
        "currency": "DKK",
        "quantity": Decimal(row),
        "avg_cost": Amount(Decimal("100.50"), "DKK"),
        "last_price": None,
        "as_of": None,
    }
    values.update(changes)
    return HoldingRow(**values)  # type: ignore[arg-type]


def transaction(row: int, key: str | None = None, **changes: object) -> TransactionRow:
    values: dict[str, object] = {
        "row_number": row,
        "dedup_key": key or f"nordnet:id:{900000000 + row}",
        "broker_txn_id": None,
        "account_ref": None,
        "trade_date": date(2026, 3, 2),
        "settle_date": None,
        "booking_date": None,
        "type": TransactionType.DEPOSIT,
        "reversal": False,
        "isin": None,
        "ticker": None,
        "name": None,
        "quantity": None,
        "price": None,
        "fees": None,
        "brokerage": None,
        "cost_basis": None,
        "realised_result": None,
        "amount": Amount(Decimal(f"{row}.00"), "DKK"),
        "fx_rate": None,
        "fx_direction": None,
        "cancelled_on": None,
        "pair_ref": None,
        "text": None,
    }
    values.update(changes)
    return TransactionRow(**values)  # type: ignore[arg-type]


# A whole import with planted values, for the log and trace tests (US3-AS7, SC-005)

PLANTED_REF = "Plantedref" + "0" * 54
PLANTED_TEXT = "Plantedtext Qx"
PLANTED_ERROR = "Plantederror Qx"


@dataclass
class PlantedImport:
    folder: FakeFolder
    reader: FakeReader
    store: FakeStore
    secrets: list[str]  # names, refs, hashes and cells that must not be shown


def planted_import(now: datetime) -> PlantedImport:
    """Files of every outcome, each holding planted values in its name and rows."""
    folder, reader, store = FakeFolder(now), FakeReader(), FakeStore()
    planted = [
        (
            "Plantedname-a.csv",
            transactions_result(
                [transaction(2, account_ref=PLANTED_REF, text=PLANTED_TEXT)],
                warnings=[RowWarning(ExportKind.TRANSACTIONS, 2, "type is unknown")],
            ),
        ),
        (
            "Plantedname-b.csv",
            transactions_result(
                [], errors=[RowError(ExportKind.TRANSACTIONS, 3, "Beløb", "bad")]
            ),
        ),
        ("Plantedname-c.csv", holdings_result([holding(2, account_ref="other")])),
        ("Plantedname-d.csv", transactions_result([transaction(4)])),
    ]
    secrets = [PLANTED_REF, PLANTED_TEXT, PLANTED_ERROR, "Plantedname"]
    for name, result in planted:
        data = reader.plant(result, name)
        folder.put(name, data)
        secrets.append(hashlib.sha256(data).hexdigest())
    # An unexpected error, whose text quotes the file
    reader.raising[folder.imports["Plantedname-d.csv"].data] = PLANTED_ERROR
    folder.put("Plantedname-e.txt", b"Synthetic notes, no export")
    return PlantedImport(folder, reader, store, secrets)
