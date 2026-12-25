"""The rules of the rebuild, one behaviour at a time (spec 015, T007 to T013).

Every instrument, quantity, price and amount is made up. Expected values are worked out
from the spec, never from what the code returns.
"""

import random
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    FxDirection,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    Unresolved,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CostAllocation,
    LedgerEntry,
    NotAppliedReason,
    Rebuild,
    Unavailable,
    rebuild,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.parser import (
    parse_export,
)
from agentic_investment_research.infrastructure.settings.yaml_values import parse_yaml
from tests.brokers import HASH_KEY
from tests.ledger_helpers import (
    D2,
    R2,
    R3,
    A,
    B,
    C,
    D,
    E,
    M,
    R,
    S,
    build,
    case_entries,
    config,
    day,
    entry,
    exact_sum,
    load_cases,
    reasons,
)

ROOT = Path(__file__).parents[2]
DKK = "DKK"


def cash(result: object, on: str, currency: str = DKK) -> Decimal | None:
    balances = {c.currency: c.balance for c in result.cash_on(day(on))}  # type: ignore[attr-defined]
    return balances.get(currency)


def quantity(result: object, instrument: Identity, on: str) -> Decimal | None:
    state = result.position_on(instrument, day(on))  # type: ignore[attr-defined]
    return None if state is None else state.quantity  # type: ignore[no-any-return]


def buy(key: str, on: str, qty: str = "10", price: str = "100", fees: str = "29",
        instrument: Identity = A, ccy: str = DKK) -> LedgerEntry:  # fmt: skip
    amount = Decimal(qty) * Decimal(price) + Decimal(fees)
    return entry("buy", on, key, instrument=instrument, quantity=qty,
                 price=f"{price} {ccy}", fees=f"{fees} {ccy}", amount=f"{-amount} {ccy}")  # fmt: skip


def sell(key: str, on: str, qty: str = "4", price: str = "130", fees: str = "29",
         instrument: Identity = A, ccy: str = DKK) -> LedgerEntry:  # fmt: skip
    amount = Decimal(qty) * Decimal(price) - Decimal(fees)
    return entry("sell", on, key, instrument=instrument, quantity=f"-{qty}",
                 price=f"{price} {ccy}", fees=f"{fees} {ccy}", amount=f"{amount} {ccy}")  # fmt: skip


# T007: the rules that move quantity and cash, type by type (US1, REQ-002)


def test_type_buy_adds_shares_and_its_amount_to_cash() -> None:
    result = build([buy("b1", "2026-01-06")])

    assert quantity(result, A, "2026-01-05") is None
    assert quantity(result, A, "2026-01-06") == 10
    assert cash(result, "2026-01-06") == Decimal(-1029)
    assert result.applied_to_cash == ("b1",)


def test_type_sell_removes_shares_oldest_first_and_adds_its_amount() -> None:
    result = build(
        [
            buy("b1", "2026-01-06"),
            buy("b2", "2026-01-12"),
            sell("s1", "2026-03-02", "12"),
        ]
    )

    assert quantity(result, A, "2026-03-01") == 20
    assert quantity(result, A, "2026-03-02") == 8
    open_lots = [(lot.source, lot.remaining_quantity) for lot in result.lots]
    assert open_lots == [("b1", Decimal(0)), ("b2", Decimal(8))]
    assert cash(result, "2026-03-02") == Decimal(-1029 - 1029 + (12 * 130 - 29))


def test_type_us1_a_sale_changes_the_position_from_its_own_date() -> None:
    result = build([buy("b1", "2026-01-06"), sell("s1", "2026-03-02")])

    assert quantity(result, A, "2026-03-01") == 10
    assert quantity(result, A, "2026-03-02") == 6
    assert cash(result, "2026-03-02") == Decimal(-1029 + 491)


@pytest.mark.parametrize(
    "type", ["dividend", "interest", "fee", "tax_withheld", "deposit", "withdrawal"]
)
def test_type_cash_only_rows_change_cash_and_no_position(type: str) -> None:
    instrument = A if type in ("dividend", "tax_withheld") else None
    row = entry(type, "2026-02-02", "k1", instrument=instrument, amount="12.50 DKK")

    result = build([row])

    assert cash(result, "2026-02-02") == Decimal("12.50")
    assert result.position_timeline == {}
    assert result.not_applied == ()
    assert result.applied_to_cash == ("k1",)


def test_type_cash_is_kept_per_currency_and_never_converted() -> None:
    result = build(
        [
            entry("deposit", "2026-01-05", "d1", amount="1000 DKK"),
            entry("deposit", "2026-01-05", "d2", amount="50 USD"),
            entry("fee", "2026-01-06", "d3", amount="-2 USD"),
        ]
    )

    assert [(c.currency, c.balance) for c in result.cash_on(day("2026-01-06"))] == [
        ("DKK", Decimal(1000)),
        ("USD", Decimal(48)),
    ]


def test_type_nothing_is_held_before_the_first_row() -> None:
    result = build([buy("b1", "2026-01-06")])

    assert result.positions_on(day("2026-01-05")) == ()
    assert result.cash_on(day("2026-01-05")) == ()


def test_type_fractional_quantities_are_kept_exactly() -> None:
    result = build(
        [
            buy("b1", "2026-01-06", qty="0.333", price="10", fees="0"),
            buy("b2", "2026-01-07", qty="1.2500", price="10", fees="0"),
            sell("s1", "2026-01-08", qty="0.0001", price="10", fees="0"),
        ]
    )

    assert quantity(result, A, "2026-01-08") == Decimal("1.5829")


def test_type_rows_of_one_instrument_on_one_date_apply_in_a_fixed_order() -> None:
    rows = [
        buy("k3", "2026-01-06", qty="10"),
        sell("k1", "2026-01-06", qty="10"),
        buy("k2", "2026-01-06", qty="5"),
    ]
    results = []
    for order in ([0, 1, 2], [2, 1, 0], [1, 0, 2]):
        results.append(build([rows[i] for i in order]))

    # Purchases come before sales, so the sale never lacks shares
    assert quantity(results[0], A, "2026-01-06") == 5
    assert results[0].not_applied == ()
    assert results[0] == results[1] == results[2]


def test_type_until_leaves_later_rows_out() -> None:
    rows = [
        buy("b1", "2026-01-06"),
        sell("s1", "2026-03-02"),
        entry("deposit", "2026-04-01", "d1", amount="9 DKK"),
    ]

    result = build(rows, until="2026-03-01")

    assert quantity(result, A, "2026-03-31") == 10
    assert cash(result, "2026-03-31") == Decimal(-1029)
    assert result.applied_to_cash == ("b1",)
    assert result.until == day("2026-03-01")


# T007: rows that are not (fully) applied (US1.4, US1.5, REQ-004, REQ-005)


def test_not_applied_corporate_action_and_unclassified_count_in_cash_only() -> None:
    result = build(
        [
            buy("b1", "2026-01-06"),
            entry(
                "corporate_action",
                "2026-02-01",
                "c1",
                instrument=A,
                quantity="5",
                amount="5 DKK",
            ),
            entry("unclassified", "2026-02-02", "c2", amount="-2 DKK"),
        ]
    )

    assert quantity(result, A, "2026-02-02") == 10
    assert cash(result, "2026-02-02") == Decimal(-1029 + 5 - 2)
    assert reasons(result) == [("c1", "corporate_action"), ("c2", "unclassified")]
    row = result.not_applied[0]
    assert (row.type.value, row.trade_date) == ("corporate_action", day("2026-02-01"))


def test_not_applied_an_unresolved_buy_counts_its_cash_and_not_its_shares() -> None:
    row = entry("buy", "2026-01-06", "u1", unresolved=Unresolved.MISSING_ISIN,
                quantity="10", price="100 DKK", fees="29 DKK", amount="-1029 DKK")  # fmt: skip

    result = build([row])

    assert result.positions_on(day("2026-01-06")) == ()
    assert cash(result, "2026-01-06") == Decimal(-1029)
    assert reasons(result) == [("u1", "instrument_unresolved")]
    assert result.lots == ()


@pytest.mark.parametrize(
    "type", ["buy", "sell", "transfer_in", "transfer_out", "split"]
)
def test_not_applied_a_share_row_with_no_instrument_at_all_is_unresolved(
    type: str,
) -> None:
    row = entry(type, "2026-01-06", "u1", quantity="10", amount="-5 DKK")

    result = build([row])

    assert reasons(result) == [("u1", "instrument_unresolved")]
    assert cash(result, "2026-01-06") == Decimal(-5)


def test_not_applied_a_dividend_on_an_unresolved_instrument_is_cash_only_and_not_listed() -> (
    None
):
    row = entry(
        "dividend",
        "2026-01-06",
        "u1",
        unresolved=Unresolved.MISSING_ISIN,
        amount="7 DKK",
    )

    result = build([row])

    assert cash(result, "2026-01-06") == Decimal(7)
    assert result.not_applied == ()


@pytest.mark.parametrize(
    "type", ["buy", "sell", "transfer_in", "transfer_out", "split"]
)
def test_not_applied_a_share_row_without_a_quantity_moves_none(type: str) -> None:
    held = buy("b0", "2026-01-01")
    row = entry(type, "2026-01-06", "q1", instrument=A, amount="-5 DKK")

    result = build([held, row])

    assert reasons(result) == [("q1", "quantity_missing")]
    assert quantity(result, A, "2026-01-06") == 10
    assert cash(result, "2026-01-06") == Decimal(-1029 - 5)


def test_not_applied_is_sorted_by_date_then_row_then_reason() -> None:
    rows = [
        entry("unclassified", "2026-02-02", "z", amount="1 DKK"),
        entry("unclassified", "2026-02-02", "a", amount="1 DKK"),
        entry("unclassified", "2026-01-02", "m", amount="1 DKK"),
    ]

    assert reasons(build(rows)) == [
        ("m", "unclassified"),
        ("a", "unclassified"),
        ("z", "unclassified"),
    ]


# T008: lots and the two books (US2, REQ-012 to REQ-015, REQ-017)


def test_cost_every_purchase_has_exactly_one_lot() -> None:
    rows = [buy("b1", "2026-01-06"), buy("b2", "2026-01-07", price="120"), buy("b3", "2026-01-07", instrument=B, ccy="USD", fees="0")]  # fmt: skip

    for method in ("average", "fifo"):
        result = build(rows, method)

        assert sorted(lot.source for lot in result.lots) == ["b1", "b2", "b3"]
        assert all(lot.remaining_quantity == lot.quantity for lot in result.lots)


def test_cost_a_lot_keeps_what_the_row_said() -> None:
    result = build([buy("b1", "2026-01-06")])

    (lot,) = result.lots
    assert (lot.instrument, lot.source, lot.trade_date) == (A, "b1", day("2026-01-06"))
    assert lot.quantity == 10
    assert lot.price == Amount(Decimal(100), DKK)
    assert lot.fees == Amount(Decimal(29), DKK)
    assert lot.amount == Amount(Decimal(-1029), DKK)
    assert lot.cost_trading == Amount(Decimal(1029), DKK)
    assert lot.cost_settlement == Amount(Decimal(1029), DKK)


def test_cost_fees_come_from_fees_then_brokerage_then_nothing() -> None:
    with_fees = entry("buy", "2026-01-06", "k1", instrument=A, quantity="10", price="100 DKK", fees="29 DKK", brokerage="5 DKK", amount="-1029 DKK")  # fmt: skip
    with_brokerage = entry("buy", "2026-01-07", "k2", instrument=A, quantity="10", price="100 DKK", brokerage="5 DKK", amount="-1005 DKK")  # fmt: skip
    with_none = entry("buy", "2026-01-08", "k3", instrument=A, quantity="10", price="100 DKK", amount="-1000 DKK")  # fmt: skip

    result = build([with_fees, with_brokerage, with_none])

    costs = {lot.source: lot.cost_trading for lot in result.lots}
    assert costs == {
        "k1": Amount(Decimal(1029), DKK),
        "k2": Amount(Decimal(1005), DKK),
        "k3": Amount(Decimal(1000), DKK),
    }


def test_cost_the_methods_differ_only_in_cost_and_result() -> None:
    rows = [buy("b1", "2026-01-05"), buy("b2", "2026-01-12", price="120"), sell("s1", "2026-02-02", qty="5")]  # fmt: skip

    average = build(rows, "average")
    fifo = build(rows, "fifo")

    assert [(c.currency, c.balance) for c in average.cash_on(day("2026-02-02"))] == [
        (c.currency, c.balance) for c in fifo.cash_on(day("2026-02-02"))
    ]
    assert [(lot.source, lot.remaining_quantity) for lot in average.lots] == [
        (lot.source, lot.remaining_quantity) for lot in fifo.lots
    ]
    assert average.lots == fifo.lots  # the lot book is the same under both
    assert average.not_applied == fifo.not_applied
    (a,) = average.realised
    (f,) = fifo.realised
    assert a.result_trading != f.result_trading
    a_state = average.position_on(A, day("2026-02-02"))
    f_state = fifo.position_on(A, day("2026-02-02"))
    assert a_state is not None and f_state is not None
    assert (
        a_state.average_cost_trading == f_state.average_cost_trading
    )  # always the average book
    assert a_state.cost_trading != f_state.cost_trading


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_a_closed_position_starts_a_new_average(method: str) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", price="100", fees="0"),
        sell("s1", "2026-02-02", qty="10", price="110", fees="0"),
        buy("b2", "2026-03-02", qty="5", price="200", fees="0"),
        sell("s2", "2026-04-01", qty="1", price="210", fees="0"),
    ]

    result = build(rows, method)

    state = result.position_on(A, day("2026-03-02"))
    assert state is not None
    assert state.cost_trading == Amount(Decimal(1000), DKK)
    assert state.average_cost_trading == Amount(Decimal(1000), DKK)
    first, second = result.realised
    assert first.result_trading == Amount(Decimal(100), DKK)
    assert second.cost_trading == Amount(Decimal(200), DKK)  # not 100: no old average
    assert second.result_trading == Amount(Decimal(10), DKK)


def test_cost_the_closed_position_has_no_cost() -> None:
    result = build([buy("b1", "2026-01-05"), sell("s1", "2026-02-02", qty="10")])

    state = result.position_on(A, day("2026-02-02"))
    assert state is not None
    assert state.quantity == 0
    assert state.cost_trading == Amount(Decimal(0), DKK)
    assert result.positions_on(day("2026-02-02")) == ()


# T009: two currencies and the row's own rate (US3.3, US3.4, REQ-013)


def fx_buy(key: str, on: str, *, fees: str, amount: str, fx: str | None,
           direction: FxDirection | None = FxDirection.AMOUNT_PER_PRICE) -> LedgerEntry:  # fmt: skip
    return entry("buy", on, key, instrument=B, quantity="10", price="50 USD",
                 fees=fees, amount=amount, fx=fx, direction=direction)  # fmt: skip


def test_fx_a_rate_in_the_other_direction_converts_the_other_way() -> None:
    # 0.25 USD for one DKK: 40 DKK of fees are 10 USD
    row = fx_buy("f1", "2026-01-12", fees="40 DKK", amount="-2040 DKK", fx="0.25", direction=FxDirection.PRICE_PER_AMOUNT)  # fmt: skip

    result = build([row])

    (lot,) = result.lots
    assert lot.cost_trading == Amount(Decimal(510), "USD")
    assert lot.cost_settlement == Amount(Decimal(2040), DKK)
    assert result.not_applied == ()


def test_fx_fees_in_the_trading_currency_need_no_rate() -> None:
    row = fx_buy(
        "f1", "2026-01-12", fees="5 USD", amount="-3400 DKK", fx=None, direction=None
    )

    result = build([row])

    (lot,) = result.lots
    assert lot.cost_trading == Amount(Decimal(505), "USD")
    assert lot.cost_settlement == Amount(Decimal(3400), DKK)
    assert result.not_applied == ()


def test_fx_fees_in_a_third_currency_make_the_trading_cost_unavailable() -> None:
    row = fx_buy("f1", "2026-01-12", fees="3 EUR", amount="-3400 DKK", fx="6.8")

    result = build([row])

    (lot,) = result.lots
    assert lot.cost_trading == Unavailable(NotAppliedReason.FX_RATE_MISSING)
    assert lot.cost_settlement == Amount(Decimal(3400), DKK)
    assert reasons(result) == [("f1", "fx_rate_missing")]


def test_fx_without_a_needed_rate_the_trading_figure_is_unavailable_never_a_market_rate() -> (
    None
):
    buy_row = fx_buy(
        "f1", "2026-01-12", fees="34 DKK", amount="-3434 DKK", fx=None, direction=None
    )
    sale = entry("sell", "2026-02-02", "f2", instrument=B, quantity="-4", price="60 USD", fees="35 DKK", amount="1645 DKK")  # fmt: skip

    result = build([buy_row, sale])

    (lot,) = result.lots
    assert lot.cost_trading == Unavailable(NotAppliedReason.FX_RATE_MISSING)
    assert lot.cost_settlement == Amount(Decimal(3434), DKK)
    (realised,) = result.realised
    assert realised.proceeds_trading == Unavailable(NotAppliedReason.FX_RATE_MISSING)
    assert realised.proceeds_settlement == Amount(Decimal(1645), DKK)
    assert realised.result_trading == Unavailable(NotAppliedReason.FX_RATE_MISSING)
    # The settlement figures still work
    assert realised.cost_settlement == Amount(Decimal("1373.6"), DKK)
    assert realised.result_settlement == Amount(Decimal("271.4"), DKK)
    assert reasons(result) == [("f1", "fx_rate_missing"), ("f2", "fx_rate_missing")]


def test_fx_lots_paid_in_two_currencies_make_the_settlement_cost_unavailable_until_it_closes() -> (
    None
):
    first = buy("b1", "2026-01-05", fees="0")
    second = entry("buy", "2026-01-06", "b2", instrument=A, quantity="10", price="100 DKK", amount="-135 EUR", fx="7.4", direction=FxDirection.AMOUNT_PER_PRICE)  # fmt: skip
    close = sell("s1", "2026-02-01", qty="20", fees="0")
    again = buy("b3", "2026-03-01", fees="0")

    for method in ("average", "fifo"):
        result = build([first, second, close, again], method)

        mixed = result.position_on(A, day("2026-01-06"))
        assert mixed is not None
        assert mixed.cost_trading == Amount(Decimal(2000), DKK)
        assert mixed.cost_settlement == Unavailable(NotAppliedReason.MIXED_CURRENCY)
        assert ("b2", "mixed_currency") in reasons(result)
        reopened = result.position_on(A, day("2026-03-01"))
        assert reopened is not None
        assert reopened.cost_settlement == Amount(Decimal(1000), DKK)


# T010: cancellations (US3.5 to US3.7, REQ-003)


def cancelled_buy(key: str, on: str, reversal: bool, ref: tuple[str, ...] | None = ("N1",),
                  amount: str = "1029", cancelled: str = "2026-03-05") -> LedgerEntry:  # fmt: skip
    return entry("buy", on, key, instrument=A, quantity="10", price="100 DKK",
                 fees="29 DKK", amount=f"{amount if reversal else '-' + amount} DKK",
                 reversal=reversal, cancelled_on=cancelled, pair_ref=ref)  # fmt: skip


def test_pairing_a_reversal_on_a_later_date_cancels_the_original_from_its_own_date() -> (
    None
):
    rows = [
        cancelled_buy("o1", "2026-03-02", False),
        cancelled_buy("r1", "2026-03-05", True),
    ]

    result = build(rows)
    early = build(rows, until="2026-03-03")

    assert result.lots == ()
    assert early.lots == ()  # the partner is after `until`, the pair still holds
    assert quantity(result, A, "2026-03-03") is None
    assert cash(result, "2026-03-02") == Decimal(-1029)
    assert cash(result, "2026-03-05") == Decimal(0)
    assert result.not_applied == ()


def test_pairing_does_not_depend_on_the_order_of_the_rows() -> None:
    rows = [
        buy("b0", "2026-01-05"),
        cancelled_buy("o1", "2026-03-02", False),
        cancelled_buy("r1", "2026-03-05", True),
    ]
    first = build(rows)

    shuffled = random.Random(5)
    for _ in range(5):
        shuffled.shuffle(rows)
        assert build(rows) == first


def test_pairing_a_reversal_without_a_partner_is_listed_and_still_counts_in_cash() -> (
    None
):
    result = build([cancelled_buy("r1", "2026-03-05", True)])

    assert reasons(result) == [("r1", "unpaired_reversal")]
    assert cash(result, "2026-03-05") == Decimal(1029)
    assert result.lots == ()


def test_pairing_a_reversal_without_a_pair_ref_is_unpaired() -> None:
    rows = [
        cancelled_buy("o1", "2026-03-02", False, ref=None),
        cancelled_buy("r1", "2026-03-05", True, ref=None),
    ]

    result = build(rows)

    assert reasons(result) == [
        ("o1", "unpaired_cancellation"),
        ("r1", "unpaired_reversal"),
    ]


def test_pairing_a_cancelled_original_without_a_reversal_creates_no_lot_and_is_listed() -> (
    None
):
    result = build([cancelled_buy("o1", "2026-03-02", False)])

    assert reasons(result) == [("o1", "unpaired_cancellation")]
    assert result.lots == ()
    assert result.positions_on(day("2026-03-02")) == ()
    assert cash(result, "2026-03-02") == Decimal(-1029)


def test_pairing_is_by_type_and_pair_ref() -> None:
    other_ref = cancelled_buy("r1", "2026-03-05", True, ref=("N2",))
    other_type = entry("sell", "2026-03-05", "r2", instrument=A, quantity="10", price="100 DKK", amount="1029 DKK", reversal=True, cancelled_on="2026-03-05", pair_ref=("N1",))  # fmt: skip

    result = build([cancelled_buy("o1", "2026-03-02", False), other_ref, other_type])

    assert reasons(result) == [
        ("o1", "unpaired_cancellation"),
        ("r1", "unpaired_reversal"),
        ("r2", "unpaired_reversal"),
    ]


def test_pairing_two_pairs_under_one_pair_ref_and_a_leftover() -> None:
    originals = [cancelled_buy(f"o{n}", f"2026-03-0{n}", False) for n in (1, 2, 3)]
    reversals = [cancelled_buy(f"r{n}", f"2026-03-1{n}", True) for n in (1, 2)]

    result = build([*originals, *reversals])

    # In `dedup_key` order: o1 with r1, o2 with r2, and o3 is left over
    assert reasons(result) == [("o3", "unpaired_cancellation")]
    assert result.lots == ()


def test_pairing_a_cancelled_sale_leaves_position_and_results_alone() -> None:
    sale = entry("sell", "2026-03-02", "o1", instrument=A, quantity="-4", price="130 DKK", fees="29 DKK", amount="491 DKK", cancelled_on="2026-03-03", pair_ref=("N3",))  # fmt: skip
    back = entry("sell", "2026-03-03", "r1", instrument=A, quantity="-4", price="130 DKK", fees="29 DKK", amount="-491 DKK", reversal=True, cancelled_on="2026-03-03", pair_ref=("N3",))  # fmt: skip

    result = build([buy("b0", "2026-01-05"), sale, back])

    assert quantity(result, A, "2026-03-05") == 10
    assert result.realised == ()
    assert cash(result, "2026-03-03") == Decimal(-1029)
    assert result.not_applied == ()


# T011: corporate events and split rows (US3.1, US3.2, US4.1, REQ-007)


def event_rows(on: str, out: tuple[Identity, str], into: tuple[Identity, str], key: str = "x") -> list[LedgerEntry]:  # fmt: skip
    return [
        entry("transfer_out", on, f"{key}1", instrument=out[0], quantity=f"-{out[1]}"),
        entry("transfer_in", on, f"{key}2", instrument=into[0], quantity=into[1]),
    ]


def test_event_no_realised_result_arises() -> None:
    rows = [buy("b1", "2026-01-05"), *event_rows("2026-03-02", (A, "10"), (A, "20"))]

    for method in ("average", "fifo"):
        result = build(rows, method)

        assert result.realised == ()
        assert quantity(result, A, "2026-03-02") == 20


def test_event_a_non_integer_ratio_spreads_exactly_over_the_lots() -> None:
    rows = [
        buy("b1", "2026-01-05", qty="1", price="10", fees="0"),
        buy("b2", "2026-01-06", qty="1", price="20", fees="0"),
        buy("b3", "2026-01-07", qty="1", price="30", fees="0"),
        *event_rows("2026-03-02", (A, "3"), (A, "10")),
    ]

    result = build(rows)

    open_lots = [lot for lot in result.lots if lot.remaining_quantity > 0]
    assert [lot.source for lot in open_lots] == ["b1", "b2", "b3"]
    assert exact_sum([lot.remaining_quantity for lot in open_lots]) == 10
    assert [lot.remaining_cost_trading for lot in open_lots] == [
        Amount(Decimal(10), DKK),
        Amount(Decimal(20), DKK),
        Amount(Decimal(30), DKK),
    ]
    assert [lot.trade_date for lot in open_lots] == [
        day("2026-01-05"),
        day("2026-01-06"),
        day("2026-01-07"),
    ]
    state = result.position_on(A, day("2026-03-02"))
    assert state is not None
    assert state.quantity == 10
    assert state.cost_trading == Amount(Decimal(60), DKK)


def test_event_a_same_day_purchase_takes_part_in_the_split() -> None:
    rows = [
        buy("b1", "2026-03-02", fees="0"),
        *event_rows("2026-03-02", (A, "10"), (A, "20")),
    ]
    first = build(rows)
    reversed_ = build(list(reversed(rows)))

    state = first.position_on(A, day("2026-03-02"))
    assert state is not None
    assert state.quantity == 20
    assert state.cost_trading == Amount(Decimal(1000), DKK)
    assert first == reversed_


def test_event_an_incoming_currency_that_differs_makes_the_trading_cost_unavailable() -> (
    None
):
    abroad = Identity(isin=D2.isin, mic="XETR", currency="EUR")
    rows = [
        buy("b1", "2026-01-05", instrument=D),
        *event_rows("2026-03-02", (D, "10"), (abroad, "10")),
    ]

    result = build(rows)

    state = result.position_on(abroad, day("2026-03-02"))
    assert state is not None
    assert state.cost_trading == Unavailable(NotAppliedReason.CURRENCY_CHANGED)
    assert state.cost_settlement == Amount(Decimal(1029), DKK)
    assert ("x2", "currency_changed") in reasons(result)


def test_event_a_split_row_with_a_negative_quantity_removes_shares() -> None:
    rows = [
        buy("b1", "2026-01-05"),
        entry("split", "2026-03-02", "z1", instrument=A, quantity="-8"),
    ]

    result = build(rows)

    state = result.position_on(A, day("2026-03-02"))
    assert state is not None
    assert state.quantity == 2
    assert state.cost_trading == Amount(Decimal(1029), DKK)
    (lot,) = result.lots
    assert lot.remaining_quantity == 2


def test_event_a_split_row_without_a_position_is_listed() -> None:
    result = build([entry("split", "2026-03-02", "z1", instrument=A, quantity="15")])

    assert reasons(result) == [("z1", "history_incomplete")]
    assert result.positions_on(day("2026-03-02")) == ()


def test_event_transfers_with_cash_are_not_an_event_and_two_ins_alone_are_moves() -> (
    None
):
    rows = [
        buy("b1", "2026-01-05"),
        entry(
            "transfer_out",
            "2026-03-02",
            "x1",
            instrument=A,
            quantity="-10",
            amount="5 DKK",
        ),
        entry(
            "transfer_in",
            "2026-03-02",
            "x2",
            instrument=D,
            quantity="10",
            amount="0 DKK",
        ),
    ]

    result = build(rows)

    assert ("x1", "transferred_out") in reasons(result)
    assert ("x2", "cost_unknown") in reasons(result)
    assert cash(result, "2026-03-02") == Decimal(-1029 + 5)


# T012: moves and missing history (US4.6, US4.7, Edge cases)


def test_move_a_lone_transfer_in_adds_a_lot_of_unknown_cost() -> None:
    row = entry("transfer_in", "2026-02-03", "m1", instrument=A, quantity="7")

    result = build([row])

    (lot,) = result.lots
    unknown = Unavailable(NotAppliedReason.COST_UNKNOWN)
    assert (lot.cost_trading, lot.cost_settlement) == (unknown, unknown)
    state = result.position_on(A, day("2026-02-03"))
    assert state is not None
    assert state.quantity == 7
    assert state.cost_trading == unknown
    assert state.cost_settlement == unknown
    assert reasons(result) == [("m1", "cost_unknown")]


def test_move_a_lone_transfer_out_removes_shares_with_no_result() -> None:
    rows = [buy("b1", "2026-01-05"), buy("b2", "2026-01-06"), entry("transfer_out", "2026-02-03", "m1", instrument=A, quantity="-12")]  # fmt: skip

    for method in ("average", "fifo"):
        result = build(rows, method)

        assert quantity(result, A, "2026-02-03") == 8
        assert result.realised == ()
        assert reasons(result) == [("m1", "transferred_out")]
        assert [lot.remaining_quantity for lot in result.lots] == [
            Decimal(0),
            Decimal(8),
        ]


def test_move_a_transfer_with_cash_outside_a_redemption_counts_its_cash() -> None:
    rows = [buy("b0", "2026-01-05"), entry("transfer_out", "2026-02-03", "m1", instrument=A, quantity="-2", amount="40 DKK")]  # fmt: skip

    result = build(rows)

    assert cash(result, "2026-02-03") == Decimal(-1029 + 40)
    assert quantity(result, A, "2026-02-03") == 8


def test_history_a_sale_of_more_than_is_held_removes_only_what_is_held() -> None:
    rows = [buy("b1", "2026-01-05", qty="4", fees="0"), sell("s1", "2026-02-02", qty="10", price="130", fees="0")]  # fmt: skip

    for method in ("average", "fifo"):
        result = build(rows, method)

        assert quantity(result, A, "2026-02-02") == 0
        assert reasons(result) == [("s1", "history_incomplete")]
        (realised,) = result.realised
        assert realised.quantity == 4
        assert realised.result_trading == Unavailable(
            NotAppliedReason.HISTORY_INCOMPLETE
        )
        assert cash(result, "2026-02-02") == Decimal(-400 + 1300)


def test_history_a_sale_with_nothing_held_never_makes_a_negative_quantity() -> None:
    result = build([sell("s1", "2026-02-02", qty="3")])

    assert quantity(result, A, "2026-02-02") in (None, Decimal(0))
    assert reasons(result) == [("s1", "history_incomplete")]
    assert cash(result, "2026-02-02") == Decimal(3 * 130 - 29)


def test_history_a_transfer_out_of_more_than_is_held_is_listed() -> None:
    rows = [buy("b1", "2026-01-05", qty="4"), entry("transfer_out", "2026-02-03", "m1", instrument=A, quantity="-9")]  # fmt: skip

    result = build(rows)

    assert quantity(result, A, "2026-02-03") == 0
    assert ("m1", "history_incomplete") in reasons(result)


def test_history_an_event_asking_for_more_than_held_makes_the_incoming_cost_unavailable() -> (
    None
):
    rows = [buy("b1", "2026-01-05", qty="4", instrument=D), *event_rows("2026-03-02", (D, "9"), (D2, "9"))]  # fmt: skip

    result = build(rows)

    assert quantity(result, D, "2026-03-02") == 0
    state = result.position_on(D2, day("2026-03-02"))
    assert state is not None
    assert state.quantity == 9
    assert state.cost_trading == Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
    assert ("x1", "history_incomplete") in reasons(result)


def test_history_a_sale_after_moved_in_shares_is_never_partial() -> None:
    known = buy("b1", "2026-01-05", qty="10", fees="0")
    moved = entry("transfer_in", "2026-01-06", "m1", instrument=A, quantity="10")
    small = sell("s1", "2026-02-02", qty="5", fees="0")
    large = sell("s2", "2026-02-03", qty="15", fees="0")
    unavailable = Unavailable(NotAppliedReason.COST_UNKNOWN)

    average = build([known, moved, small], "average")
    assert (
        average.realised[0].result_trading == unavailable
    )  # the position's cost is unknown
    state = average.position_on(A, day("2026-02-02"))
    assert state is not None
    assert state.cost_trading == unavailable

    fifo = build([known, moved, small, large], "fifo")
    first, second = fifo.realised
    # The oldest lot has a known cost: a sale that only takes it has a result
    assert first.result_trading == Amount(Decimal(5 * 130 - 500), DKK)
    assert second.result_trading == unavailable  # it takes the lot of unknown cost
    assert second.result_settlement == unavailable


# T013: redemptions and cost allocations (US4.2 to US4.4, REQ-008)


def redemption_rows(*, lone_arrival: bool = False) -> list[LedgerEntry]:
    """100 E bought for 10,000, then R comes in on 20 April (with E's split transfers
    unless it comes alone), is redeemed for 1,200 on the 21st, and taxed on the 24th."""
    rows = [
        entry("buy", "2026-04-01", "p1", instrument=E, quantity="100", price="100 DKK", fees="0 DKK", amount="-10000 DKK"),
        entry("transfer_in", "2026-04-20", "g3", instrument=R, quantity="100"),
        entry("transfer_out", "2026-04-21", "h1", instrument=R, quantity="-100", amount="1200 DKK"),
        entry("corporate_action", "2026-04-21", "h2", instrument=R, quantity="100", amount="1200 DKK"),
        entry("tax_withheld", "2026-04-24", "t1", instrument=R, quantity="100", amount="-324 DKK"),
    ]  # fmt: skip
    if not lone_arrival:
        rows += [
            entry("transfer_out", "2026-04-20", "g1", instrument=E, quantity="-100"),
            entry("transfer_in", "2026-04-20", "g2", instrument=E, quantity="100"),
        ]
    return rows


def allocation(fraction: str = "0.10", position: int = 1) -> CostAllocation:
    return CostAllocation(position=position, isin=R.isin, original_isin=E.isin,
                          on=day("2026-04-20"), fraction=Decimal(fraction))  # fmt: skip


def test_redemption_the_shares_leave_once_and_the_cash_counts_once() -> None:
    result = build(redemption_rows(), allocations=[allocation()])

    assert quantity(result, R, "2026-04-20") == 100
    assert quantity(result, R, "2026-04-21") == 0
    # Only the corporate_action row's 1,200, then the tax of 324
    assert cash(result, "2026-04-21") == Decimal(-10000 + 1200)
    assert cash(result, "2026-04-24") == Decimal(-10000 + 1200 - 324)
    assert "h1" not in result.applied_to_cash
    assert "h2" in result.applied_to_cash
    # The corporate_action row's quantity is not shares, and neither row is listed
    assert result.not_applied == ()
    (realised,) = result.realised
    assert realised.source == "h2"  # the cash row's key
    assert realised.quantity == 100


def test_redemption_a_pair_with_different_amounts_is_not_a_redemption() -> None:
    rows = [r for r in redemption_rows() if r.row.dedup_key != "h2"]
    rows.append(
        entry(
            "corporate_action",
            "2026-04-21",
            "h2",
            instrument=R,
            quantity="100",
            amount="1199 DKK",
        )
    )

    result = build(rows, allocations=[allocation()])

    assert ("h1", "transferred_out") in reasons(result)
    assert ("h2", "corporate_action") in reasons(result)
    assert result.realised == ()
    assert cash(result, "2026-04-21") == Decimal(-10000 + 1200 + 1199)


def test_redemption_several_candidates_pair_in_row_order() -> None:
    extra_out = entry(
        "transfer_out",
        "2026-04-21",
        "h3",
        instrument=R,
        quantity="-50",
        amount="600 DKK",
    )
    extra_ca = entry(
        "corporate_action",
        "2026-04-21",
        "h4",
        instrument=R,
        quantity="50",
        amount="600 DKK",
    )
    rows = [
        entry("buy", "2026-04-01", "p1", instrument=R, quantity="150", price="10 DKK", fees="0 DKK", amount="-1500 DKK"),
        entry("transfer_out", "2026-04-21", "h1", instrument=R, quantity="-100", amount="1200 DKK"),
        entry("corporate_action", "2026-04-21", "h2", instrument=R, quantity="100", amount="1200 DKK"),
        extra_out,
        extra_ca,
    ]  # fmt: skip

    result = build(rows)

    assert result.not_applied == ()
    assert [r.source for r in result.realised] == ["h2", "h4"]
    assert quantity(result, R, "2026-04-21") == 0


def test_redemption_with_no_entry_leaves_costs_unavailable_and_asks_for_one() -> None:
    result = build(redemption_rows())

    unavailable = Unavailable(NotAppliedReason.ALLOCATION_MISSING)
    state = result.position_on(E, day("2026-04-20"))
    assert state is not None
    assert (state.quantity, state.cost_trading) == (100, unavailable)
    (realised,) = result.realised
    assert realised.cost_trading == unavailable
    assert realised.result_trading == unavailable
    assert realised.proceeds_trading == Amount(Decimal(1200), DKK)
    assert [(g.isin, g.original_isin, g.on) for g in result.allocation_gaps] == [
        (R.isin, E.isin, day("2026-04-20"))
    ]
    assert result.used_allocations == frozenset()
    assert reasons(result) == [("g3", "allocation_missing")]


def test_redemption_an_entry_that_matches_nothing_is_not_used() -> None:
    other = CostAllocation(position=3, isin=D.isin, original_isin=E.isin,
                           on=day("2026-04-20"), fraction=Decimal("0.5"))  # fmt: skip

    result = build(redemption_rows(), allocations=[other, allocation(position=2)])

    assert result.used_allocations == frozenset({2})
    assert result.allocation_gaps == ()


def test_redemption_the_fraction_is_taken_exactly() -> None:
    result = build(redemption_rows(), allocations=[allocation("0.125")])

    (realised,) = result.realised
    assert realised.cost_trading == Amount(Decimal(1250), DKK)
    assert realised.result_trading == Amount(Decimal(-50), DKK)
    state = result.position_on(E, day("2026-04-21"))
    assert state is not None
    assert state.cost_trading == Amount(Decimal(8750), DKK)


def test_redemption_a_lone_arrival_with_an_entry_takes_the_fraction_from_the_original_line() -> (
    None
):
    result = build(redemption_rows(lone_arrival=True), allocations=[allocation()])

    original = result.position_on(E, day("2026-04-20"))
    assert original is not None
    assert (original.quantity, original.cost_trading) == (
        100,
        Amount(Decimal(9000), DKK),
    )
    arrival = result.position_on(R, day("2026-04-20"))
    assert arrival is not None
    assert (arrival.quantity, arrival.cost_trading) == (100, Amount(Decimal(1000), DKK))
    (realised,) = result.realised
    assert realised.result_trading == Amount(Decimal(200), DKK)
    assert result.used_allocations == frozenset({1})
    assert result.not_applied == ()
    # One redemption lot per open lot of the original, with that lot's trade date
    assert [lot.trade_date for lot in result.lots if lot.instrument == R] == [
        day("2026-04-01")
    ]


def test_redemption_a_lone_arrival_without_an_entry_touches_no_other_line() -> None:
    result = build(redemption_rows(lone_arrival=True))

    original = result.position_on(E, day("2026-04-20"))
    assert original is not None
    assert original.cost_trading == Amount(Decimal(10000), DKK)
    arrival = result.position_on(R, day("2026-04-20"))
    assert arrival is not None
    assert arrival.cost_trading == Unavailable(NotAppliedReason.ALLOCATION_MISSING)
    assert reasons(result) == [("g3", "allocation_missing")]
    # The original line is not known, so the entry to copy leaves it blank
    assert [(g.isin, g.original_isin, g.on) for g in result.allocation_gaps] == [
        (R.isin, None, day("2026-04-20"))
    ]
    (realised,) = result.realised
    assert realised.result_trading == Unavailable(NotAppliedReason.ALLOCATION_MISSING)


def test_redemption_two_unallocated_incoming_instruments_ask_for_entries() -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=D, fees="0"),
        entry("transfer_out", "2026-03-02", "x1", instrument=D, quantity="-10"),
        entry("transfer_in", "2026-03-02", "x2", instrument=D2, quantity="5"),
        entry("transfer_in", "2026-03-02", "x3", instrument=E, quantity="5"),
    ]

    result = build(rows)

    unavailable = Unavailable(NotAppliedReason.ALLOCATION_MISSING)
    for each in (D2, E):
        state = result.position_on(each, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == unavailable
    assert sorted((g.isin, g.original_isin) for g in result.allocation_gaps) == sorted(
        [(D2.isin, D.isin), (E.isin, D.isin)]
    )


def test_redemption_an_exchange_with_one_incoming_instrument_needs_no_entry() -> None:
    rows = [
        buy("b1", "2026-01-05", instrument=D),
        *event_rows("2026-03-02", (D, "10"), (D2, "10")),
    ]

    result = build(rows)

    assert result.allocation_gaps == ()
    state = result.position_on(D2, day("2026-03-02"))
    assert state is not None
    assert state.cost_trading == Amount(Decimal(1029), DKK)


# The Nordnet sample, parsed through the real mapping (REQ-009, SC-008, SC-010)

SAMPLE = (
    ROOT / "tests/fixtures/synthetic/brokers/nordnet/transactions-split-redemption.csv"
)


def sample_entries() -> list[LedgerEntry]:
    values = parse_yaml(
        (ROOT / "config/brokers/nordnet.yaml").read_text(encoding="utf-8")
    )
    mapping = BrokerMapping.model_validate(values)
    parsed = parse_export(
        mapping, ExportKind.TRANSACTIONS, SAMPLE.read_bytes(), SecretStr(HASH_KEY)
    )
    assert parsed.errors == ()
    identities = {E.isin: E, R.isin: R}
    return [
        LedgerEntry(row=row, instrument=identities.get(row.isin or ""))  # type: ignore[union-attr]
        for row in parsed.rows
    ]


def test_nordnet_split_redemption_without_an_entry() -> None:
    result = rebuild(sample_entries(), config("average"), day("2026-12-31"))

    assert quantity(result, R, "2026-04-20") == 100
    assert quantity(result, R, "2026-04-21") == 0
    assert cash(result, "2026-04-21") == Decimal(-10000 + 1200)
    assert cash(result, "2026-04-24") == Decimal(-10000 + 1200 - 324)
    assert [(g.isin, g.original_isin) for g in result.allocation_gaps] == [
        (R.isin, E.isin)
    ]
    (realised,) = result.realised
    assert realised.result_trading == Unavailable(NotAppliedReason.ALLOCATION_MISSING)
    # The sample's redemption pair is not listed; only the arrival that needs an entry
    assert [row.reason for row in result.not_applied] == [
        NotAppliedReason.ALLOCATION_MISSING
    ]


def test_nordnet_split_redemption_with_an_entry() -> None:
    entries = sample_entries()
    given = CostAllocation(position=1, isin=R.isin, original_isin=E.isin,
                           on=day("2026-04-20"), fraction=Decimal("0.10"))  # fmt: skip

    for method in ("average", "fifo"):
        result = rebuild(entries, config(method, [given]), day("2026-12-31"))

        assert quantity(result, R, "2026-04-21") == 0
        assert result.not_applied == ()
        (realised,) = result.realised
        assert realised.result_trading == Amount(Decimal(200), DKK)
        state = result.position_on(E, day("2026-12-31"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(9000), DKK)
        assert cash(result, "2026-04-24") == Decimal(-10000 + 1200 - 324)


# Fixes found by the property tests (T014)


def test_cost_a_zero_cost_has_no_currency_of_its_own() -> None:
    """The cost of no shares is a zero, whichever currency it is written in: it never
    makes a result mixed (found by the property test of the cost totals)."""
    shares_of_a_usd_line = entry("sell", "2026-01-05", "s1", instrument=B, quantity="-0", price="10 USD", fees="0 DKK", amount="5 DKK", fx="6.5")  # fmt: skip

    for method in ("average", "fifo"):
        result = build([shares_of_a_usd_line], method)

        (realised,) = result.realised
        assert realised.quantity == 0
        assert realised.result_settlement == Amount(Decimal(5), DKK)


# T023: events with several incoming instruments (US4.8, US4.9, REQ-007)


def several_incoming_rows() -> list[LedgerEntry]:
    """10 D bought for 1,000; on 2 March 10 D go out and 10 D2 and 10 R come in."""
    return [
        buy("b1", "2026-01-05", qty="10", instrument=D, fees="0"),
        entry("transfer_out", "2026-03-02", "x1", instrument=D, quantity="-10"),
        entry("transfer_in", "2026-03-02", "x2", instrument=D2, quantity="10"),
        entry("transfer_in", "2026-03-02", "x3", instrument=R, quantity="10"),
    ]


def share(
    fraction_of: str, isin: str, fraction: str, position: int = 1
) -> CostAllocation:
    return CostAllocation(position=position, isin=isin, original_isin=fraction_of,
                          on=day("2026-03-02"), fraction=Decimal(fraction))  # fmt: skip


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_the_incoming_line_without_an_entry_keeps_the_rest(method: str) -> None:
    result = build(several_incoming_rows(), method, [share(D.isin, R.isin, "0.1")])

    for who, cost in ((D2, 900), (R, 100)):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(cost), DKK)
    assert result.not_applied == ()
    assert result.allocation_gaps == ()


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_entries_for_every_line_that_do_not_sum_to_one_are_incomplete(method: str) -> None:  # fmt: skip
    allocations = [share(D.isin, D2.isin, "0.5"), share(D.isin, R.isin, "0.1", 2)]

    result = build(several_incoming_rows(), method, allocations)

    unavailable = Unavailable(NotAppliedReason.ALLOCATION_INCOMPLETE)
    for who in (D2, R):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.quantity == 10
        assert state.cost_trading == unavailable
        assert state.cost_settlement == unavailable
    assert reasons(result) == [
        ("x2", "allocation_incomplete"),
        ("x3", "allocation_incomplete"),
    ]
    assert result.allocation_gaps == ()
    assert [(g.original_isin, g.on) for g in result.incomplete_allocations] == [
        (D.isin, day("2026-03-02"))
    ]
    assert result.used_allocations == frozenset({1, 2})


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_entries_for_every_line_that_sum_to_one_split_the_cost(method: str) -> None:  # fmt: skip
    allocations = [share(D.isin, D2.isin, "0.9"), share(D.isin, R.isin, "0.1", 2)]

    result = build(several_incoming_rows(), method, allocations)

    for who, cost in ((D2, 900), (R, 100)):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(cost), DKK)
    assert result.not_applied == ()
    assert result.incomplete_allocations == ()


# T030: a rest that would be zero or negative (REQ-007, US4-AS9 last sentence)


def three_incoming_rows() -> list[LedgerEntry]:
    return [
        *several_incoming_rows(),
        entry("transfer_in", "2026-03-02", "x4", instrument=R2, quantity="10"),
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
@pytest.mark.parametrize(("first", "second"), [("0.6", "0.5"), ("0.9", "0.1")])
def test_event_a_rest_of_zero_or_less_is_incomplete_and_never_a_number(
    method: str, first: str, second: str
) -> None:
    allocations = [share(D.isin, R.isin, first), share(D.isin, R2.isin, second, 2)]

    result = build(three_incoming_rows(), method, allocations)

    unavailable = Unavailable(NotAppliedReason.ALLOCATION_INCOMPLETE)
    for who in (D2, R, R2):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.quantity == 10
        assert state.cost_trading == unavailable
        assert state.cost_settlement == unavailable
    assert reasons(result) == [
        ("x2", "allocation_incomplete"),
        ("x3", "allocation_incomplete"),
        ("x4", "allocation_incomplete"),
    ]
    assert result.allocation_gaps == ()
    assert [(g.original_isin, g.on) for g in result.incomplete_allocations] == [
        (D.isin, day("2026-03-02"))
    ]
    assert result.used_allocations == frozenset({1, 2})


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_a_positive_rest_is_still_kept_by_the_line_without_an_entry(
    method: str,
) -> None:
    allocations = [share(D.isin, R.isin, "0.6"), share(D.isin, R2.isin, "0.3", 2)]

    result = build(three_incoming_rows(), method, allocations)

    for who, cost in ((D2, 100), (R, 600), (R2, 300)):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(cost), DKK)
    assert result.not_applied == ()
    assert result.incomplete_allocations == ()


# T033: an entry matches by incoming ISIN, original ISIN and date (REQ-010)


def two_original_rows() -> list[LedgerEntry]:
    """10 D bought for 1,000 and 10 A for 500. On 2 March both go out, and 10 D2 and
    10 R come in."""
    return [
        buy("b1", "2026-01-05", qty="10", instrument=D, fees="0"),
        buy("b2", "2026-01-06", qty="10", price="50", instrument=A, fees="0"),
        entry("transfer_out", "2026-03-02", "x1", instrument=D, quantity="-10"),
        entry("transfer_out", "2026-03-02", "x2", instrument=A, quantity="-10"),
        entry("transfer_in", "2026-03-02", "x3", instrument=D2, quantity="10"),
        entry("transfer_in", "2026-03-02", "x4", instrument=R, quantity="10"),
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_one_incoming_line_takes_fractions_from_two_original_lines(
    method: str,
) -> None:
    allocations = [share(D.isin, R.isin, "0.5"), share(A.isin, R.isin, "0.2", 2)]

    result = build(two_original_rows(), method, allocations)

    # R: half of D's 1,000 and a fifth of A's 500. D2 keeps the rest of each
    for who, cost in ((R, 600), (D2, 900)):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(cost), DKK)
        assert state.cost_settlement == Amount(Decimal(cost), DKK)
    assert result.used_allocations == frozenset({1, 2})
    assert result.not_applied == ()
    assert result.allocation_gaps == ()
    assert result.incomplete_allocations == ()


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_an_entry_names_its_original_line_and_no_other(method: str) -> None:
    """An entry for D does not give R a share of A, and is used once."""
    allocations = [share(D.isin, R.isin, "0.5")]

    result = build(two_original_rows(), method, allocations)

    for who, cost in ((R, 500), (D2, 1000)):  # D2 keeps the rest of D and all of A
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.cost_trading == Amount(Decimal(cost), DKK)
    assert result.used_allocations == frozenset({1})


# T031: the cost that leaves without a sale and without carrying over (US5-AS1)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_left_a_move_out_of_two_of_ten_keeps_800_and_records_200(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", fees="0"),
        entry(
            "transfer_out",
            "2026-02-02",
            "m1",
            instrument=A,
            quantity="-2",
            amount="0 DKK",
        ),  # fmt: skip
    ]

    result = build(rows, method)

    state = result.position_on(A, day("2026-02-02"))
    assert state is not None
    assert state.quantity == 8
    assert state.cost_trading == Amount(Decimal(800), DKK)
    assert state.cost_settlement == Amount(Decimal(800), DKK)
    (left,) = result.cost_left
    assert left.source == "m1"
    assert left.instrument == A
    assert left.on == day("2026-02-02")
    assert left.reason is NotAppliedReason.TRANSFERRED_OUT
    assert left.cost_trading == Amount(Decimal(200), DKK)
    assert left.cost_settlement == Amount(Decimal(200), DKK)
    assert result.realised == ()


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_left_a_move_out_of_more_than_held_takes_what_is_held(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", fees="0"),
        entry(
            "transfer_out",
            "2026-02-02",
            "m1",
            instrument=A,
            quantity="-12",
            amount="0 DKK",
        ),  # fmt: skip
    ]

    result = build(rows, method)

    (left,) = result.cost_left
    assert left.reason is NotAppliedReason.TRANSFERRED_OUT
    assert left.cost_trading == Amount(Decimal(1000), DKK)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_left_an_event_that_asks_for_more_than_held_loses_the_carried_cost(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=D, fees="0"),
        entry("transfer_out", "2026-03-02", "x1", instrument=D, quantity="-12"),
        entry("transfer_in", "2026-03-02", "x2", instrument=D2, quantity="12"),
    ]

    result = build(rows, method)

    state = result.position_on(D2, day("2026-03-02"))
    assert state is not None
    assert state.cost_trading == Unavailable(NotAppliedReason.HISTORY_INCOMPLETE)
    (left,) = result.cost_left
    assert left.source == "x1"
    assert left.instrument == D
    assert left.reason is NotAppliedReason.HISTORY_INCOMPLETE
    assert left.cost_trading == Amount(Decimal(1000), DKK)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_left_a_split_row_to_zero_records_the_cost_it_dropped(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", fees="0"),
        entry("split", "2026-03-02", "z1", instrument=A, quantity="-10"),
    ]

    result = build(rows, method)

    (left,) = result.cost_left
    assert left.source == "z1"
    assert left.instrument == A
    assert left.reason is NotAppliedReason.HISTORY_INCOMPLETE
    assert left.cost_trading == Amount(Decimal(1000), DKK)
    assert left.cost_settlement == Amount(Decimal(1000), DKK)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_cost_left_a_sale_and_an_ordinary_event_leave_nothing_here(
    method: str,
) -> None:
    """A sale's cost is in its realised result, and an event carries its cost over."""
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=D, fees="0"),
        sell("s1", "2026-02-02", qty="4", instrument=D),
        entry("transfer_out", "2026-03-02", "x1", instrument=D, quantity="-6"),
        entry("transfer_in", "2026-03-02", "x2", instrument=D2, quantity="6"),
    ]

    result = build(rows, method)

    assert result.cost_left == ()


# T025: a split to 0 and a fee of 0 (edge cases)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_edge_a_split_row_that_takes_a_position_to_exactly_zero_is_listed(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05"),
        entry("split", "2026-03-02", "z1", instrument=A, quantity="-10"),
        buy("b2", "2026-04-06", qty="5", price="120", fees="0"),
    ]

    result = build(rows, method)

    assert reasons(result) == [("z1", "history_incomplete")]
    assert result.realised == ()
    # The position is closed and its cost basis has left with it
    closed = result.position_on(A, day("2026-03-02"))
    assert closed is not None
    assert closed.quantity == 0
    assert closed.cost_trading == Amount(Decimal(0), DKK)
    assert closed.cost_settlement == Amount(Decimal(0), DKK)
    assert closed.average_cost_trading == Amount(Decimal(0), DKK)
    # A later purchase starts a fresh cost basis
    fresh = result.position_on(A, day("2026-04-06"))
    assert fresh is not None
    assert fresh.quantity == 5
    assert fresh.cost_trading == Amount(Decimal(600), DKK)
    assert fresh.average_cost_trading == Amount(Decimal(600), DKK)


@pytest.mark.parametrize("currency", ["DKK", "EUR"])
def test_edge_a_fee_of_zero_never_needs_a_rate(currency: str) -> None:
    bought = entry("buy", "2026-01-12", "f1", instrument=B, quantity="10", price="50 USD", fees=f"0 {currency}", amount="-3400 DKK")  # fmt: skip
    sold = entry("sell", "2026-02-02", "f2", instrument=B, quantity="-4", price="60 USD", fees=f"0 {currency}", amount="1600 DKK")  # fmt: skip

    result = build([bought, sold])

    (lot,) = result.lots
    assert lot.cost_trading == Amount(Decimal(500), "USD")
    (realised,) = result.realised
    assert realised.proceeds_trading == Amount(Decimal(240), "USD")
    assert realised.result_trading == Amount(Decimal(40), "USD")
    assert result.not_applied == ()


# T036: one rule for any number of incoming lines without an entry (REQ-007)


def four_incoming_rows() -> list[LedgerEntry]:
    """10 D (1,000) go out on 2 March; D2, R, R2 and R3 come in."""
    return [
        *three_incoming_rows(),
        entry("transfer_in", "2026-03-02", "x5", instrument=R3, quantity="10"),
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_two_lines_without_an_entry_and_fractions_over_one_are_incomplete(
    method: str,
) -> None:
    """R and R2 take 0.6 each: 1,200 out of 1,000, and D2 and R3 have no entry."""
    allocations = [share(D.isin, R.isin, "0.6"), share(D.isin, R2.isin, "0.6", 2)]

    result = build(four_incoming_rows(), method, allocations)

    unavailable = Unavailable(NotAppliedReason.ALLOCATION_INCOMPLETE)
    for who in (D2, R, R2, R3):
        state = result.position_on(who, day("2026-03-02"))
        assert state is not None
        assert state.quantity == 10
        assert state.cost_trading == unavailable
        assert state.cost_settlement == unavailable
    assert reasons(result) == [
        ("x2", "allocation_incomplete"),
        ("x3", "allocation_incomplete"),
        ("x4", "allocation_incomplete"),
        ("x5", "allocation_incomplete"),
    ]
    assert result.allocation_gaps == ()
    assert [(g.original_isin, g.on) for g in result.incomplete_allocations] == [
        (D.isin, day("2026-03-02"))
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_two_lines_without_an_entry_and_fractions_summing_to_one_are_incomplete(
    method: str,
) -> None:
    allocations = [share(D.isin, R.isin, "0.9"), share(D.isin, R2.isin, "0.1", 2)]

    result = build(four_incoming_rows(), method, allocations)

    assert [(g.original_isin, g.on) for g in result.incomplete_allocations] == [
        (D.isin, day("2026-03-02"))
    ]
    assert result.allocation_gaps == ()
    assert {row.reason for row in result.not_applied} == {
        NotAppliedReason.ALLOCATION_INCOMPLETE
    }


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_two_lines_without_an_entry_and_fractions_below_one_stay_missing(
    method: str,
) -> None:
    allocations = [share(D.isin, R.isin, "0.3"), share(D.isin, R2.isin, "0.3", 2)]

    result = build(four_incoming_rows(), method, allocations)

    assert result.incomplete_allocations == ()
    assert {row.reason for row in result.not_applied} == {
        NotAppliedReason.ALLOCATION_MISSING
    }
    assert [g.isin for g in result.allocation_gaps] == [D2.isin, R3.isin]


# T037: a spin-off is a lone arrival (REQ-024, US4-AS10, research R8)


def spin_off_rows(**changes: str) -> list[LedgerEntry]:
    """10 M bought for 1,000; on 2 March a `corporate_action` row of 5 S."""
    fields = {"type": "corporate_action", "quantity": "5", "amount": "0 DKK"} | changes
    return [
        buy("b1", "2026-01-05", qty="10", instrument=M, fees="0"),
        entry(
            fields.pop("type"),
            "2026-03-02",
            "sp1",
            instrument=S,
            **fields,  # type: ignore[arg-type]
        ),
    ]


def spin_off_entry(fraction: str = "0.2") -> CostAllocation:
    return CostAllocation(position=1, isin=S.isin, original_isin=M.isin,
                          on=day("2026-03-02"), fraction=Decimal(fraction))  # fmt: skip


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_spin_off_without_an_entry_asks_for_one_and_changes_no_other_line(
    method: str,
) -> None:
    result = build(spin_off_rows(), method)

    assert quantity(result, S, "2026-03-02") == 5
    state = result.position_on(S, day("2026-03-02"))
    assert state is not None
    assert state.cost_trading == Unavailable(NotAppliedReason.ALLOCATION_MISSING)
    held = result.position_on(M, day("2026-03-02"))
    assert held is not None
    assert held.cost_trading == Amount(Decimal(1000), DKK)
    assert reasons(result) == [("sp1", "allocation_missing")]
    # The original line is unknown: its ISIN is left blank
    assert [(g.isin, g.original_isin, g.on) for g in result.allocation_gaps] == [
        (S.isin, None, day("2026-03-02"))
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_spin_off_with_an_entry_keeps_the_original_shares_and_dates(
    method: str,
) -> None:
    result = build(spin_off_rows(), method, [spin_off_entry()])

    assert quantity(result, M, "2026-03-02") == 10
    (lot,) = [lot for lot in result.lots if lot.instrument == S]
    assert lot.trade_date == day("2026-01-05")
    assert lot.remaining_quantity == 5
    assert lot.cost_trading == Amount(Decimal(200), DKK)
    assert result.not_applied == ()
    assert result.allocation_gaps == ()
    assert result.used_allocations == frozenset({1})


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "10 DKK"},
        {"quantity": "0"},
        {"quantity": "-5"},
    ],
)
def test_spin_off_other_corporate_action_rows_stay_listed_corporate_action(
    changes: dict[str, str],
) -> None:
    result = build(spin_off_rows(**changes), "average", [spin_off_entry()])

    assert result.position_on(S, day("2026-03-02")) is None
    assert reasons(result) == [("sp1", "corporate_action")]
    assert result.used_allocations == frozenset()


@pytest.mark.parametrize("method", ["average", "fifo"])
@pytest.mark.parametrize(
    "unresolved", [Unresolved.MISSING_ISIN, Unresolved.AMBIGUOUS_ISIN]
)
def test_spin_off_an_unresolved_row_is_listed_instrument_unresolved_alone(
    method: str, unresolved: Unresolved
) -> None:
    """REQ-004: no shares move, no entry is used, no allocation gap is asked for."""
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=M, fees="0"),
        entry(
            "corporate_action",
            "2026-03-02",
            "sp1",
            unresolved=unresolved,
            quantity="5",
            amount="0 DKK",
        ),
    ]

    result = build(rows, method, [spin_off_entry()])

    assert reasons(result) == [("sp1", "instrument_unresolved")]
    assert result.allocation_gaps == ()
    assert result.used_allocations == frozenset()
    assert quantity(result, M, "2026-03-02") == 10
    held = result.position_on(M, day("2026-03-02"))
    assert held is not None
    assert held.cost_trading == Amount(Decimal(1000), DKK)
    assert [lot.instrument for lot in result.lots] == [M]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_spin_off_an_unresolved_row_without_an_entry_asks_for_no_entry(
    method: str,
) -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=M, fees="0"),
        entry(
            "corporate_action",
            "2026-03-02",
            "sp1",
            unresolved=Unresolved.MISSING_ISIN,
            quantity="5",
        ),
    ]

    result = build(rows, method)

    assert reasons(result) == [("sp1", "instrument_unresolved")]
    assert result.allocation_gaps == ()


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_spin_off_once_resolved_the_same_row_is_a_spin_off(method: str) -> None:
    result = build(spin_off_rows(), method, [spin_off_entry()])

    assert reasons(result) == []
    assert quantity(result, S, "2026-03-02") == 5
    assert result.used_allocations == frozenset({1})


def test_spin_off_a_corporate_action_without_a_quantity_stays_listed() -> None:
    rows = [
        buy("b1", "2026-01-05", qty="10", instrument=M, fees="0"),
        entry("corporate_action", "2026-03-02", "sp1", instrument=S),
    ]

    result = build(rows, "average", [spin_off_entry()])

    assert result.position_on(S, day("2026-03-02")) is None
    assert reasons(result) == [("sp1", "corporate_action")]


def test_spin_off_a_redemption_pair_is_not_a_spin_off() -> None:
    """The `corporate_action` row of a redemption carries cash and is not an arrival."""
    result = build(redemption_rows(), "average")

    assert all(row.source != "h2" for row in result.not_applied)
    assert quantity(result, R, "2026-04-21") == 0


def test_spin_off_the_nordnet_fission_indlaeg_row_is_applied_as_a_spin_off() -> None:
    values = parse_yaml(
        (ROOT / "config/brokers/nordnet.yaml").read_text(encoding="utf-8")
    )
    parsed = parse_export(
        BrokerMapping.model_validate(values),
        ExportKind.TRANSACTIONS,
        (
            ROOT / "tests/fixtures/synthetic/brokers/nordnet/transactions.csv"
        ).read_bytes(),
        SecretStr(HASH_KEY),
    )
    assert parsed.errors == ()
    spin = [row for row in parsed.rows if row.ticker == "SYNSP"]  # type: ignore[union-attr]
    (row,) = spin
    assert row.type.value == "corporate_action"
    entries = [
        LedgerEntry(row=row, instrument=S if row.ticker == "SYNSP" else None)  # type: ignore[union-attr]
        for row in parsed.rows
    ]

    result = rebuild(entries, config("average"), day("2026-12-31"))

    assert quantity(result, S, "2026-04-07") == 2
    assert (row.dedup_key, "allocation_missing") in reasons(result)
    assert (row.dedup_key, "corporate_action") not in reasons(result)
    assert [(g.isin, g.original_isin) for g in result.allocation_gaps] == [
        (S.isin, None)
    ]


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_event_entries_that_sum_to_one_lose_nothing_when_the_cost_does_not_divide(
    method: str,
) -> None:
    """200 of cost over 3.5 shares: 2.5 of them carry 200 x 2.5 / 3.5, which has no exact
    decimal. Shared 0.25 and 0.75, the parts still add up to the carried cost."""
    rows = [
        buy("b1", "2026-01-01", qty="1", fees="0", instrument=C),
        buy("b2", "2026-01-02", qty="1", fees="0", instrument=C),
        entry("transfer_out", "2026-01-02", "x1", instrument=C, quantity="-1"),
        entry("transfer_in", "2026-01-02", "x2", instrument=C, quantity="2.5"),
        entry("transfer_out", "2026-01-03", "x3", instrument=C, quantity="-2.5"),
        entry("transfer_in", "2026-01-03", "x4", instrument=A, quantity="1"),
        entry("transfer_in", "2026-01-03", "x5", instrument=R, quantity="2.5"),
    ]  # fmt: skip
    entries = [
        CostAllocation(1, A.isin, C.isin, day("2026-01-03"), Decimal("0.25")),
        CostAllocation(2, R.isin, C.isin, day("2026-01-03"), Decimal("0.75")),
    ]

    result = build(rows, method, entries)

    costs = []
    for who in (A, C, R):
        state = result.position_on(who, day("2026-01-03"))
        assert state is not None
        assert isinstance(state.cost_trading, Amount)
        costs.append(state.cost_trading.value)
    assert exact_sum(costs) == 200
    assert result.not_applied == ()


# `cash_only`: the rows applied to cash only, for the fees of spec 016 (research R9)


def test_cash_only_lists_exactly_the_paired_rows_of_a_cancelled_buy() -> None:
    case = load_cases()["us3_cancelled_buy"]

    result = build(case_entries(case))

    assert result.cash_only == frozenset({"c1", "c2"})


def test_cash_only_lists_exactly_the_paired_rows_of_a_dividend_reversal() -> None:
    case = load_cases()["us3_dividend_reversal"]

    result = build(case_entries(case))

    # The buy `v0` is an ordinary trade
    assert result.cash_only == frozenset({"v1", "v2"})


def test_cash_only_lists_an_unpaired_reversal_and_an_unpaired_cancellation() -> None:
    rows = [
        cancelled_buy("o1", "2026-03-02", False),
        cancelled_buy("r2", "2026-03-05", True, ref=("N9",)),
    ]

    assert build(rows).cash_only == frozenset({"o1", "r2"})


def test_cash_only_does_not_list_an_ordinary_buy() -> None:
    result = build([buy("b0", "2026-01-05")])

    assert result.cash_only == frozenset()


def test_cash_only_is_empty_without_rows() -> None:
    assert build([]).cash_only == frozenset()


# The moves (spec 034, data-model.md "Move"): shares that came from or went outside


def _moves(result: Rebuild) -> list[tuple[str, str, str, bool]]:
    return [
        (move.source, move.instrument.isin, str(move.quantity), move.incoming)
        for move in result.moves
    ]


def test_shares_moved_in_and_out_are_moves() -> None:
    result = build(
        [
            entry(
                "buy",
                "2026-01-02",
                "b1",
                instrument=A,
                quantity="10",
                price="100 DKK",
                amount="-1000 DKK",
            ),
            entry("transfer_in", "2026-02-02", "t1", instrument=C, quantity="4"),
            entry("transfer_out", "2026-03-02", "t2", instrument=A, quantity="-3"),
        ]  # fmt: skip
    )

    assert _moves(result) == [
        ("t1", C.isin, "4", True),
        ("t2", A.isin, "3", False),
    ]
    assert [move.on for move in result.moves] == [date(2026, 2, 2), date(2026, 3, 2)]


def test_a_move_out_of_more_than_is_held_applies_what_is_held() -> None:
    result = build(
        [
            entry(
                "buy",
                "2026-01-02",
                "b1",
                instrument=A,
                quantity="2",
                price="100 DKK",
                amount="-200 DKK",
            ),
            entry("transfer_out", "2026-03-02", "t2", instrument=A, quantity="-5"),
        ]  # fmt: skip
    )

    assert _moves(result) == [("t2", A.isin, "2", False)]


def test_an_event_a_split_a_redemption_and_a_spin_off_are_no_moves() -> None:
    result = build(
        [
            entry(
                "buy",
                "2026-01-02",
                "b1",
                instrument=A,
                quantity="10",
                price="100 DKK",
                amount="-1000 DKK",
            ),
            entry(
                "split", "2026-02-02", "s1", instrument=A, quantity="10", price="1 DKK"
            ),
            # A share exchange booked as a corporate event
            entry("transfer_out", "2026-03-02", "e1", instrument=A, quantity="-20"),
            entry("transfer_in", "2026-03-02", "e2", instrument=D, quantity="20"),
            # A spin-off arrival
            entry("corporate_action", "2026-04-02", "c1", instrument=E, quantity="5"),
            # A redemption: shares out and cash with one amount
            entry(
                "transfer_out",
                "2026-05-02",
                "r1",
                instrument=D,
                quantity="-20",
                amount="900 DKK",
            ),
            entry(
                "corporate_action", "2026-05-02", "r2", instrument=D, amount="900 DKK"
            ),
        ]  # fmt: skip
    )

    assert result.moves == ()
