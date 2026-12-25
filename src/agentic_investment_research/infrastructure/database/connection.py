"""The only place that connects to the database, with values from the settings only."""

import math
import os

import psycopg
from sqlalchemy import Connection, create_engine
from sqlalchemy.pool import NullPool

from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)


def remove_libpq_variables() -> None:
    """Keep `PG*` variables from changing the server, database or user, as libpq lets them."""
    for name in [name for name in os.environ if name.upper().startswith("PG")]:
        del os.environ[name]


def connect(
    settings: DatabaseSettings, database: str, timeout_seconds: float
) -> Connection:
    """Open one connection, without a pool. The caller closes it."""
    assert settings.user and settings.password  # checked by the caller

    def new_connection() -> psycopg.Connection[tuple[object, ...]]:
        # Separate values, never a URL, so that no character needs escaping
        return psycopg.connect(
            host=settings.host,
            port=settings.port,
            dbname=database,
            user=settings.user.get_secret_value() if settings.user else "",
            password=settings.password.get_secret_value() if settings.password else "",
            connect_timeout=max(1, math.ceil(timeout_seconds)),
            sslmode="disable",
            gssencmode="disable",
        )

    engine = create_engine(
        "postgresql+psycopg://",
        creator=new_connection,
        poolclass=NullPool,
        hide_parameters=True,
    )
    return engine.connect()
