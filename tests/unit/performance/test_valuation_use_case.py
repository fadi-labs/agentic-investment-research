"""`valuation_status` on in-memory readers and a fake calendar (spec 016, T011 and T019).

Every instrument, quantity, price, rate and amount is made up. Nothing is read from a
database or fetched. The clock is frozen at Friday 2026-12-11, 12:00 UTC.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import (
    COST_IS_ZERO,
    COST_IS_ZERO_IN_BASE,
    COST_SETTLEMENT_IS_ZERO,
    COST_TRADING_IS_ZERO,
    InstrumentInfo,
    SnapshotPrice,
    ValuationConfig,
    ValuationStatus,
    valuation_status,
)
from agentic_investment_research.application.portfolio.positions import (
    PositionsConfig,
    SnapshotHoldings,
    rebuild_accounts,
)
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.market.market_data import (
    Freshness,
    FxRate,
    PricePoint,
)
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.income import StaleRate
from agentic_investment_research.domain.performance.valuation import HoldingValue
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import FakeCalendars
from tests.support.market_data_harness import CLOSES, NOW, settings_with
from tests.support.valuation_helpers import (
    PortfolioP,
    V,
    at,
    day,
    fx,
    make_portfolio_p,
)

DKK = "DKK"
D = day("2026-12-10")  # the snapshot date of the examples: Thursday
ACCOUNTS = [
    AccountSettings(id="depot", broker="nordnet", type="regular", label="Demo depot"),
]
# Lower-level valuation behavior remains general across accounts and brokers.
GENERAL_ACCOUNTS = [
    *ACCOUNTS,
    AccountSettings(
        id="pension", broker="examplebroker", type="pension", label="Pension"
    ),
]


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


@dataclass
class Memory:
    """Every port in memory. It records what it was asked for."""

    ledgers: Mapping[str, Sequence[LedgerEntry]]
    infos: Mapping[Identity, InstrumentInfo]
    prices: Sequence[PricePoint] = ()
    snapshots: Mapping[str, Sequence[SnapshotPrice]] = field(default_factory=dict)
    rates: Sequence[FxRate] = ()
    asked: list[str] = field(default_factory=list)

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        return tuple(self.ledgers.get(broker, ()))

    def current_holdings(self, broker: str) -> SnapshotHoldings | None:
        return None

    def instrument_names(self) -> Mapping[Identity, str]:
        return {i: x.name for i, x in self.infos.items() if x.name}

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        self.asked.append("instruments")
        return self.infos

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        self.asked.append("stored_prices")
        found: dict[int, list[PricePoint]] = {}
        for point in self.prices:
            if point.instrument_id in instrument_ids and point.as_of <= on:
                found.setdefault(point.instrument_id, []).append(point)
        # The newest date only, as the reader gives it
        return {
            key: tuple(p for p in points if p.as_of == max(q.as_of for q in points))
            for key, points in found.items()
        }

    def snapshot_prices(self, broker: str) -> tuple[SnapshotPrice, ...]:
        self.asked.append("snapshot_prices")
        return tuple(self.snapshots.get(broker, ()))

    def base_rates(self, base: str, on: date) -> tuple[FxRate, ...]:
        self.asked.append("base_rates")
        return tuple(r for r in self.rates if r.as_of <= on)


def infos_of(p: PortfolioP) -> dict[Identity, InstrumentInfo]:
    return {
        p.identities[name]: InstrumentInfo(
            id=number,
            name=p.fixture["instruments"][name]["name"],
            mic=p.identities[name].mic,
            reference=p.references[name],
        )
        for number, name in enumerate(("A", "B", "E"), start=1)
    }


def point(
    instrument_id: int,
    close: str,
    currency: str,
    as_of: str = "2026-12-11",
    source: str = "eodhd",
) -> PricePoint:
    return PricePoint(
        instrument_id=instrument_id,
        as_of=day(as_of),
        close=Decimal(close),
        volume=None,
        currency=currency,
        adjusted=False,
        source=source,
        retrieved_at=at(as_of),
        published_at=at(as_of, 16),
    )


def stored_of(p: PortfolioP) -> list[PricePoint]:
    ids = {name: n for n, name in enumerate(("A", "B", "E"), start=1)}
    return [
        point(ids[r["instrument"]], r["close"], r["currency"], r["as_of"], r["source"])
        for r in p.fixture["prices"]
    ]


def rates_of(p: PortfolioP) -> list[FxRate]:
    return [
        fx(r["base"], r["quote"], r["as_of"], r["rate"], r["source"])
        for r in p.fixture["rates"]
    ]


def world(p: PortfolioP, **changes: Any) -> Memory:
    base: dict[str, Any] = {
        "ledgers": {"nordnet": p.entries},
        "infos": infos_of(p),
        "prices": stored_of(p),
        "rates": rates_of(p),
    }
    return Memory(**{**base, **changes})


def status_of(
    documented: dict[str, dict[str, Any]],
    memory: Memory,
    *,
    now: datetime = NOW,
    flagged: int | None = 0,
    accounts: Sequence[AccountSettings] = ACCOUNTS,
    mappings: Sequence[str] = ("nordnet",),
    **edits: Any,
) -> ValuationStatus:
    settings = settings_with(documented, **edits)
    config = ValuationConfig.from_settings(settings)
    clock = Clock(now)
    rebuilds = rebuild_accounts(
        memory,
        accounts,
        [loaded_mapping(name) for name in mappings],
        PositionsConfig.from_settings(settings),
        clock.now().astimezone(config.zone).date(),
    )
    return valuation_status(
        rebuilds, memory, FakeCalendars(CLOSES), config, clock, flagged, "h" * 64
    )


def holding(found: ValuationStatus, p: PortfolioP, name: str) -> HoldingValue:
    assert found.valuation is not None
    wanted = p.identities[name]
    return next(h for h in found.valuation.holdings if h.instrument == wanted)


@pytest.fixture
def p() -> PortfolioP:
    return make_portfolio_p()


def test_the_config_reads_the_settings_as_values(
    documented: dict[str, dict[str, Any]],
) -> None:
    config = ValuationConfig.from_settings(settings_with(documented))

    assert config.base == DKK
    assert config.currencies == ("DKK", "USD", "EUR")
    assert (config.fx_source, config.fx_calendar) == ("frankfurter", "ECB")
    assert config.max_age == 1
    assert config.top_n == 5
    assert config.routing["XCSE"] == ("eodhd",)
    assert config.primary("XCSE") == "eodhd"
    assert config.primary("XNYS") == "massive"
    assert config.primary("XPAR") == "holdings_export"  # the fallback
    assert config.primary(None) == "holdings_export"
    assert config.calendars["ARCX"] == "XNYS"
    assert str(config.zone) == "Europe/Copenhagen"


def test_portfolio_p_is_valued_from_stored_prices_and_rates(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    found = status_of(documented, world(p))

    assert found.valuation is not None
    assert found.valuation.on == V
    assert found.valuation.portfolio.value == Amount(Decimal(12451), DKK)
    b = holding(found, p, "B")
    assert b.price == PriceUsed(Decimal(55), "USD", V, "eodhd", Freshness.FRESH)
    assert b.rate == RateUsed(
        "USD", V, "frankfurter", True, Decimal("6.50"), Freshness.FRESH
    )
    assert holding(found, p, "A").rate is None
    assert found.valuation.settings_hash == "h" * 64
    assert found.names[p.identities["A"]] == "Synthetic A"
    assert found.labels == {"depot": "Demo depot"}
    assert found.empty is False


def snapshot(p: PortfolioP, name: str, close: str, as_of: str, hour: int = 20,
             currency: str | None = None) -> SnapshotPrice:  # fmt: skip
    identity = p.identities[name]
    return SnapshotPrice(
        instrument=identity,
        close=Decimal(close),
        currency=currency or identity.currency,
        as_of=day(as_of),
        imported_at=at(as_of, hour),
    )


def without_prices(p: PortfolioP, *names: str) -> list[PricePoint]:
    ids = {"A": 1, "B": 2, "E": 3}
    gone = {ids[n] for n in names}
    return [x for x in stored_of(p) if x.instrument_id not in gone]


def test_us1_as3_a_snapshot_price_is_used_when_there_is_no_stored_price(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = world(
        p,
        prices=without_prices(p, "B"),
        snapshots={"nordnet": [snapshot(p, "B", "54", "2026-12-10")]},
    )

    found = status_of(documented, memory)

    b = holding(found, p, "B")
    assert b.price == PriceUsed(
        Decimal(54), "USD", D, "holdings_export", Freshness.FRESH
    )
    assert b.value_trading == Amount(Decimal(324), "USD")
    assert b.value_base == Amount(Decimal(2106), DKK)  # 324 x 6.50


def test_us1_as3_the_freshness_of_a_snapshot_price_comes_from_its_date(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # Dec 8 is a Tuesday: Wednesday and Thursday have closed since, which is 2 sessions
    memory = world(
        p,
        prices=without_prices(p, "B"),
        snapshots={"nordnet": [snapshot(p, "B", "54", "2026-12-08")]},
    )

    found = status_of(documented, memory)

    assert holding(found, p, "B").price.freshness is Freshness.STALE  # type: ignore[union-attr]
    assert holding(found, p, "B").stale
    assert found.valuation is not None and found.valuation.stale_values == 1


def test_a_snapshot_price_of_an_account_that_does_not_hold_it_is_not_used(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = world(
        p,
        prices=without_prices(p, "B"),
        snapshots={"examplebroker": [snapshot(p, "B", "54", "2026-12-10")]},
    )

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
    )

    assert holding(found, p, "B").price == Missing(ValuationReason.PRICE_MISSING)


def second_account_with_b(p: PortfolioP) -> list[LedgerEntry]:
    return [
        entry(
            "buy",
            "2026-02-01",
            "x1",
            instrument=p.identities["B"],
            quantity="4",
            price="50 USD",
            fees="0 DKK",
            amount="-1300 DKK",
            fx="6.5",
        )
    ]


def test_two_accounts_snapshot_prices_on_different_dates_give_the_newer(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = world(
        p,
        ledgers={"nordnet": p.entries, "examplebroker": second_account_with_b(p)},
        prices=without_prices(p, "B"),
        snapshots={
            "nordnet": [snapshot(p, "B", "54", "2026-12-09")],
            "examplebroker": [snapshot(p, "B", "56", "2026-12-10")],
        },
    )

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
    )

    b = holding(found, p, "B")
    assert b.price == PriceUsed(
        Decimal(56), "USD", D, "holdings_export", Freshness.FRESH
    )
    assert b.quantity == Decimal(10)  # 6 + 4, one holding
    assert [(s.account_id, s.quantity) for s in b.accounts] == [
        ("depot", Decimal(6)),
        ("pension", Decimal(4)),
    ]


def test_a_snapshot_price_in_another_currency_is_left_out(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = world(
        p,
        prices=without_prices(p, "B"),
        snapshots={"nordnet": [snapshot(p, "B", "54", "2026-12-10", currency="EUR")]},
    )

    found = status_of(documented, memory)

    assert holding(found, p, "B").price == Missing(ValuationReason.PRICE_MISSING)


def test_a_stored_price_dated_after_today_is_not_used(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    future = point(2, "99", "USD", "2026-12-12")
    memory = world(p, prices=[*without_prices(p, "B"), future])

    found = status_of(documented, memory)

    assert holding(found, p, "B").price == Missing(ValuationReason.PRICE_MISSING)


def test_a_past_instrument_with_no_exchange_is_stale(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    past = Identity(isin=p.identities["A"].isin, mic=None, currency=DKK)
    rows = [
        entry(
            "buy",
            "2026-01-05",
            "q1",
            instrument=past,
            quantity="10",
            price="100 DKK",
            fees="0 DKK",
            amount="-1000 DKK",
        )
    ]
    memory = Memory(
        ledgers={"nordnet": rows},
        infos={past: InstrumentInfo(9, "Past", None, ReferenceFields())},
        prices=[point(9, "120", DKK)],
        rates=rates_of(p),
    )

    found = status_of(documented, memory)

    assert found.valuation is not None
    (only,) = found.valuation.holdings
    assert only.price.freshness is Freshness.STALE  # type: ignore[union-attr]
    assert only.stale and only.value_base == Amount(Decimal(1200), DKK)


def test_a_missing_rate_gives_the_trading_value_only_and_a_currency_that_is_not_configured(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    only_usd = [r for r in rates_of(p) if r.base == "USD"]

    found = status_of(documented, world(p, rates=only_usd))

    e = holding(found, p, "E")
    assert e.rate == Missing(ValuationReason.FX_RATE_MISSING)
    assert e.value_trading == Amount(Decimal(1100), "EUR")
    assert e.value_base == Missing(ValuationReason.FX_RATE_MISSING)

    narrow = status_of(documented, world(p), portfolio__currencies=["DKK", "USD"])
    assert holding(narrow, p, "E").rate == Missing(
        ValuationReason.CURRENCY_NOT_CONFIGURED
    )


def test_us7_as2_cash_per_account_and_currency_is_converted_at_todays_rate(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    deposits = [
        entry("deposit", "2026-02-01", "c1", amount="100 USD"),
        entry("withdrawal", "2026-02-02", "c2", amount="-10 USD"),
    ]
    memory = world(p, ledgers={"nordnet": p.entries, "examplebroker": deposits})

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
    )

    assert found.valuation is not None
    lines = {(c.account_id, c.balance.currency): c for c in found.valuation.cash}
    assert lines[("depot", DKK)].balance == Amount(Decimal("-10710.25"), DKK)
    assert lines[("depot", DKK)].rate is None
    usd = lines[("pension", "USD")]
    assert usd.balance == Amount(Decimal(90), "USD")
    assert usd.value_base == Amount(Decimal(585), DKK)  # 90 x 6.50
    assert usd.rate == RateUsed(
        "USD", V, "frankfurter", True, Decimal("6.50"), Freshness.FRESH
    )
    assert found.valuation.portfolio.value == Amount(Decimal(12451), DKK)


def test_cash_without_a_rate_is_unavailable(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    deposits = [entry("deposit", "2026-02-01", "c1", amount="100 SEK")]
    memory = world(p, ledgers={"nordnet": p.entries, "examplebroker": deposits})

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
        portfolio__currencies=["DKK", "USD", "EUR", "SEK"],
    )

    assert found.valuation is not None
    (sek,) = [c for c in found.valuation.cash if c.balance.currency == "SEK"]
    assert sek.value_base == Missing(ValuationReason.FX_RATE_MISSING)


def test_a_balance_of_zero_is_not_a_cash_line(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    rows = [
        entry("deposit", "2026-02-01", "c1", amount="100 USD"),
        entry("withdrawal", "2026-02-02", "c2", amount="-100 USD"),
    ]
    memory = world(p, ledgers={"nordnet": p.entries, "examplebroker": rows})

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
    )

    assert found.valuation is not None
    assert [c.balance.currency for c in found.valuation.cash] == [DKK]


def test_top_n_and_the_base_currency_come_from_the_settings(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    default = status_of(documented, world(p))
    two = status_of(documented, world(p), analytics__concentration__top_n=2)

    assert default.valuation is not None and two.valuation is not None
    assert not isinstance(default.valuation.concentration, Missing)
    assert not isinstance(two.valuation.concentration, Missing)
    assert (
        default.valuation.concentration.n,
        default.valuation.concentration.covered,
    ) == (5, 3)
    assert (two.valuation.concentration.n, two.valuation.concentration.covered) == (
        2,
        2,
    )
    assert two.valuation.base == DKK


def test_the_cost_basis_method_of_the_settings_decides_the_costs(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    average = status_of(documented, world(p))
    fifo = status_of(documented, world(p), analytics__cost_basis_method="fifo")

    # R1: the cost of the remaining 15 of A is 1,693.50 on average and 1,743.50 by FIFO
    assert holding(average, p, "A").cost_base == Amount(Decimal("1693.5"), DKK)
    assert holding(fifo, p, "A").cost_base == Amount(Decimal("1743.5"), DKK)


def test_the_income_of_the_ledger_is_valued_with_the_rate_of_each_trade_date(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    foreign = [
        entry(
            "dividend",
            "2026-03-10",
            "d9",
            instrument=p.identities["B"],
            amount="30 USD",
        )
    ]
    rates = [
        fx("USD", "DKK", "2026-03-09", "6.40"),  # one session before: fresh at the date
        *rates_of(p),
    ]
    memory = world(p, ledgers={"nordnet": [*p.entries, *foreign]}, rates=rates)

    found = status_of(documented, memory)

    assert found.valuation is not None
    b = next(
        line
        for line in found.valuation.income.lines
        if line.instrument == p.identities["B"]
    )
    # 195 DKK on d1, and 30 USD at 6.40 = 192 on d9
    assert b.dividends.amount == Amount(Decimal(387), DKK)
    assert b.dividends.coverage.stale == 0


def test_a_trade_date_rate_is_judged_at_the_end_of_that_date(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    foreign = [
        entry(
            "dividend",
            "2026-03-10",
            "d9",
            instrument=p.identities["B"],
            amount="30 USD",
        )
    ]
    # The rate is from 2026-03-02: Mar 3 to Mar 10 have closed on the ECB calendar by
    # the end of the dividend's date, so it is stale then, though fresh when it was set
    rates = [fx("USD", "DKK", "2026-03-02", "6.40"), *rates_of(p)]
    memory = world(p, ledgers={"nordnet": [*p.entries, *foreign]}, rates=rates)

    found = status_of(documented, memory)

    assert found.valuation is not None
    b = next(
        line
        for line in found.valuation.income.lines
        if line.instrument == p.identities["B"]
    )
    assert b.dividends.coverage.stale == 1
    # The line names the rate that made it stale (US7-AS4)
    assert b.stale_rates == (StaleRate("USD", date(2026, 3, 2)),)
    # The valuation date's rate for B is fresh: only the income is stale
    assert holding(found, p, "B").stale is False
    assert found.valuation.stale_values == 1


def test_a_rate_from_the_dividends_own_date_stays_fresh_for_good(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    foreign = [
        entry(
            "dividend",
            "2026-03-10",
            "d9",
            instrument=p.identities["B"],
            amount="30 USD",
        )
    ]
    rates = [fx("USD", "DKK", "2026-03-10", "6.40"), *rates_of(p)]
    memory = world(p, ledgers={"nordnet": [*p.entries, *foreign]}, rates=rates)

    found = status_of(documented, memory)

    assert found.valuation is not None
    assert found.valuation.stale_values == 0


def test_status_reads_each_port_once_and_never_more_than_it_needs(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = world(p)

    status_of(documented, memory)

    assert memory.asked.count("instruments") == 1
    assert memory.asked.count("stored_prices") == 1
    assert memory.asked.count("base_rates") == 1
    assert memory.asked.count("snapshot_prices") == 1  # one account


# T019: the to-fix items, the reconciliation note, empty and the counts (US7)


def fix_of(
    found: ValuationStatus,
) -> list[tuple[str, str | None, str | None, str | None]]:
    return [
        (
            i.reason.value,
            i.name,
            i.detail,
            None if i.instrument is None else i.instrument.isin,
        )
        for i in found.to_fix
    ]


def test_us7_as5_a_missing_price_names_the_routed_source_of_its_market(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    found = status_of(documented, world(p, prices=without_prices(p, "B", "A")))

    assert fix_of(found) == [
        ("price_missing", "Synthetic A", "eodhd", p.identities["A"].isin),
        ("price_missing", "Synthetic B", "massive", p.identities["B"].isin),
    ]


def test_a_market_without_a_routed_source_names_the_fallback(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # E trades on XETR, which this test does not route (the shipped default does)
    prices = documented["providers"]["prices"]
    unrouted = {
        **documented,
        "providers": {
            **documented["providers"],
            "prices": {
                **prices,
                "routing": {**prices["routing"], "XETR": ["holdings_export"]},
            },
        },
    }
    found = status_of(unrouted, world(p, prices=without_prices(p, "E")))

    assert fix_of(found) == [
        ("price_missing", "Synthetic E", "holdings_export", p.identities["E"].isin)
    ]


def test_us7_as5_a_missing_rate_names_the_pair(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    only_eur = [r for r in rates_of(p) if r.base == "EUR"]

    found = status_of(documented, world(p, rates=only_eur))

    assert fix_of(found) == [
        ("fx_rate_missing", "Synthetic B", "USD/DKK", p.identities["B"].isin)
    ]


def test_a_currency_that_is_not_configured_names_the_currency(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    found = status_of(documented, world(p), portfolio__currencies=["DKK", "USD"])

    assert fix_of(found) == [
        ("currency_not_configured", "Synthetic E", "EUR", p.identities["E"].isin)
    ]


def test_us7_as5_an_unavailable_cost_gives_the_rebuilds_reason(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # A transfer in of shares brings no cost: cost_unknown
    rows = [
        *p.entries,
        entry(
            "transfer_in",
            "2026-03-05",
            "t9",
            instrument=p.identities["B"],
            quantity="2",
        ),
    ]

    found = status_of(documented, world(p, ledgers={"nordnet": rows}))

    assert fix_of(found) == [
        ("cost_unavailable", "Synthetic B", "cost_unknown", p.identities["B"].isin)
    ]


def test_a_foreign_holding_with_a_known_cost_of_zero_is_listed_with_no_rebuild_reason(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # Shares received free of charge: the cost is known, and it is 0 USD and 0 DKK
    free = [
        entry(
            "buy", "2026-01-12", "g1", instrument=p.identities["B"], quantity="6",
            price="0 USD", amount="0 DKK",
        ),
    ]  # fmt: skip
    ledger = [e for e in p.entries if e.instrument != p.identities["B"]] + free

    found = status_of(documented, world(p, ledgers={"nordnet": ledger}))

    b = holding(found, p, "B")
    assert b.cost_trading == Amount(Decimal(0), "USD")  # known, not unavailable
    assert b.unrealised == Amount(Decimal("2145"), DKK)  # the whole value is the gain
    # Only the split needs a purchase rate. The cost is not unknown, so the item has no
    # rebuild reason to give
    assert [(i.reason.value, i.name, i.detail) for i in found.to_fix] == [
        ("cost_unavailable", "Synthetic B", COST_IS_ZERO)
    ]


def test_an_income_amount_without_a_trade_date_rate_is_its_own_item_after_the_holdings(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # E has the valuation date's EUR rate (its holding is valued), but no EUR rate is
    # stored on or before the dates of two dividends: one item, naming the oldest date
    early = [
        entry(
            "dividend", "2026-01-10", "d8", instrument=p.identities["E"], amount="5 EUR"
        ),
        entry(
            "dividend", "2026-01-05", "d7", instrument=p.identities["E"], amount="4 EUR"
        ),
    ]
    memory = world(p, ledgers={"nordnet": [*p.entries, *early]})

    found = status_of(documented, memory)

    assert found.valuation is not None
    assert holding(found, p, "E").value_base == Amount(Decimal(8206), DKK)
    (item,) = found.to_fix  # no false fx item on the holding
    assert (item.reason, item.name, item.detail) == (
        ValuationReason.FX_RATE_MISSING,
        "Synthetic E",
        "EUR/DKK",
    )
    assert item.income_since == date(2026, 1, 5)


def test_an_income_item_follows_the_holding_items_of_the_same_pair(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    early = [
        entry(
            "dividend", "2026-01-10", "d8", instrument=p.identities["E"], amount="5 EUR"
        )
    ]
    only_usd = [r for r in rates_of(p) if r.base == "USD"]
    memory = world(p, ledgers={"nordnet": [*p.entries, *early]}, rates=only_usd)

    found = status_of(documented, memory)

    # The dividend's EUR cash has no rate either (the first item). The holding and the
    # income are two items, the holding first
    assert [(i.reason.value, i.name, i.income_since) for i in found.to_fix] == [
        ("fx_rate_missing", None, None),
        ("fx_rate_missing", "Synthetic E", None),
        ("fx_rate_missing", "Synthetic E", date(2026, 1, 10)),
    ]


def _zero_cost_detail(
    p: PortfolioP,
    documented: dict[str, dict[str, Any]],
    key: str,
    price: str,
    amount: str,
) -> list[tuple[str, str | None, str | None]]:
    free = [
        entry(
            "buy", "2026-01-12", "g1", instrument=p.identities[key], quantity="6",
            price=price, amount=amount,
        ),
    ]  # fmt: skip
    ledger = [e for e in p.entries if e.instrument != p.identities[key]] + free
    found = status_of(documented, world(p, ledgers={"nordnet": ledger}))
    return [(i.reason.value, i.name, i.detail) for i in found.to_fix]


def test_a_trading_cost_of_zero_alone_names_only_the_trading_cost(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    items = _zero_cost_detail(p, documented, "B", "0 USD", "500 DKK")

    assert items == [("cost_unavailable", "Synthetic B", COST_TRADING_IS_ZERO)]


def test_a_settlement_cost_of_zero_alone_names_only_the_settlement_cost(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    items = _zero_cost_detail(p, documented, "B", "10 USD", "0 DKK")

    assert items == [("cost_unavailable", "Synthetic B", COST_SETTLEMENT_IS_ZERO)]


def test_both_costs_of_zero_name_the_cost(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    items = _zero_cost_detail(p, documented, "B", "0 USD", "0 DKK")

    assert items == [("cost_unavailable", "Synthetic B", COST_IS_ZERO)]


def test_a_holding_item_comes_before_an_income_item_of_an_earlier_name(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # A (earlier name) has only an income amount without a rate at its trade date; E
    # (later name) has a holding without the valuation date's rate
    early = [
        entry(
            "dividend", "2026-01-10", "d8", instrument=p.identities["A"], amount="5 EUR"
        )
    ]
    only_usd = [r for r in rates_of(p) if r.base == "USD"]
    memory = world(p, ledgers={"nordnet": [*p.entries, *early]}, rates=only_usd)

    found = status_of(documented, memory)

    fx = [
        (i.name, i.income_since is not None)
        for i in found.to_fix
        if i.name in ("Synthetic A", "Synthetic E")
    ]
    assert fx == [("Synthetic E", False), ("Synthetic A", True)]


def test_a_cost_of_zero_in_the_base_currency_is_listed_with_the_marker(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    free = [
        entry(
            "buy", "2026-01-12", "g1", instrument=p.identities["A"], quantity="20",
            price="0 DKK", amount="0 DKK",
        ),
    ]  # fmt: skip
    ledger = [e for e in p.entries if e.instrument != p.identities["A"]] + free

    found = status_of(documented, world(p, ledgers={"nordnet": ledger}))

    a = holding(found, p, "A")
    assert a.unrealised_pct == Missing(ValuationReason.COST_UNAVAILABLE)
    assert [(i.reason.value, i.name, i.detail) for i in found.to_fix] == [
        ("cost_unavailable", "Synthetic A", COST_IS_ZERO_IN_BASE)
    ]


def test_there_is_one_item_per_holding_and_reason_in_the_order_of_the_reasons(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # B has no price (and so no value, no unrealised return and no effects: one item),
    # and E has no rate (two figures with the same reason: one item)
    only_usd = [r for r in rates_of(p) if r.base == "USD"]
    memory = world(p, prices=without_prices(p, "B"), rates=only_usd)

    found = status_of(documented, memory)

    assert [(i.reason.value, i.name) for i in found.to_fix] == [
        ("price_missing", "Synthetic B"),
        ("fx_rate_missing", "Synthetic E"),
    ]


def test_an_unavailable_cash_balance_is_listed_without_a_holding(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    deposits = [entry("deposit", "2026-02-01", "c1", amount="100 SEK")]
    memory = world(p, ledgers={"nordnet": p.entries, "examplebroker": deposits})

    found = status_of(
        documented,
        memory,
        accounts=GENERAL_ACCOUNTS,
        mappings=("nordnet", "examplebroker"),
        portfolio__currencies=["DKK", "USD", "EUR", "SEK"],
    )

    assert [(i.reason.value, i.instrument, i.name, i.detail) for i in found.to_fix] == [
        ("fx_rate_missing", None, None, "SEK/DKK")
    ]


def test_nothing_unavailable_has_nothing_to_fix(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    assert status_of(documented, world(p)).to_fix == ()


def test_us7_as6_the_flagged_count_is_passed_through(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    assert status_of(documented, world(p), flagged=2).reconciliation_flagged == 2
    assert status_of(documented, world(p), flagged=0).reconciliation_flagged == 0
    assert status_of(documented, world(p), flagged=None).reconciliation_flagged is None


def test_us7_as7_no_position_and_no_cash_is_empty(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    found = status_of(documented, Memory(ledgers={}, infos={}))

    assert found.empty is True
    assert found.failed is False
    assert found.valuation is not None
    assert found.valuation.holdings == () and found.to_fix == ()
    assert found.counts == {"accounts": 1, "holdings": 0, "unavailable": 0, "stale": 0}


def test_us7_as7_every_position_sold_is_empty_and_keeps_its_income(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    a = p.identities["A"]
    sold = [
        entry(
            "buy", "2026-01-05", "b1", instrument=a, quantity="10",
            price="100 DKK", amount="-1000 DKK",
        ),
        entry(
            "sell", "2026-02-02", "s1", instrument=a, quantity="-10",
            price="120 DKK", amount="1200 DKK",
        ),
        entry("withdrawal", "2026-02-03", "w1", amount="-200 DKK"),  # no cash left
    ]  # fmt: skip

    found = status_of(documented, world(p, ledgers={"nordnet": sold}))

    # Nothing is held, yet the realised return of the closed position is there to show
    assert found.empty is True
    assert found.valuation is not None
    assert found.valuation.holdings == ()
    (line,) = found.valuation.income.lines
    assert line.instrument == a
    assert line.realised.amount == Amount(Decimal(200), DKK)


def test_no_enabled_account_is_empty_and_has_no_accounts(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    found = status_of(documented, world(p), mappings=())

    assert found.empty is True
    assert found.counts["accounts"] == 0


def test_cash_alone_is_not_empty(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    memory = Memory(
        ledgers={"nordnet": [entry("deposit", "2026-02-01", "c1", amount="100 DKK")]},
        infos={},
    )

    found = status_of(documented, memory)

    assert found.empty is False
    assert found.valuation is not None and len(found.valuation.cash) == 1


def test_us7_as4_the_counts_are_accounts_holdings_unavailable_and_stale(
    p: PortfolioP, documented: dict[str, dict[str, Any]]
) -> None:
    # E is stale (a price of Dec 8, two sessions on), and B has no price
    old = point(3, "110", "EUR", "2026-12-08")
    prices = [*without_prices(p, "B", "E"), old]

    found = status_of(documented, world(p, prices=prices))

    assert found.valuation is not None
    assert found.valuation.stale_values == 1
    assert found.counts == {
        "accounts": 1,
        "holdings": 3,
        "unavailable": len(found.valuation.unavailable),
        "stale": 1,
    }
    assert found.counts["unavailable"] >= 1
