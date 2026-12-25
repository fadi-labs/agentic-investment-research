"""No prompt, answer, refusal, tool argument, token or key outside the result (spec 023,
T017; US5-AS6, US1-AS5, SC-003).

Calls of every outcome run through the framework client, the guard and the transports.
Then every stored row, captured log record, trace attribute, exception message and
`repr` is searched for the seeded markers. The answer text is the one place a marker may
appear: in the returned result, never in what is stored or logged.
"""

import asyncio
import copy
import dataclasses
import logging
from typing import Any

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from agentic_investment_research.application.models.model_calls import CallResult
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.models.transport import (
    HttpModelTransport,
)
from tests.support.model_fakes import (
    FakeCallStore,
    Scripted,
    make_rig,
    settings_from,
)
from tests.support.model_privacy_cases import (
    CASES,
    KEY,
    MARKERS,
    TOKEN,
    Case,
    http_response,
    request,
)
from tests.support.secrets import FAKE_SECRETS

Values = dict[str, dict[str, Any]]
ENDPOINT = FAKE_SECRETS["AIR_MODELS__ENDPOINT"]


def configured(documented: Values) -> Values:
    values = copy.deepcopy(documented)
    values["models"].update(
        {
            "endpoint": ENDPOINT,
            "client_id": FAKE_SECRETS["AIR_MODELS__CLIENT_ID"],
            "tenant_id": FAKE_SECRETS["AIR_MODELS__TENANT_ID"],
            "certificate_path": FAKE_SECRETS["AIR_MODELS__CERTIFICATE_PATH"],
            "max_retries": 0,
        }
    )
    return values


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    return exporter


def everything_but_the_answer(
    result: CallResult,
    store: FakeCallStore,
    caplog: pytest.LogCaptureFixture,
    spans: InMemorySpanExporter,
) -> str:
    """All that may not hold a marker, as one text."""
    shown = [
        repr(result),
        str(dataclasses.replace(result, text=None)),
        repr(vars(dataclasses.replace(result, text=None))),
        repr(store.records),
        repr(store.runs),
    ]
    for record in caplog.records:
        shown.append(record.getMessage())
        shown.append(repr(vars(record)))
    for span in spans.get_finished_spans():
        shown.append(repr(dict(span.attributes or {})))
        shown.append(span.name)
    return "\n".join(shown)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_no_marker_is_stored_logged_or_traced(
    documented: Values,
    case: Case,
    caplog: pytest.LogCaptureFixture,
    spans: InMemorySpanExporter,
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    settings = settings_from(configured(documented))
    rig = make_rig(settings, Scripted(list(case.script)))
    client = FrameworkModelClient(settings, rig.guard, ENDPOINT)

    result = asyncio.run(client.call(rig.context(), request()))

    searched = everything_but_the_answer(result, rig.store, caplog, spans)
    for marker in MARKERS:
        assert marker not in searched, f"{case.name}: {marker[:12]} found"
    assert len(rig.store.records) == 1
    # What the secret settings hold is not in it either
    for name, value in FAKE_SECRETS.items():
        if name.startswith("AIR_MODELS__"):
            assert value[8:] not in searched.replace(ENDPOINT, "")


def test_the_prompt_reaches_the_transport_and_nothing_else_does(
    documented: Values,
) -> None:
    transport = Scripted(list(CASES[0].script))
    settings = settings_from(configured(documented))
    rig = make_rig(settings, transport)

    asyncio.run(
        FrameworkModelClient(settings, rig.guard, ENDPOINT).call(
            rig.context(), request()
        )
    )

    (sent,) = transport.received
    text = repr(sent)
    assert "PromptMarker" in text  # the model must get it
    assert TOKEN not in text and KEY not in text


def test_the_answer_text_is_returned_and_only_there(documented: Values) -> None:
    case = CASES[0]
    settings = settings_from(configured(documented))
    rig = make_rig(settings, Scripted(list(case.script)))

    result = asyncio.run(
        FrameworkModelClient(settings, rig.guard, ENDPOINT).call(
            rig.context(), request()
        )
    )

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.text is not None and "AnswerMarker" in result.text
    assert "AnswerMarker" not in repr(result)
    assert "AnswerMarker" not in repr(rig.store.records)


def test_an_error_raised_by_a_programming_mistake_holds_no_marker(
    documented: Values,
) -> None:
    settings = settings_from(configured(documented))
    rig = make_rig(settings, Scripted(list(CASES[0].script)), open_run=False)
    client = FrameworkModelClient(settings, rig.guard, ENDPOINT)

    with pytest.raises(Exception) as raised:  # noqa: B017 - any error type
        asyncio.run(client.call(rig.context(), request()))

    assert not any(marker in str(raised.value) for marker in MARKERS)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_the_real_transport_leaks_no_token_into_logs_or_errors(
    documented: Values,
    case: Case,
    caplog: pytest.LogCaptureFixture,
    spans: InMemorySpanExporter,
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    seen: list[httpx.Request] = []

    def serve(sent: httpx.Request) -> httpx.Response:
        seen.append(sent)
        return http_response(case)

    class Tokens:
        def bearer(self) -> str:
            return TOKEN

    http = HttpModelTransport(ENDPOINT, Tokens(), httpx.MockTransport(serve))
    settings = settings_from(configured(documented))
    rig = make_rig(settings, http, with_tokens=False)

    result = asyncio.run(
        FrameworkModelClient(settings, rig.guard, ENDPOINT).call(
            rig.context(), request()
        )
    )

    searched = everything_but_the_answer(result, rig.store, caplog, spans)
    assert TOKEN not in searched
    for marker in MARKERS:
        assert marker not in searched, f"{case.name}: {marker[:12]} found"
    for sent in seen:
        names = {name.lower() for name in sent.headers}
        assert "api-key" not in names and KEY not in str(sent.headers)
        assert sent.headers["authorization"] == f"Bearer {TOKEN}"
