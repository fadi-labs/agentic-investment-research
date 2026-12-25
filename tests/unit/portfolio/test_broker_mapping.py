"""The rules within one mapping file, each broken on its own (User Story 2)."""

from typing import Any

import pytest
from pydantic import ValidationError

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
    ColumnByPosition,
    ReversalTarget,
    describe,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    FxDirection,
    TransactionType,
)
from tests.support.brokers import REMOVE, Values, changed, nordnet

# A value that no message may contain, wherever it is planted
PLANTED = "Plantedvalue Qx"


def header_names(values: Values) -> set[str]:
    """Every header name and position in the mapping, which messages must not show."""
    found: set[str] = set()

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                if key != "types":
                    walk(v, k)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and key not in {
            "broker",
            "encoding",
            "separator",
            "decimal",
            "thousands",
            "date_format",
            "dedup",
            "fx_direction",
        }:
            found.add(value)

    for section in ("holdings", "transactions"):
        for key in ("detect", "columns", "cancellation", "sensitive"):
            walk(values.get(section, {}).get(key))
    # Canonical names that are also values of `currency_of` are safe
    return {n for n in found if not n.islower()}


def messages(values: Values) -> list[str]:
    with pytest.raises(ValidationError) as error:
        BrokerMapping.model_validate(values)
    lines = describe(error.value)
    for line in lines:
        for name in header_names(nordnet()) | {PLANTED}:
            assert name not in line, "a message shows a value from the mapping"
    return lines


def test_shipped_mapping_is_valid() -> None:
    mapping = BrokerMapping.model_validate(nordnet())

    assert mapping.broker == "nordnet"
    assert mapping.version == 3
    transactions = mapping.transactions
    assert transactions is not None
    assert transactions.columns["amount_currency"] == ColumnByPosition(
        position=15, header="Valuta"
    )
    assert transactions.columns["amount"] == "Beløb"
    assert transactions.types["Købt"] is TransactionType.BUY
    assert transactions.types["Annulleret køb"] == ReversalTarget(
        type=TransactionType.BUY, reversal=True
    )
    assert transactions.fx_direction is FxDirection.AMOUNT_PER_PRICE
    assert transactions.signs == {
        TransactionType.SELL: {"quantity": "negative"},
        TransactionType.TRANSFER_OUT: {"quantity": "negative"},
    }
    assert transactions.sensitive is not None
    assert transactions.sensitive.hash == ["Depot"]
    assert transactions.sensitive.drop == ["Saldo"]
    assert transactions.dedup == "broker_txn_id"
    assert transactions.cancellation is not None
    assert transactions.cancellation.pair_on == ["Notanummer", "Verifikationsnummer"]
    assert mapping.holdings is not None
    assert mapping.holdings.encoding == "auto"
    assert mapping.holdings.detect.file_name is None


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("transactions.encoding", "utf-8"),
        ("transactions.encoding", "utf-16"),
        ("transactions.separator", ";"),
        ("transactions.separator", ","),
        ("transactions.separator", "|"),
        ("transactions.thousands", " "),
        ("transactions.thousands", None),
        ("transactions.date_format", "%d-%m-%Y"),
        ("transactions.date_format", "%d/%m/%Y"),
        ("transactions.date_format", "%Y.%m.%d"),
        ("transactions.date_format", "%m %d %Y"),
        ("transactions.header_row", 3),
        ("version", 12),
        ("broker", "nordnet"),
        ("transactions.detect.file_name", "transactions-*.csv"),
        ("transactions.detect.file_name", "export??.csv"),
        ("transactions.columns.price", {"position": 10, "header": "Kurs"}),
        ("transactions.types.Udbytte", {"type": "dividend", "reversal": True}),
        ("transactions.signs", None),
        ("transactions.signs", {"fee": {"amount": "negate"}}),
        ("transactions.cancellation", None),
        ("transactions.sensitive.drop", REMOVE),
        ("transactions.dedup", {"fingerprint": ["trade_date", "type", "amount"]}),
        ("holdings", REMOVE),
        ("transactions", REMOVE),
    ],
)
def test_accepted_value(path: str, value: object) -> None:
    BrokerMapping.model_validate(changed(nordnet(), path, value))


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("broker", "Nordnet", "broker: must be lower-case letters, digits and _"),
        ("broker", "nord-net", "broker: must be lower-case letters, digits and _"),
        ("broker", 5, "broker: must be lower-case letters, digits and _"),
        ("version", 0, "version: must be a whole number, 1 or more"),
        ("version", "1", "version: must be a whole number, 1 or more"),
        ("version", True, "version: must be a whole number, 1 or more"),
        ("version", REMOVE, "version: missing"),
        ("unknown", 1, "unknown: unknown key"),
        (
            "transactions.encoding",
            "latin-1",
            "transactions.encoding: must be auto, utf-8 or utf-16",
        ),
        (
            "holdings.separator",
            ":",
            'holdings.separator: must be "\\t", ";", "," or "|"',
        ),
        (
            "holdings.separator",
            "\t\t",
            'holdings.separator: must be "\\t", ";", "," or "|"',
        ),
        ("holdings.decimal", " ", 'holdings.decimal: must be "," or "."'),
        (
            "holdings.thousands",
            "'",
            'holdings.thousands: must be ".", ",", " " or null',
        ),
        (
            "holdings.thousands",
            REMOVE,
            "holdings.thousands: missing",
        ),
        (
            "holdings.header_row",
            0,
            "holdings.header_row: must be a whole number, 1 or more",
        ),
        (
            "holdings.header_row",
            True,
            "holdings.header_row: must be a whole number, 1 or more",
        ),
        ("holdings.encoding", REMOVE, "holdings.encoding: missing"),
        ("holdings.signs", {}, "holdings.signs: unknown key"),
        (
            "holdings.fx_direction",
            "amount_per_price",
            "holdings.fx_direction: unknown key",
        ),
        ("holdings.types", {}, "holdings.types: unknown key"),
        ("holdings.dedup", "broker_txn_id", "holdings.dedup: unknown key"),
        ("holdings.detect.extra", 1, "holdings.detect.extra: unknown key"),
        (
            "holdings.detect.headers",
            ["Navn"],
            "holdings.detect.headers: must have at least 2 entries",
        ),
        (
            "holdings.detect.headers",
            ["Navn", "Navn"],
            "holdings.detect.headers: must not repeat an entry",
        ),
        (
            "holdings.detect.headers",
            ["Navn", ""],
            "holdings.detect.headers.1: must not be empty",
        ),
        (
            "holdings.detect.file_name",
            "exports/*.csv",
            "holdings.detect.file_name: must be a file name pattern with * and ?, "
            "without a folder",
        ),
        ("holdings.columns.name", "", "holdings.columns.name: must not be empty"),
        ("holdings.columns.name", 3, "holdings.columns.name: must be text"),
        (
            "transactions.columns.fees_currency",
            {"position": 0, "header": "Valuta"},
            "transactions.columns.fees_currency.position: must be a whole number, "
            "1 or more",
        ),
        (
            "transactions.columns.fees_currency",
            {"position": 13},
            "transactions.columns.fees_currency.header: missing",
        ),
        (
            "transactions.types.Købt",
            "unclassified",
            "transactions.types.Købt: must not be unclassified, which unlisted types "
            "become",
        ),
        (
            "transactions.types.Købt",
            "purchase",
            "transactions.types.Købt: must be buy, sell, dividend, interest, fee, "
            "tax_withheld, deposit, withdrawal, transfer_in, transfer_out, split, "
            "corporate_action or unclassified",
        ),
        (
            "transactions.types.Købt",
            {"type": "buy", "reversal": False},
            "transactions.types.Købt.reversal: must be true",
        ),
        ("transactions.types", {}, "transactions.types: must have at least 1 entries"),
        (
            "transactions.fx_direction",
            "dkk_per_usd",
            "transactions.fx_direction: must be amount_per_price or price_per_amount",
        ),
        (
            "transactions.signs",
            {"sell": {"quantity": "flip"}},
            "transactions.signs.sell.quantity: must be as_is, negate, positive or "
            "negative",
        ),
        (
            "transactions.dedup",
            "id",
            "transactions.dedup: must be broker_txn_id",
        ),
        (
            "transactions.dedup",
            {"fingerprint": []},
            "transactions.dedup.fingerprint: must have at least 1 entries",
        ),
        (
            "transactions.cancellation",
            {"pair_on": []},
            "transactions.cancellation.pair_on: must have at least 1 entries",
        ),
        (
            "transactions.sensitive",
            {"hash": ["Depot"], "keep": ["Saldo"]},
            "transactions.sensitive.keep: unknown key",
        ),
    ],
)
def test_rejected_value(path: str, value: object, message: str) -> None:
    assert messages(changed(nordnet(), path, value)) == [message]


@pytest.mark.parametrize(
    "value",
    ["%d/%m/%y", "%d%m%Y", "%d/%m-%Y", "%d/%d/%Y", "dd-mm-yyyy", "ISO", "%d/%m/%Y "],
)
def test_other_date_format_is_rejected(value: str) -> None:
    assert messages(changed(nordnet(), "holdings.date_format", value)) == [
        "holdings.date_format: must be iso, or %d, %m and %Y once each with one "
        "separator, such as %d-%m-%Y"
    ]


def test_mapping_without_a_kind_is_rejected() -> None:
    values = changed(changed(nordnet(), "holdings", REMOVE), "transactions", REMOVE)

    assert messages(values) == ["must describe holdings, transactions or both"]


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        # A key that may be a header name is never shown
        ("holdings.columns.Plantedvalue Qx", "Navn", "holdings.columns: must contain"),
        ("holdings.detect.Plantedvalue Qx", 1, "holdings.detect: contains an unknown"),
        ("Plantedvalue Qx", 1, "contains an unknown key"),
        ("transactions.signs.Plantedvalue Qx", {}, "transactions.signs: contains an"),
        ("transactions.columns.isin", PLANTED * 3 + "\n", None),
    ],
)
def test_no_message_shows_a_value(path: str, value: object, expected: str) -> None:
    values = changed(nordnet(), path, value)
    try:
        BrokerMapping.model_validate(values)
    except ValidationError as error:
        lines = describe(error)
        assert lines
        if expected:
            assert any(line.startswith(expected) for line in lines), lines
        assert PLANTED not in "\n".join(lines)
    else:
        assert expected is None


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (
            "transactions.columns.foo",
            "Rente",
            "transactions.columns: must contain only canonical fields of transactions",
        ),
        (
            "holdings.columns.trade_date",
            "Rente",
            "holdings.columns: must contain only canonical fields of holdings",
        ),
        (
            "holdings.columns.amount_currency",
            {"position": 2, "header": "Valuta"},
            "holdings.columns: must contain only canonical fields of holdings",
        ),
        (
            "transactions.columns.trade_date",
            REMOVE,
            "transactions.columns: must bind trade_date",
        ),
        ("transactions.columns.type", REMOVE, "transactions.columns: must bind type"),
        ("holdings.columns.name", REMOVE, "holdings.columns: must bind name"),
        ("holdings.columns.quantity", REMOVE, "holdings.columns: must bind quantity"),
        (
            "transactions.currency_of.fees",
            REMOVE,
            "transactions.currency_of: must give the currency of fees",
        ),
        (
            "holdings.currency_of.last_price",
            REMOVE,
            "holdings.currency_of: must give the currency of last_price",
        ),
        (
            "transactions.currency_of.amount",
            "price_currency",
            "transactions.currency_of.amount: must name a currency field that is "
            "bound in columns",
        ),
        (
            "transactions.currency_of.amount",
            "fees",
            "transactions.currency_of.amount: must name a currency field that is "
            "bound in columns",
        ),
        (
            "transactions.currency_of.quantity",
            "amount_currency",
            "transactions.currency_of.quantity: must be an amount field that is bound "
            "in columns",
        ),
        (
            "transactions.columns.brokerage",
            REMOVE,
            "transactions.currency_of.brokerage: must be an amount field that is bound "
            "in columns",
        ),
        (
            "holdings.thousands",
            ",",
            "holdings.thousands: must differ from decimal and separator",
        ),
    ],
)
def test_rule_between_keys(path: str, value: object, message: str) -> None:
    assert messages(changed(nordnet(), path, value)) == [message]


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (
            "transactions.currency_of.price",
            ["realised_result_currency", "price_currency"],
            "transactions.currency_of.price: must name a currency field that is "
            "bound in columns",
        ),
        (
            "transactions.drop_without_currency",
            ["amount"],
            "transactions.drop_without_currency: must list only optional amount "
            "fields that are in currency_of",
        ),
        (
            "holdings.drop_without_currency",
            ["avg_cost"],
            "holdings.drop_without_currency: must list only optional amount "
            "fields that are in currency_of",
        ),
    ],
)
def test_currency_fallback_rules(path: str, value: object, message: str) -> None:
    assert messages(changed(nordnet(), path, value)) == [message]


def test_english_number_style_is_accepted() -> None:
    values = changed(nordnet(), "holdings.decimal", ".")
    values = changed(values, "holdings.thousands", ",")

    BrokerMapping.model_validate(values)


def test_thousands_equal_to_the_separator_is_rejected() -> None:
    values = changed(nordnet(), "holdings.separator", ",")
    values = changed(values, "holdings.decimal", ".")
    values = changed(values, "holdings.thousands", ",")

    assert messages(values) == [
        "holdings.thousands: must differ from decimal and separator"
    ]


def test_unbound_currency_column_gives_both_problems() -> None:
    values = changed(nordnet(), "transactions.columns.amount_currency", REMOVE)

    assert messages(values) == [
        "transactions.columns: must bind amount_currency",
        "transactions.currency_of.amount: must name a currency field that is bound "
        "in columns",
    ]


def test_problems_in_both_kinds_are_listed_together() -> None:
    values = changed(nordnet(), "transactions.columns.trade_date", REMOVE)
    values = changed(values, "holdings.encoding", "latin-1")

    assert messages(values) == [
        "holdings.encoding: must be auto, utf-8 or utf-16",
        "transactions.columns: must bind trade_date",
    ]


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (
            "transactions.columns.fees",
            "Beløb",
            "transactions.columns.amount: must not bind the same column as fees",
        ),
        (
            "transactions.columns.price",
            {"position": 15, "header": "Valuta"},
            "transactions.columns.amount_currency: must not bind the same column as "
            "price",
        ),
        (
            "transactions.sensitive",
            {"hash": [], "drop": ["Saldo"]},
            "transactions.sensitive.hash: must contain the column bound to account_ref",
        ),
        (
            "transactions.sensitive",
            REMOVE,
            "transactions.sensitive.hash: must contain the column bound to account_ref",
        ),
        (
            "transactions.sensitive.hash",
            ["Depot", "Rente"],
            "transactions.sensitive.hash: must list only columns bound in columns",
        ),
        (
            "transactions.sensitive.drop",
            ["Saldo", "Beløb"],
            "transactions.sensitive.drop: must not list a column that the mapping "
            "reads",
        ),
        (
            "transactions.sensitive.drop",
            ["Notanummer"],
            "transactions.sensitive.drop: must not list a column that the mapping "
            "reads",
        ),
        (
            "transactions.types.KØBT ",
            "buy",
            "transactions.types.KØBT : must not repeat another type in a different "
            "case",
        ),
        (
            "transactions.types.annulleret KØB",
            "sell",
            "transactions.types.annulleret KØB: must not repeat another type in a "
            "different case",
        ),
        (
            "transactions.fx_direction",
            REMOVE,
            "transactions.fx_direction: must be set when fx_rate is bound",
        ),
        (
            "transactions.columns.fx_rate",
            REMOVE,
            "transactions.fx_direction: must not be set unless fx_rate is bound",
        ),
        (
            "transactions.columns.broker_txn_id",
            REMOVE,
            "transactions.dedup: must be a fingerprint unless broker_txn_id is bound "
            "in columns",
        ),
        (
            "transactions.dedup",
            {"fingerprint": ["trade_date", "type"]},
            "transactions.dedup.fingerprint: must include trade_date, type and amount",
        ),
        (
            "transactions.dedup",
            {"fingerprint": ["trade_date", "type", "amount", "as_of"]},
            "transactions.dedup.fingerprint: must list only fields bound in columns",
        ),
        (
            "transactions.signs",
            {"sell": {"name": "negate"}},
            "transactions.signs.sell: must name only quantity, fx_rate and amount "
            "fields",
        ),
        (
            "transactions.signs",
            {"buy": {"Plantedvalue Qx": "negate"}},
            "transactions.signs.buy: must name only quantity, fx_rate and amount "
            "fields",
        ),
    ],
)
def test_rule_across_keys(path: str, value: object, message: str) -> None:
    assert messages(changed(nordnet(), path, value)) == [message]


def test_types_that_differ_only_in_case_are_named() -> None:
    values = changed(nordnet(), "transactions.types.KØBT", "buy")
    values = changed(values, "transactions.types. købt", "buy")

    assert messages(values) == [
        "transactions.types.KØBT: must not repeat another type in a different case",
        "transactions.types. købt: must not repeat another type in a different case",
    ]


def test_column_bound_by_name_and_by_position_is_left_to_the_parser() -> None:
    # Which header is at a position is known only from the file (research R5)
    values = changed(
        nordnet(), "transactions.columns.text", {"position": 14, "header": "Beløb"}
    )

    BrokerMapping.model_validate(values)


def test_holdings_with_a_hashed_account_column_is_valid() -> None:
    values = changed(nordnet(), "holdings.columns.account_ref", "Konto")
    values = changed(values, "holdings.sensitive", {"hash": ["Konto"]})

    BrokerMapping.model_validate(values)


def test_shipped_mapping_has_the_markets_of_the_nordnet_export() -> None:
    mapping = BrokerMapping.model_validate(nordnet())

    assert mapping.markets == {
        "Nasdaq": "XNAS",
        "Nasdaq Copenhagen A/S": "XCSE",
        "Xetra": "XETR",
        "American Stock Exchange": "XASE",
    }


@pytest.mark.parametrize(
    "value",
    [
        {"Synthetic Copenhagen": "XCSE"},
        {"Synthetic Copenhagen": "XCSE", "Synthetic Nasdaq": "XNAS"},
        {PLANTED: "X1Y2"},  # any text is a market text, and a MIC may hold digits
        {"Nasdaq": "XNAS", "Nasdaq Copenhagen": "XCSE"},  # not equal as matching text
    ],
)
def test_accepted_markets(value: object) -> None:
    BrokerMapping.model_validate(changed(nordnet(), "markets", value))


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (REMOVE, "markets: missing"),
        ({}, "markets: must have at least 1 entries"),
        (None, "markets: must be a map"),
        (["XCSE"], "markets: must be a map"),
        ({PLANTED: "xcse"}, "markets: contains an entry that must be four capital "
         "letters or digits"),
        ({PLANTED: "XCS"}, "markets: contains an entry that must be four capital "
         "letters or digits"),
        ({PLANTED: "XCSEX"}, "markets: contains an entry that must be four capital "
         "letters or digits"),
        ({PLANTED: ""}, "markets: contains an entry that must be four capital "
         "letters or digits"),
        ({PLANTED: 5}, "markets: contains an entry that must be text"),
        ({PLANTED: None}, "markets: contains an entry that must be text"),
        ({"": "XCSE"}, "markets: contains an entry that must not be empty"),
        (
            {"Nasdaq": "XNAS", "NASDAQ": "XNAS"},
            "markets: must not hold two market texts that differ only in case or spaces",
        ),
        (
            {"Synthetic Paris": "XPAR", " synthetic   paris ": "XPAR"},
            "markets: must not hold two market texts that differ only in case or spaces",
        ),
        (
            {"Synthetic Blå": "XPAR", "synthetic bla\u030a": "XCSE"},
            "markets: must not hold two market texts that differ only in case or spaces",
        ),
    ],
)  # fmt: skip
def test_rejected_markets(value: object, message: str) -> None:
    assert messages(changed(nordnet(), "markets", value)) == [message]


def test_a_market_text_is_never_in_a_message() -> None:
    values = changed(nordnet(), "markets", {PLANTED: "bad", PLANTED.upper(): "XCSE"})

    assert PLANTED not in "\n".join(messages(values))
