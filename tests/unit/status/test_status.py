"""The import part of `status`, with a fake reader (research R14).

Every account, count and date is made up.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceSources,
    EvidenceStatus,
    ItemSummary,
    StoredAttempt,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.market.market_data import TargetInput
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.application.status.status import (
    AccountStatus,
    KindStatus,
    StatusReport,
    import_status,
)
from agentic_investment_research.application.status.status_report import (
    evidence_section,
)
from agentic_investment_research.domain.evidence.evidence_status import Standing
from agentic_investment_research.domain.portfolio.broker_export import ExportKind
from agentic_investment_research.domain.portfolio.portfolio import (
    ImportFile,
    ImportStatus,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import error_fields
from tests.support.brokers import loaded_mapping
from tests.support.market_data_harness import settings_with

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


# The evidence section fails on its own (spec 038, US3-AS2, REQ-007, REQ-008)

SECRET = "SYNT Synthetic Holding Inc: made-up message text"


class _FailingReader:
    def attempts(self) -> Sequence[StoredAttempt]:
        raise RuntimeError(SECRET)

    def item_summaries(self) -> Mapping[tuple[int, EvidenceKind], ItemSummary]:
        raise RuntimeError(SECRET)


def test_a_reader_that_raises_fails_only_the_evidence_section(
    documented: dict[str, dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    loaded = LoadedSettings(
        settings=settings_with(documented), profile="dev", broker_mappings=()
    )
    standing = lambda instrument: Standing("synthetic_source")  # noqa: E731
    target = TargetInput(
        instrument_id=1,
        isin="US0000000010",
        mic="XNAS",
        currency="USD",
        name="Synthetic Holding Inc",
        ticker="SYNT",
        held=True,
        benchmark_markets=(),
        on_watchlist=False,
        current_as_of=None,
    )
    before = StatusReport((), 0)

    found = evidence_section(
        loaded,
        lambda: EvidenceSources(_FailingReader(), standing, standing, standing),
        lambda: (target,),
        FrozenClock(NOW),
    )

    assert found == EvidenceStatus((), failed=True)
    assert replace(before, evidence=found).accounts == before.accounts
    (record,) = caplog.records
    assert record.getMessage() == "unexpected_error"
    assert record.exc_info is not None
    fields = error_fields(record.exc_info[1])
    assert fields["error_type"] == "RuntimeError"
    # The formatter reads only the type and the place of the error. pytest's own
    # handler writes `exc_text` with the whole traceback
    skipped = ("exc_info", "exc_text")
    logged = {k: v for k, v in vars(record).items() if k not in skipped}
    for secret in ("SYNT", "Synthetic", "made-up"):
        assert secret not in str(fields) + str(logged)
