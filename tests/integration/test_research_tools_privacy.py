"""No seeded sensitive value reaches a tool result (spec 026, T008, US1-AS1, REQ-006,
REQ-011, SC-007, NFR-014, NFR-015).

An account number, quantities, market values, cost totals and cash are seeded into the
throwaway database beside the public data of the same instrument, and every tool is
called. Every name and value is made up.
"""

import json
from typing import Any

import pytest

from agentic_investment_research.application.research import research_tools
from agentic_investment_research.application.research.research_context import Output
from agentic_investment_research.application.research.research_tools import ToolError
from agentic_investment_research.application.research_tool_names import (
    TOOL_NAMES,
    ToolName,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from tests.integration.research_support import (
    keys_of,
    make_tools,
    result_of,
    text_of,
)
from tests.support.research_fakes import ISIN, SENSITIVE
from tests.support.research_seed import add_all_public, seed_sensitive

# The names that brd/09 never allows, as keys of a result
NEVER_KEYS = {
    "account_number",
    "account_ref",
    "account_id",
    "quantity",
    "market_value",
    "amount",
    "cost_basis",
    "cost_total",
    "cash",
    "cash_balance",
    "avg_cost",
    "realised_result",
    "realised",
    "transactions",
    "holdings",
    "position",
    "portfolio",
}


def assert_clean(text: str, payload: object) -> None:
    for name, value in SENSITIVE.items():
        assert value not in text, name
    assert not NEVER_KEYS & keys_of(payload)


@pytest.fixture
def tools_and_values(migrated: DatabaseSettings) -> Any:  # noqa: F811
    from tests.support.research_fakes import shipped_settings

    add_all_public(migrated, shipped_settings())
    values = seed_sensitive(migrated)
    return make_tools(migrated), values


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_no_seeded_sensitive_value_appears_in_a_tool_result(
    tools_and_values: Any, name: ToolName
) -> None:
    tools, _ = tools_and_values

    result = result_of(tools, name)

    assert_clean(text_of(result), result.payload)
    # The result is about public data: the instrument, and the envelope
    assert set(result.payload) == {
        "tool",
        "instrument",
        "generated_at",
        "data",
        "notes",
        "shortened",
    }


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_held_instrument_has_no_position_in_a_result(
    tools_and_values: Any, name: ToolName
) -> None:
    # The seeded holding is of this very instrument, and a result still says nothing of it
    tools, _ = tools_and_values

    result = result_of(tools, name)

    assert "position" not in result.payload
    assert "held" not in keys_of(result.payload)
    assert "weight_pct" not in keys_of(result.payload)


def test_the_seed_holds_the_values_it_is_meant_to_hide(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    # The values are really stored: the test would find them if a tool read them
    import psycopg

    seed_sensitive(migrated)
    with psycopg.connect(
        host=migrated.host,
        port=migrated.port,
        user="test",
        password="test",
        dbname=migrated.name,
    ) as connection:
        stored = json.dumps(
            [
                connection.execute(
                    "select quantity, avg_cost, last_price from snapshot_holdings"
                ).fetchall(),
                connection.execute("select account_ref from accounts").fetchall(),
                connection.execute(
                    "select amount, text, realised_result from transactions"
                ).fetchall(),
            ],
            default=str,
        )
    for name, value in SENSITIVE.items():
        if name not in (
            "cost_total",
            "realised",
        ):  # stored negated or on another column
            assert value in stored, name


def test_the_search_finds_a_value_that_does_leak() -> None:
    # The check itself: a payload that holds a seeded value fails it
    leaking = {"data": {"notes": [f"balance {SENSITIVE['cash']}"]}}
    with pytest.raises(AssertionError):
        assert_clean(json.dumps(leaking), leaking)
    keyed = {"data": {"quantity": 1}}
    with pytest.raises(AssertionError):
        assert_clean(json.dumps(keyed), keyed)


def test_a_tool_that_returns_a_seeded_field_is_blocked_not_returned(
    tools_and_values: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools, values = tools_and_values

    def leaking(*args: object, **kwargs: object) -> Output:
        return Output({"price_history": {"quantity": values["quantity"]}})

    monkeypatch.setitem(research_tools.HANDLERS, "get_price_history", leaking)

    found = tools.call("get_price_history", {"isin": ISIN, "days": None})

    assert isinstance(found, ToolError)
    assert found.code == "blocked_by_allowlist"
    assert values["quantity"] not in json.dumps(found.payload)
