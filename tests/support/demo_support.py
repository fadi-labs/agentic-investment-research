"""The helpers of the demo portfolio tests: the synthetic demo import into a throwaway
database, shared by `test_demo_portfolio.py` and `test_research_run_e2e.py` (spec 029,
research R10). Every account number, instrument and amount in it is made up. The example
broker's mapping comes from the fixtures, never from `config/`.
"""

import json
import shutil
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    ValuationConfig,
)
from agentic_investment_research.application.policy.policy import (
    investment_policy,
    recent_high_inputs,
)
from agentic_investment_research.application.portfolio.positions import (
    PositionsConfig,
    rebuild_accounts,
    today_in,
)
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.application.update.importing import (
    AsOfAnswer,
    ImportSummary,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluationInput,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    HoldingRow,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    assign_sleeve_fields,
)
from agentic_investment_research.domain.portfolio.portfolio import AsOfSource
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.ledger import PostgresLedger
from agentic_investment_research.infrastructure.database.policy import (
    PostgresPolicyReader,
)
from agentic_investment_research.infrastructure.database.positions import (
    PostgresPositionsReader,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.market_data.calendars import (
    ExchangeCalendars,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from agentic_investment_research.interfaces import composition
from tests.paths import TESTS
from tests.support.brokers import SAMPLES
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import RecordingSleeper

if TYPE_CHECKING:
    from tests.integration.conftest import Query

DEMO = TESTS / "fixtures/synthetic/demo"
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


@pytest.fixture
def export_only_xetra(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped route of Xetra, where the demo profile names EODHD: the Europe ETF is
    priced from the holdings export only. Ask for it before the settings are loaded."""
    monkeypatch.setenv("AIR_PROVIDERS__PRICES", "{routing: {XETR: [holdings_export]}}")


def load_demo(
    root: Path,
    settings: DatabaseSettings,
    template_database: str,
    monkeypatch: pytest.MonkeyPatch,
    query: "Query",
    request: pytest.FixtureRequest,
    broker: str,
) -> LoadedSettings[Settings]:
    """Load one broker and its matching account into a new empty demo database."""
    from tests.integration.portfolio.test_import import use  # noqa: PLC0415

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
    # Already migrated, so the start-up step below only checks it
    query("postgres", f"create database {name} template {template_database}")
    # A busy CI runner can take longer than the shipped limit to answer
    monkeypatch.setenv("AIR_DATABASE__CONNECT_TIMEOUT_SECONDS", "30")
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
    template_database: str,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
    query: "Query",
    request: pytest.FixtureRequest,
) -> LoadedSettings[Settings]:
    """The Nordnet demo in its own valid single-broker installation."""
    return load_demo(
        root, settings, template_database, monkeypatch, query, request, "nordnet"
    )


@pytest.fixture
def example_loaded(
    root: Path,
    settings: DatabaseSettings,
    template_database: str,
    monkeypatch: pytest.MonkeyPatch,
    restored_process: None,
    query: "Query",
    request: pytest.FixtureRequest,
) -> LoadedSettings[Settings]:
    """The example broker in its own valid installation and empty database."""
    return load_demo(
        root,
        settings,
        template_database,
        monkeypatch,
        query,
        request,
        "examplebroker",
    )


def give(root: Path, *files: Path) -> None:
    target = root / "data/imports"
    target.mkdir(parents=True, exist_ok=True)
    for number, file in enumerate(files):
        # A prefix keeps the order and tells the sample from the demo
        shutil.copyfile(file, target / f"{number:02}-{file.parent.name}-{file.name}")


def confirm(name: str, file_date: date) -> AsOfAnswer:
    return AsOfAnswer(NORDNET_AS_OF, AsOfSource.USER)


def run(loaded: LoadedSettings[Settings]) -> ImportSummary:
    return composition.run_update(loaded, confirm, FrozenClock(NOW))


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


@pytest.fixture
def imported_policy_demo(
    root: Path, loaded: LoadedSettings[Settings]
) -> LoadedSettings[Settings]:
    give(
        root,
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    summary = composition.run_update(
        loaded,
        confirm,
        FrozenClock(NOW),
        transport=ReplayProviderTransport(PROVIDERS / "demo"),
        sleeper=RecordingSleeper(),
    )
    assert summary.succeeded and summary.market_data is not None
    return loaded


def policy_inputs(
    loaded: LoadedSettings[Settings],
    now: datetime,
) -> tuple[PolicyEvaluationInput, dict[str, tuple[Identity, InstrumentInfo]]]:
    clock = FrozenClock(now)
    report = composition.read_status(loaded, clock)
    assert report.valuation is not None and report.valuation.valuation is not None
    valuation = report.valuation.valuation
    settings = loaded.settings
    positions_reader = PostgresPositionsReader(settings.database)
    positions_config = PositionsConfig.from_settings(settings)
    rebuilds = rebuild_accounts(
        positions_reader,
        settings.portfolio.accounts,
        loaded.broker_mappings,
        positions_config,
        today_in(clock, positions_config),
    )
    valuation_reader = PostgresValuationReader(settings.database)
    instruments = valuation_reader.instruments()
    references = {
        holding.instrument: holding.reference for holding in valuation.holdings
    }
    sleeves = {
        identity: assign_sleeve_fields(
            identity, info.reference, settings.portfolio.sleeve_rules
        ).sleeve
        for identity, info in instruments.items()
        if identity in references
    }
    open_lots = {
        identity: tuple(
            lot
            for account in rebuilds
            for lot in account.rebuilt.lots
            if lot.instrument == identity and lot.remaining_quantity > 0
        )
        for identity in references
    }
    states = tuple(
        state
        for account in rebuilds
        for state in account.rebuilt.positions_on(valuation.on)
    )
    policy = investment_policy(
        settings,
        effective_hash=settings_hash(settings, loaded.broker_mappings),
    )
    recent = recent_high_inputs(
        valuation,
        open_lots,
        sleeves,
        {identity: info.id for identity, info in instruments.items()},
        policy,
        PostgresPolicyReader(settings.database),
        ExchangeCalendars(),
        ValuationConfig.from_settings(settings),
    )
    return (
        PolicyEvaluationInput(
            on=valuation.on,
            base_currency=valuation.base,
            policy=policy,
            valuation=valuation,
            positions=states,
            reference_fields=references,
            sleeves=sleeves,
            recent_high_inputs=recent,
            open_lots=open_lots,
        ),
        {info.name: (identity, info) for identity, info in instruments.items()},
    )
