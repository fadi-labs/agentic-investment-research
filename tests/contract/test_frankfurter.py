"""The Frankfurter adapter on synthetic recordings, with the network guard on (REQ-027).

The rates are made up.
"""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.application.market.market_data import (
    RateResult,
    RateSeriesResult,
)
from agentic_investment_research.application.market.market_requests import (
    SendResult,
)
from agentic_investment_research.application.transport import Response
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.market_data.frankfurter import (
    FrankfurterRates,
)
from tests.support.market_data_contract import (
    assert_requests_are_clean,
    fetch,
    replay,
    settings,
)
from tests.support.market_data_fakes import RecordingSleeper

ADAPTER = "frankfurter"
TODAY = date(2026, 12, 11)
rates = FrankfurterRates(settings())


def rate(scenario: str, base: str = "USD") -> tuple[SendResult, RateResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, rates.latest(base, "DKK"))
    assert_requests_are_clean(transport)
    if sent.response is None:
        return sent, RateResult()
    return sent, rates.parse_latest(sent.response, base, "DKK", TODAY)


def test_the_descriptor_declares_no_markets_and_its_limit() -> None:
    descriptor = rates.descriptor

    assert descriptor.name == "frankfurter"
    assert descriptor.markets == frozenset()
    assert descriptor.freshness == "end_of_day"


def test_the_request_names_the_currency_and_the_base_currency_and_no_key() -> None:
    request = rates.latest("USD", "DKK")

    assert (request.provider, request.method, request.path) == (
        "frankfurter",
        "GET",
        "/latest",
    )
    assert dict(request.parameters) == {"base": "USD", "symbols": "DKK"}


def test_the_rate_stays_exactly_as_written() -> None:
    # US2-AS3: no rounding and no float
    sent, result = rate("usd-ok")

    assert sent.attempts == 1
    assert result.rate == Decimal("6.8123")
    assert str(result.rate) == "6.8123"
    assert (result.as_of, result.reason) == (date(2026, 12, 10), None)


def test_each_currency_has_its_own_request_and_its_own_answer() -> None:
    _, usd = rate("usd-ok")
    _, eur = rate("eur-ok", base="EUR")

    assert (usd.rate, eur.rate) == (Decimal("6.8123"), Decimal("7.4693"))


def test_a_timeout_on_every_attempt_is_a_timeout_after_four_attempts() -> None:
    sleeper = RecordingSleeper()

    sent = fetch(replay(ADAPTER, "timeout"), rates.latest("USD", "DKK"), sleeper)

    assert (sent.reason, sent.attempts, sent.response) == (Reason.TIMEOUT, 4, None)
    assert sleeper.waits == [1, 2, 4]


def test_a_server_error_then_a_valid_answer_sends_two_requests() -> None:
    sent, result = rate("500-then-ok")

    assert sent.attempts == 2
    assert result.rate == Decimal("6.8123")


def test_a_malformed_answer_is_invalid_and_holds_no_value() -> None:
    _, result = rate("malformed")

    assert (result.reason, result.rate, result.as_of) == (
        Reason.INVALID_RESPONSE,
        None,
        None,
    )


@pytest.mark.parametrize(
    "body",
    [
        # Another base
        '{"base":"EUR","date":"2026-12-10","rates":{"DKK":7.46}}',
        # The quote is missing, and another is not used in its place
        '{"base":"USD","date":"2026-12-10","rates":{"SEK":10.5}}',
        '{"base":"USD","date":"2026-12-10","rates":{}}',
        '{"base":"USD","date":"2026-12-10","rates":{"DKK":0}}',
        '{"base":"USD","date":"2026-12-10","rates":{"DKK":-6.8}}',
        '{"base":"USD","date":"2026-12-10","rates":{"DKK":"abc"}}',
        '{"base":"USD","date":"2026-12-10","rates":{"DKK":null}}',
        '{"base":"USD","date":"2026-12-10","rates":{"DKK":true}}',
        '{"base":"USD","date":"2026-12-10","rates":[6.8]}',
        # A date after today
        '{"base":"USD","date":"2026-12-12","rates":{"DKK":6.8}}',
        '{"base":"USD","date":"12/10/2026","rates":{"DKK":6.8}}',
        '{"base":"USD","rates":{"DKK":6.8}}',
        "[]",
        "null",
    ],
)
def test_a_wrong_base_a_missing_or_bad_rate_or_a_future_date_is_invalid(
    body: str,
) -> None:
    result = rates.parse_latest(Response(200, {}, body), "USD", "DKK", TODAY)

    assert result.reason is Reason.INVALID_RESPONSE
    assert result.rate is None


def test_extra_fields_and_other_quotes_are_ignored() -> None:
    body = (
        '{"amount":1.0,"base":"USD","date":"2026-12-11","rates":{"DKK":6.81,"SEK":10.5},'
        '"other":1}'
    )

    result = rates.parse_latest(Response(200, {}, body), "USD", "DKK", TODAY)

    assert (result.rate, result.as_of) == (Decimal("6.81"), date(2026, 12, 11))


# The history of a year (spec 034, contracts/provider.md)


def history(
    scenario: str, first: date, last: date
) -> tuple[SendResult, RateSeriesResult]:
    transport = replay(ADAPTER, scenario)
    sent = fetch(transport, rates.history("USD", "DKK", first, last))
    assert_requests_are_clean(transport)
    assert sent.response is not None
    return sent, rates.parse_history(sent.response, "USD", "DKK", first, last, TODAY)


def test_the_history_request_names_the_currencies_and_the_range_only() -> None:
    request = rates.history("USD", "DKK", date(2025, 1, 1), date(2025, 12, 31))

    assert (request.provider, request.method, request.path) == (
        "frankfurter",
        "GET",
        "/2025-01-01..2025-12-31",
    )
    assert dict(request.parameters) == {"base": "USD", "symbols": "DKK"}


def test_a_full_year_keeps_every_rate_and_the_publication_day_before_it() -> None:
    _, result = history("history-year", date(2025, 1, 1), date(2025, 12, 31))

    assert result.reason is None
    assert result.rates == (
        (date(2024, 12, 31), Decimal("7.1786")),
        (date(2025, 1, 2), Decimal("7.2263")),
        (date(2025, 12, 31), Decimal("6.3571")),
    )


def test_a_current_year_is_read_as_far_as_it_goes() -> None:
    _, result = history("history-current", date(2026, 1, 1), TODAY)

    assert result.reason is None
    assert result.rates[-1] == (date(2026, 12, 10), Decimal("6.8123"))


def _series(rows: str, base: str = "USD") -> str:
    return f'{{"base":"{base}","rates":{rows}}}'


def parsed(body: str) -> RateSeriesResult:
    return rates.parse_history(
        Response(200, {}, body),
        "USD",
        "DKK",
        date(2026, 1, 1),
        date(2026, 12, 31),
        TODAY,
    )


def test_a_first_date_14_days_before_the_range_is_accepted() -> None:
    result = parsed(_series('{"2025-12-18":{"DKK":6.8}}'))

    assert result.rates == ((date(2025, 12, 18), Decimal("6.8")),)


@pytest.mark.parametrize(
    "body",
    [
        _series('{"2026-01-02":{"DKK":6.8}}', base="EUR"),
        _series('{"2026-01-02":{"DKK":0}}'),
        _series('{"2026-01-02":{"DKK":-6.8}}'),
        _series('{"2026-01-02":{"DKK":6.8},"2026-01-05":{"SEK":10}}'),
        _series('{"2026-12-12":{"DKK":6.8}}'),  # after today
        _series('{"2027-01-04":{"DKK":6.8}}'),  # after the range
        _series('{"2025-12-17":{"DKK":6.8}}'),  # 15 days before it
        _series('{"2026-1-2":{"DKK":6.8}}'),
        _series("{}"),
        _series("[]"),
        "not json",
        "[]",
    ],
)
def test_one_bad_row_or_answer_stores_nothing(body: str) -> None:
    result = parsed(body)

    assert (result.reason, result.rates) == (Reason.INVALID_RESPONSE, ())
