"""Prices, exchange rates, fetch attempts, provider symbols and request windows.

`price_points` and `fx_rates` are append-only: a trigger refuses update, delete and
truncate, and a unique key on the subject, date, source and value means that a value is
stored once (spec 012, research R11). A changed value for the same date is a new row.
Numbers are `numeric` without precision or scale, so a `Decimal` keeps its value and
scale. The earlier tables are not touched.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_STATES = ("fetched", "unchanged", "failed", "not_fetched")
_REASONS = (
    "timeout",
    "http_error",
    "rate_limit",
    "unauthorised",
    "not_found",
    "invalid_response",
    "currency_mismatch",
    "no_api_key",
    "no_source",
    "symbol_not_found",
    "ambiguous_symbol",
)
_NOTES = ("not_a_session", "currency_from_override")
_APPEND_ONLY = ("price_points", "fx_rates")


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _time() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _positive_and_finite(column: str) -> str:
    # NaN sorts above every number in PostgreSQL, so `> 0` alone would let it in
    return f"{column} > 0 and {column} < 'Infinity'::numeric"


def upgrade() -> None:
    op.create_table(
        "price_points",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("close", sa.Numeric, nullable=False),
        sa.Column("volume", sa.BigInteger),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("adjusted", sa.Boolean, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("retrieved_at", _time(), nullable=False),
        sa.Column("published_at", _time(), nullable=False),
        sa.Column("note", sa.Text),
        sa.CheckConstraint(_positive_and_finite("close"), name="close_positive"),
        sa.CheckConstraint("volume >= 0", name="volume_not_negative"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.CheckConstraint(_in("note", _NOTES), name="note_known"),
    )
    # A value once: the same instrument, date, source and value. A null volume counts
    # as a value of its own
    op.execute(
        "create unique index price_points_value on price_points "
        "(instrument_id, as_of, source, close, coalesce(volume, -1), currency, adjusted)"
    )
    op.create_index(
        "price_points_current",
        "price_points",
        ["instrument_id", sa.text("as_of desc"), sa.text("retrieved_at desc")],
    )
    op.create_table(
        "fx_rates",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("base", sa.CHAR(3), nullable=False),
        sa.Column("quote", sa.CHAR(3), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("rate", sa.Numeric, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("retrieved_at", _time(), nullable=False),
        sa.Column("published_at", _time(), nullable=False),
        sa.CheckConstraint(_positive_and_finite("rate"), name="rate_positive"),
        sa.CheckConstraint("base <> quote", name="two_currencies"),
        sa.CheckConstraint("base ~ '^[A-Z]{3}$'", name="base_code"),
        sa.CheckConstraint("quote ~ '^[A-Z]{3}$'", name="quote_code"),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.UniqueConstraint("base", "quote", "as_of", "source", "rate"),
    )
    op.create_index(
        "fx_rates_current",
        "fx_rates",
        ["base", "quote", sa.text("as_of desc"), sa.text("retrieved_at desc")],
    )
    op.create_table(
        "fetch_attempts",
        sa.Column("subject", sa.Text, primary_key=True),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("attempted_at", _time(), nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("retrieved_at", _time()),
        sa.Column("overrides_hash", sa.Text),
        sa.CheckConstraint(_in("state", _STATES), name="state_known"),
        sa.CheckConstraint(_in("reason", _REASONS), name="reason_known"),
        # A reason goes with a failure or a skip, and only with those
        sa.CheckConstraint(
            "(reason is null) = (state in ('fetched', 'unchanged'))",
            name="reason_with_failure",
        ),
        sa.CheckConstraint(
            "subject ~ '^(instrument:[0-9]+|fx:[A-Z]{3}/[A-Z]{3})$'",
            name="subject_form",
        ),
    )
    op.create_table(
        "provider_symbols",
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            primary_key=True,
        ),
        sa.Column("provider", sa.Text, primary_key=True),
        sa.Column("symbol", sa.Text, nullable=False),
        sa.Column("listing_currency", sa.CHAR(3)),
        sa.Column("origin", sa.Text, nullable=False),
        sa.Column("found_at", _time(), nullable=False),
        sa.CheckConstraint("symbol <> ''", name="symbol_given"),
        sa.CheckConstraint(
            "listing_currency ~ '^[A-Z]{3}$'", name="listing_currency_code"
        ),
        sa.CheckConstraint(_in("origin", ("search", "override")), name="origin_known"),
    )
    op.create_table(
        "request_windows",
        sa.Column("provider", sa.Text, primary_key=True),
        sa.Column("window_start", _time(), primary_key=True),
        sa.Column("requests", sa.Integer, nullable=False),
        sa.CheckConstraint("requests >= 0", name="requests_not_negative"),
    )
    op.execute(
        """
        create function market_data_append_only() returns trigger language plpgsql as $$
        begin
            raise exception 'stored rows of % cannot be changed', tg_table_name;
        end
        $$
        """
    )
    for table in _APPEND_ONLY:
        op.execute(
            f"create trigger {table}_append_only before update or delete on {table} "
            "for each row execute function market_data_append_only()"
        )
        op.execute(
            f"create trigger {table}_not_truncated before truncate on {table} "
            "for each statement execute function market_data_append_only()"
        )


def downgrade() -> None:
    for table in (
        "request_windows",
        "provider_symbols",
        "fetch_attempts",
        "fx_rates",
        "price_points",
    ):
        op.drop_table(table)
    op.execute("drop function market_data_append_only()")
