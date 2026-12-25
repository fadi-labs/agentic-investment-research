"""Nothing private reaches a log record or a span from the structure step (spec 021,
REQ-015).

A distinctive ISIN, name, symbol and prices are seeded, then an update and a failed
update run, and the swing dates, prices, bands and labels that were stored are looked for
in every record and span. The event holds only a provider, counts and a duration.
"""

import json
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    SwingPoint,
)
from agentic_investment_research.infrastructure.telemetry.logs import start_logging
from tests.support.market_data_fakes import FakeStructureStore, ok
from tests.support.market_data_harness import BANK, World, good_answers, instrument

Documented = dict[str, dict[str, Any]]
SEEDED = {
    "isin": "DK0000000019",
    "name": "Plantedname Holdings A/S",
    "symbol": "PLANTSYM.CO",
}
# An uptrend whose lows, 701.0001 and 701.0002 among them, form zones
PATH = [
    "711.0001",
    "716.0001",
    "721.0001",
    "716.0001",
    "701.0001",
    "731.0001",
    "741.0001",
    "731.0001",
    "711.0007",
    "721.0007",
    "731.0009",
]
ALLOWED = {
    "provider",
    "computed",
    "unavailable",
    "already_stored",
    "failed",
    "duration_ms",
}
STANDARD = {
    *vars(logging.LogRecord("n", 10, "p", 1, "m", None, None)),
    "message",
    "asctime",
}
LABELS = (
    "higher_high",
    "higher_low",
    "lower_high",
    "lower_low",
    "equal_high",
    "equal_low",
    "uptrend",
    "downtrend",
    "undetermined",
    "support",
    "resistance",
    "at_price",
    "strong",
)


def days(count: int) -> list[date]:
    found: list[date] = []
    current = date(2026, 12, 10)
    while len(found) < count:
        if current.weekday() < 5:
            found.append(current)
        current -= timedelta(days=1)
    return found[::-1]


# The same path, then a fall through the zone of the lows (spec 032): the close 690.0001
# is under 701.0001 * 0.99 = 693.99, a break, and the lows that count come before it
BROKEN = [*PATH, "690.0001", "700.0001", "720.0001"]


def answers_for(path: list[str]) -> Callable[[ProviderRequest], Response]:
    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            rows = [
                f'{{"date":"{day.isoformat()}","close":{price},"high":{price},'
                f'"low":{price},"volume":1000}}'
                for day, price in zip(days(len(path)), path, strict=True)
            ]
            return ok("[" + ",".join(rows) + "]")
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok("[]")
        return good_answers(request)

    return answers


def world(documented: Documented, path: list[str] | None = None, **more: Any) -> World:
    return World(
        documented,
        inputs=[instrument(BANK, name=SEEDED["name"])],
        answers=answers_for(path or PATH),
        # Short windows, so that rejections are known on a path of 11 sessions
        technicals__structure__zones__strong__min_gap_sessions=1,
        technicals__structure__zones__strong__rejection_sessions=2,
        technicals__structure__zones__strong__atr_sessions=3,
        instrument_overrides__instruments=[
            {"match": {"isin": SEEDED["isin"]}, "symbols": {"eodhd": SEEDED["symbol"]}}
        ],
        technicals__use_adjusted_prices=True,
        technicals__structure__min_sessions=5,
        technicals__structure__swing__left_bars=2,
        technicals__structure__swing__right_bars=2,
        **more,
    )


def assessed(zone: PriceZone) -> set[str]:
    """What the assessment of a zone says (spec 032, REQ-013): the break date, the
    sessions that count, the rejections and the reasons."""
    found = zone.assessment
    assert found is not None
    values = {each.value for each in found.reasons}
    if found.last_break is not None:
        values |= {found.last_break.isoformat(), repr(found.last_break)}
    for each in found.counted:
        values |= {each.session.isoformat(), repr(each.session)}
        # A short number, such as 8, is also a count in the event: only the long ones
        # can be looked for
        if each.rejection is not None and len(str(each.rejection)) >= 5:
            values |= {str(each.rejection), format(each.rejection, "f")}
    return values


def secrets(w: World, path: list[str] = PATH) -> set[str]:
    """Everything private that the step knows: identifiers, prices and, from what it
    stored, the dates of swings, the bands and the labels."""
    found = {*SEEDED.values(), *path, *LABELS}
    for row in w.structure_store.results:
        content = row.result.content
        if isinstance(content, MarketState):
            found |= {each.isoformat() for each in content.sessions}
        elif content is not None:
            for each in content:
                points = [each] if isinstance(each, SwingPoint) else each.touches
                if isinstance(each, PriceZone):
                    found |= {str(each.bottom), str(each.top)}
                    found |= assessed(each)
                for point in points:
                    found |= {
                        point.session.isoformat(),
                        repr(point.session),
                        str(point.price),
                    }
    return found


def check(records: list[logging.LogRecord], spans: str, hidden: set[str]) -> None:
    events = [r for r in records if r.getMessage() == "structure_computed"]
    assert events
    for record in events:
        extras = set(vars(record)) - STANDARD
        assert extras == ALLOWED, extras
        assert all(type(vars(record)[name]) in (int, str) for name in extras)
        text = json.dumps({name: str(vars(record)[name]) for name in extras})
        for value in hidden:
            assert value not in text
    for value in hidden:
        assert value not in spans


def written(capsys: pytest.CaptureFixture[str], hidden: set[str]) -> list[Any]:
    """The lines that the shipped log handler wrote, none of which holds a private
    value. The time of a line is when the test runs, so it is not looked at."""
    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert any(line["event"] == "structure_computed" for line in lines)
    for line in lines:
        text = json.dumps({k: v for k, v in line.items() if k != "timestamp"})
        for value in hidden:
            assert value not in text, line["event"]
    return lines


def run_traced(w: World) -> str:
    """Run an update inside a span and give the spans as text."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("test").start_as_current_span("command"):
        w.run()
    return "".join(span.to_json() for span in exporter.get_finished_spans())


def test_an_update_logs_counts_only(
    documented: Documented,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    restored_process: None,
) -> None:
    w = world(documented)
    start_logging(w.settings.logging, "test-run")
    logging.getLogger().addHandler(caplog.handler)  # removed by `start_logging`

    with caplog.at_level(logging.DEBUG):
        spans = run_traced(w)

    hidden = secrets(w)
    assert w.structure_store.results and "741.0001" in hidden  # something to look for
    # and the words of the strength rule: reasons, and a rejection. At the touch of
    # 711.0007 the true ranges of the 3 sessions before are 30, 10 and 10, and the
    # best close of the 2 after is 731.0009: 20.0002 * 3 / 50 = 1.200012
    assert hidden & {"too_few_touches", "rejection_unknown", "weak_rejection"}
    assert "1.200012" in hidden
    check(caplog.records, spans, hidden)
    written(capsys, hidden)
    (event,) = [r for r in caplog.records if r.getMessage() == "structure_computed"]
    assert (event.provider, event.computed, event.failed) == ("eodhd", 3, 0)  # type: ignore[attr-defined]


def test_a_failed_update_logs_no_private_value(
    documented: Documented,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    restored_process: None,
) -> None:
    class Failing(FakeStructureStore):
        def add_structure_results(self, found: Any) -> int:
            self.results.extend(found)
            raise RuntimeError(f"cannot store {[each.result for each in found]}")

    w = world(documented, structure_store=Failing())
    start_logging(w.settings.logging, "test-run")
    logging.getLogger().addHandler(caplog.handler)  # removed by `start_logging`

    with caplog.at_level(logging.DEBUG):
        spans = run_traced(w)

    hidden = secrets(w)
    assert "741.0001" in hidden
    check(caplog.records, spans, hidden)
    lines = written(capsys, hidden)
    (error,) = [line for line in lines if line["level"] == "ERROR"]
    assert error["error_type"] == "RuntimeError"
    (event,) = [r for r in caplog.records if r.getMessage() == "structure_computed"]
    assert event.failed == 1  # type: ignore[attr-defined]


def test_a_break_date_and_a_rejection_are_never_logged(
    documented: Documented,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    restored_process: None,
) -> None:
    # REQ-013: the series has a break, and the lows before it have known rejections
    w = world(documented, BROKEN)
    start_logging(w.settings.logging, "test-run")
    logging.getLogger().addHandler(caplog.handler)  # removed by `start_logging`

    with caplog.at_level(logging.DEBUG):
        spans = run_traced(w)

    hidden = secrets(w, BROKEN)
    zones = [
        zone
        for row in w.structure_store.results
        for zone in (row.result.content if row.result.kind == "zones" else ())  # type: ignore[union-attr]
        if isinstance(zone, PriceZone)
    ]
    assert any(zone.assessment and zone.assessment.last_break for zone in zones)
    # something of each kind to look for: a rejection that is too short is not in `hidden`
    assert any(
        each.rejection is not None and str(each.rejection) in hidden
        for zone in zones
        if zone.assessment
        for each in zone.assessment.counted
    )
    check(caplog.records, spans, hidden)
    written(capsys, hidden)
