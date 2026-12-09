import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from pydantic import SecretStr

from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database import (
    migrations as migrations_package,
)

type Query = Callable[..., list[tuple[object, ...]]]


@pytest.fixture(scope="session", autouse=True)
def postgres_port() -> int:
    """The port of the throwaway server that `tests/conftest.py` or CI started."""
    port = os.environ.get("TEST_POSTGRES_PORT")
    if not port:
        pytest.fail("Integration tests need Docker. Start it and try again.", False)
    return int(port)


@pytest.fixture
def query(postgres_port: int) -> Query:
    """Run one statement in a database of the throwaway server, as its owner."""

    def run(database: str, statement: str | sql.Composed) -> list[tuple[object, ...]]:
        with psycopg.connect(
            host="127.0.0.1",
            port=postgres_port,
            user="test",
            password="test",
            dbname=database,
            autocommit=True,
        ) as connection:
            cursor = connection.execute(statement)  # type: ignore[arg-type]
            return cursor.fetchall() if cursor.description else []

    return run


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


@pytest.fixture
def settings(postgres_port: int, new_name: Callable[[], str]) -> DatabaseSettings:
    """Settings with a new database name, which never come from the repository's .env."""
    return DatabaseSettings(
        host="127.0.0.1",
        port=postgres_port,
        name=new_name(),
        connect_timeout_seconds=5,
        migration_timeout_seconds=30,
        user=SecretStr("test"),
        password=SecretStr("test"),
    )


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
