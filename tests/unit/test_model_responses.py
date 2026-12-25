"""The tool requests that `classify` returns (spec 027, T005, contracts/client-extension.md).

The arguments go to the caller that must run the tool and nowhere else: not in a `repr`.
"""

import json
from typing import Any

import pytest

from agentic_investment_research.application.models.model_responses import (
    Classified,
    ToolRequest,
    classify,
)
from agentic_investment_research.application.transport import Response
from agentic_investment_research.domain.model_calls import ModelOutcome

MARKER = "MADE-UP ARGUMENT 91c2"


def answer(*output: dict[str, Any], status: str = "completed") -> Response:
    body = {"id": "resp_x", "status": status, "output": list(output)}
    return Response(200, {}, json.dumps(body))


def call(
    name: object = "get_news",
    call_id: object = "call_1",
    arguments: object = f'{{"query":"{MARKER}"}}',
) -> dict[str, Any]:
    return {
        "type": "function_call",
        "id": "fc_1",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
        "status": "completed",
    }


def test_a_function_call_gives_its_request() -> None:
    result = classify(answer(call()))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.requests == (
        ToolRequest("call_1", "get_news", f'{{"query":"{MARKER}"}}'),
    )
    assert result.tool_calls == ("get_news",)


def test_requests_come_in_the_order_asked() -> None:
    result = classify(
        answer(call("get_news", "call_1"), call("get_technicals", "call_2", "{}"))
    )

    assert [(r.call_id, r.name) for r in result.requests] == [
        ("call_1", "get_news"),
        ("call_2", "get_technicals"),
    ]


@pytest.mark.parametrize(
    "item",
    [
        call(name="get news; drop"),
        call(name=None),
        call(name=7),
        call(call_id=None),
        call(call_id=""),
        call(call_id="bad id!"),
        call(call_id="x" * 65),
    ],
)
def test_an_odd_name_or_call_id_is_unknown_with_a_generated_id(
    item: dict[str, Any],
) -> None:
    (request,) = classify(answer(item)).requests

    assert request.name == "unknown"
    assert request.call_id == "call_unknown_1"


def test_a_generated_id_is_different_for_each_request() -> None:
    result = classify(answer(call(call_id=None), call(call_id=None)))

    assert [r.call_id for r in result.requests] == ["call_unknown_1", "call_unknown_2"]


def test_arguments_that_are_not_text_are_empty_text() -> None:
    (request,) = classify(answer(call(arguments={"a": 1}))).requests

    assert request.arguments == ""


def test_an_answer_with_no_function_call_has_no_request() -> None:
    text = {
        "type": "message",
        "content": [{"type": "output_text", "text": "Made-up answer."}],
    }

    assert classify(answer(text)).requests == ()


def test_the_arguments_are_not_in_any_repr() -> None:
    result = classify(answer(call()))
    (request,) = result.requests

    assert MARKER not in repr(request)
    assert MARKER not in repr(result)
    assert MARKER not in str(Classified(ModelOutcome.COMPLETED, requests=(request,)))
