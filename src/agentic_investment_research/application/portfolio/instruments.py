"""The instrument use cases and their port (spec 010, research R1, R2 and R11).

Resolution loads every source through one port, asks the pure `resolve` function what
should be stored, and writes only the difference in one database transaction. Logs
and traces hold counts only: never a name, ticker, ISIN or market text.
"""

import dataclasses
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.instruments import (
    ETF,
    BenchmarkEntry,
    HoldingRef,
    HoldingSource,
    Identity,
    Instrument,
    Link,
    ListedInstrument,
    NoteKind,
    OverrideEntry,
    OverrideGap,
    ReferenceFields,
    Resolution,
    ResolutionInputs,
    SleeveProblem,
    TransactionSource,
    Unresolved,
    assign_sleeve,
    isin_is_valid,
    match_text,
    resolve,
    sleeve_type_key,
    suggest_override,
)

_logger = logging.getLogger(__name__)
_RESOLVED: Event = "instruments_resolved"
# Raise it with any change to the rules of `resolve`, so that stored links are made
# again by the new code (research R10)
RESOLUTION_VERSION = 2  # not a setting: identifies the rules


@dataclass(frozen=True)
class RunMarker:
    """What the last run saw. `inputs_hash` is None until a run records one."""

    inputs_hash: str | None
    last_import_file_id: int | None
    resolved_at: datetime
    # Each broker's market text to MIC map as the last run used it. A broker that is not
    # enabled any more keeps its last map here (research R10)
    markets: Mapping[str, Mapping[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class WriteResult:
    """What a write changed. All zero means that nothing was written."""

    new_ids: tuple[int, ...] = ()  # the ids of the instruments that were added
    completed_ids: tuple[int, ...] = ()  # past instruments that got an exchange
    instruments_changed: int = 0  # other changes of a stored instrument
    links_changed: int = 0  # added, changed and removed
    benchmarks_changed: int = 0  # added, changed and removed
    marker_written: bool = False

    @property
    def is_empty(self) -> bool:
        return not (
            self.new_ids
            or self.completed_ids
            or self.instruments_changed
            or self.links_changed
            or self.benchmarks_changed
            or self.marker_written
        )


class InstrumentStore(Protocol):
    """Reads what resolution needs and writes what it wants, one transaction a write."""

    def holding_sources(self) -> tuple[HoldingSource, ...]:
        """Every stored holding row, with its account's broker and whether its
        snapshot is the account's current one."""
        ...

    def transaction_sources(self) -> tuple[TransactionSource, ...]:
        """Every stored transaction that needs an instrument: its type is buy, sell,
        dividend, split or corporate_action, or it carries an ISIN, ticker or name."""
        ...

    def instruments(self) -> tuple[Instrument, ...]:
        """Every stored instrument, with its id."""
        ...

    def links(self) -> tuple[Link, ...]:
        """Every stored link."""
        ...

    def benchmarks(self) -> dict[str, Identity]:
        """The identity of each market's stored benchmark."""
        ...

    def run_marker(self) -> RunMarker | None:
        """What the last run recorded, or None before the first run."""
        ...

    def latest_import_file_id(self) -> int | None:
        """The highest id of an import file, or None before the first import."""
        ...

    def write(self, resolution: Resolution, marker: RunMarker) -> WriteResult:
        """Make the stored instruments, links and benchmarks equal to the resolution,
        writing only what differs, and record the marker when it differs. All or
        nothing. Nothing is deleted except links and benchmarks that no longer hold.
        """
        ...


def _reference(
    type: str | None,
    etf_kind: str | None,
    sector: str | None,
    country: str | None,
    tags: list[str] | None,
) -> ReferenceFields:
    # A kind alone means an ETF (contracts/settings.md)
    return ReferenceFields(
        type=ETF if type is None and etf_kind is not None else type,
        etf_kind=etf_kind,
        sector=sector,
        country=country,
        tags=tuple(tags or ()),
    )


def markets_of(mappings: Sequence[LoadedMapping]) -> dict[str, dict[str, str]]:
    """The market text to MIC map of each enabled broker."""
    return {m.broker: dict(m.mapping.markets) for m in mappings}


@dataclass(frozen=True)
class ResolutionConfig:
    """The settings that resolution reads, as plain values of the domain."""

    overrides: tuple[OverrideEntry, ...] = ()
    watchlist: tuple[ListedInstrument, ...] = ()
    benchmarks: tuple[BenchmarkEntry, ...] = ()
    research_markets: frozenset[str] = frozenset()
    tracked_only_markets: frozenset[str] = frozenset()
    sleeve_rules: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_settings(cls, settings: Settings) -> "ResolutionConfig":
        overrides = []
        for position, entry in enumerate(settings.instrument_overrides.instruments, 1):
            match = entry.match
            match_on, text = next(
                (name, value)
                for name, value in (
                    ("name", match.name),
                    ("ticker", match.ticker),
                    ("isin", match.isin),
                )
                if value is not None
            )
            overrides.append(
                OverrideEntry(
                    position=position,
                    match_on=match_on,
                    match=text,
                    isin=entry.isin,
                    exchange=entry.exchange,
                    currency=entry.currency,
                    reference=_reference(
                        entry.type,
                        entry.etf_kind,
                        entry.sector,
                        entry.country,
                        entry.tags,
                    ),
                )
            )
        watchlist = tuple(
            ListedInstrument(
                name=item.name,
                ticker=item.ticker,
                identity=Identity(
                    isin=item.isin, mic=item.exchange, currency=item.currency
                ),
                reference=_reference(
                    item.type, item.etf_kind, item.sector, item.country, item.tags
                ),
            )
            for item in settings.watchlist.instruments
        )
        markets = settings.markets
        benchmarks = tuple(
            BenchmarkEntry(
                market=market,
                instrument=ListedInstrument(
                    name=entry.name,
                    identity=Identity(
                        isin=entry.isin, mic=entry.exchange, currency=entry.currency
                    ),
                    reference=_reference(
                        entry.type, entry.etf_kind, entry.sector, entry.country, None
                    ),
                ),
            )
            for market, entry in sorted(markets.benchmark_per_market.items())
            if entry is not None
        )
        return cls(
            overrides=tuple(overrides),
            watchlist=watchlist,
            benchmarks=benchmarks,
            research_markets=frozenset(markets.research_markets),
            tracked_only_markets=frozenset(markets.tracked_only_markets),
            sleeve_rules=dict(settings.portfolio.sleeve_rules),
        )


@dataclass(frozen=True)
class ResolutionSummary:
    """What one resolution run found and changed, as counts only."""

    in_use: int  # instruments with at least one link
    new: int
    completed: int
    unresolved: int  # current holding rows and transactions that have no instrument
    links_changed: int
    changed: bool  # anything was written, not counting the marker
    skipped: bool = False  # the inputs were those of the last run: nothing was done

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line and the span (research R13)."""
        return {
            "instruments": self.in_use,
            "instruments_new": self.new,
            "instruments_completed": self.completed,
            "instruments_unresolved": self.unresolved,
            "links_changed": self.links_changed,
            "skipped": int(self.skipped),
        }


def _in_use(resolution: Resolution) -> set[Identity]:
    """Instruments with a link, a watchlist mark or a benchmark."""
    found = {link.identity for link in resolution.links if link.identity}
    found.update(i.identity for i in resolution.instruments if i.on_watchlist)
    found.update(resolution.benchmarks.values())
    return found


def _remembered(store: InstrumentStore) -> Mapping[str, Mapping[str, str]]:
    """The maps that the last run used, for the brokers that have none now."""
    marker = store.run_marker()
    return {} if marker is None else marker.markets


def _with_remembered_markets(
    store: InstrumentStore, markets: Mapping[str, Mapping[str, str]]
) -> dict[str, Mapping[str, str]]:
    """`markets`, and for a broker that has no map in it (it is not enabled any more)
    the map that the last run used for it. Disabling a broker stops new imports only:
    its history stays resolved (research R10). A disabled mapping is never opened, so
    it cannot be trusted to be valid. An enabled broker always uses its own map, also
    when that lost a text.
    """
    return {**_remembered(store), **markets}


def _inputs(
    store: InstrumentStore,
    markets: Mapping[str, Mapping[str, str]],
    config: ResolutionConfig,
    holdings: tuple[HoldingSource, ...],
) -> ResolutionInputs:
    return ResolutionInputs(
        holdings=holdings,
        transactions=store.transaction_sources(),
        overrides=config.overrides,
        watchlist=config.watchlist,
        benchmarks=config.benchmarks,
        markets=_with_remembered_markets(store, markets),
        research_markets=config.research_markets,
        tracked_only_markets=config.tracked_only_markets,
        sleeve_rules=config.sleeve_rules,
        stored=store.instruments(),
    )


def _canonical(value: object) -> object:
    """Plain, ordered values to hash: the same settings give the same text."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: _canonical(getattr(value, f.name))
            for f in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in sorted(value.items())}
    if isinstance(value, set | frozenset):
        return sorted(_canonical(v) for v in value)  # type: ignore[type-var]
    if isinstance(value, tuple | list):
        return [_canonical(v) for v in value]
    if isinstance(value, Enum):
        return value.value
    return value


def inputs_hash(
    config: ResolutionConfig, markets: Mapping[str, Mapping[str, str]]
) -> str:
    """A hash of everything but the stored rows that decides what resolution does:
    the settings it reads, each enabled mapping's market map and the rules' version.
    A broker's exchanges that are remembered after it was disabled come from the maps
    that earlier runs stored (the run marker), and not from the stored links.
    """
    text = json.dumps(
        _canonical(
            {"version": RESOLUTION_VERSION, "config": config, "markets": markets}
        ),
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(text.encode()).hexdigest()


def needs_resolution(
    store: InstrumentStore,
    *,
    markets: Mapping[str, Mapping[str, str]],
    config: ResolutionConfig,
) -> bool:
    """Whether stored rows or settings changed since the last run (REQ-013)."""
    marker = store.run_marker()
    return (
        marker is None
        or marker.inputs_hash != inputs_hash(config, markets)
        or marker.last_import_file_id != store.latest_import_file_id()
    )


def _stored_summary(store: InstrumentStore) -> ResolutionSummary:
    """The counts of the stored result, for a run that found nothing to do."""
    by_id = {i.identity: i for i in store.instruments()}
    links = store.links()
    old = {h.ref for h in store.holding_sources() if not h.is_current}
    in_use = {link.identity for link in links if link.identity is not None}
    in_use.update(i.identity for i in by_id.values() if i.on_watchlist)
    in_use.update(store.benchmarks().values())
    return ResolutionSummary(
        in_use=len(in_use),
        new=0,
        completed=0,
        unresolved=sum(
            1 for link in links if link.reason is not None and link.source not in old
        ),
        links_changed=0,
        changed=False,
        skipped=True,
    )


def resolve_instruments(
    store: InstrumentStore,
    clock: Clock,
    *,
    markets: Mapping[str, Mapping[str, str]],
    config: ResolutionConfig = ResolutionConfig(),
) -> ResolutionSummary:
    """Link every source to its instrument and write what changed (research R2).

    `markets` is each enabled broker's market text to MIC map (a broker that is not
    enabled keeps the last map that was used for it, which the run marker holds);
    `config` holds the
    settings that resolution reads. Does nothing when neither they nor the stored
    rows changed since the last run (research R10). Writes in one transaction, so a
    failure changes nothing, and the run is then not remembered. Logs counts only.
    """
    if not needs_resolution(store, markets=markets, config=config):
        summary = _stored_summary(store)
        _logger.info(_RESOLVED, extra=summary.counts)
        return summary
    holdings = store.holding_sources()
    resolution = resolve(_inputs(store, markets, config, holdings))
    marker = RunMarker(
        inputs_hash=inputs_hash(config, markets),
        last_import_file_id=store.latest_import_file_id(),
        resolved_at=clock.now(),
        markets=_with_remembered_markets(store, markets),
    )
    written = store.write(resolution, marker)
    # Only the current snapshot's rows and the transactions are actionable; a gap in an
    # older snapshot would be counted once a month and never shown by `status`.
    old_rows = {h.ref for h in holdings if not h.is_current}
    summary = ResolutionSummary(
        in_use=len(_in_use(resolution)),
        new=len(written.new_ids),
        completed=len(written.completed_ids),
        unresolved=sum(
            1
            for link in resolution.links
            if link.reason is not None and link.source not in old_rows
        ),
        links_changed=written.links_changed,
        changed=bool(
            written.new_ids
            or written.completed_ids
            or written.instruments_changed
            or written.links_changed
            or written.benchmarks_changed
        ),
    )
    _logger.info(_RESOLVED, extra=summary.counts)
    return summary


# `status` (research R11)


@dataclass(frozen=True)
class InstrumentLine:
    """An instrument as `status` shows it."""

    name: str | None
    isin: str
    mic: str | None
    currency: str


@dataclass(frozen=True)
class UnresolvedGroup:
    """Sources that are unresolved for one reason and refer to one instrument."""

    broker: str
    kind: str  # `holdings`, or `transactions` when no holding row is in the group
    name: str | None
    ticker: str | None
    currency: str | None
    reason: Unresolved
    holding_rows: int
    transactions: int
    market: str | None  # the broker's market text, for `unknown_market`
    override: str | None  # an entry to copy
    hint: str | None = None


@dataclass(frozen=True)
class InvalidIsinGroup:
    broker: str
    kind: str
    name: str | None


@dataclass(frozen=True)
class SleeveGap:
    instrument: InstrumentLine
    problem: SleeveProblem
    tags: tuple[str, ...]  # conflicting_sleeve_rules: the tags with a rule
    rule_key: str | None  # no_sleeve_rule: the key of `sleeve_rules` to add
    override: str | None


@dataclass(frozen=True)
class KindGap:
    instrument: InstrumentLine
    override: str | None


@dataclass(frozen=True)
class PastGap:
    isin: str
    currency: str
    mics: tuple[str, ...]
    override: str | None


@dataclass(frozen=True)
class Disagreement:
    instrument: InstrumentLine
    field: str
    # The kinds of source that set the field: the one that decides, then each that
    # says something else
    sources: tuple[str, ...]


@dataclass(frozen=True)
class StatusFiles:
    """The files where the investor makes the changes that `status` suggests: the ones
    the settings are read from, so that no path is fixed in the output."""

    overrides: str  # the file to add an override to
    mappings_folder: str  # `brokers.mappings_folder`
    mappings: Mapping[str, str] = field(
        default_factory=dict
    )  # enabled broker: its file
    cost_allocations: str = ""  # the file to add a cost allocation entry to (spec 015)

    def mapping(self, broker: str) -> str:
        """The mapping file of a broker: the one that was loaded, and for a broker that
        is not enabled the file that its name would have in the mappings folder."""
        return self.mappings.get(
            broker, f"{self.mappings_folder.rstrip('/')}/{broker}.yaml"
        )


@dataclass(frozen=True)
class InstrumentStatus:
    """What `status` says about instruments. Every list is empty when there is
    nothing to say, and the section leaves its heading out."""

    empty: bool  # no instrument and no link yet
    files: StatusFiles
    held: int = 0
    on_watchlist: int = 0
    benchmarks: int = 0
    past: int = 0
    unresolved: tuple[UnresolvedGroup, ...] = ()
    invalid_isins: tuple[InvalidIsinGroup, ...] = ()
    replaced_isins: tuple[InstrumentLine, ...] = ()
    no_sleeve: tuple[SleeveGap, ...] = ()
    etf_without_kind: tuple[KindGap, ...] = ()
    past_needing_exchange: tuple[PastGap, ...] = ()
    conflicting_overrides: tuple[int, ...] = ()
    unused_overrides: tuple[int, ...] = ()
    disagreements: tuple[Disagreement, ...] = ()
    unlisted_markets: tuple[tuple[str, int], ...] = ()  # MIC and its instruments
    markets_without_benchmark: tuple[str, ...] = ()
    import_running: bool = False


@dataclass
class _Group:
    broker: str
    name: str | None
    ticker: str | None
    currency: str | None
    reason: Unresolved
    market: str | None = None
    isin: str | None = None
    holding_rows: int = 0
    transactions: int = 0


def _line(instrument: Instrument) -> InstrumentLine:
    identity = instrument.identity
    return InstrumentLine(
        name=instrument.name,
        isin=identity.isin,
        mic=identity.mic,
        currency=identity.currency,
    )


def _market_is_known(
    markets: Mapping[str, Mapping[str, str]], broker: str, text: str | None
) -> bool:
    known = {match_text(key) for key in markets.get(broker, {})}
    return text is not None and match_text(text) in known


_MISSING: dict[Unresolved, tuple[str, ...]] = {
    Unresolved.MISSING_CURRENCY: ("currency",),
    Unresolved.MISSING_ISIN: ("isin",),
    Unresolved.AMBIGUOUS_ISIN: ("isin",),
    Unresolved.MISSING_MARKET: ("exchange",),
    Unresolved.UNKNOWN_MARKET: ("exchange",),
    Unresolved.AMBIGUOUS_EXCHANGE: ("exchange",),
}
_CONFLICT_HINT = (  # not a setting: what to tell when no override can help
    "overrides that match it disagree: see the entries below"
)
_NO_MATCH_HINT = (  # same
    "nothing to match an override on: no name, no ticker and no valid ISIN"
)


def _group_gap(
    group: _Group, markets: Mapping[str, Mapping[str, str]]
) -> tuple[str | None, str | None]:
    """The override to copy for a group, and a hint when none can help."""
    if group.reason is Unresolved.CONFLICTING_OVERRIDES:
        return None, _CONFLICT_HINT
    missing = _MISSING[group.reason]
    # A missing ISIN also needs the exchange unless the broker's market gives it
    if "isin" in missing and not _market_is_known(markets, group.broker, group.market):
        missing = ("isin", "exchange")
    gap = OverrideGap(
        name=group.name, ticker=group.ticker, isin=group.isin, missing=missing
    )
    override = suggest_override(gap)
    return override, (_NO_MATCH_HINT if override is None else None)


def instrument_status(
    store: InstrumentStore,
    *,
    markets: Mapping[str, Mapping[str, str]],
    files: StatusFiles,
    config: ResolutionConfig = ResolutionConfig(),
) -> InstrumentStatus:
    """What is unresolved and how to fix it (REQ-015).

    Resolves in memory from the stored sources and the settings, so that the notes
    that are not stored (unused overrides, conflicts) are shown too, and writes nothing.
    Only rows of current snapshots and transactions count, as in the `import` summary.
    `files` says where the investor makes the changes that are suggested.
    """
    holdings = store.holding_sources()
    inputs = _inputs(store, markets, config, holdings)
    resolution = resolve(inputs)
    if not resolution.instruments and not resolution.links:
        return InstrumentStatus(empty=True, files=files)
    rows = {h.ref: h for h in holdings}
    transactions = {t.ref: t for t in inputs.transactions}
    old = {ref for ref, row in rows.items() if not row.is_current}
    links = {link.source: link for link in resolution.links}
    by_identity = {i.identity: i for i in resolution.instruments}

    groups: dict[tuple[str, str, str, str, Unresolved], _Group] = {}
    for link in resolution.links:
        if link.reason is None or link.source in old:
            continue
        found: HoldingSource | TransactionSource
        if isinstance(link.source, HoldingRef):
            found = rows[link.source]
        else:
            found = transactions[link.source]
        currency = found.currency if isinstance(found, HoldingSource) else None
        if isinstance(found, TransactionSource):
            currency = found.price_currency
        key = (
            found.broker,
            match_text(found.name or ""),
            match_text(found.ticker or ""),
            currency or "",
            link.reason,
        )
        group = groups.setdefault(
            key,
            _Group(found.broker, found.name, found.ticker, currency, link.reason),
        )
        if isinstance(found, HoldingSource):
            group.holding_rows += 1
            group.market = group.market or found.market_text
        else:
            group.transactions += 1
        # Only a valid ISIN can be matched on: an override's ISIN is checked
        if group.isin is None and found.isin is not None and isin_is_valid(found.isin):
            group.isin = found.isin
    unresolved = []
    for _, group in sorted(groups.items(), key=lambda item: item[0]):
        override, hint = _group_gap(group, inputs.markets)
        unresolved.append(
            UnresolvedGroup(
                broker=group.broker,
                kind="holdings" if group.holding_rows else "transactions",
                name=group.name,
                ticker=group.ticker,
                currency=group.currency,
                reason=group.reason,
                holding_rows=group.holding_rows,
                transactions=group.transactions,
                market=group.market
                if group.reason is Unresolved.UNKNOWN_MARKET
                else None,
                override=override,
                hint=hint,
            )
        )

    invalid: dict[tuple[str, str, str], InvalidIsinGroup] = {}
    replaced: dict[Identity, InstrumentLine] = {}
    disagreements: dict[tuple[Identity, str], Disagreement] = {}
    conflicts: set[int] = set()
    unused: list[int] = []
    unlisted: Counter[str] = Counter()
    for note in resolution.notes:
        source = note.source
        if source is not None and source in old:
            continue
        match note.kind:
            case NoteKind.INVALID_ISIN:
                assert source is not None
                item: HoldingSource | TransactionSource
                if isinstance(source, HoldingRef):
                    item, kind = rows[source], "holdings"
                else:
                    item, kind = transactions[source], "transactions"
                name = item.name or item.ticker
                invalid.setdefault(
                    (item.broker, kind, match_text(name or "")),
                    InvalidIsinGroup(item.broker, kind, name),
                )
            case NoteKind.OVERRIDE_REPLACED_ISIN:
                moved = links.get(source) if source is not None else None
                if moved is not None and moved.identity is not None:
                    replaced[moved.identity] = _line(by_identity[moved.identity])
            case NoteKind.CONFLICTING_OVERRIDES | NoteKind.CONFLICTING_REFERENCE:
                conflicts.update(note.positions)
            case NoteKind.UNUSED_OVERRIDE:
                assert note.position is not None
                unused.append(note.position)
            case NoteKind.REFERENCE_DISAGREES:
                assert note.identity is not None
                assert note.reference_field is not None
                disagreements[(note.identity, note.reference_field)] = Disagreement(
                    _line(by_identity[note.identity]),
                    note.reference_field,
                    note.sources,
                )
            case NoteKind.UNLISTED_MARKET:
                assert note.identity is not None and note.identity.mic is not None
                unlisted[note.identity.mic] += 1

    no_sleeve = []
    for instrument in resolution.instruments:
        problem = instrument.sleeve_problem
        if problem is None:
            continue
        assigned = assign_sleeve(instrument, config.sleeve_rules)
        no_sleeve.append(
            SleeveGap(
                instrument=_line(instrument),
                problem=problem,
                tags=assigned.tags,
                rule_key=sleeve_type_key(instrument.reference)
                if problem is SleeveProblem.NO_SLEEVE_RULE
                else None,
                override=suggest_override(
                    OverrideGap(isin=instrument.identity.isin, missing=("type",))
                )
                if problem is SleeveProblem.MISSING_TYPE
                else None,
            )
        )

    in_use = {*resolution.held, *resolution.benchmarks.values()}
    in_use.update(i.identity for i in resolution.instruments if i.on_watchlist)
    etfs = [
        KindGap(
            _line(i),
            suggest_override(OverrideGap(isin=i.identity.isin, missing=("etf_kind",))),
        )
        for i in resolution.instruments
        if i.identity in in_use
        and i.reference.type == "etf"
        and i.reference.etf_kind is None
    ]

    listings: dict[tuple[str, str], list[str]] = {}
    for instrument in resolution.instruments:
        if instrument.identity.mic is not None:
            pair = (instrument.identity.isin, instrument.identity.currency)
            listings.setdefault(pair, []).append(instrument.identity.mic)
    past_gaps = [
        PastGap(
            isin=i.identity.isin,
            currency=i.identity.currency,
            mics=tuple(sorted(mics)),
            override=suggest_override(
                OverrideGap(isin=i.identity.isin, missing=("exchange",))
            ),
        )
        for i in resolution.instruments
        if i.is_past
        and len(mics := listings.get((i.identity.isin, i.identity.currency), [])) > 1
    ]
    return InstrumentStatus(
        empty=False,
        files=files,
        held=len(resolution.held),
        on_watchlist=sum(1 for i in resolution.instruments if i.on_watchlist),
        benchmarks=len(resolution.benchmarks),
        past=sum(1 for i in resolution.instruments if i.is_past),
        unresolved=tuple(unresolved),
        invalid_isins=tuple(invalid.values()),
        replaced_isins=tuple(replaced.values()),
        no_sleeve=tuple(no_sleeve),
        etf_without_kind=tuple(etfs),
        past_needing_exchange=tuple(past_gaps),
        conflicting_overrides=tuple(sorted(conflicts)),
        unused_overrides=tuple(sorted(unused)),
        disagreements=tuple(disagreements.values()),
        unlisted_markets=tuple(sorted(unlisted.items())),
        markets_without_benchmark=tuple(
            sorted(config.research_markets - resolution.benchmarks.keys())
        ),
    )
