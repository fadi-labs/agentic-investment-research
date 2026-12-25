"""The replay clients serve recorded responses, and fail clearly without one."""

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.transport import (
    ModelRequest,
    ModelTransport,
    ProviderRequest,
    ProviderTransport,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.replay import (
    NoRecording,
    RecordingError,
    RecordingUsedUp,
    ReplayModelTransport,
    ReplayProviderTransport,
)
from tests.paths import TESTS
from tests.support.recordings_files import direct_copy

RECORDINGS = TESTS / "fixtures/synthetic/recordings"
PROVIDERS = RECORDINGS / "providers"
MODELS = RECORDINGS / "models"

TIME_SERIES = ProviderRequest(
    "twelvedata",
    "GET",
    "/time_series",
    {"symbol": "SYNTH", "interval": "1day", "outputsize": "2"},
)
RESEARCH_PROMPT: dict[str, Any] = {
    "model": "gpt-5-mini",
    "store": False,
    "max_output_tokens": 8000,
    "input": [
        {"role": "system", "content": "You research made-up events."},
        {"role": "user", "content": "Research the made-up event E1 for SYNTH."},
    ],
}
RESEARCH = ModelRequest("gpt-5-mini", RESEARCH_PROMPT)


def model_recording(json_request: dict[str, Any], responses: list[Any]) -> str:
    return json.dumps(
        {
            "format": 1,
            "synthetic": True,
            "kind": "model",
            "request": {"deployment": "synth", "json": json_request},
            "responses": responses,
        }
    )


@pytest.fixture
def providers(tmp_path_factory: pytest.TempPathFactory) -> ReplayProviderTransport:
    # The files directly in the folder: the scenario folders have their own clients
    return ReplayProviderTransport(
        direct_copy(PROVIDERS, tmp_path_factory.mktemp("recordings"))
    )


@pytest.fixture
def models(tmp_path_factory: pytest.TempPathFactory) -> ReplayModelTransport:
    return ReplayModelTransport(
        direct_copy(MODELS, tmp_path_factory.mktemp("recordings"))
    )


def test_provider_replays_status_headers_and_body(
    providers: ReplayProviderTransport,
) -> None:
    response = providers.send(TIME_SERIES)

    assert response.status == 200
    assert response.headers == {"content-type": "application/json"}
    assert response.body == (
        '{"meta":{"symbol":"SYNTH"},'
        '"values":[{"datetime":"2026-06-12","close":"101.25"}]}'
    )


def test_model_replays_the_responses_body(models: ReplayModelTransport) -> None:
    response = models.send(RESEARCH)

    assert response.status == 200
    assert response.headers == {
        "content-type": "application/json",
        "x-request-id": "synthetic-1",
    }
    assert json.loads(response.body) == {
        "id": "resp_synthetic_research_1",
        "object": "response",
        "status": "completed",
        "model": "gpt-5-mini",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Made-up finding: E1 is a synthetic event.",
                    }
                ],
            }
        ],
        "usage": {"input_tokens": 42, "output_tokens": 12, "total_tokens": 54},
    }
    assert response.body.startswith('{"id":"resp_synthetic_research_1","object":')


def test_reordered_parameters_and_keys_match(
    providers: ReplayProviderTransport, models: ReplayModelTransport
) -> None:
    reordered = ProviderRequest(
        "twelvedata",
        "GET",
        "/time_series",
        {"outputsize": "2", "symbol": "SYNTH", "interval": "1day"},
    )
    prompt = dict(reversed(RESEARCH_PROMPT.items()))
    prompt["input"] = [dict(reversed(each.items())) for each in prompt["input"]]

    assert providers.send(reordered).status == 200
    assert models.send(ModelRequest("gpt-5-mini", prompt)).status == 200


def test_same_request_twice_gets_the_single_response_both_times(
    providers: ReplayProviderTransport,
) -> None:
    first, second = providers.send(TIME_SERIES), providers.send(TIME_SERIES)

    assert first == second
    assert first.body.startswith('{"meta"')


def test_sequence_comes_back_in_recorded_order(tmp_path: Path) -> None:
    (tmp_path / "sequence.json").write_text(
        model_recording(
            {"input": "made up"},
            [
                {"status": 200, "body": "first"},
                {"status": 503, "body": "second"},
                {"status": 200, "body": "third"},
            ],
        ),
        encoding="utf-8",
    )
    client = ReplayModelTransport(tmp_path)
    request = ModelRequest("synth", {"input": "made up"})

    answers = [client.send(request) for _ in range(3)]

    assert [(each.status, each.body) for each in answers] == [
        (200, "first"),
        (503, "second"),
        (200, "third"),
    ]


def test_received_lists_every_request_in_order(
    providers: ReplayProviderTransport, models: ReplayModelTransport
) -> None:
    unknown = ProviderRequest("twelvedata", "GET", "/quote", {"symbol": "OTHER"})
    other_prompt = ModelRequest("gpt-5-mini", {"input": "not recorded"})

    providers.send(TIME_SERIES)
    with pytest.raises(NoRecording):
        providers.send(unknown)
    providers.send(TIME_SERIES)
    models.send(RESEARCH)
    with pytest.raises(NoRecording):
        models.send(other_prompt)

    assert providers.received == (TIME_SERIES, unknown, TIME_SERIES)
    assert models.received == (RESEARCH, other_prompt)


def test_clients_satisfy_their_ports(tmp_path: Path) -> None:
    provider: ProviderTransport = ReplayProviderTransport(
        direct_copy(PROVIDERS, tmp_path)
    )
    model: ModelTransport = ReplayModelTransport(direct_copy(MODELS, tmp_path))

    assert provider.send(TIME_SERIES).status == 200
    assert model.send(RESEARCH).status == 200


@pytest.mark.parametrize(
    ("client", "folder", "kind"),
    [
        (ReplayProviderTransport, MODELS, "model"),
        (ReplayModelTransport, PROVIDERS, "provider"),
    ],
)
def test_a_recording_of_the_other_kind_is_refused(
    client: type[ReplayProviderTransport | ReplayModelTransport],
    folder: Path,
    kind: str,
) -> None:
    with pytest.raises(RecordingError, match=f"is a {kind} recording; this client"):
        client(folder)


def fingerprint_of(message: str) -> str:
    match = re.fullmatch(r".* \(request ([0-9a-f]{12})\)", message)
    assert match, message
    return match[1]


def test_no_recording_names_provider_method_and_path(
    providers: ReplayProviderTransport,
) -> None:
    request = ProviderRequest("eodhd", "POST", "/eod/SYNTH.CO", {"fmt": "json"})

    with pytest.raises(NoRecording) as raised:
        providers.send(request)

    message = str(raised.value)
    assert message.startswith("no recording for eodhd POST /eod/SYNTH.CO (request ")
    fingerprint_of(message)


def test_no_recording_names_the_model_deployment(
    models: ReplayModelTransport,
) -> None:
    with pytest.raises(NoRecording) as raised:
        models.send(ModelRequest("gpt-5-nano", {"input": "made up"}))

    message = str(raised.value)
    assert message.startswith("no recording for model deployment gpt-5-nano (request ")
    fingerprint_of(message)


def test_the_fingerprint_tells_requests_apart(
    providers: ReplayProviderTransport,
) -> None:
    messages = []
    for symbol in ("ONE", "TWO", "ONE"):
        with pytest.raises(NoRecording) as raised:
            providers.send(ProviderRequest("p", "GET", "/q", {"symbol": symbol}))
        messages.append(fingerprint_of(str(raised.value)))

    assert messages[0] == messages[2] != messages[1]


def test_no_recording_opens_no_socket(
    providers: ReplayProviderTransport, models: ReplayModelTransport
) -> None:
    events: list[str] = []
    watching = True

    def watch(event: str, arguments: tuple[object, ...]) -> None:
        if watching and event.startswith("socket."):
            events.append(event)

    # An audit hook cannot be removed, so it stops watching after the calls
    sys.addaudithook(watch)
    try:
        with pytest.raises(NoRecording):
            providers.send(ProviderRequest("finnhub", "GET", "/news"))
        with pytest.raises(NoRecording):
            models.send(ModelRequest("gpt-5-mini", {"input": "made up"}))
    finally:
        watching = False

    assert events == []


def test_a_used_up_sequence_names_the_recording(tmp_path: Path) -> None:
    file = tmp_path / "two.json"
    file.write_text(
        model_recording(
            {"input": "made up"},
            [{"status": 200, "body": "first"}, {"status": 200, "body": "second"}],
        ),
        encoding="utf-8",
    )
    client = ReplayModelTransport(tmp_path)
    request = ModelRequest("synth", {"input": "made up"})
    client.send(request)
    client.send(request)

    with pytest.raises(RecordingUsedUp) as raised:
        client.send(request)

    assert str(raised.value) == f"recording {file} has 2 responses and all were used"
    with pytest.raises(RecordingUsedUp):
        client.send(request)


def test_one_different_parameter_value_has_no_recording(
    providers: ReplayProviderTransport,
) -> None:
    request = ProviderRequest(
        "twelvedata",
        "GET",
        "/time_series",
        {"symbol": "SYNTH", "interval": "1day", "outputsize": "3"},
    )

    with pytest.raises(NoRecording, match="^no recording for twelvedata GET"):
        providers.send(request)


@pytest.mark.parametrize("error", [NoRecording, RecordingUsedUp])
def test_replay_errors_are_never_retried_as_network_errors(
    error: type[Exception],
) -> None:
    assert not issubclass(error, OSError | TimeoutError)


MARKER = "Zq7MarkerXw9"


def test_errors_hold_no_request_content(
    providers: ReplayProviderTransport, tmp_path: Path
) -> None:
    file = tmp_path / "used.json"
    prompt = {"input": f"secret prompt {MARKER}", "user": MARKER}
    file.write_text(
        model_recording(prompt, [{"status": 200, "body": MARKER}] * 2),
        encoding="utf-8",
    )
    models = ReplayModelTransport(tmp_path)
    errors: list[Exception] = []
    for send in (
        lambda: providers.send(
            ProviderRequest("p", "POST", "/q", {"symbol": MARKER}, f"body {MARKER}")
        ),
        lambda: providers.send(
            ProviderRequest("p", "GET", f"/time_series?apikey={MARKER}")
        ),
        lambda: providers.send(ProviderRequest("p", "GET", f"/q#{MARKER}")),
        lambda: models.send(ModelRequest("synth", {"input": MARKER})),
        lambda: [models.send(ModelRequest("synth", prompt)) for _ in range(3)],
    ):
        with pytest.raises((NoRecording, RecordingUsedUp)) as raised:
            send()
        errors.append(raised.value)

    assert [type(each) for each in errors] == [
        NoRecording,
        NoRecording,
        NoRecording,
        NoRecording,
        RecordingUsedUp,
    ]
    for each in errors:
        assert MARKER not in str(each)
        assert MARKER not in repr(each)


@pytest.mark.parametrize(
    ("path", "shown"),
    [
        ("/time_series?symbol=ONE", "/time_series (query removed)"),
        ("/q#part", "/q (query removed)"),
        ("/a?b#c", "/a (query removed)"),
        ("/eod/SYNTH.CO", "/eod/SYNTH.CO"),
    ],
)
def test_the_path_is_shown_without_its_query(
    providers: ReplayProviderTransport, path: str, shown: str
) -> None:
    with pytest.raises(NoRecording) as raised:
        providers.send(ProviderRequest("p", "GET", path))

    assert str(raised.value).startswith(f"no recording for p GET {shown} (request ")


def test_the_fingerprint_covers_the_query_that_is_not_shown(
    providers: ReplayProviderTransport,
) -> None:
    fingerprints = []
    for path in ("/q?symbol=ONE", "/q?symbol=TWO"):
        with pytest.raises(NoRecording) as raised:
            providers.send(ProviderRequest("p", "GET", path))
        fingerprints.append(fingerprint_of(str(raised.value)))

    assert fingerprints[0] != fingerprints[1]


def test_provider_failure_statuses_replay_with_their_body(
    providers: ReplayProviderTransport,
) -> None:
    server_error = providers.send(
        ProviderRequest(
            "eodhd", "GET", "/eod/SYNTH.CO", {"fmt": "json", "from": "2026-06-01"}
        )
    )
    rate_limited = providers.send(
        ProviderRequest("twelvedata", "GET", "/quote", {"symbol": "SYNTH"})
    )

    assert server_error.status == 500
    assert server_error.body == '{"error": "Made-up internal server error"}'
    assert rate_limited.status == 429
    assert rate_limited.headers == {
        "content-type": "application/json",
        "retry-after": "60",
    }
    assert rate_limited.body == (
        '{"code":429,"message":"Made-up limit: too many requests","status":"error"}'
    )


FX = ProviderRequest("frankfurter", "GET", "/latest", {"base": "USD", "symbols": "DKK"})
TRIAGE = ModelRequest(
    "gpt-5-nano",
    {
        "model": "gpt-5-nano",
        "store": False,
        "input": "Triage the made-up events E1 and E2.",
    },
)


def test_a_recorded_provider_timeout_fails_at_once(
    providers: ReplayProviderTransport,
) -> None:
    started = time.monotonic()

    with pytest.raises(TransportTimeout) as raised:
        providers.send(FX)

    assert time.monotonic() - started < 1
    assert str(raised.value) == "frankfurter timed out (recorded)"
    assert isinstance(raised.value, TimeoutError)


def test_a_recorded_model_timeout_fails_at_once(models: ReplayModelTransport) -> None:
    started = time.monotonic()

    with pytest.raises(TransportTimeout) as raised:
        models.send(TRIAGE)

    assert time.monotonic() - started < 1
    assert str(raised.value) == "gpt-5-nano timed out (recorded)"


def test_a_guardrail_block_replays_unchanged(models: ReplayModelTransport) -> None:
    request = ModelRequest(
        "gpt-5-mini",
        {
            "model": "gpt-5-mini",
            "store": False,
            "input": "Research the made-up news item N2 for SYNTH.",
        },
    )

    response = models.send(request)

    assert response.status == 400
    assert json.loads(response.body) == {
        "error": {
            "code": "content_filter",
            "message": "Made-up: the prompt was blocked by the content filter.",
            "param": "prompt",
            "type": "invalid_request_error",
        }
    }


def test_a_filtered_output_is_an_ordinary_response(
    models: ReplayModelTransport,
) -> None:
    request = ModelRequest(
        "gpt-5-mini",
        {
            "model": "gpt-5-mini",
            "store": False,
            "input": "Research the made-up news item N3 for SYNTH.",
        },
    )

    response = models.send(request)

    assert response.status == 200
    body = json.loads(response.body)
    assert body["status"] == "incomplete"
    assert body["incomplete_details"] == {"reason": "content_filter"}


def test_timeout_then_success_supports_a_bounded_retry(
    models: ReplayModelTransport,
) -> None:
    request = ModelRequest(
        "gpt-5-mini",
        {
            "model": "gpt-5-mini",
            "store": False,
            "input": "Summarise the made-up event E1.",
        },
    )

    with pytest.raises(TransportTimeout):
        models.send(request)
    second = models.send(request)
    with pytest.raises(RecordingUsedUp, match="has 2 responses and all were used"):
        models.send(request)

    assert second.status == 200
    assert second.body == '{"id":"resp_synthetic_1","status":"completed","output":[]}'
