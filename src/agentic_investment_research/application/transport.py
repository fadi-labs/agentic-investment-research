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


@dataclass(frozen=True)
class ModelRequest:
    deployment: str
    json: Mapping[str, JsonValue]


@dataclass(frozen=True)
class Response:
    """What the service sent, unparsed. An HTTP error status is a normal response."""

    status: int
    headers: Mapping[str, str]
    body: str


class TransportTimeout(TimeoutError):
    """The service did not answer in time."""


class TransportFailed(Exception):
    """The service could not be reached, or the connection broke. The message names no
    address and holds no key."""


class ProviderTransport(Protocol):
    def send(self, request: ProviderRequest) -> Response: ...


class ModelTransport(Protocol):
    def send(self, request: ModelRequest) -> Response: ...
