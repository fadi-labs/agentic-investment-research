"""Filings: the port of a filings provider, its values and the store (spec 024).

Market-neutral: nothing here names a provider, a form code or an identifier format.
Like a price adapter, a filings adapter builds requests and parses responses and never
sends. `filings_update` sends them through `send_with_retries`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from agentic_investment_research.application.market.market_data import ProviderRules
from agentic_investment_research.application.settings.settings_models import (
    RateLimit,
    Settings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.evidence.filings import (
    CompanyMatch,
    Concept,
    EvidenceItem,
    Filing,
    FilingsReason,
    Fundamental,
    FundamentalKey,
    FundamentalValue,
    MatchBasis,
    PeriodType,
)
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason

# The region of each market, once. A provider serves one or more regions, chosen by the
# `filings` key of `providers.yaml`. Another market has no filings provider
FILINGS_REGIONS: Mapping[str, str] = {
    "XNYS": "us",  # not a setting: the region of a market
    "XNAS": "us",  # not a setting: the region of a market
    "ARCX": "us",  # not a setting: the region of a market
    "XASE": "us",  # not a setting: the region of a market
}

type AnyReason = Reason | FilingsReason


@dataclass(frozen=True)
class FilingsDescriptor:
    """What an adapter declares about itself (REQ-001)."""

    name: str  # as in `providers.yaml`
    regions: frozenset[str]
    isin_prefixes: tuple[
        str, ...
    ]  # an instrument whose ISIN starts otherwise is skipped
    needs_contact: bool
    rate_limit: RateLimit
    types_setting: str  # the setting that lists the filing types it fetches


@dataclass(frozen=True)
class FilingsInstrument:
    """What an adapter may know of an instrument: never its name, quantity or value."""

    id: int
    isin: str
    market: str
    ticker: str | None
    type: str | None = None  # `stock` or `etf`, where known


@dataclass(frozen=True)
class DirectoryEntry:
    """One company of a provider's list: its ticker as the adapter normalises it."""

    ticker: str
    company_id: str
    company_name: str


@dataclass(frozen=True)
class CompanyDirectory:
    entries: tuple[DirectoryEntry, ...]
    fetched_at: datetime


@dataclass(frozen=True)
class DirectoryResult:
    entries: tuple[DirectoryEntry, ...] = ()
    reason: AnyReason | None = None


@dataclass(frozen=True)
class MatchResult:
    """One company, or why there is none."""

    company_id: str | None = None
    company_name: str | None = None
    basis: MatchBasis | None = None
    reason: FilingsReason | None = None


@dataclass(frozen=True)
class OlderList:
    """An older list of filings, and the dates it covers."""

    name: str
    first: date
    last: date


@dataclass(frozen=True)
class FilingListResult:
    """The filings of a period, or why there are none. `accepted` holds the publication
    time of every listed filing of a configured type, whatever its date, so that a
    figure can be given the time of the filing that reported it."""

    filings: tuple[Filing, ...] = ()
    accepted: Mapping[str, datetime | None] = field(default_factory=dict)
    older: tuple[OlderList, ...] = ()
    skipped: int = 0  # entries that could not be read
    reason: AnyReason | None = None


@dataclass(frozen=True)
class DocumentResult:
    """The main document as stored: hash of the body as received, then the text."""

    content_hash: str
    text: str | None = None
    truncated: bool | None = None
    original_size: int | None = None
    reason: FilingsReason | None = None  # `text_unavailable` when there is no text


@dataclass(frozen=True, kw_only=True)
class ParsedFundamental:
    """One figure as an adapter read it, before the instrument and time are added."""

    concept: Concept
    value: Decimal
    unit: str
    source_tag: str
    period_start: date | None
    period_end: date
    period_type: PeriodType
    fiscal_year: int | None
    fiscal_period: str | None
    provider_item_id: str
    filed: date | None
    published_at: datetime | None
    published_reason: FilingsReason | None


@dataclass(frozen=True)
class FactsResult:
    """The figures of a company. A concept that was not read is in `unavailable` with
    its reason, never as a zero. `unlisted` holds the filing dates of figures whose
    filing has no known publication time, so that older lists can be read."""

    facts: tuple[ParsedFundamental, ...] = ()
    unavailable: Mapping[Concept, FilingsReason] = field(default_factory=dict)
    unlisted: tuple[date, ...] = ()
    reason: AnyReason | None = None


class FilingsProvider(Protocol):
    @property
    def descriptor(self) -> FilingsDescriptor: ...

    def company_directory(self) -> ProviderRequest | None:
        """The request for the provider's company list, or none if it matches without."""
        ...

    def parse_company_directory(self, response: Response) -> DirectoryResult: ...

    def match(
        self, instrument: FilingsInstrument, directory: Sequence[DirectoryEntry]
    ) -> MatchResult:
        """A pure function over the stored list. Never a request."""
        ...

    def filings(self, company_id: str, first: date, last: date) -> ProviderRequest: ...

    def parse_filings(
        self,
        response: Response,
        company_id: str,
        first: date,
        last: date,
        types: Sequence[str],
    ) -> FilingListResult: ...

    def older_filings(
        self, listing: FilingListResult, first: date, last: date
    ) -> Sequence[ProviderRequest]:
        """The requests for older lists that reach into the dates."""
        ...

    def document(self, company_id: str, filing: Filing) -> ProviderRequest | None:
        """The request for the main document, or none if it cannot be named safely."""
        ...

    def parse_document(self, response: Response, limit: int) -> DocumentResult: ...

    def facts(self, company_id: str) -> ProviderRequest: ...

    def parse_facts(
        self,
        response: Response,
        company_id: str,
        published: Mapping[str, datetime | None],
        types: Sequence[str],
    ) -> FactsResult: ...


class Section(StrEnum):
    MATCH = "match"
    FILINGS = "filings"
    FUNDAMENTALS = "fundamentals"


@dataclass(frozen=True)
class SectionAttempt:
    """The latest attempt of one section of one instrument, or of the company list
    (`instrument_id` none). No body, address or value."""

    instrument_id: int | None
    section: Section
    source: str
    attempted_at: datetime
    state: FetchState
    reason: AnyReason | None = None
    retrieved_at: datetime | None = None


class FilingsStore(Protocol):
    def directory(self, source: str) -> CompanyDirectory | None: ...

    def replace_directory(
        self, source: str, entries: Sequence[DirectoryEntry], fetched_at: datetime
    ) -> None:
        """Replace the whole list of the source in one transaction."""
        ...

    def match(self, instrument_id: int, source: str) -> CompanyMatch | None: ...

    def save_match(self, match: CompanyMatch) -> None:
        """Store a found match, replacing the earlier one of the instrument."""
        ...

    def filing_times(
        self, instrument_id: int, source: str
    ) -> Mapping[str, datetime | None]:
        """The publication time of each stored filing, by the provider's filing id."""
        ...

    def filing_ids(self, instrument_id: int, source: str) -> frozenset[str]: ...

    def add_filing(self, item: EvidenceItem) -> bool:
        """Whether the item was added. A stored filing is never changed."""
        ...

    def add_fundamentals(self, rows: Sequence[Fundamental]) -> int:
        """How many rows were added."""
        ...

    def fundamentals(
        self, instrument_id: int, as_of: datetime
    ) -> dict[FundamentalKey, Fundamental]:
        """Per concept and period, the figure of the latest filing published at or before
        `as_of` (ADR-0013)."""
        ...

    def save_unavailable(
        self,
        instrument_id: int,
        source: str,
        reasons: Mapping[Concept, FilingsReason],
        recorded_at: datetime,
    ) -> None:
        """Record why each concept had no figure in the last fetch of the company, in
        place of what the earlier fetch recorded. A concept not in `reasons` had a
        figure, so it has no reason."""
        ...

    def fundamental(
        self,
        instrument_id: int,
        concept: Concept,
        period_type: PeriodType,
        period_end: date,
        as_of: datetime,
    ) -> FundamentalValue:
        """One figure as of the time, or `Unavailable` with the reason the last fetch
        recorded (REQ-012). Never a zero."""
        ...

    def save_attempt(self, attempt: SectionAttempt) -> None: ...

    def last_success(self, source: str, section: Section) -> Mapping[int, datetime]:
        """The time of the last answered fetch of the section, by instrument id. A
        failed or skipped attempt does not move it."""
        ...


@dataclass(frozen=True)
class FilingsConfig:
    """The settings that the use case reads, as values."""

    providers: Mapping[str, str]  # region to provider name
    types: Mapping[str, tuple[str, ...]]  # region to the filing types
    rules: Mapping[str, ProviderRules]  # provider name to its limit, timeout, retries
    contacts: frozenset[str]  # the providers whose contact is set
    text_limit_chars: int
    lookback_days: int  # the period of an instrument's first fetch
    max_lookback_days: int  # how far back a later fetch may start
    reference_data_days: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "FilingsConfig":
        providers = settings.providers
        chosen = {region: name for region, name in providers.filings}
        rules: dict[str, ProviderRules] = {}
        for name in set(chosen.values()):
            each = getattr(providers, name)
            rules[name] = ProviderRules(
                rate_limit=each.rate_limit,
                timeout_seconds=each.timeout_seconds,
                max_retries=each.max_retries,
                has_key=True,  # not a setting: a provider with a contact needs no key
            )
        return cls(
            providers=chosen,
            types={
                region: tuple(getattr(settings.rules, f"filing_types_{region}"))
                for region in chosen
            },
            rules=rules,
            contacts=frozenset(
                name for name in chosen.values() if providers.contact_of(name)
            ),
            text_limit_chars=settings.evidence.text_limit_chars,
            lookback_days=settings.evidence.lookback_days,
            max_lookback_days=settings.rules.max_lookback_days,
            reference_data_days=providers.cache_ttl.reference_data_days,
        )


@dataclass(frozen=True)
class FilingsFetchResult:
    """The outcome of one section of one instrument."""

    instrument_id: int
    section: Section
    state: FetchState
    reason: AnyReason | None = None
    stored: int = 0
    unchanged: int = 0
    none_in_period: bool = False
    clock_anomaly: bool = False  # flagged here, never in the stored record
    retrieved_at: datetime | None = None
    # Figures that were not read, with why. A figure that is unavailable has no row
    unavailable: Mapping[Concept, FilingsReason] = field(default_factory=dict)
    source: str | None = None  # the provider, none when no provider serves it
    period: UpdatePeriod | None = None  # none when nothing was due to be asked


def region_of(market: str) -> str | None:
    return FILINGS_REGIONS.get(market)


def covers(descriptor: FilingsDescriptor, instrument: FilingsInstrument) -> bool:
    """Whether the adapter serves the instrument by region and ISIN prefix."""
    region = region_of(instrument.market)
    return (
        region is not None
        and region in descriptor.regions
        and instrument.isin.upper().startswith(descriptor.isin_prefixes)
    )
