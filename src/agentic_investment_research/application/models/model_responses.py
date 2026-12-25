"""The one function that turns a raw Responses answer into an outcome (spec 023, R4).

The real client and the replay client both reach it through `ModelGuard`, so a recorded
answer and a live one are read the same way. It reads the status, headers and body only.
Nothing it returns holds an answer's text in its `repr`, and a guardrail category is
kept only as a name cut to letters, digits and underscores.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from agentic_investment_research.application.transport import JsonValue, Response
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
    SafetyOutcome,
    TokenUsage,
)

_CATEGORY = re.compile(r"[A-Za-z0-9_]{1,64}")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_UNKNOWN_TOOL = "unknown"  # not a setting: the name of a tool call that cannot be read
UNKNOWN_CATEGORY = (
    "unknown"  # not a setting: the name stored for an unreadable category
)
_BLOCK_CODE = "content_filter"  # not a setting: the service's error and reason code
# Severities that a guardrail reports for content it did not block
_NOTED = frozenset({"low", "medium", "high"})
_SERVER_ERROR = 500  # not a setting: the start of the HTTP 5xx range
_RATE_LIMITED = 429  # not a setting: the HTTP status
_SIGN_IN, _PERMISSION, _BAD_REQUEST = 401, 403, 400  # not a setting: HTTP statuses
_OK_FIRST, _OK_LAST = 200, 299  # not a setting: the HTTP 2xx range
_CLIENT_ERRORS = range(400, 500)  # not a setting: the HTTP 4xx range


@dataclass(frozen=True)
class ToolRequest:
    """A tool the model asked for, returned to the caller that must answer it (spec 027).

    The arguments are the model's own text. They go to the caller and nowhere else: never
    a record, a log, a trace, an error or a `repr`.
    """

    call_id: str
    name: str  # a plain name, or `unknown`
    arguments: str = field(repr=False)


@dataclass(frozen=True)
class Classified:
    """What one raw answer means, before its cost is worked out."""

    outcome: ModelOutcome
    safety: SafetyOutcome = SafetyOutcome.PASSED
    categories: tuple[str, ...] = ()
    failure_reason: FailureReason | None = None
    usage: TokenUsage | None = None
    tool_calls: tuple[str, ...] = ()
    requests: tuple[ToolRequest, ...] = field(default=(), repr=False)
    # The answer, for `completed`, and for `incomplete` when it is partial. Never shown
    # in a `repr`, so a log or an error that prints this object holds no content
    text: str | None = field(default=None, repr=False)
    # True for HTTP 429 and 5xx, the answers a retry may help
    transient: bool = False


def sanitise_category(name: object) -> str:
    """A category name as stored: letters, digits and underscores, else `unknown`."""
    if isinstance(name, str) and _CATEGORY.fullmatch(name):
        return name
    return UNKNOWN_CATEGORY


def classify(response: Response) -> Classified:
    """Decide the outcome of one raw answer."""
    status = response.status
    if _OK_FIRST <= status <= _OK_LAST:
        return _answer(response.body)
    if status in _CLIENT_ERRORS or status >= _SERVER_ERROR:
        return _http_error(status, response.body)
    return _failed(FailureReason.UNREADABLE_ANSWER)


def _failed(reason: FailureReason, *, transient: bool = False) -> Classified:
    return Classified(ModelOutcome.FAILED, failure_reason=reason, transient=transient)


def _http_error(status: int, body: str) -> Classified:
    if status == _BAD_REQUEST:
        error = _error(_parse(body))
        if _is_block(error):
            return Classified(
                ModelOutcome.BLOCKED_INPUT,
                SafetyOutcome.BLOCKED_INPUT,
                categories=_blocked_categories(error),
            )
        return _failed(FailureReason.BAD_REQUEST)
    if status == _SIGN_IN:
        return _failed(FailureReason.SIGN_IN)
    if status == _PERMISSION:
        return _failed(FailureReason.PERMISSION)
    if status == _RATE_LIMITED:
        return _failed(FailureReason.RATE_LIMIT, transient=True)
    if status >= _SERVER_ERROR:
        return _failed(FailureReason.SERVICE_ERROR, transient=True)
    return _failed(FailureReason.BAD_REQUEST)


def _answer(body: str) -> Classified:
    data = _parse(body)
    if not isinstance(data, dict):
        return _failed(FailureReason.UNREADABLE_ANSWER)
    status = data.get("status")
    usage = _usage(data.get("usage"))
    tools = _tool_calls(data.get("output"))
    asked = _requests(data.get("output"))
    results = _filter_results(data)
    blocked = _filtered_names(results)
    noted = bool(results) and any(_is_noted(entry) for entry in results.values())
    if status == "failed" or status == "cancelled":
        return Classified(
            ModelOutcome.FAILED,
            failure_reason=FailureReason.SERVICE_ERROR,
            usage=usage,
        )
    if status == "incomplete":
        reason = _object(data.get("incomplete_details")).get("reason")
        if reason == _BLOCK_CODE:
            return Classified(
                ModelOutcome.FILTERED_OUTPUT,
                SafetyOutcome.FILTERED_OUTPUT,
                categories=blocked,
                usage=usage,
                tool_calls=tools,
            )
        return Classified(
            ModelOutcome.INCOMPLETE,
            _safety(noted),
            usage=usage,
            tool_calls=tools,
            requests=asked,
            text=_text(data.get("output")),
        )
    if status != "completed":
        return _failed(FailureReason.UNREADABLE_ANSWER)
    if _has_refusal(data.get("output")):
        return Classified(
            ModelOutcome.REFUSED, _safety(noted), usage=usage, tool_calls=tools
        )
    return Classified(
        ModelOutcome.COMPLETED,
        _safety(noted),
        usage=usage,
        tool_calls=tools,
        requests=asked,
        text=_text(data.get("output")),
    )


def _safety(noted: bool) -> SafetyOutcome:
    return SafetyOutcome.ANNOTATED if noted else SafetyOutcome.PASSED


def _parse(body: str) -> JsonValue:
    try:
        value: JsonValue = json.loads(body)
    except ValueError:
        return None
    return value


def _object(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def _list(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def _error(data: JsonValue) -> dict[str, JsonValue]:
    return _object(_object(data).get("error"))


def _is_block(error: Mapping[str, JsonValue]) -> bool:
    return error.get("code") == _BLOCK_CODE


def _blocked_categories(error: Mapping[str, JsonValue]) -> tuple[str, ...]:
    results = _object(error.get("content_filter_result"))
    inner = _object(error.get("innererror"))
    results = {**results, **_object(inner.get("content_filter_result"))}
    return _filtered_names(results)


def _filter_results(data: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The guardrail's result per category, from the answer's `content_filters`."""
    found: dict[str, JsonValue] = {}
    for item in _list(data.get("content_filters")):
        found.update(_object(_object(item).get("content_filter_results")))
    return found


def _filtered_names(results: Mapping[str, JsonValue]) -> tuple[str, ...]:
    names = [
        sanitise_category(name)
        for name, entry in results.items()
        if _object(entry).get("filtered") is True
    ]
    return tuple(dict.fromkeys(names))


def _is_noted(entry: JsonValue) -> bool:
    item = _object(entry)
    if item.get("filtered") is True:
        return False
    return item.get("detected") is True or item.get("severity") in _NOTED


def _has_refusal(output: JsonValue) -> bool:
    return any(
        _object(part).get("type") == "refusal"
        for item in _list(output)
        for part in _list(_object(item).get("content"))
    )


def _text(output: JsonValue) -> str | None:
    parts = [
        text
        for item in _list(output)
        if _object(item).get("type") == "message"
        for part in _list(_object(item).get("content"))
        if _object(part).get("type") == "output_text"
        and isinstance(text := _object(part).get("text"), str)
    ]
    return "".join(parts) if parts else None


def _tool_calls(output: JsonValue) -> tuple[str, ...]:
    """The names of the tools the model asked for, in order, and never an argument."""
    return tuple(
        name if isinstance(name, str) and _TOOL_NAME.fullmatch(name) else "unknown"
        for item in _list(output)
        if _object(item).get("type") == "function_call"
        and (name := _object(item).get("name")) is not None
    )


def _requests(output: JsonValue) -> tuple[ToolRequest, ...]:
    """The tools the model asked for, with their arguments, for the caller to answer.

    A name or a call id that is not plain makes the request `unknown` with an id made
    here, so the caller can still answer it with an error (spec 027, R1).
    """
    found: list[ToolRequest] = []
    for item in _list(output):
        entry = _object(item)
        if entry.get("type") != "function_call":
            continue
        name, call_id = entry.get("name"), entry.get("call_id")
        arguments = entry.get("arguments")
        text = arguments if isinstance(arguments, str) else ""
        if (
            isinstance(name, str)
            and _TOOL_NAME.fullmatch(name)
            and isinstance(call_id, str)
            and _TOOL_NAME.fullmatch(call_id)
        ):
            found.append(ToolRequest(call_id, name, text))
        else:
            found.append(
                ToolRequest(f"call_unknown_{len(found) + 1}", _UNKNOWN_TOOL, text)
            )
    return tuple(found)


def _count(value: JsonValue) -> int | None:
    if type(value) is int and value >= 0:
        return value
    return None


def _usage(value: JsonValue) -> TokenUsage | None:
    data = _object(value)
    tokens_in = _count(data.get("input_tokens"))
    tokens_out = _count(data.get("output_tokens"))
    if tokens_in is None or tokens_out is None:
        return None
    # Unknown stays None: a missing detail is never counted as zero
    reasoning = _count(
        _object(data.get("output_tokens_details")).get("reasoning_tokens")
    )
    return TokenUsage(tokens_in, tokens_out, reasoning)
