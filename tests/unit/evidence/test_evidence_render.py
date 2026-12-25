"""The evidence block of `import` (spec 037, contracts/cli.md). Results are made up."""

from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
    EvidenceSummary,
)
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsProviderResult,
    AnnouncementsResult,
    FeedAttempt,
    FeedInstrument,
    FeedOutcome,
    NewsResult,
    ParsedFeed,
    SkippedInstrument,
)
from agentic_investment_research.application.evidence.filings import (
    FilingsFetchResult,
    Section,
)
from agentic_investment_research.application.market.market_data import (
    MarketDataSummary,
    SourceSummary,
)
from agentic_investment_research.application.update.importing import ImportSummary
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedGap,
    FeedReason,
    FeedWindow,
)
from agentic_investment_research.domain.evidence.filings import FilingsReason
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.interfaces.cli.render.evidence import evidence_lines
from agentic_investment_research.interfaces.cli.render.import_summary import (
    print_summary,
)
from tests.support.feeds_fakes import (
    NOW,
    FakeAnnouncementsProvider,
    FakeNewsProvider,
    build_announcements,
    build_news,
)

TODAY = date(2026, 12, 24)
COVERED = Coverage(CoverageStatus.COVERED)
OFF = Coverage(CoverageStatus.DISABLED, FeedReason.DISABLED)


def period(days: int) -> UpdatePeriod:
    return UpdatePeriod(TODAY - timedelta(days=days), TODAY)


def filing(
    number: int,
    section: Section,
    *,
    state: FetchState = FetchState.FETCHED,
    reason: Reason | FilingsReason | None = None,
    stored: int = 0,
    unchanged: int = 0,
    days: int | None = 400,
) -> FilingsFetchResult:
    return FilingsFetchResult(
        number,
        section,
        state,
        reason,
        stored=stored,
        unchanged=unchanged,
        source="sec_edgar",
        period=None if days is None else period(days),
    )


def news(
    number: int,
    *,
    state: FetchState = FetchState.FETCHED,
    reason: Reason | FeedReason | None = None,
    coverage: Coverage = COVERED,
    stored: int = 0,
    unchanged: int = 0,
    days: int | None = 14,
) -> NewsResult:
    return NewsResult(
        number,
        state,
        reason,
        coverage=coverage,
        stored=stored,
        unchanged=unchanged,
        source="finnhub",
        period=None if days is None else period(days),
    )


def announcements(
    *feeds: FeedOutcome,
    stored: int = 0,
    coverage: Coverage = COVERED,
    days: int | None = 3,
    not_checked: tuple[tuple[FeedGap, int], ...] = (),
) -> AnnouncementsResult:
    return AnnouncementsResult(
        (
            AnnouncementsProviderResult(
                "nasdaq_nordic_rss",
                coverage,
                feeds=feeds,
                stored=stored,
                period=None if days is None else period(days),
                not_checked=not_checked,
            ),
        )
    )


def test_each_kind_has_its_period_and_counts_without_zeros() -> None:
    summary = EvidenceSummary(
        filings=(
            filing(1, Section.MATCH, days=None),
            filing(1, Section.FILINGS, stored=3, unchanged=1),
            filing(1, Section.FUNDAMENTALS, stored=41),
        ),
        announcements=announcements(stored=2),
        news=(
            news(1, stored=12, unchanged=4),
            news(2, state=FetchState.NOT_FETCHED, reason=Reason.RATE_LIMIT, days=3),
        ),
    )

    assert evidence_lines(summary) == [
        "Filings (sec_edgar): 2025-11-19 to 2026-12-24. 3 stored, 1 already current; "
        "41 figures stored.",
        "Announcements (nasdaq_nordic_rss): 2026-12-21 to 2026-12-24. 2 stored.",
        "News (finnhub): 2026-12-10 to 2026-12-24. 12 stored, 4 already current; "
        "1 not fetched (rate limit).",
    ]


def test_nothing_new_is_said() -> None:
    summary = EvidenceSummary(news=(news(1, state=FetchState.UNCHANGED),))

    assert evidence_lines(summary) == [
        "News (finnhub): 2026-12-10 to 2026-12-24. nothing new."
    ]


def test_off_skipped_and_failed_are_said_by_reason() -> None:
    no_contact = tuple(
        filing(
            number,
            section,
            state=FetchState.NOT_FETCHED,
            reason=FilingsReason.NO_CONTACT,
            days=None,
        )
        for number in (1, 2)
        for section in Section
    )
    skipped = SkippedInstrument(
        3, FetchState.NOT_FETCHED, FeedReason.NO_ANNOUNCEMENTS_SOURCE
    )
    summary = EvidenceSummary(
        filings=no_contact,
        announcements=AnnouncementsResult(
            announcements(coverage=OFF, days=None).providers, (skipped,)
        ),
        news=(
            news(
                1,
                state=FetchState.NOT_FETCHED,
                reason=FeedReason.DISABLED,
                coverage=OFF,
                days=None,
            ),
        ),
    )

    assert evidence_lines(summary) == [
        "Filings (sec_edgar): 2 not fetched (no contact).",
        "Announcements (nasdaq_nordic_rss): off (evidence.enabled_providers).",
        "Announcements: 1 not fetched (no announcements source).",
        "News (finnhub): off (evidence.enabled_providers).",
    ]


def test_a_fund_is_counted_as_not_fetched_with_its_reason() -> None:
    # US1-AS9
    summary = EvidenceSummary(
        filings=tuple(
            FilingsFetchResult(
                1, section, FetchState.NOT_FETCHED, FilingsReason("fund")
            )
            for section in Section
        )
    )

    assert evidence_lines(summary) == [
        "Filings: 1 not fetched (funds have no company filings)."
    ]


def test_a_failed_request_and_a_kind_that_stopped_are_said() -> None:
    failed = FeedOutcome("main", FetchState.FAILED, Reason.TIMEOUT)
    summary = EvidenceSummary(
        announcements=announcements(failed),
        failed=frozenset({EvidenceKind.FILINGS, EvidenceKind.NEWS}),
    )

    assert evidence_lines(summary) == [
        "Filings could not be updated.",
        "Announcements (nasdaq_nordic_rss): 2026-12-21 to 2026-12-24. "
        "1 failed (timeout).",
        "News could not be updated.",
    ]


def test_nothing_to_fetch_is_one_line() -> None:
    assert evidence_lines(EvidenceSummary(nothing_to_fetch=True)) == [
        "Filings, announcements and news: nothing to fetch."
    ]


@pytest.mark.parametrize("fetched", [True, False])
def test_the_block_is_printed_before_the_imported_line(
    fetched: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    sources = {"frankfurter": SourceSummary(unchanged=1)} if fetched else {}
    summary = ImportSummary(
        (),
        market_data=MarketDataSummary(sources=sources),
        evidence=EvidenceSummary(nothing_to_fetch=True),
    )
    brokers = SimpleNamespace(import_folder="imports")

    print_summary(summary, brokers, None)  # type: ignore[arg-type]

    lines = capsys.readouterr().out.splitlines()
    assert lines[-2:] == [
        "Filings, announcements and news: nothing to fetch.",
        "Nothing to import in imports.",
    ]
    prices = "Prices and rates: up to each market's last close."
    assert (prices in lines) is fetched


# What was not checked (REQ-010, US2-AS3, US2-AS4, research R4)

CUT = FeedGap(date(2026, 12, 4), date(2026, 12, 9))
SHORT = FeedGap(date(2026, 12, 10), date(2026, 12, 12))


def test_gaps_are_grouped_by_kind_provider_and_dates_with_instrument_counts() -> None:
    late = UpdatePeriod(TODAY - timedelta(days=14), TODAY, CUT)
    summary = EvidenceSummary(
        # Both sections of one instrument: one instrument
        filings=tuple(
            replace(filing(1, section), period=late)
            for section in (Section.FILINGS, Section.FUNDAMENTALS)
        ),
        announcements=announcements(not_checked=((SHORT, 2),)),
        news=(
            replace(news(1), period=late),
            replace(news(2, state=FetchState.NOT_FETCHED), period=late),
            replace(news(3), gap=SHORT),
        ),
    )

    lines = evidence_lines(summary)

    assert lines[lines.index("Not checked:") + 1 :] == [
        "  filings (sec_edgar): 2026-12-04 to 2026-12-09, 1 instrument",
        "  announcements (nasdaq_nordic_rss): 2026-12-10 to 2026-12-12, 2 instruments",
        "  news (finnhub): 2026-12-04 to 2026-12-09, 2 instruments",
        "  news (finnhub): 2026-12-10 to 2026-12-12, 1 instrument",
    ]


def test_no_gap_is_no_heading() -> None:
    assert "Not checked:" not in evidence_lines(EvidenceSummary(news=(news(1),)))


def test_a_provider_that_is_off_has_no_gap_and_names_it_when_on_again() -> None:
    apple = FeedInstrument(1, "XNAS", "SYNU", "Synthetic Tech Inc.")
    providers = {"fake_news": FakeNewsProvider()}
    off = build_news(providers=providers, enabled=())
    before = NOW - timedelta(days=20)
    off.store.save_attempt(
        FeedAttempt("news:1", "fake_news", before, FetchState.FETCHED, None, before)
    )

    while_off = EvidenceSummary(news=off.update.run([apple]))
    again = build_news(providers=providers, store=off.store)
    switched_on = EvidenceSummary(news=again.update.run([apple]))

    assert "Not checked:" not in evidence_lines(while_off)
    first = NOW.date() - timedelta(days=20)
    last = NOW.date() - timedelta(days=15)
    assert evidence_lines(switched_on)[-2:] == [
        "Not checked:",
        f"  news (fake_news): {first} to {last}, 1 instrument",
    ]


def ago(days: int) -> date:
    return NOW.date() - timedelta(days=days)


def not_checked(successes: dict[int, int], reaches_back: int) -> list[str]:
    """The gap lines of an announcements run over instruments 1 to 3. `successes` holds
    the days since each instrument's last success, the others being new, and the feed's
    oldest item is `reaches_back` days old. The look-back is 14 days."""
    provider = FakeAnnouncementsProvider()
    oldest = NOW - timedelta(days=reaches_back)
    provider.parsed["main"] = ParsedFeed((), 0, FeedWindow(oldest, NOW))
    built = build_announcements(providers={"fake_announcements": provider})
    for number, days in successes.items():
        at = NOW - timedelta(days=days)
        built.store.save_attempt(
            FeedAttempt(
                f"announcements:{number}",
                "fake_announcements",
                at,
                FetchState.FETCHED,
                None,
                at,
            )
        )
    instruments = [
        FeedInstrument(number, "XCSE", None, f"Synthetic Number {number} A/S")
        for number in (1, 2, 3)[: max(2, len(successes))]
    ]

    result = built.update.run(instruments)

    lines = evidence_lines(EvidenceSummary(announcements=result))
    if "Not checked:" not in lines:
        return []
    return lines[lines.index("Not checked:") + 1 :]


def gap_line(first: int, last: int, instruments: str) -> str:
    return (
        f"  announcements (fake_announcements): {ago(first)} to {ago(last)}, "
        f"{instruments}"
    )


def test_a_feed_reach_gap_counts_only_the_instrument_not_checked_on_those_days() -> (
    None
):
    # REQ-010: 1 was checked yesterday, 2 is new
    assert not_checked({1: 1}, reaches_back=5) == [gap_line(14, 5, "1 instrument")]


def test_a_feed_reach_gap_is_cut_to_each_instruments_own_period() -> None:
    assert not_checked({1: 3}, reaches_back=1) == [
        gap_line(14, 1, "1 instrument"),
        gap_line(3, 1, "1 instrument"),
    ]


def test_two_feeds_with_different_reach_give_one_line_with_the_longest_range() -> None:
    provider = FakeAnnouncementsProvider(feeds=("main", "north"))
    for name, days in (("main", 5), ("north", 2)):
        oldest = NOW - timedelta(days=days)
        provider.parsed[name] = ParsedFeed((), 0, FeedWindow(oldest, NOW))
    built = build_announcements(providers={"fake_announcements": provider})

    result = built.update.run(
        [FeedInstrument(1, "XCSE", None, "Synthetic Number 1 A/S")]
    )

    lines = evidence_lines(EvidenceSummary(announcements=result))
    assert lines[lines.index("Not checked:") + 1 :] == [gap_line(14, 2, "1 instrument")]


def test_each_instrument_has_its_own_look_back_gap() -> None:
    assert not_checked({1: 30, 2: 20}, reaches_back=40) == [
        gap_line(30, 15, "1 instrument"),
        gap_line(20, 15, "1 instrument"),
    ]


def test_look_back_gaps_with_the_same_dates_are_counted_together() -> None:
    # The new instrument of the second case has no look-back gap
    assert not_checked({1: 20, 2: 20}, reaches_back=40) == [
        gap_line(20, 15, "2 instruments")
    ]
    assert not_checked({1: 20}, reaches_back=40) == [gap_line(20, 15, "1 instrument")]
