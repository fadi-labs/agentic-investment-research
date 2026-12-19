"""The filings port is market-neutral (spec 024, REQ-001, T004)."""

import re
from pathlib import Path

from agentic_investment_research.application import filings, filings_update  # noqa: F401
from agentic_investment_research.application.filings import (
    FILINGS_REGIONS,
    FilingsProvider,
)
from tests.filings_fakes import FakeFilingsProvider

PACKAGE = Path(__file__).parents[2] / "src/agentic_investment_research"
# The provider's own words, which only an adapter may use
PROVIDER_WORDS = re.compile(r"\b(sec|edgar|sec_edgar|10-K|10-Q|8-K|cik)\b", re.I)


def test_the_regions_map_the_four_us_markets_to_us_and_nothing_else() -> None:
    assert dict(FILINGS_REGIONS) == {
        "XNYS": "us",
        "XNAS": "us",
        "ARCX": "us",
        "XASE": "us",
    }


def test_no_provider_word_is_in_the_port_or_the_use_case() -> None:
    for name in ("filings.py", "filings_update.py"):
        source = (PACKAGE / "application" / name).read_text(encoding="utf-8")
        assert PROVIDER_WORDS.findall(source) == [], name


def test_no_provider_word_is_in_the_domain_module() -> None:
    source = (PACKAGE / "domain/filings.py").read_text(encoding="utf-8")
    assert PROVIDER_WORDS.findall(source) == []


def test_the_application_modules_do_not_import_http() -> None:
    for name in ("filings.py", "filings_update.py"):
        source = (PACKAGE / "application" / name).read_text(encoding="utf-8")
        assert "httpx" not in source


def test_a_fake_provider_fits_the_port() -> None:
    provider: FilingsProvider = FakeFilingsProvider()

    assert provider.descriptor.regions == {"us"}
    assert provider.descriptor.needs_contact
