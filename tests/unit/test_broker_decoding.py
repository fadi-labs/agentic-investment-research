"""Decoding an export by its byte-order mark, strictly."""

import codecs

import pytest

from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    RowError,
)
from agentic_investment_research.infrastructure.brokers.mapping_importer.decoding import (
    FileProblem,
    decode,
    decode_rows,
)

TEXT = "Navn\tValuta\nSynthetic Æble A/S\tDKK\n"
KIND = ExportKind.HOLDINGS


@pytest.mark.parametrize(
    "data",
    [
        codecs.BOM_UTF8 + TEXT.encode("utf-8"),
        codecs.BOM_UTF16_LE + TEXT.encode("utf-16-le"),
        codecs.BOM_UTF16_BE + TEXT.encode("utf-16-be"),
        TEXT.encode("utf-8"),
    ],
    ids=["utf-8 mark", "utf-16 le mark", "utf-16 be mark", "utf-8 without mark"],
)
def test_auto_reads_the_byte_order_mark(data: bytes) -> None:
    assert decode(data, "auto", KIND) == TEXT


@pytest.mark.parametrize(
    "data", [TEXT.encode("utf-8"), codecs.BOM_UTF8 + TEXT.encode("utf-8")]
)
def test_utf8_removes_a_byte_order_mark(data: bytes) -> None:
    assert decode(data, "utf-8", KIND) == TEXT


@pytest.mark.parametrize(
    "data",
    [
        codecs.BOM_UTF16_LE + TEXT.encode("utf-16-le"),
        codecs.BOM_UTF16_BE + TEXT.encode("utf-16-be"),
    ],
)
def test_utf16_reads_either_byte_order(data: bytes) -> None:
    assert decode(data, "utf-16", KIND) == TEXT


def problem(data: bytes, encoding: str, kind: ExportKind = KIND) -> RowError:
    with pytest.raises(FileProblem) as raised:
        decode(data, encoding, kind)  # type: ignore[arg-type]
    return raised.value.error


@pytest.mark.parametrize(
    "data",
    [TEXT.encode("utf-16-le"), TEXT.encode("utf-8"), codecs.BOM_UTF8 + b"x"],
    ids=["utf-16 without mark", "utf-8", "utf-8 mark"],
)
def test_utf16_without_a_byte_order_mark_fails(data: bytes) -> None:
    error = problem(data, "utf-16", ExportKind.TRANSACTIONS)

    assert str(error) == "transactions: utf-16 needs a byte-order mark"


@pytest.mark.parametrize(
    ("data", "encoding", "shown"),
    [
        ("Navn\tSecretÆ\n".encode("latin-1"), "auto", "holdings: not valid utf-8"),
        ("Navn\tSecretÆ\n".encode("latin-1"), "utf-8", "holdings: not valid utf-8"),
        (
            codecs.BOM_UTF16_LE + "Secret".encode("utf-16-le") + b"\x00",
            "utf-16",
            "holdings: not valid utf-16",
        ),
        (
            codecs.BOM_UTF16_LE + "Secret".encode("utf-16-le") + b"\x00\xd8",
            "auto",
            "holdings: not valid utf-16",
        ),
        (
            codecs.BOM_UTF16_LE + TEXT.encode("utf-16-le"),
            "utf-8",
            "holdings: not valid utf-8",
        ),
    ],
)
def test_bad_bytes_fail_with_the_kind_and_encoding(
    data: bytes, encoding: str, shown: str
) -> None:
    error = problem(data, encoding)

    assert str(error) == shown
    assert error.row is None
    assert error.column is None
    assert "Secret" not in repr(error)


# Review finding 2, and the maintainer's answer: a bad byte after the header row marks
# its line, and the lines after it are read as usual

LE, BE = codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE


def le(text: str) -> bytes:
    return text.encode("utf-16-le")


def be(text: str) -> bytes:
    return text.encode("utf-16-be")


@pytest.mark.parametrize(
    ("data", "encoding", "bad", "after"),
    [
        (
            b"Navn\tValuta\nSynthetic\tDKK\nSecret \xff\tDKK\nNext\tEUR\n",
            "auto",
            {3},
            "Next",
        ),
        (
            b"Navn\tValuta\r\nA\tDKK\r\n\r\nSecret \xff\tDKK\r\nNext\tEUR\r\n",
            "utf-8",
            {4},
            "Next",
        ),
        (b"Navn\tValuta\rA\tDKK\rSecret \xc3(\tDKK\rNext\tEUR\r", "auto", {3}, "Next"),
        (b"Navn\tValuta\n\xffA\n\xfeB\nNext\tEUR", "auto", {2, 3}, "Next"),
        # A lone surrogate: two bytes, so the rows after it stay aligned
        (
            LE
            + le("Navn\tValuta\r\nA\tDKK\r\nSecret")
            + b"\x00\xd8"
            + le("\tDKK\r\nNext\tEUR\r\n"),
            "utf-16",
            {3},
            "Next",
        ),
        # A stray byte: an odd number, so the next row must be found again
        (
            LE
            + le("Navn\tValuta\nA\tDKK\nSecret")
            + b"\x41"
            + le("\tDKK\nNext\tEUR\nLast\tUSD\n"),
            "auto",
            {3},
            "Next",
        ),
        (
            BE + be("Navn\tValuta\r\nSecret") + b"\x41" + be("\tDKK\r\nNext\tEUR\r\n"),
            "utf-16",
            {2},
            "Next",
        ),
    ],
    ids=[
        "utf-8 lf",
        "utf-8 crlf, blank line",
        "utf-8 cr",
        "utf-8 two rows",
        "utf-16 lone surrogate",
        "utf-16 le stray byte",
        "utf-16 be stray byte",
    ],
)
def test_a_bad_byte_in_a_data_row_marks_only_its_line(
    data: bytes, encoding: str, bad: set[int], after: str
) -> None:
    decoded = decode_rows(data, encoding, KIND)  # type: ignore[arg-type]

    assert decoded.bad_lines == frozenset(bad)
    lines = decoded.text.splitlines()
    first_after = max(bad)  # the line after the last bad one, counted from 0
    assert lines[first_after].startswith(after)
    assert "Secret" not in repr(decoded.bad_lines)
    # The good lines are as they were
    assert lines[0] == "Navn\tValuta"


def test_text_without_bad_bytes_has_no_bad_lines() -> None:
    decoded = decode_rows(TEXT.encode("utf-8"), "utf-8", KIND)

    assert (decoded.text, decoded.bad_lines) == (TEXT, frozenset())


def test_a_bad_byte_in_the_header_row_stays_a_problem_of_the_file() -> None:
    data = b"Preamble\nNavn\t\xff\nA\tDKK\n"

    with pytest.raises(FileProblem) as raised:
        decode_rows(data, "auto", KIND, header_row=2)

    assert raised.value.error.row is None
    assert str(raised.value.error) == "holdings: not valid utf-8"
