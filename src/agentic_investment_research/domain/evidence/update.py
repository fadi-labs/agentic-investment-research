"""The update step's date rules and instrument order (spec 037, research R2 and R5).

Plain values and pure functions: the caller gives today and the settings' numbers.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.domain.evidence.feeds import FeedGap


@dataclass(frozen=True)
class UpdatePeriod:
    """The days one source is asked for, both ends inclusive, in UTC days. `unchecked`
    holds the days between the last success and `first` that the look-back limit cuts."""

    first: date
    last: date
    unchecked: FeedGap | None = None


def update_period(
    last_success: datetime | None,
    today: date,
    max_lookback_days: int,
    first_fetch_days: int,
) -> UpdatePeriod:
    """From the day of the last success, at most `max_lookback_days` back. A source never
    fetched goes `first_fetch_days` back and has no gap. A success after today counts as
    fetched today."""
    if last_success is None:
        return UpdatePeriod(today - timedelta(days=first_fetch_days), today)
    fetched = min(last_success.astimezone(UTC).date(), today)
    limit = today - timedelta(days=max_lookback_days)
    if fetched >= limit:
        return UpdatePeriod(fetched, today)
    return UpdatePeriod(limit, today, FeedGap(fetched, limit - timedelta(days=1)))


def update_order(
    holdings: Iterable[int],
    watchlist: Iterable[int],
    last_success: Mapping[int, datetime],
) -> tuple[int, ...]:
    """Holdings, then the watchlist. Within a group, never fetched first, then the oldest
    success, then by id, so that a limited budget rotates. An instrument that is in both
    is a holding."""

    def key(instrument_id: int) -> tuple[bool, datetime, int]:
        found = last_success.get(instrument_id)
        if found is None:
            return False, datetime.min.replace(tzinfo=UTC), instrument_id
        return True, found, instrument_id

    first = set(holdings)
    return (
        *sorted(first, key=key),
        *sorted(set(watchlist) - first, key=key),
    )
