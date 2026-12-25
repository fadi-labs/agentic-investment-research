"""The model client on Microsoft Agent Framework's Responses client (spec 023, R1, R4).

The framework builds the request. Below it, an adapter transport hands every body to
the `ModelGuard` and gives the SDK the guard's answer, so each HTTP attempt passes one
guard. The SDK's own retries are off, its key is a placeholder that the adapter never
forwards, and every header it builds is dropped: the real transport adds the bearer
token. The result is the guard's, also when the SDK raises for an HTTP error.
"""

import json
from collections.abc import Mapping
from typing import Any

import httpx2
from openai import AsyncOpenAI

from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ChatMessage,
    GuardedCall,
    InputItem,
    ModelCallRequest,
    ModelGuard,
    ToolCallItem,
)
from agentic_investment_research.application.settings.settings_models import (
    AgentSettings,
    Settings,
)
from agentic_investment_research.application.transport import JsonValue, Response
from agentic_investment_research.infrastructure.models.request_shape import shaped_input

# Never sent anywhere: the adapter reads only the body of a request
_PLACEHOLDER_KEY = "placeholder-never-sent"  # not a setting: a stand-in for the SDK
# Returned to the SDK when the guard sent nothing (budget, price, rate): the SDK raises
# for it, and the client returns the guard's result instead
_NOTHING_SENT = 500  # not a setting: an HTTP status
_FIRST_ERROR = 400  # not a setting: the first HTTP error status


class _GuardTransport(httpx2.AsyncBaseTransport):
    """What the SDK sends through: the body goes to the guard, nothing else does."""

    def __init__(self, guard: ModelGuard, context: CallContext) -> None:
        self._guard = guard
        self._context = context
        self.guarded: GuardedCall | None = None
        self.error: Exception | None = None

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        try:
            body: Mapping[str, JsonValue] = shaped_input(
                json.loads(await request.aread())
            )
            self.guarded = await self._guard.send(self._context, body)
        except Exception as error:
            # A programming error, or a missing recording: raised by `call`
            self.error = error
            return httpx2.Response(_NOTHING_SENT, json={})
        raw = self.guarded.response
        if raw is None:
            return httpx2.Response(_NOTHING_SENT, json={})
        if raw.status >= _FIRST_ERROR:
            # The guard has read the error. The SDK and the framework quote an error's
            # message in their exceptions and logs, and a service message may repeat
            # the prompt, so they get an empty one
            return httpx2.Response(raw.status, json={})
        # Only the status and the body: the SDK needs no header of the service
        return httpx2.Response(
            raw.status, content=raw.body.encode("utf-8"), headers=_content_type(raw)
        )


def _content_type(raw: Response) -> dict[str, str]:
    return {"content-type": raw.headers.get("content-type", "application/json")}


class FrameworkModelClient:
    """The `ModelClient` that agents use."""

    def __init__(self, settings: Settings, guard: ModelGuard, base_url: str) -> None:
        # The address the SDK believes it calls. The adapter below it never connects:
        # the transport of the guard decides where a request goes
        self._settings = settings
        self._guard = guard
        self._base_url = base_url

    def __repr__(self) -> str:
        return "FrameworkModelClient()"

    async def call(self, context: CallContext, request: ModelCallRequest) -> CallResult:
        from agent_framework import Content, Message  # slow, so imported here
        from agent_framework_openai import OpenAIChatClient

        agent = self._agent(request.agent, context)
        adapter = _GuardTransport(self._guard, context)
        http = httpx2.AsyncClient(transport=adapter)
        sdk = AsyncOpenAI(
            base_url=self._base_url,
            api_key=_PLACEHOLDER_KEY,
            max_retries=0,
            http_client=http,
        )
        client = OpenAIChatClient(model=agent.model, async_client=sdk)
        # One request for each call: the tool loop is the agent's (slice 6)
        client.function_invocation_configuration["enabled"] = False
        messages = [_message(each, Message, Content) for each in request.input]
        try:
            options: Any = _options(agent, request)
            await client.get_response(messages, options=options)
        except Exception:
            # The guard holds the outcome of a service problem. Nothing is logged
            # here, because the framework's message can quote the request
            pass
        finally:
            await http.aclose()
        if adapter.error is not None:
            raise adapter.error
        if adapter.guarded is None:
            raise RuntimeError("the framework made no request")
        return adapter.guarded.result

    def _agent(self, name: str, context: CallContext) -> AgentSettings:
        if name != context.agent:
            raise ValueError("the request and the context name different agents")
        agents = self._settings.models.agents
        if name not in type(agents).model_fields:
            raise ValueError(f"unknown agent {name}")
        agent: AgentSettings = getattr(agents, name)
        return agent


def _message(item: InputItem, message: Any, content: Any) -> Any:
    """One input item as the framework's message: text, a tool request of the model, or
    its answer. The call id is the same on the two tool items (spec 027, R1)."""
    if isinstance(item, ChatMessage):
        return message(item.role, [item.content])
    if isinstance(item, ToolCallItem):
        return message(
            "assistant",
            [
                content.from_function_call(
                    item.call_id, item.name, arguments=item.arguments
                )
            ],
        )
    return message(
        "tool", [content.from_function_result(item.call_id, result=item.output)]
    )


def _options(agent: AgentSettings, request: ModelCallRequest) -> dict[str, Any]:
    """The options of one call. `store` is always false and no continuation is set."""
    options: dict[str, Any] = {
        "store": False,
        "max_output_tokens": agent.max_output_tokens,
    }
    if agent.reasoning_effort is not None:
        options["reasoning"] = {"effort": agent.reasoning_effort}
    if request.instructions is not None:
        options["instructions"] = request.instructions
    if request.tools:
        # Plain mappings pass through the framework unchanged, so `strict` is kept
        options["tools"] = [
            {"type": "function", **declaration, "strict": True}
            for declaration in request.tools
        ]
    if request.schema is not None:
        options["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": request.schema.name,
                "strict": True,
                "schema": dict(request.schema.schema),
            },
        }
    return options
