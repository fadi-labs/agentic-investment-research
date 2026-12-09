"""The real clock, and a frozen one that tests and the demo profile can set and advance.

Both give timezone-aware times in UTC. The frozen clock keeps its instant in UTC, so
advancing it by an hour is always 3,600 seconds, across daylight-saving changes too.
"""

from datetime import UTC, datetime, timedelta


class SystemClock:
    """A `Clock` that reads the computer's clock."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """A `Clock` that stands still until it is set or advanced."""

    def __init__(self, at: datetime) -> None:
        self._at = _in_utc(at)

    def now(self) -> datetime:
        return self._at

    def set(self, at: datetime) -> None:
        self._at = _in_utc(at)

    def advance(self, by: timedelta) -> None:
        if by < timedelta(0):
            raise ValueError("a frozen clock cannot go back; use set()")
        self._at += by


def _in_utc(at: datetime) -> datetime:
    """The instant in UTC. Refuses a naive time and a local time that does not exist.

    An ambiguous local time is accepted, and its `fold` says which occurrence it is.
    """
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("the time has no timezone")
    in_utc = at.astimezone(UTC)
    # A time in a daylight-saving gap comes back as another wall time
    if in_utc.astimezone(at.tzinfo).replace(tzinfo=None) != at.replace(tzinfo=None):
        raise ValueError(
            f"{at.replace(tzinfo=None).isoformat()} does not exist in {at.tzinfo}"
        )
    return in_utc
