"""The reads of the rebuild and the reconciliation, on PostgreSQL (spec 015, T006).

The ledger is the synthetic demo portfolio, imported the way `test_demo_portfolio.py`
does it. Every instrument and amount in it is made up.
"""

from decimal import Decimal

import pytest

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.infrastructure.database.ledger import PostgresLedger
from agentic_investment_research.infrastructure.database.positions import (
    PostgresPositionsReader,
)
from tests.integration.conftest import Query
from tests.integration.demo_support import (  # noqa: F401
    DEMO,
    give,
    loaded,
    run,
)

SHIPPING = Identity(isin="DK0000000118", mic="XCSE", currency="DKK")
INDEX_ETF = Identity(isin="DK0000000126", mic="XCSE", currency="DKK")
SOFTWARE = Identity(isin="US0000000119", mic="XNAS", currency="USD")


@pytest.fixture
def imported(
    root: object,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> LoadedSettings[Settings]:
    give(
        root,  # type: ignore[arg-type]
        DEMO / "nordnet/transactions-2026-h1.csv",
        DEMO / "nordnet/transactions-2026-q2-q3.csv",
        DEMO / "nordnet/holdings.csv",
    )
    assert run(loaded).succeeded
    return loaded


def reader(loaded: LoadedSettings[Settings]) -> PostgresPositionsReader:  # noqa: F811
    return PostgresPositionsReader(loaded.settings.database)


def test_the_entries_are_the_stored_rows_with_exact_decimals_and_pair_refs(
    imported: LoadedSettings[Settings],
) -> None:
    entries = reader(imported).ledger_entries("nordnet")

    with PostgresLedger(imported.settings.database).unit_of_work() as session:
        account = session.account("nordnet")
        assert account is not None
        stored = [t.row for t in session.transactions(account)]
    assert [e.row for e in entries] == stored
    by_key = {e.row.broker_txn_id: e.row for e in entries}
    shipping = by_key["200000002"]
    assert shipping.amount == Amount(Decimal("-20829.00"), "DKK")
    assert str(shipping.amount.value) == "-20829.00"  # the scale is kept
    assert shipping.price == Amount(Decimal("520.00"), "DKK")
    assert shipping.quantity == Decimal(40)
    software = by_key["200000008"]
    assert software.fx_rate == Decimal("6.9")
    cancelled, reversal = by_key["200000004"], by_key["200000005"]
    assert cancelled.pair_ref is not None
    assert cancelled.pair_ref == reversal.pair_ref


def test_a_resolved_row_has_its_identity_an_unresolved_one_its_reason_and_a_deposit_none(
    imported: LoadedSettings[Settings], query: Query
) -> None:
    name = imported.settings.database.name
    query(
        name,
        "update instrument_links set instrument_id = null, reason = 'missing_isin' "
        "where transaction_id = (select id from transactions "
        "where broker_txn_id = '200000008')",
    )

    entries = {
        e.row.broker_txn_id: e for e in reader(imported).ledger_entries("nordnet")
    }

    assert entries["200000002"].instrument == SHIPPING
    assert entries["200000002"].unresolved is None
    assert entries["200000003"].instrument == INDEX_ETF
    assert entries["200000008"].instrument is None
    assert entries["200000008"].unresolved is Unresolved.MISSING_ISIN
    deposit = entries["200000001"]
    assert (deposit.instrument, deposit.unresolved) == (None, None)


def test_the_current_holdings_are_the_current_snapshots_rows_with_their_links(
    imported: LoadedSettings[Settings],
) -> None:
    found = reader(imported).current_holdings("nordnet")

    assert found is not None
    assert str(found.as_of) == "2026-09-30"
    assert {h.instrument: (h.quantity, h.avg_cost) for h in found.holdings} == {
        SHIPPING: (Decimal(40), Amount(Decimal("520.00"), "DKK")),
        INDEX_ETF: (Decimal(100), Amount(Decimal("95.00"), "DKK")),
        SOFTWARE: (Decimal(15), Amount(Decimal("120.00"), "USD")),
        Identity(isin="IE0000000111", mic="XETR", currency="EUR"): (
            Decimal(30),
            Amount(Decimal("50.00"), "EUR"),
        ),
        Identity(isin="DK0000000134", mic="XCSE", currency="DKK"): (
            Decimal(100),
            Amount(Decimal("200.00"), "DKK"),
        ),
        Identity(isin="DK0000000142", mic="XCSE", currency="DKK"): (
            Decimal(100),
            Amount(Decimal("100.00"), "DKK"),
        ),
        Identity(isin="DK0000000159", mic="XCSE", currency="DKK"): (
            Decimal(100),
            Amount(Decimal("100.00"), "DKK"),
        ),
        Identity(isin="DK0000000167", mic="XCSE", currency="DKK"): (
            Decimal(80),
            Amount(Decimal("100.00"), "DKK"),
        ),
    }
    assert all(h.unresolved is None for h in found.holdings)
    assert [h.row_number for h in found.holdings] == sorted(
        h.row_number for h in found.holdings
    )


def test_only_the_current_snapshots_rows_are_returned(
    imported: LoadedSettings[Settings], query: Query
) -> None:
    name = imported.settings.database.name
    # An older snapshot of the same account, with one more row than the current one
    query(
        name,
        "insert into import_files (account_id, broker, kind, mapping_version, "
        "file_hash, received_at, status, rows_new, rows_duplicate, error_count, "
        "warnings) select account_id, broker, kind, mapping_version, repeat('f', 64), "
        "received_at, status, rows_new, rows_duplicate, error_count, warnings "
        "from import_files where kind = 'holdings' and broker = 'nordnet'",
    )
    query(
        name,
        "insert into portfolio_snapshots (account_id, import_file_id, as_of, "
        "as_of_source, imported_at) select account_id, "
        "(select max(id) from import_files), date '2026-06-30', as_of_source, "
        "imported_at - interval '1 day' from portfolio_snapshots "
        "where account_id = (select id from accounts where broker = 'nordnet')",
    )
    query(
        name,
        "insert into snapshot_holdings (snapshot_id, row_number, name, isin, currency, "
        "quantity, avg_cost, avg_cost_currency) select max(id), 1, 'Old', "
        "'DK0000000118', 'DKK', 1, 1, 'DKK' from portfolio_snapshots",
    )

    found = reader(imported).current_holdings("nordnet")

    assert found is not None
    assert str(found.as_of) == "2026-09-30"
    assert len(found.holdings) == 8


def test_an_account_with_no_snapshot_gives_none_and_one_with_no_account_nothing(
    root: object,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    give(root, DEMO / "nordnet/transactions-2026-h1.csv")  # type: ignore[arg-type]
    assert run(loaded).succeeded

    assert reader(loaded).current_holdings("nordnet") is None
    assert reader(loaded).current_holdings("examplebroker") is None
    assert reader(loaded).ledger_entries("examplebroker") == ()
    assert len(reader(loaded).ledger_entries("nordnet")) == 10


def test_the_names_of_the_instruments_are_given_for_the_terminal(
    imported: LoadedSettings[Settings],
) -> None:
    names = reader(imported).instrument_names()

    assert names[SHIPPING] == "Synthetic Shipping A/S"
    assert names[SOFTWARE] == "Synthetic Software Inc"


def test_nothing_is_written(imported: LoadedSettings[Settings], query: Query) -> None:
    name = imported.settings.database.name
    tables = (
        "accounts",
        "transactions",
        "portfolio_snapshots",
        "snapshot_holdings",
        "instruments",
        "instrument_links",
    )
    before = {
        t: query(name, f"select xmin::text, * from {t} order by 1, 2") for t in tables
    }  # noqa: S608
    activity = query(
        name, "select sum(n_tup_ins + n_tup_upd + n_tup_del) from pg_stat_user_tables"
    )

    for broker in ("nordnet", "examplebroker"):
        reader(imported).ledger_entries(broker)
        reader(imported).current_holdings(broker)
    reader(imported).instrument_names()

    after = {
        t: query(name, f"select xmin::text, * from {t} order by 1, 2") for t in tables
    }  # noqa: S608
    assert after == before
    assert (
        query(
            name,
            "select sum(n_tup_ins + n_tup_upd + n_tup_del) from pg_stat_user_tables",
        )
        == activity
    )
