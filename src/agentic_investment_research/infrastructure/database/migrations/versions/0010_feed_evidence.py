"""Announcements and news as evidence (spec 025).

`evidence_items` already allows the kinds `announcement` and `news`, no instrument and the
key `(instrument_id, source, provider_item_id)`. This adds the `language` column (none for
a filing), lets `published_reason` take `no_publication_time`, and ties each kind to its
fields: an announcement or news item has an instrument and a language and no filing type,
and a filing has no language. `fetch_attempts` takes the subjects `announcements:<provider>:feed`
and `news:<instrument id>` and the reasons of the feeds. The rows, the unique key and the
append-only triggers of slice 3 are not touched.

Every statement can run again: a second upgrade changes nothing.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_LANGUAGES = ("da", "en", "unknown")
_PUBLISHED_REASONS = ("no_acceptance_time", "no_publication_time")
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
_FEED_REASONS = (
    "no_announcements_source",
    "no_news_source",
    "market_not_served",
    "plan_not_covered",
    "disabled",
)
# A colon is `[:]` because the statement is text, where `:name` is a parameter
_OLD_SUBJECT = (
    "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3}"
    "|filings:[0-9]+:(match|filings|fundamentals)|[a-z][a-z_]*[:]company_list)$'"
)
_NEW_SUBJECT = (
    "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3}"
    "|filings:[0-9]+:(match|filings|fundamentals)|[a-z][a-z_]*[:]company_list"
    "|announcements[:][a-z][a-z_]*[:]feed|news[:][0-9]+)$'"
)


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def _replace_check(table: str, name: str, condition: str) -> None:
    op.execute(f"alter table {table} drop constraint if exists {name}")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    op.execute("alter table evidence_items add column if not exists language text")
    _replace_check(
        "evidence_items",
        "language_known",
        f"language is null or {_in('language', _LANGUAGES)}",
    )
    _replace_check(
        "evidence_items",
        "published_reason_known",
        _in("published_reason", _PUBLISHED_REASONS),
    )
    _replace_check(
        "evidence_items",
        "feed_kinds_have_instrument_and_language",
        "kind not in ('announcement', 'news') or "
        "(instrument_id is not null and language is not null and filing_type is null)",
    )
    _replace_check(
        "evidence_items",
        "filing_has_no_language",
        "kind <> 'filing' or language is null",
    )
    _replace_check("fetch_attempts", "subject_form", _NEW_SUBJECT)
    _replace_check(
        "fetch_attempts",
        "reason_known",
        _in("reason", (*_OLD_REASONS, *_FEED_REASONS)),
    )


def downgrade() -> None:
    # The feed items cannot stay under the old checks. The triggers that keep evidence
    # as it was stored are off only while they are removed
    op.execute("alter table evidence_items disable trigger evidence_items_append_only")
    op.execute("delete from evidence_items where kind in ('announcement', 'news')")
    op.execute("alter table evidence_items enable trigger evidence_items_append_only")
    op.execute("delete from fetch_attempts where subject ~ '^(announcements|news)[:]'")
    _replace_check("fetch_attempts", "subject_form", _OLD_SUBJECT)
    _replace_check("fetch_attempts", "reason_known", _in("reason", _OLD_REASONS))
    op.execute(
        "alter table evidence_items drop constraint if exists filing_has_no_language"
    )
    op.execute(
        "alter table evidence_items drop constraint if exists "
        "feed_kinds_have_instrument_and_language"
    )
    _replace_check(
        "evidence_items",
        "published_reason_known",
        _in("published_reason", ("no_acceptance_time",)),
    )
    op.execute("alter table evidence_items drop constraint if exists language_known")
    op.execute("alter table evidence_items drop column if exists language")
