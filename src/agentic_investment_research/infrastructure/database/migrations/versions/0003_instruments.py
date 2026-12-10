"""Instruments, the links from sources to them, benchmarks and the run marker.

An instrument's identity never changes: a trigger refuses to delete a row, to change its
id, ISIN or currency, or to change an exchange once set. A past instrument, known only
from transactions, has no exchange yet, and may get one once (spec 010, research R4).
The ledger tables of migration 0002 are not touched.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_SOURCES = (
    "override",
    "broker",
    "mapping",
    "transactions",
    "listing",
    "watchlist",
    "benchmark",
)
_REASONS = (
    "missing_isin",
    "ambiguous_isin",
    "missing_market",
    "unknown_market",
    "ambiguous_exchange",
    "missing_currency",
    "conflicting_overrides",
)
_SLEEVES = ("core", "core_stock", "opportunity")
_SLEEVE_PROBLEMS = ("missing_type", "no_sleeve_rule", "conflicting_sleeve_rules")
_MIC = "^[A-Z0-9]{4}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _time() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "instruments",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("isin", sa.CHAR(12), nullable=False),
        sa.Column("mic", sa.CHAR(4)),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("name", sa.Text),
        sa.Column("ticker", sa.Text),
        sa.Column("type", sa.Text),
        sa.Column("etf_kind", sa.Text),
        sa.Column("sector", sa.Text),
        sa.Column("country", sa.Text),
        sa.Column(
            "tags",
            sa.ARRAY(sa.Text),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("isin_source", sa.Text),
        sa.Column("exchange_source", sa.Text),
        sa.Column("tracked_only", sa.Boolean, nullable=False),
        sa.Column("on_watchlist", sa.Boolean, nullable=False),
        sa.Column("sleeve", sa.Text),
        sa.Column("sleeve_problem", sa.Text),
        sa.Column("created_at", _time(), nullable=False),
        sa.Column("updated_at", _time(), nullable=False),
        sa.CheckConstraint("isin ~ '^[A-Z]{2}[A-Z0-9]{9}[0-9]$'", name="isin_form"),
        sa.CheckConstraint(f"mic ~ '{_MIC}'", name="mic_form"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        sa.CheckConstraint(_in("type", ("stock", "etf")), name="type_known"),
        sa.CheckConstraint(_in("etf_kind", ("broad", "narrow")), name="etf_kind_known"),
        sa.CheckConstraint(
            "etf_kind is null or coalesce(type = 'etf', false)", name="etf_kind_of_etf"
        ),
        sa.CheckConstraint(_in("isin_source", _SOURCES), name="isin_source_known"),
        sa.CheckConstraint(
            _in("exchange_source", _SOURCES), name="exchange_source_known"
        ),
        # Only a past instrument, without an exchange, has no source of it
        sa.CheckConstraint(
            "(mic is null) = (exchange_source is null)", name="exchange_with_source"
        ),
        sa.CheckConstraint(_in("sleeve", _SLEEVES), name="sleeve_known"),
        sa.CheckConstraint(
            _in("sleeve_problem", _SLEEVE_PROBLEMS), name="sleeve_problem_known"
        ),
        sa.CheckConstraint(
            "sleeve is null or sleeve_problem is null", name="sleeve_or_problem"
        ),
        # Only a held instrument has a sleeve, and a past one is never held or tracked
        sa.CheckConstraint(
            "mic is not null or (sleeve is null and sleeve_problem is null "
            "and not tracked_only)",
            name="past_has_no_sleeve",
        ),
    )
    op.create_index(
        "instruments_identity_listed",
        "instruments",
        ["isin", "mic", "currency"],
        unique=True,
        postgresql_where=sa.text("mic is not null"),
    )
    op.create_index(
        "instruments_identity_past",
        "instruments",
        ["isin", "currency"],
        unique=True,
        postgresql_where=sa.text("mic is null"),
    )
    op.create_table(
        "instrument_links",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("snapshot_id", sa.BigInteger),
        sa.Column("row_number", sa.Integer),
        sa.Column("transaction_id", sa.BigInteger, sa.ForeignKey("transactions.id")),
        sa.Column("instrument_id", sa.BigInteger, sa.ForeignKey("instruments.id")),
        sa.Column("reason", sa.Text),
        sa.Column("isin_source", sa.Text),
        sa.Column("exchange_source", sa.Text),
        sa.ForeignKeyConstraint(
            ["snapshot_id", "row_number"],
            ["snapshot_holdings.snapshot_id", "snapshot_holdings.row_number"],
        ),
        sa.UniqueConstraint("snapshot_id", "row_number"),
        sa.UniqueConstraint("transaction_id"),
        sa.CheckConstraint(
            "(snapshot_id is null) = (row_number is null)", name="snapshot_with_row"
        ),
        # Exactly one source: a holding row or a transaction
        sa.CheckConstraint(
            "(snapshot_id is not null) <> (transaction_id is not null)",
            name="one_source",
        ),
        # Exactly one answer: an instrument or the reason it has none
        sa.CheckConstraint(
            "(instrument_id is not null) <> (reason is not null)", name="one_answer"
        ),
        sa.CheckConstraint(_in("reason", _REASONS), name="reason_known"),
        sa.CheckConstraint(_in("isin_source", _SOURCES), name="isin_source_known"),
        sa.CheckConstraint(
            _in("exchange_source", _SOURCES), name="exchange_source_known"
        ),
    )
    op.create_table(
        "benchmarks",
        sa.Column("market", sa.CHAR(4), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.CheckConstraint(f"market ~ '{_MIC}'", name="market_form"),
    )
    op.create_table(
        "instrument_resolution",
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column("inputs_hash", sa.CHAR(64)),
        sa.Column(
            "last_import_file_id", sa.BigInteger, sa.ForeignKey("import_files.id")
        ),
        sa.Column("resolved_at", _time(), nullable=False),
        # Each broker's market text to MIC map as the last run used it
        sa.Column("markets", postgresql.JSONB, nullable=False),
        sa.CheckConstraint("id = 1", name="one_row"),
        sa.CheckConstraint("inputs_hash ~ '^[0-9a-f]{64}$'", name="inputs_hash_form"),
        sa.CheckConstraint("jsonb_typeof(markets) = 'object'", name="markets_form"),
    )
    op.execute(
        """
        create function instruments_identity() returns trigger language plpgsql as $$
        begin
            -- An update may change anything but the identity. The exchange may be
            -- set once, from null: the completion of a past instrument
            if tg_op = 'UPDATE' and new.id = old.id and new.isin = old.isin
               and new.currency = old.currency
               and (new.mic is not distinct from old.mic
                    or (old.mic is null and new.mic is not null)) then
                return new;
            end if;
            raise exception 'identities of stored instruments cannot be changed';
        end
        $$
        """
    )
    op.execute(
        "create trigger instruments_identity before update or delete on instruments "
        "for each row execute function instruments_identity()"
    )
    op.execute(
        "create trigger instruments_not_truncated before truncate on instruments "
        "for each statement execute function instruments_identity()"
    )


def downgrade() -> None:
    op.drop_table("instrument_resolution")
    op.drop_table("benchmarks")
    op.drop_table("instrument_links")
    op.drop_table("instruments")
    op.execute("drop function instruments_identity()")
