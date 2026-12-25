"""The whole import against a real PostgreSQL and temporary folders (NFR-055).

Uses the synthetic samples of spec 008. Every account number, amount and instrument
in them is made up.
"""

import codecs
import hashlib
import itertools
import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.update.importing import (
    AsOfAnswer,
    HeldReason,
    ImportSummary,
    Note,
    Outcome,
    RetentionResult,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    HoldingRow,
    ParseResult,
    RowError,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    AsOfSource,
    FailureReason,
    ImportFile,
    ImportStatus,
)
from agentic_investment_research.infrastructure.brokers.export_reader import (
    MappingExportReader,
)
from agentic_investment_research.infrastructure.brokers.import_folder import (
    FileSystemImportFolder,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.parser import (
    parse_export,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.ledger import (
    PostgresLedger,
    PostgresSession,
)
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli import main as main_module
from agentic_investment_research.interfaces.cli.main import main
from tests.integration.conftest import Query
from tests.support.brokers import HASH_KEY, SAMPLES, loaded_mapping, write_overrides

NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
FILE_DATE = date(2026, 12, 8)
NORDNET = AccountSettings(
    id="depot", broker="nordnet", type="regular", label="Synthetic depot"
)


def use(settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the app at the test server, the test's own database and a hash key."""
    assert settings.user and settings.password
    for name, value in {
        "HOST": settings.host,
        "PORT": str(settings.port),
        "NAME": settings.name,
        "USER": settings.user.get_secret_value(),
        "PASSWORD": settings.password.get_secret_value(),
    }.items():
        monkeypatch.setenv(f"AIR_DATABASE__{name}", value)
    monkeypatch.setenv("AIR_BROKERS__ACCOUNT_HASH_KEY", HASH_KEY)
    monkeypatch.setenv("AIR_PROFILE", "test")


def no_fx_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every `import` asks for FX rates. The requests are refused without a network,
    but each takes a slot of the real limit, so a test that imports several times
    would sleep until the next minute. For tests that are not about that limit."""
    monkeypatch.setenv(
        "AIR_PROVIDERS__FRANKFURTER",
        "{rate_limit: {requests: 100000, per: minute}, timeout_seconds: 15,"
        " max_retries: 3}",
    )


@pytest.fixture
def loaded(
    root: Path,
    migrated: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> LoadedSettings[Settings]:
    """The real settings with one Nordnet account, in a temporary folder."""
    monkeypatch.chdir(root)
    use(migrated, monkeypatch)
    no_fx_wait(monkeypatch)
    # The samples keep their gaps, which spec 011 holds back unless an override closes
    # them: these tests import the samples for other reasons
    write_overrides(root)
    return configured([NORDNET])


def configured(
    accounts: list[AccountSettings], max_file_mb: int | None = None
) -> LoadedSettings[Settings]:
    """Load and validate effective settings with one synthetic account."""
    values = [account.model_dump() for account in accounts]
    os.environ["AIR_PORTFOLIO__ACCOUNTS"] = json.dumps(values)
    if max_file_mb is not None:
        os.environ["AIR_BROKERS__MAX_FILE_MB"] = str(max_file_mb)
    found = composition.load_settings()
    composition.prepare_database(found)
    return found


def put(root: Path, broker: str, kind: str, name: str | None = None) -> Path:
    target = root / "data/imports" / (name or f"{kind}.csv")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SAMPLES / broker / f"{kind}.csv", target)
    return target


def accept_file_date(name: str, file_date: date) -> AsOfAnswer:
    return AsOfAnswer(file_date, AsOfSource.FILE_TIME)


def run_import(loaded: LoadedSettings[Settings]) -> ImportSummary:
    return composition.run_update(loaded, accept_file_date, FrozenClock(NOW))


def parsed(broker: str, kind: ExportKind) -> tuple[HoldingRow | TransactionRow, ...]:
    data = (SAMPLES / broker / f"{kind}.csv").read_bytes()
    result = parse_export(
        loaded_mapping(broker).mapping, kind, data, SecretStr(HASH_KEY)
    )
    assert result.errors == ()
    return result.rows


def test_nordnet_samples_are_stored_field_by_field_and_moved(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    holdings_file = put(root, "nordnet", "holdings")
    put(root, "nordnet", "transactions")
    # 19:00 on 8 December in Copenhagen
    modified = datetime(2026, 12, 8, 18, tzinfo=UTC).timestamp()
    os.utime(holdings_file, (modified, modified))

    summary = run_import(loaded)

    assert [(o.name, o.outcome, o.broker, o.kind) for o in summary.outcomes] == [
        ("holdings.csv", Outcome.IMPORTED, "nordnet", ExportKind.HOLDINGS),
        ("transactions.csv", Outcome.IMPORTED, "nordnet", ExportKind.TRANSACTIONS),
    ]
    assert summary.succeeded
    assert sorted(p.name for p in (root / "data/imports").iterdir()) == [
        "failed",
        "processed",
    ]
    assert sorted(p.name for p in (root / "data/imports/processed").iterdir()) == [
        "holdings.csv",
        "transactions.csv",
    ]

    ledger = PostgresLedger(loaded.settings.database)
    with ledger.unit_of_work() as session:
        account = session.account("nordnet")
        assert account is not None
        (snapshot,) = session.snapshots(account)
        stored = [t.row for t in session.transactions(account)]
        files = session.import_files()

    # Holdings: the account and date live on the account and the snapshot
    holdings = parsed("nordnet", ExportKind.HOLDINGS)
    assert [repr(h) for h in snapshot.holdings] == [
        repr(replace(h, account_ref=None, as_of=None)) for h in holdings
    ]
    assert (snapshot.as_of, snapshot.as_of_source) == (FILE_DATE, AsOfSource.FILE_TIME)

    # Transactions, with each Decimal's scale (repr shows it) and every currency
    transactions = parsed("nordnet", ExportKind.TRANSACTIONS)
    assert [repr(t) for t in stored] == [
        repr(replace(t, account_ref=None)) for t in transactions
    ]
    refs = {t.account_ref for t in transactions} - {None}
    assert len(refs) == 1
    # The account keeps the keyed hash of the number, never the number itself
    assert {account.account_ref} == refs
    assert "12345678" not in repr(account)

    # The cancelled purchase and its partner, both kept, the partner as a reversal
    reversals = [t for t in stored if t.reversal]
    assert reversals, "the sample has an ANNULLERET KØB row"
    for reversal in reversals:
        partners = [
            t for t in stored if t.pair_ref == reversal.pair_ref and t is not reversal
        ]
        assert partners and reversal.pair_ref is not None
        assert any(p.cancelled_on is not None for p in partners)
    # The unclassified row, with its warning on the ImportFile
    assert any(t.type is TransactionType.UNCLASSIFIED for t in stored)
    # Instrument hints as given, and no instrument resolved
    assert {t.isin for t in stored} == {t.isin for t in transactions}

    holdings_record, transactions_record = files
    for record, kind, count in (
        (holdings_record, ExportKind.HOLDINGS, len(holdings)),
        (transactions_record, ExportKind.TRANSACTIONS, len(transactions)),
    ):
        data = (SAMPLES / "nordnet" / f"{kind}.csv").read_bytes()
        assert record.status is ImportStatus.IMPORTED
        assert (record.broker, record.kind, record.mapping_version) == (
            "nordnet",
            kind,
            3,
        )
        assert record.file_hash == hashlib.sha256(data).hexdigest()
        assert record.received_at == NOW
        assert (record.rows_new, record.rows_duplicate) == (count, 0)
        assert "csv" not in repr(record)
    assert snapshot.import_file_id == holdings_record.id
    assert [str(w) for w in transactions_record.warnings] == [
        "transactions, row 14: type KONVERTERING is not in the mapping; imported as "
        "unclassified"
    ]


def stored(loaded: LoadedSettings[Settings], broker: str = "nordnet") -> list[str]:
    """The stored transactions of the broker's account, by key and content."""
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        account = session.account(broker)
        rows = [] if account is None else session.transactions(account)
    return sorted(repr(replace(t.row, row_number=0)) for t in rows)


def records(loaded: LoadedSettings[Settings]) -> list[ImportFile]:
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        return session.import_files()


def table_counts(loaded: LoadedSettings[Settings]) -> dict[str, int]:
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        return {table: session.count(table) for table in TABLES}


TABLES = (
    "accounts",
    "import_files",
    "portfolio_snapshots",
    "snapshot_holdings",
    "transactions",
)
OVERLAP = SAMPLES / "nordnet/overlap"


def put_bytes(root: Path, name: str, data: bytes) -> Path:
    target = root / "data/imports" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def parsed_file(path: Path) -> list[str]:
    result = parse_export(
        loaded_mapping("nordnet").mapping,
        ExportKind.TRANSACTIONS,
        path.read_bytes(),
        SecretStr(HASH_KEY),
    )
    assert result.errors == ()
    return sorted(repr(replace(r, row_number=0, account_ref=None)) for r in result.rows)


# T011: importing again never stores a row twice


def test_a_byte_identical_copy_is_recorded_as_a_duplicate(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    before = stored(loaded)
    put(root, "nordnet", "transactions", "transactions (1).csv")

    (outcome,) = run_import(loaded).outcomes

    assert outcome.outcome is Outcome.DUPLICATE
    assert stored(loaded) == before
    first, second = records(loaded)
    assert second.status is ImportStatus.DUPLICATE
    assert second.file_hash == first.file_hash
    assert (root / "data/imports/processed/transactions (1).csv").exists()


def test_overlapping_exports_add_only_the_new_rows(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put_bytes(root, "a.csv", (OVERLAP / "transactions-jan-mar.csv").read_bytes())
    put_bytes(root, "b.csv", (OVERLAP / "transactions-feb-apr.csv").read_bytes())

    first, second = run_import(loaded).outcomes

    assert (first.rows_new, first.rows_duplicate) == (10, 0)
    assert (second.rows_new, second.rows_duplicate) == (5, 5)
    assert len(stored(loaded)) == 15


def test_a_changed_row_keeps_the_stored_one_and_warns(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    before = stored(loaded)
    text = (SAMPLES / "nordnet/transactions.csv").read_text(encoding="utf-8")
    changed = text.replace("Synthetic interest", "Synthetic interest, corrected")
    assert changed != text
    put_bytes(root, "again.csv", changed.encode())

    (outcome,) = run_import(loaded).outcomes

    assert (outcome.rows_new, outcome.rows_duplicate) == (0, 14)
    # The parser's warnings first, then the changed rows
    assert [str(w) for w in outcome.warnings] == [
        "transactions, row 14: type KONVERTERING is not in the mapping; imported as "
        "unclassified",
        "transactions, row 10: changed row: text",
    ]
    assert stored(loaded) == before
    assert [str(w) for w in records(loaded)[1].warnings] == [
        str(w) for w in outcome.warnings
    ]


def test_fingerprint_rows_of_an_overlapping_export_are_not_stored_again(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    loaded = with_examplebroker(root, settings, monkeypatch)
    put(root, "examplebroker", "transactions")
    run_import(loaded)
    before = stored(loaded, "examplebroker")
    # The same rows under another heading line: another file, the same rows
    data = (SAMPLES / "examplebroker/transactions.csv").read_text(encoding="utf-16")
    again = data.replace("Example Broker transactions", "Example Broker export", 1)
    assert again != data
    put_bytes(root, "again.csv", again.encode("utf-16"))

    (outcome,) = run_import(loaded).outcomes

    assert outcome.outcome is Outcome.IMPORTED
    assert outcome.rows_new == 0
    assert outcome.rows_duplicate == len(before)
    assert stored(loaded, "examplebroker") == before


def test_a_file_stored_but_not_moved_is_a_duplicate_on_the_next_run(
    root: Path, loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    put(root, "nordnet", "transactions")
    real_move = FileSystemImportFolder.move

    def refuse(self: FileSystemImportFolder, name: str, to: str) -> str:
        raise PermissionError("synthetic")

    monkeypatch.setattr(FileSystemImportFolder, "move", refuse)
    (first,) = run_import(loaded).outcomes
    monkeypatch.setattr(FileSystemImportFolder, "move", real_move)

    (second,) = run_import(loaded).outcomes

    assert (first.outcome, first.notes) == (Outcome.IMPORTED, (Note.NOT_MOVED,))
    assert second.outcome is Outcome.DUPLICATE
    assert len(stored(loaded)) == 14
    assert (root / "data/imports/processed/transactions.csv").exists()


# T012: the three overlapping exports, in every order, in a new database each


@pytest.mark.parametrize(
    "order",
    list(itertools.permutations(["jan-mar", "feb-apr", "mar-apr"])),
    ids="/".join,
)
def test_every_order_of_overlapping_exports_gives_the_same_ledger(
    root: Path, loaded: LoadedSettings[Settings], order: tuple[str, ...]
) -> None:
    files = [OVERLAP / f"transactions-{name}.csv" for name in order]
    union = sorted({row for file in files for row in parsed_file(file)})
    assert len(union) == 15
    for number, file in enumerate(files):
        put_bytes(root, f"{number}.csv", file.read_bytes())
        run_import(loaded)

    assert stored(loaded) == union
    assert all(r.status is ImportStatus.IMPORTED for r in records(loaded))
    assert sum(r.rows_new for r in records(loaded)) == 15


# T013: a bad file is set aside with a report, and nothing stored changes

FAULTS = SAMPLES / "nordnet/faults"
PLANTED = ["9.876,543.21", "9876", "2031-02-30", "Plantedtext Qx", "QZX9", "4.321,98"]
PLANTED += ["4321", "Plantedextra Qx", "Plantedname Qx", "12345678"]
FAULT_ERRORS = {
    "bad-number": ["transactions, row 3, Beløb: not a number in the mapping's style"],
    "bad-date": ["transactions, row 3, Handelsdag: not a date in the mapping's format"],
    "empty-required": [
        "transactions, row 3, Transaktionstype: required field is empty"
    ],
    "bad-currency": ["transactions, row 3, position 15: not a currency code"],
    "amount-without-currency": [
        "transactions, row 3, position 28: the currency of brokerage is empty"
    ],
    "too-many-fields": ["transactions, row 3: has 31 fields; the header has 30"],
    "too-few-fields": ["transactions, row 3: has 29 fields; the header has 30"],
    "buy-without-quantity-and-price": [
        "transactions, row 3: buy needs quantity and price"
    ],
    "dividend-without-instrument": [
        "transactions, row 3: dividend needs isin, ticker or name"
    ],
    "several-faults": [
        "transactions, row 3, Beløb: not a number in the mapping's style",
        "transactions, row 4, Handelsdag: not a date in the mapping's format",
        "transactions, row 5, Transaktionstype: required field is empty",
        "transactions, row 6, position 15: not a currency code",
        "transactions, row 7: has 31 fields; the header has 30",
    ],
    "holdings-empty-required": ["holdings, row 3, Antal: required field is empty"],
}


def _sample_lines() -> list[str]:
    return (SAMPLES / "nordnet/transactions.csv").read_text("utf-8").split("\n")


def _with_header(old: str, new: str) -> bytes:
    lines = _sample_lines()
    assert old in lines[0].split("\t")
    lines[0] = lines[0].replace(old, new, 1)
    return "\n".join(lines).encode()


def _bad_byte_in_row_3() -> bytes:
    lines = [line.encode() for line in _sample_lines()]
    assert b"Synthetic transfer in" in lines[2]
    lines[2] = lines[2].replace(b"Synthetic", b"Planted\xffname Qx")
    return b"\n".join(lines)


def _bad_byte_then_bad_number() -> bytes:
    """A bad byte in row 3, and a planted bad number in row 5: both are reported."""
    lines = _sample_lines()
    cells = lines[4].split("\t")
    assert cells[13] == "-1.279,00"
    cells[13] = "9.876,543.21"
    lines[4] = "\t".join(cells)
    data = "\n".join(lines).encode().split(b"\n")
    data[2] = data[2].replace(b"Synthetic", b"Planted\xffname Qx")
    return b"\n".join(data)


def _bad_number_then_repeated_id() -> bytes:
    """Spec review finding 1: a bad number in row 5, and row 16 repeating row 3's
    Id. The parser finds one, the import the other; the report lists both."""
    lines = [line for line in _sample_lines() if line]
    assert len(lines) == 15
    cells = lines[4].split("\t")
    assert cells[13] == "-1.279,00"
    cells[13] = "9.876,543.21"
    lines[4] = "\t".join(cells)
    lines.append(lines[2])
    return ("\n".join(lines) + "\n").encode()


def _utf16_stray_byte_then_empty_quantity() -> bytes:
    """Holdings in UTF-16 with a stray byte in row 3, which shifts the bytes after
    it, and an empty quantity in row 4: the parser finds row 4 again."""
    text = (SAMPLES / "nordnet/holdings.csv").read_bytes().decode("utf-16")
    lines = text.split("\r\n")
    assert lines[3].startswith("Synthetic World ETF\tEUR\t12\t")
    lines[3] = lines[3].replace("\t12\t", "\t\t", 1)
    data = codecs.BOM_UTF16_LE + "\r\n".join(lines).encode("utf-16-le")
    name = "Synthetic Tech Inc".encode("utf-16-le")
    assert data.count(name) == 1
    return data.replace(name, "Plantedname Qx".encode("utf-16-le") + b"\x41")


# Encoding and header problems of spec 008, made from the sample (US3-AS3, US3-AS4)
MADE_FAULTS: dict[str, tuple[Callable[[], bytes], list[str]]] = {
    "made-encoding-error": (
        _bad_byte_in_row_3,
        ["transactions, row 3: not valid utf-8"],
    ),
    "made-encoding-error-then-bad-number": (
        _bad_byte_then_bad_number,
        [
            "transactions, row 3: not valid utf-8",
            "transactions, row 5, Beløb: not a number in the mapping's style",
        ],
    ),
    "holdings-made-utf16-stray-byte-then-empty-quantity": (
        _utf16_stray_byte_then_empty_quantity,
        [
            "holdings, row 3: not valid utf-16",
            "holdings, row 4, Antal: required field is empty",
        ],
    ),
    "made-bad-number-then-repeated-id": (
        _bad_number_then_repeated_id,
        [
            "transactions, row 5, Beløb: not a number in the mapping's style",
            "transactions, row 16, Id: repeated transaction id",
        ],
    ),
    "made-header-lacks-a-column": (
        lambda: _with_header("Transaktionstekst", "Plantedname Qx"),
        ["transactions: header lacks a column the mapping needs: Transaktionstekst"],
    ),
    "made-header-repeats-a-column": (
        lambda: _with_header("Værdipapirer", "ISIN"),
        [
            "transactions: header lacks a column the mapping needs: Værdipapirer",
            "transactions: header repeats a column the mapping reads by name: ISIN",
        ],
    ),
}


def fault(sample: str) -> tuple[bytes, list[str]]:
    if sample in MADE_FAULTS:
        make, errors = MADE_FAULTS[sample]
        return make(), errors
    return (FAULTS / f"{sample}.csv").read_bytes(), FAULT_ERRORS[sample]


@pytest.mark.parametrize("sample", sorted([*FAULT_ERRORS, *MADE_FAULTS]))
def test_a_fault_sample_changes_nothing_and_its_report_lists_every_error(
    root: Path, loaded: LoadedSettings[Settings], sample: str
) -> None:
    # A stored history first, which the bad file must leave as it is
    put(root, "nordnet", "transactions")
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = table_counts(loaded), stored(loaded)
    data, errors = fault(sample)
    put_bytes(root, f"{sample}.csv", data)

    (outcome,) = run_import(loaded).outcomes

    assert (outcome.outcome, outcome.reason, outcome.error_count) == (
        Outcome.FAILED,
        FailureReason.INVALID_ROWS,
        len(errors),
    )
    counts, rows = before
    assert stored(loaded) == rows
    assert table_counts(loaded) == {**counts, "import_files": 3}
    report = (root / f"data/imports/failed/{sample}.csv.error.txt").read_text(
        encoding="utf-8"
    )
    assert report.splitlines()[-len(errors) :] == errors
    assert report.splitlines()[0] == (
        f"Import failed: {len(errors)} error{'s' * (len(errors) > 1)}; "
        "nothing was stored"
    )
    for value in PLANTED:
        assert value not in report
    assert (root / f"data/imports/failed/{sample}.csv").read_bytes() == data
    record = records(loaded)[-1]
    assert (record.status, record.error_count) == (ImportStatus.FAILED, len(errors))
    assert record.reason is FailureReason.INVALID_ROWS
    assert record.file_hash == hashlib.sha256(data).hexdigest()
    assert (record.broker, record.kind, record.mapping_version) == (
        "nordnet",
        ExportKind.HOLDINGS
        if sample.startswith("holdings")
        else ExportKind.TRANSACTIONS,
        3,
    )


def test_a_large_or_unrecognised_file_is_set_aside_without_a_hash(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    monkeypatch.chdir(root)
    use(settings, monkeypatch)
    loaded = configured([NORDNET], max_file_mb=1)
    put_bytes(root, "big.csv", b"Synthetic " * (1024 * 1024 // 10 + 1))
    put_bytes(root, "notes.txt", b"Synthetic notes, no export\n")

    big, notes = run_import(loaded).outcomes

    assert (big.reason, notes.reason) == (
        FailureReason.TOO_LARGE,
        FailureReason.UNRECOGNISED,
    )
    failed = root / "data/imports/failed"
    assert (failed / "big.csv.error.txt").read_text(encoding="utf-8") == (
        "Import failed: larger than 1 MB (brokers.max_file_mb); not read\n"
    )
    assert (failed / "notes.txt.error.txt").read_text(encoding="utf-8") == (
        "Import failed: matched no enabled mapping. Checked: nordnet holdings, "
        "nordnet transactions\n"
    )
    assert [(r.reason, r.file_hash, r.broker) for r in records(loaded)] == [
        (FailureReason.TOO_LARGE, None, None),
        (FailureReason.UNRECOGNISED, None, None),
    ]
    assert table_counts(loaded)["accounts"] == 0


def test_a_repeated_id_names_the_header_in_the_report(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    lines = (SAMPLES / "nordnet/transactions.csv").read_text("utf-8").splitlines()
    # Row 3 again, as row 16
    put_bytes(root, "t.csv", "\n".join([*lines, lines[2]]).encode() + b"\n")

    (outcome,) = run_import(loaded).outcomes

    assert outcome.reason is FailureReason.INVALID_ROWS
    report = (root / "data/imports/failed/t.csv.error.txt").read_text("utf-8")
    assert report.splitlines()[-1] == (
        "transactions, row 16, Id: repeated transaction id"
    )
    assert stored(loaded) == []


def test_one_good_and_one_bad_file_exit_with_one(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put(root, "nordnet", "transactions", "a.csv")
    put_bytes(root, "b.csv", (FAULTS / "bad-number.csv").read_bytes())
    # The test profile reads no config/local, so the account comes from the
    # environment
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import"])

    assert main() == 1

    output = capsys.readouterr().out
    assert "a.csv: nordnet transactions, imported, 14 new" in output
    assert "b.csv: nordnet transactions, failed, 1 error" in output
    assert len(stored(loaded)) == 14


# T014: no account number, file name or planted value leaves the ledger's own columns


def test_nothing_sensitive_reaches_logs_spans_reports_or_other_columns(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    query: Query,
) -> None:
    """US3-AS7 and SC-005, through the command as the user runs it: its formatted
    log lines and its spans, written to the console."""
    monkeypatch.setenv("AIR_LOGGING__LEVEL", "DEBUG")
    tracing = {
        "exporter": "console",
        "otlp_endpoint": "http://localhost:4318/v1/traces",
        "otlp_timeout_seconds": 5,
    }
    monkeypatch.setenv("AIR_LOGGING__TRACING", json.dumps(tracing))
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import", "--yes"])
    put(root, "nordnet", "holdings", "Plantedname-holdings.csv")
    put(root, "nordnet", "transactions", "Plantedname-transactions.csv")
    samples = sorted([*FAULT_ERRORS, *MADE_FAULTS])
    for sample in samples:
        put_bytes(root, f"Plantedname-{sample}.csv", fault(sample)[0])
    put_bytes(root, "Plantedname-notes.txt", b"Synthetic notes\n")

    assert main() == 1

    output = capsys.readouterr()
    lines = [json.loads(line) for line in output.err.splitlines()]
    logs = [line for line in lines if "event" in line]
    spans = [line for line in lines if "event" not in line]
    # One event per file, then retention, between the command's own events
    events = [line["event"] for line in logs]
    assert events[0] == "command_started" and events[-1] == "command_finished"
    file_events = [e for e in events if e.startswith("import_file_")]
    assert sorted(file_events) == sorted(
        ["import_file_imported"] * 2 + ["import_file_failed"] * (len(samples) + 1)
    )
    assert "import_retention_finished" in events
    assert events.count("instruments_resolved") == 1
    for line in logs:
        assert set(line) <= {
            "timestamp",
            "level",
            "logger",
            "event",
            "run_id",
            "correlation_id",
            "command",
            "profile",
            "settings_hash",
            "settings_version",
            "duration_ms",
            "outcome",
            # The counts of the resolution run (spec 010)
            "instruments",
            "instruments_new",
            "instruments_completed",
            "instruments_unresolved",
            "links_changed",
            "skipped",
            "isin_gaps",
            # The market data events (spec 012): counts, a provider and a reason only
            "provider",
            "reason",
            "attempt",
            "requests",
            "fetched",
            "unchanged",
            "not_fetched",
            "failed",
            # The price history events (spec 013): counts only
            "backfilled",
            "extended",
            "pending",
            "split_lists",
            "splits_signalled",
            "computed",
            "unavailable",
            "already_stored",
            "waited_ms",
            # The filings, announcements and news events (spec 037): counts only
            "companies_matched",
            "filings_stored",
            "filings_unchanged",
            "stored",
            "malformed",
            "changed_upstream",
            "gaps",
            "unmatched",
            "ambiguous",
            "other_market",
        }, line
    (command,) = [span for span in spans if span["name"] == "import"]
    assert command["attributes"]["command"] == "import"
    assert command["attributes"]["outcome"] == "failed"

    # Spec 010, SC-006: the name, ISIN and market text of the holdings sample, which
    # resolution reads. The markets are the made-up ones of the samples
    instrument = ["Synthetic Bank A/S", "DK0000000019"]
    markets = ["Synthetic Copenhagen", "Synthetic Nasdaq", "Synthetic Xetra"]
    secret = ["12345678", "Plantedname", HASH_KEY, *PLANTED, *instrument]
    # The log lines without generated fields: their timestamps, ids and durations are
    # random digits and hex, so a short planted value can match them by chance
    shown = [json.dumps(without_generated(line), sort_keys=True) for line in lines]
    shown += [
        path.read_text("utf-8") for path in (root / "data/imports/failed").glob("*.txt")
    ]
    # Every stored value outside the canonical row fields, which hold what the
    # export says (an instrument's name, a free text)
    database = loaded.settings.database.name
    warnings = ""
    for table, columns in OUTSIDE_ROWS.items():
        statement = f"SELECT {', '.join(columns)} FROM {table}"  # noqa: S608
        found = query(database, statement)
        if table == "import_files":
            # The import's own row warning names an unknown market, by design
            warnings = repr([row[columns.index("warnings")] for row in found])
            found = [row[: columns.index("warnings")] for row in found]
        # Timestamps and UUIDs are generated too, and their digits match by chance
        shown += [
            repr([v for v in row if not isinstance(v, datetime | UUID)])
            for row in found
        ]
    assert all(market in warnings for market in markets)
    for text in [*shown, warnings]:
        for value in secret:
            assert value not in text, value
    for text in shown:
        for value in markets:
            assert value not in text, value
    # The hashes are only hex, so no cell or name hides in them
    hashes = query(
        database,
        "SELECT file_hash FROM import_files WHERE file_hash IS NOT NULL"
        " UNION ALL SELECT account_ref FROM accounts"
        " UNION ALL SELECT dedup_key FROM transactions",
    )
    assert hashes
    for (value,) in hashes:
        assert re.fullmatch(r"(nordnet:id:\d+)|[0-9a-f]{64}", str(value)), value
        assert value not in output.err


# Fields the code generates on each run. They hold no names, accounts or ISINs
GENERATED_FIELDS = frozenset(
    {
        "timestamp",
        "run_id",
        "correlation_id",
        "trace_id",
        "span_id",
        "trace_state",
        "start_time",
        "end_time",
        "settings_hash",
        "duration_ms",
        "waited_ms",
    }
)


def without_generated(value: object) -> object:
    """The log value with the generated fields removed, at every depth."""
    if isinstance(value, dict):
        return {
            key: without_generated(item)
            for key, item in value.items()
            if key not in GENERATED_FIELDS
        }
    if isinstance(value, list):
        return [without_generated(item) for item in value]
    return value


OUTSIDE_ROWS = {
    "accounts": ["id", "broker"],
    "import_files": [
        "id",
        "account_id",
        "broker",
        "kind",
        "mapping_version",
        "received_at",
        "status",
        "reason",
        "rows_new",
        "rows_duplicate",
        "error_count",
        "warnings",
    ],
    "portfolio_snapshots": ["*"],
}


# T016: one account per installation


EXAMPLE = AccountSettings(
    id="pension", broker="examplebroker", type="pension", label="Synthetic pension"
)


def with_examplebroker(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> LoadedSettings[Settings]:
    """Enable only the example broker, with its one matching account."""
    shutil.copyfile(
        SAMPLES / "examplebroker/examplebroker.yaml",
        root / "config/brokers/examplebroker.yaml",
    )
    monkeypatch.chdir(root)
    use(settings, monkeypatch)
    monkeypatch.setenv("AIR_BROKERS__ENABLED", '["examplebroker"]')
    write_overrides(root)  # for the gaps of the samples (spec 011)
    return configured([EXAMPLE])


SAMPLE_NUMBER = "87654321"  # the synthetic number in the example broker's sample
SECOND_NUMBER = "11223344"  # another synthetic account number than the sample's


def example_holdings(number: str | None = None) -> bytes:
    text = (SAMPLES / "examplebroker/holdings.csv").read_text("utf-8")
    assert SAMPLE_NUMBER in text and SECOND_NUMBER not in text
    return (text if number is None else text.replace(SAMPLE_NUMBER, number)).encode()


def test_another_account_number_is_held_back_and_nothing_is_stored(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    loaded = with_examplebroker(root, settings, monkeypatch)
    put_bytes(root, "a.csv", example_holdings())
    run_import(loaded)
    before = table_counts(loaded)
    put_bytes(root, "b.csv", example_holdings(SECOND_NUMBER))

    (outcome,) = run_import(loaded).outcomes

    assert (outcome.outcome, outcome.held, outcome.account_id) == (
        Outcome.HELD,
        HeldReason.OTHER_ACCOUNT,
        "pension",
    )
    assert table_counts(loaded) == before
    assert (root / "data/imports/b.csv").exists()
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        account = session.account("examplebroker")
    assert account is not None and account.account_ref is not None
    for value in (SAMPLE_NUMBER, SECOND_NUMBER, account.account_ref):
        assert value not in repr(outcome)
        assert value not in repr(account) or value == account.account_ref


def test_a_broker_without_an_account_fails_settings_before_import(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    loaded = with_examplebroker(root, settings, monkeypatch)
    put_bytes(root, "a.csv", example_holdings())
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", "[]")

    with pytest.raises(SettingsError, match="must have exactly one account"):
        composition.load_settings()

    assert table_counts(loaded) == dict.fromkeys(TABLES, 0)
    assert (root / "data/imports/a.csv").exists()


def test_a_renamed_account_id_keeps_its_history(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    loaded = with_examplebroker(root, settings, monkeypatch)
    put(root, "examplebroker", "transactions")
    run_import(loaded)
    renamed = AccountSettings(
        id="renamed", broker="examplebroker", type="pension", label="Renamed"
    )
    loaded = configured([renamed])
    put(root, "examplebroker", "holdings")

    (outcome,) = run_import(loaded).outcomes

    assert outcome.outcome is Outcome.IMPORTED
    assert table_counts(loaded)["accounts"] == 1


# T018: retention deletes old export files, never the rows read from them


def test_retention_keeps_the_rows_of_deleted_exports(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    rows = stored(loaded)
    days = loaded.settings.retention.imports_days
    later = NOW + timedelta(days=days, seconds=1)

    summary = composition.run_update(loaded, accept_file_date, FrozenClock(later))

    assert summary.retention == RetentionResult(1, 0)
    assert not (root / "data/imports/processed/transactions.csv").exists()
    assert stored(loaded) == rows
    assert len(records(loaded)) == 1


def test_an_empty_holdings_export_is_stored_with_a_file_warning(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    """The account holds nothing; the warning has no row (decision Q2)."""
    text = (SAMPLES / "nordnet/holdings.csv").read_bytes().decode("utf-16")
    header = text.split("\r\n")[0]
    path = put_bytes(root, "holdings.csv", (header + "\r\n").encode("utf-16"))
    modified = datetime(2026, 12, 8, 18, tzinfo=UTC).timestamp()
    os.utime(path, (modified, modified))

    (outcome,) = run_import(loaded).outcomes

    assert outcome.outcome is Outcome.IMPORTED
    expected = [
        "holdings: no holdings: the snapshot is empty, so the account holds nothing"
    ]
    assert [str(w) for w in outcome.warnings] == expected
    (record,) = records(loaded)
    assert [str(w) for w in record.warnings] == expected
    assert record.warnings[0].row is None
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        account = session.account("nordnet")
        assert account is not None
        (snapshot,) = session.snapshots(account)
    assert (snapshot.holdings, snapshot.as_of) == ((), FILE_DATE)


# T017: status after a real import


def test_status_shows_the_import_just_made(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    # The next day, at 10:00 in Copenhagen
    later = FrozenClock(datetime(2026, 12, 10, 9, tzinfo=UTC))
    monkeypatch.setattr(main_module, "make_clock", lambda: later)
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "status"])

    assert main() == 0

    # The instruments follow the imports (specs/010-instrument-resolution)
    imports, instruments = capsys.readouterr().out.split("Instruments\n")
    assert imports == (
        "Imports\n"
        "  depot (A, regular)\n"
        "    holdings      no imports yet\n"
        "    transactions  last 2026-12-09 21:15, 1 day ago, 14 new, 0 duplicate\n"
    )
    # Only transactions, so every position is a past instrument
    assert instruments.splitlines()[0].endswith("3 past instruments")


def test_a_cancellation_in_a_later_export_names_only_cancelled_on(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    put(root, "nordnet", "transactions")
    run_import(loaded)
    before = stored(loaded)
    lines = (SAMPLES / "nordnet/transactions.csv").read_text("utf-8").split("\n")
    cells = lines[3].split("\t")
    assert (cells[0], cells[23]) == ("100000003", "")
    cells[23] = "2026-02-01"  # Makuleringsdato: cancelled later
    lines[3] = "\t".join(cells)
    put_bytes(root, "later.csv", "\n".join(lines).encode())

    (outcome,) = run_import(loaded).outcomes

    assert "transactions, row 4: changed row: cancelled_on" in [
        str(w) for w in outcome.warnings
    ]
    assert (outcome.rows_new, outcome.rows_duplicate) == (0, 14)
    assert stored(loaded) == before


def test_a_failed_file_s_hash_does_not_block_a_later_import(
    root: Path, loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first run fails on a cause that is fixed afterwards, such as the mapping;
    the same bytes then import."""
    real_parse = MappingExportReader.parse

    def failing(
        self: MappingExportReader, broker: str, kind: ExportKind, data: bytes
    ) -> ParseResult:
        result = real_parse(self, broker, kind, data)
        error = RowError(kind, 3, "Beløb", "not a number in the mapping's style")
        return replace(result, rows=(), errors=(error,))

    put(root, "nordnet", "transactions")
    monkeypatch.setattr(MappingExportReader, "parse", failing)
    (first,) = run_import(loaded).outcomes
    monkeypatch.setattr(MappingExportReader, "parse", real_parse)
    shutil.move(root / "data/imports/failed/transactions.csv", root / "data/imports")

    (second,) = run_import(loaded).outcomes

    assert (first.outcome, second.outcome) == (Outcome.FAILED, Outcome.IMPORTED)
    failed, imported = records(loaded)
    assert failed.file_hash == imported.file_hash
    assert len(stored(loaded)) == 14


# Review findings


def test_a_nul_in_a_cell_fails_only_its_file(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    """Finding 1: PostgreSQL refuses a NUL in text; the run must not stop."""
    put(root, "nordnet", "holdings", "a-holdings.csv")
    text = (SAMPLES / "nordnet/transactions.csv").read_text("utf-8")
    bad = text.replace("Synthetic interest", "Synthetic\x00interest")
    assert bad != text
    put_bytes(root, "b-transactions.csv", bad.encode())
    put_bytes(root, "processed/old.csv", b"synthetic")
    old = (NOW - timedelta(days=400)).timestamp()
    os.utime(root / "data/imports/processed/old.csv", (old, old))

    summary = run_import(loaded)

    good, failed = summary.outcomes
    assert good.outcome is Outcome.IMPORTED
    assert (failed.outcome, failed.reason, failed.error_count) == (
        Outcome.FAILED,
        FailureReason.INVALID_ROWS,
        1,
    )
    report = (root / "data/imports/failed/b-transactions.csv.error.txt").read_text(
        "utf-8"
    )
    assert report.splitlines()[-1] == (
        "transactions, row 10, Transaktionstekst: contains a NUL character"
    )
    assert "\x00" not in report and "interest" not in report
    assert summary.retention == RetentionResult(1, 0)
    assert stored(loaded) == []
    assert table_counts(loaded)["snapshot_holdings"] == 4


def test_a_locked_file_is_held_back_and_the_others_go_on(
    root: Path, loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 3: a file still open in another program."""
    put(root, "nordnet", "transactions", "a-locked.csv")
    put(root, "nordnet", "holdings", "b-good.csv")
    real_read = FileSystemImportFolder.read

    def read(self: FileSystemImportFolder, name: str) -> bytes:
        if name == "a-locked.csv":
            raise PermissionError("synthetic: open in another program")
        return real_read(self, name)

    monkeypatch.setattr(FileSystemImportFolder, "read", read)

    summary = run_import(loaded)

    locked, good = summary.outcomes
    assert (locked.outcome, locked.held) == (Outcome.HELD, HeldReason.UNREADABLE)
    assert good.outcome is Outcome.IMPORTED
    assert (root / "data/imports/a-locked.csv").exists()
    assert [r.kind for r in records(loaded)] == [ExportKind.HOLDINGS]
    assert summary.retention == RetentionResult(0, 0)


def test_an_unexpected_error_rolls_back_and_fails_only_its_file(
    root: Path, loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 3: the last-resort catch, after rows were written in the unit of
    work."""
    put(root, "nordnet", "transactions", "a-broken.csv")
    put(root, "nordnet", "holdings", "b-good.csv")
    real_add = PostgresSession.add_transactions

    def add_then_fail(self: PostgresSession, *args: Any) -> None:
        real_add(self, *args)
        raise RuntimeError("Plantedtext Qx")

    monkeypatch.setattr(PostgresSession, "add_transactions", add_then_fail)

    summary = run_import(loaded)

    broken, good = summary.outcomes
    assert (broken.outcome, broken.reason) == (
        Outcome.FAILED,
        FailureReason.INTERNAL_ERROR,
    )
    assert good.outcome is Outcome.IMPORTED
    assert table_counts(loaded)["transactions"] == 0
    failed, imported = records(loaded)
    data = (SAMPLES / "nordnet/transactions.csv").read_bytes()
    assert (failed.status, failed.reason, failed.file_hash) == (
        ImportStatus.FAILED,
        FailureReason.INTERNAL_ERROR,
        hashlib.sha256(data).hexdigest(),
    )
    report = (root / "data/imports/failed/a-broken.csv.error.txt").read_text("utf-8")
    assert report.startswith("Import failed: internal error; nothing was stored\n")
    assert "Planted" not in report
    # Not counted as a file of no broker in `status`
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        assert session.unknown_failed_since(None) == 0


def test_a_second_import_stops_before_touching_any_file(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 4: the real command path, while another session holds the lock."""
    put(root, "nordnet", "transactions")
    before = sorted(
        (p.relative_to(root).as_posix(), p.stat().st_mtime_ns)
        for p in (root / "data").rglob("*")
    )
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import"])

    with PostgresLedger(loaded.settings.database).exclusive():
        code = main()

    assert code == 1
    output = capsys.readouterr()
    assert "Another import is running.\n" in output.err
    assert output.out == ""
    after = sorted(
        (p.relative_to(root).as_posix(), p.stat().st_mtime_ns)
        for p in (root / "data").rglob("*")
    )
    assert after == before
    assert table_counts(loaded) == dict.fromkeys(TABLES, 0)


def test_retention_keeps_what_this_run_moved_even_with_an_old_time(
    root: Path, loaded: LoadedSettings[Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Maintainer's decision: a moved file whose time could not be set keeps its old
    time, and must survive the run's retention, with its report."""
    days = loaded.settings.retention.imports_days
    old = (NOW - timedelta(days=days + 10)).timestamp()
    good = put(root, "nordnet", "transactions", "a-good.csv")
    bad = put_bytes(root, "b-bad.csv", (FAULTS / "bad-number.csv").read_bytes())
    earlier = put_bytes(root, "processed/earlier.csv", b"synthetic")
    for path in (good, bad, earlier):
        os.utime(path, (old, old))
    monkeypatch.setattr(
        "agentic_investment_research.infrastructure.brokers.import_folder.os.utime",
        refuse_utime,
    )

    summary = run_import(loaded)

    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED, Outcome.FAILED]
    assert summary.retention == RetentionResult(1, 0)
    assert not earlier.exists()
    imports = root / "data/imports"
    assert (imports / "processed/a-good.csv").exists()
    assert (imports / "failed/b-bad.csv").exists()
    assert (imports / "failed/b-bad.csv.error.txt").exists()


def refuse_utime(*_: object, **__: object) -> None:
    raise PermissionError("synthetic: times cannot be set")
