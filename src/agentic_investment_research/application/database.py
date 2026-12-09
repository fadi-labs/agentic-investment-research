"""The failures of the start-up step that prepares the database.

Here, so that interfaces can catch the error without importing `infrastructure`.
"""

from typing import Literal

DatabaseFailure = Literal[
    "not_set",
    "unreachable",
    "refused",
    "not_allowed",
    "migration_failed",
    "too_slow",
    "newer",
    "other",
]

_NOT_APPLIED = "No migration was applied."
_TEXTS: dict[DatabaseFailure, str] = {
    "not_set": "The database user name or password is not set. Set "
    "AIR_DATABASE__USER and AIR_DATABASE__PASSWORD, for example in .env.",
    "unreachable": 'The database cannot be reached. Start it with "docker compose up '
    '--wait postgres", or check database.host and database.port.',
    "refused": "The database refused the sign-in. Check AIR_DATABASE__USER and "
    "AIR_DATABASE__PASSWORD.",
    "not_allowed": "The database does not exist, and the database user may not "
    "create it. Give the user that right, or check database.name.",
    "migration_failed": f"Database migration {{migration}} failed. {_NOT_APPLIED}",
    "too_slow": f"Preparing the database took too long. {_NOT_APPLIED} Try again, or "
    "raise database.migration_timeout_seconds.",
    "newer": "The database was made by a newer version of the app. Update the app.",
    "other": f"The database could not be prepared. {_NOT_APPLIED}",
}


class DatabaseError(Exception):
    """The database cannot be used. The text is safe to print: it is always fixed."""

    def __init__(self, kind: DatabaseFailure, migration: str | None = None) -> None:
        # The id comes from the app's own migration files
        super().__init__(_TEXTS[kind].format(migration=migration))
        self.kind = kind
        self.migration = migration
