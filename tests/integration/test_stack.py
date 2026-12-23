"""The one-command stack: `docker-compose.yml` with the real Docker Compose.

Each test is its own Compose project, with its own `.env`, ports and copy of the
project (see the `project` and `compose` fixtures).
"""

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest

from agentic_investment_research.interfaces.cli.main import main
from tests.integration.stack import (
    DEFAULT_APP_IMAGE,
    Compose,
    docker,
    free_port,
    image_id,
)

USER = "research"
PASSWORD = "throwaway-password"  # a test credential, never a real one
ACCOUNT = (
    "AIR_PORTFOLIO__ACCOUNTS="
    "'[{id: main, broker: nordnet, type: regular, label: Synthetic}]'"
)
# Compose writes some lines with terminal codes
TERMINAL_CODE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
DATABASE_OK = "database: ok ({name} is at the latest migration)"
UNREACHABLE = (
    'database: failed. The database cannot be reached. Start it with "docker compose '
    'up --wait postgres", or check database.host and database.port.'
)


def write_env(project: Path, *lines: str) -> int:
    """Write `.env` with throwaway credentials and a free port, and return the port."""
    port = free_port()
    text = [
        f"AIR_DATABASE__USER='{USER}'",
        f"AIR_DATABASE__PASSWORD='{PASSWORD}'",
        f"AIR_DATABASE__PORT={port}",
        ACCOUNT,
        *lines,
    ]
    (project / ".env").write_text("\n".join(text) + "\n", encoding="utf-8")
    return port


def app_lines(output: str) -> list[str]:
    """The report lines of the app container, without Compose's prefix and codes."""
    lines = (TERMINAL_CODE.sub("", line) for line in output.splitlines())
    return [
        line.removeprefix("app-1  | ")
        for line in lines
        if line.startswith("app-1  | ") and not line.startswith("app-1  | {")
    ]


def states(compose: Compose) -> dict[str, tuple[str, int]]:
    """The state and exit code of each container of the project, by service."""
    listed = compose("ps", "--all", "--format", "json").stdout.splitlines()
    containers = [json.loads(line) for line in listed]
    return {c["Service"]: (c["State"], c["ExitCode"]) for c in containers}


def configuration(lines: list[str]) -> str:
    return next(line for line in lines if line.startswith("configuration: "))


@pytest.mark.parametrize("profile", [None, ""], ids=["no profile", "empty profile"])
def test_one_command_starts_the_database_and_runs_health(
    project: Path, compose: Compose, profile: str | None
) -> None:
    port = write_env(project, *([] if profile is None else [f"AIR_PROFILE={profile}"]))

    started = compose("up", "--build")

    assert started.returncode == 0, started.stderr
    lines = app_lines(started.stdout)
    assert lines[:7] == [
        configuration(lines),
        DATABASE_OK.format(name="research"),
        "twelvedata key: not needed (no market is routed to twelvedata)",
        "eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY",
        "massive key: missing, set AIR_PROVIDERS__MASSIVE_API_KEY",
        "finnhub key: missing, set AIR_PROVIDERS__FINNHUB_API_KEY",
        "foundry: not configured, set AIR_MODELS__ENDPOINT",
    ]
    assert configuration(lines).startswith("configuration: ok (profile prod, ")
    assert (
        TERMINAL_CODE.sub("", started.stdout)
        .rstrip()
        .endswith("app-1 exited with code 0")
    )
    assert states(compose) == {"postgres": ("running", 0), "app": ("exited", 0)}
    # Without config/local/, which Compose must not create
    assert not (project / "config/local").exists()
    # The host reaches the database on the port in .env, the app on 5432 in Compose
    with psycopg.connect(
        host="127.0.0.1", port=port, user=USER, password=PASSWORD, dbname="research"
    ) as connection:
        assert connection.execute("table alembic_version").fetchall() == [("0010",)]


def test_other_commands_run_in_the_same_image_and_settings(
    project: Path, compose: Compose
) -> None:
    write_env(project, "AIR_PROFILE=")
    (project / "config/local").mkdir()
    (project / "config/local/policy.yaml").write_text(
        "max_single_stock_weight: 0.05\n", encoding="utf-8"
    )
    started = compose("up", "--build")
    assert started.returncode == 0, started.stderr
    health = configuration(app_lines(started.stdout))

    shown = compose("run", "--rm", "app", "config", "show")

    assert shown.returncode == 0, shown.stderr
    header = shown.stdout.splitlines()[:3]
    digest = health.removesuffix(")").rsplit(" ", 1)[1]
    assert header == [
        "# profile: prod",
        "# settings version: 21",
        f"# settings hash: {digest}",
    ]
    assert "\n  max_single_stock_weight: 0.05\n" in shown.stdout

    for path in ("/app/config/x", "/app/config/local/x", "/app/x"):
        written = compose("run", "--rm", "--entrypoint", "touch", "app", path)
        assert written.returncode != 0
        assert "Read-only file system" in written.stderr
    assert sorted(p.name for p in (project / "config/local").iterdir()) == [
        "policy.yaml"
    ]


def test_builds_its_own_image_and_leaves_the_developers_alone(
    project: Path, compose: Compose, app_image: str
) -> None:
    write_env(project)
    before = image_id(DEFAULT_APP_IMAGE)

    built = compose("build", "app")

    assert built.returncode == 0, built.stderr
    assert app_image != DEFAULT_APP_IMAGE
    images = compose("config", "--images").stdout.split()
    assert app_image in images
    assert DEFAULT_APP_IMAGE not in images
    assert image_id(app_image) is not None
    assert image_id(DEFAULT_APP_IMAGE) == before


def test_demo_profile_uses_the_demo_database(project: Path, compose: Compose) -> None:
    write_env(project, "AIR_PROFILE=demo")
    assert compose("build", "app").returncode == 0

    result = compose("run", "--rm", "app", "health")

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].startswith("configuration: ok (profile demo, ")
    assert lines[1] == DATABASE_OK.format(name="research_demo")


def test_app_fails_when_the_database_cannot_be_reached(
    project: Path, compose: Compose
) -> None:
    write_env(project)
    assert compose("build", "app").returncode == 0
    assert compose("up", "--wait", "postgres").returncode == 0
    assert compose("stop", "postgres").returncode == 0

    result = compose("run", "--rm", "--no-deps", "app")

    assert result.returncode == 1
    assert result.stdout.splitlines()[1] == UNREACHABLE
    assert len(result.stdout.splitlines()) == 7


def traced_run_ids(web_port: int) -> set[str]:
    """The run ids of the spans the dashboard has received."""
    url = f"http://127.0.0.1:{web_port}/api/telemetry/traces"
    with urllib.request.urlopen(url, timeout=5) as response:
        data = json.load(response)["data"]
    return {
        attribute["value"]["stringValue"]
        for resource in data["resourceSpans"]
        for scope in resource["scopeSpans"]
        for span in scope["spans"]
        if span["name"] == "health"
        for attribute in span["attributes"]
        if attribute["key"] == "run_id"
    }


def wait_for(check: Callable[[], bool], seconds: int = 60) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError, ValueError, KeyError):
            if check():
                return True
        time.sleep(0.5)
    return False


def logs_of(errors: str) -> list[dict[str, Any]]:
    """The app's log lines, without the status lines of Compose."""
    return [json.loads(line) for line in errors.splitlines() if line.startswith("{")]


def health_on_host(project: Path, tracing: str) -> subprocess.CompletedProcess[str]:
    """Run `health` on the host, with the project's `.env` and this tracing setting."""
    environ = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("AIR_", "PG"))
    }
    environ["AIR_PORTFOLIO__ACCOUNTS"] = (
        '[{"id": "main", "broker": "nordnet", "type": "regular", "label": "Synthetic"}]'
    )
    environ["AIR_LOGGING__TRACING"] = tracing
    code = f"import sys\nfrom {main.__module__} import main\nsys.exit(main())"
    return subprocess.run(
        [sys.executable, "-c", code, "health"],
        cwd=project,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


# The README's settings for each side
CONTAINER_TRACING = (
    "AIR_LOGGING__TRACING={exporter: otlp, otlp_endpoint: "
    "'http://aspire-dashboard:18890/v1/traces'}"
)


def test_dashboard_is_optional_local_and_receives_traces(
    project: Path, compose: Compose
) -> None:
    web, otlp = free_port(), free_port()
    write_env(project, f"DASHBOARD_PORT={web}", f"DASHBOARD_OTLP_PORT={otlp}")
    host_tracing = (
        f"{{exporter: otlp, otlp_endpoint: 'http://localhost:{otlp}/v1/traces'}}"
    )

    started = compose("up", "--build")
    assert started.returncode == 0, started.stderr
    assert set(states(compose)) == {"postgres", "app"}

    assert compose("up", "--detach", "aspire-dashboard").returncode == 0
    (container,) = compose("ps", "--quiet", "aspire-dashboard").stdout.split()
    inspected = json.loads(docker("inspect", container).stdout)
    assert inspected[0]["HostConfig"]["PortBindings"] == {
        "18888/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(web)}],
        "18890/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(otlp)}],
    }
    assert wait_for(lambda: traced_run_ids(web) == set())

    on_host = health_on_host(project, host_tracing)
    in_container = compose("run", "--rm", "-e", CONTAINER_TRACING, "app", "health")

    run_ids = set()
    for result in (on_host, in_container):
        assert result.returncode == 0, result.stderr
        assert len(result.stdout.splitlines()) == 7
        logs = logs_of(result.stderr)
        assert [line["event"] for line in logs] == [
            "command_started",
            "command_finished",
        ]
        run_ids.add(logs[0]["run_id"])
    assert wait_for(lambda: traced_run_ids(web) == run_ids)

    assert compose("stop", "aspire-dashboard").returncode == 0
    on_host = health_on_host(project, host_tracing)
    in_container = compose("run", "--rm", "-e", CONTAINER_TRACING, "app", "health")

    for result in (on_host, in_container):
        assert result.returncode == 0, result.stderr
        assert len(result.stdout.splitlines()) == 7
        events = [line["event"] for line in logs_of(result.stderr)]
        assert events == ["command_started", "trace_export_failed", "command_finished"]
