"""Every price provider is named in one place, and the rest follows from it."""

from typing import get_args

from agentic_investment_research.application import health, log_fields
from agentic_investment_research.application.settings_models import (
    PRICE_PROVIDERS,
    ProvidersSettings,
)
from agentic_investment_research.infrastructure.market_data.registry import (
    PRICE_ADAPTERS,
)


def test_every_provider_has_an_adapter_and_settings() -> None:
    assert tuple(PRICE_ADAPTERS) == PRICE_PROVIDERS
    for name in PRICE_PROVIDERS:
        assert name in ProvidersSettings.model_fields
        assert f"{name}_api_key" in ProvidersSettings.model_fields


def test_every_provider_can_be_logged_and_has_a_health_check() -> None:
    for name in PRICE_PROVIDERS:
        assert name in log_fields._ACCEPTED["provider"]
        assert f"{name} key" in get_args(health.CheckName)
