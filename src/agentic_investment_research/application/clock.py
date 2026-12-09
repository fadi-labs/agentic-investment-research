"""The source of the current time. Code is given a clock and never reads the time itself.

The clock gives UTC. A local date comes from a named timezone, which the caller passes
in from the settings (`markets.timezone`).
"""

from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time, timezone-aware, in UTC."""
        ...


def local_date(clock: Clock, zone: ZoneInfo) -> date:
    """Today's date in the zone, at the clock's current time."""
    return clock.now().astimezone(zone).date()
