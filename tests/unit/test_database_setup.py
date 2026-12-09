"""What a test run does without Docker. Runs pytest itself, in a new process."""

import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
INTEGRATION_TEST = (
    "tests/integration/test_database_startup.py::test_second_run_changes_nothing"
)
UNIT_TEST = "tests/unit/test_compose.py::test_health_check_uses_tcp"


def closed_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
    return port


def test_integration_tests_fail_without_docker_and_unit_tests_pass() -> None:
    environ = {
        name: value
        for name, value in os.environ.items()
        if name not in ("TEST_POSTGRES_PORT", "PYTEST_XDIST_WORKER")
        and not name.startswith(("PYTEST_", "DOCKER_", "TESTCONTAINERS_"))
    }
    environ["DOCKER_HOST"] = f"tcp://127.0.0.1:{closed_port()}"

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rA"]
        + [INTEGRATION_TEST, UNIT_TEST],
        cwd=ROOT,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert f"PASSED {UNIT_TEST}" in output
    assert f"ERROR {INTEGRATION_TEST}" in output
    assert "\nIntegration tests need Docker. Start it and try again.\n" in output
    assert "skipped" not in output.lower()
