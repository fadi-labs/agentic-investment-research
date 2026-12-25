"""The real research tools over in-memory stores built from one case (spec 031, R1).

Only the stored data and the clock are stand-ins. The tools, the allowlist, the document
marking, the exchange calendars and the trigger builder are the application's own, so the
requests that a case produces are the ones the application would send. The stores are the
fakes of `tests/support/research_fakes.py`, `tests/support/market_data_fakes.py` and
`tests/support/filings_fakes.py`.

Documents get `evidence:1`, `evidence:2`... in the order of the case; that is what
`record.py --refs` prints, so answers can be written as literal JSON.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import cache

from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContextReader,
)
from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
)
from agentic_investment_research.application.market.market_data import MarketDataConfig
from agentic_investment_research.application.market.price_history import IndicatorRow
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.policy.simulation import SimulationSources
from agentic_investment_research.application.research.research_context import (
    ResearchLimits,
)
from agentic_investment_research.application.research.research_reader import (
    EvidenceKind,
)
from agentic_investment_research.application.research.research_tools import (
    ResearchTools,
)
from agentic_investment_research.application.research.research_trigger import (
    profile_from_identity,
    trigger_from_policy_result,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    Fundamental,
    Language,
    PeriodType,
)
from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    StructureResult,
    SwingPoint,
)
from agentic_investment_research.domain.market.technicals import IndicatorResult
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research import (
    HoldingKind,
    InstrumentProfile,
    Trigger,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.market_data.calendars import (
    ExchangeCalendars,
)
from tests.evaluations.case_format import Case, Portfolio, Swing, load_portfolio
from tests.evaluations.location import golden_root
from tests.support.assessor_cases import Positions, Store
from tests.support.brokers import loaded_mapping
from tests.support.filings_fakes import FakeFilingsStore
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import (
    FakePriceHistoryStore,
    FakeStore,
    FakeStructureStore,
)
from tests.support.research_agent_fakes import SERIES_KEY
from tests.support.research_fakes import (
    FakeResearchReader,
    bar,
    evidence_item,
    identity,
    shipped_settings,
)
from tests.support.returns_app import store_list

ITEM_ID = "t-1"  # not a setting: the id of the one trigger of a case
_INSTRUMENT_ID = 1  # not a setting: the one instrument of a case
_IDENTITY_AGE = timedelta(days=3)  # not a setting: when the instrument was last updated
_ADJUSTMENT = "split"  # not a setting: the stored series of the technical results
_RETRIEVED_HOUR = 22  # not a setting: when the made-up series was stored, UTC
_QUARTER_DAYS = 90  # not a setting: the length of a made-up quarterly period
_YEAR_DAYS = 364  # not a setting: the length of a made-up annual period
_BASE = "DKK"  # not a setting: the currency of the made-up portfolio's market values
_USD_RATE = "7.00"  # not a setting: the made-up rate of one dollar
_OTHER_SESSIONS = 5  # not a setting: the flat prices of the other holdings
_OTHER_MARKETS = {"DK": ("XCSE", "DKK"), "US": ("XNYS", "USD")}  # not settings


class CaseDataError(Exception):
    """A case whose data the stores cannot hold. The message names fields, no content."""


@cache
def _calendars() -> ExchangeCalendars:
    return ExchangeCalendars()


@dataclass(frozen=True)
class StandIns:
    """What a run of one case needs: the tools, the trigger and the profile."""

    tools: ResearchTools
    trigger: Trigger
    profile: InstrumentProfile
    clock: FrozenClock
    settings: Settings
    route: str  # the price source that the stored bars carry
    assessor_tools: AssessorTools
    context: AssessmentContextReader


def _swing(each: Swing) -> SwingPoint:
    return SwingPoint(
        each.kind, each.session, Decimal(each.price), each.confirmed, each.label
    )


def _sessions(case: Case, calendar: str) -> tuple[date, ...]:
    """The made-up closes sit on the last sessions of the case's own market."""
    last = case.data.closes.last_session
    count = len(case.data.closes.values)
    calendars = _calendars()
    first = calendars.session_back(calendar, last, count)
    sessions = (
        () if first is None else calendars.sessions_between(calendar, first, last)
    )
    if len(sessions) != count or sessions[-1] != last:
        raise CaseDataError("data.closes: last_session is not a session of the market")
    return sessions


def _fill_prices(
    case: Case, prices: FakeStore, sessions: tuple[date, ...], route: str
) -> None:
    for day, close in zip(sessions, case.data.closes.values, strict=True):
        prices.add_bars(
            [bar(day, close, source=route, currency=case.instrument.currency)]
        )


def _fill_technicals(
    case: Case,
    settings: Settings,
    route: str,
    first: date,
    history: FakePriceHistoryStore,
    structure: FakeStructureStore,
) -> None:
    last = case.data.closes.last_session
    series = {
        "provider": route,
        "adjustment": _ADJUSTMENT,
        "first": first.isoformat(),
        "last": last.isoformat(),
        "retrieved_at": f"{last.isoformat()}T{_RETRIEVED_HOUR}:00:00+00:00",
    }
    history.add_indicator_values(
        [
            IndicatorRow(
                instrument_id=_INSTRUMENT_ID,
                as_of=last,
                result=IndicatorResult(
                    each.name,
                    tuple(each.parameters.items()),
                    value=Decimal(each.value),
                ),
                source_series=series,
                series_key=SERIES_KEY,
                computed_at=case.now,
            )
            for each in case.data.indicators
        ]
    )
    results: list[StructureResult] = []
    if case.data.swings:
        results.append(
            StructureResult("swings", tuple(_swing(each) for each in case.data.swings))
        )
    state = case.data.market_state
    if state is not None:
        results.append(
            StructureResult(
                "market_state",
                MarketState(
                    state.label,
                    state.confirmed,
                    tuple(state.sessions),
                    None if state.top is None else Decimal(state.top),
                    None if state.bottom is None else Decimal(state.bottom),
                ),
            )
        )
    if case.data.zones:
        zones = []
        for each in case.data.zones:
            touches = tuple(_swing(touch) for touch in each.touches)
            prices = [touch.price for touch in touches]
            zones.append(
                PriceZone(
                    min(prices),
                    max(prices),
                    touches,
                    each.role,
                    each.confirmed,
                    each.strength,
                )
            )
        results.append(StructureResult("zones", tuple(zones)))
    parameters = MarketDataConfig.from_settings(settings).structure
    structure.add_structure_results(
        [
            StructureRow(
                instrument_id=_INSTRUMENT_ID,
                as_of=last,
                result=result,
                parameters=parameters,
                source_series=series,
                series_key=SERIES_KEY,
                computed_at=case.now,
            )
            for result in results
        ]
    )


def _fill_documents(case: Case, reader: FakeResearchReader) -> None:
    for index, each in enumerate(case.data.documents):
        kind: EvidenceKind = each.kind
        reader.add(
            evidence_item(
                kind,
                _INSTRUMENT_ID,
                key=f"{kind}-{index}",
                title=each.title,
                text=each.text,
                published_at=case.now - timedelta(days=each.days_before),
                retrieved_at=case.now,
                filing_type=each.filing_type,
                language=None if each.language is None else Language(each.language),
            )
        )


def _fill_fundamentals(case: Case, filings: FakeFilingsStore) -> None:
    rows = []
    for each in case.data.fundamentals:
        published = case.now - timedelta(days=each.days_before)
        quarterly = each.period_type == "quarterly"
        rows.append(
            Fundamental(
                instrument_id=_INSTRUMENT_ID,
                source="sec_edgar",
                concept=Concept(each.concept),
                value=Decimal(each.value),
                unit=each.unit,
                source_tag=each.concept,
                period_start=each.period_end
                - timedelta(days=_QUARTER_DAYS if quarterly else _YEAR_DAYS),
                period_end=each.period_end,
                period_type=PeriodType(each.period_type),
                fiscal_year=each.fiscal_year,
                fiscal_period=each.fiscal_period,
                provider_item_id=each.accession,
                published_at=published,
                published_reason=None,
                retrieved_at=published,
            )
        )
    filings.add_fundamentals(rows)


def build_trigger(case: Case, profile_isin: str) -> Trigger:
    """The trigger, from the application's own builder and never by hand."""
    spec = case.trigger
    result = PolicyResult(
        rule=PolicyRule(spec.rule),
        instrument=Identity(
            isin=profile_isin,
            mic=case.instrument.exchange,
            currency=case.instrument.currency,
        ),
        value=Decimal(spec.value),
        limit=Decimal(spec.limit),
        status=PolicyStatus(spec.status),
        severity=spec.severity,
    )
    trigger = trigger_from_policy_result(
        result, HoldingKind(case.holding), case.now, ITEM_ID
    )
    if trigger is None:
        raise CaseDataError("trigger: the builder gave no trigger")
    return trigger


def _listed(store: Store, identity: Identity, kind: str, sector: str | None) -> int:
    store.facts[identity] = (kind, None, sector, "0")
    return store.add(identity, f"Synthetic {identity.isin}")


def _assessment(
    case: Case,
    settings: Settings,
    portfolio: Portfolio,
    who: Identity,
    sessions: tuple[date, ...],
    route: str,
    clock: FrozenClock,
    structure_config: MarketDataConfig,
) -> tuple[AssessorTools, AssessmentContextReader]:
    """The assessor's tools and context reader over the made-up portfolio: the holdings
    of `portfolio.json`, bought at their average cost, with the case's closes for the
    case's instrument and a flat price (its market value) for every other holding."""
    store = Store()
    history = FakePriceHistoryStore()
    number = _listed(
        store, who, case.instrument.instrument_type, case.instrument.sector
    )
    for day, close in zip(sessions, case.data.closes.values, strict=True):
        store.price(who, day.isoformat(), close, source=route)
    store_list(history, number, route)
    rows = []
    for index, holding in enumerate(portfolio.holdings):
        if holding.isin == who.isin:
            identity = who
        else:
            mic, currency = _OTHER_MARKETS[holding.isin[:2]]
            identity = Identity(isin=holding.isin, mic=mic, currency=currency)
            number = _listed(store, identity, "stock", None)
            calendar = structure_config.calendars[mic]
            first = _calendars().session_back(
                calendar, case.data.closes.last_session, _OTHER_SESSIONS
            )
            assert first is not None
            price = Decimal(holding.market_value) / Decimal(holding.quantity)
            if currency != _BASE:
                price /= Decimal(_USD_RATE)
            for day in _calendars().sessions_between(
                calendar, first, case.data.closes.last_session
            ):
                store.price(
                    identity,
                    day.isoformat(),
                    str(price.quantize(Decimal("0.01"))),
                    source=route,
                )
            store_list(history, number, route)
        bought = Decimal(holding.quantity) * Decimal(holding.avg_cost)
        rows.append(
            entry(
                "buy",
                "2026-11-02",
                f"holding-{index}",
                instrument=identity,
                quantity=holding.quantity,
                price=f"{holding.avg_cost} {identity.currency}",
                amount=f"-{bought} {identity.currency}",
            )
        )
    for day in sessions[-_OTHER_SESSIONS:]:
        store.rate("USD", day.isoformat(), _USD_RATE)
    loaded = LoadedSettings(
        settings=settings,
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )
    sources = SimulationSources(
        positions=Positions(tuple(rows)),
        valuation=store,
        market=FakeStore(),
        history=history,
        calendars=_calendars(),
        clock=clock,
    )
    tools = AssessorTools(loaded, sources, store)
    return tools, AssessmentContextReader(loaded, sources, tools)


def build_stand_ins(
    case: Case,
    settings: Settings | None = None,
    portfolio: Portfolio | None = None,
) -> StandIns:
    """The real tools over the stores of one case, with the clock at `case.now`."""
    portfolio = (portfolio or load_portfolio(golden_root())).for_case(case)
    settings = settings or shipped_settings()
    config = MarketDataConfig.from_settings(settings)
    exchange = case.instrument.exchange
    calendar = config.calendars.get(exchange)
    if calendar is None or not _calendars().known(calendar):
        raise CaseDataError("instrument.exchange: the market has no known calendar")
    route = config.routes(exchange)[0]
    who = identity(
        _INSTRUMENT_ID,
        case.instrument.isin,
        name=case.instrument.name,
        ticker=case.instrument.ticker,
        exchange=exchange,
        instrument_type=case.instrument.instrument_type,
        sector=case.instrument.sector,
        country=case.instrument.country,
        currency=case.instrument.currency,
        updated_at=case.now - _IDENTITY_AGE,
    )
    reader = FakeResearchReader(who)
    prices, history = FakeStore(), FakePriceHistoryStore()
    structure, filings = FakeStructureStore(), FakeFilingsStore()
    sessions = _sessions(case, calendar)
    _fill_prices(case, prices, sessions, route)
    _fill_technicals(case, settings, route, sessions[0], history, structure)
    _fill_documents(case, reader)
    _fill_fundamentals(case, filings)
    clock = FrozenClock(case.now)
    tools = ResearchTools(
        reader=reader,
        bars=prices,
        indicators=history,
        structure=structure,
        fundamentals=filings,
        calendars=_calendars(),
        config=config,
        limits=ResearchLimits.from_settings(settings),
        clock=clock,
        narrowing=Narrowing(),
    )
    assessor_tools, context = _assessment(
        case,
        settings,
        portfolio,
        Identity(
            isin=case.instrument.isin,
            mic=exchange,
            currency=case.instrument.currency,
        ),
        sessions,
        route,
        clock,
        config,
    )
    return StandIns(
        tools,
        build_trigger(case, case.instrument.isin),
        profile_from_identity(who),
        clock,
        settings,
        route,
        assessor_tools,
        context,
    )


def document_references(case: Case) -> list[str]:
    """The source references of the case's documents, in order (`evidence:N`)."""
    return [f"evidence:{index}" for index in range(1, len(case.data.documents) + 1)]
