"""Price history and technical indicators (spec 013, data-model.md).

`price_points` gains the day's high and low, and whether the provider already adjusted the
volume for splits. Existing rows get `volume_adjusted` as what EODHD gave: its volume is
split-adjusted, no other source's is. The unique key is rebuilt to include the new
columns, so a bar whose high, low or volume was rewritten is a new row beside the old one.

`split_lists`, `split_events` and `indicator_values` are append-only, like the prices: the
trigger of migration 0004 refuses update, delete and truncate. `price_histories` is
state, replaced as `fetch_attempts` is. The attempts of a history or a split list use the
subjects `history:<id>` and `splits:<id>`, so the subject check of `fetch_attempts` is
widened. Numbers are `numeric` without precision or scale.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_STATES = ("complete", "limited", "pending", "failed", "no_source")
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
_NAMES = (
    "sma",
    "ema",
    "macd",
    "rsi",
    "atr",
    "range_52w",
    "volume_ratio",
    "relative_strength",
)
_COMPONENTS = ("", "line", "signal", "histogram", "from_high", "from_low")
_UNAVAILABLE = (
    "insufficient_history",
    "no_history",
    "splits_pending",
    "no_benchmark",
    "benchmark_history",
    "own_benchmark",
    "missing_volume",
    "no_volume",
    "missing_high_low",
    "no_price_change",
)
_APPEND_ONLY = ("split_lists", "split_events", "indicator_values")
_OLD_SUBJECT = "subject ~ '^(instrument:[0-9]+|fx:[A-Z]{3}/[A-Z]{3})$'"
_NEW_SUBJECT = "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3})$'"


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _time() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _positive_and_finite(column: str) -> str:
    # NaN sorts above every number in PostgreSQL, so `> 0` alone would let it in
    return f"{column} > 0 and {column} < 'Infinity'::numeric"


def _finite(column: str) -> str:
    return f"{column} > '-Infinity'::numeric and {column} < 'Infinity'::numeric"


def upgrade() -> None:
    _widen_price_points()
    op.drop_constraint("subject_form", "fetch_attempts", type_="check")
    op.create_check_constraint("subject_form", "fetch_attempts", _NEW_SUBJECT)
    _create_split_tables()
    _create_price_histories()
    _create_indicator_values()
    for table in _APPEND_ONLY:
        op.execute(
            f"create trigger {table}_append_only before update or delete on {table} "
            "for each row execute function market_data_append_only()"
        )
        op.execute(
            f"create trigger {table}_not_truncated before truncate on {table} "
            "for each statement execute function market_data_append_only()"
        )


def _widen_price_points() -> None:
    op.add_column("price_points", sa.Column("high", sa.Numeric))
    op.add_column("price_points", sa.Column("low", sa.Numeric))
    op.add_column(
        "price_points",
        sa.Column(
            "volume_adjusted", sa.Boolean, nullable=False, server_default=sa.false()
        ),
    )
    # The rows are append-only, so the trigger is off for the one backfill of the column
    op.execute("alter table price_points disable trigger price_points_append_only")
    op.execute("update price_points set volume_adjusted = true where source = 'eodhd'")
    op.execute("alter table price_points enable trigger price_points_append_only")
    # A bar is stored with every field, so that none is left out by mistake
    op.alter_column("price_points", "volume_adjusted", server_default=None)
    op.create_check_constraint(
        "high_positive",
        "price_points",
        f"high is null or ({_positive_and_finite('high')})",
    )
    op.create_check_constraint(
        "low_positive",
        "price_points",
        f"low is null or ({_positive_and_finite('low')})",
    )
    op.create_check_constraint(
        "high_not_below_low",
        "price_points",
        "high is null or low is null or high >= low",
    )
    op.create_check_constraint(
        "close_not_above_high", "price_points", "high is null or close <= high"
    )
    op.create_check_constraint(
        "close_not_below_low", "price_points", "low is null or close >= low"
    )
    op.execute("drop index price_points_value")
    op.execute(
        "create unique index price_points_value on price_points "
        "(instrument_id, as_of, source, close, coalesce(high, -1), coalesce(low, -1), "
        "coalesce(volume, -1), currency, adjusted, volume_adjusted)"
    )


def _create_split_tables() -> None:
    op.create_table(
        "split_lists",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("retrieved_at", _time(), nullable=False),
        sa.Column("content_key", sa.Text, nullable=False),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.CheckConstraint("content_key ~ '^[0-9a-f]{64}$'", name="content_key_form"),
        sa.UniqueConstraint("instrument_id", "source", "content_key"),
    )
    op.create_table(
        "split_events",
        sa.Column(
            "split_list_id",
            sa.BigInteger,
            sa.ForeignKey("split_lists.id"),
            primary_key=True,
        ),
        sa.Column("ex_date", sa.Date, primary_key=True),
        sa.Column("ratio_new", sa.Numeric, nullable=False),
        sa.Column("ratio_old", sa.Numeric, nullable=False),
        sa.CheckConstraint(
            _positive_and_finite("ratio_new"), name="ratio_new_positive"
        ),
        sa.CheckConstraint(
            _positive_and_finite("ratio_old"), name="ratio_old_positive"
        ),
    )


def _create_price_histories() -> None:
    op.create_table(
        "price_histories",
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            primary_key=True,
        ),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("oldest", sa.Date),
        sa.Column("newest", sa.Date),
        sa.Column("sessions", sa.Integer, nullable=False),
        sa.Column("asked_from", sa.Date),
        sa.Column("split_list_id", sa.BigInteger, sa.ForeignKey("split_lists.id")),
        sa.Column("splits_checked_at", _time()),
        sa.Column("updated_at", _time(), nullable=False),
        sa.CheckConstraint(_in("state", _STATES), name="state_known"),
        sa.CheckConstraint(_in("reason", _REASONS), name="reason_known"),
        sa.CheckConstraint("sessions >= 0", name="sessions_not_negative"),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.CheckConstraint(
            "oldest is null or newest is null or oldest <= newest",
            name="oldest_not_after_newest",
        ),
    )


def _create_indicator_values() -> None:
    op.create_table(
        "indicator_values",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("component", sa.Text, nullable=False),
        sa.Column("parameters", JSONB, nullable=False),
        sa.Column("parameters_key", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("needed", sa.Integer),
        sa.Column("available", sa.Integer),
        sa.Column("value", sa.Numeric),
        sa.Column("source_series", JSONB, nullable=False),
        sa.Column("series_key", sa.Text, nullable=False),
        sa.Column("computed_at", _time(), nullable=False),
        sa.CheckConstraint(_in("name", _NAMES), name="name_known"),
        sa.CheckConstraint(_in("component", _COMPONENTS), name="component_known"),
        sa.CheckConstraint(_in("status", ("ok", "unavailable")), name="status_known"),
        sa.CheckConstraint(_in("reason", _UNAVAILABLE), name="reason_known"),
        # A number goes with `ok` and a reason with `unavailable`, never both or neither:
        # an unavailable value never carries a number, not even 0 (spec 013, REQ-014)
        sa.CheckConstraint(
            "(status = 'ok' and value is not null and reason is null) or "
            "(status = 'unavailable' and value is null and reason is not null)",
            name="status_matches_value",
        ),
        sa.CheckConstraint(
            f"value is null or ({_finite('value')})", name="value_finite"
        ),
        sa.CheckConstraint(
            "(needed is null) = (available is null) and coalesce(needed, 0) >= 0 "
            "and coalesce(available, 0) >= 0",
            name="needed_with_available",
        ),
        sa.CheckConstraint("series_key ~ '^[0-9a-f]{64}$'", name="series_key_form"),
        sa.UniqueConstraint(
            "instrument_id",
            "as_of",
            "name",
            "component",
            "parameters_key",
            "series_key",
        ),
    )
    op.create_index(
        "indicator_values_current",
        "indicator_values",
        [
            "instrument_id",
            "name",
            "component",
            "parameters_key",
            sa.text("as_of desc"),
            sa.text("computed_at desc"),
        ],
    )


def downgrade() -> None:
    for table in ("indicator_values", "price_histories", "split_events", "split_lists"):
        op.drop_table(table)
    op.drop_constraint("subject_form", "fetch_attempts", type_="check")
    op.create_check_constraint("subject_form", "fetch_attempts", _OLD_SUBJECT)
    op.execute("drop index price_points_value")
    for name in (
        "close_not_below_low",
        "close_not_above_high",
        "high_not_below_low",
        "low_positive",
        "high_positive",
    ):
        op.drop_constraint(name, "price_points", type_="check")
    for column in ("volume_adjusted", "low", "high"):
        op.drop_column("price_points", column)
    op.execute(
        "create unique index price_points_value on price_points "
        "(instrument_id, as_of, source, close, coalesce(volume, -1), currency, adjusted)"
    )
