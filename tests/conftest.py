"""Shared fixtures. Starts one PostgreSQL for a run that includes `tests/integration`."""

import logging
import os
import shutil
import sys
import threading
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from tests.support.secrets import FAKE_SECRETS

# Every test runs with the network guard (docs/architecture/test-strategy.md)
pytest_plugins = ["tests.network_guard.plugin"]

ROOT = Path(__file__).parents[1]
INTEGRATION = Path(__file__).parent / "integration"
PORT = "TEST_POSTGRES_PORT"


def _includes_integration(config: pytest.Config) -> bool:
    paths = [
        (config.invocation_params.dir / argument.split("::")[0]).resolve()
        for argument in config.args
    ]
    return any(
        path.is_relative_to(INTEGRATION) or INTEGRATION.is_relative_to(path)
        for path in paths
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Timing tests run only when asked for: `pytest -m slow`."""
    if "slow" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="a timing test: run it with -m slow")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


# First, because pytest-xdist starts its workers here, and they inherit the variable
@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    config = session.config
    if (
        hasattr(config, "workerinput")
        or config.option.collectonly
        or os.environ.get(PORT)
        or not _includes_integration(config)
    ):
        return

    from docker.errors import DockerException
    from testcontainers.community.postgres import PostgresContainer

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    image = compose["services"]["postgres"]["image"]
    try:
        postgres = PostgresContainer(
            image, username="test", password="test", dbname="postgres", driver=None
        )
        config.add_cleanup(postgres.stop)
        postgres.start()
        port = postgres.get_exposed_port(5432)
    except DockerException:
        return  # every integration test then fails, and the unit tests still run
    os.environ[PORT] = str(port)
    config.add_cleanup(lambda: os.environ.pop(PORT, None))


@pytest.fixture
def fake_secrets() -> dict[str, str]:
    """The ten environment-only settings, each with a distinct fake value."""
    return dict(FAKE_SECRETS)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A folder with the real `config/`, but never the maintainer's own settings."""
    shutil.copytree(
        ROOT / "config", tmp_path / "config", ignore=shutil.ignore_patterns("local")
    )
    return tmp_path


@pytest.fixture
def restored_process() -> Iterator[None]:
    """Undo what telemetry changes in the process, which the app itself never does."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    hooks = sys.excepthook, threading.excepthook, sys.unraisablehook
    # Pytest's own hooks would hide what Python prints
    sys.excepthook = sys.__excepthook__
    threading.excepthook = threading.__excepthook__
    sys.unraisablehook = sys.__unraisablehook__
    environment = dict(os.environ)
    with warnings.catch_warnings():
        yield
        logging.captureWarnings(False)
    root.handlers[:] = handlers
    root.setLevel(level)
    sys.excepthook, threading.excepthook, sys.unraisablehook = hooks
    os.environ.clear()
    os.environ.update(environment)


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """`import` also updates market data. Tests that do not give it a transport must
    never reach the network, so the real one answers every request as refused."""
    from tests.support.market_data_fakes import OfflineTransport

    monkeypatch.setattr(
        "agentic_investment_research.infrastructure.market_data.http.HttpProviderTransport",
        OfflineTransport,
    )
