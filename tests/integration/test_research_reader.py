"""The research reader on a real PostgreSQL (spec 026, T004, NFR-055).

Every name, title and text is made up.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import errors
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.domain.filings import Concept, FilingsReason
from agentic_investment_research.domain.market_data import FetchState
from agentic_investment_research.infrastructure.database.research import (
    PostgresResearchReader,
)
from agentic_investment_research.infrastructure.database.startup import prepare_database
from tests.integration.test_evidence_store import item_row as filing_row
from tests.integration.test_feeds_store import SOURCE as FEED_SOURCE
from tests.integration.test_feeds_store import (
    feed_row,
)
from tests.integration.test_instrument_store import add, instrument, past
from tests.integration.test_ledger import NOW, connected

PROVIDERS = {"dk": FEED_SOURCE}
DAY = timedelta(days=1)
EDGE = datetime(2026, 12, 17, 7, 30, tzinfo=UTC)


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


@pytest.fixture
def reader(migrated: DatabaseSettings) -> PostgresResearchReader:
    return PostgresResearchReader(migrated, PROVIDERS)


def listed(connection: psycopg.Connection[Any], isin: str, **changes: Any) -> int:
    return int(add(connection, "instruments", **instrument(isin=isin, **changes)))


def attempt(
    connection: psycopg.Connection[Any], subject: str, state: str, **changes: Any
) -> None:
    add(
        connection,
        "fetch_attempts",
        **{
            "subject": subject,
            "source": FEED_SOURCE,
            "attempted_at": NOW,
            "state": state,
            "reason": None,
            **changes,
        },
    )


# instrument


def test_the_instrument_is_found_by_isin_with_its_stored_identity(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(
            connection,
            "DK0000000010",
            name="Synthetic Dairy A/S",
            ticker="SYND",
            type="stock",
            sector="Food",
            country="DK",
        )

    found = reader.instrument("DK0000000010")

    assert found is not None
    assert found.instrument_id == key
    assert (found.name, found.ticker, found.exchange) == (
        "Synthetic Dairy A/S",
        "SYND",
        "XCSE",
    )
    assert (found.instrument_type, found.sector, found.country, found.currency) == (
        "stock",
        "Food",
        "DK",
        "DKK",
    )
    assert found.updated_at == NOW


def test_an_unknown_isin_is_none_and_a_missing_field_is_none(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        listed(connection, "DK0000000010")

    assert reader.instrument("DK0000000028") is None
    found = reader.instrument("DK0000000010")
    assert found is not None
    assert (found.ticker, found.sector, found.country) == (
        None,
        None,
        None,
    )


def test_a_listed_instrument_comes_before_a_past_one_of_the_same_isin(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        add(connection, "instruments", **past(isin="DK0000000010", currency="EUR"))
        key = listed(connection, "DK0000000010")

    found = reader.instrument("DK0000000010")

    assert found is not None
    assert found.instrument_id == key


# evidence


def test_evidence_is_newest_first_with_undated_last_and_stable_on_ties(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        ids = {
            name: int(
                add(
                    connection,
                    "evidence_items",
                    **feed_row(
                        key,
                        provider_item_id=name,
                        title=name,
                        published_at=when,
                        published_reason=reason,
                    ),
                )
            )
            for name, when, reason in [
                ("old", EDGE - 3 * DAY, None),
                ("undated", None, "no_publication_time"),
                ("tie-b", EDGE, None),
                ("new", EDGE + DAY, None),
                ("tie-a", EDGE, None),
            ]
        }

    page = reader.evidence(key, "announcement", EDGE - 10 * DAY, 10)

    assert [each.item.title for each in page.items] == [
        "new",
        "tie-b",  # equal times keep the order of their ids
        "tie-a",
        "old",
        "undated",
    ]
    assert page.total == 5
    assert [each.id for each in page.items][:3] == [
        ids["new"],
        ids["tie-b"],
        ids["tie-a"],
    ]
    undated = page.items[-1].item
    assert undated.published_at is None
    assert undated.published_reason is not None
    assert undated.published_reason.value == "no_publication_time"


def test_the_window_and_the_limit_are_applied_and_the_total_counts_the_window(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        for index in range(5):
            add(
                connection,
                "evidence_items",
                **feed_row(
                    key,
                    provider_item_id=f"n{index}",
                    title=f"n{index}",
                    published_at=EDGE - index * DAY,
                ),
            )

    page = reader.evidence(key, "announcement", EDGE - 2 * DAY, 2)

    assert [each.item.title for each in page.items] == ["n0", "n1"]
    assert page.total == 3  # n0, n1 and n2 are in the window


def test_evidence_is_of_one_instrument_and_one_kind(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        other = listed(connection, "DK0000000028")
        add(connection, "evidence_items", **feed_row(key, provider_item_id="mine"))
        add(connection, "evidence_items", **feed_row(other, provider_item_id="other"))
        add(connection, "evidence_items", **filing_row(key))

    assert [
        e.item.provider_item_id
        for e in reader.evidence(key, "announcement", EDGE - DAY, 9).items
    ] == ["mine"]
    filings = reader.evidence(key, "filing", EDGE - 400 * DAY, 9)
    assert [e.item.kind for e in filings.items] == ["filing"]
    assert reader.evidence(key, "news", EDGE - 400 * DAY, 9).total == 0


# coverage


def test_coverage_of_a_covered_empty_answer(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        attempt(connection, f"news:{key}", "fetched")

    note = reader.coverage(key, "news")

    assert note.state is FetchState.FETCHED
    assert note.reason is None
    assert note.attempted_at == NOW
    assert note.subject == f"news:{key}"


def test_coverage_says_not_fetched_with_its_stored_reason(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        attempt(
            connection,
            f"filings:{key}:filings",
            "not_fetched",
            reason="no_filings_source",
        )

    note = reader.coverage(key, "filing")

    assert (note.state, note.reason) == (
        FetchState.NOT_FETCHED,
        FilingsReason.NO_FILINGS_SOURCE.value,
    )


def test_coverage_says_failed_and_takes_the_newest_attempt(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        subject = f"news:{key}"
        attempt(connection, subject, "fetched", attempted_at=NOW - DAY)
        attempt(connection, subject, "failed", source="finnhub", reason="timeout")

    note = reader.coverage(key, "news")

    assert (note.state, note.reason, note.attempted_at) == (
        FetchState.FAILED,
        "timeout",
        NOW,
    )


def test_coverage_with_no_attempt_is_never_fetched(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")

    note = reader.coverage(key, "filing")

    assert (note.state, note.reason, note.attempted_at) == (None, None, None)


def test_announcements_coverage_follows_the_provider_of_the_market(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "DK0000000010")
        attempt(connection, f"announcements:{FEED_SOURCE}:feed", "fetched")
        us = listed(connection, "US0000000002", mic="XNAS", currency="USD")

    assert reader.coverage(key, "announcement").state is FetchState.FETCHED
    # No provider serves the market: the stored words of the feeds, and no attempt
    none = reader.coverage(us, "announcement")
    assert (none.state, none.reason, none.attempted_at) == (
        FetchState.NOT_FETCHED,
        "no_announcements_source",
        None,
    )
    assert (
        PostgresResearchReader(reader._settings, {})
        .coverage(  # type: ignore[attr-defined]
            key, "announcement"
        )
        .reason
        == "no_announcements_source"
    )


# fundamental gaps


def test_fundamental_gaps_are_the_stored_reasons(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        key = listed(connection, "US0000000002", mic="XNAS", currency="USD")
        add(
            connection,
            "fundamental_gaps",
            instrument_id=key,
            source="sec_edgar",
            concept="revenue",
            reason="not_reported",
            recorded_at=NOW,
        )

    gaps = reader.fundamental_gaps(key)

    assert set(gaps) == {Concept.REVENUE}
    assert gaps[Concept.REVENUE].reason is FilingsReason.NOT_REPORTED
    assert gaps[Concept.REVENUE].recorded_at == NOW


# read only


def test_a_write_on_the_readers_connection_fails(
    migrated: DatabaseSettings, reader: PostgresResearchReader
) -> None:
    with connected(migrated) as connection:
        listed(connection, "DK0000000010")

    with reader.read_only_connection() as connection:
        assert (
            connection.execute(text("select count(*) from instruments")).scalar() == 1
        )
        for statement in (
            "update instruments set name = 'x'",
            "delete from instruments",
            "insert into fetch_attempts (subject, source, attempted_at, state)"
            " values ('s', 'p', now(), 'fetched')",
        ):
            with pytest.raises(DBAPIError) as error:
                connection.execute(text(statement))
            assert isinstance(error.value.orig, errors.ReadOnlySqlTransaction)
            connection.rollback()

    with connected(migrated) as connection:
        row = connection.execute("select count(*) from fetch_attempts").fetchone()  # type: ignore[call-overload]
        assert row is not None and row[0] == 0
    assert reader.instrument("DK0000000010") is not None
