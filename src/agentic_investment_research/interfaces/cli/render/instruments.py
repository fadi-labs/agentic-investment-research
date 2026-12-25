"""The instruments section of `status`."""

from collections.abc import Sequence

from agentic_investment_research.application.portfolio.instruments import (
    InstrumentLine,
    InstrumentStatus,
    StatusFiles,
    UnresolvedGroup,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say
from agentic_investment_research.interfaces.cli.render.overrides import PROFILE_FOLDER


def _row_counts(group: UnresolvedGroup) -> str:
    parts = []
    if group.holding_rows:
        parts.append(fmt.plural(group.holding_rows, "holding row"))
    if group.transactions:
        parts.append(fmt.plural(group.transactions, "transaction"))
    return (
        f"  ({', '.join(parts)})" if group.holding_rows + group.transactions > 1 else ""
    )


_PROFILE_NOTE = (  # not a setting: help text
    "    Entries added to {file} go under instrument_overrides: instruments:"
)


def _print_unresolved(
    lines: list[str], group: UnresolvedGroup, files: StatusFiles
) -> bool:
    """Add the lines of a group; whether they name the overrides file."""
    reason = group.reason.value
    if group.market is not None:
        reason += f' "{fmt.text(group.market)}"'
    parts = [
        f"{group.broker} {group.kind}",
        *fmt.quoted(group.name),
        *([fmt.text(group.ticker)] if group.ticker else []),
        *([group.currency] if group.currency else []),
        reason,
    ]
    lines.append(f"    {'  '.join(parts)}{_row_counts(group)}")
    names_file = False
    disabled = group.broker not in files.mappings
    if group.market is not None and not disabled:
        lines.append(
            f'      add "{fmt.text(group.market)}" to the markets map of '
            f"{files.mapping(group.broker)}, or:"
        )
    elif group.override is not None:
        lines.append(f"      add to {files.overrides}:")
        names_file = True
    if group.hint is not None:
        lines.append(f"      {group.hint}")
    if group.override is not None:
        lines.append(f"        - {fmt.text(group.override)}")
    if group.market is not None and disabled:
        lines.append(
            f"      {group.broker} is not enabled: its mapping applies once it is "
            "enabled again"
        )
    return names_file


def _print_gap(
    lines: list[str], line: InstrumentLine, rest: str, override: str | None
) -> None:
    lines.append(f"    {fmt.instrument_text(line)}{rest}")
    if override is not None:
        lines.append(f"        - {fmt.text(override)}")


def _entries(positions: Sequence[int]) -> str:
    return ", ".join(f"entry {n}" for n in positions)


def instrument_lines(found: InstrumentStatus) -> list[str]:
    lines: list[str] = []
    lines.append("Instruments")
    if found.empty:
        lines.append("  none yet")
        return lines
    if found.import_running:
        lines.append("  Import running: instruments may be out of date.")
    lines.append(
        f"  {found.held} held, {found.on_watchlist} on the watchlist, "
        f"{fmt.plural(found.benchmarks, 'benchmark')}, "
        f"{fmt.plural(found.past, 'past instrument')}"
    )
    if found.unresolved:
        lines.append(f"  Unresolved ({len(found.unresolved)}):")
        names_file = [
            _print_unresolved(lines, g, found.files) for g in found.unresolved
        ]
        # Said once, after the groups, as it holds for every `add to` line
        if any(names_file) and found.files.overrides.startswith(PROFILE_FOLDER):
            lines.append(_PROFILE_NOTE.format(file=found.files.overrides))
    if found.invalid_isins:
        lines.append(f"  Not valid ISIN from the broker ({len(found.invalid_isins)}):")
        for invalid in found.invalid_isins:
            lines.append(
                f"    {'  '.join([f'{invalid.broker} {invalid.kind}', *fmt.quoted(invalid.name)])}"
            )
    if found.replaced_isins:
        lines.append(
            f"  Overrides that replaced a broker ISIN ({len(found.replaced_isins)}):"
        )
        for line in found.replaced_isins:
            lines.append(f"    {fmt.instrument_text(line)}")
    if found.no_sleeve:
        lines.append(f"  No sleeve ({len(found.no_sleeve)}):")
        for gap in found.no_sleeve:
            rest = f"  {gap.problem.value}"
            if gap.rule_key is not None:
                rest += f": add {gap.rule_key} to portfolio.sleeve_rules"
            if gap.tags:
                rest += f": {fmt.joined([fmt.text(t) for t in gap.tags])}"
            _print_gap(lines, gap.instrument, rest, gap.override)
    if found.etf_without_kind:
        lines.append(
            "  ETF without etf_kind, treated as narrow "
            f"({len(found.etf_without_kind)}):"
        )
        for etf in found.etf_without_kind:
            _print_gap(lines, etf.instrument, "", etf.override)
    if found.past_needing_exchange:
        lines.append(
            "  Past instruments that need an exchange "
            f"({len(found.past_needing_exchange)}):"
        )
        for past in found.past_needing_exchange:
            lines.append(
                f"    {past.isin} {past.currency}  listed on {fmt.joined(past.mics)}"
            )
            if past.override is not None:
                lines.append(f"        - {past.override}")
    if found.conflicting_overrides:
        lines.append(
            f"  Overrides that conflict ({len(found.conflicting_overrides)}): "
            f"{_entries(found.conflicting_overrides)}"
        )
    if found.unused_overrides:
        lines.append(
            f"  Overrides that match nothing ({len(found.unused_overrides)}): "
            f"{_entries(found.unused_overrides)}"
        )
    if found.disagreements:
        lines.append(
            f"  Fields that two sources set differently ({len(found.disagreements)}):"
        )
        for item in found.disagreements:
            decides, *differ = item.sources
            lines.append(
                f"    {fmt.instrument_text(item.instrument)}  {item.field}: "
                f"{decides} differs from {fmt.joined(differ)}"
            )
    if found.unlisted_markets:
        shown = ", ".join(
            f"{mic} ({fmt.plural(count, 'instrument')})"
            for mic, count in found.unlisted_markets
        )
        lines.append(
            f"  Markets not in the settings ({len(found.unlisted_markets)}): {shown}"
        )
    if found.markets_without_benchmark:
        lines.append(
            "  Markets without a benchmark: "
            f"{', '.join(found.markets_without_benchmark)}"
        )
    return lines


def print_instruments(found: InstrumentStatus) -> None:
    for line in instrument_lines(found):
        say(line)
