"""The tables of migration 0002, for queries. The migration owns their definition."""

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData()


def _number(name: str) -> Column[object]:
    # `asdecimal`, never a float; no scale, so 1.50 stays 1.50
    return Column(name, Numeric(asdecimal=True))


def _time(name: str) -> Column[object]:
    return Column(name, DateTime(timezone=True), nullable=False)


accounts = Table(
    "accounts",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("broker", Text, nullable=False),
    Column("account_ref", Text),
    _time("created_at"),
)

import_files = Table(
    "import_files",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("account_id", BigInteger, ForeignKey("accounts.id")),
    Column("broker", Text),
    Column("kind", Text),
    Column("mapping_version", Integer),
    Column("file_hash", CHAR(64)),
    _time("received_at"),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("rows_new", Integer, nullable=False),
    Column("rows_duplicate", Integer, nullable=False),
    Column("error_count", Integer, nullable=False),
    Column("warnings", JSONB, nullable=False),
)

portfolio_snapshots = Table(
    "portfolio_snapshots",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("account_id", BigInteger, ForeignKey("accounts.id"), nullable=False),
    Column("import_file_id", BigInteger, ForeignKey("import_files.id"), nullable=False),
    Column("as_of", Date, nullable=False),
    Column("as_of_source", Text, nullable=False),
    _time("imported_at"),
)

snapshot_holdings = Table(
    "snapshot_holdings",
    metadata,
    Column(
        "snapshot_id",
        BigInteger,
        ForeignKey("portfolio_snapshots.id"),
        primary_key=True,
    ),
    Column("row_number", Integer, primary_key=True),
    Column("name", Text, nullable=False),
    Column("isin", Text),
    Column("ticker", Text),
    Column("exchange", Text),
    Column("currency", CHAR(3), nullable=False),
    _number("quantity"),
    _number("avg_cost"),
    Column("avg_cost_currency", CHAR(3), nullable=False),
    _number("last_price"),
    Column("last_price_currency", CHAR(3)),
)

# The amount fields of a transaction other than `amount`, each with a currency column
TRANSACTION_AMOUNTS = ("price", "fees", "brokerage", "cost_basis", "realised_result")

transactions = Table(
    "transactions",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("account_id", BigInteger, ForeignKey("accounts.id"), nullable=False),
    Column("import_file_id", BigInteger, ForeignKey("import_files.id"), nullable=False),
    Column("row_number", Integer, nullable=False),
    Column("dedup_key", Text, nullable=False),
    Column("broker_txn_id", Text),
    Column("trade_date", Date, nullable=False),
    Column("settle_date", Date),
    Column("booking_date", Date),
    Column("cancelled_on", Date),
    Column("type", Text, nullable=False),
    Column("reversal", Boolean, nullable=False),
    Column("isin", Text),
    Column("ticker", Text),
    Column("name", Text),
    _number("quantity"),
    _number("amount"),
    Column("amount_currency", CHAR(3), nullable=False),
    *(
        column
        for field in TRANSACTION_AMOUNTS
        for column in (_number(field), Column(f"{field}_currency", CHAR(3)))
    ),
    _number("fx_rate"),
    Column("fx_direction", Text),
    Column("pair_ref", ARRAY(Text)),
    Column("text", Text),
)
