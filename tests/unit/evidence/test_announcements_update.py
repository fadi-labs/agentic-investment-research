"""The announcements use case on fakes (spec 025). Names, titles and times are made up."""

import dataclasses
from datetime import UTC, date, datetime, timedelta

import pytest

from agentic_investment_research.application.evidence.feeds import (
    FeedAttempt,
    FeedInstrument,
    ParsedFeed,
    ParsedNews,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportTimeout,
)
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
    Language,
)
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from tests.support.feeds_fakes import (
    ENTITY,
    NOW,
    BuiltAnnouncements,
    FakeAnnouncementsProvider,
    FakeFeedStore,
    FakeNewsProvider,
    FakeTransport,
    build_announcements,
    feed_item,
)

DAIRY = FeedInstrument(1, "XCSE", "SYNA", "Synthetic Dairy A/S")
BANK = FeedInstrument(2, "XCSE", None, "Synthetic Bank A/S")
STOCKHOLM = FeedInstrument(3, "XSTO", "SYNS", "Synthetic Stockholm AB")
SOURCE = "fake_announcements"


def window(*items: object) -> FeedWindow:
    times = [i.published_at for i in items if i.published_at]  # type: ignore[attr-defined]
    return FeedWindow(min(times), max(times)) if times else FeedWindow(None, None)


def with_feed(
    *items: object, malformed: int = 0, feeds: tuple[str, ...] = ("main",)
) -> tuple[BuiltAnnouncements, FakeAnnouncementsProvider]:
    provider = FakeAnnouncementsProvider(feeds=feeds)
    provider.parsed[feeds[0]] = ParsedFeed(items, malformed, window(*items))  # type: ignore[arg-type]
    built = build_announcements(providers={SOURCE: provider})
    return built, provider


DAIRY_ITEM = feed_item("a1", "Lift of Suspension in Synthetic Dairy A/S")
BANK_ITEM = feed_item("b2", "Name change of Synthetic Bank A/S")
UNKNOWN_ITEM = feed_item("c3", "Suspension of Unknown Holdings A/S")

# The whole look-back again: a later run would else start at the last success
AGAIN = NOW.date() - timedelta(days=14)


# US1-AS1: two instruments stored, an unknown company counted


def test_a_notice_of_each_instrument_is_stored_and_an_unknown_company_is_counted() -> (
    None
):
    built, _ = with_feed(DAIRY_ITEM, BANK_ITEM, UNKNOWN_ITEM)

    result = built.update.run([DAIRY, BANK])

    (provider,) = result.providers
    assert (provider.stored, provider.unchanged, provider.unmatched) == (2, 0, 1)
    assert {(k[0], k[2]) for k in built.store.items} == {(1, "a1"), (2, "b2")}
    assert provider.coverage.status is CoverageStatus.COVERED
    stored = built.store.items[(1, SOURCE, "a1")]
    assert stored.kind == "announcement"
    assert stored.source == SOURCE
    assert stored.language is Language.EN
    assert stored.published_at == datetime(2026, 12, 17, 7, 30, tzinfo=UTC)
    assert stored.retrieved_at == NOW
    assert stored.filing_type is None
    assert stored.title == DAIRY_ITEM.title
    assert stored.url == DAIRY_ITEM.url
    assert stored.content_hash == DAIRY_ITEM.content_hash
    assert stored.text == DAIRY_ITEM.text
    assert (stored.truncated, stored.original_size) == (
        False,
        len(DAIRY_ITEM.text or ""),
    )


def test_the_unmatched_notice_is_in_no_stored_field_and_its_name_in_no_result() -> None:
    built, _ = with_feed(DAIRY_ITEM, UNKNOWN_ITEM)

    result = built.update.run([DAIRY])

    text = repr(result) + repr(built.store.attempts)
    assert "Unknown Holdings" not in text
    assert "Synthetic Dairy" not in text  # no instrument name, no title
    assert "Lift of Suspension" not in text
    assert all(
        "Unknown" not in (i.title + (i.text or "")) for i in built.store.items.values()
    )


def test_the_result_holds_counts_per_reason_and_nothing_else_of_a_notice() -> None:
    twin = FeedInstrument(4, "XCSE", None, "Synthetic Bank A/S")
    built, _ = with_feed(
        DAIRY_ITEM,
        UNKNOWN_ITEM,
        feed_item("d4", "Suspension of Synthetic Bank A/S"),  # two share classes
        feed_item("e5", "Notice of Synthetic Oslo", entity="Fake Exchange Oslo"),
    )

    (provider,) = built.update.run([DAIRY, BANK, twin]).providers

    assert (
        provider.stored,
        provider.unmatched,
        provider.ambiguous,
        provider.other_market,
        provider.malformed,
        provider.changed_upstream,
    ) == (1, 1, 1, 1, 0, 0)
    fields = {f.name for f in dataclasses.fields(provider)}
    assert not fields & {"title", "name", "text", "titles", "names", "items"}


def test_a_notice_from_another_exchange_entity_is_other_market_and_never_matched() -> (
    None
):
    other = feed_item(
        "o1", "Lift of Suspension in Synthetic Dairy A/S", entity="Elsewhere AB"
    )
    nothing = feed_item("o2", "Lift of Suspension in Synthetic Dairy A/S", entity=None)
    built, _ = with_feed(other, nothing)

    (provider,) = built.update.run([DAIRY]).providers

    assert (provider.other_market, provider.stored, provider.unmatched) == (2, 0, 0)
    assert built.store.items == {}


def test_the_entity_is_compared_after_the_same_normalisation_as_names() -> None:
    item = feed_item("o1", "Notice of Synthetic Dairy A/S", entity="FAKE  exchange a-s")
    built, _ = with_feed(item)

    (provider,) = built.update.run([DAIRY]).providers

    assert (provider.stored, provider.other_market) == (1, 0)


def test_the_entity_is_never_stored() -> None:
    built, _ = with_feed(DAIRY_ITEM)

    built.update.run([DAIRY])

    (stored,) = built.store.items.values()
    assert ENTITY not in repr(dataclasses.asdict(stored))


# US1-AS3, SC-002: the same feed again


def test_a_second_run_adds_nothing_and_counts_every_item_unchanged() -> None:
    built, _ = with_feed(DAIRY_ITEM, BANK_ITEM, UNKNOWN_ITEM)
    built.update.run([DAIRY, BANK])
    before = dict(built.store.items)

    (provider,) = built.update.run([DAIRY, BANK], AGAIN).providers

    assert (provider.stored, provider.unchanged, provider.changed_upstream) == (0, 2, 0)
    assert built.store.items == before
    assert [(c.instrument_id, c.stored, c.unchanged) for c in provider.instruments] == [
        (1, 0, 1),
        (2, 0, 1),
    ]


def test_the_same_item_in_two_feeds_is_stored_once() -> None:
    provider = FakeAnnouncementsProvider(feeds=("main", "north"))
    provider.parsed["main"] = ParsedFeed((DAIRY_ITEM,), 0, window(DAIRY_ITEM))
    provider.parsed["north"] = ParsedFeed((DAIRY_ITEM,), 0, window(DAIRY_ITEM))
    built = build_announcements(providers={SOURCE: provider})

    (result,) = built.update.run([DAIRY]).providers

    assert (result.stored, result.unchanged) == (1, 1)
    assert len(built.store.items) == 1


def test_another_hash_for_a_stored_id_is_changed_upstream_and_is_not_stored() -> None:
    built, provider = with_feed(DAIRY_ITEM)
    built.update.run([DAIRY])
    changed = feed_item(
        "a1", DAIRY_ITEM.title, text="A corrected text", content_hash="f" * 64
    )
    provider.parsed["main"] = ParsedFeed((changed,), 0, window(changed))

    (result,) = built.update.run([DAIRY], AGAIN).providers

    assert (result.stored, result.unchanged, result.changed_upstream) == (0, 0, 1)
    (stored,) = built.store.items.values()
    assert stored.content_hash == DAIRY_ITEM.content_hash
    assert stored.text == DAIRY_ITEM.text


def test_an_item_that_another_run_stored_first_is_unchanged_not_an_error() -> None:
    class BlindStore(FakeFeedStore):
        """The read happens before the other run's insert, so it shows nothing."""

        def item_hashes(self, instrument_id: int, source: str) -> dict[str, str]:
            return {}

    store = BlindStore()
    built, provider = with_feed(DAIRY_ITEM)
    other = build_announcements(providers={SOURCE: provider}, store=store)
    other.update.run([DAIRY])  # the other run stores it
    assert len(store.items) == 1

    (result,) = other.update.run([DAIRY], AGAIN).providers

    assert (result.stored, result.unchanged) == (0, 1)
    assert len(store.items) == 1


# US1-AS4, US1-AS5: the period


def test_an_item_outside_the_period_is_not_stored_and_not_counted() -> None:
    old = feed_item(
        "old",
        "Notice of Synthetic Dairy A/S",
        datetime(2026, 12, 3, 23, 59, tzinfo=UTC),
    )
    edge = feed_item(
        "edge", "Notice of Synthetic Dairy A/S", datetime(2026, 12, 4, 0, 0, tzinfo=UTC)
    )
    built, _ = with_feed(old, edge)

    (provider,) = built.update.run([DAIRY]).providers

    assert [k[2] for k in built.store.items] == ["edge"]  # 14 days back from 18 Dec
    assert (provider.stored, provider.unmatched, provider.unchanged) == (1, 0, 0)


def test_an_explicit_period_has_both_ends_inclusive() -> None:
    items = [
        feed_item(
            f"i{day}",
            "Notice of Synthetic Dairy A/S",
            datetime(2026, 12, day, 12, tzinfo=UTC),
        )
        for day in (9, 10, 11, 12)
    ]
    built, _ = with_feed(*items)

    built.update.run([DAIRY], date(2026, 12, 10), date(2026, 12, 11))

    assert sorted(k[2] for k in built.store.items) == ["i10", "i11"]


def test_a_feed_with_no_item_in_the_period_is_none_in_period_not_a_failure() -> None:
    old = feed_item(
        "old", "Notice of Synthetic Dairy A/S", datetime(2026, 11, 1, tzinfo=UTC)
    )
    built, _ = with_feed(old)

    result = built.update.run([DAIRY])

    (provider,) = result.providers
    assert provider.none_in_period is True
    assert [f.state for f in provider.feeds] == [FetchState.UNCHANGED]
    assert provider.coverage.status is CoverageStatus.COVERED
    assert result.retrieved_at == NOW
    assert built.store.items == {}


def test_a_feed_with_items_of_the_period_is_not_none_in_period() -> None:
    built, _ = with_feed(UNKNOWN_ITEM)  # in the period, but not an instrument's

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.none_in_period is False


def test_an_item_with_no_time_is_stored_with_the_reason_never_the_retrieval_time() -> (
    None
):
    notime = feed_item("n1", "Notice of Synthetic Dairy A/S", None)
    built, _ = with_feed(notime)

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.stored == 1
    (stored,) = built.store.items.values()
    assert stored.published_at is None
    assert stored.published_reason is FeedReason.NO_PUBLICATION_TIME
    assert stored.retrieved_at == NOW


def test_a_default_period_is_the_lookback_up_to_today() -> None:
    built, _ = with_feed(DAIRY_ITEM)
    built.update.run([DAIRY])
    assert len(built.store.items) == 1

    short = build_announcements(
        providers={SOURCE: with_feed(DAIRY_ITEM)[1]}, lookback_days=0
    )
    short.update.run([DAIRY])
    assert short.store.items == {}  # 17 December is before 18 December


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (None, date(2026, 12, 19)),  # in the future
        (date(2026, 12, 10), date(2026, 12, 9)),  # ends before it starts
        (date(2027, 1, 1), None),  # starts after today
    ],
)
def test_a_bad_period_is_refused_before_any_request(
    first: date | None, last: date | None
) -> None:
    built, _ = with_feed(DAIRY_ITEM)

    with pytest.raises(ValueError, match="period"):
        built.update.run([DAIRY], first, last)

    assert built.transport.sent == []
    assert built.store.attempts == []


# US2-AS6, REQ-006, REQ-020: nothing is sent


def test_an_instrument_whose_market_has_no_provider_is_skipped_and_nothing_is_sent() -> (
    None
):
    built, _ = with_feed(DAIRY_ITEM)

    result = built.update.run([STOCKHOLM])

    assert result.providers == ()
    assert [(s.instrument_id, s.state, s.reason) for s in result.skipped] == [
        (3, FetchState.NOT_FETCHED, FeedReason.NO_ANNOUNCEMENTS_SOURCE)
    ]
    assert built.transport.sent == []


def test_a_mixed_list_skips_the_stockholm_instrument_and_fetches_for_the_other() -> (
    None
):
    built, _ = with_feed(DAIRY_ITEM)

    result = built.update.run([STOCKHOLM, DAIRY])

    assert [s.instrument_id for s in result.skipped] == [3]
    assert [p.stored for p in result.providers] == [1]
    assert len(built.transport.sent) == 1


def test_a_provider_that_is_off_sends_nothing_and_reports_disabled() -> None:
    provider = FakeAnnouncementsProvider()
    provider.parsed["main"] = ParsedFeed((DAIRY_ITEM,), 0, window(DAIRY_ITEM))
    built = build_announcements(providers={SOURCE: provider}, enabled=())

    (result,) = built.update.run([DAIRY]).providers

    assert result.coverage.status is CoverageStatus.DISABLED
    assert result.coverage.reason is FeedReason.DISABLED
    assert result.feeds == ()
    assert result.none_in_period is False  # disabled is not "none in period"
    assert built.transport.sent == []
    assert built.store.items == {}
    attempt = built.store.latest_attempt(f"announcements:{SOURCE}:feed")
    assert attempt is not None
    assert (attempt.state, attempt.reason) == (
        FetchState.NOT_FETCHED,
        FeedReason.DISABLED,
    )


def test_no_instruments_send_nothing() -> None:
    built, _ = with_feed(DAIRY_ITEM)

    result = built.update.run([])

    assert result.providers == () and result.skipped == ()
    assert built.transport.sent == []


def test_a_provider_that_does_not_serve_the_region_is_no_source() -> None:
    provider = FakeAnnouncementsProvider(regions=frozenset({"se"}))
    built = build_announcements(providers={SOURCE: provider})

    result = built.update.run([DAIRY])

    assert result.providers == ()
    assert result.skipped[0].reason is FeedReason.NO_ANNOUNCEMENTS_SOURCE
    assert built.transport.sent == []


def test_a_provider_with_no_adapter_is_no_source() -> None:
    built = build_announcements(providers={})

    assert (
        built.update.run([DAIRY]).skipped[0].reason
        is FeedReason.NO_ANNOUNCEMENTS_SOURCE
    )


# The attempt


def test_the_attempt_of_a_fetch_is_recorded_with_no_body_name_or_address() -> None:
    built, _ = with_feed(DAIRY_ITEM)

    built.update.run([DAIRY])

    attempt = built.store.latest_attempt(f"announcements:{SOURCE}:feed")
    assert attempt is not None
    assert (attempt.state, attempt.reason, attempt.retrieved_at) == (
        FetchState.FETCHED,
        None,
        NOW,
    )
    assert attempt.source == SOURCE
    built.update.run([DAIRY])
    assert built.store.attempts[-1].state is FetchState.UNCHANGED


# The clock (edge case)


def test_a_clock_before_the_publication_time_is_flagged_in_the_result_only() -> None:
    future = feed_item("f1", "Notice of Synthetic Dairy A/S", NOW + timedelta(hours=1))
    built, _ = with_feed(future, BANK_ITEM)

    (provider,) = built.update.run([DAIRY, BANK]).providers

    assert provider.clock_anomaly is True
    stored = built.store.items[(1, SOURCE, "f1")]
    assert stored.published_at == NOW + timedelta(hours=1)  # stored as read
    assert "anomaly" not in repr(dataclasses.asdict(stored))


def test_a_normal_clock_sets_no_flag() -> None:
    built, _ = with_feed(DAIRY_ITEM)

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.clock_anomaly is False


def test_a_malformed_count_of_the_feed_is_carried_to_the_result() -> None:
    built, _ = with_feed(DAIRY_ITEM, malformed=2)

    (provider,) = built.update.run([DAIRY]).providers

    assert (provider.stored, provider.malformed) == (1, 2)


# US6-AS1 to AS4: gaps (REQ-016)


def test_a_feed_that_starts_inside_the_period_reports_a_gap_to_its_oldest_day() -> None:
    inside = feed_item(
        "a0", "Notice of Synthetic Dairy A/S", datetime(2026, 12, 10, 9, tzinfo=UTC)
    )
    built, _ = with_feed(inside, DAIRY_ITEM)

    result = built.update.run([DAIRY])  # the period is 4 to 18 December

    (provider,) = result.providers
    assert provider.gaps == (FeedGap(date(2026, 12, 4), date(2026, 12, 10)),)
    assert provider.stored == 2  # the items inside the window are stored all the same
    assert provider.none_in_period is False


def test_a_feed_that_reaches_before_the_period_reports_no_gap() -> None:
    old = feed_item(
        "a0", "Notice of Synthetic Dairy A/S", datetime(2026, 12, 1, 9, tzinfo=UTC)
    )
    built, _ = with_feed(old, DAIRY_ITEM)

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.gaps == ()


def test_an_empty_feed_is_none_in_period_with_a_gap_for_the_whole_period() -> None:
    built, _ = with_feed()

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.none_in_period is True
    assert provider.gaps == (FeedGap(date(2026, 12, 4), date(2026, 12, 18)),)


def test_a_feed_whose_items_have_no_time_has_no_window_and_the_whole_period_as_the_gap() -> (
    None
):
    timeless = feed_item("a0", "Notice of Synthetic Dairy A/S", None)
    built, _ = with_feed(timeless)

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.stored == 1
    assert provider.gaps == (FeedGap(date(2026, 12, 4), date(2026, 12, 18)),)


def test_each_feed_has_its_own_gap_and_the_period_follows_an_explicit_start() -> None:
    provider = FakeAnnouncementsProvider(feeds=("main", "north"))
    early = feed_item(
        "a0", "Notice of Synthetic Dairy A/S", datetime(2026, 12, 1, 9, tzinfo=UTC)
    )
    late = feed_item(
        "a2", "Another Synthetic Dairy A/S", datetime(2026, 12, 12, 9, tzinfo=UTC)
    )
    provider.parsed["main"] = ParsedFeed((early,), 0, window(early))
    provider.parsed["north"] = ParsedFeed((late,), 0, window(late))
    built = build_announcements(providers={SOURCE: provider})

    (result,) = built.update.run(
        [DAIRY], date(2026, 12, 8), date(2026, 12, 18)
    ).providers

    assert [(f.feed, f.gap) for f in result.feeds] == [
        ("main", None),
        ("north", FeedGap(date(2026, 12, 8), date(2026, 12, 12))),
    ]


def test_a_failed_feed_reports_no_gap_but_its_reason() -> None:
    built = build_announcements(
        FakeTransport(Response(500, {}, "")),
        providers={SOURCE: FakeAnnouncementsProvider()},
        max_retries=0,
    )

    (provider,) = built.update.run([DAIRY]).providers

    assert provider.gaps == ()
    assert provider.feeds[0].reason is Reason.HTTP_ERROR


def test_a_gap_is_never_stored() -> None:
    inside = feed_item(
        "a0", "Notice of Synthetic Dairy A/S", datetime(2026, 12, 10, 9, tzinfo=UTC)
    )
    built, _ = with_feed(inside)
    built.update.run([DAIRY])

    stored = built.store.items[(1, SOURCE, "a0")]

    assert "gap" not in repr(stored).lower()
    assert all("gap" not in repr(a).lower() for a in built.store.attempts)


# US6-AS5 to AS7: failures and their boundaries (REQ-015, REQ-017, REQ-018)


def over_recordings(scenario: str, **options: object) -> BuiltAnnouncements:
    from agentic_investment_research.infrastructure.feeds.nasdaq_nordic_rss import (
        NasdaqNordicRss,
    )
    from agentic_investment_research.infrastructure.replay import (
        ReplayProviderTransport,
    )
    from tests.support.market_data_contract import PROVIDERS, settings

    return build_announcements(
        ReplayProviderTransport(PROVIDERS / "nasdaq_nordic_rss" / scenario),
        providers={"nasdaq_nordic_rss": NasdaqNordicRss(settings())},
        announcements="nasdaq_nordic_rss",
        **options,
    )


def test_a_server_error_of_the_main_feed_leaves_first_north_stored() -> None:
    built = over_recordings("notices-server-error")

    (provider,) = built.update.run([DAIRY]).providers

    main, north = provider.feeds
    assert (main.state, main.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)
    assert north.reason is None
    assert provider.stored == 1
    assert [k[2] for k in built.store.items] == ["9f"]
    assert provider.coverage.status is CoverageStatus.COVERED  # one feed did answer
    assert built.sleeper.waits == [1, 2, 4]  # the Phase 2 backoff, within max_retries
    assert len(built.transport.received) == 4 + 1
    attempt = built.store.latest_attempt("announcements:nasdaq_nordic_rss:feed")
    assert attempt is not None
    assert (attempt.state, attempt.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)


def test_a_rate_limit_ends_the_run_with_no_request_for_the_next_feed() -> None:
    built = over_recordings("notices-rate-limited")

    (provider,) = built.update.run([DAIRY]).providers

    main, north = provider.feeds
    assert (main.state, main.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
    assert (north.state, north.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
    assert provider.coverage == Coverage(CoverageStatus.NOT_FETCHED, Reason.RATE_LIMIT)
    assert provider.none_in_period is False
    assert len(built.transport.received) == 1
    assert built.sleeper.waits == []
    assert built.store.items == {}


def test_a_redirect_is_a_failure_and_is_neither_followed_nor_tried_again() -> None:
    built = over_recordings("notices-redirect")

    (provider,) = built.update.run([DAIRY]).providers

    main, north = provider.feeds
    assert (main.state, main.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)
    assert north.reason is None
    assert provider.stored == 1
    assert [r.path for r in built.transport.received] == [
        "/news/rss/mainMarketNotices",
        "/news/rss/firstNorthNotices",
    ]
    assert built.sleeper.waits == []


@pytest.mark.parametrize(
    ("answer", "state", "reason"),
    [
        (TransportTimeout("x"), FetchState.FAILED, Reason.TIMEOUT),
        (Response(401, {}, ""), FetchState.FAILED, Reason.UNAUTHORISED),
        (Response(403, {}, ""), FetchState.FAILED, Reason.UNAUTHORISED),
        (Response(404, {}, ""), FetchState.FAILED, Reason.NOT_FOUND),
        (Response(500, {}, ""), FetchState.FAILED, Reason.HTTP_ERROR),
        (Response(302, {}, ""), FetchState.FAILED, Reason.HTTP_ERROR),
    ],
)
def test_each_failure_ends_in_the_phase_2_state_and_reason_within_max_retries(
    answer: object, state: FetchState, reason: Reason
) -> None:
    built = build_announcements(FakeTransport(answer), max_retries=2)  # type: ignore[arg-type]

    (provider,) = built.update.run([DAIRY]).providers

    assert [(f.state, f.reason) for f in provider.feeds] == [(state, reason)]
    retried = isinstance(answer, TransportTimeout) or (
        isinstance(answer, Response) and answer.status >= 500
    )
    assert len(built.transport.sent) == (3 if retried else 1)
    assert built.sleeper.waits == ([1, 2] if retried else [])


def test_a_failure_after_items_were_stored_keeps_them_and_lists_the_failed_section() -> (
    None
):
    provider = FakeAnnouncementsProvider(feeds=("main", "north"))
    provider.parsed["main"] = ParsedFeed((DAIRY_ITEM,), 0, window(DAIRY_ITEM))
    built = build_announcements(providers={SOURCE: provider})
    built.transport.answers["/north"] = [Response(500, {}, "")] * 4

    (result,) = built.update.run([DAIRY]).providers

    assert [(f.feed, f.state, f.reason) for f in result.feeds] == [
        ("main", FetchState.FETCHED, None),
        ("north", FetchState.FAILED, Reason.HTTP_ERROR),
    ]
    assert result.stored == 1
    assert (1, SOURCE, "a1") in built.store.items


def test_an_announcements_failure_does_not_change_a_news_result() -> None:
    from tests.support.feeds_fakes import build_news

    news_provider = FakeNewsProvider()
    news_provider.parsed = ParsedNews((feed_item("n1", "A headline", entity=None),))
    alone = build_news(providers={"fake_news": news_provider})
    (expected,) = alone.update.run([DAIRY])

    store = FakeFeedStore()
    failing = build_announcements(FakeTransport(Response(500, {}, "")), store=store)
    failing.update.run([DAIRY])
    after = build_news(store=store, providers={"fake_news": news_provider})
    (result,) = after.update.run([DAIRY])

    assert result == expected


# The period and the success per instrument (spec 037, REQ-004, REQ-005)


def fetched_announcements(built: BuiltAnnouncements, number: int, days: int) -> None:
    at = NOW - timedelta(days=days)
    built.store.save_attempt(
        FeedAttempt(f"announcements:{number}", SOURCE, at, FetchState.FETCHED, None, at)
    )


def test_the_provider_is_asked_from_the_earliest_day_any_instrument_needs() -> None:
    built, _ = with_feed()
    fetched_announcements(built, 1, 3)

    (alone,) = built.update.run([DAIRY]).providers

    assert alone.period == UpdatePeriod(NOW.date() - timedelta(days=3), NOW.date())


def test_a_new_instrument_looks_back_the_full_period_with_no_gap() -> None:
    old = feed_item("old", "Notice of Synthetic Bank A/S", NOW - timedelta(days=10))
    built, _ = with_feed(old)
    fetched_announcements(built, 1, 3)

    (result,) = built.update.run([DAIRY, BANK]).providers

    assert result.period == UpdatePeriod(NOW.date() - timedelta(days=14), NOW.date())
    # The feed reaches back 10 days: days missed for the new instrument only
    assert result.not_checked == (
        (
            FeedGap(NOW.date() - timedelta(days=14), NOW.date() - timedelta(days=10)),
            1,
        ),
    )
    assert result.stored == 1


def test_an_old_success_names_the_unchecked_range_of_its_instrument() -> None:
    built, _ = with_feed()
    fetched_announcements(built, 1, 20)

    (result,) = built.update.run([DAIRY, BANK]).providers

    # The feed is empty, so the old instrument's look-back range and the days the feed
    # missed are one range; the new instrument has the feed's days only
    today = NOW.date()
    assert dict(result.not_checked) == {
        FeedGap(today - timedelta(days=20), today): 1,
        FeedGap(today - timedelta(days=14), today): 1,
    }


def test_two_feeds_that_miss_the_same_days_miss_them_once() -> None:
    built, _ = with_feed(feeds=("main", "north"))

    (result,) = built.update.run([DAIRY, BANK]).providers

    whole = FeedGap(NOW.date() - timedelta(days=14), NOW.date())
    assert result.not_checked == ((whole, 2),)


def test_each_instrument_has_a_success_when_every_feed_answered() -> None:
    built, _ = with_feed(DAIRY_ITEM)

    built.update.run([DAIRY, BANK])

    assert built.store.last_success("announcements", SOURCE) == {1: NOW, 2: NOW}


class NorthDown(FakeTransport):
    def send(self, request: ProviderRequest) -> Response:
        if request.path == "/north":
            raise TransportTimeout
        return super().send(request)


def test_one_failed_feed_saves_no_instrument_success() -> None:
    provider = FakeAnnouncementsProvider(feeds=("main", "north"))
    built = build_announcements(NorthDown(), providers={SOURCE: provider})

    built.update.run([DAIRY, BANK])

    assert built.store.last_success("announcements", SOURCE) == {}


def test_a_disabled_provider_has_no_period_and_saves_no_success() -> None:
    built = build_announcements(
        providers={SOURCE: FakeAnnouncementsProvider()}, enabled=()
    )

    (result,) = built.update.run([DAIRY]).providers

    assert result.period is None
    assert built.store.last_success("announcements", SOURCE) == {}


# What today's settings allow (spec 038), without a request


@pytest.mark.parametrize(
    ("instrument", "options", "source", "blocked"),
    [
        (DAIRY, {}, SOURCE, None),
        (BANK, {}, SOURCE, None),  # a notice is matched by name, so no ticker is fine
        (
            STOCKHOLM,
            {},
            None,
            (EvidenceState.NOT_COVERED, FeedReason.NO_ANNOUNCEMENTS_SOURCE),
        ),
        (DAIRY, {"enabled": ()}, SOURCE, (EvidenceState.OFF, FeedReason.DISABLED)),
    ],
)
def test_the_standing_of_an_instrument(
    instrument: FeedInstrument,
    options: dict[str, object],
    source: str | None,
    blocked: tuple[EvidenceState, str] | None,
) -> None:
    built = build_announcements(**options)

    assert built.update.standing(instrument) == Standing(source, blocked)
    assert not built.transport.sent
    assert not built.store.attempts
