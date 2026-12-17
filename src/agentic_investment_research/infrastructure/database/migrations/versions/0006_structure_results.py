"""Market structure results (spec 021, data-model.md).

`structure_results` is append-only, like the indicator values: the trigger of migration
0004 refuses update, delete and truncate. The content is JSON with its prices as decimal
strings, so that none is ever read as a float.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_KINDS = ("swings", "market_state", "zones")
_REASONS = (
    "no_history",
    "splits_pending",
    "adjustment_off",
    "insufficient_history",
    "missing_high_low",
    "insufficient_swings",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def upgrade() -> None:
    op.create_table(
        "structure_results",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("needed", sa.Integer),
        sa.Column("available", sa.Integer),
        sa.Column("parameters", JSONB, nullable=False),
        sa.Column("parameters_key", sa.Text, nullable=False),
        sa.Column("content", JSONB),
        sa.Column("source_series", JSONB, nullable=False),
        sa.Column("series_key", sa.Text, nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(_in("kind", _KINDS), name="kind_known"),
        sa.CheckConstraint(_in("status", ("ok", "unavailable")), name="status_known"),
        sa.CheckConstraint(_in("reason", _REASONS), name="reason_known"),
        # Content goes with `ok` and a reason with `unavailable`: an unavailable result
        # never holds a label, swing, band or count (spec 021, REQ-010)
        sa.CheckConstraint(
            "(status = 'ok' and content is not null and reason is null) or "
            "(status = 'unavailable' and content is null and reason is not null)",
            name="status_matches_content",
        ),
        sa.CheckConstraint(
            "(needed is not null) = coalesce(reason = 'insufficient_history', false) "
            "and (needed is null) = (available is null) "
            "and coalesce(needed, 0) >= 0 and coalesce(available, 0) >= 0",
            name="needed_with_available",
        ),
        sa.CheckConstraint("series_key ~ '^[0-9a-f]{64}$'", name="series_key_form"),
        sa.UniqueConstraint(
            "instrument_id", "as_of", "kind", "parameters_key", "series_key"
        ),
    )
    op.create_index(
        "structure_results_current",
        "structure_results",
        [
            "instrument_id",
            "kind",
            "parameters_key",
            sa.text("as_of desc"),
            sa.text("computed_at desc"),
        ],
    )
    op.execute(
        "create trigger structure_results_append_only before update or delete on "
        "structure_results for each row execute function market_data_append_only()"
    )
    op.execute(
        "create trigger structure_results_not_truncated before truncate on "
        "structure_results for each statement "
        "execute function market_data_append_only()"
    )


def downgrade() -> None:
    op.drop_table("structure_results")
