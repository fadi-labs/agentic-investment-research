"""The pure rules of filings and fundamentals (spec 024, data-model.md). Test-first."""

import ast
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentic_investment_research.domain.evidence.filings import (
    Concept,
    FilingsReason,
    Fundamental,
    PeriodType,
    Unavailable,
    change,
    clock_anomaly,
    cut_text,
    fundamental_value,
    fundamentals_as_of,
    in_period,
    ratio,
)

NEW_YORK = timezone(timedelta(hours=-5))
T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def fundamental(
    value: str,
    published: datetime | None,
    *,
    item: str = "0000000001-26-000001",
    retrieved: datetime = T0,
    concept: Concept = Concept.REVENUE,
    end: date = date(2025, 12, 31),
) -> Fundamental:
    return Fundamental(
        instrument_id=1,
        source="sec_edgar",
        concept=concept,
        value=Decimal(value),
        unit="USD",
        source_tag="Revenues",
        period_start=date(2025, 1, 1),
        period_end=end,
        period_type=PeriodType.ANNUAL,
        fiscal_year=2025,
        fiscal_period="FY",
        provider_item_id=item,
        published_at=published,
        published_reason=None if published else FilingsReason.NO_ACCEPTANCE_TIME,
        retrieved_at=retrieved,
    )


# cut_text (US3-AS1, US3-AS2, SC-004)


@given(st.text(max_size=300), st.integers(min_value=1, max_value=400))
def test_cut_text_never_exceeds_the_limit_and_flags_truncation(
    text: str, limit: int
) -> None:
    kept, truncated, original = cut_text(text, limit)

    assert len(kept) <= limit
    assert original == len(text)
    assert truncated == (original > limit)
    assert text.startswith(kept)
    assert kept == text[:limit]


@given(st.text(alphabet="a\u00e9\u20ac\U0001f600", max_size=50), st.integers(1, 60))
def test_cut_text_never_splits_a_character(text: str, limit: int) -> None:
    kept, _, _ = cut_text(text, limit)

    # Still valid text that encodes without a lone half of a pair
    assert kept.encode("utf-8").decode("utf-8") == kept


def test_cut_text_keeps_a_short_text_whole() -> None:
    assert cut_text("short", 10) == ("short", False, 5)


def test_cut_text_at_exactly_the_limit_is_not_truncated() -> None:
    assert cut_text("abcde", 5) == ("abcde", False, 5)


def test_cut_text_cuts_a_long_text_and_keeps_the_original_size() -> None:
    assert cut_text("abcdefgh", 3) == ("abc", True, 8)


@pytest.mark.parametrize("limit", [0, -1])
def test_cut_text_refuses_a_limit_below_one(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        cut_text("abc", limit)


# in_period (US2-AS5)


@pytest.mark.parametrize(
    ("published", "inside"),
    [
        (
            datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
            True,
        ),  # first day, both ends inclusive
        (datetime(2026, 1, 31, 23, 59, 59, tzinfo=UTC), True),  # last day
        (datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC), False),
        (datetime(2026, 2, 1, 0, 0, tzinfo=UTC), False),
    ],
)
def test_in_period_has_both_ends_inclusive(published: datetime, inside: bool) -> None:
    assert in_period(published, date(2026, 1, 1), date(2026, 1, 31)) is inside


def test_a_late_evening_new_york_acceptance_falls_on_the_next_utc_day() -> None:
    accepted = datetime(2026, 1, 31, 23, 30, tzinfo=NEW_YORK)  # 04:30 UTC on 1 Feb

    assert not in_period(accepted, date(2026, 1, 1), date(2026, 1, 31))
    assert in_period(accepted, date(2026, 2, 1), date(2026, 2, 1))


def test_in_period_refuses_a_time_without_a_zone() -> None:
    with pytest.raises(ValueError, match="timezone"):
        in_period(datetime(2026, 1, 1, 12, 0), date(2026, 1, 1), date(2026, 1, 2))  # noqa: DTZ001


# Fundamental (REQ-012)


def test_a_fundamental_without_a_time_needs_its_reason() -> None:
    with pytest.raises(ValueError, match="published_at"):
        Fundamental(
            **{
                **fundamental("1", T0).__dict__,
                "published_at": None,
                "published_reason": None,
            }
        )


def test_a_fundamental_with_a_time_has_no_reason() -> None:
    with pytest.raises(ValueError, match="published_reason"):
        Fundamental(
            **{
                **fundamental("1", T0).__dict__,
                "published_reason": FilingsReason.NO_ACCEPTANCE_TIME,
            }
        )


def test_a_fundamental_value_is_a_decimal_never_a_float() -> None:
    with pytest.raises(ValueError, match="Decimal"):
        Fundamental(**{**fundamental("1", T0).__dict__, "value": 1.5})


def test_the_domain_module_has_no_float() -> None:
    source = Path(
        "src/agentic_investment_research/domain/evidence/filings.py"
    ).read_text(encoding="utf-8")
    names = {n.id for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Name)}
    assert "float" not in names


# fundamentals_as_of (US4-AS3, REQ-013)

RESTATED_AT = datetime(2026, 5, 1, 21, 0, tzinfo=UTC)
FIRST_AT = datetime(2026, 2, 1, 21, 0, tzinfo=UTC)


def restated_rows() -> list[Fundamental]:
    return [
        fundamental("100", FIRST_AT, item="0000000001-26-000010"),
        fundamental("90", RESTATED_AT, item="0000000001-26-000020"),
    ]


def key(row: Fundamental) -> tuple[Concept, PeriodType, date]:
    return (row.concept, row.period_type, row.period_end)


def test_as_of_before_a_restatement_returns_the_earlier_value() -> None:
    rows = restated_rows()

    found = fundamentals_as_of(rows, RESTATED_AT - timedelta(seconds=1))

    assert found == {key(rows[0]): rows[0]}


def test_as_of_at_or_after_a_restatement_returns_the_later_value() -> None:
    rows = restated_rows()

    assert fundamentals_as_of(rows, RESTATED_AT) == {key(rows[1]): rows[1]}
    assert fundamentals_as_of(rows[::-1], RESTATED_AT + timedelta(days=9)) == {
        key(rows[1]): rows[1]
    }


def test_as_of_before_any_publication_returns_nothing() -> None:
    assert fundamentals_as_of(restated_rows(), FIRST_AT - timedelta(days=1)) == {}


def test_a_row_with_no_publication_time_never_counts() -> None:
    unknown = fundamental("55", None, item="0000000001-26-000030")

    assert fundamentals_as_of([unknown], T0 + timedelta(days=900)) == {}


def test_a_tie_on_published_at_goes_to_the_later_retrieval() -> None:
    early = fundamental("1", FIRST_AT, item="a", retrieved=T0)
    late = fundamental("2", FIRST_AT, item="b", retrieved=T0 + timedelta(hours=1))

    assert fundamentals_as_of([late, early], FIRST_AT) == {key(late): late}
    assert fundamentals_as_of([early, late], FIRST_AT) == {key(late): late}


def test_each_concept_and_period_is_read_on_its_own() -> None:
    revenue = fundamental("1", FIRST_AT)
    income = fundamental("2", FIRST_AT, concept=Concept.NET_INCOME)
    other_year = fundamental("3", FIRST_AT, end=date(2024, 12, 31))

    found = fundamentals_as_of([revenue, income, other_year], FIRST_AT)

    assert set(found.values()) == {revenue, income, other_year}


# fundamental_value: a figure, or why there is none (US4-AS2, US4-AS6, REQ-012)

ANNUAL = PeriodType.ANNUAL
YEAR_END = date(2025, 12, 31)


def read(
    rows: list[Fundamental],
    recorded: FilingsReason | None = None,
    *,
    as_of: datetime = RESTATED_AT + timedelta(days=1),
    concept: Concept = Concept.REVENUE,
    end: date = YEAR_END,
) -> Fundamental | Unavailable:
    return fundamental_value(rows, recorded, concept, ANNUAL, end, as_of)


def test_a_stored_figure_is_returned_as_the_row_of_the_as_of_read() -> None:
    rows = restated_rows()

    assert read(rows) == rows[1]
    assert read(rows, as_of=RESTATED_AT - timedelta(seconds=1)) == rows[0]


def test_a_figure_that_was_not_reported_reads_as_unavailable_with_the_recorded_reason() -> (
    None
):
    assert read([], FilingsReason.NOT_REPORTED) == Unavailable(
        FilingsReason.NOT_REPORTED
    )
    assert read([], FilingsReason.UNIT_MISMATCH) == Unavailable(
        FilingsReason.UNIT_MISMATCH
    )


def test_the_stored_figure_wins_over_a_reason_recorded_by_a_later_fetch() -> None:
    rows = restated_rows()

    assert read(rows, FilingsReason.NOT_REPORTED) == rows[1]


def test_a_figure_whose_filing_has_no_time_reads_as_no_acceptance_time() -> None:
    unknown = fundamental("55", None, item="0000000001-26-000030")

    assert read([unknown]) == Unavailable(FilingsReason.NO_ACCEPTANCE_TIME)
    assert read([unknown], FilingsReason.NOT_REPORTED) == Unavailable(
        FilingsReason.NO_ACCEPTANCE_TIME
    )


def test_a_period_with_no_figure_of_a_concept_that_has_others_is_not_reported() -> None:
    other_year = fundamental("3", FIRST_AT, end=date(2024, 12, 31))

    assert read([other_year]) == Unavailable(FilingsReason.NOT_REPORTED)


def test_a_figure_published_after_the_time_is_not_reported_as_of_it() -> None:
    assert read(restated_rows(), as_of=FIRST_AT - timedelta(days=1)) == Unavailable(
        FilingsReason.NOT_REPORTED
    )


def test_a_concept_never_fetched_is_unavailable_with_no_reason_and_never_zero() -> None:
    assert read([]) == Unavailable()


# change and ratio (US4-AS4, REQ-014)

NOT_REPORTED = Unavailable(FilingsReason.NOT_REPORTED)


def test_change_is_current_minus_earlier() -> None:
    assert change(Decimal("120.5"), Decimal("100")) == Decimal("20.5")


def test_ratio_is_numerator_over_denominator_exactly() -> None:
    assert ratio(Decimal("1"), Decimal("8")) == Decimal("0.125")


@pytest.mark.parametrize(
    "inputs",
    [
        (NOT_REPORTED, Decimal("1")),
        (Decimal("1"), NOT_REPORTED),
        (NOT_REPORTED, NOT_REPORTED),
    ],
)
def test_change_and_ratio_are_unavailable_when_an_input_is(
    inputs: tuple[Decimal | Unavailable, Decimal | Unavailable],
) -> None:
    assert isinstance(change(*inputs), Unavailable)
    assert isinstance(ratio(*inputs), Unavailable)


def test_an_unavailable_input_gives_its_own_reason() -> None:
    unit = Unavailable(FilingsReason.UNIT_MISMATCH)

    assert change(Decimal("1"), unit) == unit
    assert ratio(unit, Decimal("1")) == unit


def test_a_zero_denominator_gives_unavailable_never_infinity_or_zero() -> None:
    assert isinstance(ratio(Decimal("5"), Decimal("0")), Unavailable)
    assert isinstance(ratio(Decimal("5"), Decimal("-0")), Unavailable)


def test_a_zero_numerator_is_a_zero_ratio() -> None:
    assert ratio(Decimal("0"), Decimal("4")) == Decimal("0")


# clock_anomaly


def test_a_retrieval_before_publication_is_an_anomaly() -> None:
    assert clock_anomaly(T0, T0 - timedelta(seconds=1))
    assert not clock_anomaly(T0, T0)
    assert not clock_anomaly(T0, T0 + timedelta(days=1))


def test_no_publication_time_is_no_anomaly() -> None:
    assert not clock_anomaly(None, T0)
