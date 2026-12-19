"""The ports to data providers and models: a request goes in, the raw response comes out.

Neither request has a place for credentials or headers. The real transports add them
(Phases 2 and 3), so they are never recorded or matched on.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol

type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)


@dataclass(frozen=True)
class ProviderRequest:
    provider: str
    method: Literal["GET", "POST"]
    path: str
    parameters: Mapping[str, str] = field(default_factory=dict)
    body: str | None = None
    # Which of a provider's addresses answers it, for a provider that has more than one.
    # Not part of the request: paths already differ, so recordings never match on it
    area: str | None = field(default=None, compare=False)
    # The most bytes of the answer to read, or none for all of it. Not part of the
    # request: recordings never match on it
    max_bytes: int | None = field(default=None, compare=False)


@dataclass(frozen=True)
class ModelRequest:
    deployment: str
    json: Mapping[str, JsonValue]
    # The time this attempt may take. Not part of the request: recordings never match
    # on it
    timeout_seconds: float | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Response:
    """What the service sent, unparsed. An HTTP error status is a normal response."""

    status: int
    headers: Mapping[str, str]
    body: str
    # SHA-256 of the bytes as they came, when the transport saw them. Decoding to text can
    # change bytes (an invalid sequence, a byte order mark), so only the transport can
    # hash what was received. Replays have none. Not part of the response's identity
    raw_sha256: str | None = field(default=None, compare=False)
    # The body was longer than the request's `max_bytes` and reading stopped. Not part of
    # the response's identity
    cut: bool = field(default=False, compare=False)


class TransportTimeout(TimeoutError):
    """The service did not answer in time."""


class TransportFailed(Exception):
    """The service could not be reached, or the connection broke. The message names no
    address and holds no key."""


class TransportRedirected(TransportFailed):
    """The service answered with a redirect. It is never followed and never retried,
    so a token is never sent to another address."""


class TransportSignInFailed(TransportFailed):
    """No token could be acquired for the request, so nothing was sent."""


class ProviderTransport(Protocol):
    def send(self, request: ProviderRequest) -> Response: ...


class ModelTransport(Protocol):
    def send(self, request: ModelRequest) -> Response: ...
