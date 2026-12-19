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
from agentic_investment_research.infrastructure.filings.registry import (
    FILINGS_ADAPTERS,
    PRODUCT_NAME,
)
from agentic_investment_research.infrastructure.market_data.registry import (
    PRICE_ADAPTERS,
)

# Provider facts, not settings: where each provider answers, and how it takes its key
_BASES: dict[str, str] = {
    **{name: adapter.base_url for name, adapter in PRICE_ADAPTERS.items()},
    "frankfurter": "https://api.frankfurter.dev/v1",  # needs no key
}
# Providers with more than one address, and the ones that need a contact in every request
_AREA_BASES = {name: adapter.bases for name, adapter in FILINGS_ADAPTERS.items()}
_NEEDS_CONTACT = frozenset(FILINGS_ADAPTERS)
_KEY_PARAMETERS: dict[str, str] = {
    name: adapter.key_parameter for name, adapter in PRICE_ADAPTERS.items()
}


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
        base = self._base(request)
        headers: dict[str, str] = {}
        if name in _NEEDS_CONTACT:
            contact = self._contact()
            if contact is None:
                # Nothing is sent without it. The message names no contact
                raise TransportFailed(f"{name} has no contact")
            headers["User-Agent"] = f"{PRODUCT_NAME} {contact}"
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
                headers=headers,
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

    def _base(self, request: ProviderRequest) -> str:
        name = request.provider
        areas = _AREA_BASES.get(name)
        if areas is not None:
            base = None if request.area is None else areas.get(request.area)
        else:
            base = _BASES.get(name)
        if base is None:
            raise ValueError(f"no address for provider {name}")
        return base

    def _contact(self) -> str | None:
        secret = self._providers.sec_edgar_contact
        text = None if secret is None else secret.get_secret_value().strip()
        return text or None

    def _key(self, name: str) -> str | None:
        if name not in _KEY_PARAMETERS:
            return None
        secret = getattr(self._providers, f"{name}_api_key")
        return None if secret is None else str(secret.get_secret_value())
