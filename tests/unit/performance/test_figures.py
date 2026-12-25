"""The matching rule for written figures (spec 027, T002, REQ-007 to REQ-009, R6).

Table-driven. The expected values come from the rule in the spec, not from the code.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
    DateFigure,
    Figure,
    matches,
    parse_dates,
    parse_figures,
    parse_instant,
    parse_period_years,
    price_unit,
)

DKK = price_unit("DKK")


def only(text: str) -> Figure:
    (figure,) = parse_figures(text)
    return figure


# -- reading a figure ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value", "decimals", "unit"),
    [
        ("12.3%", "12.3", 1, PERCENT),
        ("12,3%", "12.3", 1, PERCENT),
        ("12.3 %", "12.3", 1, PERCENT),
        ("-4.2%", "-4.2", 1, PERCENT),
        ("1,234", "1234", 0, PLAIN),
        ("1,234.56 DKK", "1234.56", 2, DKK),
        ("DKK 1,234", "1234", 0, DKK),
        ("1.234,5", "1234.5", 1, PLAIN),
        ("1.234.567", "1234567", 0, PLAIN),
        ("3,5", "3.5", 1, PLAIN),
        ("3,14159", "3.14159", 5, PLAIN),
        ("$5.00", "5.00", 2, price_unit("USD")),
        ("\u20ac3", "3", 0, price_unit("EUR")),
        ("12 kr", "12", 0, price_unit("KR")),
        ("100.50 USD", "100.50", 2, price_unit("USD")),
        ("42", "42", 0, PLAIN),
        ("500M", "500", 0, PLAIN),  # a suffix is never skipped: it cannot pass unseen
    ],
)
def test_a_figure_is_read_with_its_value_decimals_and_unit(
    text: str, value: str, decimals: int, unit: str
) -> None:
    figure = only(text)

    assert figure.value == Decimal(value)
    assert figure.decimals == decimals
    assert figure.unit == unit
    assert figure.valid


@pytest.mark.parametrize(
    "text",
    [
        "Q3",
        "Q3 results",
        "FY2025",
        "H1 2026 was weak"[:2],
        "the 10-K",
        "a Form 8-K filing",
        "DK0000000019",
        "price:twelvedata:DK0000000019",
        # The named exemptions of research R6: a period label, an ISIN, a version, an
        # identifier with letters on both sides
        "H2",
        "FY25",
        "v1.2.3",
        "A1B",
        "ABC123X",
        "Q3-2025",
        "FY2025-26",
        "COVID-19",
    ],
)
def test_labels_and_identifiers_are_not_figures(text: str) -> None:
    assert parse_figures(text) == ()


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("Revenue:999 USD", "999", price_unit("USD")),
        ("Revenue:999", "999", PLAIN),
        ("Revenue was USD999", "999", price_unit("USD")),
        ("Revenue was DKK93.9", "93.9", DKK),
        ("Revenue999", "999", PLAIN),
        ("evidence:42", "42", PLAIN),  # a returned reference is blanked by the check
        ("Revenue/999", "999", PLAIN),
        ("rank #5", "5", PLAIN),
        ("Revenue@999", "999", PLAIN),
        ("Revenue-999", "999", PLAIN),
        ("mid-2026", "2026", PLAIN),
        (
            "ABC999",
            "999",
            PLAIN,
        ),  # fail closed: a name with digits that is not a known id
        ("999-USD", "999", PLAIN),
        # A hyphen before a currency word of R6 never hides a figure, in any case
        ("Close 777-kr.", "777", PLAIN),
        ("777-KR", "777", PLAIN),
        ("777-Kr", "777", PLAIN),
        ("777-usd", "777", PLAIN),
        ("777-dkk", "777", PLAIN),
        ("777-Sek", "777", PLAIN),
        ("KR-777", "777", PLAIN),
    ],
)
def test_a_number_next_to_a_separator_or_letters_is_still_a_figure(
    text: str, value: str, unit: str
) -> None:
    figure = only(text)

    assert figure.value == Decimal(value)
    assert figure.unit == unit


@pytest.mark.parametrize(
    "text",
    [
        # Durations: a number, a hyphen and a time word, singular and plural
        "a 5-year plan",
        "a 3-month view",
        "a 12-week range",
        "a 4-quarter average",
        "the 5-years",
        "a 1-Month change",
        # SEC form names
        "the 10-K",
        "the 10-Q",
        "an 8-K",
        "a 20-F",
        "COVID-19",
        # Period labels with a real year
        "Q3-2025",
        "FY2025-26",
        "FY25-26",
        "H1-2026",
        "FY2025-2026",
        # An ISIN, a version and an all-caps token with digits inside
        "DK0000000019",
        "v1.2.3",
        "A1B",
    ],
)
def test_only_the_closed_list_of_hyphen_forms_is_exempt(text: str) -> None:
    assert parse_figures(text) == ()


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("a 37-percent drop", "37"),
        ("rose 12.5-pct", "12.5"),
        ("a 900-million USD deal", "900"),
        ("a 200-DKKm target", "200"),
        ("EPS-1.23 USD", "1.23"),
        ("ROE-15%", "15"),
        ("EBIT-500 DKK", "500"),
        ("Q3-99 DKK", "99"),
        ("Q3-1000", "1000"),
        ("FY2025-27", "27"),
        ("A-999", "999"),
        ("TP-200 DKK", "200"),
        ("Windows-11", "11"),
        ("B-52", "52"),
        ("covid-19", "19"),
        ("a 5-fold rise", "5"),
        ("a 3-bn deal", "3"),
        ("a 4-m gain", "4"),
        ("10-KB", "10"),
        ("O2", "2"),
        ("ABC999", "999"),
        ("abc1d", "1"),
        ("X10-K", "10"),
        ("FY2025-2027", "2027"),
        ("FY2025-2126", "2126"),
        ("Q3\u20132025", "2025"),
        ("a 5\u2013year plan", "5"),
    ],
)
def test_a_hyphen_form_off_the_closed_list_is_a_figure(text: str, value: str) -> None:
    assert Decimal(value) in {each.value for each in parse_figures(text)}


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("Analysts set PT200DKK.", "200", DKK),
        ("TP200DKK", "200", DKK),
        ("The target is Q3-2050 DKK.", "2050", DKK),
        ("Fair value H2-2075 DKK.", "2075", DKK),
        ("Price v120.5 DKK.", "120.5", DKK),
        ("A target of FY2099 DKK.", "2099", DKK),
        ("a 777-year move", "777", PLAIN),
        ("DKK 120-day", "120", DKK),
        ("a 1.5-year view", "1.5", PLAIN),
        ("a 1,000-year view", "1,000".replace(",", ""), PLAIN),
        ("kr 5", "5", price_unit("KR")),
        ("PT200KR", "200", price_unit("KR")),
        ("TP200EURO", "200", price_unit("EUR")),
        ("PT200SEKX", "200", price_unit("SEK")),
        ("PT200X DKK", "200", PLAIN),
        ("PT200", "200", PLAIN),
        ("TP200X", "200", PLAIN),
        ("the 10-K USD 5", "5", price_unit("USD")),
    ],
)
def test_a_currency_touching_an_exempt_form_makes_it_a_figure(
    text: str, value: str, unit: str
) -> None:
    assert (Decimal(value), unit) in {
        (each.value, each.unit) for each in parse_figures(text)
    }


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("kr 12", "12", price_unit("KR")),
        ("Kr 12", "12", price_unit("KR")),
        ("kr93.9", "93.9", price_unit("KR")),
        ("kr. 93,90", "93.90", price_unit("KR")),
        ("$ 12", "12", price_unit("USD")),
        ("\u20ac 12", "12", price_unit("EUR")),
        ("\u00a3 12", "12", price_unit("GBP")),
        ("$ 50-day", "50", price_unit("USD")),
        ("\u20ac 5-year", "5", price_unit("EUR")),
        ("kr. 50-day", "50", price_unit("KR")),
        ("12 KR", "12", price_unit("KR")),
        ("5 dollars", "5", price_unit("USD")),
        ("5 kroner", "5", price_unit("KR")),
    ],
)
def test_a_currency_before_or_after_a_number_sets_its_unit(
    text: str, value: str, unit: str
) -> None:
    figure = only(text)

    assert (figure.value, figure.unit) == (Decimal(value), unit)


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("Fell \u22124.5%", "-4.5", PERCENT),
        ("Fell \u20134.5%", "-4.5", PERCENT),
        ("Fell \u20124.5%", "-4.5", PERCENT),
        ("Fell \uff0d4.5%", "-4.5", PERCENT),
        ("Change of \u221293.9 DKK", "-93.9", DKK),
        ("Fell -4.5%", "-4.5", PERCENT),
    ],
)
def test_a_minus_sign_of_any_kind_is_part_of_the_value(
    text: str, value: str, unit: str
) -> None:
    figure = only(text)

    assert (figure.value, figure.unit) == (Decimal(value), unit)


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("Fell -$5", "-5", price_unit("USD")),
        ("Fell \u2212\u20ac5", "-5", price_unit("EUR")),
        ("Fell (-\u00a35)", "-5", price_unit("GBP")),
        ("Fell -USD 5", "-5", price_unit("USD")),
        ("Fell -kr 5", "-5", price_unit("KR")),
        ("Fell -DKK5", "-5", DKK),
        ("Net income was -DKK 1,234", "-1234", DKK),
        ("Fell \u20114.5%", "-4.5", PERCENT),
        ("Fell \u20104.5%", "-4.5", PERCENT),
        ("Fell \ufe634.5%", "-4.5", PERCENT),
        ("Fell $\u22125", "-5", price_unit("USD")),
        ("Fell DKK \u22125", "-5", DKK),
        ("EPS\u22121.23 USD", "1.23", price_unit("USD")),
        ("Margin\u22124.5%", "4.5", PERCENT),
        ("DKK\u22125", "5", PLAIN),
        ("1\u200b5.5%", "15.5", PERCENT),
        ("1\u00ad5.5%", "15.5", PERCENT),
    ],
)
def test_a_minus_before_a_currency_or_a_hyphen_variant_is_a_sign(
    text: str, value: str, unit: str
) -> None:
    figure = only(text)

    assert (figure.value, figure.unit) == (Decimal(value), unit)


USD = price_unit("USD")


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("Fell \u2796$5", "-5", USD),
        ("Fell \u02d7$5", "-5", USD),
        ("Fell \u207b$5", "-5", USD),
        ("Fell \u208b$5", "-5", USD),
        ("Fell \u2014$5", "-5", USD),
        ("Fell \u27965%", "-5", PERCENT),
        ("Fell \u02d75%", "-5", PERCENT),
        ("Fell \u207b5%", "-5", PERCENT),
        ("Fell \u208b5%", "-5", PERCENT),
        ("Fell \u20145%", "-5", PERCENT),
        ("Fell \u2014USD 5", "-5", USD),
        ("Fell -\u2066$5", "-5", USD),
        ("Fell $\u202e5", "5", USD),
        ("Fell 1\u202e5.5%", "15.5", PERCENT),
        ("Fell \u202a\u202b\u202c\u202d\u2066\u2067\u2068\u20695%", "5", PERCENT),
        ("Fell 1\u20615\u20625\u20635\u20645%", "15555", PERCENT),
    ],
)
def test_more_minus_characters_and_bidirectional_controls_are_read(
    text: str, value: str, unit: str
) -> None:
    figure = only(text)

    assert (figure.value, figure.unit) == (Decimal(value), unit)


@pytest.mark.parametrize("dash", ["\u2014", "\u2796", "\u02d7", "\u207b", "\u208b"])
def test_a_dash_after_a_digit_or_letter_is_never_a_sign(dash: str) -> None:
    first, second = parse_figures(f"90{dash}95")
    assert (first.value, second.value) == (Decimal(90), Decimal(95))
    assert only(f"EPS{dash}1.23 USD").value == Decimal("1.23")
    assert only(f"ABC{dash}$5").value == Decimal(5)


@pytest.mark.parametrize(
    ("text", "low", "high", "unit"),
    [
        ("Support zone $90 -$95.", "90", "95", USD),
        ("Support zone $90 \u2212$95.", "90", "95", USD),
        ("Support zone DKK 90 -DKK 95.", "90", "95", DKK),
        ("Support zone 90 -USD 95.", "90", "95", USD),
        ("Support zone 90 DKK -DKK 95.", "90", "95", DKK),
        ("Support zone 90 -\u20ac 95.", "90", "95", price_unit("EUR")),
        ("Support zone 1,090 -$1,095.", "1090", "1095", USD),
    ],
)
def test_a_minus_before_the_second_bounds_currency_after_a_number_is_a_range(
    text: str, low: str, high: str, unit: str
) -> None:
    first, second = parse_figures(text)

    assert (first.value, second.value) == (Decimal(low), Decimal(high))
    assert second.unit == unit


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Fell 90 DKK -USD 5", "-5"),  # another currency on the left: not a range
        ("Rose 5. Fell -$5", "-5"),
        ("Fell, -$5", "-5"),
    ],
)
def test_a_minus_before_a_currency_stays_a_sign_when_the_left_is_not_a_bound(
    text: str, value: str
) -> None:
    assert parse_figures(text)[-1].value == Decimal(value)


@pytest.mark.parametrize("text", ["$90-$95", "DKK 90-DKK 95", "ABC-$5", "ABC-USD 5"])
def test_a_minus_right_after_a_letter_or_digit_carries_no_sign(text: str) -> None:
    assert all(each.value > 0 for each in parse_figures(text))


def test_a_minus_after_a_digit_is_a_range_and_the_non_breaking_hyphen_joins_no_label() -> (
    None
):
    first, second = parse_figures("10\u22125")
    assert (first.value, second.value) == (Decimal(10), Decimal(5))
    assert [each.value for each in parse_figures("5\u2011year")] == [Decimal(5)]
    assert parse_figures("5-year") == ()


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("90 \u2013 95 DKK", "90", "95"),
        ("90\u201395", "90", "95"),
        ("90\u221295", "90", "95"),
        ("90 - 95 DKK", "90", "95"),
        ("95.50-100.00 DKK", "95.50", "100.00"),
        ("90 to 95 DKK", "90", "95"),
    ],
)
def test_a_dash_between_two_numbers_is_not_a_minus(
    text: str, low: str, high: str
) -> None:
    first, second = parse_figures(text)

    assert (first.value, second.value) == (Decimal(low), Decimal(high))


def test_a_whole_isin_with_no_currency_touching_is_not_a_figure() -> None:
    assert parse_figures("DK0000000019, then") == ()
    assert parse_figures("DK0000000019 DKK") != ()


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("Q3-2025", [2025]),
        ("H1-2026", [2026]),
        ("FY2025", [2025]),
        ("FY25", [2025]),
        ("FY2025-26", [2025]),
        ("FY25-26", [2025]),
        ("Q3", []),
        ("COVID-19", []),
        ("Q3-2050 DKK", []),
    ],
)
def test_the_year_of_a_period_label_is_read_for_the_check(
    text: str, years: list[int]
) -> None:
    assert [each.year for each in parse_period_years(text)] == years


def test_a_label_next_to_a_figure_leaves_the_figure() -> None:
    (figure,) = parse_figures("In Q3 FY2025 the margin was 12.5%")

    assert figure.value == Decimal("12.5")
    assert figure.unit == PERCENT


def test_an_iso_date_is_a_date_and_not_figures() -> None:
    text = "On 2026-12-17 the close was 100.5 DKK"

    (figure,) = parse_figures(text)
    (found,) = parse_dates(text)

    assert figure.value == Decimal("100.5")
    assert found == DateFigure(date(2026, 12, 17), "date", found.position)


def test_a_datetime_keeps_its_precision() -> None:
    (found,) = parse_dates("published 2026-12-17T09:30:00Z")

    assert found.precision == "datetime"
    assert found.value == datetime(2026, 12, 17, 9, 30, tzinfo=UTC)


def test_a_range_gives_two_figures_and_the_unit_of_the_end_stays_with_it() -> None:
    low, high = parse_figures("95.50-100.00 DKK")

    assert (low.value, high.value) == (Decimal("95.50"), Decimal("100.00"))
    assert high.unit == DKK
    assert low.end <= high.position


def test_a_badly_grouped_number_is_a_figure_that_never_matches() -> None:
    figure = only("1,23,456")

    assert not figure.valid
    assert not matches(figure, Decimal("123456"), PLAIN)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-17", date(2026, 12, 17)),
        ("2026-12-17T09:30:00+00:00", datetime(2026, 12, 17, 9, 30, tzinfo=UTC)),
        ("2026-12-17T09:30:00Z", datetime(2026, 12, 17, 9, 30, tzinfo=UTC)),
        ("17 December", None),
        ("2026-13-45", None),
        ("2026-12-17 and more", None),
    ],
)
def test_an_instant_is_read_only_when_the_whole_text_is_iso(
    text: str, expected: date | datetime | None
) -> None:
    assert parse_instant(text) == expected


# -- the matching rule ---------------------------------------------------------------


def figure(text: str) -> Figure:
    return only(text)


@pytest.mark.parametrize(
    ("written", "evidence", "unit_written", "unit_evidence", "expected"),
    [
        # Rounded half away from zero to the written decimals
        ("12.35", "12.345", PLAIN, PLAIN, True),
        ("12.3", "12.345", PLAIN, PLAIN, True),
        ("12", "12.345", PLAIN, PLAIN, True),
        ("13", "12.5", PLAIN, PLAIN, True),
        ("-13", "-12.5", PLAIN, PLAIN, True),
        ("-12", "-12.5", PLAIN, PLAIN, False),
        ("2.5", "2.5", PLAIN, PLAIN, True),
        # A changed last digit fails
        ("12.34", "12.345", PLAIN, PLAIN, False),
        ("12.36", "12.345", PLAIN, PLAIN, False),
        ("12.4", "12.345", PLAIN, PLAIN, False),
        # More decimals than the evidence has: sharpened, also padded with zeros
        ("12.346", "12.345", PLAIN, PLAIN, False),
        ("12.3450", "12.345", PLAIN, PLAIN, False),
        ("12.30", "12.3", PLAIN, PLAIN, False),
        # Units
        ("12.3%", "12.3", PERCENT, PERCENT, True),
        ("12.3", "12.3", PLAIN, PERCENT, False),
        ("12.3%", "12.3", PERCENT, PLAIN, False),
        ("12.3 DKK", "12.3", DKK, DKK, True),
        ("12.3 USD", "12.3", price_unit("USD"), DKK, False),
        ("12.3", "12.3", PLAIN, DKK, False),
        ("12 kr", "12", price_unit("KR"), DKK, True),
        ("12 kr", "12", price_unit("KR"), price_unit("USD"), False),
        ("12345", "12345", PLAIN, COUNT, True),
        ("12345", "12345", PLAIN, PLAIN, True),
        ("12,3%", "12.3", PERCENT, PERCENT, True),
    ],
)
def test_the_matching_rule(
    written: str,
    evidence: str,
    unit_written: str,
    unit_evidence: str,
    expected: bool,
) -> None:
    parsed = figure(written)
    assert parsed.unit == unit_written  # the table states what was read

    assert matches(parsed, Decimal(evidence), unit_evidence) is expected


def test_a_value_that_rounds_to_zero_matches_zero() -> None:
    assert matches(figure("0"), Decimal("0.4"), PLAIN)
