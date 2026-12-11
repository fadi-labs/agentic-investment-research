"""The real provider transport: HTTPS with `httpx`, and the provider's key added here.

The ports carry no credential, so a key is never recorded, matched or logged. No error
holds an address or a key, and the library's own loggers, which write the full address
at INFO, are turned down (research R2).
"""

import logging

import httpx

from agentic_investment_research.application.settings_models import ProvidersSettings
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportFailed,
    TransportTimeout,
)

# Provider facts, not settings: where each provider answers, and how it takes its key
_BASES = {
    "twelvedata": "https://api.twelvedata.com",
    "eodhd": "https://eodhd.com/api",
    "frankfurter": "https://api.frankfurter.dev/v1",
}  # not a setting
_KEY_PARAMETERS = {"twelvedata": "apikey", "eodhd": "api_token"}  # not a setting


class HttpProviderTransport:
    """A `ProviderTransport` for the providers of spec 012."""

    def __init__(
        self,
        providers: ProvidersSettings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        # They log each address, with the key in it, at INFO
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        self._providers = providers
        # No redirects: a key must not follow a redirect to another address
        self._client = httpx.Client(transport=transport, follow_redirects=False)

    def send(self, request: ProviderRequest) -> Response:
        name = request.provider
        base = _BASES.get(name)
        if base is None:
            raise ValueError(f"no address for provider {name}")
        parameters = dict(request.parameters)
        key = self._key(name)
        if key is not None:
            parameters[_KEY_PARAMETERS[name]] = key
        timeout = float(getattr(self._providers, name).timeout_seconds)
        try:
            response = self._client.request(
                request.method,
                base + request.path,
                params=parameters,
                content=request.body,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            raise TransportTimeout(f"{name} timed out") from None
        except httpx.HTTPError:
            # Not `from`: the library's message can hold the address
            raise TransportFailed(f"{name} could not be reached") from None
        return Response(
            status=response.status_code,
            headers={k.lower(): v for k, v in response.headers.items()},
            body=response.text,
        )

    def _key(self, name: str) -> str | None:
        if name not in _KEY_PARAMETERS:
            return None
        secret = getattr(self._providers, f"{name}_api_key")
        return None if secret is None else str(secret.get_secret_value())
