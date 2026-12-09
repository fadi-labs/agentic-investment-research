"""The real and frozen clocks, including both 2026 daylight-saving changes."""

import time
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.infrastructure.clock import FrozenClock, SystemClock

# A test value. The application gets its zone from `markets.timezone`
COPENHAGEN = ZoneInfo("Europe/Copenhagen")


def test_system_clock_reads_the_current_time_in_utc() -> None:
    clock: Clock = SystemClock()

    before = datetime.now(UTC)
    now = clock.now()
    after = datetime.now(UTC)

    assert now.tzinfo is UTC
    assert before <= now <= after


def test_frozen_clock_stands_still() -> None:
    clock: Clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=UTC))

    first = clock.now()
    time.sleep(0.01)
    second = clock.now()

    assert first == second == datetime(2026, 6, 15, 14, 0, tzinfo=UTC)


def test_frozen_clock_advances_and_is_set() -> None:
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=UTC))

    clock.advance(timedelta(days=2, hours=3))
    assert clock.now() == datetime(2026, 6, 17, 17, 0, tzinfo=UTC)

    clock.set(datetime(2027, 1, 4, 9, 30, tzinfo=UTC))
    assert clock.now() == datetime(2027, 1, 4, 9, 30, tzinfo=UTC)


def test_advancing_across_the_spring_change_keeps_elapsed_time() -> None:
    clock = FrozenClock(datetime(2026, 3, 29, 0, 30, tzinfo=UTC))
    assert clock.now().astimezone(COPENHAGEN).hour == 1

    clock.advance(timedelta(hours=1))

    now = clock.now()
    assert now == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    local = now.astimezone(COPENHAGEN)
    assert (local.hour, local.minute) == (3, 30)
    assert local.utcoffset() == timedelta(hours=2)


def test_advancing_across_the_autumn_change_keeps_elapsed_time() -> None:
    start = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    clock = FrozenClock(start)
    assert clock.now().astimezone(COPENHAGEN).utcoffset() == timedelta(hours=2)

    clock.advance(timedelta(hours=1))

    now = clock.now()
    assert now == datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    assert now != start
    local = now.astimezone(COPENHAGEN)
    assert (local.hour, local.minute) == (2, 30)
    assert local.utcoffset() == timedelta(hours=1)
    assert start.astimezone(COPENHAGEN).replace(tzinfo=None) == local.replace(
        tzinfo=None
    )


def test_local_date_is_the_date_in_the_given_zone() -> None:
    clock = FrozenClock(datetime(2026, 12, 9, 23, 30, tzinfo=UTC))

    assert local_date(clock, COPENHAGEN) == date(2026, 12, 10)
    assert local_date(clock, ZoneInfo("UTC")) == date(2026, 12, 9)


def test_a_time_without_timezone_is_refused() -> None:
    naive = datetime(2026, 6, 15, 14, 0)  # noqa: DTZ001 - the case under test

    with pytest.raises(ValueError, match="^the time has no timezone$"):
        FrozenClock(naive)
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="^the time has no timezone$"):
        clock.set(naive)
    assert clock.now() == datetime(2026, 6, 15, 14, 0, tzinfo=UTC)


def test_going_back_is_refused_and_zero_changes_nothing() -> None:
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=UTC))

    with pytest.raises(
        ValueError, match=r"^a frozen clock cannot go back; use set\(\)$"
    ):
        clock.advance(timedelta(seconds=-1))
    clock.advance(timedelta(0))

    assert clock.now() == datetime(2026, 6, 15, 14, 0, tzinfo=UTC)


@pytest.mark.parametrize("fold", [0, 1])
def test_a_local_time_that_does_not_exist_is_refused(fold: int) -> None:
    missing = datetime(2026, 3, 29, 2, 30, tzinfo=COPENHAGEN, fold=fold)

    with pytest.raises(
        ValueError, match="^2026-03-29T02:30:00 does not exist in Europe/Copenhagen$"
    ):
        FrozenClock(missing)
    clock = FrozenClock(datetime(2026, 6, 15, 14, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="does not exist"):
        clock.set(missing)


@pytest.mark.parametrize(("fold", "hour"), [(0, 0), (1, 1)])
def test_a_local_time_that_occurs_twice_means_the_occurrence_its_fold_says(
    fold: int, hour: int
) -> None:
    clock = FrozenClock(datetime(2026, 10, 25, 2, 30, tzinfo=COPENHAGEN, fold=fold))

    assert clock.now() == datetime(2026, 10, 25, hour, 30, tzinfo=UTC)


def test_a_time_in_another_zone_is_kept_as_utc() -> None:
    clock = FrozenClock(datetime(2026, 6, 15, 16, 0, tzinfo=COPENHAGEN))
    assert clock.now().tzinfo is UTC
    assert clock.now() == datetime(2026, 6, 15, 14, 0, tzinfo=UTC)

    clock.set(datetime(2026, 6, 15, 12, 0, tzinfo=timezone(timedelta(hours=-5))))
    assert clock.now().tzinfo is UTC
    assert clock.now() == datetime(2026, 6, 15, 17, 0, tzinfo=UTC)
