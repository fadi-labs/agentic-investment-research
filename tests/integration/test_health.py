"""`health` against a real PostgreSQL, through the CLI."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.interfaces.cli.main import main
from tests.support.secrets import assert_no_secret

type Query = Callable[..., list[tuple[object, ...]]]

REFUSED = (
    "database: failed. The database refused the sign-in. Check AIR_DATABASE__USER "
    "and AIR_DATABASE__PASSWORD."
)


@pytest.fixture(autouse=True)
def isolated(
    root: Path, monkeypatch: pytest.MonkeyPatch, restored_process: None
) -> None:
    """Run in a folder with only the defaults, without the machine's own settings."""
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.upper().startswith(("AIR_", "PG")):
            monkeypatch.delenv(name)
    monkeypatch.setenv(
        "AIR_PORTFOLIO__ACCOUNTS",
        json.dumps(
            [
                {
                    "id": "main",
                    "broker": "nordnet",
                    "type": "regular",
                    "label": "Synthetic",
                }
            ]
        ),
    )


def use(settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the app at the test server and the test's own database."""
    assert settings.user and settings.password
    for name, value in {
        "HOST": settings.host,
        "PORT": str(settings.port),
        "NAME": settings.name,
        "CONNECT_TIMEOUT_SECONDS": str(settings.connect_timeout_seconds),
        "USER": settings.user.get_secret_value(),
        "PASSWORD": settings.password.get_secret_value(),
    }.items():
        monkeypatch.setenv(f"AIR_DATABASE__{name}", value)


def health(monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "health"])
    return main()


def database_line(output: str) -> str:
    return output.splitlines()[1]


@pytest.mark.parametrize("exists", [False, True], ids=["missing", "empty"])
def test_health_brings_the_database_to_the_latest_migration(
    settings: DatabaseSettings,
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    exists: bool,
) -> None:
    if exists:
        query("postgres", f"create database {settings.name}")
    use(settings, monkeypatch)
    expected = f"database: ok ({settings.name} is at the latest migration)"

    assert health(monkeypatch) == 0

    output, errors = capsys.readouterr()
    assert len(output.splitlines()) == 7
    events = [json.loads(line)["event"] for line in errors.splitlines()]
    assert events == ["command_started", "command_finished"]
    assert database_line(output) == expected
    assert query(settings.name, "table alembic_version") == [("0012",)]
    tables = "select tablename from pg_tables order by 1"
    before = query(settings.name, tables)

    assert health(monkeypatch) == 0

    assert database_line(capsys.readouterr().out) == expected
    assert query(settings.name, "table alembic_version") == [("0012",)]
    assert query(settings.name, tables) == before


def test_wrong_password_fails_in_time(
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = settings.model_copy(
        update={"password": SecretStr("wrong"), "connect_timeout_seconds": 2}
    )
    use(settings, monkeypatch)
    started = time.monotonic()

    assert health(monkeypatch) == 1

    assert time.monotonic() - started < settings.connect_timeout_seconds + 1
    output = capsys.readouterr().out
    assert database_line(output) == REFUSED
    assert len(output.splitlines()) == 7


def test_failed_sign_in_shows_no_secret(
    settings: DatabaseSettings,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_secrets: dict[str, str],
) -> None:
    # The fake user name and password, which the server refuses
    for name, value in fake_secrets.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AIR_DATABASE__HOST", settings.host)
    monkeypatch.setenv("AIR_DATABASE__PORT", str(settings.port))
    monkeypatch.setenv("AIR_DATABASE__NAME", settings.name)
    monkeypatch.setenv("AIR_LOGGING__LEVEL", "DEBUG")
    monkeypatch.setenv("AIR_LOGGING__TRACING", "{exporter: console}")
    code = f"import sys\nfrom {main.__module__} import main\nsys.exit(main())"
    # The Azure CLI, where a runner has it, phones home to a host the guard blocks. The
    # health check must not find it, so the child process gets a PATH with no programs.
    no_programs = root / "no-programs"
    no_programs.mkdir()

    result = subprocess.run(
        [sys.executable, "-c", code, "health"],
        cwd=root,
        env={**os.environ, "PATH": str(no_programs)},
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert result.returncode == 1
    assert database_line(result.stdout) == REFUSED
    # Logs and the span, all JSON
    lines = [json.loads(line) for line in result.stderr.splitlines()]
    assert [line["name"] for line in lines if "name" in line] == ["health"]
    assert_no_secret(result.stdout + result.stderr, fake_secrets.values())
