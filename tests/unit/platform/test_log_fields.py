from typing import Any, get_args

import pytest

from agentic_investment_research.application.log_fields import Provider, safe_fields
from agentic_investment_research.application.settings.settings_models import LOG_FIELDS
from agentic_investment_research.domain.market.price_routing import HOLDINGS_EXPORT

# The field table in specs/004-cli-logging-tracing/spec.md
TABLE = [
    "timestamp",
    "level",
    "logger",
    "event",
    "run_id",
    "correlation_id",
    "command",
    "profile",
    "settings_hash",
    "settings_version",
    "duration_ms",
    "outcome",
    "instruments",
    "instruments_new",
    "instruments_completed",
    "instruments_unresolved",
    "links_changed",
    "skipped",
    "isin_gaps",
    "provider",
    "reason",
    "attempt",
    "requests",
    "waited_ms",
    "fetched",
    "unchanged",
    "not_fetched",
    "failed",
    "backfilled",
    "extended",
    "pending",
    "split_lists",
    "splits_signalled",
    "computed",
    "unavailable",
    "already_stored",
    "accounts",
    "transactions",
    "not_applied",
    "flagged",
    "matched",
    "holdings",
    "stale",
    "companies_matched",
    "filings_stored",
    "filings_unchanged",
    "stored",
    "unmatched",
    "ambiguous",
    "other_market",
    "malformed",
    "changed_upstream",
    "gaps",
    "tool",
    "shortened",
    "periods",  # spec 034: how many return periods were worked out
    "refused_path",
    "error_type",
    # spec 029: the research run
    "agent",
    "model",
    "input_tokens",
    "output_tokens",
    "cost_micro",
    "round",
    "verdict",
    "item_result",
    "category",  # spec 039
    "items",
    "model_calls",
    "tool_calls",
    "error_location",
]
# spec 010, research R13: counts of one resolution run, and no other numbers
COUNTS = [
    "instruments",
    "instruments_new",
    "instruments_completed",
    "instruments_unresolved",
    "links_changed",
    "skipped",
    "isin_gaps",  # spec 011, research R9: the ISIN gaps of one import
    # spec 012, research R16: the counts and durations of a market data update, and
    # the attempt number of a request
    "attempt",
    "requests",
    "waited_ms",
    "periods",  # spec 034: the return periods of one `status` run
    "fetched",
    "unchanged",
    "not_fetched",
    "failed",
    "backfilled",
    "extended",
    "pending",
    "split_lists",
    "splits_signalled",
    "computed",
    "unavailable",
    "already_stored",
    # spec 015, research R18: the counts of one positions reconciliation
    "accounts",
    "transactions",
    "not_applied",
    "flagged",
    "matched",
    # spec 016, research R15: the counts of one portfolio valuation
    "holdings",
    "stale",
    # spec 024: the counts of one filings update
    "companies_matched",
    "filings_stored",
    "filings_unchanged",
    "stored",
    "unmatched",
    "ambiguous",
    "other_market",
    "malformed",
    "changed_upstream",
    "gaps",
    "shortened",  # spec 026: how many items a research tool result left out
    "duration_ms",
]
# spec 029: the fields of the research run, tested in test_log_fields_extended.py
RUN_FIELDS = [
    "agent",
    "model",
    "input_tokens",
    "output_tokens",
    "cost_micro",
    "round",
    "verdict",
    "item_result",
    "category",  # spec 039
    "items",
    "model_calls",
    "tool_calls",
]
FITTING = {
    "event": [
        "command_started",
        "command_finished",
        "unexpected_error",
        "trace_export_failed",
        "library_message",
        "unknown_event",
        # spec 009, research R13: an event per file outcome, and retention
        "import_file_imported",
        "import_file_duplicate",
        "import_file_failed",
        "import_file_held",
        "import_retention_finished",
        "import_retention_failed",
        "import_file_time_not_set",
        # spec 010: one per resolution run, with counts only
        "instruments_resolved",
        # spec 012: one per source of an update, and one per request sent
        "market_data_updated",
        "market_data_request",
        # spec 015: one per status run with an account, with counts only
        "positions_reconciled",
        # spec 016: one per status run with an account, with counts only
        "portfolio_valued",
        # spec 023: the month's model spend reached the warn level, no amount
        "model_spend_warning",
        # spec 024: one per filings update, with counts only
        "filings_update",
        # spec 026: one per research tool call, with the tool and counts only
        "research_tool_call",
        # spec 036: one per assessor tool call, with the tool and counts only
        "assessor_tool_call",
    ],
    "tool": [
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_recent_filings",
        "get_announcements",
        "get_news",
        "get_exposure",
        "check_policy",
        "get_risk",
        "simulate_purchase",
        "simulate_sale",
    ],
    "provider": ["twelvedata", "eodhd", "frankfurter", "holdings_export", "sec_edgar"],
    "reason": [
        "timeout",
        "http_error",
        "rate_limit",
        "unauthorised",
        "not_found",
        "invalid_response",
        "currency_mismatch",
        "no_api_key",
        "no_contact",
        "company_not_found",
        "no_source",
        "symbol_not_found",
        "ambiguous_symbol",
    ],
    "command": [
        "import",
        "run",
        "report",
        "allocate",
        "sell-check",
        "status",
        "scorecard",
        "health",
        "config show",
    ],
    "profile": ["dev", "test", "demo", "prod"],
    "outcome": ["ok", "failed", "not_implemented", "blocked"],
}


def test_field_names_match_the_table() -> None:
    assert list(LOG_FIELDS) == TABLE


@pytest.mark.parametrize(
    ("field", "value"),
    [(f, value) for f, values in FITTING.items() for value in values],
)
def test_fitting_value_is_kept(field: str, value: str) -> None:
    assert safe_fields({field: value}, TABLE) == {field: value}


class EqualToAll(str):
    """Looks like an accepted value when compared, but is written as its own text."""

    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return hash("ok")


@pytest.mark.parametrize("field", FITTING)
def test_unfitting_value_is_left_out(field: str, fake_values: dict[str, str]) -> None:
    fitting = FITTING[field][0]
    unfitting: list[Any] = [
        *fake_values.values(),
        f"{fitting} {fake_values['amount']}",
        f"{fitting}\n",
        fitting.upper(),
        "",
        EqualToAll(fake_values["token"]),
        int(fake_values["quantity"]),
        True,
        None,
        [fitting],
        {fitting: fitting},
    ]
    expected = {"event": "unknown_event"} if field == "event" else {}

    for value in unfitting:
        assert safe_fields({field: value}, TABLE) == expected


def test_caller_cannot_supply_other_fields(fake_values: dict[str, str]) -> None:
    values = {
        "timestamp": "2026-12-08T18:00:00.000000+00:00",
        "level": "INFO",
        "logger": fake_values["token"],
        "run_id": "0" * 32,
        "correlation_id": "0" * 32,
        "settings_hash": "0" * 64,
        "settings_version": 3,
        "error_type": fake_values["token"],
        "error_location": "agentic_investment_research.interfaces.cli.main:1",
    }
    assert (
        values.keys()
        | FITTING.keys()
        | set(COUNTS)
        | {"refused_path"}
        | set(RUN_FIELDS)
    ) == set(TABLE)

    assert safe_fields({**values, "outcome": "ok"}, TABLE) == {"outcome": "ok"}


@pytest.mark.parametrize("field", FITTING)
def test_field_that_is_not_allowed_is_left_out(field: str) -> None:
    values = {name: fitting[0] for name, fitting in FITTING.items()}
    allowed = [name for name in TABLE if name != field]

    expected = {name: value for name, value in values.items() if name != field}
    assert safe_fields(values, allowed) == expected


def test_field_outside_the_table_is_left_out_even_if_allowed(
    fake_values: dict[str, str],
) -> None:
    assert safe_fields(fake_values, [*TABLE, *fake_values]) == {}


@pytest.mark.parametrize("field", COUNTS)
@pytest.mark.parametrize("value", [0, 1, 14, 1_000_000])
def test_a_count_is_kept(field: str, value: int) -> None:
    assert safe_fields({field: value}, TABLE) == {field: value}


@pytest.mark.parametrize("field", COUNTS)
def test_a_value_that_is_not_a_plain_count_is_left_out(
    field: str, fake_values: dict[str, str]
) -> None:
    class Count(int):
        pass

    unfitting: list[Any] = [
        *fake_values.values(),
        "14",
        "",
        True,
        False,
        -1,
        1_000_001,
        1.0,
        None,
        [14],
        Count(14),
    ]

    for value in unfitting:
        assert safe_fields({field: value}, TABLE) == {}


@pytest.mark.parametrize("field", COUNTS)
def test_a_count_that_is_not_allowed_is_left_out(field: str) -> None:
    allowed = [name for name in TABLE if name != field]

    assert safe_fields({field: 3}, allowed) == {}


@pytest.mark.parametrize("field", ["holdings", "stale"])
def test_the_valuation_counts_are_dropped_by_a_list_that_leaves_them_out(
    field: str,
) -> None:
    # A local `logging.yaml` from before settings version 11 still works (spec 016)
    old_list = [name for name in TABLE if name not in {"holdings", "stale"}]

    assert safe_fields({"event": "portfolio_valued", field: 4}, old_list) == {
        "event": "portfolio_valued"
    }
    assert safe_fields({"event": "portfolio_valued", field: 4}, TABLE) == {
        "event": "portfolio_valued",
        field: 4,
    }


def test_the_structure_event_and_its_counts_are_accepted() -> None:
    # Spec 021: no new field, only the event
    fields = {
        "event": "structure_computed",
        "provider": "eodhd",
        "computed": 3,
        "unavailable": 1,
        "already_stored": 2,
        "failed": 0,
        "duration_ms": 12,
    }

    assert safe_fields(fields, frozenset(LOG_FIELDS)) == fields


@pytest.mark.parametrize(
    "path",
    ["quantity", "instrument.account_number", "data.price_history.bars[].market_value"],
)
def test_a_path_of_field_names_is_kept(path: str) -> None:
    # Spec 026: the path of a refused field, which names a field and never a value
    assert safe_fields({"refused_path": path}, TABLE) == {"refused_path": path}


@pytest.mark.parametrize(
    "path",
    [
        "",
        "Quantity",
        "a b",
        "a.b\n",
        "a..b",
        ".a",
        "a.",
        "a.1",
        "SE-1234567",
        "a" * 201,
        "x[1]",
        None,
        5,
        ["a"],
    ],
)
def test_text_that_is_not_a_path_of_field_names_is_left_out(path: Any) -> None:
    assert safe_fields({"refused_path": path}, TABLE) == {}


def test_a_path_is_left_out_when_the_list_does_not_allow_it() -> None:
    allowed = [name for name in TABLE if name != "refused_path"]

    assert safe_fields({"refused_path": "quantity"}, allowed) == {}


def test_the_research_tool_names_are_those_of_the_tools() -> None:
    from agentic_investment_research.application.assessor_tool_names import (
        ASSESSOR_TOOL_NAMES,
    )
    from agentic_investment_research.application.research_tool_names import TOOL_NAMES

    assert tuple(FITTING["tool"]) == (*TOOL_NAMES, *ASSESSOR_TOOL_NAMES)


def test_the_logged_provider_names_include_the_shared_holdings_export_name() -> None:
    # A Literal cannot take the constant, so this keeps the two spellings together
    assert HOLDINGS_EXPORT in get_args(Provider)
