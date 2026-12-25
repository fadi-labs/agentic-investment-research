"""A manual live check of the model client (spec 023, REQ-020, contracts/live-check.md).

Run by the maintainer, after `az login` and the Foundry setup, never by pytest or CI:

    uv run --env-file .env python scripts/live_model_check.py --live

It sends one made-up call through the real client path (framework, guard, real
transport) with a store in memory, then a second call that holds a made-up tool call and
its result as input (the second turn of a tool loop, so that the function call item
without an id issued by the service is shown to work, spec 027 research R12), then the
body of the first call with a made-up `api-key` header, which the service must refuse. It never opens the database, and it prints no prompt,
answer, token, header or address. Exit status: 0 when both calls completed and the key
was refused, 1 otherwise, 2 when it refused to start.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import httpx

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.health import sign_in_failure_text
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallRecord,
    ChatMessage,
    ModelCallRequest,
    ModelGuard,
    RunTotals,
    ToolCallItem,
    ToolResultItem,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import (
    ModelRequest,
    Response,
)
from agentic_investment_research.domain.model_calls import FxQuote, ModelOutcome

if TYPE_CHECKING:
    from agentic_investment_research.infrastructure.models.transport import BearerTokens

NO_REQUEST = "(no request was sent)"  # not a setting: the words of the output

PROMPT = "Reply with the single word: ok."  # not a setting: a made-up one-line prompt
# The made-up first turn of the tool loop (spec 027, research R12): the model is not
# asked to call a tool, because a model may choose not to. The call and its result are
# sent as input items, which is what the research agent sends on its second turn.
LOOP_TOOL = "echo_word"  # not a setting: a made-up tool, never run
LOOP_CALL_ID = "call_live_check_1"  # not a setting: a made-up call id
LOOP_ARGUMENTS = '{"word": "ok"}'  # not a setting: a made-up argument text
LOOP_RESULT = '{"word": "ok"}'  # not a setting: a made-up result text
LOOP_PROMPT = (
    "The tool returned the word. Reply with the single word: ok."  # not a setting
)
LOOP_TOOLS: tuple[Mapping[str, Any], ...] = (
    {
        "name": LOOP_TOOL,
        "description": "Returns the word it was given.",
        "parameters": {
            "type": "object",
            "properties": {"word": {"type": "string"}},
            "required": ["word"],
            "additionalProperties": False,
        },
        "strict": True,
    },
)
FAKE_KEY = "live-check-made-up-key"  # not a secret: it must be refused
REFUSED_STATUSES = (401, 403)  # not a setting: HTTP statuses of a refused key
KEY_TIMEOUT_SECONDS = 30.0  # not a setting: the limit of the plain key request
CI_VARIABLES = ("CI", "GITHUB_ACTIONS")


class _MemoryStore:
    """The call store of this script: nothing is kept after it ends."""

    def __init__(self) -> None:
        self.records: list[CallRecord] = []
        self._open = False

    def open_run(self, command: Any, started_at: datetime, *_: object) -> int:
        self._open = True
        return 1

    def run_is_open(self, run_id: int) -> bool:
        return self._open

    def record_call(self, record: CallRecord) -> None:
        self.records.append(record)

    def close_run(
        self, run_id: int, finished_at: datetime, *, failed: bool = False
    ) -> RunTotals:
        self._open = False
        return RunTotals("completed", Decimal(0), 0)

    def month_spend(self, start: datetime, end: datetime) -> Decimal:
        return Decimal(0)  # the real month is in the database, which this never opens


class _PriceCurrencyRates:
    """A rate of 1 for any pair, so that the cost stays in the price currency."""

    def rate(self, base: str, quote: str, on_or_before: date) -> FxQuote | None:
        return FxQuote(Decimal(1), on_or_before, "live-check")


class _Capturing:
    """Passes a request on, keeping its body for the key request."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last: ModelRequest | None = None
        self.answers = 0  # how many requests got an answer from the service

    def send(self, request: ModelRequest) -> Response:
        self.last = request
        response: Response = self._inner.send(request)
        self.answers += 1
        return response


class _Watched:
    """Passes the token on, and keeps the cause when no token could be acquired. The
    error is dropped here: its text is never shown."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.cause: str | None = None

    def bearer(self) -> str:
        from agentic_investment_research.infrastructure.models.credentials import (
            TokenFailed,
        )

        try:
            token: str = self._inner.bearer()
        except TokenFailed as failed:
            self.cause = failed.cause
            raise
        return token

    def refresh(self) -> None:
        self._inner.refresh()


@dataclass(frozen=True)
class Outcome:
    code: int
    lines: tuple[str, ...]


def cheapest_agent(settings: Settings) -> str:
    """The agent whose model costs least per input and output token together."""
    prices = settings.models.prices_per_million_tokens
    agents = dict(settings.models.agents)
    return min(
        agents,
        key=lambda name: (
            prices[agents[name].model].input + prices[agents[name].model].output
        ),
    )


def key_is_refused(
    endpoint: str, body: Mapping[str, Any], transport: httpx.BaseTransport | None
) -> bool | None:
    """Send the body with a made-up `api-key` and no bearer token.

    True when refused, False when the service answered and did not refuse, and None
    when no answer came (a network error), which says nothing about key access."""
    url = endpoint.rstrip("/") + "/responses"
    try:
        with httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=KEY_TIMEOUT_SECONDS,
        ) as client:
            response = client.post(url, json=dict(body), headers={"api-key": FAKE_KEY})
    except httpx.HTTPError:
        return None
    return response.status_code in REFUSED_STATUSES


def run(
    argv: Sequence[str],
    *,
    environ: Mapping[str, str],
    loaded: LoadedSettings[Settings] | None = None,
    tokens: "BearerTokens | None" = None,
    http: httpx.BaseTransport | None = None,
    clock: Clock | None = None,
    out: Callable[[str], None] = print,
    err: Callable[[str], None] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="live_model_check")
    parser.add_argument("--live", action="store_true")
    options = parser.parse_args(list(argv))
    say = err or (lambda text: print(text, file=sys.stderr))
    if any(environ.get(name) for name in CI_VARIABLES):
        say("Refusing to run: this is a CI run. It is for the maintainer only.")
        return 2
    if not options.live:
        say("Refusing to run: pass --live to call the real model service.")
        return 2
    if loaded is None:
        from agentic_investment_research.interfaces.composition import load_settings

        loaded = load_settings()
    settings = loaded.settings
    models = settings.models
    if models.endpoint is None:
        say("Refusing to run: models.endpoint is not set (AIR_MODELS__ENDPOINT).")
        return 2
    endpoint = models.endpoint.get_secret_value()
    outcome = _check(settings, endpoint, tokens, http, clock)
    for line in outcome.lines:
        out(line)
    return outcome.code


def _check(
    settings: Settings,
    endpoint: str,
    tokens: "BearerTokens | None",
    http: httpx.BaseTransport | None,
    clock: Clock | None,
) -> Outcome:
    from agentic_investment_research.infrastructure.clock import SystemClock
    from agentic_investment_research.infrastructure.models.credentials import (
        build_token_source,
    )
    from agentic_investment_research.infrastructure.models.framework import (
        FrameworkModelClient,
    )
    from agentic_investment_research.infrastructure.models.transport import (
        HttpModelTransport,
    )

    clock = clock or SystemClock()
    source = _Watched(
        tokens if tokens is not None else build_token_source(settings.models, clock)
    )
    capture = _Capturing(HttpModelTransport(endpoint, source, http))
    store = _MemoryStore()
    guard = ModelGuard(
        settings, capture, store, _PriceCurrencyRates(), clock, None, source
    )
    agent = cheapest_agent(settings)
    run_id = store.open_run("run", clock.now(), "0" * 64, 0)
    request = ModelCallRequest(agent, [ChatMessage("user", PROMPT)])
    result = asyncio.run(
        FrameworkModelClient(settings, guard, endpoint).call(
            CallContext(run_id, agent, "live-check", "0" * 64), request
        )
    )
    key_body = capture.last
    # The second turn of a tool loop: the call item the service did not issue an id for
    loop = None
    if result.outcome is ModelOutcome.COMPLETED:
        loop = asyncio.run(
            FrameworkModelClient(settings, guard, endpoint).call(
                CallContext(run_id, agent, "live-check-loop", "0" * 64),
                ModelCallRequest(
                    agent,
                    [
                        ChatMessage("user", PROMPT),
                        ToolCallItem(LOOP_CALL_ID, LOOP_TOOL, LOOP_ARGUMENTS),
                        ToolResultItem(LOOP_CALL_ID, LOOP_RESULT),
                        ChatMessage("user", LOOP_PROMPT),
                    ],
                    tools=LOOP_TOOLS,
                ),
            )
        )
    store.close_run(run_id, clock.now())

    usage = result.usage
    cost = result.cost
    currency = settings.models.price_currency
    # Without a request that reached the transport, there is no body to send
    refused: bool | None = None
    asked = key_body is not None
    if key_body is not None:
        refused = key_is_refused(endpoint, key_body.json, http)
    if refused is None:
        verdict = (
            "key access refused: not checked, the key request failed"
            if asked
            else "key access refused: not checked, no request was sent"
        )
    else:
        verdict = (
            "key access refused: yes"
            if refused
            else "key access refused: NO: key access is on"
        )
    # Signing in failed before any request: no attempt was made and no time is shown
    unsent = source.cause is not None and capture.answers == 0
    reason = None
    if result.failure_reason is not None:
        reason = (
            sign_in_failure_text(source.cause)
            if unsent
            else result.failure_reason.value
        )
    budget = settings.budget.currency
    rate = (
        f"rate needed: none (the price and budget currencies are both {currency})"
        if currency == budget
        else f"rate needed: {currency} to {budget} (not looked up, the cost is in "
        f"{currency})"
    )
    if loop is None:
        loop_line = "tool loop: not checked, the first call did not complete"
    elif loop.outcome is ModelOutcome.COMPLETED:
        loop_line = "tool loop: completed"
    else:
        loop_line = f"tool loop: {loop.outcome.value}" + (
            f" ({loop.failure_reason.value})" if loop.failure_reason else ""
        )
    loop_completed = loop is not None and loop.outcome is ModelOutcome.COMPLETED
    lines = [
        f"outcome: {result.outcome.value}",
        *([f"reason: {reason}"] if reason else []),
        f"safety outcome: {result.safety_outcome.value}",
        f"attempts: {f'0 {NO_REQUEST}' if unsent else result.attempts}",
        "tokens: "
        + (f"{usage.input_tokens} in, {usage.output_tokens} out" if usage else "none"),
        "cost: " + (f"{cost.amount} {currency}" if cost else "none"),
        "latency: " + ("none" if unsent else f"{result.latency_ms} ms"),
        rate,
        loop_line,
        verdict,
    ]
    ok = result.outcome is ModelOutcome.COMPLETED and refused and loop_completed
    return Outcome(0 if ok else 1, tuple(lines))


def main() -> int:
    import os

    return run(sys.argv[1:], environ=os.environ)


if __name__ == "__main__":
    sys.exit(main())
