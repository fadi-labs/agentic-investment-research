"""The fields of the research run in the field table (spec 029, T015, REQ-020, US5-AS3,
AS4, AS7). Each new field has a fixed list or a whole-number range, and a value outside
it is left out, never repaired."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from agentic_investment_research.application.log_fields import safe_fields
from agentic_investment_research.application.settings.settings import SETTINGS_VERSION
from agentic_investment_research.application.settings.settings_models import LOG_FIELDS
from tests.support.research_fakes import shipped_settings

NEW_NAMES = [
    "agent",
    "model",
    "input_tokens",
    "output_tokens",
    "cost_micro",
    "round",
    "verdict",
    "item_result",
    "items",
    "model_calls",
    "tool_calls",
]
TABLE = list(LOG_FIELDS)
MODELS = {"gpt-5-mini", "gpt-5-nano"}
BIG = 2_147_483_647  # the largest whole number of a token or cost field
FIXED = {
    "agent": ["research", "critic"],
    "verdict": ["accept", "revise", "reject"],
    "item_result": ["accepted", "insufficient_evidence", "blocked"],
}
RANGES = {
    "input_tokens": (0, BIG),
    "output_tokens": (0, BIG),
    "cost_micro": (0, BIG),
    "round": (1, 100),
    "items": (0, 1_000_000),
    "model_calls": (0, 1_000_000),
    "tool_calls": (0, 1_000_000),
}


def kept(values: dict[str, Any], **more: Any) -> dict[str, Any]:
    return dict(safe_fields(values, TABLE, **more))


def test_the_new_names_are_in_the_table_and_in_the_shipped_logging_file() -> None:
    shipped = yaml.safe_load(Path("config/logging.yaml").read_text(encoding="utf-8"))

    assert set(NEW_NAMES) <= set(LOG_FIELDS)
    assert set(NEW_NAMES) <= set(shipped["allowed_fields"])
    assert set(shipped["allowed_fields"]) == set(LOG_FIELDS)


@pytest.mark.parametrize(("name", "values"), sorted(FIXED.items()))
def test_a_fixed_list_field_takes_its_values_and_nothing_else(
    name: str, values: list[str]
) -> None:
    for value in values:
        assert kept({name: value}) == {name: value}
    for bad in ("triage", "Synthetic Bank A/S", "ACCEPT", "", "accept ", 1, None):
        assert kept({name: bad}) == {}, (name, bad)


@pytest.mark.parametrize(("name", "limits"), sorted(RANGES.items()))
def test_a_range_field_takes_the_ends_and_leaves_out_what_is_outside(
    name: str, limits: tuple[int, int]
) -> None:
    low, high = limits

    assert kept({name: low}) == {name: low}
    assert kept({name: high}) == {name: high}
    assert kept({name: (low + high) // 2}) == {name: (low + high) // 2}
    for bad in (low - 1, high + 1, -5, True, 1.5, "7", None):
        assert kept({name: bad}) == {}, (name, bad)


def test_a_negative_count_is_left_out_and_the_rest_of_the_line_stays() -> None:
    values = {"event": "research_run_item", "tool_calls": -1, "items": 2}

    assert kept(values) == {"event": "research_run_item", "items": 2}


def test_the_model_must_be_a_deployment_name_of_the_settings() -> None:
    assert kept({"model": "gpt-5-mini"}, models=MODELS) == {"model": "gpt-5-mini"}
    assert kept({"model": "Synthetic Bank A/S"}, models=MODELS) == {}
    assert kept({"model": "gpt-5-mini-x"}, models=MODELS) == {}
    # No set, no value: the form of a name never decides
    assert kept({"model": "gpt-5-mini"}) == {}
    assert kept({"model": "gpt-5-mini"}, models=frozenset()) == {}


def test_the_new_events_are_accepted_and_an_unknown_one_becomes_unknown_event() -> None:
    for event in ("research_run_item", "research_run_finished"):
        assert kept({"event": event}) == {"event": event}
    assert kept({"event": "made up event"}) == {"event": "unknown_event"}


@pytest.mark.parametrize(
    "reason", ["critic_rejected", "critique_invalid", "workflow_failed"]
)
def test_the_new_reasons_are_in_the_one_reason_list(reason: str) -> None:
    assert kept({"reason": reason}) == {"reason": reason}
    assert kept({"reason": "Made-up free text about the item"}) == {}


def test_a_field_that_is_not_allowed_is_not_written() -> None:
    narrowed = [name for name in TABLE if name != "verdict"]

    assert safe_fields({"verdict": "accept"}, narrowed) == {}


def test_the_settings_version_counts_the_new_fields() -> None:
    assert SETTINGS_VERSION == 26


def test_a_logging_list_can_only_name_fields_of_the_table() -> None:
    settings = shipped_settings()
    logging = settings.logging.model_dump()
    logging["allowed_fields"] = [*logging["allowed_fields"], "prompt"]

    with pytest.raises(ValidationError):
        type(settings.logging).model_validate(logging)
    narrowed = [
        "timestamp",
        "event",
        "run_id",
        "correlation_id",
        "settings_hash",
        "settings_version",
        "agent",
        "round",
    ]
    logging["allowed_fields"] = narrowed
    assert type(settings.logging).model_validate(logging).allowed_fields == narrowed


# Spec 036, REQ-012: the assessor tools' event and names, and nothing else


def test_the_assessor_tool_event_and_names_are_accepted() -> None:
    from agentic_investment_research.application.assessor_tool_names import (
        ASSESSOR_TOOL_NAMES,
    )
    from agentic_investment_research.application.log_fields import safe_fields

    assert ASSESSOR_TOOL_NAMES == (
        "get_exposure",
        "check_policy",
        "get_risk",
        "simulate_purchase",
        "simulate_sale",
    )
    for name in ASSESSOR_TOOL_NAMES:
        assert safe_fields(
            {"event": "assessor_tool_call", "tool": name}, ("event", "tool")
        ) == {"event": "assessor_tool_call", "tool": name}
    for other in ("sell_check", "get_exposure ", "DK0000000019"):
        assert safe_fields({"tool": other}, ("tool",)) == {}


# -- Spec 039: the assessor's names -------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"agent": "portfolio_assessor"},
        {"category": "no_action"},
        {"category": "watch"},
        {"category": "review"},
        {"category": "consider_buying"},
        {"category": "consider_reducing"},
        {"category": "insufficient_evidence"},
    ],
)
def test_the_assessor_values_are_accepted(fields: dict[str, str]) -> None:
    assert kept(fields) == fields


@pytest.mark.parametrize(
    "fields",
    [
        {"agent": "assessor"},
        {"category": "buy"},
        {"category": "Made-up free text about the item"},
    ],
)
def test_any_other_assessor_value_is_refused(fields: dict[str, str]) -> None:
    assert kept(fields) == {}
