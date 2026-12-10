"""The types and pure rules of instruments (data-model.md, "Domain").

Every ISIN, name and ticker is made up. The ISINs have valid check digits (research R6).
"""

import re
from typing import Any

import pytest

from agentic_investment_research.domain.instruments import (
    HoldingRef,
    Identity,
    Instrument,
    Link,
    ReferenceFields,
    Source,
    TransactionRef,
    Unresolved,
    effective_etf_kind,
    has_isin_form,
    isin_is_valid,
    match_text,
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
