"""ISIN gaps: the types and the grouping of spec 011 (data-model.md, "Domain").

Every name, ticker and ISIN is made up, and every ISIN has a valid check digit.
"""

from decimal import Decimal

import pytest

from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    HoldingRow,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import (
    MUST_CARRY_ISIN,
    FillCandidate,
    IsinGap,
    IsinGapReason,
    OverrideEntry,
    ReferenceFields,
    group_gaps,
    holding_gaps,
    match_text,
    transaction_gaps,
)
from tests.support.importing import holding, transaction


def gap(row: int, **changes: object) -> IsinGap:
    values: dict[str, object] = {
        "row": row,
        "reason": IsinGapReason.MISSING_ISIN,
        "name": f"Synthetic Holding {row}",
        "ticker": None,
        "currency": "USD",
    }
    values.update(changes)
    return IsinGap(**values)  # type: ignore[arg-type]


def test_the_types_that_must_carry_an_isin_are_the_five_of_brd_07() -> None:
    assert MUST_CARRY_ISIN == {
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.DIVIDEND,
        TransactionType.SPLIT,
        TransactionType.CORPORATE_ACTION,
    }


def test_the_reasons_are_named_as_in_the_contract() -> None:
    assert [r.value for r in IsinGapReason] == [
        "missing_isin",
        "invalid_isin",
        "ambiguous_isin",
        "conflicting_overrides",
    ]


def test_a_gap_defaults_to_a_known_market_and_no_type() -> None:
    found = gap(3)

    assert found.market_known is True
    assert found.type is None


@pytest.mark.parametrize("row", [0, -1])
def test_a_gap_needs_a_row_from_one(row: int) -> None:
    with pytest.raises(ValueError, match="row"):
        gap(row)


def test_an_ambiguous_isin_is_only_for_a_holding() -> None:
    with pytest.raises(ValueError, match="type"):
        gap(2, reason=IsinGapReason.AMBIGUOUS_ISIN, fits=2, type=TransactionType.BUY)


def test_the_number_of_isins_that_fit_is_for_an_ambiguous_isin_only() -> None:
    found = gap(2, reason=IsinGapReason.AMBIGUOUS_ISIN, fits=3)
    assert found.fits == 3
    assert gap(2).fits == 0
    with pytest.raises(ValueError, match="fits"):
        gap(2, reason=IsinGapReason.AMBIGUOUS_ISIN)
    with pytest.raises(ValueError, match="fits"):
        gap(2, reason=IsinGapReason.AMBIGUOUS_ISIN, fits=1)
    with pytest.raises(ValueError, match="fits"):
        gap(2, fits=2)


def test_a_transaction_gap_carries_a_type_that_must_carry_an_isin() -> None:
    assert gap(2, type=TransactionType.BUY).type is TransactionType.BUY
    with pytest.raises(ValueError, match="type"):
        gap(2, type=TransactionType.INTEREST)


def test_a_fill_candidate_has_a_valid_isin() -> None:
    found = FillCandidate(
        name="Synthetic Tech Inc",
        ticker=None,
        isin="US0000000010",
        price_currency="USD",
    )

    assert found.isin == "US0000000010"
    with pytest.raises(ValueError, match="isin"):
        FillCandidate(
            name=None, ticker="SYNT", isin="US0000000011", price_currency="USD"
        )
    with pytest.raises(ValueError, match="isin"):
        FillCandidate(name=None, ticker="SYNT", isin="", price_currency="USD")


def test_rows_with_the_same_name_ticker_and_currency_are_one_group_with_a_count() -> (
    None
):
    gaps = [
        gap(4, name="Synthetic Fund", currency="EUR"),
        gap(7, name="  synthetic   FUND ", currency="EUR"),
        gap(9, name="Synthetic Fund", currency="DKK"),
    ]

    groups = group_gaps(gaps)

    assert [(g.name, g.currency, g.rows) for g in groups] == [
        ("Synthetic Fund", "EUR", 2),
        ("Synthetic Fund", "DKK", 1),
    ]


def test_groups_are_in_the_order_of_their_first_row() -> None:
    gaps = [
        gap(9, name="Synthetic B"),
        gap(2, name="Synthetic A"),
        gap(5, name="Synthetic B"),
    ]

    assert [g.name for g in group_gaps(gaps)] == ["Synthetic B", "Synthetic A"]


def test_a_ticker_tells_instruments_apart_even_with_one_name() -> None:
    gaps = [
        gap(2, name="Synthetic Motors", ticker="SYNA"),
        gap(3, name="Synthetic Motors", ticker="SYNB"),
    ]

    assert [g.ticker for g in group_gaps(gaps)] == ["SYNA", "SYNB"]


def test_a_group_keeps_the_first_row_text_and_reason_and_lists_types_once() -> None:
    gaps = [
        gap(
            3,
            name=None,
            ticker="SYNSP",
            currency=None,
            reason=IsinGapReason.INVALID_ISIN,
            type=TransactionType.CORPORATE_ACTION,
        ),
        gap(
            4,
            name=None,
            ticker="synsp",
            currency=None,
            type=TransactionType.DIVIDEND,
        ),
        gap(
            6,
            name=None,
            ticker="SYNSP",
            currency=None,
            type=TransactionType.CORPORATE_ACTION,
        ),
    ]

    (group,) = group_gaps(gaps)

    assert (group.name, group.ticker, group.currency) == (None, "SYNSP", None)
    assert group.reason is IsinGapReason.INVALID_ISIN
    assert group.rows == 3
    assert group.types == (TransactionType.CORPORATE_ACTION, TransactionType.DIVIDEND)


def test_a_group_keeps_the_number_of_isins_that_fit() -> None:
    (group,) = group_gaps(
        [gap(2, reason=IsinGapReason.AMBIGUOUS_ISIN, fits=2, name="Synthetic Tech Inc")]
    )

    assert group.fits == 2


def test_a_group_has_an_unknown_market_when_any_row_has_one() -> None:
    gaps = [
        gap(2, name="Synthetic Tech Inc", market_known=True),
        gap(3, name="Synthetic Tech Inc", market_known=False),
    ]

    (group,) = group_gaps(gaps)

    assert group.market_known is False


def test_no_gaps_make_no_groups() -> None:
    assert group_gaps([]) == ()


# transaction_gaps (spec 011, User Story 2)

CASH = [
    TransactionType.INTEREST,
    TransactionType.DEPOSIT,
    TransactionType.WITHDRAWAL,
    TransactionType.FEE,
    TransactionType.TAX_WITHHELD,
    TransactionType.TRANSFER_IN,
    TransactionType.TRANSFER_OUT,
    TransactionType.UNCLASSIFIED,
]
MUST = sorted(MUST_CARRY_ISIN, key=str)


def by_name(name: str, **changes: object) -> OverrideEntry:
    return OverrideEntry(position=1, match_on="name", match=match_text(name), **changes)  # type: ignore[arg-type]


def by_ticker(ticker: str, **changes: object) -> OverrideEntry:
    return OverrideEntry(
        position=2,
        match_on="ticker",
        match=match_text(ticker),
        **changes,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("kind", MUST)
def test_each_type_that_must_carry_an_isin_blocks_without_one(
    kind: TransactionType,
) -> None:
    row = transaction(5, type=kind, name="Synthetic Tech Inc", ticker="SYNT")

    (found,) = transaction_gaps([row], ())

    assert found == IsinGap(
        row=5,
        reason=IsinGapReason.MISSING_ISIN,
        name="Synthetic Tech Inc",
        ticker="SYNT",
        currency=None,
        type=kind,
    )


@pytest.mark.parametrize("kind", CASH)
@pytest.mark.parametrize(
    "texts", [{}, {"ticker": "SYNT", "name": "Synthetic Tech Inc"}]
)
def test_every_other_type_never_blocks_with_or_without_a_ticker_and_a_name(
    kind: TransactionType, texts: dict[str, str]
) -> None:
    assert transaction_gaps([transaction(2, type=kind, **texts)], ()) == ()


@pytest.mark.parametrize("kind", CASH)
def test_every_other_type_never_blocks_with_an_invalid_isin(
    kind: TransactionType,
) -> None:
    assert transaction_gaps([transaction(2, type=kind, isin="US0000000011")], ()) == ()


def test_a_buy_without_an_isin_blocks_and_with_a_valid_one_does_not() -> None:
    rows = [
        transaction(2, type=TransactionType.BUY, isin=None, name="A"),
        transaction(3, type=TransactionType.BUY, isin="US0000000010", name="B"),
    ]

    assert [g.row for g in transaction_gaps(rows, ())] == [2]


def test_an_invalid_isin_is_a_gap_with_its_own_reason() -> None:
    row = transaction(4, type=TransactionType.SELL, isin="US0000000011", ticker="SYNT")

    (found,) = transaction_gaps([row], ())

    assert found.reason is IsinGapReason.INVALID_ISIN


def test_a_blank_isin_is_missing() -> None:
    row = transaction(4, type=TransactionType.SELL, isin="  ", ticker="SYNT")

    (found,) = transaction_gaps([row], ())

    assert found.reason is IsinGapReason.MISSING_ISIN


def test_the_currency_of_a_gap_is_the_price_currency_when_there_is_one() -> None:
    row = transaction(
        4,
        type=TransactionType.BUY,
        ticker="SYNT",
        price=Amount(Decimal("10"), "USD"),
    )

    (found,) = transaction_gaps([row], ())

    assert found.currency == "USD"


def test_an_override_by_ticker_with_an_isin_unblocks_the_spin_off() -> None:
    row = transaction(
        6, type=TransactionType.CORPORATE_ACTION, ticker="SYNSP", name=None
    )
    assert len(transaction_gaps([row], ())) == 1

    given = by_ticker("synsp", isin="US0000000036")

    assert transaction_gaps([row], (given,)) == ()


def test_an_override_by_name_matches_as_matching_text() -> None:
    row = transaction(6, type=TransactionType.DIVIDEND, name="  Synthetic   TECH Inc ")

    given = by_name("Synthetic Tech Inc", isin="US0000000010")

    assert transaction_gaps([row], (given,)) == ()


def test_an_override_without_an_isin_does_not_unblock() -> None:
    row = transaction(6, type=TransactionType.BUY, ticker="SYNSP")
    only_a_type = by_ticker("SYNSP", reference=ReferenceFields(type="stock"))
    only_an_exchange = by_ticker("SYNSP", exchange="XNYS")

    assert len(transaction_gaps([row], (only_a_type, only_an_exchange))) == 1


def test_an_override_for_another_name_or_ticker_does_not_unblock() -> None:
    row = transaction(
        6, type=TransactionType.BUY, ticker="SYNSP", name="Synthetic Spin"
    )
    others = (
        by_ticker("SYNS", isin="US0000000036"),
        by_name("Synthetic", isin="US0000000036"),
        # A name override never matches a ticker, and the other way round
        by_name("SYNSP", isin="US0000000036"),
        by_ticker("Synthetic Spin", isin="US0000000036"),
    )

    assert len(transaction_gaps([row], others)) == 1


def test_an_override_by_isin_does_not_unblock_a_row_without_one() -> None:
    row = transaction(6, type=TransactionType.BUY, ticker="SYNSP")
    entry = OverrideEntry(
        position=3, match_on="isin", match="US0000000036", isin="US0000000036"
    )

    assert len(transaction_gaps([row], (entry,))) == 1


def test_an_override_unblocks_an_invalid_isin_too() -> None:
    row = transaction(6, type=TransactionType.BUY, isin="US0000000011", ticker="SYNSP")

    assert transaction_gaps([row], (by_ticker("SYNSP", isin="US0000000036"),)) == ()


def test_the_decision_uses_the_canonical_type_only() -> None:
    # The broker's own wording is in `text`; it plays no part
    cash = transaction(2, type=TransactionType.INTEREST, text="Køb af aktier")
    buy = transaction(3, type=TransactionType.BUY, text="Depotrente", ticker="SYNT")

    assert [g.row for g in transaction_gaps([cash, buy], ())] == [3]


def test_gaps_are_in_row_order_of_the_file() -> None:
    rows = [
        transaction(9, type=TransactionType.BUY, ticker="B"),
        transaction(3, type=TransactionType.SELL, ticker="A"),
    ]

    assert [g.row for g in transaction_gaps(rows, ())] == [9, 3]


# holding_gaps (spec 011, User Story 1)

MARKETS = {"Synthetic Nasdaq": "XNAS", "Synthetic Copenhagen": "XCSE"}


def candidate(**changes: object) -> FillCandidate:
    values: dict[str, object] = {
        "name": "Synthetic Tech Inc",
        "ticker": None,
        "isin": "US0000000010",
        "price_currency": "USD",
    }
    values.update(changes)
    return FillCandidate(**values)  # type: ignore[arg-type]


def tech(row: int = 3, **changes: object) -> HoldingRow:
    values: dict[str, object] = {
        "name": "Synthetic Tech Inc",
        "currency": "USD",
        "exchange": "Synthetic Nasdaq",
    }
    values.update(changes)
    return holding(row, **values)


def test_a_holding_with_a_blank_isin_is_a_gap() -> None:
    (found,) = holding_gaps([tech(isin=None)], (), (), MARKETS)

    assert found == IsinGap(
        row=3,
        reason=IsinGapReason.MISSING_ISIN,
        name="Synthetic Tech Inc",
        ticker=None,
        currency="USD",
        market_known=True,
    )


def test_a_holding_with_a_check_digit_that_fails_is_an_invalid_isin() -> None:
    (found,) = holding_gaps([tech(isin="US0000000011")], (), (), MARKETS)

    assert found.reason is IsinGapReason.INVALID_ISIN


def test_a_holding_with_a_valid_isin_is_no_gap() -> None:
    assert holding_gaps([tech(isin="US0000000010")], (), (), MARKETS) == ()


def test_a_valid_isin_with_an_empty_or_unknown_market_is_no_gap() -> None:
    rows = [
        tech(2, isin="US0000000010", exchange=None),
        tech(3, isin="US0000000010", exchange="Unmapped Exchange"),
    ]

    assert holding_gaps(rows, (), (), MARKETS) == ()


@pytest.mark.parametrize(
    ("exchange", "known"),
    [
        ("Synthetic Nasdaq", True),
        ("  synthetic   NASDAQ ", True),  # matching text
        ("Unmapped Exchange", False),
        (None, False),
    ],
)
def test_the_market_is_known_when_its_text_is_in_the_mapping(
    exchange: str | None, known: bool
) -> None:
    (found,) = holding_gaps([tech(isin=None, exchange=exchange)], (), (), MARKETS)

    assert found.market_known is known


def test_a_candidate_in_the_rows_currency_fills_the_isin() -> None:
    assert holding_gaps([tech(isin=None)], (), (candidate(),), MARKETS) == ()


def test_a_candidate_fills_an_invalid_isin_too() -> None:
    assert holding_gaps([tech(isin="US0000000011")], (), (candidate(),), MARKETS) == ()


def test_a_candidate_with_the_ticker_of_the_row_fills_it() -> None:
    row = tech(isin=None, ticker="SYNT", name="Another Name")
    found = candidate(name=None, ticker="synt")

    assert holding_gaps([row], (), (found,), MARKETS) == ()


@pytest.mark.parametrize(
    "other",
    [
        {"price_currency": "EUR"},
        {"price_currency": None},
        {"name": "Synthetic Tech Corp"},
        {"name": None},
        # A name is never matched to a ticker
        {"name": None, "ticker": "Synthetic Tech Inc"},
    ],
)
def test_a_candidate_that_does_not_fit_leaves_the_gap(other: dict[str, object]) -> None:
    (found,) = holding_gaps([tech(isin=None)], (), (candidate(**other),), MARKETS)

    assert found.reason is IsinGapReason.MISSING_ISIN


def test_two_isins_that_fit_are_ambiguous() -> None:
    both = (candidate(), candidate(isin="US0000000036"))

    (found,) = holding_gaps([tech(isin=None)], (), both, MARKETS)

    assert found.reason is IsinGapReason.AMBIGUOUS_ISIN
    assert found.type is None
    assert found.fits == 2


def test_the_number_that_fit_counts_distinct_isins_that_fit_only() -> None:
    fitting = (
        candidate(),
        candidate(ticker="SYNT"),  # the same ISIN again
        candidate(isin="US0000000036"),
        candidate(isin="DK0000000019"),
        candidate(isin="IE0000000012", price_currency="EUR"),  # another currency
        candidate(isin="LU0000000041", name="Synthetic Other"),  # another name
    )

    (found,) = holding_gaps([tech(isin=None)], (), fitting, MARKETS)

    assert found.fits == 3


def test_the_same_isin_twice_is_not_ambiguous() -> None:
    twice = (candidate(), candidate(ticker="SYNT"))

    assert holding_gaps([tech(isin=None)], (), twice, MARKETS) == ()


def test_an_override_with_an_isin_closes_the_gap() -> None:
    given = by_name("Synthetic Tech Inc", isin="US0000000010")

    assert holding_gaps([tech(isin=None)], (given,), (), MARKETS) == ()


def test_an_override_wins_over_ambiguous_candidates() -> None:
    both = (candidate(), candidate(isin="US0000000036"))
    given = by_name("Synthetic Tech Inc", isin="US0000000010")

    assert holding_gaps([tech(isin=None)], (given,), both, MARKETS) == ()


def test_an_override_by_ticker_closes_the_gap() -> None:
    row = tech(isin=None, ticker="SYNT")

    assert (
        holding_gaps([row], (by_ticker("SYNT", isin="US0000000010"),), (), MARKETS)
        == ()
    )


def test_an_override_without_an_isin_leaves_the_gap() -> None:
    only_a_type = by_name("Synthetic Tech Inc", reference=ReferenceFields(type="stock"))

    (found,) = holding_gaps([tech(isin=None)], (only_a_type,), (), MARKETS)

    assert found.reason is IsinGapReason.MISSING_ISIN


def test_every_gap_of_the_file_is_listed_in_file_order() -> None:
    rows = [
        tech(2, isin=None, name="Synthetic A"),
        tech(3, isin="US0000000010", name="Synthetic B"),
        tech(4, isin="US0000000011", name="Synthetic C"),
        tech(5, isin=None, name="Synthetic D"),
    ]

    gaps = holding_gaps(rows, (), (), MARKETS)

    assert [(g.row, g.reason) for g in gaps] == [
        (2, IsinGapReason.MISSING_ISIN),
        (4, IsinGapReason.INVALID_ISIN),
        (5, IsinGapReason.MISSING_ISIN),
    ]


def test_a_file_without_rows_has_no_gaps() -> None:
    assert holding_gaps([], (), (), MARKETS) == ()


# Conflicting overrides (spec 011, REQ-002 and REQ-003)


def test_overrides_that_give_two_isins_make_a_transaction_gap() -> None:
    row = transaction(
        6, type=TransactionType.BUY, name="Synthetic Tech Inc", ticker="SYNT"
    )
    by_the_name = by_name("Synthetic Tech Inc", isin="US0000000010")
    by_the_ticker = by_ticker("SYNT", isin="US0000000036")

    (found,) = transaction_gaps([row], (by_the_name, by_the_ticker))

    assert (found.row, found.reason, found.type) == (
        6,
        IsinGapReason.CONFLICTING_OVERRIDES,
        TransactionType.BUY,
    )
    assert found.fits == 0


def test_overrides_that_agree_on_the_isin_still_close_a_transaction_gap() -> None:
    row = transaction(
        6, type=TransactionType.BUY, name="Synthetic Tech Inc", ticker="SYNT"
    )
    first = by_name("Synthetic Tech Inc", isin="US0000000010")
    second = by_ticker("SYNT", isin="US0000000010")

    assert transaction_gaps([row], (first, second)) == ()


def test_an_override_that_matches_another_row_is_no_conflict() -> None:
    row = transaction(6, type=TransactionType.BUY, name="Synthetic Tech Inc")
    other = by_ticker("OTHR", isin="US0000000036")
    mine = by_name("Synthetic Tech Inc", isin="US0000000010")

    assert transaction_gaps([row], (mine, other)) == ()


def test_overrides_that_give_two_isins_make_a_holding_gap_even_with_a_fill() -> None:
    row = tech(isin=None, ticker="SYNT")
    first = by_name("Synthetic Tech Inc", isin="US0000000010")
    second = by_ticker("SYNT", isin="US0000000036")

    (found,) = holding_gaps([row], (first, second), (candidate(),), MARKETS)

    assert (found.row, found.reason, found.fits) == (
        3,
        IsinGapReason.CONFLICTING_OVERRIDES,
        0,
    )


def test_overrides_that_agree_on_the_isin_still_close_a_holding_gap() -> None:
    row = tech(isin=None, ticker="SYNT")
    first = by_name("Synthetic Tech Inc", isin="US0000000010")
    second = by_ticker("SYNT", isin="US0000000010")

    assert holding_gaps([row], (first, second), (), MARKETS) == ()
