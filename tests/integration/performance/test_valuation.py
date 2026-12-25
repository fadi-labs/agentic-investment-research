"""The portfolio valuation on the synthetic demo portfolio (spec 016, US7 and SC-008).

Every instrument, price and rate here is made up. Most tests fetch them from the
recorded responses of `recordings/providers/demo/`, as `import` does, so the prices of
the foreign instruments are in USD and converted at the stored rate. `status` reads them
without fetching anything.
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import insert, select

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import FxRate, PricePoint
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.connection import connect
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.tables import (
    instrument_links,
    instruments,
    transactions,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli import main as main_module
from tests.integration.portfolio.test_demo_portfolio import (
    status,
)
from tests.integration.portfolio.test_reconciliation import example_imported, imported  # noqa: F401
from tests.support.demo_support import (
    NOW,
    confirm,
    export_only_xetra,  # noqa: F401  (a fixture)
)
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import RecordingSleeper

SECTION = "Portfolio valuation"
TODAY = date(2026, 10, 5)  # the day `status` runs on


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """A made-up API key: the replays check none, but a provider without one is skipped."""
    monkeypatch.setenv("AIR_PROVIDERS__EODHD_API_KEY", "made-up-eodhd-key")
    monkeypatch.setenv("AIR_PROVIDERS__MASSIVE_API_KEY", "made-up-massive-key")


@pytest.fixture
def fetched(imported: LoadedSettings[Settings]) -> LoadedSettings[Settings]:  # noqa: F811
    """The demo portfolio with the prices and rates of the recorded responses: the
    close of Thursday 2026-10-01 of the instruments with a provider, and the rates of
    that day. The others keep the `holdings_export` price of their snapshot."""
    summary = composition.run_update(
        imported,
        confirm,
        FrozenClock(NOW),
        transport=ReplayProviderTransport(PROVIDERS / "demo"),
        sleeper=RecordingSleeper(),
    )
    assert summary.market_data is not None and not summary.market_data_failed
    return imported


@pytest.fixture
def example_fetched(
    example_imported: LoadedSettings[Settings],  # noqa: F811
) -> LoadedSettings[Settings]:
    """The separate example-broker demo with its recorded prices and rates."""
    summary = composition.run_update(
        example_imported,
        confirm,
        FrozenClock(NOW),
        transport=ReplayProviderTransport(PROVIDERS / "demo"),
        sleeper=RecordingSleeper(),
    )
    assert summary.market_data is not None and not summary.market_data_failed
    return example_imported


def status_at(
    found: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    now: datetime,
) -> str:
    """`status` as the user runs it, at a moment, in the section of the valuation."""
    monkeypatch.setattr(main_module, "load_settings", lambda: found)
    monkeypatch.setattr(main_module, "make_clock", lambda: FrozenClock(now))
    monkeypatch.setattr("sys.argv", ["agentic-investment-research", "status"])
    capsys.readouterr()
    assert main_module.main() == 0
    return section_of(capsys.readouterr().out)


def moment(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def store_market_data(found: LoadedSettings[Settings], *, rates: bool = True) -> None:
    """A fresh close for every instrument in its trading currency, and rates."""
    database = found.settings.database
    store = PostgresMarketDataStore(database)
    infos = PostgresValuationReader(database).instruments()
    for number, (identity, info) in enumerate(
        sorted(infos.items(), key=lambda i: i[0].isin)
    ):
        store.add_price(
            PricePoint(
                instrument_id=info.id,
                as_of=TODAY,
                close=Decimal(100 + number),
                volume=None,
                # In the instrument's trading currency, so a USD or EUR holding is
                # converted at the stored rate (REQ-003)
                currency=identity.currency,
                adjusted=False,
                source="eodhd",
                retrieved_at=moment(TODAY),
                published_at=moment(TODAY, 16),
            )
        )
    if rates:
        for quote, value in (("USD", "6.5"), ("EUR", "7.46")):
            store.add_rate(
                FxRate(
                    base=quote,
                    quote="DKK",
                    as_of=TODAY,
                    rate=Decimal(value),
                    source="frankfurter",
                    retrieved_at=moment(TODAY),
                    published_at=moment(TODAY, 15),
                )
            )


def section_of(output: str) -> str:
    return output.partition(SECTION)[1] + output.partition(SECTION)[2]


def test_an_empty_database_says_nothing_to_value_and_succeeds(
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = status(loaded, monkeypatch, capsys)

    assert code == 0
    assert "  nothing to reconcile\n" + EMPTY in output
    policy = output.partition("Current investment policy\n")[2]
    assert policy.startswith("  Valued 2026-10-05; settings version 25; hash ")
    # Spec 034, US5-AS5: the returns follow the policy
    assert policy.endswith(
        "  nothing to check\nReturns\n  Nothing to measure yet.\nRisk\n  Nothing to measure.\n"
    )


EMPTY = (
    "Portfolio valuation (base DKK, valued 2026-10-05; not a tax calculation)\n"
    "  nothing to value\n"
)


def percentages(section: str, prefix: str) -> list[Decimal]:
    (line,) = [x for x in section.splitlines() if x.startswith(prefix)]
    return [Decimal(m) for m in re.findall(r"(-?\d+\.\d\d)%", line)]


def test_the_demo_portfolio_is_valued_with_weights_that_add_up_to_100(
    fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Friday morning: the close of Thursday is fresh
    section = status_at(fetched, monkeypatch, capsys, NOW)

    assert section.startswith(
        "Portfolio valuation (base DKK, valued 2026-10-02; not a tax calculation)\n"
    )
    assert "(8 holdings)" in section
    assert "the reconciliation flags 0 holdings" in section
    assert "  Cash (outside the portfolio value and the weights)\n" in section
    for prefix in (
        "  Exposure by currency",
        "  Exposure by sector",
        "  Exposure by geography",
        "  Exposure by instrument",
    ):
        assert sum(percentages(section, prefix)) == 100, prefix
    weights = [
        Decimal(m)
        for m in re.findall(r"^      value .* weight (\d+\.\d\d)%", section, re.M)
    ]
    assert len(weights) == 8 and sum(weights) == 100
    assert "-0.00" not in section


def test_status_groups_stored_listings_and_keeps_currency_exposure_per_listing(
    fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database = fetched.settings.database
    stored = PostgresValuationReader(database).instruments()
    source, source_info = next(
        (identity, info)
        for identity, info in stored.items()
        if info.name == "Synthetic Software Inc"
    )
    candidate = Identity(isin=source.isin, mic="XPAR", currency="EUR")
    now = moment(date(2026, 10, 1))

    with connect(
        database, database.name, database.connect_timeout_seconds
    ) as connection:
        with connection.begin():
            second_id = connection.execute(
                insert(instruments)
                .values(
                    isin=candidate.isin,
                    mic=candidate.mic,
                    currency=candidate.currency,
                    name="Synthetic Software Inc Paris listing",
                    ticker="SYNX",
                    type=source_info.reference.type,
                    etf_kind=source_info.reference.etf_kind,
                    sector=source_info.reference.sector,
                    country=source_info.reference.country,
                    tags=list(source_info.reference.tags),
                    isin_source="listing",
                    exchange_source="listing",
                    tracked_only=False,
                    on_watchlist=False,
                    sleeve=None,
                    sleeve_problem=None,
                    created_at=now,
                    updated_at=now,
                )
                .returning(instruments.c.id)
            ).scalar_one()
            source_transaction = (
                connection.execute(
                    select(transactions)
                    .join(
                        instrument_links,
                        instrument_links.c.transaction_id == transactions.c.id,
                    )
                    .where(
                        instrument_links.c.instrument_id == source_info.id,
                        transactions.c.type == "buy",
                        transactions.c.quantity > 0,
                        transactions.c.reversal.is_(False),
                    )
                    .order_by(transactions.c.id)
                    .limit(1)
                )
                .mappings()
                .one()
            )
            transaction_values = dict(source_transaction)
            transaction_values.pop("id")
            transaction_values["dedup_key"] += ":secondary-listing"
            second_transaction_id = connection.execute(
                insert(transactions)
                .values(**transaction_values)
                .returning(transactions.c.id)
            ).scalar_one()
            connection.execute(
                insert(instrument_links).values(
                    transaction_id=second_transaction_id,
                    instrument_id=second_id,
                    isin_source="listing",
                    exchange_source="listing",
                )
            )

    assert PostgresMarketDataStore(database).add_price(
        PricePoint(
            instrument_id=second_id,
            as_of=date(2026, 10, 1),
            close=Decimal(100),
            volume=None,
            currency=candidate.currency,
            adjusted=False,
            source="synthetic",
            retrieved_at=now,
            published_at=now,
        )
    )

    section = status_at(fetched, monkeypatch, capsys, NOW)
    instrument_line = next(
        line
        for line in section.splitlines()
        if line.startswith("  Exposure by instrument")
    )
    currency_line = next(
        line
        for line in section.splitlines()
        if line.startswith("  Exposure by currency")
    )
    holdings = [
        line
        for line in section.splitlines()
        if line.startswith('    "Synthetic Software Inc') and "  price " in line
    ]

    assert instrument_line.count("Synthetic Software Inc") == 1
    # Each listing has its own line among the holdings, and none under the exposure
    assert len(holdings) == 2
    assert f"[{source.isin} " not in section
    assert "EUR" in currency_line and source.currency in currency_line
    assert sum(percentages(section, "  Exposure by currency")) == 100


def test_a_provider_price_in_usd_is_converted_at_the_stored_rate(
    fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    section = status_at(fetched, monkeypatch, capsys, NOW)

    # 15 x 145.00 USD = 2,175.00 USD, and x 6.8123 = 14,816.7525 DKK, from the recordings
    assert (
        '    "Synthetic Software Inc"  15  price 145.00 USD (massive, 2026-10-01, fresh)'
        "  rate 6.8123 (frankfurter, 2026-10-01, fresh)\n"
        "      value 2,175.00 USD = 14,816.75 DKK  weight "
    ) in section
    # A DKK instrument has a provider price and no rate
    assert (
        '    "Synthetic Shipping A/S"  40  price 560.00 DKK (eodhd, 2026-10-01, fresh)\n'
    ) in section


def test_examplebroker_provider_price_uses_its_own_installation(
    example_fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    section = status_at(example_fetched, monkeypatch, capsys, NOW)

    # 20 x 88.40 USD = 1,768.00 USD, and x 6.8123 = 12,044.1464 DKK
    assert "      value 1,768.00 USD = 12,044.15 DKK  weight " in section


@pytest.mark.usefixtures("export_only_xetra")
def test_holdings_export_prices_are_labelled_and_stale_values_are_counted(
    fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fresh = status_at(fetched, monkeypatch, capsys, NOW)

    # The Europe ETF has no provider price: its one-session-old snapshot is still fresh
    # on Friday morning, within the configured maximum data age.
    assert "(holdings_export, 2026-09-30, fresh)" in fresh
    assert "  1 value is stale\n" not in fresh

    # Wednesday of the next week: three sessions have closed since the recorded close, so
    # every price and rate is past `max_data_age_trading_days` (1)
    later = status_at(
        fetched, monkeypatch, capsys, datetime(2026, 10, 8, 9, tzinfo=UTC)
    )

    stale = [x for x in later.splitlines() if x.endswith("  stale") and "weight" in x]
    assert len(stale) == 8
    assert "(eodhd, 2026-10-01, stale)" in later
    assert "rate 6.8123 (frankfurter, 2026-10-01, stale)" in later
    # The Nordnet-only demo has four stale holdings; FX rates are not counted separately.
    assert "  8 values are stale\n" in later


def test_examplebroker_snapshot_price_is_stale_in_its_own_installation(
    example_fetched: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fresh = status_at(example_fetched, monkeypatch, capsys, NOW)

    # The bond fund has no provider price: its snapshot price of June 30 is labelled
    assert "(holdings_export, 2026-06-30, stale)" in fresh
    assert "  1 value is stale\n" in fresh


def test_a_missing_rate_is_listed_to_fix_and_the_values_stay_unavailable(
    imported: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store_market_data(imported, rates=False)

    code, output = status(imported, monkeypatch, capsys)

    section = section_of(output)
    assert code == 0
    assert "unavailable (fx_rate_missing)" in section
    assert "incomplete: " in section
    to_fix = section.partition("  To fix\n")[2]
    assert '"Synthetic Software Inc"  fx_rate_missing\n' in to_fix
    assert "no USD/DKK rate on or before 2026-10-05; `import` fetches rates\n" in to_fix


def test_examplebroker_missing_rate_is_listed_in_its_own_installation(
    example_imported: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store_market_data(example_imported, rates=False)

    code, output = status(example_imported, monkeypatch, capsys)

    section = section_of(output)
    assert code == 0
    assert "unavailable (fx_rate_missing)" in section
    to_fix = section.partition("  To fix\n")[2]
    assert '"Synthetic Motors Inc"  fx_rate_missing\n' in to_fix
    assert "no USD/DKK rate on or before 2026-10-05; `import` fetches rates\n" in to_fix


def test_status_never_writes_a_price_or_a_rate(
    imported: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store_market_data(imported)
    reader = PostgresValuationReader(imported.settings.database)
    before = (
        reader.stored_prices([i.id for i in reader.instruments().values()], TODAY),
        reader.base_rates("DKK", TODAY),
    )

    status(imported, monkeypatch, capsys)
    status(imported, monkeypatch, capsys)

    assert (
        reader.stored_prices([i.id for i in reader.instruments().values()], TODAY),
        reader.base_rates("DKK", TODAY),
    ) == before
