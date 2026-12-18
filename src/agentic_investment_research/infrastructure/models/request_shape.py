"""Which fields of a Responses body the replay match ignores (spec 023, R5).

A recording keeps the whole body. The match is on the body without the fields below,
removed on both sides, so a framework update that only adds one of them changes no
recording. Everything else must be equal: a new field that is not listed fails the
replay with its name (never its value).
"""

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
