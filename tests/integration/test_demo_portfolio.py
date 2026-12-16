"""The synthetic demo portfolio imports cleanly and adds up (US7, research R16).

Every account number, instrument and amount in it is made up. The example broker's
mapping comes from the fixtures, never from `config/`.
"""

import json
import shutil
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from agentic_investment_research.application.importing import (
    AsOfAnswer,
    ImportSummary,
    Outcome,
)
from agentic_investment_research.application.settings import LoadedSettings
from agentic_investment_research.application.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.domain.broker_export import (
    HoldingRow,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio import AsOfSource
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.ledger import PostgresLedger
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli import main as main_module
from tests.brokers import SAMPLES
from tests.integration.conftest import Query
from tests.integration.test_import import use

DEMO = Path(__file__).parents[1] / "fixtures/synthetic/demo"
NOW = datetime(2026, 10, 2, 9, tzinfo=UTC)
NORDNET_AS_OF = date(2026, 9, 30)
ACCOUNTS = {
    "nordnet": [
        {"id": "depot", "broker": "nordnet", "type": "regular", "label": "Demo depot"}
    ],
    "examplebroker": [
        {"id": "pension", "broker": "examplebroker", "type": "pension", "label": "Demo"}
    ],
}


def load_demo(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    query: Query,
    request: pytest.FixtureRequest,
    broker: str,
) -> LoadedSettings[Settings]:
    """Load one broker and its matching account into a new empty demo database."""
    monkeypatch.chdir(root)
    use(settings, monkeypatch)
    monkeypatch.setenv("AIR_PORTFOLIO__ACCOUNTS", json.dumps(ACCOUNTS[broker]))
    # The demo profile file holds the synthetic overrides of the demo portfolio, and
    # the profile wants its database name to end in _demo
    monkeypatch.setenv("AIR_PROFILE", "demo")
    name = f"{settings.name}_demo"
    monkeypatch.setenv("AIR_DATABASE__NAME", name)
    request.addfinalizer(
        lambda: query("postgres", f"drop database if exists {name} with (force)")
    )
    demo = root / "config/profiles/demo.yaml"
    text = demo.read_text(encoding="utf-8")
    marker = "    # Examplebroker-only entries begin here. The broker tests load them separately.\n"
    head, separator, tail = text.partition(marker)
    if not separator:
        raise AssertionError("demo profile broker section marker is missing")
    if broker == "nordnet":
        # The other broker's entries would be unused in this separate installation.
        demo.write_text(head, encoding="utf-8")
    else:
        monkeypatch.setenv("AIR_BROKERS__ENABLED", '["examplebroker"]')
        monkeypatch.setenv("AIR_WATCHLIST__INSTRUMENTS", "[]")
        mapping = SAMPLES / "examplebroker/examplebroker.yaml"
        shutil.copyfile(mapping, root / "config/brokers/examplebroker.yaml")
        # Keep only this broker's overrides, then cover the sample's planted gaps.
        overrides = head[: head.index("instrument_overrides:\n")]
        demo.write_text(
            overrides
            + "instrument_overrides:\n  instruments:\n"
            + tail
            + "    - {match: {name: Synthetic Small Cap}, isin: SE0000000010}\n"
            + "    - {match: {name: Synthetic Bad Check Fund}, isin: LU0000000058}\n"
            + "    - {match: {name: Synthetic Dual Corp}, isin: US0000000044}\n",
            encoding="utf-8",
        )
    found = composition.load_settings()
    assert [m.broker for m in found.broker_mappings] == [broker]
    composition.prepare_database(found)
    return found


@pytest.fixture
def loaded(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
    query: Query,
    request: pytest.FixtureRequest,
) -> LoadedSettings[Settings]:
    """The Nordnet demo in its own valid single-broker installation."""
    return load_demo(root, settings, monkeypatch, query, request, "nordnet")


@pytest.fixture
def example_loaded(
    root: Path,
    settings: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
    query: Query,
    request: pytest.FixtureRequest,
) -> LoadedSettings[Settings]:
    """The example broker in its own valid installation and empty database."""
    return load_demo(root, settings, monkeypatch, query, request, "examplebroker")


def give(root: Path, *files: Path) -> None:
    target = root / "data/imports"
    target.mkdir(parents=True, exist_ok=True)
    for number, file in enumerate(files):
        # A prefix keeps the order and tells the sample from the demo
        shutil.copyfile(file, target / f"{number:02}-{file.parent.name}-{file.name}")


def confirm(name: str, file_date: date) -> AsOfAnswer:
    return AsOfAnswer(NORDNET_AS_OF, AsOfSource.USER)


def run(loaded: LoadedSettings[Settings]) -> ImportSummary:
    return composition.run_import(loaded, confirm, FrozenClock(NOW))


def ledger(
    loaded: LoadedSettings[Settings], broker: str
) -> tuple[tuple[HoldingRow, ...], list[TransactionRow]]:
    with PostgresLedger(loaded.settings.database).unit_of_work() as session:
        account = session.account(broker)
        assert account is not None
        current = session.current_snapshot(account)
        assert current is not None
        rows = [t.row for t in session.transactions(account)]
        (snapshot,) = [s for s in session.snapshots(account) if s.id == current.id]
    return snapshot.holdings, rows


def positions(rows: list[TransactionRow], key: str) -> Counter[str]:
    """Units held from the transactions: purchases, sales and other unit changes,
    without a cancelled purchase and its reversal."""
    held: Counter[str] = Counter()
    for row in rows:
        if row.cancelled_on is not None or row.reversal or row.quantity is None:
            continue
        if row.type in (TransactionType.DIVIDEND, TransactionType.TAX_WITHHELD):
            continue  # the quantity is what the dividend was paid on
        name = getattr(row, key)
        assert name is not None
        held[name] += row.quantity  # type: ignore[assignment]
    return +held


def test_the_nordnet_demo_imports_without_errors_and_adds_up(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )

    summary = run(loaded)

    assert summary.succeeded
    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 3
    assert [o.reason for o in summary.outcomes] == [None] * 3
    counts = [(o.rows_new, o.rows_duplicate) for o in summary.outcomes]
    assert counts[:2] == [(10, 0), (8, 3)]  # the Nordnet exports overlap by a quarter

    holdings, transactions = ledger(loaded, "nordnet")
    assert len(transactions) == 18
    assert {h.isin: h.quantity for h in holdings} == positions(transactions, "isin")
    assert {h.isin: h.quantity for h in holdings} == {
        "DK0000000118": Decimal(40),
        "DK0000000126": Decimal(100),
        "US0000000119": Decimal(15),
        "IE0000000111": Decimal(30),
        "DK0000000134": Decimal(100),
        "DK0000000142": Decimal(100),
        "DK0000000159": Decimal(100),
        "DK0000000167": Decimal(80),
    }
    assert {h.currency for h in holdings} == {"DKK", "USD", "EUR"}
    cancelled = [t for t in transactions if t.cancelled_on is not None]
    assert len(cancelled) == 2
    assert len({t.pair_ref for t in cancelled}) == 1
    kinds = Counter(t.type for t in transactions)
    assert kinds[TransactionType.TAX_WITHHELD] == kinds[TransactionType.DIVIDEND] == 2
    assert kinds[TransactionType.DEPOSIT] == 2
    assert kinds[TransactionType.SELL] == 1


def test_examplebroker_samples_import_in_their_own_installation(
    root: Path, example_loaded: LoadedSettings[Settings]
) -> None:
    give(
        root,
        SAMPLES / "examplebroker/transactions.csv",
        SAMPLES / "examplebroker/holdings.csv",
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )

    summary = run(example_loaded)

    assert summary.succeeded
    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 4
    counts = [(o.rows_new, o.rows_duplicate) for o in summary.outcomes]
    # The sample has 11 rows; the demo repeats its first 9 by their fingerprint.
    assert counts[0] == (11, 0)
    assert counts[2] == (3, 9)
    holdings, transactions = ledger(example_loaded, "examplebroker")
    assert len(transactions) == 14
    # The sample's two SYND purchases (spec 011's ambiguous gap) are not in the demo's
    # holdings
    units = positions(transactions, "ticker")
    assert units.pop("SYND") == 12
    assert {h.ticker: h.quantity for h in holdings} == units
    assert {h.ticker: h.quantity for h in holdings} == {
        "SYNM": Decimal(25),
        "SYNB": Decimal(40),
    }
    # The sample's two identical purchases stay two rows
    keys = [t.dedup_key for t in transactions if t.type is TransactionType.BUY]
    assert len(keys) == len(set(keys)) == 5


def test_the_demo_holdings_name_markets_the_shipped_mapping_lists(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    give(root, DEMO / "nordnet/holdings.csv")

    summary = run(loaded)

    (outcome,) = summary.outcomes
    assert outcome.outcome is Outcome.IMPORTED
    assert [str(w) for w in outcome.warnings] == []


def test_every_demo_file_is_under_the_synthetic_fixtures() -> None:
    files = sorted(p.relative_to(DEMO).as_posix() for p in DEMO.rglob("*.csv"))

    assert files == [
        "examplebroker/holdings.csv",
        "examplebroker/transactions.csv",
        "nordnet/holdings.csv",
        "nordnet/transactions-2026-h1.csv",
        "nordnet/transactions-2026-q2-q3.csv",
    ]
    assert DEMO.parent.name == "synthetic"


def test_demo_profile_documents_nordnet_policy_cases_and_unmodified_defaults(
    root: Path,
) -> None:
    profile = (root / "config/profiles/demo.yaml").read_text(encoding="utf-8")

    for instrument in (
        "Shipping stock/core_stock",
        "Danish Index ETF",
        "Software stock/core_stock",
        "Europe ETF",
        "Sector ETF narrow/core",
        "Falling Stock stock/core_stock",
        "Opportunity One and Two stock/opportunity",
    ):
        assert instrument in profile
    assert "7% stock, no broad-ETF cap, 15% narrow ETF and" in profile
    assert "10% review drop, new_positions scope" in profile
    assert profile.count("broad/core") == 2


# SC-007: `status` on an empty database, and after importing the demo portfolio


def status(
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str]:
    """Run `status` as the user does, with these settings and three days later."""
    later = FrozenClock(datetime(2026, 10, 5, 9, tzinfo=UTC))
    monkeypatch.setattr(main_module, "load_settings", lambda: loaded)
    monkeypatch.setattr(main_module, "make_clock", lambda: later)
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "status"])
    capsys.readouterr()
    code = main_module.main()
    return code, capsys.readouterr().out


def test_status_on_an_empty_database(
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = status(loaded, monkeypatch, capsys)

    assert code == 0
    assert output.startswith("Imports\n  depot (Demo depot, regular)\n")
    assert "Portfolio valuation (base DKK, valued 2026-10-05;" in output
    assert "Current investment policy\n" in output
    assert output.endswith("  nothing to check\n")


def test_status_after_the_nordnet_demo_shows_the_account_and_kinds(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    assert run(loaded).succeeded

    # Imported at 11:00 in Copenhagen on 2 October; each kind shows its last file
    code, output = status(loaded, monkeypatch, capsys)
    imports, _, instruments = output.partition("Instruments\n")
    assert (code, imports) == (
        0,
        "Imports\n"
        "  depot (Demo depot, regular)\n"
        "    holdings      last 2026-10-02 11:00, 3 days ago, 8 new, 0 duplicate, "
        "snapshot as of 2026-09-30\n"
        "    transactions  last 2026-10-02 11:00, 3 days ago, 8 new, 3 duplicate\n",
    )
    # What the instruments section says about the demo is tested with its overrides
    assert instruments.startswith("  ")


def test_examplebroker_status_uses_its_own_installation(
    root: Path,
    example_loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(
        root,
        SAMPLES / "examplebroker/transactions.csv",
        SAMPLES / "examplebroker/holdings.csv",
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )
    assert run(example_loaded).succeeded

    code, output = status(example_loaded, monkeypatch, capsys)
    imports, _, _ = output.partition("Instruments\n")
    assert (code, imports) == (
        0,
        "Imports\n"
        "  pension (Demo, pension)\n"
        "    holdings      last 2026-10-02 11:00, 3 days ago, 2 new, 0 duplicate, "
        "snapshot as of 2026-06-30\n"
        "    transactions  last 2026-10-02 11:00, 3 days ago, 3 new, 9 duplicate\n",
    )


# SC-001, REQ-018: the demo and the samples resolve completely with the demo overrides


def test_the_nordnet_demo_resolves_with_no_gaps_or_unused_overrides(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    summary = run(loaded)
    assert summary.succeeded
    assert summary.instruments is not None
    code, output = status(loaded, monkeypatch, capsys)
    assert summary.instruments.unresolved == 0

    _, _, instruments = output.partition("Instruments\n")
    assert code == 0
    assert "Unresolved" not in instruments
    assert "No sleeve" not in instruments
    assert "ETF without etf_kind" not in instruments
    assert "Overrides that match nothing" not in instruments
    assert instruments.startswith("  8 held, 2 on the watchlist, 0 benchmarks")


def test_examplebroker_samples_resolve_in_their_own_installation(
    root: Path,
    example_loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(
        root,
        SAMPLES / "examplebroker/transactions.csv",
        SAMPLES / "examplebroker/holdings.csv",
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )
    summary = run(example_loaded)
    assert summary.succeeded
    assert summary.instruments is not None
    code, output = status(example_loaded, monkeypatch, capsys)
    assert summary.instruments.unresolved == 0

    _, _, instruments = output.partition("Instruments\n")
    assert code == 0
    assert "Unresolved" not in instruments
    assert "No sleeve" not in instruments
    assert "ETF without etf_kind" not in instruments
    assert "Overrides that match nothing" not in instruments
    assert instruments.startswith("  2 held, 0 on the watchlist, 0 benchmarks")


def test_the_nordnet_demo_alone_imports_with_nothing_held_back(
    root: Path, loaded: LoadedSettings[Settings]
) -> None:
    """Spec 011, SC-006: the demo has no ISIN gap, so no file of it is held."""
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )

    summary = run(loaded)

    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 3
    assert summary.count(Outcome.HELD) == 0
    assert all(o.isin_gaps == () for o in summary.outcomes)


def test_examplebroker_demo_alone_imports_with_nothing_held_back(
    root: Path, example_loaded: LoadedSettings[Settings]
) -> None:
    give(
        root,
        DEMO / "examplebroker/transactions.csv",
        DEMO / "examplebroker/holdings.csv",
    )

    summary = run(example_loaded)

    assert [o.outcome for o in summary.outcomes] == [Outcome.IMPORTED] * 2
    assert summary.count(Outcome.HELD) == 0
    assert all(o.isin_gaps == () for o in summary.outcomes)


def test_status_names_the_demo_profile_file_for_the_overrides(
    loaded: LoadedSettings[Settings],
) -> None:
    """The demo overrides come from the profile file, so that is the one to edit."""
    found = composition.read_status(loaded, FrozenClock(NOW)).instruments

    assert found is not None
    assert found.files.overrides == "config/profiles/demo.yaml"
