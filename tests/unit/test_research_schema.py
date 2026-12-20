"""The strict schema of the research result (spec 027, T007, REQ-002, REQ-004)."""

import json
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from agentic_investment_research.agents.research.schema import (
    SCHEMA_VERSION,
    Claim,
    KeyMetric,
    Point,
    ResearchResult,
)
from agentic_investment_research.agents.schema_contract import (
    REFUSED_KEYWORDS,
    check_strict_compatible,
    strict_schema,
)


def good() -> dict[str, Any]:
    return {
        "schema_version": "1",
        "summary": "Made-up summary.",
        "what_happened": {"text": "Made-up event.", "claim_indexes": [0]},
        "why_it_matters": {"text": "Made-up reason.", "claim_indexes": [1]},
        "bull_points": [],
        "bear_points": [],
        "key_metrics": [
            {
                "name": "Close",
                "value": "100.50",
                "unit": "DKK",
                "source_ref": "price:x:DK0000000019",
                "as_of": "2026-12-17",
            }
        ],
        "unknowns": ["No technicals are stored."],
        "claims": [
            {
                "text": "Made-up claim.",
                "source_ref": "evidence:1",
                "as_of": "2026-12-17",
                "basis": None,
            },
            {
                "text": "Made-up guess.",
                "source_ref": None,
                "as_of": None,
                "basis": "inference",
            },
        ],
        "confidence": "medium",
        "horizon_relevance": "core",
    }


def walk(node: Any, found: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            walk(value, found)
    elif isinstance(node, list):
        for value in node:
            walk(value, found)


def test_the_generated_schema_is_strict_compatible() -> None:
    assert check_strict_compatible(strict_schema(ResearchResult)) == []


def test_every_object_has_no_additional_properties_and_every_field_required() -> None:
    objects: list[dict[str, Any]] = []
    walk(strict_schema(ResearchResult), objects)

    assert len(objects) == 4  # the result, a claim, a point and a key metric
    for each in objects:
        assert each["additionalProperties"] is False
        assert each["required"] == list(each["properties"])


def test_no_refused_keyword_is_in_the_schema() -> None:
    text = repr(strict_schema(ResearchResult))

    for keyword in REFUSED_KEYWORDS:
        assert f"'{keyword}':" not in text


def test_the_optional_fields_of_a_claim_are_nullable() -> None:
    claim = strict_schema(ResearchResult)["$defs"]["Claim"]["properties"]

    assert claim["source_ref"]["type"] == ["string", "null"]
    assert claim["as_of"]["type"] == ["string", "null"]
    assert claim["basis"]["type"] == ["string", "null"]
    assert claim["basis"]["enum"] == ["inference", "unknown", None]


def test_the_schema_version_is_a_constant_string() -> None:
    schema = strict_schema(ResearchResult)

    assert SCHEMA_VERSION == "1"
    assert schema["properties"]["schema_version"] == {"const": "1", "type": "string"}


def test_money_is_a_decimal_string_and_never_a_number() -> None:
    value = strict_schema(ResearchResult)["$defs"]["KeyMetric"]["properties"]["value"]

    assert value == {"type": "string"}


def test_a_valid_result_parses() -> None:
    parsed = ResearchResult.model_validate_json(json.dumps(good()))

    assert parsed.claims[1] == Claim(
        text="Made-up guess.", source_ref=None, as_of=None, basis="inference"
    )
    assert parsed.what_happened == Point(text="Made-up event.", claim_indexes=[0])
    assert isinstance(parsed.key_metrics[0], KeyMetric)


@pytest.mark.parametrize(
    "change",
    [
        {"extra": 1},
        {"confidence": "certain"},
        {"horizon_relevance": "never"},
        {"schema_version": "2"},
        {"summary": 5},
        {"bull_points": [{"text": "x", "claim_indexes": ["0"]}]},
    ],
)
def test_a_result_that_does_not_match_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ResearchResult.model_validate({**good(), **change})


def test_a_missing_field_is_refused() -> None:
    document = good()
    del document["unknowns"]

    with pytest.raises(ValidationError):
        ResearchResult.model_validate(document)


class _Open(BaseModel):
    name: str
    note: str | None = None


def test_the_compatibility_check_names_what_is_wrong() -> None:
    bad: dict[str, Any] = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "pattern": "^a"},
            "note": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
            "list": {"type": "array"},
        },
        "required": ["name"],
    }

    problems = check_strict_compatible(bad)

    assert "additionalProperties is not false" in " ".join(problems)
    assert "not every property is required" in " ".join(problems)
    assert any("name: keyword pattern is refused" in each for each in problems)
    assert any("note: keyword oneOf is refused" in each for each in problems)
    assert any("list: an array has no items" in each for each in problems)


def test_a_plain_pydantic_model_with_a_default_is_made_strict() -> None:
    schema = strict_schema(_Open)

    assert check_strict_compatible(schema) == []
    assert schema["required"] == ["name", "note"]
    assert "default" not in repr(schema)
