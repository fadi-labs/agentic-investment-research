"""The model client chosen by profile (spec 023, T018, T019).

US6-AS1 to US6-AS3, US1-AS3, SC-005. Nothing signs in or connects: the real transport
is only built, never used, and the replay client answers from recordings.
"""

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.model_calls import (
    CallContext,
    ChatMessage,
    ModelCallRequest,
)
from agentic_investment_research.application.settings import (
    LoadedSettings,
    SettingsError,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.models.credentials import (
    EntraTokenCheck,
)
from agentic_investment_research.infrastructure.models.transport import (
    HttpModelTransport,
)
from agentic_investment_research.infrastructure.replay import (
    NoRecording,
    ReplayModelTransport,
)
from agentic_investment_research.interfaces.composition import (
    make_model_client,
    make_token_check,
)
from tests.unit.model_fakes import (
    NOW,
    FakeCallStore,
    scenario_folder,
    scenario_text,
    settings_from,
    usd_dkk,
)

Values = dict[str, dict[str, Any]]
ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
REPO = Path(__file__).parents[2]


def loaded(documented: Values, profile: str, **models: Any) -> LoadedSettings[Settings]:
    documented["models"].update(models)
    return LoadedSettings(settings_from(documented), profile)  # type: ignore[arg-type]


def make(
    value: LoadedSettings[Settings], recordings: Path | None = None
) -> tuple[Any, FakeCallStore]:
    store = FakeCallStore()
    store.open_run("run", NOW, "a" * 64, 15)
    client = make_model_client(
        value,
        FrozenClock(NOW),
        recordings=recordings,
        store=store,
        rates=usd_dkk(),
    )
    return client, store


def transport_of(client: Any) -> object:
    return client._guard._transport  # noqa: SLF001 - what the profile chose


@pytest.mark.parametrize("profile", ["demo", "test"])
def test_a_recorded_profile_gets_the_replay_client_with_no_endpoint(
    documented: Values, profile: str
) -> None:
    client, _ = make(loaded(documented, profile), scenario_folder("completed"))

    assert isinstance(transport_of(client), ReplayModelTransport)


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_the_other_profiles_get_the_real_transport(
    documented: Values, profile: str
) -> None:
    client, _ = make(loaded(documented, profile, endpoint=ENDPOINT))

    assert isinstance(transport_of(client), HttpModelTransport)


def test_a_call_on_the_replay_client_returns_the_recorded_answer_unchanged(
    documented: Values,
) -> None:
    client, store = make(loaded(documented, "demo"), scenario_folder("completed"))

    result = asyncio.run(
        client.call(
            CallContext(1, "critic", "1", "a" * 64),
            ModelCallRequest(
                "critic", [ChatMessage("user", scenario_text("completed"))]
            ),
        )
    )

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.text == "Made-up answer."
    assert result.cost is not None and result.cost.amount == Decimal("0.063")
    assert len(store.records) == 1  # the same guard and record code as the real client
    assert len(transport_of(client).received) == 1  # type: ignore[attr-defined]


def test_a_request_with_no_recording_fails_at_once_with_a_fingerprint(
    documented: Values,
) -> None:
    client, store = make(loaded(documented, "test"), scenario_folder("completed"))

    with pytest.raises(NoRecording) as failure:
        asyncio.run(
            client.call(
                CallContext(1, "critic", "1", "a" * 64),
                ModelCallRequest("critic", [ChatMessage("user", "Not recorded.")]),
            )
        )

    assert "(request " in str(failure.value)
    assert "Not recorded" not in str(failure.value)
    # One request reached the replay client, which has no network to fall back to
    assert len(transport_of(client).received) == 1  # type: ignore[attr-defined]
    assert store.records == []


def test_the_default_recordings_are_the_synthetic_ones(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(REPO)

    client, _ = make(loaded(documented, "demo"))

    assert isinstance(transport_of(client), ReplayModelTransport)


def test_the_default_recordings_do_not_depend_on_the_current_folder(
    documented: Values, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # a folder with no recordings in it

    client, _ = make(loaded(documented, "demo"))

    assert isinstance(transport_of(client), ReplayModelTransport)


def test_chat_completions_is_refused_naming_the_setting(documented: Values) -> None:
    value = loaded(documented, "demo", api="chat_completions")

    with pytest.raises(SettingsError, match=r"models\.api"):
        make_model_client(value, FrozenClock(NOW))


def test_a_missing_endpoint_is_refused_for_the_real_client(documented: Values) -> None:
    value = loaded(documented, "dev")

    with pytest.raises(SettingsError, match=r"models\.endpoint") as failure:
        make_model_client(value, FrozenClock(NOW))

    assert "AIR_MODELS__ENDPOINT" in str(failure.value)


def test_an_address_that_is_not_the_foundry_one_is_refused_and_not_shown(
    documented: Values,
) -> None:
    value = loaded(documented, "prod", endpoint=ENDPOINT)
    elsewhere = "https://elsewhere.example.invalid/openai/v1/"
    models = value.settings.models.model_copy(update={"endpoint": SecretStr(elsewhere)})
    settings = value.settings.model_copy(update={"models": models})

    with pytest.raises(SettingsError, match=r"models\.endpoint") as failure:
        make_model_client(LoadedSettings(settings, "prod"), FrozenClock(NOW))

    assert "elsewhere" not in str(failure.value)


# -- The token step of `health` (T019) ----------------------------------------------


@pytest.mark.parametrize("profile", ["demo", "test"])
def test_a_recorded_profile_has_no_token_check(
    documented: Values, profile: str
) -> None:
    assert make_token_check(loaded(documented, profile), FrozenClock(NOW)) is None


@pytest.mark.parametrize("profile", ["dev", "prod"])
def test_the_other_profiles_check_the_token_with_the_settings_limit(
    documented: Values, profile: str
) -> None:
    documented["models"]["token_check_timeout_seconds"] = 3
    check = make_token_check(loaded(documented, profile), FrozenClock(NOW))

    assert isinstance(check, EntraTokenCheck)
