"""Evidence items, fundamentals, the company directory and company matches (spec 024).

`evidence_items` and `fundamentals` are append-only: a trigger refuses update, delete and
truncate, and a unique key means that a filing or a figure is stored once. Nothing in a
table names a provider: its words are values. Numbers are `numeric` without precision or
scale, so a `Decimal` keeps its value and scale. `fetch_attempts` is widened to take the
attempts of filings sections; the earlier tables are otherwise not touched.

Every statement can run again: a second upgrade changes nothing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_KINDS = ("filing", "announcement", "news")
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
_PERIODS = ("annual", "quarterly")
_APPEND_ONLY = ("evidence_items", "fundamentals")
_OLD_REASONS = (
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
_FILINGS_REASONS = (
    "no_contact",
    "no_filings_source",
    "no_ticker",
    "company_not_found",
    "ambiguous_company",
    "text_unavailable",
    "not_reported",
    "unit_mismatch",
    "no_acceptance_time",
)
_OLD_SUBJECT = "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3})$'"
_NEW_SUBJECT = (
    "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3}"
    "|filings:[0-9]+:(match|filings|fundamentals)|[a-z][a-z_]*[:]company_list)$'"
)


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _time() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _finite(column: str) -> str:
    # NaN sorts above every number in PostgreSQL, so `< Infinity` alone refuses it
    return f"{column} > '-Infinity'::numeric and {column} < 'Infinity'::numeric"


def _exists(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    _widen_fetch_attempts()
    if not _exists("evidence_items"):
        _create_evidence_items()
    if not _exists("fundamentals"):
        _create_fundamentals()
    if not _exists("company_directory"):
        _create_caches()
    op.execute(
        """
        create or replace function evidence_append_only() returns trigger
        language plpgsql as $$
        begin
            raise exception 'stored rows of % cannot be changed', tg_table_name;
        end
        $$
        """
    )
    for table in _APPEND_ONLY:
        op.execute(f"drop trigger if exists {table}_append_only on {table}")
        op.execute(
            f"create trigger {table}_append_only before update or delete on {table} "
            "for each row execute function evidence_append_only()"
        )
        op.execute(f"drop trigger if exists {table}_not_truncated on {table}")
        op.execute(
            f"create trigger {table}_not_truncated before truncate on {table} "
            "for each statement execute function evidence_append_only()"
        )


def _widen_fetch_attempts() -> None:
    op.execute("alter table fetch_attempts drop constraint if exists subject_form")
    op.create_check_constraint("subject_form", "fetch_attempts", _NEW_SUBJECT)
    op.execute("alter table fetch_attempts drop constraint if exists reason_known")
    op.create_check_constraint(
        "reason_known",
        "fetch_attempts",
        _in("reason", (*_OLD_REASONS, *_FILINGS_REASONS)),
    )


def _create_evidence_items() -> None:
    op.create_table(
        "evidence_items",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("instrument_id", sa.BigInteger, sa.ForeignKey("instruments.id")),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("provider_item_id", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("published_at", _time()),
        sa.Column("published_reason", sa.Text),
        sa.Column("retrieved_at", _time(), nullable=False),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("filing_type", sa.Text),
        sa.Column("text", sa.Text),
        sa.Column("text_reason", sa.Text),
        sa.Column("truncated", sa.Boolean),
        sa.Column("original_size", sa.Integer),
        sa.CheckConstraint(_in("kind", _KINDS), name="kind_known"),
        sa.CheckConstraint(
            "kind <> 'filing' or (instrument_id is not null and filing_type is not null)",
            name="filing_has_instrument_and_type",
        ),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.CheckConstraint("provider_item_id <> ''", name="item_id_given"),
        sa.CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash_form"),
        sa.CheckConstraint(
            "(published_at is null) = (published_reason is not null)",
            name="published_with_reason",
        ),
        sa.CheckConstraint(
            _in("published_reason", ("no_acceptance_time",)),
            name="published_reason_known",
        ),
        sa.CheckConstraint(
            "(text is null) = (text_reason is not null)", name="text_with_reason"
        ),
        sa.CheckConstraint(
            _in("text_reason", ("text_unavailable",)), name="text_reason_known"
        ),
        sa.CheckConstraint(
            "text is not null or (truncated is null and original_size is null)",
            name="no_text_no_size",
        ),
        sa.CheckConstraint("original_size >= 0", name="original_size_not_negative"),
        sa.UniqueConstraint("instrument_id", "source", "provider_item_id"),
    )
    op.create_index(
        "evidence_items_instrument_kind",
        "evidence_items",
        ["instrument_id", "kind", sa.text("published_at desc")],
    )


def _create_fundamentals() -> None:
    op.create_table(
        "fundamentals",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            nullable=False,
        ),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("concept", sa.Text, nullable=False),
        sa.Column("value", sa.Numeric, nullable=False),
        sa.Column("unit", sa.Text, nullable=False),
        sa.Column("source_tag", sa.Text, nullable=False),
        sa.Column("period_start", sa.Date),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("period_type", sa.Text, nullable=False),
        sa.Column("fiscal_year", sa.Integer),
        sa.Column("fiscal_period", sa.Text),
        sa.Column("provider_item_id", sa.Text, nullable=False),
        sa.Column("published_at", _time()),
        sa.Column("published_reason", sa.Text),
        sa.Column("retrieved_at", _time(), nullable=False),
        sa.CheckConstraint(_in("concept", _CONCEPTS), name="concept_known"),
        sa.CheckConstraint(_in("period_type", _PERIODS), name="period_type_known"),
        sa.CheckConstraint(_finite("value"), name="value_finite"),
        sa.CheckConstraint("source <> ''", name="source_given"),
        sa.CheckConstraint("provider_item_id <> ''", name="item_id_given"),
        sa.CheckConstraint(
            "(published_at is null) = (published_reason is not null)",
            name="published_with_reason",
        ),
        sa.CheckConstraint(
            _in("published_reason", ("no_acceptance_time",)),
            name="published_reason_known",
        ),
        sa.UniqueConstraint(
            "instrument_id",
            "concept",
            "period_type",
            "period_end",
            "provider_item_id",
        ),
    )
    op.create_index(
        "fundamentals_read",
        "fundamentals",
        ["instrument_id", "concept", "period_end", "published_at"],
    )


def _create_caches() -> None:
    op.create_table(
        "company_directory",
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("ticker", sa.Text, primary_key=True),
        sa.Column("company_id", sa.Text, primary_key=True),
        sa.Column("company_name", sa.Text, nullable=False),
        sa.Column("fetched_at", _time(), nullable=False),
    )
    op.create_table(
        "company_matches",
        sa.Column(
            "instrument_id",
            sa.BigInteger,
            sa.ForeignKey("instruments.id"),
            primary_key=True,
        ),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("company_id", sa.Text, nullable=False),
        sa.Column("company_name", sa.Text, nullable=False),
        sa.Column("basis", sa.Text, nullable=False),
        sa.Column("matched_at", _time(), nullable=False),
        sa.CheckConstraint(_in("basis", ("ticker",)), name="basis_known"),
    )


def downgrade() -> None:
    for table in (
        "company_matches",
        "company_directory",
        "fundamentals",
        "evidence_items",
    ):
        op.drop_table(table)
    op.execute("drop function evidence_append_only()")
    # Attempts of the filings sections cannot stay under the old checks
    op.execute(
        "delete from fetch_attempts where subject ~ '^filings[:]' "
        "or subject ~ '[:]company_list$'"
    )
    op.execute("alter table fetch_attempts drop constraint subject_form")
    op.create_check_constraint("subject_form", "fetch_attempts", _OLD_SUBJECT)
    op.execute("alter table fetch_attempts drop constraint reason_known")
    op.create_check_constraint(
        "reason_known", "fetch_attempts", _in("reason", _OLD_REASONS)
    )
