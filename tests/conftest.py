"""Start one PostgreSQL for a test run that includes `tests/integration`."""

import os
from pathlib import Path

import pytest
import yaml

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
