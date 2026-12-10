"""Canonical rows read from a broker export, and the rules every row must meet.

The rows are plain values: dates, exact decimals with their currency, and text. Errors
and warnings name the export kind, the row and the column, never a cell's content.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class ExportKind(StrEnum):
    HOLDINGS = "holdings"
    TRANSACTIONS = "transactions"


class TransactionType(StrEnum):
    BUY = "buy"
    SELL = "sell"
    DIVIDEND = "dividend"
    INTEREST = "interest"
    FEE = "fee"
    TAX_WITHHELD = "tax_withheld"
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    TRANSFER_IN = "transfer_in"
    TRANSFER_OUT = "transfer_out"
    SPLIT = "split"
    CORPORATE_ACTION = "corporate_action"
    UNCLASSIFIED = "unclassified"


class FxDirection(StrEnum):
    """How to read `fx_rate`. Nothing is converted at import."""

    AMOUNT_PER_PRICE = "amount_per_price"  # amount currency for one price currency
    PRICE_PER_AMOUNT = "price_per_amount"


@dataclass(frozen=True)
class Amount:
    value: Decimal
    currency: str  # three capital letters


@dataclass(frozen=True, kw_only=True)
class HoldingRow:
    row_number: int
    account_ref: str | None
    name: str
    isin: str | None
    ticker: str | None
    exchange: str | None
    currency: str  # the trading currency, also that of `avg_cost`
    quantity: Decimal
    avg_cost: Amount
    last_price: Amount | None
    as_of: date | None


@dataclass(frozen=True, kw_only=True)
class TransactionRow:
    row_number: int
    dedup_key: str
    broker_txn_id: str | None
    account_ref: str | None
    trade_date: date
    settle_date: date | None
    booking_date: date | None
    type: TransactionType
    reversal: bool  # the row cancels an earlier one
    isin: str | None
    ticker: str | None
    name: str | None
    quantity: Decimal | None
    price: Amount | None
    fees: Amount | None
    brokerage: Amount | None
    cost_basis: Amount | None
    realised_result: Amount | None
    amount: Amount
    fx_rate: Decimal | None
    fx_direction: FxDirection | None
    cancelled_on: date | None
    pair_ref: tuple[str, ...] | None
    text: str | None


@dataclass(frozen=True)
class RowError:
    """A problem in a row, or in the whole file when `row` is None."""

    kind: ExportKind
    row: int | None
    column: str | None  # the header name, or "position <n>" where the header repeats
    reason: str

    def __str__(self) -> str:
        place = ", ".join(
            [str(self.kind)]
            + ([f"row {self.row}"] if self.row is not None else [])
            + ([self.column] if self.column is not None else [])
        )
        return f"{place}: {self.reason}"


@dataclass(frozen=True)
class RowWarning:
    """Something to know about a row, or about the whole file when `row` is None."""

    kind: ExportKind
    row: int | None
    reason: str

    def __str__(self) -> str:
        place = str(self.kind) if self.row is None else f"{self.kind}, row {self.row}"
        return f"{place}: {self.reason}"


@dataclass(frozen=True)
class ParseResult:
    broker: str
    kind: ExportKind
    mapping_version: int
    rows: tuple[HoldingRow, ...] | tuple[TransactionRow, ...]
    warnings: tuple[RowWarning, ...]
    errors: tuple[RowError, ...]
    # The rows read without an error, even when other rows had one: a caller may
    # check them for errors of its own, so that a report lists every error, but
    # never stores them. Without errors they are `rows`
    readable_rows: tuple[HoldingRow, ...] | tuple[TransactionRow, ...] = ()

    def __post_init__(self) -> None:
        # A file with any error must not give a single row
        if self.errors and self.rows:
            raise ValueError("a result with errors must have no rows")


HOLDING_FIELDS = frozenset(
    {
        "account_ref",
        "name",
        "isin",
        "ticker",
        "exchange",
        "currency",
        "quantity",
        "avg_cost",
        "last_price",
        "as_of",
    }
)
TRANSACTION_FIELDS = frozenset(
    {
        "account_ref",
        "broker_txn_id",
        "trade_date",
        "settle_date",
        "booking_date",
        "type",
        "isin",
        "ticker",
        "name",
        "quantity",
        "price",
        "price_currency",
        "fees",
        "fees_currency",
        "brokerage",
        "brokerage_currency",
        "amount",
        "amount_currency",
        "fx_rate",
        "cost_basis",
        "cost_basis_currency",
        "realised_result",
        "realised_result_currency",
        "cancelled_on",
        "text",
    }
)
# The canonical fields a mapping may bind, per kind
FIELDS: dict[ExportKind, frozenset[str]] = {
    ExportKind.HOLDINGS: HOLDING_FIELDS,
    ExportKind.TRANSACTIONS: TRANSACTION_FIELDS,
}
REQUIRED_FIELDS: dict[ExportKind, frozenset[str]] = {
    ExportKind.HOLDINGS: frozenset({"name", "currency", "quantity", "avg_cost"}),
    ExportKind.TRANSACTIONS: frozenset(
        {"trade_date", "type", "amount", "amount_currency"}
    ),
}
AMOUNT_FIELDS = frozenset(
    {
        "avg_cost",
        "last_price",
        "amount",
        "price",
        "fees",
        "brokerage",
        "cost_basis",
        "realised_result",
    }
)
CURRENCY_FIELDS = frozenset(
    {
        "currency",
        "amount_currency",
        "price_currency",
        "fees_currency",
        "brokerage_currency",
        "cost_basis_currency",
        "realised_result_currency",
    }
)
DATE_FIELDS = frozenset(
    {"as_of", "trade_date", "settle_date", "booking_date", "cancelled_on"}
)
NUMBER_FIELDS = AMOUNT_FIELDS | {"quantity", "fx_rate"}
NEEDS_QUANTITY_AND_PRICE = frozenset(
    {TransactionType.BUY, TransactionType.SELL, TransactionType.SPLIT}
)
# At least one of `INSTRUMENT_FIELDS`
NEEDS_INSTRUMENT = frozenset(
    {
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.DIVIDEND,
        TransactionType.SPLIT,
        TransactionType.CORPORATE_ACTION,
    }
)
INSTRUMENT_FIELDS = ("isin", "ticker", "name")
