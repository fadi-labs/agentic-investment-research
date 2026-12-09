"""Run `docker-compose.yml` with the real Docker Compose, as its own project."""

import json
import os
import shutil
import socket
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.infrastructure.settings.loader import load
from agentic_investment_research.interfaces import composition

ROOT = Path(__file__).parents[2]
# Characters that quoting, URLs and shells could change
PASSWORD = "p@/:%$x#y z"

type Compose = Callable[..., subprocess.CompletedProcess[str]]


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
    return port


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A folder with the real `config/`, where `.env` is written."""
    shutil.copytree(
        ROOT / "config", tmp_path / "config", ignore=shutil.ignore_patterns("local")
    )
    return tmp_path


@pytest.fixture
def compose(root: Path) -> Iterator[Compose]:
    """Run Docker Compose with this test's own project and `.env`, then remove both."""
    project = f"air-test-{uuid4().hex[:12]}"
    environ = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("AIR_", "COMPOSE_"))
    }

    def run(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                project,
                "--file",
                str(ROOT / "docker-compose.yml"),
                "--env-file",
                str(root / ".env"),
                *arguments,
            ],
            env=environ,
            capture_output=True,
            encoding="utf-8",
            timeout=180,
            check=False,
        )

    yield run
    # Its own volume only. Needs credentials to read the file
    (root / ".env").write_text(
        "AIR_DATABASE__USER=x\nAIR_DATABASE__PASSWORD=x\n", encoding="utf-8"
    )
    run("down", "--volumes", "--timeout", "1")


@pytest.mark.parametrize(
    ("lines", "missing"),
    [
        (["AIR_DATABASE__PASSWORD='x'"], "AIR_DATABASE__USER"),
        (["AIR_DATABASE__USER=", "AIR_DATABASE__PASSWORD='x'"], "AIR_DATABASE__USER"),
        (["AIR_DATABASE__USER=research"], "AIR_DATABASE__PASSWORD"),
        (
            ["AIR_DATABASE__USER=research", "AIR_DATABASE__PASSWORD=''"],
            "AIR_DATABASE__PASSWORD",
        ),
    ],
    ids=["no user", "empty user", "no password", "empty password"],
)
def test_missing_credential_stops_compose(
    root: Path, compose: Compose, lines: list[str], missing: str
) -> None:
    (root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = compose("up", "--wait")

    assert result.returncode != 0
    assert missing in result.stderr
    assert compose("ps", "--all", "--quiet").stdout == ""


def test_database_starts_keeps_its_data_and_is_only_local(
    root: Path, compose: Compose
) -> None:
    port = free_port()
    (root / ".env").write_text(
        "AIR_DATABASE__USER='research'\n"
        f"AIR_DATABASE__PASSWORD='{PASSWORD}'\n"
        f"AIR_DATABASE__PORT={port}\n",
        encoding="utf-8",
    )
    loaded = load(Settings, root, {})
    assert loaded.settings.database.port == port

    started = compose("up", "--wait")
    assert started.returncode == 0, started.stderr
    composition.prepare_database(loaded)

    def query(statement: str) -> list[tuple[object, ...]]:
        with psycopg.connect(
            host="127.0.0.1",
            port=port,
            user="research",
            password=PASSWORD,
            dbname=loaded.settings.database.name,
            autocommit=True,
        ) as connection:
            cursor = connection.execute(statement)  # type: ignore[arg-type]
            return cursor.fetchall() if cursor.description else []

    ((version,),) = query("show server_version_num")
    assert str(version).startswith("16")
    assert query("table alembic_version") == [("0001",)]

    assert compose("port", "postgres", "5432").stdout.strip() == f"127.0.0.1:{port}"
    (container,) = compose("ps", "--quiet").stdout.split()
    inspected = subprocess.run(
        ["docker", "inspect", container],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    bindings = json.loads(inspected.stdout)[0]["HostConfig"]["PortBindings"]
    assert bindings == {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}

    query("create table kept (id int)")
    query("insert into kept values (1)")
    assert compose("down").returncode == 0
    assert compose("up", "--wait").returncode == 0

    assert query("table kept") == [(1,)]
    composition.prepare_database(loaded)
