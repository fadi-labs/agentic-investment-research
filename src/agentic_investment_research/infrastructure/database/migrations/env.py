"""Run the migrations on the connection that the start-up step hands over.

There is no `alembic.ini`, so nothing here replaces the log handlers.
"""

from collections.abc import Collection, Mapping

from alembic import context
from alembic.runtime.migration import MigrationContext, MigrationInfo

config = context.config
applied: list[str] = config.attributes.get("applied", [])


def _record(
    ctx: MigrationContext,
    step: MigrationInfo,
    heads: Collection[str],
    run_args: Mapping[str, object],
) -> None:
    """Alembic calls this after each migration, so a failed one is never listed."""
    applied.append(step.up_revision_id or "")


context.configure(
    connection=config.attributes["connection"],
    target_metadata=None,
    on_version_apply=_record,
)
# Inside the caller's transaction, so all pending migrations apply together or not at all
with context.begin_transaction():
    context.run_migrations()
