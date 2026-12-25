"""The definitions of the six research tools are strict (spec 026, T005, REQ-009,
US4-AS1)."""

import json
from pathlib import Path

import pytest

from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from tests.support.research_fakes import Rig, build_rig, shipped_settings

WITH_DAYS = {"get_price_history", "get_recent_filings", "get_announcements", "get_news"}


@pytest.fixture
def definitions() -> tuple[ToolDefinition, ...]:
    rig: Rig = build_rig(shipped_settings())
    return rig.tools.definitions()


def test_there_are_the_six_tools_in_the_order_of_their_names(
    definitions: tuple[ToolDefinition, ...],
) -> None:
    assert tuple(each.name for each in definitions) == TOOL_NAMES
    assert len(set(TOOL_NAMES)) == 6


def test_every_definition_is_strict_with_every_field_required(
    definitions: tuple[ToolDefinition, ...],
) -> None:
    for each in definitions:
        schema = each.parameters
        assert each.strict is True
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert list(schema["required"]) == list(schema["properties"])
        assert each.description.strip()


def test_an_optional_field_is_nullable_and_the_others_are_not(
    definitions: tuple[ToolDefinition, ...],
) -> None:
    for each in definitions:
        properties = each.parameters["properties"]
        assert properties["isin"]["type"] == "string"
        if each.name in WITH_DAYS:
            assert list(properties) == ["isin", "days"]
            assert properties["days"]["type"] == ["integer", "null"]
        else:
            assert list(properties) == ["isin"]


def test_no_definition_takes_an_address_or_free_text(
    definitions: tuple[ToolDefinition, ...],
) -> None:
    for each in definitions:
        for name, property_ in each.parameters["properties"].items():
            assert name not in {"url", "address", "uri", "path", "query", "text"}
            assert property_["type"] != "object"
        # The ISIN is the only way to name an instrument, and it has a fixed form
        assert (
            each.parameters["properties"]["isin"]["pattern"]
            == "^[A-Z]{2}[A-Z0-9]{9}[0-9]$"
        )


def test_days_are_bounded_by_the_settings(
    definitions: tuple[ToolDefinition, ...], tmp_path: Path
) -> None:
    for each in definitions:
        if each.name in WITH_DAYS:
            days = each.parameters["properties"]["days"]
            assert days["minimum"] == 1
            assert days["maximum"] == 90  # research_tools.max_period_days


def test_a_definition_is_plain_json(definitions: tuple[ToolDefinition, ...]) -> None:
    for each in definitions:
        assert json.loads(json.dumps(each.as_json())) == each.as_json()
        assert set(each.as_json()) == {"name", "description", "parameters", "strict"}
