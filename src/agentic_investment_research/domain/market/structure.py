"""Market structure: swing points, market state and support/resistance zones (spec 021).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float. Every number
and tolerance comes in as `StructureParameters`, so nothing here is a business value. The
definitions are those of spec REQ-004 to REQ-010; percentages are compared by
multiplying, in the arithmetic of the indicators (research R3).
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum
from typing import Literal, get_args

from agentic_investment_research.domain.market.technicals import (
    CONTEXT,
    Bar,
    SplitEvent,
    canonical_number,
)
from agentic_investment_research.domain.market.zone_strength import (
    StrengthRule,
    Touch,
    ZoneAssessment,
    assess_zone,
)

SwingKind = Literal["high", "low"]
SwingLabel = Literal[
    "higher_high",
    "lower_high",
    "equal_high",
    "higher_low",
    "lower_low",
    "equal_low",
]
StateLabel = Literal["uptrend", "downtrend", "range", "undetermined"]
ZoneRole = Literal["support", "resistance", "at_price"]
Strength = Literal["strong"]
ResultKind = Literal["swings", "market_state", "zones"]
Status = Literal["ok", "unavailable"]

_KIND_LABELS: dict[str, tuple[SwingLabel, SwingLabel, SwingLabel]] = {
    "high": ("higher_high", "lower_high", "equal_high"),
    "low": ("higher_low", "lower_low", "equal_low"),
}


class StructureReason(StrEnum):
    """Why a structure result has no content (REQ-010). Stored as text."""

    NO_HISTORY = "no_history"
    SPLITS_PENDING = "splits_pending"
    ADJUSTMENT_OFF = "adjustment_off"
    INSUFFICIENT_HISTORY = "insufficient_history"
    MISSING_HIGH_LOW = "missing_high_low"
    INSUFFICIENT_SWINGS = "insufficient_swings"


@dataclass(frozen=True)
class StructureParameters:
    """The values of `technicals.structure` (REQ-002)."""

    min_sessions: int
    left_bars: int
    right_bars: int
    equal_tolerance_pct: Decimal
    swing_comparisons: int
    range_min_touches: int
    range_min_width_pct: Decimal
    zone_width_pct: Decimal
    zone_min_touches: int
    strong_min_touches: int
    strong_max_age_sessions: int
    # Spec 032 (REQ-002). `None` only in a row stored under the rule of spec 021: no
    # default, so a caller that forgets them fails to type-check (research R3)
    strong_min_gap_sessions: int | None
    strong_break_margin_pct: Decimal | None
    strong_rejection_sessions: int | None
    strong_rejection_min_atr: Decimal | None
    strong_atr_sessions: int | None

    def strength_rule(self) -> StrengthRule:
        """The rule of spec 032. It fails for a result of the rule of spec 021, whose
        values are `None`: such a result is read, never computed again."""
        gap, margin = self.strong_min_gap_sessions, self.strong_break_margin_pct
        sessions, atr = self.strong_rejection_sessions, self.strong_atr_sessions
        smallest = self.strong_rejection_min_atr
        if (
            gap is None
            or margin is None
            or sessions is None
            or atr is None
            or (smallest is None)
        ):
            raise ValueError("these parameters hold no values for the strength rule")
        return StrengthRule(
            min_touches=self.strong_min_touches,
            max_age_sessions=self.strong_max_age_sessions,
            min_gap_sessions=gap,
            break_margin_pct=margin,
            rejection_sessions=sessions,
            rejection_min_atr=smallest,
            atr_sessions=atr,
        )


@dataclass(frozen=True)
class SwingPoint:
    """One swing high or low. `confirmed` is the date of the last session needed to know
    it is one. The first of each kind has no label."""

    kind: SwingKind
    session: date
    price: Decimal
    confirmed: date
    label: SwingLabel | None = None

    def __post_init__(self) -> None:
        if self.kind not in _KIND_LABELS:
            raise ValueError("a swing point is a high or a low")
        if self.label is not None and self.label not in _KIND_LABELS[self.kind]:
            raise ValueError(
                "a label says how a high or low compares with its own kind"
            )
        if not self.price.is_finite() or self.price <= 0:
            raise ValueError("a price must be finite and above 0")
        if self.confirmed < self.session:
            raise ValueError("a swing point is not confirmed before its session")


@dataclass(frozen=True)
class MarketState:
    """The state, the sessions of the swings it rests on and, for a range, its band."""

    label: StateLabel
    confirmed: date | None = None
    sessions: tuple[date, ...] = ()
    top: Decimal | None = None
    bottom: Decimal | None = None

    def __post_init__(self) -> None:
        if self.label == "undetermined":
            if self.confirmed is not None or self.sessions:
                raise ValueError("an undetermined state rests on no swing")
        elif self.confirmed is None or not self.sessions:
            raise ValueError("a state has a confirmation date and its sessions")
        band = (self.top, self.bottom)
        if any((each is None) == (self.label == "range") for each in band):
            raise ValueError("a range, and only a range, has a top and a bottom")


@dataclass(frozen=True)
class PriceZone:
    """A band of swing points that lie close together. Each of them is one touch."""

    bottom: Decimal
    top: Decimal
    touches: tuple[SwingPoint, ...]
    role: ZoneRole
    confirmed: date
    strength: Strength | None = None
    # `None` only for a zone stored under the rule of spec 021, or made up by a test
    assessment: ZoneAssessment | None = None

    def __post_init__(self) -> None:
        prices = [each.price for each in self.touches]
        if not prices or (self.bottom, self.top) != (min(prices), max(prices)):
            raise ValueError("a band runs from the lowest to the highest touch")
        if self.role not in ("support", "resistance", "at_price"):
            raise ValueError("unknown role")
        if self.strength not in (None, "strong"):
            raise ValueError("a zone is strong or has no strength")
        if self.assessment is not None and (self.strength == "strong") != (
            not self.assessment.reasons
        ):
            raise ValueError("a zone is strong exactly when it has no reason not to be")


type Content = tuple[SwingPoint, ...] | MarketState | tuple[PriceZone, ...]


@dataclass(frozen=True)
class StructureResult:
    """One kind of structure: content, or the reason there is none (REQ-010). An `ok`
    result may hold no swings or no zones."""

    kind: ResultKind
    content: Content | None = None
    reason: StructureReason | None = None
    needed: int | None = None
    available: int | None = None

    def __post_init__(self) -> None:
        if (self.content is None) == (self.reason is None):
            raise ValueError("a result has content or a reason, never both")
        if self.content is not None and (
            isinstance(self.content, MarketState) != (self.kind == "market_state")
        ):
            raise ValueError("the content must fit the kind")
        short = self.reason is StructureReason.INSUFFICIENT_HISTORY
        if (self.needed is not None, self.available is not None) != (short, short):
            raise ValueError("needed and available go with a history that is too short")
        if (
            self.reason is StructureReason.INSUFFICIENT_SWINGS
            and self.kind != "market_state"
        ):
            raise ValueError("only the market state needs a number of swings")

    @property
    def status(self) -> Status:
        return "ok" if self.reason is None else "unavailable"


# Swing points (REQ-004, REQ-005)

_HUNDRED = Decimal(100)  # not a setting: percentages are of a hundred


def _more_than(difference: Decimal, percent: Decimal, reference: Decimal) -> bool:
    """Whether `difference` is above `percent` percent of `reference`. Multiplied, so
    that nothing is rounded by a division (research R3)."""
    return difference * _HUNDRED > percent * reference


def _label(
    kind: SwingKind, price: Decimal, earlier: Decimal, tolerance: Decimal
) -> SwingLabel:
    higher, lower, equal = _KIND_LABELS[kind]
    if not _more_than(abs(price - earlier), tolerance, earlier):
        return equal
    return higher if price > earlier else lower


def find_swings(
    parameters: StructureParameters, bars: Sequence[Bar]
) -> tuple[SwingPoint, ...]:
    """The swing highs and lows of `bars`, oldest first, each compared with the one of
    its kind before it. Of equal extremes inside the window, the earliest wins. Windows
    count stored bars. Every bar must have a high and a low."""
    left, right = parameters.left_bars, parameters.right_bars
    highs = [bar.high for bar in bars]
    lows = [bar.low for bar in bars]
    found: list[SwingPoint] = []
    last: dict[SwingKind, Decimal] = {}
    with localcontext(CONTEXT):
        for index in range(left, len(bars) - right):
            before = slice(index - left, index)
            after = slice(index + 1, index + right + 1)
            high, low = highs[index], lows[index]
            assert high is not None and low is not None
            points: list[tuple[SwingKind, Decimal]] = []
            if all(
                high > other for other in highs[before] if other is not None
            ) and all(high >= other for other in highs[after] if other is not None):
                points.append(("high", high))
            if all(low < other for other in lows[before] if other is not None) and all(
                low <= other for other in lows[after] if other is not None
            ):
                points.append(("low", low))
            for kind, price in points:
                earlier = last.get(kind)
                found.append(
                    SwingPoint(
                        kind=kind,
                        session=bars[index].as_of,
                        price=price,
                        confirmed=bars[index + right].as_of,
                        label=None
                        if earlier is None
                        else _label(
                            kind, price, earlier, parameters.equal_tolerance_pct
                        ),
                    )
                )
                last[kind] = price
    return tuple(found)


# The market state (REQ-006)


def _rests_on(
    label: StateLabel,
    swings: Sequence[SwingPoint],
    *,
    top: Decimal | None = None,
    bottom: Decimal | None = None,
) -> MarketState:
    return MarketState(
        label,
        confirmed=max(each.confirmed for each in swings),
        sessions=tuple(sorted({each.session for each in swings})),
        top=top,
        bottom=bottom,
    )


def _range_of(
    parameters: StructureParameters,
    highs: Sequence[SwingPoint],
    lows: Sequence[SwingPoint],
    close: Decimal,
) -> MarketState | None:
    count = parameters.range_min_touches
    tolerance = parameters.equal_tolerance_pct
    if len(highs) < count or len(lows) < count:
        return None
    newest_highs, newest_lows = highs[-count:], lows[-count:]
    for points in (newest_highs, newest_lows):
        prices = [each.price for each in points]
        if _more_than(max(prices) - min(prices), tolerance, min(prices)):
            return None
    top = max(each.price for each in newest_highs)
    bottom = min(each.price for each in newest_lows)
    if (top - bottom) * _HUNDRED < parameters.range_min_width_pct * bottom:
        return None
    if _more_than(close - top, tolerance, top) or _more_than(
        bottom - close, tolerance, bottom
    ):
        return None
    return _rests_on("range", [*newest_highs, *newest_lows], top=top, bottom=bottom)


def market_state(
    parameters: StructureParameters, swings: Sequence[SwingPoint], close: Decimal
) -> MarketState | None:
    """The first of range, uptrend, downtrend and undetermined that holds, against the
    latest close. None when there is no range and too few swing points to tell."""
    highs = [each for each in swings if each.kind == "high"]
    lows = [each for each in swings if each.kind == "low"]
    count = parameters.swing_comparisons
    tolerance = parameters.equal_tolerance_pct
    with localcontext(CONTEXT):
        found = _range_of(parameters, highs, lows, close)
        if found is not None:
            return found
        if len(highs) <= count or len(lows) <= count:
            return None
        newest_highs = {each.label for each in highs[-count:]}
        newest_lows = {each.label for each in lows[-count:]}
        rests_on = [*highs[-count - 1 :], *lows[-count - 1 :]]
        level = lows[-1].price
        if (
            newest_highs == {"higher_high"}
            and newest_lows == {"higher_low"}
            and not _more_than(level - close, tolerance, level)
        ):
            return _rests_on("uptrend", rests_on)
        level = highs[-1].price
        if (
            newest_highs == {"lower_high"}
            and newest_lows == {"lower_low"}
            and not _more_than(close - level, tolerance, level)
        ):
            return _rests_on("downtrend", rests_on)
    return MarketState("undetermined")


# Zones (REQ-007, REQ-008)


def _groups(swings: Sequence[SwingPoint], width: Decimal) -> list[list[SwingPoint]]:
    """The swing points by price, cut where the next one is more than `width` percent
    above the price that started the group. Each point is in one group."""
    found: list[list[SwingPoint]] = []
    for point in sorted(swings, key=lambda p: (p.price, p.session, p.kind)):
        start = found[-1][0].price if found else None
        if start is None or _more_than(point.price - start, width, start):
            found.append([point])
        else:
            found[-1].append(point)
    return found


def _role(close: Decimal, bottom: Decimal, top: Decimal) -> ZoneRole:
    if close > top:
        return "support"
    return "resistance" if close < bottom else "at_price"


def find_zones(
    parameters: StructureParameters,
    swings: Sequence[SwingPoint],
    bars: Sequence[Bar],
) -> tuple[PriceZone, ...]:
    """The zones of the swing points of `bars`, lowest first. Their role and strength
    are judged at the newest bar, strength by the rule of spec 032."""
    if not bars:
        return ()
    rule = parameters.strength_rule()
    close = bars[-1].close
    index = {bar.as_of: position for position, bar in enumerate(bars)}
    zones = []
    with localcontext(CONTEXT):
        for group in _groups(swings, parameters.zone_width_pct):
            if len(group) < parameters.zone_min_touches:
                continue
            touches = tuple(sorted(group, key=lambda p: (p.session, p.kind)))
            bottom, top = group[0].price, group[-1].price
            assessment = assess_zone(
                rule,
                bottom,
                top,
                [Touch(index[each.session], each.kind, each.price) for each in touches],
                bars,
            )
            confirmations = sorted(each.confirmed for each in touches)
            zones.append(
                PriceZone(
                    bottom=bottom,
                    top=top,
                    touches=touches,
                    role=_role(close, bottom, top),
                    confirmed=confirmations[parameters.zone_min_touches - 1],
                    strength=None if assessment.reasons else "strong",
                    assessment=assessment,
                )
            )
    return tuple(zones)


# The three results (REQ-009, REQ-010)

_KINDS: tuple[ResultKind, ...] = get_args(ResultKind)


def _series_reason(
    parameters: StructureParameters,
    bars: Sequence[Bar],
    *,
    splits_pending: bool,
    adjusted: bool,
) -> StructureReason | None:
    """Why the series supports no result, the first in the order of research R7."""
    if not adjusted:
        return StructureReason.ADJUSTMENT_OFF
    if splits_pending:
        return StructureReason.SPLITS_PENDING
    if not bars:
        return StructureReason.NO_HISTORY
    if len(bars) < parameters.min_sessions:
        return StructureReason.INSUFFICIENT_HISTORY
    if any(bar.high is None or bar.low is None for bar in bars):
        return StructureReason.MISSING_HIGH_LOW
    return None


def compute_structure(
    parameters: StructureParameters,
    bars: Sequence[Bar],
    *,
    splits_pending: bool,
    adjusted: bool,
) -> tuple[StructureResult, StructureResult, StructureResult]:
    """Swings, market state and zones of a series, or the reason there are none.

    `bars` are oldest first, already cut to the window and split-adjusted up to the
    as-of date, which is the newest of them: nothing after it is read (REQ-009)."""
    reason = _series_reason(
        parameters, bars, splits_pending=splits_pending, adjusted=adjusted
    )
    if reason is not None:
        short = reason is StructureReason.INSUFFICIENT_HISTORY
        swings_result, state_result, zones_result = (
            StructureResult(
                kind,
                reason=reason,
                needed=parameters.min_sessions if short else None,
                available=len(bars) if short else None,
            )
            for kind in _KINDS
        )
        return swings_result, state_result, zones_result
    swings = find_swings(parameters, bars)
    state = market_state(parameters, swings, bars[-1].close)
    return (
        StructureResult("swings", swings),
        StructureResult(
            "market_state",
            state,
            reason=None if state is not None else StructureReason.INSUFFICIENT_SWINGS,
        ),
        StructureResult("zones", find_zones(parameters, swings, bars)),
    )


# The keys that make a result stored once (research R4, R6)


def structure_series_key(
    bars: Sequence[Bar],
    splits: Sequence[SplitEvent],
    *,
    provider: str,
    adjustment: str,
) -> str:
    """A SHA-256 of the inputs of the definitions: the provider, the adjustment, the
    split events applied and the date, close, high and low of each bar. Volume is no
    input, and order does not count."""
    document = {
        "provider": provider,
        "adjustment": adjustment,
        "splits": sorted(
            [
                event.ex_date.isoformat(),
                canonical_number(event.new),
                canonical_number(event.old),
            ]
            for event in splits
        ),
        "bars": [
            [
                bar.as_of.isoformat(),
                canonical_number(bar.close),
                canonical_number(bar.high),
                canonical_number(bar.low),
            ]
            for bar in sorted(bars, key=lambda bar: bar.as_of)
        ],
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def structure_parameters_key(parameters: StructureParameters) -> str:
    """All the settings as canonical JSON: `1.0` and `1` are the same. A value that is
    `None` is left out, so a result of the rule of spec 021 keeps the key it was stored
    with (research R3)."""
    document = {
        name: canonical_number(value) if isinstance(value, Decimal) else value
        for name, value in asdict(parameters).items()
        if value is not None
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":"))
