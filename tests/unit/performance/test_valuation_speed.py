"""Valuing 100 holdings over 3 accounts from 5,000 rows is fast (spec 016, SC-010).

A timing test: it is skipped unless asked for with `-m slow`. Every instrument, quantity,
price and amount is made up.
"""

import time
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    ValuationConfig,
    valuation_status,
)
from agentic_investment_research.application.portfolio.positions import (
    PositionsConfig,
    rebuild_accounts,
)
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import FakeCalendars
from tests.support.market_data_harness import CLOSES, NOW, make_isin, settings_with
from tests.support.valuation_helpers import make_portfolio_p
from tests.unit.performance.test_valuation_use_case import (
    ACCOUNTS,
    Clock,
    Memory,
    point,
    rates_of,
)

HOLDINGS = 100  # not a setting: the size SC-010 names
ROWS = 5_000  # not a setting: the size SC-010 names
LIMIT_SECONDS = 3  # not a setting: the limit SC-010 names
BROKERS = ("nordnet", "examplebroker", "thirdbroker")


def ledgers() -> dict[str, list[LedgerEntry]]:
    """100 instruments in DKK, USD and EUR, bought and sold over 3 accounts: 5,000 rows
    in all, with every instrument held at the end."""
    found: dict[str, list[LedgerEntry]] = {broker: [] for broker in BROKERS}
    per_instrument = ROWS // HOLDINGS
    for number in range(HOLDINGS):
        identity = identities()[number]
        ccy = identity.currency
        for row in range(per_instrument):
            broker = BROKERS[(number + row) % 3]
            when = date(2025, 1, 2) + timedelta(days=row * 3)
            sell = row % 4 == 3
            quantity = Decimal(row % 7 + 1)
            fx = None if ccy == "DKK" else "6.5"
            kind = "sell" if sell and row > 3 else "buy"
            signed = -quantity if kind == "sell" else quantity
            amount = quantity * Decimal(100) * (Decimal("6.5") if fx else 1)
            found[broker].append(
                entry(
                    kind,
                    when,
                    f"k{number}-{row}",
                    instrument=identity,
                    quantity=str(signed),
                    price=f"100 {ccy}",
                    fees="0 DKK",
                    amount=f"{amount if kind == 'sell' else -amount} DKK",
                    fx=fx,
                )
            )
    return found


_IDENTITIES: list[Identity] = []


def identities() -> list[Identity]:
    if not _IDENTITIES:
        currencies = ("DKK", "USD", "EUR")
        _IDENTITIES.extend(
            Identity(
                isin=make_isin(f"DK{n:09d}"),
                mic="XCSE",
                currency=currencies[n % 3],
            )
            for n in range(HOLDINGS)
        )
    return _IDENTITIES


@pytest.mark.slow
def test_a_hundred_holdings_over_three_accounts_are_valued_in_under_three_seconds(
    documented: dict[str, dict[str, Any]],
) -> None:
    rows = ledgers()
    assert sum(len(v) for v in rows.values()) == ROWS
    infos = {
        identity: InstrumentInfo(n + 1, f"Synthetic {n}", "XCSE", ReferenceFields())
        for n, identity in enumerate(identities())
    }
    prices: list[PricePoint] = [
        point(n + 1, "101", identity.currency)
        for n, identity in enumerate(identities())
    ]
    memory = Memory(
        ledgers=rows, infos=infos, prices=prices, rates=rates_of(make_portfolio_p())
    )
    settings = settings_with(documented)
    config = ValuationConfig.from_settings(settings)
    accounts = [
        *ACCOUNTS,
        ACCOUNTS[0].model_copy(update={"id": "third", "broker": "thirdbroker"}),
    ]
    first = loaded_mapping("nordnet")
    mappings = [
        first,
        replace(first, broker="thirdbroker"),
        replace(first, broker="examplebroker"),
    ]

    started = time.perf_counter()
    rebuilds = rebuild_accounts(
        memory,
        accounts,
        mappings,
        PositionsConfig.from_settings(settings),
        NOW.date(),
    )
    found = valuation_status(
        rebuilds, memory, FakeCalendars(CLOSES), config, Clock(), 0, "h" * 64
    )
    elapsed = time.perf_counter() - started

    assert elapsed < LIMIT_SECONDS
    assert found.valuation is not None
    assert len(found.valuation.holdings) == HOLDINGS
