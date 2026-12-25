"""Calls of every outcome whose prompt, answer, refusal, tool argument, token and key
hold seeded markers (spec 023, T017). The markers use only letters outside 0-9a-f, as
`tests/support/secrets.py` does, so no hash or number can hold one by chance.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from agentic_investment_research.application.models.model_calls import (
    ChatMessage,
    ModelCallRequest,
    OutputSchema,
)
from agentic_investment_research.application.transport import (
    Response,
    TransportFailed,
    TransportTimeout,
)

PROMPT = "PromptMarkerZqXwVkNsLpTy"
INSTRUCTIONS = "InstructionsMarkerRyWmQnJkZsXv"
TOOL_DESCRIPTION = "ToolDescriptionMarkerHqWzPlNvSkXy"
ANSWER = "AnswerMarkerTsNwZkPqLrYx"
REFUSAL = "RefusalMarkerQwXnZlPvKsTy"
TOOL_ARGUMENT = "ToolArgumentMarkerLpWsXnQzVkRy"
SERVICE_MESSAGE = "ServiceMessageMarkerZnXwPlQsKtVy"
TOKEN = "TokenMarkerWqXsZnLpVkRtYh"
KEY = "KeyMarkerPzNwQsXlKtVyRh"
MARKERS = (
    PROMPT,
    INSTRUCTIONS,
    TOOL_DESCRIPTION,
    ANSWER,
    REFUSAL,
    TOOL_ARGUMENT,
    SERVICE_MESSAGE,
    TOKEN,
    KEY,
)
# Names that may be stored are fixed by settings and code, never by these markers
SCHEMA = OutputSchema(
    "assessment",
    {
        "type": "object",
        "properties": {"view": {"type": "string", "description": INSTRUCTIONS}},
        "required": ["view"],
        "additionalProperties": False,
    },
)
TOOL = {
    "name": "get_news",
    "description": TOOL_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
}


def request() -> ModelCallRequest:
    return ModelCallRequest(
        "critic",
        [ChatMessage("user", f"Made-up question. {PROMPT}")],
        instructions=f"Made-up instructions. {INSTRUCTIONS}",
        tools=[TOOL],
        schema=SCHEMA,
    )


def _message(*parts: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": list(parts),
    }


def _text(text: str) -> dict[str, Any]:
    return {"type": "output_text", "text": text, "annotations": []}


USAGE = {"input_tokens": 120, "output_tokens": 30}


def _ok(body: dict[str, Any], status: int = 200) -> Response:
    return Response(status, {"content-type": "application/json"}, json.dumps(body))


def _response(output: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "status": "completed",
        "output": output,
        "usage": USAGE,
        **extra,
    }


@dataclass(frozen=True)
class Case:
    name: str
    script: list[Response | BaseException]


CASES = [
    Case("completed", [_ok(_response([_message(_text(f"{ANSWER}"))]))]),
    Case(
        "refused",
        [
            _ok(
                _response(
                    [_message(_text(ANSWER), {"type": "refusal", "refusal": REFUSAL})]
                )
            )
        ],
    ),
    Case(
        "blocked_input",
        [
            _ok(
                {
                    "error": {
                        "code": "content_filter",
                        "message": f"{SERVICE_MESSAGE} {PROMPT}",
                        "innererror": {
                            "content_filter_result": {
                                f"{PROMPT}!": {"filtered": True},
                                "jailbreak": {"filtered": True},
                            }
                        },
                    }
                },
                400,
            )
        ],
    ),
    Case(
        "filtered_output",
        [
            _ok(
                {
                    "status": "incomplete",
                    "incomplete_details": {"reason": "content_filter"},
                    "output": [_message(_text(ANSWER))],
                    "usage": USAGE,
                    "content_filters": [
                        {"content_filter_results": {"hate": {"filtered": True}}}
                    ],
                }
            )
        ],
    ),
    Case(
        "incomplete",
        [
            _ok(
                {
                    "status": "incomplete",
                    "incomplete_details": {"reason": "max_output_tokens"},
                    "output": [_message(_text(ANSWER))],
                    "usage": USAGE,
                }
            )
        ],
    ),
    Case(
        "tool_call",
        [
            _ok(
                _response(
                    [
                        {
                            "type": "function_call",
                            "id": "fc_1",
                            "call_id": "c1",
                            "name": "get_news",
                            "arguments": json.dumps({"query": TOOL_ARGUMENT}),
                        }
                    ]
                )
            )
        ],
    ),
    Case(
        "rate_limited",
        [_ok({"error": {"message": SERVICE_MESSAGE}}, 429)],
    ),
    Case("server_error", [_ok({"error": {"message": SERVICE_MESSAGE}}, 503)]),
    Case(
        "bad_request", [_ok({"error": {"message": f"{SERVICE_MESSAGE} {PROMPT}"}}, 400)]
    ),
    Case("unauthorized", [_ok({"error": {"message": SERVICE_MESSAGE}}, 401)]),
    Case("forbidden", [_ok({"error": {"message": SERVICE_MESSAGE}}, 403)]),
    Case("unreadable", [Response(200, {}, f"<html>{SERVICE_MESSAGE} {ANSWER}</html>")]),
    Case("timeout", [TransportTimeout(f"timed out {SERVICE_MESSAGE}")]),
    Case("unreachable", [TransportFailed(f"lost {SERVICE_MESSAGE} {TOKEN}")]),
]


def http_response(case: Case) -> httpx.Response:
    """The first scripted answer of a case, for a mock of the real transport."""
    item = case.script[0]
    if isinstance(item, BaseException):
        raise item
    return httpx.Response(item.status, headers=dict(item.headers), content=item.body)
