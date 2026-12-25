"""The input items of a tool loop in the framework client (spec 027, T006, R1 and R12).

The two items are the model's own request and the answer to it, with one call id. The
call stays stateless: `store` false, no continuation, the whole input on every call.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.models.model_calls import (
    CallResult,
    ChatMessage,
    ModelCallRequest,
    ToolCallItem,
    ToolResultItem,
)
from agentic_investment_research.application.transport import ModelRequest
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.models.request_shape import (
    UnknownInputItem,
    shaped_input,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.support.model_fakes import (
    AGENT,
    DEPLOYMENT,
    Scripted,
    answer,
    call_body,
    make_rig,
    settings_from,
)

Values = dict[str, dict[str, Any]]
ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
ARGUMENTS = '{"isin":"DK0000000019","days":null}'
OUTPUT = '{"tool":"get_news","data":{}}'


def loop_request() -> ModelCallRequest:
    return ModelCallRequest(
        AGENT,
        [
            ChatMessage("user", "Made-up prompt."),
            ToolCallItem("call_1", "get_news", ARGUMENTS),
            ToolResultItem("call_1", OUTPUT),
        ],
    )


def run(documented: Values, transport: Any) -> tuple[CallResult, Any]:
    documented["models"]["endpoint"] = ENDPOINT
    settings = settings_from(documented)
    rig = make_rig(settings, transport)
    client = FrameworkModelClient(settings, rig.guard, ENDPOINT)
    return asyncio.run(client.call(rig.context(), loop_request())), rig


def test_a_captured_request_holds_the_call_and_its_output_with_one_call_id(
    documented: Values,
) -> None:
    transport = Scripted([answer()])

    run(documented, transport)

    (body,) = (each.json for each in transport.received)
    message, call, output = body["input"]
    assert message["type"] == "message"
    assert call == {
        "type": "function_call",
        "call_id": "call_1",
        "name": "get_news",
        "arguments": ARGUMENTS,
    }
    assert output == {
        "type": "function_call_output",
        "call_id": "call_1",
        "output": OUTPUT,
    }


def test_the_call_stays_stateless(documented: Values) -> None:
    transport = Scripted([answer()])

    run(documented, transport)

    (body,) = (each.json for each in transport.received)
    assert body["store"] is False
    assert "previous_response_id" not in body
    assert "conversation" not in body


def test_the_generated_item_id_of_the_call_is_not_sent(documented: Values) -> None:
    transport = Scripted([answer()])

    run(documented, transport)

    (body,) = (each.json for each in transport.received)
    assert "id" not in body["input"][1]


def recorded_loop(folder: Path, first: dict[str, Any], second: dict[str, Any]) -> None:
    folder.mkdir(parents=True)
    for name, body, response in (
        ("first", first, {"status": "completed", "output": []}),
        (
            "second",
            second,
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Made-up."}],
                    }
                ],
            },
        ),
    ):
        document = {
            "format": 1,
            "synthetic": True,
            "kind": "model",
            "request": {"deployment": DEPLOYMENT, "json": body},
            "responses": [{"status": 200, "json": response}],
        }
        (folder / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")


def test_the_replay_client_matches_a_recorded_loop_on_the_whole_body(
    documented: Values, tmp_path: Path
) -> None:
    plain = call_body("Made-up prompt.")
    again = {
        **plain,
        "input": [
            *plain["input"],  # type: ignore[misc]
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "get_news",
                "arguments": ARGUMENTS,
            },
            {"type": "function_call_output", "call_id": "call_1", "output": OUTPUT},
        ],
    }
    recorded_loop(tmp_path / "loop", plain, again)
    replay = ReplayModelTransport(tmp_path / "loop")

    result, _ = run(documented, replay)

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.text == "Made-up."


def test_a_changed_output_does_not_match_the_recorded_loop(
    documented: Values, tmp_path: Path
) -> None:
    plain = call_body("Made-up prompt.")
    other = {
        **plain,
        "input": [
            *plain["input"],  # type: ignore[misc]
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "get_news",
                "arguments": ARGUMENTS,
            },
            {"type": "function_call_output", "call_id": "call_1", "output": "{}"},
        ],
    }
    recorded_loop(tmp_path / "loop", plain, other)
    replay = ReplayModelTransport(tmp_path / "loop")

    with pytest.raises(Exception, match="no recording"):
        run(documented, replay)


def test_an_item_of_another_type_fails_with_its_name_only() -> None:
    body = {"input": [{"type": "reasoning", "summary": ["SECRET 77d1"]}]}

    with pytest.raises(UnknownInputItem) as failure:
        shaped_input(body)

    assert str(failure.value) == "input item of an unknown type: reasoning"
    assert "SECRET" not in str(failure.value)


def test_an_odd_type_name_is_shown_as_a_question_mark() -> None:
    with pytest.raises(UnknownInputItem) as failure:
        shaped_input({"input": [{"type": "SECRET 77d1 <x>"}]})

    assert str(failure.value) == "input item of an unknown type: ?"
    with pytest.raises(UnknownInputItem):
        shaped_input({"input": ["a bare string"]})


def test_the_three_known_types_pass_unchanged_but_for_the_call_id_field() -> None:
    body = {
        "input": [
            {"type": "message", "role": "user", "content": []},
            {"type": "function_call", "id": "fc_1", "call_id": "c", "name": "n"},
            {"type": "function_call_output", "call_id": "c", "output": "{}"},
        ],
        "store": False,
    }

    shaped = shaped_input(body)

    assert shaped["input"][1] == {"type": "function_call", "call_id": "c", "name": "n"}
    assert shaped["input"][0] == body["input"][0]
    assert shaped["store"] is False
    assert body["input"][1]["id"] == "fc_1"  # the caller's body is not changed


def test_the_request_object_is_the_body_the_guard_received(documented: Values) -> None:
    transport = Scripted([answer()])

    run(documented, transport)

    assert isinstance(transport.received[0], ModelRequest)
