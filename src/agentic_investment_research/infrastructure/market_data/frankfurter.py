"""Frankfurter: the latest daily rate of one currency in the base currency (research R6).

No rate is inverted, crossed or moved to another date: one request per currency, and the
answer is stored as it came.
"""

from datetime import date, timedelta

from agentic_investment_research.application.market.market_data import (
    ProviderDescriptor,
    RateResult,
    RateSeriesResult,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.market_data.parsing import (
    as_date,
    as_positive,
    read_json,
)

NAME = "frankfurter"
# A range that starts on a holiday answers with the publication day before it first
_BEFORE_RANGE = timedelta(days=14)  # not a setting: the longest run without one (R3)


class FrankfurterRates:
    """An `FxProvider`."""

    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = ProviderDescriptor(
            name=NAME,
            markets=frozenset(),
            freshness="end_of_day",
            rate_limit=settings.rate_limit,
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    def latest(self, base: str, quote: str) -> ProviderRequest:
        return ProviderRequest(NAME, "GET", "/latest", {"base": base, "symbols": quote})

    def parse_latest(
        self, response: Response, base: str, quote: str, today: date
    ) -> RateResult:
        body = read_json(response.body)
        if not isinstance(body, dict):
            return RateResult(reason=Reason.INVALID_RESPONSE)
        rates = body.get("rates")
        as_of = as_date(body.get("date"))
        if (
            body.get("base") != base
            or not isinstance(rates, dict)
            or as_of is None
            or as_of > today
        ):
            return RateResult(reason=Reason.INVALID_RESPONSE)
        # The one pair asked for, as it is: another is never used in its place
        rate = as_positive(rates.get(quote))
        if rate is None:
            return RateResult(reason=Reason.INVALID_RESPONSE)
        return RateResult(as_of=as_of, rate=rate)

    def history(
        self, currency: str, base: str, first: date, last: date
    ) -> ProviderRequest:
        path = f"/{first.isoformat()}..{last.isoformat()}"
        return ProviderRequest(NAME, "GET", path, {"base": currency, "symbols": base})

    def parse_history(
        self,
        response: Response,
        currency: str,
        base: str,
        first: date,
        last: date,
        today: date,
    ) -> RateSeriesResult:
        invalid = RateSeriesResult(reason=Reason.INVALID_RESPONSE)
        body = read_json(response.body)
        if not isinstance(body, dict):
            return invalid
        rows = body.get("rates")
        if body.get("base") != currency or not isinstance(rows, dict) or not rows:
            return invalid
        found = []
        for key, row in rows.items():
            as_of = as_date(key)
            rate = as_positive(row.get(base)) if isinstance(row, dict) else None
            if (
                as_of is None
                or rate is None
                or as_of > min(last, today)
                or first - as_of > _BEFORE_RANGE
            ):
                return invalid
            found.append((as_of, rate))
        return RateSeriesResult(rates=tuple(sorted(found)))
