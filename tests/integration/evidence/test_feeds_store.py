"""Migration 0010 and the feed store on a real PostgreSQL (NFR-055, spec 025).

Every issuer, title and text is made up.
"""

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from agentic_investment_research.application.evidence.feeds import FeedAttempt
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.evidence.feeds import FeedReason, Language
from agentic_investment_research.domain.evidence.filings import (
    EvidenceItem,
    FilingsReason,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.infrastructure.database.evidence import (
    PostgresFeedStore,
    PostgresFilingsStore,
)
from agentic_investment_research.infrastructure.database.startup import (
    MIGRATIONS,
    prepare_database,
)
from tests.integration.evidence.test_evidence_store import item_row as filing_row
from tests.integration.portfolio.test_instrument_store import add, instrument, refused
from tests.integration.portfolio.test_ledger import NOW, Query, connected, upgrade_to

SOURCE = "nasdaq_nordic_rss"
PUBLISHED = datetime(2026, 12, 17, 7, 30, tzinfo=UTC)
DANISH = "Meddelelse: Synthetic M\u00e6lk A/S \u00e6\u00f8\u00e5 \u00c6\u00d8\u00c5"


@pytest.fixture
def store(migrated: DatabaseSettings) -> PostgresFeedStore:
    return PostgresFeedStore(migrated)


def an_instrument(
    connection: psycopg.Connection[Any], isin: str = "DK0000000010"
) -> int:
    return int(add(connection, "instruments", **instrument(isin=isin, mic="XCSE")))


def feed_row(key: int, /, **changes: Any) -> dict[str, Any]:
    """The columns of a stored announcement, as a base for bad rows."""
    return {
        "kind": "announcement",
        "instrument_id": key,
        "source": SOURCE,
        "provider_item_id": "a1b2c3",
        "url": "https://view.example.test/view?id=a1b2c3",
        "title": "Lift of suspension in Synthetic Dairy A/S",
        "published_at": PUBLISHED,
        "published_reason": None,
        "retrieved_at": NOW,
        "content_hash": "b" * 64,
        "filing_type": None,
        "language": "en",
        "text": "Lift of suspension in Synthetic Dairy A/S\nNotice",
        "text_reason": None,
        "truncated": False,
        "original_size": 50,
        **changes,
    }


def item(instrument_id: int, **changes: Any) -> EvidenceItem:
    values: dict[str, Any] = {
        "kind": "announcement",
        "instrument_id": instrument_id,
        "source": SOURCE,
        "provider_item_id": "a1b2c3",
        "url": "https://view.example.test/view?id=a1b2c3",
        "title": "Lift of suspension in Synthetic Dairy A/S",
        "published_at": PUBLISHED,
        "published_reason": None,
        "retrieved_at": NOW,
        "content_hash": "b" * 64,
        "language": Language.EN,
        "text": "Lift of suspension in Synthetic Dairy A/S\nNotice",
        "text_reason": None,
        "truncated": False,
        "original_size": 50,
        **changes,
    }
    return EvidenceItem(**values)


def alembic(settings: DatabaseSettings, action: str, revision: str) -> None:
    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="test",
            password="test",
            host=settings.host,
            port=settings.port,
            database=settings.name,
        ),
        poolclass=NullPool,
    )
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        getattr(command, action)(config, revision)


def count(connection: psycopg.Connection[Any], table: str = "evidence_items") -> int:
    row = connection.execute(f"select count(*) from {table}").fetchone()  # type: ignore[call-overload]
    assert row is not None
    return int(row[0])


# Migration 0010


def test_migration_0010_upgrades_over_slice_3_data_and_keeps_it(
    settings: DatabaseSettings, query: Query
) -> None:
    query("postgres", f"create database {settings.name}")
    upgrade_to(settings, "0009")
    with connected(settings) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **filing_row(key))

    prepare_database(settings)

    assert query(settings.name, "table alembic_version") == [("0012",)]
    found = query(
        settings.name,
        "select kind, filing_type, language, title from evidence_items",
    )
    assert found == [("filing", "10-K", None, "10-K Synthetic Corp")]
    store = PostgresFilingsStore(settings)
    assert store.filing_ids(key, "sec_edgar") == {"0000000001-26-000001"}


def test_migration_0010_runs_twice_and_changes_nothing(
    migrated: DatabaseSettings, query: Query
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **feed_row(key))
    query(migrated.name, "update alembic_version set version_num = '0009'")

    alembic(migrated, "upgrade", "0010")  # every statement runs again

    assert query(migrated.name, "table alembic_version") == [("0010",)]
    assert query(migrated.name, "select count(*) from evidence_items") == [(1,)]
    with connected(migrated) as connection:
        with pytest.raises(errors.CheckViolation):
            add(connection, "evidence_items", **feed_row(key, language=None))


def test_the_language_column_is_new_and_the_other_columns_are_the_same(
    migrated: DatabaseSettings, query: Query
) -> None:
    found = query(
        migrated.name,
        "select column_name, data_type, is_nullable from information_schema.columns "
        "where table_schema = 'public' and table_name = 'evidence_items' "
        "and column_name = 'language'",
    )

    assert found == [("language", "text", "YES")]


def test_a_downgrade_removes_the_feed_items_and_the_column(
    migrated: DatabaseSettings, query: Query
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **filing_row(key))
        add(connection, "evidence_items", **feed_row(key))

    alembic(migrated, "downgrade", "0009")

    assert query(migrated.name, "table alembic_version") == [("0009",)]
    assert query(migrated.name, "select kind from evidence_items") == [("filing",)]
    columns = query(
        migrated.name,
        "select column_name from information_schema.columns "
        "where table_name = 'evidence_items' and column_name = 'language'",
    )
    assert columns == []
    prepare_database(migrated)  # and up again
    assert query(migrated.name, "table alembic_version") == [("0012",)]


# The checks of evidence_items for announcements and news


@pytest.mark.parametrize("kind", ["announcement", "news"])
def test_a_feed_item_is_accepted_with_either_kind(
    migrated: DatabaseSettings, kind: str
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **feed_row(key, kind=kind))
        assert count(connection) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"instrument_id": None},  # an announcement always has an instrument
        {"language": None},
        {"language": "sv"},
        {"language": ""},
        {"filing_type": "8-K"},
        {"published_at": None},
        {"published_reason": "no_publication_time"},
        {"published_at": None, "published_reason": "other"},
        {"text": None},
        {"content_hash": "short"},
        {"url": None},
        {"title": None},
    ],
)
@pytest.mark.parametrize("kind", ["announcement", "news"])
def test_each_check_refuses_a_bad_feed_item(
    migrated: DatabaseSettings, kind: str, bad: dict[str, Any]
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        with pytest.raises((errors.CheckViolation, errors.NotNullViolation)):
            add(connection, "evidence_items", **feed_row(key, kind=kind, **bad))


def test_a_filing_with_a_language_is_refused(migrated: DatabaseSettings) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        with pytest.raises(errors.CheckViolation):
            add(connection, "evidence_items", **filing_row(key, language="en"))


def test_an_item_without_a_time_is_accepted_with_the_publication_reason(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(
            connection,
            "evidence_items",
            **feed_row(key, published_at=None, published_reason="no_publication_time"),
        )
        assert count(connection) == 1


@pytest.mark.parametrize("language", ["da", "en", "unknown"])
def test_each_language_is_accepted(migrated: DatabaseSettings, language: str) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **feed_row(key, language=language))


def test_stored_feed_items_cannot_be_updated_deleted_or_truncated(
    migrated: DatabaseSettings,
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        add(connection, "evidence_items", **feed_row(key))
        for statement in (
            "update evidence_items set title = 'other'",
            "update evidence_items set language = 'da'",
            "delete from evidence_items",
            "truncate evidence_items",
        ):
            assert "cannot be changed" in str(refused(connection, statement))
        assert count(connection) == 1


# The store


def test_a_second_identical_insert_adds_nothing(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)

    assert store.add_item(item(key)) is True
    assert store.add_item(item(key)) is False

    with connected(migrated) as connection:
        assert count(connection) == 1


def test_an_item_stored_again_with_other_content_is_not_changed(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    store.add_item(item(key))

    assert store.add_item(item(key, content_hash="c" * 64, title="Changed")) is False

    with connected(migrated) as connection:
        row = connection.execute("select title, content_hash from evidence_items")
        assert row.fetchall() == [
            ("Lift of suspension in Synthetic Dairy A/S", "b" * 64)
        ]


def test_the_same_item_id_for_another_instrument_is_its_own_row(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        first = an_instrument(connection)
        second = an_instrument(connection, "DK0000000028")

    assert store.add_item(item(first)) is True
    assert store.add_item(item(second)) is True
    assert store.add_item(item(first, source="finnhub", kind="news")) is True

    with connected(migrated) as connection:
        assert count(connection) == 3


def test_two_simultaneous_inserts_store_one_row(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def run() -> None:
        barrier.wait()
        results.append(store.add_item(item(key)))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == [False] * 7 + [True]
    with connected(migrated) as connection:
        assert count(connection) == 1


def test_item_hashes_return_the_stored_hash_of_each_id_for_the_instrument_and_source(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
        other = an_instrument(connection, "DK0000000028")
        add(connection, "evidence_items", **filing_row(key))  # a filing: not included
    store.add_item(item(key, provider_item_id="one", content_hash="1" * 64))
    store.add_item(item(key, provider_item_id="two", content_hash="2" * 64))
    store.add_item(item(other, provider_item_id="three", content_hash="3" * 64))
    store.add_item(
        item(
            key,
            kind="news",
            source="finnhub",
            provider_item_id="4",
            content_hash="4" * 64,
        )
    )

    assert store.item_hashes(key, SOURCE) == {"one": "1" * 64, "two": "2" * 64}
    assert store.item_hashes(key, "finnhub") == {"4": "4" * 64}
    assert store.item_hashes(other, SOURCE) == {"three": "3" * 64}
    assert store.item_hashes(key, "unknown") == {}


def test_danish_characters_round_trip_unchanged(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    store.add_item(item(key, title=DANISH, text=DANISH, language=Language.DA))

    with connected(migrated) as connection:
        row = connection.execute("select title, text, language from evidence_items")
        assert row.fetchall() == [(DANISH, DANISH, "da")]


def test_an_item_without_a_time_reads_back_with_no_time(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    with connected(migrated) as connection:
        key = an_instrument(connection)
    store.add_item(
        item(
            key,
            published_at=None,
            published_reason=FeedReason.NO_PUBLICATION_TIME,
            text=None,
            text_reason=FilingsReason.TEXT_UNAVAILABLE,
            truncated=None,
            original_size=None,
        )
    )

    with connected(migrated) as connection:
        row = connection.execute(
            "select published_at, published_reason, text, text_reason from evidence_items"
        )
        assert row.fetchall() == [
            (None, "no_publication_time", None, "text_unavailable")
        ]


# Attempts


@pytest.mark.parametrize(
    "subject",
    ["announcements:nasdaq_nordic_rss:feed", "announcements:12", "news:12", "news:7"],
)
def test_the_new_attempt_subjects_are_accepted(
    store: PostgresFeedStore, migrated: DatabaseSettings, subject: str
) -> None:
    store.save_attempt(FeedAttempt(subject, "x", NOW, FetchState.FETCHED, None, NOW))

    with connected(migrated) as connection:
        assert count(connection, "fetch_attempts") == 1


@pytest.mark.parametrize(
    "subject",
    [
        "news:",
        "news:abc",
        "announcements::feed",
        "announcements:Upper:feed",
        "announcements:x:other",
        "news:1:extra",
    ],
)
def test_other_attempt_subjects_are_refused(
    migrated: DatabaseSettings, subject: str
) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.CheckViolation):
            add(
                connection,
                "fetch_attempts",
                subject=subject,
                source="x",
                attempted_at=NOW,
                state="fetched",
            )


@pytest.mark.parametrize(
    "reason",
    [
        FeedReason.NO_ANNOUNCEMENTS_SOURCE,
        FeedReason.NO_NEWS_SOURCE,
        FeedReason.NO_TICKER,
        FeedReason.MARKET_NOT_SERVED,
        FeedReason.PLAN_NOT_COVERED,
        FeedReason.DISABLED,
        Reason.NO_API_KEY,
        Reason.RATE_LIMIT,
        Reason.INVALID_RESPONSE,
    ],
)
def test_the_new_attempt_reasons_are_accepted(
    store: PostgresFeedStore, migrated: DatabaseSettings, reason: Any
) -> None:
    store.save_attempt(
        FeedAttempt("news:1", "x", NOW, FetchState.NOT_FETCHED, reason, None)
    )

    with connected(migrated) as connection:
        found = connection.execute("select reason from fetch_attempts").fetchall()
        assert found == [(reason.value,)]


@pytest.mark.parametrize(
    "reason", ["no_instrument", "ambiguous_instrument", "no_publication_time"]
)
def test_a_count_or_record_reason_is_never_an_attempt_reason(
    migrated: DatabaseSettings, reason: str
) -> None:
    with connected(migrated) as connection:
        with pytest.raises(errors.CheckViolation):
            add(
                connection,
                "fetch_attempts",
                subject="news:1",
                source="x",
                attempted_at=NOW,
                state="not_fetched",
                reason=reason,
            )


def test_the_latest_attempt_replaces_the_earlier_and_a_failure_keeps_the_last_answer(
    store: PostgresFeedStore, migrated: DatabaseSettings
) -> None:
    later = datetime(2026, 12, 18, 7, 30, tzinfo=UTC)
    store.save_attempt(FeedAttempt("news:1", "x", NOW, FetchState.FETCHED, None, NOW))
    store.save_attempt(
        FeedAttempt("news:1", "x", later, FetchState.FAILED, Reason.TIMEOUT, None)
    )

    with connected(migrated) as connection:
        found = connection.execute(
            "select attempted_at, state, reason, retrieved_at from fetch_attempts"
        ).fetchall()
        assert found == [(later, "failed", "timeout", NOW)]


def test_the_last_success_moves_only_on_an_answer_and_is_per_kind_and_instrument(
    store: PostgresFeedStore,
) -> None:
    # spec 037, REQ-004
    later = NOW + timedelta(days=1)

    def attempt(subject: str, state: FetchState, at: datetime) -> None:
        answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
        store.save_attempt(
            FeedAttempt(
                subject,
                SOURCE,
                at,
                state,
                None if answered else Reason.TIMEOUT,
                at if answered else None,
            )
        )

    attempt("news:1", FetchState.FETCHED, NOW)
    attempt("news:2", FetchState.NOT_FETCHED, NOW)
    attempt("announcements:3", FetchState.UNCHANGED, NOW)
    attempt(f"announcements:{SOURCE}:feed", FetchState.FETCHED, NOW)
    assert store.last_success("news", SOURCE) == {1: NOW}
    assert store.last_success("announcements", SOURCE) == {3: NOW}

    attempt("news:1", FetchState.FAILED, later)
    attempt("news:1", FetchState.NOT_FETCHED, later)
    assert store.last_success("news", SOURCE) == {1: NOW}
    attempt("news:1", FetchState.UNCHANGED, later)

    assert store.last_success("news", SOURCE) == {1: later}
    assert store.last_success("news", "another_source") == {}
