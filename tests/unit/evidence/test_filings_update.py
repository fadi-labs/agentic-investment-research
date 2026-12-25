"""The filings update on the real adapter, recordings and the fakes (spec 024).

No test reaches the network. Every instrument, ticker and company is made up.
"""

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from agentic_investment_research.application.evidence.filings import (
    DirectoryEntry,
    DirectoryResult,
    FactsResult,
    FilingListResult,
    FilingsFetchResult,
    FilingsInstrument,
    MatchResult,
    ParsedFundamental,
    Section,
    SectionAttempt,
)
from agentic_investment_research.application.progress import Step
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.evidence.evidence_status import (
    EvidenceState,
    Standing,
)
from agentic_investment_research.domain.evidence.feeds import FeedGap
from agentic_investment_research.domain.evidence.filings import (
    CompanyMatch,
    Concept,
    EvidenceItem,
    FilingsReason,
    Fundamental,
    MatchBasis,
    PeriodType,
    Unavailable,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from tests.support.filings_fakes import (
    NOW,
    Built,
    FakeFilingsProvider,
    FakeFilingsStore,
    Flaky,
    MatchOnly,
    build,
)
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import FakeBudget, FakeTransport, ok, status

SOURCE = "sec_edgar"
US = FilingsInstrument(id=1, isin="US0000000010", market="XNAS", ticker="NWND")


def instrument(
    number: int = 1,
    *,
    ticker: str | None = "NWND",
    isin: str = "US0000000010",
    market: str = "XNAS",
) -> FilingsInstrument:
    return FilingsInstrument(id=number, isin=isin, market=market, ticker=ticker)


def replay(scenario: str) -> ReplayProviderTransport:
    return ReplayProviderTransport(PROVIDERS / SOURCE / scenario)


def matching() -> MatchOnly:
    """The company list, and no filing and no figure for any company."""
    return MatchOnly(replay("company-list"))


def section(
    results: tuple[FilingsFetchResult, ...], number: int, which: Section
) -> FilingsFetchResult:
    (found,) = [r for r in results if r.instrument_id == number and r.section is which]
    return found


def match_of(
    results: tuple[FilingsFetchResult, ...], number: int = 1
) -> FilingsFetchResult:
    return section(results, number, Section.MATCH)


def found_match(
    number: int = 1, at: object = NOW, ticker: str | None = "NWND"
) -> CompanyMatch:
    return CompanyMatch(
        instrument_id=number,
        source=SOURCE,
        company_id="0001234567",
        company_name="Northwind Synthetic Corp",
        basis=MatchBasis.TICKER,
        matched_at=at,  # type: ignore[arg-type]
        ticker=ticker,
    )


# Period (edge cases)


def test_a_period_in_the_future_is_refused_before_any_request() -> None:
    built = build()

    with pytest.raises(ValueError, match="future"):
        built.update.run([US], date(2026, 12, 1), date(2026, 12, 12))

    assert built.transport.received == ()


def test_an_end_before_the_start_is_refused_before_any_request() -> None:
    built = build()

    with pytest.raises(ValueError, match="before"):
        built.update.run([US], date(2026, 12, 5), date(2026, 12, 4))

    assert built.transport.received == ()
    assert built.store.attempts == []


# Match (US1, T008)


def test_a_us_instrument_is_matched_by_its_ticker_and_the_match_is_stored() -> None:
    built = build(matching())

    results = built.update.run([US])

    found = match_of(results)
    assert found.state is FetchState.FETCHED
    assert found.reason is None
    stored = built.store.match(1, SOURCE)
    assert stored is not None
    assert (stored.company_id, stored.basis, stored.matched_at) == (
        "0001234567",
        MatchBasis.TICKER,
        NOW,
    )
    assert built.store.directory(SOURCE) is not None
    assert built.transport.directory_requests == 1


@pytest.mark.parametrize(
    ("ticker", "reason"),
    [
        ("NOPE", FilingsReason.COMPANY_NOT_FOUND),
        ("DUAL", FilingsReason.AMBIGUOUS_COMPANY),
        (None, FilingsReason.NO_TICKER),
    ],
)
def test_no_match_gives_the_fixed_reason_and_nothing_else_is_fetched(
    ticker: str | None, reason: FilingsReason
) -> None:
    built = build()

    results = built.update.run([instrument(ticker=ticker)])

    assert {r.section for r in results} == set(Section)
    for each in results:
        assert each.state is FetchState.NOT_FETCHED
        assert each.reason is reason
    assert built.store.match(1, SOURCE) is None
    # Only the company list was asked for: no filings, document or facts
    assert [r.path for r in built.transport.received] == ["/files/company_tickers.json"]


@pytest.mark.parametrize(
    "case",
    [
        instrument(market="XCSE", isin="DK0000000019"),  # a Copenhagen listing
        instrument(isin="DK0000000019"),  # a US market, an ISIN of another country
        instrument(market="XETR", isin="DE0000000010"),
        instrument(market="XNAS", isin="CA0000000019"),
    ],
)
def test_an_instrument_with_no_filings_source_sends_nothing(
    case: FilingsInstrument,
) -> None:
    built = build()

    results = built.update.run([case])

    assert {r.section for r in results} == set(Section)
    for each in results:
        assert each.state is FetchState.NOT_FETCHED
        assert each.reason is FilingsReason.NO_FILINGS_SOURCE
    assert built.transport.received == ()
    assert built.store.attempts == []
    assert built.store.matches == {}


def test_a_market_with_no_provider_in_the_settings_has_no_source() -> None:
    built = build(providers={})

    results = built.update.run([US])

    assert all(r.reason is FilingsReason.NO_FILINGS_SOURCE for r in results)
    assert built.transport.received == ()


def test_a_stored_match_inside_the_ttl_is_used_and_nothing_is_requested() -> None:
    store = FakeFilingsStore()
    store.save_match(found_match(at=NOW - timedelta(days=6, hours=23)))
    built = build(matching(), store=store)

    results = built.update.run([US])

    found = match_of(results)
    assert found.state is FetchState.UNCHANGED
    assert built.transport.directory_requests == 0
    assert built.store.directory(SOURCE) is None


def test_a_stored_match_of_another_ticker_is_replaced_even_inside_the_ttl() -> None:
    store = FakeFilingsStore()
    store.save_match(found_match(at=NOW - timedelta(days=1), ticker="OLDT"))
    store.replace_directory(
        SOURCE,
        [DirectoryEntry("NWND", "0009999999", "Renamed Synthetic Corp")],
        NOW - timedelta(days=1),
    )
    built = build(matching(), store=store)

    results = built.update.run([US])

    assert match_of(results).state is FetchState.FETCHED
    stored = built.store.match(1, SOURCE)
    assert stored is not None
    assert (stored.company_id, stored.ticker, stored.matched_at) == (
        "0009999999",
        "NWND",
        NOW,
    )


def test_a_stored_match_with_no_recorded_ticker_is_made_again() -> None:
    store = FakeFilingsStore()
    store.save_match(found_match(at=NOW - timedelta(days=1), ticker=None))
    built = build(matching(), store=store)

    built.update.run([US])

    stored = built.store.match(1, SOURCE)
    assert stored is not None and stored.ticker == "NWND"


def test_a_stored_match_with_no_ticker_is_not_reused_for_an_instrument_with_no_ticker() -> (
    None
):
    store = FakeFilingsStore()
    store.save_match(found_match(at=NOW - timedelta(days=1), ticker=None))
    built = build(matching(), store=store)

    results = built.update.run([instrument(ticker=None)])

    for each in results:
        assert each.state is FetchState.NOT_FETCHED
        assert each.reason is FilingsReason.NO_TICKER
    assert not [
        r for r in built.transport.received if r.path.startswith("/submissions")
    ]


def test_a_found_match_keeps_the_ticker_it_was_made_with() -> None:
    built = build(matching())

    built.update.run([US])

    stored = built.store.match(1, SOURCE)
    assert stored is not None and stored.ticker == "NWND"


def test_a_stored_match_outside_the_ttl_is_made_again_from_the_stored_list() -> None:
    store = FakeFilingsStore()
    store.save_match(found_match(at=NOW - timedelta(days=7)))
    store.replace_directory(
        SOURCE,
        [DirectoryEntry("NWND", "0009999999", "Renamed Synthetic Corp")],
        NOW - timedelta(days=1),
    )
    built = build(matching(), store=store)

    results = built.update.run([US])

    assert match_of(results).state is FetchState.FETCHED
    assert built.transport.directory_requests == 0  # the stored list is inside its TTL
    stored = built.store.match(1, SOURCE)
    assert stored is not None
    assert stored.company_id == "0009999999"  # replaced, not kept
    assert stored.matched_at == NOW


def test_a_stored_list_outside_the_ttl_is_requested_again_and_replaced() -> None:
    store = FakeFilingsStore()
    store.replace_directory(
        SOURCE,
        [DirectoryEntry("OLD", "0000000001", "Old Corp")],
        NOW - timedelta(days=7),
    )
    built = build(matching(), store=store)

    built.update.run([US])

    assert built.transport.directory_requests == 1
    directory = store.directory(SOURCE)
    assert directory is not None
    assert directory.fetched_at == NOW
    assert "NWND" in {e.ticker for e in directory.entries}
    assert store.directory_replacements == 2


def test_the_list_is_requested_once_for_several_instruments() -> None:
    built = build(matching())

    results = built.update.run(
        [instrument(1), instrument(2, ticker="ALFA-B"), instrument(3, ticker="NOPE")]
    )

    assert built.transport.directory_requests == 1
    assert match_of(results, 1).state is FetchState.FETCHED
    assert match_of(results, 2).state is FetchState.FETCHED
    assert match_of(results, 3).reason is FilingsReason.COMPANY_NOT_FOUND


def test_a_failed_list_refresh_keeps_the_old_list_and_still_matches() -> None:
    store = FakeFilingsStore()
    old = [DirectoryEntry("NWND", "0001234567", "Northwind Synthetic Corp")]
    store.replace_directory(SOURCE, old, NOW - timedelta(days=30))
    built = build(replay("rate-limited"), store=store)

    results = built.update.run([US])

    assert match_of(results).state is FetchState.FETCHED
    directory = store.directory(SOURCE)
    assert directory is not None
    assert directory.entries == tuple(old)
    assert directory.fetched_at == NOW - timedelta(days=30)
    assert store.latest_attempt(None, "match").state is FetchState.NOT_FETCHED  # type: ignore[union-attr]


def test_a_failed_list_with_no_old_list_fails_the_match_with_the_reason() -> None:
    built = build(replay("company-list-malformed"))

    results = built.update.run([US])

    found = match_of(results)
    assert (found.state, found.reason) == (FetchState.FAILED, Reason.INVALID_RESPONSE)
    assert built.store.directory(SOURCE) is None
    assert section(results, 1, Section.FILINGS).state is FetchState.NOT_FETCHED
    assert section(results, 1, Section.FUNDAMENTALS).state is FetchState.NOT_FETCHED


def test_a_rate_limit_on_the_list_is_not_fetched_and_the_next_instrument_sends_nothing() -> (
    None
):
    built = build(replay("rate-limited"))

    results = built.update.run([instrument(1), instrument(2, ticker="ALFA-B")])

    for number in (1, 2):
        found = match_of(results, number)
        assert (found.state, found.reason) == (
            FetchState.NOT_FETCHED,
            Reason.RATE_LIMIT,
        )
    assert len(built.transport.received) == 1
    assert built.sleeper.waits == []


def test_the_attempts_hold_the_state_and_reason_and_no_text() -> None:
    built = build(matching())

    built.update.run([US, instrument(2, ticker="NOPE")])

    first = built.store.latest_attempt(1, "match")
    second = built.store.latest_attempt(2, "match")
    listing = built.store.latest_attempt(None, "match")
    assert first is not None and second is not None and listing is not None
    assert (first.state, first.reason, first.retrieved_at) == (
        FetchState.FETCHED,
        None,
        NOW,
    )
    assert (second.state, second.reason) == (
        FetchState.NOT_FETCHED,
        FilingsReason.COMPANY_NOT_FOUND,
    )
    assert (listing.state, listing.source) == (FetchState.FETCHED, SOURCE)


def test_every_request_goes_through_the_budget() -> None:
    built: Built = build(matching())

    built.update.run([US])

    # The list of companies, the filings of the company and its facts
    assert built.budget.taken == [SOURCE, SOURCE, SOURCE]


# The filings of a period (US2, US3, T010, T012)

FIRST = date(2026, 1, 1)
LAST = date(2026, 6, 30)
ACCESSIONS = {
    "000010": "10-K",
    "000020": "10-Q",
    "000030": "8-K",
    "000050": "10-K/A",
    "000060": "8-K",
    "000070": "8-K",
}
PREFIX = "0001234567-26-"
DOCUMENT_PATH = "/Archives/edgar/data/1234567/{folder}/{name}"


def run_filings(
    built: Built, *, first: date = FIRST, last: date = LAST
) -> FilingsFetchResult:
    return section(built.update.run([US], first, last), 1, Section.FILINGS)


def stored(built: Built) -> dict[str, EvidenceItem]:
    return {key[2][-6:]: item for key, item in built.store.items.items()}


def test_the_filings_of_the_configured_types_are_stored_with_the_fields_of_the_spec() -> (
    None
):
    built = build(replay("run-ok"))

    result = run_filings(built)

    assert result.state is FetchState.FETCHED
    assert (result.stored, result.unchanged) == (6, 0)
    items = stored(built)
    assert set(items) == set(ACCESSIONS)
    ten_k = items["000010"]
    assert ten_k.kind == "filing"
    assert (ten_k.instrument_id, ten_k.source) == (1, SOURCE)
    assert ten_k.provider_item_id == "0001234567-26-000010"
    assert ten_k.filing_type == "10-K"
    assert ten_k.title == "10-K Northwind Synthetic Corp"
    assert ten_k.url == (
        "https://www.sec.gov/Archives/edgar/data/1234567/"
        "000123456726000010/nwnd-20251231.htm"
    )
    assert ten_k.published_at == datetime(2026, 2, 20, 21, 30, 12, tzinfo=UTC)
    assert ten_k.retrieved_at == NOW
    assert ten_k.text == "Synthetic filing 0001234567-26-000010 text."
    assert ten_k.truncated is False
    assert ten_k.original_size == len(ten_k.text)
    assert len(ten_k.content_hash) == 64


def test_the_form_4_and_the_filing_outside_the_period_are_not_stored() -> None:
    built = build(replay("run-ok"))

    run_filings(built)

    assert "000040" not in stored(built)
    assert "000080" not in stored(built)
    assert "000090" not in stored(built)


def test_an_amendment_is_stored_beside_the_original() -> None:
    built = build(replay("run-ok"))

    run_filings(built)

    items = stored(built)
    assert items["000010"].filing_type == "10-K"
    assert items["000050"].filing_type == "10-K/A"
    assert items["000010"].published_at != items["000050"].published_at
    assert items["000010"].text != items["000050"].text


def test_the_second_run_stores_nothing_and_counts_every_filing_as_unchanged() -> None:
    store = FakeFilingsStore()
    run_filings(build(replay("run-ok"), store=store))
    before = dict(store.items)
    second = build(replay("run-ok"), store=store)

    result = run_filings(second)

    assert (result.state, result.stored, result.unchanged) == (
        FetchState.UNCHANGED,
        0,
        6,
    )
    assert store.items == before
    # The list of filings only: no document was asked for again
    assert [r.path for r in second.transport.received] == [
        "/submissions/CIK0001234567.json",
        "/api/xbrl/companyfacts/CIK0001234567.json",
    ]


def test_a_company_with_no_filing_is_unchanged_with_none_in_period_and_the_fetch_time() -> (
    None
):
    built = build(replay("run-empty"))

    result = run_filings(built)

    assert result.state is FetchState.UNCHANGED
    assert result.none_in_period is True
    assert (result.stored, result.unchanged) == (0, 0)
    assert result.retrieved_at == NOW
    assert built.store.items == {}


def test_a_period_with_filings_is_not_none_in_period() -> None:
    result = run_filings(build(replay("run-ok")))

    assert result.none_in_period is False


def test_the_default_period_is_the_look_back_up_to_today() -> None:
    built = build(replay("run-ok"), lookback_days=10)

    built.update.run([US])

    # 8-K of the 30th of May is far outside ten days of the 11th of December
    assert built.store.items == {}


def test_a_retrieval_time_before_the_publication_time_flags_the_result_and_not_the_record() -> (
    None
):
    clock = FrozenClock(datetime(2026, 3, 2, 0, 0, tzinfo=UTC))
    built = build(replay("run-ok"), clock=clock)

    result = run_filings(built, first=FIRST, last=date(2026, 3, 2))

    assert result.clock_anomaly is True
    items = stored(built)
    assert set(items) == {"000010", "000030"}
    # Stored as read: the retrieval is before the publication, and no field says so
    assert items["000030"].retrieved_at < items["000030"].published_at  # type: ignore[operator]
    assert not hasattr(items["000030"], "clock_anomaly")
    assert result.state is FetchState.FETCHED


def test_no_anomaly_when_the_retrieval_is_after_the_publication() -> None:
    assert run_filings(build(replay("run-ok"))).clock_anomaly is False


def test_an_unreadable_document_is_stored_without_text_and_with_the_reason() -> None:
    built = build(replay("run-ok"))

    result = run_filings(built)

    item = stored(built)["000030"]  # the recorded document is a PDF
    assert item.text is None
    assert item.text_reason is FilingsReason.TEXT_UNAVAILABLE
    assert (item.truncated, item.original_size) == (None, None)
    assert len(item.content_hash) == 64
    assert result.state is FetchState.FETCHED


def test_a_text_limit_of_ten_stores_at_most_ten_characters() -> None:
    built = build(replay("run-ok"), text_limit_chars=10)

    run_filings(built)

    for number, item in stored(built).items():
        if number == "000030":
            continue
        assert item.text is not None
        assert len(item.text) <= 10
        assert item.truncated is True
        assert item.original_size == len("Synthetic filing 0001234567-26-000010 text.")


def test_the_hash_does_not_depend_on_the_limit() -> None:
    small = build(replay("run-ok"), text_limit_chars=10)
    large = build(replay("run-ok"))

    run_filings(small)
    run_filings(large)

    assert {k: v.content_hash for k, v in stored(small).items()} == {
        k: v.content_hash for k, v in stored(large).items()
    }


def test_a_failed_document_leaves_that_filing_unstored_and_the_others_stored() -> None:
    path = DOCUMENT_PATH.format(folder="000123456726000020", name="nwnd-20260331.htm")
    transport = Flaky(replay("run-ok"), {path: [status(500)] * 4})
    built = build(transport)

    result = run_filings(built)

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)
    assert set(stored(built)) == set(ACCESSIONS) - {"000020"}
    assert result.stored == 5
    # The retries are the Phase 2 ones: one request and three more
    assert [r.path for r in transport.received].count(path) == 4


def test_a_rerun_stores_the_filing_that_failed() -> None:
    path = DOCUMENT_PATH.format(folder="000123456726000020", name="nwnd-20260331.htm")
    store = FakeFilingsStore()
    run_filings(build(Flaky(replay("run-ok"), {path: [status(500)] * 4}), store=store))

    again = build(replay("run-ok"), store=store)
    result = run_filings(again)

    assert (result.state, result.stored, result.unchanged) == (FetchState.FETCHED, 1, 5)
    assert set(stored(again)) == set(ACCESSIONS)
    assert [r.path for r in again.transport.received].count(path) == 1


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (status(404), Reason.NOT_FOUND),
        (status(403), Reason.UNAUTHORISED),
        (status(301), Reason.HTTP_ERROR),  # a redirect is never followed
    ],
)
def test_a_document_that_fails_without_retries_ends_with_its_reason(
    answer: Response, reason: Reason
) -> None:
    path = DOCUMENT_PATH.format(folder="000123456726000010", name="nwnd-20251231.htm")
    built = build(Flaky(replay("run-ok"), {path: [answer]}))

    result = run_filings(built)

    assert (result.state, result.reason) == (FetchState.FAILED, reason)
    assert "000010" not in stored(built)
    assert len(stored(built)) == 5


def test_a_rate_limit_in_the_middle_keeps_what_was_stored_and_the_next_run_continues() -> (
    None
):
    path = DOCUMENT_PATH.format(folder="000123456726000050", name="nwnd-20251231a1.htm")
    store = FakeFilingsStore()
    first = build(Flaky(replay("run-ok"), {path: [status(429)]}), store=store)

    result = run_filings(first)

    assert (result.state, result.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
    # In the order of the list: 10, 20, 30 were stored before the one that was limited
    assert set(stored(first)) == {"000010", "000020", "000030"}
    assert result.stored == 3
    # No further document was asked for after the limit
    assert not any(
        r.path.endswith(("nwnd-8k-late.htm", "nwnd-8k-weekend.htm"))
        for r in first.transport.received
    )
    second = build(replay("run-ok"), store=store, budget=FakeBudget())
    again = run_filings(second)
    assert (again.state, again.stored, again.unchanged) == (FetchState.FETCHED, 3, 3)
    assert set(stored(second)) == set(ACCESSIONS)


def test_a_failed_list_stores_nothing_and_reports_the_reason() -> None:
    path = "/submissions/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [status(503)] * 4}))

    result = run_filings(built)

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)
    assert built.store.items == {}
    assert result.none_in_period is False


def test_a_malformed_list_is_an_invalid_response() -> None:
    path = "/submissions/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [ok("not json")]}))

    result = run_filings(built)

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.INVALID_RESPONSE)
    assert built.store.items == {}


def test_the_filings_attempt_is_recorded_with_the_fetch_time() -> None:
    built = build(replay("run-ok"))

    run_filings(built)

    attempt = built.store.latest_attempt(1, "filings")
    assert attempt is not None
    assert (attempt.state, attempt.reason, attempt.retrieved_at) == (
        FetchState.FETCHED,
        None,
        NOW,
    )


def test_every_request_of_the_run_goes_through_the_budget() -> None:
    built = build(replay("run-ok"))

    run_filings(built)

    # The list of companies, the list of filings, six documents and the facts
    assert len(built.budget.taken) == len(built.transport.received) == 9


def test_a_filing_without_an_acceptance_time_is_stored_with_its_reason() -> None:
    rows = Flaky(
        replay("run-ok"),
        {
            "/submissions/CIK0001234567.json": [
                ok(
                    json.dumps(
                        {
                            "name": "Northwind Synthetic Corp",
                            "filings": {
                                "recent": {
                                    "accessionNumber": ["0001234567-26-000010"],
                                    "filingDate": ["2026-02-20"],
                                    "acceptanceDateTime": [""],
                                    "form": ["10-K"],
                                    "primaryDocument": ["nwnd-20251231.htm"],
                                },
                                "files": [],
                            },
                        }
                    )
                )
            ]
        },
    )
    built = build(rows)

    result = run_filings(built)

    item = stored(built)["000010"]
    assert result.state is FetchState.FETCHED
    assert item.published_at is None
    assert item.published_reason is FilingsReason.NO_ACCEPTANCE_TIME
    assert result.clock_anomaly is False


# The fundamentals (US4, T014)


def run_all(
    built: Built, *, first: date = FIRST, last: date = LAST
) -> dict[Section, FilingsFetchResult]:
    return {r.section: r for r in built.update.run([US], first, last)}


def test_every_figure_the_answer_reports_is_stored_with_the_time_of_its_filing() -> (
    None
):
    built = build(replay("run-ok"))

    result = run_all(built)[Section.FUNDAMENTALS]

    # 17 figures: see the recording. The restated revenue is a row of its own, the
    # repeat of the net income and the comparative of the assets are not
    assert (result.state, result.stored, result.unchanged) == (
        FetchState.FETCHED,
        17,
        0,
    )
    rows = list(built.store.rows.values())
    assert len(rows) == 17
    for row in rows:
        assert (row.instrument_id, row.source) == (1, SOURCE)
        assert row.retrieved_at == NOW
        assert isinstance(row.value, Decimal)
    by_filing = {
        row.provider_item_id[-6:]: row.published_at
        for row in rows
        if row.published_at is not None
    }
    # The time of the filing, from the stored filing and not from the filed date
    assert by_filing["000010"] == datetime(2026, 2, 20, 21, 30, 12, tzinfo=UTC)
    assert by_filing["000020"] == datetime(2026, 5, 8, 20, 15, tzinfo=UTC)


def test_a_figure_takes_its_time_from_the_stored_filing_when_it_is_stored() -> None:
    built = build(replay("run-ok"))

    run_all(built)

    stored_time = {key[2]: item.published_at for key, item in built.store.items.items()}
    for row in built.store.rows.values():
        if row.provider_item_id in stored_time:
            assert row.published_at == stored_time[row.provider_item_id]


def test_a_figure_whose_filing_is_in_no_list_is_stored_with_its_reason() -> None:
    built = build(replay("run-ok"))

    run_all(built)

    (late,) = [
        r for r in built.store.rows.values() if r.provider_item_id.endswith("000200")
    ]
    assert late.published_at is None
    assert late.published_reason is FilingsReason.NO_ACCEPTANCE_TIME
    assert (
        built.store.fundamentals(1, NOW).get(
            (late.concept, late.period_type, late.period_end)
        )
        is None
    )  # never read point in time


def test_the_second_run_adds_no_figure() -> None:
    store = FakeFilingsStore()
    run_all(build(replay("run-ok"), store=store))
    before = dict(store.rows)

    result = run_all(build(replay("run-ok"), store=store))[Section.FUNDAMENTALS]

    assert (result.state, result.stored, result.unchanged) == (
        FetchState.UNCHANGED,
        0,
        17,
    )
    assert store.rows == before


def test_the_as_of_read_returns_the_earlier_value_before_the_restatement_and_the_later_after() -> (
    None
):
    built = build(replay("run-ok"))
    run_all(built)
    year = date(2025, 12, 31)
    key = (Concept.REVENUE, PeriodType.ANNUAL, year)

    before = built.store.fundamentals(1, datetime(2026, 3, 20, 11, 59, tzinfo=UTC))
    after = built.store.fundamentals(1, datetime(2026, 3, 20, 12, 0, tzinfo=UTC))

    assert before[key].value == Decimal("1000000000")
    assert after[key].value == Decimal("990000000")
    assert built.store.fundamentals(1, datetime(2026, 2, 1, tzinfo=UTC)) == {}


def test_a_figure_that_is_not_reported_has_no_row_and_the_result_says_why() -> None:
    clean = build(replay("run-empty"))

    result = run_all(clean)[Section.FUNDAMENTALS]

    assert clean.store.rows == {}
    assert result.state is FetchState.UNCHANGED
    assert result.unavailable == {c: FilingsReason.NOT_REPORTED for c in Concept}


YEAR_END = date(2025, 12, 31)
LATER = datetime(2026, 12, 12, tzinfo=UTC)


def test_a_figure_that_is_not_reported_reads_as_unavailable_with_its_reason_after_a_run() -> (
    None
):
    built = build(replay("run-empty"))
    run_all(built)

    for concept in Concept:
        read = built.store.fundamental(1, concept, PeriodType.ANNUAL, YEAR_END, LATER)
        assert read == Unavailable(FilingsReason.NOT_REPORTED), concept


def test_a_figure_in_another_unit_reads_as_unit_mismatch_after_a_run() -> None:
    path = "/api/xbrl/companyfacts/CIK0001234567.json"
    wrong = recorded_body("facts-wrong-unit", "facts.json")
    built = build(Flaky(replay("run-ok"), {path: [ok(wrong)]}))
    run_all(built)

    mismatched = [
        c
        for c in Concept
        if built.store.fundamental(1, c, PeriodType.ANNUAL, YEAR_END, LATER)
        == Unavailable(FilingsReason.UNIT_MISMATCH)
    ]

    assert set(mismatched) >= {Concept.TOTAL_ASSETS, Concept.DILUTED_EPS}
    revenue = built.store.fundamental(
        1, Concept.REVENUE, PeriodType.ANNUAL, YEAR_END, LATER
    )
    assert isinstance(revenue, Fundamental)  # a figure that was read is a figure


def test_a_later_fetch_that_reads_the_figure_replaces_the_recorded_reason() -> None:
    store = FakeFilingsStore()
    run_all(build(replay("run-empty"), store=store))
    run_all(build(replay("run-ok"), store=store))

    read = store.fundamental(1, Concept.REVENUE, PeriodType.ANNUAL, YEAR_END, LATER)

    assert isinstance(read, Fundamental)
    assert store.unavailable_of(1, SOURCE).get(Concept.REVENUE) is None


def test_a_failed_facts_section_keeps_the_reasons_of_the_last_fetch() -> None:
    store = FakeFilingsStore()
    run_all(build(replay("run-empty"), store=store))
    path = "/api/xbrl/companyfacts/CIK0001234567.json"
    run_all(build(Flaky(replay("run-empty"), {path: [status(500)] * 4}), store=store))

    read = store.fundamental(1, Concept.REVENUE, PeriodType.ANNUAL, YEAR_END, LATER)

    assert read == Unavailable(FilingsReason.NOT_REPORTED)


def recorded_body(scenario: str, name: str) -> str:
    recorded = json.loads((PROVIDERS / SOURCE / scenario / name).read_text("utf-8"))
    return str(recorded["responses"][0]["body"])


def test_a_ratio_or_change_is_in_no_stored_row() -> None:
    built = build(replay("run-ok"))
    run_all(built)

    concepts = {row.concept for row in built.store.rows.values()}

    assert concepts <= set(Concept)  # only the nine figures of the spec
    assert len(Concept) == 9


def test_a_failure_of_the_facts_leaves_the_result_of_the_filings_untouched() -> None:
    path = "/api/xbrl/companyfacts/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [status(500)] * 4}))

    results = run_all(built)

    assert results[Section.FILINGS].state is FetchState.FETCHED
    assert results[Section.FILINGS].stored == 6
    facts = results[Section.FUNDAMENTALS]
    assert (facts.state, facts.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)
    assert built.store.rows == {}
    assert len(built.store.items) == 6


def test_a_failure_of_the_filings_does_not_stop_the_facts() -> None:
    path = "/submissions/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [status(404)]}))

    results = run_all(built)

    assert results[Section.FILINGS].state is FetchState.FAILED
    assert results[Section.FUNDAMENTALS].state is FetchState.FETCHED
    # No filing was read, so no figure has the time of its filing
    assert all(r.published_at is None for r in built.store.rows.values())


def test_a_malformed_facts_answer_is_an_invalid_response() -> None:
    path = "/api/xbrl/companyfacts/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [ok("not json")]}))

    facts = run_all(built)[Section.FUNDAMENTALS]

    assert (facts.state, facts.reason) == (FetchState.FAILED, Reason.INVALID_RESPONSE)


def test_a_rate_limit_on_the_facts_is_not_fetched_with_the_reason() -> None:
    path = "/api/xbrl/companyfacts/CIK0001234567.json"
    built = build(Flaky(replay("run-ok"), {path: [status(429)]}))

    facts = run_all(built)[Section.FUNDAMENTALS]

    assert (facts.state, facts.reason) == (FetchState.NOT_FETCHED, Reason.RATE_LIMIT)


def test_only_figures_of_the_period_or_of_filings_made_in_it_are_stored() -> None:
    # A period from the 1st of May: the annual figures of 2025 were filed before it
    built = build(replay("run-ok"))

    run_all(built, first=date(2026, 5, 1))

    kept = {r.provider_item_id[-6:] for r in built.store.rows.values()}
    assert "000020" in kept  # the 10-Q of the 8th of May
    assert "000200" in kept  # a period that ends after the start
    assert "000050" not in kept  # the amendment of the 20th of March, 2025 period
    assert {
        r.period_end.year
        for r in built.store.rows.values()
        if r.provider_item_id.endswith("000010")
    } <= {2026}


class TimesFromOlderList(FakeFilingsProvider):
    """A provider whose facts name a filing that only an older list has."""

    def older_filings(
        self, listing: FilingListResult, first: date, last: date
    ) -> list[ProviderRequest]:
        if first != last:
            return []  # the period of the update reaches into no older list
        self.asked = (first, last)
        return [ProviderRequest(self.descriptor.name, "GET", "/older", area="data")]

    def parse_filings(
        self,
        response: Response,
        company_id: str,
        first: date,
        last: date,
        types: Sequence[str],
    ) -> FilingListResult:
        if response.body == "older":
            return FilingListResult(accepted={"0001234567-25-000009": TIME})
        return self.listing

    def parse_facts(
        self,
        response: Response,
        company_id: str,
        published: Mapping[str, datetime | None],
        types: Sequence[str],
    ) -> FactsResult:
        known = "0001234567-25-000009" in published
        return FactsResult(
            facts=(
                ParsedFundamental(
                    concept=Concept.REVENUE,
                    value=Decimal("1"),
                    unit="USD",
                    source_tag="Tag",
                    period_start=date(2026, 1, 1),
                    period_end=date(2026, 3, 31),
                    period_type=PeriodType.QUARTERLY,
                    fiscal_year=2026,
                    fiscal_period="Q1",
                    provider_item_id="0001234567-25-000009",
                    filed=date(2025, 11, 25),
                    published_at=published.get("0001234567-25-000009"),
                    published_reason=None
                    if known and published["0001234567-25-000009"]
                    else FilingsReason.NO_ACCEPTANCE_TIME,
                ),
            ),
            unlisted=() if known else (date(2025, 11, 25),),
        )


TIME = datetime(2025, 11, 25, 21, 0, tzinfo=UTC)


def test_the_time_of_a_filing_that_only_an_older_list_has_is_read_from_it() -> None:
    provider = TimesFromOlderList()
    provider.match_result = MatchResult(
        company_id="0001234567", company_name="X", basis=MatchBasis.TICKER
    )
    built = build(
        Flaky(
            replay("run-empty"),
            {
                "/older": [ok("older")],
                "/facts/0001234567": [ok("{}")],
                "/filings/0001234567": [ok("{}")],
                "/directory": [ok("{}")],
            },
        ),
        providers={"fake_filings": provider},
        provider="fake_filings",
    )

    run_all(built, first=date(2026, 1, 1))

    assert provider.asked == (date(2025, 11, 25), date(2025, 11, 25))
    (row,) = built.store.rows.values()
    assert row.published_at == TIME
    assert row.published_reason is None


# No contact, nothing is requested (US5-1, SC-006, T015)


def test_with_no_contact_every_section_is_not_fetched_and_nothing_is_requested() -> (
    None
):
    built = build(has_contact=False)

    results = built.update.run([US, instrument(2, ticker="ALFA-B")], FIRST, LAST)

    assert len(results) == 6
    for each in results:
        assert each.state is FetchState.NOT_FETCHED
        assert each.reason is FilingsReason.NO_CONTACT
        assert (each.stored, each.unchanged) == (0, 0)
    assert {(r.instrument_id, r.section) for r in results} == {
        (number, which) for number in (1, 2) for which in Section
    }
    assert built.transport.received == ()
    assert built.budget.taken == []


def test_with_no_contact_nothing_is_stored_not_even_an_attempt() -> None:
    built = build(has_contact=False)

    built.update.run([US], FIRST, LAST)

    store = built.store
    assert store.attempts == []
    assert store.matches == {}
    assert store.directories == {}
    assert store.items == {}
    assert store.rows == {}


def test_with_a_contact_the_first_request_goes_out() -> None:
    built = build(replay("run-empty"), has_contact=True)

    built.update.run([US], FIRST, LAST)

    assert built.transport.received[0].path == "/files/company_tickers.json"


def test_a_provider_that_needs_no_contact_is_not_held_back_by_its_absence() -> None:
    provider = FakeFilingsProvider(needs_contact=False)
    built = build(
        Flaky(replay("run-empty"), {"/directory": [ok("{}")]}),
        providers={"fake_filings": provider},
        provider="fake_filings",
        has_contact=False,
    )

    results = built.update.run([US], FIRST, LAST)

    assert results[0].reason is not FilingsReason.NO_CONTACT
    assert built.transport.received != ()


def test_an_instrument_with_no_source_says_so_even_when_there_is_no_contact() -> None:
    built = build(has_contact=False)

    results = built.update.run([instrument(market="XCSE", isin="DK0000000019")])

    assert {r.reason for r in results} == {FilingsReason.NO_FILINGS_SOURCE}


def test_a_stored_match_does_not_make_a_request_possible_without_a_contact() -> None:
    store = FakeFilingsStore()
    store.save_match(found_match())
    built = build(store=store, has_contact=False)

    built.update.run([US], FIRST, LAST)

    assert built.transport.received == ()
    assert store.items == {}


# Failure paths and boundaries (US5, T016)

ALFA = instrument(2, ticker="ALFA-B")
SUBMISSIONS_1 = "/submissions/CIK0001234567.json"


def by(
    results: tuple[FilingsFetchResult, ...],
) -> dict[tuple[int, Section], FilingsFetchResult]:
    return {(r.instrument_id, r.section): r for r in results}


def test_a_failed_match_leaves_the_filings_of_another_instrument_stored() -> None:
    built = build(replay("run-two"))

    results = by(built.update.run([instrument(1, ticker="NOPE"), ALFA], FIRST, LAST))

    assert results[(1, Section.MATCH)].reason is FilingsReason.COMPANY_NOT_FOUND
    assert results[(2, Section.MATCH)].state is FetchState.FETCHED
    assert results[(2, Section.FUNDAMENTALS)].state is FetchState.FETCHED
    assert len(built.store.rows) == 1
    assert next(iter(built.store.rows.values())).value == Decimal("777000000")


def test_a_failed_filings_section_does_not_hide_the_fundamentals_of_another_company() -> (
    None
):
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [status(500)] * 4})
    built = build(transport)

    results = by(built.update.run([US, ALFA], FIRST, LAST))

    assert results[(1, Section.FILINGS)].state is FetchState.FAILED
    assert results[(1, Section.FILINGS)].reason is Reason.HTTP_ERROR
    # Its own facts and the other company's are stored
    assert results[(1, Section.FUNDAMENTALS)].state is FetchState.FETCHED
    assert results[(2, Section.FILINGS)].state is FetchState.UNCHANGED
    assert results[(2, Section.FUNDAMENTALS)].state is FetchState.FETCHED
    companies = {row.instrument_id for row in built.store.rows.values()}
    assert companies == {1, 2}


def test_each_section_reports_its_own_state() -> None:
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [status(404)]})
    built = build(transport)

    results = by(built.update.run([US], FIRST, LAST))

    assert results[(1, Section.MATCH)].state is FetchState.FETCHED
    assert (
        results[(1, Section.FILINGS)].state,
        results[(1, Section.FILINGS)].reason,
    ) == (
        FetchState.FAILED,
        Reason.NOT_FOUND,
    )
    assert results[(1, Section.FUNDAMENTALS)].state is FetchState.FETCHED


def test_a_rate_limit_stops_the_requests_of_the_run_and_every_later_section_says_so() -> (
    None
):
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [status(429)]})
    built = build(transport)

    results = by(built.update.run([US, ALFA], FIRST, LAST))

    for key in [
        (1, Section.FILINGS),
        (1, Section.FUNDAMENTALS),
        (2, Section.FILINGS),
        (2, Section.FUNDAMENTALS),
    ]:
        assert (results[key].state, results[key].reason) == (
            FetchState.NOT_FETCHED,
            Reason.RATE_LIMIT,
        )
    # The match of the second needs no request, and is made
    assert results[(2, Section.MATCH)].state is FetchState.FETCHED
    assert [r.path for r in transport.received] == [
        "/files/company_tickers.json",
        SUBMISSIONS_1,
    ]
    # The window is full: the next run waits for it
    assert (
        built.budget.used("sec_edgar", RateLimit(requests=1000, per="day"), NOW) == 1000
    )


def test_a_timeout_is_retried_after_a_growing_wait_and_then_succeeds() -> None:
    transport = Flaky(
        replay("run-two"),
        {SUBMISSIONS_1: [TransportTimeout("x"), TransportTimeout("x")]},
    )
    built = build(transport)

    results = by(built.update.run([US], FIRST, LAST))

    assert results[(1, Section.FILINGS)].state is FetchState.FETCHED
    assert built.sleeper.waits == [1, 2]
    assert [r.path for r in transport.received].count(SUBMISSIONS_1) == 3


def test_a_timeout_that_outlasts_the_retries_is_a_timeout_failure() -> None:
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [TransportTimeout("x")] * 4})
    built = build(transport)

    result = by(built.update.run([US], FIRST, LAST))[(1, Section.FILINGS)]

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.TIMEOUT)
    assert built.sleeper.waits == [1, 2, 4]


def test_the_retries_are_the_setting_and_no_second_mechanism_adds_any() -> None:
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [status(500)] * 10})
    built = build(transport, max_retries=1)

    result = by(built.update.run([US], FIRST, LAST))[(1, Section.FILINGS)]

    assert result.reason is Reason.HTTP_ERROR
    assert [r.path for r in transport.received].count(SUBMISSIONS_1) == 2
    assert built.sleeper.waits == [1]


def test_a_connection_failure_is_an_http_error_after_the_retries() -> None:
    transport = Flaky(replay("run-two"), {SUBMISSIONS_1: [TransportFailed("x")] * 4})
    built = build(transport)

    result = by(built.update.run([US], FIRST, LAST))[(1, Section.FILINGS)]

    assert (result.state, result.reason) == (FetchState.FAILED, Reason.HTTP_ERROR)


def test_the_request_rate_is_the_settings_and_a_full_window_is_waited_out() -> None:
    # One request a second: the run waits for the next second between requests
    built = build(replay("run-two"), rate_limit=RateLimit(requests=1, per="second"))

    results = by(built.update.run([US], FIRST, LAST))

    assert results[(1, Section.FILINGS)].state is FetchState.FETCHED
    assert len(built.sleeper.waits) >= 8  # one wait for each request after the first
    assert all(0 <= wait <= 1 for wait in built.sleeper.waits)


def test_a_full_day_window_is_not_waited_out_and_ends_as_a_rate_limit() -> None:
    budget = FakeBudget()
    limit = RateLimit(requests=2, per="day")
    built = build(replay("run-two"), budget=budget, rate_limit=limit)

    results = by(built.update.run([US], FIRST, LAST))

    # The list of companies and the list of filings took the two slots
    assert results[(1, Section.MATCH)].state is FetchState.FETCHED
    filings = results[(1, Section.FILINGS)]
    assert (filings.state, filings.reason) == (
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
    )
    assert built.sleeper.waits == []


# The period per instrument and section (spec 037, REQ-006)

TODAY = NOW.date()
FIRST_FETCH = TODAY - timedelta(days=400)


class Asked(FakeFilingsProvider):
    """A matching provider that keeps the first day of each list request."""

    def __init__(self) -> None:
        super().__init__(name=SOURCE)
        self.directory_result = DirectoryResult(())
        self.match_result = MatchResult(
            "0001234567", "Northwind Synthetic Corp", MatchBasis.TICKER
        )
        self.firsts: list[date] = []

    def filings(self, company_id: str, first: object, last: object) -> ProviderRequest:
        self.firsts.append(first)  # type: ignore[arg-type]
        return super().filings(company_id, first, last)


def asking(store: FakeFilingsStore | None = None) -> tuple[Built, Asked]:
    provider = Asked()
    return build(
        FakeTransport((ok("{}"),)), store=store, providers={SOURCE: provider}
    ), provider


def fetched(
    store: FakeFilingsStore, which: Section, days_ago: int, state: FetchState
) -> None:
    at = NOW - timedelta(days=days_ago)
    answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
    store.save_attempt(
        SectionAttempt(1, which, SOURCE, at, state, None, at if answered else None)
    )


def periods(results: tuple[FilingsFetchResult, ...]) -> dict[Section, date | None]:
    return {
        each.section: None if each.period is None else each.period.first
        for each in results
    }


def test_the_first_fetch_goes_the_evidence_lookback_days_back() -> None:
    built, provider = asking()

    results = built.update.run([US])

    assert provider.firsts == [FIRST_FETCH]
    assert periods(results) == {
        Section.MATCH: None,
        Section.FILINGS: FIRST_FETCH,
        Section.FUNDAMENTALS: FIRST_FETCH,
    }
    assert {each.source for each in results} == {SOURCE}


def test_a_later_fetch_starts_at_the_last_success() -> None:
    store = FakeFilingsStore()
    fetched(store, Section.FILINGS, 3, FetchState.FETCHED)
    fetched(store, Section.FUNDAMENTALS, 20, FetchState.UNCHANGED)
    built, provider = asking(store)

    results = built.update.run([US])

    # Filings and fundamentals have their own periods
    assert provider.firsts == [TODAY - timedelta(days=3)]
    found = section(results, 1, Section.FILINGS).period
    assert found is not None and found.unchecked is None
    figures = section(results, 1, Section.FUNDAMENTALS).period
    assert figures is not None
    assert figures.first == TODAY - timedelta(days=14)
    assert figures.unchecked == FeedGap(
        TODAY - timedelta(days=20), TODAY - timedelta(days=15)
    )


@pytest.mark.parametrize("state", [FetchState.FAILED, FetchState.NOT_FETCHED])
def test_a_failed_or_skipped_first_fetch_is_still_a_first_fetch(
    state: FetchState,
) -> None:
    store = FakeFilingsStore()
    fetched(store, Section.FILINGS, 3, state)
    built, provider = asking(store)

    built.update.run([US])

    assert provider.firsts == [FIRST_FETCH]


def test_a_given_first_day_still_wins() -> None:
    store = FakeFilingsStore()
    fetched(store, Section.FILINGS, 3, FetchState.FETCHED)
    built, provider = asking(store)

    built.update.run([US], date(2026, 9, 1))

    assert provider.firsts == [date(2026, 9, 1)]


def test_an_instrument_that_is_not_asked_has_no_period() -> None:
    built = build(has_contact=False)

    results = built.update.run([US, instrument(2, market="XCSE")])

    assert {each.period for each in results} == {None}


def test_progress_is_reported_per_instrument() -> None:
    seen: list[tuple[Step, int, int]] = []
    built, _ = asking()
    built.update._on_progress = lambda *step: seen.append(step)

    built.update.run([US, instrument(2)])

    assert seen == [(Step.FILINGS, 1, 2), (Step.FILINGS, 2, 2)]


# What today's settings allow (spec 038), without a request


@pytest.mark.parametrize(
    ("instrument_", "options", "source", "blocked"),
    [
        (US, {}, SOURCE, None),
        (
            instrument(market="XCSE", isin="DK0000000010"),
            {},
            None,
            (EvidenceState.NOT_COVERED, FilingsReason.NO_FILINGS_SOURCE),
        ),
        (
            instrument(isin="IE0000000010"),
            {},
            None,
            (EvidenceState.NOT_COVERED, FilingsReason.NO_FILINGS_SOURCE),
        ),
        (
            instrument(ticker=None),
            {"has_contact": False},
            SOURCE,
            (EvidenceState.OFF, FilingsReason.NO_CONTACT),
        ),
        (
            instrument(ticker=None),
            {},
            SOURCE,
            (EvidenceState.NOT_FETCHED, FilingsReason.NO_TICKER),
        ),
    ],
)
def test_the_standing_of_an_instrument(
    instrument_: FilingsInstrument,
    options: dict[str, bool],
    source: str | None,
    blocked: tuple[EvidenceState, str] | None,
) -> None:
    built = build(**options)

    assert built.update.standing(instrument_) == Standing(source, blocked)
    assert not built.transport.received
    assert not built.store.attempts


# Funds have no company filings (spec 038, REQ-009)


def fund(market: str = "XNAS", isin: str = "US0000000010") -> FilingsInstrument:
    return FilingsInstrument(1, isin, market, "NWND", type="etf")


@pytest.mark.parametrize(
    ("case", "has_contact"),
    [
        (fund(), True),
        (fund(), False),  # before the contact
        (fund("XCSE", "DK0000000010"), True),  # before the source
        (FilingsInstrument(1, "US0000000010", "XNAS", None, type="etf"), True),
    ],
)
def test_nothing_is_asked_for_a_fund(
    case: FilingsInstrument, has_contact: bool
) -> None:
    built = build(matching(), has_contact=has_contact)

    standing = built.update.standing(case)
    results = built.update.run([case])

    assert standing == Standing(None, (EvidenceState.NOT_COVERED, "fund"))
    assert [(r.section, r.state, r.reason, r.source) for r in results] == [
        (each, FetchState.NOT_FETCHED, "fund", None) for each in Section
    ]
    assert not built.transport.received
    assert not built.store.attempts


@pytest.mark.parametrize("kind", [None, "stock"])
def test_an_instrument_that_is_not_a_fund_is_asked_as_before(kind: str | None) -> None:
    case = FilingsInstrument(1, "US0000000010", "XNAS", "NWND", type=kind)
    built = build(matching())

    results = built.update.run([case])

    assert built.update.standing(case) == Standing(SOURCE)
    assert match_of(results).state is FetchState.FETCHED
    assert built.transport.received
