"""The answered range requests for exchange-rate history (spec 034, research R2).

Stored rates alone cannot tell which history has been fetched: the daily request leaves
single rates with gaps between runs. `fx_history_fetches` only gains rows, like
`fx_rates`, with the trigger function of migration 0004. The other tables are not
touched. Every statement can run again: a second upgrade changes nothing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_TABLE = "fx_history_fetches"


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
            sa.Column("base", sa.CHAR(3), nullable=False),
            sa.Column("quote", sa.CHAR(3), nullable=False),
            sa.Column("source", sa.Text, nullable=False),
            sa.Column("year", sa.Integer, nullable=False),
            sa.Column("last_as_of", sa.Date, nullable=False),
            sa.Column("complete", sa.Boolean, nullable=False),
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("base <> quote", name="two_currencies"),
            sa.CheckConstraint("base ~ '^[A-Z]{3}$'", name="base_code"),
            sa.CheckConstraint("quote ~ '^[A-Z]{3}$'", name="quote_code"),
            sa.CheckConstraint("source <> ''", name="source_given"),
        )
    op.execute(f"drop trigger if exists {_TABLE}_append_only on {_TABLE}")
    op.execute(
        f"create trigger {_TABLE}_append_only before update or delete on {_TABLE} "
        "for each row execute function market_data_append_only()"
    )
    op.execute(f"drop trigger if exists {_TABLE}_not_truncated on {_TABLE}")
    op.execute(
        f"create trigger {_TABLE}_not_truncated before truncate on {_TABLE} "
        "for each statement execute function market_data_append_only()"
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
