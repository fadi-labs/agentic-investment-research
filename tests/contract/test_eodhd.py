"""The EODHD adapter on synthetic recordings, with the network guard on (REQ-027).

Every instrument, ISIN and price is made up.
"""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.application.market.market_data import (
    InstrumentRef,
    ParsedBar,
    PriceResult,
    SplitsResult,
    SymbolResult,
)
from agentic_investment_research.application.market.market_requests import (
    SendResult,
)
from agentic_investment_research.application.transport import Response
from agentic_investment_research.domain.market.market_data import Note, Reason
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from tests.support.market_data_contract import (
    assert_requests_are_clean,
    fetch,
    replay,
    settings,
)
from tests.support.market_data_fakes import RecordingSleeper

ADAPTER = "eodhd"
INSTRUMENT = InstrumentRef(isin="DK0000000019", market="XCSE", currency="DKK")
TODAY = date(2026, 12, 11)
FIRST = date(2025, 12, 11)  # the first session of the history window
prices = EodhdPrices(settings())


def price(
    scenario: str, listing_currency: str | None = "DKK"
) -> tuple[SendResult, PriceResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.latest("SYN.CO", INSTRUMENT, TODAY, FIRST))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, PriceResult()
    return sent, prices.parse_latest(sent.response, INSTRUMENT, listing_currency, TODAY)


def test_the_descriptor_declares_its_coverage_freshness_and_limit() -> None:
    descriptor = prices.descriptor

    assert descriptor.name == "eodhd"
    assert {
        "XCSE",
        "XNYS",
        "XNAS",
        "ARCX",
        "XASE",
        "XETR",
        "XSTO",
    } == descriptor.markets
    assert descriptor.freshness == "end_of_day"
    assert descriptor.rate_limit.per == "day"
    # Its volume is split-adjusted and it has a split list (spec 013, research R2)
    assert descriptor.volume_split_adjusted is True
    assert descriptor.has_split_list is True


def test_the_price_request_asks_for_the_whole_window_from_its_first_session() -> None:
    request = prices.latest("SYN.CO", INSTRUMENT, TODAY, FIRST)

    assert (request.provider, request.method, request.path) == (
        "eodhd",
        "GET",
        "/eod/SYN.CO",
    )
    assert dict(request.parameters) == {
        "fmt": "json",
        "order": "d",
        "from": "2025-12-11",
    }


def test_the_newest_row_is_used_and_the_adjusted_close_is_ignored() -> None:
    sent, result = price("price-ok")

    assert sent.attempts == 1
    assert result.reason is None
    assert (result.as_of, result.close, result.volume) == (
        date(2026, 12, 10),
        Decimal("160.10"),
        654_300,
    )
    assert str(result.close) == "160.10"
    assert (result.currency, result.adjusted, result.note) == ("DKK", False, None)


def test_an_override_symbol_has_no_listing_so_the_currency_is_the_instruments() -> None:
    _, result = price("price-ok", listing_currency=None)

    assert (result.currency, result.note) == ("DKK", Note.CURRENCY_FROM_OVERRIDE)


def test_a_listing_in_another_currency_is_a_currency_mismatch() -> None:
    _, result = price("price-ok", listing_currency="EUR")

    assert (result.reason, result.close) == (Reason.CURRENCY_MISMATCH, None)


@pytest.mark.parametrize("scenario", ["price-malformed", "price-empty", "price-future"])
def test_these_answers_are_invalid_and_hold_no_value(scenario: str) -> None:
    sent, result = price(scenario)

    assert sent.attempts == 1
    assert result.reason is Reason.INVALID_RESPONSE
    assert (result.close, result.as_of) == (None, None)


def test_a_timeout_on_every_attempt_is_a_timeout_after_four_attempts() -> None:
    sleeper = RecordingSleeper()
    transport = replay(ADAPTER, "price-timeout")

    sent = fetch(transport, prices.latest("SYN.CO", INSTRUMENT, TODAY, FIRST), sleeper)

    assert (sent.reason, sent.attempts) == (Reason.TIMEOUT, 4)
    assert sleeper.waits == [1, 2, 4]


def test_a_server_error_then_a_valid_answer_sends_two_requests() -> None:
    sent, result = price("price-500-then-ok")

    assert sent.attempts == 2
    assert result.close == Decimal("160.10")


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("price-429", Reason.RATE_LIMIT),
        ("price-401", Reason.UNAUTHORISED),
        ("price-404", Reason.NOT_FOUND),
    ],
)
def test_these_statuses_end_the_request_without_a_retry(
    scenario: str, reason: Reason
) -> None:
    sent, result = price(scenario)

    assert (sent.reason, sent.attempts) == (reason, 1)
    assert result == PriceResult()


def test_a_row_after_today_is_left_out_and_the_row_before_it_is_used() -> None:
    body = (
        '[{"date":"2026-12-12","close":999},{"date":"2026-12-11","close":2.5},'
        '{"date":"2026-12-10","close":2}]'
    )

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert (result.as_of, result.close) == (date(2026, 12, 11), Decimal("2.5"))


def test_the_rows_are_not_trusted_to_be_in_order() -> None:
    body = '[{"date":"2026-12-09","close":1},{"date":"2026-12-10","close":2}]'

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert (result.as_of, result.close) == (date(2026, 12, 10), Decimal(2))


@pytest.mark.parametrize(
    "body",
    [
        '[{"date":"2026-12-10"}]',
        '[{"date":"2026-12-10","close":0}]',
        '[{"date":"2026-12-10","close":-1.5}]',
        '[{"date":"2026-12-10","close":"abc"}]',
        '[{"date":"2026-12-10","close":null}]',
        '[{"date":"10-12-2026","close":1}]',
        '[{"close":1}]',
        "[1]",
        '{"date":"2026-12-10","close":1}',
        "null",
    ],
)
def test_a_missing_or_bad_close_or_date_is_invalid(body: str) -> None:
    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert result.reason is Reason.INVALID_RESPONSE


def test_extra_fields_are_ignored() -> None:
    body = '[{"date":"2026-12-10","close":1.5,"volume":"x","other":{"a":[1]}}]'

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert (result.close, result.volume, result.reason) == (Decimal("1.5"), None, None)


# The history (spec 013, REQ-001, REQ-008, REQ-022)


def test_the_answer_gives_every_session_as_a_bar_with_high_low_and_volume() -> None:
    sent, result = price("price-ok")

    assert sent.attempts == 1
    assert result.bars == (
        ParsedBar(
            date(2026, 12, 9),
            Decimal("158.75"),
            Decimal("160.00"),
            Decimal("156.50"),
            701_200,
        ),
        ParsedBar(
            date(2026, 12, 10),
            Decimal("160.10"),
            Decimal("161.50"),
            Decimal("158.20"),
            654_300,
        ),
    )
    # The digits are kept as the provider wrote them
    assert [str(bar.high) for bar in result.bars] == ["160.00", "161.50"]
    # The newest bar is the price, as before
    assert (result.as_of, result.close, result.volume) == (
        result.bars[-1].as_of,
        result.bars[-1].close,
        result.bars[-1].volume,
    )


def test_a_bar_with_no_high_low_or_volume_keeps_them_missing() -> None:
    body = (
        '[{"date":"2026-12-10","close":2.5,"high":null,"low":2.4},'
        '{"date":"2026-12-09","close":2.2,"high":2.6},'
        '{"date":"2026-12-08","close":2.1,"volume":null}]'
    )

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert result.reason is None
    assert result.bars == (
        ParsedBar(date(2026, 12, 8), Decimal("2.1"), None, None, None),
        ParsedBar(date(2026, 12, 9), Decimal("2.2"), Decimal("2.6"), None, None),
        ParsedBar(date(2026, 12, 10), Decimal("2.5"), None, Decimal("2.4"), None),
    )


def test_a_full_year_of_bars_is_all_returned_with_exact_decimals() -> None:
    sent, result = price("history-full")

    assert (sent.attempts, result.reason) == (1, None)
    assert len(result.bars) == 300
    assert [bar.as_of for bar in result.bars] == sorted(
        bar.as_of for bar in result.bars
    )
    assert result.as_of == date(2026, 12, 10)
    assert all(bar.high is not None and bar.low is not None for bar in result.bars)
    assert all(bar.volume is not None for bar in result.bars)


def test_a_short_history_gives_the_rows_it_has() -> None:
    _, result = price("history-short")

    assert (result.reason, len(result.bars)) == (None, 249)


def test_rows_after_today_are_not_bars() -> None:
    body = '[{"date":"2026-12-12","close":999},{"date":"2026-12-11","close":2.5}]'

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert [bar.as_of for bar in result.bars] == [date(2026, 12, 11)]


@pytest.mark.parametrize(
    "row",
    [
        '{"date":"2026-12-09","close":5,"high":4,"low":3}',  # close above the high
        '{"date":"2026-12-09","close":2,"high":4,"low":3}',  # close below the low
        '{"date":"2026-12-09","close":3.5,"high":3,"low":4}',  # high below low
        '{"date":"2026-12-09","close":5,"high":4}',  # a high alone, below the close
        '{"date":"2026-12-09","close":2,"low":3}',
        '{"date":"2026-12-09","close":3,"high":0,"low":0}',  # not positive
        '{"date":"2026-12-09","close":3,"high":-4,"low":2}',
        '{"date":"2026-12-09","close":3,"high":"abc","low":2}',
        '{"date":"2026-12-09","close":3,"high":4,"low":0}',
        '{"date":"2026-12-09","close":3,"high":true}',
        '{"date":"2026-12-09","close":0}',
        '{"date":"2026-12-10","close":3}',  # a second bar for one date
    ],
)
def test_an_invalid_bar_makes_the_whole_answer_invalid_and_stores_no_bar(
    row: str,
) -> None:
    body = f'[{{"date":"2026-12-10","close":3,"high":4,"low":2}},{row}]'

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert result.reason is Reason.INVALID_RESPONSE
    assert (result.bars, result.close, result.as_of) == ((), None, None)


def test_a_recorded_answer_with_one_invalid_bar_is_invalid() -> None:
    sent, result = price("history-invalid-bar")

    assert sent.attempts == 1
    assert (result.reason, result.bars) == (Reason.INVALID_RESPONSE, ())


def test_a_bar_on_the_edge_of_its_high_and_low_is_valid() -> None:
    body = '[{"date":"2026-12-10","close":3,"high":3,"low":3}]'

    result = prices.parse_latest(Response(200, {}, body), INSTRUMENT, "DKK", TODAY)

    assert result.reason is None
    assert len(result.bars) == 1


# The split list (spec 013, REQ-005, REQ-022)


def split_list(scenario: str) -> tuple[SendResult, SplitsResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.splits("SYN.CO", FIRST))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, SplitsResult()
    return sent, prices.parse_splits(sent.response)


def test_the_split_list_request_carries_the_symbol_and_the_first_date_only() -> None:
    request = prices.splits("SYN.CO", FIRST)

    assert (request.provider, request.method, request.path) == (
        "eodhd",
        "GET",
        "/splits/SYN.CO",
    )
    assert dict(request.parameters) == {"fmt": "json", "from": "2025-12-11"}


def test_a_forward_split_is_two_exact_numbers() -> None:
    sent, result = split_list("splits-forward")

    assert (sent.attempts, result.reason) == (1, None)
    assert result.events == (
        SplitEvent(date(2026, 7, 24), Decimal("2.000000"), Decimal("1.000000")),
    )


def test_a_reverse_split_has_the_new_shares_below_the_old() -> None:
    _, result = split_list("splits-reverse")

    assert result.events == (
        SplitEvent(date(2026, 2, 19), Decimal("1.000000"), Decimal("4.000000")),
    )


def test_a_non_standard_ratio_is_kept_exact_and_events_come_oldest_first() -> None:
    _, result = split_list("splits-nonstandard")

    assert result.events == (
        SplitEvent(date(2026, 3, 2), Decimal("104"), Decimal("100")),
        SplitEvent(date(2026, 9, 14), Decimal("3"), Decimal("2")),
    )
    assert str(result.events[0].new) == "104.000000"


def test_an_empty_list_is_an_answer_with_no_split() -> None:
    sent, result = split_list("splits-empty")

    assert (sent.attempts, result.reason, result.events) == (1, None, ())


@pytest.mark.parametrize(
    "body",
    [
        '[{"date":"2026-07-24","split":"two for one"}]',
        '[{"date":"2026-07-24","split":"0.000000/1.000000"}]',
        '[{"date":"2026-07-24","split":"2.000000/0"}]',
        '[{"date":"2026-07-24","split":"-2/1"}]',
        '[{"date":"2026-07-24","split":"2/1/1"}]',
        '[{"date":"2026-07-24","split":"2"}]',
        '[{"date":"2026-07-24","split":"NaN/1"}]',
        '[{"date":"2026-07-24","split":2}]',
        '[{"date":"2026-07-24"}]',
        '[{"split":"2/1"}]',
        '[{"date":"24-07-2026","split":"2/1"}]',
        '[{"date":"2026-07-24","split":"2/1"},{"date":"2026-07-24","split":"3/1"}]',
        '{"date":"2026-07-24","split":"2/1"}',
        "[1]",
        "null",
        "",
    ],
)
def test_a_bad_split_list_is_invalid_and_holds_no_event(body: str) -> None:
    result = prices.parse_splits(Response(200, {}, body))

    assert result.reason is Reason.INVALID_RESPONSE
    assert result.events == ()


def test_a_recorded_malformed_split_list_is_invalid() -> None:
    sent, result = split_list("splits-malformed")

    assert (sent.attempts, result.reason) == (1, Reason.INVALID_RESPONSE)


def test_split_list_extra_fields_are_ignored() -> None:
    body = '[{"date":"2026-07-24","split":"2/1","note":{"a":[1]}}]'

    result = prices.parse_splits(Response(200, {}, body))

    assert [e.ex_date for e in result.events] == [date(2026, 7, 24)]


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [("splits-401", Reason.UNAUTHORISED), ("splits-429", Reason.RATE_LIMIT)],
)
def test_a_refused_or_limited_split_list_request_ends_without_a_retry(
    scenario: str, reason: Reason
) -> None:
    sent, result = split_list(scenario)

    assert (sent.reason, sent.attempts) == (reason, 1)
    assert result == SplitsResult()


# The symbol search


def search(scenario: str) -> tuple[SendResult, SymbolResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.search(INSTRUMENT.isin))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, SymbolResult()
    return sent, prices.parse_search(sent.response, INSTRUMENT)


def test_the_search_request_carries_only_the_isin() -> None:
    request = prices.search("DK0000000019")

    assert (request.method, request.path) == ("GET", "/search/DK0000000019")
    assert dict(request.parameters) == {"fmt": "json"}


def test_one_matching_listing_gives_its_symbol_with_the_exchange_and_its_currency() -> (
    None
):
    sent, result = search("search-one")

    assert sent.attempts == 1
    assert (result.symbol, result.listing_currency, result.reason) == (
        "SYN.CO",
        "DKK",
        None,
    )


def test_no_listing_is_symbol_not_found() -> None:
    _, result = search("search-none")

    assert (result.symbol, result.reason) == (None, Reason.SYMBOL_NOT_FOUND)


def test_listings_on_other_exchanges_or_currencies_are_never_the_nearest_match() -> (
    None
):
    _, result = search("search-other-exchange")

    assert (result.symbol, result.reason) == (None, Reason.SYMBOL_NOT_FOUND)


def test_two_matching_listings_are_ambiguous_and_nothing_is_guessed() -> None:
    _, result = search("search-several")

    assert (result.symbol, result.reason) == (None, Reason.AMBIGUOUS_SYMBOL)


def test_a_refused_key_ends_the_search_without_a_retry() -> None:
    sent, result = search("search-401")

    assert (sent.reason, sent.attempts) == (Reason.UNAUTHORISED, 1)
    assert result == SymbolResult()


@pytest.mark.parametrize(
    ("exchange", "market", "listed_in", "found"),
    [
        ("US", "XNYS", "USD", "SYNT.US"),
        ("US", "XNAS", "USD", "SYNT.US"),
        ("US", "ARCX", "USD", "SYNT.US"),  # US1-AS7: NYSE Arca
        ("US", "XASE", "USD", "SYNT.US"),  # US1-AS7: NYSE American
        ("US", "XASE", "EUR", None),  # in another currency than the instrument's
        ("XETRA", "XETR", "USD", "SYNT.XETRA"),
        ("STO", "XSTO", "USD", "SYNT.STO"),
        ("STO", "XCSE", "USD", None),  # an exchange of another market
        ("CO", "XCSE", "EUR", None),  # in another currency than the instrument's
        ("CO", "XETR", "USD", None),  # an exchange of another market
        ("ZZ", "XCSE", "USD", None),  # a code with no market in the map
    ],
)
def test_the_exchange_codes_map_to_markets(
    exchange: str, market: str, listed_in: str, found: str | None
) -> None:
    instrument = InstrumentRef(isin="US0000000010", market=market, currency="USD")
    body = (
        '[{"Code":"SYNT","Exchange":"' + exchange + '","Currency":"' + listed_in + '"}]'
    )

    result = prices.parse_search(Response(200, {}, body), instrument)

    assert result.symbol == found


@pytest.mark.parametrize("market", ["XNYS", "XNAS", "ARCX", "XASE"])
def test_two_us_listings_in_the_instruments_currency_are_ambiguous(
    market: str,
) -> None:
    # EODHD files every US exchange under `US`, so a second listing in the same
    # currency cannot be told apart by exchange
    instrument = InstrumentRef(isin="US0000000010", market=market, currency="USD")
    body = (
        '[{"Code":"SYNT","Exchange":"US","Currency":"USD"},'
        '{"Code":"SYNT-B","Exchange":"US","Currency":"USD"}]'
    )

    result = prices.parse_search(Response(200, {}, body), instrument)

    assert (result.symbol, result.reason) == (None, Reason.AMBIGUOUS_SYMBOL)


@pytest.mark.parametrize("body", ["{not json", "{}", "[1]", "null", '"x"'])
def test_a_malformed_search_answer_is_invalid(body: str) -> None:
    result = prices.parse_search(Response(200, {}, body), INSTRUMENT)

    assert (result.symbol, result.reason) == (None, Reason.INVALID_RESPONSE)
