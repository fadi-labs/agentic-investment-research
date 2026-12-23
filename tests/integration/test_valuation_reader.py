"""The reads of the valuation, on PostgreSQL (spec 016, T007).

Every instrument, ISIN, price and rate is made up. Rows are written through the same
helpers as the market data store tests, and nothing is written by the reader.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.settings_models import DatabaseSettings
from agentic_investment_research.domain.instruments import Identity
from agentic_investment_research.domain.market_data import FxRate, PricePoint
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.database.startup import (
    prepare_database,
)
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from tests.integration.conftest import Query
from tests.integration.test_instrument_store import add, instrument
from tests.integration.test_ledger import (
    account,
    connected,
    holding,
    import_file,
    insert,
    snapshot,
)

ON = date(2026, 12, 11)
FIRST = Identity(isin="DK0000000019", mic="XCSE", currency="DKK")
SECOND = Identity(isin="US0000000010", mic="XNAS", currency="USD")


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def moment(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def point(instrument_id: int, as_of: date, close: str, **changes: Any) -> PricePoint:
    base: dict[str, Any] = {
        "instrument_id": instrument_id,
        "as_of": as_of,
        "close": Decimal(close),
        "volume": None,
        "currency": "DKK",
        "adjusted": False,
        "source": "eodhd",
        "retrieved_at": moment(as_of),
        "published_at": moment(as_of, 16),
    }
    return PricePoint(**{**base, **changes})


def rate(base: str, quote: str, as_of: date, value: str) -> FxRate:
    return FxRate(
        base=base,
        quote=quote,
        as_of=as_of,
        rate=Decimal(value),
        source="frankfurter",
        retrieved_at=moment(as_of),
        published_at=moment(as_of, 15),
    )


def seeded(db: DatabaseSettings) -> tuple[int, int]:
    """Two instruments, the first with reference fields."""
    with connected(db) as connection:
        first = int(
            add(
                connection,
                "instruments",
                **instrument(
                    isin=FIRST.isin,
                    name="Synthetic A",
                    type="stock",
                    sector="Industrials",
                    country="DK",
                    tags=["core"],
                ),
            )
        )
        second = int(
            add(
                connection,
                "instruments",
                **instrument(
                    isin=SECOND.isin,
                    mic="XNAS",
                    currency="USD",
                    name="Synthetic B",
                    tags=[],
                ),
            )
        )
    return first, second


def reader(db: DatabaseSettings) -> PostgresValuationReader:
    return PostgresValuationReader(db)


def test_the_instruments_come_back_with_their_reference_fields(
    migrated: DatabaseSettings,
) -> None:
    first, second = seeded(migrated)

    found = reader(migrated).instruments()

    assert found[FIRST].id == first and found[FIRST].name == "Synthetic A"
    assert found[FIRST].mic == "XCSE"
    assert found[FIRST].reference.sector == "Industrials"
    assert found[FIRST].reference.country == "DK"
    assert found[FIRST].reference.tags == ("core",)
    assert found[SECOND].id == second
    assert found[SECOND].reference.sector is None


def test_a_price_round_trips_with_its_exact_decimals(
    migrated: DatabaseSettings,
) -> None:
    first, _ = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 10), "123.456789"))

    found = reader(migrated).stored_prices([first], ON)

    assert [p.close for p in found[first]] == [Decimal("123.456789")]
    assert str(found[first][0].close) == "123.456789"


def test_an_adjusted_bar_is_left_out(migrated: DatabaseSettings) -> None:
    first, _ = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 9), "100"))
    store.add_bars([point(first, date(2026, 12, 10), "50", adjusted=True)])

    found = reader(migrated).stored_prices([first], ON)

    # The newer bar is adjusted, so the newest unadjusted date is the 9th
    assert [(p.as_of, p.close) for p in found[first]] == [
        (date(2026, 12, 9), Decimal(100))
    ]


def test_a_price_after_the_date_is_left_out(migrated: DatabaseSettings) -> None:
    first, _ = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 10), "100"))
    store.add_price(point(first, date(2026, 12, 12), "200"))

    found = reader(migrated).stored_prices([first], ON)

    assert [p.as_of for p in found[first]] == [date(2026, 12, 10)]
    assert reader(migrated).stored_prices([first], date(2026, 12, 9)) == {}


def test_two_points_on_the_newest_date_both_come_back(
    migrated: DatabaseSettings,
) -> None:
    first, _ = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 8), "90"))
    store.add_price(point(first, date(2026, 12, 10), "100", source="eodhd"))
    store.add_price(point(first, date(2026, 12, 10), "101", source="twelvedata"))

    found = reader(migrated).stored_prices([first], ON)

    assert sorted((p.source, p.close) for p in found[first]) == [
        ("eodhd", Decimal(100)),
        ("twelvedata", Decimal(101)),
    ]


def test_only_the_asked_instruments_are_read(migrated: DatabaseSettings) -> None:
    first, second = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 10), "100"))
    store.add_price(point(second, date(2026, 12, 10), "55", currency="USD"))

    assert set(reader(migrated).stored_prices([second], ON)) == {second}
    assert reader(migrated).stored_prices([], ON) == {}


def hold(
    db: DatabaseSettings, ids: tuple[int, int], *, second_has_price: bool = True
) -> None:
    """An old snapshot with other prices, and a current one. Only the current counts."""
    with connected(db) as connection:
        owner = insert(connection, "accounts", **account())
        old_file = insert(
            connection, "import_files", **import_file(owner, kind="holdings")
        )
        new_file = insert(
            connection,
            "import_files",
            **import_file(owner, kind="holdings", file_hash="b" * 64),
        )
        old = insert(
            connection,
            "portfolio_snapshots",
            **snapshot(owner, old_file, as_of=date(2026, 12, 1)),
        )
        new = insert(
            connection,
            "portfolio_snapshots",
            **snapshot(
                owner,
                new_file,
                as_of=date(2026, 12, 10),
                imported_at=moment(date(2026, 12, 10), 20),
            ),
        )
        for shot, rows in (
            (old, [(2, ids[0], "100.00", "DKK")]),
            (
                new,
                [
                    (2, ids[0], "140.50", "DKK"),
                    (3, ids[1], "54.25" if second_has_price else None, "USD"),
                    (4, None, "9.99", "DKK"),  # no link
                ],
            ),
        ):
            for row_number, linked, price, currency in rows:
                insert(
                    connection,
                    "snapshot_holdings",
                    **holding(
                        shot,
                        row_number=row_number,
                        last_price=None if price is None else Decimal(price),
                        last_price_currency=None if price is None else currency,
                    ),
                )
                if linked is not None:
                    add(
                        connection,
                        "instrument_links",
                        snapshot_id=shot,
                        row_number=row_number,
                        instrument_id=linked,
                    )


def test_only_the_current_snapshot_is_read(migrated: DatabaseSettings) -> None:
    hold(migrated, seeded(migrated))

    found = reader(migrated).snapshot_prices("nordnet")

    assert {(p.instrument, p.close, p.currency) for p in found} == {
        (FIRST, Decimal("140.50"), "DKK"),
        (SECOND, Decimal("54.25"), "USD"),
    }
    assert {p.as_of for p in found} == {date(2026, 12, 10)}
    assert {p.imported_at for p in found} == {moment(date(2026, 12, 10), 20)}
    assert reader(migrated).snapshot_prices("other") == ()


def test_a_holding_without_a_last_price_gives_no_snapshot_price(
    migrated: DatabaseSettings,
) -> None:
    hold(migrated, seeded(migrated), second_has_price=False)

    found = reader(migrated).snapshot_prices("nordnet")

    assert {p.instrument for p in found} == {FIRST}


def test_both_rate_directions_come_back_and_cross_pairs_do_not(
    migrated: DatabaseSettings,
) -> None:
    store = PostgresMarketDataStore(migrated)
    store.add_rate(rate("USD", "DKK", date(2026, 12, 10), "6.5"))
    store.add_rate(rate("DKK", "SEK", date(2026, 12, 10), "1.5"))
    store.add_rate(rate("USD", "EUR", date(2026, 12, 10), "0.9"))
    store.add_rate(rate("USD", "DKK", date(2026, 12, 12), "6.9"))

    found = reader(migrated).base_rates("DKK", ON)

    assert sorted((r.base, r.quote, r.rate) for r in found) == [
        ("DKK", "SEK", Decimal("1.5")),
        ("USD", "DKK", Decimal("6.5")),
    ]


def test_nothing_is_written(migrated: DatabaseSettings, query: Query) -> None:
    first, second = seeded(migrated)
    hold(migrated, (first, second))
    store = PostgresMarketDataStore(migrated)
    store.add_price(point(first, date(2026, 12, 10), "100"))
    store.add_rate(rate("USD", "DKK", date(2026, 12, 10), "6.5"))
    tables = [
        "instruments",
        "price_points",
        "fx_rates",
        "portfolio_snapshots",
        "snapshot_holdings",
        "instrument_links",
        "accounts",
    ]
    before = {t: query(migrated.name, f"select count(*) from {t}") for t in tables}

    valued = reader(migrated)
    valued.instruments()
    valued.stored_prices([first, second], ON)
    valued.snapshot_prices("nordnet")
    valued.base_rates("DKK", ON)

    assert {
        t: query(migrated.name, f"select count(*) from {t}") for t in tables
    } == before


# The reads of the returns (spec 034)


def test_every_unadjusted_price_up_to_a_date_comes_back(
    migrated: DatabaseSettings,
) -> None:
    first, second = seeded(migrated)
    store = PostgresMarketDataStore(migrated)
    for each in (
        point(first, date(2025, 1, 2), "90"),
        point(first, date(2026, 12, 11), "100"),
        point(first, date(2026, 12, 12), "110"),  # after the date
        point(first, date(2026, 12, 10), "1", adjusted=True),
        point(second, date(2026, 12, 9), "5", currency="USD"),
    ):
        store.add_price(each)

    found = reader(migrated).price_points([first, second], ON)

    assert {
        number: [(p.as_of, p.close) for p in points] for number, points in found.items()
    } == {
        first: [
            (date(2025, 1, 2), Decimal("90")),
            (date(2026, 12, 11), Decimal("100")),
        ],
        second: [(date(2026, 12, 9), Decimal("5"))],
    }
    assert reader(migrated).price_points([], ON) == {}


def test_the_benchmarks_come_back_per_exchange(migrated: DatabaseSettings) -> None:
    first, second = seeded(migrated)
    with connected(migrated) as connection:
        connection.execute(
            "insert into benchmarks (market, instrument_id) values (%s, %s)",
            ("XNAS", second),
        )

    assert reader(migrated).benchmarks() == {"XNAS": SECOND}
