"""The exchange-rate history of the market data update (spec 034, research R1 to R3).

One request per currency and calendar year, asked from 1 January or from the last
publication date received, so that no request reveals a transaction date (REQ-002). Each
currency has its own failure boundary; an answer that is refused stores nothing.
"""

import logging
from collections.abc import Sequence
from datetime import date, timedelta

from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    FxProvider,
    HistoryFetch,
    RateHistory,
    end_of_day,
    today_of,
)
from agentic_investment_research.application.market.market_fetch import FetchRun
from agentic_investment_research.domain.market.market_data import FxRate, Reason
from agentic_investment_research.domain.performance.returns import (
    SINCE_START,
    period_start,
    year_end,
)

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"

_DAY = timedelta(days=1)
# For a calendar that does not reach so far: enough days to hold the sessions of a margin
_DAYS_PER_WEEK = 7  # not a setting: days in a week
_SESSIONS_PER_WEEK = 5  # not a setting: weekdays in a week
_HOLIDAY_DAYS = 14  # not a setting: the longest run of days without a session


def _margin_before(run: FetchRun, anchor: date) -> date:
    """The margin of `policy.max_data_age_trading_days` before a date, so that the rate
    of the first session asked for is fresh."""
    margin = run.config.max_age_days
    calendar = run.config.fx_calendar
    found = (
        run.calendars.session_back(calendar, anchor - _DAY, margin + 1)
        if run.calendars.known(calendar)
        else None
    )
    return found or anchor - timedelta(
        days=margin * _DAYS_PER_WEEK // _SESSIONS_PER_WEEK + _HOLIDAY_DAYS
    )


def _risk_start(run: FetchRun, today: date) -> date:
    """The margin before the first session of the window the risk measures read: the
    longer of `technicals.history_days` and `analytics.risk_window_days` plus one
    (spec 035, REQ-004, research R9)."""
    sessions = max(run.config.history_days, run.config.risk_window_days + 1)
    calendar = run.config.fx_calendar
    first = (
        run.calendars.session_back(calendar, today, sessions)
        if run.calendars.known(calendar)
        else None
    )
    anchor = first or today - timedelta(
        days=sessions * _DAYS_PER_WEEK // _SESSIONS_PER_WEEK + _HOLIDAY_DAYS
    )
    return _margin_before(run, anchor)


def history_start(run: FetchRun, today: date) -> date | None:
    """The first date whose rate the configured periods and the risk window need: the
    earlier of the margin before the earliest start of any period and the margin before
    the first session of the risk window, which may lie before the first transaction.
    None with nothing to measure: no transaction, so nothing is asked."""
    first = run.store.first_transaction_date()
    if first is None:
        return None
    periods = run.config.return_periods
    starts = [_risk_start(run, today)]
    if periods:
        if SINCE_START in periods:
            anchor = first
        else:
            anchor = max(min(period_start(p, today, first) for p in periods), first)
        starts.append(_margin_before(run, anchor))
    return min(starts)


def _due_from(
    year: int, fetches: Sequence[HistoryFetch], newest: date | None
) -> date | None:
    """The first day to ask for, or None when the year is not due. It is due when it has
    no complete row, and either no row or a last publication date before the newest
    stored rate of the pair."""
    found = [each for each in fetches if each.year == year]
    if any(each.complete for each in found):
        return None
    if not found:
        return date(year, 1, 1)
    last = max(each.last_as_of for each in found)
    if newest is None or last >= newest:
        return None
    return max(last, date(year, 1, 1))


def _fetch_year(
    run: FetchRun,
    provider: FxProvider,
    currency: str,
    year: int,
    first: date,
    today: date,
) -> Reason | None:
    """Ask for one range and store its answer. None when it was stored."""
    source = provider.descriptor.name
    rules = run.config.providers[source]
    base = run.config.base_currency
    last = min(year_end(year), today)
    sent = run.send(provider.history(currency, base, first, last), source, rules)
    if sent.response is None:
        return sent.reason or Reason.INVALID_RESPONSE
    result = provider.parse_history(sent.response, currency, base, first, last, today)
    if result.reason is not None or not result.rates:
        return result.reason or Reason.INVALID_RESPONSE
    rates = [
        FxRate(
            base=currency,
            quote=base,
            as_of=as_of,
            rate=rate,
            source=source,
            retrieved_at=run.now,
            published_at=run.calendars.close(run.config.fx_calendar, as_of)
            or end_of_day(as_of),
        )
        for as_of, rate in result.rates
    ]
    run.store.add_rate_history(
        rates,
        HistoryFetch(
            base=currency,
            quote=base,
            source=source,
            year=year,
            last_as_of=max(each.as_of for each in rates),
            complete=year < today.year,
            fetched_at=run.now,
        ),
    )
    return None


def update_history(run: FetchRun, provider: FxProvider) -> tuple[RateHistory, ...]:
    """Fetch the years that are due of every configured currency against the base
    currency. Only the currencies that had a year due come back."""
    today = today_of(run.calendars, run.now, run.config, run.config.fx_calendar)
    start = history_start(run, today)
    if start is None:
        return ()
    source = provider.descriptor.name
    base = run.config.base_currency
    fetches = run.store.history_fetches(source)
    stored = run.store.current_rates(source)
    found = []
    for currency in run.config.currencies:
        if currency == base:
            continue
        years = 0
        outcome: RateHistory | None = None
        try:
            held = stored.get((currency, base))
            mine = [f for f in fetches if f.base == currency and f.quote == base]
            for year in range(start.year, today.year + 1):
                first = _due_from(year, mine, None if held is None else held.as_of)
                if first is None:
                    continue
                if source in run.blocked:
                    reason: Reason | None = Reason.RATE_LIMIT
                else:
                    reason = _fetch_year(run, provider, currency, year, first, today)
                if reason is not None:
                    outcome = RateHistory(currency, years, failed=True, reason=reason)
                    break
                years += 1
        except Exception as error:
            # Only the type and place are logged; the other currencies go on
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            outcome = RateHistory(currency, years, failed=True)
        if outcome is None and years:
            outcome = RateHistory(currency, years)
        if outcome is not None:
            found.append(outcome)
    return tuple(found)
