"""Failures of the start-up step that need no database server."""

import os
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.interfaces.composition import (
    load_settings,
    prepare_database,
)

# Special characters, which must work and never appear
FAKE_USER = "fake_user_Q7w"
FAKE_PASSWORD = "p@/:%$x#y z9Kq"
NOT_SET = (
    "The database user name or password is not set. Set AIR_DATABASE__USER and "
    "AIR_DATABASE__PASSWORD, for example in .env."
)
UNREACHABLE = (
    'The database cannot be reached. Start it with "docker compose up --wait '
    'postgres", or check database.host and database.port.'
)


@pytest.fixture(autouse=True)
def configured_root(valid_settings_files: Path) -> Path:
    return valid_settings_files


@pytest.fixture(autouse=True)
def isolated(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith(("AIR_", "PG")):
            monkeypatch.delenv(name)


def failure(monkeypatch: pytest.MonkeyPatch, **variables: str) -> DatabaseError:
    """Run the step with these variables, and return its error and check its parts."""
    for name, value in variables.items():
        monkeypatch.setenv(f"AIR_DATABASE__{name}", value)
    loaded = load_settings()
    with pytest.raises(DatabaseError) as raised:
        prepare_database(loaded)
    error = raised.value
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.args == (str(error),)
    for secret in (FAKE_USER, FAKE_PASSWORD):
        assert secret not in repr(error)
    return error


@pytest.mark.parametrize(
    "variables",
    [{}, {"USER": FAKE_USER}, {"PASSWORD": FAKE_PASSWORD}],
    ids=["neither", "only user", "only password"],
)
def test_credentials_not_set(
    monkeypatch: pytest.MonkeyPatch, variables: dict[str, str]
) -> None:
    # Import the database libraries first, which is not part of the step
    import agentic_investment_research.infrastructure.database.startup  # noqa: F401

    started = time.monotonic()

    error = failure(monkeypatch, **variables)

    assert str(error) == NOT_SET
    assert error.kind == "not_set"
    assert time.monotonic() - started < 1


def closed_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
    return port


@pytest.fixture
def silent_server() -> Iterator[int]:
    """A local server that accepts connections and never answers."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    accepted: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        listener.settimeout(0.1)
        while not stop.is_set():
            try:
                accepted.append(listener.accept()[0])
            except OSError:
                pass

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield listener.getsockname()[1]
    stop.set()
    thread.join()
    for connection in [*accepted, listener]:
        connection.close()


@pytest.mark.parametrize("place", ["closed port", "unknown host", "silent server"])
def test_unreachable_server_stops_in_time(
    monkeypatch: pytest.MonkeyPatch, silent_server: int, place: str
) -> None:
    host, port = {
        "closed port": ("127.0.0.1", closed_port()),
        "unknown host": ("unknown-host.invalid", 5432),
        "silent server": ("127.0.0.1", silent_server),
    }[place]
    if place == "unknown host":
        # Fails the lookup here, as the resolver would, so nothing is sent out
        lookup = socket.getaddrinfo

        def unknown(name: object, *arguments: object, **options: object) -> object:
            if name == host:
                raise socket.gaierror(socket.EAI_NONAME, "unknown host")
            return lookup(name, *arguments, **options)  # type: ignore[arg-type]

        monkeypatch.setattr(socket, "getaddrinfo", unknown)
    started = time.monotonic()

    error = failure(
        monkeypatch,
        USER=FAKE_USER,
        PASSWORD=FAKE_PASSWORD,
        HOST=host,
        PORT=str(port),
        CONNECT_TIMEOUT_SECONDS="1",
        MIGRATION_TIMEOUT_SECONDS="1",
    )

    assert str(error) == UNREACHABLE
    assert error.kind == "unreachable"
    assert time.monotonic() - started < 2


def test_every_kind_has_its_text() -> None:
    texts = {
        "not_set": NOT_SET,
        "unreachable": UNREACHABLE,
        "refused": "The database refused the sign-in. Check AIR_DATABASE__USER and "
        "AIR_DATABASE__PASSWORD.",
        "not_allowed": "The database does not exist, and the database user may not "
        "create it. Give the user that right, or check database.name.",
        "too_slow": "Preparing the database took too long. No migration was applied. "
        "Try again, or raise database.migration_timeout_seconds.",
        "newer": "The database was made by a newer version of the app. Update the app.",
        "other": "The database could not be prepared. No migration was applied.",
    }
    for kind, text in texts.items():
        assert str(DatabaseError(kind)) == text  # type: ignore[arg-type]
    assert str(DatabaseError("migration_failed", "0002")) == (
        "Database migration 0002 failed. No migration was applied."
    )
