"""The calendars: the library's exchanges and our ECB calendar (research R3, R4)."""

from datetime import UTC, date, datetime, timedelta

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


# session_back and sessions_between (spec 013, T007)


def test_the_third_session_back_from_2026_01_05_crosses_new_year_on_xcse(
    calendars: ExchangeCalendars,
) -> None:
    # 5 January and 2 January, then 30 December: 1 January and 31 December are closed
    assert calendars.session_back("XCSE", date(2026, 1, 5), 3) == date(2025, 12, 30)


def test_the_third_session_back_from_7_april_2026_crosses_easter_on_xcse(
    calendars: ExchangeCalendars,
) -> None:
    # 7 April, 1 April, 31 March: Maundy Thursday, Good Friday and Easter Monday are closed
    assert calendars.session_back("XCSE", date(2026, 4, 7), 3) == date(2026, 3, 31)


def test_the_first_session_counts_itself_and_a_day_with_no_session_counts_for_nothing(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.session_back("XCSE", date(2026, 12, 10), 1) == date(2026, 12, 10)
    # Saturday 12 December: the newest session on or before it is Friday
    assert calendars.session_back("XCSE", date(2026, 12, 12), 1) == date(2026, 12, 11)
    assert calendars.session_back("XCSE", date(2026, 12, 12), 2) == date(2026, 12, 10)


def test_the_260th_session_back_is_a_session_with_259_sessions_between_it_and_last(
    calendars: ExchangeCalendars,
) -> None:
    last = date(2026, 12, 10)

    first = calendars.session_back("XCSE", last, 260)

    assert first is not None
    assert calendars.is_session("XCSE", first)
    between = calendars.sessions_between("XCSE", first, last)
    assert len(between) == 260
    assert between[0] == first
    assert between[-1] == last
    # The session before it would be the 261st
    day = first - timedelta(days=1)
    while not calendars.is_session("XCSE", day):
        day -= timedelta(days=1)
    assert len(calendars.sessions_between("XCSE", day, last)) == 261
    # A year of sessions spans a little more than 52 weeks (Christmas and Easter)
    assert 364 <= (last - first).days <= 380


def test_a_count_beyond_the_calendars_data_gives_none(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.session_back("XCSE", date(2005, 1, 10), 100) is None
    assert calendars.session_back("XCSE", date(1999, 1, 10), 1) is None
    assert calendars.session_back("ECB", date(2005, 1, 10), 100) is None


def test_a_last_day_after_the_calendars_data_counts_back_from_its_last_session(
    calendars: ExchangeCalendars,
) -> None:
    found = calendars.session_back("XCSE", date(2060, 6, 1), 1)

    assert found is not None
    assert found.year == 2045


def test_sessions_between_leaves_out_the_holiday_week(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.sessions_between(
        "XCSE", date(2025, 12, 22), date(2025, 12, 31)
    ) == (
        date(2025, 12, 22),
        date(2025, 12, 23),
        date(2025, 12, 29),
        date(2025, 12, 30),
    )


def test_sessions_between_has_both_ends_and_may_be_empty(
    calendars: ExchangeCalendars,
) -> None:
    assert calendars.sessions_between(
        "XCSE", date(2026, 12, 10), date(2026, 12, 10)
    ) == (date(2026, 12, 10),)
    # A weekend
    assert (
        calendars.sessions_between("XCSE", date(2026, 12, 12), date(2026, 12, 13)) == ()
    )
    assert (
        calendars.sessions_between("XCSE", date(2026, 12, 11), date(2026, 12, 10)) == ()
    )


def test_the_ecb_calendar_counts_back_over_target_closing_days(
    calendars: ExchangeCalendars,
) -> None:
    # 5 January, 2 January, 31 December: 1 January is a TARGET closing day
    assert calendars.session_back("ECB", date(2026, 1, 5), 3) == date(2025, 12, 31)
    assert calendars.sessions_between("ECB", date(2025, 12, 31), date(2026, 1, 5)) == (
        date(2025, 12, 31),
        date(2026, 1, 2),
        date(2026, 1, 5),
    )
