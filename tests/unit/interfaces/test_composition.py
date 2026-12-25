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

from agentic_investment_research.application.models.model_calls import (
    CallContext,
    ChatMessage,
    ModelCallRequest,
)
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.market_data import registry
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from agentic_investment_research.infrastructure.market_data.massive import MassivePrices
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
    make_price_providers,
    make_token_check,
)
from tests.paths import ROOT
from tests.support.model_fakes import (
    NOW,
    FakeCallStore,
    scenario_folder,
    scenario_text,
    settings_from,
    usd_dkk,
)

Values = dict[str, dict[str, Any]]
ENDPOINT = "https://fake-resource.openai.azure.com/openai/v1/"
REPO = ROOT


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


# -- The filings update (spec 024, T006) ------------------------------------------


def test_the_filings_update_is_built_from_the_settings(documented: Values) -> None:
    from agentic_investment_research.application.evidence.filings import FilingsConfig
    from agentic_investment_research.interfaces.composition import make_filings_update

    value = loaded(documented, "dev")

    update = make_filings_update(value.settings, FrozenClock(NOW))

    assert set(update._providers) == {"sec_edgar"}  # noqa: SLF001 - what was built
    config = FilingsConfig.from_settings(value.settings)
    assert config.providers == {"us": "sec_edgar"}
    assert config.types["us"] == tuple(value.settings.rules.filing_types_us)
    assert config.text_limit_chars == value.settings.evidence.text_limit_chars
    assert config.lookback_days == value.settings.evidence.lookback_days
    assert config.reference_data_days == (
        value.settings.providers.cache_ttl.reference_data_days
    )
    assert config.rules["sec_edgar"].max_retries == (
        value.settings.providers.sec_edgar.max_retries
    )


def test_the_contact_is_only_whether_it_is_set(documented: Values) -> None:
    from agentic_investment_research.application.evidence.filings import FilingsConfig

    value = loaded(documented, "dev")
    assert FilingsConfig.from_settings(value.settings).contacts == frozenset()
    providers = value.settings.providers.model_copy(
        update={"sec_edgar_contact": SecretStr("someone@example.invalid")}
    )
    settings = value.settings.model_copy(update={"providers": providers})

    assert FilingsConfig.from_settings(settings).contacts == {"sec_edgar"}


def test_a_blank_contact_is_no_contact_and_the_lookup_is_by_provider_name(
    documented: Values,
) -> None:
    from agentic_investment_research.application.evidence.filings import FilingsConfig

    value = loaded(documented, "dev")
    providers = value.settings.providers.model_copy(
        update={"sec_edgar_contact": SecretStr("   ")}
    )
    settings = value.settings.model_copy(update={"providers": providers})

    assert providers.contact_of("sec_edgar") is None
    assert providers.contact_of("finnhub") is None  # no such contact setting
    assert FilingsConfig.from_settings(settings).contacts == frozenset()
    padded = providers.model_copy(update={"sec_edgar_contact": SecretStr(" a@b.test ")})
    assert padded.contact_of("sec_edgar") == "a@b.test"


def test_a_region_with_no_adapter_is_refused_with_the_setting_name(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentic_investment_research.infrastructure.filings import registry
    from agentic_investment_research.interfaces.composition import make_filings_update

    monkeypatch.setattr(registry, "FILINGS_ADAPTERS", {})
    value = loaded(documented, "dev")

    with pytest.raises(SettingsError, match=r"providers\.filings\.us"):
        make_filings_update(value.settings, FrozenClock(NOW))


# The feeds (spec 025, T018)


def test_both_feed_use_cases_are_built_from_the_default_settings(
    documented: Values,
) -> None:
    from agentic_investment_research.application.evidence.feeds import FeedConfig
    from agentic_investment_research.interfaces.composition import (
        make_announcements_update,
        make_news_update,
    )

    value = loaded(documented, "dev")

    announcements = make_announcements_update(value.settings, FrozenClock(NOW))
    news = make_news_update(value.settings, FrozenClock(NOW))

    assert set(announcements._providers) == {"nasdaq_nordic_rss"}  # noqa: SLF001
    assert set(news._providers) == {"finnhub"}  # noqa: SLF001
    config = FeedConfig.from_settings(value.settings)
    assert config.announcements == {"dk": "nasdaq_nordic_rss"}
    assert config.news == "finnhub"
    assert (
        config.limits.title_limit_chars
        == value.settings.evidence.feed_title_limit_chars
    )
    assert config.limits.text_limit_chars == value.settings.evidence.text_limit_chars
    assert config.lookback_days == value.settings.rules.max_lookback_days
    assert (
        config.rules["finnhub"].max_retries
        == value.settings.providers.finnhub.max_retries
    )


def test_the_default_enabled_providers_make_both_adapters_report_disabled(
    documented: Values,
) -> None:
    from agentic_investment_research.application.evidence.feeds import FeedConfig

    value = loaded(documented, "dev")

    config = FeedConfig.from_settings(value.settings)

    assert value.settings.evidence.enabled_providers == []
    assert config.enabled == frozenset()
    assert "nasdaq_nordic_rss" not in config.enabled
    assert "finnhub" not in config.enabled


def test_the_key_is_only_whether_it_is_set(documented: Values) -> None:
    from agentic_investment_research.application.evidence.feeds import FeedConfig

    value = loaded(documented, "dev")
    assert FeedConfig.from_settings(value.settings).rules["finnhub"].has_key is False
    providers = value.settings.providers.model_copy(
        update={"finnhub_api_key": SecretStr("a-made-up-key")}
    )
    settings = value.settings.model_copy(update={"providers": providers})

    config = FeedConfig.from_settings(settings)

    assert config.rules["finnhub"].has_key is True
    assert "a-made-up-key" not in repr(config)
    assert config.rules["nasdaq_nordic_rss"].has_key is True  # it needs none


def test_an_announcements_region_with_no_adapter_is_a_start_up_error_naming_the_setting(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentic_investment_research.infrastructure.feeds import registry
    from agentic_investment_research.interfaces.composition import (
        make_announcements_update,
    )

    monkeypatch.setattr(registry, "ANNOUNCEMENT_ADAPTERS", {})
    value = loaded(documented, "dev")

    with pytest.raises(SettingsError, match=r"providers\.announcements\.dk"):
        make_announcements_update(value.settings, FrozenClock(NOW))


def test_a_news_provider_with_no_adapter_is_a_start_up_error_naming_the_setting(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentic_investment_research.infrastructure.feeds import registry
    from agentic_investment_research.interfaces.composition import make_news_update

    monkeypatch.setattr(registry, "NEWS_ADAPTERS", {})
    value = loaded(documented, "dev")

    with pytest.raises(SettingsError, match=r"providers\.news"):
        make_news_update(value.settings, FrozenClock(NOW))


def test_an_enabled_name_with_no_adapter_is_a_start_up_error_naming_the_setting(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentic_investment_research.infrastructure.feeds import registry
    from agentic_investment_research.interfaces.composition import (
        make_announcements_update,
        make_news_update,
    )

    monkeypatch.setattr(registry, "NEWS_ADAPTERS", {})
    monkeypatch.setattr(
        registry, "ANNOUNCEMENT_ADAPTERS", dict(registry.ANNOUNCEMENT_ADAPTERS)
    )
    value = loaded(documented, "dev")
    evidence = value.settings.evidence.model_copy(
        update={"enabled_providers": ["finnhub"]}
    )
    settings = value.settings.model_copy(update={"evidence": evidence})

    for make in (make_announcements_update, make_news_update):
        with pytest.raises(SettingsError, match=r"evidence\.enabled_providers"):
            make(settings, FrozenClock(NOW))


def test_the_settings_refuse_an_unknown_name_in_the_enabled_providers(
    documented: Values,
) -> None:
    from agentic_investment_research.application.settings.settings_models import (
        EvidenceSettings,
    )

    with pytest.raises(ValueError, match="enabled_providers"):
        EvidenceSettings.model_validate(
            {**documented["evidence"], "enabled_providers": ["not_a_provider"]}
        )


def test_the_research_tools_are_built_from_the_settings_without_connecting(
    documented: Values,
) -> None:
    # Spec 026: objects only; the narrowing is the four `privacy.share_with_models` values
    from agentic_investment_research.application.research_tool_names import TOOL_NAMES
    from agentic_investment_research.interfaces.composition import make_research_tools

    documented["privacy"]["share_with_models"]["days_held"] = False
    value = loaded(documented, "dev")

    tools = make_research_tools(value.settings, FrozenClock(NOW))

    assert tuple(each.name for each in tools.definitions()) == TOOL_NAMES
    assert tools.narrowing.days_held is False
    assert tools.narrowing.weights is True
    maximum = value.settings.research_tools.max_period_days
    days = tools.definitions()[0].parameters["properties"]["days"]
    assert days["maximum"] == maximum


# Spec 028: the price adapters come from the one registry


def test_the_default_settings_build_the_massive_and_eodhd_adapters(
    documented: Values,
) -> None:
    built = make_price_providers(settings_from(documented))

    assert tuple(built) == tuple(registry.PRICE_ADAPTERS)
    assert isinstance(built["massive"], MassivePrices)
    assert isinstance(built["eodhd"], EodhdPrices)
    assert built["massive"].descriptor.rate_limit.requests == 5
    assert built["massive"].descriptor.rate_limit.per == "minute"


def test_a_routed_provider_without_an_adapter_is_a_start_up_error_naming_it_only(
    documented: Values, monkeypatch: pytest.MonkeyPatch
) -> None:
    documented["providers"]["massive_api_key"] = SecretStr("made-up-secret-key-value")
    settings = settings_from(documented)
    without = {n: a for n, a in registry.PRICE_ADAPTERS.items() if n != "massive"}
    monkeypatch.setattr(registry, "PRICE_ADAPTERS", without)

    with pytest.raises(
        ValueError, match="no adapter for the price provider massive"
    ) as e:
        make_price_providers(settings)

    assert "made-up-secret-key-value" not in str(e.value)
    assert "made-up-secret-key-value" not in repr(e.value)
