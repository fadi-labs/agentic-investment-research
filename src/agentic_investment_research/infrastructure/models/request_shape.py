"""Which fields of a Responses body the replay match ignores (spec 023, R5).

A recording keeps the whole body. The match is on the body without the fields below,
removed on both sides, so a framework update that only adds one of them changes no
recording. Everything else must be equal: a new field that is not listed fails the
replay with its name (never its value).
"""

import re
from collections.abc import Collection, Mapping

from agentic_investment_research.application.transport import JsonValue

# Fields that Agent Framework adds for its own use, which the app does not control and
# which carry no meaning for the answer. Each name has a comment that says why.
#
# Empty for `agent-framework-openai` 1.19.1: its body holds `model`, `stream`,
# `include`, `input`, `max_output_tokens` and `store`, and, when the app asks for them,
# `instructions`, `reasoning`, `text` and `tools`. `stream` and `include` change what
# the service returns, so they stay in the match (research, "Spike results").
FRAMEWORK_OWNED_FIELDS: tuple[str, ...] = ()

# Fields that decide the answer or the privacy position. None may be listed, because
# ignoring one would let a recording match a request that Foundry answers differently
PROTECTED_FIELDS: frozenset[str] = frozenset(
    {
        "model",
        "input",
        "instructions",
        "tools",
        "text",
        "store",
        "reasoning",
        "max_output_tokens",
        "previous_response_id",
        "conversation",
        "stream",
        "include",
    }
)

assert not PROTECTED_FIELDS & set(FRAMEWORK_OWNED_FIELDS), (  # not a setting
    "a field that decides the answer cannot be framework-owned"
)


def without_framework_fields(
    body: Mapping[str, JsonValue], owned: Collection[str] | None = None
) -> dict[str, JsonValue]:
    """The body without the framework-owned top-level fields."""
    ignored = FRAMEWORK_OWNED_FIELDS if owned is None else owned
    return {name: value for name, value in body.items() if name not in ignored}


# The input items of a stateless tool loop (spec 027, R1): a message, a tool request of
# the model and the answer to it. Nothing else is sent
INPUT_ITEM_TYPES: frozenset[str] = frozenset(
    {"message", "function_call", "function_call_output"}
)
_ITEM_TYPE = re.compile(r"[A-Za-z0-9_]{1,64}")


class UnknownInputItem(ValueError):
    """An input item of a type that a stateless call does not send. The message is the
    name of the type and nothing else; a name that is not plain is shown as `?`."""

    def __init__(self, name: object) -> None:
        shown = name if isinstance(name, str) and _ITEM_TYPE.fullmatch(name) else "?"
        super().__init__(f"input item of an unknown type: {shown}")


def shaped_input(body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The body as it is sent: the item types are checked, and a `function_call` has no
    `id`. The framework makes that `id` itself (`fc_<call_id>`); the service did not issue
    it and a call is not stored, so it is left out (research R12)."""
    shaped: dict[str, JsonValue] = dict(body)
    items = body.get("input")
    if not isinstance(items, list):
        return shaped
    kept: list[JsonValue] = []
    for item in items:
        kind = item.get("type") if isinstance(item, dict) else None
        if kind not in INPUT_ITEM_TYPES:
            raise UnknownInputItem(kind)
        if kind == "function_call":
            assert isinstance(item, dict)
            item = {name: value for name, value in item.items() if name != "id"}
        kept.append(item)
    shaped["input"] = kept
    return shaped
