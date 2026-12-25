"""The real model transport on `httpx.MockTransport` (spec 023, T009).

US1-AS3, US1-AS4; REQ-003, REQ-004. No request leaves the process, and every token and
body here is made up.
"""

import logging

import httpx
import pytest

from agentic_investment_research.application.transport import (
    ModelRequest,
    TransportFailed,
    TransportRedirected,
    TransportSignInFailed,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.models.credentials import TokenFailed
from agentic_investment_research.infrastructure.models.transport import (
    HttpModelTransport,
)
from tests.support.model_fakes import DEPLOYMENT, call_body

ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
TOKEN = "SEEDED-BEARER-MARKER-31c9"
PROMPT = "SEEDED-PROMPT-MARKER-5e2b"


class Tokens:
    def __init__(self, error: bool = False) -> None:
        self.error = error

    def bearer(self) -> str:
        if self.error:
            raise TokenFailed("not_signed_in")
        return TOKEN


def transport(
    handler: httpx.MockTransport | None = None, tokens: Tokens | None = None
) -> tuple[HttpModelTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"status": "completed", "output": []})

    mock = handler or httpx.MockTransport(answer)
    return HttpModelTransport(ENDPOINT, tokens or Tokens(), mock), seen


def request(timeout: float | None = 5.0) -> ModelRequest:
    return ModelRequest(DEPLOYMENT, call_body(PROMPT), timeout)


def test_one_post_goes_to_the_responses_path_of_the_endpoint_with_a_bearer() -> None:
    sender, seen = transport()

    response = sender.send(request())

    assert response.status == 200
    (sent,) = seen
    assert sent.method == "POST"
    assert str(sent.url) == ENDPOINT + "responses"
    assert sent.headers["authorization"] == f"Bearer {TOKEN}"
    assert PROMPT in sent.content.decode()


def test_no_key_header_is_ever_sent() -> None:
    sender, seen = transport()

    sender.send(request())

    names = {name.lower() for name in seen[0].headers}
    assert not names & {"api-key", "x-api-key", "ocp-apim-subscription-key"}


def test_only_the_endpoint_host_is_called_and_a_redirect_is_not_followed() -> None:
    calls: list[str] = []

    def redirect(sent: httpx.Request) -> httpx.Response:
        calls.append(sent.url.host)
        return httpx.Response(
            302, headers={"location": "https://elsewhere.example.invalid/steal"}
        )

    sender, _ = transport(httpx.MockTransport(redirect))

    with pytest.raises(TransportRedirected) as failure:
        sender.send(request())

    assert calls == ["fake-resource.openai.azure.com"]
    assert "elsewhere" not in str(failure.value)


def test_a_timeout_is_a_transport_timeout_and_the_request_timeout_is_used() -> None:
    timeouts: list[object] = []

    def slow(sent: httpx.Request) -> httpx.Response:
        timeouts.append(sent.extensions["timeout"])
        raise httpx.ReadTimeout("took too long")

    sender, _ = transport(httpx.MockTransport(slow))

    with pytest.raises(TransportTimeout):
        sender.send(request(timeout=7.5))

    assert timeouts == [{"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}]


def test_a_lost_connection_is_a_transport_failure_without_address_or_body() -> None:
    def lost(sent: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {sent.url} with {PROMPT}")

    sender, _ = transport(httpx.MockTransport(lost))

    with pytest.raises(TransportFailed) as failure:
        sender.send(request())

    text = str(failure.value) + repr(failure.value)
    assert "openai.azure.com" not in text
    assert PROMPT not in text
    assert failure.value.__cause__ is None


def test_an_http_error_status_is_a_normal_response() -> None:
    def refuse(sent: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "3"}, json={"error": {}})

    sender, _ = transport(httpx.MockTransport(refuse))

    response = sender.send(request())

    assert response.status == 429
    assert response.headers["retry-after"] == "3"


def test_no_token_means_nothing_is_sent_and_the_error_holds_no_detail() -> None:
    sender, seen = transport(tokens=Tokens(error=True))

    with pytest.raises(TransportSignInFailed) as failure:
        sender.send(request())

    assert seen == []
    assert isinstance(failure.value, TransportFailed)
    assert TOKEN not in str(failure.value)


def test_a_request_without_a_timeout_is_refused() -> None:
    sender, seen = transport()

    with pytest.raises(ValueError, match="timeout"):
        sender.send(request(timeout=None))

    assert seen == []


def test_the_token_is_in_no_exception_log_record_or_repr(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sender, _ = transport()
    caplog.set_level(logging.DEBUG)

    sender.send(request())

    assert TOKEN not in repr(sender)
    assert all(TOKEN not in record.getMessage() for record in caplog.records)
    # The libraries' own loggers write the address at INFO, so they are held down
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_the_request_timeout_is_not_part_of_the_request() -> None:
    assert ModelRequest("d", {"a": 1}, 1.0) == ModelRequest("d", {"a": 1}, 9.0)
