"""The generic parser, with mappings written as Python values.

Every account number, amount and instrument is made up.
"""

import codecs
import hashlib
import hmac
import logging
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from pydantic import SecretStr

from agentic_investment_research.application.settings.broker_mapping import (
    BrokerMapping,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    ExportKind,
    FxDirection,
    HoldingRow,
    ParseResult,
    TransactionRow,
    TransactionType,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.parser import (
    parse_export,
)
from tests.brokers import (
    HASH_KEY,
    HOLDING_HEADER,
    REMOVE,
    TRANSACTION_HEADER,
    Values,
    changed,
    nordnet,
)

HOLDINGS = ExportKind.HOLDINGS
TRANSACTIONS = ExportKind.TRANSACTIONS
KEY = SecretStr(HASH_KEY)


def mapping(values: Values | None = None) -> BrokerMapping:
    return BrokerMapping.model_validate(nordnet() if values is None else values)


def without_account() -> Values:
    """Nordnet without the account column, so that no key is needed."""
    values = changed(nordnet(), "transactions.columns.account_ref", REMOVE)
    return changed(values, "transactions.sensitive.hash", [])


def line(header: list[str], cells: dict[str | int, str]) -> list[str]:
    """A row with cells by header name, or by position from 1 where a name repeats."""
    row = [""] * len(header)
    for column, value in cells.items():
        index = column - 1 if isinstance(column, int) else header.index(column)
        row[index] = value
    return row


def text(rows: list[list[str]], separator: str = "\t", end: str = "\n") -> str:
    return "".join(separator.join(row) + end for row in rows)


def utf16(content: str) -> bytes:
    return codecs.BOM_UTF16_LE + content.encode("utf-16-le")


def transactions(*rows: dict[str | int, str]) -> bytes:
    lines = [TRANSACTION_HEADER, *(line(TRANSACTION_HEADER, r) for r in rows)]
    return text(lines).encode("utf-8")


def holdings(*rows: dict[str | int, str]) -> bytes:
    lines = [HOLDING_HEADER, *(line(HOLDING_HEADER, r) for r in rows)]
    return utf16(text(lines, end="\r\n"))


def parse(
    data: bytes,
    kind: ExportKind = TRANSACTIONS,
    values: Values | None = None,
    key: SecretStr | None = KEY,
) -> ParseResult:
    return parse_export(mapping(values), kind, data, key)


def only_rows(result: ParseResult) -> tuple[Any, ...]:
    assert result.errors == ()
    return result.rows


PURCHASE: dict[str | int, str] = {
    "Id": "900000001",
    "Bogføringsdag": "2026-03-04",
    "Handelsdag": "2026-03-02",
    "Valørdag": "2026-03-04",
    "Transaktionstype": "Købt",
    "Værdipapirer": "SYNA",
    "ISIN": "US0000000001",
    "Antal": "10",
    "Kurs": "123,45",
    "Samlede afgifter": "29,00",
    13: "DKK",
    "Beløb": "-12.345,67",
    15: "DKK",
    19: "USD",
    "Vekslingskurs": "6,8912",
    "Transaktionstekst": "Synthetic purchase",
    "Notanummer": "5550001",
    "Verifikationsnummer": "7770001",
    "Kurtage": "29",
    28: "DKK",
    "Saldo": "1.000,00",
}


# T008: header row, columns, amounts with their currencies, signs and FX


def test_holdings_become_canonical_rows() -> None:
    data = holdings(
        {
            "Navn": "Synthetic Bank A/S",
            "Valuta": "DKK",
            "Antal": "1.250",
            "GAK/gns. kurs": "1.234,5",
            "I dag %": "1,2",
            "Seneste kurs": "1.300,25",
            "Belåningsværdi DKK": "1.000,00",
            "ISIN": "DK0000000019",
            "Market": "Nasdaq Copenhagen A/S",
        },
        {
            "Navn": "Synthetic Tech Inc",
            "Valuta": "USD",
            "Antal": "3",
            "GAK/gns. kurs": "98,10",
            "ISIN": "",
            "Market": "Nasdaq",
        },
    )

    result = parse(data, HOLDINGS, key=None)

    assert (result.broker, result.kind, result.mapping_version) == (
        "nordnet",
        HOLDINGS,
        3,
    )
    assert result.warnings == ()
    assert only_rows(result) == (
        HoldingRow(
            row_number=2,
            account_ref=None,
            name="Synthetic Bank A/S",
            isin="DK0000000019",
            ticker=None,
            exchange="Nasdaq Copenhagen A/S",
            currency="DKK",
            quantity=Decimal("1250"),
            avg_cost=Amount(Decimal("1234.5"), "DKK"),
            last_price=Amount(Decimal("1300.25"), "DKK"),
            as_of=None,
        ),
        HoldingRow(
            row_number=3,
            account_ref=None,
            name="Synthetic Tech Inc",
            isin=None,
            ticker=None,
            exchange="Nasdaq",
            currency="USD",
            quantity=Decimal("3"),
            avg_cost=Amount(Decimal("98.10"), "USD"),
            last_price=None,
            as_of=None,
        ),
    )


def test_us_purchase_keeps_each_amount_in_its_own_currency() -> None:
    (row,) = only_rows(parse(transactions(PURCHASE), values=without_account()))

    assert isinstance(row, TransactionRow)
    assert row.row_number == 2
    assert row.broker_txn_id == "900000001"
    assert row.trade_date == date(2026, 3, 2)
    assert row.booking_date == date(2026, 3, 4)
    assert row.settle_date == date(2026, 3, 4)
    assert row.type is TransactionType.BUY
    assert row.reversal is False
    assert (row.isin, row.ticker, row.name) == ("US0000000001", "SYNA", None)
    assert row.quantity == Decimal("10")
    assert row.amount == Amount(Decimal("-12345.67"), "DKK")
    assert type(row.amount.value) is Decimal
    assert row.fees == Amount(Decimal("29.00"), "DKK")
    assert row.brokerage == Amount(Decimal("29"), "DKK")
    # Kurs has no Valuta of its own: the one after Resultat holds the trading currency
    assert row.price == Amount(Decimal("123.45"), "USD")
    assert row.cost_basis is None
    assert row.realised_result is None
    assert row.fx_rate == Decimal("6.8912")
    assert row.fx_direction is FxDirection.AMOUNT_PER_PRICE
    assert row.cancelled_on is None
    assert row.text == "Synthetic purchase"
    assert row.account_ref is None


def test_amount_is_exact_whatever_its_length() -> None:
    sale = {**PURCHASE, "Beløb": "-1.234.567.890.123.456.789.012.345,678901"}

    (row,) = only_rows(parse(transactions(sale), values=without_account()))

    assert row.amount.value == Decimal("-1234567890123456789012345.678901")
    assert str(row.amount.value) == "-1234567890123456789012345.678901"


def test_sale_quantity_becomes_negative_and_a_purchase_stays_positive() -> None:
    sale = {
        **PURCHASE,
        "Id": "900000002",
        "Transaktionstype": "Solgt",
        "Antal": "4",
        "Beløb": "500,00",
        "Indkøbsværdi": "400,00",
        17: "USD",
        "Resultat": "15,50",
    }

    purchase, sold = only_rows(
        parse(transactions(PURCHASE, sale), values=without_account())
    )

    assert purchase.quantity == Decimal("10")
    assert sold.type is TransactionType.SELL
    assert sold.quantity == Decimal("-4")
    assert sold.amount == Amount(Decimal("500.00"), "DKK")
    assert sold.cost_basis == Amount(Decimal("400.00"), "USD")
    assert sold.realised_result == Amount(Decimal("15.50"), "USD")


def test_sign_rule_applies_to_amounts_by_type() -> None:
    values = changed(
        without_account(),
        "transactions.signs",
        {"buy": {"amount": "negative", "fx_rate": "positive"}},
    )
    purchase = {**PURCHASE, "Beløb": "12.345,67", "Vekslingskurs": "-6,8912"}

    (row,) = only_rows(parse(transactions(purchase), values=values))

    assert row.amount == Amount(Decimal("-12345.67"), "DKK")
    assert row.fx_rate == Decimal("6.8912")


def test_fx_rate_is_kept_as_written_with_the_mapping_direction() -> None:
    values = changed(without_account(), "transactions.fx_direction", "price_per_amount")
    without_rate = {**PURCHASE, "Id": "900000003", "Vekslingskurs": ""}
    rate = {**PURCHASE, "Vekslingskurs": "0,145100"}

    with_rate, plain = only_rows(parse(transactions(rate, without_rate), values=values))

    assert str(with_rate.fx_rate) == "0.145100"
    assert with_rate.fx_direction is FxDirection.PRICE_PER_AMOUNT
    # Nothing is converted
    assert with_rate.amount == Amount(Decimal("-12345.67"), "DKK")
    assert with_rate.price == Amount(Decimal("123.45"), "USD")
    assert plain.fx_rate is None
    assert plain.fx_direction is None


def semicolon_holdings(header_row: int = 1) -> Values:
    values = changed(nordnet(), "holdings.separator", ";")
    values = changed(values, "holdings.encoding", "utf-8")
    return changed(values, "holdings.header_row", header_row)


def test_quoted_fields_hold_the_separator_a_line_break_and_a_quote() -> None:
    header = ";".join(HOLDING_HEADER)
    first = line(HOLDING_HEADER, {"Valuta": "EUR", "Antal": "1", "GAK/gns. kurs": "2"})
    first[0] = '"Synthetic; ""Quoted""\nFund"'
    second = line(HOLDING_HEADER, {"Navn": "Plain", "Valuta": "EUR"})
    second[2:4] = ["5", "6"]
    data = f"{header}\n{';'.join(first)}\n{';'.join(second)}\n".encode()

    one, two = only_rows(parse(data, HOLDINGS, semicolon_holdings()))

    assert one.name == 'Synthetic; "Quoted"\nFund'
    assert one.row_number == 2
    # The line break inside quotes moves the later rows
    assert two.row_number == 4
    assert two.quantity == Decimal("5")


def test_lines_before_the_header_row_are_skipped_unread() -> None:
    header = ";".join(HOLDING_HEADER)
    row = line(HOLDING_HEADER, {"Navn": "A", "Valuta": "EUR", "Antal": "1"})
    row[3] = "2"
    data = f'Synthetic preamble "unclosed\r\n;;;\r\n{header}\r\n{";".join(row)}\r\n'

    (holding,) = only_rows(parse(data.encode(), HOLDINGS, semicolon_holdings(3)))

    assert holding.row_number == 4
    assert holding.name == "A"


def test_empty_lines_are_skipped_and_rows_keep_their_line_numbers() -> None:
    row = line(HOLDING_HEADER, {"Navn": "A", "Valuta": "EUR", "Antal": "1"})
    row[3] = "2"
    tab = "\t"
    content = f"{tab.join(HOLDING_HEADER)}\n\n{tab * 11}\n   \n {tab} {tab}\n{tab.join(row)}\n"

    (holding,) = only_rows(parse(content.encode(), HOLDINGS))

    assert holding.row_number == 6


def test_header_without_rows_gives_no_rows_and_no_error() -> None:
    result = parse(holdings(), HOLDINGS)

    assert result.rows == ()
    assert result.errors == ()
    assert result.warnings == ()


def test_extra_columns_are_not_kept() -> None:
    data = holdings(
        {
            "Navn": "Synthetic",
            "Valuta": "DKK",
            "Antal": "1",
            "GAK/gns. kurs": "2",
            "I dag %": "Unreadcellvalue",
            "Afkast DKK": "Otherunreadvalue",
        }
    )

    result = parse(data, HOLDINGS)

    assert len(result.rows) == 1
    assert "Unreadcellvalue" not in repr(result)
    assert "Otherunreadvalue" not in repr(result)


def test_dropped_column_is_never_kept() -> None:
    result = parse(
        transactions({**PURCHASE, "Saldo": "8.765,43"}), values=without_account()
    )

    assert len(result.rows) == 1
    assert "8765" not in repr(result)


def test_repeated_name_of_a_dropped_column_does_not_fail_the_file() -> None:
    header = renamed(20, "Saldo")  # Totalt antal, which the mapping does not read

    result = parse(with_header(header, PURCHASE))

    assert result.errors == ()
    assert len(result.rows) == 1


def test_cells_are_trimmed() -> None:
    data = holdings(
        {
            "Navn": "  Synthetic  ",
            "Valuta": " DKK ",
            "Antal": " 1 ",
            "GAK/gns. kurs": "2",
        }
    )

    (row,) = only_rows(parse(data, HOLDINGS))

    assert (row.name, row.currency, row.quantity) == ("Synthetic", "DKK", Decimal(1))


def test_a_kind_the_mapping_lacks_is_a_programming_error() -> None:
    values = changed(nordnet(), "holdings", REMOVE)

    with pytest.raises(ValueError, match="no section"):
        parse(holdings(), HOLDINGS, values)


# T009: the account number is hashed as soon as it is read


class _Started(SpanProcessor):
    def __init__(self) -> None:
        self.names: list[str] = []

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        self.names.append(span.name)


@pytest.fixture
def captured(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[pytest.LogCaptureFixture, _Started]]:
    """Every log record and every span started while a test parses."""
    provider = TracerProvider()
    started = _Started()
    provider.add_span_processor(started)
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    caplog.set_level(logging.DEBUG)
    yield caplog, started
    provider.shutdown()


def assert_nothing_logged_or_traced(
    captured: tuple[pytest.LogCaptureFixture, _Started],
) -> None:
    caplog, started = captured
    assert caplog.records == []
    assert started.names == []


def expected_hash(number: str, key: str = HASH_KEY) -> str:
    """Computed with the standard library, independently of the parser."""
    return hmac.new(key.encode(), number.encode(), hashlib.sha256).hexdigest()


def test_account_number_becomes_its_keyed_hash(
    fake_values: dict[str, str],
    captured: tuple[pytest.LogCaptureFixture, _Started],
) -> None:
    number = fake_values["account_number"]
    second = {**PURCHASE, "Id": "900000009", "Depot": number}

    result = parse(transactions({**PURCHASE, "Depot": f" {number} "}, second))

    refs = [row.account_ref for row in only_rows(result)]
    assert refs == [expected_hash(number)] * 2
    assert len(refs[0]) == 64
    assert number not in repr(result)
    assert_nothing_logged_or_traced(captured)


def test_another_key_or_number_gives_another_hash(fake_values: dict[str, str]) -> None:
    number = fake_values["account_number"]
    data = transactions({**PURCHASE, "Depot": number})
    other_key = SecretStr("another-synthetic-hash-key-for-tests-0002")

    (row,) = only_rows(parse(data))
    (with_other_key,) = only_rows(parse(data, key=other_key))
    (other_number,) = only_rows(parse(transactions({**PURCHASE, "Depot": "11112222"})))

    assert with_other_key.account_ref == expected_hash(
        number, other_key.get_secret_value()
    )
    assert len({row.account_ref, with_other_key.account_ref}) == 2
    assert other_number.account_ref != row.account_ref


def test_account_number_inside_a_longer_text_is_hashed_whole(
    fake_values: dict[str, str],
) -> None:
    cell = f"Synthetic depot {fake_values['account_number']}"

    (row,) = only_rows(parse(transactions({**PURCHASE, "Depot": cell})))

    assert row.account_ref == expected_hash(cell)


def test_account_number_is_in_no_error_or_warning(
    fake_values: dict[str, str],
    captured: tuple[pytest.LogCaptureFixture, _Started],
) -> None:
    number = fake_values["account_number"]
    bad = {**PURCHASE, "Depot": number, "Beløb": "12-"}
    unlisted = {**PURCHASE, "Id": "900000010", "Depot": number}
    unlisted["Transaktionstype"] = "Overførsel"
    short = line(TRANSACTION_HEADER, {**PURCHASE, "Depot": number})[:-1]
    data = transactions(bad, unlisted) + ("\t".join(short) + "\n").encode()

    result = parse(data)

    assert result.errors
    assert result.rows == ()
    shown = "\n".join(map(str, (*result.errors, *result.warnings)))
    assert number not in shown
    assert number not in repr(result)
    assert_nothing_logged_or_traced(captured)


@pytest.mark.parametrize(
    "data",
    [
        transactions(PURCHASE),
        b"\xff\xfe\x00",  # not even valid text: the key is checked first
    ],
)
def test_missing_key_fails_before_any_row_is_read(data: bytes) -> None:
    result = parse(data, key=None)

    assert result.rows == ()
    assert [str(error) for error in result.errors] == [
        "transactions: AIR_BROKERS__ACCOUNT_HASH_KEY must be set to hash account "
        "numbers"
    ]


def test_a_kind_that_hashes_nothing_needs_no_key() -> None:
    assert only_rows(parse(transactions(PURCHASE), values=without_account(), key=None))


# T010: types regardless of case, unlisted types, reversals and pairs


@pytest.mark.parametrize("written", ["Købt", "KØBT", "  købt ", "kØbT"])
def test_type_matches_regardless_of_case_and_spaces(written: str) -> None:
    (row,) = only_rows(parse(transactions({**PURCHASE, "Transaktionstype": written})))

    assert row.type is TransactionType.BUY
    assert row.reversal is False


def test_every_listed_nordnet_type_maps_to_its_canonical_type() -> None:
    expected = {
        "INDSÆTTELSE": TransactionType.DEPOSIT,
        "INDBETALING": TransactionType.DEPOSIT,
        "HÆVNING": TransactionType.WITHDRAWAL,
        "KØBT": TransactionType.BUY,
        "SOLGT": TransactionType.SELL,
        "ANNULLERET KØB": TransactionType.BUY,
        "DEPOTRENTE": TransactionType.INTEREST,
        "OVERBELÅNINGSRENTE": TransactionType.INTEREST,
        "UDBYTTE": TransactionType.DIVIDEND,
        "UDBYTTESKAT": TransactionType.TAX_WITHHELD,
        "FISSION INDLÆG": TransactionType.CORPORATE_ACTION,
    }
    rows = [
        {**PURCHASE, "Id": f"90000010{i}", "Transaktionstype": written}
        for i, written in enumerate(expected)
    ]

    parsed = only_rows(parse(transactions(*rows)))

    assert [row.type for row in parsed] == list(expected.values())
    assert [row.reversal for row in parsed] == [False] * 5 + [True] + [False] * 5


def test_unlisted_type_is_kept_as_unclassified_with_a_warning() -> None:
    unlisted = {**PURCHASE, "Transaktionstype": "KONVERTERING"}

    result = parse(transactions(PURCHASE, {**unlisted, "Id": "900000020"}))

    purchase, row = only_rows(result)
    assert row.type is TransactionType.UNCLASSIFIED
    assert row.reversal is False
    # Every other field is kept
    assert row.amount == purchase.amount
    assert row.price == purchase.price
    assert row.quantity == purchase.quantity
    assert row.account_ref == purchase.account_ref
    assert row.broker_txn_id == "900000020"
    assert [str(w) for w in result.warnings] == [
        "transactions, row 3: type KONVERTERING is not in the mapping; imported as "
        "unclassified"
    ]


@pytest.mark.parametrize(
    "written",
    [
        "X" * 41,
        "=HYPERLINK(1)",
        "Type; with, marks",
        "Type‮Txet",
        '"Two\nlines"',  # quoted, as a line break must be
        "12345678",  # could be an account number
        "Konto 12345678",
        "Type_name",
        "Type ٣",  # a digit in another script
        "Konto ¹²³⁴⁵⁶⁷⁸",  # superscript digits are not decimal digits
        "Type ①②③",  # circled digits
        "Type ½",  # a vulgar fraction
        "Ⅻ",  # a Roman numeral
    ],
)
def test_unreadable_unlisted_type_is_not_named(written: str) -> None:
    result = parse(transactions({**PURCHASE, "Transaktionstype": written}))

    (row,) = only_rows(result)
    assert row.type is TransactionType.UNCLASSIFIED
    assert [str(w) for w in result.warnings] == [
        "transactions, row 2: unreadable type is not in the mapping; imported as "
        "unclassified"
    ]


@pytest.mark.parametrize("written", ["Merger", "Spin-off", "Corp. action", "Fusión"])
def test_unlisted_type_without_digits_is_named(written: str) -> None:
    result = parse(transactions({**PURCHASE, "Transaktionstype": written}))

    assert [str(w) for w in result.warnings] == [
        f"transactions, row 2: type {written} is not in the mapping; imported as "
        "unclassified"
    ]


def test_readable_unlisted_type_of_40_characters_is_named() -> None:
    written = "Ø-type. " + "x" * 32

    result = parse(transactions({**PURCHASE, "Transaktionstype": f" {written} "}))

    assert [str(w) for w in result.warnings] == [
        f"transactions, row 2: type {written} is not in the mapping; imported as "
        "unclassified"
    ]


def test_cancelled_purchase_and_its_cancellation_share_a_pair() -> None:
    cancelled = {
        **PURCHASE,
        "Transaktionstype": "KØBT",
        "Makuleringsdato": "2026-03-05",
    }
    partner = {
        **PURCHASE,
        "Id": "900000030",
        "Bogføringsdag": "2026-03-05",
        "Transaktionstype": "ANNULLERET KØB",
        "Beløb": "12.345,67",
        "Makuleringsdato": "2026-03-05",
    }
    other = {**PURCHASE, "Id": "900000031", "Notanummer": "", "Verifikationsnummer": ""}

    purchase, reversal, unpaired = only_rows(
        parse(transactions(cancelled, partner, other))
    )

    assert purchase.type is TransactionType.BUY
    assert purchase.reversal is False
    assert purchase.cancelled_on == date(2026, 3, 5)
    assert reversal.type is TransactionType.BUY
    assert reversal.reversal is True
    assert reversal.cancelled_on == date(2026, 3, 5)
    assert reversal.quantity == Decimal("10")
    assert purchase.pair_ref == reversal.pair_ref == ("5550001", "7770001")
    assert unpaired.pair_ref is None


def test_pair_is_none_without_cancellation_in_the_mapping() -> None:
    values = changed(nordnet(), "transactions.cancellation", None)

    (row,) = only_rows(parse(transactions(PURCHASE), values=values))

    assert row.pair_ref is None


# T014: the de-duplication key

FINGERPRINT = ["account_ref", "trade_date", "type", "isin", "quantity", "amount"]


def fingerprinted() -> Values:
    return changed(nordnet(), "transactions.dedup", {"fingerprint": FINGERPRINT})


def test_key_from_the_broker_id() -> None:
    (row,) = only_rows(parse(transactions(PURCHASE)))

    assert row.dedup_key == "nordnet:id:900000001"


def test_identical_rows_differ_only_in_their_occurrence_number() -> None:
    first, second, other = only_rows(
        parse(
            transactions(PURCHASE, PURCHASE, {**PURCHASE, "Antal": "11"}),
            values=fingerprinted(),
        )
    )

    prefix, _, number = first.dedup_key.rpartition(":")
    assert re.fullmatch("nordnet:fp:[0-9a-f]{64}", prefix)
    assert number == "1"
    assert second.dedup_key == f"{prefix}:2"
    assert other.dedup_key.endswith(":1")
    assert other.dedup_key != first.dedup_key


@pytest.mark.parametrize(
    "change",
    [
        {"Depot": "11112222"},
        {"Handelsdag": "2026-03-03"},
        {"Transaktionstype": "Solgt"},
        {"ISIN": "US0000000002"},
        {"Antal": "10,5"},
        {"Beløb": "-12.345,68"},
        {15: "EUR"},
    ],
)
def test_a_change_in_a_fingerprint_field_changes_the_key(
    change: dict[str | int, str],
) -> None:
    rows = only_rows(
        parse(transactions(PURCHASE, {**PURCHASE, **change}), values=fingerprinted())
    )

    assert rows[0].dedup_key != rows[1].dedup_key
    assert rows[1].dedup_key.endswith(":1")


def test_fields_outside_the_fingerprint_do_not_change_the_key() -> None:
    other = {**PURCHASE, "Id": "900000099", "Transaktionstekst": "Other", "Kurs": "1"}

    first, second = only_rows(
        parse(transactions(PURCHASE, other), values=fingerprinted())
    )

    assert second.dedup_key == first.dedup_key[:-1] + "2"


def test_how_a_number_is_written_does_not_change_the_key() -> None:
    rows = only_rows(
        parse(
            transactions(
                {**PURCHASE, "Antal": "10,0"},
                {**PURCHASE, "Antal": "10,00", "Beløb": "-12.345,670"},
            ),
            values=fingerprinted(),
        )
    )

    assert rows[1].dedup_key == rows[0].dedup_key[:-1] + "2"


def test_the_same_file_gives_the_same_keys() -> None:
    data = transactions(PURCHASE, PURCHASE, {**PURCHASE, "Antal": "3"})

    first = [row.dedup_key for row in only_rows(parse(data, values=fingerprinted()))]
    again = [row.dedup_key for row in only_rows(parse(data, values=fingerprinted()))]

    assert first == again
    assert len(set(first)) == 3


def test_row_without_its_id_is_an_error_when_the_id_is_the_key() -> None:
    result = parse(transactions({**PURCHASE, "Id": ""}))

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [
        "transactions, row 2, Id: required field is empty"
    ]


# T016: row errors, with the kind, row and column, and no cell content

FAULTS = Path(__file__).parents[1] / "fixtures/synthetic/brokers/nordnet/faults"
# Each fault sample plants one of these, and none may appear in an error or warning
PLANTED = ["9.876,543.21", "9876", "2031-02-30", "Plantedtext Qx", "QZX9", "4.321,98"]
PLANTED += ["4321", "Plantedextra Qx", "Plantedname Qx", "12345678"]


@pytest.mark.parametrize(
    ("sample", "errors"),
    [
        (
            "bad-number",
            ["transactions, row 3, Beløb: not a number in the mapping's style"],
        ),
        (
            "bad-date",
            ["transactions, row 3, Handelsdag: not a date in the mapping's format"],
        ),
        (
            "empty-required",
            ["transactions, row 3, Transaktionstype: required field is empty"],
        ),
        ("bad-currency", ["transactions, row 3, position 15: not a currency code"]),
        (
            "amount-without-currency",
            ["transactions, row 3, position 28: the currency of brokerage is empty"],
        ),
        ("too-many-fields", ["transactions, row 3: has 31 fields; the header has 30"]),
        ("too-few-fields", ["transactions, row 3: has 29 fields; the header has 30"]),
        (
            "buy-without-quantity-and-price",
            ["transactions, row 3: buy needs quantity and price"],
        ),
        (
            "dividend-without-instrument",
            ["transactions, row 3: dividend needs isin, ticker or name"],
        ),
        (
            "several-faults",
            [
                "transactions, row 3, Beløb: not a number in the mapping's style",
                "transactions, row 4, Handelsdag: not a date in the mapping's format",
                "transactions, row 5, Transaktionstype: required field is empty",
                "transactions, row 6, position 15: not a currency code",
                "transactions, row 7: has 31 fields; the header has 30",
            ],
        ),
        (
            "holdings-empty-required",
            ["holdings, row 3, Antal: required field is empty"],
        ),
    ],
)
def test_fault_gives_an_error_and_no_rows(
    sample: str,
    errors: list[str],
    captured: tuple[pytest.LogCaptureFixture, _Started],
) -> None:
    kind = HOLDINGS if sample.startswith("holdings") else TRANSACTIONS

    result = parse((FAULTS / f"{sample}.csv").read_bytes(), kind)

    assert result.rows == ()
    assert [str(error) for error in result.errors] == errors
    assert all(error.kind is kind for error in result.errors)
    shown = repr(result) + "".join(map(str, (*result.errors, *result.warnings)))
    for value in PLANTED:
        assert value not in shown
    assert_nothing_logged_or_traced(captured)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"Antal": ""}, "buy needs quantity"),
        ({"Kurs": ""}, "buy needs price"),
        (
            {"Transaktionstype": "Solgt", "Kurs": "", "Antal": ""},
            "sell needs quantity and price",
        ),
        (
            {"Transaktionstype": "Fission indlæg", "Værdipapirer": "", "ISIN": ""},
            "corporate_action needs isin, ticker or name",
        ),
        ({"Værdipapirer": "", "ISIN": ""}, "buy needs isin, ticker or name"),
        ({"Handelsdag": ""}, "Handelsdag: required field is empty"),
        ({"Beløb": ""}, "Beløb: required field is empty"),
        ({15: ""}, "position 15: required field is empty"),
        ({"Kurs": "1,5", 19: ""}, "position 19: the currency of price is empty"),
        (
            {"Bogføringsdag": "14-01-2026"},
            "Bogføringsdag: not a date in the mapping's format",
        ),
        ({"Antal": "1e3"}, "Antal: not a number in the mapping's style"),
        ({13: "dkk"}, "position 13: not a currency code"),
    ],
)
def test_row_rule(change: dict[str | int, str], error: str) -> None:
    result = parse(transactions({**PURCHASE, **change}))

    # A rule of the type names no column; a field's problem names its column
    place = ", " if ":" in error else ": "
    assert result.rows == ()
    assert [str(e) for e in result.errors] == [f"transactions, row 2{place}{error}"]


# A row with a price whose `Valuta` after `Resultat` is empty
NO_RESULT: dict[str | int, str] = {**PURCHASE, 19: ""}
DROPPED = "transactions, row 2: price has no currency; imported without it"


def test_price_takes_the_cost_basis_currency_without_a_result_currency() -> None:
    purchase = {**NO_RESULT, "Indkøbsværdi": "1.234,50", 17: "SEK"}

    result = parse(transactions(purchase))

    (row,) = only_rows(result)
    assert row.price == Amount(Decimal("123.45"), "SEK")
    assert result.warnings == ()


def test_result_currency_comes_before_the_cost_basis_currency() -> None:
    purchase = {**PURCHASE, "Indkøbsværdi": "1.234,50", 17: "SEK"}

    (row,) = only_rows(parse(transactions(purchase)))

    assert row.price.currency == "USD"


@pytest.mark.parametrize(
    "change",
    [
        {"Transaktionstype": "Udbytte"},
        {"Transaktionstype": "Udbytteskat"},
        {"Transaktionstype": "Annulleret køb"},
        {"Transaktionstype": "Indløsning"},
    ],
)
def test_price_without_a_currency_is_left_out_with_a_warning(
    change: dict[str | int, str],
) -> None:
    result = parse(transactions({**NO_RESULT, **change}))

    (row,) = only_rows(result)
    assert row.price is None
    assert row.amount == Amount(Decimal("-12345.67"), "DKK")
    assert row.quantity == Decimal(10)
    assert DROPPED in [str(warning) for warning in result.warnings]


@pytest.mark.parametrize(
    ("written", "kind", "reversal", "quantity"),
    [
        ("BYTTE INDLÆG  VP", "transfer_in", False, "10"),
        ("BYTTE OVERF. VP", "transfer_out", False, "-10"),
        ("SPLIT INDLÆG  VP", "transfer_in", False, "10"),
        ("SPLIT OVERF.  VP", "transfer_out", False, "-10"),
        ("INDLØSNING OVERF. VP", "transfer_out", False, "-10"),
        ("INDLØSNING VÆRDIPAPIR LIKVID", "corporate_action", False, "10"),
        ("ANNULERING AF UDBYTTE", "dividend", True, "10"),
        ("ANNULLERING UDBYTTESKAT", "tax_withheld", True, "10"),
    ],
)
def test_corporate_and_cancelled_types_keep_their_direction(
    written: str, kind: str, reversal: bool, quantity: str
) -> None:
    result = parse(transactions({**NO_RESULT, "Transaktionstype": written}))

    (row,) = only_rows(result)
    assert (row.type.value, row.reversal) == (kind, reversal)
    assert row.quantity == Decimal(quantity)
    assert [str(warning) for warning in result.warnings] == [DROPPED]


def test_reversal_still_needs_its_price_cell() -> None:
    change = {"Transaktionstype": "Annulleret køb", "Kurs": ""}

    result = parse(transactions({**NO_RESULT, **change}))

    assert [str(e) for e in result.errors] == ["transactions, row 2: buy needs price"]


def test_cash_type_needs_no_instrument_and_an_empty_amount_no_currency() -> None:
    deposit = {
        "Id": "900000050",
        "Handelsdag": "2026-03-02",
        "Transaktionstype": "Indbetaling",
        "Beløb": "1.000,00",
        15: "DKK",
        "Samlede afgifter": "",
        13: "",
    }

    (row,) = only_rows(parse(transactions(deposit)))

    assert row.type is TransactionType.DEPOSIT
    assert row.fees is None
    assert (row.isin, row.ticker, row.name, row.quantity, row.price) == (None,) * 5


def test_unclassified_row_needs_no_instrument() -> None:
    unlisted = {**PURCHASE, "Transaktionstype": "Other", "Værdipapirer": "", "ISIN": ""}

    (row,) = only_rows(parse(transactions({**unlisted, "Antal": "", "Kurs": ""})))

    assert row.type is TransactionType.UNCLASSIFIED


def test_every_error_of_a_file_is_listed() -> None:
    rows = [{**PURCHASE, "Id": f"9000001{i}", "Antal": "x"} for i in range(5)]

    result = parse(transactions(PURCHASE, *rows))

    assert [e.row for e in result.errors] == [3, 4, 5, 6, 7]
    assert result.rows == ()


# T017: a file fails as a whole before any data row is read


def with_header(header: list[str], *rows: dict[str | int, str]) -> bytes:
    lines = [header, *(line(TRANSACTION_HEADER, r) for r in rows)]
    return text(lines).encode("utf-8")


def renamed(position: int, name: str) -> list[str]:
    header = list(TRANSACTION_HEADER)
    header[position - 1] = name
    return header


@pytest.mark.parametrize(
    ("header", "values", "error"),
    [
        (
            renamed(24, "Annulleringsdato"),
            None,
            "header lacks a column the mapping needs: Makuleringsdato",
        ),
        (
            renamed(27, "Kurtage i alt"),
            None,
            "header lacks a column the mapping needs: Kurtage",
        ),
        (
            renamed(15, "Currency"),
            None,
            "header lacks a column the mapping needs: Valuta at position 15",
        ),
        (
            TRANSACTION_HEADER[:27],
            None,
            "header lacks a column the mapping needs: Valuta at position 28",
        ),
        (
            renamed(11, "Kurs"),
            None,
            "header repeats a column the mapping reads by name: Kurs",
        ),
        (
            renamed(29, "Notanummer"),
            None,
            "header repeats a column the mapping reads by name: Notanummer",
        ),
        (
            TRANSACTION_HEADER,
            changed(
                nordnet(),
                "transactions.columns.text",
                {"position": 14, "header": "Beløb"},
            ),
            "two fields read the same column: amount and text",
        ),
        (
            TRANSACTION_HEADER,
            changed(
                nordnet(),
                "transactions.cancellation.pair_on",
                ["Notanumer", "Verifikationsnummer"],
            ),
            "header lacks a column the mapping needs: Notanumer",
        ),
        (
            TRANSACTION_HEADER,
            changed(nordnet(), "transactions.sensitive.drop", ["Sald"]),
            "header lacks a column the mapping needs: Sald",
        ),
        (
            TRANSACTION_HEADER,
            changed(
                nordnet(),
                "transactions.sensitive.drop",
                [{"position": 20, "header": "Saldo"}],
            ),
            "header lacks a column the mapping needs: Saldo at position 20",
        ),
        (
            renamed(21, "Saldo i alt"),
            None,
            "header lacks a column the mapping needs: Saldo",
        ),
    ],
)
def test_header_problem_fails_the_file(
    header: list[str], values: Values | None, error: str
) -> None:
    bad_row = {**PURCHASE, "Beløb": "x"}

    result = parse(with_header(header, PURCHASE, bad_row), values=values)

    assert result.rows == ()
    # The data rows are not read, so their faults are not reported
    assert [str(e) for e in result.errors] == [f"transactions: {error}"]
    assert result.errors[0].row is None


def test_every_header_problem_is_listed_once() -> None:
    header = renamed(1, "Ident")
    header[23] = "Annulleringsdato"

    result = parse(with_header(header, PURCHASE))

    assert [str(e) for e in result.errors] == [
        "transactions: header lacks a column the mapping needs: Id",
        "transactions: header lacks a column the mapping needs: Makuleringsdato",
    ]


@pytest.mark.parametrize(
    "crafted",
    [
        'Makuleringsdato=HYPERLINK("http://example.invalid")',
        "Makuleringsdato‮",
        "Plantedheader Qx",
    ],
)
def test_crafted_header_text_never_reaches_an_error(crafted: str) -> None:
    result = parse(with_header(renamed(24, crafted), PURCHASE))

    assert [str(e) for e in result.errors] == [
        "transactions: header lacks a column the mapping needs: Makuleringsdato"
    ]
    assert crafted not in repr(result)


def test_quote_out_of_place_fails_the_file() -> None:
    bad = line(TRANSACTION_HEADER, {**PURCHASE, "Id": "900000002"})
    bad[22] = '"Synthetic"text'
    data = transactions(PURCHASE) + ("\t".join(bad) + "\n").encode()

    result = parse(data)

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [
        "transactions, row 3: cannot be split into fields: a quote is out of place"
    ]


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"", "holdings: has no header row"),
        (codecs.BOM_UTF16_LE, "holdings: has no header row"),
        (utf16("\r\n\r\n"), "holdings: has no header row"),
        (b"\xff\xfeA", "holdings: not valid utf-16"),
        ("Navn\tVærdi\n".encode("latin-1"), "holdings: not valid utf-8"),
    ],
)
def test_unreadable_file_fails_as_a_whole(data: bytes, error: str) -> None:
    result = parse(data, HOLDINGS)

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [error]


def test_fixed_utf16_without_a_byte_order_mark_fails() -> None:
    values = changed(nordnet(), "holdings.encoding", "utf-16")
    data = text([HOLDING_HEADER]).encode("utf-16-le")

    result = parse(data, HOLDINGS, values)

    assert [str(e) for e in result.errors] == [
        "holdings: utf-16 needs a byte-order mark"
    ]


def test_file_shorter_than_its_preamble_has_no_header_row() -> None:
    result = parse(b"Preamble only\n", HOLDINGS, semicolon_holdings(3))

    assert [str(e) for e in result.errors] == ["holdings: has no header row"]


# Review finding 1: PostgreSQL text cannot hold a NUL character


@pytest.mark.parametrize(
    ("change", "column"),
    [
        ({"Transaktionstekst": "Synthetic\x00text"}, "Transaktionstekst"),
        ({"Værdipapirer": "\x00"}, "Værdipapirer"),
        ({"Notanummer": "3000\x0000001"}, "Notanummer"),
    ],
)
def test_a_nul_in_a_read_cell_is_a_row_error(
    change: dict[str | int, str], column: str
) -> None:
    result = parse(transactions(PURCHASE, {**PURCHASE, "Id": "900000002", **change}))

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [
        f"transactions, row 3, {column}: contains a NUL character"
    ]
    assert "\x00" not in repr(result)


def test_a_nul_in_a_cell_the_mapping_does_not_read_is_no_error() -> None:
    result = parse(transactions({**PURCHASE, "Middelkurs": "\x00"}))

    assert len(only_rows(result)) == 1


# Review finding 2: an encoding error in a data row has its row number


def test_an_encoding_error_in_a_data_row_names_the_row() -> None:
    good = transactions(PURCHASE)
    data = good + good.splitlines(keepends=True)[1].replace(b"Synthetic", b"\xffyn")

    result = parse(data)

    assert result.rows == ()
    assert [str(e) for e in result.errors] == ["transactions, row 3: not valid utf-8"]


# The maintainer's answer to the open question: after an encoding error in a data row,
# the parser goes on, so that the report lists every error (US3-AS3)

HOLDING: dict[str | int, str] = {
    "Navn": "Synthetic Bank A/S",
    "Valuta": "DKK",
    "Antal": "10",
    "GAK/gns. kurs": "98,10",
    "ISIN": "DK0000000019",
    "Market": "Nasdaq Copenhagen A/S",
}


def test_an_encoding_error_and_a_later_number_error_are_both_reported() -> None:
    lines = transactions(
        PURCHASE,
        {**PURCHASE, "Id": "900000002", "Transaktionstekst": "Secret MARK"},
        {**PURCHASE, "Id": "900000003"},
        {**PURCHASE, "Id": "900000004", "Beløb": "9.876,543.21"},
    )
    data = lines.replace(b"MARK", b"\xff\xfe")

    result = parse(data)

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [
        "transactions, row 3: not valid utf-8",
        "transactions, row 5, Beløb: not a number in the mapping's style",
    ]
    assert "Secret" not in repr(result) and "9.876" not in repr(result)


@pytest.mark.parametrize("stray", [b"\x41", b"\x00\xd8"], ids=["odd byte", "surrogate"])
def test_utf16_finds_the_next_row_after_an_encoding_error(stray: bytes) -> None:
    good = holdings(
        HOLDING, {**HOLDING, "Navn": "Secret MARK"}, {**HOLDING, "Antal": ""}
    )
    data = good.replace("MARK".encode("utf-16-le"), stray)

    result = parse(data, HOLDINGS)

    assert [str(e) for e in result.errors] == [
        "holdings, row 3: not valid utf-16",
        "holdings, row 4, Antal: required field is empty",
    ]


def test_an_encoding_error_inside_a_quoted_field_marks_its_record() -> None:
    header = text([TRANSACTION_HEADER]).encode()
    row = transactions(PURCHASE).split(b"\n")[1]
    quoted = row.replace(b"Synthetic purchase", b'"Secret\n\xff line"')

    result = parse(
        header + quoted + b"\n" + row.replace(b"900000001", b"900000002") + b"\n"
    )

    # The record starts on line 2; the bad byte is on line 3
    assert [str(e) for e in result.errors] == ["transactions, row 3: not valid utf-8"]


def test_a_file_whose_only_error_is_its_encoding_still_stores_nothing() -> None:
    data = transactions(PURCHASE, {**PURCHASE, "Id": "900000002"})
    lines = data.split(b"\n")
    lines[2] = lines[2].replace(b"Synthetic", b"\xffynthetic")

    result = parse(b"\n".join(lines))

    assert result.rows == ()
    assert [str(e) for e in result.errors] == ["transactions, row 3: not valid utf-8"]


# Spec review finding 1: the rows read without error stay available to check


def test_a_file_with_errors_keeps_its_readable_rows_apart() -> None:
    result = parse(
        transactions(
            PURCHASE,
            {**PURCHASE, "Id": "900000002", "Beløb": "x"},
            {**PURCHASE, "Id": "900000003"},
        )
    )

    assert result.rows == ()
    assert [str(e) for e in result.errors] == [
        "transactions, row 3, Beløb: not a number in the mapping's style"
    ]
    assert [r.row_number for r in result.readable_rows] == [2, 4]


def test_a_file_without_errors_gives_the_same_rows_to_read_and_store() -> None:
    result = parse(transactions(PURCHASE))

    assert result.readable_rows == result.rows != ()


# T009: a market that is not in the mapping (spec 010, research R13a)


def holding_in(market: str) -> dict[str | int, str]:
    return {**HOLDING, "Market": market}


def test_a_market_that_is_not_in_the_mapping_is_a_warning_and_the_row_is_kept() -> None:
    result = parse(holdings(holding_in("Synthetic Paris")), HOLDINGS, key=None)

    (row,) = only_rows(result)
    assert row.exchange == "Synthetic Paris"
    assert [str(w) for w in result.warnings] == [
        "holdings, row 2: market Synthetic Paris is not in the mapping; the holding "
        "has no instrument until it is added"
    ]


@pytest.mark.parametrize(
    "written",
    [
        "X" * 61,
        "=HYPERLINK(1)",
        "Market; with, marks",
        "Mar\u202eket",
        "1234567890",  # no letter: could be an account number
        "12-34 56/78",
        "Market_Name",  # "_" is not in the vocabulary of REQ-003
        "Market\u00b2",  # a superscript is not a digit
        "\u0663\u0664",  # Arabic-Indic digits, no letter
    ],
)
def test_an_unreadable_market_is_not_named(written: str) -> None:
    result = parse(holdings(holding_in(written)), HOLDINGS, key=None)

    assert [str(w) for w in result.warnings] == [
        "holdings, row 2: unreadable market is not in the mapping; the holding has "
        "no instrument until it is added"
    ]


@pytest.mark.parametrize(
    "written", ["Nasdaq", "  nasdaq ", "NASDAQ   COPENHAGEN A/S", "Xetra", ""]
)
def test_a_known_or_empty_market_gets_no_warning(written: str) -> None:
    result = parse(holdings(holding_in(written)), HOLDINGS, key=None)

    assert result.warnings == ()


@pytest.mark.parametrize(
    "written", ["Nasdaq 100", "Børs København A/S", "Bourse de Paris - 1", "Xetra.2"]
)
def test_a_market_of_letters_digits_and_marks_is_named(written: str) -> None:
    result = parse(holdings(holding_in(written)), HOLDINGS, key=None)

    assert [str(w) for w in result.warnings] == [
        f"holdings, row 2: market {written} is not in the mapping; the holding has "
        "no instrument until it is added"
    ]


def test_a_market_of_60_characters_is_named() -> None:
    written = "Synthetic & Co. " + "x" * 44

    result = parse(holdings(holding_in(written)), HOLDINGS, key=None)

    assert [str(w) for w in result.warnings] == [
        f"holdings, row 2: market {written} is not in the mapping; the holding has "
        "no instrument until it is added"
    ]


def test_transactions_get_no_market_warning() -> None:
    result = parse(transactions(PURCHASE), values=without_account())

    assert result.warnings == ()
