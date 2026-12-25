"""`resolve` over generated sources (SC-002, REQ-002, REQ-017).

Any order of the same sources gives the same instruments and links; resolving again on
its own result changes nothing; and a stored instrument never changes its identity,
except that a past one gets its exchange once. Every value comes from a small pool of
made-up values, so that sources often meet: the same ISIN on two exchanges, the same
name in two accounts, an override that matches several rows.
"""

import random
from dataclasses import replace
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from agentic_investment_research.domain.portfolio.instruments import (
    BenchmarkEntry,
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    ListedInstrument,
    OverrideEntry,
    ReferenceFields,
    Resolution,
    ResolutionInputs,
    TransactionRef,
    TransactionSource,
    resolve,
)

ISINS = ["DK0000000019", "DK0000000027", "IE0000000012", "US0000000010"]
BAD_ISIN = "DK0000000018"  # a wrong check digit
NAMES = ["Synthetic Bank A/S", "Synthetic Tech Inc", "Synthetic World ETF"]
TICKERS = ["SYNB", "SYNT"]
CURRENCIES = ["DKK", "EUR", "USD"]
MICS = ["XCSE", "XETR", "XNAS"]
TEXTS = {
    "Synthetic Copenhagen": "XCSE",
    "Synthetic Xetra": "XETR",
    "Synthetic Nasdaq": "XNAS",
}
MARKETS = {"nordnet": TEXTS, "examplebroker": TEXTS}
PRICE_TYPES = ["buy", "sell", "dividend", "split", "deposit"]


@st.composite
def holdings(draw: st.DrawFn) -> tuple[HoldingSource, ...]:
    numbers = draw(st.lists(st.integers(1, 40), unique=True, max_size=8))
    return tuple(
        HoldingSource(
            ref=HoldingRef(snapshot_id=1 + n % 3, row_number=n),
            broker=draw(st.sampled_from(["nordnet", "examplebroker"])),
            account_id=draw(st.integers(1, 2)),
            name=draw(st.sampled_from(NAMES)),
            isin=draw(st.sampled_from([*ISINS, None, BAD_ISIN])),
            ticker=draw(st.sampled_from([*TICKERS, None])),
            market_text=draw(st.sampled_from([*TEXTS, "Synthetic Paris", None])),
            currency=draw(st.sampled_from(CURRENCIES)),
            is_current=draw(st.booleans()),
        )
        for n in numbers
    )


@st.composite
def transactions(draw: st.DrawFn) -> tuple[TransactionSource, ...]:
    numbers = draw(st.lists(st.integers(1, 40), unique=True, max_size=10))
    return tuple(
        TransactionSource(
            ref=TransactionRef(transaction_id=n),
            broker="nordnet",
            account_id=draw(st.integers(1, 2)),
            type=draw(st.sampled_from(PRICE_TYPES)),
            name=draw(st.sampled_from([*NAMES, None])),
            isin=draw(st.sampled_from([*ISINS, None, BAD_ISIN])),
            ticker=draw(st.sampled_from([*TICKERS, None])),
            price_currency=draw(st.sampled_from([*CURRENCIES, None, "kr"])),
        )
        for n in numbers
    )


@st.composite
def overrides(draw: st.DrawFn) -> tuple[OverrideEntry, ...]:
    count = draw(st.integers(0, 4))
    found = []
    for position in range(1, count + 1):
        match_on = draw(st.sampled_from(["name", "ticker", "isin"]))
        pool = {"name": NAMES, "ticker": TICKERS, "isin": ISINS}[match_on]
        type_ = draw(st.sampled_from([None, "stock", "etf"]))
        kind = (
            draw(st.sampled_from([None, "broad", "narrow"])) if type_ == "etf" else None
        )
        found.append(
            OverrideEntry(
                position=position,
                match_on=match_on,
                match=draw(st.sampled_from(pool)),
                isin=draw(st.sampled_from([None, *ISINS])),
                exchange=draw(st.sampled_from([None, *MICS])),
                currency=draw(st.sampled_from([None, None, *CURRENCIES])),
                reference=ReferenceFields(
                    type=type_,
                    etf_kind=kind,
                    sector=draw(st.sampled_from([None, "Finance", "Energy"])),
                    tags=draw(st.sampled_from([(), ("ai",), ("ai", "energy")])),
                ),
            )
        )
    return tuple(found)


@st.composite
def listed(draw: st.DrawFn) -> tuple[ListedInstrument, ...]:
    identities = draw(
        st.lists(
            st.builds(
                Identity,
                isin=st.sampled_from(ISINS),
                mic=st.sampled_from(MICS),
                currency=st.sampled_from(CURRENCIES),
            ),
            unique=True,
            max_size=3,
        )
    )
    return tuple(
        ListedInstrument(
            name=draw(st.sampled_from(NAMES)),
            identity=identity,
            reference=ReferenceFields(sector=draw(st.sampled_from([None, "Index"]))),
        )
        for identity in identities
    )


@st.composite
def sources(draw: st.DrawFn) -> dict[str, Any]:
    watch = draw(listed())
    bench = draw(listed())
    return {
        "holdings": draw(holdings()),
        "transactions": draw(transactions()),
        "overrides": draw(overrides()),
        "watchlist": watch,
        "benchmarks": tuple(
            BenchmarkEntry(market=f"X{n:03}", instrument=item)
            for n, item in enumerate(bench)
        ),
    }


def inputs(values: dict[str, Any], **changes: Any) -> ResolutionInputs:
    return ResolutionInputs(
        markets=MARKETS,
        research_markets=frozenset({"XCSE", "XNAS"}),
        tracked_only_markets=frozenset({"XETR"}),
        sleeve_rules={"stock": "core_stock", "broad_etf": "core"},
        **{**values, **changes},
    )


def numbered(result: Resolution, start: int = 1) -> tuple[Instrument, ...]:
    """The instruments as a store would hold them: a new one gets the next id."""
    top = max((i.id for i in result.instruments if i.id is not None), default=start - 1)
    return tuple(
        i if i.id is not None else replace(i, id=top + 1 + n)
        for n, i in enumerate(i for i in result.instruments if i.id is None)
    ) + tuple(i for i in result.instruments if i.id is not None)


def shuffled(values: dict[str, Any], seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    result = {}
    for key, items in values.items():
        mixed = list(items)
        rng.shuffle(mixed)
        result[key] = tuple(mixed)
    return result


@given(sources(), st.integers(0, 1000))
@settings(max_examples=150, deadline=None)
def test_any_order_of_the_same_sources_gives_the_same_resolution(
    values: dict[str, Any], seed: int
) -> None:
    assert resolve(inputs(shuffled(values, seed))) == resolve(inputs(values))


@given(sources(), sources(), st.integers(0, 1000))
@settings(max_examples=150, deadline=None)
def test_the_order_of_the_stored_instruments_does_not_matter_either(
    first: dict[str, Any], second: dict[str, Any], seed: int
) -> None:
    stored = numbered(resolve(inputs(first)))
    mixed = list(stored)
    random.Random(seed).shuffle(mixed)

    assert resolve(inputs(second, stored=tuple(mixed))) == resolve(
        inputs(second, stored=stored)
    )


@given(sources())
@settings(max_examples=150, deadline=None)
def test_resolving_on_its_own_result_changes_nothing(values: dict[str, Any]) -> None:
    first = resolve(inputs(values))
    stored = numbered(first)

    second = resolve(inputs(values, stored=stored))

    assert set(second.instruments) == set(stored)
    assert second.links == first.links
    assert second.notes == first.notes
    assert second.held == first.held
    assert second.benchmarks == first.benchmarks
    third = resolve(inputs(values, stored=second.instruments))
    assert third == second


@given(sources(), sources())
@settings(max_examples=200, deadline=None)
def test_a_stored_identity_never_changes_except_a_past_one_gets_its_exchange(
    before: dict[str, Any], after: dict[str, Any]
) -> None:
    stored = numbered(resolve(inputs(before)))

    result = resolve(inputs(after, stored=stored))

    ids = [i.id for i in result.instruments if i.id is not None]
    assert len(set(ids)) == len(ids)  # no id twice
    by_id = {i.id: i for i in result.instruments if i.id is not None}
    assert len({i.identity for i in result.instruments}) == len(result.instruments)
    for old in stored:
        now = by_id[old.id]  # none is dropped or merged
        if now.identity == old.identity:
            continue
        # Only a past instrument changes, once, to a listing of its own ISIN and
        # currency
        assert old.identity.is_past
        assert not now.identity.is_past
        assert (now.identity.isin, now.identity.currency) == (
            old.identity.isin,
            old.identity.currency,
        )


@given(sources())
@settings(max_examples=100, deadline=None)
def test_every_link_points_to_an_instrument_of_the_result_or_has_a_reason(
    values: dict[str, Any],
) -> None:
    result = resolve(inputs(values))

    identities = {i.identity for i in result.instruments}
    for link in result.links:
        assert (link.identity is None) != (link.reason is None)
        if link.identity is not None:
            assert link.identity in identities
    assert result.held <= identities
    assert all(not i.is_past for i in result.instruments if i.identity in result.held)
    for instrument in result.instruments:
        if instrument.is_past:
            assert (instrument.tracked_only, instrument.sleeve) == (False, None)
