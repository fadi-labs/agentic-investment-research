"""No seeded size or identity reaches an assessor result, error or log (spec 036, T012,
REQ-005, REQ-013, US4-AS1, AS3, AS4, SC-006). Every name and value is made up.
"""

import json
import logging

import pytest

from agentic_investment_research.application.assessor_tools import ToolResult
from agentic_investment_research.application.settings_models import (
    DatabaseSettings,
    ShareWithModels,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.positions import (
    PostgresPositionsReader,
)
from tests.integration.assessor_support import (
    SENSITIVE,
    every_call,
    keys_of,
    loaded_for,
    seed,
    tools_for,
)
from tests.integration.research_support import migrated  # noqa: F401
from tests.returns_app import NOW

# The names that brd/09 never allows, as keys of a result
NEVER_KEYS = {
    "account_number",
    "account_id",
    "account_label",
    "quantity",
    "market_value",
    "value_base",
    "amount",
    "cost_basis",
    "cost_total",
    "cash",
    "cash_balance",
    "realised_gain",
    "dividend_amount",
    "fees",
    "transactions",
    "price",
    "average_purchase_price",
    "days_held",
    "entry_date",
}


def assert_no_value(text: str) -> None:
    for name, value in SENSITIVE.items():
        assert value not in text, name
        if value.isdigit():
            assert f"{int(value):,}" not in text, name


def test_the_seeded_values_are_really_stored(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    # The search would find them if a tool wrote them: they are in the ledger it reads
    seed(migrated)

    entries = PostgresPositionsReader(migrated).ledger_entries("nordnet")

    stored = " ".join(
        f"{each.row.quantity} {each.row.amount} {each.row.brokerage} "
        f"{each.row.realised_result} {each.row.text}"
        for each in entries
    )
    for name in ("account_number", "quantity_s", "fee", "dividend", "realised_gain"):
        assert SENSITIVE[name] in stored, name
    assert (
        loaded_for(migrated).settings.portfolio.accounts[0].label
        == (SENSITIVE["account_label"])
    )
    assert NOW == FrozenClock(NOW).now()


def test_no_seeded_value_is_in_any_result_error_or_log(
    migrated: DatabaseSettings,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed(migrated)
    caplog.set_level(logging.DEBUG, logger="agentic_investment_research")

    answers = every_call(tools_for(migrated))

    for name, found in answers:
        assert_no_value(found.json())
        assert not NEVER_KEYS & keys_of(found.payload), name
    logged = json.dumps(
        [
            {
                key: str(value)
                for key, value in record.__dict__.items()
                # pytest's own rendering and the times of the record
                if key
                in (
                    "msg",
                    "tool",
                    "outcome",
                    "shortened",
                    "refused_path",
                    "args",
                )
            }
            for record in caplog.records
            if record.name.startswith("agentic_investment_research")
        ]
    )
    assert "assessor_tool_call" in logged
    assert_no_value(logged)
    assert "DK000000" not in logged


def weights_in(payload: object) -> set[str]:
    return {key for key in keys_of(payload) if "weight" in key} | (
        {"part_of_holding_pct"} & keys_of(payload)
    )


def test_the_full_setting_returns_what_the_narrowing_leaves_out(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    seed(migrated)

    keys = set().union(
        *(keys_of(found.payload) for _, found in every_call(tools_for(migrated)))
    )

    assert {
        "weight_pct",
        "before_weight_pct",
        "after_weight_pct",
        "top_n_weight_pct",
        "weight_left_out_pct",
        "part_of_holding_pct",
        "unrealised_gain_pct",
        "drop_pct",
        "exposure",
    } <= keys


def test_weights_off_leave_out_every_weight(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    seed(migrated)
    tools = tools_for(
        migrated,
        privacy__share_with_models=ShareWithModels(
            purchase_price_per_share=True,
            unrealised_gain_pct=True,
            days_held=True,
            weights=False,
        ),
    )

    for name, found in every_call(tools):
        if not isinstance(found, ToolResult):
            continue
        assert not weights_in(found.payload), name
        assert "exposure" not in keys_of(found.payload), name
        for result in found.payload["portfolio"].get("policy", {}).get("results", []):
            assert {"rule", "status", "reason"} <= set(result)
            assert result["rule"] == "review_drop" or "drop_pct" not in result
            assert "limit_pct" in result


def test_gain_off_leaves_out_the_gain_and_the_review_drop(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    seed(migrated)
    tools = tools_for(
        migrated,
        privacy__share_with_models=ShareWithModels(
            purchase_price_per_share=True,
            unrealised_gain_pct=False,
            days_held=True,
            weights=True,
        ),
    )

    statuses = []
    for name, found in every_call(tools):
        if not isinstance(found, ToolResult):
            continue
        assert not {"unrealised_gain_pct", "drop_pct"} & keys_of(found.payload), name
        statuses += [
            each["status"]
            for each in found.payload["portfolio"].get("policy", {}).get("results", [])
            if each["rule"] == "review_drop"
        ]
    assert statuses
