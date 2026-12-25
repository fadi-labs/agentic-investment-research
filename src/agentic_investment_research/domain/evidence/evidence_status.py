"""The state of the filings, announcements or news of one instrument (spec 038,
data-model.md "State rule").

Plain values and pure functions. Today's settings come in as a `Standing` and the
look-back as a number. A reason is the value of a reason of the fetching rules, or the
words of the rows that have none.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from agentic_investment_research.domain.evidence.filings import (
    FeedReason,
    FilingsReason,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason


class EvidenceState(StrEnum):
    FETCHED = "fetched"
    OLD = "old"
    NOT_FETCHED = "not_fetched"
    FAILED = "failed"
    NEVER_FETCHED = "never_fetched"
    OFF = "off"
    NOT_COVERED = "not_covered"


@dataclass(frozen=True)
class Standing:
    """What today's settings allow for one instrument and kind: the source, and the
    state and reason when nothing would be sent."""

    source: str | None
    blocked: tuple[EvidenceState, str] | None = None


@dataclass(frozen=True)
class Attempt:
    """What a stored fetch attempt says."""

    state: FetchState
    reason: str | None = None


# A stored attempt with one of these says what a setting or a listing was then. Only the
# standing says what it is now
_STANDING_REASONS = frozenset(
    {
        FeedReason.DISABLED,
        FeedReason.NO_TICKER,
        FeedReason.MARKET_NOT_SERVED,
        FeedReason.NO_NEWS_SOURCE,
        FeedReason.NO_ANNOUNCEMENTS_SOURCE,
        FilingsReason.NO_CONTACT,
        FilingsReason.NO_TICKER,
        FilingsReason.NO_FILINGS_SOURCE,
        Reason.NO_API_KEY,
    }
)
_PROBLEMS = (FetchState.FAILED, FetchState.NOT_FETCHED)
_NEVER = "run import"


def is_problem(attempt: Attempt) -> bool:
    """Whether the attempt is a problem that still counts today."""
    return attempt.state in _PROBLEMS and attempt.reason not in _STANDING_REASONS


def evidence_state(
    standing: Standing,
    attempt: Attempt | None,
    last_success: date | None,
    today: date,
    max_age_days: int,
) -> tuple[EvidenceState, str | None]:
    """The state and its reason, which is none exactly for `fetched`. `attempt` is the
    latest relevant one."""
    if standing.blocked is not None:
        return standing.blocked
    if attempt is not None and is_problem(attempt):
        reason = attempt.reason or attempt.state.value
        if reason == FeedReason.PLAN_NOT_COVERED:
            return EvidenceState.NOT_COVERED, reason
        if attempt.state is FetchState.FAILED:
            return EvidenceState.FAILED, reason
        return EvidenceState.NOT_FETCHED, reason
    if last_success is None:
        return EvidenceState.NEVER_FETCHED, _NEVER
    days = (today - last_success).days
    if days > max_age_days:
        return EvidenceState.OLD, f"last fetched {days} days ago"
    return EvidenceState.FETCHED, None
