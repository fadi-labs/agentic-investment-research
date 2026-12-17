"""Connects the adapters in `infrastructure` to the interfaces."""

import logging
import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.import_run import (
    run_import as import_and_update,
)
from agentic_investment_research.application.importing import ConfirmAsOf, ImportSummary
from agentic_investment_research.application.instruments import StatusFiles
from agentic_investment_research.application.log_fields import Command
from agentic_investment_research.application.market_data import (
    MarketCalendars,
    MarketDataConfig,
    MarketDataSummary,
    Sleeper,
)
from agentic_investment_research.application.market_update import update_market_data
from agentic_investment_research.application.policy import (
    ValuationCandidateEvidenceReader,
)
from agentic_investment_research.application.policy import (
    simulate_purchase as _simulate_policy_purchase,
)
from agentic_investment_research.application.settings import (
    LoadedSettings,
    SettingsError,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.application.status import StatusReport
from agentic_investment_research.application.status_report import StatusSources
from agentic_investment_research.application.status_report import (
    read_status as assemble_status,
)
from agentic_investment_research.application.transport import ProviderTransport
from agentic_investment_research.application.valuation import ValuationReader
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.instruments import Identity
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluationInput,
    PurchaseSimulation,
)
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

__all__ = [
    "CommandSpan",
    "load_settings",
    "make_clock",
    "prepare_database",
    "prepare_telemetry",
    "read_status",
    "run_import",
    "start_command_log",
    "start_command_span",
    "simulate_policy_purchase",
    "status_files",
    "write_status_report",
]
_STATUS_REPORT = "status.md"  # not a setting: replaced on every run


def load_settings() -> LoadedSettings[Settings]:
    """Load the settings from the current folder and the environment, then the
    mapping of every enabled broker. Raises `SettingsError` for either.
    """
    root = Path.cwd()
    loaded = load(Settings, root, os.environ)
    mappings = load_mappings(root, loaded.settings.brokers, loaded.profile)
    _check_calendars(loaded.settings)
    return replace(loaded, broker_mappings=mappings)


def simulate_policy_purchase(
    loaded: LoadedSettings[Settings],
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Amount,
    *,
    valuation_reader: ValuationReader,
    calendars: MarketCalendars,
    clock: Clock,
) -> PurchaseSimulation:
    """Compose a simulation with the same stored-only evidence sources as valuation."""
    candidate_reader = ValuationCandidateEvidenceReader(
        valuation_reader,
        loaded.settings,
        calendars,
        clock,
    )
    return _simulate_policy_purchase(
        loaded.settings,
        inputs,
        candidate,
        amount,
        candidate_reader=candidate_reader,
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


def run_import(
    loaded: LoadedSettings[Settings],
    confirm_as_of: ConfirmAsOf,
    clock: Clock,
    *,
    transport: ProviderTransport | None = None,
    sleeper: Sleeper | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    retry_failed: bool = False,
) -> ImportSummary:
    """Import the files in the import folder, resolve instruments and update market data.
    Call `prepare_database` first.

    Stops before touching any file with `HashKeyMissing`, or with `ImportRunning`
    while another import holds the lock. The transport and the sleeper default to the
    providers' real services and a real wait, and tests give replays and fakes.
    `on_wait` is told of a wait for a per-minute limit. `retry_failed` ignores the waits
    of failed price attempts for this run only.
    """
    from agentic_investment_research.infrastructure.database.instruments import (
        PostgresInstrumentStore,
    )
    from agentic_investment_research.infrastructure.database.ledger import (
        PostgresLedger,
    )

    settings = loaded.settings
    brokers = settings.brokers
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
            settings, clock, transport, sleeper, on_wait, retry_failed
        ),
    )


def _update_market_data(
    settings: Settings,
    clock: Clock,
    transport: ProviderTransport | None,
    sleeper: Sleeper | None,
    on_wait: Callable[[str, int], None] | None,
    retry_failed: bool,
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
    from agentic_investment_research.infrastructure.market_data.registry import (
        PRICE_ADAPTERS,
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
        price_providers={
            name: adapter.create(getattr(providers, name))
            for name, adapter in PRICE_ADAPTERS.items()
        },
        fx_provider=FrankfurterRates(providers.frankfurter),
        history_store=PostgresPriceHistoryStore(settings.database),
        structure_store=PostgresStructureStore(settings.database),
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        retry_failed=retry_failed,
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
    )
    return assemble_status(loaded, sources, status_files(loaded), clock)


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
