"""Recognising an export from its header row alone (research R3, threat T13).

Every header after the signature, and every value, is made up.
"""

import codecs

import pytest

from agentic_investment_research.domain.portfolio.broker_export import ExportKind
from agentic_investment_research.infrastructure.brokers.export_reader import (
    MappingExportReader,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.detect import (
    PREFIX_SIZE,
    detect,
)
from tests.support.brokers import (
    HOLDING_HEADER,
    SAMPLES,
    TRANSACTION_HEADER,
    loaded_mapping,
)

BOTH = (loaded_mapping("nordnet"), loaded_mapping("examplebroker"))
NORDNET_ONLY = (loaded_mapping("nordnet"),)
HOLDINGS = ExportKind.HOLDINGS
TRANSACTIONS = ExportKind.TRANSACTIONS


def test_the_prefix_is_64_kib() -> None:
    assert PREFIX_SIZE == 64 * 1024


@pytest.mark.parametrize("broker", ["nordnet", "examplebroker"])
@pytest.mark.parametrize("kind", list(ExportKind))
def test_each_sample_is_recognised(broker: str, kind: ExportKind) -> None:
    data = (SAMPLES / broker / f"{kind}.csv").read_bytes()

    assert detect(data[:PREFIX_SIZE], BOTH) == (broker, kind)


@pytest.mark.parametrize(
    "data",
    [
        b"Synthetic notes, not an export\nSecond line\n",
        b"",
        b"\xff\xfe\x00",  # not text in any encoding a mapping allows
        "\t".join(HOLDING_HEADER[:3]).encode() + b"\n",  # part of the signature
    ],
    ids=["text", "empty", "binary", "part of a signature"],
)
def test_other_files_are_not_recognised(data: bytes) -> None:
    assert detect(data, BOTH) is None


@pytest.mark.parametrize("kind", list(ExportKind))
def test_a_file_of_a_broker_that_is_not_enabled_is_not_recognised(
    kind: ExportKind,
) -> None:
    data = (SAMPLES / "examplebroker" / f"{kind}.csv").read_bytes()

    assert detect(data, NORDNET_ONLY) is None


def test_the_signature_must_be_in_the_header_row() -> None:
    # examplebroker's header is row 3; here it is row 2
    data = (SAMPLES / "examplebroker" / "holdings.csv").read_bytes()
    first, _, rest = data.partition(b"\n")

    assert detect(rest, BOTH) is None


def test_a_header_row_past_the_prefix_is_not_recognised() -> None:
    data = (SAMPLES / "examplebroker" / "holdings.csv").read_bytes()
    first, _, rest = data.partition(b"\n")
    long_preamble = first + b" " * PREFIX_SIZE + b"\n" + rest

    assert detect(long_preamble[:PREFIX_SIZE], BOTH) is None


def test_detect_looks_at_no_more_than_the_prefix() -> None:
    """Given more, it still reads only the first PREFIX_SIZE bytes."""
    data = (SAMPLES / "examplebroker" / "holdings.csv").read_bytes()
    first, _, rest = data.partition(b"\n")
    long_preamble = first + b" " * PREFIX_SIZE + b"\n" + rest

    assert detect(long_preamble, BOTH) is None


def test_a_header_cut_off_by_the_prefix_is_not_recognised() -> None:
    header = "\t".join(TRANSACTION_HEADER).encode()
    data = b"x" * (PREFIX_SIZE - len(header) // 2) + b"\n" + header + b"\n"

    assert detect(data[:PREFIX_SIZE], BOTH) is None


def rows_until_past_prefix(line: str) -> str:
    return line * (PREFIX_SIZE // len(line) + 2)


def test_a_cut_off_utf16_character_at_the_prefix_end_is_accepted() -> None:
    header = "\t".join(HOLDING_HEADER) + "\r\n"
    # A character of four bytes in UTF-16, which the prefix cuts in two
    body = rows_until_past_prefix("Synthetic \U0001f600 ETF\tDKK\r\n")
    data = codecs.BOM_UTF16_LE + (header + body).encode("utf-16-le")
    cut = PREFIX_SIZE
    while data[cut - 2 : cut + 2].decode("utf-16-le", "ignore") != "\U0001f600":
        cut -= 2
    assert cut > len(header) * 2

    assert detect(data[:cut], BOTH) == ("nordnet", HOLDINGS)


def test_a_cut_off_utf8_character_at_the_prefix_end_is_accepted() -> None:
    header = "\t".join(TRANSACTION_HEADER) + "\n"
    data = (header + rows_until_past_prefix("æ")).encode("utf-8")
    prefix = data[: len(header.encode()) + 3]  # one byte into the second æ

    assert detect(prefix, BOTH) == ("nordnet", TRANSACTIONS)


def test_invalid_text_before_the_end_is_not_recognised() -> None:
    header = "\t".join(TRANSACTION_HEADER).encode("utf-8")

    assert detect(b"\xc3(" + header + b"\n", BOTH) is None


def test_quoted_header_names_are_recognised() -> None:
    header = "\t".join(f'"{name}"' for name in TRANSACTION_HEADER)

    assert detect(f"{header}\n".encode(), BOTH) == ("nordnet", TRANSACTIONS)


def test_header_names_are_trimmed() -> None:
    header = "\t".join(f" {name} " for name in TRANSACTION_HEADER)

    assert detect(f"{header}\n".encode(), BOTH) == ("nordnet", TRANSACTIONS)


def test_a_header_with_both_signatures_is_not_recognised() -> None:
    """Mapping validation forbids it; if it happened, the file is not guessed."""
    header = "\t".join([*TRANSACTION_HEADER, *HOLDING_HEADER])

    assert detect(f"{header}\n".encode(), BOTH) is None


def test_the_reader_detects_parses_and_lists_what_it_checks() -> None:
    reader = MappingExportReader(BOTH, None)
    data = (SAMPLES / "nordnet" / "holdings.csv").read_bytes()

    assert reader.prefix_size == PREFIX_SIZE
    assert reader.detect(data[: reader.prefix_size]) == ("nordnet", HOLDINGS)
    assert reader.checked() == [
        ("nordnet", HOLDINGS),
        ("nordnet", TRANSACTIONS),
        ("examplebroker", HOLDINGS),
        ("examplebroker", TRANSACTIONS),
    ]
    assert reader.mapping_version("nordnet") == 3
    result = reader.parse("nordnet", HOLDINGS, data)
    assert (result.broker, result.kind, result.errors) == ("nordnet", HOLDINGS, ())
    assert len(result.rows) == 4


def test_the_reader_names_a_field_by_its_header_in_the_mapping() -> None:
    reader = MappingExportReader(BOTH, None)

    assert reader.column_label("nordnet", TRANSACTIONS, "broker_txn_id") == "Id"
    assert reader.column_label("examplebroker", HOLDINGS, "as_of") == ("Valuation date")
    # A repeated header is named by its position, as the parser names it
    assert reader.column_label("nordnet", TRANSACTIONS, "amount_currency") == (
        "position 15"
    )
    assert reader.column_label("nordnet", HOLDINGS, "as_of") is None


# Review finding 2: detection reads only as far as the header row needs


@pytest.mark.parametrize("cut", [False, True], ids=["whole file", "cut prefix"])
def test_a_bad_byte_after_the_header_row_does_not_stop_detection(cut: bool) -> None:
    header = "\t".join(TRANSACTION_HEADER).encode("utf-8") + b"\n"
    data = header + b"Synthetic \xff row\n" + rows_until_past_prefix("a\n").encode()

    prefix = data[:PREFIX_SIZE] if cut else header + b"Synthetic \xff row\n"

    assert detect(prefix, BOTH) == ("nordnet", TRANSACTIONS)


def test_a_bad_byte_in_the_header_row_is_not_recognised() -> None:
    header = "\t".join(TRANSACTION_HEADER).encode("utf-8")

    assert detect(header + b"\xff\n", BOTH) is None
