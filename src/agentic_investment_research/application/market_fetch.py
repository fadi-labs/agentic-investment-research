"""The provider requests of one market data update and what came of them: every attempt
is counted and saved, and the history window and split list are asked for here, for the
price step and the history step alike (spec 012, spec 013)."""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.market_data import (
    SPLITS_FROM,
    FetchAttempt,
    InstrumentRef,
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    ParsedBar,
    PriceProvider,
    PriceResult,
    ProviderRules,
    RequestBudget,
    Sleeper,
    SourceSummary,
    closed_day,
    end_of_day,
    failure_is_waiting,
    first_session,
    latest_session,
    subject_of_instrument,
    today_of,
)
from agentic_investment_research.application.market_requests import (
    RequestObserver,
    SendResult,
    send_with_retries,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
)
from agentic_investment_research.domain.market_data import (
    FetchState,
    Note,
    PricePoint,
    Reason,
    Target,
    newer_close_due,
)

if TYPE_CHECKING:
    from agentic_investment_research.application.price_history import (
        PriceHistoryStore,
        StoredHistory,
    )


class _Counts:
    def __init__(self) -> None:
        self.fetched = 0
        self.unchanged = 0
        self.failed = 0
        self.not_fetched: Counter[Reason] = Counter()
        self.requests = 0

    def freeze(self) -> SourceSummary:
        return SourceSummary(
            self.fetched,
            self.unchanged,
            self.failed,
            dict(self.not_fetched),
            self.requests,
        )


class FetchRun:
    """One run's requests. It holds what the run has learned so far."""

    def __init__(
        self,
        *,
        store: MarketDataStore,
        history_store: "PriceHistoryStore",
        budget: RequestBudget,
        calendars: MarketCalendars,
        transport: ProviderTransport,
        sleeper: Sleeper,
        clock: Clock,
        config: MarketDataConfig,
        price_providers: Mapping[str, PriceProvider],
        observer: RequestObserver | None = None,
        on_wait: Callable[[str, int], None] | None = None,
        retry_failed: bool = False,
    ) -> None:
        self.retry_failed = retry_failed
        self.store = store
        self.history_store = history_store
        self.budget = budget
        self.calendars = calendars
        self.transport = transport
        self.sleeper = sleeper
        self.clock = clock
        self.config = config
        self.price_providers = price_providers
        self.observer = observer
        self.on_wait = on_wait
        self.now = clock.now()
        self.attempts = store.attempts()
        self.counts: dict[str, _Counts] = {}
        self.blocked: set[str] = set()  # providers that said or showed a limit is hit
        # Subject and source of the waiting failures that this run repeats
        self.kept: set[tuple[str, str]] = set()
        # Spec 013: the history of each target, as stored when the run began, and what
        # this run did for it. Instrument ids only: never logged
        self.histories: dict[tuple[int, str], StoredHistory] = (
            history_store.history_states()
        )
        self.signalled: set[int] = set()  # a split was signalled by the price answer
        self.price_current: set[int] = set()  # its price is current: none is due
        # The first session of the window that this run's answer covered
        self.asked_from: dict[int, date] = {}
        # The newest split list of a target and when it was fetched, if this run did
        self.split_ids: dict[int, int] = {}
        self.splits_checked: dict[int, datetime] = {}
        self.history_counts: dict[str, dict[str, int]] = {}
        self._first_sessions: dict[str | None, date] = {}

    # Bookkeeping

    def counts_of(self, source: str) -> _Counts:
        return self.counts.setdefault(source, _Counts())

    def record(
        self,
        subject: str,
        source: str,
        state: FetchState,
        reason: Reason | None = None,
        *,
        hash_of_overrides: str | None = None,
        count: bool = True,
    ) -> None:
        """Count the outcome and save the attempt. A request that is not for a price
        (a history or a split list) is saved and not counted as one."""
        counts = self.counts_of(source)
        if not count:
            pass
        elif state is FetchState.FETCHED:
            counts.fetched += 1
        elif state is FetchState.UNCHANGED:
            counts.unchanged += 1
        elif state is FetchState.FAILED:
            counts.failed += 1
        elif reason is not None:
            counts.not_fetched[reason] += 1
        answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
        self.store.save_attempt(
            FetchAttempt(
                subject=subject,
                source=source,
                attempted_at=self.now,
                state=state,
                reason=reason,
                retrieved_at=self.now if answered else None,
                overrides_hash=hash_of_overrides,
            )
        )

    def skip(
        self,
        source: str,
        state: FetchState,
        reason: Reason | None,
        *,
        count: bool = True,
    ) -> None:
        """Count an outcome that leaves the stored attempt as it is."""
        counts = self.counts_of(source)
        if not count:
            pass
        elif state is FetchState.UNCHANGED:
            counts.unchanged += 1
        elif state is FetchState.FAILED:
            counts.failed += 1
        elif reason is not None:
            counts.not_fetched[reason] += 1

    def send(
        self, request: ProviderRequest, source: str, rules: ProviderRules
    ) -> SendResult:
        sent = send_with_retries(
            transport=self.transport,
            request=request,
            budget=self.budget,
            sleeper=self.sleeper,
            clock=self.clock,
            limit=rules.rate_limit,
            max_retries=rules.max_retries,
            timeout_seconds=rules.timeout_seconds,
            observer=self.observer,
            on_wait=self.on_wait,
        )
        self.counts_of(source).requests += sent.attempts
        if sent.reason is Reason.RATE_LIMIT:
            self.blocked.add(source)
        return sent

    def closed_day(self, calendar: str | None) -> date:
        return closed_day(self.calendars, self.now, self.config, calendar)

    def latest_session(self, calendar: str) -> date | None:
        return latest_session(self.calendars, self.now, self.config, calendar)

    def first_session(self, calendar: str | None) -> date:
        found = self._first_sessions.get(calendar)
        if found is None:
            found = first_session(self.calendars, self.now, self.config, calendar)
            self._first_sessions[calendar] = found
        return found

    def window_filled(self, target: Target, first: date) -> bool:
        """Whether a window answer that reaches the first session of today's window was
        stored: a `limited` history is filled too, and is never asked for again."""
        stored = self.histories.get((target.instrument_id, target.source))
        return (
            stored is not None
            and stored.asked_from is not None
            and stored.asked_from <= first
        )

    def count_history(self, source: str, name: str, amount: int = 1) -> None:
        counts = self.history_counts.setdefault(source, {})
        counts[name] = counts.get(name, 0) + amount

    # The cache rule (research R10)

    def answered_recently(
        self,
        attempt: FetchAttempt | None,
        calendar: str | None,
        newest_as_of: date | None,
    ) -> bool:
        """Whether the last answer is within the TTL, no session has closed since, and
        the newest stored date is that of the latest closed session. A provider that
        was late with the close leaves the price due until it is not (REQ-019)."""
        if attempt is None or attempt.retrieved_at is None:
            return False
        if self.now - attempt.retrieved_at >= timedelta(hours=self.config.prices_hours):
            return False
        if calendar is None:
            return True
        closes = self.calendars.closes_between(calendar, attempt.retrieved_at, self.now)
        if newer_close_due(attempt.retrieved_at, closes):
            return False
        latest = self.latest_session(calendar)
        return latest is None or (newest_as_of is not None and newest_as_of >= latest)

    def is_backing_off(
        self, attempt: FetchAttempt | None, *, with_override: bool
    ) -> bool:
        """Whether a failed attempt is not repeated yet (REQ-016d). A run for
        `--retry-failed` waits for nothing (REQ-016e)."""
        waiting = failure_is_waiting(
            attempt, self.now, self.config, with_override=with_override
        )
        if self.retry_failed:
            if waiting and attempt is not None:
                self.kept.add((attempt.subject, attempt.source))
            return False
        return waiting

    def fail(
        self, subject: str, source: str, reason: Reason | None, *, count: bool = True
    ) -> None:
        """A request ended without a usable answer: a rate limit is a skip, and any other
        reason a failure. Nothing is stored for the target."""
        reason = reason or Reason.INVALID_RESPONSE
        if reason is Reason.RATE_LIMIT:
            self.blocked.add(source)
            self.not_sent(subject, source, count=count)
        elif reason is Reason.NOT_FOUND:
            # It waits, unless the `symbols` entries change (REQ-016d)
            self.record(
                subject,
                source,
                FetchState.FAILED,
                reason,
                hash_of_overrides=self.config.overrides_hash,
                count=count,
            )
        else:
            self.record(subject, source, FetchState.FAILED, reason, count=count)

    def not_sent(self, subject: str, source: str, *, count: bool = True) -> None:
        """A target that no request was left for. A failure that waits and that this
        run only repeats for `--retry-failed` keeps its stored attempt (REQ-016e)."""
        if (subject, source) in self.kept:
            self.skip(source, FetchState.NOT_FETCHED, Reason.RATE_LIMIT, count=count)
        else:
            self.record(
                subject,
                source,
                FetchState.NOT_FETCHED,
                Reason.RATE_LIMIT,
                count=count,
            )

    def window_request(
        self, target: Target, source: str, subject: str, *, count: bool
    ) -> bool:
        """Ask for the whole history window and store its bars. The price request of an
        instrument and the history-only request of one whose price is current are this
        one request; only the attempt's subject and what is counted differ (REQ-002).
        True when the window was answered."""
        provider = self.price_providers[source]
        rules = self.config.providers[source]
        calendar = self.config.calendars.get(target.market)
        reference = InstrumentRef(target.isin, target.market, target.currency)
        symbol, listing = self._symbol(target, provider, source, rules, reference)
        if symbol is None:
            return False
        first = self.first_session(calendar)
        sent = self.send(
            provider.latest(
                symbol,
                reference,
                today_of(self.calendars, self.now, self.config, calendar),
                first,
            ),
            source,
            rules,
        )
        if not count:
            self.count_history(source, "requests", sent.attempts)
        if sent.response is None:
            self.fail(subject, source, sent.reason, count=count)
            return False
        result = provider.parse_latest(
            sent.response, reference, listing, self.closed_day(calendar)
        )
        if (
            result.reason is not None
            or result.as_of is None
            or result.close is None
            or result.currency is None
        ):
            if result.reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
            self.fail(subject, source, result.reason, count=count)
            return False
        points = self._bar_points(target, source, provider, result, first, calendar)
        if self._split_signalled(target, source, provider, points, first):
            self.signalled.add(target.instrument_id)
        filled = self.window_filled(target, first)
        added = self.store.add_bars(points)
        self.asked_from[target.instrument_id] = first
        if not filled:
            self.count_history(source, "backfilled")
        elif added:
            self.count_history(source, "extended")
        self.record(
            subject,
            source,
            FetchState.FETCHED if added else FetchState.UNCHANGED,
            count=count,
        )
        return True

    def split_request(self, target: Target, source: str, subject: str) -> bool:
        """Ask for the split list of an instrument and store it. True when answered."""
        provider = self.price_providers[source]
        rules = self.config.providers[source]
        reference = InstrumentRef(target.isin, target.market, target.currency)
        symbol, _ = self._symbol(target, provider, source, rules, reference)
        if symbol is None:
            return False
        sent = self.send(provider.splits(symbol, SPLITS_FROM), source, rules)
        self.count_history(source, "requests", sent.attempts)
        if sent.response is None:
            self.fail(subject, source, sent.reason, count=False)
            return False
        result = provider.parse_splits(sent.response)
        if result.reason is not None:
            if result.reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
            self.fail(subject, source, result.reason, count=False)
            return False
        list_id = self.history_store.add_split_list(
            target.instrument_id, source, result.events, self.now
        )
        self.split_ids[target.instrument_id] = list_id
        self.splits_checked[target.instrument_id] = self.now
        self.count_history(source, "split_lists")
        if target.instrument_id in self.signalled:
            self.count_history(source, "splits_signalled")
        self.record(subject, source, FetchState.FETCHED, count=False)
        return True

    def _bar_points(
        self,
        target: Target,
        source: str,
        provider: PriceProvider,
        result: PriceResult,
        first: date,
        calendar: str | None,
    ) -> list[PricePoint]:
        """A price point for each session of the answer from the first of the window,
        and for the newest whatever its date. Prices are as the provider gave them."""
        assert result.as_of is not None
        assert result.close is not None
        assert result.currency is not None
        bars = result.bars or (
            ParsedBar(result.as_of, result.close, None, None, result.volume),
        )
        points = []
        for bar in bars:
            if bar.as_of < first and bar.as_of != result.as_of:
                continue
            session_close = (
                None if calendar is None else self.calendars.close(calendar, bar.as_of)
            )
            note = result.note
            if calendar is not None and session_close is None:
                note = Note.NOT_A_SESSION
            points.append(
                PricePoint(
                    instrument_id=target.instrument_id,
                    as_of=bar.as_of,
                    close=bar.close,
                    volume=bar.volume,
                    currency=result.currency,
                    adjusted=False,
                    source=source,
                    retrieved_at=self.now,
                    published_at=session_close or end_of_day(bar.as_of),
                    note=note,
                    high=bar.high,
                    low=bar.low,
                    volume_adjusted=provider.descriptor.volume_split_adjusted,
                )
            )
        return points

    def _split_signalled(
        self,
        target: Target,
        source: str,
        provider: PriceProvider,
        points: Sequence[PricePoint],
        first: date,
    ) -> bool:
        """Whether a field that the provider split-adjusts changed for a stored session:
        its volume, when it is non-zero (research R5). Checked before the bars are
        stored, against the stored bar of the same date and source."""
        if not provider.descriptor.volume_split_adjusted:
            return False
        stored = {
            each.as_of: each
            for each in self.store.bars(target.instrument_id, source, first)
        }
        for point in points:
            before = stored.get(point.as_of)
            if (
                before is not None
                and before.volume
                and point.volume is not None
                and point.volume != before.volume
            ):
                return True
        return False

    def _symbol(
        self,
        target: Target,
        provider: PriceProvider,
        source: str,
        rules: ProviderRules,
        reference: InstrumentRef,
    ) -> tuple[str | None, str | None]:
        """The symbol and the currency of its listing, from an override, from the store
        or from a search. None when the target ended here, with its outcome recorded."""
        if target.symbol_override is not None:
            return target.symbol_override, None
        subject = subject_of_instrument(target.instrument_id)
        stored = self.store.symbol(target.instrument_id, source)
        if stored is not None:
            return stored.symbol, stored.listing_currency
        sent = self.send(provider.search(target.isin), source, rules)
        if sent.response is None:
            self.fail(subject, source, sent.reason)
            return None, None
        found = provider.parse_search(sent.response, reference)
        if found.symbol is None:
            reason = found.reason or Reason.INVALID_RESPONSE
            if reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
                self.fail(subject, source, reason)
            else:
                self.record(
                    subject,
                    source,
                    FetchState.FAILED,
                    reason,
                    hash_of_overrides=self.config.overrides_hash,
                )
            return None, None
        self.store.save_symbol(
            target.instrument_id,
            source,
            found.symbol,
            found.listing_currency,
            "search",
            self.now,
        )
        self.kept.discard((subject, source))  # the symbol was found: nothing waits
        return found.symbol, found.listing_currency

    def source_counts(self) -> dict[str, SourceSummary]:
        return {name: counts.freeze() for name, counts in self.counts.items()}
