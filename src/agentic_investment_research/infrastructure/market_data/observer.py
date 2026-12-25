"""What the market data update reports about each request, with no content (spec 012,
research R16).

The application layer may not import the tracing library, so each request is a log
record at DEBUG instead of a child span of the command. It names the provider, the
attempt number, the outcome and its reason, and the time taken: never an address, a
symbol, a key, a body or a value.
"""

import logging
import time
from typing import Literal

from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.domain.market.market_data import Reason

_logger = logging.getLogger(__name__)
_REQUEST: Event = "market_data_request"


class LoggingRequestObserver:
    """A `RequestObserver`."""

    def request_finished(
        self,
        provider: str,
        attempt: int,
        outcome: Literal["ok", "failed"],
        reason: Reason | None,
        duration_ms: int,
    ) -> None:
        extra: dict[str, object] = {
            "provider": provider,
            "attempt": attempt,
            "outcome": outcome,
            "duration_ms": duration_ms,
        }
        if reason is not None:
            extra["reason"] = reason.value
        _logger.debug(_REQUEST, extra=extra)


class SystemSleeper:
    """A `Sleeper` that waits."""

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
