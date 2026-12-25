"""Helpers of the adapter contract tests (spec 012, research R15).

Each scenario folder under `tests/fixtures/synthetic/recordings/providers/<adapter>/` has
its own replay client. Requests go through `send_with_retries`, so a scenario that
fails or answers in two steps is read as the use case reads it.
"""

from datetime import UTC, datetime
from pathlib import Path

from agentic_investment_research.application.market.market_requests import (
    SendResult,
    send_with_retries,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
    RateLimit,
)
from agentic_investment_research.application.transport import ProviderRequest
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from tests.market_data_fakes import FakeBudget, RecordingSleeper

PROVIDERS = Path(__file__).parent / "fixtures/synthetic/recordings/providers"
TODAY = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
LIMIT = RateLimit(requests=1000, per="day")
# What a request may carry (REQ-006): an ISIN, a symbol, currencies, dates and fixed
# options of the provider. Never a key, a quantity, a value or an account
ALLOWED_PARAMETERS = {
    "symbol",
    "mic_code",
    "exchange",
    "interval",
    "outputsize",
    "adjust",
    "fmt",
    "order",
    "from",
    "to",
    "start_date",
    "base",
    "symbols",
    "cusip",  # Massive: the 9 characters of a US ISIN
    "active",
    "adjusted",
    "sort",
    "limit",
    "ticker",
}
FORBIDDEN_PARAMETERS = {
    "apikey",
    "api_token",
    "key",
    "token",
    "quantity",
    "amount",
    "value",
    "account",
}


def settings(max_retries: int = 3) -> ProviderSettings:
    return ProviderSettings(
        rate_limit=LIMIT, timeout_seconds=15, max_retries=max_retries
    )


def replay(adapter: str, scenario: str) -> ReplayProviderTransport:
    return ReplayProviderTransport(PROVIDERS / adapter / scenario)


def fetch(
    transport: ReplayProviderTransport,
    request: ProviderRequest,
    sleeper: RecordingSleeper | None = None,
) -> SendResult:
    return send_with_retries(
        transport=transport,
        request=request,
        budget=FakeBudget(),
        sleeper=sleeper or RecordingSleeper(),
        clock=FrozenClock(TODAY),
        limit=LIMIT,
        max_retries=3,
        timeout_seconds=15,
    )


def assert_requests_are_clean(transport: ReplayProviderTransport) -> None:
    """No request carries a key or anything outside the allowed parameters."""
    assert transport.received
    for request in transport.received:
        names = {name.lower() for name in request.parameters}
        assert names <= ALLOWED_PARAMETERS, names
        assert not names & FORBIDDEN_PARAMETERS
        assert request.body is None
