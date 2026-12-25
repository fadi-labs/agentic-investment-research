"""What `status` prints, section by section."""

import textwrap
from collections.abc import Sequence
from dataclasses import replace

from agentic_investment_research.application.status.status import (
    KindStatus,
    StatusReport,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.evidence_status import (
    print_evidence_status,
)
from agentic_investment_research.interfaces.cli.render.instruments import (
    instrument_lines,
    print_instruments,
)
from agentic_investment_research.interfaces.cli.render.market import (
    print_market_data,
    print_price_history,
    print_structure,
)
from agentic_investment_research.interfaces.cli.render.output import say
from agentic_investment_research.interfaces.cli.render.policy import print_policy
from agentic_investment_research.interfaces.cli.render.reconciliation import (
    print_reconciliation,
    reconciliation_fix_lines,
)
from agentic_investment_research.interfaces.cli.render.returns import print_returns
from agentic_investment_research.interfaces.cli.render.risk import print_risk
from agentic_investment_research.interfaces.cli.render.valuation import (
    print_valuation,
    valuation_fix_lines,
)
from agentic_investment_research.interfaces.cli.status_markdown import TerminalText


def _kind_line(status: KindStatus) -> str:
    if status.last is None:
        parts = ["no imports yet"]
    else:
        assert status.age_days is not None
        parts = [
            f"last {status.last:%Y-%m-%d %H:%M}",
            fmt.age(status.age_days),
            f"{status.rows_new} new",
            f"{status.rows_duplicate} duplicate",
        ]
        if status.as_of is not None:
            parts.append(f"snapshot as of {status.as_of.isoformat()}")
    if status.failed_since:
        since = " since" if status.last is not None else ""
        parts.append(f"{status.failed_since} failed{since}")
    return f"    {status.kind:<14}{', '.join(parts)}"


def _print_imports(report: StatusReport) -> None:
    say("Imports")
    if report.no_accounts:
        say("  No accounts in portfolio.accounts.")
        return
    for account in report.accounts:
        say(f"  {account.id} ({account.label}, {account.type})")
        for kind in account.kinds:
            say(_kind_line(kind))
    if report.unknown_failed:
        files = fmt.plural(report.unknown_failed, "file")
        its = "its" if report.unknown_failed == 1 else "their"
        say(f"  {files} failed before {its} broker was known since the last import.")


def print_status(report: StatusReport) -> None:
    _print_imports(report)
    if report.instruments is not None:
        print_instruments(report.instruments)
    if report.market_data is not None:
        files = None if report.instruments is None else report.instruments.files
        print_market_data(report.market_data, files)
    if report.price_history is not None:
        print_price_history(report.price_history)
    if report.structure is not None:
        print_structure(report.structure)
    if report.evidence is not None:
        print_evidence_status(report.evidence)
    if report.reconciliation is not None:
        print_reconciliation(report.reconciliation)
    if report.valuation is not None:
        print_valuation(report.valuation)
    if report.policy is not None:
        print_policy(report.policy)
    elif report.valuation is not None and report.valuation.policy_failed:
        say("Current investment policy")
        say("  Policy could not be checked.")
    if report.returns is not None:
        print_returns(report.returns)
    if report.risk is not None:
        print_risk(report.risk)


def _body(lines: Sequence[str]) -> str:
    """The lines of a section without its heading, as the report shows them."""
    # Surrogates cannot be written to the report either
    shown = "".join(f"{line}\n" for line in lines[1:])
    return textwrap.dedent(shown.encode("utf-8", "backslashreplace").decode("utf-8"))


def terminal_text(report: StatusReport) -> TerminalText:
    """The lines of `status` that the report shows as the terminal does."""
    instruments = report.instruments
    reconciliation = report.reconciliation
    valuation = report.valuation
    text = TerminalText()
    if instruments is not None and not instruments.empty:
        text = replace(text, instruments=_body(instrument_lines(instruments)))
    if reconciliation is not None and not (
        reconciliation.failed or reconciliation.empty
    ):
        # A heading line comes first when there is anything to fix
        text = replace(
            text,
            reconciliation_fixes=_body(reconciliation_fix_lines(reconciliation)),
        )
    if valuation is not None and valuation.valuation is not None and valuation.to_fix:
        fixes = valuation_fix_lines(valuation.to_fix, valuation.valuation, valuation)
        text = replace(text, valuation_fixes=_body(fixes))
    return text


def price_hint_text(report: StatusReport) -> str:
    """What to do about each price that needs it, per instrument."""
    market = report.market_data
    if market is None:
        return ""
    files = None if report.instruments is None else report.instruments.files
    hints: list[str] = []
    for row in market.prices:
        lines = fmt.price_hints(row, files)
        if lines:
            name = fmt.text(row.name or row.isin)
            hints += [f"{name} ({fmt.text(row.market)})"]
            hints += [f"  {line}" for line in lines]
    return "\n".join(hints)
