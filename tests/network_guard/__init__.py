"""The network guard: an audit hook that stops any connection beyond the local host.

An audit hook cannot be removed or replaced by the code under test, and its events fire
inside the C socket module, so every Python library passes through it. A blocked attempt
raises `ExternalConnectionError` where it happens and is written down, in memory, and as
a line in the report file if there is one (a child process), so the test fails even if
the code catches the error. Limits: `docs/architecture/test-strategy.md`.

`child/sitecustomize.py` loads this file by its path, as another module, so the state
is kept on `sys` where every copy finds the same one.
"""

import ipaddress
import sys
import threading
from pathlib import Path

REPORT = "NETWORK_GUARD_REPORT"
ADVICE = "tests must not reach the network; use the replay clients"
EVENTS = frozenset(
    {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyname_ex",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
        "socket.sendto",
        "socket.sendmsg",
    }
)
_STATE = "_network_guard_state"


class ExternalConnectionError(RuntimeError):
    """A test, or code it runs, tried to reach beyond the local host."""


class _State:
    def __init__(self) -> None:
        self.installed = False
        self.report: Path | None = None
        self.attempts: list[str] = []
        self.lock = threading.Lock()


def _state() -> _State:
    state: _State | None = getattr(sys, _STATE, None)
    if state is None:
        state = _State()
        setattr(sys, _STATE, state)
    return state


def _target(event: str, args: tuple[object, ...]) -> tuple[object, object] | None:
    """The host and port an event reaches, or None if it stays on this machine."""
    if event not in EVENTS:
        return None
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1] if len(args) > 1 else None
    elif event == "socket.getnameinfo":
        address = args[0]
    elif event == "socket.getaddrinfo":
        address = (args[0], args[1])
    else:
        address = (args[0], None)
    # A path or abstract name is a Unix socket, and None a connected socket
    if not isinstance(address, tuple) or not address:
        return None
    host = address[0]
    port = address[1] if len(address) > 1 else None
    return None if _is_local_host(host) else (host, port)


def _is_local_host(host: object) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped.is_loopback
    return address.is_loopback


def is_local(event: str, args: tuple[object, ...]) -> bool:
    """True when an audit event stays on this machine, or is not a network event."""
    return _target(event, args) is None


def _hook(event: str, args: tuple[object, ...]) -> None:
    if event not in EVENTS:
        return
    target = _target(event, args)
    if target is None:
        return
    host, port = target
    attempt = f"{_text(host)}:{'?' if port is None else _text(port)} ({event})"
    state = _state()
    with state.lock:
        state.attempts.append(attempt)
        if state.report is not None:
            with state.report.open("a", encoding="utf-8") as report:
                report.write(f"{attempt}\n")
    raise ExternalConnectionError(
        f"external network connection blocked: {attempt}\n{ADVICE}"
    )


def _text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("ascii", "replace")
    return str(value)


def install(report: Path | None) -> None:
    """Guard this process. Blocked attempts also go to `report`, if given.

    Installing again only changes the report file: the hook is added once.
    """
    state = _state()
    state.report = report
    if not state.installed:
        sys.addaudithook(_hook)
        state.installed = True


def attempts() -> list[str]:
    """Every attempt this process made, in order, as `host:port (event)`."""
    state = _state()
    with state.lock:
        return list(state.attempts)
