"""The current investment policy section of `status`."""

from decimal import Decimal

from agentic_investment_research.application.valuation import (
    PolicyStatus as PolicyStatusReport,
)
from agentic_investment_research.domain.figures import (
    PriceUsed,
    RateUsed,
)
from agentic_investment_research.domain.investment_policy import (
    PolicyResult,
    PolicyStatus,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say


def _policy_value(result: PolicyResult) -> str:
    if result.value is None:
        return "unavailable"
    return fmt.policy_pct(result.value)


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
    for result in evaluation.results:
        if result.instrument is None:
            subject = "Portfolio"
        else:
            subject = fmt.holding_name(result.instrument, status.names)
        if result.status is PolicyStatus.UNAVAILABLE:
            line = f"  {subject}: {result.rule.value} unavailable ({result.reason})"
            if result.note:
                line += f" ({result.note})"
        else:
            value = _policy_value(result)
            if result.rule.value == "review_drop":
                basis = result.review_basis
                details = ""
                if basis is not None:
                    details = (
                        f"; {basis.sleeve or 'no sleeve'} {basis.basis or 'no basis'}"
                        f"; basis {basis.basis_price!s}; current {basis.current_price!s}"
                    )
                    if basis.entry_date is not None:
                        details += f"; entry {basis.entry_date.isoformat()}"
                    if basis.basis_date is not None:
                        details += f"; basis date {basis.basis_date.isoformat()}"
                    if basis.current_as_of is not None:
                        details += f"; current as of {basis.current_as_of.isoformat()}"
                    if basis.source is not None:
                        details += f"; source {fmt.source_text(basis.source)}"
                line = (
                    f"  {subject}: {result.rule.value} {value}; "
                    f"threshold {fmt.policy_pct(result.limit or Decimal(0))}; "
                    f"{result.status.value}{details}"
                )
            else:
                limit = (
                    "no limit"
                    if result.limit is None
                    else f"limit {fmt.policy_pct(result.limit)}"
                )
                status_text = (
                    "over_limit_existing — info (above cap)"
                    if result.status is PolicyStatus.OVER_LIMIT_EXISTING
                    else result.status.value
                )
                line = (
                    f"  {subject}: {result.rule.value} {value}; {limit}; {status_text}"
                )
                if result.note:
                    line += f" ({result.note})"
        if result.stale:
            line += " [stale]"
            dates = [
                f"{item.source} as of {item.as_of.isoformat()}"
                for item in result.provenance
                if isinstance(item, (PriceUsed, RateUsed))
            ]
            if dates:
                line += f" ({', '.join(dates)})"
        say(line)
    if evaluation.incomplete:
        say(f"  Incomplete valuation: {evaluation.omitted_count} holding(s) left out")
    if evaluation.to_fix:
        say("  To fix:")
        for item in evaluation.to_fix:
            say(f"    - {fmt.text(item)}")
