"""Nothing private reaches a log record from the history pass or the indicator step
(spec 013, REQ-021, SC-010).

A distinctive ISIN, name, symbol, price, volume and split ratio are seeded, then an
update and a failed update run, and the indicator values that were stored are looked
for in every record. The events hold only a provider, counts and a duration.
"""

import logging
from datetime import date, timedelta
from typing import Any

import pytest

from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from tests.support.market_data_fakes import ok, status
from tests.support.market_data_harness import BANK, World, good_answers, instrument

Documented = dict[str, dict[str, Any]]
SEEDED = {
    "isin": "DK0000000019",
    "name": "Plantedname Holdings A/S",
    "symbol": "PLANTSYM.CO",
    "price": "777.7777",
    "volume": "4242424",
    "ratio": "7.123",
}
HISTORY_ALLOWED = {
    "provider",
    "backfilled",
    "extended",
    "pending",
    "failed",
    "split_lists",
    "splits_signalled",
    "requests",
    "duration_ms",
}
INDICATORS_ALLOWED = {"computed", "unavailable", "already_stored", "duration_ms"}
STANDARD = {
    *vars(logging.LogRecord("n", 10, "p", 1, "m", None, None)),
    "message",
    "asctime",
}
EVENTS = {"price_history_updated", "indicators_computed"}


def window(count: int = 60) -> str:
    days: list[date] = []
    current = date(2026, 12, 10)
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    rows = [
        f'{{"date":"{each.isoformat()}","close":{SEEDED["price"]},'
        f'"high":{SEEDED["price"]},"low":{SEEDED["price"]},'
        f'"volume":{SEEDED["volume"]}}}'
        for each in days
    ]
    return "[" + ",".join(rows) + "]"


def answers(request: ProviderRequest) -> Response:
    if request.provider == "eodhd" and request.path.startswith("/eod/"):
        return ok(window())
    if request.provider == "eodhd" and request.path.startswith("/splits/"):
        return ok(f'[{{"date":"2026-11-02","split":"{SEEDED["ratio"]}/3.0"}}]')
    return good_answers(request)


def world(documented: Documented, **more: Any) -> World:
    return World(
        documented,
        inputs=[instrument(BANK, name=SEEDED["name"])],
        instrument_overrides__instruments=[
            {"match": {"isin": SEEDED["isin"]}, "symbols": {"eodhd": SEEDED["symbol"]}}
        ],
        technicals__use_adjusted_prices=True,
        **more,
    )


def records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() in EVENTS]


def check(caplog: pytest.LogCaptureFixture, w: World) -> None:
    found = records(caplog)
    assert {r.getMessage() for r in found} == EVENTS
    secrets = [
        *SEEDED.values(),
        # Short values such as 1 or 100 are in any record by chance
        *(
            str(row.result.value)
            for row in w.history_store.indicators
            if row.result.value is not None and len(str(row.result.value)) >= 6
        ),
    ]
    for record in found:
        extras = set(vars(record)) - STANDARD
        allowed = (
            HISTORY_ALLOWED
            if record.getMessage() == "price_history_updated"
            else INDICATORS_ALLOWED
        )
        assert extras <= allowed, extras
        assert all(type(vars(record)[name]) in (int, str) for name in extras)
        text = f"{record.getMessage()} {vars(record)} {record.exc_info}"
        for value in secrets:
            assert value not in text


def test_an_update_logs_counts_only(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    w = world(documented, answers=answers)

    with caplog.at_level(logging.DEBUG):
        w.run()

    assert w.history_store.indicators  # there is something to look for
    check(caplog, w)
    history = next(
        r for r in caplog.records if r.getMessage() == "price_history_updated"
    )
    assert (history.provider, history.backfilled, history.split_lists) == (  # type: ignore[attr-defined]
        "eodhd",
        1,
        1,
    )
    indicators = next(
        r for r in caplog.records if r.getMessage() == "indicators_computed"
    )
    assert indicators.computed + indicators.unavailable == 14  # type: ignore[attr-defined]


def test_a_failed_update_logs_no_body_symbol_price_or_volume(
    documented: Documented, caplog: pytest.LogCaptureFixture
) -> None:
    def failing(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return status(500, f"error for {SEEDED['symbol']} {SEEDED['price']}")
        return good_answers(request)

    w = world(documented, answers=failing)

    with caplog.at_level(logging.DEBUG):
        w.run()

    check(caplog, w)
    assert SEEDED["symbol"] not in caplog.text
    history = next(
        r for r in caplog.records if r.getMessage() == "price_history_updated"
    )
    assert history.failed == 1  # type: ignore[attr-defined]
