"""The EODHD adapter on synthetic recordings, with the network guard on (REQ-027).

Every instrument, ISIN and price is made up.
"""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.application.market_data import (
    InstrumentRef,
    PriceResult,
    SendResult,
    SymbolResult,
)
from agentic_investment_research.application.transport import Response
from agentic_investment_research.domain.market_data import Note, Reason
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from tests.market_data_contract import (
    assert_requests_are_clean,
    fetch,
    replay,
    settings,
)
from tests.market_data_fakes import RecordingSleeper

ADAPTER = "eodhd"
INSTRUMENT = InstrumentRef(isin="DK0000000019", market="XCSE", currency="DKK")
TODAY = date(2026, 12, 11)
prices = EodhdPrices(settings())


def price(
    scenario: str, listing_currency: str | None = "DKK"
) -> tuple[SendResult, PriceResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.latest("SYN.CO", INSTRUMENT, TODAY))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, PriceResult()
    return sent, prices.parse_latest(sent.response, INSTRUMENT, listing_currency, TODAY)


def test_the_descriptor_declares_its_coverage_freshness_and_limit() -> None:
    descriptor = prices.descriptor

    assert descriptor.name == "eodhd"
    assert {"XCSE", "XNYS", "XNAS", "ARCX", "XASE", "XETR"} == descriptor.markets
    assert descriptor.freshness == "end_of_day"
    assert descriptor.rate_limit.per == "day"


def test_the_price_request_asks_for_the_newest_rows_from_ten_days_back() -> None:
    request = prices.latest("SYN.CO", INSTRUMENT, TODAY)

    assert (request.provider, request.method, request.path) == (
        "eodhd",
        "GET",
        "/eod/SYN.CO",
    )
    assert dict(request.parameters) == {
        "fmt": "json",
        "order": "d",
        "from": "2026-12-01",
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

    sent = fetch(transport, prices.latest("SYN.CO", INSTRUMENT, TODAY), sleeper)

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
