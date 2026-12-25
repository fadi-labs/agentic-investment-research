"""`import` holds back files with ISIN gaps, against a real PostgreSQL (spec 011).

The synthetic Nordnet samples keep their planted gaps: a US stock without an ISIN in
the holdings and the SYNSP spin-off without one in the transactions. Every ISIN, name
and ticker is made up.
"""

import json
import re
from pathlib import Path

import pytest

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.update.importing import HeldReason, Outcome
from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    TransactionType,
)
from agentic_investment_research.interfaces.cli.main import main
from tests.integration.conftest import Query
from tests.integration.portfolio.test_import import (
    EXAMPLE,
    NORDNET,
    accept_file_date,  # noqa: F401
    configured,
    no_fx_wait,
    parsed,
    put,
    run_import,
    use,
    with_examplebroker,
)
from tests.support.brokers import SAMPLES

# The ISINs of the shipped samples' instruments (spec 010, SC-001)
ISINS = {"Synthetic Tech Inc": "US0000000010", "SYNSP": "US0000000036"}
OVERRIDES = "config/instrument_overrides.yaml"  # of the test profile


@pytest.fixture
def loaded(
    root: Path,
    migrated: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> LoadedSettings[Settings]:
    """The real settings with one Nordnet account, and no override: the samples keep
    their planted gaps."""
    monkeypatch.chdir(root)
    use(migrated, monkeypatch)
    no_fx_wait(monkeypatch)
    return configured([NORDNET])


def counts(query: Query, loaded: LoadedSettings[Settings]) -> dict[str, int]:
    name = loaded.settings.database.name
    return {
        table: int(query(name, f"select count(*) from {table}")[0][0])  # type: ignore[call-overload]  # noqa: S608
        for table in ("accounts", "import_files", "portfolio_snapshots", "transactions")
    }


def run_captured(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *arguments: str,
) -> tuple[int, str, str]:
    """The exit code, standard output and standard error of a command."""
    account = {"id": "depot", "broker": "nordnet", "type": "regular", "label": "A"}
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps([account]))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", *arguments])
    code = main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *arguments: str,
) -> tuple[int, str]:
    code, output, _ = run_captured(monkeypatch, capsys, *arguments)
    return code, output


def put_text(root: Path, name: str, data: bytes) -> None:
    target = root / "data/imports" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def test_the_nordnet_samples_without_overrides_are_both_held_and_nothing_is_stored(
    root: Path,
    loaded: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SC-001."""
    put(root, "nordnet", "holdings")
    put(root, "nordnet", "transactions")
    before = counts(query, loaded)

    code, output = run_command(monkeypatch, capsys, "import", "--yes")

    assert code == 1
    assert counts(query, loaded) == before
    assert sorted(p.name for p in (root / "data/imports").iterdir()) == [
        "failed",
        "holdings.csv",
        "processed",
        "transactions.csv",
    ]
    assert list((root / "data/imports/processed").iterdir()) == []
    assert list((root / "data/imports/failed").iterdir()) == []
    assert "holdings.csv: nordnet holdings, held back: 1 row needs an ISIN" in output
    assert (
        "transactions.csv: nordnet transactions, held back: 1 row needs an ISIN"
        in output
    )
    assert "Imported 0, duplicate 0, failed 0, held back 2." in output
    assert "Synthetic Tech Inc" in output  # shown in the terminal only


def test_the_override_the_message_suggests_imports_both_files_on_the_next_run(
    root: Path,
    loaded: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SC-002 and US1-AS2: copy the suggested entries, fill in the placeholders,
    run `import` again. No other step, no edit of the exports."""
    holdings = put(root, "nordnet", "holdings")
    transactions = put(root, "nordnet", "transactions")
    exports = {p: p.read_bytes() for p in (holdings, transactions)}
    _, output = run_command(monkeypatch, capsys, "import", "--yes")
    entries = [
        line.removeprefix("    - ")
        for line in output.splitlines()
        if line.startswith("    - {")
    ]
    assert len(entries) == 2
    filled = []
    for entry in entries:
        (key,) = [k for k in ISINS if k in entry]
        filled.append(
            "  - "
            + entry.replace("<ISIN>", ISINS[key])
            # The sample's market text is not in the shipped mapping
            .replace("<MIC>", "XNAS")
        )
    (root / OVERRIDES).write_text("instruments:\n" + "\n".join(filled) + "\n")

    code, output = run_command(monkeypatch, capsys, "import", "--yes")

    assert code == 0, output
    assert "Imported 2, duplicate 0, failed 0, held back 0." in output
    assert sorted(p.name for p in (root / "data/imports/processed").iterdir()) == [
        "holdings.csv",
        "transactions.csv",
    ]
    assert {
        p.name: p.read_bytes() for p in (root / "data/imports/processed").iterdir()
    } == {p.name: data for p, data in exports.items()}
    after = counts(query, loaded)
    assert (after["portfolio_snapshots"], after["transactions"]) == (1, 14)


def test_the_suggestion_adds_the_exchange_for_a_market_the_mapping_lacks(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    put(root, "nordnet", "holdings")

    _, output = run_command(monkeypatch, capsys, "import", "--yes")

    assert (
        "    - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}"
        in output
    )


def test_a_transactions_export_whose_only_gaps_are_cash_rows_imports(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    """SC-003: the sample without its spin-off row."""
    text = (SAMPLES / "nordnet/transactions.csv").read_text(encoding="utf-8")
    kept = [line for line in text.splitlines(keepends=True) if "SYNSP" not in line]
    assert len(kept) == len(text.splitlines()) - 1
    # What is left still has rows without an ISIN, all of them cash
    without = [r for r in parsed("nordnet", ExportKind.TRANSACTIONS) if not r.isin]
    assert {r.type for r in without} >= {
        TransactionType.DEPOSIT,
        TransactionType.INTEREST,
    }
    put_text(root, "transactions.csv", "".join(kept).encode("utf-8"))

    summary = run_import(loaded)

    assert summary.succeeded
    (outcome,) = summary.outcomes
    assert (outcome.outcome, outcome.rows_new) == (Outcome.IMPORTED, 13)
    assert counts(query, loaded)["transactions"] == 13


def example_without_motors_isin() -> bytes:
    """The example broker's holdings, with the first holding's ISIN left out."""
    text = (SAMPLES / "examplebroker/holdings.csv").read_text("utf-8")
    assert ";US0000000036;Synthetic NYSE;" in text
    return text.replace(";US0000000036;Synthetic NYSE;", ";;Synthetic NYSE;").encode()


# The example broker's other gaps: the merger of its transactions, by name, and the
# holding without an ISIN. Neither override matches the Motors holding's name or ticker
EXAMPLE_OVERRIDES = """instruments:
  - {match: {name: Synthetic Motors Inc}, isin: US0000000036}
  - {match: {name: Synthetic Small Cap}, isin: SE0000000010}
"""
# The planted gaps of the holdings sample: an invalid ISIN (SYNX) and two ISINs that fit
# (SYND, two stored purchases with different ISINs)
INVALID_FIX = "  - {match: {name: Synthetic Bad Check Fund}, isin: LU0000000058}\n"
AMBIGUOUS_FIX = "  - {match: {name: Synthetic Dual Corp}, isin: US0000000044}\n"


def example_batch(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    fixes: str = INVALID_FIX + AMBIGUOUS_FIX,
) -> LoadedSettings[Settings]:
    with_examplebroker(root, settings, monkeypatch)
    (root / OVERRIDES).write_text(EXAMPLE_OVERRIDES + fixes)
    return configured([EXAMPLE])


def test_a_transactions_file_of_the_same_batch_fills_a_holdings_isin(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    """US1-AS4: the holding's ticker and currency match transactions with one ISIN."""
    loaded = example_batch(root, settings, monkeypatch)
    put_text(root, "a-holdings.csv", example_without_motors_isin())
    put(root, "examplebroker", "transactions", "b-transactions.csv")

    summary = run_import(loaded)

    assert [(o.name, o.outcome) for o in summary.outcomes] == [
        ("a-holdings.csv", Outcome.IMPORTED),
        ("b-transactions.csv", Outcome.IMPORTED),
    ]


def test_the_same_holding_without_those_transactions_is_held(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    loaded = example_batch(root, settings, monkeypatch)
    put_text(root, "holdings.csv", example_without_motors_isin())

    (outcome,) = run_import(loaded).outcomes

    assert (outcome.outcome, outcome.held) == (Outcome.HELD, HeldReason.ISIN_GAPS)
    (gap,) = outcome.isin_gaps
    assert (gap.name, gap.reason) == ("Synthetic Motors; Class A", "missing_isin")


def test_stored_transactions_fill_a_holdings_isin_in_a_later_run(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
    query: Query,
) -> None:
    loaded = example_batch(root, settings, monkeypatch)
    put(root, "examplebroker", "transactions")
    assert run_import(loaded).succeeded
    put_text(root, "holdings.csv", example_without_motors_isin())

    summary = run_import(loaded)

    (outcome,) = summary.outcomes
    assert (outcome.outcome, outcome.kind) == (Outcome.IMPORTED, ExportKind.HOLDINGS)
    assert counts(query, loaded)["portfolio_snapshots"] == 1


def test_rows_stored_before_are_not_checked_again(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    """REQ-008: the stored spin-off row has no ISIN once its override is gone, and a
    later export without gaps imports all the same."""
    put(root, "nordnet", "transactions")
    (root / OVERRIDES).write_text(
        "instruments:\n  - {match: {ticker: SYNSP}, isin: US0000000036}\n"
    )
    assert run_import(configured([NORDNET])).succeeded
    (root / OVERRIDES).write_text("instruments: []\n")
    stored = query(
        loaded.settings.database.name,
        "select count(*) from transactions where isin is null and ticker = 'SYNSP'",
    )
    assert stored == [(1,)]
    corporate = SAMPLES / "nordnet/transactions-corporate.csv"
    put_text(root, "later.csv", corporate.read_bytes())

    summary = run_import(configured([NORDNET]))

    (outcome,) = summary.outcomes
    assert outcome.outcome is Outcome.IMPORTED
    assert counts(query, loaded)["transactions"] == 14 + 8


def test_the_same_file_put_back_unfixed_is_held_again(
    root: Path, loaded: LoadedSettings[Settings], query: Query
) -> None:
    put(root, "nordnet", "holdings")
    first = run_import(loaded)
    before = counts(query, loaded)

    second = run_import(loaded)

    assert second.outcomes == first.outcomes
    assert counts(query, loaded) == before
    assert re.fullmatch(r"holdings\.csv", first.outcomes[0].name)


def test_the_holdings_sample_holds_the_invalid_isin_and_the_blank_one(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    """REQ-009: the example broker sample plants an invalid ISIN (SYNX)."""
    loaded = example_batch(root, settings, monkeypatch, fixes=AMBIGUOUS_FIX)
    put(root, "examplebroker", "holdings")

    (outcome,) = run_import(loaded).outcomes

    assert (outcome.outcome, outcome.held) == (Outcome.HELD, HeldReason.ISIN_GAPS)
    assert [(g.row, g.name, g.reason) for g in outcome.isin_gaps] == [
        (7, "Synthetic Bad Check Fund", "invalid_isin")
    ]


def test_the_holdings_sample_holds_the_ambiguous_isin_once_its_purchases_are_stored(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
) -> None:
    """REQ-009: SYND has no ISIN and two purchases with different ISINs fit it, so
    nothing is guessed. Without the purchases it is a plain missing ISIN."""
    loaded = example_batch(root, settings, monkeypatch, fixes=INVALID_FIX)
    put(root, "examplebroker", "holdings")
    (before,) = run_import(loaded).outcomes
    assert [(g.name, g.reason) for g in before.isin_gaps] == [
        ("Synthetic Dual Corp", "missing_isin")
    ]
    put(root, "examplebroker", "transactions")
    assert run_import(loaded).outcomes[-1].outcome is Outcome.IMPORTED

    (outcome,) = (
        o for o in run_import(loaded).outcomes if o.kind is ExportKind.HOLDINGS
    )

    assert (outcome.outcome, outcome.held) == (Outcome.HELD, HeldReason.ISIN_GAPS)
    assert [(g.row, g.name, g.reason) for g in outcome.isin_gaps] == [
        (8, "Synthetic Dual Corp", "ambiguous_isin")
    ]


def test_a_held_import_logs_and_traces_counts_only(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """US4-AS1 and SC-005, through the command: its formatted log lines and its
    spans. The planted names, tickers, ISINs and file names reach neither."""
    monkeypatch.setenv("AIR_LOGGING__LEVEL", "DEBUG")
    tracing = {
        "exporter": "console",
        "otlp_endpoint": "http://localhost:4318/v1/traces",
        "otlp_timeout_seconds": 5,
    }
    monkeypatch.setenv("AIR_LOGGING__TRACING", json.dumps(tracing))
    put(root, "nordnet", "holdings", "Plantedname-holdings.csv")
    put(root, "nordnet", "transactions", "Plantedname-transactions.csv")

    code, output, captured = run_captured(monkeypatch, capsys, "import", "--yes")

    assert code == 1
    assert "Synthetic Tech Inc" in output  # the terminal shows it, the logs do not
    lines = [json.loads(line) for line in captured.splitlines()]
    held = [line for line in lines if line.get("event") == "import_file_held"]
    assert [(line["outcome"], line["isin_gaps"]) for line in held] == [
        ("failed", 1),
        ("failed", 1),
    ]
    (span,) = [line for line in lines if line.get("name") == "import"]
    assert span["attributes"]["isin_gaps"] == 2
    for secret in (
        "Plantedname",
        "Synthetic Tech Inc",
        "SYNSP",
        *ISINS.values(),
        "missing_isin",
    ):
        assert secret not in captured, secret
