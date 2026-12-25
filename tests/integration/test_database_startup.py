"""The start-up step against a real PostgreSQL."""

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, quote_plus
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.infrastructure.database.startup import (
    MIGRATIONS,
    prepare_database,
)
from agentic_investment_research.infrastructure.settings.loader import load
from agentic_investment_research.interfaces import composition

type Query = Callable[..., list[tuple[object, ...]]]
type Migrations = Callable[..., Path]

FAKE_USER = "fake_user_Q7w"
FAKE_PASSWORD = "p@/:%$x#y z9Kq"
REFUSED = (
    "The database refused the sign-in. Check AIR_DATABASE__USER and "
    "AIR_DATABASE__PASSWORD."
)


def failure(settings: DatabaseSettings, **changes: object) -> DatabaseError:
    """Run the step and return its error, after checking that it is safe."""
    with pytest.raises(DatabaseError) as raised:
        prepare_database(settings.model_copy(update=changes))
    error = raised.value
    assert error.__cause__ is None
    assert error.__context__ is None
    for secret in (FAKE_USER, FAKE_PASSWORD):
        assert secret not in repr(error)
    return error


@pytest.mark.parametrize(
    "changes",
    [
        {"password": SecretStr(FAKE_PASSWORD)},
        {"user": SecretStr(FAKE_USER), "password": SecretStr(FAKE_PASSWORD)},
    ],
    ids=["wrong password", "wrong user name"],
)
def test_refused_sign_in(
    settings: DatabaseSettings, changes: dict[str, object]
) -> None:
    started = time.monotonic()

    error = failure(settings, connect_timeout_seconds=1, **changes)

    assert str(error) == REFUSED
    assert error.kind == "refused"
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PGHOST", "unknown-host.invalid"),
        ("PGHOSTADDR", "192.0.2.1"),
        ("PGPORT", "1"),
        ("PGDATABASE", "missing_database"),
        ("PGUSER", FAKE_USER),
        ("PGPASSWORD", FAKE_PASSWORD),
        ("PGSERVICE", "missing_service"),
        ("PGREQUIREAUTH", "gss"),
        ("PGTARGETSESSIONATTRS", "standby"),
    ],
)
def test_pg_variables_change_nothing(
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)

    prepare_database(settings.model_copy(update={"connect_timeout_seconds": 2}))


TABLES = """
    select schemaname || '.' || tablename from pg_tables
    where schemaname not in ('pg_catalog', 'information_schema')
    order by 1
"""
# The tables of every migration up to the latest, 0012
MIGRATED = [
    ("public.accounts",),
    ("public.agent_calls",),
    ("public.alembic_version",),
    ("public.benchmarks",),
    ("public.company_directory",),
    ("public.company_matches",),
    ("public.evidence_items",),
    ("public.fetch_attempts",),
    ("public.fundamental_gaps",),
    ("public.fundamentals",),
    ("public.fx_history_fetches",),
    ("public.fx_rates",),
    ("public.import_files",),
    ("public.indicator_values",),
    ("public.instrument_links",),
    ("public.instrument_resolution",),
    ("public.instruments",),
    ("public.portfolio_snapshots",),
    ("public.price_histories",),
    ("public.price_points",),
    ("public.provider_symbols",),
    ("public.request_windows",),
    ("public.research_runs",),
    ("public.snapshot_holdings",),
    ("public.split_events",),
    ("public.split_lists",),
    ("public.structure_results",),
    ("public.transactions",),
]
# Everything in the database that is not part of PostgreSQL itself
OBJECTS = """
    select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname not in ('pg_catalog', 'information_schema', 'pg_toast')
    order by 1
"""


def state(query: Query, name: str) -> tuple[object, ...]:
    """The tables, the current migration and the row version of the version table."""
    return (
        query(name, TABLES),
        query(name, "select version_num, xmin::text from alembic_version"),
    )


def test_missing_database_is_created_and_migrated(
    query: Query, settings: DatabaseSettings
) -> None:
    prepare_database(settings)

    assert query(settings.name, TABLES) == MIGRATED
    assert query(settings.name, "table alembic_version") == [("0012",)]


def test_database_name_may_be_a_reserved_word(
    query: Query, settings: DatabaseSettings
) -> None:
    reserved = settings.model_copy(update={"name": "select"})
    try:
        prepare_database(reserved)

        assert query("select", "table alembic_version") == [("0012",)]
    finally:
        query("postgres", 'drop database if exists "select" with (force)')


def test_second_run_changes_nothing(query: Query, settings: DatabaseSettings) -> None:
    prepare_database(settings)
    before = state(query, settings.name)

    prepare_database(settings)

    assert state(query, settings.name) == before


def test_only_the_missing_migration_is_applied(
    query: Query, settings: DatabaseSettings, migrations: Migrations
) -> None:
    table = "create table kept (id int primary key)"
    prepare_database(settings, migrations(f'op.execute("{table}")'))
    query(settings.name, "insert into kept values (1)")

    later = 'op.execute("create table added (id int)")'
    prepare_database(settings, migrations(f'op.execute("{table}")', later))

    # Applying 0013 again would fail, because the table exists
    assert query(settings.name, "table alembic_version") == [("0014",)]
    assert query(settings.name, "table kept") == [(1,)]
    assert ("public.added",) in query(settings.name, TABLES)


def migrate(settings: DatabaseSettings, postgres_port: int, revision: str) -> None:
    """Run Alembic directly, as a developer would, for a downgrade."""
    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="test",
            password="test",
            host="127.0.0.1",
            port=postgres_port,
            database=settings.name,
        ),
        poolclass=NullPool,
    )
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)


FUNCTIONS = """
    select p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public' order by 1
"""


def test_migrations_upgrade_and_downgrade_cleanly(
    query: Query, settings: DatabaseSettings, postgres_port: int
) -> None:
    prepare_database(settings)
    assert query(settings.name, TABLES) == MIGRATED
    assert query(settings.name, FUNCTIONS) == [
        ("account_ref_once",),
        ("evidence_append_only",),
        ("instruments_identity",),
        ("market_data_append_only",),
        ("refuse_change",),
    ]

    migrate(settings, postgres_port, "base")

    assert query(settings.name, "table alembic_version") == []
    assert query(settings.name, OBJECTS) == [
        ("alembic_version",),
        ("alembic_version_pkc",),
    ]
    assert query(settings.name, FUNCTIONS) == []


# Runs the step in its own process, from a JSON argument, and prints the error's kind
STEP = """
import json, sys, time
from pathlib import Path
from pydantic import SecretStr
from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.application.settings.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)

values = json.loads(sys.argv[1])
start = values.pop("start")
folder = Path(values.pop("migrations"))
for key in ("user", "password"):
    values[key] = SecretStr(values[key])
settings = DatabaseSettings(**values)
time.sleep(max(0, start - time.time()))
try:
    prepare_database(settings, folder)
except DatabaseError as error:
    print(error.kind)
    sys.exit(1)
"""


def step_process(
    settings: DatabaseSettings, folder: Path, start: float
) -> subprocess.Popen[str]:
    values = {
        **settings.model_dump(exclude={"user", "password"}),
        "user": "test",
        "password": "test",
        "migrations": str(folder),
        "start": start,
    }
    return subprocess.Popen(
        [sys.executable, "-c", STEP, json.dumps(values)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )


def test_two_steps_at_once_apply_each_migration_once(
    query: Query, settings: DatabaseSettings, migrations: Migrations
) -> None:
    # Applying it twice would fail on the table, and add a second row
    folder = migrations(
        'op.execute("create table counted (id int)")\n'
        'op.execute("select pg_sleep(0.5)")\n'
        'op.execute("insert into counted values (1)")'
    )
    # After both have imported everything
    start = time.time() + 5
    steps = [step_process(settings, folder, start) for _ in range(2)]

    results = [(step.wait(timeout=60), step.communicate()[0]) for step in steps]

    assert results == [(0, ""), (0, "")]
    assert query(settings.name, "table counted") == [(1,)]
    assert query(settings.name, "table alembic_version") == [("0013",)]


NOT_ALLOWED = (
    "The database does not exist, and the database user may not create it. Give the "
    "user that right, or check database.name."
)
TOO_SLOW = (
    "Preparing the database took too long. No migration was applied. Try again, or "
    "raise database.migration_timeout_seconds."
)
NEWER = "The database was made by a newer version of the app. Update the app."
OTHER = "The database could not be prepared. No migration was applied."


def test_user_who_may_not_create_the_database(
    query: Query, settings: DatabaseSettings
) -> None:
    role = f"limited_{uuid4().hex}"
    query("postgres", f"create role {role} login password 'test'")
    try:
        error = failure(settings, user=SecretStr(role))

        assert str(error) == NOT_ALLOWED
        assert error.kind == "not_allowed"
        found = f"select 1 from pg_database where datname = '{settings.name}'"
        assert query("postgres", found) == []
    finally:
        query("postgres", f"drop role {role}")


KEPT = 'op.execute("create table kept (id int)")\nop.execute("insert into kept values (1)")'
FIRST = 'op.execute("create table first (id int)")'


@pytest.fixture
def kept(
    query: Query, settings: DatabaseSettings, migrations: Migrations
) -> DatabaseSettings:
    """A database at migration 0013, with one row in the table `kept`."""
    prepare_database(settings, migrations(KEPT))
    return settings


def assert_unchanged(query: Query, settings: DatabaseSettings) -> None:
    assert query(settings.name, "table alembic_version") == [("0013",)]
    assert query(settings.name, "table kept") == [(1,)]
    assert ("public.first",) not in query(settings.name, TABLES)


def failure_in(
    settings: DatabaseSettings, folder: Path, **changes: object
) -> tuple[DatabaseError, float]:
    started = time.monotonic()
    with pytest.raises(DatabaseError) as raised:
        prepare_database(settings.model_copy(update=changes), folder)
    error = raised.value
    assert error.__cause__ is None
    assert error.__context__ is None
    for secret in (FAKE_USER, FAKE_PASSWORD):
        assert secret not in repr(error)
    return error, time.monotonic() - started


@pytest.mark.parametrize(
    "failing",
    [
        # The error from PostgreSQL contains the table name
        f"op.execute('select * from \"{FAKE_USER} {FAKE_PASSWORD}\"')",
        f"raise RuntimeError({FAKE_USER!r} + {FAKE_PASSWORD!r})",
    ],
    ids=["SQL error", "Python error"],
)
def test_failed_migration_applies_nothing(
    query: Query, kept: DatabaseSettings, migrations: Migrations, failing: str
) -> None:
    error, _ = failure_in(kept, migrations(KEPT, FIRST, failing))

    assert str(error) == "Database migration 0015 failed. No migration was applied."
    assert error.kind == "migration_failed"
    assert_unchanged(query, kept)


@pytest.mark.parametrize(
    "slow",
    [
        'op.execute("select pg_sleep(30)")',
        'for _ in range(10000):\n    op.execute("select pg_sleep(0.01)")',
        "import time\ntime.sleep(30)",
    ],
    ids=["one long statement", "many short statements", "slow Python code"],
)
def test_slow_migration_stops_in_time_and_applies_nothing(
    query: Query, kept: DatabaseSettings, migrations: Migrations, slow: str
) -> None:
    error, seconds = failure_in(
        kept, migrations(KEPT, FIRST, slow), migration_timeout_seconds=1
    )

    assert str(error) == TOO_SLOW
    assert error.kind == "too_slow"
    assert seconds < 2
    assert_unchanged(query, kept)


def test_wait_for_a_locked_table_stops_in_time(
    query: Query, kept: DatabaseSettings, migrations: Migrations, postgres_port: int
) -> None:
    folder = migrations(KEPT, FIRST, 'op.execute("insert into kept values (2)")')
    with psycopg.connect(
        host="127.0.0.1",
        port=postgres_port,
        user="test",
        password="test",
        dbname=kept.name,
    ) as locking:
        locking.execute("lock table kept")

        error, seconds = failure_in(kept, folder, migration_timeout_seconds=1)

        locking.rollback()
    assert str(error) == TOO_SLOW
    assert seconds < 2
    assert_unchanged(query, kept)


def test_unknown_migration_is_left_as_it_was(
    query: Query, kept: DatabaseSettings, migrations: Migrations
) -> None:
    query(kept.name, "update alembic_version set version_num = '9999'")

    error, _ = failure_in(kept, migrations(KEPT, FIRST))

    assert str(error) == NEWER
    assert error.kind == "newer"
    assert query(kept.name, "table alembic_version") == [("9999",)]
    assert ("public.first",) not in query(kept.name, TABLES)


def test_lost_connection_is_another_failure(
    query: Query, kept: DatabaseSettings, migrations: Migrations
) -> None:
    lost = 'op.execute("select pg_terminate_backend(pg_backend_pid())")'

    error, _ = failure_in(kept, migrations(KEPT, FIRST, lost))

    assert str(error) == OTHER
    assert error.kind == "other"
    assert_unchanged(query, kept)


class FreezingProxy:
    """Forwards to PostgreSQL until a statement contains the marker, then goes silent."""

    MARKER = b"freeze_here"

    def __init__(self, port: int) -> None:
        self._target = port
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self._frozen = threading.Event()
        self._sockets: list[socket.socket] = [self._listener]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client = self._listener.accept()[0]
            except OSError:
                return
            server = socket.create_connection(("127.0.0.1", self._target))
            self._sockets += [client, server]
            for source, target in ((client, server), (server, client)):
                threading.Thread(
                    target=self._forward, args=(source, target), daemon=True
                ).start()

    def _forward(self, source: socket.socket, target: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                if self.MARKER in data:
                    self._frozen.set()
                if self._frozen.is_set():
                    continue  # read, and never pass on
                target.sendall(data)
        except OSError:
            pass

    def close(self) -> None:
        for each in self._sockets:
            each.close()


def test_server_that_stops_answering_during_a_migration(
    query: Query, kept: DatabaseSettings, migrations: Migrations, postgres_port: int
) -> None:
    proxy = FreezingProxy(postgres_port)
    frozen = f'op.execute("select 1 -- {FreezingProxy.MARKER.decode()}")'
    try:
        error, seconds = failure_in(
            kept,
            migrations(KEPT, FIRST, frozen),
            port=proxy.port,
            migration_timeout_seconds=2,
        )
    finally:
        proxy.close()

    assert str(error) == TOO_SLOW
    assert seconds < 3
    assert_unchanged(query, kept)


# A command's logging and tracing, as in the CLI, around the step
COMMAND = """
import logging, sys
from pathlib import Path
from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.interfaces import composition
from agentic_investment_research.infrastructure.database import startup

composition.prepare_telemetry()
loaded = composition.load_settings()
logger = logging.getLogger(composition.__name__)
log = composition.start_command_log(loaded, "0" * 32, logger, "health")
span = composition.start_command_span(loaded, "0" * 32, "health")
try:
    startup.prepare_database(loaded.settings.database, Path(sys.argv[1]))
except DatabaseError as error:
    print(error, file=sys.stderr)
    outcome = "failed"
else:
    outcome = "ok"
span.end(outcome, None)
log.finish(outcome)
"""
CONFIG = Path(__file__).parents[2] / "config"


def run_command(
    tmp_path: Path,
    settings: DatabaseSettings,
    folder: Path,
    level: str,
    user: str = "test",
    password: str = "test",
) -> list[str]:
    """Run the step in a new process, and return the lines on standard error."""
    root = tmp_path / "root"
    if not root.exists():
        shutil.copytree(CONFIG, root / "config", ignore=shutil.ignore_patterns("local"))
    environ = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("AIR_", "OTEL_"))
    }
    environ |= {
        "PYTHONIOENCODING": "utf8",
        "AIR_PROFILE": "test",
        "AIR_LOGGING__LEVEL": level,
        "AIR_LOGGING__TRACING": "{exporter: console}",
        "AIR_PORTFOLIO__ACCOUNTS": (
            '[{"id": "main", "broker": "nordnet", "type": "regular", '
            '"label": "Synthetic"}]'
        ),
        "AIR_DATABASE__PORT": str(settings.port),
        "AIR_DATABASE__NAME": settings.name,
        "AIR_DATABASE__USER": user,
        "AIR_DATABASE__PASSWORD": password,
    }
    result = subprocess.run(
        [sys.executable, "-c", COMMAND, str(folder)],
        cwd=root,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.stdout == ""
    return result.stderr.splitlines()


def assert_safe(lines: list[str], message: str | None) -> None:
    """Every line is JSON or the message, and nothing private or technical is shown."""
    if message:
        lines.remove(message)
    for line in lines:
        json.loads(line)
    output = "\n".join(lines).lower()
    for secret in (FAKE_USER, FAKE_PASSWORD):
        for form in (secret, quote(secret), quote_plus(secret), quote(secret, "")):
            assert form.lower() not in output
    for technical in (
        "traceback",
        "select",
        "create",
        "does not exist",
        "psycopg",
        ".py",
    ):
        assert technical not in output


@pytest.mark.parametrize("level", ["DEBUG", "INFO"])
def test_output_is_safe_at_every_level(
    tmp_path: Path, settings: DatabaseSettings, migrations: Migrations, level: str
) -> None:
    lines = run_command(tmp_path, settings, MIGRATIONS, level)
    assert_safe(lines, None)

    refused = run_command(
        tmp_path, settings, MIGRATIONS, level, FAKE_USER, FAKE_PASSWORD
    )
    assert_safe(refused, REFUSED)

    failing = f"op.execute('select * from \"{FAKE_USER} {FAKE_PASSWORD}\"')"
    failed = run_command(tmp_path, settings, migrations(failing), level)
    assert_safe(failed, "Database migration 0013 failed. No migration was applied.")


def test_successful_step_adds_no_library_lines_at_info(
    tmp_path: Path, settings: DatabaseSettings
) -> None:
    lines = run_command(tmp_path, settings, MIGRATIONS, "INFO")

    events = [json.loads(line).get("event") for line in lines]
    assert "library_message" not in events
    assert events[0] == "command_started"
    assert events[-1] == "command_finished"


# Presses Ctrl+C after two seconds, and prints how long the step took to stop then
INTERRUPTED = """
import _thread, sys, threading, time
from pathlib import Path
from pydantic import SecretStr
from agentic_investment_research.application.settings.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)

settings = DatabaseSettings(
    host="127.0.0.1",
    port=int(sys.argv[1]),
    name=sys.argv[2],
    connect_timeout_seconds=5,
    migration_timeout_seconds=60,
    user=SecretStr("test"),
    password=SecretStr("test"),
)
pressed = []

def press() -> None:
    time.sleep(2)
    pressed.append(time.monotonic())
    _thread.interrupt_main()

threading.Thread(target=press, daemon=True).start()
try:
    prepare_database(settings, Path(sys.argv[3]))
except KeyboardInterrupt:
    print(time.monotonic() - pressed[0])
    sys.exit(130)
"""


def test_ctrl_c_during_a_migration_applies_nothing(
    query: Query, settings: DatabaseSettings, migrations: Migrations
) -> None:
    folder = migrations(
        'op.execute("create table interrupted (id int)")\n'
        'op.execute("select pg_sleep(30)")'
    )

    result = subprocess.run(
        [sys.executable, "-c", INTERRUPTED, str(settings.port), settings.name, folder],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert result.returncode == 130, result.stderr
    assert float(result.stdout) < 2
    # Neither the baseline nor the interrupted migration
    assert query(settings.name, TABLES) == []


def test_demo_and_dev_never_see_the_prod_database(
    query: Query, postgres_port: int, tmp_path: Path
) -> None:
    shutil.copytree(CONFIG, tmp_path / "config", ignore=shutil.ignore_patterns("local"))
    names = {"prod": "research", "demo": "research_demo", "dev": "research_dev"}

    def step(profile: str) -> None:
        environ = {
            "AIR_PROFILE": profile,
            "AIR_DATABASE__PORT": str(postgres_port),
            "AIR_DATABASE__USER": "test",
            "AIR_DATABASE__PASSWORD": "test",
            "AIR_PORTFOLIO__ACCOUNTS": (
                '[{"id": "main", "broker": "nordnet", "type": "regular", '
                '"label": "Synthetic"}]'
            ),
        }
        loaded = load(Settings, tmp_path, environ)
        assert loaded.settings.database.name == names[profile]
        composition.prepare_database(loaded)

    def drop_all() -> None:
        for name in names.values():
            query("postgres", f"drop database if exists {name} with (force)")

    drop_all()
    try:
        step("prod")
        query("research", "create table holdings (id int)")
        query("research", "insert into holdings values (7)")
        before = state(query, "research")

        step("demo")
        step("dev")

        for name in ("research_demo", "research_dev"):
            assert query(name, TABLES) == MIGRATED
        assert state(query, "research") == before
        assert query("research", "table holdings") == [(7,)]
    finally:
        drop_all()


def test_tests_never_connect_to_the_investors_database() -> None:
    """As with a running Compose database and a filled-in .env."""
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.1)
    connections: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        while not stop.is_set():
            try:
                connections.append(listener.accept()[0])
            except OSError:
                pass

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    environ = {
        **os.environ,
        "AIR_DATABASE__HOST": "127.0.0.1",
        "AIR_DATABASE__PORT": str(listener.getsockname()[1]),
        "AIR_DATABASE__USER": FAKE_USER,
        "AIR_DATABASE__PASSWORD": FAKE_PASSWORD,
    }
    tests = [
        f"{Path(__file__).as_posix()}::{name}"
        for name in (
            "test_second_run_changes_nothing",
            "test_missing_database_is_created_and_migrated",
        )
    ]
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *tests],
            cwd=Path(__file__).parents[2],
            env=environ,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
    finally:
        stop.set()
        thread.join()
        listener.close()

    assert result.returncode == 0, result.stdout
    assert "2 passed" in result.stdout
    assert connections == []
