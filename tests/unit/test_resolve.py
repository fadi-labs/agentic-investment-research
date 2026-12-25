"""`resolve` with plain inputs (data-model.md, "Domain"; research R3).

Every ISIN, name and market text is made up. ISINs have valid check digits, those of the
spec's examples as in research R6: `DK0000000019` for `DK0000000001`, `US0000000010` for
`US0000000001` and so on.
"""

import random
from dataclasses import replace
from typing import Any

import pytest

from agentic_investment_research.domain.portfolio.instruments import (
    BenchmarkEntry,
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    ListedInstrument,
    Note,
    NoteKind,
    OverrideEntry,
    ReferenceFields,
    Resolution,
    ResolutionInputs,
    SleeveProblem,
    Source,
    TransactionRef,
    TransactionSource,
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


def tx(number: int = 1, **changes: Any) -> TransactionSource:
    values: dict[str, Any] = {
        "ref": TransactionRef(transaction_id=number),
        "broker": "nordnet",
        "account_id": 1,
        "type": "buy",
        "name": None,
        "isin": None,
        "ticker": None,
        "price_currency": None,
    }
    return TransactionSource(**{**values, **changes})


def inputs(*holdings: HoldingSource, **changes: Any) -> ResolutionInputs:
    values: dict[str, Any] = {
        "holdings": holdings,
        "markets": MARKETS,
        "research_markets": frozenset({"XCSE", "XNAS", "XPAR"}),
        "tracked_only_markets": frozenset({"XETR"}),
    }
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
    # Held, and no rule can tell its sleeve while its type is unknown
    assert (made.sleeve, made.sleeve_problem) == (None, SleeveProblem.MISSING_TYPE)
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


# User Story 2: the ISIN from the account's transactions

TECH = "US0000000010"
OTHER = "US0000000036"


def usd_row(**changes: Any) -> HoldingSource:
    values: dict[str, Any] = {
        "isin": None,
        "name": "Synthetic Tech Inc",
        "currency": "USD",
        "market_text": "Synthetic Nasdaq",
    }
    return row(**{**values, **changes})


def test_a_row_without_an_isin_takes_the_one_isin_of_its_transactions() -> None:
    found = tx(name="synthetic tech inc", isin=TECH, price_currency="USD")

    result = resolve(inputs(usd_row(), transactions=(found,)))

    link = link_of(result)
    assert link.identity == identity(TECH, "XNAS", "USD")
    assert link.isin_source is Source.TRANSACTIONS  # US2-AS1
    assert link.exchange_source is Source.MAPPING
    assert instrument_of(result, identity(TECH, "XNAS", "USD")).isin_source is (
        Source.TRANSACTIONS
    )


def test_a_row_takes_the_isin_of_the_transactions_with_its_ticker() -> None:
    found = tx(ticker="SYNT", isin=TECH, price_currency="USD")

    result = resolve(
        inputs(usd_row(name="Other", ticker="synt"), transactions=(found,))
    )

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")  # US2-AS2


def test_two_isins_leave_the_row_unresolved_as_ambiguous() -> None:
    two = (
        tx(1, name="Synthetic Tech Inc", isin=TECH, price_currency="USD"),
        tx(2, name="Synthetic Tech Inc", isin=OTHER, price_currency="USD"),
    )

    result = resolve(inputs(usd_row(), transactions=two))

    assert link_of(result).reason is Unresolved.AMBIGUOUS_ISIN  # US2-AS3
    assert [i for i in result.instruments if not i.is_past] == []


def test_no_fitting_transaction_leaves_the_row_missing_its_isin() -> None:
    elsewhere = (
        tx(1, name="Synthetic Tech Inc", isin=TECH, price_currency="EUR"),
        tx(2, name="Synthetic Tech Inc", isin=TECH, price_currency="USD", account_id=2),
        tx(3, name="Synthetic Tech Inc", isin="US0000000011", price_currency="USD"),
    )

    assert link_of(resolve(inputs(usd_row()))).reason is Unresolved.MISSING_ISIN
    result = resolve(inputs(usd_row(), transactions=elsewhere))
    assert link_of(result).reason is Unresolved.MISSING_ISIN  # US2-AS4


def test_a_name_and_a_ticker_with_two_isins_are_ambiguous() -> None:
    two = (
        tx(1, name="Synthetic Tech Inc", isin=TECH, price_currency="USD"),
        tx(2, ticker="SYNT", isin=OTHER, price_currency="USD"),
    )

    result = resolve(inputs(usd_row(ticker="SYNT"), transactions=two))

    assert link_of(result).reason is Unresolved.AMBIGUOUS_ISIN  # US2-AS5


def test_an_invalid_broker_isin_is_filled_and_still_noted() -> None:
    found = tx(name="Synthetic Tech Inc", isin=TECH, price_currency="USD")

    result = resolve(inputs(usd_row(isin="US0000000011"), transactions=(found,)))

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")
    assert [n.kind for n in result.notes] == [NoteKind.INVALID_ISIN]


def test_a_valid_broker_isin_is_never_replaced_by_the_fill() -> None:
    found = tx(name="Synthetic Tech Inc", isin=OTHER, price_currency="USD")

    result = resolve(inputs(usd_row(isin=TECH), transactions=(found,)))

    link = link_of(result)
    assert link.identity == identity(TECH, "XNAS", "USD")
    assert link.isin_source is Source.BROKER


def test_the_fill_is_found_only_by_matching_text() -> None:
    near = tx(name="Synthetic Tech", isin=TECH, price_currency="USD")

    result = resolve(inputs(usd_row(), transactions=(near,)))

    assert link_of(result).reason is Unresolved.MISSING_ISIN


def test_a_filled_row_still_needs_a_known_market() -> None:
    found = tx(name="Synthetic Tech Inc", isin=TECH, price_currency="USD")

    result = resolve(
        inputs(usd_row(market_text="Synthetic Paris"), transactions=(found,))
    )

    assert link_of(result).reason is Unresolved.UNKNOWN_MARKET
    # Only the past instrument that the transaction needs
    assert [i for i in result.instruments if not i.is_past] == []


def test_the_fill_does_not_depend_on_the_order_of_the_transactions() -> None:
    sources = (
        tx(1, name="Synthetic Tech Inc", isin=TECH, price_currency="USD"),
        tx(2, ticker="SYNT", isin=TECH, price_currency="USD"),
        tx(3, name="Synthetic Tech Inc", isin=TECH, price_currency="USD"),
    )
    expected = resolve(inputs(usd_row(ticker="SYNT"), transactions=sources))

    for seed in range(10):
        shuffled = list(sources)
        random.Random(seed).shuffle(shuffled)
        assert (
            resolve(inputs(usd_row(ticker="SYNT"), transactions=tuple(shuffled)))
            == expected
        )


# User Story 3: overrides


def override(position: int = 1, **changes: Any) -> OverrideEntry:
    values: dict[str, Any] = {
        "position": position,
        "match_on": "name",
        "match": "Synthetic Tech Inc",
    }
    return OverrideEntry(**{**values, **changes})


def notes_of(result: Resolution, kind: NoteKind) -> list[Note]:
    return [note for note in result.notes if note.kind is kind]


def test_an_override_fills_the_isin_and_the_exchange_of_a_row() -> None:
    fix = override(isin=TECH, exchange="XNAS")

    result = resolve(inputs(usd_row(market_text=None), overrides=(fix,)))

    link = link_of(result)
    assert link.identity == identity(TECH, "XNAS", "USD")  # US3-AS1
    assert (link.isin_source, link.exchange_source) == (
        Source.OVERRIDE,
        Source.OVERRIDE,
    )
    made = instrument_of(result, identity(TECH, "XNAS", "USD"))
    assert (made.isin_source, made.exchange_source) == (
        Source.OVERRIDE,
        Source.OVERRIDE,
    )
    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == []


def test_an_override_exchange_beats_the_mapping_and_fixes_an_unknown_market() -> None:
    fix = override(exchange="XPAR")

    known = resolve(inputs(usd_row(isin=TECH), overrides=(fix,)))
    unknown = resolve(
        inputs(usd_row(isin=TECH, market_text="Synthetic Madrid"), overrides=(fix,))
    )

    assert link_of(known).identity == identity(TECH, "XPAR", "USD")
    assert (link_of(known).isin_source, link_of(known).exchange_source) == (
        Source.BROKER,
        Source.OVERRIDE,
    )
    assert link_of(unknown).identity == identity(TECH, "XPAR", "USD")


def test_an_override_with_an_isin_fills_a_row_that_has_none_without_transactions() -> (
    None
):
    # Edge case: the override fills the ISIN, and the transactions are not searched
    elsewhere = tx(name="Synthetic Tech Inc", isin=OTHER, price_currency="USD")
    fix = override(isin=TECH)

    result = resolve(inputs(usd_row(), overrides=(fix,), transactions=(elsewhere,)))

    link = link_of(result)
    assert link.identity == identity(TECH, "XNAS", "USD")
    assert link.isin_source is Source.OVERRIDE
    assert link.exchange_source is Source.MAPPING


@pytest.mark.parametrize(
    ("match_on", "match", "changes"),
    [
        ("name", "  SYNTHETIC tech   inc ", {}),
        ("ticker", "synt", {"ticker": "SYNT"}),
        ("isin", BANK, {"name": "Synthetic Bank A/S", "isin": BANK}),
    ],
)
def test_an_override_matches_by_name_ticker_or_valid_isin(
    match_on: str, match: str, changes: dict[str, Any]
) -> None:
    fix = override(match_on=match_on, match=match, exchange="XETR")
    source = row(**{"name": "Synthetic Tech Inc", **changes})

    result = resolve(inputs(source, overrides=(fix,)))

    assert link_of(result).exchange_source is Source.OVERRIDE
    assert link_of(result).identity is not None
    assert link_of(result).identity.mic == "XETR"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "fix",
    [
        override(match="Synthetic Tech", exchange="XETR"),  # no partial match
        override(match_on="ticker", match="SYNT", exchange="XETR"),  # row has none
        override(match_on="isin", match=TECH, exchange="XETR"),  # another ISIN
    ],
)
def test_an_override_that_does_not_match_changes_nothing(fix: OverrideEntry) -> None:
    source = usd_row(isin=BANK, market_text="Synthetic Paris")
    plain = resolve(inputs(source))

    result = resolve(inputs(source, overrides=(fix,)))

    assert link_of(result) == link_of(plain)
    assert link_of(result).reason is Unresolved.UNKNOWN_MARKET
    assert result.instruments == plain.instruments
    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == [
        Note(kind=NoteKind.UNUSED_OVERRIDE, position=1)
    ]


def test_an_override_by_isin_does_not_match_an_invalid_broker_isin() -> None:
    fix = override(match_on="isin", match="US0000000011", exchange="XETR")
    source = usd_row(isin="US0000000011", market_text="Synthetic Nasdaq")

    result = resolve(inputs(source, overrides=(fix,)))

    assert link_of(result).reason is Unresolved.MISSING_ISIN
    assert [n.position for n in notes_of(result, NoteKind.UNUSED_OVERRIDE)] == [1]


def test_an_override_isin_beats_the_broker_isin_and_says_so() -> None:
    fix = override(isin=TECH, exchange="XNAS")
    source = usd_row(isin=OTHER)

    result = resolve(inputs(source, overrides=(fix,)))

    link = link_of(result)
    assert link.identity == identity(TECH, "XNAS", "USD")  # US3-AS3
    assert link.isin_source is Source.OVERRIDE
    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == [
        Note(kind=NoteKind.OVERRIDE_REPLACED_ISIN, source=source.ref)
    ]


def test_an_override_with_the_isin_the_broker_gave_replaces_nothing() -> None:
    fix = override(isin=TECH)

    result = resolve(inputs(usd_row(isin=TECH), overrides=(fix,)))

    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == []
    assert link_of(result).isin_source is Source.OVERRIDE


def test_an_override_for_an_invalid_broker_isin_records_the_replacement() -> None:
    fix = override(isin=TECH)
    source = usd_row(isin="US0000000011")

    result = resolve(inputs(source, overrides=(fix,)))

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")
    # The invalid-ISIN note is not shown: the override fixed it. The replacement is
    assert notes_of(result, NoteKind.INVALID_ISIN) == []
    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == [
        Note(kind=NoteKind.OVERRIDE_REPLACED_ISIN, source=source.ref)
    ]


def test_an_override_for_an_invalid_transaction_isin_records_the_replacement() -> None:
    fix = override(match_on="ticker", match="SYNT", isin=TECH, exchange="XNAS")
    found = tx(ticker="SYNT", isin="US0000000011", price_currency="USD")

    result = resolve(inputs(transactions=(found,), overrides=(fix,)))

    assert notes_of(result, NoteKind.INVALID_ISIN) == []
    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == [
        Note(kind=NoteKind.OVERRIDE_REPLACED_ISIN, source=found.ref)
    ]


def test_an_override_for_a_row_without_a_broker_isin_replaces_nothing() -> None:
    fix = override(isin=TECH)

    result = resolve(inputs(usd_row(isin=None), overrides=(fix,)))

    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == []


def test_an_override_applies_to_the_rows_of_every_account_and_broker() -> None:
    a = usd_row(number=2, account_id=1)
    b = usd_row(number=3, account_id=2, snapshot=2)
    c = usd_row(
        number=4, account_id=3, broker="examplebroker", market_text="Synthetic Paris"
    )
    fix = override(isin=TECH, exchange="XNAS")

    result = resolve(inputs(a, b, c, overrides=(fix,)))

    assert {link.identity for link in result.links} == {identity(TECH, "XNAS", "USD")}
    assert len(result.links) == 3


def test_two_overrides_that_set_different_isins_conflict() -> None:
    first = override(1, isin=TECH)
    second = override(2, match_on="ticker", match="SYNT", isin=OTHER)

    result = resolve(inputs(usd_row(ticker="SYNT"), overrides=(first, second)))

    link = link_of(result)
    assert link.reason is Unresolved.CONFLICTING_OVERRIDES
    assert link.identity is None
    assert result.instruments == ()


def test_two_overrides_that_set_different_exchanges_conflict() -> None:
    first = override(1, exchange="XNAS")
    second = override(2, match_on="ticker", match="SYNT", exchange="XETR")

    result = resolve(
        inputs(usd_row(isin=TECH, ticker="SYNT"), overrides=(first, second))
    )

    assert link_of(result).reason is Unresolved.CONFLICTING_OVERRIDES


def test_two_overrides_that_agree_or_set_different_fields_do_not_conflict() -> None:
    first = override(1, isin=TECH, exchange="XNAS")
    second = override(2, match_on="ticker", match="SYNT", isin=TECH)
    third = override(3, match_on="ticker", match="SYNT", exchange="XNAS")

    result = resolve(inputs(usd_row(ticker="SYNT"), overrides=(first, second, third)))

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")


def test_the_order_of_the_overrides_does_not_matter() -> None:
    entries = (
        override(1, isin=TECH),
        override(2, match_on="ticker", match="SYNT", exchange="XNAS"),
        override(3, match_on="isin", match=TECH, exchange="XNAS"),
    )
    source = usd_row(ticker="SYNT", isin=TECH)
    expected = resolve(inputs(source, overrides=entries))

    for seed in range(10):
        shuffled = list(entries)
        random.Random(seed).shuffle(shuffled)
        assert resolve(inputs(source, overrides=tuple(shuffled))) == expected


def test_an_override_that_matches_nothing_is_unused_by_position() -> None:
    entries = (
        override(1, exchange="XNAS"),
        override(2, match="Synthetic Nothing Ltd", isin=OTHER),
        override(3, match_on="ticker", match="NOPE", exchange="XNAS"),
    )

    result = resolve(inputs(usd_row(isin=TECH), overrides=entries))

    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == [
        Note(kind=NoteKind.UNUSED_OVERRIDE, position=2),
        Note(kind=NoteKind.UNUSED_OVERRIDE, position=3),
    ]
    assert result.notes == tuple(result.notes)


def test_an_override_that_matches_only_a_transaction_is_used() -> None:
    entries = (override(1, match_on="ticker", match="SYNT", exchange="XNAS"),)
    found = tx(ticker="SYNT", isin=TECH, price_currency="USD", type="dividend")

    result = resolve(inputs(transactions=(found,), overrides=entries))

    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == []


def test_an_isin_override_for_an_instrument_that_exists_is_used() -> None:
    entries = (
        override(
            1, match_on="isin", match=BANK, reference=ReferenceFields(type="stock")
        ),
        override(
            2, match_on="isin", match=TECH, reference=ReferenceFields(type="stock")
        ),
    )

    result = resolve(inputs(row(), overrides=entries))

    assert [n.position for n in notes_of(result, NoteKind.UNUSED_OVERRIDE)] == [2]


def test_an_isin_override_that_matches_only_an_instrument_is_used() -> None:
    # No source has this ISIN: only the watchlist entry gives the instrument
    entry = listed(wanted=identity())
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(type="stock"))

    result = resolve(inputs(watchlist=(entry,), overrides=(fix,)))

    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == []


# Reference fields from overrides (research R8)


def reference_of(result: Resolution, wanted: Identity | None = None) -> ReferenceFields:
    return instrument_of(result, wanted or identity()).reference


def test_an_override_by_isin_sets_the_fields_of_every_instrument_with_that_isin() -> (
    None
):
    fix = override(
        match_on="isin",
        match=BANK,
        reference=ReferenceFields(
            type="etf", etf_kind="broad", sector="Diversified", country="IE"
        ),
    )
    xetra = identity(mic="XETR", currency="EUR")

    result = resolve(
        inputs(
            row(number=2),
            row(number=3, market_text="Synthetic Xetra", currency="EUR"),
            overrides=(fix,),
        )
    )

    expected = ReferenceFields(
        type="etf", etf_kind="broad", sector="Diversified", country="IE"
    )
    assert reference_of(result) == expected  # US3-AS2
    assert reference_of(result, xetra) == expected


def test_an_isin_override_that_sets_a_new_isin_gives_its_fields_to_the_new_one() -> (
    None
):
    new = "DK0000000027"
    fix = override(
        match_on="isin",
        match=BANK,
        isin=new,
        reference=ReferenceFields(type="stock", sector="Finance"),
    )

    result = resolve(inputs(row(), overrides=(fix,)))

    moved = instrument_of(result, identity(new))
    assert moved.reference == ReferenceFields(type="stock", sector="Finance")
    assert moved.sleeve_problem is not SleeveProblem.MISSING_TYPE
    assert notes_of(result, NoteKind.UNUSED_OVERRIDE) == []


def test_an_isin_override_with_a_new_isin_also_sets_an_instrument_with_the_old() -> (
    None
):
    new = "DK0000000027"
    fix = override(
        match_on="isin", match=BANK, isin=new, reference=ReferenceFields(type="stock")
    )
    old = listed(wanted=identity(BANK, "XSTO", "SEK"))

    result = resolve(inputs(row(), watchlist=(old,), overrides=(fix,)))

    assert reference_of(result, identity(new)).type == "stock"
    # It still matches the ISIN as written, wherever that ISIN is an instrument's
    assert reference_of(result, identity(BANK, "XSTO", "SEK")).type == "stock"


def test_a_more_specific_override_level_wins_field_by_field() -> None:
    by_isin = override(
        1,
        match_on="isin",
        match=BANK,
        reference=ReferenceFields(type="stock", sector="Finance"),
    )
    by_ticker = override(
        2,
        match_on="ticker",
        match="SYNB",
        reference=ReferenceFields(type="etf", sector="Banks", country="DK"),
    )
    by_name = override(
        3,
        match="Synthetic Bank A/S",
        reference=ReferenceFields(country="SE", tags=("bank",)),
    )

    result = resolve(
        inputs(row(ticker="SYNB"), overrides=(by_isin, by_ticker, by_name))
    )

    assert reference_of(result) == ReferenceFields(
        type="stock", sector="Finance", country="DK", tags=("bank",)
    )


def test_two_overrides_at_one_level_with_different_values_leave_the_field_empty() -> (
    None
):
    first = override(
        1, match_on="ticker", match="SYNB", reference=ReferenceFields(sector="A")
    )
    second = override(
        2,
        match_on="ticker",
        match="synb",
        reference=ReferenceFields(sector="B", country="DK"),
    )
    lower = override(3, reference=ReferenceFields(sector="C"))

    result = resolve(inputs(row(ticker="SYNB"), overrides=(first, second, lower)))

    # Not decided by the level below: that would pick a value the investor did not
    assert reference_of(result).sector is None
    assert reference_of(result).country == "DK"
    assert notes_of(result, NoteKind.CONFLICTING_REFERENCE) == [
        Note(
            kind=NoteKind.CONFLICTING_REFERENCE,
            identity=identity(),
            reference_field="sector",
            positions=(1, 2),
        )
    ]


def test_two_overrides_at_one_level_with_the_same_value_do_not_conflict() -> None:
    first = override(
        1, match_on="ticker", match="SYNB", reference=ReferenceFields(sector="A")
    )
    second = override(
        2,
        match_on="isin",
        match=BANK,
        reference=ReferenceFields(sector="A"),
    )

    result = resolve(inputs(row(ticker="SYNB"), overrides=(first, second)))

    assert reference_of(result).sector == "A"
    assert notes_of(result, NoteKind.CONFLICTING_REFERENCE) == []


def test_a_field_that_nothing_sets_stays_unknown() -> None:
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(sector="X"))

    result = resolve(inputs(row(), overrides=(fix,)))

    assert reference_of(result) == ReferenceFields(sector="X")
    assert reference_of(result).type is None


def test_an_override_that_changes_the_isin_moves_the_link_and_keeps_the_old() -> None:
    old = stored(identity(TECH, "XNAS", "USD"), 7, name="Synthetic Tech Inc")
    fix = override(isin=OTHER, exchange="XNAS")

    result = resolve(inputs(usd_row(isin=TECH), overrides=(fix,), stored=(old,)))

    assert link_of(result).identity == identity(OTHER, "XNAS", "USD")
    assert instrument_of(result, identity(TECH, "XNAS", "USD")).id == 7
    assert instrument_of(result, identity(OTHER, "XNAS", "USD")).id is None


def test_a_conflict_in_the_reasons_comes_before_any_other() -> None:
    first = override(1, isin=TECH)
    second = override(2, match_on="ticker", match="SYNT", isin=OTHER)

    result = resolve(
        inputs(
            usd_row(ticker="SYNT", market_text="Synthetic Madrid"),
            overrides=(first, second),
        )
    )

    assert link_of(result).reason is Unresolved.CONFLICTING_OVERRIDES


# User Story 4: watchlist entries and benchmarks


def listed(
    name: str = "Synthetic Watch Inc",
    wanted: Identity | None = None,
    ticker: str | None = None,
    **fields: Any,
) -> ListedInstrument:
    return ListedInstrument(
        name=name,
        ticker=ticker,
        identity=wanted or identity(TECH, "XNAS", "USD"),
        reference=ReferenceFields(**fields),
    )


def test_a_watchlist_entry_is_an_instrument_of_its_identity() -> None:
    entry = listed(wanted=identity("US0000000010", "XNYS", "USD"))

    result = resolve(inputs(watchlist=(entry,)))

    (made,) = result.instruments
    assert made.identity == identity("US0000000010", "XNYS", "USD")  # US4-AS1
    assert made.on_watchlist
    assert made.name == "Synthetic Watch Inc"
    assert (made.isin_source, made.exchange_source) == (
        Source.WATCHLIST,
        Source.WATCHLIST,
    )
    assert made.id is None
    assert result.links == ()
    assert result.held == frozenset()
    assert result.benchmarks == {}


def test_a_holding_and_a_watchlist_entry_with_one_identity_are_one_instrument() -> None:
    entry = listed(wanted=identity())
    old = stored(identity(), 7)

    result = resolve(inputs(row(), watchlist=(entry,), stored=(old,)))

    (made,) = result.instruments
    assert (made.id, made.on_watchlist) == (7, True)
    assert link_of(result).identity == identity()
    # The broker row gives the sources first, the watchlist the name
    assert (made.isin_source, made.exchange_source) == (Source.BROKER, Source.MAPPING)
    assert made.name == "Synthetic Watch Inc"
    assert result.held == {identity()}


def test_the_watchlist_entry_does_not_lend_its_exchange_to_a_holding() -> None:
    entry = listed(wanted=identity(BANK, "XNAS", "DKK"))

    result = resolve(inputs(row(), watchlist=(entry,)))

    assert [i.identity for i in result.instruments] == [
        identity(),
        identity(BANK, "XNAS", "DKK"),
    ]
    assert link_of(result).identity == identity()
    assert [i.on_watchlist for i in result.instruments] == [False, True]


def test_a_watchlist_entry_has_its_reference_fields() -> None:
    entry = listed(type="etf", etf_kind="narrow", sector="Energy", country="IE")

    result = resolve(inputs(watchlist=(entry,)))

    assert result.instruments[0].reference == ReferenceFields(
        type="etf", etf_kind="narrow", sector="Energy", country="IE"
    )  # US4-AS2


def test_a_benchmark_is_an_instrument_and_the_benchmark_of_its_market() -> None:
    entry = BenchmarkEntry(
        market="XCSE",
        instrument=listed(
            "Synthetic Denmark Index ETF", identity("DK0000000035", "XCSE", "DKK")
        ),
    )

    result = resolve(inputs(benchmarks=(entry,)))

    (made,) = result.instruments
    assert made.identity == identity("DK0000000035", "XCSE", "DKK")  # US4-AS3
    assert result.benchmarks == {"XCSE": made.identity}
    assert (made.isin_source, made.exchange_source) == (
        Source.BENCHMARK,
        Source.BENCHMARK,
    )
    assert made.name == "Synthetic Denmark Index ETF"
    assert not made.on_watchlist


def test_no_benchmark_makes_no_instrument() -> None:
    result = resolve(inputs())  # a market with null has no entry at all

    assert result.instruments == ()
    assert result.benchmarks == {}


def test_a_benchmark_may_be_listed_on_another_exchange_than_its_market() -> None:
    entry = BenchmarkEntry(
        market="XNYS",
        instrument=listed(wanted=identity("IE0000000012", "XETR", "EUR")),
    )

    result = resolve(inputs(benchmarks=(entry,)))

    assert result.benchmarks == {"XNYS": identity("IE0000000012", "XETR", "EUR")}


def test_two_markets_may_share_one_benchmark_instrument() -> None:
    shared = listed(wanted=identity("IE0000000012", "XETR", "EUR"))
    entries = (
        BenchmarkEntry(market="XNAS", instrument=shared),
        BenchmarkEntry(market="XCSE", instrument=shared),
    )

    result = resolve(inputs(benchmarks=entries))

    assert len(result.instruments) == 1
    assert set(result.benchmarks) == {"XCSE", "XNAS"}


def test_a_benchmark_that_is_a_holding_is_one_instrument_with_the_holdings_sources() -> (
    None
):
    entry = BenchmarkEntry(market="XCSE", instrument=listed(wanted=identity()))

    result = resolve(inputs(row(), benchmarks=(entry,)))

    (made,) = result.instruments
    assert made.exchange_source is Source.MAPPING
    assert result.benchmarks == {"XCSE": identity()}


def test_an_instrument_on_a_tracked_only_market_is_marked() -> None:
    xetra = identity(ETF, "XETR", "EUR")

    result = resolve(
        inputs(watchlist=(listed(wanted=xetra), listed(wanted=identity())))
    )

    assert {i.identity: i.tracked_only for i in result.instruments} == {
        identity(): False,
        xetra: True,
    }  # US4-AS4


def test_the_tracked_only_mark_follows_the_settings_on_every_run() -> None:
    xetra = identity(ETF, "XETR", "EUR")
    old = stored(xetra, 7, tracked_only=True)

    moved = resolve(
        inputs(
            stored=(old,),
            research_markets=frozenset({"XETR"}),
            tracked_only_markets=frozenset(),
        )
    )
    back = resolve(inputs(stored=moved.instruments))

    assert moved.instruments[0].tracked_only is False
    assert moved.instruments[0].id == 7
    assert back.instruments[0].tracked_only is True


def test_the_watchlist_mark_follows_the_watchlist_on_every_run() -> None:
    old = stored(identity(), 7, on_watchlist=True)

    result = resolve(inputs(stored=(old,)))

    assert result.instruments[0].on_watchlist is False
    assert result.instruments[0].id == 7


def test_an_instrument_on_a_market_in_neither_list_is_noted() -> None:
    lse = identity("GB00SYNTH016", "XLON", "GBP")

    result = resolve(inputs(watchlist=(listed(wanted=lse), listed(wanted=identity()))))

    assert notes_of(result, NoteKind.UNLISTED_MARKET) == [
        Note(kind=NoteKind.UNLISTED_MARKET, identity=lse)
    ]  # US4-AS5


def test_a_past_instrument_is_never_noted_for_its_market_or_marked() -> None:
    past = stored(identity("DK0000000092", None), 8, name=None)

    result = resolve(inputs(stored=(past,)))

    assert result.notes == ()
    assert result.instruments[0].tracked_only is False


def test_an_override_beats_the_watchlist_entry_field_by_field_and_is_noted() -> None:
    entry = listed(wanted=identity(), type="stock", sector="Finance", country="DK")
    fix = override(
        match_on="isin", match=BANK, reference=ReferenceFields(sector="Banks")
    )

    result = resolve(inputs(row(), watchlist=(entry,), overrides=(fix,)))

    assert reference_of(result) == ReferenceFields(
        type="stock", sector="Banks", country="DK"
    )
    assert notes_of(result, NoteKind.REFERENCE_DISAGREES) == [
        Note(
            kind=NoteKind.REFERENCE_DISAGREES,
            identity=identity(),
            reference_field="sector",
            sources=("isin override", "watchlist"),
        )
    ]


def test_a_benchmark_entry_beats_the_watchlist_entry_for_the_same_instrument() -> None:
    bench = BenchmarkEntry(
        market="XCSE", instrument=listed(wanted=identity(), sector="Index")
    )
    watch = listed(wanted=identity(), sector="Other", country="DK")

    result = resolve(inputs(benchmarks=(bench,), watchlist=(watch,)))

    assert reference_of(result) == ReferenceFields(sector="Index", country="DK")
    assert [
        (n.reference_field, n.sources)
        for n in notes_of(result, NoteKind.REFERENCE_DISAGREES)
    ] == [("sector", ("benchmark", "watchlist"))]


def test_an_isin_override_and_a_name_override_that_differ_are_noted_with_both() -> None:
    by_isin = override(
        1, match_on="isin", match=BANK, reference=ReferenceFields(sector="Finance")
    )
    by_name = override(
        2, match="Synthetic Bank A/S", reference=ReferenceFields(sector="Banks")
    )

    result = resolve(inputs(row(), overrides=(by_isin, by_name)))

    assert reference_of(result).sector == "Finance"
    assert [
        (n.reference_field, n.sources)
        for n in notes_of(result, NoteKind.REFERENCE_DISAGREES)
    ] == [("sector", ("isin override", "name override"))]


def test_sources_that_agree_on_a_field_are_not_noted() -> None:
    watch = listed(wanted=identity(), sector="Finance")
    fix = override(
        match_on="isin", match=BANK, reference=ReferenceFields(sector="Finance")
    )

    result = resolve(inputs(row(), watchlist=(watch,), overrides=(fix,)))

    assert notes_of(result, NoteKind.REFERENCE_DISAGREES) == []


def test_a_kind_from_the_watchlist_against_an_override_type_stock_is_dropped() -> None:
    watch = listed(wanted=identity(), type="etf", etf_kind="broad")
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(type="stock"))

    result = resolve(inputs(row(), watchlist=(watch,), overrides=(fix,)))

    assert reference_of(result) == ReferenceFields(type="stock")


def test_the_watchlist_tags_are_the_tags_of_the_instrument() -> None:
    watch = listed(wanted=identity(), tags=("ai", "energy"))

    result = resolve(inputs(watchlist=(watch,)))

    assert result.instruments[0].reference.tags == ("ai", "energy")


def test_watchlist_and_benchmarks_do_not_depend_on_their_order() -> None:
    entries = tuple(
        listed(f"Synthetic {n}", identity(isin, mic, cur), sector=str(n))
        for n, (isin, mic, cur) in enumerate(
            [(BANK, "XCSE", "DKK"), (ETF, "XETR", "EUR"), (TECH, "XNAS", "USD")]
        )
    )
    benches = tuple(
        BenchmarkEntry(market=m, instrument=entries[n])
        for n, m in enumerate(("XCSE", "XNAS", "XNYS"))
    )
    expected = resolve(inputs(watchlist=entries, benchmarks=benches))

    for seed in range(10):
        a, b = list(entries), list(benches)
        random.Random(seed).shuffle(a)
        random.Random(seed).shuffle(b)
        assert resolve(inputs(watchlist=tuple(a), benchmarks=tuple(b))) == expected


# User Story 5: transactions and past instruments

SOLD = "DK0000000092"


def link_of_tx(result: Resolution, number: int = 1) -> Link:
    ref = TransactionRef(transaction_id=number)
    (found,) = [link for link in result.links if link.source == ref]
    return found


def test_a_buy_links_to_the_instrument_of_the_holding_with_its_isin_and_currency() -> (
    None
):
    buy = tx(isin=BANK, price_currency="DKK")

    result = resolve(inputs(row(), transactions=(buy,)))

    link = link_of_tx(result)
    assert link.identity == identity()  # US5-AS1
    assert (link.isin_source, link.exchange_source) == (Source.BROKER, Source.LISTING)
    assert len(result.instruments) == 1
    assert result.held == {identity()}


def test_a_transaction_that_needs_no_instrument_is_not_linked_or_unresolved() -> None:
    deposit = tx(type="deposit")
    fee = tx(2, type="fee")

    result = resolve(inputs(transactions=(deposit, fee)))

    assert result.links == ()  # US5-AS2
    assert result.instruments == ()


@pytest.mark.parametrize(
    "kind", ["buy", "sell", "dividend", "split", "corporate_action"]
)
def test_the_types_that_need_an_instrument_are_unresolved_without_an_isin(
    kind: str,
) -> None:
    result = resolve(inputs(transactions=(tx(type=kind),)))

    assert link_of_tx(result).reason is Unresolved.MISSING_ISIN


@pytest.mark.parametrize(
    "changes", [{"isin": BANK}, {"ticker": "SYNB"}, {"name": "Synthetic Bank A/S"}]
)
def test_a_deposit_that_carries_an_isin_ticker_or_name_needs_an_instrument(
    changes: dict[str, Any],
) -> None:
    result = resolve(inputs(transactions=(tx(type="deposit", **changes),)))

    assert link_of_tx(result) is not None


def test_a_dividend_with_a_ticker_takes_its_isin_and_exchange_from_an_override() -> (
    None
):
    dividend = tx(type="dividend", ticker="SYNT", price_currency="USD")
    fix = override(1, match_on="ticker", match="synt", isin=TECH, exchange="XNAS")

    result = resolve(inputs(transactions=(dividend,), overrides=(fix,)))

    link = link_of_tx(result)
    assert link.identity == identity(TECH, "XNAS", "USD")  # US5-AS3
    assert (link.isin_source, link.exchange_source) == (
        Source.OVERRIDE,
        Source.OVERRIDE,
    )


def test_a_sale_without_a_listing_links_to_the_past_instrument() -> None:
    sale = tx(
        2, type="sell", isin=SOLD, price_currency="DKK", name="Synthetic Sold A/S"
    )
    older = tx(1, type="buy", isin=SOLD, price_currency="DKK", name="Synthetic Sold")
    past = identity(SOLD, None, "DKK")

    result = resolve(inputs(transactions=(sale, older)))

    assert link_of_tx(result, 1).identity == past  # US5-AS4
    assert link_of_tx(result, 2).identity == past
    link = link_of_tx(result)
    assert (link.isin_source, link.exchange_source) == (Source.BROKER, None)
    (made,) = result.instruments
    assert made.identity == past
    assert made.id is None
    assert made.name == "Synthetic Sold A/S"  # the newest transaction's name
    assert (made.isin_source, made.exchange_source) == (Source.BROKER, None)
    assert (made.tracked_only, made.sleeve, made.sleeve_problem) == (False, None, None)
    assert result.held == frozenset()
    assert [link.reason for link in result.links] == [None, None]


def test_a_past_instrument_without_a_name_is_named_by_a_ticker_if_any() -> None:
    sale = tx(1, type="sell", isin=SOLD, price_currency="DKK", ticker="SOLD")
    other = tx(2, type="sell", isin=ETF, price_currency="EUR")

    result = resolve(inputs(transactions=(sale, other)))

    assert [(i.name, i.ticker) for i in result.instruments] == [
        ("SOLD", "SOLD"),
        (None, None),
    ]


def test_two_listings_with_the_isin_and_currency_make_the_transaction_ambiguous() -> (
    None
):
    on_cse = row(number=2)
    on_xetra = row(number=3, market_text="Synthetic Xetra")  # also DKK
    buy = tx(isin=BANK, price_currency="DKK")

    result = resolve(inputs(on_cse, on_xetra, transactions=(buy,)))

    assert link_of_tx(result).reason is Unresolved.AMBIGUOUS_EXCHANGE  # US5-AS5
    assert len(result.instruments) == 2


def test_a_stored_listing_stays_known_after_its_watchlist_entry_is_removed() -> None:
    # Run 1 linked the sale to the watchlist's listing; the entry is gone in run 2
    listing = identity(SOLD, "XCSE", "DKK")
    kept = stored(listing, 4, name="Synthetic Watch Inc")
    sale = tx(1, type="sell", isin=SOLD, price_currency="DKK")

    result = resolve(inputs(transactions=(sale,), stored=(kept,)))

    assert link_of_tx(result).identity == listing
    assert link_of_tx(result).exchange_source is Source.LISTING
    assert [i.identity for i in result.instruments] == [listing]  # no past instrument


def test_two_stored_listings_make_a_transaction_ambiguous() -> None:
    first = stored(identity(SOLD, "XCSE", "DKK"), 4)
    second = stored(identity(SOLD, "XSTO", "DKK"), 5)
    sale = tx(1, type="sell", isin=SOLD, price_currency="DKK")

    result = resolve(inputs(transactions=(sale,), stored=(first, second)))

    assert link_of_tx(result).reason is Unresolved.AMBIGUOUS_EXCHANGE


def test_an_override_chooses_between_two_listings() -> None:
    on_cse = row(number=2)
    on_xetra = row(number=3, market_text="Synthetic Xetra")
    buy = tx(isin=BANK, price_currency="DKK")
    fix = override(1, match_on="isin", match=BANK, exchange="XCSE")

    result = resolve(inputs(on_cse, on_xetra, transactions=(buy,), overrides=(fix,)))

    link = link_of_tx(result)
    assert link.identity == identity()
    assert link.exchange_source is Source.OVERRIDE


def test_a_watchlist_entry_and_a_benchmark_count_as_listings() -> None:
    watch = listed(wanted=identity(SOLD, "XCSE", "DKK"))
    bench = BenchmarkEntry(
        market="XCSE", instrument=listed(wanted=identity(ETF, "XETR", "EUR"))
    )
    sale = tx(1, isin=SOLD, price_currency="DKK")
    fund = tx(2, isin=ETF, price_currency="EUR")

    result = resolve(
        inputs(transactions=(sale, fund), watchlist=(watch,), benchmarks=(bench,))
    )

    assert link_of_tx(result, 1).identity == identity(SOLD, "XCSE", "DKK")
    assert link_of_tx(result, 2).identity == identity(ETF, "XETR", "EUR")
    assert link_of_tx(result, 1).exchange_source is Source.LISTING


def test_a_listing_in_another_currency_is_not_the_listing_of_the_transaction() -> None:
    held = row(isin=BANK, currency="EUR", market_text="Synthetic Xetra")
    buy = tx(isin=BANK, price_currency="DKK")

    result = resolve(inputs(held, transactions=(buy,)))

    assert link_of_tx(result).identity == identity(BANK, None, "DKK")


def test_a_missing_isin_is_unresolved_whatever_the_rest() -> None:
    no_isin = tx(1, name="Synthetic Bank A/S", price_currency="DKK")
    bad_isin = tx(2, isin="DK0000000018", price_currency="DKK")

    result = resolve(inputs(row(), transactions=(no_isin, bad_isin)))

    assert link_of_tx(result, 1).reason is Unresolved.MISSING_ISIN  # US5-AS9
    assert link_of_tx(result, 2).reason is Unresolved.MISSING_ISIN
    assert [n.kind for n in notes_of(result, NoteKind.INVALID_ISIN)] == [
        NoteKind.INVALID_ISIN
    ]
    assert len(result.instruments) == 1  # no past instrument without an ISIN


def test_an_invalid_isin_of_a_transaction_is_replaced_by_an_override() -> None:
    bad = tx(isin="DK0000000018", price_currency="DKK", ticker="SYNB")
    fix = override(1, match_on="ticker", match="SYNB", isin=BANK, exchange="XCSE")

    result = resolve(inputs(transactions=(bad,), overrides=(fix,)))

    assert link_of_tx(result).identity == identity()
    assert notes_of(result, NoteKind.INVALID_ISIN) == []
    assert [n.source for n in notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN)] == [
        bad.ref
    ]


def test_an_override_replacing_the_isin_of_a_transaction_is_noted() -> None:
    sale = tx(isin=SOLD, price_currency="DKK")
    fix = override(1, match_on="isin", match=SOLD, isin=BANK, exchange="XCSE")

    result = resolve(inputs(transactions=(sale,), overrides=(fix,)))

    assert link_of_tx(result).identity == identity()
    assert notes_of(result, NoteKind.OVERRIDE_REPLACED_ISIN) == [
        Note(
            kind=NoteKind.OVERRIDE_REPLACED_ISIN,
            source=TransactionRef(transaction_id=1),
        )
    ]


def test_conflicting_overrides_leave_a_transaction_unresolved() -> None:
    buy = tx(isin=BANK, ticker="SYNB", price_currency="DKK")
    first = override(1, match_on="isin", match=BANK, exchange="XCSE")
    second = override(2, match_on="ticker", match="SYNB", exchange="XETR")

    result = resolve(inputs(transactions=(buy,), overrides=(first, second)))

    assert link_of_tx(result).reason is Unresolved.CONFLICTING_OVERRIDES


# An override's currency (research R3, step 3): it fills a missing price currency


def spin_off(**changes: Any) -> TransactionSource:
    return tx(type="corporate_action", ticker="SYNSP", **changes)


def test_an_override_gives_the_currency_of_a_transaction_without_one() -> None:
    fix = override(
        match_on="ticker", match="SYNSP", isin=TECH, exchange="XNYS", currency="USD"
    )

    result = resolve(inputs(transactions=(spin_off(),), overrides=(fix,)))

    link = link_of_tx(result)
    assert link.identity == identity(TECH, "XNYS", "USD")
    assert (link.isin_source, link.exchange_source) == (
        Source.OVERRIDE,
        Source.OVERRIDE,
    )


def test_without_the_override_currency_the_transaction_has_a_missing_currency() -> None:
    fix = override(match_on="ticker", match="SYNSP", isin=TECH, exchange="XNYS")

    result = resolve(inputs(transactions=(spin_off(),), overrides=(fix,)))

    assert link_of_tx(result).reason is Unresolved.MISSING_CURRENCY


def test_a_price_currency_of_the_broker_wins_over_the_override_currency() -> None:
    fix = override(
        match_on="ticker", match="SYNSP", isin=TECH, exchange="XNYS", currency="EUR"
    )

    result = resolve(
        inputs(transactions=(spin_off(price_currency="USD"),), overrides=(fix,))
    )

    assert link_of_tx(result).identity == identity(TECH, "XNYS", "USD")


def test_a_price_currency_that_is_not_a_code_is_replaced_by_the_override() -> None:
    fix = override(
        match_on="ticker", match="SYNSP", isin=TECH, exchange="XNYS", currency="USD"
    )

    result = resolve(
        inputs(transactions=(spin_off(price_currency="usd"),), overrides=(fix,))
    )

    assert link_of_tx(result).identity == identity(TECH, "XNYS", "USD")


def test_the_override_currency_comes_before_the_one_a_listing_gives() -> None:
    eur = usd_row(currency="EUR", market_text="Synthetic Xetra", isin=TECH)
    fix = override(match_on="ticker", match="SYNSP", isin=TECH, currency="USD")

    result = resolve(inputs(eur, transactions=(spin_off(),), overrides=(fix,)))

    assert link_of_tx(result).identity == identity(TECH, None, "USD")


def test_an_override_currency_does_not_change_the_currency_of_a_holding() -> None:
    fix = override(currency="EUR")

    result = resolve(inputs(usd_row(isin=TECH), overrides=(fix,)))

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")


def test_holding_overrides_with_different_currencies_do_not_conflict() -> None:
    by_ticker = override(1, match_on="ticker", match="SYNT", currency="USD")
    by_isin = override(2, match_on="isin", match=TECH, currency="EUR")
    source = usd_row(isin=TECH, ticker="SYNT")

    result = resolve(inputs(source, overrides=(by_ticker, by_isin)))

    assert link_of(result).identity == identity(TECH, "XNAS", "USD")
    assert notes_of(result, NoteKind.CONFLICTING_OVERRIDES) == []
    assert result.notes == ()


def test_an_override_currency_is_a_known_currency_of_the_isin_for_other_transactions() -> (
    None
):
    fix = override(match_on="ticker", match="SYNSP", currency="USD")
    first = spin_off(isin=TECH)
    second = tx(2, type="dividend", isin=TECH)

    result = resolve(inputs(transactions=(first, second), overrides=(fix,)))

    assert link_of_tx(result, 1).identity == identity(TECH, None, "USD")
    assert link_of_tx(result, 2).identity == identity(TECH, None, "USD")


def test_overrides_with_different_currencies_conflict_when_one_is_needed() -> None:
    first = override(1, match_on="ticker", match="SYNSP", isin=TECH, currency="USD")
    second = override(2, match_on="isin", match=TECH, currency="EUR")
    item = spin_off(isin=TECH)

    result = resolve(inputs(transactions=(item,), overrides=(first, second)))

    assert link_of_tx(result).reason is Unresolved.CONFLICTING_OVERRIDES
    (note,) = notes_of(result, NoteKind.CONFLICTING_OVERRIDES)
    assert note.positions == (1, 2)


def test_overrides_with_different_currencies_do_not_conflict_when_not_needed() -> None:
    first = override(1, match_on="ticker", match="SYNSP", isin=TECH, currency="USD")
    second = override(2, match_on="isin", match=TECH, currency="EUR")
    item = spin_off(isin=TECH, price_currency="DKK")

    result = resolve(inputs(transactions=(item,), overrides=(first, second)))

    assert link_of_tx(result).identity == identity(TECH, None, "DKK")
    assert notes_of(result, NoteKind.CONFLICTING_OVERRIDES) == []


def test_overrides_with_the_same_currency_do_not_conflict() -> None:
    first = override(1, match_on="ticker", match="SYNSP", isin=TECH, currency="USD")
    second = override(2, match_on="isin", match=TECH, currency="USD")

    result = resolve(inputs(transactions=(spin_off(),), overrides=(first, second)))

    assert link_of_tx(result).identity == identity(TECH, None, "USD")


# The currency of a transaction without a price currency (research R3, step 3)


def test_a_transaction_without_a_price_currency_takes_the_one_listings_currency() -> (
    None
):
    dividend = tx(type="dividend", isin=BANK)  # as Nordnet writes a dividend

    result = resolve(inputs(row(), transactions=(dividend,)))

    link = link_of_tx(result)
    assert link.identity == identity()
    assert link.exchange_source is Source.LISTING


def test_the_currency_is_never_the_currency_of_the_amount() -> None:
    # A TransactionSource has no amount currency at all: nothing else can be read
    assert "amount_currency" not in TransactionSource.__dataclass_fields__
    assert "currency" not in TransactionSource.__dataclass_fields__


def test_no_listing_and_no_price_currency_is_a_missing_currency() -> None:
    dividend = tx(type="dividend", isin=BANK)

    result = resolve(inputs(transactions=(dividend,)))

    assert link_of_tx(result).reason is Unresolved.MISSING_CURRENCY
    assert result.instruments == ()


def test_listings_in_two_currencies_are_a_missing_currency() -> None:
    dkk = row(number=2)
    eur = row(number=3, market_text="Synthetic Xetra", currency="EUR")
    dividend = tx(type="dividend", isin=BANK)

    result = resolve(inputs(dkk, eur, transactions=(dividend,)))

    assert link_of_tx(result).reason is Unresolved.MISSING_CURRENCY


def test_a_past_instrument_gives_the_currency_of_a_transaction_without_one() -> None:
    past = stored(identity(SOLD, None, "DKK"), 8, name=None)
    dividend = tx(type="dividend", isin=SOLD)

    result = resolve(inputs(transactions=(dividend,), stored=(past,)))

    assert link_of_tx(result).identity == identity(SOLD, None, "DKK")
    assert [i.id for i in result.instruments] == [8]


def test_a_past_instrument_of_this_run_gives_a_currency_too() -> None:
    # The same answer as on a second run, when the past instrument is stored
    sale = tx(1, type="sell", isin=SOLD, price_currency="DKK")
    dividend = tx(2, type="dividend", isin=SOLD)
    first = resolve(inputs(transactions=(sale, dividend)))

    assert link_of_tx(first, 2).identity == identity(SOLD, None, "DKK")
    again = resolve(inputs(transactions=(sale, dividend), stored=first.instruments))
    assert again.links == first.links


def test_the_price_currency_beats_the_listing_currency() -> None:
    buy = tx(isin=BANK, price_currency="EUR")

    result = resolve(inputs(row(), transactions=(buy,)))

    assert link_of_tx(result).identity == identity(BANK, None, "EUR")


def test_a_price_currency_that_is_not_a_currency_is_a_missing_one() -> None:
    result = resolve(inputs(row(), transactions=(tx(isin=BANK, price_currency="kr"),)))

    assert link_of_tx(result).identity == identity()  # taken from the one listing


# Completing past instruments (research R5)


def test_an_override_with_an_exchange_completes_a_past_instrument_keeping_its_id() -> (
    None
):
    past = stored(identity(SOLD, None, "DKK"), 8, name="Synthetic Sold A/S")
    sale = tx(isin=SOLD, price_currency="DKK")
    fix = override(1, match_on="isin", match=SOLD, exchange="XCSE")

    result = resolve(inputs(transactions=(sale,), overrides=(fix,), stored=(past,)))

    full = identity(SOLD, "XCSE", "DKK")
    assert link_of_tx(result).identity == full  # US5-AS6
    (made,) = result.instruments
    assert (made.id, made.identity) == (8, full)
    assert made.exchange_source is Source.OVERRIDE
    assert made.name == "Synthetic Sold A/S"


def test_a_later_holding_completes_the_past_instrument_of_its_identity() -> None:
    past = stored(identity(BANK, None, "DKK"), 8, name=None)
    sale = tx(1, isin=BANK, price_currency="DKK")
    later = row(snapshot=4, number=2)

    result = resolve(inputs(later, transactions=(sale,), stored=(past,)))

    (made,) = result.instruments  # no second instrument
    assert (made.id, made.identity) == (8, identity())
    assert link_of_tx(result).identity == identity()
    assert link_of(result, snapshot=4).identity == identity()
    assert made.exchange_source is Source.MAPPING
    assert made.name == "Synthetic Bank A/S"


def test_a_watchlist_entry_completes_a_past_instrument_too() -> None:
    past = stored(identity(SOLD, None, "DKK"), 8, name=None)
    watch = listed(wanted=identity(SOLD, "XCSE", "DKK"))

    result = resolve(inputs(watchlist=(watch,), stored=(past,)))

    (made,) = result.instruments
    assert (made.id, made.identity.mic) == (8, "XCSE")


def test_a_completed_instrument_keeps_its_exchange_when_settings_change_again() -> None:
    done = stored(identity(SOLD, "XCSE", "DKK"), 8)
    sale = tx(isin=SOLD, price_currency="DKK")
    fix = override(1, match_on="isin", match=SOLD, exchange="XETR")

    result = resolve(inputs(transactions=(sale,), overrides=(fix,), stored=(done,)))

    # A different exchange is another instrument, as for any instrument (US5-AS7)
    assert {i.identity: i.id for i in result.instruments} == {
        identity(SOLD, "XCSE", "DKK"): 8,
        identity(SOLD, "XETR", "DKK"): None,
    }
    assert link_of_tx(result).identity == identity(SOLD, "XETR", "DKK")


def test_a_past_instrument_with_two_new_listings_stays_past() -> None:
    past = stored(identity(BANK, None, "DKK"), 8, name=None)
    on_cse = row(number=2)
    on_xetra = row(number=3, market_text="Synthetic Xetra")
    sale = tx(isin=BANK, price_currency="DKK")

    result = resolve(inputs(on_cse, on_xetra, transactions=(sale,), stored=(past,)))

    assert {i.identity: i.id for i in result.instruments} == {
        identity(BANK, None, "DKK"): 8,
        identity(): None,
        identity(mic="XETR"): None,
    }  # US5-AS8
    assert link_of_tx(result).reason is Unresolved.AMBIGUOUS_EXCHANGE


def test_a_listing_in_another_currency_leaves_the_past_instrument_as_it_was() -> None:
    past = stored(identity(BANK, None, "DKK"), 8, name=None)
    eur = row(isin=BANK, currency="EUR", market_text="Synthetic Xetra")
    sale = tx(isin=BANK, price_currency="DKK")

    result = resolve(inputs(eur, transactions=(sale,), stored=(past,)))

    assert {i.identity: i.id for i in result.instruments} == {
        identity(BANK, None, "DKK"): 8,
        identity(BANK, "XETR", "EUR"): None,
    }
    assert link_of_tx(result).identity == identity(BANK, None, "DKK")


def test_a_stored_past_instrument_that_nothing_needs_stays() -> None:
    past = stored(identity(SOLD, None, "DKK"), 8, name=None)

    result = resolve(inputs(stored=(past,)))

    assert result.instruments == (past,)


def test_a_past_instrument_is_never_held_marked_or_given_a_sleeve() -> None:
    sale = tx(isin=SOLD, price_currency="DKK")

    result = resolve(inputs(transactions=(sale,), sleeve_rules={"stock": "core_stock"}))

    (made,) = result.instruments
    assert made.is_past
    assert (made.tracked_only, made.sleeve, made.sleeve_problem) == (False, None, None)
    assert result.held == frozenset()


def test_a_second_run_on_its_own_result_changes_nothing() -> None:
    sources = {
        "transactions": (
            tx(1, type="sell", isin=SOLD, price_currency="DKK"),
            tx(2, type="dividend", isin=SOLD),
            tx(3, type="buy", isin=BANK, price_currency="DKK"),
            tx(4, type="dividend", isin=BANK),
            tx(5, type="buy", isin=ETF, price_currency="EUR"),
        ),
    }
    held = row()
    first = resolve(inputs(held, **sources))
    numbered = tuple(replace(i, id=20 + n) for n, i in enumerate(first.instruments))

    second = resolve(inputs(held, stored=numbered, **sources))

    assert second.instruments == numbered
    assert second.links == first.links
    assert second.notes == first.notes


def test_the_result_does_not_depend_on_the_order_of_the_transactions() -> None:
    items = [
        tx(1, type="sell", isin=SOLD, price_currency="DKK"),
        tx(2, type="dividend", isin=SOLD),
        tx(3, type="buy", isin=BANK, price_currency="DKK"),
        tx(4, type="dividend", isin=BANK),
        tx(5, type="dividend", isin=TECH),
        tx(6, type="buy", isin=TECH, price_currency="USD", ticker="SYNT"),
    ]
    held = row()
    expected = resolve(inputs(held, transactions=tuple(items)))

    for seed in range(15):
        shuffled = items[:]
        random.Random(seed).shuffle(shuffled)
        assert resolve(inputs(held, transactions=tuple(shuffled))) == expected


def test_transactions_of_several_accounts_share_one_instrument() -> None:
    a = tx(1, isin=SOLD, price_currency="DKK", account_id=1)
    b = tx(2, isin=SOLD, price_currency="DKK", account_id=2, broker="examplebroker")

    result = resolve(inputs(transactions=(a, b)))

    assert len(result.instruments) == 1
    assert link_of_tx(result, 1).identity == link_of_tx(result, 2).identity


# User Story 6: sleeves of held instruments

RULES = {"broad_etf": "core", "stock": "core_stock"}


def sleeve_of(result: Resolution, wanted: Identity | None = None) -> tuple[Any, Any]:
    found = instrument_of(result, wanted or identity())
    return found.sleeve, found.sleeve_problem


def test_a_held_instrument_gets_its_sleeve() -> None:
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(type="stock"))

    result = resolve(inputs(row(), overrides=(fix,), sleeve_rules=RULES))

    assert sleeve_of(result) == ("core_stock", None)  # US6-AS1


def test_a_held_instrument_without_a_type_is_listed_as_missing_a_type() -> None:
    result = resolve(inputs(row(), sleeve_rules=RULES))

    assert sleeve_of(result) == (None, SleeveProblem.MISSING_TYPE)


def test_an_isin_rule_gives_a_sleeve_to_an_instrument_of_unknown_type() -> None:
    result = resolve(inputs(row(), sleeve_rules={BANK: "opportunity"}))

    assert sleeve_of(result) == ("opportunity", None)  # US6-AS6


def test_the_tags_of_the_watchlist_entry_decide_the_sleeve() -> None:
    watch = listed(wanted=identity(), type="stock", tags=("ai", "energy"))

    result = resolve(
        inputs(
            row(),
            watchlist=(watch,),
            sleeve_rules={"ai": "opportunity", "energy": "core", "stock": "core_stock"},
        )
    )

    assert sleeve_of(result) == (None, SleeveProblem.CONFLICTING_SLEEVE_RULES)


def test_an_etf_without_a_kind_follows_the_narrow_etf_key() -> None:
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(type="etf"))

    plain = resolve(inputs(row(), overrides=(fix,), sleeve_rules=RULES))
    narrow = resolve(
        inputs(
            row(), overrides=(fix,), sleeve_rules={**RULES, "narrow_etf": "opportunity"}
        )
    )

    assert sleeve_of(plain) == (None, SleeveProblem.NO_SLEEVE_RULE)  # US6-AS5
    assert sleeve_of(narrow) == ("opportunity", None)


def test_only_a_held_instrument_gets_a_sleeve() -> None:
    old_only = row(snapshot=1, is_current=False)
    watch_only = listed(wanted=identity(TECH, "XNAS", "USD"), type="stock")
    sold = tx(isin=SOLD, price_currency="DKK")
    stock = override(
        match_on="isin", match=BANK, reference=ReferenceFields(type="stock")
    )

    result = resolve(
        inputs(
            old_only,
            watchlist=(watch_only,),
            transactions=(sold,),
            overrides=(stock,),
            sleeve_rules=RULES,
        )
    )

    assert {i.identity: (i.sleeve, i.sleeve_problem) for i in result.instruments} == {
        identity(): (None, None),
        identity(TECH, "XNAS", "USD"): (None, None),
        identity(SOLD, None, "DKK"): (None, None),
    }


def test_a_sleeve_is_cleared_when_the_instrument_is_no_longer_held() -> None:
    old = stored(identity(), 7, sleeve="core_stock")
    problem = stored(
        identity(ETF, "XETR", "EUR"), 8, sleeve_problem=SleeveProblem.MISSING_TYPE
    )

    result = resolve(inputs(stored=(old, problem), sleeve_rules=RULES))

    assert [(i.id, i.sleeve, i.sleeve_problem) for i in result.instruments] == [
        (7, None, None),
        (8, None, None),
    ]


def test_new_rules_change_the_sleeves_and_not_the_instruments_or_their_ids() -> None:
    fix = override(match_on="isin", match=BANK, reference=ReferenceFields(type="stock"))
    first = resolve(inputs(row(), overrides=(fix,), sleeve_rules=RULES))
    numbered = tuple(replace(i, id=5) for i in first.instruments)

    second = resolve(
        inputs(
            row(),
            overrides=(fix,),
            stored=numbered,
            sleeve_rules={"stock": "opportunity"},
        )
    )

    assert [(i.id, i.identity) for i in second.instruments] == [(5, identity())]
    assert sleeve_of(first) == ("core_stock", None)
    assert sleeve_of(second) == ("opportunity", None)  # US6-AS7
    assert second.links == first.links


def test_a_holding_in_the_current_snapshot_of_another_account_holds_it_too() -> None:
    old = row(snapshot=1, number=2, is_current=False)
    current = row(snapshot=2, number=2, account_id=2)

    result = resolve(inputs(old, current, sleeve_rules={BANK: "core"}))

    assert sleeve_of(result) == ("core", None)


def test_a_listing_named_by_an_override_for_one_transaction_counts_for_the_others() -> (
    None
):
    # Found by the property test: the override names the exchange of the transaction
    # without a price currency, whose currency comes from the other one
    past = stored(identity(ETF, None, "EUR"), 2, name=None)
    priced = tx(2, isin=ETF, price_currency="EUR")
    unpriced = tx(1, isin=TECH)
    fix = override(1, match_on="isin", match=TECH, isin=ETF, exchange="XCSE")

    result = resolve(
        inputs(transactions=(priced, unpriced), overrides=(fix,), stored=(past,))
    )

    full = identity(ETF, "XCSE", "EUR")
    assert link_of_tx(result, 1).identity == full
    assert link_of_tx(result, 2).identity == full
    assert [(i.id, i.identity) for i in result.instruments] == [(2, full)]


# Spec 037, research R10: the ticker comes from holdings, then transactions, then the
# watchlist entry, then the stored instrument

LISTED = identity("US0000000010", "XNYS", "USD")


@pytest.mark.parametrize(
    ("broker", "entry", "kept", "expected"),
    [
        ("BROKERT", "WATCHT", "STOREDT", "BROKERT"),
        (None, "WATCHT", "STOREDT", "WATCHT"),  # a changed watchlist ticker
        (None, "WATCHT", None, "WATCHT"),
        (None, None, "STOREDT", "STOREDT"),
        (None, None, None, None),
    ],
)
def test_a_ticker_comes_from_the_broker_then_the_watchlist_then_the_store(
    broker: str | None, entry: str | None, kept: str | None, expected: str | None
) -> None:
    holding = row(
        isin=LISTED.isin,
        currency="USD",
        ticker=broker,
        market_text="Synthetic New York",
    )

    result = resolve(
        inputs(
            holding,
            watchlist=(listed(wanted=LISTED, ticker=entry),),
            stored=(stored(LISTED, 7, ticker=kept),),
            markets={"nordnet": {"synthetic new york": "XNYS"}},
        )
    )

    assert link_of(result).identity == LISTED
    assert instrument_of(result, LISTED).ticker == expected
