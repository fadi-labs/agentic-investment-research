"""The period an update checks, and the order of the instruments (spec 037, research R2
and R5). Dates are made up."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from agentic_investment_research.domain.evidence.feeds import FeedGap
from agentic_investment_research.domain.evidence.update import (
    UpdatePeriod,
    update_order,
    update_period,
)

TODAY = date(2026, 12, 24)


def at(days_ago: int) -> datetime:
    return datetime(2026, 12, 24, 8, tzinfo=UTC) - timedelta(days=days_ago)


def period(
    last_success: datetime | None, *, limit: int = 14, first_fetch: int = 14
) -> UpdatePeriod:
    return update_period(last_success, TODAY, limit, first_fetch)


@pytest.mark.parametrize("first_fetch", [14, 400])
def test_never_fetched_goes_the_first_fetch_days_back_with_no_gap(
    first_fetch: int,
) -> None:
    found = period(None, first_fetch=first_fetch)

    assert found == UpdatePeriod(TODAY - timedelta(days=first_fetch), TODAY)
    assert found.unchecked is None


def test_a_success_within_the_limit_starts_on_its_day() -> None:
    assert period(at(3), first_fetch=400) == UpdatePeriod(date(2026, 12, 21), TODAY)


def test_a_success_exactly_at_the_limit_has_no_gap() -> None:
    assert period(at(14)) == UpdatePeriod(date(2026, 12, 10), TODAY)


def test_20_days_with_a_limit_of_14_leaves_6_days_unchecked() -> None:
    found = period(at(20))

    assert found.first == date(2026, 12, 10)
    assert found.unchecked == FeedGap(date(2026, 12, 4), date(2026, 12, 9))


def test_a_success_one_day_past_the_limit_leaves_one_day_unchecked() -> None:
    assert period(at(15)).unchecked == FeedGap(date(2026, 12, 9), date(2026, 12, 9))


def test_a_success_after_today_is_today() -> None:
    assert period(at(-5)) == UpdatePeriod(TODAY, TODAY)


def test_the_day_of_the_success_is_the_utc_day() -> None:
    plus_two = timezone(timedelta(hours=2))
    # 01:00 on the 22nd at +02:00 is 23:00 UTC on the 21st
    success = datetime(2026, 12, 22, 1, tzinfo=plus_two)

    assert period(success).first == date(2026, 12, 21)


def test_holdings_come_before_the_watchlist_never_fetched_then_oldest_then_id() -> None:
    success = {2: at(1), 3: at(9), 5: at(9), 7: at(30), 9: at(2)}

    order = update_order([2, 3, 4, 5], [7, 8, 9, 1], success)

    # Holdings: never fetched 4, then oldest (3 and 5 by id), then 2.
    # Watchlist: never fetched 1 and 8 by id, then oldest
    assert order == (4, 3, 5, 2, 1, 8, 7, 9)


def test_an_instrument_that_is_held_and_watched_is_asked_once_as_a_holding() -> None:
    assert update_order([2], [1, 2], {}) == (2, 1)
