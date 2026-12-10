"""`import` resolves instruments against a real PostgreSQL (spec 010, US1 and US8).

The samples have made-up market names, so the test mapping lists them. Every ISIN
and name is made up.
"""

import json
import re
from pathlib import Path

import pytest

from agentic_investment_research.application.importing import ImportSummary
from agentic_investment_research.application.settings import LoadedSettings
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.interfaces.cli.main import main
from tests.integration.conftest import Query
from tests.integration.test_import import (
    accept_file_date,  # noqa: F401
    put,
    run_import,
)
from tests.integration.test_import import loaded as loaded  # noqa: F401

TABLES = ("instruments", "instrument_links", "benchmarks", "instrument_resolution")
MARKETS = """markets:
  Synthetic Copenhagen: XCSE
  Synthetic Nasdaq: XNAS
  Synthetic Xetra: XETR
"""


@pytest.fixture
def test_mapping(root: Path) -> None:
    """The shipped Nordnet mapping, with the markets of the synthetic samples."""
    path = root / "config/brokers/nordnet.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        re.sub(r"(?m)^markets:\n(?:  .*\n)+", MARKETS + "\n", text), encoding="utf-8"
    )


def state(query: Query, loaded: LoadedSettings[Settings]) -> dict[str, object]:
    name = loaded.settings.database.name
    return {
        table: query(name, f"select xmin::text, * from {table} order by 1, 2")  # noqa: S608
        for table in TABLES
    }


@pytest.mark.usefixtures("test_mapping")
def test_importing_holdings_links_every_row_with_a_market_and_an_isin(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    name = loaded.settings.database.name

    summary = run_import(loaded)

    assert summary.succeeded
    found = summary.instruments
    assert found is not None
    # Three rows have an ISIN and a market. The fourth has no ISIN yet
    assert (found.in_use, found.new, found.completed, found.unresolved) == (3, 3, 0, 1)
    assert found.changed
    assert query(
        name,
        "select isin, mic, currency, isin_source, exchange_source, name "
        "from instruments order by isin",
    ) == [
        ("DK0000000019", "XCSE", "DKK", "broker", "mapping", "Synthetic Bank A/S"),
        (
            "DK0000000027",
            "XCSE",
            "DKK",
            "broker",
            "mapping",
            "Synthetic Global Index ETF",
        ),
        ("IE0000000012", "XETR", "EUR", "broker", "mapping", "Synthetic World ETF"),
    ]
    assert query(
        name,
        "select row_number, i.isin, l.reason from instrument_links l "
        "left join instruments i on i.id = l.instrument_id order by row_number",
    ) == [
        (2, "DK0000000019", None),
        (3, None, "missing_isin"),
        (4, "IE0000000012", None),
        (5, "DK0000000027", None),
    ]


@pytest.mark.usefixtures("test_mapping")
def test_a_second_import_with_an_empty_folder_writes_nothing_new(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    run_import(loaded)
    before = state(query, loaded)

    second: ImportSummary = run_import(loaded)

    assert second.outcomes == ()
    assert second.succeeded
    found = second.instruments
    assert found is not None
    assert (found.in_use, found.new, found.completed, found.unresolved) == (3, 0, 0, 1)
    assert (found.links_changed, found.changed) == (0, False)
    assert state(query, loaded) == before


def test_resolution_runs_even_when_there_is_no_file(
    loaded: LoadedSettings[Settings], query: Query
) -> None:
    summary = run_import(loaded)

    assert summary.outcomes == ()
    found = summary.instruments
    assert found is not None
    assert (found.in_use, found.new, found.unresolved, found.changed) == (
        0,
        0,
        0,
        False,
    )
    assert query(loaded.settings.database.name, "select count(*) from instruments") == [
        (0,)
    ]


def test_the_shipped_mapping_leaves_made_up_markets_unresolved(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")

    summary = run_import(loaded)

    found = summary.instruments
    assert found is not None
    assert (found.in_use, found.unresolved) == (0, 4)
    assert query(
        loaded.settings.database.name,
        "select reason, count(*) from instrument_links group by reason order by 1",
    ) == [("missing_isin", 1), ("unknown_market", 3)]
    (outcome,) = summary.outcomes
    assert len(outcome.warnings) == 4


def test_a_failure_in_resolution_keeps_the_import_and_says_so(
    root: Path,
    loaded: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Through the command: the formatted log lines hold the error type only."""
    put(root, "nordnet", "holdings")
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "import", "--yes"])

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic Bank A/S DK0000000019")

    monkeypatch.setattr(
        "agentic_investment_research.interfaces.composition.resolve_instruments",
        broken,
    )

    assert main() == 1

    output = capsys.readouterr()
    assert "Instruments could not be resolved.\n" in output.out
    name = loaded.settings.database.name
    assert query(name, "select count(*) from snapshot_holdings") == [(4,)]
    assert query(name, "select count(*) from instruments") == [(0,)]
    lines = [json.loads(line) for line in output.err.splitlines()]
    (error,) = [line for line in lines if line.get("event") == "unexpected_error"]
    assert error["error_type"] == "RuntimeError"
    assert "Synthetic Bank" not in output.err
    assert "DK0000000019" not in output.err
    assert "instruments_resolved" not in [line.get("event") for line in lines]
