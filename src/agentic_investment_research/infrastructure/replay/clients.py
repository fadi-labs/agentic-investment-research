"""The replay clients: each request gets its recorded response, and never the network.

They log nothing and open no connection. Each client keeps its own place in every
sequence, so a test that needs a fresh sequence creates a new client.
"""

from collections.abc import Callable, Mapping
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from agentic_investment_research.application.transport import (
    JsonValue,
    ModelRequest,
    ModelTransport,
    ProviderRequest,
    ProviderTransport,
    Response,
    TransportTimeout,
)
from agentic_investment_research.infrastructure.replay.errors import (
    NoRecording,
    RecordingUsedUp,
)
from agentic_investment_research.infrastructure.replay.recordings import (
    Kind,
    RecordedResponse,
    Recording,
    canonical,
    fingerprint,
    load,
    model_form,
    provider_form,
)


class _Replay[Request]:
    def __init__(
        self,
        folder: Path,
        kind: Kind,
        form: Callable[[Request], Mapping[str, JsonValue]],
        describe: Callable[[Request], str],
        name: Callable[[Request], str],
    ) -> None:
        self._recordings = load(folder, kind)
        self._form = form
        self._describe = describe
        self._name = name
        self._positions: dict[str, int] = {}
        self._received: list[Request] = []
        self._lock = Lock()

    def _send(self, request: Request) -> Response:
        with self._lock:
            self._received.append(request)
            text = canonical(self._form(request))
            recording = self._recordings.get(text)
            if recording is None:
                # Names and a fingerprint only, never the request's content
                raise NoRecording(
                    f"no recording for {self._describe(request)} "
                    f"(request {fingerprint(text)})"
                )
            response = self._next(text, recording)
        if response.status is None:
            # At once: a recorded timeout never waits
            raise TransportTimeout(f"{self._name(request)} timed out (recorded)")
        return Response(response.status, dict(response.headers), response.body)

    def _next(self, text: str, recording: Recording) -> RecordedResponse:
        if len(recording.responses) == 1:
            return recording.responses[0]
        position = self._positions.get(text, 0)
        if position == len(recording.responses):
            raise RecordingUsedUp(
                f"recording {recording.file} has {len(recording.responses)} "
                "responses and all were used"
            )
        self._positions[text] = position + 1
        return recording.responses[position]

    @property
    def _requests(self) -> tuple[Request, ...]:
        with self._lock:
            return tuple(self._received)


class ReplayProviderTransport(_Replay[ProviderRequest]):
    """A `ProviderTransport` that answers from the recordings in a folder."""

    def __init__(self, folder: Path) -> None:
        super().__init__(
            folder, "provider", provider_form, _describe_provider, _provider_name
        )

    def send(self, request: ProviderRequest) -> Response:
        return self._send(request)

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        """Every request, in order, also those that failed."""
        return self._requests


class ReplayModelTransport(_Replay[ModelRequest]):
    """A `ModelTransport` that answers from the recordings in a folder."""

    def __init__(self, folder: Path) -> None:
        super().__init__(folder, "model", model_form, _describe_model, _deployment)

    def send(self, request: ModelRequest) -> Response:
        return self._send(request)

    @property
    def received(self) -> tuple[ModelRequest, ...]:
        """Every request, in order, also those that failed."""
        return self._requests


def _describe_provider(request: ProviderRequest) -> str:
    # A query string or fragment can hold a parameter value or a key, so it is cut
    path = request.path.split("?", 1)[0].split("#", 1)[0]
    if path != request.path:
        path = f"{path} (query removed)"
    return f"{request.provider} {request.method} {path}"


def _describe_model(request: ModelRequest) -> str:
    return f"model deployment {request.deployment}"


def _provider_name(request: ProviderRequest) -> str:
    return request.provider


def _deployment(request: ModelRequest) -> str:
    return request.deployment


if TYPE_CHECKING:
    # `mypy src` checks that each client satisfies its port
    _provider: ProviderTransport = ReplayProviderTransport(Path())
    _model: ModelTransport = ReplayModelTransport(Path())
