"""The tables of migrations 0002 to 0011, for queries. The migrations own them."""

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

instruments = Table(
    "instruments",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("isin", CHAR(12), nullable=False),
    Column("mic", CHAR(4)),
    Column("currency", CHAR(3), nullable=False),
    Column("name", Text),
    Column("ticker", Text),
    Column("type", Text),
    Column("etf_kind", Text),
    Column("sector", Text),
    Column("country", Text),
    Column("tags", ARRAY(Text), nullable=False),
    Column("isin_source", Text),
    Column("exchange_source", Text),
    Column("tracked_only", Boolean, nullable=False),
    Column("on_watchlist", Boolean, nullable=False),
    Column("sleeve", Text),
    Column("sleeve_problem", Text),
    _time("created_at"),
    _time("updated_at"),
)

instrument_links = Table(
    "instrument_links",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("snapshot_id", BigInteger),
    Column("row_number", Integer),
    Column("transaction_id", BigInteger, ForeignKey("transactions.id")),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id")),
    Column("reason", Text),
    Column("isin_source", Text),
    Column("exchange_source", Text),
)

benchmarks = Table(
    "benchmarks",
    metadata,
    Column("market", CHAR(4), primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
)

instrument_resolution = Table(
    "instrument_resolution",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("inputs_hash", CHAR(64)),
    Column("last_import_file_id", BigInteger, ForeignKey("import_files.id")),
    _time("resolved_at"),
    Column("markets", JSONB, nullable=False),
)

price_points = Table(
    "price_points",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
    Column("as_of", Date, nullable=False),
    _number("close"),
    Column("volume", BigInteger),
    Column("currency", CHAR(3), nullable=False),
    Column("adjusted", Boolean, nullable=False),
    Column("source", Text, nullable=False),
    _time("retrieved_at"),
    _time("published_at"),
    Column("note", Text),
    _number("high"),
    _number("low"),
    Column("volume_adjusted", Boolean, nullable=False),
)

fx_rates = Table(
    "fx_rates",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("base", CHAR(3), nullable=False),
    Column("quote", CHAR(3), nullable=False),
    Column("as_of", Date, nullable=False),
    _number("rate"),
    Column("source", Text, nullable=False),
    _time("retrieved_at"),
    _time("published_at"),
)

fx_history_fetches = Table(
    "fx_history_fetches",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("base", CHAR(3), nullable=False),
    Column("quote", CHAR(3), nullable=False),
    Column("source", Text, nullable=False),
    Column("year", Integer, nullable=False),
    Column("last_as_of", Date, nullable=False),
    Column("complete", Boolean, nullable=False),
    _time("fetched_at"),
)

fetch_attempts = Table(
    "fetch_attempts",
    metadata,
    Column("subject", Text, primary_key=True),
    Column("source", Text, primary_key=True),
    _time("attempted_at"),
    Column("state", Text, nullable=False),
    Column("reason", Text),
    Column("retrieved_at", DateTime(timezone=True)),
    Column("overrides_hash", Text),
)

provider_symbols = Table(
    "provider_symbols",
    metadata,
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), primary_key=True),
    Column("provider", Text, primary_key=True),
    Column("symbol", Text, nullable=False),
    Column("listing_currency", CHAR(3)),
    Column("origin", Text, nullable=False),
    _time("found_at"),
)

request_windows = Table(
    "request_windows",
    metadata,
    Column("provider", Text, primary_key=True),
    Column("window_start", DateTime(timezone=True), primary_key=True),
    Column("requests", Integer, nullable=False),
)

split_lists = Table(
    "split_lists",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
    Column("source", Text, nullable=False),
    _time("retrieved_at"),
    Column("content_key", Text, nullable=False),
)

split_events = Table(
    "split_events",
    metadata,
    Column("split_list_id", BigInteger, ForeignKey("split_lists.id"), primary_key=True),
    Column("ex_date", Date, primary_key=True),
    Column("ratio_new", Numeric(asdecimal=True), nullable=False),
    Column("ratio_old", Numeric(asdecimal=True), nullable=False),
)

price_histories = Table(
    "price_histories",
    metadata,
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), primary_key=True),
    Column("source", Text, primary_key=True),
    Column("state", Text, nullable=False),
    Column("reason", Text),
    Column("oldest", Date),
    Column("newest", Date),
    Column("sessions", Integer, nullable=False),
    Column("asked_from", Date),
    Column("split_list_id", BigInteger, ForeignKey("split_lists.id")),
    Column("splits_checked_at", DateTime(timezone=True)),
    _time("updated_at"),
)

indicator_values = Table(
    "indicator_values",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
    Column("as_of", Date, nullable=False),
    Column("name", Text, nullable=False),
    Column("component", Text, nullable=False),
    Column("parameters", JSONB, nullable=False),
    Column("parameters_key", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("needed", Integer),
    Column("available", Integer),
    _number("value"),
    Column("source_series", JSONB, nullable=False),
    Column("series_key", Text, nullable=False),
    _time("computed_at"),
)

# Spec 021: append-only, content as JSON with prices as strings
structure_results = Table(
    "structure_results",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
    Column("as_of", Date, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    Column("needed", Integer),
    Column("available", Integer),
    Column("parameters", JSONB, nullable=False),
    Column("parameters_key", Text, nullable=False),
    # A missing content is SQL null, not the JSON value `null`
    Column("content", JSONB(none_as_null=True)),
    Column("source_series", JSONB, nullable=False),
    Column("series_key", Text, nullable=False),
    _time("computed_at"),
)

# Migration 0007 (spec 023): runs and model calls. No column holds content
research_runs = Table(
    "research_runs",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("command", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("period_from", Date),
    Column("period_to", Date),
    Column("gaps", JSONB, nullable=False),
    _time("started_at"),
    Column("finished_at", DateTime(timezone=True)),
    _number("cost"),
    Column("tokens", BigInteger),
    Column("settings_hash", Text, nullable=False),
    Column("settings_version", Integer, nullable=False),
)

agent_calls = Table(
    "agent_calls",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("run_id", BigInteger, ForeignKey("research_runs.id"), nullable=False),
    Column("agent", Text, nullable=False),
    Column("agent_version", Text, nullable=False),
    Column("instructions_hash", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("schema_version", Text),
    Column("input_hash", Text, nullable=False),
    Column("tool_calls", JSONB, nullable=False),
    Column("input_tokens", BigInteger),
    Column("output_tokens", BigInteger),
    Column("reasoning_tokens", BigInteger),
    _number("cost_budget"),
    Column("price_currency", CHAR(3), nullable=False),
    Column("budget_currency", CHAR(3), nullable=False),
    _number("fx_rate"),
    Column("fx_as_of", Date),
    Column("fx_source", Text),
    Column("fx_inverted", Boolean),
    Column("attempts", Integer, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("failure_reason", Text),
    Column("safety_outcome", Text, nullable=False),
    Column("safety_categories", ARRAY(Text), nullable=False),
    _time("started_at"),
)

# Migration 0008 (spec 024): evidence and fundamentals are append-only; the directory and
# the matches are caches of public reference data
evidence_items = Table(
    "evidence_items",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id")),
    Column("source", Text, nullable=False),
    Column("provider_item_id", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("published_at", DateTime(timezone=True)),
    Column("published_reason", Text),
    _time("retrieved_at"),
    Column("content_hash", Text, nullable=False),
    Column("filing_type", Text),
    Column("text", Text),
    Column("text_reason", Text),
    Column("truncated", Boolean),
    Column("original_size", Integer),
    Column("language", Text),  # migration 0010 (spec 025): none for a filing
)

fundamentals = Table(
    "fundamentals",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), nullable=False),
    Column("source", Text, nullable=False),
    Column("concept", Text, nullable=False),
    Column("value", Numeric(asdecimal=True), nullable=False),
    Column("unit", Text, nullable=False),
    Column("source_tag", Text, nullable=False),
    Column("period_start", Date),
    Column("period_end", Date, nullable=False),
    Column("period_type", Text, nullable=False),
    Column("fiscal_year", Integer),
    Column("fiscal_period", Text),
    Column("provider_item_id", Text, nullable=False),
    Column("published_at", DateTime(timezone=True)),
    Column("published_reason", Text),
    _time("retrieved_at"),
)

company_directory = Table(
    "company_directory",
    metadata,
    Column("source", Text, primary_key=True),
    Column("ticker", Text, primary_key=True),
    Column("company_id", Text, primary_key=True),
    Column("company_name", Text, nullable=False),
    _time("fetched_at"),
)

company_matches = Table(
    "company_matches",
    metadata,
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), primary_key=True),
    Column("source", Text, primary_key=True),
    Column("company_id", Text, nullable=False),
    Column("company_name", Text, nullable=False),
    Column("basis", Text, nullable=False),
    _time("matched_at"),
    Column("ticker", Text),  # migration 0009
)

# Migration 0009: why a figure was not read, as the last fetch found it
fundamental_gaps = Table(
    "fundamental_gaps",
    metadata,
    Column("instrument_id", BigInteger, ForeignKey("instruments.id"), primary_key=True),
    Column("source", Text, primary_key=True),
    Column("concept", Text, primary_key=True),
    Column("reason", Text, nullable=False),
    _time("recorded_at"),
)
