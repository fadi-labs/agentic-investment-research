"""The canonical row types of a broker export."""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.domain.portfolio.broker_export import (
    AMOUNT_FIELDS,
    CURRENCY_FIELDS,
    DATE_FIELDS,
    NEEDS_INSTRUMENT,
    NEEDS_QUANTITY_AND_PRICE,
    REQUIRED_FIELDS,
    Amount,
    ExportKind,
    FxDirection,
    HoldingRow,
    ParseResult,
    RowError,
    RowWarning,
    TransactionType,
)


def holding() -> HoldingRow:
    return HoldingRow(
        row_number=2,
        account_ref=None,
        name="Synthetic A/S",
        isin=None,
        ticker=None,
        exchange=None,
        currency="DKK",
        quantity=Decimal(10),
        avg_cost=Amount(Decimal("1.50"), "DKK"),
        last_price=None,
        as_of=date(2026, 1, 2),
    )


def test_enums_hold_exactly_the_values_of_the_data_model() -> None:
    assert [k.value for k in ExportKind] == ["holdings", "transactions"]
    assert [t.value for t in TransactionType] == [
        "buy",
        "sell",
        "dividend",
        "interest",
        "fee",
        "tax_withheld",
        "deposit",
        "withdrawal",
        "transfer_in",
        "transfer_out",
        "split",
        "corporate_action",
        "unclassified",
    ]
    assert [d.value for d in FxDirection] == ["amount_per_price", "price_per_amount"]


def test_field_sets_match_the_spec() -> None:
    assert REQUIRED_FIELDS[ExportKind.HOLDINGS] == {
        "name",
        "currency",
        "quantity",
        "avg_cost",
    }
    assert REQUIRED_FIELDS[ExportKind.TRANSACTIONS] == {
        "trade_date",
        "type",
        "amount",
        "amount_currency",
    }
    assert AMOUNT_FIELDS == {
        "avg_cost",
        "last_price",
        "amount",
        "price",
        "fees",
        "brokerage",
        "cost_basis",
        "realised_result",
    }
    assert CURRENCY_FIELDS == {
        "currency",
        "amount_currency",
        "price_currency",
        "fees_currency",
        "brokerage_currency",
        "cost_basis_currency",
        "realised_result_currency",
    }
    assert DATE_FIELDS == {
        "as_of",
        "trade_date",
        "settle_date",
        "booking_date",
        "cancelled_on",
    }
    assert {t.value for t in NEEDS_QUANTITY_AND_PRICE} == {"buy", "sell", "split"}
    assert {t.value for t in NEEDS_INSTRUMENT} == {
        "buy",
        "sell",
        "dividend",
        "split",
        "corporate_action",
    }


def test_result_with_errors_has_no_rows() -> None:
    error = RowError(ExportKind.HOLDINGS, 3, "Antal", "required field is empty")
    with pytest.raises(ValueError, match="no rows"):
        ParseResult("nordnet", ExportKind.HOLDINGS, 1, (holding(),), (), (error,))

    result = ParseResult("nordnet", ExportKind.HOLDINGS, 1, (), (), (error,))
    assert result.errors == (error,)
    assert ParseResult("nordnet", ExportKind.HOLDINGS, 1, (holding(),), (), ()).rows


def test_errors_and_warnings_read_as_in_the_contract() -> None:
    kind = ExportKind.TRANSACTIONS
    assert str(RowError(kind, 7, "Beløb", "not a number in the mapping's style")) == (
        "transactions, row 7, Beløb: not a number in the mapping's style"
    )
    assert str(RowError(kind, 14, None, "has 29 fields; the header has 30")) == (
        "transactions, row 14: has 29 fields; the header has 30"
    )
    assert str(RowError(kind, None, None, "not valid utf-16")) == (
        "transactions: not valid utf-16"
    )
    assert str(RowWarning(kind, 21, "unreadable type")) == (
        "transactions, row 21: unreadable type"
    )


def test_a_warning_may_be_about_the_whole_file() -> None:
    """Spec 009: a file-level warning has no row. Row warnings read as before."""
    whole = RowWarning(ExportKind.HOLDINGS, None, "no holdings: the snapshot is empty")

    assert whole.row is None
    assert str(whole) == "holdings: no holdings: the snapshot is empty"
    assert str(RowWarning(ExportKind.HOLDINGS, 3, "x")) == "holdings, row 3: x"
