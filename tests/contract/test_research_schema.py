"""The contract test on the research result and on a second schema (spec 027, T019,
REQ-019, US7-AS3 to AS5). The instructions hash and version rules live in
`tests/unit/research/test_research_instructions.py` (T010) and are referenced here."""

from collections.abc import Mapping
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict

from agentic_investment_research.agents.research.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
)
from agentic_investment_research.agents.research.schema import (
    SCHEMA_VERSION,
    ResearchResult,
)
from tests.support.agent_schema_contract import (
    assert_schema_contract,
    field_types,
    fields_hash,
)
from tests.unit.research.test_research_instructions import (
    EXPECTED_HASH,
    EXPECTED_VERSION,
)
from tests.unit.research.test_research_schema import good as normal

# Raised on purpose, together with SCHEMA_VERSION, when the result's fields change
RESEARCH_FIELDS_HASH = (
    "db50673f88b9cda2c61a726d056132cbff2deab1023fe122ecff7783699af1cf"
)


def unknown_basis() -> dict[str, Any]:
    result = normal()
    result["bull_points"] = []
    result["claims"] = [
        {"text": "Made-up gap.", "source_ref": None, "as_of": None, "basis": "unknown"}
    ]
    result["what_happened"] = {"text": "Made-up event.", "claim_indexes": [0]}
    result["why_it_matters"] = {"text": "Made-up reason.", "claim_indexes": [0]}
    return result


def without_metrics() -> dict[str, Any]:
    return {**normal(), "key_metrics": []}


GOOD = [normal(), unknown_basis(), without_metrics()]


def changed(**changes: Any) -> dict[str, Any]:
    return {**normal(), **changes}


def without(name: str) -> dict[str, Any]:
    result = normal()
    del result[name]
    return result


BAD = [
    changed(extra_field="MADE-UP"),
    without("summary"),
    without("claims"),
    changed(confidence="certain"),
    changed(what_happened={"text": "Made-up.", "claim_indexes": ["zero"]}),
    changed(schema_version="2"),
]


def test_the_research_result_meets_the_contract() -> None:
    assert_schema_contract(
        ResearchResult, GOOD, BAD, SCHEMA_VERSION, RESEARCH_FIELDS_HASH
    )


def test_the_instructions_version_and_hash_are_pinned_with_the_schema() -> None:
    # US7-AS1 and AS2: the rules of T010, referenced from the same file as the schema's
    assert INSTRUCTIONS_VERSION == EXPECTED_VERSION
    assert instructions_hash() == EXPECTED_HASH


def test_a_claim_with_a_source_and_a_basis_is_not_a_schema_failure() -> None:
    # That is `bad_claim_shape`, which the checks report, not the schema
    both = normal()
    both["claims"][0]["basis"] = "inference"

    assert ResearchResult.model_validate(both)


# -- The rule itself, on a second small schema --------------------------------------------


class Small(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"]
    verdict: Literal["ok", "not_ok"]
    note: str | None


SMALL_GOOD: list[Mapping[str, Any]] = [
    {"schema_version": "1", "verdict": "ok", "note": None},
    {"schema_version": "1", "verdict": "not_ok", "note": "Made-up."},
]
SMALL_BAD: list[Mapping[str, Any]] = [
    {"schema_version": "1", "verdict": "maybe", "note": None},
    {"schema_version": "1", "verdict": "ok"},
    {"schema_version": "1", "verdict": "ok", "note": None, "extra": 1},
]


def test_the_same_function_proves_a_second_schema() -> None:
    assert_schema_contract(Small, SMALL_GOOD, SMALL_BAD, "1", fields_hash(Small))


def test_a_new_field_without_a_new_hash_and_version_fails() -> None:
    pinned = fields_hash(Small)

    class Bigger(Small):
        extra: str

    with pytest.raises(AssertionError, match="fields changed"):
        assert_schema_contract(
            Bigger,
            [{**SMALL_GOOD[0], "extra": "x"}],
            [],
            "1",
            pinned,
        )


def test_the_hash_names_fields_and_types_not_descriptions() -> None:
    class Described(BaseModel):
        schema_version: Literal["1"]
        verdict: Literal["ok", "not_ok"]
        note: str | None = None

    assert fields_hash(Described) == fields_hash(Small)
    assert "verdict:" in "".join(field_types(Small))


def test_a_good_example_that_is_refused_fails_the_contract() -> None:
    with pytest.raises(AssertionError, match="good example 0 is refused"):
        assert_schema_contract(
            Small, [{"schema_version": "1"}], [], "1", fields_hash(Small)
        )


def test_a_bad_example_that_is_accepted_fails_the_contract() -> None:
    with pytest.raises(AssertionError, match="bad example 0 is accepted"):
        assert_schema_contract(Small, [], [SMALL_GOOD[0]], "1", fields_hash(Small))


def test_a_changed_version_fails_the_contract() -> None:
    with pytest.raises(AssertionError, match="version"):
        assert_schema_contract(Small, [], [], "2", fields_hash(Small))


def test_a_schema_that_is_not_strict_compatible_fails_the_contract() -> None:
    class Loose(BaseModel):
        schema_version: Literal["1"]
        name: str
        tags: list[str] = []

    # `tags` has a default: the strict schema drops it and requires it, so it is fine;
    # a pattern keyword is what strict mode refuses
    from pydantic import Field

    class Patterned(BaseModel):
        schema_version: Literal["1"]
        name: str = Field(pattern="^a+$")

    with pytest.raises(AssertionError, match="not strict compatible"):
        assert_schema_contract(Patterned, [], [], "1", fields_hash(Patterned))
    assert_schema_contract(Loose, [], [], "1", fields_hash(Loose))
