"""Risk end to end on the demo portfolio (spec 035, US5-AS1 and AS2; US3-AS7; SC-005):
`import` with recorded prices and rates, then `status`, `status --report` and one sale and
one purchase on the stored data.

Every name, price and rate is made up. The recordings have one close per instrument, so
the test adds a close on each of the sessions before it.
"""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.performance.risk import TradeEffect
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.market_data.calendars import (
    ExchangeCalendars,
)
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli import main as main_module
from tests.integration.conftest import Query
from tests.integration.market.test_market_data_import import (
    DEMO_FILES,
    NOW,
    import_demo,
    keys,  # noqa: F401  (made-up API keys)
)
from tests.support.demo_support import (
    give,
    loaded,  # noqa: F401  (a fixture of the demo tests)
)

SESSIONS = 8  # closes added before the recorded one
# Each added close as a share of the recorded one, newest first
STEPS = tuple(
    Decimal(each)
    for each in ("0.98", "1.01", "0.97", "1.02", "0.96", "1.00", "0.95", "0.99")
)


@pytest.fixture(autouse=True)
def short_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIR_ANALYTICS__MIN_HISTORY_DAYS", "4")


def add_prices(settings: LoadedSettings[Settings]) -> None:
    """A close on each of the sessions before the recorded one, for each holding."""
    store = PostgresMarketDataStore(settings.settings.database)
    instruments = PostgresValuationReader(settings.settings.database).instruments()
    markets = {info.id: identity.mic for identity, info in instruments.items()}
    calendars = ValuationConfig.from_settings(settings.settings).calendars
    exchanges = ExchangeCalendars()
    for target in store.target_inputs():
        if not target.held:
            continue
        number = target.instrument_id
        (source,) = target.as_of_by_source
        found = store.current_prices({number: source})[number]
        market = markets[number]
        assert market is not None
        sessions = exchanges.sessions_between(
            calendars[market],
            found.as_of - timedelta(days=30),
            found.as_of - timedelta(days=1),
        )
        days: list[date] = list(sessions)[-SESSIONS:]
        for day, step in zip(reversed(days), STEPS, strict=True):
            store.add_price(
                PricePoint(
                    instrument_id=number,
                    as_of=day,
                    close=found.close * step,
                    volume=None,
                    currency=found.currency,
                    adjusted=False,
                    source=found.source,
                    retrieved_at=NOW,
                    published_at=NOW,
                )
            )


def risk_of(output: str) -> str:
    return "Risk\n" + output.partition("\nRisk\n")[2]


def status(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *arguments: str,
) -> str:
    monkeypatch.setattr(main_module, "make_clock", lambda: FrozenClock(NOW))
    monkeypatch.setattr(
        "sys.argv", ["agentic-investment-research", "status", *arguments]
    )
    capsys.readouterr()
    assert main_module.main() == 0
    return capsys.readouterr().out


def row_counts(settings: LoadedSettings[Settings], query: Query) -> dict[str, object]:
    name = settings.settings.database.name
    tables = query(
        name,
        "select table_schema, table_name from information_schema.tables "
        "where table_type = 'BASE TABLE' "
        "and table_schema not in ('pg_catalog', 'information_schema')",
    )
    return {
        f"{schema}.{table}": query(name, f'select count(*) from "{schema}"."{table}"')
        for schema, table in tables
    }


def test_an_empty_database_has_nothing_to_measure(
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = status(monkeypatch, capsys)

    assert "\nRisk\n  Nothing to measure.\n" in output


def test_risk_and_simulations_on_the_demo_portfolio(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(root, *DEMO_FILES)
    import_demo(loaded)
    add_prices(loaded)

    shown = risk_of(status(monkeypatch, capsys))

    assert "Basis: today's holdings at today's weights" in shown
    assert "Portfolio   volatility " in shown
    assert "Correlations" in shown and "[1]" in shown
    (portfolio,) = [
        line for line in shown.splitlines() if line.startswith("  Portfolio ")
    ]
    assert "%" in portfolio
    # SC-005: the same stored data gives the same section, and the report has it
    assert risk_of(status(monkeypatch, capsys)) == shown
    status(monkeypatch, capsys, "--report")
    written = Path("data/reports/status.md").read_text(encoding="utf-8")
    assert "## Risk" in written and "Correlations" in written

    # US3-AS7: a sale and a purchase read the stored data and change nothing
    before = row_counts(loaded, query)
    instruments = PostgresValuationReader(loaded.settings.database).instruments()
    by_name = {info.name: identity for identity, info in instruments.items()}
    listing = by_name["Synthetic Shipping A/S"]
    sale = composition.simulate_sale_with_effect(
        loaded, listing, Decimal("0.5"), clock=FrozenClock(NOW)
    )
    purchase = composition.simulate_purchase_with_effect(
        loaded, listing, Amount(Decimal(1000), "DKK"), clock=FrozenClock(NOW)
    )

    assert sale.policy.after.results and purchase.policy.after.results
    assert isinstance(sale.effect, TradeEffect)
    assert isinstance(purchase.effect, TradeEffect)
    assert row_counts(loaded, query) == before
