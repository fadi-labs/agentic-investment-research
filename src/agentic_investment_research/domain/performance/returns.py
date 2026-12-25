"""Time-weighted and money-weighted returns over the rebuilt ledger (spec 034,
data-model.md, research R5 to R8).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
Prices and rates come in as values or as functions of an instrument and a date, chosen
and judged by the application. A figure that cannot be worked out is a `Gap` with its
reason: nothing is estimated and no period is shortened. Nothing is stored.
"""

from bisect import bisect_right
from calendar import monthrange
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum

from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    LedgerEntry,
    NotAppliedReason,
    Rebuild,
    identity_key,
)

SINCE_START = "since_start"  # not a setting: the name of a period of the settings
_MONTHS = {"1m": 1, "3m": 3, "1y": 12}  # not a setting: the calendar periods
_ZERO = Decimal(0)
_ONE = Decimal(1)
_HUNDRED = Decimal(100)  # not a setting: a percentage is 100 times a ratio
_DAY = timedelta(days=1)
_YEAR_DAYS = 365  # not a setting: actual days over 365 (research R8)
_SPLIT_WINDOW_DAYS = 7  # not a setting: how far a booking may be from its ex-date (R5)
# The grid of growth factors that XIRR looks for a sign change on, 1e-6 to 1e6, and the
# halvings of the interval that has one (research R8). Facts of the solver
_DECADES = 6  # not a setting: growth factors from 1e-6 to 1e6
_STEPS_PER_DECADE = 20  # not a setting: grid steps of the solver
_HALVINGS = 100  # not a setting: bisections of the solver
_TEN = Decimal(10)  # not a setting: the base of a decade
_HALF = Decimal("0.5")  # not a setting: the middle of an interval
_MONTHS_PER_YEAR = 12  # not a setting: months in a year

# The not-applied rows that may have changed the shares held (REQ-010). An
# `unclassified` row counts only with a quantity. Every other reason affects cost only
SHARE_REASONS = frozenset(
    {
        NotAppliedReason.CORPORATE_ACTION,
        NotAppliedReason.UNCLASSIFIED,
        NotAppliedReason.INSTRUMENT_UNRESOLVED,
        NotAppliedReason.UNPAIRED_REVERSAL,
        NotAppliedReason.UNPAIRED_CANCELLATION,
        NotAppliedReason.HISTORY_INCOMPLETE,
        NotAppliedReason.QUANTITY_MISSING,
    }
)


class ReturnReason(StrEnum):
    """Why a figure is unavailable. Declared in the order of precedence (data-model.md):
    when several apply, the first here, then the earliest date."""

    PERIOD_BEFORE_START = "period_before_start"
    LEDGER_INCOMPLETE = "ledger_incomplete"
    INCOME_NOT_HELD = "income_not_held"
    SPLITS_PENDING = "splits_pending"
    PRICE_MISSING = "price_missing"
    FX_RATE_MISSING = "fx_rate_missing"
    NO_SOLUTION = "no_solution"
    NO_PORTFOLIO_VALUE = "no_portfolio_value"
    NO_BENCHMARK = "no_benchmark"
    BENCHMARK_HISTORY = "benchmark_history"


_ORDER = {reason: position for position, reason in enumerate(ReturnReason)}


@dataclass(frozen=True)
class Gap:
    """A figure that cannot be known, with what it concerns."""

    reason: ReturnReason
    on: date | None = None
    pair: str | None = None
    instrument: Identity | None = None


def first_gap(gaps: Iterable[Gap]) -> Gap:
    """The first reason in the order of precedence, then the earliest date. The rest of
    the key only makes the choice independent of the order of `gaps`."""
    return min(
        gaps,
        key=lambda g: (
            _ORDER[g.reason],
            g.on or date.max,
            identity_key(g.instrument) if g.instrument else ("~", "", ""),
            g.pair or "",
        ),
    )


def year_end(year: int) -> date:
    return date(year, _MONTHS_PER_YEAR, 31)  # not a setting: 31 December


def _months_back(end: date, months: int) -> date:
    year, month = divmod(
        end.year * _MONTHS_PER_YEAR + end.month - 1 - months, _MONTHS_PER_YEAR
    )
    month += 1
    return date(year, month, min(end.day, monthrange(year, month)[1]))


def period_start(period: str, end: date, first_move: date) -> date:
    """S, the date at whose end a period starts. `first_move` is the date of the first
    share movement of what is measured, for `since_start`."""
    if period == SINCE_START:
        return first_move - _DAY
    if period == "ytd":
        return year_end(end.year - 1)
    return _months_back(end, _MONTHS[period])


def round_return(value: Decimal) -> Decimal:
    """Half-even to two decimals, for display."""
    return round_percent(value)


# Inputs

# The value in the base currency of one share at the end of a date
type Valuer = Callable[[Identity, date], Decimal | Gap]
# An amount in the base currency, converted with the rate of the date
type Converter = Callable[[Amount, date], Decimal | Gap]
# The price return in percent of the benchmark of an exchange over S and E
type Benchmark = Callable[[str, date, date], Decimal | Gap]
# The quantity held at the end of each date it changed, oldest first
type Timeline = Sequence[tuple[date, Decimal]]


@dataclass(frozen=True)
class Flow:
    """Value moved into (`incoming`) or out of what is measured on one date, in the base
    currency. A fee is a negative flow out."""

    on: date
    incoming: bool
    amount: Decimal | Gap
    instrument: Identity | None
    source: str  # the row's `dedup_key`
    # It pays for shares that left (a sale, a redemption or shares moved out), whatever
    # the amount: a sale for nothing or less than its fee is still a return
    disposal: bool = False
    # A dividend, its tax or a fee: money that shares held earlier brought or cost
    income: bool = False


@dataclass(frozen=True)
class Blocked:
    """A row that may have changed the shares held and was not applied."""

    on: date
    instrument: Identity | None  # None: it affects the portfolio only


def quantity_on(timeline: Timeline, day: date) -> Decimal:
    found = bisect_right(timeline, day, key=lambda change: change[0])
    return timeline[found - 1][1] if found else _ZERO


def timelines(rebuilds: Sequence[Rebuild]) -> dict[Identity, Timeline]:
    """The quantity of each instrument over time, summed over the accounts."""
    dates: dict[Identity, set[date]] = {}
    for rebuilt in rebuilds:
        for instrument, states in rebuilt.position_timeline.items():
            dates.setdefault(instrument, set()).update(state.on for state in states)
    found: dict[Identity, Timeline] = {}
    for instrument in sorted(dates, key=identity_key):
        changes = []
        for day in sorted(dates[instrument]):
            total = _ZERO
            for rebuilt in rebuilds:
                state = rebuilt.position_on(instrument, day)
                if state is not None:
                    total = EXACT.add(total, state.quantity)
            changes.append((day, total))
        found[instrument] = tuple(changes)
    return found


def build_flows(
    entries: Sequence[LedgerEntry],
    rebuilt: Rebuild,
    unit_value: Valuer,
    convert: Converter,
) -> tuple[Flow, ...]:
    """The flows of one account (REQ-008, REQ-009, REQ-011, research R6).

    Cancelled rows and rows that may have changed shares and were not applied give no
    flow. Shares that the rebuild applied as arriving from or leaving to outside are
    valued at market value; those of an event, redemption, split or spin-off are no
    flow. A booked amount in the base currency is used as it is.
    """
    moves = {move.source: move for move in rebuilt.moves}
    not_applied = {
        row.source for row in rebuilt.not_applied if row.reason in SHARE_REASONS
    }
    found: list[Flow] = []
    for entry in entries:
        row = entry.row
        key = row.dedup_key
        if (
            row.trade_date > rebuilt.until
            or key in rebuilt.cash_only
            or key in not_applied
        ):
            continue
        on = row.trade_date
        incoming = False
        amount = row.amount
        match row.type:
            case TransactionType.BUY:
                incoming = True
                amount = Amount(EXACT.minus(row.amount.value), row.amount.currency)
            case TransactionType.SELL | TransactionType.FEE:
                pass
            case TransactionType.DIVIDEND:
                on = row.booking_date or on
            case TransactionType.TAX_WITHHELD:
                # Tax with no instrument field is tax on interest, which is no return
                if entry.instrument is None and entry.unresolved is None:
                    continue
                on = row.booking_date or on
            case TransactionType.CORPORATE_ACTION:
                # One that is applied and has cash is a redemption payment
                if row.amount.value == 0:
                    continue
            case TransactionType.TRANSFER_IN | TransactionType.TRANSFER_OUT:
                move = moves.get(key)
                if move is None:
                    continue
                unit = unit_value(move.instrument, move.on)
                value = (
                    unit
                    if isinstance(unit, Gap)
                    else EXACT.multiply(unit, move.quantity)
                )
                found.append(
                    Flow(
                        move.on,
                        move.incoming,
                        value,
                        move.instrument,
                        key,
                        disposal=not move.incoming,
                    )
                )
                continue
            case _:
                continue
        # A corporate action that is left here paid cash for a redemption
        disposal = row.type in (TransactionType.SELL, TransactionType.CORPORATE_ACTION)
        income = row.type in (
            TransactionType.DIVIDEND,
            TransactionType.TAX_WITHHELD,
            TransactionType.FEE,
        )
        value = convert(amount, on)
        found.append(Flow(on, incoming, value, entry.instrument, key, disposal, income))
    return tuple(sorted(found, key=lambda f: (f.on, f.source)))


def ledger_gaps(
    entries: Sequence[LedgerEntry], rebuilt: Rebuild
) -> tuple[Blocked, ...]:
    """The rows of REQ-010."""
    by_key = {entry.row.dedup_key: entry for entry in entries}
    found = []
    for row in rebuilt.not_applied:
        if row.reason not in SHARE_REASONS:
            continue
        entry = by_key[row.source]
        if row.reason is NotAppliedReason.UNCLASSIFIED and entry.row.quantity is None:
            continue
        found.append(Blocked(row.trade_date, entry.instrument))
    return tuple(found)


def splits_pending(
    events: Iterable[SplitEvent],
    changes: Iterable[date],
    timeline: Timeline,
    on: date,
    newest: date | None = None,
) -> bool:
    """Whether on `on` the quantity and the price are on different share bases
    (research R5).

    `changes` are the dates of the ledger's share changes of the instrument (`split`
    rows and corporate events). A split is matched to the nearest one within 7 days of
    its ex-date; the days between the two are pending. With none, every date from the
    ex-date is, while the shares held before it are still held.

    A change with no listed split within 7 days of it may still be a split that the
    list lacks: from its date on every price may be on the old basis while `newest`,
    the date of the instrument's newest stored price, is before it, when shares of the
    instrument were held before it.
    """
    events = tuple(events)
    free = sorted(set(changes))
    if newest is not None and any(
        newest < change <= on
        and quantity_on(timeline, change - _DAY) > 0
        and all(abs((change - e.ex_date).days) > _SPLIT_WINDOW_DAYS for e in events)
        for change in free
    ):
        return True
    for event in sorted(events, key=lambda e: e.ex_date):
        ex = event.ex_date
        near = [c for c in free if abs((c - ex).days) <= _SPLIT_WINDOW_DAYS]
        if near:
            booked = min(near, key=lambda c: (abs((c - ex).days), c))
            free.remove(booked)
            if min(ex, booked) <= on < max(ex, booked):
                return True
        elif (
            on >= ex
            and quantity_on(timeline, ex - _DAY) > 0
            and quantity_on(timeline, on) > 0
            and all(quantity > 0 for day, quantity in timeline if ex <= day <= on)
        ):
            return True
    return False


def price_return(start: Decimal | Gap, end: Decimal | Gap) -> Decimal | Gap:
    """The change in percent from one value in the base currency to another."""
    gaps = [each for each in (start, end) if isinstance(each, Gap)]
    if gaps:
        return first_gap(gaps)
    assert isinstance(start, Decimal) and isinstance(end, Decimal)
    with localcontext(CONTEXT):
        return (end / start - _ONE) * _HUNDRED


@dataclass(frozen=True)
class ReturnsInput:
    on: date  # the valuation date E
    periods: tuple[str, ...]
    timelines: Mapping[Identity, Timeline]
    flows: tuple[Flow, ...]
    blocked: tuple[Blocked, ...]
    unit_value: Valuer
    benchmark: Benchmark
    benchmark_markets: Collection[str]  # the exchanges with a benchmark set


# Results


@dataclass(frozen=True)
class Xirr:
    value: Decimal  # in percent
    per_year: bool  # else the return for the period


@dataclass(frozen=True)
class BenchmarkReturn:
    exchange: str | None  # None when no exchange held has one
    value: Decimal | Gap
    difference: Decimal | None  # percentage points, when both figures exist


@dataclass(frozen=True)
class PeriodReturn:
    instrument: Identity | None  # None for the portfolio
    period: str
    start: date
    end: date
    twr: Decimal | Gap  # in percent
    xirr: Xirr | Gap | None  # the portfolio's only
    partial: bool  # a holding not held all of the period
    benchmarks: tuple[BenchmarkReturn, ...]


@dataclass(frozen=True)
class PeriodBlock:
    period: str
    start: date
    end: date
    portfolio: PeriodReturn
    holdings: tuple[PeriodReturn, ...]  # each listing held at E


@dataclass(frozen=True)
class _Chain:
    twr: Decimal | Gap
    start_value: Decimal = _ZERO
    end_value: Decimal = _ZERO
    flows: tuple[Flow, ...] = ()


def _held(data: ReturnsInput, members: Sequence[Identity], day: date) -> bool:
    return any(quantity_on(data.timelines[i], day) > 0 for i in members)


def _period_flows(
    data: ReturnsInput,
    members: Sequence[Identity],
    flows: Sequence[Flow],
    start: date,
) -> tuple[Flow, ...] | date:
    """The flows of the period, a dividend or fee paid on a day with nothing to earn it
    on moved to the last day before it that had (REQ-008). A day has something when
    shares were held at the end of the day before, or arrived that day. When that day is
    not in the period, the date of the first such payment comes back instead."""
    arrived = {flow.on for flow in flows if flow.incoming}

    def earns(day: date) -> bool:
        return day in arrived or _held(data, members, day - _DAY)

    days = arrived | {day for i in members for day, _ in data.timelines[i]}
    found: list[Flow] = []
    left_out: list[date] = []
    for flow in flows:
        if not start < flow.on <= data.on:
            continue
        if flow.income and not earns(flow.on):
            last = max((d for d in days if d < flow.on and earns(d)), default=None)
            if last is not None and last <= start:
                left_out.append(flow.on)
                continue
            if last is not None:
                flow = replace(flow, on=last)
        found.append(flow)
    return min(left_out) if left_out else tuple(found)


def _chain(
    data: ReturnsInput,
    members: Sequence[Identity],
    flows: Sequence[Flow],
    start: date,
) -> _Chain:
    """The daily returns chained (research R7). Days without flows telescope, so values
    are needed only at S, E, each flow date and the day before it, and where shares
    arrive or leave with no flow."""
    end = data.on
    dates = {start, end}
    for flow in flows:
        dates.update((flow.on, max(flow.on - _DAY, start)))
    skipped: set[date] = set()
    changes = {
        day for i in members for day, _ in data.timelines[i] if start < day <= end
    }
    for day in changes:
        now_held = _held(data, members, day)
        if now_held == _held(data, members, day - _DAY):
            continue
        on_day = [f for f in flows if f.on == day]
        if now_held and not any(f.incoming for f in on_day):
            dates.update((day - _DAY, day))
        elif not now_held and not any(f.disposal for f in on_day):
            # They left with no money: that is no return
            dates.update((day - _DAY, day))
            skipped.add(day)

    gaps: list[Gap] = []
    values: dict[date, Decimal] = {}
    for day in sorted(dates):
        total = _ZERO
        for instrument in members:
            quantity = quantity_on(data.timelines[instrument], day)
            if quantity <= 0:
                continue
            unit = data.unit_value(instrument, day)
            if isinstance(unit, Gap):
                gaps.append(replace(unit, instrument=instrument))
            else:
                total = EXACT.add(total, EXACT.multiply(unit, quantity))
        values[day] = total
    into: dict[date, Decimal] = {}
    out: dict[date, Decimal] = {}
    for flow in flows:
        if isinstance(flow.amount, Gap):
            gaps.append(replace(flow.amount, instrument=flow.instrument))
            continue
        side = into if flow.incoming else out
        side[flow.on] = EXACT.add(side.get(flow.on, _ZERO), flow.amount)
    if gaps:
        return _Chain(first_gap(gaps))

    ordered = sorted(dates)
    factor = _ONE
    counted = False
    with localcontext(CONTEXT):
        for previous, day in zip(ordered, ordered[1:], strict=False):
            below = values[previous] + into.get(day, _ZERO)
            paid = out.get(day, _ZERO)
            if below == 0 or (day in skipped and not paid):
                continue
            # A dividend or fee of a day whose shares left with no money still counts,
            # on the value they had
            value = values[previous] + into.get(day, _ZERO)
            if day not in skipped:
                value = values[day]
            factor *= (value + paid) / below
            counted = True
        twr = (factor - _ONE) * _HUNDRED
    if not counted:
        return _Chain(Gap(ReturnReason.NO_PORTFOLIO_VALUE))
    return _Chain(twr, values[start], values[end], tuple(flows))


def _growth_sum(cash: Sequence[tuple[Decimal, Decimal]], log_growth: Decimal) -> int:
    """The sign of the future value at E of the cash flows at a growth factor over the
    span. Each cash flow is (the share of the span it has left, the amount)."""
    total = _ZERO
    for share, amount in cash:
        total += amount * (share * log_growth).exp()
    return (total > 0) - (total < 0)


def money_weighted(cash: Iterable[tuple[date, Decimal]], end: date) -> Xirr | Gap:
    """The rate at which the cash flows balance (research R8), from the investor's side:
    paid in is negative, received and the value at E positive."""
    none = Gap(ReturnReason.NO_SOLUTION)
    by_date: dict[date, Decimal] = {}
    for day, amount in cash:
        by_date[day] = EXACT.add(by_date.get(day, _ZERO), amount)
    found = [(day, amount) for day, amount in sorted(by_date.items()) if amount]
    if not found:
        return none
    span = (end - found[0][0]).days
    if span <= 0:
        return none
    with localcontext(CONTEXT):
        weighted = [(Decimal((end - day).days) / span, a) for day, a in found]
        step = _TEN.ln() / _STEPS_PER_DECADE
        half = _DECADES * _STEPS_PER_DECADE
        grid = [step * k for k in range(-half, half + 1)]
        signs = [_growth_sum(weighted, each) for each in grid]
        roots = [(g, g) for g, sign in zip(grid, signs, strict=True) if sign == 0]
        roots += [
            (grid[k], grid[k + 1])
            for k in range(len(grid) - 1)
            if signs[k] * signs[k + 1] < 0
        ]
        if len(roots) != 1:
            return none
        low, high = roots[0]
        if low != high:
            below = _growth_sum(weighted, low)
            for _ in range(_HALVINGS):
                middle = (low + high) * _HALF
                sign = _growth_sum(weighted, middle)
                if sign == 0:
                    low = high = middle
                    break
                if sign == below:
                    low = middle
                else:
                    high = middle
        log_growth = (low + high) * _HALF
        per_year = span >= _YEAR_DAYS
        if per_year:
            log_growth = log_growth * _YEAR_DAYS / span
        return Xirr((log_growth.exp() - _ONE) * _HUNDRED, per_year)


def _xirr(chain: _Chain, start: date, end: date) -> Xirr | Gap:
    if isinstance(chain.twr, Gap):
        return chain.twr
    cash = [(start, EXACT.minus(chain.start_value)), (end, chain.end_value)]
    for flow in chain.flows:
        assert isinstance(flow.amount, Decimal)
        cash.append(
            (flow.on, EXACT.minus(flow.amount) if flow.incoming else flow.amount)
        )
    return money_weighted(cash, end)


def _refused(
    data: ReturnsInput,
    period: str,
    start: date,
    first_move: date,
    instrument: Identity | None,
) -> Gap | None:
    """The reasons that stand before any price is read."""
    if period != SINCE_START and first_move > start:
        return Gap(ReturnReason.PERIOD_BEFORE_START)
    rows = [
        row.on
        for row in data.blocked
        # A row before the period too: the quantity may stay wrong (REQ-010)
        if row.on <= data.on and (instrument is None or row.instrument == instrument)
    ]
    if rows:
        return Gap(ReturnReason.LEDGER_INCOMPLETE, min(rows), instrument=instrument)
    return None


def _compared(
    data: ReturnsInput, exchange: str | None, start: date, twr: Decimal | Gap
) -> BenchmarkReturn:
    if exchange is None or exchange not in data.benchmark_markets:
        return BenchmarkReturn(exchange, Gap(ReturnReason.NO_BENCHMARK), None)
    value = data.benchmark(exchange, start, data.on)
    difference = None
    if isinstance(value, Decimal) and isinstance(twr, Decimal):
        difference = CONTEXT.subtract(twr, value)
    return BenchmarkReturn(exchange, value, difference)


def _portfolio(data: ReturnsInput, period: str, first_move: date) -> PeriodReturn:
    start = period_start(period, data.on, first_move)
    members = sorted(data.timelines, key=identity_key)
    refused = _refused(data, period, start, first_move, None)
    if refused is None:
        flows = _period_flows(data, members, data.flows, start)
        if isinstance(flows, date):
            chain = _Chain(Gap(ReturnReason.INCOME_NOT_HELD, flows))
        else:
            chain = _chain(data, members, flows, start)
    else:
        chain = _Chain(refused)
    exchanges = sorted(
        {
            i.mic
            for i in members
            if i.mic is not None
            and i.mic in data.benchmark_markets
            and (
                quantity_on(data.timelines[i], start) > 0
                or any(
                    quantity > 0
                    for day, quantity in data.timelines[i]
                    if start < day <= data.on
                )
            )
        }
    )
    benchmarks = tuple(
        _compared(data, exchange, start, chain.twr) for exchange in exchanges
    ) or (_compared(data, None, start, chain.twr),)
    return PeriodReturn(
        None,
        period,
        start,
        data.on,
        chain.twr,
        _xirr(chain, start, data.on),
        False,
        benchmarks,
    )


def _holding(data: ReturnsInput, period: str, instrument: Identity) -> PeriodReturn:
    timeline = data.timelines[instrument]
    first_move = timeline[0][0]
    start = period_start(period, data.on, first_move)
    refused = _refused(data, period, start, first_move, instrument)
    twr: Decimal | Gap
    if refused is None:
        own = [f for f in data.flows if f.instrument == instrument]
        flows = _period_flows(data, [instrument], own, start)
        if isinstance(flows, date):
            twr = Gap(ReturnReason.INCOME_NOT_HELD, flows, instrument=instrument)
        else:
            twr = _chain(data, [instrument], flows, start).twr
    else:
        twr = refused
    since = max(start, first_move)
    partial = quantity_on(timeline, since) <= 0 or any(
        quantity <= 0 for day, quantity in timeline if since < day <= data.on
    )
    return PeriodReturn(
        instrument,
        period,
        start,
        data.on,
        twr,
        None,
        partial and refused is None,
        (_compared(data, instrument.mic, start, twr),),
    )


def compute_returns(data: ReturnsInput) -> tuple[PeriodBlock, ...]:
    """Each configured period for the portfolio and for each listing held at E. Empty
    when no share ever moved: there is nothing to measure."""
    moved = [timeline[0][0] for timeline in data.timelines.values() if timeline]
    if not moved:
        return ()
    held = sorted(
        (i for i, t in data.timelines.items() if quantity_on(t, data.on) > 0),
        key=identity_key,
    )
    blocks = []
    for period in data.periods:
        portfolio = _portfolio(data, period, min(moved))
        blocks.append(
            PeriodBlock(
                period,
                portfolio.start,
                data.on,
                portfolio,
                tuple(_holding(data, period, i) for i in held),
            )
        )
    return tuple(blocks)
