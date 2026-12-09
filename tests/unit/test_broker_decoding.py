"""Decoding an export by its byte-order mark, strictly."""

import codecs

import pytest

from agentic_investment_research.domain.broker_export import ExportKind, RowError
from agentic_investment_research.infrastructure.brokers.mapping_importer.decoding import (
    FileProblem,
    decode,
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
