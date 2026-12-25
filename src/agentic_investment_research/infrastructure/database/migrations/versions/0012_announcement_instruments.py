"""The last successful announcements fetch per instrument (spec 037, research R3).

`fetch_attempts` takes the subject `announcements:<instrument id>` beside
`announcements:<provider>:feed`. One feed serves many instruments, so the feed's own
attempt cannot tell a new instrument from an old one. No table or column changes.

Every statement can run again: a second upgrade changes nothing.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_OLD_SUBJECT = (
    "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3}"
    "|filings:[0-9]+:(match|filings|fundamentals)|[a-z][a-z_]*[:]company_list"
    "|announcements[:][a-z][a-z_]*[:]feed|news[:][0-9]+)$'"
)
_NEW_SUBJECT = (
    "subject ~ '^(instrument:[0-9]+|history:[0-9]+|splits:[0-9]+|fx:[A-Z]{3}/[A-Z]{3}"
    "|filings:[0-9]+:(match|filings|fundamentals)|[a-z][a-z_]*[:]company_list"
    "|announcements[:][a-z][a-z_]*[:]feed|announcements[:][0-9]+|news[:][0-9]+)$'"
)


def _replace_check(condition: str) -> None:
    op.execute("alter table fetch_attempts drop constraint if exists subject_form")
    op.create_check_constraint("subject_form", "fetch_attempts", condition)


def upgrade() -> None:
    _replace_check(_NEW_SUBJECT)


def downgrade() -> None:
    # The per-instrument attempts cannot stay under the old check
    op.execute("delete from fetch_attempts where subject ~ '^announcements[:][0-9]+$'")
    _replace_check(_OLD_SUBJECT)
