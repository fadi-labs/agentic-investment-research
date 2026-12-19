"""Migration 0008 and the filings store on a real PostgreSQL (NFR-055, spec 024).

Every company, ticker, accession number and figure is made up.
"""

import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from psycopg import errors

from agentic_investment_research.application.filings import (
    DirectoryEntry,
    Section,
    SectionAttempt,
)
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.domain.filings import (
    CompanyMatch,
    Concept,
    EvidenceItem,
    FilingsReason,
    Fundamental,
    MatchBasis,
    PeriodType,
)
from agentic_investment_research.domain.market_data import FetchState, Reason
from agentic_investment_research.infrastructure.database.evidence import (
    PostgresFilingsStore,
)
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.test_instrument_store import add, instrument, refused
from tests.integration.test_ledger import NOW, Query, connected, upgrade_to

SOURCE = "sec_edgar"
US_ISIN = "US0000000010"
NEW_TABLES = ["company_directory", "company_matches", "evidence_items", "fundamentals"]
COLUMNS = {
    "evidence_items": {
        "id",
        "kind",
        "instrument_id",
        "source",
        "provider_item_id",
        "url",
        "title",
        "published_at",
        "published_reason",
        "retrieved_at",
        "content_hash",
        "filing_type",
        "text",
        "text_reason",
        "truncated",
        "original_size",
    },
    "fundamentals": {
        "id",
        "instrument_id",
        "source",
        "concept",
        "value",
        "unit",
        "source_tag",
        "period_start",
        "period_end",
        "period_type",
        "fiscal_year",
        "fiscal_period",
        "provider_item_id",
        "published_at",
        "published_reason",
        "retrieved_at",
    },
    "company_directory": {
        "source",
        "ticker",
        "company_id",
        "company_name",
        "fetched_at",
    },
    "company_matches": {
        "instrument_id",
        "source",
        "company_id",
        "company_name",
        "basis",
        "matched_at",
    },
}
ACCEPTED = datetime(2026, 11, 3, 21, 30, tzinfo=UTC)


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


@pytest.fixture
def store(migrated: DatabaseSettings) -> PostgresFilingsStore:
    return PostgresFilingsStore(migrated)


def an_instrument(connection: psycopg.Connection[Any], isin: str = US_ISIN) -> int:
    return int(
        add(
            connection,
            "instruments",
            **instrument(isin=isin, mic="XNAS", currency="USD"),
        )
    )


def item_row(key: int, /, **changes: Any) -> dict[str, Any]:
    """The columns of a stored filing, as a base for bad rows."""
    return {
        "kind": "filing",
        "instrument_id": key,
        "source": SOURCE,
        "provider_item_id": "0000000001-26-000001",
        "url": "https://example.test/filing",
        "title": "10-K Synthetic Corp",
        "published_at": ACCEPTED,
        "published_reason": None,
        "retrieved_at": NOW,
        "content_hash": "a" * 64,
        "filing_type": "10-K",
        "text": "Synthetic text",
        "text_reason": None,
        "truncated": False,
        "original_size": 14,
        **changes,
    }


def fundamental_row(key: int, /, **changes: Any) -> dict[str, Any]:
    return {
        "instrument_id": key,
        "source": SOURCE,
        "concept": "revenue",
        "value": Decimal("1234.50"),
        "unit": "USD",
        "source_tag": "Revenues",
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
        "period_type": "annual",
        "fiscal_year": 2025,
        "fiscal_period": "FY",
        "provider_item_id": "0000000001-26-000001",
        "published_at": ACCEPTED,
        "published_reason": None,
        "retrieved_at": NOW,
        **changes,
    }


def item(instrument_id: int, **changes: Any) -> EvidenceItem:
    values = {
        **item_row(instrument_id),
        "published_reason": None,
        "text_reason": None,
        **changes,
    }
    return EvidenceItem(**values)


def fundamental(instrument_id: int, **changes: Any) -> Fundamental:
    values = {
        **fundamental_row(instrument_id),
        "concept": Concept.REVENUE,
        "period_type": PeriodType.ANNUAL,
        **changes,
    }
    return Fundamental(**values)


# Migration 0008


def test_migration_0008_applies_over_earlier_data(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0007")
    with connected(settings) as connection:
        an_instrument(connection)

    prepare_database(settings)

    assert query(settings.name, "table alembic_version") == [("0008",)]
    tables = query(
        settings.name,
        "select tablename from pg_tables where schemaname = 'public' order by 1",
    )
    assert {name for (name,) in tables} >= set(NEW_TABLES)
    assert query(settings.name, "select count(*) from instruments") == [(1,)]


def test_a_second_run_of_the_migration_changes_nothing(
    migrated: DatabaseSettings, query: Query
) -> None:
    prepare_database(migrated)

    assert query(migrated.name, "table alembic_version") == [("0008",)]


@pytest.mark.parametrize("table", sorted(COLUMNS))
def test_the_new_tables_have_exactly_the_planned_columns(
    migrated: DatabaseSettings, query: Query, table: str
) -> None:
    found = query(
        migrated.name,
        "select column_name from information_schema.columns "
        f"where table_schema = 'public' and table_name = '{table}'",
    )

    assert {name for (name,) in found} == COLUMNS[table]


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "other"},
        {"instrument_id": None},  # a filing always has an instrument
        {"filing_type": None},
        {"source": None},
        {"published_at": None},  # no time without its reason
        {"published_reason": "no_acceptance_time"},  # a reason with a time
        {"published_at": None, "published_reason": "other"},
        {"text": None},  # no text without its reason
        {"text_reason": "text_unavailable"},  # a reason with text
        {"text": None, "text_reason": "other"},
        {"content_hash": None},
        {"url": None},
        {"title": None},
        {"retrieved_at": None},
    ],
)
def test_each_check_of_evidence_items_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "evidence_items", **item_row(key, **bad))


def test_a_filing_without_a_time_or_text_is_accepted_with_reasons(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(
            connection,
            "evidence_items",
            **item_row(
                key,
                published_at=None,
                published_reason="no_acceptance_time",
                text=None,
                text_reason="text_unavailable",
                truncated=None,
                original_size=None,
            ),
        )


def test_an_evidence_item_needs_a_stored_instrument(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.ForeignKeyViolation):
            add(connection, "evidence_items", **item_row(999))


@pytest.mark.parametrize(
    "bad",
    [
        {"concept": "free_cash_flow"},
        {"period_type": "monthly"},
        {"value": Decimal("NaN")},
        {"value": Decimal("Infinity")},
        {"value": Decimal("-Infinity")},
        {"value": None},
        {"unit": None},
        {"source_tag": None},
        {"period_end": None},
        {"provider_item_id": None},
        {"published_at": None},
        {"published_reason": "no_acceptance_time"},
        {"published_at": None, "published_reason": "other"},
    ],
)
def test_each_check_of_fundamentals_refuses_a_bad_row(
    migrated: DatabaseSettings, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "fundamentals", **fundamental_row(key, **bad))


def test_a_zero_or_negative_figure_is_a_value_not_an_error(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "fundamentals", **fundamental_row(key, value=Decimal("0")))
        add(
            connection,
            "fundamentals",
            **fundamental_row(key, value=Decimal("-5"), provider_item_id="b"),
        )


def test_the_unique_key_of_a_filing_is_instrument_source_and_id(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        first = an_instrument(connection)
        second = an_instrument(connection, "US0000000028")
        add(connection, "evidence_items", **item_row(first))
        # The same accession for another instrument of the same company is a row
        add(connection, "evidence_items", **item_row(second))
        with pytest.raises(errors.UniqueViolation):
            add(connection, "evidence_items", **item_row(first))


# Append-only (US2-AS7)


@pytest.mark.parametrize(
    ("table", "values"),
    [("evidence_items", item_row), ("fundamentals", fundamental_row)],
)
def test_stored_evidence_cannot_be_updated_deleted_or_truncated(
    migrated: DatabaseSettings, table: str, values: Any
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, table, **values(key))
        for statement in (
            f"update {table} set source = 'other'",
            f"delete from {table}",
            f"truncate {table}",
        ):
            error = refused(connection, statement)
            assert "cannot be changed" in str(error)
        assert connection.execute(f"select count(*) from {table}").fetchone() == (1,)


# The store


def test_a_second_identical_insert_adds_nothing(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    assert store.add_filing(item(key)) is True
    assert store.add_filing(item(key)) is False

    with connected(migrated) as connection:
        assert connection.execute("select count(*) from evidence_items").fetchone() == (
            1,
        )


def test_a_stored_filing_is_not_changed_by_a_second_insert_with_other_text(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    store.add_filing(item(key))

    assert store.add_filing(item(key, text="Changed", original_size=7)) is False

    with connected(migrated) as connection:
        assert connection.execute("select text from evidence_items").fetchone() == (
            "Synthetic text",
        )


def test_an_amendment_is_its_own_row(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    assert store.add_filing(item(key))
    assert store.add_filing(
        item(
            key,
            provider_item_id="0000000001-26-000002",
            filing_type="10-K/A",
            published_at=ACCEPTED + timedelta(days=9),
        )
    )

    assert store.filing_ids(key, SOURCE) == {
        "0000000001-26-000001",
        "0000000001-26-000002",
    }
    times = store.filing_times(key, SOURCE)
    assert times["0000000001-26-000002"] == ACCEPTED + timedelta(days=9)


def test_a_filing_without_a_time_reads_back_with_no_time(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    store.add_filing(
        item(
            key,
            published_at=None,
            published_reason=FilingsReason.NO_ACCEPTANCE_TIME,
            text=None,
            text_reason=FilingsReason.TEXT_UNAVAILABLE,
            truncated=None,
            original_size=None,
        )
    )

    assert store.filing_times(key, SOURCE) == {"0000000001-26-000001": None}


def test_two_simultaneous_inserts_store_one_row(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def run() -> None:
        barrier.wait()
        results.append(store.add_filing(item(key)))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == [False] * 7 + [True]
    with connected(migrated) as connection:
        assert connection.execute("select count(*) from evidence_items").fetchone() == (
            1,
        )


def test_a_restated_figure_is_its_own_row_and_an_unchanged_repeat_is_not(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    first = fundamental(key)
    restated = fundamental(
        key,
        value=Decimal("1200"),
        provider_item_id="0000000001-26-000002",
        published_at=ACCEPTED + timedelta(days=90),
    )

    assert store.add_fundamentals([first]) == 1
    assert store.add_fundamentals([first]) == 0
    assert store.add_fundamentals([first, restated]) == 1

    with connected(migrated) as connection:
        assert connection.execute("select count(*) from fundamentals").fetchone() == (
            2,
        )


def test_fundamentals_keep_their_decimal_scale(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    store.add_fundamentals([fundamental(key, value=Decimal("8.980"))])

    found = store.fundamentals(key, ACCEPTED)
    (row,) = found.values()
    assert row.value == Decimal("8.980")
    assert str(row.value) == "8.980"
    assert isinstance(row.value, Decimal)


def test_the_as_of_read_returns_the_earlier_value_before_a_restatement(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    later = ACCEPTED + timedelta(days=90)
    store.add_fundamentals(
        [
            fundamental(key),
            fundamental(
                key,
                value=Decimal("1200"),
                provider_item_id="0000000001-26-000002",
                published_at=later,
            ),
        ]
    )

    before = store.fundamentals(key, later - timedelta(seconds=1))
    after = store.fundamentals(key, later)

    assert [row.value for row in before.values()] == [Decimal("1234.50")]
    assert [row.value for row in after.values()] == [Decimal("1200")]
    assert store.fundamentals(key, ACCEPTED - timedelta(days=1)) == {}


def test_a_figure_with_no_time_is_stored_and_never_read(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    added = store.add_fundamentals(
        [
            fundamental(
                key,
                published_at=None,
                published_reason=FilingsReason.NO_ACCEPTANCE_TIME,
            )
        ]
    )

    assert added == 1
    assert store.fundamentals(key, ACCEPTED + timedelta(days=9999)) == {}


def test_the_directory_is_replaced_whole(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    first = [
        DirectoryEntry("AAA", "0000000001", "Alpha Corp"),
        DirectoryEntry("BBB", "0000000002", "Beta Corp"),
        DirectoryEntry("BBB-B", "0000000002", "Beta Corp"),
    ]
    second = [DirectoryEntry("CCC", "0000000003", "Gamma Corp")]

    assert store.directory(SOURCE) is None
    store.replace_directory(SOURCE, first, NOW)
    store.replace_directory("other", second, NOW)
    found = store.directory(SOURCE)
    assert found is not None
    assert set(found.entries) == set(first)
    assert found.fetched_at == NOW

    store.replace_directory(SOURCE, second, NOW + timedelta(days=8))

    again = store.directory(SOURCE)
    assert again is not None
    assert again.entries == tuple(second)
    assert again.fetched_at == NOW + timedelta(days=8)
    other = store.directory("other")
    assert other is not None
    assert other.entries == tuple(second)


def test_a_match_is_stored_and_replaced(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    first = CompanyMatch(
        instrument_id=key,
        source=SOURCE,
        company_id="0000000001",
        company_name="Alpha Corp",
        basis=MatchBasis.TICKER,
        matched_at=NOW,
    )
    second = CompanyMatch(
        instrument_id=key,
        source=SOURCE,
        company_id="0000000002",
        company_name="Beta Corp",
        basis=MatchBasis.TICKER,
        matched_at=NOW + timedelta(days=9),
    )

    assert store.match(key, SOURCE) is None
    store.save_match(first)
    assert store.match(key, SOURCE) == first
    store.save_match(second)
    assert store.match(key, SOURCE) == second


def test_attempts_of_sections_are_stored_and_kept_from_the_price_reader(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    for attempt in (
        SectionAttempt(
            key,
            Section.MATCH,
            SOURCE,
            NOW,
            FetchState.NOT_FETCHED,
            FilingsReason.NO_CONTACT,
        ),
        SectionAttempt(
            key, Section.FILINGS, SOURCE, NOW, FetchState.FAILED, Reason.TIMEOUT
        ),
        SectionAttempt(
            key, Section.FUNDAMENTALS, SOURCE, NOW, FetchState.FETCHED, None, NOW
        ),
        SectionAttempt(None, Section.MATCH, SOURCE, NOW, FetchState.FETCHED, None, NOW),
    ):
        store.save_attempt(attempt)

    with connected(migrated) as connection:
        rows = connection.execute(
            "select subject, state, reason from fetch_attempts order by 1"
        ).fetchall()
    assert rows == [
        (f"filings:{key}:filings", "failed", "timeout"),
        (f"filings:{key}:fundamentals", "fetched", None),
        (f"filings:{key}:match", "not_fetched", "no_contact"),
        ("sec_edgar:company_list", "fetched", None),
    ]
    # The price update reads every attempt, and must not meet these
    assert PostgresMarketDataStore(migrated).attempts() == {}


def test_a_failed_attempt_keeps_the_time_of_the_last_answer(
    store: PostgresFilingsStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    store.save_attempt(
        SectionAttempt(key, Section.FILINGS, SOURCE, NOW, FetchState.FETCHED, None, NOW)
    )
    later = NOW + timedelta(days=1)

    store.save_attempt(
        SectionAttempt(
            key, Section.FILINGS, SOURCE, later, FetchState.FAILED, Reason.TIMEOUT
        )
    )

    with connected(migrated) as connection:
        row = connection.execute(
            "select attempted_at, state, retrieved_at from fetch_attempts"
        ).fetchone()
    assert row == (later, "failed", NOW)


# -- The use case on the real store (spec 024, T010, T012, T014) -----------------------


def test_a_run_stores_filings_and_figures_and_a_second_run_adds_nothing(
    migrated: DatabaseSettings,
) -> None:
    from datetime import date as day

    from agentic_investment_research.application.filings import FilingsInstrument
    from tests.filings_fakes import build
    from tests.unit.test_filings_update import replay

    with connected(migrated) as connection:
        key = an_instrument(connection)
    listing = FilingsInstrument(id=key, isin=US_ISIN, market="XNAS", ticker="NWND")
    store = PostgresFilingsStore(migrated)
    first, last = day(2026, 1, 1), day(2026, 6, 30)

    built = build(replay("run-ok"), store=store)  # type: ignore[arg-type]
    results = built.update.run([listing], first, last)

    assert {r.state for r in results} == {FetchState.FETCHED}
    with connected(migrated) as connection:
        counts = connection.execute(
            "select (select count(*) from evidence_items),"
            " (select count(*) from fundamentals),"
            " (select count(*) from company_matches),"
            " (select count(*) from company_directory)"
        ).fetchone()
        amended = connection.execute(
            "select count(*) from evidence_items where filing_type = '10-K/A'"
        ).fetchone()
    assert counts is not None and counts[0] == 6 and counts[1] > 0
    assert counts[2] == 1 and counts[3] > 0
    assert amended == (1,)  # beside the original, not instead of it

    again = build(replay("run-ok"), store=store)  # type: ignore[arg-type]
    again.update.run([listing], first, last)

    with connected(migrated) as connection:
        after = connection.execute(
            "select (select count(*) from evidence_items),"
            " (select count(*) from fundamentals)"
        ).fetchone()
    assert after == (counts[0], counts[1])
