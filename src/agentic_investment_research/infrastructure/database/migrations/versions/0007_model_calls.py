"""Research runs and model call records (spec 023, data-model.md).

`agent_calls` holds hashes, counts, names and numbers only: no prompt, completion,
refusal text, tool argument or tool result. Each text column is limited by a check to
the form of the names it holds, so a column cannot be used for free text.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_COMMANDS = ("run", "allocate", "sell-check")
_STATUSES = ("running", "completed", "failed", "budget_reached")
_OUTCOMES = (
    "completed",
    "blocked_input",
    "filtered_output",
    "refused",
    "incomplete",
    "failed",
    "budget_reached",
)
_SAFETY = ("passed", "annotated", "blocked_input", "filtered_output")
_REASONS = (
    "timeout",
    "rate_limit",
    "service_error",
    "sign_in",
    "permission",
    "bad_request",
    "unreadable_answer",
    "no_rate",
    "no_price",
    "unreachable",
    "redirected",
)
# The form of a name: an agent, a model, a version, a source
_NAME = "^[A-Za-z0-9._:+-]{1,64}$"
_HASH = "^[0-9a-f]{64}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} in ({listed})"


def upgrade() -> None:
    op.create_table(
        "research_runs",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("command", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("period_from", sa.Date),
        sa.Column("period_to", sa.Date),
        sa.Column("gaps", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("cost", sa.Numeric),
        sa.Column("tokens", sa.BigInteger),
        sa.Column("settings_hash", sa.Text, nullable=False),
        sa.Column("settings_version", sa.Integer, nullable=False),
        sa.CheckConstraint(_in("command", _COMMANDS), name="command_known"),
        sa.CheckConstraint(_in("status", _STATUSES), name="status_known"),
        # Finished exactly when it is no longer running
        sa.CheckConstraint(
            "(status = 'running') = (finished_at is null)", name="finished_with_status"
        ),
        sa.CheckConstraint(
            "coalesce(cost, 0) >= 0 and coalesce(tokens, 0) >= 0",
            name="totals_not_negative",
        ),
        sa.CheckConstraint(f"settings_hash ~ '{_HASH}'", name="settings_hash_form"),
        sa.CheckConstraint("settings_version >= 1", name="settings_version_positive"),
        sa.CheckConstraint("jsonb_typeof(gaps) = 'array'", name="gaps_is_a_list"),
    )
    op.create_table(
        "agent_calls",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "run_id", sa.BigInteger, sa.ForeignKey("research_runs.id"), nullable=False
        ),
        sa.Column("agent", sa.Text, nullable=False),
        sa.Column("agent_version", sa.Text, nullable=False),
        sa.Column("instructions_hash", sa.Text, nullable=False),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("schema_version", sa.Text),
        sa.Column("input_hash", sa.Text, nullable=False),
        sa.Column("tool_calls", JSONB, nullable=False),
        sa.Column("input_tokens", sa.BigInteger),
        sa.Column("output_tokens", sa.BigInteger),
        sa.Column("reasoning_tokens", sa.BigInteger),
        sa.Column("cost_budget", sa.Numeric),
        sa.Column("price_currency", sa.CHAR(3), nullable=False),
        sa.Column("budget_currency", sa.CHAR(3), nullable=False),
        sa.Column("fx_rate", sa.Numeric),
        sa.Column("fx_as_of", sa.Date),
        sa.Column("fx_source", sa.Text),
        sa.Column("fx_inverted", sa.Boolean),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False),
        sa.Column("outcome", sa.Text, nullable=False),
        sa.Column("failure_reason", sa.Text),
        sa.Column("safety_outcome", sa.Text, nullable=False),
        sa.Column("safety_categories", ARRAY(sa.Text), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(_in("outcome", _OUTCOMES), name="outcome_known"),
        sa.CheckConstraint(_in("safety_outcome", _SAFETY), name="safety_known"),
        sa.CheckConstraint(_in("failure_reason", _REASONS), name="reason_known"),
        sa.CheckConstraint(
            "(failure_reason is not null) = (outcome = 'failed')",
            name="reason_only_when_failed",
        ),
        # A cost needs both token counts, so it is never worked out from nothing
        sa.CheckConstraint(
            "cost_budget is null or "
            "(input_tokens is not null and output_tokens is not null)",
            name="cost_needs_tokens",
        ),
        sa.CheckConstraint(
            "coalesce(input_tokens, 0) >= 0 and coalesce(output_tokens, 0) >= 0 "
            "and coalesce(reasoning_tokens, 0) >= 0 and coalesce(cost_budget, 0) >= 0",
            name="numbers_not_negative",
        ),
        sa.CheckConstraint(
            "(input_tokens is null) = (output_tokens is null)", name="tokens_together"
        ),
        # None of these was sent: a call that is refused before any request
        sa.CheckConstraint(
            "attempts >= 1 or outcome = 'budget_reached' "
            "or coalesce(failure_reason in ('no_rate', 'no_price'), false)",
            name="attempts_at_least_one",
        ),
        sa.CheckConstraint(
            "attempts >= 0 and latency_ms >= 0", name="counts_not_negative"
        ),
        sa.CheckConstraint(
            "(fx_rate is null) = (fx_as_of is null) "
            "and (fx_rate is null) = (fx_source is null) "
            "and (fx_rate is null) = (fx_inverted is null) "
            "and coalesce(fx_rate, 1) > 0",
            name="fx_together",
        ),
        sa.CheckConstraint(
            "price_currency ~ '^[A-Z]{3}$' and budget_currency ~ '^[A-Z]{3}$'",
            name="currency_form",
        ),
        sa.CheckConstraint(
            f"input_hash ~ '{_HASH}' and instructions_hash ~ '{_HASH}'",
            name="hash_form",
        ),
        sa.CheckConstraint(
            f"agent ~ '{_NAME}' and agent_version ~ '{_NAME}' and model ~ '{_NAME}' "
            f"and coalesce(schema_version, 'v') ~ '{_NAME}' "
            f"and coalesce(fx_source, 'v') ~ '{_NAME}'",
            name="name_form",
        ),
        # Names only: letters, digits and underscores, never free text
        sa.CheckConstraint(
            "safety_categories::text "
            "~ '^\\{([A-Za-z0-9_]{1,64}(,[A-Za-z0-9_]{1,64})*)?\\}$'",
            name="categories_are_names",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(tool_calls) = 'array' and tool_calls::text "
            '~ \'^\\[("[A-Za-z0-9_-]{1,64}"(, "[A-Za-z0-9_-]{1,64}")*)?\\]$\'',
            name="tool_calls_are_names",
        ),
    )
    # The monthly sum, and the calls of a run
    op.create_index("agent_calls_started_at", "agent_calls", ["started_at"])
    op.create_index("agent_calls_run_id", "agent_calls", ["run_id"])


def downgrade() -> None:
    op.drop_table("agent_calls")
    op.drop_table("research_runs")
