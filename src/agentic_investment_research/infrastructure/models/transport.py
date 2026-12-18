"""The real model transport: HTTPS to `models.endpoint` with a bearer token.

The only address it ever calls is the endpoint of the settings, and a redirect is not
followed, so a token never goes to another host (REQ-003). It sends a bearer token and
no key (REQ-004). No error holds an address, a token or a body, and the library's own
loggers, which write the full address at INFO, are turned down.
"""

import logging
from typing import Protocol

import httpx

from agentic_investment_research.application.transport import (
    ModelRequest,
    Response,
    TransportFailed,
    TransportRedirected,
    TransportSignInFailed,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.models.credentials import TokenFailed

_RESPONSES = "responses"  # not a setting: the path of the Responses API
_REDIRECTS = range(300, 400)  # not a setting: the HTTP 3xx range


class BearerTokens(Protocol):
    def bearer(self) -> str: ...


class HttpModelTransport:
    """A `ModelTransport` for the Responses API of the Foundry resource."""

    def __init__(
        self,
        endpoint: str,
        tokens: BearerTokens,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        self._url = endpoint.rstrip("/") + "/" + _RESPONSES
        self._tokens = tokens
        self._client = httpx.Client(transport=transport, follow_redirects=False)

    def __repr__(self) -> str:
        return "HttpModelTransport()"

    def send(self, request: ModelRequest) -> Response:
        if request.timeout_seconds is None:
            raise ValueError("a model request needs a timeout")
        try:
            token = self._tokens.bearer()
        except TokenFailed:
            raise TransportSignInFailed("no token for the model service") from None
        try:
            response = self._client.post(
                self._url,
                json=dict(request.json),
                headers={"Authorization": f"Bearer {token}"},
                timeout=request.timeout_seconds,
            )
        except httpx.TimeoutException:
            raise TransportTimeout("the model service timed out") from None
        except httpx.HTTPError:
            # Not `from`: the library's message can hold the address
            raise TransportFailed("the model service could not be reached") from None
        if response.status_code in _REDIRECTS:
            raise TransportRedirected("the model service redirected the request")
        return Response(
            status=response.status_code,
            headers={k.lower(): v for k, v in response.headers.items()},
            body=response.text,
        )
