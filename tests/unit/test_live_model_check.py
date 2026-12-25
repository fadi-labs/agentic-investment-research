"""The live model check, without any network (spec 023, US8-AS3, US8-AS4, REQ-020).

The service is an `httpx.MockTransport`, the token and the key are made up.
"""

import copy
import importlib.util
import json
import logging
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from azure.identity import CredentialUnavailableError

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.models.credentials import (
    NamedCredential,
    TokenFailed,
    TokenSource,
)
from tests.unit.model_fakes import NOW, scenario_folder, settings_from

SCRIPT = Path(__file__).parents[2] / "scripts/live_model_check.py"
ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
TOKEN = "TokenMarkerQxWvEr"
KEY_HEADER = "api-key"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("live_model_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load()


class Tokens:
    def bearer(self) -> str:
        return TOKEN

    def refresh(self) -> None:
        return None


def completed_json() -> dict[str, Any]:
    recording = scenario_folder("completed") / "completed.json"
    data = json.loads(recording.read_text(encoding="utf-8"))
    answer: dict[str, Any] = data["responses"][0]["json"]
    return answer


class Service:
    """Answers a bearer request like Foundry, and a key request as told."""

    def __init__(self, key_status: int = 401) -> None:
        self.key_status = key_status
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if KEY_HEADER in request.headers:
            return httpx.Response(self.key_status, json={"error": {"message": "key"}})
        return httpx.Response(200, json=completed_json())


def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    values = copy.deepcopy(documented)
    values["models"]["endpoint"] = ENDPOINT
    return LoadedSettings(settings_from(values), "dev")  # type: ignore[arg-type]


def go(
    documented: dict[str, dict[str, Any]],
    service: Callable[[httpx.Request], httpx.Response],
    argv: tuple[str, ...] = ("--live",),
    environ: dict[str, str] | None = None,
    tokens: Any = None,
) -> tuple[int, list[str], list[str]]:
    out: list[str] = []
    err: list[str] = []
    code = check.run(
        list(argv),
        environ=environ or {},
        loaded=loaded(documented),
        tokens=tokens or Tokens(),
        http=httpx.MockTransport(service),
        clock=FrozenClock(NOW),
        out=out.append,
        err=err.append,
    )
    return code, out, err


def test_a_completed_call_and_a_refused_key_exit_0_with_the_figures(
    documented: dict[str, dict[str, Any]],
) -> None:
    service = Service(401)

    code, out, err = go(documented, service)

    assert code == 0
    assert err == []
    assert out[0] == "outcome: completed"
    usage = completed_json()["usage"]
    assert f"tokens: {usage['input_tokens']} in, {usage['output_tokens']} out" in out
    assert any(line.startswith("cost: ") and line.endswith(" USD") for line in out)
    assert out[-1] == "key access refused: yes"


def test_the_call_has_a_bearer_token_and_the_key_request_has_no_token(
    documented: dict[str, dict[str, Any]],
) -> None:
    service = Service(403)

    code, _, _ = go(documented, service)

    assert code == 0
    bearer, loop, key = service.seen
    assert loop.headers["authorization"] == f"Bearer {TOKEN}"
    assert bearer.headers["authorization"] == f"Bearer {TOKEN}"
    assert KEY_HEADER not in bearer.headers
    assert "authorization" not in key.headers
    assert key.headers[KEY_HEADER] == check.FAKE_KEY
    # The same body, so that only the way of signing in differs
    assert json.loads(key.content) == json.loads(bearer.content)


def test_the_second_turn_of_a_tool_loop_sends_the_call_without_a_generated_id(
    documented: dict[str, dict[str, Any]],
) -> None:
    service = Service(401)

    code, out, _ = go(documented, service)

    assert code == 0
    assert "tool loop: completed" in out
    _, loop, _ = service.seen
    items = json.loads(loop.content)["input"]
    (call,) = [each for each in items if each.get("type") == "function_call"]
    (answer,) = [each for each in items if each.get("type") == "function_call_output"]
    assert call["call_id"] == answer["call_id"] == check.LOOP_CALL_ID
    assert call["name"] == check.LOOP_TOOL
    # Research R12: the service issued no id for the call, so none is sent
    assert "id" not in call


def test_it_exits_1_when_the_second_turn_of_the_tool_loop_fails(
    documented: dict[str, dict[str, Any]],
) -> None:
    def service(request: httpx.Request) -> httpx.Response:
        if KEY_HEADER in request.headers:
            return httpx.Response(401, json={})
        if "function_call" in request.content.decode():
            return httpx.Response(400, json={"error": {"message": "bad id"}})
        return httpx.Response(200, json=completed_json())

    code, out, _ = go(documented, service)

    assert code == 1
    assert out[0] == "outcome: completed"
    assert any(line.startswith("tool loop: failed") for line in out)
    assert out[-1] == "key access refused: yes"


def test_it_exits_1_when_the_service_accepts_the_made_up_key(
    documented: dict[str, dict[str, Any]],
) -> None:
    code, out, _ = go(documented, Service(200))

    assert code == 1
    assert out[-1] == "key access refused: NO: key access is on"


def test_it_exits_1_when_the_call_does_not_complete(
    documented: dict[str, dict[str, Any]],
) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        if KEY_HEADER in request.headers:
            return httpx.Response(401, json={})
        return httpx.Response(400, json={"error": {"message": "bad"}})

    code, out, _ = go(documented, failing)

    assert code == 1
    assert out[0] == "outcome: failed"


@pytest.mark.parametrize("name", ["CI", "GITHUB_ACTIONS"])
def test_it_refuses_in_ci_and_sends_nothing(
    documented: dict[str, dict[str, Any]], name: str
) -> None:
    service = Service()

    code, out, err = go(documented, service, environ={name: "true"})

    assert code == 2
    assert out == []
    assert "CI" in err[0]
    assert service.seen == []


def test_it_refuses_without_live_and_sends_nothing(
    documented: dict[str, dict[str, Any]],
) -> None:
    service = Service()

    code, _, err = go(documented, service, argv=())

    assert code == 2
    assert "--live" in err[0]
    assert service.seen == []


def test_it_refuses_without_an_endpoint_and_names_the_setting(
    documented: dict[str, dict[str, Any]],
) -> None:
    err: list[str] = []
    service = Service()
    unset = LoadedSettings(settings_from(copy.deepcopy(documented)), "dev")  # type: ignore[arg-type]

    code = check.run(
        ["--live"],
        environ={},
        loaded=unset,
        http=httpx.MockTransport(service),
        err=err.append,
    )

    assert code == 2
    assert "models.endpoint" in err[0]
    assert service.seen == []


def test_the_output_holds_no_token_key_prompt_answer_or_address(
    documented: dict[str, dict[str, Any]],
) -> None:
    code, out, err = go(documented, Service(401))

    text = "\n".join([*out, *err])
    assert code == 0
    for marker in (
        TOKEN,
        check.FAKE_KEY,
        check.PROMPT,
        "Made-up answer.",
        "fake-resource",
        "Bearer",
    ):
        assert marker not in text


def test_the_cheapest_agent_is_the_one_with_the_lowest_prices(
    documented: dict[str, dict[str, Any]],
) -> None:
    settings = loaded(documented).settings

    name = check.cheapest_agent(settings)

    agents = dict(settings.models.agents)
    prices = settings.models.prices_per_million_tokens

    def cost(agent: str) -> object:
        price = prices[agents[agent].model]
        return price.input + price.output

    assert all(cost(name) <= cost(other) for other in agents)  # type: ignore[operator]


def test_a_network_error_on_the_key_request_is_not_called_key_access_on(
    documented: dict[str, dict[str, Any]],
) -> None:
    def broken_key(request: httpx.Request) -> httpx.Response:
        if KEY_HEADER in request.headers:
            raise httpx.ConnectError("no route")
        return httpx.Response(200, json=completed_json())

    code, out, _ = go(documented, broken_key)

    assert code == 1
    assert out[-1] == "key access refused: not checked, the key request failed"
    assert not any("key access is on" in line for line in out)


def test_it_says_which_rate_would_be_needed(
    documented: dict[str, dict[str, Any]],
) -> None:
    code, out, _ = go(documented, Service(401))

    assert code == 0
    # Prices are in USD and the budget in DKK in the documented settings
    assert "rate needed: USD to DKK (not looked up, the cost is in USD)" in out


def test_it_says_no_rate_is_needed_when_the_currencies_are_equal(
    documented: dict[str, dict[str, Any]],
) -> None:
    documented["budget"]["currency"] = documented["models"]["price_currency"]

    code, out, _ = go(documented, Service(401))

    assert code == 0
    assert "rate needed: none (the price and budget currencies are both USD)" in out


SDK_TEXT = (
    "ChainedTokenCredential failed to retrieve a token from the included "
    "credentials.\nAttempted credentials:\n\tAzureCliCredential: Please run 'az "
    "login' to set up an account\nTo mitigate this issue, see https://aka.ms/azsdk/"
    "python/identity/defaultazurecredential/troubleshoot"
)
SDK_MARKERS = ("Attempted credentials", "aka.ms", "azsdk", "ChainedTokenCredential")


class SignedOut:
    """A credential of the real chain that fails like `az` when signed out."""

    def get_token(self, *scopes: str, **kwargs: Any) -> Any:
        raise CredentialUnavailableError(SDK_TEXT)


class NoToken:
    def __init__(self, cause: str) -> None:
        self.cause = cause

    def bearer(self) -> str:
        raise TokenFailed(self.cause)

    def refresh(self) -> None:
        return None


def test_signed_out_prints_the_reason_without_the_sdk_text_and_no_request_was_sent(
    documented: dict[str, dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tokens = TokenSource(
        [NamedCredential("azure_cli", SignedOut())],
        "https://ai.azure.com/.default",
        FrozenClock(NOW),
    )
    service = Service(401)

    with caplog.at_level(logging.DEBUG):
        code, out, err = go(documented, service, tokens=tokens)

    seen = capsys.readouterr()
    text = "\n".join([*out, *err, seen.out, seen.err, caplog.text])
    assert code == 1
    assert "reason: not signed in; run az login" in out
    assert "outcome: failed" in out
    assert "attempts: 0 (no request was sent)" in out
    assert "latency: none" in out
    assert out[-1] == "key access refused: yes"
    for marker in SDK_MARKERS:
        assert marker not in text
    # Only the key request reached the service: the call sent nothing
    assert len(service.seen) == 1
    assert KEY_HEADER in service.seen[0].headers


@pytest.mark.parametrize(
    ("cause", "reason"),
    [
        ("not_signed_in", "not signed in; run az login"),
        ("cli_missing", "the Azure CLI is not installed or not on the path"),
        ("login_expired", "the az login has expired; run az login again"),
        ("no_access", "signed in, but the account has no access"),
        ("unknown", "sign-in failed; run az login, then health again"),
    ],
)
def test_each_sign_in_cause_has_the_wording_health_uses(
    documented: dict[str, dict[str, Any]], cause: str, reason: str
) -> None:
    code, out, _ = go(documented, Service(401), tokens=NoToken(cause))

    assert code == 1
    assert any(line.startswith(f"reason: {reason}") for line in out)


def test_a_failure_after_a_request_was_sent_keeps_its_attempts_and_latency(
    documented: dict[str, dict[str, Any]],
) -> None:
    def bad(request: httpx.Request) -> httpx.Response:
        if KEY_HEADER in request.headers:
            return httpx.Response(401, json={})
        return httpx.Response(400, json={"error": {"message": "bad"}})

    code, out, _ = go(documented, bad)

    assert code == 1
    assert "attempts: 1" in out
    assert "latency: 0 ms" in out
    assert any(line.startswith("reason: ") for line in out)
