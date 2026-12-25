"""The price providers: what the app needs to know to reach and use each one.

A new provider is an adapter module and an entry here, after its name and settings in
`application/settings/settings_models.py`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from agentic_investment_research.application.market.market_data import PriceProvider
from agentic_investment_research.application.settings.settings_models import (
    PriceProviderName,
    ProviderSettings,
)
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from agentic_investment_research.infrastructure.market_data.massive import MassivePrices
from agentic_investment_research.infrastructure.market_data.twelvedata import (
    TwelveDataPrices,
)


@dataclass(frozen=True)
class PriceAdapter:
    base_url: str
    key_parameter: str  # the query parameter that takes the key
    create: Callable[[ProviderSettings], PriceProvider]


# Provider facts, not settings. In the order in which prices are fetched
PRICE_ADAPTERS: dict[PriceProviderName, PriceAdapter] = {
    "twelvedata": PriceAdapter(
        "https://api.twelvedata.com", "apikey", TwelveDataPrices
    ),
    "eodhd": PriceAdapter("https://eodhd.com/api", "api_token", EodhdPrices),
    "massive": PriceAdapter("https://api.massive.com", "apiKey", MassivePrices),
}
