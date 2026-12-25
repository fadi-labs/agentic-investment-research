"""Zone strength: independent touches, breaks and rejection (spec 032).

Plain values and one pure function on `Decimal`: no I/O, no clock, no float. Every number
comes in as a `StrengthRule`. A zone is strong only when all four conditions of REQ-006
hold, and a zone that is not strong carries its reasons (REQ-007). Percentages are
compared by multiplying, and a rejection is one division (research R2).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum
from statistics import median
from typing import Literal

from agentic_investment_research.domain.market.technicals import (
    CONTEXT,
    Bar,
    true_range,
)

TouchKind = Literal["high", "low"]

_HUNDRED = Decimal(100)  # not a setting: percentages are of a hundred


class StrengthReason(StrEnum):
    """Why a zone is not strong, in the order of REQ-007. Stored as text."""

    TOO_FEW_TOUCHES = "too_few_touches"
    TOO_OLD = "too_old"
    REJECTION_UNKNOWN = "rejection_unknown"
    WEAK_REJECTION = "weak_rejection"


_ORDER = {reason: place for place, reason in enumerate(StrengthReason)}


@dataclass(frozen=True)
class StrengthRule:
    """The values of `technicals.structure.zones.strong` (REQ-002)."""

    min_touches: int
    max_age_sessions: int
    min_gap_sessions: int
    break_margin_pct: Decimal
    rejection_sessions: int
    rejection_min_atr: Decimal
    atr_sessions: int

    def __post_init__(self) -> None:
        counts = (
            self.min_touches,
            self.min_gap_sessions,
            self.rejection_sessions,
            self.atr_sessions,
        )
        if any(count < 1 for count in counts) or self.max_age_sessions < 0:
            raise ValueError("a session count must be 1 or more")
        if not self.break_margin_pct.is_finite() or self.break_margin_pct < 0:
            raise ValueError("a break margin must be 0 or more")
        if not self.rejection_min_atr.is_finite() or self.rejection_min_atr <= 0:
            raise ValueError("the smallest rejection must be above 0")


@dataclass(frozen=True)
class Touch:
    """One swing point of a zone: the index of its bar, its kind and its price."""

    position: int
    kind: TouchKind
    price: Decimal


@dataclass(frozen=True)
class CountedTouch:
    """A touch that counts (REQ-004). `rejection` is `None` while it is unknown."""

    session: date
    rejection: Decimal | None = None

    def __post_init__(self) -> None:
        if self.rejection is not None and not self.rejection.is_finite():
            raise ValueError("a rejection must be finite")


@dataclass(frozen=True)
class ZoneAssessment:
    """The result of judging one zone (REQ-006, REQ-007)."""

    last_break: date | None
    counted: tuple[CountedTouch, ...]
    typical_rejection: Decimal | None
    reasons: tuple[StrengthReason, ...]

    def __post_init__(self) -> None:
        places = [_ORDER[reason] for reason in self.reasons]
        if places != sorted(set(places)):
            raise ValueError("reasons are unique and in the order of the rule")
        if StrengthReason.REJECTION_UNKNOWN in self.reasons and {
            StrengthReason.TOO_FEW_TOUCHES,
            StrengthReason.WEAK_REJECTION,
        } & set(self.reasons):
            raise ValueError(
                "an unknown rejection comes with no other rejection reason"
            )
        if (
            StrengthReason.WEAK_REJECTION in self.reasons
            and self.typical_rejection is None
        ):
            raise ValueError("a weak rejection needs a typical rejection")
        if (
            self.typical_rejection is not None
            and not self.typical_rejection.is_finite()
        ):
            raise ValueError("a rejection must be finite")
        sessions = [each.session for each in self.counted]
        if sessions != sorted(set(sessions)):
            raise ValueError("counted touches are in session order, each once")
        if self.last_break is not None and any(
            session <= self.last_break for session in sessions
        ):
            raise ValueError("no counted touch is on or before the last break")

    @property
    def strong(self) -> bool:
        return not self.reasons


def _beyond(close: Decimal, edge: Decimal, percent: Decimal, *, above: bool) -> bool:
    """Whether `close` is more than `percent` percent of `edge` past it. Multiplied, so
    that nothing is rounded by a division."""
    distance = close - edge if above else edge - close
    return distance * _HUNDRED > percent * edge


def _last_break(
    rule: StrengthRule,
    bottom: Decimal,
    top: Decimal,
    first: Touch,
    bars: Sequence[Bar],
) -> int | None:
    """The index of the last session whose close is beyond the zone on the side it was
    not on (REQ-003). The side starts at the first touch."""
    above = first.kind == "low"
    found = None
    for position in range(first.position + 1, len(bars)):
        close = bars[position].close
        if above and _beyond(close, bottom, rule.break_margin_pct, above=False):
            above, found = False, position
        elif not above and _beyond(close, top, rule.break_margin_pct, above=True):
            above, found = True, position
    return found


def _rejection(rule: StrengthRule, touch: Touch, bars: Sequence[Bar]) -> Decimal | None:
    """The move away from `touch` in ATRs, or `None` when it is not known (REQ-005)."""
    ahead = bars[touch.position + 1 : touch.position + 1 + rule.rejection_sessions]
    first_range = touch.position - rule.atr_sessions
    if len(ahead) < rule.rejection_sessions or first_range < 1:
        return None
    ranges = []
    for position in range(first_range, touch.position):
        bar = bars[position]
        if bar.high is None or bar.low is None:
            return None
        ranges.append(true_range(bars[position - 1], bar))
    closes = [bar.close for bar in ahead]
    with localcontext(CONTEXT):
        total = sum(ranges, Decimal(0))
        if total == 0:
            return None
        move = (
            max(closes) - touch.price
            if touch.kind == "low"
            else touch.price - min(closes)
        )
        return move * rule.atr_sessions / total


def _median(values: Sequence[Decimal]) -> Decimal:
    """The middle value, or the mean of the middle two of an even count."""
    with localcontext(CONTEXT):
        return median(values)


def assess_zone(
    rule: StrengthRule,
    bottom: Decimal,
    top: Decimal,
    touches: Sequence[Touch],
    bars: Sequence[Bar],
) -> ZoneAssessment:
    """Judge one zone against the bars it was found in, oldest first; the newest is the
    as-of session. Nothing after it is read (REQ-001). `touches` may come in any order:
    a copy is ordered by session, a low before a high in the same one."""
    if not touches:
        raise ValueError("a zone has at least one touch")
    ordered = sorted(touches, key=lambda touch: (touch.position, touch.kind != "low"))
    with localcontext(CONTEXT):
        broken = _last_break(rule, bottom, top, ordered[0], bars)
    since = [touch for touch in ordered if broken is None or touch.position > broken]
    counted: list[Touch] = []
    for touch in since:
        if (
            not counted
            or touch.position - counted[-1].position >= rule.min_gap_sessions
        ):
            counted.append(touch)
    rejections = [_rejection(rule, touch, bars) for touch in counted]
    known = [each for each in rejections if each is not None]
    enough = len(counted) >= rule.min_touches
    measured = len(known) >= rule.min_touches
    typical = _median(known) if measured else None
    reasons: list[StrengthReason] = []
    if not enough:
        reasons.append(StrengthReason.TOO_FEW_TOUCHES)
    if since and len(bars) - 1 - since[-1].position > rule.max_age_sessions:
        reasons.append(StrengthReason.TOO_OLD)
    if enough and not measured:
        reasons.append(StrengthReason.REJECTION_UNKNOWN)
    if typical is not None and typical < rule.rejection_min_atr:
        reasons.append(StrengthReason.WEAK_REJECTION)
    return ZoneAssessment(
        last_break=None if broken is None else bars[broken].as_of,
        counted=tuple(
            CountedTouch(bars[touch.position].as_of, rejection)
            for touch, rejection in zip(counted, rejections, strict=True)
        ),
        typical_rejection=typical,
        reasons=tuple(reasons),
    )
