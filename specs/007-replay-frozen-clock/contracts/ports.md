# Contract: transport ports, replay clients and clocks

Python interfaces other code depends on. Types in `application` are plain frozen dataclasses and protocols. Names are binding; private helpers are the implementer's choice.

## `application/transport.py`

```python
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
    status: int
    headers: Mapping[str, str]
    body: str


class TransportTimeout(TimeoutError): ...


class ProviderTransport(Protocol):
    def send(self, request: ProviderRequest) -> Response: ...


class ModelTransport(Protocol):
    def send(self, request: ModelRequest) -> Response: ...
```

- `send` returns every HTTP status as a `Response`. It raises `TransportTimeout` for a timeout. The replay clients raise only the errors below as well.
- The real transports (Phases 2 and 3) add credentials and base addresses themselves. Neither request type has a place for them.
- Phases 2 and 3 may add fields with defaults. Removing or renaming one needs every recording updated.

## `infrastructure/replay/`

```python
class ReplayError(Exception): ...  # base, never retried


class RecordingError(ReplayError): ...  # a file or folder is refused when loading


class NoRecording(ReplayError): ...


class RecordingUsedUp(ReplayError): ...


class ReplayProviderTransport:  # satisfies ProviderTransport
    def __init__(
        self, folder: Path
    ) -> None: ...  # loads and checks everything, or raises RecordingError
    def send(self, request: ProviderRequest) -> Response: ...
    @property
    def received(
        self,
    ) -> tuple[ProviderRequest, ...]: ...  # every request, in order, also failed ones


class ReplayModelTransport:  # satisfies ModelTransport
    def __init__(self, folder: Path) -> None: ...
    def send(self, request: ModelRequest) -> Response: ...
    @property
    def received(self) -> tuple[ModelRequest, ...]: ...
```

- `ReplayError` is not an `OSError` or `TimeoutError`, so retry code that catches those never retries a missing recording.
- Messages follow [recording-format.md](recording-format.md).
- The replay clients log nothing and open no connection.

## `application/clock.py`

```python
class Clock(Protocol):
    def now(self) -> datetime: ...  # aware, in UTC


def local_date(clock: Clock, zone: ZoneInfo) -> date: ...
```

## `infrastructure/clock.py`

```python
class SystemClock:  # satisfies Clock
    def now(self) -> datetime: ...  # datetime.now(UTC)


class FrozenClock:  # satisfies Clock
    def __init__(self, at: datetime) -> None: ...
    def now(self) -> datetime: ...
    def set(self, at: datetime) -> None: ...
    def advance(self, by: timedelta) -> None: ...
```

| Input | Result |
| --- | --- |
| `at` without `tzinfo` (or `utcoffset()` is `None`) | `ValueError`: `the time has no timezone` |
| `at` a local time that does not exist in its zone | `ValueError`: `<time> does not exist in <zone>` |
| `by` below zero | `ValueError`: `a frozen clock cannot go back; use set()` |
| `by` zero | Allowed, nothing changes |

`now()` always returns the stored instant with `tzinfo=UTC`.

## Network guard (tests only)

| Part | Contract |
| --- | --- |
| `tests/network_guard/__init__.py` | `is_local(event, args) -> bool`, `install(report: Path \| None)`, `ExternalConnectionError(RuntimeError)`, `attempts() -> list[str]` |
| `tests/network_guard/child/sitecustomize.py` | Only file in its folder. Installs the guard when `NETWORK_GUARD_REPORT` is set |
| `tests/network_guard/plugin.py` | pytest plugin, registered from `tests/conftest.py`. Installs the guard at `pytest_configure` in every process, sets `PYTHONPATH` and `NETWORK_GUARD_REPORT`, and fails the setup, call or teardown phase that made new attempts |
| Failure message | `external network connection blocked: <host>:<port> (<event>)`, one line per attempt, then `tests must not reach the network; use the replay clients` |
