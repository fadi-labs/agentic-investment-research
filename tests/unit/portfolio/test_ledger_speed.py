"""Rebuilding 5,000 rows over 10 years takes under 2 seconds (spec 015, SC-011).

A timing test: it runs only when asked for, with `pytest -m slow`.
"""

import random
import time
from datetime import date, timedelta
from decimal import Decimal

import pytest

from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import build, entry

pytestmark = pytest.mark.slow

ROWS = 5_000  # not a setting: the size SC-011 names
YEARS = 10  # not a setting: the span SC-011 names
LIMIT_SECONDS = 2  # not a setting: the limit SC-011 names


def instruments() -> list[Identity]:
    return [
        Identity(isin=isin, mic="XCSE", currency="DKK")
        for isin in ("DK0000000019", "DK0000000027", "DK0000000035", "DK0000000043")
    ]


def generated_ledger() -> list[LedgerEntry]:
    """Purchases, sales, dividends and deposits spread over ten years: made up."""
    chance = random.Random(15)
    start = date(2016, 1, 4)
    held = instruments()
    rows: list[LedgerEntry] = []
    for number in range(ROWS):
        on = start + timedelta(days=chance.randrange(YEARS * 365))
        key = f"k{number:05}"
        instrument = chance.choice(held)
        kind = chance.choices(["buy", "sell", "dividend", "deposit"], [5, 3, 1, 1])[0]
        if kind == "buy":
            quantity = chance.randrange(1, 50)
            price = Decimal(chance.randrange(50, 500))
            rows.append(
                entry(
                    "buy",
                    on,
                    key,
                    instrument=instrument,
                    quantity=str(quantity),
                    price=f"{price} DKK",
                    fees="29 DKK",
                    amount=f"{-(quantity * price + 29)} DKK",
                )  # fmt: skip
            )
        elif kind == "sell":
            quantity = chance.randrange(1, 40)
            price = Decimal(chance.randrange(50, 500))
            rows.append(
                entry(
                    "sell",
                    on,
                    key,
                    instrument=instrument,
                    quantity=f"-{quantity}",
                    price=f"{price} DKK",
                    fees="29 DKK",
                    amount=f"{quantity * price - 29} DKK",
                )  # fmt: skip
            )
        elif kind == "dividend":
            rows.append(
                entry("dividend", on, key, instrument=instrument, amount="12.5 DKK")
            )
        else:
            rows.append(entry("deposit", on, key, amount="1000 DKK"))
    return rows


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_5000_rows_over_10_years_rebuild_in_under_2_seconds(method: str) -> None:
    rows = generated_ledger()
    assert len(rows) == ROWS

    started = time.perf_counter()
    result = build(rows, method)
    elapsed = time.perf_counter() - started

    assert result.lots
    assert result.cash_on(result.until)
    assert elapsed < LIMIT_SECONDS, f"{elapsed:.2f} s"
