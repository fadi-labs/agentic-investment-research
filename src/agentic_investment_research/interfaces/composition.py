"""Connects the adapters in `infrastructure` to the interfaces."""

import logging
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.importing import (
    ConfirmAsOf,
    HashKeyMissing,
    ImportRunning,
    ImportSummary,
    hash_key_missing,
    import_exports,
)
from agentic_investment_research.application.instruments import (
    ResolutionConfig,
    StatusFiles,
    instrument_status,
    needs_resolution,
    resolve_instruments,
)
from agentic_investment_research.application.log_fields import Command, Event
from agentic_investment_research.application.market_data import (
    MarketCalendars,
    MarketDataConfig,
    MarketDataSummary,
    Sleeper,
    market_data_status,
    update_market_data,
)
from agentic_investment_research.application.policy import (
    PolicyHistoryReader,
    ValuationCandidateEvidenceReader,
    investment_policy,
    recent_high_inputs,
)
from agentic_investment_research.application.policy import (
    simulate_purchase as _simulate_policy_purchase,
)
from agentic_investment_research.application.positions import (
    AccountRebuild,
    PositionsConfig,
    PositionsReader,
    ReconciliationStatus,
    rebuild_accounts,
    reconciliation_status,
    today_in,
)
from agentic_investment_research.application.price_history import (
    price_history_status,
)
from agentic_investment_research.application.settings import (
    LoadedSettings,
    SettingsError,
    settings_hash,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.application.status import StatusReport, import_status
from agentic_investment_research.application.structure import structure_status
from agentic_investment_research.application.transport import ProviderTransport
from agentic_investment_research.application.valuation import (
    PolicyStatus,
    ValuationConfig,
    ValuationReader,
    ValuationStatus,
    valuation_status,
)
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.instruments import (
    Identity,
    assign_sleeve_fields,
)
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluationInput,
    PurchaseSimulation,
    RecentHighInput,
    evaluate_policy,
)
from agentic_investment_research.domain.reconciliation import Reconciliation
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
_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"
_STATUS_REPORT = "status.md"  # not a setting: replaced on every run
_POSITIONS_RECONCILED: Event = "positions_reconciled"
_PORTFOLIO_VALUED: Event = "portfolio_valued"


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


def _markets_of(loaded: LoadedSettings[Settings]) -> dict[str, dict[str, str]]:
    """The market text to MIC map of each enabled broker."""
    return {m.broker: dict(m.mapping.markets) for m in loaded.broker_mappings}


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
    if hash_key_missing(loaded.broker_mappings, brokers.account_hash_key):
        raise HashKeyMissing
    store = PostgresLedger(settings.database)
    folder = FileSystemImportFolder(
        Path.cwd(),
        brokers.import_folder,
        brokers.processed_folder,
        brokers.failed_folder,
        clock,
    )
    reader = MappingExportReader(loaded.broker_mappings, brokers.account_hash_key)
    config = ResolutionConfig.from_settings(settings)
    markets = _markets_of(loaded)
    with store.exclusive():
        summary = import_exports(
            folder=folder,
            reader=reader,
            store=store,
            clock=clock,
            zone=ZoneInfo(settings.markets.timezone),
            confirm_as_of=confirm_as_of,
            accounts=settings.portfolio.accounts,
            max_file_mb=brokers.max_file_mb,
            imports_days=settings.retention.imports_days,
            overrides=config.overrides,
            markets=markets,
        )
        # Also when no file was imported: the settings may have changed
        try:
            resolved = resolve_instruments(
                PostgresInstrumentStore(settings.database),
                clock,
                markets=markets,
                config=config,
            )
        except Exception as error:
            # Only the type and place are logged. The imports stay stored
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            return replace(summary, instruments_failed=True)
        summary = replace(summary, instruments=resolved)
        # Also when no file was imported: the prices and rates may be due
        try:
            updated = _update_market_data(
                settings, clock, transport, sleeper, on_wait, retry_failed
            )
        except Exception as error:
            # Only the type and place are logged, and the exit code stays as it was
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            return replace(summary, market_data_failed=True)
        return replace(summary, market_data=updated)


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
    from agentic_investment_research.infrastructure.market_data.eodhd import (
        EodhdPrices,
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
    from agentic_investment_research.infrastructure.market_data.twelvedata import (
        TwelveDataPrices,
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
            "twelvedata": TwelveDataPrices(providers.twelvedata),
            "eodhd": EodhdPrices(providers.eodhd),
        },
        fx_provider=FrankfurterRates(providers.frankfurter),
        history_store=PostgresPriceHistoryStore(settings.database),
        structure_store=PostgresStructureStore(settings.database),
        observer=LoggingRequestObserver(),
        on_wait=on_wait,
        retry_failed=retry_failed,
    )


def read_status(loaded: LoadedSettings[Settings], clock: Clock) -> StatusReport:
    """The import status of each account and the instruments. Call `prepare_database`
    first.

    Resolves instruments first when stored rows or settings changed since the last run
    (REQ-013). It takes the import lock without waiting. While an import holds it,
    nothing is written: the instruments shown are made fresh in memory from the
    current settings and the stored sources, and the section says that an import is
    running.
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

    settings = loaded.settings
    ledger = PostgresLedger(settings.database)
    store = PostgresInstrumentStore(settings.database)
    markets = _markets_of(loaded)
    config = ResolutionConfig.from_settings(settings)
    running = False
    if needs_resolution(store, markets=markets, config=config):
        try:
            with ledger.exclusive():
                resolve_instruments(store, clock, markets=markets, config=config)
        except ImportRunning:
            running = True
    with ledger.unit_of_work() as session:
        report = import_status(
            session,
            settings.portfolio.accounts,
            loaded.broker_mappings,
            clock,
            ZoneInfo(settings.markets.timezone),
        )
    found = instrument_status(
        store, markets=markets, files=status_files(loaded), config=config
    )
    reconciliation, valuation = positions_and_valuation(
        loaded,
        PostgresPositionsReader(settings.database),
        PostgresValuationReader(settings.database),
        ExchangeCalendars(),
        clock,
        PostgresPolicyReader(settings.database),
    )
    return replace(
        report,
        instruments=replace(found, import_running=running),
        reconciliation=reconciliation,
        valuation=valuation,
        market_data=market_data_status(
            store=PostgresMarketDataStore(settings.database),
            calendars=ExchangeCalendars(),
            clock=clock,
            config=MarketDataConfig.from_settings(settings),
        ),
        price_history=price_history_status(
            store=PostgresMarketDataStore(settings.database),
            history_store=PostgresPriceHistoryStore(settings.database),
            calendars=ExchangeCalendars(),
            clock=clock,
            config=MarketDataConfig.from_settings(settings),
        ),
        structure=structure_status(
            store=PostgresMarketDataStore(settings.database),
            structure_store=PostgresStructureStore(settings.database),
            calendars=ExchangeCalendars(),
            clock=clock,
            config=MarketDataConfig.from_settings(settings),
        ),
    )


def _failed_reconciliation(config: PositionsConfig) -> ReconciliationStatus:
    return ReconciliationStatus(
        method=config.method,
        accounts=(),
        unused_allocations=(),
        empty=False,
        failed=True,
    )


def positions_status(
    loaded: LoadedSettings[Settings],
    reader: PositionsReader,
    clock: Clock,
    rebuilds: Sequence[AccountRebuild] | None = None,
) -> ReconciliationStatus:
    """The positions and reconciliation section of `status`. A failure gives a section
    that says so: only its type and place are logged, and the exit code stays as it
    was (research R14). The log line holds counts only (REQ-023).

    `rebuilds` are the accounts rebuilt already, which the valuation shares (spec 016,
    research R8). Without them the accounts are rebuilt here."""
    settings = loaded.settings
    config = PositionsConfig.from_settings(settings)
    try:
        if rebuilds is None:
            rebuilds = rebuild_accounts(
                reader,
                settings.portfolio.accounts,
                loaded.broker_mappings,
                config,
                today_in(clock, config),
            )
        found = reconciliation_status(
            reader, rebuilds, config, clock, status_files(loaded)
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return _failed_reconciliation(config)
    if found.accounts:
        _logger.info(_POSITIONS_RECONCILED, extra=found.counts)
    return found


def valuation_section(
    loaded: LoadedSettings[Settings],
    reader: ValuationReader,
    calendars: MarketCalendars,
    rebuilds: Sequence[AccountRebuild],
    reconciliation: ReconciliationStatus,
    clock: Clock,
    policy_history_reader: PolicyHistoryReader | None = None,
) -> ValuationStatus:
    """The portfolio valuation section of `status`. A failure gives a section that says
    so: only its type and place are logged, and the exit code stays as it was. The log
    line holds four counts and nothing else (spec 016, research R15, REQ-023)."""
    settings = loaded.settings
    try:
        reconciled = [
            account
            for account in reconciliation.accounts
            if isinstance(account.reconciliation, Reconciliation)
        ]
        found = valuation_status(
            rebuilds,
            reader,
            calendars,
            ValuationConfig.from_settings(settings),
            clock,
            reconciliation.counts["flagged"] if reconciled else None,
            settings_hash(settings, loaded.broker_mappings),
        )
        if found.valuation is not None:
            known = reader.instruments()
            policy = investment_policy(
                settings,
                effective_hash=settings_hash(settings, loaded.broker_mappings),
            )
            references = {
                holding.instrument: holding.reference
                for holding in found.valuation.holdings
            }
            sleeves = {
                identity: assign_sleeve_fields(
                    identity, info.reference, settings.portfolio.sleeve_rules
                ).sleeve
                for identity, info in known.items()
                if identity in references
            }
            open_lots = {
                identity: tuple(
                    lot
                    for account in rebuilds
                    for lot in account.rebuilt.lots
                    if lot.instrument == identity and lot.remaining_quantity > 0
                )
                for identity in references
            }
            recent: Mapping[Identity, RecentHighInput] = {}
            if policy_history_reader is not None:
                try:
                    recent = recent_high_inputs(
                        found.valuation,
                        open_lots,
                        sleeves,
                        {identity: info.id for identity, info in known.items()},
                        policy,
                        policy_history_reader,
                        calendars,
                        ValuationConfig.from_settings(settings),
                    )
                except Exception as error:
                    _logger.error(
                        _UNEXPECTED_ERROR, exc_info=error.with_traceback(None)
                    )
            policy_inputs = PolicyEvaluationInput(
                on=found.valuation.on,
                base_currency=found.valuation.base,
                policy=policy,
                valuation=found.valuation,
                positions=tuple(
                    state
                    for account in rebuilds
                    for state in account.rebuilt.positions_on(found.valuation.on)
                ),
                reference_fields=references,
                sleeves=sleeves,
                recent_high_inputs=recent,
                open_lots=open_lots,
            )
            evaluation = evaluate_policy(policy_inputs)
            found = replace(
                found,
                policy=PolicyStatus(
                    evaluation=evaluation,
                    names=found.names,
                    empty=not found.valuation.holdings,
                ),
            )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return ValuationStatus(
            valuation=None,
            names={},
            labels={},
            to_fix=(),
            reconciliation_flagged=None,
            empty=False,
            failed=True,
        )
    if found.labels:
        _logger.info(_PORTFOLIO_VALUED, extra=found.counts)
    return found


def positions_and_valuation(
    loaded: LoadedSettings[Settings],
    positions: PositionsReader,
    valuation: ValuationReader,
    calendars: MarketCalendars,
    clock: Clock,
    policy_history_reader: PolicyHistoryReader | None = None,
) -> tuple[ReconciliationStatus, ValuationStatus]:
    """The fifth and sixth sections of `status`. The accounts are rebuilt once, and the
    reconciliation and the valuation share the rebuilds (spec 016, research R8)."""
    settings = loaded.settings
    config = PositionsConfig.from_settings(settings)
    try:
        rebuilds = rebuild_accounts(
            positions,
            settings.portfolio.accounts,
            loaded.broker_mappings,
            config,
            today_in(clock, config),
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return _failed_reconciliation(config), ValuationStatus(
            valuation=None,
            names={},
            labels={},
            to_fix=(),
            reconciliation_flagged=None,
            empty=False,
            failed=True,
        )
    reconciliation = positions_status(loaded, positions, clock, rebuilds)
    return reconciliation, valuation_section(
        loaded,
        valuation,
        calendars,
        rebuilds,
        reconciliation,
        clock,
        policy_history_reader,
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
