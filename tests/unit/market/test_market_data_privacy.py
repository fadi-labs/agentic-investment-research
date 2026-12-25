"""Nothing private reaches a log record, a span or an error text (spec 012, SC-011, REQ-026).

A distinctive ISIN, name, symbol, price, path and key are seeded, then an update, a
failed update and a settings error run. The market data events hold only a provider, an
attempt, an outcome, a reason, counts and durations.
"""

import logging
from datetime import timedelta
from typing import Any

import pytest

from agentic_investment_research.application.settings.settings import SettingsError
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportFailed,
)
from agentic_investment_research.interfaces.composition import _check_calendars
from tests.support.market_data_fakes import ok, status
from tests.support.market_data_harness import (
    BANK,
    World,
    eod_body,
    good_answers,
    instrument,
)

Documented = dict[str, dict[str, Any]]
SEEDED = {
    "isin": "DK0000000019",
    "name": "Plantedname Holdings A/S",
    "symbol": "PLANTSYM.CO",
    "price": "777.7777",
    "key": "key-for-eodhd",
}
ALLOWED = {
    "provider",
    "attempt",
    "outcome",
    "reason",
    "fetched",
    "unchanged",
    "not_fetched",
    "failed",
    "requests",
    "waited_ms",
    "duration_ms",
}
STANDARD = {
    *vars(logging.LogRecord("n", 10, "p", 1, "m", None, None)),
    "message",
    "asctime",
}
EVENTS = {"market_data_updated", "market_data_request"}


def planted(**more: Any) -> dict[str, Any]:
    return {
        "instrument_overrides__instruments": [
            {"match": {"isin": SEEDED["isin"]}, "symbols": {"eodhd": SEEDED["symbol"]}}
        ],
        **more,
    }


def seeded_bank() -> Any:
    return instrument(BANK, name=SEEDED["name"])


def records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() in EVENTS]


def everything(record: logging.LogRecord) -> str:
    extras = {k: v for k, v in vars(record).items() if k not in STANDARD}
    return f"{record.getMessage()} {extras} {record.exc_info}"


def check(caplog: pytest.LogCaptureFixture) -> None:
    found = records(caplog)
    assert found
    for record in found:
        extras = set(vars(record)) - STANDARD
        assert extras <= ALLOWED, extras
        text = everything(record)
        for value in SEEDED.values():
            assert value not in text


def test_a_normal_update_logs_counts_and_outcomes_only(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    w = World(documented, inputs=[seeded_bank()], **planted())

    with caplog.at_level(logging.DEBUG):
        w.run()

    check(caplog)
    assert {r.getMessage() for r in records(caplog)} == EVENTS - {"market_data_request"}


def test_a_failed_update_logs_no_body_symbol_or_key(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return status(
                500, f"error for {SEEDED['symbol']} {SEEDED['key']} {SEEDED['price']}"
            )
        return good_answers(request)

    w = World(documented, inputs=[seeded_bank()], answers=answers, **planted())

    with caplog.at_level(logging.DEBUG):
        summary = w.run()

    assert summary.sources["eodhd"].failed == 1
    check(caplog)
    assert SEEDED["symbol"] not in caplog.text
    assert SEEDED["key"] not in caplog.text


def test_a_connection_failure_never_carries_a_planted_address_or_value(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    def answers(request: ProviderRequest) -> Response:
        raise TransportFailed("down")

    w = World(documented, inputs=[seeded_bank()], answers=answers, **planted())

    with caplog.at_level(logging.DEBUG):
        w.run()

    check(caplog)


def test_a_stored_price_is_not_in_any_record(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return ok(eod_body(SEEDED["price"]))
        return good_answers(request)

    w = World(documented, inputs=[seeded_bank()], answers=answers, **planted())

    with caplog.at_level(logging.DEBUG):
        w.run()
        w.clock.advance(timedelta(days=2))
        w.run()

    check(caplog)
    assert SEEDED["price"] not in caplog.text


def test_a_calendar_error_names_the_setting_and_the_market_never_a_value(
    documented: Documented,
) -> None:
    w = World(documented)
    settings = w.settings.model_copy(
        update={
            "markets": w.settings.markets.model_copy(
                update={"exchange_calendars": {"XCSE": SEEDED["name"]}}
            ),
            "providers": w.settings.providers.model_copy(
                update={"fx_calendar": SEEDED["symbol"]}
            ),
        }
    )

    with pytest.raises(SettingsError) as raised:
        _check_calendars(settings)

    text = str(raised.value)
    assert "markets.exchange_calendars.XCSE" in text
    assert "providers.fx_calendar" in text
    for value in SEEDED.values():
        assert value not in text


def test_the_request_observer_logs_provider_attempt_outcome_reason_and_duration(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from agentic_investment_research.domain.market.market_data import Reason
    from agentic_investment_research.infrastructure.market_data.observer import (
        LoggingRequestObserver,
    )

    observer = LoggingRequestObserver()

    with caplog.at_level(logging.DEBUG):
        observer.request_finished("eodhd", 2, "failed", Reason.TIMEOUT, 15)
        observer.request_finished("eodhd", 1, "ok", None, 3)

    failed, fine = records(caplog)
    assert set(vars(failed)) - STANDARD == ALLOWED & {
        "provider",
        "attempt",
        "outcome",
        "reason",
        "duration_ms",
    }
    assert (failed.reason, failed.attempt, fine.outcome) == ("timeout", 2, "ok")  # type: ignore[attr-defined]
    assert not hasattr(fine, "reason")
