"""The real provider transport: HTTPS with `httpx`, and the provider's key added here.

The ports carry no credential, so a key is never recorded, matched or logged. No error
holds an address or a key, and the library's own loggers, which write the full address
at INFO, are turned down (research R2).
"""

import codecs
import hashlib
import logging
from http.cookiejar import DefaultCookiePolicy

import httpx

from agentic_investment_research.application.settings.settings_models import (
    ProvidersSettings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.feeds.registry import (
    FEED_PROVIDER_FACTS,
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
    **{name: facts.base_url for name, facts in FEED_PROVIDER_FACTS.items()},
}
# Providers with more than one address, and the ones that need a contact in every request
_AREA_BASES = {name: adapter.bases for name, adapter in FILINGS_ADAPTERS.items()}
_NEEDS_CONTACT = frozenset(
    name for name, adapter in FILINGS_ADAPTERS.items() if adapter.needs_contact
)
_KEY_PARAMETERS: dict[str, str] = {
    **{name: adapter.key_parameter for name, adapter in PRICE_ADAPTERS.items()},
    **{
        name: facts.key_parameter
        for name, facts in FEED_PROVIDER_FACTS.items()
        if facts.key_parameter is not None
    },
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
        # No cookie is kept or sent: a feed may set one, and nothing here needs it
        self._client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))

    def send(self, request: ProviderRequest) -> Response:
        name = request.provider
        base = self._base(request)
        headers: dict[str, str] = {}
        if name in _NEEDS_CONTACT:
            contact = self._providers.contact_of(name)
            if contact is None:
                # Nothing is sent without it. The message names no contact
                raise TransportFailed(f"{name} has no contact")
            headers["User-Agent"] = f"{PRODUCT_NAME} {contact}"
        parameters = dict(request.parameters)
        key = self._key(name)
        if key is not None:
            parameters[_KEY_PARAMETERS[name]] = key
        elif name in _KEY_PARAMETERS and name in FEED_PROVIDER_FACTS:
            # Nothing is sent without it. The message names no key
            raise TransportFailed(f"{name} has no key")
        timeout = float(getattr(self._providers, name).timeout_seconds)
        try:
            with self._client.stream(
                request.method,
                base + request.path,
                params=parameters,
                content=request.body,
                headers=headers,
                timeout=timeout,
            ) as response:
                if response.url.host != httpx.URL(base).host:
                    raise TransportFailed(f"{name} answered from another address")
                data, cut = _read(response, request.max_bytes)
                status = response.status_code
                answered = {k.lower(): v for k, v in response.headers.items()}
        except httpx.TimeoutException:
            raise TransportTimeout(f"{name} timed out") from None
        except httpx.HTTPError:
            # Not `from`: the library's message can hold the address
            raise TransportFailed(f"{name} could not be reached") from None
        return Response(
            status=status,
            headers=answered,
            body=_decode(status, answered, data, cut),
            raw_sha256=hashlib.sha256(data).hexdigest(),
            cut=cut,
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

    def _key(self, name: str) -> str | None:
        if name not in _KEY_PARAMETERS:
            return None
        secret = getattr(self._providers, f"{name}_api_key")
        return None if secret is None else str(secret.get_secret_value())


def _read(response: httpx.Response, max_bytes: int | None) -> tuple[bytes, bool]:
    """The body, stopped at `max_bytes`, and whether there was more."""
    data = bytearray()
    for chunk in response.iter_bytes():
        data += chunk
        if max_bytes is not None and len(data) > max_bytes:
            return bytes(data[:max_bytes]), True
    return bytes(data), False


def _decode(status: int, headers: dict[str, str], data: bytes, cut: bool) -> str:
    """The body as text the way the library decodes it. A cut body drops the half of a
    character at its end instead of showing a replacement."""
    # `data` is already decompressed by `_read`: leaving these headers would decode it twice
    plain = {
        k: v
        for k, v in headers.items()
        if k not in ("content-encoding", "content-length")
    }
    probe = httpx.Response(status, headers=plain, content=data)
    if not cut:
        return probe.text
    try:
        decoder = codecs.getincrementaldecoder(probe.encoding or "utf-8")("replace")
    except LookupError:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
    return decoder.decode(data, final=False)
