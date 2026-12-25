"""Every price provider is named in one place, and the rest follows from it."""

from typing import get_args

from agentic_investment_research.application import health, log_fields
from agentic_investment_research.application.settings.settings_models import (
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


def test_every_setting_and_provider_of_spec_028_is_catalogued() -> None:
    # specs/028-price-provider-fallback/contracts/settings.md: the settings of the
    # catalogue are written in config/README.md and in brd/08, and every provider name
    # in both
    from pathlib import Path

    root = Path(__file__).parents[2]
    readme = (root / "config" / "README.md").read_text(encoding="utf-8")
    brd = (root / "docs" / "brd" / "08-configuration.md").read_text(encoding="utf-8")
    for text in (readme, brd):
        for each in (
            "prices.routing",
            "prices.max_wait_seconds",
            "massive_api_key",
            "AIR_PROVIDERS__MASSIVE_API_KEY",
        ):
            assert each in text
        for name in PRICE_PROVIDERS:
            assert (
                f"`{name}`" in text or f"{name}:" in text or f"{name}_api_key" in text
            )
    assert "massive: {requests: 5, per: minute}" in brd
    assert "waited_ms" in brd
