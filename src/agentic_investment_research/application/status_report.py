"""Assembles what `status` shows from the stored data: resolution when it is due, then
each section. A section that fails says so, and the others are still shown."""

import logging
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from typing import Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.importing import ImportRunning
from agentic_investment_research.application.instruments import (
    InstrumentStore,
    ResolutionConfig,
    StatusFiles,
    instrument_status,
    markets_of,
    needs_resolution,
    resolve_instruments,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market_data import (
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
)
from agentic_investment_research.application.market_status import market_data_status
from agentic_investment_research.application.policy import (
    PolicyHistoryReader,
    investment_policy,
    recent_high_inputs,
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
    PriceHistoryStore,
    price_history_status,
)
from agentic_investment_research.application.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.application.status import (
    StatusReader,
    StatusReport,
    import_status,
)
from agentic_investment_research.application.structure import (
    StructureStore,
    structure_status,
)
from agentic_investment_research.application.valuation import (
    PolicyStatus,
    ValuationConfig,
    ValuationReader,
    ValuationStatus,
    valuation_status,
)
from agentic_investment_research.domain.instruments import (
    Identity,
    assign_sleeve_fields,
)
from agentic_investment_research.domain.investment_policy import (
    PolicyEvaluationInput,
    RecentHighInput,
    evaluate_policy,
)
from agentic_investment_research.domain.reconciliation import Reconciliation
from agentic_investment_research.domain.valuation import Valuation

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"
_POSITIONS_RECONCILED: Event = "positions_reconciled"
_PORTFOLIO_VALUED: Event = "portfolio_valued"


class StatusLedger(Protocol):
    def exclusive(self) -> AbstractContextManager[None]:
        """Hold the one-import lock, or raise `ImportRunning`."""
        ...

    def unit_of_work(self) -> AbstractContextManager[StatusReader]: ...


@dataclass(frozen=True)
class StatusSources:
    """The stored data that `status` reads."""

    ledger: StatusLedger
    instruments: InstrumentStore
    positions: PositionsReader
    valuation: ValuationReader
    policy_history: PolicyHistoryReader
    market: MarketDataStore
    history: PriceHistoryStore
    structure: StructureStore
    calendars: MarketCalendars


def read_status(
    loaded: LoadedSettings[Settings],
    sources: StatusSources,
    files: StatusFiles,
    clock: Clock,
) -> StatusReport:
    """Every section of `status`.

    Resolves instruments first when stored rows or settings changed since the last run
    (REQ-013). It takes the import lock without waiting. While an import holds it,
    nothing is written: the instruments shown are made fresh in memory from the
    current settings and the stored sources, and the section says that an import is
    running.
    """
    settings = loaded.settings
    markets = markets_of(loaded.broker_mappings)
    config = ResolutionConfig.from_settings(settings)
    market_config = MarketDataConfig.from_settings(settings)
    running = False
    if needs_resolution(sources.instruments, markets=markets, config=config):
        try:
            with sources.ledger.exclusive():
                resolve_instruments(
                    sources.instruments, clock, markets=markets, config=config
                )
        except ImportRunning:
            running = True
    with sources.ledger.unit_of_work() as session:
        report = import_status(
            session,
            settings.portfolio.accounts,
            loaded.broker_mappings,
            clock,
            ZoneInfo(settings.markets.timezone),
        )
    found = instrument_status(
        sources.instruments, markets=markets, files=files, config=config
    )
    reconciliation, valuation = positions_and_valuation(
        loaded,
        sources.positions,
        sources.valuation,
        sources.calendars,
        files,
        clock,
        sources.policy_history,
    )
    return replace(
        report,
        instruments=replace(found, import_running=running),
        reconciliation=reconciliation,
        valuation=valuation,
        market_data=market_data_status(
            store=sources.market,
            calendars=sources.calendars,
            clock=clock,
            config=market_config,
        ),
        price_history=price_history_status(
            store=sources.market,
            history_store=sources.history,
            calendars=sources.calendars,
            clock=clock,
            config=market_config,
        ),
        structure=structure_status(
            store=sources.market,
            structure_store=sources.structure,
            calendars=sources.calendars,
            clock=clock,
            config=market_config,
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
    files: StatusFiles,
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
        found = reconciliation_status(reader, rebuilds, config, clock, files)
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return _failed_reconciliation(config)
    if found.accounts:
        _logger.info(_POSITIONS_RECONCILED, extra=found.counts)
    return found


def _policy_status(
    loaded: LoadedSettings[Settings],
    found: ValuationStatus,
    valuation: Valuation,
    reader: ValuationReader,
    calendars: MarketCalendars,
    rebuilds: Sequence[AccountRebuild],
    policy_history_reader: PolicyHistoryReader | None,
) -> PolicyStatus:
    """The current policy, evaluated on the valuation and the positions under it."""
    settings = loaded.settings
    known = reader.instruments()
    policy = investment_policy(
        settings, effective_hash=settings_hash(settings, loaded.broker_mappings)
    )
    references = {
        holding.instrument: holding.reference for holding in valuation.holdings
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
                valuation,
                open_lots,
                sleeves,
                {identity: info.id for identity, info in known.items()},
                policy,
                policy_history_reader,
                calendars,
                ValuationConfig.from_settings(settings),
            )
        except Exception as error:
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
    evaluation = evaluate_policy(
        PolicyEvaluationInput(
            on=valuation.on,
            base_currency=valuation.base,
            policy=policy,
            valuation=valuation,
            positions=tuple(
                state
                for account in rebuilds
                for state in account.rebuilt.positions_on(valuation.on)
            ),
            reference_fields=references,
            sleeves=sleeves,
            recent_high_inputs=recent,
            open_lots=open_lots,
        )
    )
    return PolicyStatus(
        evaluation=evaluation, names=found.names, empty=not valuation.holdings
    )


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
    if found.valuation is not None:
        # A failure here keeps the valuation, and the section says that the policy
        # could not be checked
        try:
            found = replace(
                found,
                policy=_policy_status(
                    loaded,
                    found,
                    found.valuation,
                    reader,
                    calendars,
                    rebuilds,
                    policy_history_reader,
                ),
            )
        except Exception as error:
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            found = replace(found, policy_failed=True)
    if found.labels:
        _logger.info(_PORTFOLIO_VALUED, extra=found.counts)
    return found


def positions_and_valuation(
    loaded: LoadedSettings[Settings],
    positions: PositionsReader,
    valuation: ValuationReader,
    calendars: MarketCalendars,
    files: StatusFiles,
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
    reconciliation = positions_status(loaded, positions, files, clock, rebuilds)
    return reconciliation, valuation_section(
        loaded,
        valuation,
        calendars,
        rebuilds,
        reconciliation,
        clock,
        policy_history_reader,
    )
