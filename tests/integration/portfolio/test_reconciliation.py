"""The reconciliation on the synthetic demo portfolio (spec 015, US6 and US7).

Every instrument and amount in the demo is made up. The Merger row of the example broker
is the planted difference (research R17).
"""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from agentic_investment_research.application.portfolio.positions import (
    PositionsConfig,
    rebuild_account,
    reconcile_account,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.ledger import NotAppliedReason
from agentic_investment_research.domain.portfolio.reconciliation import (
    NoSnapshot,
    ReconcileFlag,
    Reconciliation,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.positions import (
    PostgresPositionsReader,
)
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.main import main
from tests.integration.portfolio.test_demo_portfolio import (
    SAMPLES,
    status,
)
from tests.support.demo_support import (  # noqa: F401
    DEMO,
    NOW,
    example_loaded,
    give,
    loaded,
    run,
)

MOTORS_ISIN = "US0000000036"  # Synthetic Motors


@pytest.fixture
def imported(
    root: object,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> LoadedSettings[Settings]:
    give(
        root,  # type: ignore[arg-type]
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    assert run(loaded).succeeded
    return loaded


@pytest.fixture
def example_imported(
    root: Path,
    example_loaded: LoadedSettings[Settings],  # noqa: F811
) -> LoadedSettings[Settings]:
    give(
        root,
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )
    assert run(example_loaded).succeeded
    return example_loaded


def test_nordnet_demo_portfolio_has_no_planted_difference(
    imported: LoadedSettings[Settings],
) -> None:
    reader = PostgresPositionsReader(imported.settings.database)
    config = PositionsConfig.from_settings(imported.settings)
    rebuilt = rebuild_account(reader, "nordnet", config, date(2026, 10, 2))
    reconciled = reconcile_account(reader, "nordnet", config, rebuilt, FrozenClock(NOW))

    assert isinstance(reconciled, Reconciliation)
    assert all(line.flag is ReconcileFlag.MATCH for line in reconciled.lines)
    # The cancelled index ETF purchase is paired.
    assert all(
        n.reason
        not in (
            NotAppliedReason.UNPAIRED_CANCELLATION,
            NotAppliedReason.UNPAIRED_REVERSAL,
        )
        for n in rebuilt.not_applied
    )


def test_examplebroker_demo_flags_only_the_planted_difference(
    example_imported: LoadedSettings[Settings],
) -> None:
    reader = PostgresPositionsReader(example_imported.settings.database)
    config = PositionsConfig.from_settings(example_imported.settings)
    rebuilt = rebuild_account(reader, "examplebroker", config, date(2026, 10, 2))
    reconciled = reconcile_account(
        reader, "examplebroker", config, rebuilt, FrozenClock(NOW)
    )

    assert isinstance(reconciled, Reconciliation)
    flagged = [
        line for line in reconciled.lines if line.flag is not ReconcileFlag.MATCH
    ]
    assert [
        (line.instrument.isin if line.instrument else None, line.flag)
        for line in flagged
    ] == [(MOTORS_ISIN, ReconcileFlag.QUANTITY_DIFFERENCE)]
    (motors,) = flagged
    assert (motors.rebuilt_quantity, motors.snapshot_quantity) == (20, 25)
    assert motors.quantity_difference == -5
    # The Merger row is not applied.
    assert [n.reason for n in rebuilt.not_applied] == [NotAppliedReason.UNCLASSIFIED]


def test_an_account_that_was_never_imported_has_no_snapshot(
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    reader = PostgresPositionsReader(loaded.settings.database)
    config = PositionsConfig.from_settings(loaded.settings)
    rebuilt = rebuild_account(reader, "nordnet", config, date(2026, 10, 2))

    assert (
        reconcile_account(reader, "nordnet", config, rebuilt, FrozenClock(NOW))
        == NoSnapshot()
    )


# `status` (US7)


def test_status_on_the_nordnet_demo_prints_its_reconciliation(
    imported: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = status(imported, monkeypatch, capsys)

    _, _, section = output.partition("Positions and reconciliation")
    section = section.partition("Portfolio valuation")[0]
    assert code == 0
    assert section.startswith(" (cost basis: average; not a tax calculation)\n")
    assert "  Demo depot (nordnet)  reconciled with holdings of 2026-09-30\n" in section
    assert "quantity_difference" not in section
    assert "To fix" not in section


def test_examplebroker_status_prints_its_planted_difference(
    example_imported: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = status(example_imported, monkeypatch, capsys)

    _, _, section = output.partition("Positions and reconciliation")
    section = section.partition("Portfolio valuation")[0]
    assert code == 0
    assert "  Demo (examplebroker)  reconciled with holdings of 2026-06-30\n" in section
    assert section.count("quantity_difference") == 1
    assert "rebuilt 20  holdings 25  difference -5" in section
    assert "not applied: 1 unclassified" in section
    assert "To fix" not in section


def test_status_on_an_empty_database_says_nothing_to_reconcile_and_succeeds(
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = status(loaded, monkeypatch, capsys)

    assert code == 0
    assert (
        "Positions and reconciliation (cost basis: average; not a tax calculation)\n"
        "  nothing to reconcile\n"
        "Portfolio valuation (base DKK, valued 2026-10-05; not a tax calculation)\n"
        "  nothing to value\n"
    ) in output
    assert (
        "Current investment policy\n  Valued 2026-10-05; settings version 26; hash "
        in output
    )
    # Spec 034, US5-AS5: the returns follow the policy
    assert output.endswith(
        "  nothing to check\nReturns\n  Nothing to measure yet.\nRisk\n  Nothing to measure.\n"
    )


def reloaded(
    root: Path, found: LoadedSettings[Settings], *lines: str
) -> LoadedSettings[Settings]:
    """The settings again, after lines were added to the demo profile file."""
    demo = root / "config/profiles/demo.yaml"
    demo.write_text(demo.read_text(encoding="utf-8") + "".join(lines), encoding="utf-8")
    again = composition.load_settings()
    return replace(again, broker_mappings=found.broker_mappings)


SYNR = "    - {match: {ticker: SYNR}, exchange: XCSE, currency: DKK}\n"
ENTRY = (
    "cost_allocations:\n"
    "  entries:\n"
    "    - {isin: DK0000000068, original_isin: DK0000000050, date: 2026-04-20, "
    "cost_fraction: 0.25}\n"
)
FIX = (
    "- {isin: DK0000000068, original_isin: DK0000000050, date: 2026-04-20, "
    "cost_fraction: }"
)


def test_the_split_with_redemption_is_listed_to_fix_until_an_entry_is_given(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(root, SAMPLES / "nordnet/transactions-split-redemption.csv")
    resolving = reloaded(root, loaded, SYNR)
    assert run(resolving).succeeded

    _, output = status(resolving, monkeypatch, capsys)
    _, _, before = output.partition("Positions and reconciliation")
    before = before.partition("Portfolio valuation")[0]

    assert "  To fix\n" in before
    assert '"' in before.partition("  To fix\n")[2]
    assert "allocation_missing  2026-04-20\n" in before
    assert (
        "add to config/cost_allocations.yaml, filling in cost_fraction; add an entry "
        f"for each except the line that carries on, which keeps the rest:\n        {FIX}\n"
        in before
    )

    given = reloaded(root, loaded, ENTRY)
    _, output = status(given, monkeypatch, capsys)
    _, _, after = output.partition("Positions and reconciliation")
    after = after.partition("Portfolio valuation")[0]

    assert "To fix" not in after
    assert "allocation_missing" not in after
    assert "matches no event" not in after


def test_status_report_on_the_examplebroker_demo_writes_every_section(
    example_imported: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, _ = status(example_imported, monkeypatch, capsys)
    monkeypatch.setattr(
        "sys.argv", ["agentic-investment-research", "status", "--report"]
    )

    assert code == 0
    assert main() == 0

    written = Path("data/reports/status.md").read_text(encoding="utf-8")
    print(written.encode("ascii", "backslashreplace").decode())
    headings = [line for line in written.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Needs attention",
        "## Valuation",
        "## Current investment policy",
        "## Returns",
        "## Risk",
        "## Reconciliation",
        "## Market data",
        "## Price history and indicators",
        "## Market structure",
        "## News, filings and announcements",
        "## Instruments",
        "## Imports",
    ]
    assert "| Instrument | Type | Weight | Limit | Status | Note |" in written
    assert "settings version" in written and "hash" in written
    assert "quantity_difference" in written
    assert "| Synthetic Motors Inc |" in written
    assert "- unclassified: The broker type is not mapped." in written
