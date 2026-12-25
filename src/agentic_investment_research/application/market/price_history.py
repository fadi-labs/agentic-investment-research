"""Price history and indicators: the store port, the history pass and the indicator step
(spec 013, research R4 and R10).

Logs hold counts, provider names, states, reasons and durations: never a name, ISIN,
symbol, price, volume, split ratio or indicator value (REQ-021).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    FetchAttempt,
    HistorySummary,
    IndicatorSummary,
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    ProviderDescriptor,
    build_targets,
    closed_day,
    failure_wait_ends,
    first_session,
    latest_session,
    subject_of_instrument,
)
from agentic_investment_research.application.market.market_fetch import FetchRun
from agentic_investment_research.application.progress import Step
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Group,
    PricePoint,
    Reason,
    Target,
)
from agentic_investment_research.domain.market.technicals import (
    Bar,
    HistoryState,
    IndicatorResult,
    SplitEvent,
    compute_indicators,
    history_state,
    result_keys,
    series_key,
    split_adjust,
)


@dataclass(frozen=True)
class StoredHistory:
    """The state of the history of one instrument at one source (data-model.md,
    `price_histories`)."""

    instrument_id: int
    source: str
    state: HistoryState
    reason: Reason | None
    oldest: date | None
    newest: date | None
    sessions: int
    asked_from: date | None  # `first` of the last successful window answer
    split_list_id: int | None  # the newest list
    splits_checked_at: datetime | None  # the last successful split list answer
    updated_at: datetime


@dataclass(frozen=True)
class SplitList:
    """One stored version of the split list of an instrument at a source."""

    id: int
    instrument_id: int
    source: str
    retrieved_at: datetime
    events: tuple[SplitEvent, ...]


@dataclass(frozen=True)
class IndicatorRow:
    """One indicator value to store, with the series it came from (data-model.md,
    `indicator_values`). `source_series` holds only text, dates and ids."""

    instrument_id: int
    as_of: date
    result: IndicatorResult
    source_series: Mapping[str, Any]
    series_key: str
    computed_at: datetime


class PriceHistoryStore(Protocol):
    def history_states(self) -> dict[tuple[int, str], StoredHistory]:
        """Every stored history state, by instrument and source."""
        ...

    def save_history_state(self, state: StoredHistory) -> None:
        """Insert or replace the state of the instrument and source."""
        ...

    def add_split_list(
        self,
        instrument_id: int,
        source: str,
        events: Sequence[SplitEvent],
        retrieved_at: datetime,
    ) -> int:
        """Store the list unless the same events are stored for the instrument and
        source. The id of the list, new or existing. Lists are never changed."""
        ...

    def split_list(self, list_id: int) -> SplitList | None: ...

    def add_indicator_values(self, rows: Sequence[IndicatorRow]) -> int:
        """Store the values that are not stored yet (same instrument, as-of date, name,
        component, parameters and series key). How many were new. Never changes a row."""
        ...

    def current_indicators(self, *, adjusted: bool) -> tuple[IndicatorRow, ...]:
        """For each instrument, name, component and parameters, among the values whose
        `source_series.adjustment` matches `adjusted` (`none` when off, `split` or
        `pending` when on), the one with the newest as-of date, then the latest computed
        (REQ-016). Older values are kept."""
        ...


def subject_of_history(instrument_id: int) -> str:
    """The subject of the attempts of a history-only request."""
    return f"history:{instrument_id}"


def subject_of_splits(instrument_id: int) -> str:
    """The subject of the attempts of a split list request."""
    return f"splits:{instrument_id}"


def _latest(*attempts: FetchAttempt | None) -> FetchAttempt | None:
    """The newest attempt. On a tie the later argument."""
    found: FetchAttempt | None = None
    for each in attempts:
        if each is not None and (
            found is None or each.attempted_at >= found.attempted_at
        ):
            found = each
    return found


def _no_source(run: FetchRun, target: Target) -> StoredHistory:
    return StoredHistory(
        instrument_id=target.instrument_id,
        source=target.source,
        state=HistoryState.NO_SOURCE,
        reason=Reason.NO_SOURCE,
        oldest=None,
        newest=None,
        sessions=0,
        asked_from=None,
        split_list_id=None,
        splits_checked_at=None,
        updated_at=run.now,
    )


def _needs_window(
    run: FetchRun, target: Target, latest: date | None, newest: date | None
) -> bool:
    """Whether a history-only request is due: the price is current, so no price request
    asks for the window, and the window is missing sessions at its newest end (REQ-002).
    A window that was filled once, `limited` or not, is not asked for the older end."""
    if target.instrument_id not in run.price_current:
        return False
    first = run.first_session(run.config.calendars.get(target.market))
    if not run.window_filled(target, first):
        return True
    return latest is not None and (newest is None or newest < latest)


def _awaits_answer(
    descriptor: ProviderDescriptor,
    list_id: int | None,
    attempt: FetchAttempt | None,
) -> bool:
    """Whether a split list request without an answer leaves the list awaited. A source
    that cannot signal a split is asked again for a stored list only because of its
    age, which the returns judge themselves: the list still serves the indicators."""
    if attempt is None or attempt.state in (FetchState.FETCHED, FetchState.UNCHANGED):
        return False
    return list_id is None or descriptor.volume_split_adjusted


def _needs_splits(run: FetchRun, target: Target) -> bool:
    """Whether the split list is missing, was signalled as changed, or was asked for and
    not answered (REQ-005). None when the provider has none. With adjusted prices off,
    only holdings, benchmarks and instruments sold inside a period get one, for the
    returns (spec 034, REQ-014)."""
    provider = run.price_providers[target.source]
    wanted = (
        run.config.use_adjusted_prices
        or target.group is Group.HOLDING
        or target.benchmark
        or target.sold_on is not None
    )
    if not wanted or not provider.descriptor.has_split_list:
        return False
    instrument_id = target.instrument_id
    if instrument_id in run.split_ids:
        return False  # answered in this run
    stored = run.histories.get((instrument_id, target.source))
    if stored is None or stored.split_list_id is None:
        return True
    if instrument_id in run.signalled:
        return True
    # An earlier signal that no answer followed leaves its attempt unanswered
    last = run.attempts.get((subject_of_splits(instrument_id), target.source))
    return _awaits_answer(provider.descriptor, stored.split_list_id, last)


def _newest_price_used(run: FetchRun, target: Target) -> date | None:
    """The date of the newest stored price that a return may use: of the source, or of
    the holdings export, and for a sold instrument none after it was sold."""
    bars = run.store.bars(target.instrument_id, target.source, None)
    dates = [each.as_of for each in bars]
    export = run.store.holdings_export_price(target.instrument_id)
    if export is not None:
        dates.append(export.as_of)
    last = target.sold_on or date.max
    return max((each for each in dates if each <= last), default=None)


def _list_too_old(run: FetchRun, target: Target) -> bool:
    """Whether the returns can no longer use the stored list of a source that cannot
    signal a split: it was retrieved `split_list_max_age_days` or more before the date
    of the newest price used for the instrument (spec 034, REQ-014)."""
    descriptor = run.price_providers[target.source].descriptor
    if not descriptor.has_split_list or descriptor.volume_split_adjusted:
        return False
    read_by_returns = (
        target.group is Group.HOLDING or target.benchmark or target.sold_on is not None
    )
    stored = run.histories.get((target.instrument_id, target.source))
    if not read_by_returns or stored is None or stored.splits_checked_at is None:
        return False  # with no list, `_needs_splits` asks for it
    newest = _newest_price_used(run, target)
    if newest is None:
        return False
    checked = stored.splits_checked_at.astimezone(ZoneInfo(run.config.timezone))
    return (newest - checked.date()).days >= run.config.split_list_max_age_days


def _request_split_list(run: FetchRun, target: Target) -> None:
    """One split list request, when one is wanted and stored bars can use it."""
    source = target.source
    if not (_needs_splits(run, target) or _list_too_old(run, target)):
        return
    if not run.store.bars(target.instrument_id, source, None):
        return
    splits = subject_of_splits(target.instrument_id)
    if run.is_backing_off(
        run.attempts.get((splits, source)),
        with_override=target.override_for(source) is not None,
    ):
        return
    if source in run.blocked:
        run.not_sent(splits, source, count=False)
        return
    run.split_request(target, source, splits)


def _usable(run: FetchRun, target: Target) -> bool:
    """Whether a request for the target can be sent to its source."""
    return (
        target.source in run.price_providers
        and run.config.providers[target.source].has_key
        and target.market in run.price_providers[target.source].descriptor.markets
    )


def history_pass(
    run: FetchRun, targets: Sequence[Target], sold: Sequence[Target] = ()
) -> None:
    """History-only requests, then split list requests, with what the price pass left of
    the budget (REQ-002, research R4). Nothing here is sent while a due price was not
    requested: a provider whose budget ran out is `blocked` by then. The sold
    instruments come last, and only for their split lists: they get no bar."""
    candidates = [target for target in targets if _usable(run, target)]
    stored = {
        target.instrument_id: run.store.bars(
            target.instrument_id,
            target.source,
            run.first_session(run.config.calendars.get(target.market)),
        )
        for target in candidates
    }
    sessions = {number: len(bars) for number, bars in stored.items()}
    ordered = sorted(
        candidates,
        key=lambda t: (t.group, sessions[t.instrument_id], t.instrument_id),
    )
    for number, target in enumerate(ordered, start=1):
        run.on_progress(Step.HISTORIES, number, len(ordered))
        source = target.source
        calendar = run.config.calendars.get(target.market)
        latest = None if calendar is None else run.latest_session(calendar)
        history = subject_of_history(target.instrument_id)
        bars = stored[target.instrument_id]
        newest = bars[-1].as_of if bars else None
        if _needs_window(run, target, latest, newest) and not run.is_backing_off(
            run.attempts.get((history, source)),
            with_override=target.override_for(source) is not None,
        ):
            if source in run.blocked:
                run.not_sent(history, source, count=False)
                continue
            if run.window_request(target, source, history, count=False) is not None:
                continue
        _request_split_list(run, target)
    for target in sorted(sold, key=lambda t: t.instrument_id):
        if _usable(run, target):
            _request_split_list(run, target)


def _state_of(
    run: FetchRun, target: Target, attempts: Mapping[tuple[str, str], FetchAttempt]
) -> StoredHistory:
    """The history state of a target at the end of the run (data-model.md)."""
    source = target.source
    provider = run.price_providers.get(source)
    if provider is None or target.market not in provider.descriptor.markets:
        return _no_source(run, target)
    instrument_id = target.instrument_id
    previous = run.histories.get((instrument_id, source))
    calendar = run.config.calendars.get(target.market)
    first = run.first_session(calendar)
    window = run.store.bars(instrument_id, source, first)[-run.config.history_days :]
    asked = [
        each
        for each in (
            run.asked_from.get(instrument_id),
            None if previous is None else previous.asked_from,
        )
        if each is not None
    ]
    asked_from = min(asked) if asked else None
    list_id = run.split_ids.get(instrument_id) or (
        None if previous is None else previous.split_list_id
    )
    checked = run.splits_checked.get(instrument_id) or (
        None if previous is None else previous.splits_checked_at
    )
    window_attempt = _latest(
        attempts.get((subject_of_instrument(instrument_id), source)),
        attempts.get((subject_of_history(instrument_id), source)),
    )
    splits_attempt = attempts.get((subject_of_splits(instrument_id), source))
    filled = asked_from is not None and asked_from <= first
    failure: Reason | None = None
    waiting: Reason | None = None
    if not run.config.providers[source].has_key:
        waiting = Reason.NO_API_KEY
    elif window_attempt is not None and window_attempt.state is FetchState.FAILED:
        failure = window_attempt.reason
    elif (
        window_attempt is not None
        and window_attempt.state is FetchState.NOT_FETCHED
        and not filled
    ):
        waiting = window_attempt.reason
    splits_pending = False
    if failure is None and waiting is None:
        wanted = run.config.use_adjusted_prices and provider.descriptor.has_split_list
        answered_now = instrument_id in run.split_ids
        unanswered = _awaits_answer(provider.descriptor, list_id, splits_attempt)
        splits_pending = wanted and (
            list_id is None
            or (not answered_now and (instrument_id in run.signalled or unanswered))
        )
        if splits_pending and splits_attempt is not None:
            if splits_attempt.state is FetchState.FAILED:
                failure = splits_attempt.reason
            elif splits_attempt.state is FetchState.NOT_FETCHED:
                waiting = splits_attempt.reason
    oldest = window[0].as_of if window else None
    newest = window[-1].as_of if window else None
    state = history_state(
        has_source=True,
        sessions=len(window),
        history_days=run.config.history_days,
        oldest=oldest,
        asked_from=asked_from,
        failed=failure is not None,
        waiting=waiting is not None,
        splits_pending=splits_pending,
    )
    reason = failure or waiting
    return StoredHistory(
        instrument_id=instrument_id,
        source=source,
        state=state,
        reason=reason if state in (HistoryState.FAILED, HistoryState.PENDING) else None,
        oldest=oldest,
        newest=newest,
        sessions=len(window),
        asked_from=asked_from,
        split_list_id=list_id or None,
        splits_checked_at=checked or None,
        updated_at=run.now,
    )


def _with_list(run: FetchRun, target: Target) -> StoredHistory:
    """The state of a sold instrument with the split list just stored for it; the rest
    stays as it was when the instrument was last priced."""
    previous = run.histories.get((target.instrument_id, target.source))
    if previous is None:
        previous = StoredHistory(
            instrument_id=target.instrument_id,
            source=target.source,
            state=HistoryState.LIMITED,
            reason=None,
            oldest=None,
            newest=None,
            sessions=0,
            asked_from=None,
            split_list_id=None,
            splits_checked_at=None,
            updated_at=run.now,
        )
    return replace(
        previous,
        split_list_id=run.split_ids[target.instrument_id],
        splits_checked_at=run.splits_checked[target.instrument_id],
        updated_at=run.now,
    )


def finish_histories(
    run: FetchRun, targets: Sequence[Target], sold: Sequence[Target] = ()
) -> dict[str, HistorySummary]:
    """Run the history pass, save the history state of every target and count them per
    provider (REQ-017). The providers that have a routed target are in the summary."""
    history_pass(run, targets, sold)
    attempts = run.store.attempts()
    pending: dict[str, Counter[Reason | None]] = {}
    failed: Counter[str] = Counter()
    routed: set[str] = set()
    for target in targets:
        state = _state_of(run, target, attempts)
        run.history_store.save_history_state(state)
        if target.source not in run.price_providers or target.source == HOLDINGS_EXPORT:
            continue
        routed.add(target.source)
        if state.state is HistoryState.PENDING:
            pending.setdefault(target.source, Counter())[state.reason] += 1
        elif state.state is HistoryState.FAILED:
            failed[target.source] += 1
    # One also on the watchlist has the state just computed, with its list
    computed = {(each.instrument_id, each.source) for each in targets}
    for target in sold:
        key = (target.instrument_id, target.source)
        if target.instrument_id in run.split_ids and key not in computed:
            run.history_store.save_history_state(_with_list(run, target))
        if target.source in run.history_counts:
            routed.add(target.source)
    found = {}
    for source in sorted(routed):
        counts = run.history_counts.get(source, {})
        found[source] = HistorySummary(
            backfilled=counts.get("backfilled", 0),
            extended=counts.get("extended", 0),
            pending=dict(pending.get(source, {})),
            failed=failed[source],
            split_lists=counts.get("split_lists", 0),
            splits_signalled=counts.get("splits_signalled", 0),
            requests=counts.get("requests", 0),
        )
    return found


# The indicator step (REQ-009, research R10)


@dataclass(frozen=True)
class Series:
    """The window of one instrument as the indicators and structure read it."""

    points: tuple[PricePoint, ...]
    bars: tuple[Bar, ...]
    events: tuple[SplitEvent, ...]
    adjustment: str  # `split`, `none`, or `pending` while a split list is awaited
    split_list_id: int | None
    pending: bool

    def source(self, provider: str) -> dict[str, Any]:
        """Where the bars came from, as `indicator_values.source_series` holds it."""
        return {
            "provider": provider,
            "adjustment": self.adjustment,
            "first": None if not self.bars else self.bars[0].as_of.isoformat(),
            "last": None if not self.bars else self.bars[-1].as_of.isoformat(),
            "retrieved_at": (
                None
                if not self.points
                else max(each.retrieved_at for each in self.points).isoformat()
            ),
            "split_list_id": self.split_list_id,
        }


def awaiting_splits(run: FetchRun, targets: Sequence[Target]) -> frozenset[int]:
    """The instruments whose split list is still wanted after the requests."""
    return frozenset(
        target.instrument_id
        for target in targets
        if target.source in run.price_providers
        and target.source != HOLDINGS_EXPORT
        and _needs_splits(run, target)
    )


@dataclass(frozen=True)
class SeriesReader:
    """What reading the stored series of a target needs, and nothing of the requests."""

    store: MarketDataStore
    history_store: PriceHistoryStore
    calendars: MarketCalendars
    config: MarketDataConfig
    providers: Mapping[str, ProviderDescriptor]
    awaiting_splits: frozenset[int]


def read_series(
    reader: SeriesReader,
    target: Target,
    lists: Mapping[tuple[int, str], StoredHistory],
) -> Series:
    """The newest `history_days` bars of the target at its routed source, adjusted with
    the newest split list when the settings ask for it (REQ-005). With no list yet the
    series is `pending`: nothing is guessed."""
    provider = reader.providers.get(target.source)
    if provider is None or target.source == HOLDINGS_EXPORT:
        # No bars to adjust, but the value follows the setting, so that it is the current
        # one (REQ-016)
        adjustment = "split" if reader.config.use_adjusted_prices else "none"
        return Series((), (), (), adjustment, None, False)
    points = tuple(
        reader.store.bars(target.instrument_id, target.source, None)[
            -reader.config.history_days :
        ]
    )
    if not reader.config.use_adjusted_prices:
        return Series(points, split_adjust(points, ()), (), "none", None, False)
    stored = lists.get((target.instrument_id, target.source))
    list_id = None if stored is None else stored.split_list_id
    found = None if list_id is None else reader.history_store.split_list(list_id)
    if (
        not provider.has_split_list
        or found is None
        or target.instrument_id in reader.awaiting_splits
    ):
        return Series(points, (), (), "pending", list_id, bool(points))
    return Series(
        points,
        split_adjust(points, found.events),
        found.events,
        "split",
        list_id,
        False,
    )


def compute_and_store_indicators(
    reader: SeriesReader,
    now: datetime,
    targets: Sequence[Target],
    benchmarks: Mapping[str, int],
) -> dict[str, IndicatorSummary]:
    """Compute every configured indicator for every target, routed or not, and store
    the values that are not stored yet (REQ-009, REQ-016). `benchmarks` has the
    instrument of each market's benchmark. Counts only come back."""
    lists = reader.history_store.history_states()
    by_id = {target.instrument_id: target for target in targets}
    cache: dict[int, Series] = {}

    def series_of(target: Target) -> Series:
        if target.instrument_id not in cache:
            cache[target.instrument_id] = read_series(reader, target, lists)
        return cache[target.instrument_id]

    counts: dict[str, Counter[str]] = {}
    for target in targets:
        own = series_of(target)
        benchmark_id = benchmarks.get(target.market)
        other = None if benchmark_id is None else by_id.get(benchmark_id)
        own_benchmark = benchmark_id == target.instrument_id
        compared = None if other is None else series_of(other)
        benchmark_bars: tuple[Bar, ...] | None = (
            None if benchmark_id is None else () if compared is None else compared.bars
        )
        results = compute_indicators(
            reader.config.indicators,
            own.bars,
            benchmark_bars,
            splits_pending=own.pending,
            own_benchmark=own_benchmark,
        )
        calendar = reader.config.calendars.get(target.market)
        latest = (
            None
            if calendar is None
            else latest_session(reader.calendars, now, reader.config, calendar)
        )
        as_of = (
            own.bars[-1].as_of
            if own.bars
            else latest or closed_day(reader.calendars, now, reader.config, calendar)
        )
        source = own.source(target.source)
        base = series_key(own.bars, own.events, adjustment=own.adjustment)
        # No benchmark (None) and a benchmark with no bars (()) must give different
        # keys, or a later `benchmark_history` hits the earlier `no_benchmark` row
        compared_key = series_key(
            own.bars, own.events, benchmark_bars, adjustment=own.adjustment
        )
        against = (
            None if other is None or compared is None else compared.source(other.source)
        )
        ok_rows: list[IndicatorRow] = []
        unavailable_rows: list[IndicatorRow] = []
        for result in results:
            used = result.name == "relative_strength"
            row = IndicatorRow(
                instrument_id=target.instrument_id,
                as_of=as_of,
                result=result,
                source_series={**source, "benchmark": against} if used else source,
                series_key=compared_key if used else base,
                computed_at=now,
            )
            (ok_rows if result.status == "ok" else unavailable_rows).append(row)
        added_ok = reader.history_store.add_indicator_values(ok_rows)
        added_other = reader.history_store.add_indicator_values(unavailable_rows)
        total = counts.setdefault(target.source, Counter())
        total["computed"] += added_ok
        total["unavailable"] += added_other
        total["already_stored"] += len(results) - added_ok - added_other
    return {
        source: IndicatorSummary(
            computed=c["computed"],
            unavailable=c["unavailable"],
            already_stored=c["already_stored"],
        )
        for source, c in counts.items()
    }


# What `status` shows (REQ-018). Nothing here fetches, computes or writes.


@dataclass(frozen=True)
class PriceHistoryRow:
    """The history and the current indicator values of one target. Never logged: it
    names an instrument."""

    instrument_id: int
    name: str | None
    isin: str
    market: str
    group: Group
    benchmark_markets: tuple[str, ...]
    source: str
    state: HistoryState
    reason: Reason | None
    sessions: int  # bars in the window
    oldest: date | None
    newest: date | None
    missing_sessions: int  # sessions of the market's calendar with no bar
    ok: int
    unavailable: int
    unavailable_reason: str | None  # the most common reason, as stored
    retry_after: date | None = None  # the day a failure's wait ends, while it waits
    splits_wait: bool = False  # `pending` with the window filled: the split list waits


@dataclass(frozen=True)
class PriceHistoryStatus:
    history_days: int
    rows: tuple[PriceHistoryRow, ...]

    @property
    def empty(self) -> bool:
        return not self.rows


def price_history_status(
    *,
    store: MarketDataStore,
    history_store: PriceHistoryStore,
    calendars: MarketCalendars,
    clock: Clock,
    config: MarketDataConfig,
) -> PriceHistoryStatus:
    """The history state and the current indicator counts of each target, from what is
    stored, in the order of the `Market data` section: group, then name."""
    now = clock.now()
    inputs = store.target_inputs()
    named = {each.instrument_id: each for each in inputs}
    states = history_store.history_states()
    attempts = store.attempts()
    configured = set(
        (name, component, spec.parameters)
        for spec in config.indicators
        for name, component in result_keys([spec])
    )
    values: dict[int, list[IndicatorResult]] = {}
    for row in history_store.current_indicators(adjusted=config.use_adjusted_prices):
        key = (row.result.name, row.result.component, row.result.parameters)
        if key in configured:
            values.setdefault(row.instrument_id, []).append(row.result)
    rows = []
    for target in build_targets(inputs, config):
        found = states.get((target.instrument_id, target.source))
        if found is None:
            # No state yet, right after an upgrade: shown, never left out (REQ-018),
            # with the rules of the update where what is stored allows (US7-AS4)
            rules = config.providers.get(target.source)
            price = attempts.get(
                (subject_of_instrument(target.instrument_id), target.source)
            )
            no_source = (
                target.source == HOLDINGS_EXPORT
                or rules is None
                or (price is not None and price.reason is Reason.NO_SOURCE)
            )
            found = StoredHistory(
                instrument_id=target.instrument_id,
                source=target.source,
                state=HistoryState.NO_SOURCE if no_source else HistoryState.PENDING,
                reason=(
                    Reason.NO_SOURCE
                    if no_source
                    else None
                    if rules is not None and rules.has_key
                    else Reason.NO_API_KEY
                ),
                oldest=None,
                newest=None,
                sessions=0,
                asked_from=None,
                split_list_id=None,
                splits_checked_at=None,
                updated_at=now,
            )
        each = named[target.instrument_id]
        calendar = config.calendars.get(target.market)
        window = (
            ()
            if found.oldest is None
            else store.bars(target.instrument_id, target.source, found.oldest)
        )
        missing = 0
        if (
            calendar is not None
            and found.oldest is not None
            and found.newest is not None
        ):
            sessions = calendars.sessions_between(calendar, found.oldest, found.newest)
            have = {bar.as_of for bar in window}
            missing = sum(1 for day in sessions if day not in have)
        results = values.get(target.instrument_id, [])
        reasons = Counter(
            r.reason.value for r in results if r.status == "unavailable" and r.reason
        )
        ends = None
        for subject in (
            subject_of_instrument(target.instrument_id),
            subject_of_history(target.instrument_id),
            subject_of_splits(target.instrument_id),
        ):
            wait = failure_wait_ends(
                attempts.get((subject, target.source)),
                now,
                config,
                with_override=target.override_for(target.source) is not None,
            )
            if wait is not None and (ends is None or wait > ends):
                ends = wait
        rows.append(
            PriceHistoryRow(
                instrument_id=target.instrument_id,
                name=each.name,
                isin=target.isin,
                market=target.market,
                group=target.group,
                benchmark_markets=each.benchmark_markets,
                source=target.source,
                state=found.state,
                reason=found.reason,
                sessions=found.sessions,
                oldest=found.oldest,
                newest=found.newest,
                missing_sessions=missing,
                ok=sum(1 for r in results if r.status == "ok"),
                unavailable=sum(1 for r in results if r.status == "unavailable"),
                unavailable_reason=reasons.most_common(1)[0][0] if reasons else None,
                retry_after=(
                    None
                    if ends is None or found.state is not HistoryState.FAILED
                    else ends.astimezone(ZoneInfo(config.timezone)).date()
                ),
                splits_wait=(
                    found.state is HistoryState.PENDING
                    and found.asked_from is not None
                    and found.asked_from
                    <= first_session(calendars, now, config, calendar)
                ),
            )
        )
    rows.sort(key=lambda r: (r.group, (r.name or r.isin).casefold(), r.instrument_id))
    return PriceHistoryStatus(config.history_days, tuple(rows))
