"""`status --report`: the status as a Markdown document.

What needs action comes first, then the valuation. The figures read as in the terminal,
through `formatting`. Everything that comes from a broker or a provider is escaped, so
that it cannot break a table or add a link, an image or HTML. The instruments section
and the `To fix` lists are the terminal's own text in code blocks, so that the entries
to copy stay exactly as `status` prints them.
"""

import re
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceStatus,
)
from agentic_investment_research.application.market.market_status import (
    MarketDataStatus,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStatus,
)
from agentic_investment_research.application.market.structure import StructureStatus
from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.application.performance.risk import RiskStatus
from agentic_investment_research.application.performance.valuation import (
    PolicyStatus as PolicyStatusReport,
)
from agentic_investment_research.application.performance.valuation import (
    ValuationStatus,
)
from agentic_investment_research.application.portfolio.positions import (
    NOT_TAX,
    AccountReconciliation,
    ReconciliationStatus,
)
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.domain.market.market_data import Freshness, Group
from agentic_investment_research.domain.market.structure import PriceZone
from agentic_investment_research.domain.market.technicals import HistoryState
from agentic_investment_research.domain.performance.figures import Missing
from agentic_investment_research.domain.performance.income import IncomeLine
from agentic_investment_research.domain.performance.returns import Gap, Xirr
from agentic_investment_research.domain.performance.valuation import (
    Valuation,
    display_weights,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    NotAppliedReason,
    identity_key,
)
from agentic_investment_research.domain.portfolio.reconciliation import (
    ReconcileFeeBasis,
    ReconcileFlag,
    Reconciliation,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.policy_tables import policy_tables
from agentic_investment_research.interfaces.cli.render import (
    evidence_status as evidence_text,
)
from agentic_investment_research.interfaces.cli.render import returns as returns_text
from agentic_investment_research.interfaces.cli.render import risk as risk_text

# `_` inside a word, as in `holdings_export`, is not emphasis and stays as it is
_SPECIAL = re.compile(r"[\\`*\[\]<>|~&]|(?<![^\W_])_|_(?![^\W_])")
_ENTITIES = {"<": "&lt;", ">": "&gt;", "&": "&amp;"}

# Characters per line of an instrument's name in a table with many wide columns
_NARROW_NAME = 20

# What a row that was not fully applied does to the figures, per reason
_EFFECTS = {
    NotAppliedReason.CORPORATE_ACTION: (
        "The cash counts. Shares and cost are not changed."
    ),
    NotAppliedReason.UNCLASSIFIED: (
        "The broker type is not mapped. The cash counts; shares and cost are not "
        "changed."
    ),
    NotAppliedReason.INSTRUMENT_UNRESOLVED: (
        "The instrument is not known. The cash counts; the shares do not."
    ),
    NotAppliedReason.UNPAIRED_REVERSAL: (
        "A cancellation whose original row was not found. The cash counts; no shares, "
        "cost or realised result change."
    ),
    NotAppliedReason.UNPAIRED_CANCELLATION: (
        "A cancelled row whose cancellation was not found. The cash counts; no shares, "
        "cost or realised result change."
    ),
    NotAppliedReason.ALLOCATION_MISSING: (
        "The shares count, but their cost is unavailable until a cost allocation is "
        "entered."
    ),
    NotAppliedReason.ALLOCATION_INCOMPLETE: (
        "The cost allocation fractions do not add up, so the cost is unavailable."
    ),
    NotAppliedReason.COST_UNKNOWN: (
        "Shares moved in without a cost. They count, but their cost is unavailable."
    ),
    NotAppliedReason.TRANSFERRED_OUT: (
        "The shares and their cost leave, with no realised result."
    ),
    NotAppliedReason.HISTORY_INCOMPLETE: (
        "Earlier rows are missing, so shares, cost or the realised result may be "
        "wrong or unavailable."
    ),
    NotAppliedReason.FX_RATE_MISSING: (
        "The row has no usable exchange rate. Its cost or proceeds in the "
        "instrument's currency are unavailable; the amount paid or received counts."
    ),
    NotAppliedReason.CURRENCY_CHANGED: (
        "The new line has another currency, so its cost in that currency is "
        "unavailable."
    ),
    NotAppliedReason.MIXED_CURRENCY: (
        "Bought in more than one settlement currency, so the total cost is unavailable."
    ),
    NotAppliedReason.QUANTITY_MISSING: (
        "The row has no quantity. The cash counts; the shares do not."
    ),
}


@dataclass(frozen=True)
class TerminalText:
    """Sections as the terminal prints them, without their headings; empty when there
    is nothing to show."""

    instruments: str = ""
    reconciliation_fixes: str = ""
    valuation_fixes: str = ""


def escaped(value: str) -> str:
    """A text as Markdown shows it literally, on one line."""
    text = _SPECIAL.sub(lambda m: _ENTITIES.get(m[0], "\\" + m[0]), fmt.shown(value))
    # Without these a web address would become a link by itself
    return text.replace("://", "&#58;//").replace("www.", "www&#46;")


def _table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    right: Sequence[str] = (),
    stacked: Sequence[str] = (),
) -> list[str]:
    """A table. The headers in `right` name the columns of numbers, those in `stacked`
    the columns whose cells hold a line per value."""
    rules = ["---:" if header in right else "---" for header in headers]
    cells = [
        [
            "<br>".join(escaped(line) for line in cell.split("\n"))
            if header in stacked
            else escaped(cell)
            for header, cell in zip(headers, row, strict=True)
        ]
        for row in rows
    ]
    lines = [headers, rules, *cells]
    return [*(f"| {' | '.join(line)} |" for line in lines), ""]


def _block(text: str) -> list[str]:
    return ["```text", text.rstrip("\n"), "```", ""]


def _name(name: str | None, isin: str) -> str:
    return name or isin


def _narrow_name(name: str | None, isin: str) -> str:
    """The name over several short lines, for a `stacked` column. Words stay whole."""
    return "\n".join(
        textwrap.wrap(
            _name(name, isin),
            _NARROW_NAME,
            break_long_words=False,
            break_on_hyphens=False,
        )
    )


def _holding(holding: Identity, status: ValuationStatus) -> str:
    return _name(status.names.get(holding), holding.isin)


def _benchmarks_missing(market: MarketDataStatus) -> str:
    """The attention item, with each market's instruments below it. A market with no
    instruments is left out; empty when that leaves none."""
    lines = []
    for chosen in market.benchmarks_not_chosen:
        names = [_name(r.name, r.isin) for r in market.prices if r.market == chosen]
        if names:
            lines.append(f"  - {escaped(chosen)}: {escaped(', '.join(names))}")
    if not lines:
        return ""
    head = (
        "Benchmarks not chosen: no relative strength for these instruments until "
        "`markets.benchmark_per_market` is set (Market data)"
    )
    return "\n".join([head, *lines])


def _attention(report: StatusReport) -> list[str]:
    """One line per thing to act on, with the section that says more."""
    items: list[str] = []
    for account in report.accounts:
        for kind in account.kinds:
            if kind.failed_since:
                items.append(
                    f"{escaped(account.label)}: {fmt.plural(kind.failed_since, 'file')} "
                    f"of {kind.kind} failed to import (Imports)"
                )
    if report.unknown_failed:
        files = fmt.plural(report.unknown_failed, "file")
        items.append(f"{files} failed before the broker was known (Imports)")

    instruments = report.instruments
    if instruments is not None:
        counts = (
            (len(instruments.unresolved), "unresolved row group"),
            (len(instruments.conflicting_overrides), "conflicting override"),
            (len(instruments.unused_overrides), "unused override"),
            (len(instruments.no_sleeve), "instrument without a sleeve"),
        )
        items += [
            f"{fmt.plural(count, word)} (Instruments)"
            for count, word in counts
            if count
        ]

    market = report.market_data
    if market is not None:
        for freshness in (Freshness.MISSING, Freshness.STALE):
            for count, word in (
                (sum(r.freshness is freshness for r in market.prices), "price"),
                (sum(r.freshness is freshness for r in market.fx), "FX rate"),
            ):
                if count:
                    verb = "is" if count == 1 else "are"
                    items.append(
                        f"{fmt.plural(count, word)} {verb} {freshness.value} "
                        "(Market data)"
                    )
        items += [
            f"Set {key.variable} in .env (Market data)" for key in market.missing_keys
        ]
        if market.currencies_without_rate:
            items.append("Currencies without a configured rate (Market data)")
        if missing := _benchmarks_missing(market):
            items.append(missing)

    history = report.price_history
    if history is not None:
        failed = sum(row.state is HistoryState.FAILED for row in history.rows)
        if failed:
            word = "price history" if failed == 1 else "price histories"
            items.append(f"{failed} {word} failed (Price history and indicators)")

    reconciliation = report.reconciliation
    if reconciliation is not None:
        if reconciliation.failed:
            items.append("Reconciliation could not be computed")
        fixes = sum(len(rebuilt.to_fix) for rebuilt in reconciliation.accounts)
        fixes += len(reconciliation.unused_allocations)
        if fixes:
            items.append(f"{fmt.plural(fixes, 'item')} to fix (Reconciliation)")
        for rebuilt in reconciliation.accounts:
            found = rebuilt.reconciliation
            if not isinstance(found, Reconciliation):
                continue
            differ = sum(line.flag is not ReconcileFlag.MATCH for line in found.lines)
            if differ:
                verb = "does" if differ == 1 else "do"
                items.append(
                    f"{escaped(rebuilt.label)}: {fmt.plural(differ, 'line')} {verb} "
                    "not match the holdings (Reconciliation)"
                )

    valuation = report.valuation
    if valuation is not None:
        if valuation.failed:
            items.append("Valuation could not be computed")
        if valuation.to_fix:
            fixes_text = fmt.plural(len(valuation.to_fix), "item")
            items.append(f"{fixes_text} to fix (Valuation)")

    if report.returns is not None and report.returns.failed:
        items.append("Returns could not be computed")
    if report.risk is not None and report.risk.failed:
        items.append("Risk could not be worked out")

    lines = ["## Needs attention", ""]
    lines += [f"- [ ] {item}" for item in items] or ["Nothing needs attention."]
    return [*lines, ""]


def _holdings(found: Valuation, status: ValuationStatus) -> list[str]:
    if not found.holdings:
        return []
    shown = display_weights(
        [
            (h.instrument, h.weight)
            for h in found.holdings
            if not isinstance(h.weight, Missing)
        ],
        key=identity_key,
    )
    values, costs, accounts = [], [], []
    for holding in sorted(
        found.holdings,
        key=lambda h: (
            status.names.get(h.instrument, "").casefold(),
            identity_key(h.instrument),
        ),
    ):
        name = _holding(holding.instrument, status)
        price = holding.price
        rate = holding.rate
        weight = shown.get(holding.instrument)
        values.append(
            [
                name,
                fmt.figure(holding.quantity),
                fmt.gone(price)
                if isinstance(price, Missing)
                else f"{fmt.n(price.close)} {price.currency}",
                ""
                if isinstance(price, Missing)
                else f"{price.source}, {price.as_of.isoformat()}, "
                f"{price.freshness.value}",
                ""
                if rate is None
                else fmt.gone(rate)
                if isinstance(rate, Missing)
                else f"{rate.stored:f} ({rate.as_of.isoformat()})",
                fmt.shown_money(holding.value_trading),
                fmt.shown_money(holding.value_base),
                fmt.shown_number(holding.weight) if weight is None else f"{weight:f}%",
                "stale" if holding.stale else "",
            ]
        )
        pct = holding.unrealised_pct
        costs.append(
            [
                name,
                fmt.shown_money(holding.cost_trading),
                fmt.shown_money(holding.cost_base),
                fmt.shown_money(holding.unrealised),
                fmt.gone(pct) if isinstance(pct, Missing) else f"{fmt.pct(pct)}%",
                fmt.shown_money(holding.price_effect, code=False),
                fmt.shown_money(holding.currency_effect, code=False),
            ]
        )
        for share in holding.accounts if len(holding.accounts) > 1 else ():
            accounts.append(
                [
                    name,
                    status.labels.get(share.account_id, share.account_id),
                    fmt.figure(share.quantity),
                    fmt.shown_money(share.value_base),
                ]
            )

    headers: tuple[str, ...] = (
        "Holding",
        "Quantity",
        "Price",
        "Price from",
        "Rate",
        "Value",
        f"Value {found.base}",
        "Weight",
        "Mark",
    )
    lines = ["### Holdings", ""]
    lines += _table(headers, values, right=(*headers[1:3], *headers[4:8]))
    headers = (
        "Holding",
        "Cost",
        f"Cost {found.base}",
        "Unrealised",
        "Unrealised %",
        "Price effect",
        "Currency effect",
    )
    lines += ["### Cost and unrealised result", ""]
    lines += _table(headers, costs, right=headers[1:])
    if accounts:
        headers = ("Holding", "Account", "Quantity", f"Value {found.base}")
        lines += ["### Holdings in more than one account", ""]
        lines += _table(headers, accounts, right=headers[2:])
    return lines


def _exposure(found: Valuation, status: ValuationStatus) -> list[str]:
    lines = ["### Exposure", ""]
    if isinstance(found.exposure, Missing):
        return [*lines, fmt.gone(found.exposure), ""]
    rows, notes = [], []
    for dimension in ("currency", "sector", "geography", "instrument"):
        (each,) = [e for e in found.exposure if e.dimension == dimension]
        shown = display_weights(
            [((g.key, g.instrument), g.weight) for g in each.groups],
            key=lambda pair: (pair[0], identity_key(pair[1]) if pair[1] else ()),
        )
        for group in each.groups:
            name = (
                _holding(group.instrument, status)
                if group.instrument is not None
                else group.key
            )
            rows.append(
                [
                    dimension,
                    name,
                    f"{fmt.shown_money(group.value_base)}; "
                    f"{shown[(group.key, group.instrument)]:f}%",
                ]
            )
            if dimension == "instrument" and group.coverage.incomplete:
                notes.append(
                    f"Instrument group {name} is incomplete: "
                    f"{group.coverage.left_out} listing(s) unavailable."
                )
        if each.coverage.left_out:
            notes.append(
                f"Exposure by {dimension} is incomplete: "
                f"{each.coverage.left_out} left out."
            )
    lines += _table(
        ("Dimension", "Group", "Base value; weight"),
        rows,
        right=("Base value; weight",),
    )
    return lines + [line for note in notes for line in (note, "")]


def _income(found: Valuation, status: ValuationStatus) -> list[str]:
    income = found.income
    fees = income.fee_rows
    has_fees = isinstance(fees.amount, Missing) or fees.amount.value != 0
    if not income.lines and not has_fees:
        return []

    def row(name: str, line: IncomeLine) -> list[str]:
        stale = ", ".join(
            f"{rate.currency} {rate.as_of.isoformat()}" for rate in line.stale_rates
        )
        return [
            name,
            fmt.income_figure(line.realised),
            fmt.income_figure(line.dividends),
            fmt.income_figure(line.tax_withheld),
            fmt.shown_money(line.net_dividends, code=False),
            fmt.income_figure(line.trading_fees),
            stale,
        ]

    rows = [
        row(
            "not linked to an instrument"
            if line.instrument is None
            else _holding(line.instrument, status),
            line,
        )
        for line in income.lines
    ]
    rows.append(row("Total", income.totals))
    headers = (
        "Instrument",
        "Realised",
        "Dividends",
        "Tax withheld",
        "Net dividends",
        "Trading fees",
        "Stale rates",
    )
    lines = ["### Income since the first transaction", ""]
    lines += _table(headers, rows, right=headers[1:6])
    return [*lines, f"Fee rows: {escaped(fmt.income_figure(fees))}", ""]


def _summary(found: Valuation, status: ValuationStatus) -> list[str]:
    coverage = found.portfolio.coverage
    value = fmt.shown_money(found.portfolio.value)
    if coverage.left_out:
        value += f", incomplete: {fmt.plural(coverage.left_out, 'holding')} left out"
    if coverage.stale:
        value += ", stale"
    rows = [
        ["Portfolio value", value],
        ["Holdings valued", str(len(found.holdings) - coverage.left_out)],
    ]
    if found.holdings:
        totals = found.returns
        if isinstance(totals.unrealised, Missing):
            rows.append(["Unrealised", fmt.gone(totals.unrealised)])
        else:
            pct = totals.unrealised_pct
            shown = fmt.gone(pct) if isinstance(pct, Missing) else f"{fmt.pct(pct)}%"
            rows += [
                [
                    "Unrealised",
                    f"{fmt.shown_money(totals.unrealised)} on cost "
                    f"{fmt.shown_money(totals.cost_base)} ({shown})"
                    f"{fmt.left_out(totals.unrealised_coverage)}",
                ],
                ["Price effect", fmt.shown_money(totals.price_effect)],
                [
                    "Currency effect",
                    fmt.shown_money(totals.currency_effect)
                    + fmt.left_out(totals.effects_coverage),
                ],
            ]
    top = found.concentration
    if isinstance(top, Missing):
        rows.append(["Concentration", fmt.gone(top)])
    else:
        weight = (
            fmt.gone(top.top_n_weight)
            if isinstance(top.top_n_weight, Missing)
            else f"{fmt.pct(top.top_n_weight * 100)}%"
        )
        if top.covered < top.n:
            weight += f" (covers {fmt.plural(top.covered, 'holding')})"
        effective = (
            fmt.gone(top.effective_holdings)
            if isinstance(top.effective_holdings, Missing)
            else fmt.pct(top.effective_holdings)
        )
        rows += [
            [f"Top {top.n} weight", weight + fmt.left_out(top.coverage)],
            ["Effective holdings", effective],
        ]
        if not isinstance(found.exposure, Missing):
            instrument = next(
                each for each in found.exposure if each.dimension == "instrument"
            )
            by_identity = {group.instrument: group for group in instrument.groups}
            selected = [
                by_identity[identity] for identity in top.top if identity in by_identity
            ]
            shown_top = display_weights(
                [((group.key, group.instrument), group.weight) for group in selected],
                key=lambda group_key: (
                    group_key[0],
                    identity_key(group_key[1]) if group_key[1] else (),
                ),
            )
            names = ", ".join(
                f"{_name(status.names.get(group.instrument), group.instrument.isin)} "
                f"{shown_top[(group.key, group.instrument)]:f}%"
                for group in selected
                if group.instrument is not None
            )
            rows.append(["Top holdings", names])
    if found.stale_values:
        rows.append(["Stale values", str(found.stale_values)])
    lines = _table(("Figure", "Value"), rows)
    if status.reconciliation_flagged is not None:
        flagged = fmt.plural(status.reconciliation_flagged, "holding")
        lines += [
            "Values rest on the rebuilt positions; the reconciliation flags "
            f"{flagged}.",
            "",
        ]
    return lines


def _valuation(status: ValuationStatus, fixes: str) -> list[str]:
    lines = ["## Valuation", ""]
    found = status.valuation
    if found is not None:
        lines += [f"Base {found.base}, valued {found.on.isoformat()}; {NOT_TAX}.", ""]
    if status.failed:
        return [*lines, "Valuation could not be computed.", ""]
    if found is None:
        return [*lines, "Nothing to value.", ""]
    if status.empty:
        lines += ["Nothing to value.", ""]
    else:
        lines += _summary(found, status)
        lines += _holdings(found, status)
        lines += _exposure(found, status)
    lines += _income(found, status)
    if fixes:
        lines += ["### To fix", "", *_block(fixes)]
    return lines


def _returns(status: ReturnsStatus) -> list[str]:
    """The returns as tables, in the words of the terminal (spec 034)."""
    lines = ["## Returns", ""]
    if status.failed:
        return [*lines, returns_text.FAILED, ""]
    if status.empty:
        return [*lines, returns_text.EMPTY, ""]
    lines += [" ".join(returns_text.basis_lines(status.base)), ""]
    flagged = returns_text.flagged_line(status)
    if flagged is not None:
        lines += [flagged, ""]
    names = returns_text.names_of(status)
    for block in status.blocks:
        rows = []
        for each in (block.portfolio, *block.holdings):
            name = (
                returns_text.PORTFOLIO
                if each.instrument is None
                else names[each.instrument]
            )
            money, against, difference, notes = "", "", "", []
            if isinstance(each.twr, Gap):
                why = returns_text.reason_words(each.twr, names, each.instrument)
                twr = f"unavailable: {why}"
            else:
                twr = returns_text.percent(each.twr)
                if isinstance(each.xirr, Xirr):
                    money = returns_text.xirr_words(each.xirr)
                elif each.xirr is not None:
                    why = returns_text.reason_words(each.xirr, names)
                    money = f"unavailable: {why}"
                pairs = [
                    returns_text.benchmark_words(found, named=True)
                    for found in each.benchmarks
                ]
                against = "\n".join(
                    words.replace("benchmark ", "") for words, _ in pairs
                )
                difference = "\n".join(points for _, points in pairs)
                if each.instrument is not None:
                    notes = returns_text.marks_of(each, block)
            rows.append([name, twr, money, against, difference, "; ".join(notes)])
        headers = ("Scope", "TWR", "XIRR", "Benchmark", "Difference, points", "Note")
        span = f"{block.start.isoformat()} to {block.end.isoformat()}"
        lines += [f"### {escaped(block.period)}: {span}", ""]
        lines += _table(
            headers,
            rows,
            right=("TWR", "Difference, points"),
            stacked=("Benchmark", "Difference, points"),
        )
    return lines


def _risk(status: RiskStatus) -> list[str]:
    """The risk as tables, in the words of the terminal (spec 035)."""
    lines = ["## Risk", ""]
    if status.failed:
        return [*lines, risk_text.FAILED, ""]
    result = status.result
    if status.empty or result is None:
        return [*lines, risk_text.EMPTY, ""]
    lines += [" ".join(risk_text.basis_lines(status.base)), ""]
    names = risk_text.names_of(status, result)
    portfolio = result.portfolio
    figures = [
        f"volatility {risk_text.percent(portfolio.volatility)}",
        f"max drawdown {risk_text.percent(portfolio.max_drawdown)}",
        *risk_text.beta_words(portfolio),
        *risk_text.portfolio_marks(portfolio),
    ]
    lines += [f"- {escaped(each)}" for each in figures]
    if portfolio.window is not None:
        lines.append(f"- {escaped(risk_text.window_words(portfolio.window, names))}")
    lines += [
        f"- {escaped(each)}" for each in risk_text.beta_window_lines(portfolio, names)
    ]
    left = risk_text.left_out_words(portfolio, names)
    if left is not None:
        lines.append(f"- {escaped(left)}")
    lines.append("")
    rows = []
    for position, holding in enumerate(result.holdings, start=1):
        cells = risk_text.holding_cells(holding)
        if isinstance(cells, str):
            cells = [cells, "", "", "", ""]
        marks = risk_text.holding_marks(holding, portfolio, names)
        label = f"[{position}] {names[holding.instrument]}"
        rows.append([label, *cells, "; ".join(marks)])
    lines += _table(
        (*risk_text.HOLDING_HEADERS, "Note"),
        rows,
        right=("Volatility", "Max drawdown", "Beta", "To rest", "Returns"),
    )
    numbers = tuple(f"[{n}]" for n in range(1, len(result.matrix.instruments) + 1))
    lines += _table(
        (risk_text.MATRIX_HEADER, *numbers),
        risk_text.matrix_rows(result),
        right=numbers,
    )
    pairs = risk_text.pair_lines(result, names)
    if pairs:
        lines += [*(f"- {escaped(each)}" for each in pairs), ""]
    return lines


def _policy(status: PolicyStatusReport) -> list[str]:
    evaluation = status.evaluation
    lines = ["## Current investment policy", ""]
    lines += [
        f"Valued {evaluation.on.isoformat()}; settings version "
        f"{evaluation.settings_version}; hash {evaluation.settings_hash}.",
        "",
    ]
    if status.empty or not evaluation.results:
        lines += ["Nothing to check.", ""]
        return lines

    for table in policy_tables(
        evaluation, lambda holding: _name(status.names.get(holding), holding.isin)
    ):
        lines += [f"### {table.title}", ""]
        lines += _table(
            table.headers, table.rows, right=("Weight", "Limit", "Drop", "Review at")
        )
        if table.note:
            lines += [escaped(table.note), ""]
    if evaluation.incomplete:
        lines += [
            f"Incomplete valuation: {evaluation.omitted_count} holding(s) left out.",
            "",
        ]
    if evaluation.to_fix:
        lines += ["### To fix", ""]
        lines += [f"- {escaped(item)}" for item in evaluation.to_fix]
        lines.append("")
    return lines


def _not_applied(account: AccountReconciliation) -> list[str]:
    """The rows behind the counts, then what each reason means for the figures."""
    if not account.not_applied:
        return []
    result = account.reconciliation
    flags = (
        {line.instrument: line.flag.value for line in result.lines}
        if isinstance(result, Reconciliation)
        else None
    )
    rows = []
    for row in account.not_applied:
        check = ""
        if flags is not None and row.instrument is not None:
            check = flags.get(row.instrument, "not in the check")
        rows.append(
            [
                row.trade_date.isoformat(),
                row.name or fmt.NO_DATE,
                f"{row.type.value} (cancellation)" if row.reversal else row.type.value,
                "" if row.quantity is None else fmt.figure(row.quantity),
                f"{fmt.n(row.amount.value)} {row.amount.currency}",
                row.reason.value,
                check,
            ]
        )
    headers = (
        "Date",
        "Instrument",
        "Type",
        "Quantity",
        "Amount",
        "Reason",
        "Holdings check",
    )
    lines = _table(headers, rows, right=headers[3:5])
    lines += [
        f"- {escaped(reason.value)}: {_EFFECTS[reason]}"
        for reason in account.not_applied_counts
    ]
    return [*lines, ""]


def _reconciliation(found: ReconciliationStatus, fixes: str) -> list[str]:
    lines = [
        "## Reconciliation",
        "",
        f"Cost basis: {found.method}; {NOT_TAX}.",
        "",
    ]
    if found.failed:
        return [*lines, "Reconciliation could not be computed.", ""]
    if found.empty:
        return [*lines, "Nothing to reconcile.", ""]
    for account in found.accounts:
        lines += [f"### {escaped(account.label)} ({escaped(account.broker)})", ""]
        result = account.reconciliation
        if not isinstance(result, Reconciliation):
            lines += ["No holdings snapshot: nothing to reconcile.", ""]
        else:
            compared = [
                line
                for line in result.lines
                if line.flag is not ReconcileFlag.INSTRUMENT_UNRESOLVED
            ]
            matched = sum(line.flag is ReconcileFlag.MATCH for line in compared)
            lines += [
                f"{matched} of {len(compared)} holdings match the holdings of "
                f"{result.as_of.isoformat()}.",
                "",
            ]
            fee_summary = fmt.reconcile_fee_summary(compared)
            if fee_summary is not None:
                lines += [f"{fee_summary}.", ""]
            rows = [
                [
                    fmt.line_name(line, found.names).strip('"'),
                    ""
                    if line.instrument is None
                    else line.instrument.mic or fmt.NO_DATE,
                    line.flag.value,
                    fmt.flag_figures(line),
                ]
                for line in result.lines
                if line.flag is not ReconcileFlag.MATCH
                or line.fee_basis is ReconcileFeeBasis.FEES_EXCLUDED
            ]
            if rows:
                lines += _table(("Instrument", "Market", "Flag", "Details"), rows)
        counts = ", ".join(
            f"{count} {reason.value}"
            for reason, count in account.not_applied_counts.items()
        )
        lines += [f"Not applied: {escaped(counts or '0')}", ""]
        lines += _not_applied(account)
    if fixes:
        lines += ["### To fix", "", *_block(fixes)]
    return lines


def _benchmarks(found: MarketDataStatus) -> list[str]:
    """Each market's benchmark and the instruments compared with it. A market with no
    instruments to compare is left out."""
    rows = []
    for market in sorted({r.market for r in found.prices}):
        chosen = [r for r in found.prices if market in r.benchmark_markets]
        compared = [
            _name(r.name, r.isin)
            for r in found.prices
            if r.market == market and r not in chosen
        ]
        if not compared:
            continue
        if chosen:
            benchmark = ", ".join(_name(r.name, r.isin) for r in chosen)
        elif market in found.benchmarks_not_chosen:
            benchmark = "not chosen"
        else:
            benchmark = "none"
        rows.append([market, benchmark, ", ".join(compared)])
    if not rows:
        return []
    headers = ("Market", "Benchmark", "Instruments")
    return ["### Benchmarks", "", *_table(headers, rows)]


def _market_data(found: MarketDataStatus, hints: str) -> list[str]:
    lines = ["## Market data", ""]
    if found.empty:
        return [*lines, "None yet.", ""]
    days = found.max_age_days
    lines += [f"Fresh means at most {days} trading day old.", ""]
    if found.prices:
        rows = [
            [
                _name(row.name, row.isin),
                row.market,
                fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
                fmt.source_text(row.source),
                row.freshness.value,
                fmt.price_note(row),
            ]
            for row in found.prices
        ]
        columns = ("Instrument", "Market", "As of", "Source", "Freshness", "Note")
        lines += [f"### Prices ({len(rows)})", "", *_table(columns, rows)]
    if hints:
        lines += ["### What to do about prices", "", *_block(hints)]
    lines += _benchmarks(found)
    if found.fx:
        rows = [
            [
                f"{row.base}→{row.quote}",
                fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
                fmt.source_text(row.source),
                row.freshness.value,
                fmt.attempt_text(row.attempt_state, row.attempt_reason, row.freshness),
            ]
            for row in found.fx
        ]
        headers = ("Pair", "As of", "Source", "Freshness", "Note")
        lines += [f"### FX rates ({len(rows)})", "", *_table(headers, rows)]
    if found.currencies_without_rate:
        shown = ", ".join(
            f"{currency} ({fmt.plural(count, 'instrument')})"
            for currency, count in found.currencies_without_rate
        )
        lines += [f"Currencies without a configured rate: {escaped(shown)}", ""]
    if found.missing_keys:
        shown = ", ".join(
            f"{key.variable} in .env ({fmt.plural(key.instruments, 'instrument')})"
            for key in found.missing_keys
        )
        lines += [f"Missing API keys: {escaped(shown)}", ""]
    return lines


def _price_history(found: PriceHistoryStatus) -> list[str]:
    lines = ["## Price history and indicators", ""]
    if found.empty:
        return [*lines, "None yet.", ""]
    lines += [f"Window = {found.history_days} sessions.", ""]
    rows = []
    for row in fmt.history_rows(found.rows):
        if row.state is HistoryState.FAILED:
            note = "last attempt failed"
            if row.reason is not None:
                note += f": {row.reason.value}"
            if row.retry_after is not None:
                note += (
                    "; run import --retry-failed to try again now (otherwise on "
                    f"{row.retry_after.isoformat()})"
                )
        else:
            note = fmt.history_hint(row) or ""
        rows.append(
            [
                _name(row.name, row.isin),
                row.market,
                fmt.history_state_text(row.state),
                f"{row.sessions}/{found.history_days}",
                fmt.NO_DATE
                if row.oldest is None or row.newest is None
                else f"{row.oldest.isoformat()} → {row.newest.isoformat()}",
                fmt.indicator_counts(row),
                note,
            ]
        )
    headers = (
        "Instrument",
        "Market",
        "State",
        "Sessions",
        "Dates",
        "Indicators",
        "Note",
    )
    return lines + _table(headers, rows, right=("Sessions",))


def _structure(found: StructureStatus) -> list[str]:
    lines = ["## Market structure", ""]
    if found.empty:
        return [*lines, "None yet.", ""]
    rows = []
    for row in fmt.structure_rows(found.rows):
        confirmed = fmt.structure_confirmed(row)
        notes = ["stale"] if row.stale else []
        if row.group is Group.BENCHMARK:
            notes.append(f"benchmark {', '.join(row.benchmark_markets)}")
        elif row.group is Group.WATCHLIST:
            notes.append("watchlist")
        missing = fmt.zones_missing(row)
        if missing is not None:
            notes.append(missing)
        zones = [
            "\n".join(_zone(z) for z in fmt.zones_of(row, r)) for r in fmt.ZONE_ROLES
        ]
        rows.append(
            [
                _narrow_name(row.name, row.isin),
                fmt.structure_state(row),
                *(cell or fmt.NO_DATE for cell in zones),
                fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
                "" if confirmed is None else confirmed.isoformat(),
                ", ".join(notes),
            ]
        )
    zone_headers = (
        "Support (below)",
        "At price",
        "Resistance (above)",
    )  # as ZONE_ROLES
    headers = (
        "Instrument",
        "State",
        *zone_headers,
        "As of",
        "Confirmed",
        "Note",
    )
    lines += _table(headers, rows, stacked=("Instrument", *zone_headers))
    return [*lines, escaped(fmt.ZONES_EXPLAINED), ""]


def _zone(zone: PriceZone) -> str:
    """`130.00 – 131.00 (3 touches, strong)`, or with the reasons and the last break
    (spec 032). The words are those of the terminal."""
    verdict = "".join(f", {part}" for part in fmt.zone_verdict(zone))
    return f"{fmt.zone_band(zone)} ({len(zone.touches)} touches{verdict})"


def _evidence(status: EvidenceStatus) -> list[str]:
    """The tables of the terminal, each under its own subheading (spec 038)."""
    lines = [f"## {evidence_text.HEADING}", ""]
    if status.failed:
        return [*lines, evidence_text.FAILED, ""]
    if not status.rows:
        return [*lines, evidence_text.EMPTY, ""]
    for title, rows in evidence_text.tables(status):
        lines += [f"### {title}", "", *_table(evidence_text.HEADERS, rows)]
    return lines


def _imports(report: StatusReport) -> list[str]:
    lines = ["## Imports", ""]
    if report.no_accounts:
        return [*lines, "No accounts in portfolio.accounts.", ""]
    rows = []
    for account in report.accounts:
        for kind in account.kinds:
            last, age, new, duplicate = "no imports yet", "", "", ""
            if kind.last is not None and kind.age_days is not None:
                last = f"{kind.last:%Y-%m-%d %H:%M}"
                age = fmt.age(kind.age_days)
                new, duplicate = str(kind.rows_new), str(kind.rows_duplicate)
            rows.append(
                [
                    account.label,
                    str(kind.kind),
                    last,
                    age,
                    new,
                    duplicate,
                    "" if kind.as_of is None else kind.as_of.isoformat(),
                    str(kind.failed_since),
                ]
            )
    headers = (
        "Account",
        "Kind",
        "Last import",
        "Age",
        "New",
        "Duplicate",
        "Snapshot as of",
        "Failed since",
    )
    lines += _table(headers, rows, right=("New", "Duplicate", "Failed since"))
    if report.unknown_failed:
        files = fmt.plural(report.unknown_failed, "file")
        lines += [f"{files} failed before the broker was known.", ""]
    return lines


def render(
    report: StatusReport,
    *,
    generated: datetime,
    disclaimer: str,
    terminal: TerminalText,
    price_hints: str = "",
) -> str:
    """The whole document. `generated` is in the markets' timezone."""
    lines = [
        "# Portfolio status",
        "",
        f"Generated {generated:%Y-%m-%d %H:%M %Z}. Holds real portfolio data: do not "
        "share or commit it.",
        "",
        f"> {escaped(disclaimer)}",
        "",
        *_attention(report),
    ]
    if report.valuation is not None:
        lines += _valuation(report.valuation, terminal.valuation_fixes)
        if report.policy is not None:
            lines += _policy(report.policy)
    if report.returns is not None:
        lines += _returns(report.returns)
    if report.risk is not None:
        lines += _risk(report.risk)
    if report.reconciliation is not None:
        lines += _reconciliation(report.reconciliation, terminal.reconciliation_fixes)
    if report.market_data is not None:
        lines += _market_data(report.market_data, price_hints)
    if report.price_history is not None:
        lines += _price_history(report.price_history)
    if report.structure is not None:
        lines += _structure(report.structure)
    if report.evidence is not None:
        lines += _evidence(report.evidence)
    if report.instruments is not None:
        lines += ["## Instruments", ""]
        if report.instruments.empty:
            lines += ["None yet.", ""]
        else:
            lines += _block(terminal.instruments)
    lines += _imports(report)
    return "\n".join(lines).rstrip("\n") + "\n"
