"""Import and ledger tables: accounts, imported files, snapshots and transactions.

Numbers are `numeric` without precision or scale, so a `Decimal` keeps its value and
scale. No table has a column for a file name or a file's content. A trigger refuses
any change to a stored file, snapshot, holding or transaction (spec 009, R9, R10).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_TYPES = (
    "buy",
    "sell",
    "dividend",
    "interest",
    "fee",
    "tax_withheld",
    "deposit",
    "withdrawal",
    "transfer_in",
    "transfer_out",
    "split",
    "corporate_action",
    "unclassified",
)
_AMOUNTS = ("price", "fees", "brokerage", "cost_basis", "realised_result")
_IMMUTABLE = (
    "import_files",
    "portfolio_snapshots",
    "snapshot_holdings",
    "transactions",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _currency(column: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} ~ '^[A-Z]{{3}}$'", name=f"{column}_code")


def _both_or_neither(first: str, second: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(
        f"({first} is null) = ({second} is null)", name=f"{first}_with_{second}"
    )


def _time() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("broker", sa.Text, nullable=False, unique=True),
        sa.Column("account_ref", sa.Text),
        sa.Column("created_at", _time(), nullable=False),
    )
    unread = "reason in ('too_large', 'unrecognised')"
    # An unexpected error keeps whatever was known when it came
    internal = "coalesce(reason = 'internal_error', false)"
    op.create_table(
        "import_files",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("account_id", sa.BigInteger, sa.ForeignKey("accounts.id")),
        sa.Column("broker", sa.Text),
        sa.Column("kind", sa.Text),
        sa.Column("mapping_version", sa.Integer),
        sa.Column("file_hash", sa.CHAR(64)),
        sa.Column("received_at", _time(), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("rows_new", sa.Integer, nullable=False),
        sa.Column("rows_duplicate", sa.Integer, nullable=False),
        sa.Column("error_count", sa.Integer, nullable=False),
        sa.Column("warnings", postgresql.JSONB, nullable=False),
        sa.CheckConstraint(_in("status", ("imported", "duplicate", "failed"))),
        sa.CheckConstraint(
            _in(
                "reason",
                ("too_large", "unrecognised", "invalid_rows", "internal_error"),
            )
        ),
        sa.CheckConstraint("(reason is not null) = (status = 'failed')"),
        sa.CheckConstraint(_in("kind", ("holdings", "transactions"))),
        sa.CheckConstraint("file_hash ~ '^[0-9a-f]{64}$'"),
        sa.CheckConstraint(
            f"{internal} or (file_hash is null) = coalesce({unread}, false)"
        ),
        *(
            sa.CheckConstraint(
                f"{internal} or ({column} is null) = coalesce({unread}, false)"
            )
            for column in ("broker", "kind", "mapping_version")
        ),
        sa.CheckConstraint(
            "(broker is null) = (kind is null) "
            "and (kind is null) = (mapping_version is null)"
        ),
        sa.CheckConstraint("file_hash is null or broker is not null"),
        sa.CheckConstraint("rows_new >= 0 and rows_duplicate >= 0"),
        sa.CheckConstraint(
            "status = 'imported' or (rows_new = 0 and rows_duplicate = 0)"
        ),
        sa.CheckConstraint(
            "(error_count > 0) = coalesce(reason = 'invalid_rows', false) "
            "and error_count >= 0"
        ),
        sa.CheckConstraint("jsonb_typeof(warnings) = 'array'"),
    )
    # A file is imported once; a duplicate or failed record may repeat its hash
    op.create_index(
        "import_files_imported_hash",
        "import_files",
        ["file_hash"],
        unique=True,
        postgresql_where=sa.text("status = 'imported'"),
    )
    op.create_table(
        "portfolio_snapshots",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "account_id", sa.BigInteger, sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column(
            "import_file_id",
            sa.BigInteger,
            sa.ForeignKey("import_files.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("as_of_source", sa.Text, nullable=False),
        sa.Column("imported_at", _time(), nullable=False),
        sa.CheckConstraint(_in("as_of_source", ("export", "file_time", "user"))),
    )
    op.create_index(
        "portfolio_snapshots_current",
        "portfolio_snapshots",
        ["account_id", "as_of", "imported_at"],
    )
    op.create_table(
        "snapshot_holdings",
        sa.Column(
            "snapshot_id",
            sa.BigInteger,
            sa.ForeignKey("portfolio_snapshots.id"),
            primary_key=True,
        ),
        sa.Column("row_number", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("isin", sa.Text),
        sa.Column("ticker", sa.Text),
        sa.Column("exchange", sa.Text),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("quantity", sa.Numeric, nullable=False),
        sa.Column("avg_cost", sa.Numeric, nullable=False),
        sa.Column("avg_cost_currency", sa.CHAR(3), nullable=False),
        sa.Column("last_price", sa.Numeric),
        sa.Column("last_price_currency", sa.CHAR(3)),
        _currency("currency"),
        _currency("avg_cost_currency"),
        _currency("last_price_currency"),
        _both_or_neither("last_price", "last_price_currency"),
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "account_id", sa.BigInteger, sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column(
            "import_file_id",
            sa.BigInteger,
            sa.ForeignKey("import_files.id"),
            nullable=False,
        ),
        sa.Column("row_number", sa.Integer, nullable=False),
        sa.Column("dedup_key", sa.Text, nullable=False),
        sa.Column("broker_txn_id", sa.Text),
        sa.Column("trade_date", sa.Date, nullable=False),
        sa.Column("settle_date", sa.Date),
        sa.Column("booking_date", sa.Date),
        sa.Column("cancelled_on", sa.Date),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("reversal", sa.Boolean, nullable=False),
        sa.Column("isin", sa.Text),
        sa.Column("ticker", sa.Text),
        sa.Column("name", sa.Text),
        sa.Column("quantity", sa.Numeric),
        sa.Column("amount", sa.Numeric, nullable=False),
        sa.Column("amount_currency", sa.CHAR(3), nullable=False),
        *(
            column
            for field in _AMOUNTS
            for column in (
                sa.Column(field, sa.Numeric),
                sa.Column(f"{field}_currency", sa.CHAR(3)),
            )
        ),
        sa.Column("fx_rate", sa.Numeric),
        sa.Column("fx_direction", sa.Text),
        sa.Column("pair_ref", postgresql.ARRAY(sa.Text)),
        sa.Column("text", sa.Text),
        sa.UniqueConstraint("account_id", "dedup_key"),
        sa.CheckConstraint(_in("type", _TYPES)),
        sa.CheckConstraint(
            _in("fx_direction", ("amount_per_price", "price_per_amount"))
        ),
        _both_or_neither("fx_rate", "fx_direction"),
        _currency("amount_currency"),
        *(_currency(f"{field}_currency") for field in _AMOUNTS),
        *(_both_or_neither(field, f"{field}_currency") for field in _AMOUNTS),
    )
    op.execute(
        """
        create function refuse_change() returns trigger language plpgsql as $$
        begin
            raise exception 'stored rows of % cannot be changed', tg_table_name;
        end
        $$
        """
    )
    # An account may only gain its ref, once
    op.execute(
        """
        create function account_ref_once() returns trigger language plpgsql as $$
        begin
            if old.account_ref is null and new.account_ref is not null
               and new.id = old.id and new.broker = old.broker
               and new.created_at = old.created_at then
                return new;
            end if;
            raise exception 'stored rows of % cannot be changed', tg_table_name;
        end
        $$
        """
    )
    for table in (*_IMMUTABLE, "accounts"):
        row_change = "delete" if table == "accounts" else "update or delete"
        op.execute(
            f"create trigger {table}_immutable before {row_change} on {table} "
            "for each row execute function refuse_change()"
        )
        op.execute(
            f"create trigger {table}_not_truncated before truncate on {table} "
            "for each statement execute function refuse_change()"
        )
    op.execute(
        "create trigger accounts_ref_once before update on accounts "
        "for each row execute function account_ref_once()"
    )


def downgrade() -> None:
    for table in ("transactions", "snapshot_holdings", "portfolio_snapshots"):
        op.drop_table(table)
    op.drop_table("import_files")
    op.drop_table("accounts")
    op.execute("drop function account_ref_once()")
    op.execute("drop function refuse_change()")
