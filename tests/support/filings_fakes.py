"""In-memory fakes of the filings ports, shared by the unit tests (spec 024).

They keep what they were asked. Nothing here sleeps or reads the network.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx

from agentic_investment_research.application.evidence.filings import (
    CompanyDirectory,
    DirectoryEntry,
    DirectoryResult,
    DocumentResult,
    FactsResult,
    FilingListResult,
    FilingsConfig,
    FilingsDescriptor,
    FilingsInstrument,
    FilingsProvider,
    MatchResult,
    Section,
    SectionAttempt,
)
from agentic_investment_research.application.evidence.filings_update import (
    FilingsUpdate,
)
from agentic_investment_research.application.market.market_data import ProviderRules
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
    ProvidersSettings,
    RateLimit,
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
    PeriodType,
    fundamental_value,
    fundamentals_as_of,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.filings.sec_edgar import SecEdgar
from agentic_investment_research.infrastructure.market_data.http import (
    HttpProviderTransport,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import FakeBudget, RecordingSleeper


class FakeFilingsStore:
    """A `FilingsStore` in memory, with the keys of the real one."""

    def __init__(self) -> None:
        self.directories: dict[str, CompanyDirectory] = {}
        self.directory_replacements = 0
        self.matches: dict[tuple[int, str], CompanyMatch] = {}
        self.items: dict[tuple[int, str, str], EvidenceItem] = {}
        self.rows: dict[tuple[int, str, str, str, object, str], Fundamental] = {}
        self.attempts: list[SectionAttempt] = []
        self.gaps: dict[tuple[int, str], dict[Concept, FilingsReason]] = {}
        self.fail_on_add_directory = False

    def directory(self, source: str) -> CompanyDirectory | None:
        return self.directories.get(source)

    def replace_directory(
        self, source: str, entries: Sequence[DirectoryEntry], fetched_at: datetime
    ) -> None:
        self.directories[source] = CompanyDirectory(tuple(entries), fetched_at)
        self.directory_replacements += 1

    def match(self, instrument_id: int, source: str) -> CompanyMatch | None:
        return self.matches.get((instrument_id, source))

    def save_match(self, match: CompanyMatch) -> None:
        self.matches[(match.instrument_id, match.source)] = match

    def filing_times(
        self, instrument_id: int, source: str
    ) -> Mapping[str, datetime | None]:
        return {
            key[2]: item.published_at
            for key, item in self.items.items()
            if key[:2] == (instrument_id, source)
        }

    def filing_ids(self, instrument_id: int, source: str) -> frozenset[str]:
        return frozenset(self.filing_times(instrument_id, source))

    def add_filing(self, item: EvidenceItem) -> bool:
        key = (item.instrument_id, item.source, item.provider_item_id)
        if key in self.items:
            return False
        self.items[key] = item
        return True

    def add_fundamentals(self, rows: Sequence[Fundamental]) -> int:
        added = 0
        for row in rows:
            key = (
                row.instrument_id,
                row.concept.value,
                row.period_type.value,
                row.provider_item_id,
                row.period_end,
                row.source,
            )
            if key not in self.rows:
                self.rows[key] = row
                added += 1
        return added

    def fundamentals(
        self, instrument_id: int, as_of: datetime
    ) -> dict[FundamentalKey, Fundamental]:
        mine = [r for r in self.rows.values() if r.instrument_id == instrument_id]
        return fundamentals_as_of(mine, as_of)

    def save_unavailable(
        self,
        instrument_id: int,
        source: str,
        reasons: Mapping[Concept, FilingsReason],
        recorded_at: datetime,
    ) -> None:
        self.gaps[(instrument_id, source)] = dict(reasons)

    def unavailable_of(
        self, instrument_id: int, source: str
    ) -> dict[Concept, FilingsReason]:
        return dict(self.gaps.get((instrument_id, source), {}))

    def fundamental(
        self,
        instrument_id: int,
        concept: Concept,
        period_type: PeriodType,
        period_end: date,
        as_of: datetime,
    ) -> FundamentalValue:
        mine = [r for r in self.rows.values() if r.instrument_id == instrument_id]
        recorded = {
            reason
            for (key, _), gaps in self.gaps.items()
            if key == instrument_id
            for found, reason in gaps.items()
            if found is concept
        }
        return fundamental_value(
            mine,
            next(iter(recorded)) if recorded else None,
            concept,
            period_type,
            period_end,
            as_of,
        )

    def save_attempt(self, attempt: SectionAttempt) -> None:
        self.attempts.append(attempt)

    def last_success(self, source: str, section: Section) -> Mapping[int, datetime]:
        return {
            a.instrument_id: a.retrieved_at
            for a in self.attempts
            if a.instrument_id is not None
            and a.source == source
            and a.section is section
            and a.retrieved_at is not None
        }

    def latest_attempt(
        self, instrument_id: int | None, section: str
    ) -> SectionAttempt | None:
        found = [
            a
            for a in self.attempts
            if a.instrument_id == instrument_id and a.section.value == section
        ]
        return found[-1] if found else None


class FakeFilingsProvider:
    """A provider with no source: it answers what it is told. For the rules of the use
    case that do not depend on an adapter."""

    def __init__(
        self,
        *,
        name: str = "fake_filings",
        regions: frozenset[str] = frozenset({"us"}),
        isin_prefixes: tuple[str, ...] = ("US",),
        needs_contact: bool = True,
    ) -> None:
        self._descriptor = FilingsDescriptor(
            name=name,
            regions=regions,
            isin_prefixes=isin_prefixes,
            needs_contact=needs_contact,
            rate_limit=RateLimit(requests=100, per="second"),
            types_setting="rules.filing_types_us",
        )
        self.directory_result = DirectoryResult()
        self.match_result = MatchResult(
            reason=FilingsReason.COMPANY_NOT_FOUND,
        )
        self.listing = FilingListResult()
        self.document_result = DocumentResult(content_hash="0" * 64)
        self.facts_result = FactsResult()

    @property
    def descriptor(self) -> FilingsDescriptor:
        return self._descriptor

    def company_directory(self) -> ProviderRequest | None:
        return ProviderRequest(self._descriptor.name, "GET", "/directory")

    def parse_company_directory(self, response: Response) -> DirectoryResult:
        return self.directory_result

    def match(
        self, instrument: FilingsInstrument, directory: Sequence[DirectoryEntry]
    ) -> MatchResult:
        return self.match_result

    def filings(self, company_id: str, first: object, last: object) -> ProviderRequest:
        return ProviderRequest(self._descriptor.name, "GET", f"/filings/{company_id}")

    def parse_filings(
        self,
        response: Response,
        company_id: str,
        first: object,
        last: object,
        types: Sequence[str],
    ) -> FilingListResult:
        return self.listing

    def older_filings(
        self, listing: FilingListResult, first: object, last: object
    ) -> Sequence[ProviderRequest]:
        return ()

    def document(self, company_id: str, filing: Filing) -> ProviderRequest | None:
        return ProviderRequest(
            self._descriptor.name, "GET", f"/document/{filing.provider_item_id}"
        )

    def parse_document(self, response: Response, limit: int) -> DocumentResult:
        return self.document_result

    def facts(self, company_id: str) -> ProviderRequest:
        return ProviderRequest(self._descriptor.name, "GET", f"/facts/{company_id}")

    def parse_facts(
        self,
        response: Response,
        company_id: str,
        published: Mapping[str, datetime | None],
        types: Sequence[str],
    ) -> FactsResult:
        return self.facts_result


# A use case over a replay transport, with the real adapter and the fakes of the rest

NOW = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
TYPES = ("8-K", "10-Q", "10-K")


@dataclass
class Built:
    update: FilingsUpdate
    store: FakeFilingsStore
    transport: Any  # a replay transport or a `Flaky` one: both have `received`
    budget: FakeBudget
    sleeper: RecordingSleeper
    clock: FrozenClock


def config(
    *,
    has_contact: bool = True,
    text_limit_chars: int = 200000,
    lookback_days: int = 400,
    reference_data_days: int = 7,
    max_lookback_days: int = 14,
    max_retries: int = 3,
    rate_limit: RateLimit | None = None,
    provider: str = "sec_edgar",
) -> FilingsConfig:
    return FilingsConfig(
        providers={"us": provider},
        types={"us": TYPES},
        rules={
            provider: ProviderRules(
                rate_limit=rate_limit or RateLimit(requests=1000, per="day"),
                timeout_seconds=15,
                max_retries=max_retries,
                has_key=True,
            )
        },
        contacts=frozenset({provider}) if has_contact else frozenset(),
        text_limit_chars=text_limit_chars,
        lookback_days=lookback_days,
        max_lookback_days=max_lookback_days,
        reference_data_days=reference_data_days,
    )


def build(
    transport: Any = None,
    *,
    store: FakeFilingsStore | None = None,
    providers: dict[str, FilingsProvider] | None = None,
    settings: FilingsConfig | None = None,
    budget: FakeBudget | None = None,
    clock: FrozenClock | None = None,
    **options: Any,
) -> Built:
    """A `FilingsUpdate` over the transport, the real adapter and the fakes."""
    clock = clock or FrozenClock(NOW)
    sleeper = RecordingSleeper(clock)
    store = store or FakeFilingsStore()
    budget = budget or FakeBudget()
    transport = transport or ReplayProviderTransport(
        PROVIDERS / "sec_edgar" / "run-empty"
    )
    if providers is None:
        providers = {
            "sec_edgar": SecEdgar(
                ProviderSettings(
                    rate_limit=RateLimit(requests=1000, per="day"),
                    timeout_seconds=15,
                    max_retries=3,
                )
            )
        }
    update = FilingsUpdate(
        store=store,
        transport=transport,
        budget=budget,
        sleeper=sleeper,
        clock=clock,
        config=settings or config(**options),
        providers=providers,
    )
    return Built(update, store, transport, budget, sleeper, clock)


class Flaky:
    """A transport that answers some paths as told, in order, and the rest from the
    recordings. A path that is told is answered only from its list, then from the
    recordings."""

    def __init__(
        self,
        inner: ReplayProviderTransport,
        answers: Mapping[str, Sequence[Response | Exception]],
    ) -> None:
        self.inner = inner
        self._answers = {path: list(each) for path, each in answers.items()}
        self.sent: list[ProviderRequest] = []

    def send(self, request: ProviderRequest) -> Response:
        self.sent.append(request)
        queue = self._answers.get(request.path)
        if queue:
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return self.inner.send(request)

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        return tuple(self.sent)


class MatchOnly:
    """A transport for tests of the match: the company list comes from the recordings and
    every other request is answered with no filing and no figure."""

    def __init__(self, inner: ReplayProviderTransport) -> None:
        self.inner = inner
        self.sent: list[ProviderRequest] = []

    def send(self, request: ProviderRequest) -> Response:
        self.sent.append(request)
        if request.path.startswith("/submissions/"):
            empty = {
                key: []
                for key in (
                    "accessionNumber",
                    "filingDate",
                    "acceptanceDateTime",
                    "form",
                    "primaryDocument",
                )
            }
            body = {"name": "Empty Synthetic Corp", "filings": {"recent": empty}}
            return Response(200, {}, json.dumps(body))
        if request.path.startswith("/api/xbrl/"):
            return Response(200, {}, '{"facts":{}}')
        return self.inner.send(request)

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        return tuple(self.sent)

    @property
    def directory_requests(self) -> int:
        return sum(r.path == "/files/company_tickers.json" for r in self.sent)


class OverTheWire:
    """The real `HttpProviderTransport` over an `httpx` mock that answers from a replay.

    Each request is kept as the library saw it, with its headers, so that a test can
    show where a contact is sent and that it is nowhere else. A path that the replay
    does not hold, or any exception the replay gives, reaches the transport as it would
    from a server."""

    def __init__(self, replay: ReplayProviderTransport, providers: ProvidersSettings):
        self.requests: list[httpx.Request] = []
        self._replay = replay
        self.transport = HttpProviderTransport(
            providers, httpx.MockTransport(self._answer)
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self._replay.send(
            ProviderRequest("sec_edgar", "GET", request.url.path)
        )
        return httpx.Response(
            answer.status, headers=dict(answer.headers), content=answer.body.encode()
        )

    def send(self, request: ProviderRequest) -> Response:
        return self.transport.send(request)

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        return self._replay.received
