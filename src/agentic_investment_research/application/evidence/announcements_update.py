"""The announcements update: read the notice feeds of a provider, match each notice to an
instrument, and store the matches as evidence (spec 025, research R3 and R9).

A feed is shared by all instruments, so one fetch serves every instrument of the
provider's region and the use case filters by match, not by request. Each provider and
each feed has its own failure boundary: a failed feed never changes or hides another's
items or result. Every request goes through `send_with_retries`, the one retry,
rate-limit and failure mechanism of the providers. A notice that matches no instrument,
or more than one, is counted by reason and left out: its title, text and company name are
never kept in a result. Nothing here logs a name, title, address or text.
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsProvider,
    AnnouncementsProviderResult,
    AnnouncementsResult,
    AnyReason,
    FeedConfig,
    FeedInstrument,
    FeedOutcome,
    FeedSender,
    FeedStore,
    InstrumentCounts,
    ParsedFeed,
    SendState,
    SkippedInstrument,
    announcement_region_of,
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
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
)
from agentic_investment_research.domain.evidence.evidence_status import (
    EvidenceState,
    Standing,
)
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedGap,
    FeedItem,
    FeedReason,
    MatchReason,
    changed_upstream,
    feed_gap,
    match_notice,
    normalise_name,
)
from agentic_investment_research.domain.evidence.filings import (
    clock_anomaly,
    in_period,
)
from agentic_investment_research.domain.evidence.update import (
    UpdatePeriod,
    update_period,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason

_logger = logging.getLogger(__name__)
_UPDATED: Event = "announcements_update"
_ANNOUNCEMENT = "announcement"  # not a setting: the kind of evidence of a notice
_SUBJECTS = "announcements"  # not a setting: the prefix of the attempt subjects


@dataclass
class _Counts:
    """What one provider's run counted. Never a name, a title or a text."""

    stored: int = 0
    unchanged: int = 0
    unmatched: int = 0
    ambiguous: int = 0
    other_market: int = 0
    malformed: int = 0
    changed_upstream: int = 0
    in_period: int = 0  # well-formed items of the period, whatever became of them
    anomaly: bool = False
    per_instrument: dict[int, list[int]] = field(
        default_factory=dict
    )  # stored, unchanged

    def instrument(self, instrument_id: int, *, stored: bool) -> None:
        both = self.per_instrument.setdefault(instrument_id, [0, 0])
        both[0 if stored else 1] += 1


@dataclass(frozen=True)
class _Run:
    now: datetime
    first: date
    last: date


class AnnouncementsUpdate:
    def __init__(
        self,
        *,
        store: FeedStore,
        transport: ProviderTransport,
        budget: RequestBudget,
        sleeper: Sleeper,
        clock: Clock,
        config: FeedConfig,
        providers: Mapping[str, AnnouncementsProvider],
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

    def standing(self, instrument: FeedInstrument) -> Standing:
        """What today's settings allow for the instrument. Never sends."""
        name = self._provider_of(instrument)
        if name is None:
            return Standing(
                None,
                (EvidenceState.NOT_COVERED, FeedReason.NO_ANNOUNCEMENTS_SOURCE),
            )
        if name not in self._config.enabled:
            return Standing(name, (EvidenceState.OFF, FeedReason.DISABLED))
        return Standing(name)

    def run(
        self,
        instruments: Sequence[FeedInstrument],
        first: date | None = None,
        last: date | None = None,
    ) -> AnnouncementsResult:
        """Fetch the notices of the instruments' provider. The period is in UTC days,
        both ends inclusive. Without `first`, a provider is asked from the earliest day
        any of its instruments needs: its last answered fetch, at most
        `rules.max_lookback_days` back. A bad period is refused before any request."""
        now = self._clock.now()
        today = now.astimezone(UTC).date()
        last = today if last is None else last
        if last > today:
            raise ValueError("the end of the period is in the future")
        if first is not None and last < first:
            raise ValueError("the end of the period is before its start")
        self._on_progress(Step.ANNOUNCEMENTS, 0, 0)
        skipped: list[SkippedInstrument] = []
        by_provider: dict[str, list[FeedInstrument]] = {}
        off: set[str] = set()
        for instrument in instruments:
            standing = self.standing(instrument)
            name = standing.source
            if name is None:
                skipped.append(
                    SkippedInstrument(
                        instrument.id,
                        FetchState.NOT_FETCHED,
                        FeedReason.NO_ANNOUNCEMENTS_SOURCE,
                    )
                )
            else:
                by_provider.setdefault(name, []).append(instrument)
                if standing.blocked is not None:
                    off.add(name)
        results = tuple(
            self._provider(now, first, last, name, candidates, off=name in off)
            for name, candidates in by_provider.items()
        )
        _report(results, skipped)
        return AnnouncementsResult(
            results,
            tuple(skipped),
            now if any(each.feeds and _answered(each) for each in results) else None,
        )

    # The period

    def _periods(
        self,
        first: date | None,
        last: date,
        name: str,
        candidates: Sequence[FeedInstrument],
    ) -> list[UpdatePeriod]:
        """Each instrument's own period, in the order of `candidates`."""
        if first is not None:
            return [UpdatePeriod(first, last)] * len(candidates)
        days = self._config.lookback_days
        successes = self._store.last_success(_SUBJECTS, name)
        return [
            update_period(successes.get(each.id), last, days, days)
            for each in candidates
        ]

    def _provider_of(self, instrument: FeedInstrument) -> str | None:
        """The announcements provider of the instrument's market, or none."""
        region = announcement_region_of(instrument.market)
        name = None if region is None else self._config.announcements.get(region)
        provider = None if name is None else self._providers.get(name)
        if (
            name is None
            or provider is None
            or region not in provider.descriptor.regions
        ):
            return None
        return name

    # One provider

    def _provider(
        self,
        now: datetime,
        first: date | None,
        last: date,
        name: str,
        candidates: Sequence[FeedInstrument],
        *,
        off: bool,
    ) -> AnnouncementsProviderResult:
        subject = f"announcements:{name}:feed"
        if off:
            # Nothing is requested or stored for a provider that is off
            record_attempt(
                self._store,
                subject=subject,
                source=name,
                at=now,
                state=FetchState.NOT_FETCHED,
                reason=FeedReason.DISABLED,
            )
            return AnnouncementsProviderResult(
                name, Coverage(CoverageStatus.DISABLED, FeedReason.DISABLED)
            )
        periods = self._periods(first, last, name, candidates)
        period = UpdatePeriod(min(each.first for each in periods), last)
        run = _Run(now, period.first, period.last)
        provider = self._providers[name]
        names = [(each.id, each.name) for each in candidates]
        hashes = {
            each.id: dict(self._store.item_hashes(each.id, name)) for each in candidates
        }
        counts = _Counts()
        state = SendState()
        outcomes: list[FeedOutcome] = []
        for feed in provider.feeds():
            outcomes.append(
                self._feed(
                    run, provider, feed.feed, feed.request, state, names, hashes, counts
                )
            )
        failure = next(
            ((each.state, each.reason) for each in outcomes if each.reason), None
        )
        every_failed = all(each.reason is not None for each in outcomes)
        if failure is not None:
            attempt_state, reason = failure
        elif counts.stored:
            attempt_state, reason = FetchState.FETCHED, None
        else:
            attempt_state, reason = FetchState.UNCHANGED, None
        record_attempt(
            self._store,
            subject=subject,
            source=name,
            at=run.now,
            state=attempt_state,
            reason=reason,
        )
        if failure is None:
            # Only when every feed answered has each instrument been checked
            for each in candidates:
                found = counts.per_instrument.get(each.id)
                record_attempt(
                    self._store,
                    subject=f"{_SUBJECTS}:{each.id}",
                    source=name,
                    at=run.now,
                    state=(
                        FetchState.FETCHED
                        if found is not None and found[0]
                        else FetchState.UNCHANGED
                    ),
                )
        coverage = (
            Coverage(CoverageStatus.NOT_FETCHED, _reason(outcomes[0].reason))
            if every_failed and outcomes
            else Coverage(CoverageStatus.COVERED)
        )
        return AnnouncementsProviderResult(
            provider=name,
            coverage=coverage,
            feeds=tuple(outcomes),
            stored=counts.stored,
            unchanged=counts.unchanged,
            unmatched=counts.unmatched,
            ambiguous=counts.ambiguous,
            other_market=counts.other_market,
            malformed=counts.malformed,
            changed_upstream=counts.changed_upstream,
            none_in_period=failure is None and counts.in_period == 0,
            clock_anomaly=counts.anomaly,
            instruments=tuple(
                InstrumentCounts(key, both[0], both[1])
                for key, both in sorted(counts.per_instrument.items())
            ),
            period=period,
            not_checked=_not_checked(periods, outcomes),
        )

    # One feed

    def _feed(
        self,
        run: _Run,
        provider: AnnouncementsProvider,
        feed: str,
        request: ProviderRequest,
        state: SendState,
        names: Sequence[tuple[int, str | None]],
        hashes: dict[int, dict[str, str]],
        counts: _Counts,
    ) -> FeedOutcome:
        name = provider.descriptor.name
        sent = self._sender.send(state, request, name)
        if sent is None:
            return self._failed(feed, Reason.RATE_LIMIT)
        if sent.response is None:
            return self._failed(feed, sent.reason)
        parsed = provider.parse_feed(feed, sent.response, self._config.limits)
        if parsed.reason is not None:
            return self._failed(feed, parsed.reason)
        counts.malformed += parsed.malformed
        before = counts.stored
        self._items(run, provider, parsed, names, hashes, counts)
        return FeedOutcome(
            feed,
            FetchState.FETCHED if counts.stored > before else FetchState.UNCHANGED,
            # Computed from the answer in hand and never stored: a later run whose feed
            # reaches further back reports none (research R9)
            gap=feed_gap(run.first, run.last, parsed.window),
        )

    @staticmethod
    def _failed(feed: str, reason: AnyReason | None) -> FeedOutcome:
        failed, found = failure_state(reason)
        return FeedOutcome(feed, failed, found)

    def _items(
        self,
        run: _Run,
        provider: AnnouncementsProvider,
        parsed: ParsedFeed,
        names: Sequence[tuple[int, str | None]],
        hashes: dict[int, dict[str, str]],
        counts: _Counts,
    ) -> None:
        source = provider.descriptor.name
        entities = provider.descriptor.entities
        for item in parsed.items:
            if item.published_at is not None and not in_period(
                item.published_at, run.first, run.last
            ):
                continue
            counts.in_period += 1
            if entities and normalise_name(item.category_entity or "") not in entities:
                counts.other_market += 1
                continue
            found = match_notice(item.title, names)
            if found.instrument_id is None:
                if found.reason is MatchReason.AMBIGUOUS_INSTRUMENT:
                    counts.ambiguous += 1
                else:
                    counts.unmatched += 1
                continue
            self._store_item(source, found.instrument_id, item, hashes, counts)

    def _store_item(
        self,
        source: str,
        instrument_id: int,
        item: FeedItem,
        hashes: dict[int, dict[str, str]],
        counts: _Counts,
    ) -> None:
        stored = hashes[instrument_id].get(item.provider_item_id)
        if stored is not None:
            if changed_upstream(stored, item.content_hash):
                # Never stored again: a correction is a new item only with a new id
                counts.changed_upstream += 1
            else:
                counts.unchanged += 1
                counts.instrument(instrument_id, stored=False)
            return
        record = evidence_item(
            _ANNOUNCEMENT, instrument_id, source, item, self._clock.now()
        )
        if self._store.add_item(record):
            counts.stored += 1
            counts.instrument(instrument_id, stored=True)
            counts.anomaly = counts.anomaly or clock_anomaly(
                record.published_at, record.retrieved_at
            )
        else:
            counts.unchanged += 1  # another run stored it first
            counts.instrument(instrument_id, stored=False)
        hashes[instrument_id][item.provider_item_id] = item.content_hash


def _not_checked(
    periods: Sequence[UpdatePeriod], outcomes: Sequence[FeedOutcome]
) -> tuple[tuple[FeedGap, int], ...]:
    """How many instruments were not checked on each range of days: its own look-back
    range, and what a feed did not reach of its own period. Ranges that overlap or touch
    are one range, so a day is counted once however many feeds missed it (REQ-010)."""
    counts: Counter[FeedGap] = Counter()
    for period in periods:
        found = {
            FeedGap(max(each.gap.first, period.first), each.gap.last)
            for each in outcomes
            if each.gap is not None and each.gap.last >= period.first
        }
        if period.unchecked is not None:
            found.add(period.unchecked)
        counts.update(_joined(found))
    return tuple(counts.items())


def _joined(gaps: Iterable[FeedGap]) -> list[FeedGap]:
    """The same days as ranges that neither overlap nor touch, oldest first."""
    joined: list[FeedGap] = []
    for gap in sorted(gaps, key=lambda each: (each.first, each.last)):
        if joined and gap.first <= joined[-1].last + timedelta(days=1):
            last = max(joined[-1].last, gap.last)
            joined[-1] = FeedGap(joined[-1].first, last)
        else:
            joined.append(gap)
    return joined


def _report(
    results: Sequence[AnnouncementsProviderResult], skipped: Sequence[SkippedInstrument]
) -> None:
    """One event for the run, with counts only: no name, title, address, text or key."""
    outcomes = [outcome for each in results for outcome in each.feeds]
    _logger.info(
        _UPDATED,
        extra={
            "stored": sum(each.stored for each in results),
            "unchanged": sum(each.unchanged for each in results),
            "unmatched": sum(each.unmatched for each in results),
            "ambiguous": sum(each.ambiguous for each in results),
            "other_market": sum(each.other_market for each in results),
            "malformed": sum(each.malformed for each in results),
            "changed_upstream": sum(each.changed_upstream for each in results),
            "gaps": sum(len(each.gaps) for each in results),
            "failed": sum(1 for each in outcomes if each.state is FetchState.FAILED),
            "not_fetched": len(skipped)
            + sum(1 for each in outcomes if each.state is FetchState.NOT_FETCHED)
            + sum(
                1
                for each in results
                if not each.feeds and each.coverage.status is CoverageStatus.DISABLED
            ),
        },
    )


def _answered(result: AnnouncementsProviderResult) -> bool:
    return any(
        each.state in (FetchState.FETCHED, FetchState.UNCHANGED)
        for each in result.feeds
    )


def _reason(reason: AnyReason | None) -> Reason | FeedReason:
    return reason or Reason.INVALID_RESPONSE
