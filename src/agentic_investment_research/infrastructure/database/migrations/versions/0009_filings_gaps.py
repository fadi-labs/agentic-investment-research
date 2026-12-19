"""Why a fundamental was not read, and the ticker of a company match (spec 024).

`fundamental_gaps` holds, per company and concept, the reason that the last fetch found no
figure (`not_reported` or `unit_mismatch`), so that a read can say why a figure is
unavailable (REQ-012). It is the state of the last fetch, replaced whole by the next one,
like `fetch_attempts`; it is not evidence and not append-only. `company_matches` gets the
ticker the match was made for, so that a match made for another ticker is made again. A
match stored before this has no ticker, so it is made again once.

Every statement can run again: a second upgrade changes nothing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_CONCEPTS = (
    "revenue",
    "net_income",
    "operating_income",
    "diluted_eps",
    "total_assets",
    "total_liabilities",
    "stockholders_equity",
    "operating_cash_flow",
    "shares_outstanding",
)
_REASONS = ("not_reported", "unit_mismatch")


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def upgrade() -> None:
    op.execute("alter table company_matches add column if not exists ticker text")
    if not sa.inspect(op.get_bind()).has_table("fundamental_gaps"):
        op.create_table(
            "fundamental_gaps",
            sa.Column(
                "instrument_id",
                sa.BigInteger,
                sa.ForeignKey("instruments.id"),
                primary_key=True,
            ),
            sa.Column("source", sa.Text, primary_key=True),
            sa.Column("concept", sa.Text, primary_key=True),
            sa.Column("reason", sa.Text, nullable=False),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(_in("concept", _CONCEPTS), name="gap_concept_known"),
            sa.CheckConstraint(_in("reason", _REASONS), name="gap_reason_known"),
            sa.CheckConstraint("source <> ''", name="gap_source_given"),
        )


def downgrade() -> None:
    op.drop_table("fundamental_gaps")
    op.execute("alter table company_matches drop column if exists ticker")
