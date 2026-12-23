"""The `import` command: store the files, resolve instruments, update market data (spec 009,
spec 010, spec 012).

A later step that fails does not undo an earlier one. Only the type and place of its
error are logged.
"""

import logging
from collections.abc import Callable
from dataclasses import replace
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.importing import (
    ConfirmAsOf,
    ExportReader,
    HashKeyMissing,
    ImportFolder,
    ImportSummary,
    LedgerStore,
    hash_key_missing,
    import_exports,
)
from agentic_investment_research.application.instruments import (
    InstrumentStore,
    ResolutionConfig,
    markets_of,
    resolve_instruments,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market_data import MarketDataSummary
from agentic_investment_research.application.progress import Progress, Step, no_progress
from agentic_investment_research.application.settings import LoadedSettings
from agentic_investment_research.application.settings_models import Settings

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"


def run_import(
    loaded: LoadedSettings[Settings],
    confirm_as_of: ConfirmAsOf,
    clock: Clock,
    *,
    folder: ImportFolder,
    reader: ExportReader,
    ledger: LedgerStore,
    instruments: InstrumentStore,
    update_market: Callable[[], MarketDataSummary],
    on_progress: Progress = no_progress,
) -> ImportSummary:
    """Import the files in the import folder, resolve instruments and update market data.

    Stops before touching any file with `HashKeyMissing`, or with `ImportRunning`
    while another import holds the lock, which is held until the update ends.
    """
    settings = loaded.settings
    brokers = settings.brokers
    if hash_key_missing(loaded.broker_mappings, brokers.account_hash_key):
        raise HashKeyMissing
    config = ResolutionConfig.from_settings(settings)
    markets = markets_of(loaded.broker_mappings)
    with ledger.exclusive():
        summary = import_exports(
            folder=folder,
            reader=reader,
            store=ledger,
            clock=clock,
            zone=ZoneInfo(settings.markets.timezone),
            confirm_as_of=confirm_as_of,
            accounts=settings.portfolio.accounts,
            max_file_mb=brokers.max_file_mb,
            imports_days=settings.retention.imports_days,
            overrides=config.overrides,
            markets=markets,
            on_progress=on_progress,
        )
        # Also when no file was imported: the settings may have changed
        on_progress(Step.INSTRUMENTS, 0, 0)
        try:
            resolved = resolve_instruments(
                instruments, clock, markets=markets, config=config
            )
        except Exception as error:
            # The imports stay stored
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            return replace(summary, instruments_failed=True)
        summary = replace(summary, instruments=resolved)
        # Also when no file was imported: the prices and rates may be due
        try:
            updated = update_market()
        except Exception as error:
            # The exit code stays as it was
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            return replace(summary, market_data_failed=True)
        return replace(summary, market_data=updated)
