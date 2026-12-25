"""The stored reads of the evidence section, and `status` with it, on a real PostgreSQL
(spec 038). Every issuer, title and text is made up."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from agentic_investment_research.application.evidence.evidence_status import (
    ItemSummary,
    StoredAttempt,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.evidence.feeds import FeedAttempt
from agentic_investment_research.application.evidence.filings import (
    Section,
    SectionAttempt,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.evidence.feeds import FeedReason
from agentic_investment_research.domain.evidence.filings import FilingsReason
from agentic_investment_research.domain.market.market_data import FetchState
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.evidence import (
    PostgresEvidenceStatusReader,
    PostgresFeedStore,
    PostgresFilingsStore,
)
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.market_data.http import (
    HttpProviderTransport,
)
from agentic_investment_research.interfaces import composition
from tests.integration.conftest import Query
from tests.integration.evidence.test_feeds_store import an_instrument, item
from tests.integration.portfolio.test_ledger import NOW, connected
from tests.integration.portfolio.test_update_step import (
    COMPANIES,
    FILES,
    HELD,
    US_CANDIDATE,
    Providers,
    installed,  # noqa: F401
    run,
)
from tests.integration.portfolio.test_update_step import NOW as RUN_AT
from tests.support.demo_support import give

EARLY = datetime(2026, 11, 2, 0, 30, tzinfo=timezone(timedelta(hours=2)))  # 1 Nov UTC
LATE = datetime(2026, 12, 10, 23, 30, tzinfo=UTC)


def test_the_attempts_of_every_subject_are_read(migrated: DatabaseSettings) -> None:
    feeds = PostgresFeedStore(migrated)
    filings = PostgresFilingsStore(migrated)
    for subject in ("news:7", "announcements:7", "announcements:rss:feed"):
        feeds.save_attempt(
            FeedAttempt(subject, "rss", NOW, FetchState.FETCHED, retrieved_at=NOW)
        )
    feeds.save_attempt(
        FeedAttempt("news:8", "rss", NOW, FetchState.NOT_FETCHED, FeedReason.NO_TICKER)
    )
    for section in Section:
        filings.save_attempt(
            SectionAttempt(
                7,
                section,
                "edgar",
                NOW,
                FetchState.NOT_FETCHED,
                FilingsReason.COMPANY_NOT_FOUND,
            )
        )

    found = PostgresEvidenceStatusReader(migrated).attempts()

    by_subject = {each.subject: each for each in found}
    assert sorted(by_subject) == [
        "announcements:7",
        "announcements:rss:feed",
        "filings:7:filings",
        "filings:7:fundamentals",
        "filings:7:match",
        "news:7",
        "news:8",
    ]
    assert by_subject["news:7"] == StoredAttempt(
        "news:7", "rss", NOW, FetchState.FETCHED, None, NOW
    )
    assert by_subject["news:8"].reason == "no_ticker"
    assert by_subject["news:8"].retrieved_at is None


def test_items_are_summed_by_instrument_and_kind_in_utc_days(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        one = an_instrument(connection)
        two = an_instrument(connection, "DK0000000028")
    store = PostgresFeedStore(migrated)
    undated = {"published_at": None, "published_reason": FeedReason.NO_PUBLICATION_TIME}
    for instrument_id, number, changes in (
        (one, "a", {"published_at": EARLY}),
        (one, "b", {"published_at": LATE}),
        (one, "c", undated),
        (one, "d", {"kind": "news", "source": "wire", "published_at": LATE}),
        (two, "e", {"kind": "news", "source": "wire", **undated}),
    ):
        assert store.add_item(item(instrument_id, provider_item_id=number, **changes))

    found = PostgresEvidenceStatusReader(migrated).item_summaries()

    assert found == {
        (one, EvidenceKind.ANNOUNCEMENTS): ItemSummary(
            3, date(2026, 11, 1), date(2026, 12, 10)
        ),
        (one, EvidenceKind.NEWS): ItemSummary(
            1, date(2026, 12, 10), date(2026, 12, 10)
        ),
        (two, EvidenceKind.NEWS): ItemSummary(1),
    }


def test_each_read_is_one_query_whatever_the_number_of_instruments(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        keys = [an_instrument(connection, f"DK00000000{n}0") for n in range(3, 6)]
    store = PostgresFeedStore(migrated)
    for key in keys:
        store.add_item(item(key, provider_item_id=str(key)))
    reader = PostgresEvidenceStatusReader(migrated)
    statements: list[str] = []

    def count(*arguments: object) -> None:
        statements.append(str(arguments[2]))

    event.listen(Engine, "before_cursor_execute", count)
    try:
        reader.attempts()
        reader.item_summaries()
    finally:
        event.remove(Engine, "before_cursor_execute", count)

    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len([s for s in selects if "FROM" in s]) == 2


# `status` over what an import stored (quickstart.md)

US_HELD, DK_HELD = "US0000000119", "DK0000000118"


class OneCompanyUnknown(Providers):
    """The company list lacks the US candidate."""

    def _sec_edgar(self, request: ProviderRequest) -> Response:
        if request.path.endswith("company_tickers.json"):
            company = {
                "cik_str": int(COMPANIES[HELD]),
                "ticker": HELD,
                "title": "Synthetic Corp",
            }
            return Response(200, {}, json.dumps({"0": company}))
        return super()._sec_edgar(request)


def tables(loaded: LoadedSettings[Settings], query: Query) -> dict[str, object]:
    """Every row of every table, as one value per table."""
    name = loaded.settings.database.name
    found = query(name, "select tablename from pg_tables where schemaname = 'public'")
    return {
        str(table): query(
            name,
            f"select md5(coalesce(string_agg(t::text, ',' order by t::text), '')) "
            f"from {table} t",
        )
        for (table,) in found
    }


def shown(
    loaded: LoadedSettings[Settings], report: StatusReport
) -> dict[tuple[str, str], tuple[str | None, str, str | None, date | None]]:
    store = PostgresMarketDataStore(loaded.settings.database)
    isins = {each.instrument_id: each.isin for each in store.target_inputs()}
    assert report.evidence is not None and not report.evidence.failed
    return {
        (isins[row.instrument_id], row.kind.value): (
            row.source,
            row.state.value,
            row.reason,
            row.last_success,
        )
        for row in report.evidence.rows
    }


def test_status_shows_each_instrument_and_kind_and_sends_no_request(
    root: Path,
    installed: LoadedSettings[Settings],  # noqa: F811
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # REQ-001, REQ-006, SC-001 to SC-003
    give(root, *FILES)
    run(installed, OneCompanyUnknown())
    later = RUN_AT + timedelta(days=3)
    run(installed, OneCompanyUnknown(later, broken={"finnhub": 500}), later)
    sent: list[ProviderRequest] = []
    monkeypatch.setattr(
        HttpProviderTransport,
        "send",
        lambda self, request: sent.append(request),
    )
    before = tables(installed, query)

    report = composition.read_status(installed, FrozenClock(later))

    assert not sent
    assert tables(installed, query) == before
    found = shown(installed, report)
    assert report.evidence is not None
    rows = report.evidence.rows
    for kind in EvidenceKind:  # holdings first in each table
        held = [row.held for row in rows if row.kind is kind]
        assert held == sorted(held, reverse=True)
    instruments = {row.instrument_id for row in rows}
    assert len(rows) == 3 * len(instruments)  # SC-002
    first, then = RUN_AT.date(), later.date()
    sec, rss, wire = "sec_edgar", "nasdaq_nordic_rss", "finnhub"
    assert found[US_HELD, "filings"] == (sec, "fetched", None, then)
    assert found[US_HELD, "news"] == (wire, "failed", "http_error", first)
    assert found[US_HELD, "announcements"] == (
        None,
        "not_covered",
        "no_announcements_source",
        None,
    )
    assert found[US_CANDIDATE, "filings"] == (
        sec,
        "not_fetched",
        "company_not_found",
        None,
    )
    assert found[DK_HELD, "announcements"] == (rss, "fetched", None, then)
    assert found[DK_HELD, "filings"] == (
        None,
        "not_covered",
        "no_filings_source",
        None,
    )
    assert found[DK_HELD, "news"] == (wire, "not_covered", "market_not_served", None)

    # Twenty days on, and then with a provider switched off
    after = later + timedelta(days=20)
    old = shown(installed, composition.read_status(installed, FrozenClock(after)))
    assert old[DK_HELD, "announcements"] == (
        rss,
        "old",
        "last fetched 20 days ago",
        then,
    )
    monkeypatch.setenv("AIR_EVIDENCE__ENABLED_PROVIDERS", '["finnhub"]')
    changed = composition.load_settings()
    off = shown(changed, composition.read_status(changed, FrozenClock(later)))
    assert off[DK_HELD, "announcements"] == (rss, "off", "disabled", then)
    # The stored items are shown whatever the state (US2)
    histories = {(row.instrument_id, row.kind.value): row.history for row in rows}
    with_items = {kind for (_, kind), history in histories.items() if history}
    assert with_items == {"filings", "announcements", "news"}
    assert not sent
