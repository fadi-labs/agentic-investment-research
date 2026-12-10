"""Instruments: what a holding, a transaction, a watchlist entry or a benchmark is.

An instrument is one listing of a security. Its identity is its ISIN, the MIC of its
exchange and its trading currency, and its id never changes. A past instrument is known
only from transactions: it has an ISIN and a currency but no exchange yet, and is
completed once. Everything here is plain values and pure functions (spec 010,
data-model.md). Errors say what a value must be and never contain the value.
"""

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

# The vocabulary of the rules. The settings accept these names too (`instrument_types`,
# the keys of `sleeve_rules`), but the rules themselves are fixed code
STOCK = "stock"  # not a setting: instrument type
ETF = "etf"  # not a setting: instrument type
BROAD = "broad"  # not a setting: etf_kind
NARROW = "narrow"  # not a setting: etf_kind
BROAD_ETF = "broad_etf"  # not a setting: sleeve rule key
NARROW_ETF = "narrow_etf"  # not a setting: sleeve rule key

_TYPES = (STOCK, ETF)
_ETF_KINDS = (BROAD, NARROW)

_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")  # not a setting: the form of an ISIN
_MIC = re.compile(r"[A-Z0-9]{4}")  # not a setting: the form of a MIC
_CURRENCY = re.compile(r"[A-Z]{3}")  # not a setting: the form of a currency code
_LETTER_BASE = 36  # not a setting: digits and letters, to turn a letter into a number


def has_isin_form(text: str) -> bool:
    """Whether the text has the shape of an ISIN, whatever its check digit."""
    return _ISIN.fullmatch(text) is not None


def isin_is_valid(text: str) -> bool:
    """Whether the text is an ISIN: its form and its ISO 6166 check digit."""
    if not has_isin_form(text):
        return False
    # Letters become two digits each, A being 10; then the Luhn sum of the digits
    digits = "".join(str(int(char, _LETTER_BASE)) for char in text)
    total = 0
    for place, char in enumerate(reversed(digits)):
        number = int(char)
        if place % 2:  # not a setting: every second digit from the right is doubled
            number *= 2  # not a setting: the Luhn doubling
            number = number // 10 + number % 10  # not a setting: digits of the double
        total += number
    return total % 10 == 0  # not a setting: the Luhn modulus


def match_text(text: str) -> str:
    """The text that two names or tickers are compared by (research R7).

    Case, surrounding spaces and repeated inner spaces do not count. Nothing else is
    fuzzy: no partial matches and no similarity.
    """
    folded = unicodedata.normalize("NFC", text).casefold()
    return " ".join(unicodedata.normalize("NFC", folded).split())


def _refuse(name: str, expected: str) -> ValueError:
    return ValueError(f"{name} must be {expected}")


class Source(StrEnum):
    """Where an ISIN or an exchange came from. Declared in order of precedence."""

    OVERRIDE = "override"
    BROKER = "broker"
    MAPPING = "mapping"
    TRANSACTIONS = "transactions"
    LISTING = "listing"  # the one known listing with the ISIN and currency
    WATCHLIST = "watchlist"
    BENCHMARK = "benchmark"


class Unresolved(StrEnum):
    """Why a source has no instrument."""

    MISSING_ISIN = "missing_isin"
    AMBIGUOUS_ISIN = "ambiguous_isin"
    MISSING_MARKET = "missing_market"
    UNKNOWN_MARKET = "unknown_market"
    AMBIGUOUS_EXCHANGE = "ambiguous_exchange"
    MISSING_CURRENCY = "missing_currency"
    CONFLICTING_OVERRIDES = "conflicting_overrides"


class SleeveProblem(StrEnum):
    """Why a held instrument has no sleeve."""

    MISSING_TYPE = "missing_type"
    NO_SLEEVE_RULE = "no_sleeve_rule"
    CONFLICTING_SLEEVE_RULES = "conflicting_sleeve_rules"


class NoteKind(StrEnum):
    """Something `status` says about a source, without making it unresolved."""

    INVALID_ISIN = "invalid_isin"  # the broker's ISIN failed the check digit


@dataclass(frozen=True, kw_only=True)
class Identity:
    """ISIN, exchange and currency. A past instrument has no exchange (`mic` None)."""

    isin: str
    mic: str | None
    currency: str

    def __post_init__(self) -> None:
        if not isin_is_valid(self.isin):
            raise _refuse("isin", "an ISIN with a valid check digit")
        if self.mic is not None and not _MIC.fullmatch(self.mic):
            raise _refuse("mic", "four capital letters or digits, or None")
        if not isinstance(self.currency, str) or not _CURRENCY.fullmatch(self.currency):
            raise _refuse("currency", "three capital letters")

    @property
    def is_past(self) -> bool:
        return self.mic is None


@dataclass(frozen=True, kw_only=True)
class ReferenceFields:
    """What the investor says an instrument is. Unset is None, never a guess."""

    type: str | None = None
    etf_kind: str | None = None
    sector: str | None = None
    country: str | None = None
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.type is not None and self.type not in _TYPES:
            raise _refuse("type", "stock or etf")
        if self.etf_kind is not None and self.etf_kind not in _ETF_KINDS:
            raise _refuse("etf_kind", "broad or narrow")
        if self.etf_kind is not None and self.type != ETF:
            raise _refuse("etf_kind", "set only with type etf")


def effective_etf_kind(fields: ReferenceFields) -> str | None:
    """The kind the policy sees: an ETF without `etf_kind` is narrow, the stricter."""
    if fields.type != ETF:
        return None
    return fields.etf_kind or NARROW


@dataclass(frozen=True, kw_only=True)
class Instrument:
    """One listing, or a past instrument. `id` is None until it is stored."""

    id: int | None
    identity: Identity
    name: str | None
    ticker: str | None
    reference: ReferenceFields
    isin_source: Source | None
    exchange_source: Source | None  # None exactly while the instrument is past
    tracked_only: bool
    on_watchlist: bool
    sleeve: str | None
    sleeve_problem: SleeveProblem | None

    def __post_init__(self) -> None:
        if self.is_past:
            if self.exchange_source is not None:
                raise _refuse("exchange_source", "None for a past instrument")
            if self.tracked_only or self.sleeve or self.sleeve_problem:
                raise ValueError("a past instrument has no sleeve or tracked-only mark")
        elif self.exchange_source is None:
            raise _refuse("exchange_source", "set for an instrument with an exchange")
        if self.sleeve is not None and self.sleeve_problem is not None:
            raise _refuse("sleeve", "set only without a sleeve problem")

    @property
    def is_past(self) -> bool:
        return self.identity.is_past


@dataclass(frozen=True, kw_only=True)
class HoldingRef:
    """A stored holding row."""

    snapshot_id: int
    row_number: int


@dataclass(frozen=True, kw_only=True)
class TransactionRef:
    """A stored transaction."""

    transaction_id: int


type SourceRef = HoldingRef | TransactionRef


@dataclass(frozen=True, kw_only=True)
class Link:
    """The instrument of one source, or the reason it has none."""

    source: SourceRef
    identity: Identity | None = None
    reason: Unresolved | None = None
    isin_source: Source | None = None
    exchange_source: Source | None = None

    def __post_init__(self) -> None:
        if (self.identity is None) == (self.reason is None):
            raise ValueError("a link has exactly one of identity and reason")
        if self.identity is None:
            if self.isin_source is not None or self.exchange_source is not None:
                raise ValueError("an unresolved link has no source of an ISIN")
        elif self.isin_source is None:
            raise _refuse("isin_source", "set for a link to an instrument")
        elif self.identity.is_past != (self.exchange_source is None):
            raise _refuse("exchange_source", "set exactly when there is an exchange")


@dataclass(frozen=True, kw_only=True)
class HoldingSource:
    """A stored holding row, as resolution reads it."""

    ref: HoldingRef
    broker: str
    account_id: int
    name: str
    isin: str | None
    ticker: str | None
    market_text: str | None  # the broker's text for the exchange
    currency: str
    is_current: bool  # the row is in its account's current snapshot


@dataclass(frozen=True, kw_only=True)
class TransactionSource:
    """A stored transaction that needs an instrument."""

    ref: TransactionRef
    broker: str
    account_id: int
    type: str
    name: str | None
    isin: str | None
    ticker: str | None
    price_currency: str | None


@dataclass(frozen=True, kw_only=True)
class OverrideEntry:
    """One entry of the overrides file, as resolution reads it."""

    position: int  # in the file, from 1
    match_on: str  # name, ticker or isin
    match: str
    isin: str | None = None
    exchange: str | None = None
    reference: ReferenceFields = field(default_factory=ReferenceFields)


@dataclass(frozen=True, kw_only=True)
class ListedInstrument:
    """A watchlist entry, or a benchmark: an instrument given in the settings."""

    name: str
    identity: Identity
    reference: ReferenceFields = field(default_factory=ReferenceFields)


@dataclass(frozen=True, kw_only=True)
class BenchmarkEntry:
    market: str
    instrument: ListedInstrument


@dataclass(frozen=True, kw_only=True)
class ResolutionInputs:
    """Everything `resolve` reads, as plain values: no settings object."""

    holdings: tuple[HoldingSource, ...] = ()
    transactions: tuple[TransactionSource, ...] = ()
    overrides: tuple[OverrideEntry, ...] = ()
    watchlist: tuple[ListedInstrument, ...] = ()
    benchmarks: tuple[BenchmarkEntry, ...] = ()
    # Per broker, its market text to MIC map
    markets: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    research_markets: frozenset[str] = frozenset()
    tracked_only_markets: frozenset[str] = frozenset()
    sleeve_rules: Mapping[str, str] = field(default_factory=dict)
    stored: tuple[Instrument, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Note:
    kind: NoteKind
    source: SourceRef


@dataclass(frozen=True, kw_only=True)
class Resolution:
    """What resolution wants stored. Ids of new instruments are left to the store.

    `instruments` holds every instrument wanted after the run: each stored one, as it
    now is, and each new one. All lists are in a fixed order.
    """

    instruments: tuple[Instrument, ...]
    links: tuple[Link, ...]
    held: frozenset[Identity]  # linked to a row of a current snapshot
    benchmarks: Mapping[str, Identity] = field(default_factory=dict)
    notes: tuple[Note, ...] = ()


def _ref_key(ref: SourceRef) -> tuple[int, int, int]:
    """A fixed order for sources: holding rows first, then transactions."""
    if isinstance(ref, HoldingRef):
        return 0, ref.snapshot_id, ref.row_number
    return 1, ref.transaction_id, 0


def _identity_key(identity: Identity) -> tuple[str, str, str]:
    # A past instrument comes before the listings of its ISIN and currency
    return identity.isin, identity.mic or "", identity.currency


def _holding_link(
    row: HoldingSource, markets: Mapping[str, Mapping[str, str]], notes: list[Note]
) -> Link:
    """The link of a holding row: its ISIN, its market through the broker's map and
    its currency, in this order, each from the row itself (research R3)."""
    isin = None
    if row.isin is not None and row.isin.strip():
        if isin_is_valid(row.isin):
            isin = row.isin
        else:
            # Kept for `status`, and the row goes on as one without an ISIN
            notes.append(Note(kind=NoteKind.INVALID_ISIN, source=row.ref))
    if isin is None:
        return Link(source=row.ref, reason=Unresolved.MISSING_ISIN)
    text = match_text(row.market_text or "")
    if not text:
        return Link(source=row.ref, reason=Unresolved.MISSING_MARKET)
    mic = markets.get(row.broker, {}).get(text)
    if mic is None:
        return Link(source=row.ref, reason=Unresolved.UNKNOWN_MARKET)
    return Link(
        source=row.ref,
        identity=Identity(isin=isin, mic=mic, currency=row.currency),
        isin_source=Source.BROKER,
        exchange_source=Source.MAPPING,
    )


def _best(sources: list[Source]) -> Source | None:
    """The source that comes first in the order of precedence."""
    order = list(Source)
    return min(sources, key=order.index, default=None)


def _newest[T](
    rows: list[HoldingSource], value: Callable[[HoldingSource], T | None]
) -> T | None:
    """The value of the newest row that has one. A row of a current snapshot comes
    before an older snapshot's, then the later snapshot and row."""
    for row in sorted(
        rows,
        key=lambda r: (r.is_current, r.ref.snapshot_id, r.ref.row_number),
        reverse=True,
    ):
        found = value(row)
        if found is not None:
            return found
    return None


def resolve(inputs: ResolutionInputs) -> Resolution:
    """Link every source to an instrument, or to the reason it has none (research R3).

    Pure, and the same for any order of the sources. Ids of new instruments are left
    to the store. A stored instrument keeps its id; none is dropped or merged.
    """
    markets = {
        broker: {match_text(text): mic for text, mic in table.items()}
        for broker, table in inputs.markets.items()
    }
    notes: list[Note] = []
    rows = sorted(inputs.holdings, key=lambda r: _ref_key(r.ref))
    links = [_holding_link(row, markets, notes) for row in rows]
    by_ref = {row.ref: row for row in rows}

    linked: dict[Identity, list[Link]] = {}
    for link in links:
        if link.identity is not None:
            linked.setdefault(link.identity, []).append(link)
    stored = {i.identity: i for i in inputs.stored}
    wanted: dict[Identity, Instrument] = dict(stored)
    for identity, its_links in linked.items():
        holdings = [
            by_ref[link.source]
            for link in its_links
            if isinstance(link.source, HoldingRef)
        ]
        known = stored.get(identity)
        wanted[identity] = Instrument(
            id=None if known is None else known.id,
            identity=identity,
            name=_newest(holdings, lambda r: r.name),
            ticker=_newest(holdings, lambda r: r.ticker),
            reference=ReferenceFields(),
            isin_source=_best([s for link in its_links if (s := link.isin_source)]),
            exchange_source=_best(
                [s for link in its_links if (s := link.exchange_source)]
            ),
            tracked_only=False,
            on_watchlist=False,
            sleeve=None,
            sleeve_problem=None,
        )
    held = frozenset(
        link.identity
        for link in links
        if link.identity is not None
        and isinstance(link.source, HoldingRef)
        and by_ref[link.source].is_current
    )
    return Resolution(
        instruments=tuple(
            wanted[identity] for identity in sorted(wanted, key=_identity_key)
        ),
        links=tuple(sorted(links, key=lambda link: _ref_key(link.source))),
        held=held,
        notes=tuple(sorted(notes, key=lambda note: _ref_key(note.source))),
    )
