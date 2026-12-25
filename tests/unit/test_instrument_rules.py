"""The types and pure rules of instruments (data-model.md, "Domain").

Every ISIN, name and ticker is made up. The ISINs have valid check digits (research R6).
"""

import re
from typing import Any

import pytest
import yaml

from agentic_investment_research.domain.portfolio.instruments import (
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    OverrideGap,
    ReferenceFields,
    SleeveProblem,
    Source,
    TransactionRef,
    TransactionSource,
    Unresolved,
    assign_sleeve,
    effective_etf_kind,
    fill_isin,
    has_isin_form,
    isin_is_valid,
    match_text,
    suggest_override,
)

VALID = [
    "DK0000000019",  # the examples of research R6
    "DK0000000027",
    "DK0000000035",
    "DK0000000092",
    "IE0000000012",
    "US0000000010",
    "US0000000036",
    "LU0000000041",
    "DK0000000001",
    "DK0123456783",  # digits only in the body
    "GB00SYNTH016",  # letters in the body: they count as two digits each
    "XS0AB1CD2EF0",
]


@pytest.mark.parametrize("isin", VALID)
def test_a_valid_isin_is_accepted(isin: str) -> None:
    assert isin_is_valid(isin)


@pytest.mark.parametrize(
    "isin",
    [
        "DK0000000018",  # the last digit is wrong
        "DK0000000020",
        "US0000000001",
        "dk0000000019",  # lower case
        "Dk0000000019",
        "DK000000001",  # 11 characters
        "DK00000000190",  # 13 characters
        "",
        "DK000000001A",  # a letter in the check position
        "DK000000001 ",
        " DK0000000019",
        "DK0000000019\n",  # `$` would accept this
        "1K0000000019",  # a digit where a country code belongs
        "DK00000000-9",
        "ＤＫ0000000019",  # full-width letters
        "DK٠٠٠٠٠٠٠٠٠٩",  # Arabic-Indic digits
    ],
)
def test_an_invalid_isin_is_refused(isin: str) -> None:
    assert not isin_is_valid(isin)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("DK0000000019", True),
        ("DK0000000018", True),  # the form only: the check digit is not looked at
        ("XS0AB1CD2EF0", True),
        ("ai", False),
        ("DK000000001", False),
        ("DK000000001X", False),
        ("dk0000000019", False),
        ("stock", False),
        ("", False),
    ],
)
def test_the_form_of_an_isin_is_its_shape_without_the_check_digit(
    text: str, expected: bool
) -> None:
    assert has_isin_form(text) is expected


def test_a_check_digit_catches_a_swap_of_neighbours() -> None:
    assert isin_is_valid("DK0123456783")
    assert not isin_is_valid("DK0213456783")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Synthetic Tech Inc", "synthetic tech inc"),
        ("Synthetic Tech Inc", "  Synthetic Tech Inc  "),
        ("Synthetic Tech Inc", "Synthetic   Tech \t Inc"),
        ("Synthetic Tech Inc", "SYNTHETIC TECH INC"),
        ("Synthetic Brød A/S", "Synthetic Brød A/S"),
        # `å` in NFC (one character) and in NFD (an `a` and a combining ring)
        ("Synthetic Blå A/S", "Synthetic Blå A/S"),
        ("Straße", "STRASSE"),  # casefold, not lower
        ("SYNT", "synt"),
    ],
)
def test_matching_text_ignores_case_and_spaces(first: str, second: str) -> None:
    assert match_text(first) == match_text(second)


def test_matching_text_treats_o_with_stroke_alike_in_any_case() -> None:
    assert match_text("Synthetic Brød") == match_text("synthetic  BRØD ")
    assert match_text("ø") == match_text("Ø")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Synthetic Tech", "Synthetic Tech Inc"),  # no partial match
        ("Synthetic Tech", "Synthetic Tec"),
        ("Synthetic Brod", "Synthetic Brød"),  # no folding of accents
        ("SYNT", "SYNT.A"),
        ("", "x"),
    ],
)
def test_matching_text_is_nothing_more_than_that(first: str, second: str) -> None:
    assert match_text(first) != match_text(second)


def test_matching_text_is_stable() -> None:
    once = match_text("  Synthetic   BLÅ  ")
    assert match_text(once) == once
    assert match_text("   ") == ""


def test_an_etf_without_etf_kind_is_narrow() -> None:
    assert effective_etf_kind(ReferenceFields(type="etf")) == "narrow"
    assert effective_etf_kind(ReferenceFields(type="etf", etf_kind="broad")) == "broad"
    assert (
        effective_etf_kind(ReferenceFields(type="etf", etf_kind="narrow")) == "narrow"
    )


def test_a_stock_or_an_unknown_type_has_no_etf_kind() -> None:
    assert effective_etf_kind(ReferenceFields(type="stock")) is None
    assert effective_etf_kind(ReferenceFields()) is None


# Types


def identity(**changes: Any) -> Identity:
    values: dict[str, Any] = {"isin": "DK0000000019", "mic": "XCSE", "currency": "DKK"}
    return Identity(**{**values, **changes})


def instrument(**changes: Any) -> Instrument:
    values: dict[str, Any] = {
        "id": None,
        "identity": identity(),
        "name": "Synthetic Bank A/S",
        "ticker": None,
        "reference": ReferenceFields(),
        "isin_source": Source.BROKER,
        "exchange_source": Source.MAPPING,
        "tracked_only": False,
        "on_watchlist": False,
        "sleeve": None,
        "sleeve_problem": None,
    }
    return Instrument(**{**values, **changes})


def test_an_identity_is_an_isin_an_exchange_and_a_currency() -> None:
    assert identity() == identity()
    assert identity() != identity(mic="XETR")
    assert identity() != identity(currency="EUR")
    assert identity(mic=None).is_past
    assert not identity().is_past


@pytest.mark.parametrize(
    "changes",
    [
        {"isin": "DK0000000018"},  # a wrong check digit
        {"isin": "dk0000000019"},
        {"mic": "xcse"},
        {"mic": "XCS"},
        {"mic": ""},
        {"currency": "dkk"},
        {"currency": "DK"},
        {"currency": None},
    ],
)
def test_an_identity_refuses_a_value_that_cannot_name_a_listing(
    changes: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match="must be"):
        identity(**changes)


def test_the_message_of_a_refused_identity_holds_no_value() -> None:
    with pytest.raises(ValueError) as caught:
        identity(isin="DK0000000018")
    assert "DK0000000018" not in str(caught.value)


def test_etf_kind_is_only_for_an_etf() -> None:
    assert ReferenceFields(type="etf", etf_kind="broad").etf_kind == "broad"
    for fields in (
        {"type": "stock", "etf_kind": "broad"},
        {"etf_kind": "narrow"},
    ):
        with pytest.raises(ValueError, match="etf_kind"):
            ReferenceFields(**fields)


@pytest.mark.parametrize(
    "fields", [{"type": "bond"}, {"type": "etf", "etf_kind": "medium"}]
)
def test_reference_fields_refuse_other_vocabulary(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must be"):
        ReferenceFields(**fields)


def test_reference_fields_keep_their_tags_as_a_tuple() -> None:
    assert ReferenceFields(tags=("ai", "energy")).tags == ("ai", "energy")
    assert ReferenceFields().tags == ()


def test_a_past_instrument_has_no_exchange_sleeve_or_mark() -> None:
    past = instrument(identity=identity(mic=None), exchange_source=None)
    assert past.is_past
    for changes in (
        {"exchange_source": Source.OVERRIDE},
        {"tracked_only": True},
        {"sleeve": "core"},
        {"sleeve_problem": "no_sleeve_rule"},
    ):
        with pytest.raises(ValueError, match="past"):
            instrument(
                identity=identity(mic=None), **{"exchange_source": None, **changes}
            )


def test_a_listed_instrument_has_a_source_for_its_exchange() -> None:
    assert not instrument().is_past
    with pytest.raises(ValueError, match="exchange_source"):
        instrument(exchange_source=None)


def test_an_instrument_has_a_sleeve_or_a_problem_never_both() -> None:
    assert instrument(sleeve="core").sleeve == "core"
    assert instrument(sleeve_problem="missing_type").sleeve is None
    with pytest.raises(ValueError, match="sleeve"):
        instrument(sleeve="core", sleeve_problem="missing_type")


def test_a_link_has_an_instrument_or_a_reason_never_both() -> None:
    ref = HoldingRef(snapshot_id=1, row_number=2)
    linked = Link(
        source=ref, identity=identity(), isin_source=Source.BROKER,
        exchange_source=Source.MAPPING,
    )  # fmt: skip
    assert linked.reason is None
    unresolved = Link(source=ref, reason=Unresolved.UNKNOWN_MARKET)
    assert unresolved.identity is None
    assert unresolved.isin_source is None
    with pytest.raises(ValueError, match="exactly one"):
        Link(source=ref)
    with pytest.raises(ValueError, match="exactly one"):
        Link(
            source=ref,
            identity=identity(),
            reason=Unresolved.MISSING_ISIN,
            isin_source=Source.BROKER,
            exchange_source=Source.MAPPING,
        )


def test_an_unresolved_link_has_no_sources_and_a_resolved_one_has() -> None:
    ref = TransactionRef(transaction_id=7)
    with pytest.raises(ValueError, match="source"):
        Link(source=ref, reason=Unresolved.MISSING_ISIN, isin_source=Source.BROKER)
    with pytest.raises(ValueError, match="source"):
        Link(source=ref, identity=identity())
    # A past instrument's link has no exchange source
    past = Link(
        source=ref, identity=identity(mic=None), isin_source=Source.BROKER
    )  # fmt: skip
    assert past.exchange_source is None
    with pytest.raises(ValueError, match="exchange_source"):
        Link(
            source=ref,
            identity=identity(mic=None),
            isin_source=Source.BROKER,
            exchange_source=Source.OVERRIDE,
        )


def test_the_reasons_are_those_of_the_spec() -> None:
    assert {r.value for r in Unresolved} == {
        "missing_isin",
        "ambiguous_isin",
        "missing_market",
        "unknown_market",
        "ambiguous_exchange",
        "missing_currency",
        "conflicting_overrides",
    }
    assert all(re.fullmatch(r"[a-z_]+", r.value) for r in Unresolved)


# fill_isin (REQ-005, User Story 2)

TECH = "US0000000010"
OTHER = "US0000000036"


def holding_row(**changes: Any) -> HoldingSource:
    values: dict[str, Any] = {
        "ref": HoldingRef(snapshot_id=1, row_number=2),
        "broker": "examplebroker",
        "account_id": 1,
        "name": "Synthetic Tech Inc",
        "isin": None,
        "ticker": None,
        "market_text": "Synthetic Nasdaq",
        "currency": "USD",
        "is_current": True,
    }
    return HoldingSource(**{**values, **changes})


def transaction(number: int = 1, **changes: Any) -> TransactionSource:
    values: dict[str, Any] = {
        "ref": TransactionRef(transaction_id=number),
        "broker": "examplebroker",
        "account_id": 1,
        "type": "buy",
        "name": "synthetic tech inc",
        "isin": TECH,
        "ticker": None,
        "price_currency": "USD",
    }
    return TransactionSource(**{**values, **changes})


def test_the_isin_is_taken_from_a_transaction_with_the_same_name() -> None:
    assert fill_isin(holding_row(), [transaction()]) == TECH  # US2-AS1


def test_the_name_matches_as_matching_text() -> None:
    found = transaction(name="  SYNTHETIC   Tech\tInc ")

    assert fill_isin(holding_row(), [found]) == TECH


def test_the_isin_is_taken_from_a_transaction_with_the_same_ticker() -> None:
    row = holding_row(name="Synthetic Tech Corp", ticker="SYNT")
    found = transaction(name=None, ticker="synt")

    assert fill_isin(row, [found]) == TECH  # US2-AS2


def test_one_isin_in_many_transactions_is_one_candidate() -> None:
    many = [transaction(n) for n in range(1, 6)]

    assert fill_isin(holding_row(), many) == TECH


def test_two_isins_are_ambiguous_and_none_is_chosen() -> None:
    two = [transaction(1), transaction(2, isin=OTHER)]

    assert fill_isin(holding_row(), two) is Unresolved.AMBIGUOUS_ISIN  # US2-AS3


def test_a_name_and_a_ticker_that_point_to_two_isins_are_ambiguous() -> None:
    row = holding_row(ticker="SYNT")
    by_name = transaction(1, ticker=None)
    by_ticker = transaction(2, name=None, ticker="SYNT", isin=OTHER)

    assert fill_isin(row, [by_name, by_ticker]) is Unresolved.AMBIGUOUS_ISIN  # AS5


def test_a_name_and_a_ticker_that_point_to_one_isin_are_one_candidate() -> None:
    row = holding_row(ticker="SYNT")
    by_name = transaction(1, ticker=None)
    by_ticker = transaction(2, name=None, ticker="SYNT")

    assert fill_isin(row, [by_name, by_ticker]) == TECH


def test_no_matching_transaction_is_a_missing_isin() -> None:
    assert fill_isin(holding_row(), []) is Unresolved.MISSING_ISIN  # US2-AS4
    unrelated = transaction(name="Synthetic Other Inc")
    assert fill_isin(holding_row(), [unrelated]) is Unresolved.MISSING_ISIN


@pytest.mark.parametrize(
    "changes",
    [
        {"account_id": 2},  # another account never counts
        {"price_currency": "EUR"},  # another currency never counts
        {"price_currency": None},  # no currency is not the row's currency
        {"isin": "US0000000011"},  # a wrong check digit never counts
        {"isin": None},
        {"isin": "us0000000010"},
    ],
)
def test_a_transaction_that_does_not_fit_is_not_a_candidate(
    changes: dict[str, Any],
) -> None:
    assert fill_isin(holding_row(), [transaction(**changes)]) is (
        Unresolved.MISSING_ISIN
    )


def test_a_transaction_of_another_broker_does_not_count_for_the_same_account_id() -> (
    None
):
    # Account ids are unique, so the account decides; the broker adds nothing
    assert fill_isin(holding_row(), [transaction(broker="otherbroker")]) == TECH


@pytest.mark.parametrize(
    "name", ["Synthetic Tech", "Synthetic Tech Inc.", "Synthetic Tech Incorporated"]
)
def test_a_near_miss_of_the_name_is_not_a_match(name: str) -> None:
    assert fill_isin(holding_row(), [transaction(name=name)]) is (
        Unresolved.MISSING_ISIN
    )


def test_a_name_is_never_matched_to_a_ticker() -> None:
    row = holding_row(name="SYNT", ticker=None)
    found = transaction(name=None, ticker="Synthetic Tech Inc")
    assert fill_isin(row, [found]) is Unresolved.MISSING_ISIN
    ticker_is_name = transaction(name=None, ticker="SYNT")
    assert fill_isin(row, [ticker_is_name]) is Unresolved.MISSING_ISIN


def test_nothing_matches_a_blank_name_or_ticker() -> None:
    row = holding_row(name="  ", ticker=" ")
    blank = transaction(name="", ticker="  ")
    missing = transaction(2, name=None, ticker=None)

    assert fill_isin(row, [blank, missing]) is Unresolved.MISSING_ISIN


def test_a_blank_name_on_one_side_never_matches_a_present_one() -> None:
    row = holding_row(name="", ticker="SYNT")

    assert fill_isin(row, [transaction()]) is Unresolved.MISSING_ISIN


def test_filling_does_not_depend_on_the_order_of_the_transactions() -> None:
    sources = [transaction(1), transaction(2, isin=OTHER), transaction(3)]

    assert fill_isin(holding_row(), sources) is Unresolved.AMBIGUOUS_ISIN
    assert fill_isin(holding_row(), sources[::-1]) is Unresolved.AMBIGUOUS_ISIN


# assign_sleeve (REQ-012, User Story 6)

DEFAULT_RULES = {"broad_etf": "core", "stock": "core_stock"}


def held(isin: str = "US0000000010", **fields: Any) -> Instrument:
    return instrument(
        identity=identity(isin=isin, mic="XNAS", currency="USD"),
        reference=ReferenceFields(**fields),
    )


def test_a_broad_etf_and_a_stock_get_the_sleeves_of_the_default_rules() -> None:
    etf = assign_sleeve(held(type="etf", etf_kind="broad"), DEFAULT_RULES)
    stock = assign_sleeve(held(type="stock"), DEFAULT_RULES)

    assert (etf.sleeve, etf.problem) == ("core", None)  # US6-AS1
    assert (stock.sleeve, stock.problem) == ("core_stock", None)


def test_an_instrument_rule_beats_a_type_rule() -> None:
    rules = {**DEFAULT_RULES, "US0000000010": "opportunity"}

    assert assign_sleeve(held(type="stock"), rules).sleeve == "opportunity"  # AS2


def test_an_instrument_rule_beats_tag_rules_even_in_conflict() -> None:
    rules = {"US0000000010": "core", "ai": "opportunity", "energy": "core_stock"}

    found = assign_sleeve(held(tags=("ai", "energy")), rules)

    assert (found.sleeve, found.problem) == ("core", None)


def test_a_rule_for_another_isin_does_not_apply() -> None:
    rules = {**DEFAULT_RULES, "US0000000036": "opportunity"}

    assert assign_sleeve(held(type="stock"), rules).sleeve == "core_stock"


def test_a_tag_rule_beats_a_type_rule() -> None:
    rules = {"ai": "opportunity", "stock": "core_stock"}

    found = assign_sleeve(held(type="stock", tags=("ai",)), rules)

    assert found.sleeve == "opportunity"  # US6-AS3


def test_tags_without_a_rule_are_ignored() -> None:
    found = assign_sleeve(held(type="stock", tags=("other",)), DEFAULT_RULES)

    assert found.sleeve == "core_stock"


def test_two_tags_with_the_same_sleeve_are_not_a_conflict() -> None:
    rules = {"ai": "opportunity", "robots": "opportunity", "stock": "core_stock"}

    found = assign_sleeve(held(type="stock", tags=("ai", "robots")), rules)

    assert (found.sleeve, found.problem) == ("opportunity", None)


def test_tags_with_different_sleeves_give_no_sleeve_and_name_the_tags() -> None:
    rules = {"ai": "opportunity", "energy": "core_stock", "stock": "core_stock"}

    found = assign_sleeve(held(type="stock", tags=("energy", "ai", "other")), rules)

    assert found.sleeve is None  # US6-AS4: the type rule does not decide instead
    assert found.problem is SleeveProblem.CONFLICTING_SLEEVE_RULES
    assert found.tags == ("ai", "energy")  # only the tags that have a rule, sorted


def test_an_etf_without_a_kind_is_narrow_for_the_rules() -> None:
    plain = assign_sleeve(held(type="etf"), DEFAULT_RULES)
    with_rule = assign_sleeve(
        held(type="etf"), {**DEFAULT_RULES, "narrow_etf": "opportunity"}
    )
    broad_rule_only = assign_sleeve(held(type="etf"), {"broad_etf": "core"})

    assert (plain.sleeve, plain.problem) == (None, SleeveProblem.NO_SLEEVE_RULE)  # AS5
    assert with_rule.sleeve == "opportunity"
    assert broad_rule_only.problem is SleeveProblem.NO_SLEEVE_RULE


def test_a_narrow_etf_has_no_default_sleeve() -> None:
    found = assign_sleeve(held(type="etf", etf_kind="narrow"), DEFAULT_RULES)

    assert (found.sleeve, found.problem) == (None, SleeveProblem.NO_SLEEVE_RULE)


def test_a_stock_without_a_stock_rule_has_no_sleeve() -> None:
    found = assign_sleeve(held(type="stock"), {"broad_etf": "core"})

    assert found.problem is SleeveProblem.NO_SLEEVE_RULE


def test_an_unknown_type_is_listed_unless_an_isin_or_tag_rule_decides() -> None:
    nothing = assign_sleeve(held(), DEFAULT_RULES)
    by_isin = assign_sleeve(held(), {"US0000000010": "opportunity"})
    by_tag = assign_sleeve(held(tags=("ai",)), {"ai": "opportunity"})

    assert (nothing.sleeve, nothing.problem) == (None, SleeveProblem.MISSING_TYPE)
    assert by_isin.sleeve == "opportunity"  # US6-AS6
    assert by_tag.sleeve == "opportunity"


def test_an_unknown_type_is_never_guessed_from_the_rules() -> None:
    found = assign_sleeve(held(), {"stock": "core_stock", "broad_etf": "core"})

    assert found.sleeve is None


def test_a_sleeve_and_a_problem_are_never_both_set() -> None:
    for fields in ({}, {"type": "stock"}, {"type": "etf"}, {"tags": ("ai",)}):
        found = assign_sleeve(held(**fields), {"ai": "opportunity", "stock": "x"})
        assert (found.sleeve is None) or (found.problem is None)
        assert (found.sleeve is None) != (found.problem is None)


def test_a_past_instrument_gets_neither_a_sleeve_nor_a_problem() -> None:
    past = instrument(
        identity=identity(mic=None),
        exchange_source=None,
        reference=ReferenceFields(type="stock"),
    )

    found = assign_sleeve(past, DEFAULT_RULES)

    assert (found.sleeve, found.problem, found.tags) == (None, None, ())


def test_the_rules_are_read_not_changed() -> None:
    rules = dict(DEFAULT_RULES)

    assign_sleeve(held(type="stock", tags=("ai",)), rules)

    assert rules == DEFAULT_RULES


# suggest_override (research R11, User Story 7)


def test_an_override_to_copy_names_the_fields_that_are_missing() -> None:
    gap = OverrideGap(name="Synthetic Tech Inc", missing=("isin", "exchange"))

    assert suggest_override(gap) == (
        "{match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}"
    )  # US7-AS2


def test_a_field_that_is_known_is_not_in_the_override() -> None:
    gap = OverrideGap(name="Synthetic Fund", missing=("exchange",))

    assert suggest_override(gap) == "{match: {name: Synthetic Fund}, exchange: <MIC>}"


@pytest.mark.parametrize(
    ("missing", "text"),
    [
        (("type",), "type: <stock or etf>"),
        (("etf_kind",), "etf_kind: <broad or narrow>"),
        (("isin",), "isin: <ISIN>"),
        (("type", "etf_kind"), "type: <stock or etf>, etf_kind: <broad or narrow>"),
    ],
)
def test_each_missing_field_has_its_placeholder(
    missing: tuple[str, ...], text: str
) -> None:
    gap = OverrideGap(isin="DK0000000019", missing=missing)

    assert suggest_override(gap) == f"{{match: {{isin: DK0000000019}}, {text}}}"


def test_the_match_is_the_name_then_the_ticker_then_the_isin() -> None:
    both = OverrideGap(name="Synthetic A", ticker="SYNA", isin="DK0000000019")
    ticker = OverrideGap(ticker="SYNA", isin="DK0000000019")
    only_isin = OverrideGap(isin="DK0000000019")
    missing = ("exchange",)

    assert suggest_override(replace_missing(both, missing)) == (
        "{match: {name: Synthetic A}, exchange: <MIC>}"
    )
    assert suggest_override(replace_missing(ticker, missing)) == (
        "{match: {ticker: SYNA}, exchange: <MIC>}"
    )
    assert suggest_override(replace_missing(only_isin, missing)) == (
        "{match: {isin: DK0000000019}, exchange: <MIC>}"
    )


def replace_missing(gap: OverrideGap, missing: tuple[str, ...]) -> OverrideGap:
    return OverrideGap(name=gap.name, ticker=gap.ticker, isin=gap.isin, missing=missing)


def test_nothing_to_match_or_nothing_missing_gives_no_override() -> None:
    assert suggest_override(OverrideGap(missing=("isin",))) is None
    assert suggest_override(OverrideGap(name="  ", missing=("isin",))) is None
    assert suggest_override(OverrideGap(name="Synthetic A")) is None


@pytest.mark.parametrize(
    "name",
    [
        "Synthetic Bank A/S",
        "Synthetic: Odd, Name {x} [y]",
        'Quote " and \\ backslash',
        "# not a comment",
        "null",
        "123",
        "Synthetic Brød & Søn A/S",
        "- dash first",
        " padded ",
        "with #hash",
    ],
)
def test_the_override_to_copy_is_valid_yaml_that_reads_back_the_same(
    name: str,
) -> None:
    text = suggest_override(OverrideGap(name=name, missing=("isin", "exchange")))

    assert text is not None
    (entry,) = yaml.safe_load(f"- {text}")
    assert entry == {
        "match": {"name": name},
        "isin": "<ISIN>",
        "exchange": "<MIC>",
    }
