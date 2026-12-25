"""The pure rules of announcements and news (spec 025, data-model.md). Test-first."""

from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedGap,
    FeedItem,
    FeedReason,
    FeedWindow,
    Language,
    MatchReason,
    NoticeMatch,
    changed_upstream,
    feed_gap,
    feed_window,
    finnhub_gap,
    full_answer_gap,
    match_notice,
    normalise_name,
    widest_gap,
)
from agentic_investment_research.domain.evidence.filings import (
    EvidenceItem,
    FilingsReason,
    MatchBasis,
)
from agentic_investment_research.domain.market.market_data import Reason

T0 = datetime(2026, 12, 17, 7, 30, tzinfo=UTC)
HASH = "a" * 64


def evidence(**changes: object) -> EvidenceItem:
    values: dict[str, object] = {
        "kind": "announcement",
        "instrument_id": 1,
        "source": "nasdaq_nordic_rss",
        "provider_item_id": "abc123",
        "url": "https://view.example.test/view?id=abc123",
        "title": "Synthetic Dairy A/S: a notice",
        "published_at": T0,
        "published_reason": None,
        "retrieved_at": T0,
        "content_hash": HASH,
        "language": Language.EN,
        "text": "Synthetic Dairy A/S: a notice",
        "text_reason": None,
        "truncated": False,
        "original_size": 29,
        **changes,
    }
    return EvidenceItem(**values)  # type: ignore[arg-type]


# EvidenceItem, generalised (REQ-002, US1-AS2, US5-AS1)


def test_an_announcement_and_a_news_item_have_a_language_and_no_filing_type() -> None:
    assert evidence().language is Language.EN
    assert evidence(kind="news", source="finnhub").filing_type is None


def test_an_announcement_with_a_filing_type_is_refused() -> None:
    with pytest.raises(ValueError, match="filing_type"):
        evidence(filing_type="8-K")


@pytest.mark.parametrize("kind", ["announcement", "news"])
def test_a_feed_item_without_a_language_is_refused(kind: str) -> None:
    with pytest.raises(ValueError, match="language"):
        evidence(kind=kind, language=None)


def test_a_filing_with_a_language_is_refused() -> None:
    with pytest.raises(ValueError, match="language"):
        evidence(kind="filing", filing_type="8-K", language=Language.EN)


def test_a_filing_needs_its_filing_type() -> None:
    with pytest.raises(ValueError, match="filing_type"):
        evidence(kind="filing", language=None)


def test_a_filing_is_built_as_slice_3_builds_it() -> None:
    item = evidence(kind="filing", filing_type="8-K", language=None)

    assert item.language is None
    assert item.filing_type == "8-K"


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="kind"):
        evidence(kind="rumour")


def test_the_time_is_none_exactly_when_it_has_a_reason() -> None:
    with pytest.raises(ValueError, match="published_at"):
        evidence(published_at=None)
    with pytest.raises(ValueError, match="published_at"):
        evidence(published_reason=FeedReason.NO_PUBLICATION_TIME)

    item = evidence(published_at=None, published_reason=FeedReason.NO_PUBLICATION_TIME)

    assert item.published_at is None
    assert item.published_reason is FeedReason.NO_PUBLICATION_TIME


def test_a_feed_item_takes_only_the_publication_reason() -> None:
    with pytest.raises(ValueError, match="published_reason"):
        evidence(published_at=None, published_reason=FilingsReason.NO_ACCEPTANCE_TIME)


def test_a_filing_takes_only_the_acceptance_reason() -> None:
    with pytest.raises(ValueError, match="published_reason"):
        evidence(
            kind="filing",
            filing_type="8-K",
            language=None,
            published_at=None,
            published_reason=FeedReason.NO_PUBLICATION_TIME,
        )


def test_a_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        evidence(published_at=datetime(2026, 12, 17, 7, 30))  # noqa: DTZ001


def test_the_match_basis_gains_the_name_in_title() -> None:
    assert MatchBasis("name_in_title") is MatchBasis.NAME_IN_TITLE
    assert MatchBasis("ticker") is MatchBasis.TICKER


# Coverage (REQ-008)


@pytest.mark.parametrize(
    "reason", [FeedReason.MARKET_NOT_SERVED, FeedReason.PLAN_NOT_COVERED]
)
def test_not_covered_takes_one_of_two_reasons(reason: FeedReason) -> None:
    assert Coverage(CoverageStatus.NOT_COVERED, reason).reason is reason


@pytest.mark.parametrize(
    "reason", [None, FeedReason.DISABLED, FeedReason.NO_TICKER, Reason.NO_API_KEY]
)
def test_not_covered_with_another_reason_is_refused(reason: object) -> None:
    with pytest.raises(ValueError, match="not_covered"):
        Coverage(CoverageStatus.NOT_COVERED, reason)  # type: ignore[arg-type]


def test_covered_has_no_reason() -> None:
    assert Coverage(CoverageStatus.COVERED).reason is None
    with pytest.raises(ValueError, match="covered"):
        Coverage(CoverageStatus.COVERED, FeedReason.MARKET_NOT_SERVED)


def test_disabled_has_the_disabled_reason() -> None:
    assert Coverage(CoverageStatus.DISABLED, FeedReason.DISABLED).reason
    with pytest.raises(ValueError, match="disabled"):
        Coverage(CoverageStatus.DISABLED)
    with pytest.raises(ValueError, match="disabled"):
        Coverage(CoverageStatus.DISABLED, Reason.NO_API_KEY)


@pytest.mark.parametrize(
    "reason",
    [
        Reason.NO_API_KEY,
        Reason.RATE_LIMIT,
        FeedReason.NO_TICKER,
        FeedReason.NO_NEWS_SOURCE,
        FeedReason.NO_ANNOUNCEMENTS_SOURCE,
    ],
)
def test_not_fetched_has_a_reason_that_says_why(reason: object) -> None:
    assert Coverage(CoverageStatus.NOT_FETCHED, reason).reason is reason  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "reason", [None, FeedReason.DISABLED, FeedReason.MARKET_NOT_SERVED]
)
def test_not_fetched_without_a_fitting_reason_is_refused(reason: object) -> None:
    with pytest.raises(ValueError, match="not_fetched"):
        Coverage(CoverageStatus.NOT_FETCHED, reason)  # type: ignore[arg-type]


# FeedItem, NoticeMatch, FeedGap, FeedWindow


def feed_item(**changes: object) -> FeedItem:
    values: dict[str, object] = {
        "provider_item_id": "abc123",
        "title": "A title",
        "url": "https://view.example.test/view?id=abc123",
        "published_at": T0,
        "published_reason": None,
        "text": "A title",
        "truncated": False,
        "original_size": 7,
        "language": Language.EN,
        "content_hash": HASH,
        **changes,
    }
    return FeedItem(**values)  # type: ignore[arg-type]


def test_a_feed_item_keeps_the_entity_in_memory_only() -> None:
    assert feed_item().category_entity is None
    assert feed_item(category_entity="Exchange A/S").category_entity == "Exchange A/S"


def test_a_feed_item_time_and_reason_go_together() -> None:
    with pytest.raises(ValueError, match="published_at"):
        feed_item(published_at=None)
    assert (
        feed_item(
            published_at=None, published_reason=FeedReason.NO_PUBLICATION_TIME
        ).published_at
        is None
    )


def test_a_feed_item_time_needs_a_zone() -> None:
    with pytest.raises(ValueError, match="timezone"):
        feed_item(published_at=datetime(2026, 12, 17, 7, 30))  # noqa: DTZ001


@pytest.mark.parametrize(
    "changes",
    [
        {"text": None},  # a size and a flag without text
        {"truncated": None},  # a text without its flag
        {"original_size": None},
    ],
)
def test_a_feed_item_text_has_its_flag_and_size_and_no_text_has_neither(
    changes: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="text"):
        feed_item(**changes)

    bare = feed_item(text=None, truncated=None, original_size=None)
    assert (bare.text, bare.truncated, bare.original_size) == (None, None, None)


def test_a_feed_item_hash_is_sha256_hex() -> None:
    with pytest.raises(ValueError, match="content_hash"):
        feed_item(content_hash="xyz")


def test_a_match_is_an_instrument_with_a_basis_or_a_reason() -> None:
    found = NoticeMatch(instrument_id=3, basis=MatchBasis.NAME_IN_TITLE)
    assert found.reason is None
    none = NoticeMatch(reason=MatchReason.AMBIGUOUS_INSTRUMENT)
    assert none.instrument_id is None
    with pytest.raises(ValueError, match="match"):
        NoticeMatch()
    with pytest.raises(ValueError, match="match"):
        NoticeMatch(instrument_id=3, reason=MatchReason.NO_INSTRUMENT)
    with pytest.raises(ValueError, match="match"):
        NoticeMatch(instrument_id=3, basis=MatchBasis.TICKER)


def test_a_gap_and_a_window_are_ordered() -> None:
    assert FeedGap(date(2026, 12, 1), date(2026, 12, 1)).last == date(2026, 12, 1)
    with pytest.raises(ValueError, match="gap"):
        FeedGap(date(2026, 12, 2), date(2026, 12, 1))
    assert FeedWindow(oldest=None, newest=None).oldest is None
    with pytest.raises(ValueError, match="window"):
        FeedWindow(oldest=T0, newest=None)
    with pytest.raises(ValueError, match="window"):
        FeedWindow(oldest=T0, newest=datetime(2026, 12, 1, tzinfo=UTC))


# changed_upstream (edge case: an id reused for changed content)


def test_changed_upstream_is_a_different_hash() -> None:
    assert changed_upstream("a" * 64, "b" * 64)
    assert not changed_upstream("a" * 64, "a" * 64)


# normalise_name and match_notice (US2-AS1, US2-AS3 to US2-AS5, REQ-004, SC-001)

NAMES = [
    (1, "Synthetic Dairy A/S"),
    (2, "Novo-Nordisk Synthetic A/S"),
    (3, "Synthetic \u00c6r\u00f8 \u00c5ben A/S"),
]


@pytest.mark.parametrize(
    ("written", "normalised"),
    [
        ("Synthetic Dairy A/S", "synthetic dairy a s"),
        ("synthetic  dairy\ta s", "synthetic dairy a s"),
        ("  SYNTHETIC-DAIRY (A/S)  ", "synthetic dairy a s"),
        ("Novo-Nordisk", "novo nordisk"),
        ("\u00c6r\u00f8 \u00c5ben", "\u00e6r\u00f8 \u00e5ben"),
        ("Stra\u00dfe", "strasse"),  # casefold, not lower
        ("\uff21\uff22\uff23 123", "abc 123"),  # NFKC: full-width letters
        ("e\u0301cole", "\u00e9cole"),  # NFKC: a letter and its accent compose
        ("A_B", "a b"),
        ("", ""),
        ("  /-/ ", ""),
    ],
)
def test_normalise_name_folds_case_spacing_and_punctuation_only(
    written: str, normalised: str
) -> None:
    assert normalise_name(written) == normalised


def test_normalise_name_does_not_fold_legal_forms_or_translate() -> None:
    assert normalise_name("Synthetic Dairy A/S") != normalise_name("Synthetic Dairy")
    assert normalise_name("Synthetic Dairy ApS") != normalise_name(
        "Synthetic Dairy A/S"
    )
    assert normalise_name("Danske") != normalise_name("Danish")


def one(title: str, name: str, instrument_id: int = 1) -> NoticeMatch:
    return match_notice(title, [(instrument_id, name)])


@pytest.mark.parametrize(
    "title",
    [
        "Lift of Suspension in Synthetic Dairy A/S at XCSE",
        "Lift of Suspension in synthetic dairy a/s",
        "SYNTHETIC DAIRY A/S: Lift of suspension",
        "Lift of Suspension in Synthetic-Dairy A S",
        "Lift of Suspension in Synthetic Dairy A.S.",
        "Synthetic Dairy A/S",
        "Notice - Synthetic Dairy A/S - Notice",
    ],
)
def test_a_name_that_is_a_whole_run_of_words_in_the_title_matches(title: str) -> None:
    found = one(title, "Synthetic Dairy A/S", 7)

    assert found == NoticeMatch(instrument_id=7, basis=MatchBasis.NAME_IN_TITLE)


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Name change of Novo Nordisk Synthetic A/S", "Novo-Nordisk Synthetic A/S"),
        ("Name change of Novo-Nordisk Synthetic A/S", "Novo Nordisk Synthetic A/S"),
        (
            "Suspension of Synthetic \u00c6r\u00f8 \u00c5ben A/S",
            "SYNTHETIC \u00e6r\u00f8 \u00e5ben a/s",
        ),
        (
            "Suspension of SYNTHETIC \u00c6R\u00d8 \u00c5BEN A/S",
            "Synthetic \u00c6r\u00f8 \u00c5ben A/S",
        ),
    ],
)
def test_punctuation_case_and_danish_letters_are_the_only_differences_allowed(
    title: str, name: str
) -> None:
    assert one(title, name).instrument_id == 1


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Lift of Suspension in Synthetic Dairi A/S", "Synthetic Dairy A/S"),  # a typo
        (
            "Lift of Suspension in Synthetic Dairy",
            "Synthetic Dairy A/S",
        ),  # a word missing
        ("Lift of Suspension in Synthetic Dairy ApS", "Synthetic Dairy A/S"),  # suffix
        ("Lift of Suspension in Dairyland A/S", "Dairy"),  # a prefix of a word
        ("Lift of Suspension in Synthetic Dairyland A/S", "Synthetic Dairy"),
        ("Lift of Suspension in Antisynthetic Dairy A/S", "Synthetic Dairy"),
        (
            "Lift of Suspension in Synthetic Mejeri A/S",
            "Synthetic Dairy A/S",
        ),  # translated
        ("Synthetic Daily A/S", "Synthetic Dairy A/S"),
        ("Dairy Synthetic A/S", "Synthetic Dairy A/S"),  # other word order
        ("Synthetic  Co Dairy A/S", "Synthetic Dairy A/S"),  # a word in between
        ("Lift of Suspension at XCSE", "Synthetic Dairy A/S"),
        ("", "Synthetic Dairy A/S"),
    ],
)
def test_a_near_miss_partial_or_translated_name_does_not_match(
    title: str, name: str
) -> None:
    assert one(title, name) == NoticeMatch(reason=MatchReason.NO_INSTRUMENT)


@pytest.mark.parametrize("name", [None, "", "   ", "/-/", "()"])
def test_an_instrument_with_no_usable_name_never_matches(name: str | None) -> None:
    for title in ("", "   ", "/-/ ()", "Synthetic Dairy A/S", "anything"):
        assert one(title, name or "") == NoticeMatch(reason=MatchReason.NO_INSTRUMENT)
        assert match_notice(title, [(1, name)]).reason is MatchReason.NO_INSTRUMENT


def test_no_instruments_is_no_instrument() -> None:
    assert match_notice("Synthetic Dairy A/S", []) == NoticeMatch(
        reason=MatchReason.NO_INSTRUMENT
    )


def test_the_one_matching_instrument_of_several_is_chosen() -> None:
    found = match_notice("Lift of Suspension in Synthetic Dairy A/S", NAMES)

    assert found == NoticeMatch(instrument_id=1, basis=MatchBasis.NAME_IN_TITLE)


def test_two_share_classes_with_one_name_are_ambiguous() -> None:
    both = [(1, "Synthetic Dairy A/S"), (2, "Synthetic Dairy A/S"), (3, "Other A/S")]

    found = match_notice("Lift of Suspension in Synthetic Dairy A/S", both)

    assert found == NoticeMatch(reason=MatchReason.AMBIGUOUS_INSTRUMENT)
    assert found.instrument_id is None


def test_two_names_that_differ_only_by_punctuation_are_the_same_name() -> None:
    both = [(1, "Synthetic Dairy A/S"), (2, "synthetic-dairy a s")]

    found = match_notice("Notice for Synthetic Dairy A/S", both)

    assert found.reason is MatchReason.AMBIGUOUS_INSTRUMENT


def test_one_name_inside_the_name_of_another_is_ambiguous_and_nothing_is_chosen() -> (
    None
):
    nested = [(1, "Synthetic Dairy"), (2, "Synthetic Dairy Holdings A/S")]

    found = match_notice("Lift of Suspension in Synthetic Dairy Holdings A/S", nested)

    assert found == NoticeMatch(reason=MatchReason.AMBIGUOUS_INSTRUMENT)
    # Only the shorter name is in this title, so only it matches
    assert match_notice("Lift of Suspension in Synthetic Dairy A/S", nested) == (
        NoticeMatch(instrument_id=1, basis=MatchBasis.NAME_IN_TITLE)
    )


def test_a_title_with_two_different_companies_is_ambiguous() -> None:
    found = match_notice(
        "Merger of Synthetic Dairy A/S and Other Corp A/S",
        [
            (1, "Synthetic Dairy A/S"),
            (2, "Other Corp A/S"),
        ],
    )

    assert found.reason is MatchReason.AMBIGUOUS_INSTRUMENT


def test_the_same_instrument_listed_twice_is_still_one_instrument() -> None:
    found = match_notice("Synthetic Dairy A/S", [(1, "Synthetic Dairy A/S")] * 2)

    assert found == NoticeMatch(instrument_id=1, basis=MatchBasis.NAME_IN_TITLE)


def test_a_very_long_title_is_matched_without_a_cut() -> None:
    title = "word " * 200_000 + "Synthetic Dairy A/S" + " word" * 200_000

    assert one(title, "Synthetic Dairy A/S").instrument_id == 1
    assert one(title, "Synthetic Dairy ApS").reason is MatchReason.NO_INSTRUMENT


def test_a_name_longer_than_the_title_does_not_match() -> None:
    assert one("Dairy", "Synthetic Dairy A/S").reason is MatchReason.NO_INSTRUMENT


WORDS = st.sampled_from(
    [
        "synthetic",
        "dairy",
        "a",
        "s",
        "novo",
        "nordisk",
        "\u00e6r\u00f8",
        "x1",
        "dairyland",
    ]
)
SEPARATORS = st.sampled_from([" ", "  ", "-", "/", " / ", ".", "_"])


def written(words: list[str], separators: list[str]) -> str:
    return "".join(
        word + separators[i % len(separators)] for i, word in enumerate(words)
    )


def has_run(title: list[str], name: list[str]) -> bool:
    return any(
        title[start : start + len(name)] == name
        for start in range(len(title) - len(name) + 1)
    )


@given(
    st.lists(WORDS, max_size=8),
    st.lists(WORDS, min_size=1, max_size=3),
    st.lists(SEPARATORS, min_size=1, max_size=3),
    st.lists(SEPARATORS, min_size=1, max_size=3),
)
def test_a_title_never_matches_a_name_that_is_not_a_whole_word_run_of_it(
    title_words: list[str],
    name_words: list[str],
    title_separators: list[str],
    name_separators: list[str],
) -> None:
    title = written(title_words, title_separators)
    name = written(name_words, name_separators)

    found = match_notice(title, [(1, name)])

    assert (found.instrument_id == 1) == has_run(title_words, name_words)
    if found.instrument_id is None:
        assert found.reason is MatchReason.NO_INSTRUMENT


@given(st.text(max_size=40), st.text(max_size=40))
def test_the_match_is_total_and_a_match_always_has_the_name_as_a_run(
    title: str, name: str
) -> None:
    found = match_notice(title, [(1, name)])

    if found.instrument_id is not None:
        assert has_run(normalise_name(title).split(), normalise_name(name).split())
        assert normalise_name(name) != ""


# Windows and gaps (research R9, REQ-016)


def window(oldest: datetime | None, newest: datetime | None = None) -> FeedWindow:
    return FeedWindow(oldest, newest or oldest)


FIRST, LAST = date(2026, 12, 4), date(2026, 12, 18)


def timed(published: datetime | None) -> FeedItem:
    return feed_item(
        published_at=published,
        published_reason=None if published else FeedReason.NO_PUBLICATION_TIME,
    )


def test_the_window_is_the_oldest_to_the_newest_time_of_all_the_items() -> None:
    items = [
        timed(datetime(2026, 12, 10, 9, tzinfo=UTC)),
        timed(datetime(2026, 12, 17, 7, tzinfo=UTC)),
        timed(None),
        timed(datetime(2026, 12, 12, 23, tzinfo=UTC)),
    ]

    assert feed_window(items) == FeedWindow(
        datetime(2026, 12, 10, 9, tzinfo=UTC), datetime(2026, 12, 17, 7, tzinfo=UTC)
    )


def test_no_items_or_items_with_no_time_give_no_window() -> None:
    assert feed_window([]) == FeedWindow(None, None)
    assert feed_window([timed(None)]) == FeedWindow(None, None)


def test_a_window_that_starts_after_the_period_start_gives_a_gap_through_its_oldest_day() -> (
    None
):
    gap = feed_gap(FIRST, LAST, window(datetime(2026, 12, 10, 9, tzinfo=UTC)))

    assert gap == FeedGap(date(2026, 12, 4), date(2026, 12, 10))


def test_a_window_that_starts_before_the_period_gives_no_gap() -> None:
    assert feed_gap(FIRST, LAST, window(datetime(2026, 12, 1, 9, tzinfo=UTC))) is None
    assert (
        feed_gap(FIRST, LAST, window(datetime(2026, 12, 3, 23, 59, tzinfo=UTC))) is None
    )


def test_an_empty_feed_gives_the_whole_period() -> None:
    assert feed_gap(FIRST, LAST, FeedWindow(None, None)) == FeedGap(FIRST, LAST)


def test_the_oldest_day_is_partly_covered_so_a_window_starting_on_the_first_day_gives_one_day() -> (
    None
):
    gap = feed_gap(FIRST, LAST, window(datetime(2026, 12, 4, 0, 0, tzinfo=UTC)))

    assert gap == FeedGap(FIRST, FIRST)


def test_the_oldest_day_is_the_utc_day() -> None:
    from datetime import timezone

    late = datetime(
        2026, 12, 5, 0, 30, tzinfo=timezone(timedelta(hours=2))
    )  # 4 Dec 22:30 UTC

    assert feed_gap(FIRST, LAST, window(late)) == FeedGap(FIRST, FIRST)


def test_a_window_that_starts_after_the_period_end_gives_the_whole_period() -> None:
    gap = feed_gap(FIRST, LAST, window(datetime(2026, 12, 25, 9, tzinfo=UTC)))

    assert gap == FeedGap(FIRST, LAST)


def test_a_one_day_period_boundaries() -> None:
    day = date(2026, 12, 10)

    assert feed_gap(day, day, window(datetime(2026, 12, 10, 9, tzinfo=UTC))) == FeedGap(
        day, day
    )
    assert feed_gap(day, day, window(datetime(2026, 12, 9, 9, tzinfo=UTC))) is None


@given(
    first=st.dates(min_value=date(2020, 1, 1), max_value=date(2030, 1, 1)),
    length=st.integers(0, 400),
    offset=st.integers(-500, 900),
)
def test_a_gap_is_inside_the_period_and_reaches_the_oldest_day_or_the_end(
    first: date, length: int, offset: int
) -> None:
    last = first + timedelta(days=length)
    oldest_day = first + timedelta(days=offset)
    oldest = datetime(oldest_day.year, oldest_day.month, oldest_day.day, 12, tzinfo=UTC)

    gap = feed_gap(first, last, window(oldest))

    if oldest_day < first:
        assert gap is None
    else:
        assert gap is not None
        assert gap.first == first
        assert gap.last == min(oldest_day, last)


TODAY = date(2026, 12, 18)


def test_a_finnhub_period_starting_inside_the_depth_has_no_gap() -> None:
    assert finnhub_gap(date(2026, 1, 1), TODAY, TODAY, 365) is None  # 351 days back
    assert finnhub_gap(TODAY - timedelta(days=365), TODAY, TODAY, 365) is None


def test_a_finnhub_period_starting_before_the_depth_has_the_older_part_as_the_gap() -> (
    None
):
    first = TODAY - timedelta(days=400)

    gap = finnhub_gap(first, TODAY, TODAY, 365)

    assert gap == FeedGap(first, TODAY - timedelta(days=366))


def test_a_finnhub_period_wholly_older_than_the_depth_is_all_gap() -> None:
    first, last = TODAY - timedelta(days=500), TODAY - timedelta(days=450)

    assert finnhub_gap(first, last, TODAY, 365) == FeedGap(first, last)


def test_an_answer_that_is_not_full_has_no_gap() -> None:
    assert full_answer_gap(date(2026, 11, 19), TODAY, date(2026, 12, 2), False) is None


def test_a_full_answer_leaves_the_days_before_its_oldest_item_as_the_gap() -> None:
    first = date(2026, 11, 19)

    gap = full_answer_gap(first, TODAY, date(2026, 12, 2), True)

    assert gap == FeedGap(first, date(2026, 12, 1))


def test_a_full_answer_that_reaches_the_start_of_the_period_has_no_gap() -> None:
    first = date(2026, 11, 19)

    assert full_answer_gap(first, TODAY, first, True) is None


def test_a_full_answer_with_no_dated_item_is_all_gap() -> None:
    first = date(2026, 11, 19)

    assert full_answer_gap(first, TODAY, None, True) == FeedGap(first, TODAY)


def test_the_wider_of_two_gaps_is_kept() -> None:
    first = date(2026, 1, 1)
    short, long = FeedGap(first, date(2026, 1, 5)), FeedGap(first, date(2026, 2, 5))

    assert widest_gap(short, long) == long
    assert widest_gap(long, short) == long
    assert widest_gap(None, short) == short
    assert widest_gap(short, None) == short
    assert widest_gap(None, None) is None
