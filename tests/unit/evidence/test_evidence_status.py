"""The rows of the evidence section, from made-up stored attempts and the standings of
the real update use cases (spec 038)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceRow,
    EvidenceSources,
    EvidenceStatus,
    ItemSummary,
    StoredAttempt,
    evidence_status,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.market.market_data import TargetInput
from agentic_investment_research.domain.evidence.evidence_status import EvidenceState
from agentic_investment_research.domain.market.market_data import FetchState
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.feeds_fakes import build_announcements, build_news
from tests.support.filings_fakes import build

NOW = datetime(2026, 12, 25, 9, tzinfo=UTC)
TODAY = NOW.date()
EARLIER = NOW - timedelta(days=5)
FILINGS, ANNOUNCEMENTS, NEWS = EvidenceKind
SEC, FEED, WIRE = "sec_edgar", "fake_announcements", "fake_news"


def target(
    number: int = 1,
    *,
    name: str | None = "Example Corp",
    market: str = "XNAS",
    ticker: str | None = "EXMP",
    held: bool = True,
    watched: bool = False,
    benchmark: bool = False,
    kind: str | None = None,
) -> TargetInput:
    prefix = "US" if market == "XNAS" else "DK"
    return TargetInput(
        instrument_id=number,
        isin=f"{prefix}00000000{number:02}",
        mic=market,
        currency="USD",
        name=name,
        ticker=ticker,
        held=held,
        benchmark_markets=("us",) if benchmark else (),
        on_watchlist=watched,
        current_as_of=None,
        type=kind,
    )


US = target()
DANISH = target(2, name="Demo A/S", market="XCSE", ticker="DEMO")


@dataclass
class Reader:
    stored: list[StoredAttempt] = field(default_factory=list)
    items: dict[tuple[int, EvidenceKind], ItemSummary] = field(default_factory=dict)

    def attempts(self) -> Sequence[StoredAttempt]:
        return self.stored

    def item_summaries(self) -> Mapping[tuple[int, EvidenceKind], ItemSummary]:
        return self.items


def attempt(
    subject: str,
    source: str,
    state: FetchState = FetchState.FETCHED,
    reason: str | None = None,
    *,
    at: datetime = NOW,
    retrieved: datetime | None = None,
) -> StoredAttempt:
    if retrieved is None and state in (FetchState.FETCHED, FetchState.UNCHANGED):
        retrieved = at
    return StoredAttempt(subject, source, at, state, reason, retrieved)


def sources(
    reader: Reader, *, has_contact: bool = True, has_key: bool = True, **feeds: object
) -> EvidenceSources:
    news = build_news(has_key=has_key, **feeds)
    announcements = build_announcements(**feeds)
    return EvidenceSources(
        reader=reader,
        filings=build(has_contact=has_contact).update.standing,
        announcements=announcements.update.standing,
        news=news.update.standing,
    )


def status(
    *stored: StoredAttempt,
    targets: Sequence[TargetInput] = (US,),
    reader: Reader | None = None,
    **options: object,
) -> EvidenceStatus:
    reader = reader or Reader(list(stored))
    return evidence_status(
        sources(reader, **options),  # type: ignore[arg-type]
        targets,
        FrozenClock(NOW),
        14,
    )


def row(found: EvidenceStatus, kind: EvidenceKind, number: int = 1) -> EvidenceRow:
    (each,) = [r for r in found.rows if r.kind is kind and r.instrument_id == number]
    return each


def shown(found: EvidenceRow) -> tuple[str | None, str, str | None, date | None]:
    return found.source, found.state, found.reason, found.last_success


# US1-AS1


def test_the_rows_are_by_kind_and_in_each_holdings_first_then_by_name() -> None:
    targets = (
        target(1, name="Zeta", held=False, watched=True),
        target(2, name="beta"),
        target(3, name="Alpha", held=False, watched=True),
        target(4, name="Alpha", watched=True),  # held and watched: with the holdings
        target(5, name="Benchmark", held=False, benchmark=True),
        target(6, name=None),
    )

    found = status(targets=targets)

    instruments = [(4, True), (2, True), (6, True), (3, False), (1, False)]
    assert [(r.kind, r.instrument_id, r.held) for r in found.rows] == [
        (kind, *each) for kind in (FILINGS, ANNOUNCEMENTS, NEWS) for each in instruments
    ]
    assert row(found, NEWS, 6).name == "US0000000006"
    assert not found.failed


def test_no_holding_and_no_watchlist_has_no_row() -> None:
    assert status(targets=()).rows == ()


# US1-AS2


def test_a_successful_fetch_names_the_source_the_state_and_the_date() -> None:
    found = status(
        attempt("filings:1:match", SEC),
        attempt("filings:1:filings", SEC),
        attempt("filings:1:fundamentals", SEC, FetchState.UNCHANGED),
        attempt("news:1", WIRE),
        attempt(f"announcements:{FEED}:feed", FEED),
        attempt("announcements:2", FEED),
        targets=(US, DANISH),
    )

    assert shown(row(found, FILINGS)) == (SEC, "fetched", None, TODAY)
    assert shown(row(found, NEWS)) == (WIRE, "fetched", None, TODAY)
    assert shown(row(found, ANNOUNCEMENTS, 2)) == (FEED, "fetched", None, TODAY)


# US1-AS3


def test_a_company_not_found_is_not_fetched_with_the_reason() -> None:
    found = status(
        attempt("filings:1:match", SEC, FetchState.NOT_FETCHED, "company_not_found")
    )

    assert shown(row(found, FILINGS)) == (
        SEC,
        "not_fetched",
        "company_not_found",
        None,
    )


# US1-AS4


def test_a_market_with_no_source_or_not_served_is_not_covered() -> None:
    found = status(
        attempt("news:2", WIRE, FetchState.NOT_FETCHED, "plan_not_covered", at=EARLIER),
        targets=(US, DANISH),
    )

    assert shown(row(found, ANNOUNCEMENTS)) == (
        None,
        "not_covered",
        "no_announcements_source",
        None,
    )
    assert shown(row(found, FILINGS, 2)) == (
        None,
        "not_covered",
        "no_filings_source",
        None,
    )
    assert shown(row(found, NEWS, 2)) == (WIRE, "not_covered", "plan_not_covered", None)


# US1-AS5


def test_a_failure_after_a_success_keeps_the_date_of_the_success() -> None:
    found = status(
        attempt("news:1", WIRE, FetchState.FAILED, "timeout", retrieved=EARLIER),
        attempt("filings:1:match", SEC, at=EARLIER),
        attempt(
            "filings:1:filings", SEC, FetchState.FAILED, "http_error", retrieved=EARLIER
        ),
        attempt("filings:1:fundamentals", SEC, FetchState.FAILED, "timeout"),
    )

    assert shown(row(found, NEWS)) == (WIRE, "failed", "timeout", EARLIER.date())
    # A filings problem comes before a fundamentals problem
    assert shown(row(found, FILINGS)) == (SEC, "failed", "http_error", EARLIER.date())


def test_a_fundamentals_problem_is_the_reason_of_the_filings_row() -> None:
    found = status(
        attempt("filings:1:filings", SEC),
        attempt("filings:1:fundamentals", SEC, FetchState.FAILED, "invalid_response"),
    )

    assert shown(row(found, FILINGS)) == (SEC, "failed", "invalid_response", TODAY)


def test_a_failed_match_wins_over_older_section_attempts() -> None:
    older = (
        attempt("filings:1:filings", SEC, FetchState.FAILED, "http_error", at=EARLIER),
        attempt("filings:1:fundamentals", SEC, at=EARLIER),
    )
    match = attempt("filings:1:match", SEC, FetchState.FAILED, "timeout")

    assert row(status(match, *older), FILINGS).reason == "timeout"
    # A match problem older than the filings attempt says nothing any more
    old_match = replace(match, attempted_at=EARLIER - timedelta(days=1))
    fine = attempt("filings:1:filings", SEC)
    assert row(status(old_match, fine), FILINGS).state == "fetched"


# US1-AS6


def test_a_success_older_than_the_look_back_is_old() -> None:
    found = status(attempt("news:1", WIRE, at=NOW - timedelta(days=20)))

    assert shown(row(found, NEWS)) == (
        WIRE,
        "old",
        "last fetched 20 days ago",
        TODAY - timedelta(days=20),
    )


# US1-AS7


def test_a_provider_that_is_off_or_lacks_its_key_or_contact_is_off() -> None:
    success = attempt("news:1", WIRE, at=EARLIER)

    off = status(success, targets=(US, DANISH), enabled=())
    lacking = status(success, has_contact=False, has_key=False)

    assert shown(row(off, NEWS)) == (WIRE, "off", "disabled", EARLIER.date())
    assert shown(row(off, ANNOUNCEMENTS, 2)) == (FEED, "off", "disabled", None)
    assert shown(row(lacking, FILINGS)) == (SEC, "off", "no_contact", None)
    assert shown(row(lacking, NEWS)) == (WIRE, "off", "no_api_key", EARLIER.date())


# US1-AS8


def test_a_funds_filings_are_not_covered_whatever_was_stored_before() -> None:
    reader = Reader(
        [
            attempt(
                "filings:1:match", SEC, FetchState.NOT_FETCHED, "company_not_found"
            ),
            attempt("news:1", WIRE),
        ],
        {(1, FILINGS): ItemSummary(1)},
    )

    found = status(reader=reader, targets=(target(kind="etf"),))

    assert shown(row(found, FILINGS)) == (None, "not_covered", "fund", None)
    assert row(found, FILINGS).history == ItemSummary(1)
    # Announcements and news are unchanged
    assert shown(row(found, NEWS)) == (WIRE, "fetched", None, TODAY)


# Edge cases


def test_never_fetched_when_nothing_stands_in_the_way() -> None:
    found = status(targets=(US, DANISH))

    for each in (row(found, FILINGS), row(found, NEWS)):
        assert (each.state, each.reason) == ("never_fetched", "run import")
    assert row(found, ANNOUNCEMENTS, 2).state == "never_fetched"


def test_a_us_instrument_without_a_ticker_is_not_fetched() -> None:
    found = status(targets=(target(ticker=None, held=False, watched=True),))

    each = row(found, FILINGS)
    assert (each.state, each.reason) == (EvidenceState.NOT_FETCHED, "no_ticker")


def test_a_failed_shared_feed_marks_every_instrument_that_depends_on_it() -> None:
    other = target(3, name="Demo Two A/S", market="XCSE")
    found = status(
        attempt("announcements:2", FEED, at=EARLIER),
        attempt(f"announcements:{FEED}:feed", FEED, FetchState.FAILED, "timeout"),
        targets=(US, DANISH, other),
    )

    assert shown(row(found, ANNOUNCEMENTS, 2)) == (
        FEED,
        "failed",
        "timeout",
        EARLIER.date(),
    )
    assert shown(row(found, ANNOUNCEMENTS, 3)) == (FEED, "failed", "timeout", None)
    assert row(found, ANNOUNCEMENTS).state == "not_covered"


def test_a_feed_problem_older_than_the_success_says_nothing() -> None:
    found = status(
        attempt(
            f"announcements:{FEED}:feed", FEED, FetchState.FAILED, "timeout", at=EARLIER
        ),
        attempt("announcements:2", FEED),
        targets=(DANISH,),
    )

    assert row(found, ANNOUNCEMENTS, 2).state == "fetched"


def test_an_instrument_added_since_the_last_run_is_never_fetched() -> None:
    found = status(
        attempt(f"announcements:{FEED}:feed", FEED),
        attempt("announcements:2", FEED),
        targets=(DANISH, target(3, name="New A/S", market="XCSE")),
    )

    assert row(found, ANNOUNCEMENTS, 3).state == "never_fetched"


def test_a_setting_changed_since_the_last_run_follows_today() -> None:
    # Off and without a key then, both on now
    found = status(
        attempt("news:1", WIRE, FetchState.NOT_FETCHED, "disabled"),
        attempt(
            f"announcements:{FEED}:feed",
            FEED,
            FetchState.NOT_FETCHED,
            "disabled",
            retrieved=None,
        ),
        attempt("announcements:2", FEED, at=EARLIER),
        targets=(US, DANISH),
    )

    assert shown(row(found, NEWS)) == (WIRE, "never_fetched", "run import", None)
    assert row(found, ANNOUNCEMENTS, 2).state == "fetched"


def test_an_attempt_of_another_source_is_not_of_this_row() -> None:
    found = status(attempt("news:1", "replaced_source"))

    assert row(found, NEWS).state == "never_fetched"


# The history (US2)


def test_each_row_has_the_history_of_its_instrument_and_kind() -> None:
    # US2-AS1
    news = ItemSummary(150, date(2026, 12, 11), date(2026, 12, 20))
    filings = ItemSummary(2, date(2025, 11, 20), date(2026, 11, 30))
    reader = Reader(items={(1, NEWS): news, (1, FILINGS): filings})

    found = status(reader=reader, targets=(US, DANISH))

    assert row(found, NEWS).history == news
    assert row(found, FILINGS).history == filings
    # US2-AS2
    assert row(found, ANNOUNCEMENTS).history is None
    assert row(found, NEWS, 2).history is None


def test_a_failed_or_off_row_still_shows_its_history() -> None:
    # US2-AS3
    stored = ItemSummary(1, date(2026, 12, 1), date(2026, 12, 1))
    reader = Reader(
        [attempt("news:1", WIRE, FetchState.FAILED, "timeout")],
        {(1, NEWS): stored, (1, ANNOUNCEMENTS): stored},
    )

    failed = status(reader=reader)
    off = status(reader=reader, enabled=())

    assert (row(failed, NEWS).state, row(failed, NEWS).history) == ("failed", stored)
    assert (row(off, NEWS).state, row(off, NEWS).history) == ("off", stored)
    # Also where there is no source any more
    assert row(off, ANNOUNCEMENTS).source is None
    assert row(off, ANNOUNCEMENTS).history == stored
