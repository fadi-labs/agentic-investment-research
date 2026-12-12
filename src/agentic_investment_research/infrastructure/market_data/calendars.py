"""The market calendars: the `exchange-calendars` library and our own ECB calendar.

The library is imported when a calendar is first used, because it loads pandas and
numpy, and commands that need no calendar should not wait for it (research R3). Even
checking a name needs no import: the pinned library's names are listed here. The ECB
calendar is ours, because the library has none: the TARGET closing days are fixed and
published (research R4).
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

ECB = "ECB"  # not a setting: the name of the calendar that we write ourselves
_ECB_ZONE = ZoneInfo("Europe/Berlin")  # not a setting: where the ECB publishes
_ECB_CLOSE = time(16, 0)  # not a setting: when the ECB publishes its reference rates
# The library builds the sessions of a range of years once. Dates outside it are no
# sessions
_FIRST_YEAR = 2005  # not a setting: the range of the library's calendars
_LAST_YEAR = 2045  # not a setting
_SATURDAY = 5  # not a setting: `date.weekday()` of the first day off
# The names of the pinned library, so that checking a name does not import it. A test
# compares them with the library's own list
_LIBRARY_CALENDARS = frozenset(
    {
        "24/5",
        "24/7",
        "AIXK",
        "ARCX",
        "ASEX",
        "ASX",
        "BATS",
        "BMF",
        "BSE",
        "BVB",
        "BVMF",
        "CBOT",
        "CFE",
        "CME",
        "CMES",
        "COMEX",
        "FWB",
        "HKEX",
        "ICE",
        "ICEUS",
        "IEPA",
        "JKT",
        "JPX",
        "LSE",
        "LUXSE",
        "NASDAQ",
        "NYFE",
        "NYMEX",
        "NYSE",
        "OOTC",
        "OSE",
        "SIX",
        "SSE",
        "TASE",
        "TSX",
        "XAMS",
        "XASE",
        "XASX",
        "XBDA",
        "XBEL",
        "XBKK",
        "XBOG",
        "XBOM",
        "XBRA",
        "XBRU",
        "XBSE",
        "XBUD",
        "XBUE",
        "XCBF",
        "XCSE",
        "XCYS",
        "XDFM",
        "XDUB",
        "XDUS",
        "XEEE",
        "XETR",
        "XEUR",
        "XFRA",
        "XHAM",
        "XHEL",
        "XHKG",
        "XICE",
        "XIDX",
        "XIST",
        "XJSE",
        "XKAR",
        "XKLS",
        "XKRX",
        "XLIM",
        "XLIS",
        "XLIT",
        "XLJU",
        "XLON",
        "XLUX",
        "XMAD",
        "XMEX",
        "XMIL",
        "XMOS",
        "XNAS",
        "XNYS",
        "XNZE",
        "XOSL",
        "XPAR",
        "XPHS",
        "XPRA",
        "XRIS",
        "XSAU",
        "XSES",
        "XSGO",
        "XSHG",
        "XSTO",
        "XSTU",
        "XSWX",
        "XTAE",
        "XTAI",
        "XTAL",
        "XTKS",
        "XTSE",
        "XTSX",
        "XWAR",
        "XWBO",
        "XZAG",
        "us_futures",
    }
)  # not a setting: the names of exchange-calendars 4.13.4, aliases included


def _easter(year: int) -> date:
    """Easter Sunday by the anonymous Gregorian computus."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _target_closed(day: date) -> bool:
    """The closing days of TARGET: 1 January, Good Friday, Easter Monday, 1 May,
    25 and 26 December."""
    easter = _easter(day.year)
    return (day.month, day.day) in {(1, 1), (5, 1), (12, 25), (12, 26)} or day in {
        easter - timedelta(days=2),
        easter + timedelta(days=1),
    }


def _ecb_session(day: date) -> bool:
    return day.weekday() < _SATURDAY and not _target_closed(day)


def _ecb_close(day: date) -> datetime:
    return datetime.combine(day, _ECB_CLOSE, tzinfo=_ECB_ZONE).astimezone(UTC)


class ExchangeCalendars:
    """A `MarketCalendars`."""

    def __init__(self) -> None:
        self._loaded: dict[str, Any] = {}

    def known(self, name: str) -> bool:
        return name == ECB or name in _LIBRARY_CALENDARS

    def is_session(self, name: str, day: date) -> bool:
        if name == ECB:
            return _ecb_session(day)
        import pandas

        calendar = self._calendar(name)
        stamp = pandas.Timestamp(day)
        if not calendar.first_session <= stamp <= calendar.last_session:
            return False
        return bool(calendar.is_session(stamp))

    def close(self, name: str, day: date) -> datetime | None:
        if not self.is_session(name, day):
            return None
        if name == ECB:
            return _ecb_close(day)
        import pandas

        close: Any = self._calendar(name).session_close(pandas.Timestamp(day))
        result: datetime = close.to_pydatetime().astimezone(UTC)
        return result

    def closes_between(
        self, name: str, after: datetime, until: datetime
    ) -> tuple[datetime, ...]:
        # A session's close is on its own date in UTC, so a day on each side is enough
        first = (after - timedelta(days=1)).date()
        last = (until + timedelta(days=1)).date()
        closes = (self.close(name, day) for day in _days(first, last))
        return tuple(
            close for close in closes if close is not None and after < close <= until
        )

    def today(self, name: str, now: datetime) -> date:
        zone = _ECB_ZONE if name == ECB else self._calendar(name).tz
        return now.astimezone(zone).date()

    def session_back(self, name: str, last: date, count: int) -> date | None:
        if count < 1:
            raise ValueError("count must be at least 1")
        if name == ECB:
            return self._ecb_session_back(last, count)
        import pandas

        calendar = self._calendar(name)
        stamp = pandas.Timestamp(last)
        if stamp < calendar.first_session:
            return None
        stamp = min(stamp, calendar.last_session)
        session = calendar.date_to_session(stamp, direction="previous")
        try:
            found: Any = calendar.session_offset(session, -(count - 1))
        except ValueError:  # the calendar's data does not reach back that far
            return None
        result: date = found.date()
        return result

    def sessions_between(self, name: str, first: date, last: date) -> tuple[date, ...]:
        if last < first:
            return ()
        if name == ECB:
            return tuple(day for day in _days(first, last) if _ecb_session(day))
        import pandas

        calendar = self._calendar(name)
        start = max(pandas.Timestamp(first), calendar.first_session)
        end = min(pandas.Timestamp(last), calendar.last_session)
        if end < start:
            return ()
        found: Any = calendar.sessions_in_range(start, end)
        return tuple(stamp.date() for stamp in found)

    @staticmethod
    def _ecb_session_back(last: date, count: int) -> date | None:
        day, found = last, 0
        while day >= date(_FIRST_YEAR, 1, 1):
            if _ecb_session(day):
                found += 1
                if found == count:
                    return day
            day -= timedelta(days=1)
        return None

    def _calendar(self, name: str) -> Any:
        found = self._loaded.get(name)
        if found is None:
            import exchange_calendars
            import pandas

            found = self._loaded[name] = exchange_calendars.get_calendar(
                name,
                start=pandas.Timestamp(year=_FIRST_YEAR, month=1, day=1),
                end=pandas.Timestamp(year=_LAST_YEAR, month=12, day=31),
            )
        return found


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]
