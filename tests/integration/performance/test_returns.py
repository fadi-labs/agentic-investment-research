"""Returns end to end on the demo portfolio (spec 034, US5-AS1; SC-001, SC-002, SC-005):
`import` twice with recorded prices and rates, then `status` and `status --report`.

Every name, price and rate is made up. The recordings have one close per instrument, so
the test adds closes on the first day of the 1 month period and around its flows: the
dividend of 15 September and the purchases of 28 September. The expected figures are
worked out by hand from these and the demo exports.
"""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.interfaces.cli import main as main_module
from tests.integration.market.test_market_data_import import (
    DEMO_FILES,
    NOW,
    import_demo,
    keys,  # noqa: F401  (made-up API keys)
    replayed,
)
from tests.support.demo_support import (
    give,
    loaded,  # noqa: F401  (a fixture of the demo tests)
)

# The first day of the 1 month period, and the days that its flows need a value
START = date(2026, 9, 2)
FLOW_DAYS = (date(2026, 9, 14), date(2026, 9, 15), date(2026, 9, 25))
BOUGHT_ON = date(2026, 9, 28)  # four holdings were bought, at these closes
BOUGHT = {
    "DK0000000134": Decimal("200"),
    "DK0000000142": Decimal("100"),
    "DK0000000159": Decimal("100"),
    "DK0000000167": Decimal("100"),
}
PERIODS = ("1m", "3m", "ytd", "1y", "since_start")
# The demo sets no benchmark; here the Danish index ETF is the one of Copenhagen
BENCHMARKS = {
    "XCSE": {
        "name": "Synthetic Danish Index ETF",
        "isin": "DK0000000126",
        "exchange": "XCSE",
        "currency": "DKK",
        "type": "etf",
        "etf_kind": "broad",
    },
    "XNAS": None,
}


@pytest.fixture
def benchmark_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIR_MARKETS__BENCHMARK_PER_MARKET", json.dumps(BENCHMARKS))


def add_prices(settings: LoadedSettings[Settings], before: datetime) -> None:
    """Each close before the recorded one: 1 / 1.25 of it, and for the holdings bought
    on 28 September their purchase price from that day."""
    store = PostgresMarketDataStore(settings.settings.database)
    for target in store.target_inputs():
        if not target.held:
            continue
        number = target.instrument_id
        (source,) = target.as_of_by_source
        found = store.current_prices({number: source})[number]
        bought = BOUGHT.get(target.isin)
        closes = (
            {day: found.close / Decimal("1.25") for day in (START, *FLOW_DAYS)}
            if bought is None
            else {}
        )
        closes[BOUGHT_ON] = bought or found.close / Decimal("1.25")
        for day, close in closes.items():
            store.add_price(
                PricePoint(
                    instrument_id=number,
                    as_of=day,
                    close=close,
                    volume=None,
                    currency=found.currency,
                    adjusted=False,
                    source=found.source,
                    retrieved_at=before,
                    published_at=before,
                )
            )


def returns_of(output: str) -> str:
    # The risk section follows the returns (spec 035)
    return "Returns\n" + output.partition("\nReturns\n")[2].partition("\nRisk\n")[0]


def test_returns_of_the_demo_portfolio_after_two_imports(
    root: Path,
    benchmark_set: None,
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    give(root, *DEMO_FILES)
    first = import_demo(loaded)
    store = PostgresMarketDataStore(loaded.settings.database)
    fetches = store.history_fetches("frankfurter")
    transport = replayed()
    second = import_demo(loaded, transport)

    # SC-001: the history is fetched once, and the second update stores nothing
    assert first.market_data is not None and second.market_data is not None
    assert [
        (r.currency, r.years, r.failed) for r in first.market_data.rate_history
    ] == [
        ("USD", 2, False),
        ("EUR", 2, False),
    ]
    assert second.market_data.rate_history == ()
    assert len(transport.received) == 0
    assert store.history_fetches("frankfurter") == fetches

    add_prices(loaded, NOW)
    monkeypatch.setattr(main_module, "make_clock", lambda: FrozenClock(NOW))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "status"])
    capsys.readouterr()
    assert main_module.main() == 0
    output = capsys.readouterr().out
    shown = returns_of(output)

    # SC-002: a figure or a reason for the portfolio and each holding, every period
    lines = shown.splitlines()
    for period in PERIODS:
        assert any(line.startswith(f"  {period}  ") for line in lines)
    scopes = [line for line in lines if line.startswith("    ")]
    assert sum(line.startswith("    Portfolio ") for line in scopes) == len(PERIODS)
    assert all(
        "TWR " in line or "unavailable: " in line or line.startswith("      vs ")
        for line in scopes
    )
    # The 1 month figures, by hand. S: 47,270.79368 DKK; a dividend of 43.35 DKK out on
    # 15 September; 48,000 DKK bought on 28 September; E: 103,088.4921 DKK. The index
    # ETF went from 81.04 to 101.30, which is 25.00%
    first_period = shown.partition("\n  3m  ")[0]
    (portfolio,) = [
        line for line in first_period.splitlines() if line.startswith("    Portfolio ")
    ]
    assert "TWR 8.30%" in portfolio
    assert "XIRR 14.76% for the period" in portfolio
    (versus,) = [
        line
        for line in first_period.partition(portfolio)[2].splitlines()[1:2]
        if line.startswith("      vs ")
    ]
    assert "25.00%" in versus and "-16.70" in versus
    assert "fx_rate_missing" not in shown
    assert "Securities only, cash excluded." in shown
    # SC-001: no date that a period needs is without a rate
    assert "/DKK rate" not in shown

    # SC-005: the same stored data gives the same section, and the report has it
    assert main_module.main() == 0
    assert returns_of(capsys.readouterr().out) == shown
    monkeypatch.setattr(
        "sys.argv", ["agentic-investment-research", "status", "--report"]
    )
    assert main_module.main() == 0
    written = Path("data/reports/status.md").read_text(encoding="utf-8")
    assert "## Returns" in written
    for period in PERIODS:
        assert f"### {period}: " in written
