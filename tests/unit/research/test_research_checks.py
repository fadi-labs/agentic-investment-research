"""The claim, figure, technical-only, forward-looking and stale checks (spec 027, T013 to
T015). Pure functions on values; every expected finding comes from the spec scenarios
(US2, US3) and the contract of the checks, not from what the code returns."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.domain.research.research import Finding, Reason
from agentic_investment_research.domain.research.research_checks import (
    CHECKS,
    ClaimShape,
    Evidenced,
    MetricShape,
    PointShape,
    ReferenceInfo,
    ResultShape,
    ToolEvidence,
    ZoneEvidence,
    check_claims,
    check_figures,
    check_forward_looking,
    check_predictions,
    check_stale_missing,
    check_technical_only,
    check_texts,
    run_checks,
)
from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
    price_unit,
)

DKK = price_unit("DKK")
NEWS = "evidence:1"
NEWS_AT = "2026-12-10T12:00:00+00:00"
BAR = "price:eodhd:DK0000000019:2026-12-10"
RSI = "indicator:rsi::eodhd:DK0000000019:2026-12-10"
FILING = "filing:sec_edgar:0000000001-26-000001"
FILING_AT = "2026-10-12T12:00:00+00:00"
TRIGGER = "trigger:t-1"
TRIGGER_AT = "2026-12-11T09:00:00+00:00"


def evidence(**changes: object) -> ToolEvidence:
    base = ToolEvidence(
        references={
            NEWS: ReferenceInfo("get_news", NEWS_AT),
            BAR: ReferenceInfo("get_price_history", "2026-12-10"),
            RSI: ReferenceInfo("get_technicals", "2026-12-10"),
            FILING: ReferenceInfo("get_fundamentals_summary", FILING_AT),
            TRIGGER: ReferenceInfo("trigger", TRIGGER_AT),
        },
        numbers=(
            Evidenced(Decimal("93.9"), DKK, "get_price_history", BAR, "2026-12-10"),
            Evidenced(Decimal("57.123"), PLAIN, "get_technicals", RSI, "2026-12-10"),
            Evidenced(Decimal("-12.5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),
            Evidenced(Decimal("2"), COUNT, "get_news", "tool:get_news", ""),
        ),
        labels={"2026-12-10": frozenset({"uptrend", "higher_high"})},
        zones=(
            ZoneEvidence(
                Decimal("98.75"), Decimal("99.98"), DKK, "2026-12-10", "zones:x"
            ),
        ),
        dates=frozenset({date(2026, 12, 10), date(2026, 12, 11)}),
        moments=frozenset({datetime(2026, 12, 10, 12, 0, tzinfo=UTC)}),
    )
    return ToolEvidence(
        **{**{name: getattr(base, name) for name in vars(base)}, **changes}
    )


def claim(
    text: str = "A made-up statement.",
    ref: str | None = NEWS,
    as_of: str | None = NEWS_AT,
    basis: str | None = None,
) -> ClaimShape:
    return ClaimShape(text, ref, as_of, basis)


def point(text: str = "A made-up point.", *indexes: int) -> PointShape:
    return PointShape(text, indexes)


def shape(
    claims: tuple[ClaimShape, ...] = (),
    *,
    summary: str = "A made-up summary.",
    what: PointShape | None = None,
    why: PointShape | None = None,
    bull: tuple[PointShape, ...] = (),
    bear: tuple[PointShape, ...] = (),
    metrics: tuple[MetricShape, ...] = (),
    unknowns: tuple[str, ...] = (),
) -> ResultShape:
    covered = point("What.", 0) if claims else point("What.")
    return ResultShape(
        summary,
        what or covered,
        why or covered,
        bull,
        bear,
        metrics,
        unknowns,
        claims,
    )


def reasons(found: tuple[Finding, ...]) -> list[tuple[Reason, str]]:
    return [(each.reason, each.path) for each in found]


# -- Claims (US2) ----------------------------------------------------------------------


def test_a_claim_with_a_returned_source_and_its_as_of_passes() -> None:
    assert check_claims(shape((claim(),)), evidence()) == ()


@pytest.mark.parametrize(
    ("ref", "as_of"),
    [
        (NEWS, NEWS_AT),
        (
            NEWS,
            "2026-12-10",
        ),  # a date for a timestamp: compared at the precision written
        (NEWS, "2026-12-10T12:00:00Z"),  # the same instant
        (BAR, "2026-12-10"),
        (FILING, FILING_AT),
        (TRIGGER, TRIGGER_AT),
    ],
)
def test_the_as_of_is_equal_at_the_precision_written(ref: str, as_of: str) -> None:
    assert check_claims(shape((claim(ref=ref, as_of=as_of),)), evidence()) == ()


@pytest.mark.parametrize(
    ("ref", "as_of"),
    [
        (NEWS, "2026-12-09"),
        (NEWS, "2026-12-10T13:00:00+00:00"),
        (BAR, "2026-12-09"),
        (BAR, "2026-12-10T00:00:00+00:00"),  # more precision than the date it holds
        (NEWS, "yesterday"),
        (NEWS, ""),
    ],
)
def test_a_wrong_as_of_is_an_as_of_mismatch(ref: str, as_of: str) -> None:
    found = check_claims(shape((claim(ref=ref, as_of=as_of),)), evidence())

    assert reasons(found) == [(Reason.AS_OF_MISMATCH, "claims[0].as_of")]


@pytest.mark.parametrize(
    "ref",
    [
        "https://example.test/invented",
        "evidence:999",  # a document id of another run
        "evidence:10",  # similar to a returned one, never matched by similarity
        "Evidence:1",
        "evidence:1 ",
        "price:eodhd:DK0000000019",
    ],
)
def test_a_source_no_tool_returned_is_unsourced(ref: str) -> None:
    found = check_claims(shape((claim(ref=ref),)), evidence())

    assert reasons(found) == [(Reason.UNSOURCED_CLAIM, "claims[0].source_ref")]


def test_a_source_a_tool_returned_only_inside_text_is_unsourced() -> None:
    # Evidence holds structured references only: the one seen inside a document is not in it
    found = check_claims(shape((claim(ref="evidence:998"),)), evidence())

    assert reasons(found) == [(Reason.UNSOURCED_CLAIM, "claims[0].source_ref")]


@pytest.mark.parametrize(
    "bad",
    [
        claim(ref=None, as_of=None, basis=None),  # neither
        claim(ref=NEWS, as_of=NEWS_AT, basis="inference"),  # both
        claim(ref=NEWS, as_of=None, basis=None),  # a source without its as-of
        claim(ref=None, as_of=NEWS_AT, basis=None),  # an as-of without its source
        claim(ref=None, as_of=None, basis="certain"),  # a basis that is not allowed
        claim(ref=None, as_of=NEWS_AT, basis="unknown"),  # a basis and an as-of
    ],
)
def test_a_claim_needs_exactly_one_of_a_source_or_a_basis(bad: ClaimShape) -> None:
    found = check_claims(shape((bad,)), evidence())

    assert reasons(found) == [(Reason.BAD_CLAIM_SHAPE, "claims[0]")]


@pytest.mark.parametrize("basis", ["inference", "unknown"])
def test_a_marked_claim_passes_without_a_source(basis: str) -> None:
    marked = claim(ref=None, as_of=None, basis=basis)

    assert check_claims(shape((marked,)), evidence()) == ()


def test_the_same_claim_twice_and_one_source_for_several_claims_are_allowed() -> None:
    claims = (claim(), claim(), claim("Another statement.", ref=NEWS, as_of=NEWS_AT))

    assert check_claims(shape(claims), evidence()) == ()


def test_two_sourced_values_that_conflict_are_each_checked_on_their_own() -> None:
    claims = (
        claim("The filing says one thing.", FILING, FILING_AT),
        claim("The news says another.", NEWS, NEWS_AT),
        claim("The sources conflict.", None, None, "unknown"),
    )

    assert check_claims(shape(claims), evidence()) == ()


def test_the_findings_name_the_position_of_each_claim() -> None:
    claims = (claim(), claim(ref="evidence:999"), claim(as_of="2026-01-01"))

    found = check_claims(shape(claims), evidence())

    assert reasons(found) == [
        (Reason.UNSOURCED_CLAIM, "claims[1].source_ref"),
        (Reason.AS_OF_MISMATCH, "claims[2].as_of"),
    ]


# -- Points (US2-AS6) ---------------------------------------------------------------------


@pytest.mark.parametrize("where", ["what_happened", "why_it_matters", "bull", "bear"])
def test_a_fact_point_that_names_no_claim_is_unsourced(where: str) -> None:
    bare = point("A fact with no claim.")
    parts = {
        "what_happened": {"what": bare},
        "why_it_matters": {"why": bare},
        "bull": {"bull": (bare,)},
        "bear": {"bear": (bare,)},
    }[where]

    found = check_claims(shape((claim(),), **parts), evidence())  # type: ignore[arg-type]

    expected = {
        "what_happened": "what_happened",
        "why_it_matters": "why_it_matters",
        "bull": "bull_points[0]",
        "bear": "bear_points[0]",
    }[where]
    assert reasons(found) == [(Reason.UNSOURCED_CLAIM, expected)]


@pytest.mark.parametrize("index", [-1, 1, 5])
def test_a_claim_index_out_of_range_is_a_bad_shape(index: int) -> None:
    found = check_claims(
        shape((claim(),), bull=(point("A point.", 0, index),)), evidence()
    )

    assert reasons(found) == [
        (Reason.BAD_CLAIM_SHAPE, "bull_points[0].claim_indexes[1]")
    ]


def test_a_point_that_rests_only_on_marked_claims_is_covered() -> None:
    guess = claim(ref=None, as_of=None, basis="inference")

    found = check_claims(shape((guess,), bear=(point("A guess.", 0),)), evidence())

    assert found == ()


# -- Key metrics --------------------------------------------------------------------------


def metric(ref: str = BAR, as_of: str = "2026-12-10") -> MetricShape:
    return MetricShape("Close", "93.9", "DKK", ref, as_of)


def test_a_key_metric_with_a_returned_source_passes() -> None:
    assert check_claims(shape((claim(),), metrics=(metric(),)), evidence()) == ()


@pytest.mark.parametrize(
    ("ref", "as_of", "expected"),
    [
        ("price:eodhd:DK0000000019:2020-01-01", "2026-12-10", Reason.UNSOURCED_CLAIM),
        (BAR, "2026-12-09", Reason.AS_OF_MISMATCH),
    ],
)
def test_a_key_metric_follows_the_source_and_as_of_rules(
    ref: str, as_of: str, expected: Reason
) -> None:
    found = check_claims(shape((claim(),), metrics=(metric(ref, as_of),)), evidence())

    path = (
        "key_metrics[0].source_ref"
        if expected is Reason.UNSOURCED_CLAIM
        else ("key_metrics[0].as_of")
    )
    assert reasons(found) == [(expected, path)]


def test_a_finding_holds_no_text_or_value() -> None:
    marker = "MADE-UP TEXT 77d1 evidence:777"
    found = check_claims(shape((claim(marker, ref=marker),)), evidence())

    assert marker not in repr(found)
    assert all(isinstance(each.path, str) and " " not in each.path for each in found)


def test_check_claims_is_registered_in_run_checks() -> None:
    assert "claims" in [name for name, _ in CHECKS]
    found = run_checks(shape((claim(ref="evidence:999"),)), evidence())

    assert (Reason.UNSOURCED_CLAIM, "claims[0].source_ref") in reasons(found)


# -- Figures (US3) ------------------------------------------------------------------------


def said(text: str, *, claims: tuple[ClaimShape, ...] = ()) -> ResultShape:
    """A result whose one claim says the text."""
    return shape((claim(text), *claims))


def figure_findings(
    text: str, ev: ToolEvidence | None = None, **kwargs: object
) -> list[tuple[Reason, str]]:
    return reasons(check_figures(said(text, **kwargs), ev or evidence()))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "text",
    [
        "The close was 93.9 DKK.",
        "The close was 94 DKK.",  # rounded half up to the decimals written
        "The close was DKK 93.9.",
        "The RSI was 57.123.",
        "The RSI was 57.12.",  # 57.123 rounded to two decimals
        "The RSI was 57.1.",
        "The RSI was 57.",
        "The trigger shows -12.5%.",
        "The trigger shows -12.5 %.",
        "The trigger shows -12,5%.",
        "The trigger shows -13%.",  # -12.5 rounded half away from zero
        "Two documents were found.",
        "There were 2 documents.",
        "On 2026-12-10 the close was 93.9 DKK.",
        "Detected on 2026-12-11.",
        "Published at 2026-12-10T12:00:00+00:00.",
        "Published at 2026-12-10T12:00:00Z.",
        "The close was DKK93.9.",  # a code before the number is its unit
        "A filing of Q3 FY2026, the 10-K, for DK0000000019.",
        "The version v1.2.3 and the code A1B and ABC123X.",  # named exemptions, R6
        "The item is evidence:1 and trigger:t-1.",
        # A year written as a date: in a clear date context (R6, narrowed rule)
        "In 2026 the stock fell.",
        "Since 2026 the stock fell.",
        "During 2026 it fell.",
        "In Q3 2026 it fell.",  # a period label then the year
        "H1 2026 was weak.",
        "FY2026 was weak.",  # a period label, exempt on its own
        "FY2026-27 was weak.",
        "No figure at all.",
    ],
)
def test_a_figure_that_matches_a_tool_value_passes(text: str) -> None:
    assert figure_findings(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # A currency touching a number makes it a figure whatever exemption would apply
        "Analysts set PT200DKK.",
        "TP200DKK",
        "The target is Q3-2050 DKK.",
        "Fair value H2-2075 DKK.",
        "Price v120.5 DKK.",
        "A target of FY2099 DKK.",
        "a 777-year move",
        "DKK 120-day",
        "A 120 DKK-day move.",
        "A move of 5.5-year DKK 12.",
        "Close USD 5-year.",
        "kr 5-year",
        "DK0000000019 DKK",
        # A price target written with PT or TP and a number
        "The PT 200 is set.",
        "The PT200 is set.",
        "TP-200 is set.",
        # The year of a period label must be a year of a returned date
        "In Q3-2050 it fell.",
        "H1-2075 was weak.",
        "FY2099 was weak.",
        "FY25-26 was weak.",
        "FY2025-26 was weak.",
        "Q3 2050 was weak.",
    ],
)
def test_an_exempt_form_cannot_carry_an_invented_value(text: str) -> None:
    assert figure_findings(text) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]


PLAIN_200 = Evidenced(Decimal("200"), PLAIN, "get_technicals", RSI, "2026-12-10")
PRICE_200 = Evidenced(Decimal("200"), DKK, "get_price_history", BAR, "2026-12-10")


@pytest.mark.parametrize(
    "text",
    [
        "Closed at kr 200",
        "Closed at kr200",
        "Closed at kr. 200",
        "Closed at Kr 200",
        "Closed at $ 200",
        "Closed at \u20ac 200",
        "Closed at \u00a3 200",
        "Closed at $ 200-day",
        "Closed at kr. 200-day",
        "Closed at 200 KR",
        "Analysts set PT200KR.",
        "Analysts set TP200EURO.",
        "Analysts set PT200SEKX.",
    ],
)
def test_a_currency_touching_a_number_is_not_matched_by_a_plain_value(
    text: str,
) -> None:
    only_plain = evidence(numbers=(PLAIN_200,))

    assert figure_findings(text, only_plain) == [
        (Reason.UNMATCHED_NUMBER, "claims[0].text")
    ]


@pytest.mark.parametrize(
    "text", ["Analysts set PT200X DKK.", "PT200KR", "TP200EURO", "PT200SEKX"]
)
def test_a_price_target_constant_is_a_figure_that_must_match(text: str) -> None:
    assert figure_findings(text) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]


def test_a_krona_price_matches_a_price_in_a_krone_currency_only() -> None:
    assert figure_findings("Closed at kr 200", evidence(numbers=(PRICE_200,))) == []
    in_usd = Evidenced(Decimal("200"), price_unit("USD"), "t", BAR, "2026-12-10")
    assert figure_findings("Closed at kr 200", evidence(numbers=(in_usd,))) != []


@pytest.mark.parametrize(
    "text",
    ["Fell \u22124.5%", "Fell \u20134.5%", "Fell \u20124.5%", "Fell \uff0d4.5%"],
)
def test_a_unicode_minus_keeps_the_sign_of_a_percentage(text: str) -> None:
    rise = evidence(
        numbers=(Evidenced(Decimal("4.5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )
    fall = evidence(
        numbers=(Evidenced(Decimal("-4.5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )

    assert figure_findings(text, rise) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert figure_findings(text, fall) == []


def test_a_unicode_minus_keeps_the_sign_of_a_price() -> None:
    assert figure_findings("Change of \u221293.9 DKK") != []
    fall = evidence(numbers=(Evidenced(Decimal("-93.9"), DKK, "t", BAR, "2026-12-10"),))
    assert figure_findings("Change of \u221293.9 DKK", fall) == []


MINUS_BEFORE_CURRENCY = [
    ("Fell -$5", "USD", "5"),
    ("Fell \u2212\u20ac5", "EUR", "5"),
    ("Fell (-\u00a35)", "GBP", "5"),
    ("Fell -USD 5", "USD", "5"),
    ("Fell -kr 5", "DKK", "5"),
    ("Fell -DKK5", "DKK", "5"),
    ("Fell \u2013$ 5", "USD", "5"),
    ("Fell \u2012$5", "USD", "5"),
    ("Fell \uff0d$5", "USD", "5"),
    ("Net income was -DKK 1,234", "DKK", "1234"),
]


@pytest.mark.parametrize(("text", "code", "amount"), MINUS_BEFORE_CURRENCY)
def test_a_minus_before_a_currency_belongs_to_the_number(
    text: str, code: str, amount: str
) -> None:
    unit = price_unit(code)
    rise = evidence(numbers=(Evidenced(Decimal(amount), unit, "t", BAR, "2026-12-10"),))
    fall = evidence(
        numbers=(Evidenced(Decimal(f"-{amount}"), unit, "t", BAR, "2026-12-10"),)
    )

    assert figure_findings(text, rise) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert figure_findings(text, fall) == []


@pytest.mark.parametrize("dash", ["\u2212", "\u2012", "\uff0d", "\u2013", "\u2011"])
def test_a_range_with_any_minus_character_joins_as_a_zone(dash: str) -> None:
    assert figure_findings(f"Support zone 90{dash}95 DKK.", two_zones()) == []
    assert figure_findings(f"Support zone 110 DKK {dash} 120 DKK.", two_zones()) == []
    mixed = figure_findings(f"Support zone 90{dash}120 DKK.", two_zones())

    assert (Reason.UNMATCHED_ZONE, "claims[0].text") in mixed


@pytest.mark.parametrize(
    "joiner",
    ["\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u200e", "\u200f", "\u00ad"],
)
def test_an_invisible_character_does_not_split_a_number(joiner: str) -> None:
    text = f"The move was 1{joiner}5.5%"
    small = evidence(
        numbers=(Evidenced(Decimal("5.5"), PERCENT, "t", TRIGGER, TRIGGER_AT),)
    )
    whole = evidence(
        numbers=(Evidenced(Decimal("15.5"), PERCENT, "t", TRIGGER, TRIGGER_AT),)
    )

    assert figure_findings(text, small) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert figure_findings(text, whole) == []


@pytest.mark.parametrize(
    "text",
    [
        "Support zone $90 -$95.",
        "Support zone 90 -USD 95.",
        "Support zone DKK 90 -DKK 95.",
        "Support zone 90 DKK -DKK 95.",
    ],
)
def test_a_range_with_a_minus_before_the_second_currency_joins_as_a_zone(
    text: str,
) -> None:
    usd = price_unit("USD")
    in_dkk = two_zones()
    in_usd = evidence(
        zones=(ZoneEvidence(Decimal("90"), Decimal("95"), usd, "2026-12-10", "z:x"),)
    )
    ev = in_usd if "$" in text or "USD" in text else in_dkk

    assert figure_findings(text, ev) == []
    assert figure_findings(text.replace("95", "96"), ev) != []


@pytest.mark.parametrize(
    "dash", ["\u2796", "\u02d7", "\u207b", "\u208b", "\u2014", "\u2066-"]
)
def test_more_minus_characters_keep_the_sign_of_a_figure(dash: str) -> None:
    rise = evidence(
        numbers=(Evidenced(Decimal("5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )
    fall = evidence(
        numbers=(Evidenced(Decimal("-5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )
    usd = price_unit("USD")
    cash_up = evidence(numbers=(Evidenced(Decimal("5"), usd, "t", BAR, "2026-12-10"),))
    cash_down = evidence(
        numbers=(Evidenced(Decimal("-5"), usd, "t", BAR, "2026-12-10"),)
    )

    assert figure_findings(f"Fell {dash}5%", rise) != []
    assert figure_findings(f"Fell {dash}5%", fall) == []
    assert figure_findings(f"Fell {dash}$5", cash_up) != []
    assert figure_findings(f"Fell {dash}$5", cash_down) == []


def test_a_bidirectional_control_does_not_reverse_or_split_a_number() -> None:
    text = "The move was 1\u202e5.5%"
    small = evidence(
        numbers=(Evidenced(Decimal("5.5"), PERCENT, "t", TRIGGER, TRIGGER_AT),)
    )
    whole = evidence(
        numbers=(Evidenced(Decimal("15.5"), PERCENT, "t", TRIGGER, TRIGGER_AT),)
    )

    assert figure_findings(text, small) != []
    assert figure_findings(text, whole) == []


@pytest.mark.parametrize("joiner", ["\u200b", "\u202e", "\u2066", "\u2061"])
def test_an_invisible_character_inside_a_zone_range_does_not_break_it(
    joiner: str,
) -> None:
    assert figure_findings(f"Support zone 9{joiner}0-95 DKK.", two_zones()) == []
    assert figure_findings(f"Support zone 9{joiner}0-96 DKK.", two_zones()) != []


@pytest.mark.parametrize("joiner", ["\u200b", "\u202e", "\u2066", "\u2061"])
def test_an_invisible_character_does_not_hide_a_stale_figure(joiner: str) -> None:
    text = f"The close was 9{joiner}3.9 DKK."

    found = check_stale_missing(stale_shape(text), marked("stale", BAR))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "summary")]


@pytest.mark.parametrize("joiner", ["", "\u200b", "\u202e", "\u2066"])
def test_a_returned_reference_with_an_invisible_character_is_still_blanked(
    joiner: str,
) -> None:
    old = "evidence:7"
    one = Evidenced(Decimal("1"), PLAIN, "get_news", old, NEWS_AT)
    ev = evidence(
        marks={old: "stale"},
        numbers=(one,),
        references={
            **evidence().references,
            old: ReferenceInfo("get_news", NEWS_AT),
        },
    )
    text = f"See evidence:{joiner}1."

    assert check_stale_missing(stale_shape(text), ev) == ()
    assert figure_findings(text, ev) == []


@pytest.mark.parametrize("dash", ["\u2011", "\u2010", "\ufe63"])
def test_a_hyphen_variant_directly_before_a_number_is_a_minus(dash: str) -> None:
    text = f"Fell {dash}4.5%"
    rise = evidence(
        numbers=(Evidenced(Decimal("4.5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )
    fall = evidence(
        numbers=(Evidenced(Decimal("-4.5"), PERCENT, "trigger", TRIGGER, TRIGGER_AT),)
    )

    assert figure_findings(text, rise) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert figure_findings(text, fall) == []


def test_a_non_breaking_hyphen_after_a_number_leaves_a_figure() -> None:
    assert figure_findings("A 5\u2011year plan.") != []


def test_a_range_with_a_unicode_dash_is_still_a_zone() -> None:
    assert figure_findings("On 2026-12-10 the zone was 98.75\u201399.98 DKK.") == []
    assert figure_findings("On 2026-12-10 the zone was 98.75 \u2013 99.98 DKK.") == []


def test_a_four_digit_fiscal_year_join_is_checked() -> None:
    only_2025 = evidence(dates=frozenset({date(2025, 6, 30)}))

    assert figure_findings("FY2025-2026 was weak.", only_2025) == []
    assert figure_findings("FY2025-2027 was weak.", only_2025) == [
        (Reason.UNMATCHED_NUMBER, "claims[0].text")
    ]


def test_an_sec_form_name_that_is_not_alone_is_a_figure() -> None:
    assert figure_findings("The X10-K was filed.") == [
        (Reason.UNMATCHED_NUMBER, "claims[0].text")
    ]
    assert figure_findings("The 10-K was filed.") == []


def test_a_list_number_prefix_fails_closed_unless_a_value_matches_it() -> None:
    text = "1. The close was 93.9 DKK."
    one = Evidenced(Decimal("1"), PLAIN, "get_technicals", RSI, "2026-12-10")

    assert figure_findings(text) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert figure_findings(text, evidence(numbers=(*evidence().numbers, one))) == []


def test_pt_and_tp_followed_by_a_number_fail_on_the_figures_alone() -> None:
    for text in ("PT 200", "PT200", "TP-200", "tp 200", "PT200DKK"):
        assert reasons(check_figures(said(text), evidence())) != []


@pytest.mark.parametrize(
    "text",
    [
        "In Q3-2026 it fell.",
        "H1-2026 was weak.",
        "FY2026 was weak.",
        "FY26-27 was weak.",
        "A 5-year plan and a 12-week range.",
        "The 10-K, 10-Q, 8-K and 20-F forms.",
        "COVID-19 changed it.",
    ],
)
def test_the_legitimate_exempt_forms_still_pass(text: str) -> None:
    assert figure_findings(text) == []


def test_a_period_year_of_a_returned_date_passes_and_the_rule_is_the_year_rule() -> (
    None
):
    only_2025 = evidence(dates=frozenset({date(2025, 6, 30)}))

    assert figure_findings("FY2025-26 and Q3-2025 and Q3 2025.", only_2025) == []
    assert figure_findings("FY25-26 was weak.", only_2025) == []
    assert figure_findings("Q3-2026 was weak.", only_2025) != []


@pytest.mark.parametrize(
    "text",
    [
        "The close was 93.90 DKK.",  # padded with a zero: sharper than the tool
        "The close was 93.91 DKK.",  # a changed last digit
        "The close was 93.8 DKK.",
        "The close was 95 DKK.",
        "Revenue:999 USD.",  # a number after a colon is checked (SC-004)
        "Revenue:999.",
        "Revenue was USD999.",  # a number after a currency code is checked
        "Revenue/999.",
        "Revenue #999.",
        "Revenue@999.",
        "Revenue-999.",
        "The close was EUR93.9.",  # the unit of the code differs
        "The close was 93.9.",  # a bare number against a price
        "The close was 93.9 USD.",  # another currency
        "The close was 93.9%.",  # a percentage against a price
        "The RSI was 57.124.",
        "The RSI was 57.13.",
        "The RSI was 58.",
        "The trigger shows 12.5%.",  # the sign is part of the value
        "The trigger shows -12.4%.",
        "The trigger shows -12.5 DKK.",
        "Revenue was 123.4 USD.",  # invented
        "Revenue was 500M.",  # a suffix is read as a bare number
        "On 2026-12-09 the close was 93.9 DKK.",
        "Published at 2026-12-10T13:00:00+00:00.",
        "In 2019 the stock fell.",
        # A bare year used as a count or an amount is a figure, whatever the evidence dates
        "The firm has 2026 stores.",
        "The firm has 2,026 staff.",
        "It was mid-2026.",
        "2026 stores were open.",
        "In 2,026 stores it fell.",  # grouped digits are not a year
        "The firm has 2026.5 staff.",
        "Revenue was 2026 USD.",
    ],
)
def test_a_figure_that_matches_no_tool_value_fails(text: str) -> None:
    found = figure_findings(text)

    assert found
    assert {reason for reason, _ in found} == {Reason.UNMATCHED_NUMBER}
    assert {path for _, path in found} == {"claims[0].text"}


@pytest.mark.parametrize(
    "text",
    [
        "The close of 93.9 DKK is 6.1 DKK above 87.8 DKK.",  # a difference
        "The close and the RSI sum to 151.0.",  # a sum
        "The close is 1.64 times the RSI.",  # a ratio
        "The drop of -12.5% means 11.7 DKK.",  # a derived amount
    ],
)
def test_a_derived_number_fails(text: str) -> None:
    found = figure_findings(text)

    assert (Reason.UNMATCHED_NUMBER, "claims[0].text") in found


def test_the_finding_names_the_field_and_never_the_number() -> None:
    found = check_figures(said("Revenue was 123.456 USD."), evidence())

    assert reasons(found) == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]
    assert "123" not in repr(found)


def test_several_unmatched_figures_in_one_field_are_one_finding_each_place() -> None:
    found = figure_findings("Revenue was 11 USD and 22 USD.")

    assert found == [(Reason.UNMATCHED_NUMBER, "claims[0].text")]


# No field is exempt (US3-AS5)

PLACES = {
    "summary": ("summary", {"summary": "Revenue was 123.4 USD."}),
    "what_happened": (
        "what_happened.text",
        {"what": point("Revenue was 123.4 USD.", 0)},
    ),
    "why_it_matters": (
        "why_it_matters.text",
        {"why": point("Revenue was 123.4 USD.", 0)},
    ),
    "bull": ("bull_points[0].text", {"bull": (point("Revenue was 123.4 USD.", 0),)}),
    "bear": ("bear_points[0].text", {"bear": (point("Revenue was 123.4 USD.", 0),)}),
    "unknowns": ("unknowns[0]", {"unknowns": ("Revenue was 123.4 USD.",)}),
    "metric_name": (
        "key_metrics[0].name",
        {"metrics": (MetricShape("Revenue 123.4", "93.9", "DKK", BAR, "2026-12-10"),)},
    ),
}


@pytest.mark.parametrize("place", sorted(PLACES))
def test_every_text_place_is_checked(place: str) -> None:
    path, parts = PLACES[place]

    found = reasons(check_figures(shape((claim("Plain."),), **parts), evidence()))  # type: ignore[arg-type]

    assert (Reason.UNMATCHED_NUMBER, path) in found


def test_the_claim_text_is_checked() -> None:
    assert figure_findings("Revenue was 123.4 USD.") == [
        (Reason.UNMATCHED_NUMBER, "claims[0].text")
    ]


def test_a_key_metric_value_must_be_the_value_of_its_own_source() -> None:
    def found(
        value: str, unit: str = "DKK", ref: str = BAR
    ) -> list[tuple[Reason, str]]:
        metrics = (MetricShape("Close", value, unit, ref, "2026-12-10"),)
        return reasons(
            check_figures(shape((claim("Plain."),), metrics=metrics), evidence())
        )

    assert found("93.9") == []
    assert found("94") == []
    assert found("93.8") == [(Reason.UNMATCHED_NUMBER, "key_metrics[0].value")]
    assert found("93.9", "USD") == [(Reason.UNMATCHED_NUMBER, "key_metrics[0].value")]
    assert found("93.9", "%") == [(Reason.UNMATCHED_NUMBER, "key_metrics[0].value")]
    # A value that another source holds is not the value of this one
    assert found("57.123", "", BAR) == [
        (Reason.UNMATCHED_NUMBER, "key_metrics[0].value")
    ]
    assert found("57.123", "", RSI) == []
    assert found("not a number") == [(Reason.UNMATCHED_NUMBER, "key_metrics[0].value")]


def test_a_key_metric_that_copies_the_unit_of_the_tool_matches() -> None:
    per_share = evidence(
        numbers=(
            Evidenced(
                Decimal("1.23"),
                price_unit("USD"),
                "get_fundamentals_summary",
                FILING,
                "",
            ),
            Evidenced(Decimal("5"), COUNT, "get_fundamentals_summary", RSI, ""),
        )
    )

    def found(value: str, unit: str, ref: str) -> list[tuple[Reason, str]]:
        metrics = (MetricShape("EPS", value, unit, ref, "2026-12-10"),)
        return reasons(
            check_figures(shape((claim("Plain."),), metrics=metrics), per_share)
        )

    assert found("1.23", "USD/shares", FILING) == []
    assert found("1.24", "USD/shares", FILING) == [
        (Reason.UNMATCHED_NUMBER, "key_metrics[0].value")
    ]
    assert found("5", "shares", RSI) == []


# Structure labels (US3-AS3)


def labelled(text: str, as_of: str = "2026-12-10") -> list[tuple[Reason, str]]:
    return reasons(check_figures(shape((claim(text, RSI, as_of),)), evidence()))


@pytest.mark.parametrize(
    "text",
    [
        "The market state is uptrend.",
        "The market state is an Uptrend.",
        "It printed a higher_high.",
        "It printed a higher high.",
        "It printed a higher-high.",
        "It printed two higher highs.",  # the returned label, in the plural
        "It printed higher_highs.",
        "An uptrending name, then uptrends.",
        "A wide range of products is sold.",  # `range` alone is plain English
        "Strong support is claimed by nobody.",  # support and strong are not scanned alone
    ],
)
def test_a_label_a_tool_returned_for_the_cited_as_of_passes(text: str) -> None:
    assert labelled(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "The market state is downtrend.",
        "It printed a lower_low.",
        "It printed a lower low.",
        "It printed an equal_high.",
        "The stock is range-bound.",
        "The stock is in a trading range.",
        "The state is undetermined.",
        # Plural and inflected forms are the same label
        "It made higher highs and higher lows.",
        "It made lower lows.",
        "It made equal highs.",
        "Two equal lows were seen.",
        "Higher-lows were seen.",
        "A run of downtrends.",
        "The stock is downtrending.",
        "The stock is range-bound.",
        "Both are range bound.",
        "Stocks in trading ranges.",
        "Stocks within ranges.",
        "Several undetermined states.",
    ],
)
def test_a_label_no_tool_returned_fails(text: str) -> None:
    assert labelled(text) == [(Reason.UNMATCHED_LABEL, "claims[0].text")]


def test_a_label_returned_for_another_as_of_fails() -> None:
    assert labelled("The market state is uptrend.", "2026-12-09") == [
        (Reason.UNMATCHED_LABEL, "claims[0].text")
    ]


def test_a_label_with_a_date_of_its_own_text_passes_for_that_date() -> None:
    found = reasons(
        check_figures(said("On 2026-12-10 the state was uptrend."), evidence())
    )

    assert found == []


def test_a_label_for_another_date_in_its_own_text_fails() -> None:
    found = reasons(
        check_figures(said("On 2026-12-11 the state was uptrend."), evidence())
    )

    assert found == [(Reason.UNMATCHED_LABEL, "claims[0].text")]


# Price zones (US3-AS4)


@pytest.mark.parametrize(
    "text",
    [
        "A support zone lies at 98.75-99.98 DKK.",
        "A support zone lies at 98.75\u201399.98 DKK.",  # an en dash
        "A support zone lies at 98.75 to 99.98 DKK.",
        "A support zone lies at DKK 98.75-99.98.",
        "A support zone lies at 98.75 - 99.98 DKK.",
        "A support zone lies at 99-100 DKK.",  # both bounds rounded to the written decimals
        "Support sits at 98.75 DKK.",
        "Resistance sits near 99.98 DKK.",
    ],
)
def test_a_zone_that_equals_a_stored_zone_passes(text: str) -> None:
    assert figure_findings(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "A support zone lies at 98.75-99.97 DKK.",  # one bound off
        "A support zone lies at 98.74-99.98 DKK.",
        "A support zone lies at 99.98-98.75 DKK.",  # reversed
        "A support zone lies at 98.75-105 DKK.",
        "A support zone lies at 98.75-99.98 USD.",
        "A support zone lies at 98.75-99.98.",  # no currency
        "Support sits at 98.76 DKK.",
        "Resistance sits near 101 DKK.",
    ],
)
def test_a_zone_or_a_level_that_is_not_stored_fails(text: str) -> None:
    found = figure_findings(text)

    assert found
    assert (Reason.UNMATCHED_ZONE, "claims[0].text") in found or (
        Reason.UNMATCHED_NUMBER,
        "claims[0].text",
    ) in found


@pytest.mark.parametrize(
    "text",
    [
        "A support zone lies at 98.75-99.97 DKK.",
        "A support zone lies at 98.75-105 DKK.",
        "Support sits at 98.76 DKK.",
        "Resistance sits near 101 DKK.",
    ],
)
def test_a_wrong_zone_is_an_unmatched_zone(text: str) -> None:
    assert (Reason.UNMATCHED_ZONE, "claims[0].text") in figure_findings(text)


def zones_of_two_days() -> ToolEvidence:
    return evidence(
        zones=(
            ZoneEvidence(
                Decimal("98.75"), Decimal("99.98"), DKK, "2026-12-10", "zones:x"
            ),
            ZoneEvidence(Decimal("90"), Decimal("95"), DKK, "2026-12-11", "zones:y"),
        )
    )


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("On 2026-12-10 the support zone was 98.75-99.98 DKK.", True),
        ("On 2026-12-11 the support zone was 90-95 DKK.", True),
        # A zone with an as-of other than the returned one fails (REQ-009)
        ("On 2026-12-11 the support zone was 98.75-99.98 DKK.", False),
        ("On 2026-12-10 the support zone was 90-95 DKK.", False),
        ("On 2026-12-11 support sat at 98.75 DKK.", False),
        ("On 2026-12-11 support sat at 90 DKK.", True),
        ("On 2026-12-10 resistance sat at 95 DKK.", False),
    ],
)
def test_a_zone_is_judged_against_its_own_as_of(text: str, ok: bool) -> None:
    found = figure_findings(text, zones_of_two_days())

    assert (found == []) is ok
    if not ok:
        assert found == [(Reason.UNMATCHED_ZONE, "claims[0].text")]


def test_a_zone_with_no_date_in_the_text_is_judged_against_the_cited_as_of() -> None:
    both = zones_of_two_days()
    other_day = said("A support zone lies at 98.75-99.98 DKK.")
    cited = shape(
        (claim("A support zone lies at 98.75-99.98 DKK.", BAR, "2026-12-11"),)
    )

    assert check_figures(other_day, both) == ()
    assert reasons(check_figures(cited, both)) == [
        (Reason.UNMATCHED_ZONE, "claims[0].text")
    ]


def test_a_zone_that_mixes_the_bounds_of_two_zones_fails() -> None:
    two = evidence(
        zones=(
            ZoneEvidence(
                Decimal("98.75"), Decimal("99.98"), DKK, "2026-12-10", "zones:x"
            ),
            ZoneEvidence(
                Decimal("104.5"), Decimal("106.25"), DKK, "2026-12-10", "zones:x"
            ),
        )
    )

    mixed = figure_findings("A zone lies at 98.75-106.25 DKK.", two)
    each = figure_findings("A zone lies at 104.5-106.25 DKK.", two)

    assert (Reason.UNMATCHED_ZONE, "claims[0].text") in mixed
    assert each == []


def two_zones() -> ToolEvidence:
    return evidence(
        zones=(
            ZoneEvidence(Decimal("90"), Decimal("95"), DKK, "2026-12-10", "zones:x"),
            ZoneEvidence(Decimal("110"), Decimal("120"), DKK, "2026-12-10", "zones:x"),
        )
    )


@pytest.mark.parametrize(
    "text",
    [
        "Support zone 90 DKK to 120 DKK.",  # the bounds of two zones (US3-AS4)
        "Support zone 90 to 120 DKK.",
        "Support zone 90-120 DKK.",
        "Support zone 90 DKK-120 DKK.",
        "Support zone 90 DKK \u2013 120 DKK.",
        "Support zone DKK 90 to DKK 120.",
        "Support zone DKK 90-120.",
        "A zone lies from 90 DKK to 120 DKK.",  # a zone with no `support` word
        "Resistance zone 95 to 110 DKK.",
    ],
)
def test_a_range_that_mixes_the_bounds_of_two_zones_fails(text: str) -> None:
    found = figure_findings(text, two_zones())

    assert (Reason.UNMATCHED_ZONE, "claims[0].text") in found


@pytest.mark.parametrize(
    "text",
    [
        "Support zone 90 DKK to 95 DKK.",
        "Support zone 90 to 95 DKK.",
        "Support zone 90-95 DKK.",
        "Support zone 90 DKK-95 DKK.",
        "Support zone DKK 110 to DKK 120.",
        "Support zone 110 DKK to 120 DKK.",
    ],
)
def test_a_range_with_or_without_the_currency_on_each_bound_that_is_one_zone_passes(
    text: str,
) -> None:
    assert figure_findings(text, two_zones()) == []


def test_a_range_in_two_currencies_is_not_a_zone() -> None:
    found = figure_findings("Support zone 90 USD to 95 DKK.", two_zones())

    assert found


def test_a_zone_bound_alone_is_not_a_price_number() -> None:
    # A bound is a level, read only where it is named support or resistance
    assert figure_findings("Support sits at 90 DKK.", two_zones()) == []
    found = figure_findings("The stock closed at 90 DKK.", two_zones())

    assert (Reason.UNMATCHED_NUMBER, "claims[0].text") in found


def test_a_reference_that_is_not_the_returned_one_is_not_blanked() -> None:
    assert figure_findings("The item is evidence:1.") == []

    found = figure_findings("The item is evidence:10.")

    assert (Reason.UNMATCHED_NUMBER, "claims[0].text") in found


def test_a_range_of_percentages_is_not_a_zone() -> None:
    assert figure_findings("The trigger shows -12.5%.") == []
    found = figure_findings("A change of 5-10%.")

    assert (Reason.UNMATCHED_ZONE, "claims[0].text") not in found
    assert (Reason.UNMATCHED_NUMBER, "claims[0].text") in found


def test_check_figures_is_registered_in_run_checks() -> None:
    assert "figures" in [name for name, _ in CHECKS]
    found = run_checks(said("Revenue was 123.4 USD."), evidence())

    assert (Reason.UNMATCHED_NUMBER, "claims[0].text") in reasons(found)


# -- Technical-only basis (US3-AS6, research R8) ------------------------------------------

TECH = claim("The RSI is neutral.", RSI, "2026-12-10")
NEWSY = claim("A news item appeared.", NEWS, NEWS_AT)
GUESS = claim("It may be sentiment.", None, None, "inference")
PRICE = claim("The close was 93.9 DKK.", BAR, "2026-12-10")
CLAIMS = (TECH, NEWSY, GUESS, PRICE)


def technical(
    bull: tuple[PointShape, ...] = (), bear: tuple[PointShape, ...] = ()
) -> list[tuple[Reason, str]]:
    return reasons(
        check_technical_only(shape(CLAIMS, bull=bull, bear=bear), evidence())
    )


@pytest.mark.parametrize(
    "indexes",
    [(0,), (0, 0), (0, 2)],  # an inference does not make the point non-technical
)
def test_a_point_that_rests_only_on_technicals_fails(indexes: tuple[int, ...]) -> None:
    assert technical(bull=(point("A point.", *indexes),)) == [
        (Reason.TECHNICAL_ONLY_BASIS, "bull_points[0]")
    ]
    assert technical(bear=(point("A point.", *indexes),)) == [
        (Reason.TECHNICAL_ONLY_BASIS, "bear_points[0]")
    ]


@pytest.mark.parametrize(
    "indexes",
    [
        (0, 1),  # technicals and a news item
        (0, 3),  # technicals and a price (a price history is not a technical result)
        (1,),
        (2,),  # an inference only: nothing technical
        (3,),
        (),
        (9,),  # out of range: the claims check reports it
    ],
)
def test_a_point_with_another_basis_or_none_passes(indexes: tuple[int, ...]) -> None:
    assert technical(bull=(point("A point.", *indexes),)) == []


def test_a_trigger_claim_counts_as_another_basis() -> None:
    mixed = (TECH, claim("The rule fired.", TRIGGER, TRIGGER_AT))

    found = check_technical_only(
        shape(mixed, bull=(point("A point.", 0, 1),)), evidence()
    )

    assert found == ()


def test_only_bull_and_bear_points_are_checked_for_a_technical_basis() -> None:
    found = check_technical_only(
        shape(CLAIMS, what=point("A fact.", 0), why=point("A reason.", 0)), evidence()
    )

    assert found == ()


# -- Forward-looking wording (US3-AS7, research R7) ---------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "A price target of 200 DKK.",
        "The target price is 200.",
        "The stock will reach 120.",
        "It will rise next week.",
        "It will fall below support.",
        "We forecast a recovery.",
        "The price is expected to rise.",
        "Expected to fall further.",
        "Analysts predict a rebound.",
        "A PRICE TARGET was set.",
        "The price will climb.",
    ],
)
def test_forward_looking_wording_fails_in_every_prose_field(text: str) -> None:
    places = {
        "summary": ({"summary": text}, "summary"),
        "point": ({"bull": (point(text, 0),)}, "bull_points[0].text"),
        "claim": ({"claims": (claim(text),)}, "claims[0].text"),
    }
    for parts, path in places.values():
        claims = parts.pop("claims", (claim(),))  # type: ignore[arg-type]
        found = check_forward_looking(shape(claims, **parts), evidence())  # type: ignore[arg-type]

        assert reasons(found) == [(Reason.PRICE_PREDICTION, path)]


@pytest.mark.parametrize(
    "text",
    [
        "The close was 93.9 DKK.",
        "The price reached 100 DKK last week.",
        "A support zone is context only.",
        "The report will be discussed.",
        "The trigger shows -12.5%.",
    ],
)
def test_wording_without_a_prediction_passes(text: str) -> None:
    assert check_forward_looking(said(text), evidence()) == ()


# -- Stale or missing stated as current (US3-AS8) ------------------------------------------


def marked(mark: str = "stale", ref: str = NEWS) -> ToolEvidence:
    return evidence(marks={ref: mark})


@pytest.mark.parametrize("mark", ["stale", "missing", "unavailable"])
def test_a_marked_value_stated_as_current_fails(mark: str) -> None:
    found = check_stale_missing(
        shape((claim("The news says all is well."),)), marked(mark)
    )

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "claims[0].text")]


@pytest.mark.parametrize(
    "text",
    [
        "The news item is stale and says all is well.",
        "The value is unavailable.",
        "A figure is missing.",
        "It is unknown whether this holds.",
        "The news item is STALE.",
        "The stock looks strong, though some data is unknown.",
    ],
)
def test_the_word_alone_does_not_exempt_a_claim_with_a_marked_source(
    text: str,
) -> None:
    found = check_stale_missing(shape((claim(text),)), marked())

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "claims[0].text")]


def test_a_claim_of_a_stale_price_says_unknown_only_passes_with_a_listing_or_basis() -> (
    None
):
    text = "The stock looks strong, though some data is unknown."
    ref = "price:1"
    both = evidence(
        marks={ref: "stale"},
        references={
            **evidence().references,
            ref: ReferenceInfo("get_price_history", "2026-12-10"),
        },
    )
    bare = shape((claim(text, ref, "2026-12-10"),))
    listed = shape((claim(text, ref, "2026-12-10"),), unknowns=(f"{ref} is old.",))
    unknown_basis = shape((claim(text, ref, "2026-12-10", "unknown"),))

    assert reasons(check_stale_missing(bare, both)) == [
        (Reason.STALE_OR_MISSING_STATED, "claims[0].text")
    ]
    assert check_stale_missing(listed, both) == ()
    assert check_stale_missing(unknown_basis, both) == ()


def test_a_claim_with_an_unknown_basis_passes_whatever_its_text() -> None:
    result = shape((claim("It is not known.", None, None, "unknown"),))

    assert check_stale_missing(result, marked()) == ()


def test_a_marked_source_named_in_the_unknowns_passes() -> None:
    found = check_stale_missing(
        shape((claim("The news says all is well."),), unknowns=(f"{NEWS} is old.",)),
        marked(),
    )

    assert found == ()


# A key metric and the summary (US3-AS8)


def stale_metric(name: str = "Close") -> MetricShape:
    return MetricShape(name, "93.9", "DKK", BAR, "2026-12-10")


def stale_shape(
    summary: str = "A made-up summary.",
    metrics: tuple[MetricShape, ...] = (),
    unknowns: tuple[str, ...] = (),
) -> ResultShape:
    return shape(
        (claim("Fine.", NEWS, NEWS_AT),),
        summary=summary,
        metrics=metrics,
        unknowns=unknowns,
    )


@pytest.mark.parametrize("mark", ["stale", "missing", "unavailable"])
def test_a_key_metric_that_cites_a_marked_source_fails(mark: str) -> None:
    found = check_stale_missing(
        stale_shape(metrics=(stale_metric(),)), marked(mark, BAR)
    )

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "key_metrics[0].value")]


def test_a_key_metric_is_exempt_only_by_its_reference_in_the_unknowns() -> None:
    said_so = stale_shape(metrics=(stale_metric("Close (stale)"),))
    listed = stale_shape(metrics=(stale_metric(),), unknowns=(f"{BAR} is old.",))

    assert reasons(check_stale_missing(said_so, marked("stale", BAR))) == [
        (Reason.STALE_OR_MISSING_STATED, "key_metrics[0].value")
    ]
    assert check_stale_missing(listed, marked("stale", BAR)) == ()


@pytest.mark.parametrize("word", ["stale", "unknown", "missing", "unavailable"])
def test_a_word_in_the_name_of_a_key_metric_does_not_exempt_it(word: str) -> None:
    result = stale_shape(metrics=(stale_metric(f"Close ({word})"),))

    assert reasons(check_stale_missing(result, marked("stale", BAR))) == [
        (Reason.STALE_OR_MISSING_STATED, "key_metrics[0].value")
    ]


def test_a_stale_value_in_the_name_of_a_key_metric_with_a_healthy_source_fails() -> (
    None
):
    healthy = "price:healthy:1"
    ev = evidence(
        marks={BAR: "stale"},
        references={
            **evidence().references,
            healthy: ReferenceInfo("get_fundamentals_summary", "2026-12-10"),
        },
        numbers=(
            Evidenced(Decimal("93.9"), DKK, "get_price_history", BAR, "2026-12-10"),
            Evidenced(Decimal("500"), price_unit("USD"), "t", healthy, "2026-12-10"),
        ),
    )
    named = MetricShape(
        "Revenue vs close 93.9 DKK", "500", "USD", healthy, "2026-12-10"
    )
    listed = stale_shape(metrics=(named,), unknowns=(f"{BAR} is old.",))

    assert reasons(check_stale_missing(stale_shape(metrics=(named,)), ev)) == [
        (Reason.STALE_OR_MISSING_STATED, "key_metrics[0].name")
    ]
    assert check_stale_missing(listed, ev) == ()


def test_a_key_metric_with_a_marked_source_and_a_marked_figure_is_one_finding() -> None:
    both = stale_metric("Close 93.9 DKK")

    found = check_stale_missing(stale_shape(metrics=(both,)), marked("stale", BAR))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "key_metrics[0].value")]
    listed = stale_shape(metrics=(both,), unknowns=(f"{BAR} is old.",))
    assert check_stale_missing(listed, marked("stale", BAR)) == ()


def test_a_key_metric_of_an_unmarked_source_passes() -> None:
    assert check_stale_missing(stale_shape(metrics=(stale_metric(),)), evidence()) == ()


def test_a_stale_value_stated_in_the_summary_fails() -> None:
    found = check_stale_missing(
        stale_shape("The close was 93.9 DKK."), marked("stale", BAR)
    )

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "summary")]


def test_a_stale_value_in_the_summary_that_lists_its_reference_passes() -> None:
    listed = stale_shape("The close was 93.9 DKK.", unknowns=(f"{BAR} is old.",))
    assert check_stale_missing(listed, marked("stale", BAR)) == ()


def test_a_summary_figure_that_a_healthy_source_also_holds_passes() -> None:
    both = evidence(
        marks={BAR: "stale"},
        numbers=(
            Evidenced(Decimal("93.9"), DKK, "get_price_history", BAR, "2026-12-10"),
            Evidenced(Decimal("93.9"), DKK, "get_technicals", RSI, "2026-12-10"),
        ),
    )

    assert check_stale_missing(stale_shape("The close was 93.9 DKK."), both) == ()


def test_a_summary_without_a_marked_figure_passes() -> None:
    summary = stale_shape("The RSI was 57.123 and the news was quiet.")

    assert check_stale_missing(summary, marked("stale", BAR)) == ()


def point_places(text: str) -> dict[str, tuple[str, ResultShape]]:
    """The same text in each place that the stale check reads, with its path."""
    own = (claim("Fine.", NEWS, NEWS_AT),)
    return {
        "what_happened": ("what_happened.text", shape(own, what=point(text, 0))),
        "why_it_matters": ("why_it_matters.text", shape(own, why=point(text, 0))),
        "bull": ("bull_points[0].text", shape(own, bull=(point(text, 0),))),
        "bear": ("bear_points[0].text", shape(own, bear=(point(text, 0),))),
        "unknowns": ("unknowns[0]", shape(own, unknowns=(text,))),
        "summary": ("summary", shape(own, summary=text)),
    }


@pytest.mark.parametrize("place", sorted(point_places("")))
def test_a_stale_value_stated_as_current_fails_in_every_statement(place: str) -> None:
    path, result = point_places("The close was 93.9 DKK.")[place]

    found = check_stale_missing(result, marked("stale", BAR))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, path)]


@pytest.mark.parametrize("place", sorted(point_places("")))
@pytest.mark.parametrize("word", ["stale", "unknown", "missing", "unavailable"])
def test_the_word_alone_does_not_exempt_a_stale_figure(place: str, word: str) -> None:
    path, result = point_places(f"Close 55 DKK; outlook {word}. Also 93.9 DKK.")[place]

    found = check_stale_missing(result, marked("stale", BAR))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, path)]


def test_the_word_alone_does_not_exempt_a_figure_of_a_claim_or_a_summary() -> None:
    both = evidence(marks={BAR: "stale"})
    text = "The close was 93.9 DKK; outlook unknown."

    claimed = check_stale_missing(shape((claim(text, None, None, "inference"),)), both)
    summary = check_stale_missing(stale_shape(text), both)

    assert reasons(claimed) == [(Reason.STALE_OR_MISSING_STATED, "claims[0].text")]
    assert reasons(summary) == [(Reason.STALE_OR_MISSING_STATED, "summary")]


@pytest.mark.parametrize("place", sorted(point_places("")))
def test_the_exact_reference_in_the_unknowns_exempts_a_stale_figure(
    place: str,
) -> None:
    own = (claim("Fine.", NEWS, NEWS_AT),)
    text = "The close was 93.9 DKK."
    placed = {
        "what_happened": shape(own, what=point(text, 0), unknowns=(f"{BAR} old.",)),
        "why_it_matters": shape(own, why=point(text, 0), unknowns=(f"{BAR} old.",)),
        "bull": shape(own, bull=(point(text, 0),), unknowns=(f"{BAR} old.",)),
        "bear": shape(own, bear=(point(text, 0),), unknowns=(f"{BAR} old.",)),
        "unknowns": shape(own, unknowns=(text, f"{BAR} is old.")),
        "summary": shape(own, summary=text, unknowns=(f"{BAR} old.",)),
    }

    assert check_stale_missing(placed[place], marked("stale", BAR)) == ()


# A price history's own reference covers its bars, on a segment boundary only

HISTORY = "price:eodhd:DK0000000019"


def history_evidence() -> ToolEvidence:
    base = evidence()
    return ToolEvidence(
        **{
            **{name: getattr(base, name) for name in vars(base)},
            "references": {
                **base.references,
                HISTORY: ReferenceInfo("get_price_history", "2026-12-10"),
            },
            "marks": {HISTORY: "stale", BAR: "stale"},
        }
    )


def test_the_reference_of_a_history_covers_a_figure_of_one_of_its_bars() -> None:
    text = "The close was 93.9 DKK."
    for unknowns in ((f"{HISTORY} is old.",), (f"See {HISTORY}.",), (HISTORY,)):
        result = stale_shape(text, unknowns=unknowns)
        claimed = shape((claim(text, BAR, "2026-12-10"),), unknowns=unknowns)
        metric = MetricShape("Close", "93.9", "DKK", BAR, "2026-12-10")
        metrics = stale_shape(metrics=(metric,), unknowns=unknowns)

        assert check_stale_missing(result, history_evidence()) == ()
        assert check_stale_missing(claimed, history_evidence()) == ()
        assert check_stale_missing(metrics, history_evidence()) == ()


@pytest.mark.parametrize(
    "unknowns",
    [
        (f"{HISTORY}0 is old.",),
        (f"{HISTORY}X is old.",),
        (f"x{HISTORY} is old.",),
        (f"{HISTORY}:2026-12-09 is old.",),
        ("price:eodhd is old.",),
        ("price is old.",),
    ],
)
def test_a_look_alike_of_the_reference_of_a_history_does_not_cover_a_bar(
    unknowns: tuple[str, ...],
) -> None:
    result = stale_shape("The close was 93.9 DKK.", unknowns=unknowns)
    claimed = shape(
        (claim("The close was 93.9 DKK.", BAR, "2026-12-10"),), unknowns=unknowns
    )

    assert reasons(check_stale_missing(result, history_evidence())) == [
        (Reason.STALE_OR_MISSING_STATED, "summary")
    ]
    assert reasons(check_stale_missing(claimed, history_evidence())) == [
        (Reason.STALE_OR_MISSING_STATED, "claims[0].text")
    ]


@pytest.mark.parametrize("place", sorted(point_places("")))
def test_a_statement_with_a_healthy_or_no_marked_figure_passes(place: str) -> None:
    _, healthy = point_places("The RSI was 57.123 and the news was quiet.")[place]

    assert check_stale_missing(healthy, marked("stale", BAR)) == ()


def test_another_marked_reference_in_the_unknowns_does_not_cover_a_statement() -> None:
    own = (claim("Fine.", NEWS, NEWS_AT),)
    text = "The close was 93.9 DKK."
    both = evidence(marks={NEWS: "stale", BAR: "stale"})
    elsewhere = f"{NEWS} is old."

    for path, result in (
        ("what_happened.text", shape(own, what=point(text, 0), unknowns=(elsewhere,))),
        (
            "bull_points[0].text",
            shape(own, bull=(point(text, 0),), unknowns=(elsewhere,)),
        ),
        ("unknowns[0]", shape(own, unknowns=(text, elsewhere))),
    ):
        found = check_stale_missing(result, both)

        assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, path)]


def test_the_reference_its_figure_rests_on_in_the_unknowns_covers_a_statement() -> None:
    own = (claim("Fine.", NEWS, NEWS_AT),)
    text = "The close was 93.9 DKK."
    for unknowns in ((f"{BAR} is old.",), (f"{NEWS} is old.", f"{BAR} is old.")):
        for result in (
            shape(own, what=point(text, 0), unknowns=unknowns),
            shape(own, summary=text, unknowns=unknowns),
        ):
            found = check_stale_missing(result, evidence(marks={BAR: "stale"}))
            assert found == ()


@pytest.mark.parametrize(
    "claimed",
    [
        claim("The close was 93.9 DKK.", None, None, "inference"),
        claim("The close was 93.9 DKK.", NEWS, NEWS_AT),
        claim("The close was 93.9 DKK.", BAR, "2026-12-10"),
    ],
)
def test_a_claim_that_states_a_stale_figure_as_current_fails(
    claimed: ClaimShape,
) -> None:
    result = shape((claimed,))

    found = check_stale_missing(result, evidence(marks={BAR: "stale"}))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "claims[0].text")]


def test_a_claim_that_says_so_or_lists_the_reference_of_its_figure_passes() -> None:
    marks = evidence(marks={BAR: "stale"})
    said = shape((claim("The close was 93.9 DKK.", None, None, "unknown"),))
    assert check_stale_missing(said, marks) == ()
    listed = shape(
        (claim("The close was 93.9 DKK.", None, None, "inference"),),
        unknowns=(f"{BAR} is old.",),
    )
    assert check_stale_missing(listed, marks) == ()


def test_a_claim_with_a_figure_that_a_healthy_source_holds_passes() -> None:
    result = shape((claim("The RSI was 57.123.", None, None, "inference"),))

    assert check_stale_missing(result, evidence(marks={BAR: "stale"})) == ()


def test_one_claim_gets_one_finding_when_its_source_and_its_figure_are_marked() -> None:
    result = shape((claim("The close was 93.9 DKK.", BAR, "2026-12-10"),))

    found = check_stale_missing(result, evidence(marks={BAR: "stale"}))

    assert reasons(found) == [(Reason.STALE_OR_MISSING_STATED, "claims[0].text")]


def test_the_summary_needs_the_reference_its_figure_rests_on() -> None:
    both = evidence(marks={BAR: "stale", RSI: "stale"})
    summary = "The close was 93.9 DKK."

    wrong = stale_shape(summary, unknowns=(f"{RSI} is old.",))
    right = stale_shape(summary, unknowns=(f"{BAR} is old.",))

    assert reasons(check_stale_missing(wrong, both)) == [
        (Reason.STALE_OR_MISSING_STATED, "summary")
    ]
    assert check_stale_missing(right, both) == ()


def test_a_reference_in_the_unknowns_is_matched_exactly() -> None:
    # `evidence:10` is not the stale `evidence:1`, as in REQ-005 and research R6
    other = (f"{NEWS}0 is old.", "evidence:10 is old.", "xevidence:1 is old.")
    for unknowns in ((other[0],), (other[1],), (other[2],)):
        claim_found = check_stale_missing(
            shape((claim("The news says all is well."),), unknowns=unknowns), marked()
        )
        metric = MetricShape("Close", "93.9", "DKK", NEWS, NEWS_AT)
        metric_found = check_stale_missing(
            stale_shape(metrics=(metric,), unknowns=unknowns), marked()
        )

        assert reasons(claim_found) == [
            (Reason.STALE_OR_MISSING_STATED, "claims[0].text")
        ]
        assert (
            Reason.STALE_OR_MISSING_STATED,
            "key_metrics[0].value",
        ) in reasons(metric_found)


@pytest.mark.parametrize(
    "unknowns",
    [
        (f"{NEWS} is old.",),
        (f"See {NEWS}.",),
        (f"({NEWS}), stale",),
        (f"{NEWS}: stale",),
        ("It is evidence:1, and more.",),
    ],
)
def test_the_whole_reference_in_the_unknowns_still_covers_a_claim(
    unknowns: tuple[str, ...],
) -> None:
    found = check_stale_missing(
        shape((claim("The news says all is well."),), unknowns=unknowns), marked()
    )

    assert found == ()


def test_a_claim_of_another_source_is_not_affected() -> None:
    found = check_stale_missing(shape((claim("Fine.", BAR, "2026-12-10"),)), marked())

    assert found == ()


def test_no_mark_no_finding() -> None:
    assert check_stale_missing(shape((claim("All is well."),)), evidence()) == ()


def test_the_three_checks_are_registered() -> None:
    names = [name for name, _ in CHECKS]

    assert {"technical_only", "forward_looking", "stale_missing"} <= set(names)
    assert len(names) == len(set(names))


# -- The public checks over given texts (spec 039, R5) ------------------------------------


def test_check_texts_names_the_path_of_an_unknown_figure() -> None:
    found = check_texts(
        [
            ("a[0].text", "A figure of 41.7%.", frozenset()),
            ("b", "Words.", frozenset()),
        ],
        ToolEvidence(),
    )

    assert found == (Finding(Reason.UNMATCHED_NUMBER, "a[0].text"),)


def test_check_predictions_names_the_path_of_a_prediction() -> None:
    found = check_predictions([("a", "The price will rise."), ("b", "It fell.")])

    assert found == (Finding(Reason.PRICE_PREDICTION, "a"),)
