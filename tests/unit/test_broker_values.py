"""Numbers, dates, currencies and sign rules as a mapping describes them."""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.infrastructure.brokers.mapping_importer.values import (
    apply_sign,
    parse_currency,
    parse_date,
    parse_number,
)

DANISH = {"decimal": ",", "thousands": "."}
ENGLISH = {"decimal": ".", "thousands": ","}


@pytest.mark.parametrize(
    ("text", "style", "expected"),
    [
        ("-12.345,67", DANISH, "-12345.67"),
        ("1,234.56", ENGLISH, "1234.56"),
        ("+1.234,5", DANISH, "1234.5"),
        ("+7", ENGLISH, "7"),
        ("1234,56", DANISH, "1234.56"),
        ("1.234.567,000", DANISH, "1234567.000"),
        ("0,10", DANISH, "0.10"),
        ("-0", DANISH, "0"),
        ("12 345,6", {"decimal": ",", "thousands": " "}, "12345.6"),
        ("12345,6", {"decimal": ",", "thousands": None}, "12345.6"),
        (
            "0.123456789012345678901234567891",
            ENGLISH,
            "0.123456789012345678901234567891",
        ),
    ],
)
def test_number_is_exact(text: str, style: dict[str, str], expected: str) -> None:
    number = parse_number(text, style["decimal"], style["thousands"])

    assert isinstance(number, Decimal)
    assert number == Decimal(expected)
    # Kept as written, with no rounding: the exponent is that of the text
    assert number.as_tuple().exponent == Decimal(expected).as_tuple().exponent


@pytest.mark.parametrize(
    ("text", "style"),
    [
        ("1.23,4", DANISH),
        ("1,2,3", DANISH),
        ("1,2,3", ENGLISH),
        ("12-", DANISH),
        ("(5)", DANISH),
        ("1e3", ENGLISH),
        ("1E3", DANISH),
        ("NaN", DANISH),
        ("Infinity", ENGLISH),
        ("", DANISH),
        (" ", DANISH),
        ("1,23", ENGLISH),  # a thousands separator without a group of three
        ("12,", DANISH),
        (",5", DANISH),
        ("1..234", DANISH),
        ("1.2345", DANISH),
        ("--1", DANISH),
        ("1 234,5", DANISH),
        ("1.234,5", {"decimal": ",", "thousands": None}),
        ("١٢٣", DANISH),  # digits of another script
        ("0x1F", ENGLISH),
    ],
)
def test_number_in_another_form_is_rejected(text: str, style: dict[str, str]) -> None:
    assert parse_number(text, style["decimal"], style["thousands"]) is None


@pytest.mark.parametrize(
    ("text", "date_format", "expected"),
    [
        ("2026-12-31", "iso", date(2026, 12, 31)),
        ("2024-02-29", "iso", date(2024, 2, 29)),
        ("31/12/2026", "%d/%m/%Y", date(2026, 12, 31)),
        ("31-12-2026", "%d-%m-%Y", date(2026, 12, 31)),
        ("12.31.2026", "%m.%d.%Y", date(2026, 12, 31)),
        ("2026/12/31", "%Y/%m/%d", date(2026, 12, 31)),
    ],
)
def test_date_is_read(text: str, date_format: str, expected: date) -> None:
    assert parse_date(text, date_format) == expected


@pytest.mark.parametrize(
    ("text", "date_format"),
    [
        ("2026-02-30", "iso"),
        ("2025-02-29", "iso"),
        ("2026-1-05", "iso"),
        ("2026-01-5", "iso"),
        ("5/01/2026", "%d/%m/%Y"),
        ("05/1/2026", "%d/%m/%Y"),
        ("30/02/2026", "%d/%m/%Y"),
        ("31-12-2026", "%d/%m/%Y"),
        ("2026-12-31T10:00", "iso"),
        ("2026-12-31", "%d/%m/%Y"),
        ("", "iso"),
        ("26-12-31", "iso"),
    ],
)
def test_impossible_or_other_date_is_rejected(text: str, date_format: str) -> None:
    assert parse_date(text, date_format) is None


@pytest.mark.parametrize("text", ["DKK", "USD", "EUR", "SEK"])
def test_currency_code_is_read(text: str) -> None:
    assert parse_currency(text) == text


@pytest.mark.parametrize("text", ["dkk", "DK", "DKKK", "D1K", "ÆØÅ", "", "kr."])
def test_other_currency_text_is_rejected(text: str) -> None:
    assert parse_currency(text) is None


@pytest.mark.parametrize(
    ("rule", "value", "expected"),
    [
        ("as_is", "12.50", "12.50"),
        ("as_is", "-12.50", "-12.50"),
        ("as_is", "0", "0"),
        ("negate", "12.50", "-12.50"),
        ("negate", "-12.50", "12.50"),
        ("negate", "0.00", "0.00"),
        ("positive", "12.50", "12.50"),
        ("positive", "-12.50", "12.50"),
        ("positive", "0", "0"),
        ("negative", "12.50", "-12.50"),
        ("negative", "-12.50", "-12.50"),
        ("negative", "0", "0"),
        # Longer than the default precision of 28 digits, which must not round it
        (
            "negate",
            "1.23456789012345678901234567891",
            "-1.23456789012345678901234567891",
        ),
    ],
)
def test_sign_rule(rule: str, value: str, expected: str) -> None:
    result = apply_sign(Decimal(value), rule)  # type: ignore[arg-type]

    assert isinstance(result, Decimal)
    # As text, so that -0 and 0, or 12.5 and 12.50, are told apart
    assert str(result) == expected


def test_no_result_is_a_float() -> None:
    values = [
        parse_number("-12.345,67", ",", "."),
        parse_number("1,234.56", ".", ","),
        apply_sign(Decimal("1.1"), "negate"),
    ]

    assert all(type(value) is Decimal for value in values)
