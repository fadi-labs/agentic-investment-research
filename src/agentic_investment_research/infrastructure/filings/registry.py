"""The filings providers: what the app needs to know to reach and use each one.

A new adapter is a module here and an entry in `FILINGS_ADAPTERS`, after its name in
`application/settings/settings_models.py` (spec 024, `contracts/filings-provider.md`).
"""

from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

from agentic_investment_research.application.evidence.filings import FilingsProvider
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.infrastructure.filings.sec_edgar import (
    NEEDS_CONTACT,
    SecEdgar,
)

# The name that the providers that need a contact send in their User-Agent
PRODUCT_NAME = "agentic-investment-research"  # not a setting: the app's name


@dataclass(frozen=True)
class FilingsAdapter:
    bases: MappingProxyType[str, str]  # base address by area
    create: Callable[[ProviderSettings], FilingsProvider]
    # Whether every request carries a contact, taken from the `<name>_contact` setting
    needs_contact: bool = False


# Provider facts, not settings
FILINGS_ADAPTERS: dict[str, FilingsAdapter] = {
    "sec_edgar": FilingsAdapter(
        MappingProxyType(
            {
                "archives": "https://www.sec.gov",
                "data": "https://data.sec.gov",
            }
        ),
        SecEdgar,
        needs_contact=NEEDS_CONTACT,
    ),
}
