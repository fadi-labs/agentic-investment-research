"""The import part of `status`, with a fake reader (research R14).

Every account, count and date is made up.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from agentic_investment_research.application.settings_models import AccountSettings
from agentic_investment_research.application.status import (
    AccountStatus,
    KindStatus,
    StatusReport,
    import_status,
)
from agentic_investment_research.domain.broker_export import ExportKind
from agentic_investment_research.domain.portfolio import ImportFile, ImportStatus
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.brokers import loaded_mapping

# 10 December 2026, 10:00 in Copenhagen
NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
HOLDINGS = ExportKind.HOLDINGS
TRANSACTIONS = ExportKind.TRANSACTIONS
NORDNET = AccountSettings(
    id="depot", broker="nordnet", type="regular", label="Synthetic depot"
)
EXAMPLE = AccountSettings(
    id="pension", broker="examplebroker", type="pension", label="Synthetic pension"
)
MAPPINGS = (loaded_mapping("nordnet"), loaded_mapping("examplebroker"))


def imported(at: datetime, new: int, duplicate: int) -> ImportFile:
    return ImportFile(
        broker="nordnet",
        kind=HOLDINGS,
        mapping_version=1,
        file_hash="a" * 64,
        received_at=at,
        status=ImportStatus.IMPORTED,
        reason=None,
        rows_new=new,
        rows_duplicate=duplicate,
        error_count=0,
        warnings=(),
    )


@dataclass
class FakeReader:
    last: dict[tuple[str, ExportKind], ImportFile] = field(default_factory=dict)
    failed: dict[tuple[str, ExportKind], int] = field(default_factory=dict)
    as_of: dict[str, date] = field(default_factory=dict)
    unknown: int = 0
    asked_since: list[datetime | None] = field(default_factory=list)

    def last_imported(self, broker: str, kind: ExportKind) -> ImportFile | None:
        return self.last.get((broker, kind))

    def failed_since(
        self, broker: str, kind: ExportKind, since: datetime | None
    ) -> int:
        last = self.last.get((broker, kind))
        assert since == (None if last is None else last.received_at)
        return self.failed.get((broker, kind), 0)

    def current_as_of(self, broker: str) -> date | None:
        return self.as_of.get(broker)

    def last_imported_at(self) -> datetime | None:
        return max((f.received_at for f in self.last.values()), default=None)

    def unknown_failed_since(self, since: datetime | None) -> int:
        self.asked_since.append(since)
        return self.unknown


def status(reader: FakeReader, *accounts: AccountSettings) -> StatusReport:
    return import_status(reader, accounts, MAPPINGS, FrozenClock(NOW), COPENHAGEN)


def nothing(kind: ExportKind, failed: int = 0) -> KindStatus:
    return KindStatus(kind, None, None, 0, 0, None, failed)


def test_no_imports_yet_shows_each_kind_of_the_mapping() -> None:
    report = status(FakeReader(), NORDNET)

    assert report == StatusReport(
        (
            AccountStatus(
                "depot",
                "Synthetic depot",
                "regular",
                "nordnet",
                (nothing(HOLDINGS), nothing(TRANSACTIONS)),
            ),
        ),
        0,
    )


def test_the_last_import_with_its_local_time_age_counts_and_date() -> None:
    # 21:14 in Copenhagen on 8 December
    at = datetime(2026, 12, 8, 20, 14, tzinfo=UTC)
    reader = FakeReader(
        last={
            ("nordnet", HOLDINGS): imported(at, 14, 0),
            ("nordnet", TRANSACTIONS): imported(at, 120, 37),
        },
        failed={("nordnet", TRANSACTIONS): 1},
        as_of={"nordnet": date(2026, 12, 8)},
    )

    (account,) = status(reader, NORDNET).accounts

    holdings, transactions = account.kinds
    assert holdings == KindStatus(
        HOLDINGS,
        datetime(2026, 12, 8, 21, 14, tzinfo=COPENHAGEN),
        2,
        14,
        0,
        date(2026, 12, 8),
        0,
    )
    assert holdings.last is not None and holdings.last.tzinfo == COPENHAGEN
    assert transactions.as_of is None
    assert (transactions.rows_new, transactions.rows_duplicate) == (120, 37)
    assert transactions.failed_since == 1


def test_the_age_counts_local_days() -> None:
    # 00:30 on 10 December in Copenhagen is still 9 December in UTC
    at = datetime(2026, 12, 9, 23, 30, tzinfo=UTC)
    reader = FakeReader(last={("nordnet", HOLDINGS): imported(at, 1, 0)})

    (account,) = status(reader, NORDNET).accounts

    assert account.kinds[0].age_days == 0


def test_failures_without_any_import_are_counted() -> None:
    reader = FakeReader(failed={("nordnet", HOLDINGS): 2})

    (account,) = status(reader, NORDNET).accounts

    assert account.kinds[0] == nothing(HOLDINGS, failed=2)


def test_files_of_no_broker_are_counted_since_the_last_import() -> None:
    at = datetime(2026, 12, 8, 20, 14, tzinfo=UTC)
    reader = FakeReader(last={("nordnet", HOLDINGS): imported(at, 1, 0)}, unknown=2)

    report = status(reader, NORDNET)

    assert report.unknown_failed == 2
    assert reader.asked_since == [at]


def test_without_accounts_nothing_is_read() -> None:
    reader = FakeReader(unknown=3)

    assert status(reader) == StatusReport((), 0, no_accounts=True)
    assert reader.asked_since == []


def test_an_account_whose_broker_is_not_enabled_is_left_out() -> None:
    other = AccountSettings(id="x", broker="otherbroker", type="regular", label="X")

    report = status(FakeReader(), other, EXAMPLE)

    assert [a.id for a in report.accounts] == ["pension"]


def test_the_report_holds_no_account_ref_amount_or_quantity() -> None:
    at = datetime(2026, 12, 8, 20, 14, tzinfo=UTC)
    reader = FakeReader(last={("nordnet", HOLDINGS): imported(at, 73, 0)})

    report = status(reader, NORDNET)

    fields = {name for name in KindStatus.__dataclass_fields__}
    assert fields == {
        "kind",
        "last",
        "age_days",
        "rows_new",
        "rows_duplicate",
        "as_of",
        "failed_since",
    }
    assert "a" * 64 not in repr(report)
