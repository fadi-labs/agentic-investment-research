"""The evidence section as `status` prints it and `status --report` writes it
(spec 038, contracts/cli.md). Made-up rows."""

import re
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from agentic_investment_research.application.evidence.evidence_status import (
    EvidenceRow,
    EvidenceStatus,
    ItemSummary,
)
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
)
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.domain.evidence.evidence_status import EvidenceState
from agentic_investment_research.interfaces.cli.render.evidence_status import (
    evidence_status_lines,
)
from agentic_investment_research.interfaces.cli.render.status import print_status
from agentic_investment_research.interfaces.cli.status_markdown import (
    TerminalText,
    render,
)

FETCHED = date(2026, 12, 25)


def row(
    name: str = "Example Corp",
    kind: EvidenceKind = EvidenceKind.FILINGS,
    source: str | None = "sec_edgar",
    state: EvidenceState = EvidenceState.FETCHED,
    reason: str | None = None,
    last: date | None = FETCHED,
    history: ItemSummary | None = None,
) -> EvidenceRow:
    return EvidenceRow(1, name, True, kind, source, state, reason, last, history)


HISTORY = ItemSummary(12, date(2025, 11, 20), date(2026, 11, 30))


ROWS = (
    row(history=HISTORY),
    row(
        "Demo A/S",
        EvidenceKind.ANNOUNCEMENTS,
        None,
        EvidenceState.NOT_COVERED,
        "no_announcements_source",
        None,
    ),
)


def test_each_kind_has_its_own_table_with_columns_as_wide_as_its_values() -> None:
    # US1-AS1: filings before announcements, whatever the order of the rows
    assert evidence_status_lines(EvidenceStatus(ROWS[::-1])) == [
        "News, filings and announcements",
        "  Filings",
        "    Instrument    Source     State    Last fetched  "
        "History                       Reason",
        "    Example Corp  sec_edgar  fetched  2026-12-25    "
        "12, 2025-11-20 to 2026-11-30",
        "  Announcements",
        "    Instrument  Source  State        Last fetched  History  Reason",
        "    Demo A/S    none    not covered  never         none     "
        "no announcements source",
    ]


def test_holdings_come_first_in_each_table() -> None:
    watched = replace(row("Alpha"), instrument_id=2, held=False)

    found = evidence_status_lines(EvidenceStatus((row("Zeta"), watched)))

    assert [line.split()[0] for line in found[3:]] == ["Zeta", "Alpha"]


@pytest.mark.parametrize(
    ("source", "state", "reason", "shown"),
    [
        ("finnhub", "off", "disabled", "evidence.enabled_providers"),
        ("sec_edgar", "off", "no_contact", "providers.sec_edgar_contact"),
        ("finnhub", "off", "no_api_key", "AIR_PROVIDERS__FINNHUB_API_KEY"),
        ("sec_edgar", "not_fetched", "company_not_found", "company not found"),
        (None, "not_covered", "fund", "funds have no company filings"),
        ("finnhub", "never_fetched", "run import", "run import"),
        ("finnhub", "old", "last fetched 24 days ago", "last fetched 24 days ago"),
        ("finnhub", "failed", "http_error", "http error"),
    ],
)
def test_the_state_and_reason_in_words(
    source: str | None, state: str, reason: str, shown: str
) -> None:
    found = row(source=source, state=EvidenceState(state), reason=reason)

    line = evidence_status_lines(EvidenceStatus((found,)))[-1]

    assert line.endswith(f"  {shown}")
    assert f"  {state.replace('_', ' ')}  " in line


@pytest.mark.parametrize(
    ("status", "line"),
    [
        (EvidenceStatus(()), "  Nothing to show."),
        (EvidenceStatus((), failed=True), "  Could not be read."),
    ],
)
def test_nothing_to_show_and_a_failure(status: EvidenceStatus, line: str) -> None:
    assert evidence_status_lines(status) == ["News, filings and announcements", line]


def test_a_name_with_control_characters_is_escaped() -> None:
    found = evidence_status_lines(EvidenceStatus((row("Bad\x1b[2J\nName"),)))

    assert "Bad\\x1b[2J\\nName" in found[-1]


def test_status_prints_the_section(capsys: pytest.CaptureFixture[str]) -> None:
    print_status(StatusReport((), 0, evidence=EvidenceStatus(ROWS)))

    out = capsys.readouterr().out
    assert "\n".join(evidence_status_lines(EvidenceStatus(ROWS))) + "\n" in out


@pytest.mark.parametrize(
    ("history", "shown"),
    [
        (None, "none"),  # US2-AS2
        (HISTORY, "12, 2025-11-20 to 2026-11-30"),  # US2-AS1
        (ItemSummary(3), "3"),  # no item is dated
    ],
)
def test_the_history_column(history: ItemSummary | None, shown: str) -> None:
    line = evidence_status_lines(EvidenceStatus((row(history=history),)))[-1]

    assert line.endswith(f"2026-12-25    {shown}")


# The report (US3)


def report(status: EvidenceStatus) -> str:
    """The section of `status.md`, without its heading."""
    text = render(
        StatusReport((), 0, evidence=status),
        generated=datetime(2026, 12, 25, 9, tzinfo=UTC),
        disclaimer="made up",
        terminal=TerminalText(),
    )
    after = text.split("## News, filings and announcements\n\n")[1]
    return after.split("\n## ")[0].strip()


def test_the_report_holds_the_same_tables_rows_and_values() -> None:
    # US3-AS1, SC-004
    status = EvidenceStatus(ROWS)

    found: dict[str, list[list[str]]] = {}
    for line in report(status).split("\n"):
        if line.startswith("### "):
            rows = found.setdefault(line.removeprefix("### "), [])
        elif line.startswith("| ") and not line.startswith("| ---"):
            rows.append([cell.strip() for cell in line[2:-2].split(" | ")])

    terminal: dict[str, list[list[str]]] = {}
    for line in evidence_status_lines(status)[1:]:
        if not line.startswith("    "):
            rows = terminal.setdefault(line.strip(), [])
        else:
            cells = re.split(r"\s{2,}", line.strip())
            rows.append(cells + [""] * (6 - len(cells)))  # no reason: an empty cell
    assert list(found) == ["Filings", "Announcements"]
    assert found == terminal


@pytest.mark.parametrize(
    ("status", "shown"),
    [
        (EvidenceStatus(()), "Nothing to show."),
        (EvidenceStatus((), failed=True), "Could not be read."),  # US3-AS2
    ],
)
def test_the_report_says_nothing_to_show_or_a_failure(
    status: EvidenceStatus, shown: str
) -> None:
    assert report(status) == shown


def test_a_name_cannot_break_the_table() -> None:
    found = report(EvidenceStatus((row("Pipe | Name <b>"),)))

    assert "| Pipe \\| Name &lt;b&gt; | sec_edgar |" in found
