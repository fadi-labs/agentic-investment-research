"""Market structure: the store port and the step of the market data update (spec 021).

The step reads stored bars and split events only and sends no request. Logs hold counts,
provider names, statuses, reasons and durations: never a name, ISIN, symbol, price,
swing date, band or label (REQ-015).
"""

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    StructureSummary,
    build_targets,
    closed_day,
    latest_session,
    value_freshness,
)
from agentic_investment_research.application.market.price_history import (
    SeriesReader,
    StoredHistory,
    read_series,
)
from agentic_investment_research.domain.market.market_data import (
    Freshness,
    Group,
    Target,
)
from agentic_investment_research.domain.market.structure import (
    StructureParameters,
    StructureResult,
    compute_structure,
    structure_parameters_key,
    structure_series_key,
)
from agentic_investment_research.domain.market.technicals import (
    SplitEvent,
    split_adjust,
)

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"


@dataclass(frozen=True)
class StructureRow:
    """One structure result to store, with the settings and the series it came from
    (data-model.md, `structure_results`). `source_series` holds only text, dates and
    ids. Never logged: it names an instrument."""

    instrument_id: int
    as_of: date
    result: StructureResult
    parameters: StructureParameters
    source_series: Mapping[str, Any]
    series_key: str
    computed_at: datetime


class StructureStore(Protocol):
    def add_structure_results(self, rows: Sequence[StructureRow]) -> int:
        """Store the results that are not stored yet (same instrument, as-of date,
        kind, parameters and series key). How many were new. Never changes a row."""
        ...

    def current_structure(
        self, *, adjusted: bool, parameters_key: str
    ) -> tuple[StructureRow, ...]:
        """Per instrument and kind, among the results with these parameters whose
        `source_series.adjustment` matches `adjusted` (`none` when off, `split` or
        `pending` when on), the one with the newest as-of date, then the latest
        computed (REQ-012)."""
        ...


def _compute_one(
    reader: SeriesReader,
    structure_store: StructureStore,
    now: datetime,
    target: Target,
    lists: Mapping[tuple[int, str], StoredHistory],
) -> Counter[str]:
    """Compute and store the three results of one target. The series is adjusted here
    with the split events up to its newest bar only, so that a later split changes no
    result (spec 021, REQ-009, research R2)."""
    series = read_series(reader, target, lists)
    events: tuple[SplitEvent, ...] = ()
    bars = series.bars
    if series.adjustment == "split" and series.points:
        newest = series.points[-1].as_of
        events = tuple(e for e in series.events if e.ex_date <= newest)
        bars = split_adjust(series.points, events)
    parameters = reader.config.structure
    results = compute_structure(
        parameters,
        bars,
        splits_pending=series.pending,
        adjusted=reader.config.use_adjusted_prices,
    )
    calendar = reader.config.calendars.get(target.market)
    latest = (
        None
        if calendar is None
        else latest_session(reader.calendars, now, reader.config, calendar)
    )
    as_of = (
        bars[-1].as_of
        if bars
        else latest or closed_day(reader.calendars, now, reader.config, calendar)
    )
    key = structure_series_key(
        bars, events, provider=target.source, adjustment=series.adjustment
    )
    rows = [
        StructureRow(
            instrument_id=target.instrument_id,
            as_of=as_of,
            result=result,
            parameters=parameters,
            source_series=series.source(target.source),
            series_key=key,
            computed_at=now,
        )
        for result in results
    ]
    computed = structure_store.add_structure_results(
        [row for row in rows if row.result.status == "ok"]
    )
    unavailable = structure_store.add_structure_results(
        [row for row in rows if row.result.status != "ok"]
    )
    return Counter(
        computed=computed,
        unavailable=unavailable,
        already_stored=len(rows) - computed - unavailable,
    )


def compute_and_store_structure(
    reader: SeriesReader,
    structure_store: StructureStore,
    now: datetime,
    targets: Sequence[Target],
) -> dict[str, StructureSummary]:
    """Compute the structure of every target, routed or not, from what is stored, and
    store the results that are not stored yet (REQ-013). A failure of one target never
    stops the others. Counts per source only come back."""
    lists = reader.history_store.history_states()
    counts: dict[str, Counter[str]] = {}
    for target in targets:
        total = counts.setdefault(target.source, Counter())
        try:
            total.update(_compute_one(reader, structure_store, now, target, lists))
        except Exception as error:
            # Only the type and place are logged
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            total["failed"] += 1
    return {
        source: StructureSummary(
            computed=c["computed"],
            unavailable=c["unavailable"],
            already_stored=c["already_stored"],
            failed=c["failed"],
        )
        for source, c in counts.items()
    }


# What `status` shows (REQ-014). Nothing here fetches, computes or writes.


@dataclass(frozen=True)
class StructureStatusRow:
    """The current structure of one target. Never logged: it names an instrument."""

    instrument_id: int
    name: str | None
    isin: str
    market: str
    group: Group
    benchmark_markets: tuple[str, ...]
    as_of: date | None  # None when nothing is computed yet
    stale: bool
    state: StructureResult | None
    zones: StructureResult | None


@dataclass(frozen=True)
class StructureStatus:
    rows: tuple[StructureStatusRow, ...]

    @property
    def empty(self) -> bool:
        return not self.rows


def structure_status(
    *,
    store: MarketDataStore,
    structure_store: StructureStore,
    calendars: MarketCalendars,
    clock: Clock,
    config: MarketDataConfig,
) -> StructureStatus:
    """The current market state and zones of each target, those of the current settings,
    in the order of the `Price history and indicators` section: group, then name."""
    now = clock.now()
    inputs = store.target_inputs()
    named = {each.instrument_id: each for each in inputs}
    found = {
        (each.instrument_id, each.result.kind): each
        for each in structure_store.current_structure(
            adjusted=config.use_adjusted_prices,
            parameters_key=structure_parameters_key(config.structure),
        )
    }
    rows = []
    for target in build_targets(inputs, config):
        each = named[target.instrument_id]
        state = found.get((target.instrument_id, "market_state"))
        zones = found.get((target.instrument_id, "zones"))
        shown = state or zones
        rows.append(
            StructureStatusRow(
                instrument_id=target.instrument_id,
                name=each.name,
                isin=target.isin,
                market=target.market,
                group=target.group,
                benchmark_markets=each.benchmark_markets,
                as_of=None if shown is None else shown.as_of,
                stale=shown is not None
                and value_freshness(
                    calendars,
                    config.calendars.get(target.market),
                    shown.as_of,
                    now,
                    config.max_age_days,
                )
                is Freshness.STALE,
                state=None if state is None else state.result,
                zones=None if zones is None else zones.result,
            )
        )
    rows.sort(key=lambda r: (r.group, (r.name or r.isin).casefold(), r.instrument_id))
    return StructureStatus(tuple(rows))
