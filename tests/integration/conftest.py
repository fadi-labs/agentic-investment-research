import json
import os
import shutil
import subprocess
import traceback
from collections.abc import Callable, Generator, Iterator
from functools import partial
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from pydantic import SecretStr

from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.infrastructure.database import (
    migrations as migrations_package,
)
from agentic_investment_research.infrastructure.database import startup
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.demo_support import (  # noqa: F401
    example_loaded,
    imported_policy_demo,
    loaded,
)
from tests.integration.stack import Compose, copy_project, docker

type Query = Callable[..., list[tuple[object, ...]]]


START_UP_ERRORS = pytest.StashKey[list[str]]()


@pytest.fixture(autouse=True)
def keep_start_up_errors(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep what the start-up step hides, for the report of a test that fails.

    The app shows only a fixed text, which leaves a failure in CI without a cause.
    Nothing is printed, so tests that read the output see no difference.
    """
    found = request.node.stash.setdefault(START_UP_ERRORS, [])
    prepare = startup._Step._prepare

    def keeping(step: startup._Step) -> None:
        try:
            prepare(step)
        except BaseException as error:
            # `from None` hides the first error from a traceback, but keeps it here
            cause: BaseException | None = error
            while cause is not None:
                found.append("".join(traceback.format_exception_only(cause)))
                cause = cause.__context__
            raise

    monkeypatch.setattr(startup._Step, "_prepare", keeping)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    errors = item.stash.get(START_UP_ERRORS, [])
    if report.failed and errors:
        report.sections.append(("Errors of the start-up step", "".join(errors)))
    return report


@pytest.fixture(autouse=True)
def one_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give each effective test installation one synthetic Nordnet account."""
    account = {
        "id": "main",
        "broker": "nordnet",
        "type": "regular",
        "label": "Synthetic",
    }
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))


@pytest.fixture(scope="session", autouse=True)
def postgres_port() -> int:
    """The port of the throwaway server that `tests/conftest.py` or CI started."""
    port = os.environ.get("TEST_POSTGRES_PORT")
    if not port:
        pytest.fail("Integration tests need Docker. Start it and try again.", False)
    return int(port)


def run_statement(
    port: int, database: str, statement: str | sql.Composed
) -> list[tuple[object, ...]]:
    with psycopg.connect(
        host="127.0.0.1",
        port=port,
        user="test",
        password="test",
        dbname=database,
        autocommit=True,
    ) as connection:
        cursor = connection.execute(statement)  # type: ignore[arg-type]
        return cursor.fetchall() if cursor.description else []


@pytest.fixture
def query(postgres_port: int) -> Query:
    """Run one statement in a database of the throwaway server, as its owner."""

    return partial(run_statement, postgres_port)


@pytest.fixture
def new_name(query: Query) -> Iterator[Callable[[], str]]:
    """Give names of databases that do not exist yet, and drop them afterwards."""
    names: list[str] = []

    def new() -> str:
        names.append(f"test_{uuid4().hex}")
        return names[-1]

    yield new
    for name in names:
        query("postgres", f"drop database if exists {name} with (force)")


def database_settings(port: int, name: str) -> DatabaseSettings:
    return DatabaseSettings(
        host="127.0.0.1",
        port=port,
        name=name,
        connect_timeout_seconds=5,
        migration_timeout_seconds=30,
        user=SecretStr("test"),
        password=SecretStr("test"),
    )


@pytest.fixture
def settings(postgres_port: int, new_name: Callable[[], str]) -> DatabaseSettings:
    """Settings with a new database name, which never come from the repository's .env."""
    return database_settings(postgres_port, new_name())


@pytest.fixture(scope="session")
def template_database(postgres_port: int) -> Iterator[str]:
    """A migrated database, made once by each worker. Nothing connects to it again."""
    name = f"test_template_{uuid4().hex}"
    prepare_database(database_settings(postgres_port, name))
    yield name
    run_statement(postgres_port, "postgres", f"drop database {name} with (force)")


@pytest.fixture
def migrated(
    settings: DatabaseSettings, template_database: str, query: Query
) -> DatabaseSettings:
    """`settings`, with its database already migrated.

    A copy of the template, because migrating each test's database took most of the
    run. Tests of the start-up step use `settings` and migrate for themselves.
    """
    query("postgres", f"create database {settings.name} template {template_database}")
    return settings


MIGRATIONS = Path(migrations_package.__file__).parent

type Migrations = Callable[..., Path]


@pytest.fixture
def migrations(tmp_path: Path) -> Migrations:
    """Make a migrations folder: the real ones, then one test migration per body.

    A body is the code of `upgrade()`, which can use `op`. Ids go on from the last
    real migration. Call it again with more bodies to add migrations.
    """
    calls = 0

    def make(*bodies: str) -> Path:
        nonlocal calls
        calls += 1
        folder = tmp_path / f"migrations_{calls}"
        shutil.copytree(
            MIGRATIONS, folder, ignore=shutil.ignore_patterns("__pycache__")
        )
        previous = max(p.name[:4] for p in (folder / "versions").glob("[0-9]*.py"))
        for body in bodies:
            revision = f"{int(previous) + 1:04}"
            code = (
                "from alembic import op\n\n"
                f"revision = {revision!r}\ndown_revision = {previous!r}\n\n\n"
                "def upgrade() -> None:\n"
                + "".join(f"    {line}\n" for line in body.splitlines())
                + "\n\ndef downgrade() -> None:\n    pass\n"
            )
            (folder / "versions" / f"{revision}_test.py").write_text(
                code, encoding="utf-8"
            )
            previous = revision
        return folder

    return make


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A copy of the project, where each test writes its own `.env` and `config/local/`.

    Compose resolves the build context and the app's mounts against this folder, so
    the repository's own `.env` and `config/local/` are never read.
    """
    return copy_project(tmp_path / "project")


@pytest.fixture
def app_image() -> Iterator[str]:
    """A name for this test's own app image, removed afterwards.

    Unique per test, so parallel workers never share or replace one, and the
    developer's own `agentic-investment-research:local` is never touched.
    """
    name = f"air-test-{uuid4().hex[:12]}:local"
    yield name
    docker("image", "rm", "--force", name)


@pytest.fixture
def compose(project: Path, app_image: str) -> Iterator[Compose]:
    """Run Docker Compose with this test's own project and `.env`, then remove both."""
    name = f"air-test-{uuid4().hex[:12]}"
    environ = {
        variable: value
        for variable, value in os.environ.items()
        if not variable.upper().startswith(("AIR_", "COMPOSE_", "DASHBOARD_"))
    }
    # Overrides .env too
    environ["APP_IMAGE"] = app_image

    def run(*arguments: str, timeout: int = 600) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                name,
                "--project-directory",
                str(project),
                "--file",
                str(project / "docker-compose.yml"),
                "--env-file",
                str(project / ".env"),
                *arguments,
            ],
            env=environ,
            capture_output=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )

    yield run
    # Its own containers and volume only. Needs credentials to read the file
    (project / ".env").write_text(
        "AIR_DATABASE__USER=x\nAIR_DATABASE__PASSWORD=x\n", encoding="utf-8"
    )
    run("--profile", "dashboard", "down", "--volumes", "--timeout", "1")
