"""`resolve_instruments` with an in-memory store (spec 010, research R2 and R13)."""

import json
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from agentic_investment_research.application.portfolio import instruments as use_case
from agentic_investment_research.application.portfolio.instruments import (
    InstrumentLine,
    ResolutionConfig,
    RunMarker,
    StatusFiles,
    WriteResult,
    inputs_hash,
    instrument_status,
    needs_resolution,
    resolve_instruments,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.instruments import (
    BenchmarkEntry,
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    ListedInstrument,
    OverrideEntry,
    ReferenceFields,
    Resolution,
    SleeveProblem,
    Source,
    TransactionRef,
    TransactionSource,
    Unresolved,
)
from agentic_investment_research.infrastructure.clock import FrozenClock

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
MARKETS = {"nordnet": {"synthetic copenhagen": "XCSE"}}


def holding(number: int, **changes: Any) -> HoldingSource:
    values: dict[str, Any] = {
        "ref": HoldingRef(snapshot_id=1, row_number=number),
        "broker": "nordnet",
        "account_id": 1,
        "name": "Synthetic Bank A/S",
        "isin": "DK0000000019",
        "ticker": None,
        "market_text": "Synthetic Copenhagen",
        "currency": "DKK",
        "is_current": True,
    }
    return HoldingSource(**{**values, **changes})


@dataclass
class MemoryStore:
    """Keeps what is written, and counts the writes."""

    holdings: tuple[HoldingSource, ...] = ()
    transaction_rows: tuple[TransactionSource, ...] = ()
    instrument_rows: tuple[Instrument, ...] = ()
    link_rows: tuple[Link, ...] = ()
    marker: RunMarker | None = None
    latest_import: int | None = None
    benchmark_rows: dict[str, Identity] = field(default_factory=dict)
    writes: list[Resolution] = field(default_factory=list)
    fail: bool = False

    def holding_sources(self) -> tuple[HoldingSource, ...]:
        return self.holdings

    def transaction_sources(self) -> tuple[TransactionSource, ...]:
        return self.transaction_rows

    def instruments(self) -> tuple[Instrument, ...]:
        return self.instrument_rows

    def links(self) -> tuple[Link, ...]:
        return self.link_rows

    def benchmarks(self) -> dict[str, Identity]:
        return self.benchmark_rows

    def run_marker(self) -> RunMarker | None:
        return self.marker

    def latest_import_file_id(self) -> int | None:
        return self.latest_import

    def write(self, resolution: Resolution, marker: RunMarker) -> WriteResult:
        if self.fail:
            raise RuntimeError("the database is gone")
        self.writes.append(resolution)
        known = {i.identity: i for i in self.instrument_rows}
        new = [i for i in resolution.instruments if i.identity not in known]
        numbered = tuple(
            replace(i, id=100 + n) if i.id is None else i
            for n, i in enumerate(resolution.instruments)
        )
        links_changed = len(set(resolution.links) - set(self.link_rows)) + len(
            set(self.link_rows) - set(resolution.links)
        )
        self.instrument_rows = numbered
        self.link_rows = resolution.links
        self.marker = marker
        benchmarks_changed = int(self.benchmark_rows != resolution.benchmarks)
        self.benchmark_rows = dict(resolution.benchmarks)
        return WriteResult(
            new_ids=tuple(100 + n for n, i in enumerate(new)),
            links_changed=links_changed,
            benchmarks_changed=benchmarks_changed,
        )


def test_the_first_run_adds_the_instruments_and_links() -> None:
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(3, isin="IE0000000012", market_text="Synthetic Paris"),
            holding(4, isin=None),
        )
    )

    summary = resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert (summary.in_use, summary.new, summary.completed) == (1, 1, 0)
    assert (summary.unresolved, summary.links_changed, summary.changed) == (2, 3, True)
    assert len(store.writes) == 1
    assert store.marker is not None
    assert store.marker.resolved_at == NOW
    assert len(store.link_rows) == 3


def test_a_second_run_changes_nothing() -> None:
    store = MemoryStore(
        holdings=(holding(2), holding(3, market_text="Synthetic Paris"))
    )
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert (summary.new, summary.completed, summary.links_changed) == (0, 0, 0)
    assert summary.changed is False
    assert (summary.in_use, summary.unresolved) == (1, 1)
    assert [i.id for i in store.instrument_rows] == [100]  # the id is kept


def test_only_the_current_snapshot_counts_as_unresolved() -> None:
    # One gap in three monthly snapshots, and a gap in a sold holding's old snapshot.
    old = {"is_current": False}
    store = MemoryStore(
        holdings=(
            holding(2, isin=None),
            holding(2, isin=None, ref=HoldingRef(snapshot_id=0, row_number=2), **old),
            holding(3, isin=None, ref=HoldingRef(snapshot_id=-1, row_number=3), **old),
            holding(4),
        )
    )

    summary = resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert summary.unresolved == 1
    assert summary.counts["instruments_unresolved"] == 1
    assert len(store.link_rows) == 4  # the old rows are still resolved and linked


def test_nothing_to_resolve_is_a_run_with_zero_counts() -> None:
    summary = resolve_instruments(MemoryStore(), FrozenClock(NOW), markets=MARKETS)

    assert summary.counts == {
        "instruments": 0,
        "instruments_new": 0,
        "instruments_completed": 0,
        "instruments_unresolved": 0,
        "links_changed": 0,
        "skipped": 0,
    }
    assert summary.changed is False


def test_the_markets_of_the_enabled_mappings_decide_the_exchange() -> None:
    store = MemoryStore(holdings=(holding(2),))

    resolve_instruments(
        store, FrozenClock(NOW), markets={"nordnet": {"synthetic copenhagen": "XCSE"}}
    )
    first = store.instrument_rows[0].identity
    other = MemoryStore(holdings=(holding(2),))
    resolve_instruments(
        other, FrozenClock(NOW), markets={"nordnet": {"synthetic copenhagen": "XETR"}}
    )

    assert (first.mic, other.instrument_rows[0].identity.mic) == ("XCSE", "XETR")


def test_a_failed_write_is_raised_and_nothing_is_logged_as_resolved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = MemoryStore(holdings=(holding(2),), fail=True)

    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    assert [r.msg for r in caplog.records] == []


def test_the_run_logs_one_event_with_counts_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    planted = [
        holding(
            2, name="Planted Name Ltd", ticker="PLNT", market_text="Planted Market"
        ),
        holding(3, name="Planted Bank", isin="DK0000000019"),
    ]
    store = MemoryStore(holdings=tuple(planted))

    with caplog.at_level(logging.INFO):
        resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    (record,) = [r for r in caplog.records if r.msg == "instruments_resolved"]
    counts = {
        name: getattr(record, name)
        for name in (
            "instruments",
            "instruments_new",
            "instruments_completed",
            "instruments_unresolved",
            "links_changed",
            "skipped",
        )
    }
    assert counts == {
        "instruments": 1,
        "instruments_new": 1,
        "instruments_completed": 0,
        "instruments_unresolved": 1,
        "links_changed": 2,
        "skipped": 0,
    }
    text = json.dumps({k: str(v) for k, v in record.__dict__.items() if k != "args"})
    for value in ("Planted", "PLNT", "DK0000000019", "Synthetic Copenhagen"):
        assert value not in text


# The settings that resolution reads


def settings_with(documented: dict[str, Any], **areas: Any) -> Settings:
    values = {**documented}
    for area, changes in areas.items():
        values[area] = {**values[area], **changes}
    return Settings.model_validate(values)


def test_the_shipped_defaults_give_an_empty_config(documented: dict[str, Any]) -> None:
    config = ResolutionConfig.from_settings(Settings.model_validate(documented))

    assert config.overrides == ()
    assert config.watchlist == ()
    assert config.benchmarks == ()
    assert config.research_markets == {"XCSE", "XNAS"}
    assert config.tracked_only_markets == {"XETR"}
    assert config.sleeve_rules == {"broad_etf": "core", "stock": "core_stock"}


def test_overrides_are_numbered_from_one_in_the_order_of_the_file(
    documented: dict[str, Any],
) -> None:
    settings = settings_with(
        documented,
        instrument_overrides={
            "instruments": [
                {
                    "match": {"name": "Synthetic Tech Inc"},
                    "isin": "US0000000010",
                    "exchange": "XNAS",
                    "currency": "USD",
                },
                {"match": {"ticker": "SYNB"}, "etf_kind": "broad", "tags": ["ai"]},
                {
                    "match": {"isin": "DK0000000019"},
                    "type": "stock",
                    "sector": "Finance",
                    "country": "DK",
                },
            ]
        },
    )

    first, second, third = ResolutionConfig.from_settings(settings).overrides

    assert first == OverrideEntry(
        position=1,
        match_on="name",
        match="Synthetic Tech Inc",
        isin="US0000000010",
        exchange="XNAS",
        currency="USD",
    )
    assert second.currency is None
    # A kind alone means an ETF
    assert (second.position, second.match_on, second.match) == (2, "ticker", "SYNB")
    assert second.reference == ReferenceFields(
        type="etf", etf_kind="broad", tags=("ai",)
    )
    assert (third.position, third.match_on, third.match) == (3, "isin", "DK0000000019")
    assert third.reference == ReferenceFields(
        type="stock", sector="Finance", country="DK"
    )


def test_watchlist_entries_and_benchmarks_become_listed_instruments(
    documented: dict[str, Any],
) -> None:
    watch = {
        "name": "Synthetic Watch Inc",
        "isin": "US0000000010",
        "exchange": "XNYS",
        "currency": "USD",
        "tags": ["ai"],
        "type": "etf",
        "etf_kind": "narrow",
        "ticker": "SYNW",
    }
    bench = {
        "name": "Synthetic Denmark Index ETF",
        "isin": "DK0000000035",
        "exchange": "XCSE",
        "currency": "DKK",
        "sector": "Index",
    }
    settings = settings_with(
        documented,
        watchlist={"instruments": [watch]},
        markets={
            **documented["markets"],
            "benchmark_per_market": {
                "XCSE": bench,
                "XNYS": None,
                "XNAS": None,
                "ARCX": None,
                "XASE": None,
            },
        },
    )

    config = ResolutionConfig.from_settings(settings)

    assert config.watchlist == (
        ListedInstrument(
            name="Synthetic Watch Inc",
            ticker="SYNW",
            identity=Identity(isin="US0000000010", mic="XNYS", currency="USD"),
            reference=ReferenceFields(type="etf", etf_kind="narrow", tags=("ai",)),
        ),
    )
    assert config.benchmarks == (
        BenchmarkEntry(
            market="XCSE",
            instrument=ListedInstrument(
                name="Synthetic Denmark Index ETF",
                identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
                reference=ReferenceFields(sector="Index"),
            ),
        ),
    )  # a market with null has no entry


def test_watchlist_entries_and_benchmarks_are_instruments_in_use() -> None:
    watch = ListedInstrument(
        name="Synthetic Watch Inc",
        identity=Identity(isin="US0000000010", mic="XNYS", currency="USD"),
    )
    bench = ListedInstrument(
        name="Synthetic Index ETF",
        identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
    )
    config = ResolutionConfig(
        watchlist=(watch,),
        benchmarks=(BenchmarkEntry(market="XCSE", instrument=bench),),
    )
    store = MemoryStore(holdings=(holding(2),))

    summary = resolve_instruments(
        store, FrozenClock(NOW), markets=MARKETS, config=config
    )

    assert (summary.in_use, summary.new) == (3, 3)
    assert store.benchmark_rows == {"XCSE": bench.identity}
    again = resolve_instruments(
        store, FrozenClock(LATER), markets=MARKETS, config=config
    )
    assert (again.in_use, again.new, again.changed) == (3, 0, False)


def test_a_benchmark_that_becomes_null_is_removed() -> None:
    bench = ListedInstrument(
        name="Synthetic Index ETF",
        identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
    )
    store = MemoryStore()
    config = ResolutionConfig(
        benchmarks=(BenchmarkEntry(market="XCSE", instrument=bench),)
    )
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS, config=config)

    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert store.benchmark_rows == {}
    assert summary.changed  # the benchmark row went
    # The instrument stays, unused: ids are never dropped
    assert [i.id for i in store.instrument_rows] == [100]
    assert summary.in_use == 0


# `status`: what is unresolved and how to fix it (User Story 7)

TECH = "US0000000010"
ETF = "IE0000000012"
STATUS_MARKETS = {
    "nordnet": {
        "synthetic copenhagen": "XCSE",
        "synthetic nasdaq": "XNAS",
        "synthetic xetra": "XETR",
    }
}


def tx(number: int, **changes: Any) -> TransactionSource:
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


FILES = StatusFiles(overrides="overrides.yaml", mappings_folder="maps")


def status_of(store: MemoryStore, config: ResolutionConfig | None = None) -> Any:
    return instrument_status(
        store,
        markets=STATUS_MARKETS,
        files=FILES,
        config=config or ResolutionConfig(research_markets=frozenset({"XCSE", "XNAS"})),
    )


def test_an_empty_database_has_no_instruments_yet() -> None:
    found = status_of(MemoryStore())

    assert found.empty is True  # US7-AS1
    assert found.unresolved == ()


def test_an_unresolved_holding_is_listed_with_an_override_to_copy() -> None:
    store = MemoryStore(
        holdings=(
            holding(
                2,
                isin=None,
                name="Synthetic Tech Inc",
                currency="USD",
                market_text="Synthetic Paris",
            ),
        )
    )

    (group,) = status_of(store).unresolved

    assert (group.broker, group.kind, group.name, group.currency) == (
        "nordnet",
        "holdings",
        "Synthetic Tech Inc",
        "USD",
    )
    assert group.reason is Unresolved.MISSING_ISIN  # US7-AS2
    assert (group.holding_rows, group.transactions) == (1, 0)
    # The market is not known, so the exchange is missing as well
    assert group.override == (
        "{match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}"
    )


def test_a_known_market_leaves_only_the_isin_to_fill_in() -> None:
    store = MemoryStore(
        holdings=(holding(2, isin=None, name="Synthetic Tech Inc"),)  # Copenhagen
    )

    (group,) = status_of(store).unresolved

    assert group.override == "{match: {name: Synthetic Tech Inc}, isin: <ISIN>}"


def test_an_unknown_market_is_listed_with_its_text_and_the_exchange_to_fill_in() -> (
    None
):
    store = MemoryStore(
        holdings=(
            holding(
                2, name="Synthetic Fund", currency="EUR", market_text="Synthetic Paris"
            ),
        )
    )

    (group,) = status_of(store).unresolved

    assert group.reason is Unresolved.UNKNOWN_MARKET
    assert group.market == "Synthetic Paris"
    assert group.override == "{match: {name: Synthetic Fund}, exchange: <MIC>}"


def test_one_instrument_in_a_holding_row_and_transactions_is_listed_once() -> None:
    twelve = tuple(
        tx(n, name="synthetic tech inc", price_currency="USD") for n in range(1, 13)
    )
    store = MemoryStore(
        holdings=(holding(2, isin=None, name="Synthetic Tech Inc", currency="USD"),),
        transaction_rows=twelve,
    )

    (group,) = status_of(store).unresolved

    assert (group.holding_rows, group.transactions) == (1, 12)  # US7-AS3
    assert group.kind == "holdings"
    assert group.name == "Synthetic Tech Inc"  # as the holding row wrote it


def test_a_group_of_transactions_only_is_listed_as_transactions_by_its_ticker() -> None:
    store = MemoryStore(
        transaction_rows=(
            tx(1, type="dividend", ticker="SYNSP"),
            tx(2, type="split", ticker="synsp"),
        )
    )

    (group,) = status_of(store).unresolved

    assert (group.kind, group.name, group.ticker) == ("transactions", None, "SYNSP")
    assert (group.holding_rows, group.transactions) == (0, 2)
    assert group.override == "{match: {ticker: SYNSP}, isin: <ISIN>, exchange: <MIC>}"


def test_a_transaction_without_a_currency_is_listed_with_an_override_to_copy() -> None:
    store = MemoryStore(transaction_rows=(tx(1, type="dividend", isin="DK0000000019"),))

    (group,) = status_of(store).unresolved

    assert group.reason is Unresolved.MISSING_CURRENCY
    assert group.override == "{match: {isin: DK0000000019}, currency: <CCY>}"
    assert group.hint is None


def test_the_currency_override_matches_on_the_ticker_and_asks_for_nothing_else() -> (
    None
):
    store = MemoryStore(
        transaction_rows=(tx(1, type="dividend", isin="US0000000010", ticker="SYNSP"),)
    )

    (group,) = status_of(store).unresolved

    assert group.override == "{match: {ticker: SYNSP}, currency: <CCY>}"


def test_an_override_with_a_currency_resolves_the_group_on_the_next_status() -> None:
    store = MemoryStore(
        transaction_rows=(tx(1, type="dividend", isin="US0000000010", ticker="SYNSP"),)
    )
    fix = OverrideEntry(position=1, match_on="ticker", match="SYNSP", currency="USD")

    found = status_of(store, ResolutionConfig(overrides=(fix,)))

    assert found.unresolved == ()
    assert found.unused_overrides == ()


def test_a_transaction_with_only_an_invalid_isin_has_a_hint_and_no_override() -> None:
    store = MemoryStore(
        transaction_rows=(tx(1, isin="DK0000000018", price_currency="DKK"),)
    )

    (group,) = status_of(store).unresolved

    assert group.override is None  # an override's ISIN must pass the check digit
    assert group.hint is not None
    assert "ISIN" in group.hint


def test_two_listings_make_a_transaction_ambiguous_and_name_the_isin_to_match() -> None:
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(3, market_text="Synthetic Xetra"),
        ),
        transaction_rows=(tx(1, isin="DK0000000019", price_currency="DKK"),),
    )

    (group,) = status_of(store).unresolved

    assert group.reason is Unresolved.AMBIGUOUS_EXCHANGE
    assert group.override == "{match: {isin: DK0000000019}, exchange: <MIC>}"


def test_rows_of_older_snapshots_are_not_listed() -> None:
    old = HoldingRef(snapshot_id=0, row_number=2)
    store = MemoryStore(
        holdings=(
            holding(2, isin=None, ref=old, is_current=False),
            holding(3),
        )
    )

    found = status_of(store)

    assert found.unresolved == ()


def test_a_broker_isin_that_is_not_valid_is_listed_once_per_name() -> None:
    store = MemoryStore(
        holdings=(
            holding(2, isin="DK0000000018", name="Synthetic Fund"),
            holding(
                3,
                isin="DK0000000018",
                name="synthetic fund",
                ref=HoldingRef(snapshot_id=2, row_number=3),
            ),
        )
    )

    found = status_of(store)

    (invalid,) = found.invalid_isins  # US1-AS6
    assert (invalid.broker, invalid.kind, invalid.name) == (
        "nordnet",
        "holdings",
        "Synthetic Fund",
    )
    assert len(found.unresolved) == 1


def test_held_instruments_without_a_type_or_a_sleeve_are_listed() -> None:
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(
                3,
                isin=ETF,
                name="Synthetic Theme ETF",
                market_text="Synthetic Xetra",
                currency="EUR",
            ),
        )
    )
    watch = ResolutionConfig(
        research_markets=frozenset({"XCSE"}),
        tracked_only_markets=frozenset({"XETR"}),
        watchlist=(
            ListedInstrument(
                name="Synthetic Theme ETF",
                identity=Identity(isin=ETF, mic="XETR", currency="EUR"),
                reference=ReferenceFields(type="etf"),
            ),
        ),
        sleeve_rules={"stock": "core_stock", "broad_etf": "core"},
    )

    found = status_of(store, watch)

    by_name = {gap.instrument.name: gap for gap in found.no_sleeve}
    bank = by_name["Synthetic Bank A/S"]
    assert bank.problem is SleeveProblem.MISSING_TYPE
    assert bank.override == "{match: {isin: DK0000000019}, type: <stock or etf>}"
    theme = by_name["Synthetic Theme ETF"]
    assert theme.problem is SleeveProblem.NO_SLEEVE_RULE
    assert theme.rule_key == "narrow_etf"
    assert theme.override is None
    # The ETF has no kind either
    (etf,) = found.etf_without_kind
    assert etf.instrument.name == "Synthetic Theme ETF"
    assert etf.override == "{match: {isin: IE0000000012}, etf_kind: <broad or narrow>}"


def test_an_etf_that_nothing_uses_any_more_is_not_listed_without_a_kind() -> None:
    watched = ResolutionConfig(
        research_markets=frozenset({"XETR"}),
        watchlist=(
            ListedInstrument(
                name="Synthetic Theme ETF",
                identity=Identity(isin=ETF, mic="XETR", currency="EUR"),
            ),
        ),
    )
    store = MemoryStore()
    resolve_instruments(store, FrozenClock(NOW), markets={}, config=watched)
    # The entry is removed, the instrument stays stored, and an override by ISIN still
    # makes it an ETF without a kind
    gone = OverrideEntry(
        position=1,
        match_on="isin",
        match=ETF,
        reference=ReferenceFields(type="etf"),
    )
    still = ResolutionConfig(research_markets=frozenset({"XETR"}), overrides=(gone,))

    listed = status_of(store, replace(watched, overrides=(gone,)))
    found = status_of(store, still)

    assert [e.instrument.isin for e in listed.etf_without_kind] == [ETF]
    assert found.etf_without_kind == ()


def test_conflicting_tags_are_named() -> None:
    config = ResolutionConfig(
        research_markets=frozenset({"XCSE"}),
        watchlist=(
            ListedInstrument(
                name="Synthetic Bank A/S",
                identity=Identity(isin="DK0000000019", mic="XCSE", currency="DKK"),
                reference=ReferenceFields(type="stock", tags=("ai", "energy")),
            ),
        ),
        sleeve_rules={"ai": "opportunity", "energy": "core_stock"},
    )

    found = status_of(MemoryStore(holdings=(holding(2),)), config)

    (gap,) = found.no_sleeve
    assert gap.problem is SleeveProblem.CONFLICTING_SLEEVE_RULES
    assert gap.tags == ("ai", "energy")  # US6-AS4


def test_a_past_instrument_with_two_listings_needs_an_exchange() -> None:
    old = tx(1, type="sell", isin="DK0000000092", price_currency="DKK")
    config = ResolutionConfig(
        watchlist=tuple(
            ListedInstrument(
                name="Synthetic Sold A/S",
                identity=Identity(isin="DK0000000092", mic=mic, currency="DKK"),
            )
            for mic in ("XSTO", "XCSE")
        ),
        research_markets=frozenset({"XCSE", "XSTO"}),
    )
    # The past instrument is stored from an earlier run, before the listings
    store = MemoryStore(transaction_rows=(old,))
    resolve_instruments(store, FrozenClock(NOW), markets=STATUS_MARKETS)

    found = status_of(store, config)

    (gap,) = found.past_needing_exchange
    assert (gap.isin, gap.currency, gap.mics) == (
        "DK0000000092",
        "DKK",
        ("XCSE", "XSTO"),
    )
    assert gap.override == "{match: {isin: DK0000000092}, exchange: <MIC>}"  # US5-AS8
    assert found.past == 1


def test_a_past_instrument_without_trouble_is_only_counted() -> None:
    store = MemoryStore(
        transaction_rows=(
            tx(1, type="sell", isin="DK0000000092", price_currency="DKK"),
        )
    )

    found = status_of(store)

    assert found.past == 1
    assert found.past_needing_exchange == ()
    assert found.unresolved == ()


def test_overrides_that_conflict_or_match_nothing_are_listed_by_position() -> None:
    entries = (
        OverrideEntry(
            position=1, match_on="name", match="Synthetic Bank A/S", exchange="XCSE"
        ),
        OverrideEntry(
            position=2, match_on="isin", match="DK0000000019", exchange="XNAS"
        ),
        OverrideEntry(position=3, match_on="name", match="Nothing Matches"),
    )
    config = ResolutionConfig(
        overrides=entries, research_markets=frozenset({"XCSE", "XNAS"})
    )

    found = status_of(MemoryStore(holdings=(holding(2),)), config)

    assert found.conflicting_overrides == (1, 2)
    assert found.unused_overrides == (3,)  # US3-AS5
    assert [g.reason for g in found.unresolved] == [Unresolved.CONFLICTING_OVERRIDES]


def test_an_override_that_replaced_a_broker_isin_is_listed_with_its_instrument() -> (
    None
):
    fix = OverrideEntry(
        position=1, match_on="name", match="Synthetic Bank A/S", isin="IE0000000012"
    )
    config = ResolutionConfig(overrides=(fix,), research_markets=frozenset({"XCSE"}))

    found = status_of(MemoryStore(holdings=(holding(2),)), config)

    assert found.replaced_isins == (
        InstrumentLine(
            name="Synthetic Bank A/S", isin="IE0000000012", mic="XCSE", currency="DKK"
        ),
    )  # US3-AS3


def test_markets_not_in_the_settings_and_without_a_benchmark_are_listed() -> None:
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(3, isin=ETF, market_text="Synthetic Xetra", currency="EUR"),
        )
    )
    config = ResolutionConfig(research_markets=frozenset({"XNAS", "XCSE"}))

    found = status_of(store, config)

    assert found.unlisted_markets == (("XETR", 1),)  # US4-AS5
    assert found.markets_without_benchmark == ("XCSE", "XNAS")


def test_neither_nyse_arca_nor_american_is_researched_by_default(
    documented: dict[str, Any],
) -> None:
    # Neither ARCX nor XASE is in the shipped research_markets, so status names both
    markets = {
        "nordnet": {"synthetic arca": "ARCX", "synthetic american": "XASE"},
    }
    store = MemoryStore(
        holdings=(
            holding(
                1, isin=ETF, market_text="Synthetic Arca", currency="USD", name="A"
            ),
            holding(
                2,
                isin="US0000000010",
                market_text="Synthetic American",
                currency="USD",
                name="B",
            ),
        )
    )
    config = ResolutionConfig.from_settings(Settings.model_validate(documented))

    found = instrument_status(store, markets=markets, files=FILES, config=config)

    assert found.held == 2
    assert found.unlisted_markets == (("ARCX", 1), ("XASE", 1))


def test_a_benchmark_takes_its_market_off_the_list() -> None:
    bench = ListedInstrument(
        name="Synthetic Index ETF",
        identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
    )
    config = ResolutionConfig(
        research_markets=frozenset({"XNAS", "XCSE"}),
        benchmarks=(BenchmarkEntry(market="XCSE", instrument=bench),),
    )

    found = status_of(MemoryStore(holdings=(holding(2),)), config)

    assert found.markets_without_benchmark == ("XNAS",)
    assert found.benchmarks == 1


def test_everything_resolved_shows_the_counts_and_no_gap() -> None:
    config = ResolutionConfig(
        research_markets=frozenset({"XCSE"}),
        overrides=(
            OverrideEntry(
                position=1,
                match_on="isin",
                match="DK0000000019",
                reference=ReferenceFields(type="stock"),
            ),
        ),
        sleeve_rules={"stock": "core_stock"},
        benchmarks=(
            BenchmarkEntry(
                market="XCSE",
                instrument=ListedInstrument(
                    name="Synthetic Index ETF",
                    identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
                    reference=ReferenceFields(type="etf", etf_kind="broad"),
                ),
            ),
        ),
    )

    found = status_of(MemoryStore(holdings=(holding(2),)), config)

    assert (found.held, found.on_watchlist, found.benchmarks, found.past) == (
        1,
        0,
        1,
        0,
    )
    assert found.unresolved == ()  # US7-AS5
    assert found.no_sleeve == ()
    assert found.unused_overrides == ()
    assert found.markets_without_benchmark == ()
    assert found.unlisted_markets == ()


def test_status_logs_nothing_that_names_an_instrument(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = MemoryStore(
        holdings=(holding(2, isin=None, name="Planted Name Ltd", ticker="PLNT"),)
    )

    with caplog.at_level(logging.DEBUG):
        status_of(store)

    assert "Planted" not in caplog.text  # US7-AS6
    assert "PLNT" not in caplog.text


# Resolution runs only when its inputs changed (User Story 8, research R10)


def run_twice(
    store: MemoryStore,
    first: ResolutionConfig | None = None,
    second: ResolutionConfig | None = None,
    *,
    markets: dict[str, dict[str, str]] = MARKETS,
    markets_then: dict[str, dict[str, str]] | None = None,
) -> int:
    """Run, run again with the changes, and return how many writes the second made."""
    first = first or ResolutionConfig()
    resolve_instruments(store, FrozenClock(NOW), markets=markets, config=first)
    before = len(store.writes)
    resolve_instruments(
        store,
        FrozenClock(LATER),
        markets=markets_then or markets,
        config=second or first,
    )
    return len(store.writes) - before


def test_unchanged_inputs_write_nothing() -> None:
    store = MemoryStore(holdings=(holding(2), holding(3, isin=None)), latest_import=5)
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    marker = store.marker
    written = len(store.writes)

    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert len(store.writes) == written  # US8-AS3
    assert store.marker == marker  # not even the time of the run is written
    assert summary.skipped is True
    assert summary.changed is False
    assert (summary.new, summary.completed, summary.links_changed) == (0, 0, 0)
    # The counts are those of the stored result
    assert (summary.in_use, summary.unresolved) == (1, 1)


def test_the_skipped_run_counts_watchlist_entries_and_benchmarks_and_old_rows() -> None:
    watch = ListedInstrument(
        name="Synthetic Watch Inc",
        identity=Identity(isin="US0000000010", mic="XNYS", currency="USD"),
    )
    config = ResolutionConfig(
        watchlist=(watch,),
        benchmarks=(
            BenchmarkEntry(
                market="XCSE",
                instrument=ListedInstrument(
                    name="Synthetic Index ETF",
                    identity=Identity(isin="DK0000000035", mic="XCSE", currency="DKK"),
                ),
            ),
        ),
    )
    old = HoldingRef(snapshot_id=0, row_number=2)
    store = MemoryStore(
        holdings=(
            holding(2),
            holding(3, isin=None),
            holding(4, isin=None, ref=old, is_current=False),
        ),
        transaction_rows=(tx(1, type="dividend", ticker="SYNSP"),),
    )
    first = resolve_instruments(store, FrozenClock(NOW), markets=MARKETS, config=config)

    again = resolve_instruments(
        store, FrozenClock(LATER), markets=MARKETS, config=config
    )

    assert again.skipped
    assert (again.in_use, again.unresolved) == (first.in_use, first.unresolved)
    assert (first.in_use, first.unresolved) == (3, 2)


def test_a_new_import_runs_resolution_again_and_is_remembered() -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5)
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    store.latest_import = 6
    store.holdings = (*store.holdings, holding(3, isin="IE0000000012"))
    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert summary.skipped is False  # US8-AS1
    assert summary.new == 1
    assert store.marker is not None
    assert store.marker.last_import_file_id == 6
    assert store.marker.resolved_at == LATER


def test_a_new_import_that_changes_nothing_writes_only_the_marker() -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5)
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    store.latest_import = 6  # a duplicate file, say
    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert summary.skipped is False
    assert summary.changed is False
    assert (summary.new, summary.links_changed) == (0, 0)
    assert store.marker is not None
    assert store.marker.last_import_file_id == 6


WATCH = ListedInstrument(
    name="Synthetic Watch Inc",
    identity=Identity(isin="US0000000010", mic="XNYS", currency="USD"),
)
OVERRIDE = OverrideEntry(
    position=1, match_on="name", match="Synthetic Bank A/S", exchange="XCSE"
)
BENCH = BenchmarkEntry(market="XCSE", instrument=WATCH)


@pytest.mark.parametrize(
    "change",
    [
        {"overrides": (OVERRIDE,)},
        {"watchlist": (WATCH,)},
        {"benchmarks": (BENCH,)},
        {"research_markets": frozenset({"XCSE"})},
        {"tracked_only_markets": frozenset({"XETR"})},
        {"sleeve_rules": {"stock": "core_stock"}},
    ],
    ids=lambda change: next(iter(change)),
)
def test_each_setting_that_resolution_reads_runs_it_again(
    change: dict[str, Any],
) -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5)

    writes = run_twice(store, ResolutionConfig(), ResolutionConfig(**change))

    assert writes == 1  # US8-AS2


def test_a_changed_markets_map_of_a_mapping_runs_it_again() -> None:
    store = MemoryStore(
        holdings=(holding(2, market_text="Synthetic Paris"),), latest_import=5
    )

    writes = run_twice(
        store,
        markets_then={"nordnet": {**MARKETS["nordnet"], "synthetic paris": "XPAR"}},
    )

    assert writes == 1
    assert store.instrument_rows[0].identity.mic == "XPAR"


def test_the_same_settings_in_another_order_are_the_same_inputs() -> None:
    first = ResolutionConfig(
        research_markets=frozenset({"XCSE", "XNAS"}),
        sleeve_rules={"stock": "core_stock", "broad_etf": "core"},
    )
    second = ResolutionConfig(
        research_markets=frozenset({"XNAS", "XCSE"}),
        sleeve_rules={"broad_etf": "core", "stock": "core_stock"},
    )
    one = {"nordnet": {"a": "XCSE", "b": "XNAS"}}
    other = {"nordnet": {"b": "XNAS", "a": "XCSE"}}

    assert inputs_hash(first, one) == inputs_hash(second, other)


def test_the_hash_is_a_sha256_that_follows_every_input() -> None:
    base = inputs_hash(ResolutionConfig(), MARKETS)

    assert len(base) == 64
    assert int(base, 16) >= 0
    assert inputs_hash(ResolutionConfig(), MARKETS) == base
    assert inputs_hash(ResolutionConfig(), {}) != base
    assert inputs_hash(ResolutionConfig(overrides=(OVERRIDE,)), MARKETS) != base
    changed = replace(OVERRIDE, exchange="XNAS")
    assert inputs_hash(ResolutionConfig(overrides=(changed,)), MARKETS) != inputs_hash(
        ResolutionConfig(overrides=(OVERRIDE,)), MARKETS
    )
    priced = replace(OVERRIDE, currency="USD")
    assert inputs_hash(ResolutionConfig(overrides=(priced,)), MARKETS) != inputs_hash(
        ResolutionConfig(overrides=(OVERRIDE,)), MARKETS
    )
    reference = replace(OVERRIDE, reference=ReferenceFields(type="stock"))
    assert inputs_hash(
        ResolutionConfig(overrides=(reference,)), MARKETS
    ) != inputs_hash(ResolutionConfig(overrides=(OVERRIDE,)), MARKETS)


def test_a_change_of_the_rules_in_the_code_runs_resolution_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5)
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    before = len(store.writes)

    monkeypatch.setattr(use_case, "RESOLUTION_VERSION", use_case.RESOLUTION_VERSION + 1)
    resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert len(store.writes) == before + 1


def test_resolution_is_needed_before_the_first_run_and_after_a_change_only() -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5)
    config = ResolutionConfig()

    assert needs_resolution(store, markets=MARKETS, config=config) is True
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS, config=config)
    assert needs_resolution(store, markets=MARKETS, config=config) is False
    assert needs_resolution(store, markets={}, config=config) is True
    store.latest_import = 6
    assert needs_resolution(store, markets=MARKETS, config=config) is True


def test_a_failed_run_is_not_remembered_so_the_next_one_runs_again() -> None:
    store = MemoryStore(holdings=(holding(2),), latest_import=5, fail=True)
    with pytest.raises(RuntimeError):
        resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    store.fail = False

    summary = resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    assert summary.skipped is False
    assert summary.new == 1


def test_a_skipped_run_logs_the_same_counts_and_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = MemoryStore(
        holdings=(holding(2, name="Planted Name Ltd", ticker="PLNT"),), latest_import=5
    )
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    caplog.clear()

    with caplog.at_level(logging.INFO):
        resolve_instruments(store, FrozenClock(LATER), markets=MARKETS)

    (record,) = [r for r in caplog.records if r.msg == "instruments_resolved"]
    assert (record.instruments, record.instruments_new, record.links_changed) == (
        1,
        0,
        0,
    )  # type: ignore[attr-defined]
    assert record.skipped == 1  # type: ignore[attr-defined]
    assert "Planted" not in caplog.text


def test_a_broker_without_a_markets_map_keeps_the_exchanges_it_resolved() -> None:
    # Disabling a broker stops new imports only: its history stays resolved
    store = MemoryStore(holdings=(holding(2), holding(3, isin="DK0000000027")))
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    before = (store.link_rows, store.instrument_rows)

    summary = resolve_instruments(store, FrozenClock(LATER), markets={})

    assert (store.link_rows, store.instrument_rows) == before
    assert all(link.reason is None for link in store.link_rows)
    assert (summary.unresolved, summary.links_changed, summary.changed) == (0, 0, False)
    found = instrument_status(store, markets={}, files=FILES, config=ResolutionConfig())
    assert found.unresolved == ()
    assert found.held == 2


def test_the_marker_remembers_each_brokers_last_map_and_keeps_a_disabled_ones() -> None:
    store = MemoryStore(holdings=(holding(2),))
    other = {"examplebroker": {"Synthetic Paris": "XPAR"}}

    resolve_instruments(store, FrozenClock(NOW), markets={**MARKETS, **other})
    assert store.marker is not None
    assert store.marker.markets == {**MARKETS, **other}

    # One broker is disabled: its map stays, the enabled one is as it is now
    resolve_instruments(store, FrozenClock(LATER), markets=other)
    assert store.marker.markets == {**MARKETS, **other}
    resolve_instruments(store, FrozenClock(LATER), markets={"examplebroker": {}})
    assert store.marker.markets == {**MARKETS, "examplebroker": {}}


def test_a_disabled_brokers_rows_stay_resolved_after_an_override_came_and_went() -> (
    None
):
    store = MemoryStore(holdings=(holding(2),))
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    moved = OverrideEntry(
        position=1, match_on="name", match="Synthetic Bank A/S", exchange="XSTO"
    )
    resolve_instruments(
        store, FrozenClock(NOW), markets={}, config=ResolutionConfig(overrides=(moved,))
    )
    assert [x.identity and x.identity.mic for x in store.link_rows] == ["XSTO"]

    resolve_instruments(
        store, FrozenClock(LATER), markets={}, config=ResolutionConfig()
    )

    (link,) = store.link_rows
    assert link.identity is not None
    assert link.identity.mic == "XCSE"  # the broker's map says so, as before
    assert link.exchange_source is Source.MAPPING


def test_a_never_resolved_row_of_a_disabled_broker_resolves_with_an_isin() -> None:
    store = MemoryStore(
        holdings=(holding(2), holding(3, isin=None, name="Synthetic Never Inc")),
    )
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    supply = OverrideEntry(
        position=1, match_on="name", match="Synthetic Never Inc", isin="DK0000000027"
    )

    resolve_instruments(
        store,
        FrozenClock(LATER),
        markets={},
        config=ResolutionConfig(overrides=(supply,)),
    )

    by_row = {x.source: x for x in store.link_rows}
    never = by_row[HoldingRef(snapshot_id=1, row_number=3)]
    assert never.identity == Identity(isin="DK0000000027", mic="XCSE", currency="DKK")
    assert never.exchange_source is Source.MAPPING


def test_an_enabled_broker_whose_map_lost_a_text_is_unknown_even_if_remembered() -> (
    None
):
    store = MemoryStore(holdings=(holding(2),))
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    resolve_instruments(store, FrozenClock(LATER), markets={"nordnet": {}})
    # Disabled again: what is remembered is the last map used, which lacks the text
    resolve_instruments(store, FrozenClock(LATER), markets={})

    assert [x.reason for x in store.link_rows] == [Unresolved.UNKNOWN_MARKET]


def test_a_row_of_a_broker_without_a_map_is_unknown_when_it_was_never_resolved() -> (
    None
):
    store = MemoryStore(holdings=(holding(2),))
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)
    store.holdings = (*store.holdings, holding(3, market_text="Synthetic Paris"))

    resolve_instruments(store, FrozenClock(LATER), markets={})

    reasons = {link.source: link.reason for link in store.link_rows}
    assert reasons[HoldingRef(snapshot_id=1, row_number=2)] is None
    assert reasons[HoldingRef(snapshot_id=1, row_number=3)] is Unresolved.UNKNOWN_MARKET


def test_a_broker_with_a_map_that_lost_a_market_text_still_goes_unknown() -> None:
    store = MemoryStore(holdings=(holding(2),))
    resolve_instruments(store, FrozenClock(NOW), markets=MARKETS)

    resolve_instruments(store, FrozenClock(LATER), markets={"nordnet": {}})

    assert [link.reason for link in store.link_rows] == [Unresolved.UNKNOWN_MARKET]


def test_a_changed_watchlist_ticker_takes_effect_on_the_next_run() -> None:
    # Spec 037, research R10
    store = MemoryStore()
    for number, ticker in enumerate(("SYNOLD", "SYNNEW")):
        config = ResolutionConfig(watchlist=(replace(WATCH, ticker=ticker),))

        summary = resolve_instruments(
            store, FrozenClock(NOW), markets=MARKETS, config=config
        )

        assert summary.skipped is False
        assert [(i.id, i.ticker) for i in store.instrument_rows] == [(100, ticker)]
        assert summary.new == (1 if number == 0 else 0)
