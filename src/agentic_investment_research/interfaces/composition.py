"""Connects the adapters in `infrastructure` to the interfaces."""

import logging
import os
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from agentic_investment_research.agents.critic.agent import CriticAgent
from agentic_investment_research.agents.portfolio_assessor.agent import AssessorAgent
from agentic_investment_research.agents.research.agent import ResearchAgent
from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContextReader,
    AssessmentContextSource,
)
from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
)
from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.announcements_update import (
    AnnouncementsUpdate,
)
from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceSources,
)
from agentic_investment_research.application.evidence.evidence_update import (
    update_evidence,
)
from agentic_investment_research.application.evidence.feeds import FeedConfig
from agentic_investment_research.application.evidence.filings import FilingsConfig
from agentic_investment_research.application.evidence.filings_update import (
    FilingsUpdate,
)
from agentic_investment_research.application.evidence.news_update import NewsUpdate
from agentic_investment_research.application.log_fields import AGENT_NAMES, Command
from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    MarketDataConfig,
    MarketDataSummary,
    PriceProvider,
    ProviderDescriptor,
    Sleeper,
)
from agentic_investment_research.application.market.market_update import (
    update_market_data,
)
from agentic_investment_research.application.models.model_calls import (
    CallStore,
    ModelClient,
    ModelGuard,
    RateSource,
    Sleep,
    TokenCheck,
)
from agentic_investment_research.application.models.spans import NoSpans, Spans
from agentic_investment_research.application.models.traced import (
    RunAccumulator,
    TracedModelClient,
    TracedTools,
)
from agentic_investment_research.application.policy.simulation import (
    SimulatedPurchase,
    SimulatedSale,
    SimulationSources,
)
from agentic_investment_research.application.policy.simulation import (
    simulate_purchase_with_effect as _simulate_purchase_with_effect,
)
from agentic_investment_research.application.policy.simulation import (
    simulate_sale_with_effect as _simulate_sale_with_effect,
)
from agentic_investment_research.application.portfolio.instruments import StatusFiles
from agentic_investment_research.application.progress import Progress, no_progress
from agentic_investment_research.application.research.item_facts import ItemFactsReader
from agentic_investment_research.application.research.research_context import (
    ResearchLimits,
)
from agentic_investment_research.application.research.research_tool_evidence import (
    ResearchToolsPort,
)
from agentic_investment_research.application.research.research_tools import (
    ResearchTools,
)
from agentic_investment_research.application.settings.settings import (
    RECORDED_PROFILES,
    LoadedSettings,
    SettingsError,
)
from agentic_investment_research.application.settings.settings_models import (
    FOUNDRY_ENDPOINT,
    Settings,
)
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.application.status.status_report import StatusSources
from agentic_investment_research.application.status.status_report import (
    read_status as assemble_status,
)
from agentic_investment_research.application.transport import (
    ModelTransport,
    ProviderTransport,
)
from agentic_investment_research.application.update.importing import (
    ConfirmAsOf,
    ImportSummary,
)
from agentic_investment_research.application.update.update_step import (
    run_update as import_and_update,
)
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure import reports
from agentic_investment_research.infrastructure.brokers.export_reader import (
    MappingExportReader,
)
from agentic_investment_research.infrastructure.brokers.import_folder import (
    FileSystemImportFolder,
)
from agentic_investment_research.infrastructure.brokers.mapping_files import (
    load_mappings,
)
from agentic_investment_research.infrastructure.clock import SystemClock
from agentic_investment_research.infrastructure.settings.loader import area_file, load
from agentic_investment_research.infrastructure.telemetry.logs import (
    CommandLog,
    silence,
)
from agentic_investment_research.infrastructure.telemetry.traces import CommandSpan

if TYPE_CHECKING:
    from agentic_investment_research.orchestration.research_run.run import ResearchRun

__all__ = [
    "CommandSpan",
    "load_settings",
    "make_assessment_context_reader",
    "make_assessor_tools",
    "make_call_store",
    "make_clock",
    "make_critic_agent",
    "make_item_facts_reader",
    "make_model_client",
    "make_research_agent",
    "make_research_run",
    "make_research_tools",
    "make_sleeper",
    "make_token_check",
    "prepare_database",
    "prepare_telemetry",
    "read_status",
    "run_update",
    "start_command_log",
    "start_command_span",
    "simulate_purchase_with_effect",
    "simulate_sale_with_effect",
    "status_files",
    "write_status_report",
]
_STATUS_REPORT = "status.md"  # not a setting: replaced on every run
# The synthetic recordings of the checkout this code runs from, so the folder does not
# depend on the current folder (the same place as `tests/fixtures`)
_MODEL_RECORDINGS = (
    Path(__file__).resolve().parents[3]
    / "tests/fixtures/synthetic/recordings/models"  # not a setting
)  # What the SDK believes it calls when a recording answers; nothing connects to it
_RECORDED_BASE_URL = "https://recorded.invalid/openai/v1/"  # not a setting


def load_settings() -> LoadedSettings[Settings]:
    """Load the settings from the current folder and the environment, then the
    mapping of every enabled broker. Raises `SettingsError` for either.
    """
    root = Path.cwd()
    loaded = load(Settings, root, os.environ)
    mappings = load_mappings(root, loaded.settings.brokers, loaded.profile)
    _check_calendars(loaded.settings)
    return replace(loaded, broker_mappings=mappings)


def _simulation_sources(
    loaded: LoadedSettings[Settings], clock: Clock
) -> SimulationSources:
    """The stored-only sources of a simulation, the same ones `status` reads."""
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresMarketDataStore,
    )
    from agentic_investment_research.infrastructure.database.policy import (
        PostgresPolicyReader,
    )
    from agentic_investment_research.infrastructure.database.positions import (
        PostgresPositionsReader,
    )
    from agentic_investment_research.infrastructure.database.price_history import (
        PostgresPriceHistoryStore,
    )
    from agentic_investment_research.infrastructure.database.valuation import (
        PostgresValuationReader,
    )
    from agentic_investment_research.infrastructure.market_data.calendars import (
        ExchangeCalendars,
    )

    database = loaded.settings.database
    return SimulationSources(
        positions=PostgresPositionsReader(database),
        valuation=PostgresValuationReader(database),
        market=PostgresMarketDataStore(database),
        history=PostgresPriceHistoryStore(database),
        calendars=ExchangeCalendars(),
        clock=clock,
        policy_history=PostgresPolicyReader(database),
        price_providers=_price_descriptors(loaded.settings),
    )


def simulate_purchase_with_effect(
    loaded: LoadedSettings[Settings],
    listing: Identity,
    amount: Amount,
    *,
    clock: Clock,
) -> SimulatedPurchase:
    """Compose a purchase simulation with the same stored-only evidence sources as
    `status`."""
    return _simulate_purchase_with_effect(
        loaded, _simulation_sources(loaded, clock), listing, amount
    )


def simulate_sale_with_effect(
    loaded: LoadedSettings[Settings],
    listing: Identity,
    share: Decimal,
    *,
    clock: Clock,
) -> SimulatedSale:
    """Compose a sale simulation with the same stored-only evidence sources as
    `status`."""
    return _simulate_sale_with_effect(
        loaded, _simulation_sources(loaded, clock), listing, share
    )


def _check_calendars(settings: Settings) -> None:
    """Every calendar name must be one that the calendars know (spec 012, R13). The
    settings models may not import the library, so it is checked here. The messages name
    the setting and the market, never a value."""
    from agentic_investment_research.infrastructure.market_data.calendars import (
        ExchangeCalendars,
    )

    calendars = ExchangeCalendars()
    problems = [
        f"markets.exchange_calendars.{market}: not a known calendar"
        for market, name in settings.markets.exchange_calendars.items()
        if not calendars.known(name)
    ]
    if not calendars.known(settings.providers.fx_calendar):
        problems.append("providers.fx_calendar: not a known calendar")
    if problems:
        raise SettingsError(problems)


def prepare_telemetry() -> None:
    """Keep libraries and Python itself from printing anything."""
    silence()


def prepare_database(loaded: LoadedSettings[Settings]) -> None:
    """Create the database if needed and apply pending migrations.

    Raises `DatabaseError`, whose text is safe to print. The database libraries are
    imported only here, so that commands without a database do not load them.
    """
    from agentic_investment_research.infrastructure.database import startup

    startup.prepare_database(loaded.settings.database)


def make_clock() -> Clock:
    """The clock that commands read the time from."""
    return SystemClock()


def make_sleeper() -> Sleeper:
    """The sleeper that commands wait with."""
    from agentic_investment_research.infrastructure.market_data.observer import (
        SystemSleeper,
    )

    return SystemSleeper()


def status_files(loaded: LoadedSettings[Settings]) -> StatusFiles:
    """The files where the investor makes the changes that `status` and `import`
    suggest: the ones the settings are read from for the active profile."""
    return StatusFiles(
        overrides=area_file("instrument_overrides", loaded.profile, Path.cwd()),
        mappings_folder=loaded.settings.brokers.mappings_folder,
        mappings={m.broker: m.source for m in loaded.broker_mappings},
        cost_allocations=area_file("cost_allocations", loaded.profile, Path.cwd()),
    )


def write_status_report(loaded: LoadedSettings[Settings], text: str) -> str:
    """Write `status.md` in `reports.folder` and return its path as configured.
    Raises `OSError`."""
    folder = loaded.settings.reports.folder
    reports.write_report(Path.cwd() / folder, _STATUS_REPORT, text)
    return f"{folder.rstrip('/')}/{_STATUS_REPORT}"


def run_update(
    loaded: LoadedSettings[Settings],
    confirm_as_of: ConfirmAsOf,
    clock: Clock,
    *,
    transport: ProviderTransport | None = None,
    sleeper: Sleeper | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    retry_failed: bool = False,
    on_progress: Progress = no_progress,
) -> ImportSummary:
    """Import the files in the import folder, resolve instruments, update market data
    and fetch filings, announcements and news. Call `prepare_database` first.

    Stops before touching any file with `SettingsError` for a provider that has no
    adapter, with `HashKeyMissing`, or with `ImportRunning` while another import holds
    the lock. The transport and the sleeper default to the
    providers' real services and a real wait, and tests give replays and fakes.
    `on_wait` is told of a wait for a per-minute limit, `on_progress` of each step. `retry_failed` ignores the waits
    of failed price attempts for this run only.
    """
    from agentic_investment_research.infrastructure.database.instruments import (
        PostgresInstrumentStore,
    )
    from agentic_investment_research.infrastructure.database.ledger import (
        PostgresLedger,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresMarketDataStore,
    )

    settings = loaded.settings
    brokers = settings.brokers
    # Built first, so that a setting that names no adapter stops the run with its name
    built = (settings, clock, transport, sleeper, on_wait, on_progress)
    filings = make_filings_update(*built)
    announcements = make_announcements_update(*built)
    news = make_news_update(*built)
    market = PostgresMarketDataStore(settings.database)
    return import_and_update(
        loaded,
        confirm_as_of,
        clock,
        folder=FileSystemImportFolder(
            Path.cwd(),
            brokers.import_folder,
            brokers.processed_folder,
            brokers.failed_folder,
            clock,
        ),
        reader=MappingExportReader(loaded.broker_mappings, brokers.account_hash_key),
        ledger=PostgresLedger(settings.database),
        instruments=PostgresInstrumentStore(settings.database),
        update_market=lambda: _update_market_data(
            settings,
            clock,
            transport,
            sleeper,
            on_wait,
            retry_failed,
            on_progress,
        ),
        update_evidence=lambda: update_evidence(
            market.target_inputs,
            filings=filings,
            announcements=announcements,
            news=news,
        ),
        on_progress=on_progress,
    )


def _update_market_data(
    settings: Settings,
    clock: Clock,
    transport: ProviderTransport | None,
    sleeper: Sleeper | None,
    on_wait: Callable[[str, int], None] | None,
    retry_failed: bool,
    on_progress: Progress,
) -> MarketDataSummary:
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresMarketDataStore,
        PostgresRequestBudget,
    )
    from agentic_investment_research.infrastructure.database.price_history import (
        PostgresPriceHistoryStore,
    )
    from agentic_investment_research.infrastructure.database.structure import (
        PostgresStructureStore,
    )
    from agentic_investment_research.infrastructure.market_data.calendars import (
        ExchangeCalendars,
    )
    from agentic_investment_research.infrastructure.market_data.frankfurter import (
        FrankfurterRates,
    )
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.observer import (
        LoggingRequestObserver,
        SystemSleeper,
    )

    providers = settings.providers
    return update_market_data(
        store=PostgresMarketDataStore(settings.database),
        budget=PostgresRequestBudget(settings.database),
        calendars=ExchangeCalendars(),
        transport=transport or HttpProviderTransport(providers),
        sleeper=sleeper or SystemSleeper(),
        clock=clock,
        config=MarketDataConfig.from_settings(settings),
        price_providers=make_price_providers(settings),
        fx_provider=FrankfurterRates(providers.frankfurter),
        history_store=PostgresPriceHistoryStore(settings.database),
        structure_store=PostgresStructureStore(settings.database),
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        retry_failed=retry_failed,
        on_progress=on_progress,
    )


def make_price_providers(settings: Settings) -> dict[str, PriceProvider]:
    """The price adapters, by name, from the one registry. A name in a routing list that
    has no adapter is a start-up error that names the provider only."""
    from agentic_investment_research.infrastructure.market_data.registry import (
        PRICE_ADAPTERS,
    )

    built = {
        name: adapter.create(getattr(settings.providers, name))
        for name, adapter in PRICE_ADAPTERS.items()
    }
    routed = {
        name
        for names in settings.providers.prices.routing.values()
        for name in names
        if name != HOLDINGS_EXPORT
    }
    if missing := sorted(routed - built.keys()):
        raise ValueError(f"no adapter for the price provider {', '.join(missing)}")
    return {str(name): each for name, each in built.items()}


def _price_descriptors(settings: Settings) -> dict[str, ProviderDescriptor]:
    """The facts of each price provider, such as whether it can signal a split."""
    from agentic_investment_research.infrastructure.market_data.registry import (
        PRICE_ADAPTERS,
    )

    return {
        str(name): adapter.create(getattr(settings.providers, name)).descriptor
        for name, adapter in PRICE_ADAPTERS.items()
    }


def make_filings_update(
    settings: Settings,
    clock: Clock,
    transport: ProviderTransport | None = None,
    sleeper: Sleeper | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    on_progress: Progress = no_progress,
) -> FilingsUpdate:
    """The filings and fundamentals update (spec 024). A region whose setting names no
    adapter is refused with the setting's name, before anything is built."""
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresFilingsStore,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresRequestBudget,
    )
    from agentic_investment_research.infrastructure.filings.registry import (
        FILINGS_ADAPTERS,
    )
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.observer import (
        LoggingRequestObserver,
        SystemSleeper,
    )

    providers = settings.providers
    chosen = dict(providers.filings)
    problems = [
        f"providers.filings.{region}: no adapter"
        for region, name in chosen.items()
        if name not in FILINGS_ADAPTERS
    ]
    if problems:
        raise SettingsError(problems)
    return FilingsUpdate(
        store=PostgresFilingsStore(settings.database),
        transport=transport or HttpProviderTransport(providers),
        budget=PostgresRequestBudget(settings.database),
        sleeper=sleeper or SystemSleeper(),
        clock=clock,
        config=FilingsConfig.from_settings(settings),
        providers={
            name: FILINGS_ADAPTERS[name].create(getattr(providers, name))
            for name in set(chosen.values())
        },
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        on_progress=on_progress,
    )


def _feed_problems(settings: Settings) -> list[str]:
    """What stops the feeds from being built, each naming its setting: a region or the
    news provider with no adapter, and an enabled name with no adapter."""
    from agentic_investment_research.infrastructure.feeds.registry import (
        ANNOUNCEMENT_ADAPTERS,
        NEWS_ADAPTERS,
    )

    providers = settings.providers
    problems = [
        f"providers.announcements.{region}: no adapter"
        for region, name in providers.announcements
        if name not in ANNOUNCEMENT_ADAPTERS
    ]
    if providers.news not in NEWS_ADAPTERS:
        problems.append("providers.news: no adapter")
    problems += [
        f"evidence.enabled_providers: {name} has no adapter"
        for name in settings.evidence.enabled_providers
        if name not in ANNOUNCEMENT_ADAPTERS and name not in NEWS_ADAPTERS
    ]
    return problems


def make_announcements_update(
    settings: Settings,
    clock: Clock,
    transport: ProviderTransport | None = None,
    sleeper: Sleeper | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    on_progress: Progress = no_progress,
) -> AnnouncementsUpdate:
    """The announcements update (spec 025). A region or an enabled name with no adapter
    is refused with the setting's name, before anything is built."""
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresFeedStore,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresRequestBudget,
    )
    from agentic_investment_research.infrastructure.feeds.registry import (
        ANNOUNCEMENT_ADAPTERS,
    )
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.observer import (
        LoggingRequestObserver,
        SystemSleeper,
    )

    problems = _feed_problems(settings)
    if problems:
        raise SettingsError(problems)
    providers = settings.providers
    return AnnouncementsUpdate(
        store=PostgresFeedStore(settings.database),
        transport=transport or HttpProviderTransport(providers),
        budget=PostgresRequestBudget(settings.database),
        sleeper=sleeper or SystemSleeper(),
        clock=clock,
        config=FeedConfig.from_settings(settings),
        providers={
            name: ANNOUNCEMENT_ADAPTERS[name].create(getattr(providers, name))
            for _, name in providers.announcements
        },
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        on_progress=on_progress,
    )


def make_news_update(
    settings: Settings,
    clock: Clock,
    transport: ProviderTransport | None = None,
    sleeper: Sleeper | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    on_progress: Progress = no_progress,
) -> NewsUpdate:
    """The news update (spec 025). A news provider or an enabled name with no adapter is
    refused with the setting's name, before anything is built."""
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresFeedStore,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresRequestBudget,
    )
    from agentic_investment_research.infrastructure.feeds.registry import NEWS_ADAPTERS
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.observer import (
        LoggingRequestObserver,
        SystemSleeper,
    )

    problems = _feed_problems(settings)
    if problems:
        raise SettingsError(problems)
    providers = settings.providers
    return NewsUpdate(
        store=PostgresFeedStore(settings.database),
        transport=transport or HttpProviderTransport(providers),
        budget=PostgresRequestBudget(settings.database),
        sleeper=sleeper or SystemSleeper(),
        clock=clock,
        config=FeedConfig.from_settings(settings),
        providers={
            providers.news: NEWS_ADAPTERS[providers.news].create(
                getattr(providers, providers.news)
            )
        },
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        on_progress=on_progress,
    )


def make_research_tools(settings: Settings, clock: Clock) -> ResearchTools:
    """The research tools over stored data (spec 026). Objects only: the narrowing is
    the four values of `privacy.share_with_models`, and nothing here connects."""
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresFilingsStore,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresMarketDataStore,
    )
    from agentic_investment_research.infrastructure.database.price_history import (
        PostgresPriceHistoryStore,
    )
    from agentic_investment_research.infrastructure.database.research import (
        PostgresResearchReader,
    )
    from agentic_investment_research.infrastructure.database.structure import (
        PostgresStructureStore,
    )
    from agentic_investment_research.infrastructure.market_data.calendars import (
        ExchangeCalendars,
    )

    database = settings.database
    return ResearchTools(
        reader=PostgresResearchReader(database, dict(settings.providers.announcements)),
        bars=PostgresMarketDataStore(database),
        indicators=PostgresPriceHistoryStore(database),
        structure=PostgresStructureStore(database),
        fundamentals=PostgresFilingsStore(database),
        calendars=ExchangeCalendars(),
        config=MarketDataConfig.from_settings(settings),
        limits=ResearchLimits.from_settings(settings),
        clock=clock,
        narrowing=Narrowing(**dict(settings.privacy.share_with_models)),
    )


def make_assessor_tools(
    loaded: LoadedSettings[Settings], clock: Clock
) -> AssessorTools:
    """The assessor tools over stored data (spec 036), with the same stored-only
    sources as a simulation. Objects only: nothing here connects."""
    from agentic_investment_research.infrastructure.database.research import (
        PostgresResearchReader,
    )

    settings = loaded.settings
    return AssessorTools(
        loaded,
        _simulation_sources(loaded, clock),
        PostgresResearchReader(
            settings.database, dict(settings.providers.announcements)
        ),
    )


def make_research_agent(
    settings: Settings,
    client: ModelClient,
    tools: ResearchToolsPort,
    clock: Clock,
) -> ResearchAgent:
    """The research agent (spec 027). The model, the output limit, the reasoning effort,
    the time limit and the tool-call limit are `models.agents.research`; nothing is set
    here. Objects only: nothing connects."""
    return ResearchAgent(client, tools, settings.models.agents.research, clock)


def make_critic_agent(client: ModelClient, tools: ResearchToolsPort) -> CriticAgent:
    """The critic agent (spec 029). Its model, output limit, reasoning effort and time
    limit are `models.agents.critic`, which the client reads from the agent's name;
    nothing is set here. Objects only: nothing connects."""
    return CriticAgent(client, tools.narrowing)


def make_item_facts_reader(tools: ResearchToolsPort) -> ItemFactsReader:
    """The one function of the facts and links of an item (spec 029)."""
    return ItemFactsReader(tools)


def make_assessment_context_reader(
    loaded: LoadedSettings[Settings], clock: Clock, tools: AssessorTools
) -> AssessmentContextReader:
    """What the assessor is given about an instrument (spec 039), over the same stored
    sources as its tools. Objects only: nothing here connects."""
    return AssessmentContextReader(loaded, _simulation_sources(loaded, clock), tools)


def make_research_run(
    settings: Settings,
    client: ModelClient,
    tools: ResearchToolsPort,
    assessor_tools: AssessorTools,
    context: AssessmentContextSource,
    clock: Clock,
    spans: Spans | None = None,
) -> "ResearchRun":
    """Research, then the critic, then the assessor after an accept, for each item
    (specs 029 and 039). The limit of send-backs is
    `policy.max_critic_rounds`; no caller can pass another. The client and the tools are
    wrapped so that each call has a span and counts in the totals of the run; `spans`
    are the command's, or none. Objects only."""
    # Inside the function: the workflow engine imports OpenTelemetry, which must not
    # happen before `silence()` has run
    from agentic_investment_research.orchestration.research_run.run import (
        ResearchRun,
    )

    chosen = spans if spans is not None else NoSpans()
    accumulator = RunAccumulator()
    agents = settings.models.agents
    traced_client = TracedModelClient(
        client,
        chosen,
        accumulator,
        {name: str(getattr(agents, name).model) for name in AGENT_NAMES},
    )
    traced_tools = TracedTools(tools, chosen, accumulator)
    return ResearchRun(
        make_research_agent(settings, traced_client, traced_tools, clock),
        make_critic_agent(traced_client, traced_tools),
        AssessorAgent(
            traced_client,
            TracedTools(assessor_tools, chosen, accumulator),
            settings.models.agents.portfolio_assessor,
            clock,
        ),
        context,
        make_item_facts_reader(traced_tools),
        int(settings.policy.max_critic_rounds),
        clock,
        chosen,
        accumulator,
        traced_client,
    )


def read_status(loaded: LoadedSettings[Settings], clock: Clock) -> StatusReport:
    """What `status` shows, from the database. Call `prepare_database` first."""
    from agentic_investment_research.infrastructure.database.instruments import (
        PostgresInstrumentStore,
    )
    from agentic_investment_research.infrastructure.database.ledger import (
        PostgresLedger,
    )
    from agentic_investment_research.infrastructure.database.market_data import (
        PostgresMarketDataStore,
    )
    from agentic_investment_research.infrastructure.database.policy import (
        PostgresPolicyReader,
    )
    from agentic_investment_research.infrastructure.database.positions import (
        PostgresPositionsReader,
    )
    from agentic_investment_research.infrastructure.database.price_history import (
        PostgresPriceHistoryStore,
    )
    from agentic_investment_research.infrastructure.database.structure import (
        PostgresStructureStore,
    )
    from agentic_investment_research.infrastructure.database.valuation import (
        PostgresValuationReader,
    )
    from agentic_investment_research.infrastructure.market_data.calendars import (
        ExchangeCalendars,
    )

    database = loaded.settings.database
    sources = StatusSources(
        ledger=PostgresLedger(database),
        instruments=PostgresInstrumentStore(database),
        positions=PostgresPositionsReader(database),
        valuation=PostgresValuationReader(database),
        policy_history=PostgresPolicyReader(database),
        market=PostgresMarketDataStore(database),
        history=PostgresPriceHistoryStore(database),
        structure=PostgresStructureStore(database),
        calendars=ExchangeCalendars(),
        price_providers=_price_descriptors(loaded.settings),
        evidence=lambda: _evidence_sources(loaded.settings, clock),
    )
    return assemble_status(loaded, sources, status_files(loaded), clock)


def _evidence_sources(settings: Settings, clock: Clock) -> EvidenceSources:
    """The stored reads of the evidence section and the standings of the three updates,
    which send nothing (spec 038)."""
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresEvidenceStatusReader,
    )

    return EvidenceSources(
        reader=PostgresEvidenceStatusReader(settings.database),
        filings=make_filings_update(settings, clock).standing,
        announcements=make_announcements_update(settings, clock).standing,
        news=make_news_update(settings, clock).standing,
    )


def start_command_log(
    loaded: LoadedSettings[Settings],
    run_id: str,
    logger: logging.Logger,
    command: Command,
) -> CommandLog:
    """Start logging, and write the first line of the command."""
    return CommandLog(loaded, run_id, logger, command)


def start_command_span(
    loaded: LoadedSettings[Settings], run_id: str, command: Command
) -> CommandSpan:
    """Open the span of the command. Call this after `prepare_telemetry()`."""
    return CommandSpan(loaded, run_id, command)


def make_call_store(loaded: LoadedSettings[Settings]) -> CallStore:
    """Where runs and model calls are kept. It connects only when it is used."""
    from agentic_investment_research.infrastructure.database.model_calls import (
        PostgresCallStore,
    )

    return PostgresCallStore(loaded.settings.database)


def make_model_client(
    loaded: LoadedSettings[Settings],
    clock: Clock,
    *,
    recordings: Path | None = None,
    transport: ModelTransport | None = None,
    store: CallStore | None = None,
    rates: RateSource | None = None,
    sleep: Sleep | None = None,
) -> ModelClient:
    """The model client for the profile: the replay client in `demo` and `test`, the
    real one otherwise. The guard, and so the outcome, cost and record code, is the
    same for both (REQ-007).

    Raises `SettingsError`, naming the setting, for `models.api` other than
    `responses` (ADR-0014), an endpoint that is not the Foundry address, and, for the
    real client, a missing endpoint. The other parameters are for tests.
    """
    from agentic_investment_research.infrastructure.database.model_calls import (
        PostgresRateSource,
    )
    from agentic_investment_research.infrastructure.models.credentials import (
        build_token_source,
    )
    from agentic_investment_research.infrastructure.models.framework import (
        FrameworkModelClient,
    )
    from agentic_investment_research.infrastructure.models.transport import (
        HttpModelTransport,
    )
    from agentic_investment_research.infrastructure.replay import (
        ReplayModelTransport,
    )

    settings = loaded.settings
    models = settings.models
    recorded = loaded.profile in RECORDED_PROFILES
    problems: list[str] = []
    if models.api != "responses":
        problems.append("models.api: only responses is supported by the model client")
    endpoint = None if models.endpoint is None else models.endpoint.get_secret_value()
    if endpoint is not None and not FOUNDRY_ENDPOINT.fullmatch(endpoint):
        problems.append("models.endpoint: must be the Foundry resource address")
    if endpoint is None and not recorded and transport is None:
        problems.append("models.endpoint: not set; give AIR_MODELS__ENDPOINT")
    if problems:
        raise SettingsError(problems)

    tokens = None
    if transport is not None:
        sender = transport
    elif recorded:
        sender = ReplayModelTransport(recordings or _MODEL_RECORDINGS)
    else:
        assert endpoint is not None  # checked above
        tokens = build_token_source(models, clock)
        sender = HttpModelTransport(endpoint, tokens)
    guard = ModelGuard(
        settings,
        sender,
        store if store is not None else make_call_store(loaded),
        rates if rates is not None else PostgresRateSource(settings.database),
        clock,
        sleep,
        tokens,
    )
    return FrameworkModelClient(settings, guard, endpoint or _RECORDED_BASE_URL)


def make_token_check(
    loaded: LoadedSettings[Settings], clock: Clock
) -> TokenCheck | None:
    """The sign-in step of `health`, or None when the profile uses recordings."""
    from agentic_investment_research.infrastructure.models.credentials import (
        EntraTokenCheck,
        build_token_source,
    )

    if loaded.profile in RECORDED_PROFILES:
        return None
    models = loaded.settings.models
    return EntraTokenCheck(
        build_token_source(models, clock), float(models.token_check_timeout_seconds)
    )
