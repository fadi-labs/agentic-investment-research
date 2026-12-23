"""Migration 0011 and the rate history of the market data store (spec 034, T004).

The rates are made up.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from psycopg import errors

from agentic_investment_research.application.market_data import HistoryFetch
from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from tests.integration.conftest import Query
from tests.integration.test_ledger import (
    account,
    connected,
    import_file,
    insert,
    transaction,
)
from tests.integration.test_valuation_reader import moment, rate

FIRST = date(2025, 1, 2)
SECOND = date(2025, 1, 3)


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def fetched(**changes: Any) -> HistoryFetch:
    values: dict[str, Any] = {
        "base": "USD",
        "quote": "DKK",
        "source": "frankfurter",
        "year": 2025,
        "last_as_of": SECOND,
        "complete": True,
        "fetched_at": moment(date(2026, 1, 5)),
    }
    return HistoryFetch(**{**values, **changes})


def test_an_answer_stores_its_rates_and_its_row_and_no_rate_twice(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresMarketDataStore(migrated)
    store.add_rate(rate("USD", "DKK", SECOND, "7.2"))
    rates = [rate("USD", "DKK", FIRST, "7.1"), rate("USD", "DKK", SECOND, "7.2")]

    assert store.add_rate_history(rates, fetched()) == 1
    assert store.add_rate_history(rates, fetched(complete=False)) == 0

    assert store.history_fetches("frankfurter") == (
        fetched(),
        fetched(complete=False),
    )
    assert store.history_fetches("other") == ()
    assert query(migrated.name, "select as_of, rate from fx_rates order by as_of") == [
        (FIRST, Decimal("7.1")),
        (SECOND, Decimal("7.2")),
    ]
    stored = query(
        migrated.name,
        "select source, published_at, retrieved_at from fx_rates where as_of = "
        "date '2025-01-02'",
    )
    assert stored == [("frankfurter", rates[0].published_at, rates[0].retrieved_at)]


def test_a_refused_row_stores_nothing_of_the_answer(
    migrated: DatabaseSettings, query: Query
) -> None:
    store = PostgresMarketDataStore(migrated)

    with pytest.raises(Exception, match="two_currencies"):
        store.add_rate_history([rate("USD", "DKK", FIRST, "7.1")], fetched(base="DKK"))

    assert query(migrated.name, "select count(*) from fx_rates") == [(0,)]


@pytest.mark.parametrize(
    "statement",
    [
        "update fx_history_fetches set complete = false",
        "delete from fx_history_fetches",
        "truncate fx_history_fetches",
    ],
)
def test_the_fetch_rows_only_grow(
    migrated: DatabaseSettings, query: Query, statement: str
) -> None:
    PostgresMarketDataStore(migrated).add_rate_history([], fetched())

    with pytest.raises(errors.RaiseException):
        query(migrated.name, statement)


def test_the_first_transaction_date_is_the_oldest_trade_date(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    assert store.first_transaction_date() is None

    with connected(migrated) as connection:
        owner = insert(connection, "accounts", **account())
        imported = insert(connection, "import_files", **import_file(owner))
        for number, on in enumerate((date(2025, 3, 20), date(2025, 3, 14)), start=1):
            insert(
                connection,
                "transactions",
                **transaction(
                    owner,
                    imported,
                    row_number=number,
                    dedup_key=f"k{number}",
                    broker_txn_id=f"k{number}",
                    trade_date=on,
                ),
            )

    assert store.first_transaction_date() == date(2025, 3, 14)
