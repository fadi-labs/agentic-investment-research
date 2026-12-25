"""Never estimated, never shortened (spec 034, US4, REQ-010, REQ-012). Made-up rows."""

from dataclasses import replace
from datetime import date

import pytest

from agentic_investment_research.domain.performance.returns import (
    Gap,
    ReturnReason,
    ledger_gaps,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    LedgerEntry,
    NotAppliedReason,
    NotAppliedRow,
)
from tests.support.ledger_helpers import A, B, D, build, entry
from tests.support.returns_helpers import holding, run, shown

ON = "2026-12-11"
PRICES = {A: {"2026-05-01": "100"}, D: {"2026-05-01": "100"}}


def buy(key: str, on: str, instrument: Identity, **more: str) -> LedgerEntry:
    values = {"quantity": "10", "price": "100 DKK", "amount": "-1000 DKK", **more}
    return entry("buy", on, key, instrument=instrument, **values)


def test_a_first_movement_six_months_ago_makes_a_year_unavailable() -> None:
    # US4-AS1
    rows = [buy("b1", "2026-06-11", A)]
    prices = {A: {"2026-06-11": "100", ON: "110"}}

    year, start = run(rows, prices, on=ON, periods=["1y", "since_start"])

    assert shown(year.portfolio.twr) == "period_before_start"
    assert shown(holding(year, A).twr) == "period_before_start"
    assert shown(start.portfolio.twr) == "10.00"
    assert start.start == date(2026, 6, 10)


def test_a_missing_price_names_the_date_and_not_another_one() -> None:
    # US4-AS2: no price on or before S, a later one is not used
    rows = [buy("b1", "2026-05-01", A)]
    prices = {A: {"2026-11-12": "100"}}

    (block,) = run(rows, prices, on=ON, periods=["1m"])

    found = holding(block, A).twr
    assert isinstance(found, Gap)
    assert (found.reason, found.on) == (ReturnReason.PRICE_MISSING, date(2026, 11, 11))


def test_a_missing_rate_names_the_pair_and_date() -> None:
    # US4-AS3
    usd = Identity(isin=B.isin, mic="XNAS", currency="USD")
    rows = [buy("b1", "2026-05-01", usd, price="50 USD")]
    rates = {"USD": {"2026-11-12": "7"}}

    (block,) = run(
        rows, {usd: {"2026-05-01": "50"}}, on=ON, periods=["1m"], rates=rates
    )

    found = holding(block, usd).twr
    assert isinstance(found, Gap)
    assert (found.reason, found.pair, found.on) == (
        ReturnReason.FX_RATE_MISSING,
        "USD/DKK",
        date(2026, 11, 11),
    )


def test_one_holding_without_a_price_takes_the_portfolio_with_it() -> None:
    # US4-AS6
    rows = [buy("b1", "2026-05-01", A), buy("b2", "2026-05-01", D)]
    prices = {A: {"2026-05-01": "100"}}

    (block,) = run(rows, prices, on=ON, periods=["1m"])

    for figure in (block.portfolio.twr, block.portfolio.xirr):
        assert isinstance(figure, Gap)
        assert (figure.reason, figure.instrument) == (ReturnReason.PRICE_MISSING, D)
    assert shown(holding(block, A).twr) == "0.00"
    assert shown(holding(block, D).twr) == "price_missing"


def test_a_holding_sold_in_the_period_still_counts_for_the_portfolio() -> None:
    rows = [
        buy("b1", "2026-05-01", A),
        buy("b2", "2026-05-01", D),
        entry(
            "sell",
            "2026-12-01",
            "s1",
            instrument=D,
            quantity="-10",
            price="100 DKK",
            amount="1000 DKK",
        ),
    ]

    (block,) = run(rows, {A: {"2026-05-01": "100"}}, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "price_missing"


def test_a_portfolio_worth_nothing_all_period_has_no_value() -> None:
    rows = [
        buy("b1", "2026-05-01", A),
        entry(
            "sell",
            "2026-06-01",
            "s1",
            instrument=A,
            quantity="-10",
            price="100 DKK",
            amount="1000 DKK",
        ),
    ]

    (block,) = run(rows, PRICES, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "no_portfolio_value"
    assert isinstance(block.portfolio.xirr, Gap)


# REQ-010: a row of each reason that may have changed the shares


def _original(key: str, **more: object) -> LedgerEntry:
    return entry(
        "buy",
        "2026-12-01",
        key,
        instrument=D,
        quantity="1",
        price="100 DKK",
        amount="-100 DKK",
        **more,  # type: ignore[arg-type]
    )


SHARE_ROWS: dict[NotAppliedReason, LedgerEntry] = {
    NotAppliedReason.CORPORATE_ACTION: entry(
        "corporate_action", "2026-12-01", "x", instrument=D, amount="5 DKK"
    ),
    NotAppliedReason.UNCLASSIFIED: entry(
        "unclassified", "2026-12-01", "x", instrument=D, quantity="1"
    ),
    NotAppliedReason.INSTRUMENT_UNRESOLVED: entry(
        "buy",
        "2026-12-01",
        "x",
        unresolved=Unresolved.MISSING_ISIN,
        quantity="1",
        price="100 DKK",
        amount="-100 DKK",
    ),
    NotAppliedReason.UNPAIRED_REVERSAL: _original("x", reversal=True),
    NotAppliedReason.UNPAIRED_CANCELLATION: _original("x", cancelled_on="2026-12-02"),
    NotAppliedReason.HISTORY_INCOMPLETE: entry(
        "sell",
        "2026-12-01",
        "x",
        instrument=D,
        quantity="-50",
        price="100 DKK",
        amount="5000 DKK",
    ),
    NotAppliedReason.QUANTITY_MISSING: entry(
        "transfer_in", "2026-12-01", "x", instrument=D
    ),
}


@pytest.mark.parametrize("reason", list(SHARE_ROWS))
def test_a_row_that_may_have_changed_shares_makes_returns_unavailable(
    reason: NotAppliedReason,
) -> None:
    # US4-AS4
    row = SHARE_ROWS[reason]
    rows = [buy("b1", "2026-05-01", A), buy("b2", "2026-05-01", D), row]
    assert (row.row.dedup_key, reason.value) in [
        (each.source, each.reason.value) for each in build(rows).not_applied
    ]

    (block,) = run(rows, PRICES, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "ledger_incomplete"
    assert shown(block.portfolio.xirr) == "ledger_incomplete"  # type: ignore[arg-type]
    assert shown(holding(block, A).twr) == "0.00"
    lines = [each for each in block.holdings if each.instrument == D]
    if lines:  # the sale emptied D, so it has no line
        expected = "0.00" if row.instrument is None else "ledger_incomplete"
        assert shown(lines[0].twr) == expected


def test_a_row_before_the_period_still_blocks_it() -> None:
    # US4-AS4: the quantity may stay wrong, so every later period is unavailable
    row = entry("unclassified", "2026-06-01", "x", instrument=A, quantity="1")

    month, start = run(
        [buy("b1", "2026-05-01", A), row],
        PRICES,
        on=ON,
        periods=["1m", "since_start"],
    )

    for block in (month, start):
        assert shown(block.portfolio.twr) == "ledger_incomplete"
        assert shown(holding(block, A).twr) == "ledger_incomplete"


def test_an_unclassified_row_without_a_quantity_changes_no_shares() -> None:
    row = entry("unclassified", "2026-12-01", "x", instrument=A, amount="5 DKK")

    (block,) = run([buy("b1", "2026-05-01", A), row], PRICES, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "0.00"


COST_ONLY = sorted(set(NotAppliedReason) - set(SHARE_ROWS))


def test_the_other_reasons_are_the_cost_only_ones() -> None:
    assert [each.value for each in COST_ONLY] == sorted(
        [
            "allocation_missing",
            "allocation_incomplete",
            "cost_unknown",
            "transferred_out",
            "fx_rate_missing",
            "currency_changed",
            "mixed_currency",
        ]
    )


@pytest.mark.parametrize("reason", COST_ONLY)
def test_a_cost_only_reason_blocks_nothing(reason: NotAppliedReason) -> None:
    # US4-AS5: the gate is the list of reasons, so one listed row of each is enough
    rows = [buy("b1", "2026-05-01", A)]
    rebuilt = build(rows)
    row = rows[0].row
    faked = replace(
        rebuilt,
        not_applied=(NotAppliedRow(row.dedup_key, row.type, row.trade_date, reason),),
    )

    assert ledger_gaps(rows, faked) == ()


def test_a_cost_unknown_arrival_keeps_the_figure() -> None:
    rows = [
        buy("b1", "2026-05-01", A),
        entry("transfer_in", "2026-12-01", "t1", instrument=A, quantity="10"),
    ]

    (block,) = run(rows, PRICES, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "0.00"


def test_a_row_without_an_instrument_blocks_the_portfolio_only() -> None:
    rows = [
        buy("b1", "2026-05-01", A),
        SHARE_ROWS[NotAppliedReason.INSTRUMENT_UNRESOLVED],
    ]

    (block,) = run(rows, PRICES, on=ON, periods=["1m"])

    assert shown(block.portfolio.twr) == "ledger_incomplete"
    assert shown(holding(block, A).twr) == "0.00"
