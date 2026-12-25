"""The contract test of an agent's output schema, shared by every agent (spec 027, T019).

`assert_schema_contract` proves, for any pydantic output model: it is compatible with
strict structured output (ADR-0014), the known good examples validate and the known bad
ones are refused, and the schema equals a pinned hash with a pinned version, so a changed
schema fails until both are raised on purpose. The research test calls it first; the
critic and the assessor tests call the same function later.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ValidationError

from agentic_investment_research.agents.schema_contract import (
    check_strict_compatible,
    strict_schema,
)

_VERSION_FIELD = (
    "schema_version"  # not a setting: the name of the field of every output
)


def field_types(model: type[BaseModel]) -> list[str]:
    """Every field of the strict schema as `path:type`, sorted. Names and types only."""
    schema = strict_schema(model)
    definitions: Mapping[str, Any] = schema.get("$defs", {})
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if not isinstance(node, dict):
            return
        reference = node.get("$ref")
        if isinstance(reference, str):
            walk(definitions[reference.rsplit("/", 1)[-1]], path)
            return
        for branch in node.get("anyOf", ()):
            walk(branch, path)
        if "items" in node:
            walk(node["items"], f"{path}[]")
        for name, child in node.get("properties", {}).items():
            child_path = f"{path}.{name}" if path else name
            kind = child.get("type", "ref" if "$ref" in child else "any")
            found.append(f"{child_path}:{json.dumps(kind)}")
            walk(child, child_path)

    walk(schema, "")
    return sorted(found)


def fields_hash(model: type[BaseModel]) -> str:
    """The SHA-256 of the sorted field names and types of the model's strict schema."""
    text = json.dumps(field_types(model), separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def schema_version_of(model: type[BaseModel]) -> str:
    """The constant that the schema fixes for `schema_version`."""
    version = strict_schema(model)["properties"][_VERSION_FIELD]["const"]
    assert isinstance(version, str)
    return version


def assert_schema_contract(
    model: type[BaseModel],
    good: Sequence[Mapping[str, Any]],
    bad: Sequence[Mapping[str, Any]],
    expected_version: str,
    expected_fields_hash: str,
) -> None:
    """Fail with a message that names the example by position, never its content."""
    problems = check_strict_compatible(strict_schema(model))
    assert problems == [], f"the schema is not strict compatible: {problems}"
    for index, example in enumerate(good):
        try:
            model.model_validate(example)
        except ValidationError as error:
            raise AssertionError(
                f"good example {index} is refused at "
                f"{[list(each['loc']) for each in error.errors()]}"
            ) from None
    for index, example in enumerate(bad):
        try:
            model.model_validate(example)
        except ValidationError:
            continue
        raise AssertionError(f"bad example {index} is accepted")
    assert schema_version_of(model) == expected_version, (
        "the schema version differs from the expected one"
    )
    assert fields_hash(model) == expected_fields_hash, (
        "the fields changed: raise the schema version and the pinned hash on purpose"
    )
