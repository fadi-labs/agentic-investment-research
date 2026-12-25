"""The `Risk` section of `status` (spec 035, contracts/status.md).

The lines are printed as they are; the report builds its tables from the same words, so
that both say the same. It names instruments: for the user's screen and report only.
"""

import textwrap
from collections import Counter
from collections.abc import Sequence

from agentic_investment_research.application.performance.risk import RiskStatus
from agentic_investment_research.domain.performance.returns import round_return
from agentic_investment_research.domain.performance.risk import (
    Figure,
    HoldingRisk,
    PortfolioRisk,
    RiskGap,
    RiskResult,
    Window,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import EXACT
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say

PORTFOLIO = "Portfolio"  # not a setting: how the whole portfolio is labelled
FAILED = "Risk could not be worked out."
EMPTY = "Nothing to measure."
HOLDING_HEADERS = (
    "Holding",
    "Volatility",
    "Max drawdown",
    "Beta",
    "To rest",
    "Returns",
)
MATRIX_HEADER = "Correlations"
NO_FIGURE = "-"  # a matrix cell without a figure
_GAP = "   "
_WRAP = 100  # not a setting: where a long line of pairs wraps in the terminal


def basis_lines(base: str) -> tuple[str, str, str]:
    """What the figures are (REQ-014)."""
    return (
        f"Basis: today's holdings at today's weights, securities only, in {base} so "
        "currency moves",
        "count; price returns without dividends. Markets close at different times, "
        "which lowers",
        "correlations between them.",
    )


def names_of(status: RiskStatus, result: RiskResult) -> dict[Identity, str]:
    """The name of each listing shown, else its ISIN, with the exchange when two
    listings would read the same."""
    shown = set(result.matrix.instruments)
    shown.update(each.instrument for each in result.portfolio.left_out)
    # A name is from a broker file: control characters never reach the terminal
    names = {each: fmt.text(status.names.get(each) or each.isin) for each in shown}
    counts = Counter(names.values())
    return {
        each: f"{name} ({each.mic or each.currency})" if counts[name] > 1 else name
        for each, name in names.items()
    }


def number(figure: Figure) -> str:
    """A ratio with two decimals, or the reason there is none."""
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return f"{round_return(figure):f}"


def percent(figure: Figure) -> str:
    if isinstance(figure, RiskGap):
        return figure.reason.value
    return f"{number(figure)}%"


def beta_words(portfolio: PortfolioRisk) -> list[str]:
    """One entry per benchmark of an exchange the portfolio holds."""
    return [
        f"beta {f'{each.exchange} ' if each.exchange else ''}{number(each.beta)}"
        for each in portfolio.betas
    ]


def _differs(window: Window | None, shown: Window | None) -> bool:
    """Whether a figure's own window is not the one already shown beside it."""
    return window is not None and (
        shown is None
        or (window.returns_used, window.first, window.last)
        != (shown.returns_used, shown.first, shown.last)
    )


def beta_window_lines(
    portfolio: PortfolioRisk, names: dict[Identity, str]
) -> list[str]:
    return [
        f"beta {each.exchange}: {window_words(each.window, names)}"
        for each in portfolio.betas
        if each.window is not None and _differs(each.window, portfolio.window)
    ]


def _ranges(positions: Sequence[int]) -> str:
    """`[2] to [8], [10]`: runs of neighbouring numbers written as one."""
    runs: list[list[int]] = []
    for each in positions:
        if runs and each == runs[-1][-1] + 1:
            runs[-1].append(each)
        else:
            runs.append([each])
    return ", ".join(
        f"[{run[0]}]" if len(run) == 1 else f"[{run[0]}] to [{run[-1]}]" for run in runs
    )


def pair_lines(result: RiskResult, names: dict[Identity, str]) -> list[str]:
    """What the grid does not say: the listings without a series of their own, in one
    line, then the other pairs that have no figure or whose returns are not the
    portfolio's, one line for all that read the same."""
    matrix = result.matrix
    shown = result.portfolio.window
    unusable = [
        position
        for position, each in enumerate(matrix.instruments, start=1)
        if isinstance(matrix.cells[(each, each)].figure, RiskGap)
    ]
    groups: dict[str, list[str]] = {}
    for position, first in enumerate(matrix.instruments, start=1):
        rest = enumerate(matrix.instruments[position:], start=position + 1)
        for other, second in rest:
            if position in unusable or other in unusable:
                continue
            cell = matrix.cells[(first, second)]
            if isinstance(cell.figure, RiskGap):
                words = f"unavailable ({cell.figure.reason.value})"
            else:
                window = Window(
                    cell.returns_used,
                    matrix.window_asked,
                    cell.first,
                    cell.last,
                    cell.limited_by,
                )
                if not _differs(window, shown):
                    continue
                words = window_words(window, names)
            groups.setdefault(words, []).append(f"[{position}]-[{other}]")
    found = []
    if unusable:
        reasons = "reason" if len(unusable) == 1 else "reasons"
        found.append(f"{_ranges(unusable)}: no correlations, see the {reasons} above")
    found += [f"{', '.join(pairs)}: {words}" for words, pairs in groups.items()]
    return found


def window_words(window: Window, names: dict[Identity, str]) -> str:
    words = f"{window.returns_used} of {window.window_asked} returns"
    if window.first is not None and window.last is not None:
        words += f", {window.first.isoformat()} to {window.last.isoformat()}"
    if window.limited_by is not None:
        words += f", limited by {names[window.limited_by]}"
    return words


def portfolio_marks(portfolio: PortfolioRisk) -> list[str]:
    found = []
    if portfolio.stale:
        found.append("stale")
    if portfolio.incomplete:
        found.append(f"incomplete ({portfolio.omitted_count} left out)")
    return found


def left_out_words(portfolio: PortfolioRisk, names: dict[Identity, str]) -> str | None:
    if not portfolio.left_out:
        return None
    share = EXACT.scaleb(portfolio.weight_left_out, 2)
    which = ", ".join(
        f"{names[each.instrument]} ({each.reason.value})" for each in portfolio.left_out
    )
    return f"left out {percent(share)}: {which}"


def holding_cells(holding: HoldingRisk) -> list[str] | str:
    """The figures of one holding, or why it has none at all."""
    figures = (
        holding.volatility,
        holding.max_drawdown,
        holding.beta.beta,
        holding.to_rest,
    )
    reasons = {each.reason for each in figures if isinstance(each, RiskGap)}
    if len(reasons) == 1 and all(isinstance(each, RiskGap) for each in figures):
        return f"unavailable ({reasons.pop().value})"
    return [
        percent(holding.volatility),
        percent(holding.max_drawdown),
        number(holding.beta.beta),
        number(holding.to_rest),
        "" if holding.window is None else str(holding.window.returns_used),
    ]


def holding_marks(
    holding: HoldingRisk, portfolio: PortfolioRisk, names: dict[Identity, str]
) -> list[str]:
    """What must be known of a holding's figures: its dates when they are not the
    portfolio's, and the windows of its beta and correlation when they are not its
    own."""
    found = []
    window = holding.window
    shown = portfolio.window
    if (
        window is not None
        and window.first is not None
        and window.last is not None
        and (shown is None or (window.first, window.last) != (shown.first, shown.last))
    ):
        found.append(f"{window.first.isoformat()} to {window.last.isoformat()}")
    beta = holding.beta.window
    if beta is not None and _differs(beta, window):
        found.append(f"beta {window_words(beta, names)}")
    rest = holding.to_rest_window
    if rest is not None and _differs(rest, window):
        found.append(f"to rest {window_words(rest, names)}")
    if holding.stale:
        found.append("stale")
    return found


def matrix_rows(result: RiskResult) -> list[list[str]]:
    """The correlation matrix, the listings numbered in the order of the holdings."""
    matrix = result.matrix
    rows = []
    for position, first in enumerate(matrix.instruments, start=1):
        cells = [matrix.cells[(first, other)].figure for other in matrix.instruments]
        rows.append(
            [f"[{position}]"]
            + [NO_FIGURE if isinstance(c, RiskGap) else number(c) for c in cells]
        )
    return rows


def _aligned(rows: Sequence[Sequence[str]], *, right: bool) -> list[str]:
    widths = [max(len(row[at]) for row in rows) for at in range(len(rows[0]))]
    lines = []
    for row in rows:
        cells = [row[0].ljust(widths[0])]
        cells += [
            cell.rjust(width) if right else cell.ljust(width)
            for cell, width in zip(row[1:], widths[1:], strict=True)
        ]
        lines.append(_GAP.join(cells).rstrip())
    return lines


def _holding_lines(result: RiskResult, names: dict[Identity, str]) -> list[str]:
    labels = [
        f"[{position}] {names[each.instrument]}"
        for position, each in enumerate(result.holdings, start=1)
    ]
    cells = [holding_cells(each) for each in result.holdings]
    head = list(HOLDING_HEADERS)
    table = [head] + [
        [label, *each] if isinstance(each, list) else [label] + [""] * (len(head) - 1)
        for label, each in zip(labels, cells, strict=True)
    ]
    aligned = _aligned(table, right=False)
    width = max(len(row[0]) for row in table)
    lines = [aligned[0]]
    for line, label, each, holding in zip(
        aligned[1:], labels, cells, result.holdings, strict=True
    ):
        if isinstance(each, str):
            line = f"{label.ljust(width)}{_GAP}{each}"
        marks = holding_marks(holding, result.portfolio, names)
        lines.append(line + "".join(f"  ({mark})" for mark in marks))
    return lines


def _portfolio_lines(portfolio: PortfolioRisk, names: dict[Identity, str]) -> list[str]:
    parts = [
        f"volatility {percent(portfolio.volatility)}",
        f"max drawdown {percent(portfolio.max_drawdown)}",
        *beta_words(portfolio),
    ]
    marks = "".join(f"  ({mark})" for mark in portfolio_marks(portfolio))
    lines = [f"{PORTFOLIO}{_GAP}{_GAP.join(parts)}{marks}"]
    indent = " " * (len(PORTFOLIO) + len(_GAP))
    if portfolio.window is not None:
        lines.append(f"{indent}{window_words(portfolio.window, names)}")
    lines += [f"{indent}{each}" for each in beta_window_lines(portfolio, names)]
    left = left_out_words(portfolio, names)
    if left is not None:
        lines.append(f"{indent}{left}")
    return lines


def risk_lines(status: RiskStatus) -> list[str]:
    lines = ["Risk"]
    if status.failed:
        return [*lines, f"  {FAILED}"]
    result = status.result
    if status.empty or result is None:
        return [*lines, f"  {EMPTY}"]
    names = names_of(status, result)
    body = [*basis_lines(status.base), ""]
    body += _portfolio_lines(result.portfolio, names)
    body += ["", *_holding_lines(result, names), ""]
    head = [MATRIX_HEADER] + [
        f"[{position}]" for position in range(1, len(result.matrix.instruments) + 1)
    ]
    body += _aligned([head, *matrix_rows(result)], right=True)
    for line in pair_lines(result, names):
        body += textwrap.wrap(
            line,
            width=_WRAP,
            subsequent_indent="  ",
            break_long_words=False,
            break_on_hyphens=False,
        )
    return [*lines, *(f"  {line}" if line else "" for line in body)]


def print_risk(status: RiskStatus) -> None:
    for line in risk_lines(status):
        say(line)
