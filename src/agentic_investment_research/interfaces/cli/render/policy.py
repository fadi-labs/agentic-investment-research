"""The current investment policy section of `status`."""

from agentic_investment_research.application.performance.valuation import (
    PolicyStatus as PolicyStatusReport,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.policy_tables import (
    policy_tables,
    rows_with_header,
)
from agentic_investment_research.interfaces.cli.render.output import aligned, say


def print_policy(status: PolicyStatusReport) -> None:
    evaluation = status.evaluation
    say("Current investment policy")
    say(
        f"  Valued {evaluation.on.isoformat()}; settings version "
        f"{evaluation.settings_version}; hash {evaluation.settings_hash}"
    )
    if status.empty or not evaluation.results:
        say("  nothing to check")
        return
    for table in policy_tables(
        evaluation, lambda holding: fmt.holding_name(holding, status.names)
    ):
        say(f"  {table.title}")
        rows = rows_with_header(table)
        for line in aligned(rows, [""] * len(rows)):
            say(line.rstrip())
        if table.note:
            say(f"    {table.note}")
    if evaluation.incomplete:
        say(f"  Incomplete valuation: {evaluation.omitted_count} holding(s) left out")
    if evaluation.to_fix:
        say("  To fix:")
        for item in evaluation.to_fix:
            say(f"    - {fmt.text(item)}")
