"""The import entities and their pure rules (data-model.md, "Pure functions").

Every account reference, amount and instrument is made up.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    HoldingRow,
    RowError,
    RowWarning,
    TransactionRow,
    TransactionType,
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
    current_snapshot,
    is_expired,
    repeated_ids,
    snapshot_as_of,
)

RECEIVED = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)
HASH = "a" * 64


def holding(row: int, as_of: date | None) -> HoldingRow:
    return HoldingRow(
        row_number=row,
        account_ref=None,
        name="Synthetic Bank A/S",
        isin="DK0000000001",
        ticker=None,
        exchange=None,
        currency="DKK",
        quantity=Decimal("10"),
        avg_cost=Amount(Decimal("152.30"), "DKK"),
        last_price=None,
        as_of=as_of,
    )


def transaction(row: int = 2, **changes: Any) -> TransactionRow:
    values: dict[str, Any] = {
        "row_number": row,
        "dedup_key": "nordnet:id:900000001",
        "broker_txn_id": "900000001",
        "account_ref": None,
        "trade_date": date(2026, 3, 2),
        "settle_date": date(2026, 3, 4),
        "booking_date": date(2026, 3, 2),
        "type": TransactionType.BUY,
        "reversal": False,
        "isin": "DK0000000001",
        "ticker": "SYNB",
        "name": None,
        "quantity": Decimal("10"),
        "price": Amount(Decimal("152.30"), "DKK"),
        "fees": None,
        "brokerage": Amount(Decimal("29"), "DKK"),
        "cost_basis": None,
        "realised_result": None,
        "amount": Amount(Decimal("-1552.00"), "DKK"),
        "fx_rate": None,
        "fx_direction": None,
        "cancelled_on": None,
        "pair_ref": None,
        "text": "Synthetic purchase",
    }
    values.update(changes)
    return TransactionRow(**values)


def import_file(**changes: Any) -> ImportFile:
    values: dict[str, Any] = {
        "broker": "nordnet",
        "kind": ExportKind.TRANSACTIONS,
        "mapping_version": 1,
        "file_hash": HASH,
        "received_at": RECEIVED,
        "status": ImportStatus.IMPORTED,
        "reason": None,
        "rows_new": 3,
        "rows_duplicate": 1,
        "error_count": 0,
        "warnings": (),
    }
    values.update(changes)
    return ImportFile(**values)


def failed(reason: FailureReason, **changes: Any) -> ImportFile:
    unknown = reason is not FailureReason.INVALID_ROWS
    values: dict[str, Any] = {
        "status": ImportStatus.FAILED,
        "reason": reason,
        "rows_new": 0,
        "rows_duplicate": 0,
        "error_count": 0 if unknown else 2,
        "file_hash": None if unknown else HASH,
        "broker": None if unknown else "nordnet",
        "kind": None if unknown else ExportKind.TRANSACTIONS,
        "mapping_version": None if unknown else 1,
    }
    values.update(changes)
    return import_file(**values)


# snapshot_as_of


def test_snapshot_date_when_every_row_has_the_same_one() -> None:
    rows = [holding(2, date(2026, 3, 31)), holding(3, date(2026, 3, 31))]

    assert snapshot_as_of(rows) == date(2026, 3, 31)


def test_no_snapshot_date_when_no_row_has_one() -> None:
    assert snapshot_as_of([holding(2, None), holding(3, None)]) is None


def test_no_snapshot_date_when_there_are_no_rows() -> None:
    assert snapshot_as_of([]) is None


def test_rows_with_different_dates_are_an_error_on_the_first_differing_row() -> None:
    rows = [
        holding(2, date(2026, 3, 31)),
        holding(3, date(2026, 3, 31)),
        holding(4, date(2026, 3, 30)),
        holding(5, date(2026, 3, 29)),
    ]

    error = snapshot_as_of(rows)

    assert isinstance(error, RowError)
    assert (error.kind, error.row, error.column) == (ExportKind.HOLDINGS, 4, "as_of")
    assert "2026" not in str(error)


@pytest.mark.parametrize(
    ("first", "second"),
    [(date(2026, 3, 31), None), (None, date(2026, 3, 31))],
    ids=["date then empty", "empty then date"],
)
def test_a_date_on_some_rows_only_is_an_error(
    first: date | None, second: date | None
) -> None:
    error = snapshot_as_of([holding(2, first), holding(3, second)])

    assert isinstance(error, RowError)
    assert (error.row, error.column) == (3, "as_of")


# check_account


def test_a_file_without_account_refs_belongs_to_the_account() -> None:
    assert check_account(None, [None, None]) is AccountCheck.OK
    assert check_account("ref-1", [None]) is AccountCheck.OK
    assert check_account("ref-1", []) is AccountCheck.OK


def test_the_first_ref_seen_is_set() -> None:
    assert check_account(None, ["ref-1", None, "ref-1"]) == SetAccountRef("ref-1")


def test_the_stored_ref_matches() -> None:
    assert check_account("ref-1", ["ref-1", "ref-1"]) is AccountCheck.OK


def test_a_different_ref_is_another_account() -> None:
    assert check_account("ref-1", ["ref-2"]) is AccountCheck.OTHER_ACCOUNT


@pytest.mark.parametrize("stored", [None, "ref-1"])
def test_two_refs_in_one_file_are_another_account(stored: str | None) -> None:
    assert check_account(stored, ["ref-1", "ref-2"]) is AccountCheck.OTHER_ACCOUNT


# changed_fields


def test_identical_rows_have_no_changed_fields() -> None:
    assert changed_fields(transaction(), transaction()) == ()


def test_the_row_number_is_not_compared() -> None:
    assert changed_fields(transaction(2), transaction(40)) == ()


def test_one_changed_field_is_named() -> None:
    new = transaction(text="Another synthetic text")

    assert changed_fields(transaction(), new) == ("text",)


def test_a_currency_change_names_the_amount() -> None:
    new = transaction(amount=Amount(Decimal("-1552.00"), "EUR"))

    assert changed_fields(transaction(), new) == ("amount",)


def test_cancelled_on_set_later_is_named() -> None:
    new = transaction(cancelled_on=date(2026, 3, 5))

    assert changed_fields(transaction(), new) == ("cancelled_on",)


def test_changed_fields_are_sorted() -> None:
    new = transaction(text="Other", cancelled_on=date(2026, 3, 5), reversal=True)

    assert changed_fields(transaction(), new) == ("cancelled_on", "reversal", "text")


# repeated_ids


def test_no_repeated_ids() -> None:
    rows = [transaction(2), transaction(3, dedup_key="nordnet:id:900000002")]

    assert repeated_ids(rows) == ()


def test_a_repeated_id_is_an_error_on_the_later_row() -> None:
    rows = [
        transaction(2),
        transaction(3, dedup_key="nordnet:id:900000002"),
        transaction(4),
    ]

    (error,) = repeated_ids(rows)

    assert (error.kind, error.row) == (ExportKind.TRANSACTIONS, 4)
    assert error.reason == "repeated transaction id"
    assert "900000001" not in str(error)


# current_snapshot


def snapshot(as_of: date, imported_at: datetime, number: int = 1) -> PortfolioSnapshot:
    return PortfolioSnapshot(
        id=number,
        account_broker="nordnet",
        as_of=as_of,
        as_of_source=AsOfSource.EXPORT,
        import_file_id=number,
        imported_at=imported_at,
        holdings=(),
    )


def test_no_current_snapshot_without_snapshots() -> None:
    assert current_snapshot([]) is None


def test_the_latest_date_is_current() -> None:
    later = snapshot(date(2026, 3, 31), RECEIVED, 1)
    earlier = snapshot(date(2026, 3, 30), RECEIVED + timedelta(hours=1), 2)

    assert current_snapshot([later, earlier]) is later


def test_an_older_export_imported_later_is_not_current() -> None:
    current = snapshot(date(2026, 3, 31), RECEIVED, 1)
    older = snapshot(date(2026, 2, 28), RECEIVED + timedelta(days=2), 2)

    assert current_snapshot([current, older]) is current


def test_on_the_same_date_the_last_imported_is_current() -> None:
    first = snapshot(date(2026, 3, 31), RECEIVED, 1)
    second = snapshot(date(2026, 3, 31), RECEIVED + timedelta(minutes=1), 2)

    assert current_snapshot([second, first]) is second


# is_expired


NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("age", "expired"),
    [
        (timedelta(days=30) - timedelta(seconds=1), False),
        (timedelta(days=30), False),
        (timedelta(days=30) + timedelta(seconds=1), True),
    ],
    ids=["just under", "exactly", "just over"],
)
def test_expiry(age: timedelta, expired: bool) -> None:
    assert is_expired(NOW - age, NOW, 30) is expired


def test_expiry_compares_instants_across_timezones() -> None:
    copenhagen = timezone(timedelta(hours=1))
    modified = (NOW - timedelta(days=30, seconds=1)).astimezone(copenhagen)

    assert is_expired(modified, NOW, 30)


# ImportFile rules


def test_an_imported_file_is_valid() -> None:
    record = import_file(
        warnings=(RowWarning(ExportKind.TRANSACTIONS, 7, "type X is unlisted"),)
    )

    assert record.status is ImportStatus.IMPORTED
    assert record.id is None


@pytest.mark.parametrize("reason", list(FailureReason))
def test_each_failed_file_is_valid(reason: FailureReason) -> None:
    assert failed(reason).reason is reason


@pytest.mark.parametrize(
    "changes",
    [
        {"status": ImportStatus.IMPORTED, "reason": FailureReason.INVALID_ROWS},
        {"status": ImportStatus.DUPLICATE, "reason": FailureReason.TOO_LARGE},
        {"status": ImportStatus.FAILED, "reason": None},
    ],
    ids=["imported with a reason", "duplicate with a reason", "failed without one"],
)
def test_reason_is_set_exactly_when_failed(changes: dict[str, Any]) -> None:
    values = {"rows_new": 0, "rows_duplicate": 0, **changes}
    with pytest.raises(ValueError, match="reason"):
        import_file(**values)


@pytest.mark.parametrize(
    ("reason", "changes"),
    [
        (FailureReason.TOO_LARGE, {"file_hash": HASH}),
        (FailureReason.UNRECOGNISED, {"file_hash": HASH}),
        (FailureReason.INVALID_ROWS, {"file_hash": None}),
    ],
    ids=["too large with a hash", "unrecognised with a hash", "read without one"],
)
def test_file_hash_is_there_exactly_when_the_file_was_read(
    reason: FailureReason, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValueError, match="file_hash"):
        failed(reason, **changes)


def test_a_stored_file_needs_its_hash() -> None:
    with pytest.raises(ValueError, match="file_hash"):
        import_file(file_hash=None)


@pytest.mark.parametrize("field", ["broker", "kind", "mapping_version"])
@pytest.mark.parametrize(
    "reason", [FailureReason.TOO_LARGE, FailureReason.UNRECOGNISED]
)
def test_an_unknown_file_has_no_broker_kind_or_version(
    field: str, reason: FailureReason
) -> None:
    known = {"broker": "nordnet", "kind": ExportKind.HOLDINGS, "mapping_version": 1}
    with pytest.raises(ValueError, match=field):
        failed(reason, **{field: known[field]})


@pytest.mark.parametrize("field", ["broker", "kind", "mapping_version"])
@pytest.mark.parametrize(
    "build",
    [import_file, lambda **c: failed(FailureReason.INVALID_ROWS, **c)],
    ids=["imported", "invalid rows"],
)
def test_a_recognised_file_has_its_broker_kind_and_version(
    field: str, build: Any
) -> None:
    with pytest.raises(ValueError, match=field):
        build(**{field: None})


@pytest.mark.parametrize("field", ["rows_new", "rows_duplicate"])
@pytest.mark.parametrize(
    "build",
    [
        lambda **c: import_file(status=ImportStatus.DUPLICATE, **c),
        lambda **c: failed(FailureReason.INVALID_ROWS, **c),
    ],
    ids=["duplicate", "failed"],
)
def test_counts_are_zero_unless_imported(field: str, build: Any) -> None:
    other = "rows_duplicate" if field == "rows_new" else "rows_new"
    with pytest.raises(ValueError, match=field):
        build(**{field: 1, other: 0})


@pytest.mark.parametrize("field", ["rows_new", "rows_duplicate", "error_count"])
def test_counts_are_not_negative(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        import_file(**{field: -1})


def test_invalid_rows_have_at_least_one_error() -> None:
    with pytest.raises(ValueError, match="error_count"):
        failed(FailureReason.INVALID_ROWS, error_count=0)


@pytest.mark.parametrize(
    "build",
    [import_file, lambda **c: failed(FailureReason.TOO_LARGE, **c)],
    ids=["imported", "too large"],
)
def test_only_invalid_rows_have_errors(build: Any) -> None:
    with pytest.raises(ValueError, match="error_count"):
        build(error_count=1)


@pytest.mark.parametrize(
    "received",
    [
        datetime(2026, 12, 9, 20, 15),  # noqa: DTZ001
        datetime(2026, 12, 9, 21, 15, tzinfo=timezone(timedelta(hours=1))),
    ],
    ids=["naive", "not utc"],
)
def test_received_at_is_in_utc(received: datetime) -> None:
    with pytest.raises(ValueError, match="received_at"):
        import_file(received_at=received)


def test_the_entities_cannot_change() -> None:
    record = import_file()
    with pytest.raises(AttributeError):
        record.rows_new = 4  # type: ignore[misc]
    assert replace(record, id=7).id == 7


# Review finding 3: an unexpected error fails only its file

KNOWN = {"broker": "nordnet", "kind": ExportKind.TRANSACTIONS, "mapping_version": 1}


@pytest.mark.parametrize(
    "changes",
    [{}, KNOWN, {**KNOWN, "file_hash": HASH}],
    ids=["before recognition", "recognised, not read", "read"],
)
def test_an_internal_error_keeps_what_was_known(changes: dict[str, Any]) -> None:
    record = failed(FailureReason.INTERNAL_ERROR, **changes)

    assert record.reason == "internal_error"
    assert record.error_count == 0


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"broker": "nordnet"}, "broker"),
        ({**KNOWN, "mapping_version": None}, "mapping_version"),
        ({"file_hash": HASH}, "file_hash"),
        ({**KNOWN, "file_hash": HASH, "error_count": 1}, "error_count"),
    ],
)
def test_an_internal_error_record_is_consistent(
    changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        failed(FailureReason.INTERNAL_ERROR, **changes)
