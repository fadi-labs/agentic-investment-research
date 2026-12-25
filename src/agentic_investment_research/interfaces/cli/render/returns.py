"""The `Returns` section of `status` (spec 034, contracts/cli.md).

The lines are printed as they are; the report builds its tables from the same words, so
that both say the same. It names instruments: for the user's screen and report only.
"""

from collections import Counter
from decimal import Decimal

from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.domain.performance.returns import (
    SINCE_START,
    BenchmarkReturn,
    Gap,
    PeriodBlock,
    PeriodReturn,
    ReturnReason,
    Xirr,
    round_return,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say

PORTFOLIO = "Portfolio"  # not a setting: how the whole portfolio is labelled
FAILED = "Returns could not be computed."
EMPTY = "Nothing to measure yet."
NOT_HELD_ALL = "not held all period"

_WORDS = {
    ReturnReason.PERIOD_BEFORE_START: "the period starts before the first shares",
    ReturnReason.LEDGER_INCOMPLETE: "a row that may change shares was not applied",
    ReturnReason.INCOME_NOT_HELD: (
        "a dividend or fee was paid while nothing was held, for shares held before "
        "the period"
    ),
    ReturnReason.SPLITS_PENDING: "no up-to-date split list",
    ReturnReason.PRICE_MISSING: "no price",
    ReturnReason.FX_RATE_MISSING: "no rate",
    ReturnReason.NO_SOLUTION: "no single money-weighted rate",
    ReturnReason.NO_PORTFOLIO_VALUE: "nothing was held in the period",
    ReturnReason.NO_BENCHMARK: "no benchmark is set",
    ReturnReason.BENCHMARK_HISTORY: "not enough benchmark history",
}


def basis_lines(base: str) -> tuple[str, str]:
    """What the figures are (REQ-016)."""
    return (
        "Securities only, cash excluded. Dividends net of withheld tax and trade fees "
        "included.",
        f"In {base}, so currency moves count. Benchmarks are price returns, without "
        "dividends.",
    )


def flagged_line(status: ReturnsStatus) -> str | None:
    if not status.flagged:
        return None
    return f"The reconciliation flags {fmt.plural(status.flagged, 'holding')}."


def names_of(status: ReturnsStatus) -> dict[Identity, str]:
    """The name of each instrument shown, else its ISIN, with the exchange when two
    listings would read the same."""
    shown: set[Identity] = set()
    for block in status.blocks:
        for each in (block.portfolio, *block.holdings):
            if each.instrument is not None:
                shown.add(each.instrument)
            for figure in (each.twr, each.xirr):
                if isinstance(figure, Gap) and figure.instrument is not None:
                    shown.add(figure.instrument)
    # A name is from a broker file: control characters never reach the terminal
    names = {each: fmt.text(status.names.get(each) or each.isin) for each in shown}
    counts = Counter(names.values())
    return {
        each: f"{name} ({each.mic or each.currency})" if counts[name] > 1 else name
        for each, name in names.items()
    }


def reason_words(
    gap: Gap, names: dict[Identity, str], line: Identity | None = None
) -> str:
    """Why a figure is not there, naming the holding (on a line that is not its own),
    the currency pair and the date."""
    words = _WORDS[gap.reason]
    if gap.reason is ReturnReason.FX_RATE_MISSING and gap.pair:
        words = f"no {gap.pair} rate"
    if gap.instrument is not None and gap.instrument != line:
        words += f" for {names.get(gap.instrument, gap.instrument.isin)}"
    if gap.on is not None:
        words += f" on {gap.on.isoformat()}"
    return words


def percent(value: Decimal) -> str:
    return f"{round_return(value):f}%"


def points(value: Decimal) -> str:
    return f"{round_return(value):+f}"


def xirr_words(found: Xirr) -> str:
    return (
        f"{percent(found.value)} {'per year' if found.per_year else 'for the period'}"
    )


def benchmark_words(found: BenchmarkReturn, *, named: bool) -> tuple[str, str]:
    """The benchmark's return, or why there is none, and the difference in points."""
    which = f"{found.exchange} " if named and found.exchange else ""
    if isinstance(found.value, Gap):
        return f"{which}benchmark unavailable: {_WORDS[found.value.reason]}", ""
    difference = "" if found.difference is None else points(found.difference)
    return f"{which}benchmark {percent(found.value)}", difference


def marks_of(each: PeriodReturn, block: PeriodBlock) -> list[str]:
    """What must be known of a holding's own figure."""
    found = []
    if each.partial:
        found.append(NOT_HELD_ALL)
    if (
        block.period == SINCE_START
        and each.start != block.start
        and not isinstance(each.twr, Gap)
    ):
        found.append(f"from {each.start.isoformat()}")
    return found


def _versus(found: BenchmarkReturn, *, named: bool) -> str:
    words, difference = benchmark_words(found, named=named)
    return f"vs {words}" + (f" ({difference} points)" if difference else "")


def _block_lines(block: PeriodBlock, names: dict[Identity, str]) -> list[str]:
    lines = [f"  {block.period}  {block.start.isoformat()} to {block.end.isoformat()}"]
    labels = [names[h.instrument] for h in block.holdings if h.instrument]
    width = max(len(label) for label in (PORTFOLIO, *labels))

    total = block.portfolio
    head = f"    {PORTFOLIO.ljust(width)}     "
    if isinstance(total.twr, Gap):
        lines.append(f"{head}unavailable: {reason_words(total.twr, names)}")
    else:
        money = ""
        if isinstance(total.xirr, Xirr):
            money = f"   XIRR {xirr_words(total.xirr)}"
        elif total.xirr is not None:
            money = f"   XIRR unavailable: {reason_words(total.xirr, names)}"
        lines.append(f"{head}TWR {percent(total.twr)}{money}")
        lines += [f"      {_versus(each, named=True)}" for each in total.benchmarks]

    for label, holding in zip(labels, block.holdings, strict=True):
        head = f"    {label.ljust(width)}     "
        if isinstance(holding.twr, Gap):
            why = reason_words(holding.twr, names, holding.instrument)
            lines.append(f"{head}unavailable: {why}")
            continue
        parts = [f"TWR {percent(holding.twr)}"]
        parts += [_versus(each, named=False) for each in holding.benchmarks]
        marks = "".join(f"  ({mark})" for mark in marks_of(holding, block))
        lines.append(f"{head}{'   '.join(parts)}{marks}")
    return lines


def returns_lines(status: ReturnsStatus) -> list[str]:
    lines = ["Returns"]
    if status.failed:
        return [*lines, f"  {FAILED}"]
    if status.empty:
        return [*lines, f"  {EMPTY}"]
    lines += [f"  {line}" for line in basis_lines(status.base)]
    flagged = flagged_line(status)
    if flagged is not None:
        lines.append(f"  {flagged}")
    names = names_of(status)
    for block in status.blocks:
        lines += _block_lines(block, names)
    return lines


def print_returns(status: ReturnsStatus) -> None:
    for line in returns_lines(status):
        say(line)
