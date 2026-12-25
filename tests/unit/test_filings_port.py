"""The filings port is market-neutral (spec 024, REQ-001, T004)."""

import re
from pathlib import Path

from agentic_investment_research.application.evidence import (
    filings,  # noqa: F401
    filings_update,  # noqa: F401
)
from agentic_investment_research.application.evidence.filings import (
    FILINGS_REGIONS,
    FilingsProvider,
)
from tests.filings_fakes import FakeFilingsProvider

PACKAGE = Path(__file__).parents[2] / "src/agentic_investment_research"
# The provider's own words, which only an adapter may use
# `edgar` is matched inside other words and names (`sec_edgar_contact`), where a word
# boundary would not see it, because `_` is a word character
PROVIDER_WORDS = re.compile(r"edgar|\bsec\b|sec_|\b(10-K|10-Q|8-K|cik)\b", re.I)


def test_the_regions_map_the_four_us_markets_to_us_and_nothing_else() -> None:
    assert dict(FILINGS_REGIONS) == {
        "XNYS": "us",
        "XNAS": "us",
        "ARCX": "us",
        "XASE": "us",
    }


def test_no_provider_word_is_in_the_port_or_the_use_case() -> None:
    for name in ("filings.py", "filings_update.py"):
        source = (PACKAGE / "application/evidence" / name).read_text(encoding="utf-8")
        assert PROVIDER_WORDS.findall(source) == [], name


def test_no_provider_word_is_in_the_domain_module() -> None:
    source = (PACKAGE / "domain/evidence/filings.py").read_text(encoding="utf-8")
    assert PROVIDER_WORDS.findall(source) == []


def test_the_application_modules_do_not_import_http() -> None:
    for name in ("filings.py", "filings_update.py"):
        source = (PACKAGE / "application/evidence" / name).read_text(encoding="utf-8")
        assert "httpx" not in source


def test_a_fake_provider_fits_the_port() -> None:
    provider: FilingsProvider = FakeFilingsProvider()

    assert provider.descriptor.regions == {"us"}
    assert provider.descriptor.needs_contact


def test_the_guard_sees_a_provider_name_inside_an_identifier() -> None:
    for text in ("providers.sec_edgar_contact", "_SEC_NAME", "x = 'edgar'", "the SEC"):
        assert PROVIDER_WORDS.findall(text), text
    for text in ("section", "second", "security", "has_contact"):
        assert PROVIDER_WORDS.findall(text) == [], text


def test_each_adapter_registers_the_contact_need_that_its_descriptor_declares() -> None:
    from agentic_investment_research.application.settings.settings_models import (
        ProviderSettings,
        RateLimit,
    )
    from agentic_investment_research.infrastructure.filings.registry import (
        FILINGS_ADAPTERS,
    )

    settings = ProviderSettings(
        rate_limit=RateLimit(requests=1, per="second"),
        timeout_seconds=1,
        max_retries=0,
    )
    for name, adapter in FILINGS_ADAPTERS.items():
        descriptor = adapter.create(settings).descriptor
        assert descriptor.name == name
        assert adapter.needs_contact is descriptor.needs_contact
