"""What each canonical transaction type is to a return (spec 034, REQ-008, REQ-009,
REQ-011, research R6). Every row and amount is made up."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from agentic_investment_research.domain.performance.returns import Gap, ReturnReason
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from tests.support.ledger_helpers import A, B, C, D, E, entry
from tests.support.returns_helpers import inputs

ON = "2026-12-31"
PRICES = {
    A: {"2026-01-01": "100"},
    C: {"2026-01-01": "20"},
    D: {"2026-01-01": "50"},
    E: {"2026-01-01": "10"},
}


def flows(
    entries: Sequence[LedgerEntry], **rates: dict[str, str]
) -> list[tuple[str, str, str, Identity | None]]:
    """(source, direction, amount or reason, instrument)."""
    found = inputs(entries, PRICES, on=ON, rates=rates).flows
    return sorted(
        (
            each.source,
            "in" if each.incoming else "out",
            each.amount.reason.value
            if isinstance(each.amount, Gap)
            else str(each.amount),
            each.instrument,
        )
        for each in found
    )


def bought(key: str = "b1", on: str = "2026-02-02") -> LedgerEntry:
    return entry(
        "buy",
        on,
        key,
        instrument=A,
        quantity="10",
        price="100 DKK",
        fees="29 DKK",
        amount="-1029 DKK",
    )


def test_a_buy_is_in_with_its_fees() -> None:
    assert flows([bought()]) == [("b1", "in", "1029", A)]


def test_a_sell_is_out_with_the_net_proceeds() -> None:
    sale = entry(
        "sell",
        "2026-03-02",
        "s1",
        instrument=A,
        quantity="-10",
        price="111 DKK",
        fees="10 DKK",
        amount="1100 DKK",
    )

    assert ("s1", "out", "1100", A) in flows([bought(), sale])


def test_a_dividend_is_out_less_its_tax_withheld() -> None:
    rows = [
        bought(),
        entry("dividend", "2026-04-01", "d1", instrument=A, amount="60 DKK"),
        entry("tax_withheld", "2026-04-01", "d2", instrument=A, amount="-10 DKK"),
    ]

    assert flows(rows)[1:] == [("d1", "out", "60", A), ("d2", "out", "-10", A)]


def test_tax_on_interest_names_no_instrument_and_is_no_flow() -> None:
    rows = [
        entry("interest", "2026-04-01", "i1", amount="8 DKK"),
        entry("tax_withheld", "2026-04-01", "i2", amount="-3 DKK"),
    ]

    assert flows(rows) == []


def test_tax_of_an_unresolved_instrument_counts_for_the_portfolio() -> None:
    row = entry(
        "tax_withheld",
        "2026-04-01",
        "t1",
        unresolved=Unresolved.MISSING_ISIN,
        amount="-3 DKK",
    )

    assert flows([row]) == [("t1", "out", "-3", None)]


def test_a_fee_row_is_a_negative_flow_out_for_the_portfolio_and_its_instrument() -> (
    None
):
    rows = [
        entry("fee", "2026-04-01", "f1", amount="-25 DKK"),
        entry("fee", "2026-04-02", "f2", instrument=A, amount="-5 DKK"),
    ]

    assert flows(rows) == [("f1", "out", "-25", None), ("f2", "out", "-5", A)]


def test_deposits_withdrawals_and_interest_are_no_flows() -> None:
    rows = [
        entry("deposit", "2026-04-01", "c1", amount="1000 DKK"),
        entry("withdrawal", "2026-04-02", "c2", amount="-400 DKK"),
        entry("interest", "2026-04-03", "c3", amount="2 DKK"),
    ]

    assert flows(rows) == []


def test_shares_moved_in_and_out_are_flows_at_market_value() -> None:
    rows = [
        entry("transfer_in", "2026-02-02", "t1", instrument=C, quantity="4"),
        entry("transfer_out", "2026-03-02", "t2", instrument=C, quantity="-3"),
    ]

    assert flows(rows) == [("t1", "in", "80", C), ("t2", "out", "60", C)]


def test_a_split_and_a_corporate_event_are_no_flows() -> None:
    rows = [
        bought(),
        entry("split", "2026-03-02", "s1", instrument=A, quantity="10", price="1 DKK"),
        entry("transfer_out", "2026-04-02", "e1", instrument=A, quantity="-20"),
        entry("transfer_in", "2026-04-02", "e2", instrument=D, quantity="20"),
    ]

    assert flows(rows) == [("b1", "in", "1029", A)]


def test_a_spin_off_is_no_flow_and_a_redemption_payment_is_out() -> None:
    rows = [
        entry("corporate_action", "2026-04-02", "c1", instrument=E, quantity="5"),
        entry("corporate_action", "2026-04-02", "c2", instrument=E, amount="7 DKK"),
    ]

    assert flows(rows) == []  # c2 is unclassified corporate action: listed
    redemption = [
        bought(),
        entry(
            "transfer_out",
            "2026-05-02",
            "r1",
            instrument=A,
            quantity="-10",
            amount="900 DKK",
        ),
        entry("corporate_action", "2026-05-02", "r2", instrument=A, amount="900 DKK"),
    ]

    assert flows(redemption)[1:] == [("r2", "out", "900", A)]


def test_an_unclassified_row_is_no_flow() -> None:
    row = entry("unclassified", "2026-04-02", "u1", instrument=A, amount="50 DKK")

    assert flows([row]) == []


def test_a_cancelled_trade_and_its_reversal_are_no_flow() -> None:
    rows = [
        entry(
            "buy",
            "2026-02-02",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            amount="-1000 DKK",
            cancelled_on="2026-02-03",
            pair_ref=("n1",),
        ),
        entry(
            "buy",
            "2026-02-03",
            "b2",
            instrument=A,
            quantity="10",
            amount="1000 DKK",
            reversal=True,
            pair_ref=("n1",),
        ),
    ]

    assert flows(rows) == []


def test_an_unpaired_dividend_reversal_is_no_flow() -> None:
    row = entry(
        "dividend",
        "2026-04-02",
        "d9",
        instrument=A,
        amount="-60 DKK",
        reversal=True,
    )

    assert flows([row]) == []


def test_a_flow_in_another_currency_uses_the_rate_of_its_date() -> None:
    row = entry("dividend", "2026-04-01", "d1", instrument=B, amount="10 USD")

    assert flows([row], USD={"2026-03-31": "7", "2026-04-02": "8"}) == [
        ("d1", "out", "70", B)
    ]
    assert flows([row], USD={"2026-04-02": "8"}) == [
        ("d1", "out", ReturnReason.FX_RATE_MISSING.value, B)
    ]


def test_a_booked_amount_in_the_base_currency_is_used_as_it_is() -> None:
    row = entry(
        "buy",
        "2026-02-02",
        "b1",
        instrument=B,
        quantity="10",
        price="50 USD",
        amount="-3500 DKK",
        fx="7",
    )

    found = inputs([row], {}, on=ON).flows

    assert [(f.on, f.amount) for f in found] == [(date(2026, 2, 2), Decimal("3500"))]
