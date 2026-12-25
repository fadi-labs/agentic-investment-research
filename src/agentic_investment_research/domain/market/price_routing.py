"""Which price provider to ask next (spec 028, REQ-006, REQ-013).

One pure rule, used by the update, the history and `status`. It reads what each provider
can do now, never the clock, a budget or a setting: callers pass those as values.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from agentic_investment_research.domain.market.market_data import Reason

# The stored price from the holdings export: an entry of a list like any other, but it
# makes no request, so it is always available
HOLDINGS_EXPORT = "holdings_export"  # not a setting: a source that is not a provider

# After these a target moves on to the next provider. `unauthorised` is left out: the key
# or plan is wrong and has to be seen, not hidden by another provider
FALLBACK_REASONS: frozenset[Reason] = frozenset(Reason) - {Reason.UNAUTHORISED}


@dataclass(frozen=True)
class Availability:
    """What one provider can do for one target now."""

    provider: str
    # `NO_API_KEY`, `NO_SOURCE`, or `RATE_LIMIT` when blocked this run
    skip: Reason | None = None
    remaining: int = 0  # requests left in the current window
    # The provider's answer is current already, so it serves with no request
    cached: bool = False
    # Seconds until the next window; None when the limit cannot be waited for (a day)
    wait_seconds: float | None = None


@dataclass(frozen=True)
class Choice:
    provider: str | None
    wait_seconds: float = 0
    reason: Reason | None = None  # why there is no provider
    skipped: tuple[tuple[str, Reason], ...] = ()


def next_provider(
    routes: Sequence[str],
    availability: Mapping[str, Availability],
    wait_left: float,
    *,
    tried: Sequence[str] = (),
) -> Choice:
    """The first entry not tried that has no skip reason and either a request left or a
    wait that fits `wait_left`. With none: `rate_limit` if any entry was skipped for a
    limit, else the last skip's reason, else `no_source`."""
    skipped: list[tuple[str, Reason]] = []
    for name in routes:
        if name in tried:
            continue
        if name == HOLDINGS_EXPORT:
            return Choice(name, skipped=tuple(skipped))
        each = availability[name]
        if each.skip is not None:
            skipped.append((name, each.skip))
        elif each.cached or each.remaining > 0:
            return Choice(name, 0, skipped=tuple(skipped))
        elif each.wait_seconds is not None and each.wait_seconds <= wait_left:
            return Choice(name, each.wait_seconds, skipped=tuple(skipped))
        else:
            skipped.append((name, Reason.RATE_LIMIT))
    if any(reason is Reason.RATE_LIMIT for _, reason in skipped):
        reason = Reason.RATE_LIMIT
    else:
        reason = skipped[-1][1] if skipped else Reason.NO_SOURCE
    return Choice(None, reason=reason, skipped=tuple(skipped))


def current_source(routes: Sequence[str], as_of_by_source: Mapping[str, date]) -> str:
    """The entry with the newest stored as-of date, ties by list order; the first entry
    when none has one. Prices of a source outside the list do not count."""
    best: str | None = None
    for name in routes:
        as_of = as_of_by_source.get(name)
        if as_of is not None and (best is None or as_of > as_of_by_source[best]):
            best = name
    return best if best is not None else routes[0]
