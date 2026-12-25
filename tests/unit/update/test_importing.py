"""The `import` use case with in-memory fakes of its ports (research R2, R4).

Every file, account reference, amount and instrument is made up.
"""

import hashlib
import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.application.update.importing import (
    EMPTY_SNAPSHOT,
    AsOfAnswer,
    Destination,
    FileOutcome,
    HeldReason,
    ImportSummary,
    Note,
    Outcome,
    RetentionResult,
    import_exports,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    RowError,
    RowWarning,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    IsinGap,
    IsinGapReason,
    OverrideEntry,
    match_text,
)
from agentic_investment_research.domain.portfolio.portfolio import (
    AsOfSource,
    FailureReason,
    ImportStatus,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.importing import (
    FakeFolder,
    FakeReader,
    FakeStore,
    holding,
    holdings_result,
    transaction,
    transactions_result,
)

NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
# A test value. The application gets its zone from `markets.timezone`
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
HOLDINGS = ExportKind.HOLDINGS
MAX_FILE_MB = 1
IMPORTS_DAYS = 30
NORDNET = AccountSettings(
    id="depot", broker="nordnet", type="regular", label="Synthetic depot"
)
EXAMPLE = AccountSettings(
    id="pension", broker="examplebroker", type="pension", label="Synthetic pension"
)
TRANSACTIONS = ExportKind.TRANSACTIONS


class Answers:
    """A `confirm_as_of` that records its questions and gives planted answers."""

    def __init__(self, answer: AsOfAnswer | None = None) -> None:
        self.answer = answer
        self.asked: list[tuple[str, date]] = []

    def __call__(self, name: str, file_date: date) -> AsOfAnswer | None:
        self.asked.append((name, file_date))
        return self.answer


class Run:
    def __init__(self) -> None:
        self.clock = FrozenClock(NOW)
        self.folder = FakeFolder(NOW)
        self.reader = FakeReader()
        self.store = FakeStore()
        self.answers = Answers()
        self.accounts = [NORDNET, EXAMPLE]
        self.overrides: tuple[OverrideEntry, ...] = ()
        self.markets: dict[str, dict[str, str]] = {}

    def put(self, name: str, result: object, modified: datetime | None = None) -> bytes:
        data = self.reader.plant(result, name)  # type: ignore[arg-type]
        self.folder.put(name, data, modified)
        return data

    def __call__(self) -> ImportSummary:
        return import_exports(
            folder=self.folder,
            reader=self.reader,
            store=self.store,
            clock=self.clock,
            zone=COPENHAGEN,
            confirm_as_of=self.answers,
            accounts=self.accounts,
            max_file_mb=MAX_FILE_MB,
            imports_days=IMPORTS_DAYS,
            overrides=self.overrides,
            markets=self.markets,
        )


@pytest.fixture
def run() -> Run:
    return Run()


def dated(row: int, as_of: date = date(2026, 3, 31)) -> object:
    return holding(row, as_of=as_of)


def test_holdings_and_transactions_are_stored_and_moved(run: Run) -> None:
    holdings_data = run.put(
        "holdings.csv",
        holdings_result([dated(2), dated(3)]),  # type: ignore[list-item]
    )
    rows = [transaction(2), transaction(3), transaction(4)]
    transactions_data = run.put("transactions.csv", transactions_result(rows))

    summary = run()

    assert summary.outcomes == (
        FileOutcome(
            name="holdings.csv",
            outcome=Outcome.IMPORTED,
            broker="nordnet",
            kind=HOLDINGS,
            rows_new=2,
        ),
        FileOutcome(
            name="transactions.csv",
            outcome=Outcome.IMPORTED,
            broker="nordnet",
            kind=TRANSACTIONS,
            rows_new=3,
        ),
    )
    assert summary.succeeded
    assert run.folder.imports == {}
    assert sorted(run.folder.processed) == ["holdings.csv", "transactions.csv"]
    assert run.answers.asked == []

    (snapshot,) = run.store.snapshots
    assert snapshot.holdings == (dated(2), dated(3))
    assert (snapshot.as_of, snapshot.as_of_source) == (date(2026, 3, 31), "export")
    assert snapshot.imported_at == NOW
    assert [t.row for t in run.store.transactions] == rows
    assert [a.broker for a in run.store.accounts] == ["nordnet"]

    first, second = run.store.files
    assert snapshot.import_file_id == first.id
    assert {t.import_file_id for t in run.store.transactions} == {second.id}
    for record, data, kind, count in (
        (first, holdings_data, HOLDINGS, 2),
        (second, transactions_data, TRANSACTIONS, 3),
    ):
        assert record.status is ImportStatus.IMPORTED
        assert (record.broker, record.kind, record.mapping_version) == (
            "nordnet",
            kind,
            1,
        )
        assert record.file_hash == hashlib.sha256(data).hexdigest()
        assert record.received_at == NOW
        assert (record.rows_new, record.rows_duplicate) == (count, 0)
        assert (record.reason, record.error_count, record.warnings) == (None, 0, ())


def test_each_file_is_stored_in_its_own_unit_of_work(run: Run) -> None:
    """A failure while storing the second file keeps the first, and nothing of the
    second's rows. Since review finding 3 the run goes on, and the second file fails
    as an internal error."""
    run.put("a.csv", transactions_result([transaction(2)]))
    data = run.put("b.csv", transactions_result([transaction(3)]))
    original = run.folder.move

    def move_then_break(name: str, to: Destination) -> str:
        moved = original(name, to)
        run.store.failing_writes = True
        return moved

    run.folder.move = move_then_break  # type: ignore[method-assign]
    summary = run()

    assert [t.row.row_number for t in run.store.transactions] == [2]
    first, second = run.store.files
    assert first.status is ImportStatus.IMPORTED
    assert (second.status, second.reason) == (
        ImportStatus.FAILED,
        FailureReason.INTERNAL_ERROR,
    )
    assert second.file_hash == hashlib.sha256(data).hexdigest()
    assert summary.outcomes[1].reason is FailureReason.INTERNAL_ERROR
    assert list(run.folder.failed) == ["b.csv"]


def test_an_empty_import_folder_stores_nothing(run: Run) -> None:
    summary = run()

    assert summary.outcomes == ()
    assert summary.succeeded
    assert run.store.files == []


def test_a_missing_import_folder_is_reported(run: Run) -> None:
    run.folder.missing = True

    assert run().folder_created is True


def test_unclassified_rows_are_stored_with_their_warning(run: Run) -> None:
    warning = RowWarning(
        TRANSACTIONS, 3, "type Gave is not in the mapping; imported as unclassified"
    )
    rows = [transaction(2), transaction(3, type=TransactionType.UNCLASSIFIED)]
    run.put("t.csv", transactions_result(rows, warnings=[warning]))

    (outcome,) = run().outcomes

    assert outcome.warnings == (warning,)
    assert run.store.transactions[1].row.type is TransactionType.UNCLASSIFIED
    assert run.store.files[0].warnings == (warning,)


# The snapshot date


def undated() -> object:
    return holdings_result([holding(2), holding(3)])


def test_a_file_without_a_date_asks_with_its_local_modification_date(
    run: Run,
) -> None:
    # 23:30 UTC is the next day in Copenhagen
    modified = datetime(2026, 12, 7, 23, 30, tzinfo=UTC)
    run.put("holdings.csv", undated(), modified)
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)

    (outcome,) = run().outcomes

    assert run.answers.asked == [("holdings.csv", date(2026, 12, 8))]
    assert outcome.outcome is Outcome.IMPORTED
    (snapshot,) = run.store.snapshots
    assert (snapshot.as_of, snapshot.as_of_source) == (
        date(2026, 12, 8),
        AsOfSource.FILE_TIME,
    )


def test_a_date_given_by_the_user_is_kept_as_such(run: Run) -> None:
    run.put("holdings.csv", undated())
    run.answers.answer = AsOfAnswer(date(2026, 12, 1), AsOfSource.USER)

    run()

    (snapshot,) = run.store.snapshots
    assert (snapshot.as_of, snapshot.as_of_source) == (
        date(2026, 12, 1),
        AsOfSource.USER,
    )


def test_without_an_answer_the_file_is_held_back_and_nothing_stored(
    run: Run,
) -> None:
    held_data = run.put("holdings.csv", undated())
    run.put("transactions.csv", transactions_result([transaction(2)]))

    summary = run()

    assert summary.outcomes[0] == FileOutcome(
        name="holdings.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=HOLDINGS,
        held=HeldReason.NO_SNAPSHOT_DATE,
    )
    assert summary.outcomes[1].outcome is Outcome.IMPORTED
    assert not summary.succeeded
    assert run.folder.imports["holdings.csv"].data == held_data
    assert run.store.snapshots == []
    # A held file records nothing
    assert [f.kind for f in run.store.files] == [TRANSACTIONS]


def test_an_export_with_a_date_asks_nothing(run: Run) -> None:
    run.put("holdings.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    run.answers.answer = AsOfAnswer(date(2026, 1, 1), AsOfSource.USER)

    run()

    assert run.answers.asked == []
    assert run.store.snapshots[0].as_of == date(2026, 3, 31)


def test_a_header_only_holdings_export_gives_an_empty_current_snapshot(
    run: Run,
) -> None:
    run.put("before.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    run.put("empty.csv", holdings_result([]))
    run.answers.answer = AsOfAnswer(date(2026, 4, 1), AsOfSource.FILE_TIME)

    summary = run()

    warning = RowWarning(HOLDINGS, None, EMPTY_SNAPSHOT)
    assert summary.outcomes[1].warnings == (warning,)
    assert summary.outcomes[1].rows_new == 0
    assert summary.succeeded
    empty = run.store.snapshots[1]
    assert empty.holdings == ()
    # The warning is kept on the file's record, without a row
    assert run.store.files[1].warnings == (warning,)
    # The later date makes it current, although it holds nothing
    assert summary.outcomes[1].notes == ()


def test_an_older_export_imported_later_is_stored_but_not_current(
    run: Run,
) -> None:
    run.put("a-new.csv", holdings_result([dated(2, date(2026, 3, 31))]))  # type: ignore[list-item]
    run.put("b-old.csv", holdings_result([dated(2, date(2026, 2, 28))]))  # type: ignore[list-item]

    summary = run()

    assert [o.notes for o in summary.outcomes] == [(), (Note.NOT_CURRENT,)]
    assert [s.as_of for s in run.store.snapshots] == [
        date(2026, 3, 31),
        date(2026, 2, 28),
    ]


# Logs


def test_one_event_per_file_and_no_name_or_hash(
    run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    data = run.put("holdings-9182736455.csv", undated())
    run.put("transactions.csv", transactions_result([transaction(2)]))

    with caplog.at_level(logging.DEBUG):
        run()

    assert [r.getMessage() for r in caplog.records] == [
        "import_file_held",
        "import_file_imported",
        "import_retention_finished",
    ]
    text = repr([r.__dict__ for r in caplog.records])
    for secret in ("holdings-9182736455", "9182736455", "transactions.csv"):
        assert secret not in text
    assert hashlib.sha256(data).hexdigest() not in text


def test_the_clock_gives_each_file_its_received_time(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2)]))

    run.clock.advance(timedelta(minutes=5))
    run()

    assert run.store.files[0].received_at == NOW + timedelta(minutes=5)


# T011: importing again never stores a row twice


def test_a_byte_identical_copy_is_a_duplicate(run: Run) -> None:
    data = run.put("holdings.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    run()
    run.folder.put("holdings (copy).csv", data)

    (outcome,) = run().outcomes

    assert outcome == FileOutcome(
        name="holdings (copy).csv",
        outcome=Outcome.DUPLICATE,
        broker="nordnet",
        kind=HOLDINGS,
    )
    assert len(run.store.snapshots) == 1
    first, second = run.store.files
    assert second.status is ImportStatus.DUPLICATE
    assert second.file_hash == first.file_hash
    assert (second.rows_new, second.rows_duplicate) == (0, 0)
    assert sorted(run.folder.processed) == ["holdings (copy).csv", "holdings.csv"]
    # Not parsed again
    assert run.reader.parsed == [data]


def test_a_duplicate_holdings_export_asks_for_no_date(run: Run) -> None:
    data = run.put("holdings.csv", undated())
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)
    run()
    run.folder.put("again.csv", data)

    run()

    assert [name for name, _ in run.answers.asked] == ["holdings.csv"]


def test_overlapping_exports_add_only_the_new_rows(run: Run) -> None:
    first = [transaction(n) for n in (1, 2, 3)]
    second = [transaction(n, row_number=n + 10) for n in (2, 3, 4, 5)]
    run.put("a.csv", transactions_result(first))
    run.put("b.csv", transactions_result(second))

    outcomes = run().outcomes

    assert (outcomes[1].rows_new, outcomes[1].rows_duplicate) == (2, 2)
    record = run.store.files[1]
    assert record.rows_new + record.rows_duplicate == len(second)
    keys = [t.row.dedup_key for t in run.store.transactions]
    assert keys == [transaction(n).dedup_key for n in (1, 2, 3, 4, 5)]


def fingerprint(occurrence: int, row: int) -> object:
    return transaction(row, f"examplebroker:fp:{'c' * 64}:{occurrence}")


def test_identical_fingerprint_rows_are_counted_not_merged(run: Run) -> None:
    two = [fingerprint(1, 4), fingerprint(2, 5)]
    three = [fingerprint(1, 4), fingerprint(2, 5), fingerprint(3, 6)]
    run.put("a.csv", transactions_result(two, broker="examplebroker"))  # type: ignore[arg-type]
    run.put("b.csv", transactions_result(three, broker="examplebroker"))  # type: ignore[arg-type]

    run()

    assert len(run.store.transactions) == 3
    assert (run.store.files[1].rows_new, run.store.files[1].rows_duplicate) == (1, 2)


def test_a_changed_row_keeps_the_stored_one_and_names_the_fields(run: Run) -> None:
    stored = transaction(4, text="Plantedtext Qx")
    changed = transaction(
        9,
        stored.dedup_key,
        amount=stored.amount,
        cancelled_on=date(2026, 3, 5),
        text="Plantedother Qx",
    )
    run.put("a.csv", transactions_result([stored]))
    run.put("b.csv", transactions_result([changed]))

    outcomes = run().outcomes

    assert [t.row for t in run.store.transactions] == [stored]
    assert (outcomes[1].rows_new, outcomes[1].rows_duplicate) == (0, 1)
    warning = RowWarning(TRANSACTIONS, 9, "changed row: cancelled_on, text")
    assert outcomes[1].warnings == (warning,)
    assert run.store.files[1].warnings == (warning,)
    assert "Planted" not in repr(run.store.files[1])


def test_the_account_ref_is_not_a_changed_field(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    run.put("b.csv", transactions_result([transaction(2, account_ref="ref-1")]))

    run()

    assert run.store.files[1].warnings == ()


def test_a_repeated_transaction_id_fails_the_file_naming_the_header(
    run: Run,
) -> None:
    rows = [transaction(2), transaction(3), transaction(12, transaction(2).dedup_key)]
    run.put("t.csv", transactions_result(rows))

    (outcome,) = run().outcomes

    assert (outcome.outcome, outcome.reason) == (
        Outcome.FAILED,
        FailureReason.INVALID_ROWS,
    )
    assert run.store.transactions == []
    report = run.folder.reports["failed/t.csv.error.txt"]
    assert (
        report.splitlines()[-1] == "transactions, row 12, Id: repeated transaction id"
    )


def test_a_failed_hash_does_not_block_a_later_import(run: Run) -> None:
    bad = transactions_result(
        [], errors=[RowError(TRANSACTIONS, 3, "Beløb", "not a number")]
    )
    data = run.put("t.csv", bad)
    run()
    # The cause is fixed, for example in the mapping, and the same file comes back
    run.reader.results[data] = transactions_result([transaction(2)])
    run.folder.put("t.csv", data)

    (outcome,) = run().outcomes

    assert outcome.outcome is Outcome.IMPORTED
    assert [f.status for f in run.store.files] == [
        ImportStatus.FAILED,
        ImportStatus.IMPORTED,
    ]


def test_a_failed_move_after_storing_is_recorded_as_a_duplicate_next_time(
    run: Run,
) -> None:
    run.put("t.csv", transactions_result([transaction(2), transaction(3)]))
    run.folder.fail_moves = True

    (first,) = run().outcomes

    assert first.outcome is Outcome.IMPORTED
    assert first.notes == (Note.NOT_MOVED,)
    assert "t.csv" in run.folder.imports
    run.folder.fail_moves = False

    (second,) = run().outcomes

    assert second.outcome is Outcome.DUPLICATE
    assert len(run.store.transactions) == 2
    assert [f.status for f in run.store.files] == [
        ImportStatus.IMPORTED,
        ImportStatus.DUPLICATE,
    ]
    assert list(run.folder.processed) == ["t.csv"]


# T013: a bad file is set aside with a report, and nothing stored changes

BIG = MAX_FILE_MB * 1024 * 1024


def test_a_file_above_the_size_limit_is_not_read(run: Run) -> None:
    run.folder.put("big.csv", b"x" * (BIG + 1))

    (outcome,) = run().outcomes

    assert run.folder.bytes_read == {}
    assert outcome == FileOutcome(
        name="big.csv",
        outcome=Outcome.FAILED,
        reason=FailureReason.TOO_LARGE,
        report="failed/big.csv.error.txt",
    )
    assert run.folder.reports["failed/big.csv.error.txt"] == (
        "Import failed: larger than 1 MB (brokers.max_file_mb); not read\n"
    )
    (record,) = run.store.files
    assert (record.status, record.reason) == (
        ImportStatus.FAILED,
        FailureReason.TOO_LARGE,
    )
    assert (record.file_hash, record.broker, record.kind) == (None, None, None)
    assert list(run.folder.failed) == ["big.csv"]


def test_a_file_at_the_size_limit_is_read(run: Run) -> None:
    run.folder.put("limit.csv", b"x" * BIG)

    (outcome,) = run().outcomes

    assert outcome.reason is FailureReason.UNRECOGNISED


def test_an_unrecognised_file_is_read_no_further_than_the_prefix(run: Run) -> None:
    run.folder.put("notes.txt", b"Synthetic notes " * 100)

    (outcome,) = run().outcomes

    assert run.folder.bytes_read == {"notes.txt": run.reader.prefix_size}
    assert (outcome.outcome, outcome.reason) == (
        Outcome.FAILED,
        FailureReason.UNRECOGNISED,
    )
    assert run.folder.reports["failed/notes.txt.error.txt"] == (
        "Import failed: matched no enabled mapping. Checked: nordnet holdings, "
        "nordnet transactions, examplebroker holdings, examplebroker transactions\n"
    )
    (record,) = run.store.files
    assert (record.reason, record.file_hash, record.broker) == (
        FailureReason.UNRECOGNISED,
        None,
        None,
    )


ERRORS = [
    RowError(TRANSACTIONS, 3, "Beløb", "not a number in the mapping's style"),
    RowError(TRANSACTIONS, 4, None, "has 31 fields; the header has 30"),
]


def test_a_file_with_row_errors_stores_nothing_and_lists_every_error(
    run: Run,
) -> None:
    run.put("a-good.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    data = run.put("b-bad.csv", transactions_result([], errors=ERRORS))

    summary = run()

    good, bad = summary.outcomes
    assert good.outcome is Outcome.IMPORTED
    assert bad == FileOutcome(
        name="b-bad.csv",
        outcome=Outcome.FAILED,
        broker="nordnet",
        kind=TRANSACTIONS,
        reason=FailureReason.INVALID_ROWS,
        error_count=2,
        report="failed/b-bad.csv.error.txt",
    )
    assert not summary.succeeded
    assert run.store.transactions == []
    assert run.folder.reports["failed/b-bad.csv.error.txt"] == (
        "Import failed: 2 errors; nothing was stored\n"
        "Broker: nordnet\n"
        "Kind: transactions\n"
        "Mapping version: 1\n"
        "Errors: 2\n"
        "transactions, row 3, Beløb: not a number in the mapping's style\n"
        "transactions, row 4: has 31 fields; the header has 30\n"
    )
    record = run.store.files[1]
    assert (record.status, record.reason, record.error_count) == (
        ImportStatus.FAILED,
        FailureReason.INVALID_ROWS,
        2,
    )
    assert record.file_hash == hashlib.sha256(data).hexdigest()
    assert (record.broker, record.kind, record.mapping_version) == (
        "nordnet",
        TRANSACTIONS,
        1,
    )


def test_a_bad_holdings_export_keeps_the_current_snapshot(run: Run) -> None:
    run.put("a.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    bad = [RowError(HOLDINGS, 3, "Antal", "required field is empty")]
    run.put("b.csv", holdings_result([], errors=bad))

    run()

    (snapshot,) = run.store.snapshots
    assert snapshot.holdings == (dated(2),)


def test_rows_with_different_dates_fail_naming_the_date_header(run: Run) -> None:
    rows = [dated(2, date(2026, 3, 31)), dated(3, date(2026, 3, 30))]
    run.put("h.csv", holdings_result(rows))  # type: ignore[arg-type]

    (outcome,) = run().outcomes

    assert outcome.reason is FailureReason.INVALID_ROWS
    assert run.store.snapshots == []
    report = run.folder.reports["failed/h.csv.error.txt"]
    assert report.splitlines()[-1].startswith("holdings, row 3, Valuation date: ")


def test_a_failed_move_leaves_the_file_without_a_report(run: Run) -> None:
    run.folder.put("notes.txt", b"Synthetic notes " * 2)
    run.folder.fail_moves = True

    (outcome,) = run().outcomes

    assert (outcome.report, outcome.notes) == (None, (Note.NOT_MOVED,))
    assert run.folder.reports == {}


# T016: one account per broker


def test_a_broker_without_an_account_is_held_back(run: Run) -> None:
    run.accounts = [EXAMPLE]
    data = run.put("t.csv", transactions_result([transaction(2)]))

    (outcome,) = run().outcomes

    assert outcome == FileOutcome(
        name="t.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=TRANSACTIONS,
        held=HeldReason.NO_ACCOUNT,
    )
    assert run.folder.imports["t.csv"].data == data
    assert run.store.files == run.store.accounts == []


def test_the_first_ref_seen_is_stored_and_files_without_one_still_belong(
    run: Run,
) -> None:
    run.put("a.csv", holdings_result([dated(2)]))  # type: ignore[list-item]
    run.put("b.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    run.put("c.csv", holdings_result([dated(3, date(2026, 4, 30))]))  # type: ignore[list-item]

    summary = run()

    assert summary.succeeded
    (account,) = run.store.accounts
    assert account.account_ref == "ref-1"
    assert run.store.state.file_accounts == ["nordnet"] * 3


@pytest.mark.parametrize(
    "refs", [["ref-2"], ["ref-1", "ref-2"]], ids=["another ref", "two refs"]
)
def test_another_account_is_held_back(run: Run, refs: list[str]) -> None:
    run.put("a.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    rows = [transaction(n + 3, account_ref=ref) for n, ref in enumerate(refs)]
    data = run.put("b.csv", transactions_result(rows))

    first, second = run().outcomes

    assert second == FileOutcome(
        name="b.csv",
        outcome=Outcome.HELD,
        broker="nordnet",
        kind=TRANSACTIONS,
        held=HeldReason.OTHER_ACCOUNT,
        account_id="depot",
    )
    assert run.folder.imports["b.csv"].data == data
    assert len(run.store.transactions) == 1
    assert len(run.store.files) == 1
    assert "ref-" not in repr(second)


def test_two_refs_in_the_first_file_are_held_back(run: Run) -> None:
    rows = [transaction(2, account_ref="ref-1"), transaction(3, account_ref="ref-2")]
    run.put("a.csv", transactions_result(rows))

    (outcome,) = run().outcomes

    assert outcome.held is HeldReason.OTHER_ACCOUNT
    assert run.store.accounts == []


def test_another_account_asks_for_no_snapshot_date(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    run.put("b.csv", holdings_result([holding(2, account_ref="ref-2")]))
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)

    outcomes = run().outcomes

    assert outcomes[1].held is HeldReason.OTHER_ACCOUNT
    assert run.answers.asked == []


def test_a_renamed_account_id_keeps_the_stored_account(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    run()
    renamed = AccountSettings(
        id="renamed", broker="nordnet", type="pension", label="Renamed"
    )
    run.accounts = [renamed]
    run.put("b.csv", transactions_result([transaction(3, account_ref="ref-1")]))
    run.put("c.csv", transactions_result([transaction(4, account_ref="ref-9")]))

    outcomes = run().outcomes

    assert outcomes[0].outcome is Outcome.IMPORTED
    assert (outcomes[1].held, outcomes[1].account_id) == (
        HeldReason.OTHER_ACCOUNT,
        "renamed",
    )
    assert len(run.store.accounts) == 1
    assert [t.row.row_number for t in run.store.transactions] == [2, 3]


# T018: retention runs at the end of every import


def test_retention_runs_after_the_files_with_the_settings_limit(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2)]))
    run.folder.retention = RetentionResult(4, 0)

    summary = run()

    assert run.folder.retention_calls == [(NOW, IMPORTS_DAYS)]
    assert summary.retention == RetentionResult(4, 0)
    # After the move, so that a file just imported is never old
    assert list(run.folder.processed) == ["a.csv"]


def test_retention_runs_with_nothing_to_import_and_logs_failures(
    run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    run.folder.retention = RetentionResult(1, 2)

    with caplog.at_level(logging.INFO):
        summary = run()

    assert summary.retention == RetentionResult(1, 2)
    assert [r.getMessage() for r in caplog.records] == [
        "import_retention_finished",
        "import_retention_failed",
    ]


# Review finding 3: a file that cannot be read, or an unexpected error, affects only
# that file


@pytest.mark.parametrize(
    ("operation", "known"),
    [("size", False), ("prefix", False), ("read", True), ("modified", True)],
)
def test_a_file_that_cannot_be_read_is_held_back_and_the_run_goes_on(
    run: Run, operation: str, known: bool
) -> None:
    # Undated holdings, so that its modification time is asked for
    run.put("a-locked.csv", holdings_result([holding(2)]))
    run.put("b-good.csv", transactions_result([transaction(2)]))
    run.folder.unreadable["a-locked.csv"] = operation
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)

    summary = run()

    locked, good = summary.outcomes
    assert locked == FileOutcome(
        name="a-locked.csv",
        outcome=Outcome.HELD,
        broker="nordnet" if known else None,
        kind=HOLDINGS if known else None,
        held=HeldReason.UNREADABLE,
    )
    assert good.outcome is Outcome.IMPORTED
    assert "a-locked.csv" in run.folder.imports
    assert [f.kind for f in run.store.files] == [TRANSACTIONS]
    assert run.folder.retention_calls == [(NOW, IMPORTS_DAYS)]
    assert not summary.succeeded


PLANTED_ERROR = "Plantedtext Qx 12345678"


def test_an_unexpected_error_fails_only_its_file_without_its_text(
    run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    data = run.put("a-broken.csv", transactions_result([transaction(2)]))
    run.reader.raising[data] = PLANTED_ERROR
    run.put("b-good.csv", transactions_result([transaction(3)]))

    with caplog.at_level(logging.DEBUG):
        summary = run()

    broken, good = summary.outcomes
    assert broken == FileOutcome(
        name="a-broken.csv",
        outcome=Outcome.FAILED,
        broker="nordnet",
        kind=TRANSACTIONS,
        reason=FailureReason.INTERNAL_ERROR,
        report="failed/a-broken.csv.error.txt",
    )
    assert good.outcome is Outcome.IMPORTED
    assert run.folder.reports["failed/a-broken.csv.error.txt"] == (
        "Import failed: internal error; nothing was stored\n"
        "Broker: nordnet\n"
        "Kind: transactions\n"
        "Mapping version: 1\n"
    )
    record = run.store.files[0]
    assert (record.status, record.reason, record.error_count) == (
        ImportStatus.FAILED,
        FailureReason.INTERNAL_ERROR,
        0,
    )
    assert record.file_hash == hashlib.sha256(data).hexdigest()
    assert [t.row.row_number for t in run.store.transactions] == [3]
    assert [r.getMessage() for r in caplog.records][:2] == [
        "import_file_failed",
        "import_file_imported",
    ]
    for record_ in caplog.records:
        assert record_.exc_info is None and record_.exc_text is None
        assert "Planted" not in repr(record_.__dict__)
    assert run.folder.retention_calls == [(NOW, IMPORTS_DAYS)]


def test_an_error_before_recognition_records_no_broker(run: Run) -> None:
    run.folder.put("a.csv", b"Synthetic")

    def broken(prefix: bytes) -> None:
        raise RuntimeError(PLANTED_ERROR)

    run.reader.detect = broken  # type: ignore[method-assign,assignment]

    (outcome,) = run().outcomes

    assert (outcome.outcome, outcome.reason, outcome.broker) == (
        Outcome.FAILED,
        FailureReason.INTERNAL_ERROR,
        None,
    )
    (record,) = run.store.files
    assert (record.broker, record.file_hash) == (None, None)
    assert run.folder.reports["failed/a.csv.error.txt"] == (
        "Import failed: internal error; nothing was stored\n"
    )


def test_when_the_failure_cannot_be_recorded_the_file_stays(run: Run) -> None:
    data = run.put("a-broken.csv", transactions_result([transaction(2)]))
    run.reader.raising[data] = PLANTED_ERROR
    run.store.failing_records = True

    (outcome,) = run().outcomes

    assert (outcome.outcome, outcome.reason, outcome.report, outcome.notes) == (
        Outcome.FAILED,
        FailureReason.INTERNAL_ERROR,
        None,
        (Note.NOT_MOVED,),
    )
    assert "a-broken.csv" in run.folder.imports
    assert run.folder.reports == {}


# Review finding 5: a report that cannot be written is not a failed move


def test_a_report_that_cannot_be_written_is_said_so(run: Run) -> None:
    run.folder.put("notes.txt", b"Synthetic notes " * 2)
    run.folder.fail_reports = True

    (outcome,) = run().outcomes

    assert (outcome.outcome, outcome.report, outcome.notes) == (
        Outcome.FAILED,
        None,
        (Note.NO_REPORT,),
    )
    assert list(run.folder.failed) == ["notes.txt"]
    assert "notes.txt" not in run.folder.imports


# Spec review finding 1: the report lists every error, the import's own checks too


def test_a_repeated_id_is_reported_beside_the_parser_s_errors_in_row_order(
    run: Run,
) -> None:
    readable = [
        transaction(3),
        transaction(4),
        transaction(16, transaction(3).dedup_key),
    ]
    bad = RowError(TRANSACTIONS, 5, "Beløb", "not a number in the mapping's style")
    header = RowError(TRANSACTIONS, None, None, "header lacks a column: Kurtage")
    run.put("t.csv", transactions_result([], errors=[bad, header], readable=readable))

    (outcome,) = run().outcomes

    assert (outcome.reason, outcome.error_count) == (FailureReason.INVALID_ROWS, 3)
    report = run.folder.reports["failed/t.csv.error.txt"]
    assert report.splitlines()[-3:] == [
        "transactions: header lacks a column: Kurtage",
        "transactions, row 5, Beløb: not a number in the mapping's style",
        "transactions, row 16, Id: repeated transaction id",
    ]
    assert run.store.transactions == []


def test_mixed_dates_are_reported_beside_the_parser_s_errors(run: Run) -> None:
    readable = [dated(2, date(2026, 3, 31)), dated(4, date(2026, 3, 30))]
    bad = RowError(HOLDINGS, 3, "Antal", "required field is empty")
    run.put("h.csv", holdings_result([], errors=[bad], readable=readable))  # type: ignore[arg-type]

    (outcome,) = run().outcomes

    assert outcome.error_count == 2
    lines = run.folder.reports["failed/h.csv.error.txt"].splitlines()
    assert lines[-2] == "holdings, row 3, Antal: required field is empty"
    assert lines[-1].startswith("holdings, row 4, Valuation date: ")
    assert run.store.snapshots == []


def test_retention_is_told_every_file_this_run_moved(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2)]))
    data = run.put("b.csv", transactions_result([transaction(3)]))
    run.folder.put("b (again).csv", data)  # a duplicate, moved too
    run.folder.put("c.txt", b"Synthetic notes " * 2)  # failed, moved with a report
    run.put("d.csv", holdings_result([holding(2)]))  # held: not moved

    run()

    assert run.folder.retention_moved == [
        ("processed", "a.csv"),
        ("processed", "b (again).csv"),
        ("processed", "b.csv"),
        ("failed", "c.txt"),
    ]


# ISIN gaps (spec 011)

TECH = "Synthetic Tech Inc"
USD = "USD"


def buy(row: int, **changes: object) -> object:
    values: dict[str, object] = {
        "type": TransactionType.BUY,
        "name": TECH,
        "isin": "US0000000010",
        "price": Amount(Decimal("171.02"), USD),
    }
    values.update(changes)
    return transaction(row, **values)


def tech_holding(row: int = 2, **changes: object) -> object:
    values: dict[str, object] = {
        "name": TECH,
        "isin": None,
        "currency": USD,
        "exchange": "Synthetic Nasdaq",
        "as_of": date(2026, 3, 31),
    }
    values.update(changes)
    return holding(row, **values)


def only_held(summary: ImportSummary, name: str) -> FileOutcome:
    (found,) = [o for o in summary.outcomes if o.name == name]
    assert found.outcome is Outcome.HELD
    assert found.held is HeldReason.ISIN_GAPS
    return found


def test_a_holdings_file_with_a_blank_isin_is_held_and_nothing_is_stored(
    run: Run,
) -> None:
    run.put("holdings.csv", holdings_result([tech_holding(3)]))  # type: ignore[list-item]

    summary = run()

    found = only_held(summary, "holdings.csv")
    assert (found.broker, found.kind) == ("nordnet", HOLDINGS)
    assert found.isin_gaps == (
        IsinGap(
            row=3,
            reason=IsinGapReason.MISSING_ISIN,
            name=TECH,
            ticker=None,
            currency=USD,
            market_known=False,
        ),
    )
    assert not summary.succeeded
    # Nothing stored: no snapshot, no import record, no account; the file stays
    assert (run.store.snapshots, run.store.files, run.store.accounts) == ([], [], [])
    assert sorted(run.folder.imports) == ["holdings.csv"]
    assert (run.folder.processed, run.folder.failed, run.folder.reports) == ({}, {}, {})


def test_a_transactions_file_with_a_buy_without_an_isin_is_held_and_nothing_is_stored(
    run: Run,
) -> None:
    rows = [transaction(2), buy(3, isin=None), transaction(4)]
    run.put("transactions.csv", transactions_result(rows))  # type: ignore[arg-type]

    summary = run()

    (gap,) = only_held(summary, "transactions.csv").isin_gaps
    assert (gap.row, gap.reason, gap.type) == (
        3,
        IsinGapReason.MISSING_ISIN,
        TransactionType.BUY,
    )
    assert (run.store.transactions, run.store.files) == ([], [])
    assert sorted(run.folder.imports) == ["transactions.csv"]
    assert not summary.succeeded


def test_cash_rows_without_an_isin_never_block_a_transactions_file(run: Run) -> None:
    cash = [
        transaction(2, type=TransactionType.INTEREST, ticker="SYNT"),
        transaction(3, type=TransactionType.DEPOSIT),
        transaction(4, type=TransactionType.WITHDRAWAL),
        transaction(5, type=TransactionType.FEE, name=TECH),
        transaction(6, type=TransactionType.TAX_WITHHELD),
        buy(7),
    ]
    run.put("transactions.csv", transactions_result(cash))  # type: ignore[arg-type]

    summary = run()

    assert summary.succeeded
    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED]
    assert len(run.store.transactions) == 6


def test_the_other_files_of_the_batch_are_imported_and_the_summary_counts_the_held(
    run: Run,
) -> None:
    run.put("a.csv", transactions_result([transaction(2)]))
    run.put("b-held.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put("c.csv", transactions_result([transaction(3)]))

    summary = run()

    assert [(o.name, o.outcome) for o in summary.outcomes] == [
        ("a.csv", Outcome.IMPORTED),
        ("b-held.csv", Outcome.HELD),
        ("c.csv", Outcome.IMPORTED),
    ]
    assert (summary.count(Outcome.IMPORTED), summary.count(Outcome.HELD)) == (2, 1)
    assert not summary.succeeded
    assert sorted(run.folder.processed) == ["a.csv", "c.csv"]
    assert sorted(run.folder.imports) == ["b-held.csv"]
    assert [t.row.row_number for t in run.store.transactions] == [2, 3]


def test_a_transactions_file_of_the_batch_fills_a_holdings_isin(run: Run) -> None:
    run.put("a-holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put("b-transactions.csv", transactions_result([buy(2)]))  # type: ignore[arg-type]

    summary = run()

    assert summary.succeeded
    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 2
    # The row is stored as the broker gave it: the fill is not written into it
    (snapshot,) = run.store.snapshots
    assert [h.isin for h in snapshot.holdings] == [None]


def test_a_transactions_file_of_another_account_in_the_batch_fills_nothing(
    run: Run,
) -> None:
    run.put(
        "a-holdings.csv",
        holdings_result([tech_holding(account_ref="ref-1")]),  # type: ignore[list-item]
    )
    run.put("b-transactions.csv", transactions_result([buy(2, account_ref="ref-2")]))  # type: ignore[arg-type]

    summary = run()

    # The holdings file is held for its gap: the transactions file is not the
    # account's, so it gives no ISIN. Nothing is stored without one
    found = only_held(summary, "a-holdings.csv")
    assert [g.reason for g in found.isin_gaps] == [IsinGapReason.MISSING_ISIN]
    assert run.store.snapshots == []
    (other,) = [o for o in summary.outcomes if o.name == "b-transactions.csv"]
    assert other.outcome is Outcome.IMPORTED  # the first ref it sees is its own


def test_a_transactions_file_of_another_stored_account_fills_nothing(
    run: Run,
) -> None:
    run.put("first.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    assert run().succeeded
    run.put("a-holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put("b-transactions.csv", transactions_result([buy(3, account_ref="ref-2")]))  # type: ignore[arg-type]

    summary = run()

    only_held(summary, "a-holdings.csv")
    (other,) = [o for o in summary.outcomes if o.name == "b-transactions.csv"]
    assert other.held is HeldReason.OTHER_ACCOUNT


def test_a_transactions_file_of_the_same_account_in_the_batch_still_fills(
    run: Run,
) -> None:
    run.put(
        "a-holdings.csv",
        holdings_result([tech_holding(account_ref="ref-1")]),  # type: ignore[list-item]
    )
    run.put("b-transactions.csv", transactions_result([buy(2, account_ref="ref-1")]))  # type: ignore[arg-type]

    summary = run()

    assert summary.succeeded
    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 2


def test_a_stored_transaction_fills_a_holdings_isin_in_a_later_run(run: Run) -> None:
    run.put("transactions.csv", transactions_result([buy(2)]))  # type: ignore[arg-type]
    assert run().succeeded
    run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]

    summary = run()

    assert summary.succeeded
    assert len(run.store.snapshots) == 1


def test_a_stored_transaction_of_another_currency_does_not_fill(run: Run) -> None:
    run.put(
        "transactions.csv",
        transactions_result([buy(2, price=Amount(Decimal(1), "EUR"))]),
    )  # type: ignore[arg-type]
    run()
    run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]

    summary = run()

    only_held(summary, "holdings.csv")


def test_a_held_transactions_file_fills_nothing(run: Run) -> None:
    rows = [buy(2), buy(3, isin=None, name="Synthetic Other Inc")]
    run.put("a-holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put("b-transactions.csv", transactions_result(rows))  # type: ignore[arg-type]

    summary = run()

    only_held(summary, "a-holdings.csv")
    only_held(summary, "b-transactions.csv")
    assert run.store.files == []


def test_two_isins_that_fit_make_the_row_ambiguous(run: Run) -> None:
    rows = [buy(2), buy(3, isin="US0000000036")]
    run.put("a-holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put("b-transactions.csv", transactions_result(rows))  # type: ignore[arg-type]

    summary = run()

    (gap,) = only_held(summary, "a-holdings.csv").isin_gaps
    assert gap.reason is IsinGapReason.AMBIGUOUS_ISIN
    assert summary.count(Outcome.IMPORTED) == 1  # the transactions file


def test_an_override_with_an_isin_unblocks_a_holding_and_a_transaction(
    run: Run,
) -> None:
    run.put("a-holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.put(
        "b-transactions.csv",
        transactions_result([buy(2, isin=None, ticker="SYNT", name=None)]),
    )  # type: ignore[arg-type]
    run.overrides = (
        OverrideEntry(
            position=1, match_on="name", match=match_text(TECH), isin="US0000000010"
        ),
        OverrideEntry(position=2, match_on="ticker", match="synt", isin="US0000000010"),
    )

    summary = run()

    assert summary.succeeded
    assert run.folder.imports == {}


def test_an_override_without_an_isin_does_not_unblock(run: Run) -> None:
    run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    run.overrides = (
        OverrideEntry(
            position=1, match_on="name", match=match_text(TECH), exchange="XNAS"
        ),
    )

    only_held(run(), "holdings.csv")


def test_the_market_is_known_when_the_brokers_mapping_has_its_text(run: Run) -> None:
    run.put(
        "holdings.csv", holdings_result([tech_holding(exchange="Synthetic Nasdaq")])
    )  # type: ignore[list-item]
    run.markets = {"nordnet": {"Synthetic Nasdaq": "XNAS"}, "examplebroker": {}}

    (gap,) = only_held(run(), "holdings.csv").isin_gaps

    assert gap.market_known is True


def test_a_duplicate_file_is_not_checked_for_gaps(run: Run) -> None:
    run.overrides = (
        OverrideEntry(
            position=1, match_on="name", match=match_text(TECH), isin="US0000000010"
        ),
    )
    data = run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    assert run().succeeded
    run.overrides = ()  # the gap is open again, but the file is known
    run.folder.put("again.csv", data)

    summary = run()

    assert [o.outcome for o in summary.outcomes] == [Outcome.DUPLICATE]
    assert summary.succeeded


def test_identical_files_of_one_batch_are_one_import_and_one_duplicate(
    run: Run,
) -> None:
    data = run.put("a.csv", transactions_result([transaction(2)]))
    run.folder.put("b.csv", data)

    summary = run()

    assert [o.outcome for o in summary.outcomes] == [
        Outcome.IMPORTED,
        Outcome.DUPLICATE,
    ]
    assert len(run.store.transactions) == 1


def test_the_date_is_never_asked_for_a_held_holdings_file(run: Run) -> None:
    run.put("holdings.csv", holdings_result([tech_holding(as_of=None)]))  # type: ignore[list-item]
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)

    only_held(run(), "holdings.csv")

    assert run.answers.asked == []


def test_the_date_is_asked_for_a_holdings_file_that_is_stored(run: Run) -> None:
    run.put(
        "holdings.csv", holdings_result([tech_holding(as_of=None, isin="US0000000010")])
    )  # type: ignore[list-item]
    run.answers.answer = AsOfAnswer(date(2026, 12, 8), AsOfSource.FILE_TIME)

    assert run().succeeded

    assert [name for name, _ in run.answers.asked] == ["holdings.csv"]


def test_every_gap_of_every_file_is_in_the_outcomes_of_one_run(run: Run) -> None:
    holdings = [
        tech_holding(2, name="Synthetic A"),
        tech_holding(3, isin="DK0000000019", name="Synthetic Fine"),
        tech_holding(4, isin="US0000000011", name="Synthetic B"),
        tech_holding(5, name="Synthetic C"),
    ]
    transactions = [
        buy(2, isin=None, name="Synthetic D"),
        transaction(
            3, type=TransactionType.CORPORATE_ACTION, ticker="SYNSP", isin=None
        ),
        buy(4, isin="US0000000011", name="Synthetic E"),
    ]
    run.put("a-holdings.csv", holdings_result(holdings))  # type: ignore[arg-type]
    run.put("b-transactions.csv", transactions_result(transactions))  # type: ignore[arg-type]

    summary = run()

    assert [
        (g.row, g.reason) for g in only_held(summary, "a-holdings.csv").isin_gaps
    ] == [
        (2, IsinGapReason.MISSING_ISIN),
        (4, IsinGapReason.INVALID_ISIN),
        (5, IsinGapReason.MISSING_ISIN),
    ]
    assert [
        (g.row, g.reason) for g in only_held(summary, "b-transactions.csv").isin_gaps
    ] == [
        (2, IsinGapReason.MISSING_ISIN),
        (3, IsinGapReason.MISSING_ISIN),
        (4, IsinGapReason.INVALID_ISIN),
    ]
    assert not summary.succeeded
    assert run.store.files == []


def test_putting_a_held_file_back_unfixed_holds_it_again_the_same_way(run: Run) -> None:
    run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]
    first = run()

    second = run()

    assert second.outcomes == first.outcomes
    assert run.store.files == []


def test_a_file_without_an_account_is_not_checked_for_gaps(run: Run) -> None:
    run.accounts = [EXAMPLE]
    run.put("holdings.csv", holdings_result([tech_holding()]))  # type: ignore[list-item]

    (outcome,) = run().outcomes

    assert outcome.held is HeldReason.NO_ACCOUNT
    assert outcome.isin_gaps == ()


def test_a_file_of_another_account_is_not_checked_for_gaps(run: Run) -> None:
    run.put("a.csv", transactions_result([transaction(2, account_ref="ref-1")]))
    assert run().succeeded  # the account's reference is stored
    run.put("b.csv", holdings_result([tech_holding(account_ref="ref-2")]))  # type: ignore[list-item]

    (outcome,) = run().outcomes

    assert outcome.held is HeldReason.OTHER_ACCOUNT
    assert outcome.isin_gaps == ()


# Logs of a held import: counts only (spec 011, REQ-007, US4-AS1)


def test_a_file_held_for_isin_gaps_logs_only_the_number_of_rows(
    run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [
        tech_holding(3),
        tech_holding(4, name="Synthetic Planted Fund", ticker="PLANTD"),
        tech_holding(5, isin="US0000000011"),  # an invalid check digit
    ]
    run.put("Plantedname-holdings.csv", holdings_result(rows))  # type: ignore[list-item]

    with caplog.at_level(logging.DEBUG):
        summary = run()

    only_held(summary, "Plantedname-holdings.csv")
    (held_record,) = [r for r in caplog.records if r.getMessage() == "import_file_held"]
    assert (held_record.outcome, held_record.isin_gaps) == ("failed", 3)  # type: ignore[attr-defined]
    text = repr([r.__dict__ for r in caplog.records])
    for secret in (
        "Plantedname",
        TECH,
        "Synthetic Planted Fund",
        "PLANTD",
        "US0000000011",
        "missing_isin",
    ):
        assert secret not in text


def test_a_file_without_gaps_logs_no_gap_count(
    run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    run.put("transactions.csv", transactions_result([transaction(2)]))

    with caplog.at_level(logging.DEBUG):
        run()

    assert not any(hasattr(r, "isin_gaps") for r in caplog.records)
