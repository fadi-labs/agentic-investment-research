"""The news use case on fakes (spec 025). Tickers, headlines and times are made up."""

from datetime import UTC, date, datetime, timedelta

import pytest

from agentic_investment_research.application.evidence.feeds import (
    FeedAttempt,
    FeedInstrument,
    ParsedNews,
)
from agentic_investment_research.application.progress import Step
from agentic_investment_research.application.transport import Response, TransportTimeout
from agentic_investment_research.domain.evidence.evidence_status import (
    EvidenceState,
    Standing,
)
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedGap,
    FeedReason,
    FeedWindow,
)
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from tests.support.feeds_fakes import (
    NOW,
    BuiltNews,
    FakeNewsProvider,
    FakeTransport,
    build_news,
    feed_item,
)

ONE = FeedInstrument(1, "XNAS", "SYNU", "Synthetic Tech Inc.")
TWO = FeedInstrument(2, "XNAS", "SYNV", "Synthetic Two Inc.")
COPENHAGEN = FeedInstrument(3, "XCSE", "SYND", "Synthetic Dairy A/S")
SOURCE = "fake_news"
ITEM = feed_item("n1", "Synthetic Tech Inc. raises its outlook", entity=None)
OTHER = feed_item(
    "n2", "Another headline", datetime(2026, 12, 16, 9, tzinfo=UTC), entity=None
)


def with_news(*items: object, malformed: int = 0) -> tuple[BuiltNews, FakeNewsProvider]:
    provider = FakeNewsProvider()
    provider.parsed = ParsedNews(items, malformed, FeedWindow(None, None))  # type: ignore[arg-type]
    return build_news(providers={SOURCE: provider}), provider


# The whole look-back again: a later run would else start at the last success
AGAIN = NOW.date() - timedelta(days=14)


# US3-AS1, US3-AS5: stored once, unchanged on a rerun


def test_each_item_of_the_period_is_stored_once_as_news() -> None:
    built, _ = with_news(ITEM, OTHER)

    (result,) = built.update.run([ONE])

    assert (result.state, result.reason) == (FetchState.FETCHED, None)
    assert (result.stored, result.unchanged, result.changed_upstream) == (2, 0, 0)
    assert result.coverage == Coverage(CoverageStatus.COVERED)
    assert result.none_in_period is False
    assert result.retrieved_at == NOW
    stored = built.store.items[(1, SOURCE, "n1")]
    assert (stored.kind, stored.source, stored.instrument_id) == ("news", SOURCE, 1)
    assert stored.filing_type is None
    assert stored.language is ITEM.language
    assert stored.title == ITEM.title
    assert stored.published_at == ITEM.published_at
    assert stored.retrieved_at == NOW
    assert stored.content_hash == ITEM.content_hash
    assert len(built.transport.sent) == 1


def test_a_second_run_adds_and_changes_nothing() -> None:
    built, _ = with_news(ITEM, OTHER)
    built.update.run([ONE])
    before = dict(built.store.items)

    (second,) = built.update.run([ONE], AGAIN)

    assert (second.stored, second.unchanged, second.changed_upstream) == (0, 2, 0)
    assert second.state is FetchState.UNCHANGED
    assert built.store.items == before
    assert built.store.latest_attempt("news:1").state is FetchState.UNCHANGED  # type: ignore[union-attr]


def test_the_same_item_for_another_instrument_is_its_own_row() -> None:
    built, _ = with_news(ITEM)

    built.update.run([ONE, TWO])

    assert sorted(built.store.items) == [(1, SOURCE, "n1"), (2, SOURCE, "n1")]


def test_a_changed_hash_is_changed_upstream_and_is_not_stored() -> None:
    built, provider = with_news(ITEM)
    built.update.run([ONE])
    changed = feed_item(
        "n1", ITEM.title, entity=None, text="corrected", content_hash="f" * 64
    )
    provider.parsed = ParsedNews((changed,))

    (result,) = built.update.run([ONE], AGAIN)

    assert (result.stored, result.unchanged, result.changed_upstream) == (0, 0, 1)
    assert built.store.items[(1, SOURCE, "n1")].content_hash == ITEM.content_hash


def test_two_items_with_one_headline_and_different_ids_are_both_stored() -> None:
    a = feed_item("a", "Same headline", entity=None)
    b = feed_item("b", "Same headline", entity=None)
    built, _ = with_news(a, b)

    (result,) = built.update.run([ONE])

    assert result.stored == 2


def test_an_item_outside_the_period_is_not_stored_and_an_item_with_no_time_is() -> None:
    old = feed_item("old", "Old", datetime(2026, 11, 1, tzinfo=UTC), entity=None)
    notime = feed_item("none", "No time", None, entity=None)
    built, _ = with_news(old, notime)

    (result,) = built.update.run([ONE])

    assert [k[2] for k in built.store.items] == ["none"]
    assert built.store.items[(1, SOURCE, "none")].published_reason is (
        FeedReason.NO_PUBLICATION_TIME
    )
    assert result.stored == 1


def test_a_clock_before_the_time_flags_the_result_and_never_the_record() -> None:
    future = feed_item("f", "Future", NOW + timedelta(hours=2), entity=None)
    built, _ = with_news(future)

    (result,) = built.update.run([ONE])

    assert result.clock_anomaly is True
    assert built.store.items[(1, SOURCE, "f")].published_at == NOW + timedelta(hours=2)


def test_the_malformed_count_is_carried_and_the_valid_items_stored() -> None:
    built, _ = with_news(ITEM, malformed=3)

    (result,) = built.update.run([ONE])

    assert (result.stored, result.malformed) == (1, 3)


# US3-AS2, SC-005: covered, with no news, is the only none in period


def test_a_covered_instrument_with_no_news_is_none_in_period() -> None:
    built, _ = with_news()

    (result,) = built.update.run([ONE])

    assert result.none_in_period is True
    assert result.coverage == Coverage(CoverageStatus.COVERED)
    assert (result.state, result.reason) == (FetchState.UNCHANGED, None)
    assert result.retrieved_at == NOW
    assert built.store.items == {}


def test_an_answer_of_only_malformed_items_is_not_none_in_period() -> None:
    built, _ = with_news(malformed=2)

    (result,) = built.update.run([ONE])

    assert result.none_in_period is False


def test_an_answer_of_only_old_items_is_none_in_period() -> None:
    old = feed_item("old", "Old", datetime(2026, 11, 1, tzinfo=UTC), entity=None)
    built, _ = with_news(old)

    (result,) = built.update.run([ONE])

    assert result.none_in_period is True


# US3-AS3: a market that is not served is never "none in period"


def test_a_copenhagen_instrument_is_not_covered_sends_nothing_and_is_not_none_in_period() -> (
    None
):
    provider = FakeNewsProvider()
    provider.coverage = Coverage(
        CoverageStatus.NOT_COVERED, FeedReason.MARKET_NOT_SERVED
    )
    built = build_news(providers={SOURCE: provider})

    (result,) = built.update.run([COPENHAGEN])

    assert result.coverage is not None
    assert result.coverage.status is CoverageStatus.NOT_COVERED
    assert result.coverage.reason is FeedReason.MARKET_NOT_SERVED
    assert (result.state, result.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.MARKET_NOT_SERVED,
    )
    assert result.none_in_period is False
    assert built.transport.sent == []
    attempt = built.store.latest_attempt("news:3")
    assert attempt is not None
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.MARKET_NOT_SERVED,
    )


def test_no_ticker_is_not_fetched_and_sends_nothing() -> None:
    provider = FakeNewsProvider()
    provider.coverage = Coverage(CoverageStatus.NOT_FETCHED, FeedReason.NO_TICKER)
    built = build_news(providers={SOURCE: provider})

    (result,) = built.update.run([ONE])

    assert result.reason is FeedReason.NO_TICKER
    assert result.none_in_period is False
    assert built.transport.sent == []


def test_a_403_that_the_adapter_reads_as_a_plan_that_does_not_serve_is_not_covered() -> (
    None
):
    provider = FakeNewsProvider()
    provider.parsed = ParsedNews(reason=FeedReason.PLAN_NOT_COVERED)
    built = build_news(
        FakeTransport(Response(403, {}, "{}")), providers={SOURCE: provider}
    )

    (result,) = built.update.run([ONE])

    assert result.coverage == Coverage(
        CoverageStatus.NOT_COVERED, FeedReason.PLAN_NOT_COVERED
    )
    assert (result.state, result.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.PLAN_NOT_COVERED,
    )
    assert result.none_in_period is False
    assert built.store.items == {}
    assert len(built.transport.sent) == 1  # a 403 is not tried again


# US3-AS4, REQ-019, REQ-020: nothing is sent


def test_no_key_sends_nothing_and_says_no_api_key() -> None:
    provider = FakeNewsProvider()
    provider.parsed = ParsedNews((ITEM,))
    built = build_news(providers={SOURCE: provider}, has_key=False)

    results = built.update.run([ONE, TWO])

    assert [(r.state, r.reason) for r in results] == [
        (FetchState.NOT_FETCHED, Reason.NO_API_KEY)
    ] * 2
    assert all(
        r.coverage == Coverage(CoverageStatus.NOT_FETCHED, Reason.NO_API_KEY)
        for r in results
    )
    assert all(not r.none_in_period for r in results)
    assert built.transport.sent == []
    assert built.store.items == {}
    attempt = built.store.latest_attempt("news:1")
    assert attempt is not None and attempt.reason is Reason.NO_API_KEY


def test_a_provider_that_needs_no_key_is_fetched_without_one() -> None:
    provider = FakeNewsProvider(needs_key=False)
    provider.parsed = ParsedNews((ITEM,))
    built = build_news(providers={SOURCE: provider}, has_key=False)

    (result,) = built.update.run([ONE])

    assert result.stored == 1


def test_a_disabled_provider_sends_nothing_and_reports_disabled() -> None:
    provider = FakeNewsProvider()
    provider.parsed = ParsedNews((ITEM,))
    built = build_news(providers={SOURCE: provider}, enabled=())

    (result,) = built.update.run([ONE])

    assert result.coverage == Coverage(CoverageStatus.DISABLED, FeedReason.DISABLED)
    assert (result.state, result.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.DISABLED,
    )
    assert result.none_in_period is False
    assert built.transport.sent == []
    assert built.store.items == {}


def test_a_disabled_provider_with_no_key_says_disabled_first() -> None:
    built = build_news(enabled=(), has_key=False)

    (result,) = built.update.run([ONE])

    assert result.reason is FeedReason.DISABLED


def test_a_news_provider_with_no_adapter_is_no_news_source() -> None:
    built = build_news(providers={})

    (result,) = built.update.run([ONE])

    assert (result.state, result.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.NO_NEWS_SOURCE,
    )
    assert built.transport.sent == []


# US3-AS7, US6: a failure of one instrument stops no other


def test_a_429_leaves_the_later_instruments_not_fetched_with_no_request() -> None:
    built, _ = with_news(ITEM)
    built.transport.answers["/news/1"] = [Response(429, {}, "")]

    first, second, third = built.update.run([ONE, TWO, COPENHAGEN])

    assert (first.state, first.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
    assert (second.state, second.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
    assert second.coverage == Coverage(CoverageStatus.NOT_FETCHED, Reason.RATE_LIMIT)
    # Whatever the instrument, once the limit is shown nothing more is sent
    assert third.reason is Reason.RATE_LIMIT
    assert [r.path for r in built.transport.sent] == ["/news/1"]


def test_a_failure_of_one_instrument_leaves_the_items_of_another_stored() -> None:
    built, _ = with_news(ITEM)
    built.transport.answers["/news/1"] = [TransportTimeout("x")] * 4

    first, second = built.update.run([ONE, TWO])

    assert (first.state, first.reason) == (FetchState.FAILED, Reason.TIMEOUT)
    assert second.state is FetchState.FETCHED
    assert [k[0] for k in built.store.items] == [2]
    assert first.stored == 0


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, Reason.UNAUTHORISED),
        (404, Reason.NOT_FOUND),
        (500, Reason.HTTP_ERROR),
    ],
)
def test_a_failed_status_ends_in_the_phase_2_state_and_reason(
    status: int, reason: Reason
) -> None:
    built = build_news(FakeTransport(Response(status, {}, "")), max_retries=0)

    (result,) = built.update.run([ONE])

    assert (result.state, result.reason) == (FetchState.FAILED, reason)
    assert result.none_in_period is False
    assert built.store.items == {}


def test_an_answer_that_cannot_be_parsed_is_an_invalid_response() -> None:
    provider = FakeNewsProvider()
    provider.parsed = ParsedNews(reason=Reason.INVALID_RESPONSE)
    built = build_news(providers={SOURCE: provider})

    (result,) = built.update.run([ONE])

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.INVALID_RESPONSE)
    assert result.none_in_period is False


# The period, the attempts and what a result holds


@pytest.mark.parametrize(
    ("first", "last"),
    [(None, date(2026, 12, 19)), (date(2026, 12, 10), date(2026, 12, 9))],
)
def test_a_bad_period_is_refused_before_any_request(
    first: date | None, last: date | None
) -> None:
    built, _ = with_news(ITEM)

    with pytest.raises(ValueError, match="period"):
        built.update.run([ONE], first, last)

    assert built.transport.sent == []
    assert built.store.attempts == []


def test_the_period_is_sent_to_the_adapter_and_defaults_to_the_lookback() -> None:
    seen: list[tuple[date, date]] = []

    class Recording(FakeNewsProvider):
        def news(self, instrument: FeedInstrument, first: date, last: date):  # type: ignore[no-untyped-def]
            seen.append((first, last))
            return super().news(instrument, first, last)

    built = build_news(providers={SOURCE: Recording()})
    built.update.run([ONE])
    built.update.run([ONE], date(2026, 12, 1), date(2026, 12, 2))

    assert seen == [
        (date(2026, 12, 4), date(2026, 12, 18)),
        (date(2026, 12, 1), date(2026, 12, 2)),
    ]


def test_each_instrument_has_its_own_attempt_with_no_body_name_or_address() -> None:
    built, _ = with_news(ITEM)

    built.update.run([ONE, TWO])

    for subject in ("news:1", "news:2"):
        attempt = built.store.latest_attempt(subject)
        assert attempt is not None
        assert (attempt.state, attempt.reason, attempt.retrieved_at) == (
            FetchState.FETCHED,
            None,
            NOW,
        )
        assert attempt.source == SOURCE


def test_no_result_attempt_or_stored_url_holds_the_ticker_name_headline_or_key() -> (
    None
):
    built, _ = with_news(ITEM)

    results = built.update.run([ONE])

    text = repr(results) + repr(built.store.attempts)
    for word in ("SYNU", "Synthetic Tech", "raises its outlook", "token", "api_key"):
        assert word not in text
    for stored in built.store.items.values():
        assert "token" not in stored.url


# US6-AS3: the depth of the provider (REQ-016)


def test_a_period_inside_the_depth_has_no_gap() -> None:
    built, _ = with_news(ITEM)

    (result,) = built.update.run([ONE])

    assert result.gap is None


def test_a_period_that_starts_before_the_depth_has_the_older_part_as_the_gap() -> None:
    built, _ = with_news(ITEM)  # the fake provider's depth is 365 days
    today = NOW.date()

    (result,) = built.update.run([ONE], today - timedelta(days=400), today)

    assert result.gap == FeedGap(
        today - timedelta(days=400), today - timedelta(days=366)
    )
    assert result.stored == 1  # what the provider answered is stored all the same


def test_a_full_answer_leaves_the_days_before_its_oldest_item_as_the_gap() -> None:
    provider = FakeNewsProvider(max_items=2)
    provider.parsed = ParsedNews((ITEM, OTHER), 0, FeedWindow(None, None))
    built = build_news(providers={SOURCE: provider})
    oldest = OTHER.published_at.date()  # type: ignore[union-attr]
    first = oldest - timedelta(days=10)

    (result,) = built.update.run([ONE], first, oldest)

    assert result.gap == FeedGap(first, oldest - timedelta(days=1))


def test_an_answer_under_the_most_items_has_no_such_gap() -> None:
    provider = FakeNewsProvider(max_items=3)
    provider.parsed = ParsedNews((ITEM, OTHER), 0, FeedWindow(None, None))
    built = build_news(providers={SOURCE: provider})

    (result,) = built.update.run([ONE])

    assert result.gap is None


def test_an_empty_answer_inside_the_depth_is_none_in_period_with_no_gap() -> None:
    built, _ = with_news()

    (result,) = built.update.run([ONE])

    assert result.none_in_period is True
    assert result.gap is None


@pytest.mark.parametrize(
    ("answer", "reason", "tries"),
    [
        (TransportTimeout("x"), Reason.TIMEOUT, 3),
        (Response(503, {}, ""), Reason.HTTP_ERROR, 3),
        (Response(302, {}, ""), Reason.HTTP_ERROR, 1),
        (Response(404, {}, ""), Reason.NOT_FOUND, 1),
    ],
)
def test_a_failure_is_retried_only_as_phase_2_does_within_max_retries(
    answer: object, reason: Reason, tries: int
) -> None:
    built = build_news(FakeTransport(answer), max_retries=2)  # type: ignore[arg-type]

    (result,) = built.update.run([ONE])

    assert (result.state, result.reason) == (FetchState.FAILED, reason)
    assert len(built.transport.sent) == tries
    assert built.sleeper.waits == [1, 2][: tries - 1]
    assert built.store.latest_attempt("news:1").reason is reason  # type: ignore[union-attr]


# The period per instrument (spec 037, REQ-005)


def fetched_news(built: BuiltNews, instrument_id: int, days_ago: int) -> None:
    at = NOW - timedelta(days=days_ago)
    built.store.save_attempt(
        FeedAttempt(f"news:{instrument_id}", SOURCE, at, FetchState.FETCHED, None, at)
    )


def test_an_instrument_never_fetched_goes_the_lookback_back_with_no_gap() -> None:
    built, _ = with_news(ITEM)

    (result,) = built.update.run([ONE])

    assert result.period == UpdatePeriod(NOW.date() - timedelta(days=14), NOW.date())
    assert result.source == SOURCE


def test_each_instrument_is_asked_from_its_own_last_success() -> None:
    built, provider = with_news()
    fetched_news(built, 1, 3)

    one, two = built.update.run([ONE, TWO])

    assert one.period == UpdatePeriod(NOW.date() - timedelta(days=3), NOW.date())
    assert two.period == UpdatePeriod(NOW.date() - timedelta(days=14), NOW.date())


def test_a_source_that_is_off_or_not_covering_has_no_period() -> None:
    off = build_news(providers={SOURCE: FakeNewsProvider()}, enabled=())
    covered = FakeNewsProvider()
    covered.coverage = Coverage(
        CoverageStatus.NOT_COVERED, FeedReason.MARKET_NOT_SERVED
    )
    built = build_news(providers={SOURCE: covered})

    (disabled,) = off.update.run([ONE])
    (other,) = built.update.run([COPENHAGEN])

    assert disabled.period is None
    assert other.period is None


def test_news_progress_is_reported_per_instrument() -> None:
    seen: list[tuple[Step, int, int]] = []
    built, _ = with_news()
    built.update._on_progress = lambda *step: seen.append(step)

    built.update.run([ONE, TWO])

    assert seen == [(Step.NEWS, 1, 2), (Step.NEWS, 2, 2)]


# What today's settings allow (spec 038), without a request

NO_TICKER = Coverage(CoverageStatus.NOT_FETCHED, FeedReason.NO_TICKER)
NOT_SERVED = Coverage(CoverageStatus.NOT_COVERED, FeedReason.MARKET_NOT_SERVED)


@pytest.mark.parametrize(
    ("options", "coverage", "source", "blocked"),
    [
        ({}, None, SOURCE, None),
        ({"enabled": ()}, None, SOURCE, (EvidenceState.OFF, FeedReason.DISABLED)),
        ({"has_key": False}, None, SOURCE, (EvidenceState.OFF, Reason.NO_API_KEY)),
        (
            {},
            NOT_SERVED,
            SOURCE,
            (EvidenceState.NOT_COVERED, FeedReason.MARKET_NOT_SERVED),
        ),
        ({}, NO_TICKER, SOURCE, (EvidenceState.NOT_FETCHED, FeedReason.NO_TICKER)),
    ],
)
def test_the_standing_of_an_instrument(
    options: dict[str, object],
    coverage: Coverage | None,
    source: str | None,
    blocked: tuple[EvidenceState, str] | None,
) -> None:
    provider = FakeNewsProvider()
    provider.coverage = coverage
    built = build_news(providers={SOURCE: provider}, **options)

    assert built.update.standing(ONE) == Standing(source, blocked)
    assert not built.transport.sent
    assert not built.store.attempts


def test_a_news_provider_with_no_adapter_is_no_source() -> None:
    built = build_news(providers={})

    assert built.update.standing(ONE) == Standing(
        None, (EvidenceState.NOT_COVERED, FeedReason.NO_NEWS_SOURCE)
    )
