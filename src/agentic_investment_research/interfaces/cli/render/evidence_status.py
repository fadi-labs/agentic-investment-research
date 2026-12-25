"""The filings, announcements and news section of `status` (spec 038, contracts/cli.md).

The report (`status_markdown`) shows the same cells, so that the two agree.
"""

from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceRow,
    EvidenceStatus,
    ItemSummary,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.health import variable_name
from agentic_investment_research.domain.evidence.evidence_status import EvidenceState
from agentic_investment_research.domain.evidence.filings import (
    FeedReason,
    FilingsReason,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.evidence import (
    reason_words,
)
from agentic_investment_research.interfaces.cli.render.output import say

HEADING = "News, filings and announcements"
EMPTY = "Nothing to show."
FAILED = "Could not be read."
HEADERS = (
    "Instrument",
    "Source",
    "State",
    "Last fetched",
    "History",
    "Reason",
)


def _words(value: str) -> str:
    return value.replace("_", " ")


def _reason(row: EvidenceRow) -> str:
    """The words of the reason; for `off`, the setting to change."""
    if row.reason is None:
        return ""
    if row.state is EvidenceState.OFF:
        match row.reason:
            case FeedReason.DISABLED:
                return "evidence.enabled_providers"
            case FilingsReason.NO_CONTACT:
                return f"providers.{row.source}_contact"
            case Reason.NO_API_KEY:
                return variable_name("providers", f"{row.source}_api_key")
    return reason_words(row.reason)


def _history(found: ItemSummary | None) -> str:
    if found is None:
        return "none"
    if found.oldest is None or found.newest is None:
        return str(found.count)  # no item is dated
    return f"{found.count}, {found.oldest} to {found.newest}"


def cells(row: EvidenceRow) -> list[str]:
    """The values of one row, in the order of `HEADERS` and not yet escaped."""
    return [
        row.name,
        row.source or "none",
        _words(row.state),
        "never" if row.last_success is None else row.last_success.isoformat(),
        _history(row.history),
        _reason(row),
    ]


def tables(status: EvidenceStatus) -> list[tuple[str, list[list[str]]]]:
    """The title and the cells of the table of each kind, in the order of the kinds."""
    found = []
    for kind in EvidenceKind:
        rows = [cells(row) for row in status.rows if row.kind is kind]
        if rows:
            found.append((kind.value.capitalize(), rows))
    return found


def _aligned(rows: list[list[str]]) -> list[str]:
    """The lines of one table, its columns as wide as their longest value."""
    table = [list(HEADERS), *([fmt.text(c) for c in row] for row in rows)]
    widths = [max(len(line[n]) for line in table) for n in range(len(HEADERS))]
    return [
        "    "
        + "  ".join(c.ljust(w) for c, w in zip(line, widths, strict=True)).rstrip()
        for line in table
    ]


def evidence_status_lines(status: EvidenceStatus) -> list[str]:
    """The heading and one table per kind, holdings first in each."""
    if status.failed:
        return [HEADING, f"  {FAILED}"]
    if not status.rows:
        return [HEADING, f"  {EMPTY}"]
    lines = [HEADING]
    for title, rows in tables(status):
        lines += [f"  {title}", *_aligned(rows)]
    return lines


def print_evidence_status(status: EvidenceStatus) -> None:
    for line in evidence_status_lines(status):
        say(line)
