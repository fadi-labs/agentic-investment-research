"""Migration 0007 and the call store on a real PostgreSQL (spec 023, T016 and T017).

US5-AS1 to US5-AS4, US5-AS7, US5-AS8, SC-008. Every run, call, rate and hash is made
up, and the server is the throwaway one of the test run.
"""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors
from sqlalchemy.exc import IntegrityError

from agentic_investment_research.application.model_calls import CallRecord
from agentic_investment_research.application.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    FxQuote,
    ModelOutcome,
    SafetyOutcome,
    TokenUsage,
)
from agentic_investment_research.infrastructure.database.model_calls import (
    PostgresCallStore,
    PostgresRateSource,
    RunNotOpen,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.settings.loader import load
from tests.integration.test_ledger import NOW, Query, connected
from tests.unit.model_fakes import Scripted, make_rig
from tests.unit.model_privacy_cases import (
    CASES,
    MARKERS,
    Case,
    request,
)

ENVIRONMENT = {
    # The shipped settings need an account, and the client needs an endpoint
    "AIR_PORTFOLIO__ACCOUNTS": json.dumps(
        [{"id": "main", "broker": "nordnet", "type": "regular", "label": "Synthetic"}]
    ),
    "AIR_MODELS__ENDPOINT": "https://fake-resource.openai.azure.com/openai/v1/",
    "AIR_MODELS__MAX_RETRIES": "0",
}
HASH = "c" * 64
INPUT_HASH = "d" * 64
START = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def refused(
    connection: psycopg.Connection[Any], statement: str, values: dict[str, Any]
) -> psycopg.Error:
    with pytest.raises(psycopg.Error) as raised:
        connection.execute(statement, values)  # type: ignore[arg-type]
    return raised.value


def call(run_id: int, **changes: Any) -> CallRecord:
    values: dict[str, Any] = {
        "run_id": run_id,
        "agent": "critic",
        "agent_version": "1",
        "instructions_hash": HASH,
        "model": "gpt-5-mini",
        "schema_version": None,
        "input_hash": INPUT_HASH,
        "tool_calls": (),
        "usage": TokenUsage(12_000, 3_000, 500),
        "cost_budget": Decimal("0.063"),
        "price_currency": "USD",
        "budget_currency": "DKK",
        "fx": FxQuote(Decimal("7"), date(2026, 12, 17), "frankfurter"),
        "attempts": 1,
        "latency_ms": 1200,
        "outcome": ModelOutcome.COMPLETED,
        "failure_reason": None,
        "safety_outcome": SafetyOutcome.PASSED,
        "safety_categories": (),
        "started_at": START,
    }
    return CallRecord(**{**values, **changes})


def open_run(store: PostgresCallStore, command: Any = "run") -> int:
    return store.open_run(command, START, HASH, 15)


# -- The migration (US5-AS1) --------------------------------------------------------


def test_the_migration_upgrades_a_database_that_holds_earlier_data(
    settings: DatabaseSettings, query: Query
) -> None:
    prepare_database(settings)
    with connected(settings) as connection:
        connection.execute(
            "insert into fx_rates (base, quote, as_of, rate, source, retrieved_at, "
            "published_at) values ('USD', 'DKK', %s, 7.0, 'frankfurter', %s, %s)",
            (date(2026, 12, 17), NOW, NOW),
        )

    prepare_database(settings)  # a second run changes nothing and does not fail

    assert query(settings.name, "table alembic_version") == [("0011",)]
    assert query(settings.name, "select count(*) from fx_rates") == [(1,)]
    assert query(settings.name, "select count(*) from research_runs") == [(0,)]


def test_the_migration_applies_over_a_database_at_the_earlier_revision(
    settings: DatabaseSettings, query: Query
) -> None:
    prepare_database(settings)
    with connected(settings) as connection:
        # Back to what 0006 left, with a row of an earlier slice
        connection.execute("drop table agent_calls")
        connection.execute("drop table research_runs")
        connection.execute("update alembic_version set version_num = '0006'")
        connection.execute(
            "insert into fx_rates (base, quote, as_of, rate, source, retrieved_at, "
            "published_at) values ('USD', 'DKK', %s, 7.0, 'frankfurter', %s, %s)",
            (date(2026, 12, 17), NOW, NOW),
        )

    prepare_database(settings)

    assert query(settings.name, "table alembic_version") == [("0011",)]
    assert query(settings.name, "select count(*) from fx_rates") == [(1,)]
    assert query(settings.name, "select count(*) from agent_calls") == [(0,)]


# -- Runs (US5-AS2, US5-AS4) --------------------------------------------------------


def test_a_run_opens_with_its_command_time_hash_and_version(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)

    run_id = open_run(store, "allocate")

    assert store.run_is_open(run_id)
    (row,) = query(
        migrated.name,
        "select command, status, started_at, finished_at, cost, tokens, "
        "settings_hash, settings_version, gaps::text from research_runs",
    )
    assert row == ("allocate", "running", START, None, None, None, HASH, 15, "[]")


@pytest.mark.parametrize("command", ["run", "allocate", "sell-check"])
def test_each_command_is_accepted(migrated: DatabaseSettings, command: str) -> None:
    assert PostgresCallStore(migrated).run_is_open(
        open_run(PostgresCallStore(migrated), command)
    )


def test_a_run_that_does_not_exist_is_not_open(migrated: DatabaseSettings) -> None:
    assert PostgresCallStore(migrated).run_is_open(12345) is False


def test_the_totals_of_a_closed_run_are_the_sums_of_its_calls(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    other = open_run(store)
    store.record_call(call(run_id))
    store.record_call(
        call(run_id, usage=TokenUsage(1000, 200), cost_budget=Decimal("0.0042"))
    )
    # No usage: adds nothing to either total
    store.record_call(
        call(
            run_id,
            usage=None,
            cost_budget=None,
            fx=None,
            outcome=ModelOutcome.BLOCKED_INPUT,
            safety_outcome=SafetyOutcome.BLOCKED_INPUT,
            safety_categories=("jailbreak",),
        )
    )
    store.record_call(call(other, cost_budget=Decimal("5")))

    totals = store.close_run(run_id, START + timedelta(minutes=1))

    assert totals.status == "completed"
    assert totals.cost == Decimal("0.0672")  # 0.063 + 0.0042
    assert totals.tokens == 12_000 + 3_000 + 1_000 + 200
    (row,) = query(
        migrated.name,
        f"select status, finished_at, cost, tokens from research_runs where id = {run_id}",
    )
    assert row == ("completed", START + timedelta(minutes=1), Decimal("0.0672"), 16200)
    assert not store.run_is_open(run_id)


def test_a_run_with_a_budget_stop_closes_as_budget_reached(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    store.record_call(
        call(
            run_id,
            usage=None,
            cost_budget=None,
            fx=None,
            attempts=0,
            outcome=ModelOutcome.BUDGET_REACHED,
        )
    )

    assert store.close_run(run_id, START).status == "budget_reached"


def test_a_failed_run_closes_as_failed_even_with_a_budget_stop(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)

    totals = store.close_run(run_id, START, failed=True)

    assert (totals.status, totals.cost, totals.tokens) == ("failed", 0, 0)


def test_a_second_close_is_refused_and_changes_nothing(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    store.close_run(run_id, START)

    with pytest.raises(RunNotOpen):
        store.close_run(run_id, START + timedelta(hours=1), failed=True)

    assert query(migrated.name, "select status, finished_at from research_runs") == [
        ("completed", START)
    ]


def test_a_run_that_does_not_exist_cannot_be_closed(migrated: DatabaseSettings) -> None:
    with pytest.raises(RunNotOpen):
        PostgresCallStore(migrated).close_run(777, START)


# -- Calls (US5-AS3, US5-AS7, US5-AS8) -----------------------------------------------


def test_a_call_is_stored_with_every_field(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)

    store.record_call(
        call(
            run_id,
            tool_calls=("get_news", "get-filing"),
            schema_version="assessment-v1",
            safety_outcome=SafetyOutcome.ANNOTATED,
            safety_categories=("hate",),
        )
    )

    (row,) = query(
        migrated.name,
        "select run_id, agent, agent_version, instructions_hash, model, schema_version, "
        "input_hash, tool_calls::text, input_tokens, output_tokens, reasoning_tokens, "
        "cost_budget, price_currency, budget_currency, fx_rate, fx_as_of, fx_source, "
        "fx_inverted, attempts, latency_ms, outcome, failure_reason, safety_outcome, "
        "safety_categories, started_at from agent_calls",
    )
    assert row == (
        run_id, "critic", "1", HASH, "gpt-5-mini", "assessment-v1", INPUT_HASH,
        '["get_news", "get-filing"]', 12_000, 3_000, 500, Decimal("0.063"), "USD",
        "DKK", Decimal("7"), date(2026, 12, 17), "frankfurter", False, 1, 1200,
        "completed", None, "annotated", ["hate"], START,
    )  # fmt: skip


def test_a_failed_call_is_stored_with_its_reason_and_attempts(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)

    store.record_call(
        call(
            run_id,
            usage=None,
            cost_budget=None,
            fx=None,
            attempts=3,
            outcome=ModelOutcome.FAILED,
            failure_reason=FailureReason.RATE_LIMIT,
        )
    )

    assert query(
        migrated.name,
        "select outcome, failure_reason, attempts, input_tokens, cost_budget, "
        "fx_rate from agent_calls",
    ) == [("failed", "rate_limit", 3, None, None, None)]


def test_a_redirected_call_and_unknown_reasoning_tokens_are_stored(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    store.record_call(
        call(
            run_id,
            usage=TokenUsage(1000, 200),  # no reasoning detail: unknown, not zero
            cost_budget=Decimal("0.0042"),
        )
    )
    store.record_call(
        call(
            run_id,
            usage=None,
            cost_budget=None,
            fx=None,
            outcome=ModelOutcome.FAILED,
            failure_reason=FailureReason.REDIRECTED,
        )
    )

    assert query(
        migrated.name,
        "select outcome, failure_reason, reasoning_tokens from agent_calls order by id",
    ) == [("completed", None, None), ("failed", "redirected", None)]


def test_a_call_outside_a_run_is_refused_by_the_foreign_key(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresCallStore(migrated)

    with pytest.raises(IntegrityError) as error:
        store.record_call(call(424242))

    assert isinstance(error.value.orig, errors.ForeignKeyViolation)
    assert query(migrated.name, "select count(*) from agent_calls") == [(0,)]


BAD_CALLS: list[tuple[str, dict[str, Any]]] = [
    ("unknown outcome", {"outcome": "ok"}),
    ("unknown safety outcome", {"safety_outcome": "fine"}),
    ("unknown failure reason", {"outcome": "failed", "failure_reason": "oops"}),
    ("reason without a failure", {"failure_reason": "timeout"}),
    ("failure without a reason", {"outcome": "failed"}),
    ("cost without tokens", {"input_tokens": None, "output_tokens": None}),
    ("only one token count", {"output_tokens": None, "cost_budget": None}),
    ("negative tokens", {"input_tokens": -1}),
    ("negative cost", {"cost_budget": Decimal("-0.1")}),
    ("negative attempts", {"attempts": -1}),
    ("no attempt for a normal call", {"attempts": 0}),
    ("negative latency", {"latency_ms": -5}),
    ("rate without date", {"fx_as_of": None}),
    ("rate without source", {"fx_source": None}),
    ("rate zero", {"fx_rate": Decimal(0)}),
    ("a lower-case currency", {"budget_currency": "dkk"}),
    ("a short hash", {"input_hash": "abc"}),
    ("an upper-case hash", {"instructions_hash": "A" * 64}),
    ("free text as an agent", {"agent": "a prompt with spaces and a secret"}),
    ("free text as a model", {"model": "gpt 5\nmini"}),
    ("free text as a version", {"schema_version": "text, more text"}),
    ("free text as a category", {"safety_categories": ["not a name"]}),
    ("a category with a comma", {"safety_categories": ["a,b"]}),
    ("a tool argument", {"tool_calls": '["get_news(\\"SECRET\\")"]'}),
    ("tool calls not a list", {"tool_calls": '{"a": 1}'}),
]
ROW = (
    "insert into agent_calls (run_id, agent, agent_version, instructions_hash, model, "
    "schema_version, input_hash, tool_calls, input_tokens, output_tokens, "
    "reasoning_tokens, cost_budget, price_currency, budget_currency, fx_rate, fx_as_of, "
    "fx_source, fx_inverted, attempts, latency_ms, outcome, failure_reason, "
    "safety_outcome, safety_categories, started_at) values "
    "(%(run_id)s, %(agent)s, %(agent_version)s, %(instructions_hash)s, %(model)s, "
    "%(schema_version)s, %(input_hash)s, %(tool_calls)s::jsonb, %(input_tokens)s, "
    "%(output_tokens)s, %(reasoning_tokens)s, %(cost_budget)s, %(price_currency)s, "
    "%(budget_currency)s, %(fx_rate)s, %(fx_as_of)s, %(fx_source)s, %(fx_inverted)s, "
    "%(attempts)s, %(latency_ms)s, %(outcome)s, %(failure_reason)s, "
    "%(safety_outcome)s, %(safety_categories)s, %(started_at)s)"
)


def raw_values(run_id: int, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "run_id": run_id,
        "agent": "critic",
        "agent_version": "1",
        "instructions_hash": HASH,
        "model": "gpt-5-mini",
        "schema_version": None,
        "input_hash": INPUT_HASH,
        "tool_calls": "[]",
        "input_tokens": 10,
        "output_tokens": 5,
        "reasoning_tokens": 1,
        "cost_budget": Decimal("0.01"),
        "price_currency": "USD",
        "budget_currency": "DKK",
        "fx_rate": Decimal(7),
        "fx_as_of": date(2026, 12, 17),
        "fx_source": "frankfurter",
        "fx_inverted": False,
        "attempts": 1,
        "latency_ms": 10,
        "outcome": "completed",
        "failure_reason": None,
        "safety_outcome": "passed",
        "safety_categories": [],
        "started_at": START,
    }
    return {**values, **changes}


def test_the_plain_row_of_these_tests_is_accepted(migrated: DatabaseSettings) -> None:
    run_id = open_run(PostgresCallStore(migrated))
    with connected(migrated) as connection:
        connection.execute(ROW, raw_values(run_id))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "changes"), BAD_CALLS, ids=[name for name, _ in BAD_CALLS]
)
def test_each_check_constraint_refuses_a_bad_value(
    migrated: DatabaseSettings, name: str, changes: dict[str, Any]
) -> None:
    run_id = open_run(PostgresCallStore(migrated))
    with connected(migrated) as connection:
        error = refused(connection, ROW, raw_values(run_id, **changes))
    assert isinstance(error, errors.CheckViolation), name


def test_a_long_currency_is_refused_by_the_column_type(
    migrated: DatabaseSettings,
) -> None:
    # The columns are CHAR(3), like the other currency columns, so the type refuses it
    run_id = open_run(PostgresCallStore(migrated))
    with connected(migrated) as connection:
        error = refused(connection, ROW, raw_values(run_id, price_currency="USDX"))
    assert isinstance(error, errors.StringDataRightTruncation)


@pytest.mark.parametrize(
    "outcome", [("budget_reached", None), ("failed", "no_rate"), ("failed", "no_price")]
)
def test_a_call_refused_before_any_request_may_have_no_attempt(
    migrated: DatabaseSettings, outcome: tuple[str, str | None]
) -> None:
    run_id = open_run(PostgresCallStore(migrated))
    with connected(migrated) as connection:
        connection.execute(  # type: ignore[call-overload]
            ROW,
            raw_values(
                run_id,
                attempts=0,
                outcome=outcome[0],
                failure_reason=outcome[1],
                input_tokens=None,
                output_tokens=None,
                cost_budget=None,
                fx_rate=None,
                fx_as_of=None,
                fx_source=None,
                fx_inverted=None,
            ),
        )


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("an unknown command", {"command": "buy"}),
        ("an unknown status", {"status": "paused"}),
        ("finished while running", {"finished_at": START}),
        ("not finished when done", {"status": "completed"}),
        ("a short hash", {"settings_hash": "abc"}),
        ("version zero", {"settings_version": 0}),
        ("negative cost", {"status": "completed", "finished_at": START, "cost": -1}),
        ("negative tokens", {"status": "failed", "finished_at": START, "tokens": -1}),
        ("gaps not a list", {"gaps": '{"a": 1}'}),
    ],
)
def test_a_run_refuses_a_bad_value(
    migrated: DatabaseSettings, name: str, changes: dict[str, Any]
) -> None:
    values: dict[str, Any] = {
        "command": "run",
        "status": "running",
        "finished_at": None,
        "cost": None,
        "tokens": None,
        "settings_hash": HASH,
        "settings_version": 15,
        "gaps": "[]",
        **changes,
    }
    with connected(migrated) as connection:
        error = refused(
            connection,
            "insert into research_runs (command, status, started_at, finished_at, "
            "cost, tokens, settings_hash, settings_version, gaps) values "
            "(%(command)s, %(status)s, now(), %(finished_at)s, %(cost)s, %(tokens)s, "
            "%(settings_hash)s, %(settings_version)s, %(gaps)s::jsonb)",
            values,
        )
    assert isinstance(error, errors.CheckViolation), name


# -- The month's spend (US4-AS8) and the rate lookup (US4-AS4) -----------------------


def test_the_month_sum_ignores_null_costs_and_other_months(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    start, end = START.replace(day=1, hour=0), START.replace(month=12, day=31, hour=23)
    store.record_call(call(run_id, cost_budget=Decimal("1.25"), started_at=start))
    store.record_call(call(run_id, cost_budget=Decimal("2.5"), started_at=START))
    store.record_call(
        call(
            run_id,
            usage=None,
            cost_budget=None,
            fx=None,
            outcome=ModelOutcome.FAILED,
            failure_reason=FailureReason.TIMEOUT,
        )  # fmt: skip
    )
    # One second before the month, and exactly at its end
    store.record_call(
        call(run_id, cost_budget=Decimal(100), started_at=start - timedelta(seconds=1))
    )
    store.record_call(call(run_id, cost_budget=Decimal(200), started_at=end))

    assert store.month_spend(start, end) == Decimal("3.75")


def test_the_spend_of_an_empty_month_is_zero(migrated: DatabaseSettings) -> None:
    store = PostgresCallStore(migrated)

    assert store.month_spend(START, START + timedelta(days=30)) == 0


def test_calls_of_a_run_that_never_ended_still_count(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresCallStore(migrated)
    run_id = open_run(store)
    store.record_call(call(run_id, cost_budget=Decimal("4")))

    assert store.run_is_open(run_id)
    assert store.month_spend(START - timedelta(days=1), START + timedelta(days=1)) == 4


def add_rate(
    settings: DatabaseSettings, base: str, quote: str, day: date, rate: str,
    source: str = "frankfurter", retrieved: datetime = NOW,
) -> None:  # fmt: skip
    with connected(settings) as connection:
        connection.execute(
            "insert into fx_rates (base, quote, as_of, rate, source, retrieved_at, "
            "published_at) values (%s, %s, %s, %s, %s, %s, %s)",
            (base, quote, day, Decimal(rate), source, retrieved, retrieved),
        )


def test_the_rate_is_the_latest_on_or_before_the_date(
    migrated: DatabaseSettings,
) -> None:
    for day, rate in ((10, "6.5"), (15, "7"), (20, "9")):
        add_rate(migrated, "USD", "DKK", date(2026, 12, day), rate)
    rates = PostgresRateSource(migrated)

    assert rates.rate("USD", "DKK", date(2026, 12, 18)) == FxQuote(
        Decimal("7"), date(2026, 12, 15), "frankfurter", False
    )
    assert rates.rate("USD", "DKK", date(2026, 12, 15)) is not None
    assert rates.rate("USD", "DKK", date(2026, 12, 15)).as_of == date(2026, 12, 15)  # type: ignore[union-attr]
    assert rates.rate("USD", "DKK", date(2026, 12, 9)) is None


def test_the_opposite_pair_gives_an_exact_inverse(migrated: DatabaseSettings) -> None:
    add_rate(migrated, "DKK", "USD", date(2026, 12, 15), "0.125")

    found = PostgresRateSource(migrated).rate("USD", "DKK", date(2026, 12, 18))

    assert found == FxQuote(Decimal("8"), date(2026, 12, 15), "frankfurter", True)


def test_the_newer_of_the_pair_and_its_opposite_wins(
    migrated: DatabaseSettings,
) -> None:
    add_rate(migrated, "USD", "DKK", date(2026, 12, 10), "7")
    add_rate(migrated, "DKK", "USD", date(2026, 12, 16), "0.25")
    rates = PostgresRateSource(migrated)

    newer = rates.rate("USD", "DKK", date(2026, 12, 18))
    older = rates.rate("USD", "DKK", date(2026, 12, 12))

    assert newer == FxQuote(Decimal("4"), date(2026, 12, 16), "frankfurter", True)
    assert older == FxQuote(Decimal("7"), date(2026, 12, 10), "frankfurter", False)


def test_the_stored_pair_wins_on_the_same_day(migrated: DatabaseSettings) -> None:
    add_rate(migrated, "USD", "DKK", date(2026, 12, 15), "7")
    add_rate(migrated, "DKK", "USD", date(2026, 12, 15), "0.2")

    found = PostgresRateSource(migrated).rate("USD", "DKK", date(2026, 12, 18))

    assert found is not None
    assert (found.rate, found.inverted) == (Decimal("7"), False)


def test_no_rate_at_all_is_none(migrated: DatabaseSettings) -> None:
    assert PostgresRateSource(migrated).rate("USD", "DKK", date(2026, 12, 18)) is None


# -- Nothing that can hold free text (REQ-018) ---------------------------------------

# The columns that may hold text, and what each holds: names, hashes, currencies
ALLOWED_TEXT = {
    "research_runs": {"command", "status", "settings_hash"},
    "agent_calls": {
        "agent", "agent_version", "instructions_hash", "model", "schema_version",
        "input_hash", "price_currency", "budget_currency", "fx_source", "outcome",
        "failure_reason", "safety_outcome",
    },
}  # fmt: skip
# `jsonb` and `text[]` columns, which have their own form checks above
ALLOWED_STRUCTURED = {
    "research_runs": {"gaps"},
    "agent_calls": {"tool_calls", "safety_categories"},
}
COLUMNS = """
    select table_name, column_name, data_type from information_schema.columns
    where table_schema = 'public' and table_name in ('research_runs', 'agent_calls')
"""


def test_no_column_can_hold_free_text_that_is_not_listed(
    migrated: DatabaseSettings, query: Query
) -> None:
    text_types = {"text", "character varying", "character"}
    found: dict[str, dict[str, set[str]]] = {}
    for table, column, kind in query(migrated.name, COLUMNS):
        group = (
            "text"
            if kind in text_types
            else "structured"
            if kind in {"jsonb", "json", "ARRAY"}
            else "other"
        )
        found.setdefault(str(table), {}).setdefault(group, set()).add(str(column))

    for table in ("research_runs", "agent_calls"):
        assert found[table].get("text", set()) == ALLOWED_TEXT[table]
        assert found[table].get("structured", set()) == ALLOWED_STRUCTURED[table]


def test_every_allowed_text_column_is_limited_by_a_check(
    migrated: DatabaseSettings, query: Query
) -> None:
    constraints = {
        str(table): " ".join(
            str(text)
            for t, text in query(
                migrated.name,
                "select conrelid::regclass::text, pg_get_constraintdef(oid) "
                "from pg_constraint where contype = 'c'",
            )
            if t == table
        )
        for table in ("research_runs", "agent_calls")
    }
    for table, columns in ALLOWED_TEXT.items():
        for column in sorted(columns | ALLOWED_STRUCTURED[table]):
            assert column in constraints[table], f"{table}.{column} has no check"


# -- No content in any column, for a call of every outcome (T017; SC-003) -------------


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_no_marker_is_in_any_column_of_either_table(
    migrated: DatabaseSettings, query: Query, case: Case, root: Path
) -> None:
    store = PostgresCallStore(migrated)
    settings = load(Settings, root, ENVIRONMENT).settings
    rig = make_rig(settings, Scripted(list(case.script)), store=store, open_run=False)
    run_id = store.open_run("run", START, HASH, 15)
    client = FrameworkModelClient(
        settings, rig.guard, ENVIRONMENT["AIR_MODELS__ENDPOINT"]
    )
    context = replace(rig.context(), run_id=run_id)

    result = asyncio.run(client.call(context, request()))
    store.close_run(run_id, START + timedelta(seconds=1))

    dumped = "\n".join(
        str(row[0])
        for table in ("research_runs", "agent_calls")
        for row in query(migrated.name, f"select row_to_json(t)::text from {table} t")
    )
    assert f'"outcome":"{result.outcome.value}"' in dumped
    for marker in MARKERS:
        assert marker not in dumped, f"{case.name}: {marker[:12]} found"
