"""The Massive adapter on synthetic recordings, with the network guard on (spec 028,
REQ-001 to REQ-003, REQ-016 to REQ-018).

Every instrument, ISIN and price is made up.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.application.market.market_data import (
    InstrumentRef,
    ParsedBar,
    PriceResult,
)
from agentic_investment_research.application.market.market_requests import SendResult
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.market_data import Note, Reason
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.infrastructure.market_data.massive import (
    MassivePrices,
)
from agentic_investment_research.infrastructure.market_data.registry import (
    PRICE_ADAPTERS,
)
from tests.support.market_data_contract import (
    PROVIDERS,
    assert_requests_are_clean,
    fetch,
    replay,
    settings,
)

ADAPTER = "massive"
ISIN = "US0000000010"
INSTRUMENT = InstrumentRef(isin=ISIN, market="XNYS", currency="USD")
TODAY = date(2026, 12, 18)
FIRST = date(2025, 12, 18)
prices = MassivePrices(settings())


def lookup(scenario: str, instrument: InstrumentRef = INSTRUMENT):  # type: ignore[no-untyped-def]
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.search(instrument.isin))
    assert_requests_are_clean(transport)
    assert sent.response is not None
    return prices.parse_search(sent.response, instrument)


def price(
    scenario: str, listing_currency: str | None = "USD"
) -> tuple[SendResult, PriceResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, prices.latest("SYN", INSTRUMENT, TODAY, FIRST))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, PriceResult()
    return sent, prices.parse_latest(sent.response, INSTRUMENT, listing_currency, TODAY)


def parse(body: object, listing_currency: str | None = "USD") -> PriceResult:
    text = body if isinstance(body, str) else json.dumps(body)
    return prices.parse_latest(
        Response(200, {}, text), INSTRUMENT, listing_currency, TODAY
    )


def milliseconds(day: date, hour: int = 5) -> int:
    return (
        int(datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp()) * 1000
    )


def row(
    day: date, close: str = "10", hour: int = 5, **more: object
) -> dict[str, object]:
    return {"t": milliseconds(day, hour), "c": float(close), **more}


def answer(rows: list[dict[str, object]], status: str = "OK") -> dict[str, object]:
    return {"status": status, "resultsCount": len(rows), "results": rows}


def test_the_descriptor_declares_its_coverage_freshness_and_raw_volume() -> None:
    descriptor = prices.descriptor

    assert descriptor.name == "massive"
    assert descriptor.markets == {"XNYS", "XNAS", "ARCX", "XASE"}
    assert descriptor.freshness == "end_of_day"
    assert descriptor.rate_limit == settings().rate_limit
    # The volume is raw (check of 2026-12-20), and a split list exists
    assert descriptor.volume_split_adjusted is False
    assert descriptor.has_split_list is True


def test_the_adapter_is_registered_with_its_address_and_key_parameter() -> None:
    adapter = PRICE_ADAPTERS["massive"]

    assert adapter.base_url == "https://api.massive.com"
    assert adapter.key_parameter == "apiKey"
    assert isinstance(adapter.create(settings()), MassivePrices)


def test_the_lookup_is_built_from_the_cusip_and_never_sends_the_isin() -> None:
    request = prices.search(ISIN)

    assert (request.provider, request.method, request.path) == (
        "massive",
        "GET",
        "/v3/reference/tickers",
    )
    assert dict(request.parameters) == {"cusip": "000000001", "active": "true"}
    assert ISIN not in repr(request)


def test_an_isin_that_is_not_american_matches_nothing_and_is_sent_whole() -> None:
    request = prices.search("DK0000000019")

    assert dict(request.parameters)["cusip"] == "DK0000000019"
    assert (
        prices.parse_search(
            Response(200, {}, '{"status":"OK","count":0}'), INSTRUMENT
        ).reason
        is Reason.SYMBOL_NOT_FOUND
    )


def test_one_listing_on_the_instruments_market_is_found_with_its_currency() -> None:
    result = lookup("search_one")

    assert (result.symbol, result.listing_currency, result.reason) == (
        "SYN",
        "USD",
        None,
    )


def test_a_listing_on_another_exchange_is_not_a_match() -> None:
    result = lookup("search_one", InstrumentRef(ISIN, "XNAS", "USD"))
    assert result.symbol == "SYN"  # the XNAS one

    result = lookup("search_one", InstrumentRef(ISIN, "ARCX", "USD"))
    assert result.reason is Reason.SYMBOL_NOT_FOUND


def test_no_listing_is_symbol_not_found() -> None:
    assert lookup("search_none").reason is Reason.SYMBOL_NOT_FOUND


def test_two_listings_on_the_market_are_ambiguous() -> None:
    result = lookup("search_two")

    assert (result.symbol, result.reason) == (None, Reason.AMBIGUOUS_SYMBOL)


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "null",
        "[]",
        '{"status":"ERROR"}',
        '{"results":[1],"status":"OK"}',
        '{"results":[{"primary_exchange":"XNYS","currency_name":"usd"}],"status":"OK"}',
        '{"results":[{"primary_exchange":"XNYS","ticker":"SYN"}],"status":"OK"}',
    ],
)
def test_a_search_answer_that_is_not_as_expected_is_invalid(body: str) -> None:
    result = prices.parse_search(Response(200, {}, body), INSTRUMENT)

    assert result.reason is Reason.INVALID_RESPONSE


def test_the_price_request_asks_for_raw_bars_of_the_whole_window() -> None:
    request = prices.latest("SYN", INSTRUMENT, TODAY, FIRST)

    assert request.path == "/v2/aggs/ticker/SYN/range/1/day/2025-12-18/2026-12-18"
    assert dict(request.parameters) == {
        "adjusted": "false",
        "sort": "asc",
        "limit": "50000",
    }


def test_raw_bars_are_returned_as_given_and_the_newest_is_the_price() -> None:
    sent, result = price("bars_raw_split")

    assert (sent.attempts, result.reason) == (1, None)
    assert [(bar.as_of, bar.close, bar.volume) for bar in result.bars] == [
        (date(2026, 12, 15), Decimal("0.12"), 60_000_000),
        (date(2026, 12, 16), Decimal("0.115"), 54_000_000),
        (date(2026, 12, 17), Decimal("6.9"), 1_000_000),
        (date(2026, 12, 18), Decimal("7.2"), 1_100_000),
    ]
    assert result.bars[0] == ParsedBar(
        date(2026, 12, 15),
        Decimal("0.12"),
        Decimal("0.13"),
        Decimal("0.11"),
        60_000_000,
    )
    assert (result.as_of, result.close, result.volume) == (
        date(2026, 12, 18),
        Decimal("7.2"),
        1_100_000,
    )
    assert (result.currency, result.adjusted, result.note) == ("USD", False, None)


@pytest.mark.parametrize("hour", [0, 2, 4, 5, 11])
def test_the_session_date_is_the_utc_date_of_the_bar_time(hour: int) -> None:
    result = parse(answer([row(date(2026, 12, 17), hour=hour)]))

    assert result.as_of == date(2026, 12, 17)


@pytest.mark.parametrize("hour", [12, 18, 23])
def test_a_bar_time_from_12_utc_is_refused(hour: int) -> None:
    result = parse(answer([row(date(2026, 12, 17), hour=hour)]))

    assert (result.reason, result.close) == (Reason.INVALID_RESPONSE, None)


def test_a_bar_at_noon_utc_in_a_recorded_answer_is_refused() -> None:
    sent, result = price("bars_bad_hour")

    assert sent.attempts == 1
    assert result == PriceResult(reason=Reason.INVALID_RESPONSE)


def test_a_bar_whose_close_is_above_its_high_is_invalid() -> None:
    _, result = price("bars_bad_bar")

    assert result == PriceResult(reason=Reason.INVALID_RESPONSE)


def test_two_bars_for_one_date_are_invalid() -> None:
    day = date(2026, 12, 17)

    result = parse(answer([row(day), row(day, hour=4)]))

    assert result.reason is Reason.INVALID_RESPONSE


def test_a_bar_after_today_is_left_out_and_the_bar_before_it_is_used() -> None:
    rows = [row(date(2026, 12, 17), "2.5"), row(date(2026, 12, 19), "999")]

    result = parse(answer(rows))

    assert (result.as_of, result.close) == (date(2026, 12, 17), Decimal("2.5"))
    assert [bar.as_of for bar in result.bars] == [date(2026, 12, 17)]


def test_only_bars_after_today_is_invalid() -> None:
    assert parse(answer([row(date(2026, 12, 19))])).reason is Reason.INVALID_RESPONSE


def test_the_bars_are_not_trusted_to_be_in_order() -> None:
    rows = [row(date(2026, 12, 17), "2"), row(date(2026, 12, 16), "1")]

    result = parse(answer(rows))

    assert (result.as_of, result.close) == (date(2026, 12, 17), Decimal(2))


def test_a_fractional_volume_is_rounded_half_up_and_a_missing_one_is_left_out() -> None:
    rows = [
        row(date(2026, 12, 15), v=1500.5),
        row(date(2026, 12, 16), v=1500.4),
        row(date(2026, 12, 17), v=2500),
        row(date(2026, 12, 18), v=None),
    ]

    result = parse(answer(rows))

    assert result.reason is None
    assert [bar.volume for bar in result.bars] == [1501, 1500, 2500, None]


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "null",
        "[]",
        {"status": "ERROR", "results": [row(date(2026, 12, 17))]},
        {"results": [row(date(2026, 12, 17))]},
        {"status": "OK"},
        {"status": "OK", "results": []},
        {"status": "OK", "resultsCount": 0},
        {"status": "OK", "results": [1]},
        {"status": "OK", "results": [{"c": 1}]},
        {"status": "OK", "results": [{"t": 1.5, "c": 1}]},
        {"status": "OK", "results": [{"t": "1", "c": 1}]},
        {"status": "OK", "results": [{"t": -1, "c": 1}]},
        {"status": "OK", "results": [{"t": 10**30, "c": 1}]},
        {"status": "OK", "results": [row(date(2026, 12, 17), "0")]},
        {"status": "OK", "results": [row(date(2026, 12, 17), "-1")]},
        {"status": "OK", "results": [{"t": milliseconds(date(2026, 12, 17))}]},
        {"status": "OK", "results": [row(date(2026, 12, 17), h=0)]},
        {"status": "OK", "results": [row(date(2026, 12, 17), h=5, l=11)]},
    ],
)
def test_an_answer_that_is_not_as_expected_is_invalid_and_holds_no_value(
    body: object,
) -> None:
    result = parse(body)

    assert result == PriceResult(reason=Reason.INVALID_RESPONSE)


def test_the_delayed_status_is_accepted() -> None:
    result = parse(answer([row(date(2026, 12, 17))], status="DELAYED"))

    assert result.reason is None


def test_a_listing_in_another_currency_is_a_currency_mismatch() -> None:
    _, result = price("bars_raw_split", listing_currency="EUR")

    assert (result.reason, result.close) == (Reason.CURRENCY_MISMATCH, None)


def test_an_override_symbol_has_no_listing_so_the_currency_is_the_instruments() -> None:
    _, result = price("bars_raw_split", listing_currency=None)

    assert (result.currency, result.note) == ("USD", Note.CURRENCY_FROM_OVERRIDE)


def test_the_split_request_asks_for_the_list_of_the_ticker() -> None:
    request = prices.splits("SYN", date(2000, 1, 1))

    assert request.path == "/v3/reference/splits"
    assert dict(request.parameters) == {"ticker": "SYN", "limit": "1000"}


def test_the_split_list_gives_each_event_with_new_and_old_shares() -> None:
    transport = replay(ADAPTER, "splits_list")
    sent = fetch(transport, prices.splits("SYN", date(2000, 1, 1)))
    assert_requests_are_clean(transport)
    assert sent.response is not None

    result = prices.parse_splits(sent.response)

    assert result.reason is None
    # A reverse split 1 for 60 has new 1 and old 60; a forward 4 for 1 has new 4, old 1
    assert result.events == (
        SplitEvent(date(2024, 6, 10), Decimal(4), Decimal(1)),
        SplitEvent(date(2026, 12, 17), Decimal(1), Decimal(60)),
    )


def test_an_empty_split_list_is_an_answer() -> None:
    result = prices.parse_splits(Response(200, {}, '{"status":"OK","results":[]}'))

    assert (result.events, result.reason) == ((), None)


def test_a_split_list_with_a_next_page_is_refused_and_never_followed() -> None:
    transport = replay(ADAPTER, "splits_next_url")
    sent = fetch(transport, prices.splits("SYN", date(2000, 1, 1)))
    assert sent.response is not None

    result = prices.parse_splits(sent.response)

    assert (result.events, result.reason) == ((), Reason.INVALID_RESPONSE)
    assert len(transport.received) == 1  # only the one request


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        '{"status":"OK"}',
        '{"status":"ERROR","results":[]}',
        '{"status":"OK","results":[1]}',
        '{"status":"OK","results":[{"execution_date":"2026-12-17","split_to":1}]}',
        '{"status":"OK","results":[{"execution_date":"x","split_to":1,"split_from":2}]}',
        '{"status":"OK","results":[{"execution_date":"2026-12-17","split_to":0,"split_from":2}]}',
        (
            '{"status":"OK","results":['
            '{"execution_date":"2026-12-17","split_to":1,"split_from":2},'
            '{"execution_date":"2026-12-17","split_to":1,"split_from":3}]}'
        ),
    ],
)
def test_a_split_list_that_is_not_as_expected_is_invalid(body: str) -> None:
    result = prices.parse_splits(Response(200, {}, body))

    assert (result.events, result.reason) == ((), Reason.INVALID_RESPONSE)


def test_a_403_is_unauthorised_and_is_not_tried_again() -> None:
    sent, result = price("error_403")

    assert (sent.reason, sent.attempts) == (Reason.UNAUTHORISED, 1)
    assert result == PriceResult()


def send_status(code: int, body: str = "") -> SendResult:
    from agentic_investment_research.application.market.market_requests import (
        send_with_retries,
    )
    from agentic_investment_research.infrastructure.clock import FrozenClock
    from tests.support.market_data_fakes import (
        FakeBudget,
        FakeTransport,
        RecordingSleeper,
    )

    return send_with_retries(
        transport=FakeTransport([Response(code, {}, body)]),
        request=prices.latest("SYN", INSTRUMENT, TODAY, FIRST),
        budget=FakeBudget(),
        sleeper=RecordingSleeper(),
        clock=FrozenClock(datetime(2026, 12, 18, 14, tzinfo=UTC)),
        limit=settings().rate_limit,
        max_retries=3,
        timeout_seconds=15,
    )


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (401, Reason.UNAUTHORISED),
        (403, Reason.UNAUTHORISED),
        (404, Reason.NOT_FOUND),
        (429, Reason.RATE_LIMIT),
    ],
)
def test_these_statuses_end_the_request_without_a_retry(
    code: int, reason: Reason
) -> None:
    sent = send_status(code)

    assert (sent.reason, sent.attempts) == (reason, 1)


def test_the_recordings_hold_no_key_and_only_made_up_values() -> None:
    folders = sorted((PROVIDERS / ADAPTER).iterdir())
    assert len(folders) >= 9
    for each in folders:
        for file in each.glob("*.json"):
            text = file.read_text(encoding="utf-8").lower()
            document = json.loads(text)
            assert document["synthetic"] is True
            assert "apikey" not in text
            assert "api_key" not in text


def test_the_adapter_never_holds_or_shows_a_key() -> None:
    text = repr(prices) + repr(prices.descriptor) + repr(prices.search(ISIN))

    assert "apiKey".lower() not in text.lower()
    assert isinstance(prices.search(ISIN), ProviderRequest)
