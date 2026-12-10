"""`resolve` with plain inputs (data-model.md, "Domain"; research R3).

Every ISIN, name and market text is made up. ISINs have valid check digits, those of the
spec's examples as in research R6: `DK0000000019` for `DK0000000001`, `US0000000010` for
`US0000000001` and so on.
"""

import random
from dataclasses import replace
from typing import Any

import pytest

from agentic_investment_research.domain.instruments import (
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    Note,
    NoteKind,
    ReferenceFields,
    Resolution,
    ResolutionInputs,
    Source,
    Unresolved,
    resolve,
)

BANK = "DK0000000019"
ETF = "IE0000000012"
MARKETS = {
    "nordnet": {
        "Synthetic Copenhagen": "XCSE",
        "Synthetic Nasdaq": "XNAS",
        "Synthetic Xetra": "XETR",
    },
    "examplebroker": {"Synthetic Paris": "XPAR"},
}


def row(snapshot: int = 1, number: int = 2, **changes: Any) -> HoldingSource:
    values: dict[str, Any] = {
        "ref": HoldingRef(snapshot_id=snapshot, row_number=number),
        "broker": "nordnet",
        "account_id": 1,
        "name": "Synthetic Bank A/S",
        "isin": BANK,
        "ticker": None,
        "market_text": "Synthetic Copenhagen",
        "currency": "DKK",
        "is_current": True,
    }
    return HoldingSource(**{**values, **changes})


def inputs(*holdings: HoldingSource, **changes: Any) -> ResolutionInputs:
    values: dict[str, Any] = {"holdings": holdings, "markets": MARKETS}
    return ResolutionInputs(**{**values, **changes})


def identity(
    isin: str = BANK, mic: str | None = "XCSE", currency: str = "DKK"
) -> Identity:
    return Identity(isin=isin, mic=mic, currency=currency)


def link_of(result: Resolution, snapshot: int = 1, number: int = 2) -> Link:
    ref = HoldingRef(snapshot_id=snapshot, row_number=number)
    (found,) = [link for link in result.links if link.source == ref]
    return found


def instrument_of(result: Resolution, wanted: Identity) -> Instrument:
    (found,) = [i for i in result.instruments if i.identity == wanted]
    return found


def stored(wanted: Identity, key: int, **changes: Any) -> Instrument:
    values: dict[str, Any] = {
        "id": key,
        "identity": wanted,
        "name": "Synthetic Bank A/S",
        "ticker": None,
        "reference": ReferenceFields(),
        "isin_source": Source.BROKER,
        "exchange_source": None if wanted.is_past else Source.MAPPING,
        "tracked_only": False,
        "on_watchlist": False,
        "sleeve": None,
        "sleeve_problem": None,
    }
    return Instrument(**{**values, **changes})


# User Story 1


def test_a_holding_row_resolves_to_the_instrument_of_its_isin_market_and_currency() -> (
    None
):
    result = resolve(inputs(row()))

    link = link_of(result)
    assert link.identity == identity()
    assert link.reason is None
    assert (link.isin_source, link.exchange_source) == (Source.BROKER, Source.MAPPING)
    (made,) = result.instruments
    assert made.identity == identity()
    assert made.id is None
    assert made.name == "Synthetic Bank A/S"  # the broker's name is kept
    assert (made.isin_source, made.exchange_source) == (Source.BROKER, Source.MAPPING)
    assert made.reference == ReferenceFields()
    assert (made.sleeve, made.sleeve_problem) == (None, None)
    assert result.held == {identity()}
    assert result.notes == ()


def test_two_rows_with_the_same_identity_link_to_one_instrument() -> None:
    first = row(snapshot=1, number=2)
    second = row(snapshot=2, number=2, name="Synthetic Bank Other", account_id=2)
    third = row(
        snapshot=2, number=3, broker="nordnet", market_text="SYNTHETIC copenhagen "
    )

    result = resolve(inputs(first, second, third))

    assert len(result.instruments) == 1
    assert {link.identity for link in result.links} == {identity()}
    assert len(result.links) == 3


def test_the_same_isin_on_two_exchanges_is_two_instruments() -> None:
    cse = row(number=2)
    xetra = row(number=3, market_text="Synthetic Xetra", currency="EUR")

    result = resolve(inputs(cse, xetra))

    assert [i.identity for i in result.instruments] == [
        identity(),
        identity(mic="XETR", currency="EUR"),
    ]
    assert link_of(result, number=3).identity == identity(mic="XETR", currency="EUR")


def test_the_same_isin_and_exchange_in_two_currencies_is_two_instruments() -> None:
    result = resolve(inputs(row(number=2), row(number=3, currency="EUR")))

    assert len(result.instruments) == 2


def test_the_market_text_matches_as_matching_text() -> None:
    result = resolve(inputs(row(market_text="  synthetic   COPENHAGEN\t")))

    assert link_of(result).identity == identity()


def test_each_broker_has_its_own_market_map() -> None:
    nordnet = row(number=2, market_text="Synthetic Paris")
    example = row(number=3, broker="examplebroker", market_text="Synthetic Paris")

    result = resolve(inputs(nordnet, example))

    assert link_of(result, number=2).reason is Unresolved.UNKNOWN_MARKET
    assert link_of(result, number=3).identity == identity(mic="XPAR")


def test_resolving_again_changes_nothing_and_keeps_the_ids() -> None:
    first = resolve(inputs(row(number=2), row(number=3, market_text="Synthetic Xetra")))
    with_ids = tuple(replace(i, id=10 + n) for n, i in enumerate(first.instruments))

    second = resolve(
        inputs(
            row(number=2),
            row(number=3, market_text="Synthetic Xetra"),
            stored=with_ids,
        )
    )

    assert second.instruments == with_ids
    assert second.links == first.links
    assert second.held == first.held
    assert second.notes == first.notes
    again = resolve(
        inputs(
            row(number=2),
            row(number=3, market_text="Synthetic Xetra"),
            stored=second.instruments,
        )
    )
    assert again == second


def test_a_stored_instrument_keeps_its_id_when_a_new_row_links_to_it() -> None:
    old = stored(identity(), 7)

    result = resolve(inputs(row(snapshot=3, number=9), stored=(old,)))

    assert instrument_of(result, identity()).id == 7
    assert [i.id for i in result.instruments] == [7]


def test_a_new_instrument_next_to_a_stored_one_has_no_id_yet() -> None:
    old = stored(identity(), 7)

    result = resolve(
        inputs(
            row(number=3, isin=ETF, currency="EUR", market_text="Synthetic Xetra"),
            stored=(old,),
        )
    )

    assert {i.identity: i.id for i in result.instruments} == {
        identity(): 7,
        identity(ETF, "XETR", "EUR"): None,
    }


def test_a_stored_instrument_that_no_row_links_to_stays() -> None:
    old = stored(identity(), 7, ticker="SYNB")
    past = stored(
        identity("DK0000000092", None), 8, name=None, isin_source=Source.TRANSACTIONS
    )

    result = resolve(inputs(stored=(old, past)))

    assert result.instruments == (old, past)
    assert result.links == ()
    assert result.held == frozenset()


def test_a_row_with_an_unknown_market_is_unresolved_and_others_still_resolve() -> None:
    bad = row(number=2, market_text="Synthetic Paris")
    good = row(number=3)

    result = resolve(inputs(bad, good))

    unresolved = link_of(result, number=2)
    assert unresolved.reason is Unresolved.UNKNOWN_MARKET
    assert unresolved.identity is None
    assert (unresolved.isin_source, unresolved.exchange_source) == (None, None)
    assert link_of(result, number=3).identity == identity()
    assert [i.identity for i in result.instruments] == [identity()]


@pytest.mark.parametrize("text", [None, "", "   ", "\t"])
def test_a_row_without_a_market_is_missing_market(text: str | None) -> None:
    result = resolve(inputs(row(market_text=text)))

    assert link_of(result).reason is Unresolved.MISSING_MARKET
    assert result.instruments == ()


def test_a_broker_without_a_market_map_has_only_unknown_markets() -> None:
    result = resolve(inputs(row(broker="otherbroker"), markets={}))

    assert link_of(result).reason is Unresolved.UNKNOWN_MARKET


def test_a_row_with_a_wrong_check_digit_is_a_row_without_an_isin() -> None:
    result = resolve(inputs(row(isin="DK0000000018")))

    link = link_of(result)
    assert link.reason is Unresolved.MISSING_ISIN
    assert result.notes == (
        Note(
            kind=NoteKind.INVALID_ISIN, source=HoldingRef(snapshot_id=1, row_number=2)
        ),
    )
    assert result.instruments == ()


def test_a_row_without_an_isin_is_missing_isin_with_no_note() -> None:
    result = resolve(inputs(row(isin=None)))

    assert link_of(result).reason is Unresolved.MISSING_ISIN
    assert result.notes == ()


@pytest.mark.parametrize("isin", ["dk0000000019", " DK0000000019", "", "DK000000001"])
def test_a_text_that_is_not_an_isin_is_not_one(isin: str) -> None:
    result = resolve(inputs(row(isin=isin)))

    assert link_of(result).reason is Unresolved.MISSING_ISIN


def test_a_missing_isin_is_reported_before_a_market_problem() -> None:
    result = resolve(inputs(row(isin=None, market_text="Synthetic Paris")))

    assert link_of(result).reason is Unresolved.MISSING_ISIN


def test_an_older_snapshot_resolves_but_is_not_held() -> None:
    old = row(
        snapshot=1,
        number=2,
        is_current=False,
        isin=ETF,
        currency="EUR",
        market_text="Synthetic Xetra",
    )
    current = row(snapshot=2, number=2)

    result = resolve(inputs(old, current))

    assert link_of(result, snapshot=1).identity == identity(ETF, "XETR", "EUR")
    assert instrument_of(result, identity(ETF, "XETR", "EUR"))
    assert result.held == {identity()}


def test_an_instrument_is_held_when_any_current_row_links_to_it() -> None:
    old = row(snapshot=1, is_current=False)
    current = row(snapshot=2, number=7)

    assert resolve(inputs(old)).held == frozenset()
    assert resolve(inputs(old, current)).held == {identity()}


def test_the_name_and_ticker_come_from_the_newest_row() -> None:
    older = row(snapshot=1, name="Synthetic Bank Old", ticker="OLD", is_current=False)
    newer = row(snapshot=2, number=4, name="Synthetic Bank A/S", ticker="SYNB")
    newest_without_ticker = row(
        snapshot=3, number=1, name="Synthetic Bank New", ticker=None, is_current=False
    )

    result = resolve(inputs(older, newer, newest_without_ticker))

    (made,) = result.instruments
    # A row of the current snapshot comes before an older snapshot's, whatever its id
    assert made.name == "Synthetic Bank A/S"
    assert made.ticker == "SYNB"


def test_among_the_rows_of_current_snapshots_the_newest_id_decides() -> None:
    first = row(
        snapshot=1, number=2, name="Synthetic Bank First", ticker="ONE", account_id=1
    )
    second = row(
        snapshot=2, number=2, name="Synthetic Bank Second", ticker=None, account_id=2
    )

    (made,) = resolve(inputs(first, second)).instruments

    assert made.name == "Synthetic Bank Second"
    assert made.ticker == "ONE"  # the newest ticker that any row has


def test_the_sources_of_an_instrument_follow_its_links() -> None:
    result = resolve(inputs(row()))

    (made,) = result.instruments
    link = link_of(result)
    assert (made.isin_source, made.exchange_source) == (
        link.isin_source,
        link.exchange_source,
    )


def test_the_result_does_not_depend_on_the_order_of_the_rows() -> None:
    rows = [
        row(snapshot=1, number=2),
        row(
            snapshot=1,
            number=3,
            isin=ETF,
            currency="EUR",
            market_text="Synthetic Xetra",
        ),
        row(snapshot=2, number=2, is_current=False, market_text="Synthetic Paris"),
        row(snapshot=2, number=3, isin=None),
        row(
            snapshot=3,
            number=1,
            name="Synthetic Other",
            isin="US0000000010",
            currency="USD",
            market_text="Synthetic Nasdaq",
        ),
        row(snapshot=3, number=2, isin="DK0000000018"),
    ]
    expected = resolve(inputs(*rows))

    for seed in range(20):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        assert resolve(inputs(*shuffled)) == expected


def test_instruments_and_links_come_in_a_fixed_order() -> None:
    result = resolve(
        inputs(
            row(
                snapshot=2,
                number=1,
                isin=ETF,
                currency="EUR",
                market_text="Synthetic Xetra",
            ),
            row(snapshot=1, number=3),
            row(snapshot=1, number=2, market_text="Synthetic Paris"),
        )
    )

    assert [link.source for link in result.links] == [
        HoldingRef(snapshot_id=1, row_number=2),
        HoldingRef(snapshot_id=1, row_number=3),
        HoldingRef(snapshot_id=2, row_number=1),
    ]
    assert [i.identity.isin for i in result.instruments] == [BANK, ETF]


def test_resolution_never_reads_amounts_or_changes_its_inputs() -> None:
    held = row()
    before = replace(held)

    resolve(inputs(held))

    assert held == before


def test_no_row_gives_an_empty_resolution() -> None:
    result = resolve(inputs())

    assert result == Resolution(
        instruments=(), links=(), held=frozenset(), benchmarks={}, notes=()
    )
