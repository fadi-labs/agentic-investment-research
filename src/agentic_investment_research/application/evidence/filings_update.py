"""The filings update: match a company, store its filings, store its fundamentals
(spec 024, research R9).

Each instrument has three sections, match, filings and fundamentals, and each reports its
own state and reason: a failed section never changes or hides another's result, and one
company's failure never stops the next. Every request goes through `send_with_retries`,
the one retry, rate-limit and failure mechanism of the providers. Nothing here logs a
ticker, company number, address, contact or text.
"""

import hashlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.filings import (
    AnyReason,
    CompanyDirectory,
    DocumentResult,
    FactsResult,
    FilingListResult,
    FilingsConfig,
    FilingsFetchResult,
    FilingsInstrument,
    FilingsProvider,
    FilingsStore,
    Section,
    SectionAttempt,
    covers,
    region_of,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    ProviderRules,
    RequestBudget,
    Sleeper,
)
from agentic_investment_research.application.market.market_requests import (
    RequestObserver,
    SendResult,
    send_with_retries,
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
from agentic_investment_research.domain.evidence.filings import (
    CompanyMatch,
    EvidenceItem,
    Filing,
    FilingsReason,
    Fundamental,
    clock_anomaly,
)
from agentic_investment_research.domain.evidence.update import (
    UpdatePeriod,
    update_period,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.domain.portfolio.instruments import ETF

_SECTIONS = (Section.MATCH, Section.FILINGS, Section.FUNDAMENTALS)
_FILING = "filing"  # not a setting: the kind of evidence item of a filing


_logger = logging.getLogger(__name__)
_UPDATED: Event = "filings_update"


@dataclass
class _Run:
    """What one run shares: its time and period, and whether a limit was reached."""

    now: datetime
    first: date | None  # the caller's, else each instrument and section has its own
    last: date
    blocked: bool = False  # a provider said or showed that its limit is used up
    sent: int = 0
    results: list[FilingsFetchResult] = field(default_factory=list)
    # The filings that this run listed for an instrument, for the times of its figures
    listed: dict[int, FilingListResult] = field(default_factory=dict)
    # The last answered fetches, by source and section, read before the run saves any
    successes: dict[tuple[str, Section], Mapping[int, datetime]] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class _Listed:
    """The filings of a period, if there is a list, and a failure of a part of it."""

    listing: FilingListResult | None
    failure: tuple[FetchState, AnyReason] | None


class FilingsUpdate:
    def __init__(
        self,
        *,
        store: FilingsStore,
        transport: ProviderTransport,
        budget: RequestBudget,
        sleeper: Sleeper,
        clock: Clock,
        config: FilingsConfig,
        providers: dict[str, FilingsProvider],
        observer: RequestObserver | None = None,
        on_wait: Callable[[str, int], None] | None = None,
        on_progress: Progress = no_progress,
    ) -> None:
        self._store = store
        self._transport = transport
        self._budget = budget
        self._sleeper = sleeper
        self._clock = clock
        self._config = config
        self._providers = providers
        self._observer = observer
        self._on_wait = on_wait
        self._on_progress = on_progress

    def last_success(self) -> Mapping[int, datetime]:
        """When each instrument was last checked: the older of its filings and its
        fundamentals. An instrument with a section never fetched is left out."""
        found: dict[int, datetime] = {}
        for source in set(self._config.providers.values()):
            filings = self._store.last_success(source, Section.FILINGS)
            figures = self._store.last_success(source, Section.FUNDAMENTALS)
            for key in filings.keys() & figures.keys():
                found[key] = min(filings[key], figures[key])
        return found

    def standing(self, instrument: FilingsInstrument) -> Standing:
        """What today's settings allow for the instrument. Never sends."""
        # A fund files nothing as a company, so no source is asked (spec 038)
        if instrument.type == ETF:
            return Standing(None, (EvidenceState.NOT_COVERED, FilingsReason.FUND))
        provider = self._provider_of(instrument)
        if provider is None:
            return Standing(
                None, (EvidenceState.NOT_COVERED, FilingsReason.NO_FILINGS_SOURCE)
            )
        source = provider.descriptor.name
        if provider.descriptor.needs_contact and source not in self._config.contacts:
            return Standing(source, (EvidenceState.OFF, FilingsReason.NO_CONTACT))
        # The adapter's own rule, over an empty list: it needs no request
        if provider.match(instrument, ()).reason is FilingsReason.NO_TICKER:
            return Standing(
                source, (EvidenceState.NOT_FETCHED, FilingsReason.NO_TICKER)
            )
        return Standing(source)

    def run(
        self,
        instruments: Sequence[FilingsInstrument],
        first: date | None = None,
        last: date | None = None,
    ) -> tuple[FilingsFetchResult, ...]:
        """Fetch the filings and fundamentals of the instruments. The period is in UTC
        days, both ends inclusive. Without `first`, each instrument and section has its
        own: `evidence.lookback_days` for its first fetch, else from the last answered
        one, at most `rules.max_lookback_days` back. A bad period is refused before any
        request."""
        now = self._clock.now()
        today = now.astimezone(UTC).date()
        last = today if last is None else last
        if last > today:
            raise ValueError("the end of the period is in the future")
        if first is not None and last < first:
            raise ValueError("the end of the period is before its start")
        run = _Run(now=now, first=first, last=last)
        for number, instrument in enumerate(instruments, start=1):
            self._on_progress(Step.FILINGS, number, len(instruments))
            self._instrument(run, instrument)
        self._report(run)
        return tuple(run.results)

    @staticmethod
    def _report(run: "_Run") -> None:
        """One event for the run, with counts only: no name, number, address or text."""
        results = run.results
        kept = (FetchState.FETCHED, FetchState.UNCHANGED)
        _logger.info(
            _UPDATED,
            extra={
                "companies_matched": sum(
                    1 for r in results if r.section is Section.MATCH and r.state in kept
                ),
                "filings_stored": sum(
                    r.stored for r in results if r.section is Section.FILINGS
                ),
                "filings_unchanged": sum(
                    r.unchanged for r in results if r.section is Section.FILINGS
                ),
                "failed": sum(1 for r in results if r.state is FetchState.FAILED),
                "not_fetched": sum(
                    1 for r in results if r.state is FetchState.NOT_FETCHED
                ),
            },
        )

    # The period

    def _period(
        self, run: _Run, instrument_id: int, source: str, section: Section
    ) -> UpdatePeriod:
        if run.first is not None:
            return UpdatePeriod(run.first, run.last)
        key = (source, section)
        if key not in run.successes:
            run.successes[key] = self._store.last_success(source, section)
        return update_period(
            run.successes[key].get(instrument_id),
            run.last,
            self._config.max_lookback_days,
            self._config.lookback_days,
        )

    # One instrument

    def _instrument(self, run: _Run, instrument: FilingsInstrument) -> None:
        standing = self.standing(instrument)
        if standing.source is None:  # a fund, or no source for the market
            assert standing.blocked is not None
            self._skip(run, instrument, FilingsReason(standing.blocked[1]))
            return
        provider = self._provider_of(instrument)
        assert provider is not None
        start = len(run.results)
        if standing.blocked == (EvidenceState.OFF, FilingsReason.NO_CONTACT):
            # Nothing is requested or stored without it (threat T11)
            self._skip(run, instrument, FilingsReason.NO_CONTACT)
        else:
            # An instrument without a ticker goes on: its match records why
            self._covered(run, provider, instrument)
        name = provider.descriptor.name
        run.results[start:] = [
            replace(each, source=name) for each in run.results[start:]
        ]

    def _covered(
        self, run: _Run, provider: FilingsProvider, instrument: FilingsInstrument
    ) -> None:
        source = provider.descriptor.name
        periods = {
            section: self._period(run, instrument.id, source, section)
            for section in _SECTIONS[1:]
        }
        found, match = self._match(run, provider, instrument)
        run.results.append(found)
        if match is None:
            # Nothing else is fetched for an instrument without a company. A failed
            # request leaves the period due, "no such company" does not
            for section in _SECTIONS[1:]:
                run.results.append(
                    FilingsFetchResult(
                        instrument.id,
                        section,
                        FetchState.NOT_FETCHED,
                        found.reason,
                        period=(
                            periods[section]
                            if isinstance(found.reason, Reason)
                            else None
                        ),
                    )
                )
            return
        assert match.company_id is not None
        company = match.company_id
        period = periods[Section.FILINGS]
        filings = self._filings(run, provider, instrument, company, period)
        run.results.append(replace(filings, period=period))
        period = periods[Section.FUNDAMENTALS]
        figures = self._fundamentals(run, provider, instrument, company, period)
        run.results.append(replace(figures, period=period))

    def _provider_of(self, instrument: FilingsInstrument) -> FilingsProvider | None:
        region = region_of(instrument.market)
        name = None if region is None else self._config.providers.get(region)
        provider = None if name is None else self._providers.get(name)
        if provider is None or not covers(provider.descriptor, instrument):
            return None
        return provider

    def _skip(
        self, run: _Run, instrument: FilingsInstrument, reason: AnyReason
    ) -> None:
        """Every section is not fetched, and nothing is stored or sent."""
        for section in _SECTIONS:
            run.results.append(
                FilingsFetchResult(
                    instrument.id, section, FetchState.NOT_FETCHED, reason
                )
            )

    # Sending

    def _send(
        self, run: _Run, request: ProviderRequest, source: str
    ) -> SendResult | None:
        """Send through the one request path. None when a limit was reached before."""
        if run.blocked:
            return None
        rules: ProviderRules = self._config.rules[source]
        sent = send_with_retries(
            transport=self._transport,
            request=request,
            budget=self._budget,
            sleeper=self._sleeper,
            clock=self._clock,
            limit=rules.rate_limit,
            max_retries=rules.max_retries,
            timeout_seconds=rules.timeout_seconds,
            observer=self._observer,
            on_wait=self._on_wait,
        )
        run.sent += sent.attempts
        if sent.reason is Reason.RATE_LIMIT:
            run.blocked = True
        return sent

    def _record(
        self,
        run: _Run,
        instrument_id: int | None,
        section: Section,
        source: str,
        state: FetchState,
        reason: AnyReason | None = None,
    ) -> None:
        answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
        self._store.save_attempt(
            SectionAttempt(
                instrument_id,
                section,
                source,
                run.now,
                state,
                reason,
                run.now if answered else None,
            )
        )

    @staticmethod
    def _failure(reason: AnyReason | None) -> tuple[FetchState, AnyReason]:
        """A rate limit is a skip, and any other reason a failure (Phase 2)."""
        reason = reason or Reason.INVALID_RESPONSE
        if reason is Reason.RATE_LIMIT:
            return FetchState.NOT_FETCHED, reason
        return FetchState.FAILED, reason

    # Section 1: the company

    def _match(
        self, run: _Run, provider: FilingsProvider, instrument: FilingsInstrument
    ) -> tuple[FilingsFetchResult, CompanyMatch | None]:
        source = provider.descriptor.name
        ttl = timedelta(days=self._config.reference_data_days)
        stored = self._store.match(instrument.id, source)
        if stored is not None and stored.matched_at is not None:
            # A match made for another ticker is not the match of this instrument
            if (
                stored.ticker is not None
                and stored.ticker == instrument.ticker
                and run.now - stored.matched_at < ttl
            ):
                return (
                    FilingsFetchResult(
                        instrument.id,
                        Section.MATCH,
                        FetchState.UNCHANGED,
                        retrieved_at=stored.matched_at,
                    ),
                    stored,
                )
        directory = self._directory(run, provider, ttl)
        if isinstance(directory, tuple):
            state, reason = directory
            self._record(run, instrument.id, Section.MATCH, source, state, reason)
            return FilingsFetchResult(instrument.id, Section.MATCH, state, reason), None
        found = provider.match(instrument, directory.entries)
        if found.company_id is None:
            reason = found.reason or FilingsReason.COMPANY_NOT_FOUND
            self._record(
                run,
                instrument.id,
                Section.MATCH,
                source,
                FetchState.NOT_FETCHED,
                reason,
            )
            return (
                FilingsFetchResult(
                    instrument.id, Section.MATCH, FetchState.NOT_FETCHED, reason
                ),
                None,
            )
        assert found.company_name is not None and found.basis is not None
        match = CompanyMatch(
            instrument_id=instrument.id,
            source=source,
            company_id=found.company_id,
            company_name=found.company_name,
            basis=found.basis,
            matched_at=run.now,
            ticker=instrument.ticker,
        )
        self._store.save_match(match)
        self._record(run, instrument.id, Section.MATCH, source, FetchState.FETCHED)
        return (
            FilingsFetchResult(
                instrument.id, Section.MATCH, FetchState.FETCHED, retrieved_at=run.now
            ),
            match,
        )

    def _directory(
        self, run: _Run, provider: FilingsProvider, ttl: timedelta
    ) -> CompanyDirectory | tuple[FetchState, AnyReason]:
        """The company list: the stored one inside the TTL, else a new one, and the old
        one when the refresh fails. Or the state and reason when there is none."""
        source = provider.descriptor.name
        stored = self._store.directory(source)
        if stored is not None and run.now - stored.fetched_at < ttl:
            return stored
        request = provider.company_directory()
        if request is None:
            return CompanyDirectory((), run.now)
        sent = self._send(run, request, source)
        if sent is None:
            state, reason = self._failure(Reason.RATE_LIMIT)
        elif sent.response is None:
            state, reason = self._failure(sent.reason)
        else:
            parsed = provider.parse_company_directory(sent.response)
            if parsed.reason is None:
                self._store.replace_directory(source, parsed.entries, run.now)
                self._record(run, None, Section.MATCH, source, FetchState.FETCHED)
                return CompanyDirectory(parsed.entries, run.now)
            state, reason = self._failure(parsed.reason)
        self._record(run, None, Section.MATCH, source, state, reason)
        # A failed refresh keeps the old list
        return stored if stored is not None else (state, reason)

    # Section 2: the filings

    def _filings(
        self,
        run: _Run,
        provider: FilingsProvider,
        instrument: FilingsInstrument,
        company: str,
        period: UpdatePeriod,
    ) -> FilingsFetchResult:
        source = provider.descriptor.name
        region = region_of(instrument.market)
        assert region is not None
        types = self._config.types[region]
        listed = self._list(run, provider, company, types, period.first)
        failure = listed.failure
        if listed.listing is None:
            assert failure is not None
            self._record(run, instrument.id, Section.FILINGS, source, *failure)
            return FilingsFetchResult(instrument.id, Section.FILINGS, *failure)
        listing = listed.listing
        run.listed[instrument.id] = listing
        stored_ids = self._store.filing_ids(instrument.id, source)
        stored = unchanged = 0
        anomaly = False
        for filing in listing.filings:
            if filing.provider_item_id in stored_ids:
                unchanged += 1
                continue
            outcome = self._document(run, provider, company, filing)
            if isinstance(outcome, tuple):
                # Not stored, so the next run tries it again; the others go on
                failure = failure or outcome
                if run.blocked:
                    break
                continue
            item = self._item(instrument, source, filing, outcome)
            if self._store.add_filing(item):
                stored += 1
                anomaly = anomaly or clock_anomaly(item.published_at, item.retrieved_at)
            else:
                unchanged += 1  # another run stored it first
        if failure is not None:
            state, reason = failure
        elif stored:
            state, reason = FetchState.FETCHED, None
        else:
            state, reason = FetchState.UNCHANGED, None
        self._record(run, instrument.id, Section.FILINGS, source, state, reason)
        return FilingsFetchResult(
            instrument.id,
            Section.FILINGS,
            state,
            reason,
            stored=stored,
            unchanged=unchanged,
            none_in_period=failure is None and not listing.filings,
            clock_anomaly=anomaly,
            retrieved_at=None if failure else run.now,
        )

    def _list(
        self,
        run: _Run,
        provider: FilingsProvider,
        company: str,
        types: Sequence[str],
        first: date,
    ) -> _Listed:
        """The filings of the period, with those of the older lists that it reaches into.
        An older list that fails is a failure of the section, and the rest is kept."""
        source = provider.descriptor.name
        sent = self._send(run, provider.filings(company, first, run.last), source)
        if sent is None:
            return _Listed(None, self._failure(Reason.RATE_LIMIT))
        if sent.response is None:
            return _Listed(None, self._failure(sent.reason))
        listing = provider.parse_filings(sent.response, company, first, run.last, types)
        if listing.reason is not None:
            return _Listed(None, self._failure(listing.reason))
        failure: tuple[FetchState, AnyReason] | None = None
        filings = list(listing.filings)
        accepted = dict(listing.accepted)
        for request in provider.older_filings(listing, first, run.last):
            older = self._send(run, request, source)
            if older is None or older.response is None:
                failure = failure or self._failure(
                    Reason.RATE_LIMIT if older is None else older.reason
                )
                if run.blocked:
                    break
                continue
            parsed = provider.parse_filings(
                older.response, company, first, run.last, types
            )
            if parsed.reason is not None:
                failure = failure or self._failure(parsed.reason)
                continue
            filings.extend(parsed.filings)
            accepted.update(parsed.accepted)
        merged = FilingListResult(
            tuple(filings), accepted, listing.older, listing.skipped
        )
        return _Listed(merged, failure)

    def _document(
        self,
        run: _Run,
        provider: FilingsProvider,
        company: str,
        filing: Filing,
    ) -> DocumentResult | tuple[FetchState, AnyReason]:
        """The text of a filing. A filing that cannot be named safely has none, and is
        still evidence. A failed request is a failure and the filing is not stored."""
        request = provider.document(company, filing)
        if request is None:
            return DocumentResult(
                hashlib.sha256(b"").hexdigest(), reason=FilingsReason.TEXT_UNAVAILABLE
            )
        sent = self._send(run, request, provider.descriptor.name)
        if sent is None:
            return self._failure(Reason.RATE_LIMIT)
        if sent.response is None:
            return self._failure(sent.reason)
        return provider.parse_document(sent.response, self._config.text_limit_chars)

    def _item(
        self,
        instrument: FilingsInstrument,
        source: str,
        filing: Filing,
        document: DocumentResult,
    ) -> EvidenceItem:
        return EvidenceItem(
            kind=_FILING,
            instrument_id=instrument.id,
            source=source,
            provider_item_id=filing.provider_item_id,
            url=filing.url,
            title=filing.title,
            published_at=filing.published_at,
            published_reason=(
                FilingsReason.NO_ACCEPTANCE_TIME
                if filing.published_at is None
                else None
            ),
            retrieved_at=self._clock.now(),
            content_hash=document.content_hash,
            filing_type=filing.filing_type,
            text=document.text,
            text_reason=document.reason if document.text is None else None,
            truncated=document.truncated if document.text is not None else None,
            original_size=document.original_size if document.text is not None else None,
        )

    # Section 3: the fundamentals

    def _fundamentals(
        self,
        run: _Run,
        provider: FilingsProvider,
        instrument: FilingsInstrument,
        company: str,
        period: UpdatePeriod,
    ) -> FilingsFetchResult:
        source = provider.descriptor.name
        region = region_of(instrument.market)
        assert region is not None
        types = self._config.types[region]
        sent = self._send(run, provider.facts(company), source)
        if sent is None or sent.response is None:
            return self._fundamentals_failed(
                run,
                instrument,
                source,
                Reason.RATE_LIMIT if sent is None else sent.reason,
            )
        # The time of each filing: the stored ones, and the lists read in this run
        published = dict(self._store.filing_times(instrument.id, source))
        listing = run.listed.get(instrument.id)
        if listing is not None:
            for accession, time in listing.accepted.items():
                published.setdefault(accession, time)
        parsed = provider.parse_facts(sent.response, company, published, types)
        if parsed.reason is not None:
            return self._fundamentals_failed(run, instrument, source, parsed.reason)
        failure: tuple[FetchState, AnyReason] | None = None
        if parsed.unlisted and listing is not None:
            more, failure = self._times(run, provider, company, listing, parsed, types)
            if more:
                published.update(more)
                parsed = provider.parse_facts(sent.response, company, published, types)
        rows = [
            Fundamental(
                instrument_id=instrument.id,
                source=source,
                concept=each.concept,
                value=each.value,
                unit=each.unit,
                source_tag=each.source_tag,
                period_start=each.period_start,
                period_end=each.period_end,
                period_type=each.period_type,
                fiscal_year=each.fiscal_year,
                fiscal_period=each.fiscal_period,
                provider_item_id=each.provider_item_id,
                published_at=each.published_at,
                published_reason=each.published_reason,
                retrieved_at=self._clock.now(),
            )
            for each in parsed.facts
            if self._in_scope(period.first, run.last, each.period_end, each.filed)
        ]
        added = self._store.add_fundamentals(rows)
        # Why a figure was not read, for the reads to give (REQ-012)
        self._store.save_unavailable(
            instrument.id, source, parsed.unavailable, self._clock.now()
        )
        if failure is not None:
            state, reason = failure
        else:
            state, reason = (
                (FetchState.FETCHED if added else FetchState.UNCHANGED),
                None,
            )
        self._record(run, instrument.id, Section.FUNDAMENTALS, source, state, reason)
        return FilingsFetchResult(
            instrument.id,
            Section.FUNDAMENTALS,
            state,
            reason,
            stored=added,
            unchanged=len(rows) - added,
            retrieved_at=None if failure else run.now,
            unavailable=dict(parsed.unavailable),
        )

    @staticmethod
    def _in_scope(
        first: date, last: date, period_end: date, filed: date | None
    ) -> bool:
        """A figure of a period that ends in the look-back, or of a filing made in it."""
        return period_end >= first or (filed is not None and first <= filed <= last)

    def _fundamentals_failed(
        self,
        run: _Run,
        instrument: FilingsInstrument,
        source: str,
        reason: AnyReason | None,
    ) -> FilingsFetchResult:
        state, found = self._failure(reason)
        self._record(run, instrument.id, Section.FUNDAMENTALS, source, state, found)
        return FilingsFetchResult(instrument.id, Section.FUNDAMENTALS, state, found)

    def _times(
        self,
        run: _Run,
        provider: FilingsProvider,
        company: str,
        listing: FilingListResult,
        parsed: FactsResult,
        types: Sequence[str],
    ) -> tuple[dict[str, datetime | None], tuple[FetchState, AnyReason] | None]:
        """The times of the filings that figures name and no list read has, from the
        older lists that cover their dates. What cannot be read leaves the figure
        marked, and a failed list is a failure of the section."""
        first, last = min(parsed.unlisted), max(parsed.unlisted)
        found: dict[str, datetime | None] = {}
        failure: tuple[FetchState, AnyReason] | None = None
        source = provider.descriptor.name
        for request in provider.older_filings(listing, first, last):
            sent = self._send(run, request, source)
            if sent is None or sent.response is None:
                failure = failure or self._failure(
                    Reason.RATE_LIMIT if sent is None else sent.reason
                )
                if run.blocked:
                    break
                continue
            older = provider.parse_filings(sent.response, company, first, last, types)
            if older.reason is not None:
                failure = failure or self._failure(older.reason)
                continue
            found.update(older.accepted)
        return found, failure
