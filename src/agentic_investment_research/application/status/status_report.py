"""Assembles what `status` shows from the stored data: resolution when it is due, then
each section. A section that fails says so, and the others are still shown."""

import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from typing import Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceSources,
    EvidenceStatus,
    evidence_status,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    ProviderDescriptor,
    TargetInput,
)
from agentic_investment_research.application.market.market_status import (
    market_data_status,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStore,
    price_history_status,
)
from agentic_investment_research.application.market.structure import (
    StructureStore,
    structure_status,
)
from agentic_investment_research.application.performance.returns import (
    ReturnsConfig,
    ReturnsReader,
    ReturnsStatus,
    returns_status,
)
from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    RiskStatus,
    risk_status,
)
from agentic_investment_research.application.performance.valuation import (
    PolicyStatus,
    ValuationConfig,
    ValuationReader,
    ValuationStatus,
    valuation_status,
)
from agentic_investment_research.application.policy.policy import (
    PolicyHistoryReader,
    policy_inputs,
)
from agentic_investment_research.application.portfolio.instruments import (
    InstrumentStore,
    ResolutionConfig,
    StatusFiles,
    instrument_status,
    markets_of,
    needs_resolution,
    resolve_instruments,
)
from agentic_investment_research.application.portfolio.positions import (
    AccountRebuild,
    PositionsConfig,
    PositionsReader,
    ReconciliationStatus,
    rebuild_accounts,
    reconciliation_status,
    today_in,
)
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.status.status import (
    StatusReader,
    StatusReport,
    import_status,
)
from agentic_investment_research.application.update.importing import ImportRunning
from agentic_investment_research.domain.performance.valuation import Valuation
from agentic_investment_research.domain.policy.investment_policy import evaluate_policy
from agentic_investment_research.domain.portfolio.reconciliation import Reconciliation

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"
_POSITIONS_RECONCILED: Event = "positions_reconciled"
_PORTFOLIO_VALUED: Event = "portfolio_valued"
_RETURNS_COMPUTED: Event = "returns_computed"
_RISK_COMPUTED: Event = "risk_computed"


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
    valuation: ReturnsReader  # the valuation's reads and those of the returns
    policy_history: PolicyHistoryReader
    market: MarketDataStore
    history: PriceHistoryStore
    structure: StructureStore
    calendars: MarketCalendars
    price_providers: Mapping[str, ProviderDescriptor]
    # Built when the section is read, inside its own failure boundary
    evidence: Callable[[], EvidenceSources]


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
    rebuilt: list[Sequence[AccountRebuild]] = []
    reconciliation, valuation = positions_and_valuation(
        loaded,
        sources.positions,
        sources.valuation,
        sources.calendars,
        files,
        clock,
        sources.policy_history,
        on_rebuilt=rebuilt.append,
    )
    returns = returns_section(
        loaded,
        rebuilt[0] if rebuilt else None,
        sources.valuation,
        sources.history,
        sources.market,
        sources.calendars,
        clock,
        _flagged(reconciliation),
        sources.price_providers,
    )
    return replace(
        report,
        instruments=replace(found, import_running=running),
        reconciliation=reconciliation,
        valuation=valuation,
        returns=returns,
        evidence=evidence_section(
            loaded, sources.evidence, sources.market.target_inputs, clock
        ),
        risk=risk_section(
            loaded,
            rebuilt[0] if rebuilt else None,
            valuation,
            sources.valuation,
            sources.history,
            sources.market,
            sources.calendars,
            clock,
            sources.price_providers,
        ),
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
    evaluation = evaluate_policy(
        policy_inputs(
            settings,
            effective_hash=settings_hash(settings, loaded.broker_mappings),
            valuation=valuation,
            instruments=reader.instruments(),
            rebuilds=rebuilds,
            calendars=calendars,
            policy_history_reader=policy_history_reader,
        )
    )
    return PolicyStatus(
        evaluation=evaluation, names=found.names, empty=not valuation.holdings
    )


def _flagged(reconciliation: ReconciliationStatus) -> int | None:
    """The flagged count, or None when no account was reconciled."""
    reconciled = any(
        isinstance(account.reconciliation, Reconciliation)
        for account in reconciliation.accounts
    )
    return reconciliation.counts["flagged"] if reconciled else None


def returns_section(
    loaded: LoadedSettings[Settings],
    rebuilds: Sequence[AccountRebuild] | None,
    reader: ReturnsReader,
    history: PriceHistoryStore,
    market: MarketDataStore,
    calendars: MarketCalendars,
    clock: Clock,
    flagged: int | None,
    price_providers: Mapping[str, ProviderDescriptor],
) -> ReturnsStatus:
    """The returns section of `status`. A failure, of this section or of the rebuild
    (`rebuilds` is None), gives a section that says so: only its type and place are
    logged. The log lines hold counts and reasons only (spec 034, REQ-018)."""
    config = ReturnsConfig.from_settings(loaded.settings, price_providers)
    failed = ReturnsStatus(
        (), {}, config.valuation.base, None, empty=False, failed=True
    )
    if rebuilds is None:
        return failed
    try:
        found = returns_status(
            rebuilds, reader, history, market, calendars, config, clock, flagged
        )
        counts, reasons = found.counts, found.reasons
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return failed
    if not found.empty:
        _logger.info(_RETURNS_COMPUTED, extra=counts)
        for reason, count in sorted(reasons.items()):
            _logger.info(
                _RETURNS_COMPUTED,
                extra={"reason": reason.value, "unavailable": count},
            )
    return found


def risk_section(
    loaded: LoadedSettings[Settings],
    rebuilds: Sequence[AccountRebuild] | None,
    valuation: ValuationStatus,
    reader: ReturnsReader,
    history: PriceHistoryStore,
    market: MarketDataStore,
    calendars: MarketCalendars,
    clock: Clock,
    price_providers: Mapping[str, ProviderDescriptor],
) -> RiskStatus:
    """The risk section of `status`, which shares the rebuilds and the valuation. A
    failure, of this section, of the rebuild (`rebuilds` is None) or of the valuation,
    gives a section that says so: only its type and place are logged. The log lines
    hold counts and reasons only (spec 035, REQ-016)."""
    config = RiskConfig.from_settings(loaded.settings, price_providers)
    failed = RiskStatus(None, {}, config.valuation.base, empty=False, failed=True)
    if rebuilds is None or valuation.valuation is None:
        return failed
    try:
        found = risk_status(
            rebuilds,
            valuation.valuation,
            reader,
            history,
            market,
            calendars,
            config,
            clock,
        )
        counts, reasons = found.counts, found.reasons
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return failed
    if not found.empty:
        _logger.info(_RISK_COMPUTED, extra=counts)
        for reason, count in sorted(reasons.items()):
            _logger.info(
                _RISK_COMPUTED,
                extra={"reason": reason.value, "unavailable": count},
            )
    return found


def evidence_section(
    loaded: LoadedSettings[Settings],
    sources: Callable[[], EvidenceSources],
    targets: Callable[[], Sequence[TargetInput]],
    clock: Clock,
) -> EvidenceStatus:
    """The filings, announcements and news section of `status` (spec 038). A failure,
    also of building what it reads, gives a section that says so: only its type and
    place are logged."""
    try:
        return evidence_status(
            sources(), targets(), clock, loaded.settings.rules.max_lookback_days
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        return EvidenceStatus((), failed=True)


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
        found = valuation_status(
            rebuilds,
            reader,
            calendars,
            ValuationConfig.from_settings(settings),
            clock,
            _flagged(reconciliation),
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
    on_rebuilt: Callable[[Sequence[AccountRebuild]], None] | None = None,
) -> tuple[ReconciliationStatus, ValuationStatus]:
    """The fifth and sixth sections of `status`. The accounts are rebuilt once, and the
    reconciliation and the valuation share the rebuilds (spec 016, research R8).
    `on_rebuilt` receives them, so that the returns share them too (spec 034)."""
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
    if on_rebuilt is not None:
        on_rebuilt(rebuilds)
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
