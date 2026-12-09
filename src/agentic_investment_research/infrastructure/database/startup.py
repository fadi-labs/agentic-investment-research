"""The start-up step: create the database if needed and apply pending migrations.

Every failure becomes one of the fixed kinds in `DatabaseError`. The text of an error
from the database or its libraries is never read, kept or shown.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from time import monotonic

import psycopg
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, event, text
from sqlalchemy.exc import DBAPIError

from agentic_investment_research.application.database import (
    DatabaseError,
    DatabaseFailure,
)
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database.connection import (
    connect,
    remove_libpq_variables,
)

# At INFO, Alembic would add several lines without content to every command
logging.getLogger("alembic").setLevel(logging.WARNING)

MIGRATIONS = Path(__file__).parent / "migrations"
_SERVER_DATABASE = "postgres"  # not a setting: every PostgreSQL server has it
# Any number, the same in each database. Advisory locks belong to one database
_LOCK = 5_0001  # not a setting: identifies the step's lock
_CANCELED = "57014"  # not a setting: PostgreSQL's code for statement_timeout
_NOT_ALLOWED = "42501"  # not a setting: PostgreSQL's code for a missing right
_MAX_TIMEOUT_MS = 2**31 - 1  # not a setting: PostgreSQL's limit
# The caller waits this much longer than the limit, for a server that stops answering
_EXTRA_SECONDS = 0.5
# In short steps, because Ctrl+C does not interrupt a long wait on Windows
_WAIT_STEP_SECONDS = 0.1


def prepare_database(settings: DatabaseSettings, migrations: Path = MIGRATIONS) -> None:
    """Bring the database up to date, or raise `DatabaseError`."""
    if not settings.user or not settings.password:
        raise DatabaseError("not_set")
    remove_libpq_variables()
    failure = _Step(settings, migrations).run()
    if failure is not None:
        # A new error, with no link to the original one and its text
        raise DatabaseError(*failure)


class _Failed(Exception):
    def __init__(self, kind: DatabaseFailure, migration: str | None = None) -> None:
        super().__init__()
        self.kind = kind
        self.migration = migration


type _Failure = tuple[DatabaseFailure, str | None]


class _Step:
    """Runs in a background thread, which the caller stops waiting for in time."""

    def __init__(self, settings: DatabaseSettings, migrations: Path) -> None:
        self._settings = settings
        self._migrations = migrations
        self._deadline = monotonic() + settings.connect_timeout_seconds
        self._connected = False
        self._abandoned = False
        self._failure: _Failure | None = ("other", None)
        self._pending: list[str] = []
        self._applied: list[str] = []  # Alembic adds each migration it has applied

    def run(self) -> _Failure | None:
        thread = threading.Thread(target=self._work, daemon=True)
        thread.start()
        try:
            while thread.is_alive():
                left = self._deadline + _EXTRA_SECONDS - monotonic()
                if left <= 0:
                    return ("too_slow" if self._connected else "unreachable", None)
                thread.join(min(left, _WAIT_STEP_SECONDS))
        finally:
            # A thread that is left behind applies nothing
            self._abandoned = True
        return self._failure

    def _left(self) -> float:
        """Return the seconds left, or stop if there are none."""
        left = self._deadline - monotonic()
        if left <= 0 or self._abandoned:
            raise _Failed("too_slow" if self._connected else "unreachable")
        return left

    def _work(self) -> None:
        try:
            self._prepare()
        except _Failed as failed:
            self._failure = (failed.kind, failed.migration)
        except BaseException:
            self._failure = ("other", None)
        else:
            self._failure = None

    def _prepare(self) -> None:
        settings = self._settings
        try:
            server = connect(settings, _SERVER_DATABASE, self._left())
        except Exception as error:
            raise _Failed(_sign_in_failure(error)) from None
        with server:
            self._left()
            self._deadline = monotonic() + settings.migration_timeout_seconds
            self._connected = True
            self._failing(server, self._create_database)
        try:
            database = connect(
                settings,
                settings.name,
                min(settings.connect_timeout_seconds, self._left()),
            )
        except Exception:
            self._left()  # the connection can fail because the time is up
            raise
        with database:
            self._failing(database, self._migrate)

    def _failing(
        self, connection: Connection, work: Callable[[Connection], None]
    ) -> None:
        """Do the work, and turn any failure into its kind before the connection closes.

        Only the time, the error code and the state of the connection are looked at.
        """
        self._limit_statements(connection)
        raw = connection.connection.dbapi_connection
        try:
            work(connection)
        except _Failed:
            raise
        except Exception as error:
            if _sqlstate(error) == _CANCELED or self._deadline <= monotonic():
                raise _Failed("too_slow") from None
            if raw is None or raw.closed:  # lost halfway
                raise _Failed("other") from None
            if _sqlstate(error) == _NOT_ALLOWED:
                raise _Failed("not_allowed") from None
            failed = [m for m in self._pending if m not in self._applied]
            if failed:
                raise _Failed("migration_failed", failed[0]) from None
            raise _Failed("other") from None

    def _limit_statements(self, connection: Connection) -> None:
        """Before each statement, let PostgreSQL end it when the time is up.

        This also ends a wait for a lock.
        """

        def limit(
            connection: Connection, cursor: psycopg.Cursor[object], *_: object
        ) -> None:
            milliseconds = min(int(self._left() * 1000), _MAX_TIMEOUT_MS)
            # 0 would mean no limit
            cursor.connection.execute(f"set statement_timeout = {max(1, milliseconds)}")

        event.listen(connection.engine, "before_cursor_execute", limit)

    def _create_database(self, server: Connection) -> None:
        """Create the database, under a lock, because two creations at once can fail."""
        server.execution_options(isolation_level="AUTOCOMMIT")
        server.execute(text("select pg_advisory_lock(:key)"), {"key": _LOCK})
        name = self._settings.name
        found = server.execute(
            text("select 1 from pg_database where datname = :name"), {"name": name}
        ).first()
        if found is None:
            quoted = server.dialect.identifier_preparer.quote_identifier(name)
            server.execute(text(f"create database {quoted}"))
        # Closing the connection releases the lock

    def _migrate(self, database: Connection) -> None:
        """Apply the pending migrations in one transaction, all or none."""
        # Starts the transaction. The lock ends with it, so that each migration is
        # applied once
        database.execute(text("select pg_advisory_xact_lock(:key)"), {"key": _LOCK})
        config = Config()
        # ConfigParser would read "%" in the path
        location = str(self._migrations).replace("%", "%%")
        config.set_main_option("script_location", location)
        script = ScriptDirectory.from_config(config)
        ordered = [r.revision for r in reversed(list(script.walk_revisions()))]
        current = MigrationContext.configure(database).get_current_heads()
        if len(current) > 1:
            raise _Failed("other")
        if not set(current) <= set(ordered):
            raise _Failed("newer")
        self._pending = ordered[ordered.index(current[0]) + 1 :] if current else ordered
        if not self._pending:
            return
        config.attributes["connection"] = database
        config.attributes["applied"] = self._applied
        command.upgrade(config, "head")
        self._left()
        database.commit()


def _sqlstate(error: Exception) -> str | None:
    original = error.orig if isinstance(error, DBAPIError) else error
    code = getattr(original, "sqlstate", None)
    return code if isinstance(code, str) else None


def _sign_in_failure(error: Exception) -> DatabaseFailure:
    """Tell a refused sign-in from a server that cannot be reached.

    psycopg gives no error code here, but tells whether the server asked for a password.
    """
    original = error.orig if isinstance(error, DBAPIError) else error
    if isinstance(original, psycopg.OperationalError) and not isinstance(
        original, psycopg.errors.ConnectionTimeout
    ):
        connection = original.pgconn
        if connection is not None and connection.used_password:
            return "refused"
    return "unreachable"
