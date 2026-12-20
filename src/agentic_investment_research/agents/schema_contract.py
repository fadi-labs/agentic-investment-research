"""The strict JSON schema of an agent's output, and its compatibility check (spec 027).

ADR-0014: a model call asks for a strict output schema. Strict mode wants every property
required, optional values nullable, no additional properties and none of the keywords
that it refuses (limits are checked in code, after the answer). `strict_schema` turns a
pydantic model into such a schema; `check_strict_compatible` lists what is still wrong
by path and keyword, so any later agent schema can be proved with the same two functions.
"""

from typing import Any

from pydantic import BaseModel

type Schema = dict[str, Any]

# not a setting: the keywords that strict mode refuses, or that this app keeps in code
REFUSED_KEYWORDS: frozenset[str] = frozenset(
    {
        "default",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "oneOf",
        "allOf",
        "not",
        "patternProperties",
        "if",
        "then",
        "else",
    }
)
_NULL: Schema = {"type": "null"}
_DROPPED = frozenset({"title", "default"})  # not a setting: noise of the generator


def _nullable(branches: list[Schema]) -> Schema | None:
    """`T or null` as one schema, or None when `anyOf` is something else."""
    others = [each for each in branches if each != _NULL]
    if len(branches) != 2 or len(others) != 1:
        return None
    inner = dict(others[0])
    kind = inner.get("type")
    if isinstance(kind, str):
        inner["type"] = [kind, "null"]
        if "enum" in inner:
            inner["enum"] = [*inner["enum"], None]
        return inner
    return {"anyOf": [others[0], _NULL]}  # a reference stays in the nullable form


def _strict(node: Any) -> Any:
    if isinstance(node, list):
        return [_strict(each) for each in node]
    if not isinstance(node, dict):
        return node
    result: Schema = {}
    for key, value in node.items():
        if key in _DROPPED and not isinstance(value, dict):
            continue
        result[key] = _strict(value)
    branches = result.get("anyOf")
    if isinstance(branches, list):
        merged = _nullable(branches)
        if merged is not None:
            result.pop("anyOf")
            result.update(merged)
    if result.get("type") == "object" and "properties" in result:
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


def strict_schema(model: type[BaseModel]) -> Schema:
    """The strict-mode JSON schema of the model."""
    return _strict(model.model_json_schema())  # type: ignore[no-any-return]


def check_strict_compatible(schema: Schema) -> list[str]:
    """What keeps the schema from strict mode, as `path: problem`. Empty when it is
    compatible. Names of fields and keywords only, never a value."""
    problems: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, list):
            for index, each in enumerate(node):
                walk(each, f"{path}[{index}]")
            return
        if not isinstance(node, dict):
            return
        for keyword in node:
            if keyword in REFUSED_KEYWORDS:
                problems.append(f"{path}: keyword {keyword} is refused")
        if "anyOf" in node:
            branches = node["anyOf"]
            if not (
                isinstance(branches, list) and len(branches) == 2 and _NULL in branches
            ):
                problems.append(f"{path}: anyOf is only for a value or null")
        properties = node.get("properties")
        if node.get("type") == "object" or properties is not None:
            if node.get("additionalProperties") is not False:
                problems.append(f"{path}: additionalProperties is not false")
            names = list(properties) if isinstance(properties, dict) else []
            if sorted(node.get("required", [])) != sorted(names):
                problems.append(f"{path}: not every property is required")
        if node.get("type") == "array" and "items" not in node:
            problems.append(f"{path}: an array has no items")
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                for name, child in value.items():
                    walk(child, f"{path}.{name}" if path else name)
            elif key in ("$defs", "definitions") and isinstance(value, dict):
                for name, child in value.items():
                    walk(child, f"{key}.{name}")
            elif key in ("items", "anyOf"):
                walk(value, f"{path}.{key}" if path else key)

    walk(schema, "")
    return problems
