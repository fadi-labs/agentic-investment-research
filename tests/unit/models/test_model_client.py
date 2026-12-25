"""The framework client on the replay client and a scripted transport (spec 023, T011
and T012).

US1-AS1, US1-AS2, US1-AS6, SC-002, and for T012 US2-AS1 to US2-AS6, SC-007. No request
leaves the process: the framework's SDK sends through the guard, and the guard sends
through a replay or a scripted transport.
"""

import asyncio
import copy
import json
from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from agentic_investment_research.application.models.model_calls import (
    CallResult,
    ChatMessage,
    ModelCallRequest,
    NoOpenRun,
    OutputSchema,
)
from agentic_investment_research.application.transport import (
    ModelRequest,
    ModelTransport,
    Response,
    TransportTimeout,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
    SafetyOutcome,
)
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.models.transport import (
    HttpModelTransport,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.support.model_fakes import (
    AGENT,
    DEPLOYMENT,
    MAX_OUTPUT_TOKENS,
    Rig,
    Scripted,
    answer,
    call_body,
    make_rig,
    scenario_body,
    scenario_folder,
    scenario_text,
    settings_from,
    usd_dkk,
)

Values = dict[str, dict[str, Any]]
ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
TOOL = {
    "name": "get_news",
    "description": "Find made-up news.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
}
SCHEMA = OutputSchema(
    "assessment",
    {
        "type": "object",
        "properties": {"view": {"type": "string"}},
        "required": ["view"],
        "additionalProperties": False,
    },
)
ALWAYS = ("include", "input", "max_output_tokens", "model", "store", "stream")


def names(*extra: str) -> tuple[str, ...]:
    """The expected top-level field names of a body, sorted."""
    return tuple(sorted((*ALWAYS, *extra)))


def configured(documented: Values, **changes: Any) -> Values:
    documented["models"]["endpoint"] = ENDPOINT
    documented["models"]["agents"][AGENT].update(changes)
    return documented


def client_over(
    documented: Values, transport: ModelTransport, **rig_options: Any
) -> tuple[FrameworkModelClient, Rig]:
    settings = settings_from(documented)
    rig = make_rig(settings, transport, **rig_options)
    return FrameworkModelClient(settings, rig.guard, ENDPOINT), rig


def request(text: str = "Made-up prompt.", **fields: Any) -> ModelCallRequest:
    return ModelCallRequest(AGENT, [ChatMessage("user", text)], **fields)


def call(client: FrameworkModelClient, rig: Rig, asked: ModelCallRequest) -> CallResult:
    return asyncio.run(client.call(rig.context(), asked))


def sent_by(transport: Scripted) -> list[Mapping[str, Any]]:
    return [each.json for each in transport.received]


# -- The request shape check (contracts/recording-match.md) ------------------------


def test_a_plain_text_call_has_exactly_these_fields(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented, reasoning_effort=None), transport)

    call(client, rig, request())

    (body,) = sent_by(transport)
    assert tuple(sorted(body)) == names()
    assert body["model"] == DEPLOYMENT
    assert body["input"] == call_body("Made-up prompt.")["input"]
    assert body["max_output_tokens"] == MAX_OUTPUT_TOKENS
    assert body["store"] is False


def test_declaration_only_tools_are_sent_strict(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented, reasoning_effort=None), transport)

    call(client, rig, request(tools=[TOOL]))

    (body,) = sent_by(transport)
    assert tuple(sorted(body)) == names("tools")
    assert body["tools"] == [{"type": "function", **TOOL, "strict": True}]


def test_a_strict_schema_is_sent_as_the_output_format(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented, reasoning_effort=None), transport)

    call(client, rig, request(schema=SCHEMA))

    (body,) = sent_by(transport)
    assert tuple(sorted(body)) == names("text")
    assert body["text"] == {
        "format": {
            "type": "json_schema",
            "name": "assessment",
            "schema": dict(SCHEMA.schema),
            "strict": True,
        }
    }


def test_the_reasoning_effort_and_limit_come_from_the_agent(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(
        configured(documented, reasoning_effort="high", max_output_tokens=1234),
        transport,
    )

    call(client, rig, request())

    (body,) = sent_by(transport)
    assert tuple(sorted(body)) == names("reasoning")
    assert body["reasoning"] == {"effort": "high"}
    assert body["max_output_tokens"] == 1234


def test_tools_instructions_and_schema_together(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    call(
        client,
        rig,
        request(tools=[TOOL], schema=SCHEMA, instructions="Made-up instructions."),
    )

    (body,) = sent_by(transport)
    assert tuple(sorted(body)) == names("instructions", "reasoning", "text", "tools")
    assert body["instructions"] == "Made-up instructions."
    assert body["tools"][0]["strict"] is True
    assert body["text"]["format"]["strict"] is True


# -- Stateless and nothing else leaves (US1-AS1, US1-AS2, SC-002) ------------------


def test_every_request_is_stateless(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    for asked in (request(), request(tools=[TOOL]), request(schema=SCHEMA)):
        call(client, rig, asked)

    bodies = sent_by(transport)
    assert len(bodies) == 3
    for body in bodies:
        assert body["store"] is False
        assert "previous_response_id" not in body
        assert "conversation" not in body
        assert body.get("stream") in (None, False)
        assert "continuation_token" not in body


def test_two_calls_carry_their_own_full_input(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    call(client, rig, request("First made-up prompt."))
    call(client, rig, request("Second made-up prompt."))

    first, second = sent_by(transport)
    assert first["input"] == call_body("First made-up prompt.")["input"]
    assert second["input"] == call_body("Second made-up prompt.")["input"]
    assert "First made-up" not in json.dumps(second)


def test_the_guard_gets_only_the_body_and_never_the_sdk_key(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    call(client, rig, request())

    (sent,) = transport.received
    assert isinstance(sent, ModelRequest)
    assert set(vars(sent)) == {"deployment", "json", "timeout_seconds"}
    assert "placeholder" not in repr(sent).lower()
    assert "authorization" not in json.dumps(sent.json).lower()


def test_the_sdk_does_not_retry_by_itself(documented: Values) -> None:
    transport = Scripted([answer(429, "{}")])
    settings = configured(documented)
    settings["models"]["max_retries"] = 0
    client, rig = client_over(settings, transport)

    result = call(client, rig, request())

    assert len(transport.received) == 1
    assert result.failure_reason is FailureReason.RATE_LIMIT


def test_a_call_makes_one_request_when_the_model_asks_for_a_tool(
    documented: Values,
) -> None:
    asked = answer(
        body=json.dumps(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "c1",
                        "name": "get_news",
                        "arguments": '{"query": "MADE-UP ARGUMENT"}',
                    }
                ],
            }
        )
    )
    transport = Scripted([asked])
    client, rig = client_over(configured(documented), transport)

    result = call(client, rig, request(tools=[TOOL]))

    assert len(transport.received) == 1
    assert result.tool_calls == ("get_news",)
    assert "MADE-UP ARGUMENT" not in repr(result)


# -- The result is the guard's, also when the SDK raises (US1-AS6) ----------------


def test_the_guards_result_is_returned_when_the_sdk_would_raise(
    documented: Values,
) -> None:
    transport = Scripted([answer(429, '{"error": {"code": "429"}}')])
    client, rig = client_over(configured(documented), transport)

    result = call(client, rig, request())

    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.RATE_LIMIT
    assert len(rig.store.records) == 1


def test_a_transport_timeout_is_a_result_not_an_exception(documented: Values) -> None:
    client, rig = client_over(
        configured(documented), Scripted([TransportTimeout("slow")])
    )

    result = call(client, rig, request())

    assert result.failure_reason is FailureReason.TIMEOUT


def test_nothing_sent_still_returns_the_guards_result(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport, rates=usd_dkk())
    rig.rates.stored.clear()  # no rate: the guard refuses before any request

    result = call(client, rig, request())

    assert result.failure_reason is FailureReason.NO_RATE
    assert transport.received == []
    assert result.attempts == 0


def test_no_open_run_is_raised_and_nothing_is_sent(documented: Values) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport, open_run=False)

    with pytest.raises(NoOpenRun):
        call(client, rig, request())

    assert transport.received == []


def test_a_request_for_another_agent_than_the_context_is_refused(
    documented: Values,
) -> None:
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    with pytest.raises(ValueError, match="different agents"):
        asyncio.run(
            client.call(
                rig.context("research"),
                ModelCallRequest(AGENT, [ChatMessage("user", "x")]),
            )
        )

    assert transport.received == []


def test_the_client_repr_holds_no_endpoint_or_key(documented: Values) -> None:
    client, _ = client_over(configured(documented), Scripted([answer()]))

    assert repr(client) == "FrameworkModelClient()"


# -- One result for each outcome, real path and replay path (T012) -----------------

OUTCOMES = {
    "completed": (ModelOutcome.COMPLETED, None),
    "annotated": (ModelOutcome.COMPLETED, None),
    "blocked-input": (ModelOutcome.BLOCKED_INPUT, None),
    "blocked-unknown-category": (ModelOutcome.BLOCKED_INPUT, None),
    "filtered-output": (ModelOutcome.FILTERED_OUTPUT, None),
    "refused": (ModelOutcome.REFUSED, None),
    "refused-with-text": (ModelOutcome.REFUSED, None),
    "incomplete": (ModelOutcome.INCOMPLETE, None),
    "tool-call": (ModelOutcome.COMPLETED, None),
    "no-usage": (ModelOutcome.COMPLETED, None),
    "bad-request": (ModelOutcome.FAILED, FailureReason.BAD_REQUEST),
    "unauthorized": (ModelOutcome.FAILED, FailureReason.SIGN_IN),
    "forbidden": (ModelOutcome.FAILED, FailureReason.PERMISSION),
    "unreadable": (ModelOutcome.FAILED, FailureReason.UNREADABLE_ANSWER),
    "unknown-status": (ModelOutcome.FAILED, FailureReason.UNREADABLE_ANSWER),
}


def recorded_answer(name: str) -> Response:
    replay = ReplayModelTransport(scenario_folder(name))
    return replay.send(ModelRequest(DEPLOYMENT, scenario_body(name)))


def over_http(name: str, documented: Values) -> tuple[CallResult, Rig, list[Any]]:
    """The real transport, on a mock that serves the recorded answer."""
    served = recorded_answer(name)
    seen: list[httpx.Request] = []

    def serve(sent: httpx.Request) -> httpx.Response:
        seen.append(sent)
        return httpx.Response(
            served.status, headers=dict(served.headers), content=served.body.encode()
        )

    class Token:
        def bearer(self) -> str:
            return "made-up-token"

    http = HttpModelTransport(ENDPOINT, Token(), httpx.MockTransport(serve))
    client, rig = client_over(configured(documented), http, with_tokens=False)
    return call(client, rig, request(scenario_text(name))), rig, seen


def over_replay(name: str, documented: Values) -> tuple[CallResult, Rig, Any]:
    replay = ReplayModelTransport(scenario_folder(name))
    client, rig = client_over(configured(documented), replay, with_tokens=False)
    return call(client, rig, request(scenario_text(name))), rig, replay


@pytest.mark.parametrize("name", sorted(OUTCOMES))
def test_each_recorded_answer_gives_one_outcome_on_both_paths(
    documented: Values, name: str
) -> None:
    outcome, reason = OUTCOMES[name]

    on_replay, replay_rig, replay = over_replay(name, copy.deepcopy(documented))
    on_http, http_rig, seen = over_http(name, copy.deepcopy(documented))

    assert on_replay.outcome is outcome
    assert on_replay.failure_reason is reason
    # One decision for both clients: the results and the stored rows are equal
    assert on_http == on_replay
    assert [r for r in http_rig.store.records] == [r for r in replay_rig.store.records]
    # One request each: nothing here is transient, so nothing is repeated
    assert len(replay.received) == 1
    assert len(seen) == 1
    assert on_replay.attempts == 1


def test_a_block_has_its_categories_and_no_text(documented: Values) -> None:
    result, rig, _ = over_replay("blocked-input", documented)

    assert result.safety_outcome is SafetyOutcome.BLOCKED_INPUT
    assert result.categories == ("jailbreak",)
    assert result.text is None
    (record,) = rig.store.records
    assert record.safety_categories == ("jailbreak",)
    assert record.safety_outcome is SafetyOutcome.BLOCKED_INPUT


def test_an_unknown_category_is_stored_as_unknown(documented: Values) -> None:
    result, rig, _ = over_replay("blocked-unknown-category", documented)

    assert result.categories == ("unknown", "indirect_attack")
    assert rig.store.records[0].safety_categories == ("unknown", "indirect_attack")


def test_a_filtered_output_returns_no_partial_text(documented: Values) -> None:
    result, rig, _ = over_replay("filtered-output", documented)

    assert result.safety_outcome is SafetyOutcome.FILTERED_OUTPUT
    assert result.categories == ("hate",)
    assert result.text is None
    assert "PARTIAL" not in repr(rig.store.records)


def test_a_refusal_text_is_neither_returned_nor_stored(documented: Values) -> None:
    result, rig, _ = over_replay("refused", documented)

    assert result.text is None
    assert "refusal text" not in repr(rig.store.records).lower()
    assert "Made-up refusal" not in repr(rig.store.records)


def test_an_incomplete_answer_returns_its_partial_text_flagged(
    documented: Values,
) -> None:
    result, _, _ = over_replay("incomplete", documented)

    assert result.outcome is ModelOutcome.INCOMPLETE
    assert result.text == "Made-up partial answer"


def test_an_annotated_answer_is_completed(documented: Values) -> None:
    result, rig, _ = over_replay("annotated", documented)

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.safety_outcome is SafetyOutcome.ANNOTATED
    assert rig.store.records[0].safety_outcome is SafetyOutcome.ANNOTATED


def test_a_failure_carries_a_reason_and_no_body(documented: Values) -> None:
    result, rig, _ = over_replay("bad-request", documented)

    assert result.failure_reason is FailureReason.BAD_REQUEST
    assert result.text is None
    assert "Made-up: the schema" not in repr(rig.store.records)


def test_the_request_built_by_the_client_is_the_recorded_one(
    documented: Values,
) -> None:
    # The recordings were written for call_body(); the framework builds the same body
    transport = Scripted([answer()])
    client, rig = client_over(configured(documented), transport)

    call(client, rig, request(scenario_text("completed")))

    assert sent_by(transport) == [scenario_body("completed")]
