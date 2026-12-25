"""The market data, price history and structure sections of `status`."""

from agentic_investment_research.application.market.market_status import (
    MarketDataStatus,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStatus,
)
from agentic_investment_research.application.market.structure import (
    StructureStatus,
    StructureStatusRow,
)
from agentic_investment_research.application.portfolio.instruments import (
    StatusFiles,
)
from agentic_investment_research.domain.market.market_data import (
    Group,
)
from agentic_investment_research.domain.market.technicals import HistoryState
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import aligned, say


def _print_prices(found: MarketDataStatus, files: StatusFiles | None) -> None:
    say(f"  Prices ({len(found.prices)}):")
    cells = [
        [
            *(fmt.quoted(row.name) or [fmt.text(row.isin)]),
            fmt.text(row.market),
            fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
            fmt.source_text(row.source),
            row.freshness.value,
        ]
        for row in found.prices
    ]
    lines = aligned(cells, [fmt.price_note(row) for row in found.prices])
    for row, line in zip(found.prices, lines, strict=True):
        say(line)
        for hint in fmt.price_hints(row, files):
            say(f"        {hint}")


def print_market_data(found: MarketDataStatus, files: StatusFiles | None) -> None:
    if found.empty:
        say("Market data")
        say("  none yet")
        return
    say(f"Market data (fresh = at most {found.max_age_days} trading day old)")
    if found.routing:
        say("  Price providers by market, in order:")
        width = max(len(fmt.text(market)) for market, _ in found.routing)
        for market, names in found.routing:
            listed = ", ".join(fmt.source_text(name) for name in names)
            say(f"    {fmt.text(market).ljust(width)}  {listed}")
    if found.prices:
        _print_prices(found, files)
    if found.benchmarks_not_chosen:
        say(f"  Benchmarks not chosen: {', '.join(found.benchmarks_not_chosen)}")
    if found.fx:
        say(f"  FX rates ({len(found.fx)}):")
        cells = [
            [
                f"{row.base}→{row.quote}",
                fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
                fmt.source_text(row.source),
                row.freshness.value,
            ]
            for row in found.fx
        ]
        notes = [
            fmt.attempt_text(row.attempt_state, row.attempt_reason, row.freshness)
            for row in found.fx
        ]
        for line in aligned(cells, notes):
            say(line)
    if found.currencies_without_rate:
        shown = ", ".join(
            f"{fmt.text(currency)} ({fmt.plural(count, 'instrument')})"
            for currency, count in found.currencies_without_rate
        )
        say(f"  Currencies without a configured rate: {shown}")
    if found.missing_keys:
        shown = ", ".join(
            f"{key.variable} in .env ({fmt.plural(key.instruments, 'instrument')})"
            for key in found.missing_keys
        )
        say(f"  Missing API keys: {shown}")


def print_price_history(found: PriceHistoryStatus) -> None:
    if found.empty:
        say("Price history and indicators")
        say("  none yet")
        return
    say(f"Price history and indicators (window = {found.history_days} sessions)")
    rows = fmt.history_rows(found.rows)
    cells = [
        [
            *(fmt.quoted(row.name) or [fmt.text(row.isin)]),
            fmt.text(row.market),
            fmt.history_state_text(row.state),
            f"{row.sessions}/{found.history_days}",
            fmt.NO_DATE
            if row.oldest is None or row.newest is None
            else f"{row.oldest.isoformat()} → {row.newest.isoformat()}",
            fmt.indicator_counts(row),
        ]
        for row in rows
    ]
    notes = []
    for row in rows:
        if row.group is Group.BENCHMARK:
            markets = ", ".join(fmt.text(m) for m in row.benchmark_markets)
            notes.append(f"(benchmark {markets})")
        elif row.group is Group.WATCHLIST:
            notes.append("(watchlist)")
        else:
            notes.append("")
    for row, line in zip(rows, aligned(cells, notes), strict=True):
        say(line)
        if row.state is HistoryState.FAILED:
            reason = "" if row.reason is None else f": {row.reason.value}"
            say(f"        last attempt failed{reason}")
            if row.retry_after is not None:
                say(
                    "        run import --retry-failed to try again now "
                    f"(otherwise on {row.retry_after.isoformat()})"
                )
            continue
        hint = fmt.history_hint(row)
        if hint is not None:
            say(f"        {hint}")


def print_structure(found: StructureStatus) -> None:
    say("Market structure")
    if found.empty:
        say("  none yet")
        return
    name_width = max(len(_structure_name(row)) for row in found.rows)
    market_width = max(len(fmt.text(row.market)) for row in found.rows)
    for row in fmt.structure_rows(found.rows):
        parts = [
            _structure_name(row).ljust(name_width),
            fmt.text(row.market).ljust(market_width),
            fmt.structure_state(row),
        ]
        if row.as_of is not None:
            parts.append(f"as of {row.as_of.isoformat()}")
        confirmed = fmt.structure_confirmed(row)
        if confirmed is not None:
            parts.append(f"confirmed {confirmed.isoformat()}")
        if row.stale:
            parts.append("stale")
        if row.group is Group.BENCHMARK:
            markets = ", ".join(fmt.text(m) for m in row.benchmark_markets)
            parts.append(f"(benchmark {markets})")
        elif row.group is Group.WATCHLIST:
            parts.append("(watchlist)")
        say(f"  {'  '.join(parts)}")
        for line in fmt.structure_zones(row):
            say(f"        {line}")
    say(f"  {fmt.ZONES_EXPLAINED}")


def _structure_name(row: StructureStatusRow) -> str:
    return " ".join(fmt.quoted(row.name)) or fmt.text(row.isin)
