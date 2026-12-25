"""The market data update: FX, prices, histories, indicators and structure (spec 012,
spec 013, spec 021).

Logs hold counts, provider names, states and durations: never a name, ISIN, symbol, price
or address.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from time import perf_counter
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market import (
    fx_history,
    price_history,
    structure,
)
from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    FxProvider,
    HistorySummary,
    IndicatorSummary,
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    MarketDataSummary,
    PriceProvider,
    RateHistory,
    RequestBudget,
    Sleeper,
    SourceSummary,
    StructureSummary,
    build_targets,
    sold_targets,
)
from agentic_investment_research.application.market.market_fetch import FetchRun
from agentic_investment_research.application.market.market_prices import (
    fetch_prices,
    fetch_rates,
)
from agentic_investment_research.application.market.market_requests import (
    MILLISECONDS,
    RequestObserver,
)
from agentic_investment_research.application.progress import Progress, Step, no_progress
from agentic_investment_research.application.transport import ProviderTransport
from agentic_investment_research.domain.market.market_data import Target, fetch_order

_logger = logging.getLogger(__name__)
_UPDATED: Event = "market_data_updated"
_UNEXPECTED_ERROR: Event = "unexpected_error"
_HISTORY_UPDATED: Event = "price_history_updated"
_INDICATORS_COMPUTED: Event = "indicators_computed"
_STRUCTURE_COMPUTED: Event = "structure_computed"
_RATE_HISTORY_UPDATED: Event = "rate_history_updated"


def _series_reader(
    run: FetchRun, targets: Sequence[Target]
) -> price_history.SeriesReader:
    """What the indicator and structure steps need of the run."""
    return price_history.SeriesReader(
        store=run.store,
        history_store=run.history_store,
        calendars=run.calendars,
        config=run.config,
        providers={name: each.descriptor for name, each in run.price_providers.items()},
        awaiting_splits=price_history.awaiting_splits(run, targets),
    )


def _in_report_order(run: FetchRun, fx: str) -> dict[str, SourceSummary]:
    """The counts per source: FX, the price providers, the holdings export, the rest."""
    found = run.source_counts()
    order = [fx, *run.price_providers, HOLDINGS_EXPORT]
    names = [name for name in order if name in found]
    names += [name for name in found if name not in names]
    return {name: found[name] for name in names}


def update_market_data(
    *,
    store: MarketDataStore,
    budget: RequestBudget,
    calendars: MarketCalendars,
    transport: ProviderTransport,
    sleeper: Sleeper,
    clock: Clock,
    config: MarketDataConfig,
    price_providers: Mapping[str, PriceProvider],
    fx_provider: FxProvider,
    history_store: price_history.PriceHistoryStore,
    structure_store: structure.StructureStore,
    observer: RequestObserver | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    retry_failed: bool = False,
    on_progress: Progress = no_progress,
) -> MarketDataSummary:
    """Fetch the FX rates and the end-of-day prices that are due, within the budgets.

    A price request asks for the whole history window, so the price and the history
    come from one request (spec 013, REQ-002); the history states are saved at the end.

    `retry_failed` ignores the waits of failed attempts for this run only (REQ-016e);
    the cache rule, the budgets, the order and the symbols stay as they are.

    FX first, then the prices in the fetch order: holdings, benchmarks, watchlist. A
    failure of one target never stops the others. Nothing is stored that a provider did
    not give, and no value is moved to another date.
    """
    started = perf_counter()
    budget.prune(clock.now())
    run = FetchRun(
        store=store,
        history_store=history_store,
        budget=budget,
        calendars=calendars,
        transport=transport,
        sleeper=sleeper,
        clock=clock,
        config=config,
        price_providers=price_providers,
        observer=observer,
        on_wait=on_wait,
        retry_failed=retry_failed,
        on_progress=on_progress,
    )
    inputs = store.target_inputs()
    targets = fetch_order(build_targets(inputs, config))
    benchmarks = {
        market: each.instrument_id
        for each in inputs
        for market in each.benchmark_markets
    }
    on_progress(Step.FX_RATES, 0, 0)
    fetch_rates(run, fx_provider)
    rate_history: tuple[RateHistory, ...] = ()
    rate_history_failed = False
    try:
        rate_history = fx_history.update_history(run, fx_provider)
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        rate_history_failed = True
    fetch_prices(run, targets)
    # From here on a target's source is the provider that holds its data: the one that
    # served it in this run, else the one it had (spec 028, research R3)
    targets = tuple(
        each.served_by(run.served[each.instrument_id])
        if each.instrument_id in run.served
        else each
        for each in targets
    )
    history: Mapping[str, HistorySummary] = {}
    indicators: Mapping[str, IndicatorSummary] = {}
    history_failed = indicators_failed = False
    # Sold inside a configured period: a split list for the returns and nothing else.
    # Its own failure leaves the histories of the other targets to run
    sold: tuple[Target, ...] = ()
    try:
        sold = sold_targets(
            store.past_inputs(),
            config,
            run.now.astimezone(ZoneInfo(config.timezone)).date(),
            store.first_transaction_date(),
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        history_failed = True
    try:
        history = price_history.finish_histories(run, targets, sold)
    except Exception as error:
        # Only the type and place are logged: the prices are stored already
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        history_failed = True
    on_progress(Step.INDICATORS, 0, 0)
    try:
        indicators = price_history.compute_and_store_indicators(
            _series_reader(run, targets), run.now, targets, benchmarks
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        indicators_failed = True
    structure_summary: Mapping[str, StructureSummary] = {}
    structure_failed = False
    try:
        # Stored bars and split events only: no request is sent (spec 021, REQ-013)
        structure_summary = structure.compute_and_store_structure(
            _series_reader(run, targets), structure_store, run.now, targets
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        structure_failed = True
    summary = MarketDataSummary(
        _in_report_order(run, fx_provider.descriptor.name),
        history,
        indicators,
        history_failed,
        indicators_failed,
        structure_summary,
        structure_failed,
        round(run.allowance.spent),
        config.max_wait_seconds,
        run.allowance.refused,
        rate_history,
        rate_history_failed,
    )
    duration = round((perf_counter() - started) * MILLISECONDS)
    for source, found in summary.sources.items():
        _logger.info(
            _UPDATED,
            extra={
                "provider": source,
                "fetched": found.fetched,
                "unchanged": found.unchanged,
                "not_fetched": sum(found.not_fetched.values()),
                "failed": found.failed,
                "requests": found.requests,
                "waited_ms": round(run.allowance.spent * MILLISECONDS),
                "duration_ms": duration,
            },
        )
    if rate_history:
        _logger.info(
            _RATE_HISTORY_UPDATED,
            extra={
                "provider": fx_provider.descriptor.name,
                "fetched": sum(each.years for each in rate_history),
                "failed": sum(each.failed for each in rate_history),
                "duration_ms": duration,
            },
        )
    for source, each in summary.history.items():
        _logger.info(
            _HISTORY_UPDATED,
            extra={
                "provider": source,
                "backfilled": each.backfilled,
                "extended": each.extended,
                "pending": sum(each.pending.values()),
                "failed": each.failed,
                "split_lists": each.split_lists,
                "splits_signalled": each.splits_signalled,
                "requests": each.requests,
                "duration_ms": duration,
            },
        )
    if summary.indicators:
        _logger.info(
            _INDICATORS_COMPUTED,
            extra={
                "computed": sum(each.computed for each in summary.indicators.values()),
                "unavailable": sum(
                    each.unavailable for each in summary.indicators.values()
                ),
                "already_stored": sum(
                    each.already_stored for each in summary.indicators.values()
                ),
                "duration_ms": duration,
            },
        )
    for source, computed in summary.structure.items():
        _logger.info(
            _STRUCTURE_COMPUTED,
            extra={
                "provider": source,
                "computed": computed.computed,
                "unavailable": computed.unavailable,
                "already_stored": computed.already_stored,
                "failed": computed.failed,
                "duration_ms": duration,
            },
        )
    return summary
