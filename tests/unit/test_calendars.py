"""The calendars: the library's exchanges and our ECB calendar (research R3, R4)."""

from datetime import UTC, date, datetime

import pytest

from agentic_investment_research.infrastructure.market_data.calendars import (
    ExchangeCalendars,
)


@pytest.fixture(scope="module")
def calendars() -> ExchangeCalendars:
    return ExchangeCalendars()


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize("name", ["XCSE", "XNYS", "XNAS", "XETR", "ECB"])
def test_the_default_calendars_are_known(
    calendars: ExchangeCalendars, name: str
) -> None:
    assert calendars.known(name)


def test_the_listed_names_are_those_of_the_pinned_library() -> None:
    # `known` does not import the library, so it lists the names itself (research R3)
    import exchange_calendars

    from agentic_investment_research.infrastructure.market_data.calendars import (
        _LIBRARY_CALENDARS,
    )

    assert _LIBRARY_CALENDARS == frozenset(
        exchange_calendars.get_calendar_names(include_aliases=True)
    )


@pytest.mark.parametrize("name", ["NOWHERE", "xcse", "", "ECB "])
def test_an_unknown_name_is_not_known(calendars: ExchangeCalendars, name: str) -> None:
    assert not calendars.known(name)


@pytest.mark.parametrize("day", [24, 25, 26, 31])
def test_xcse_is_closed_around_christmas_and_new_years_eve_2026(
    calendars: ExchangeCalendars, day: int
) -> None:
    assert not calendars.is_session("XCSE", date(2026, 12, day))
    assert calendars.close("XCSE", date(2026, 12, day)) is None


def test_xcse_is_open_on_the_days_around_the_holiday(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.is_session("XCSE", date(2026, 12, 23))
    assert calendars.is_session("XCSE", date(2026, 12, 28))


def test_the_close_times_follow_summer_and_winter_time(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.close("XCSE", date(2026, 12, 11)) == utc("2026-12-11T16:00")
    assert calendars.close("XCSE", date(2026, 7, 10)) == utc("2026-07-10T15:00")
    assert calendars.close("XNYS", date(2026, 12, 11)) == utc("2026-12-11T21:00")
    assert calendars.close("XNYS", date(2026, 7, 10)) == utc("2026-07-10T20:00")


def test_the_markets_close_at_different_times_on_one_day(
    calendars: ExchangeCalendars,
) -> None:
    # The same date, so each market is judged by its own close (US3-AS4)
    day = date(2026, 12, 11)
    assert calendars.close("XCSE", day) < calendars.close("XNYS", day)  # type: ignore[operator]


def test_dates_outside_the_calendar_are_no_sessions(
    calendars: ExchangeCalendars,
) -> None:
    assert not calendars.is_session("XCSE", date(1990, 1, 2))
    assert not calendars.is_session("XCSE", date(2100, 1, 4))


# The ECB calendar


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 4, 3),  # Good Friday
        date(2026, 4, 6),  # Easter Monday
        date(2027, 3, 26),
        date(2027, 3, 29),
        date(2026, 5, 1),
        date(2026, 12, 25),
        date(2026, 12, 26),
        date(2027, 1, 1),
        date(2026, 12, 12),  # Saturday
        date(2026, 12, 13),  # Sunday
    ],
)
def test_ecb_is_closed_on_target_closing_days_and_weekends(
    calendars: ExchangeCalendars, day: date
) -> None:
    assert not calendars.is_session("ECB", day)


@pytest.mark.parametrize(
    "day",
    [date(2026, 12, 24), date(2026, 12, 31), date(2026, 4, 2), date(2026, 4, 7)],
)
def test_ecb_is_open_on_the_days_that_xfrankfurt_closes_or_around_easter(
    calendars: ExchangeCalendars, day: date
) -> None:
    assert calendars.is_session("ECB", day)


def test_ecb_closes_at_16_00_berlin_time(calendars: ExchangeCalendars) -> None:
    assert calendars.close("ECB", date(2026, 12, 10)) == utc("2026-12-10T15:00")
    assert calendars.close("ECB", date(2026, 7, 10)) == utc("2026-07-10T14:00")


def test_a_rate_from_thursday_before_easter_is_fresh_on_the_tuesday_after(
    calendars: ExchangeCalendars,
) -> None:
    # US3-AS7: Good Friday and Easter Monday are no working days, so no close counts
    # between Thursday's rate and Tuesday morning, apart from Thursday's own
    thursday = utc("2026-04-02T23:59")
    tuesday_morning = utc("2026-04-07T09:00")

    assert calendars.closes_between("ECB", thursday, tuesday_morning) == ()


def test_ecb_has_a_close_on_the_tuesday_after_easter_once_it_has_passed(
    calendars: ExchangeCalendars,
) -> None:
    closes = calendars.closes_between(
        "ECB", utc("2026-04-02T23:59"), utc("2026-04-07T20:00")
    )

    assert closes == (utc("2026-04-07T14:00"),)


# closes_between


def test_closes_between_skips_a_weekend(calendars: ExchangeCalendars) -> None:
    closes = calendars.closes_between(
        "XCSE", utc("2026-12-10T16:00"), utc("2026-12-14T16:00")
    )

    assert closes == (utc("2026-12-11T16:00"), utc("2026-12-14T16:00"))


def test_closes_between_skips_a_holiday(calendars: ExchangeCalendars) -> None:
    closes = calendars.closes_between(
        "XCSE", utc("2026-12-23T16:00"), utc("2026-12-28T15:00")
    )

    assert closes == ()


def test_closes_between_is_open_at_the_start_and_closed_at_the_end(
    calendars: ExchangeCalendars,
) -> None:
    close = utc("2026-12-11T16:00")

    assert calendars.closes_between("XCSE", close, close) == ()
    assert calendars.closes_between("XCSE", utc("2026-12-11T15:59"), close) == (close,)


def test_today_is_the_date_in_the_calendars_zone(calendars: ExchangeCalendars) -> None:
    now = utc("2026-12-11T23:30")

    assert calendars.today("XCSE", now) == date(2026, 12, 12)
    assert calendars.today("XNYS", now) == date(2026, 12, 11)
    assert calendars.today("ECB", now) == date(2026, 12, 12)
