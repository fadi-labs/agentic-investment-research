"""The news update: fetch the company news of each instrument from the news provider and
store it as evidence (spec 025, research R5).

News is requested per instrument. Each instrument has its own failure boundary: a failed
instrument never changes or hides another's result, except that a rate limit that the
provider has shown ends the requests of the rest of the run. Every request goes through
`send_with_retries`, the one retry, rate-limit and failure mechanism of the providers. The
result says, for each instrument, whether the provider covers it (`covered`, `not_covered`,
`disabled`, `not_fetched`), and "none in period" is a different thing: it is true only for
a covered, successful, empty answer. Nothing here logs a ticker, name, address, headline,
text or key.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.feeds import (
    AnyReason,
    FeedConfig,
    FeedInstrument,
    FeedSender,
    FeedStore,
    NewsProvider,
    NewsResult,
    ParsedNews,
    SendState,
    evidence_item,
    failure_state,
    record_attempt,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    RequestBudget,
    Sleeper,
)
from agentic_investment_research.application.market.market_requests import (
    RequestObserver,
)
from agentic_investment_research.application.progress import Progress, Step, no_progress
from agentic_investment_research.application.transport import ProviderTransport
from agentic_investment_research.domain.evidence.evidence_status import (
    EvidenceState,
    Standing,
)
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedGap,
    FeedReason,
    changed_upstream,
    full_answer_gap,
    history_gap,
    widest_gap,
)
from agentic_investment_research.domain.evidence.filings import clock_anomaly, in_period
from agentic_investment_research.domain.evidence.update import (
    UpdatePeriod,
    update_period,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason

_logger = logging.getLogger(__name__)
_UPDATED: Event = "news_update"
_NEWS = "news"  # not a setting: the kind of evidence of a news item


@dataclass(frozen=True)
class _Run:
    now: datetime
    first: date | None  # the caller's, else each instrument has its own
    last: date
    successes: Mapping[int, datetime]


class NewsUpdate:
    def __init__(
        self,
        *,
        store: FeedStore,
        transport: ProviderTransport,
        budget: RequestBudget,
        sleeper: Sleeper,
        clock: Clock,
        config: FeedConfig,
        providers: Mapping[str, NewsProvider],
        observer: RequestObserver | None = None,
        on_wait: Callable[[str, int], None] | None = None,
        on_progress: Progress = no_progress,
    ) -> None:
        self._store = store
        self._clock = clock
        self._config = config
        self._providers = providers
        self._on_progress = on_progress
        self._sender = FeedSender(
            transport=transport,
            budget=budget,
            sleeper=sleeper,
            clock=clock,
            config=config,
            observer=observer,
            on_wait=on_wait,
        )

    def last_success(self) -> Mapping[int, datetime]:
        """When the news of each instrument was last fetched successfully."""
        return self._store.last_success(_NEWS, self._config.news)

    def standing(self, instrument: FeedInstrument) -> Standing:
        """What today's settings allow for the instrument. Never sends."""
        name = self._config.news
        refused = self._refusal(instrument)
        if refused is None:
            return Standing(name)
        reason = refused.reason
        assert reason is not None
        if reason is FeedReason.NO_NEWS_SOURCE:
            return Standing(None, (EvidenceState.NOT_COVERED, reason))
        if reason in (FeedReason.DISABLED, Reason.NO_API_KEY):
            return Standing(name, (EvidenceState.OFF, reason))
        if refused.status is CoverageStatus.NOT_COVERED:
            return Standing(name, (EvidenceState.NOT_COVERED, reason))
        return Standing(name, (EvidenceState.NOT_FETCHED, reason))

    def _refusal(self, instrument: FeedInstrument) -> Coverage | None:
        """Why nothing would be sent for the instrument, or none."""
        name = self._config.news
        provider = self._providers.get(name)
        if name not in self._config.enabled:
            return Coverage(CoverageStatus.DISABLED, FeedReason.DISABLED)
        if provider is None:
            return Coverage(CoverageStatus.NOT_FETCHED, FeedReason.NO_NEWS_SOURCE)
        if provider.descriptor.needs_key and not self._config.rules[name].has_key:
            # Nothing is requested or stored without it (threat T11)
            return Coverage(CoverageStatus.NOT_FETCHED, Reason.NO_API_KEY)
        return provider.covers(instrument)

    def run(
        self,
        instruments: Sequence[FeedInstrument],
        first: date | None = None,
        last: date | None = None,
    ) -> tuple[NewsResult, ...]:
        """Fetch the news of the instruments. The period is in UTC days, both ends
        inclusive. Without `first`, each instrument is asked from its last answered
        fetch, at most `rules.max_lookback_days` back. A bad period is refused before
        any request."""
        now = self._clock.now()
        today = now.astimezone(UTC).date()
        last = today if last is None else last
        if last > today:
            raise ValueError("the end of the period is in the future")
        if first is not None and last < first:
            raise ValueError("the end of the period is before its start")
        run = _Run(now, first, last, self.last_success())
        state = SendState()
        results = []
        for number, each in enumerate(instruments, start=1):
            self._on_progress(Step.NEWS, number, len(instruments))
            result = self._instrument(run, state, each)
            results.append(replace(result, source=self._config.news))
        _report(results)
        return tuple(results)

    def _period(self, run: _Run, instrument_id: int) -> UpdatePeriod:
        if run.first is not None:
            return UpdatePeriod(run.first, run.last)
        days = self._config.lookback_days
        return update_period(run.successes.get(instrument_id), run.last, days, days)

    # One instrument

    def _instrument(
        self, run: _Run, state: SendState, instrument: FeedInstrument
    ) -> NewsResult:
        name = self._config.news
        refused = self._refusal(instrument)
        if refused is not None:
            return self._skipped(run, instrument, name, refused)
        provider = self._providers[name]
        period = self._period(run, instrument.id)
        request = provider.news(instrument, period.first, period.last)
        sent = self._sender.send(state, request, name)
        if sent is None:
            return self._ended(run, instrument, name, Reason.RATE_LIMIT, period)
        if sent.response is None:
            reason: AnyReason | None = sent.reason
            if sent.failed is not None:
                # A status that the adapter reads as more than the Phase 2 reason
                reason = (
                    provider.parse_news(
                        sent.failed, period.first, period.last, self._config.limits
                    ).reason
                    or sent.reason
                )
            return self._ended(run, instrument, name, reason, period)
        parsed = provider.parse_news(
            sent.response, period.first, period.last, self._config.limits
        )
        if parsed.reason is not None:
            return self._ended(run, instrument, name, parsed.reason, period)
        return self._stored(run, instrument, name, parsed, period)

    def _skipped(
        self, run: _Run, instrument: FeedInstrument, source: str, coverage: Coverage
    ) -> NewsResult:
        """Nothing was sent or stored: the coverage says why."""
        reason = coverage.reason
        assert reason is not None
        self._attempt(run, instrument, source, FetchState.NOT_FETCHED, reason)
        return NewsResult(
            instrument.id, FetchState.NOT_FETCHED, reason, coverage=coverage
        )

    def _ended(
        self,
        run: _Run,
        instrument: FeedInstrument,
        source: str,
        reason: AnyReason | None,
        period: UpdatePeriod,
    ) -> NewsResult:
        """A request that gave no answer, or an answer that cannot be used."""
        if reason is FeedReason.PLAN_NOT_COVERED:
            # The plan does not serve the symbol: an answer, not a failure
            return self._skipped(
                run,
                instrument,
                source,
                Coverage(CoverageStatus.NOT_COVERED, FeedReason.PLAN_NOT_COVERED),
            )
        state, found = failure_state(reason)
        self._attempt(run, instrument, source, state, found)
        return NewsResult(
            instrument.id,
            state,
            found,
            coverage=Coverage(CoverageStatus.NOT_FETCHED, _phase2(found)),
            period=period,
        )

    def _stored(
        self,
        run: _Run,
        instrument: FeedInstrument,
        source: str,
        parsed: ParsedNews,
        period: UpdatePeriod,
    ) -> NewsResult:
        hashes = dict(self._store.item_hashes(instrument.id, source))
        stored = unchanged = changed = seen = 0
        anomaly = False
        for item in parsed.items:
            if item.published_at is not None and not in_period(
                item.published_at, period.first, period.last
            ):
                continue
            seen += 1
            known = hashes.get(item.provider_item_id)
            if known is not None:
                if changed_upstream(known, item.content_hash):
                    # Never stored again: a correction is a new item only with a new id
                    changed += 1
                else:
                    unchanged += 1
                continue
            record = evidence_item(
                _NEWS, instrument.id, source, item, self._clock.now()
            )
            if self._store.add_item(record):
                stored += 1
                anomaly = anomaly or clock_anomaly(
                    record.published_at, record.retrieved_at
                )
            else:
                unchanged += 1  # another run stored it first
            hashes[item.provider_item_id] = item.content_hash
        state = FetchState.FETCHED if stored else FetchState.UNCHANGED
        self._attempt(run, instrument, source, state, None)
        return NewsResult(
            instrument.id,
            state,
            None,
            coverage=Coverage(CoverageStatus.COVERED),
            stored=stored,
            unchanged=unchanged,
            malformed=parsed.malformed,
            changed_upstream=changed,
            none_in_period=seen == 0 and parsed.malformed == 0,
            gap=self._gap(run, source, parsed, period),
            clock_anomaly=anomaly,
            retrieved_at=run.now,
            period=period,
        )

    def _gap(
        self, run: _Run, source: str, parsed: ParsedNews, period: UpdatePeriod
    ) -> FeedGap | None:
        """The part of the period that the answer cannot hold: older than the depth that
        the provider serves, or before the oldest item of an answer that is full. A
        provider that says neither has no gap to report."""
        descriptor = self._providers[source].descriptor
        gap = None
        if descriptor.history_days is not None:
            gap = history_gap(
                period.first,
                period.last,
                run.now.astimezone(UTC).date(),
                descriptor.history_days,
            )
        if descriptor.max_items is not None:
            dates = [
                item.published_at.astimezone(UTC).date()
                for item in parsed.items
                if item.published_at is not None
            ]
            full = len(parsed.items) >= descriptor.max_items
            gap = widest_gap(
                gap,
                full_answer_gap(
                    period.first, period.last, min(dates, default=None), full
                ),
            )
        return gap

    def _attempt(
        self,
        run: _Run,
        instrument: FeedInstrument,
        source: str,
        state: FetchState,
        reason: AnyReason | None,
    ) -> None:
        record_attempt(
            self._store,
            subject=f"news:{instrument.id}",
            source=source,
            at=run.now,
            state=state,
            reason=reason,
        )


def _report(results: Sequence[NewsResult]) -> None:
    """One event for the run, with counts only: no ticker, name, headline, address, text
    or key."""
    _logger.info(
        _UPDATED,
        extra={
            "stored": sum(each.stored for each in results),
            "unchanged": sum(each.unchanged for each in results),
            "malformed": sum(each.malformed for each in results),
            "changed_upstream": sum(each.changed_upstream for each in results),
            "gaps": sum(1 for each in results if each.gap is not None),
            "failed": sum(1 for each in results if each.state is FetchState.FAILED),
            "not_fetched": sum(
                1 for each in results if each.state is FetchState.NOT_FETCHED
            ),
        },
    )


def _phase2(reason: AnyReason) -> Reason:
    """The Phase 2 reason that goes with a failed coverage."""
    return reason if isinstance(reason, Reason) else Reason.INVALID_RESPONSE
