"""How the values `status` shows read as text.

The terminal output (`main`) and the Markdown report (`status_markdown`) both use these,
so that they never show a figure differently.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
)
from agentic_investment_research.application.market.market_status import (
    PriceRow,
)
from agentic_investment_research.application.market.price_history import PriceHistoryRow
from agentic_investment_research.application.market.structure import StructureStatusRow
from agentic_investment_research.application.portfolio.instruments import (
    InstrumentLine,
    StatusFiles,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Freshness,
    Group,
    Reason,
)
from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    StructureResult,
    ZoneRole,
)
from agentic_investment_research.domain.market.technicals import HistoryState
from agentic_investment_research.domain.market.zone_strength import StrengthReason
from agentic_investment_research.domain.performance.figures import Coverage, Missing
from agentic_investment_research.domain.performance.income import IncomeFigure
from agentic_investment_research.domain.performance.valuation import (
    round_money,
    round_percent,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    EXACT,
    Figure,
    NotAppliedReason,
    Unavailable,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    ReconcileFeeBasis,
    ReconcileFlag,
    ReconcileLine,
)


def shown(name: str) -> str:
    """A file name, with characters that could control the terminal escaped."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in name)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def reason_text(reason: Reason | None) -> str:
    """`rate limit`; a pending history with no reason waits for its split list."""
    return "split list" if reason is None else reason.value.replace("_", " ")


def age(days: int) -> str:
    return "today" if days == 0 else f"{plural(days, 'day')} ago"


_SECONDS_PER_MINUTE = 60  # not a setting: seconds in a minute


def duration_text(seconds: int) -> str:
    """`40 s` under a minute, else `1 min` or `1 min 20 s`."""
    minutes, rest = divmod(seconds, _SECONDS_PER_MINUTE)
    if not minutes:
        return f"{rest} s"
    return f"{minutes} min" + (f" {rest} s" if rest else "")


def text(value: str) -> str:
    """Broker text for the terminal, with control characters escaped."""
    return shown(value)


def quoted(value: str | None) -> list[str]:
    return [] if not value else [f'"{text(value)}"']


def joined(names: Sequence[str]) -> str:
    """`a`, `a and b` or `a, b and c`."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def instrument_text(line: InstrumentLine) -> str:
    listed = f"{line.isin} {line.mic}" if line.mic else f"{line.isin} {line.currency}"
    return "  ".join([*quoted(line.name), listed])


NO_DATE = "—"  # not a setting: the dash that stands for a missing value


HOLDINGS_LABEL = "holdings export"  # not a setting: how the source is named


def source_text(source: str | None) -> str:
    if source is None:
        return NO_DATE
    return HOLDINGS_LABEL if source == HOLDINGS_EXPORT else source


def attempt_text(
    state: FetchState | None,
    reason: Reason | None,
    freshness: Freshness,
    provider: str | None = None,
) -> str:
    """Why the value is missing, or that the last attempt did not answer, and at which
    provider when there is one."""
    if state is None or reason is None:
        return ""
    label = "not fetched" if state is FetchState.NOT_FETCHED else state.value
    by = "" if provider is None else f" ({text(provider)})"
    if freshness is Freshness.MISSING:
        return f"{label}: {reason.value}{by}"
    return f"last attempt {label}: {reason.value}{by}"


def price_note(row: PriceRow) -> str:
    note = attempt_text(
        row.attempt_state, row.attempt_reason, row.freshness, row.attempt_provider
    )
    if row.attempt_reason is Reason.NO_SOURCE:
        market = text(row.market)
        if row.routed_source != HOLDINGS_EXPORT:
            why = (
                f"{text(row.routed_source)} does not serve {market}, add a provider "
                f"for {market} to providers.prices.routing"
            )
        elif row.group is Group.HOLDING:
            why = "the holdings export has no price"
        else:
            why = f"not held, and {market} has no provider"
        note = f"no_source: {why}"
    if row.group is Group.BENCHMARK:
        markets = ", ".join(text(m) for m in row.benchmark_markets)
        note += f"{'  ' if note else ''}(benchmark {markets})"
    elif row.group is Group.WATCHLIST:
        note += f"{'  ' if note else ''}(watchlist)"
    return note


NEEDS_SYMBOL = (Reason.SYMBOL_NOT_FOUND, Reason.NOT_FOUND)


def price_hints(row: PriceRow, files: StatusFiles | None) -> list[str]:
    """What the investor can do about a price, one line each, indented under it."""
    lines = []
    hinted = False
    if (
        row.attempt_state is FetchState.FAILED
        and row.attempt_reason in NEEDS_SYMBOL
        and row.routed_source != HOLDINGS_EXPORT
    ):
        where = files.overrides if files is not None else "the overrides file"
        lines.append(f"add to {where}:")
        lines.append(
            f"  - {{match: {{isin: {text(row.isin)}}}, "
            f"symbols: {{{row.routed_source}: <symbol>}}}}"
        )
        hinted = True
    if row.retry_after is not None:
        lead = "or run" if hinted else "run"
        lines.append(
            f"{lead} import --retry-failed to try again now "
            f"(otherwise on {row.retry_after.isoformat()})"
        )
    return lines


HISTORY_HINTS = {
    HistoryState.LIMITED: "the provider has no older sessions; the window fills as "
    "days pass",
}


def history_hint(row: PriceHistoryRow) -> str | None:
    """The line under a row that needs an explanation or an action."""
    match row.state:
        case HistoryState.LIMITED:
            return HISTORY_HINTS[HistoryState.LIMITED]
        case HistoryState.NO_SOURCE:
            market = text(row.market)
            return (
                f"{market} has no price provider: add one to its list in "
                "providers.prices.routing for history"
            )
        case HistoryState.PENDING if row.reason is Reason.NO_API_KEY:
            return "waits for an API key, see Missing API keys above"
        case HistoryState.PENDING:
            # `splits_wait`: the window is filled, so only the split list is missing
            what = "split list" if row.splits_wait else "history"
            if row.reason is None:
                # Never asked for, e.g. a target added since the last import
                return f"the {what} is due: the next import asks for it"
            if row.reason is Reason.RATE_LIMIT:
                provider = source_text(row.source)
                return (
                    f"the {what} waits for the {provider} rate limit: "
                    "continues on the next import"
                )
            return (
                f"the {what} waits ({reason_text(row.reason)}): "
                "continues on the next import"
            )
        case _:
            return None


# What needs attention first. Not a setting: the order of the rows
_HISTORY_ORDER = (
    HistoryState.FAILED,
    HistoryState.NO_SOURCE,
    HistoryState.PENDING,
    HistoryState.LIMITED,
    HistoryState.COMPLETE,
)


def history_rows(rows: Sequence[PriceHistoryRow]) -> list[PriceHistoryRow]:
    """The rows by state, the ones that need attention first, then by the number of
    indicators that are ok, fewest first. Equal rows keep their order."""
    return sorted(rows, key=lambda row: (_HISTORY_ORDER.index(row.state), row.ok))


def history_state_text(state: HistoryState) -> str:
    return state.value.replace("_", " ")


def indicator_counts(row: PriceHistoryRow) -> str:
    """`1 session with no bar  12 ok, 1 unavailable (no_benchmark)`."""
    parts = []
    if row.ok:
        parts.append(f"{row.ok} ok")
    if row.unavailable:
        why = f" ({row.unavailable_reason})" if row.unavailable_reason else ""
        parts.append(f"{row.unavailable} unavailable{why}")
    counts = ", ".join(parts) or "no values yet"
    if row.missing_sessions:
        return f"{plural(row.missing_sessions, 'session')} with no bar  {counts}"
    return counts


CENTS = Decimal("0.01")  # not a setting: amounts are shown to two decimals


def figure(value: Decimal) -> str:
    """A quantity as stored, never in scientific form."""
    return f"{value:f}"


def shown_amount(figure: Figure | None) -> str:
    if not isinstance(figure, Amount):
        return NO_DATE
    return f"{figure.value.quantize(CENTS, ROUND_HALF_EVEN):f} {figure.currency}"


def signed(value: Decimal) -> str:
    return f"{value:+f}"


def flag_figures(line: ReconcileLine) -> str:
    flag = line.flag
    if (
        flag is ReconcileFlag.MATCH
        and line.fee_basis is ReconcileFeeBasis.FEES_EXCLUDED
    ):
        return (
            f"cost {shown_amount(line.rebuilt_cost)}  "
            f"holdings {shown_amount(line.snapshot_cost)}  "
            f"matches with fees excluded "
            f"({shown_amount(line.fee_exclusive_cost)})"
        )
    if flag is ReconcileFlag.QUANTITY_DIFFERENCE:
        assert line.rebuilt_quantity is not None
        assert line.snapshot_quantity is not None
        assert line.quantity_difference is not None
        return (
            f"rebuilt {figure(line.rebuilt_quantity)}  "
            f"holdings {figure(line.snapshot_quantity)}  "
            f"difference {signed(line.quantity_difference)}"
        )
    if flag is ReconcileFlag.VALUE_DIFFERENCE:
        pct = line.value_difference_pct
        shown = (
            NO_DATE if pct is None else f"{pct.quantize(CENTS, ROUND_HALF_EVEN):+f}%"
        )
        return (
            f"cost {shown_amount(line.rebuilt_cost)}  "
            f"holdings {shown_amount(line.snapshot_cost)}  difference {shown}"
            + (
                f"  fees-excluded cost {shown_amount(line.fee_exclusive_cost)}"
                if line.fee_exclusive_cost is not None
                else ""
            )
        )
    if flag is ReconcileFlag.HELD_WITHOUT_HISTORY:
        assert line.snapshot_quantity is not None
        return f"holdings {figure(line.snapshot_quantity)}"
    if flag is ReconcileFlag.NOT_IN_HOLDINGS:
        assert line.rebuilt_quantity is not None
        return f"rebuilt {figure(line.rebuilt_quantity)}"
    if flag is ReconcileFlag.COST_UNAVAILABLE:
        reasons = [
            figure.reason.value
            for figure in (line.rebuilt_cost, line.snapshot_cost)
            if isinstance(figure, Unavailable)
        ]
        # Both are amounts, so they are in two currencies
        reason = reasons[0] if reasons else NotAppliedReason.MIXED_CURRENCY.value
        return f"quantities agree; cost unavailable ({reason})"
    return "see Instruments"  # instrument_unresolved


def reconcile_fee_summary(lines: Sequence[ReconcileLine]) -> str | None:
    """Summarize holdings whose cost matched with fees included, excluded or either."""
    included = sum(line.fee_basis is ReconcileFeeBasis.FEES_INCLUDED for line in lines)
    excluded = sum(line.fee_basis is ReconcileFeeBasis.FEES_EXCLUDED for line in lines)
    either = sum(line.fee_basis is ReconcileFeeBasis.EITHER for line in lines)
    if not (included or excluded or either):
        return None
    return (
        f"cost basis matches: {included} with fees included, "
        f"{excluded} with fees excluded, {either} either"
    )


def line_name(line: ReconcileLine, names: Mapping[Identity, str]) -> str:
    if line.instrument is None:
        return "".join(quoted(line.name)) or NO_DATE
    return "".join(quoted(names.get(line.instrument))) or text(line.instrument.isin)


UNAVAILABLE = "unavailable"  # not a setting: how a figure that is not known reads


def n(value: Decimal) -> str:
    """Money without its currency: half-even to two decimals, with separators."""
    return f"{round_money(value):,f}"


def pct(value: Decimal) -> str:
    return f"{round_percent(value):f}"


def policy_pct(fraction: Decimal) -> str:
    """A policy fraction as a display-only percent, half-even to two places."""
    with localcontext(EXACT):
        return f"{round_percent(EXACT.multiply(fraction, Decimal(100))):f}%"


def gone(missing: Missing) -> str:
    """`unavailable (reason)`, with the rebuild's reason for a cost."""
    detail = "" if missing.detail is None else f": {missing.detail.value}"
    return f"{UNAVAILABLE} ({missing.reason.value}{detail})"


def shown_money(figure: Amount | Missing, *, code: bool = True) -> str:
    if isinstance(figure, Missing):
        return gone(figure)
    amount = n(figure.value)
    return f"{amount} {figure.currency}" if code else amount


def shown_number(figure: Decimal | Missing, shown: str | None = None) -> str:
    if isinstance(figure, Missing):
        return gone(figure)
    return shown if shown is not None else pct(figure)


def holding_name(holding: Identity, names: Mapping[Identity, str]) -> str:
    return "".join(quoted(names.get(holding))) or text(holding.isin)


def income_figure(figure: IncomeFigure) -> str:
    amount = shown_money(figure.amount, code=False)
    return f"{amount}{left_out(figure.coverage)}"


def left_out(coverage: Coverage) -> str:
    return f"  ({coverage.left_out} left out)" if coverage.left_out else ""


# Market structure (spec 021, contracts/cli.md). Prices are rounded here only


def price(value: Decimal) -> str:
    return f"{value.quantize(CENTS, ROUND_HALF_EVEN):f}"


def _band(bottom: Decimal, top: Decimal) -> str:
    return f"{price(bottom)} – {price(top)}"


def unavailable_text(result: StructureResult) -> str:
    """`unavailable (insufficient_history: needs 60, has 59)`."""
    assert result.reason is not None
    why = result.reason.value
    if result.needed is not None:
        why += f": needs {result.needed}, has {result.available}"
    return f"unavailable ({why})"


def structure_state(row: StructureStatusRow) -> str:
    """The market state, `range 95.00 – 110.00` for a range, or why there is none."""
    result = row.state
    if result is None:
        return "none computed"
    content = result.content
    if not isinstance(content, MarketState):
        return unavailable_text(result)
    if content.top is None or content.bottom is None:
        return content.label
    return f"{content.label} {_band(content.bottom, content.top)}"


def structure_confirmed(row: StructureStatusRow) -> date | None:
    """The confirmation date of the state: none when undetermined or unavailable."""
    content = None if row.state is None else row.state.content
    return content.confirmed if isinstance(content, MarketState) else None


ZONES_EXPLAINED = (  # not a setting: the words that explain the zones
    "Zones are price bands where the price turned around before: support is below the "
    "latest close, resistance above it, the nearest first. Touches count the turns. A "
    "strong zone was touched several separate times since the price last closed through "
    "it, at least once recently, and the price moved clearly away. This describes past "
    "prices and predicts nothing."
)
ZONE_ROLES: tuple[ZoneRole, ...] = ("support", "at_price", "resistance")
# Not a setting: the words of the reasons a zone is not strong (spec 032, contracts/cli)
REASON_WORDS: dict[StrengthReason, str] = {
    StrengthReason.TOO_FEW_TOUCHES: "too few separate touches",
    StrengthReason.TOO_OLD: "too old",
    StrengthReason.REJECTION_UNKNOWN: "reaction not yet known",
    StrengthReason.WEAK_REJECTION: "weak reaction",
}


def structure_rows(rows: Sequence[StructureStatusRow]) -> list[StructureStatusRow]:
    """The rows with a market state first, then those with zones only, then those with
    nothing available. Each part keeps its order."""

    def missing(row: StructureStatusRow) -> int:
        if row.state is not None and row.state.content is not None:
            return 0
        return 1 if row.zones is not None and row.zones.content is not None else 2

    return sorted(rows, key=missing)


def zones_of(row: StructureStatusRow, role: ZoneRole) -> list[PriceZone]:
    """The zones of one role, the nearest to the price first."""
    content = None if row.zones is None else row.zones.content
    found = (
        [
            zone
            for zone in content or ()
            if isinstance(zone, PriceZone) and zone.role == role
        ]
        if isinstance(content, tuple)
        else []
    )
    return sorted(found, key=lambda zone: zone.bottom, reverse=role == "support")


def zone_band(zone: PriceZone) -> str:
    return _band(zone.bottom, zone.top)


def zones_missing(row: StructureStatusRow) -> str | None:
    """`no zones`, or why there are none. Nothing when there are zones, when nothing is
    computed, or when the state already gives the same reason."""
    result = row.zones
    if result is None:
        return None
    if result.content is None:
        why = unavailable_text(result)
        return None if why == structure_state(row) else f"zones {why}"
    return None if result.content else "no zones"


def zone_verdict(zone: PriceZone) -> list[str]:
    """What is said of the strength of a zone, each part for its own place: `strong` or
    `not strong: ` and the reasons in the order of the rule, then `broken <date>` for the
    last break. A zone with no assessment, stored under the rule of spec 021, shows only
    what it has."""
    found = zone.assessment
    if found is None:
        return [] if zone.strength is None else [zone.strength]
    broken = found.last_break is not None
    words = [
        REASON_WORDS[reason]
        + (
            " since the break"
            if broken and reason is StrengthReason.TOO_FEW_TOUCHES
            else ""
        )
        for reason in found.reasons
    ]
    parts = ["not strong: " + ", ".join(words)] if words else ["strong"]
    if found.last_break is not None:
        parts.append(f"broken {found.last_break.isoformat()}")
    return parts


def structure_zones(row: StructureStatusRow) -> list[str]:
    """A line per zone, or why there are none."""
    lines = []
    for role in ZONE_ROLES:
        for zone in zones_of(row, role):
            line = (
                f"{role.replace('_', ' ').ljust(len('resistance'))}  "
                f"{zone_band(zone)}  {len(zone.touches)} touches"
            )
            lines.append("  ".join([line, *zone_verdict(zone)]))
    missing = zones_missing(row)
    return lines if missing is None else [missing]
