"""Instruments: what a holding, a transaction, a watchlist entry or a benchmark is.

An instrument is one listing of a security. Its identity is its ISIN, the MIC of its
exchange and its trading currency, and its id never changes. A past instrument is known
only from transactions: it has an ISIN and a currency but no exchange yet, and is
completed once. Everything here is plain values and pure functions (spec 010,
data-model.md). Errors say what a value must be and never contain the value.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from agentic_investment_research.domain.portfolio.broker_export import (
    NEEDS_INSTRUMENT,
    HoldingRow,
    TransactionRow,
    TransactionType,
)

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
_TWO_OR_MORE = 2  # not a setting: ambiguous means at least two ISINs fit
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
    OVERRIDE_REPLACED_ISIN = (
        "override_replaced_isin"  # an override beat a valid or an invalid one
    )
    CONFLICTING_OVERRIDES = "conflicting_overrides"  # two matching overrides disagree
    UNUSED_OVERRIDE = "unused_override"  # an override that matches no source
    CONFLICTING_REFERENCE = "conflicting_reference"  # two overrides, one field
    REFERENCE_DISAGREES = "reference_disagrees"  # a level below says something else
    UNLISTED_MARKET = "unlisted_market"  # on a MIC in neither market list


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
class SleeveAssignment:
    """The sleeve of an instrument, or why it has none. `tags` are the tags with a
    rule when two of them name different sleeves."""

    sleeve: str | None = None
    problem: SleeveProblem | None = None
    tags: tuple[str, ...] = ()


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
    # The price currency for a transaction that has none; never replaces one
    currency: str | None = None
    reference: ReferenceFields = field(default_factory=ReferenceFields)


@dataclass(frozen=True, kw_only=True)
class ListedInstrument:
    """A watchlist entry, or a benchmark: an instrument given in the settings."""

    name: str
    identity: Identity
    reference: ReferenceFields = field(default_factory=ReferenceFields)
    ticker: str | None = None  # a watchlist entry may give one; a benchmark has none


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
    """Something about a source or an instrument that `status` says without making
    the source unresolved. Which fields are set depends on the kind."""

    kind: NoteKind
    source: SourceRef | None = None  # invalid_isin, override_replaced_isin
    position: int | None = None  # unused_override: the entry's place in the file
    positions: tuple[int, ...] = ()  # conflicting_*: the entries that disagree
    identity: Identity | None = None  # conflicting_reference
    reference_field: str | None = None  # conflicting_reference: which field
    # reference_disagrees: the kinds of source that set the field, the one that decides
    # first and then each that says something else
    sources: tuple[str, ...] = ()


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


def _note_key(
    note: Note,
) -> tuple[
    str,
    tuple[int, int, int],
    int,
    tuple[int, ...],
    tuple[str, ...],
    str,
    tuple[str, ...],
]:
    return (
        note.kind.value,
        _ref_key(note.source) if note.source is not None else (-1, 0, 0),
        note.position or 0,
        note.positions,
        _identity_key(note.identity) if note.identity is not None else ("",),
        note.reference_field or "",
        note.sources,
    )


def _fitting_isins(
    row: HoldingSource, transactions: Sequence[TransactionSource]
) -> set[str]:
    """The distinct ISINs of the transactions that fit the row (see `fill_isin`)."""
    name = match_text(row.name)
    ticker = match_text(row.ticker or "")
    found: set[str] = set()
    for item in transactions:
        if item.account_id != row.account_id or item.price_currency != row.currency:
            continue
        if item.isin is None or not isin_is_valid(item.isin):
            continue
        same_name = bool(name) and match_text(item.name or "") == name
        same_ticker = bool(ticker) and match_text(item.ticker or "") == ticker
        if same_name or same_ticker:
            found.add(item.isin)
    return found


def fill_isin(
    row: HoldingSource, transactions: Sequence[TransactionSource]
) -> str | Unresolved:
    """The one ISIN that the same account's transactions give a holding row (REQ-005).

    A transaction fits when it is of the row's account, has a valid ISIN and the row's
    currency as its price currency, and its name or its ticker equals the row's as
    matching text. A name is never matched to a ticker. Exactly one distinct ISIN
    among the fitting transactions is the answer; none is `missing_isin` and two or
    more are `ambiguous_isin`. Nothing is guessed.
    """
    found = _fitting_isins(row, transactions)
    if len(found) > 1:
        return Unresolved.AMBIGUOUS_ISIN
    return next(iter(found), Unresolved.MISSING_ISIN)


# The canonical types that must carry an ISIN at import (spec 011, research R2). The
# decision follows the type, never the broker's own wording
MUST_CARRY_ISIN = frozenset(  # not a setting: brd/07 rule
    {
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.DIVIDEND,
        TransactionType.SPLIT,
        TransactionType.CORPORATE_ACTION,
    }
)


class IsinGapReason(StrEnum):
    """Why a row of a file being imported has no ISIN."""

    MISSING_ISIN = "missing_isin"
    INVALID_ISIN = "invalid_isin"  # it fails the check digit
    AMBIGUOUS_ISIN = "ambiguous_isin"  # two or more ISINs fit; only for a holding
    # Overrides that match the row give two or more different ISINs
    CONFLICTING_OVERRIDES = "conflicting_overrides"


@dataclass(frozen=True, kw_only=True)
class IsinGap:
    """One row of a file being imported that must carry an ISIN and has none.

    `type` is the canonical type of a transaction, None for a holding.
    `market_known` is false for a holding whose market text is not in the mapping, so
    that the suggested override also gives the exchange.
    """

    row: int
    reason: IsinGapReason
    name: str | None = None
    ticker: str | None = None
    currency: str | None = None
    market_known: bool = True
    type: TransactionType | None = None
    # How many ISINs fit, for an ambiguous ISIN (at least two), else 0
    fits: int = 0

    def __post_init__(self) -> None:
        if self.row < 1:
            raise _refuse("row", "a row number from 1")
        ambiguous = self.reason is IsinGapReason.AMBIGUOUS_ISIN
        if ambiguous != (self.fits >= _TWO_OR_MORE) or (not ambiguous and self.fits):
            raise _refuse("fits", "two or more for an ambiguous ISIN, else 0")
        if self.type is not None:
            if self.type not in MUST_CARRY_ISIN:
                raise _refuse("type", "one that must carry an ISIN")
            if self.reason is IsinGapReason.AMBIGUOUS_ISIN:
                raise _refuse("type", "unset for an ambiguous ISIN, a holding's")


@dataclass(frozen=True, kw_only=True)
class FillCandidate:
    """A transaction that can give a holding its ISIN (spec 010 REQ-005), stored or in
    the same import batch."""

    name: str | None
    ticker: str | None
    isin: str
    price_currency: str | None

    def __post_init__(self) -> None:
        if not isin_is_valid(self.isin):
            raise _refuse("isin", "a valid ISIN")


@dataclass(frozen=True, kw_only=True)
class GapGroup:
    """The gaps of one instrument in one file: the same name, ticker and currency as
    matching text. The texts and the reason are those of its first row."""

    name: str | None
    ticker: str | None
    currency: str | None
    reason: IsinGapReason
    rows: int
    market_known: bool  # false when any row has a market that is not in the mapping
    types: tuple[TransactionType, ...] = ()  # of a transaction, each once
    fits: int = 0  # of the first row, for an ambiguous ISIN


def group_gaps(gaps: Sequence[IsinGap]) -> tuple[GapGroup, ...]:
    """Group the gaps of one file per instrument, in the order of the first row of
    each (spec 011, research R7)."""
    groups: dict[tuple[str, str, str], list[IsinGap]] = {}
    for found in gaps:
        key = (
            match_text(found.name or ""),
            match_text(found.ticker or ""),
            match_text(found.currency or ""),
        )
        groups.setdefault(key, []).append(found)
    result = []
    for members in groups.values():
        first = members[0]
        result.append(
            GapGroup(
                name=first.name,
                ticker=first.ticker,
                currency=first.currency,
                reason=first.reason,
                rows=len(members),
                market_known=all(m.market_known for m in members),
                types=tuple(dict.fromkeys(m.type for m in members if m.type)),
                fits=first.fits,
            )
        )
    return tuple(result)


def assign_sleeve(
    instrument: "Instrument", rules: Mapping[str, str]
) -> SleeveAssignment:
    """The sleeve of a held instrument from `portfolio.sleeve_rules` (research R9).

    The first step with a rule decides: a key equal to its ISIN; then the keys equal to
    its tags, where two sleeves among them give no sleeve at all; then its type key,
    `stock`, `broad_etf` or `narrow_etf` (an ETF without a kind is narrow). A type
    that nothing sets is never guessed: with no ISIN or tag rule it is
    `missing_type`. A past instrument is never held and gets nothing.
    """
    if instrument.is_past:
        return SleeveAssignment()
    return assign_sleeve_fields(instrument.identity, instrument.reference, rules)


def assign_sleeve_fields(
    identity: Identity,
    reference: ReferenceFields,
    rules: Mapping[str, str],
) -> SleeveAssignment:
    """Assign a sleeve from an exact identity and its resolved reference fields."""
    by_isin = rules.get(identity.isin)
    if by_isin is not None:
        return SleeveAssignment(sleeve=by_isin)
    by_tag = {tag: rules[tag] for tag in reference.tags if tag in rules}
    if len(set(by_tag.values())) > 1:
        return SleeveAssignment(
            problem=SleeveProblem.CONFLICTING_SLEEVE_RULES, tags=tuple(sorted(by_tag))
        )
    if by_tag:
        return SleeveAssignment(sleeve=next(iter(by_tag.values())))
    key = sleeve_type_key(reference)
    if key is None:
        return SleeveAssignment(problem=SleeveProblem.MISSING_TYPE)
    by_type = rules.get(key)
    if by_type is None:
        return SleeveAssignment(problem=SleeveProblem.NO_SLEEVE_RULE)
    return SleeveAssignment(sleeve=by_type)


def sleeve_type_key(reference: ReferenceFields) -> str | None:
    """The key of `sleeve_rules` for an instrument's type, or None while it is unknown:
    `stock`, `broad_etf` or `narrow_etf` (an ETF without a kind is narrow)."""
    if reference.type is None:
        return None
    if reference.type == STOCK:
        return STOCK
    return BROAD_ETF if effective_etf_kind(reference) == BROAD else NARROW_ETF


_PLACEHOLDERS = {  # not a setting: what an override to copy leaves to fill in
    "isin": "<ISIN>",
    "exchange": "<MIC>",
    "currency": "<CCY>",
    "type": "<stock or etf>",
    "etf_kind": "<broad or narrow>",
}
_PLAIN_YAML = re.compile(r"\w[\w ./&-]*")  # not a setting: text safe in a flow map
_NOT_PLAIN_YAML = re.compile(  # not a setting: plain text that YAML reads as a value
    r"(?i)null|true|false|yes|no|on|off|[-+]?[0-9][0-9.]*"
)


@dataclass(frozen=True, kw_only=True)
class OverrideGap:
    """What an override to copy must match, and the fields that are still missing.

    Give a name or a ticker to match a source, or only an ISIN to match an instrument.
    """

    name: str | None = None
    ticker: str | None = None
    isin: str | None = None
    # Of `isin`, `exchange`, `currency`, `type`, `etf_kind`
    missing: tuple[str, ...] = ()


def _yaml_text(value: str) -> str:
    """The value as YAML text in a flow map: plain when that is safe, else quoted."""
    plain = (
        _PLAIN_YAML.fullmatch(value) is not None
        and value == value.strip()
        and not value.endswith("-")
        and _NOT_PLAIN_YAML.fullmatch(value) is None
    )
    return value if plain else json.dumps(value, ensure_ascii=False)


def suggest_override(gap: OverrideGap) -> str | None:
    """The entry to copy into `instrument_overrides.yaml` for a gap (research R11).

    It matches on the name, else the ticker, else the ISIN, and holds only the fields
    that are missing, as placeholders such as `<ISIN>`: a known value is not repeated.
    None when nothing identifies the source or nothing is missing.
    """
    for kind, value in (
        ("name", gap.name),
        ("ticker", gap.ticker),
        ("isin", gap.isin),
    ):
        if value is not None and value.strip():
            match = f"{{{kind}: {_yaml_text(value)}}}"
            break
    else:
        return None
    if not gap.missing:
        return None
    fields = "".join(f", {name}: {_PLACEHOLDERS[name]}" for name in gap.missing)
    return f"{{match: {match}{fields}}}"


def _valid_or_none(isin: str | None) -> str | None:
    return isin if isin is not None and isin_is_valid(isin) else None


def _replaces(broker_isin: str | None, chosen: str) -> bool:
    """Whether an override's ISIN replaces what the broker gave: any text there, valid
    or not, that is not the same ISIN."""
    return (
        broker_isin is not None and bool(broker_isin.strip()) and broker_isin != chosen
    )


@dataclass(frozen=True)
class _Keyed:
    """An override with its match value ready to compare."""

    entry: OverrideEntry
    key: str  # matching text for a name or a ticker; the ISIN itself otherwise

    def matches(self, name: str | None, ticker: str | None, isin: str | None) -> bool:
        match self.entry.match_on:
            case "name":
                return name is not None and match_text(name) == self.key
            case "ticker":
                return ticker is not None and match_text(ticker) == self.key
            case _:
                return isin is not None and isin == self.key


def _key_override(entry: OverrideEntry) -> _Keyed:
    if entry.match_on in ("name", "ticker"):
        return _Keyed(entry, match_text(entry.match))
    return _Keyed(entry, entry.match)


def _isin_reason(isin: str | None) -> IsinGapReason | None:
    """Why the text is no ISIN, or None when it is a valid one."""
    if isin is None or not isin.strip():
        return IsinGapReason.MISSING_ISIN
    return None if isin_is_valid(isin) else IsinGapReason.INVALID_ISIN


def _override_isins(
    keyed: Sequence[_Keyed], name: str | None, ticker: str | None
) -> set[str]:
    """The ISINs that overrides matching the row by name or ticker set. One that sets
    nothing about the ISIN gives none."""
    return {
        k.entry.isin
        for k in keyed
        if k.entry.isin is not None
        and k.entry.match_on in ("name", "ticker")
        and k.matches(name, ticker, None)
    }


def transaction_gaps(
    rows: Sequence[TransactionRow], overrides: Sequence[OverrideEntry]
) -> tuple[IsinGap, ...]:
    """The rows of a transactions file that must carry an ISIN and have none (REQ-003).

    Only the canonical types of `MUST_CARRY_ISIN` can have a gap, whatever the broker
    writes. An override that matches the row by name or ticker and sets `isin` closes
    it, unless overrides that match it set different ISINs: that is a gap with reason
    `conflicting_overrides`. Gaps are in the order of the file.
    """
    keyed = [_key_override(entry) for entry in overrides]
    gaps = []
    for row in rows:
        if row.type not in MUST_CARRY_ISIN:
            continue
        reason = _isin_reason(row.isin)
        if reason is None:
            continue
        given = _override_isins(keyed, row.name, row.ticker)
        if len(given) == 1:
            continue
        if given:
            reason = IsinGapReason.CONFLICTING_OVERRIDES
        gaps.append(
            IsinGap(
                row=row.row_number,
                reason=reason,
                name=row.name,
                ticker=row.ticker,
                currency=row.price.currency if row.price else None,
                type=row.type,
            )
        )
    return tuple(gaps)


def _as_source(row: HoldingRow) -> HoldingSource:
    """The holding row as `fill_isin` reads it. One file is one account, so the account
    is the same for the row and for each candidate."""
    return HoldingSource(
        ref=HoldingRef(snapshot_id=0, row_number=row.row_number),
        broker="",
        account_id=0,
        name=row.name,
        isin=row.isin,
        ticker=row.ticker,
        market_text=row.exchange,
        currency=row.currency,
        is_current=True,
    )


def _as_transaction(index: int, found: FillCandidate) -> TransactionSource:
    return TransactionSource(
        ref=TransactionRef(transaction_id=index),
        broker="",
        account_id=0,
        type="",
        name=found.name,
        isin=found.isin,
        ticker=found.ticker,
        price_currency=found.price_currency,
    )


def holding_gaps(
    rows: Sequence[HoldingRow],
    overrides: Sequence[OverrideEntry],
    candidates: Sequence[FillCandidate],
    markets: Mapping[str, str],
) -> tuple[IsinGap, ...]:
    """The rows of a holdings file without a valid ISIN that nothing else gives (REQ-002).

    Something else gives it when an override that matches the row by name or ticker
    sets `isin`, or when `fill_isin` over the candidates, the account's transactions
    stored or in the same import batch, finds exactly one. Two ISINs that fit are an
    `ambiguous_isin`: nothing is guessed. Overrides that match the row and set different
    ISINs are a `conflicting_overrides` gap, whatever the candidates. `markets` is the
    broker's market text to MIC map, which only decides whether the suggested override
    must give the exchange.
    """
    keyed = [_key_override(entry) for entry in overrides]
    known = {match_text(text) for text in markets}
    fitting = [_as_transaction(i, c) for i, c in enumerate(candidates)]
    gaps = []
    for row in rows:
        reason = _isin_reason(row.isin)
        if reason is None:
            continue
        given = _override_isins(keyed, row.name, row.ticker)
        if len(given) == 1:
            continue
        fits = 0
        if given:
            reason = IsinGapReason.CONFLICTING_OVERRIDES
        else:
            source = _as_source(row)
            filled = fill_isin(source, fitting)
            if not isinstance(filled, Unresolved):
                continue
            if filled is Unresolved.AMBIGUOUS_ISIN:
                reason = IsinGapReason.AMBIGUOUS_ISIN
                fits = len(_fitting_isins(source, fitting))
        gaps.append(
            IsinGap(
                row=row.row_number,
                reason=reason,
                name=row.name,
                ticker=row.ticker,
                currency=row.currency,
                market_known=row.exchange is not None
                and match_text(row.exchange) in known,
                fits=fits,
            )
        )
    return tuple(gaps)


@dataclass(frozen=True)
class _Choice:
    """What the overrides that match one source say about its ISIN, exchange and
    currency."""

    isin: str | None
    exchange: str | None
    currency: str | None
    conflict: bool


def _choose(matched: Sequence[OverrideEntry], *, currency: bool = False) -> _Choice:
    """`currency` says whether the source needs one: only then do the currencies of the
    overrides count, and only then can they disagree."""
    isins = {e.isin for e in matched if e.isin is not None}
    exchanges = {e.exchange for e in matched if e.exchange is not None}
    currencies = {e.currency for e in matched if currency and e.currency is not None}
    return _Choice(
        isin=next(iter(isins)) if len(isins) == 1 else None,
        exchange=next(iter(exchanges)) if len(exchanges) == 1 else None,
        currency=next(iter(currencies)) if len(currencies) == 1 else None,
        conflict=len(isins) > 1 or len(exchanges) > 1 or len(currencies) > 1,
    )


_NEEDS_TYPES = frozenset(t.value for t in NEEDS_INSTRUMENT)


def _needs_instrument(transaction: TransactionSource) -> bool:
    """Its type says so, or it carries an ISIN, a ticker or a name (spec, "Users")."""
    return transaction.type in _NEEDS_TYPES or any(
        (value or "").strip()
        for value in (transaction.isin, transaction.ticker, transaction.name)
    )


@dataclass(frozen=True)
class _Pending:
    """A transaction with its ISIN known, waiting for its currency and exchange."""

    source: TransactionSource
    isin: str
    isin_source: Source
    mic: str | None  # from an override
    # The price currency when it is one, else the override's
    currency: str | None


class _Run:
    """One call of `resolve`: the lookups and the notes it collects."""

    def __init__(self, inputs: ResolutionInputs) -> None:
        self.inputs = inputs
        self.markets = {
            broker: {match_text(text): mic for text, mic in table.items()}
            for broker, table in inputs.markets.items()
        }
        self.overrides = [_key_override(e) for e in inputs.overrides]
        self.used: set[int] = set()  # positions of overrides that matched a source
        self.notes: list[Note] = []

    def matching(
        self, name: str | None, ticker: str | None, isin: str | None
    ) -> list[OverrideEntry]:
        """The overrides that match a source, in the order of the file. `isin` is the
        broker's ISIN and counts only when valid."""
        found = [
            o.entry
            for o in self.overrides
            if o.matches(name, ticker, _valid_or_none(isin))
        ]
        self.used.update(e.position for e in found)
        return sorted(found, key=lambda e: e.position)

    def conflict(
        self,
        ref: SourceRef,
        matched: Sequence[OverrideEntry],
        *,
        currency: bool = False,
    ) -> Link:
        """The link of a source whose overrides disagree, and the entries to name."""
        positions = tuple(
            e.position
            for e in matched
            if e.isin is not None
            or e.exchange is not None
            or (currency and e.currency is not None)
        )
        self.notes.append(
            Note(kind=NoteKind.CONFLICTING_OVERRIDES, source=ref, positions=positions)
        )
        return Link(source=ref, reason=Unresolved.CONFLICTING_OVERRIDES)

    def holding_link(self, row: HoldingSource) -> Link:
        """The link of a holding row: its ISIN, its market through the broker's map
        and its currency, each from an override, else from the row (research R3)."""
        matched = self.matching(row.name, row.ticker, row.isin)
        chosen = _choose(matched)
        if chosen.conflict:
            return self.conflict(row.ref, matched)
        broker_isin = _valid_or_none(row.isin)
        isin_source = Source.BROKER
        if chosen.isin is not None:
            isin, isin_source = chosen.isin, Source.OVERRIDE
            if _replaces(row.isin, isin):
                self.notes.append(
                    Note(kind=NoteKind.OVERRIDE_REPLACED_ISIN, source=row.ref)
                )
        elif broker_isin is not None:
            isin = broker_isin
        else:
            if row.isin is not None and row.isin.strip():
                # Kept for `status`, and the row goes on as one without an ISIN
                self.notes.append(Note(kind=NoteKind.INVALID_ISIN, source=row.ref))
            filled = fill_isin(row, self.inputs.transactions)
            if isinstance(filled, Unresolved):
                return Link(source=row.ref, reason=filled)
            isin, isin_source = filled, Source.TRANSACTIONS
        if chosen.exchange is not None:
            mic, exchange_source = chosen.exchange, Source.OVERRIDE
        else:
            text = match_text(row.market_text or "")
            if not text:
                return Link(source=row.ref, reason=Unresolved.MISSING_MARKET)
            found = self.markets.get(row.broker, {}).get(text)
            if found is None:
                return Link(source=row.ref, reason=Unresolved.UNKNOWN_MARKET)
            mic, exchange_source = found, Source.MAPPING
        return Link(
            source=row.ref,
            identity=Identity(isin=isin, mic=mic, currency=row.currency),
            isin_source=isin_source,
            exchange_source=exchange_source,
        )

    def pending(self, item: TransactionSource) -> _Pending | Link:
        """The ISIN of a transaction (an override, else its own), or why it has none."""
        matched = self.matching(item.name, item.ticker, item.isin)
        price = item.price_currency
        price = price if price and _CURRENCY.fullmatch(price) else None
        # An override's currency is for a transaction that has none (research R3)
        chosen = _choose(matched, currency=price is None)
        if chosen.conflict:
            return self.conflict(item.ref, matched, currency=price is None)
        broker_isin = _valid_or_none(item.isin)
        if chosen.isin is not None:
            isin, isin_source = chosen.isin, Source.OVERRIDE
            if _replaces(item.isin, isin):
                self.notes.append(
                    Note(kind=NoteKind.OVERRIDE_REPLACED_ISIN, source=item.ref)
                )
        elif broker_isin is not None:
            isin, isin_source = broker_isin, Source.BROKER
        else:
            if item.isin is not None and item.isin.strip():
                self.notes.append(Note(kind=NoteKind.INVALID_ISIN, source=item.ref))
            return Link(source=item.ref, reason=Unresolved.MISSING_ISIN)
        return _Pending(
            source=item,
            isin=isin,
            isin_source=isin_source,
            mic=chosen.exchange,
            currency=price or chosen.currency,
        )

    def transaction_links(
        self, listings: set[Identity], past: set[Identity]
    ) -> list[Link]:
        """Link every transaction that needs an instrument (research R3 steps 3 and 4,
        R5). `listings` are the instruments with an exchange that holdings, the
        watchlist, the benchmarks and the stored instruments give; `past` are the
        stored past instruments.

        A price currency comes first. Without one, the currency is the one that the
        ISIN has among the listings, the price currencies of the other transactions and
        the stored past instruments, and only when there is exactly one. The exchange
        is an override's, else the one listing with the ISIN and currency, among those
        above and those that overrides name. Every transaction sees all of these, so
        that the answer depends neither on the order of the transactions nor on
        whether an earlier run stored what this one derives.
        """
        links: list[Link] = []
        waiting: list[_Pending] = []
        for item in sorted(self.inputs.transactions, key=lambda t: _ref_key(t.ref)):
            if not _needs_instrument(item):
                continue
            found = self.pending(item)
            if isinstance(found, Link):
                links.append(found)
            else:
                waiting.append(found)
        currencies: dict[str, set[str]] = {}
        for identity in {*listings, *past}:
            currencies.setdefault(identity.isin, set()).add(identity.currency)
        for pending in waiting:
            if pending.currency is not None:
                currencies.setdefault(pending.isin, set()).add(pending.currency)
        resolved: list[tuple[_Pending, str]] = []
        for pending in waiting:
            if pending.currency is not None:
                resolved.append((pending, pending.currency))
                continue
            options = currencies.get(pending.isin, set())
            if len(options) == 1:
                resolved.append((pending, next(iter(options))))
            else:
                links.append(
                    Link(source=pending.source.ref, reason=Unresolved.MISSING_CURRENCY)
                )
        # A listing that an override names is one for the other transactions as well
        known = set(listings)
        known.update(
            Identity(isin=p.isin, mic=p.mic, currency=currency)
            for p, currency in resolved
            if p.mic is not None
        )
        links.extend(self._transaction_link(p, c, known) for p, c in resolved)
        return links

    @staticmethod
    def _transaction_link(
        pending: _Pending, currency: str, known: set[Identity]
    ) -> Link:
        ref = pending.source.ref
        if pending.mic is not None:
            return Link(
                source=ref,
                identity=Identity(
                    isin=pending.isin, mic=pending.mic, currency=currency
                ),
                isin_source=pending.isin_source,
                exchange_source=Source.OVERRIDE,
            )
        mics = sorted(
            i.mic
            for i in known
            if i.mic is not None and (i.isin, i.currency) == (pending.isin, currency)
        )
        if len(mics) > 1:
            return Link(source=ref, reason=Unresolved.AMBIGUOUS_EXCHANGE)
        return Link(
            source=ref,
            identity=Identity(
                isin=pending.isin, mic=mics[0] if mics else None, currency=currency
            ),
            isin_source=pending.isin_source,
            exchange_source=Source.LISTING if mics else None,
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


type _Origin = HoldingSource | TransactionSource

_FIELDS = ("type", "etf_kind", "sector", "country", "tags")  # not a setting: R8
_LEVEL_NAMES = (  # not a setting: what `status` calls the sources, in the order of R8
    "isin override",
    "ticker override",
    "name override",
    "benchmark",
    "watchlist",
)


def _reference(
    identity: Identity,
    origins: Sequence[_Origin],
    overrides: Sequence[_Keyed],
    listed: Sequence[Sequence[ReferenceFields]],
    notes: list[Note],
) -> ReferenceFields:
    """The reference fields of one instrument (research R8): per field, the first
    level that sets it. Levels are the overrides by ISIN (the instrument's own and the
    broker's ISIN of the sources linked to it), then by ticker, then by name of the
    sources linked to the instrument, then the benchmark entries and the watchlist
    entry with this identity (`listed`, in this order). Two entries of one level with
    different values leave the field empty, and the levels below do not decide it. A
    value that a level below contradicts is noted, naming the kinds of source."""
    tickers = {match_text(o.ticker) for o in origins if o.ticker}
    names = {match_text(o.name) for o in origins if o.name}
    # An override by ISIN speaks for the instrument with that ISIN and for the one that
    # each source it matched ended up linked to, which may be another ISIN
    isins = {identity.isin} | {v for o in origins if (v := _valid_or_none(o.isin))}

    def by(match_on: str, keys: set[str]) -> list[_Entry]:
        return [
            (o.entry.position, o.entry.reference)
            for o in overrides
            if _on_level(o, match_on, keys)
        ]

    levels: list[Sequence[_Entry]] = [
        by("isin", isins),
        by("ticker", tickers),
        by("name", names),
        *([(None, fields) for fields in level] for level in listed),
    ]
    decided: dict[str, Any] = {
        name: _first_value(name, levels, _LEVEL_NAMES, identity, notes)
        for name in _FIELDS
    }
    kind, type_ = decided["etf_kind"], decided["type"]
    if kind is not None and type_ != ETF:
        # A kind alone means an ETF; against another type it cannot stand
        if type_ is None:
            decided["type"] = ETF
        else:
            decided["etf_kind"] = None
    return ReferenceFields(**decided)


def _on_level(override: _Keyed, match_on: str, keys: set[str]) -> bool:
    return override.entry.match_on == match_on and override.key in keys


type _Entry = tuple[int | None, ReferenceFields]  # an override's position, or None


def _values_of(name: str, level: Sequence[_Entry]) -> set[Any]:
    return {
        value
        for _, fields in level
        if (value := getattr(fields, name)) not in (None, ())
    }


def _first_value(
    name: str,
    levels: Sequence[Sequence[_Entry]],
    names: Sequence[str],
    identity: Identity,
    notes: list[Note],
) -> Any:
    empty: Any = () if name == "tags" else None
    for number, level in enumerate(levels):
        values = _values_of(name, level)
        if len(values) == 1:
            (value,) = values
            differing = tuple(
                names[below]
                for below in range(number + 1, len(levels))
                if _values_of(name, levels[below]) - {value}
            )
            if differing:
                notes.append(
                    Note(
                        kind=NoteKind.REFERENCE_DISAGREES,
                        identity=identity,
                        reference_field=name,
                        sources=(names[number], *differing),
                    )
                )
            return value
        if len(values) > 1:
            notes.append(
                Note(
                    kind=NoteKind.CONFLICTING_REFERENCE,
                    identity=identity,
                    reference_field=name,
                    positions=tuple(
                        sorted(
                            position
                            for position, fields in level
                            if position is not None
                            and getattr(fields, name) not in (None, ())
                        )
                    ),
                )
            )
            return empty
    return empty


def _newest_transaction(
    items: Sequence[TransactionSource],
    value: Callable[[TransactionSource], str | None],
) -> str | None:
    for item in sorted(items, key=lambda t: t.ref.transaction_id, reverse=True):
        found = value(item)
        if found:
            return found
    return None


def _completions(
    wanted: set[Identity], stored: Mapping[Identity, Instrument]
) -> dict[Identity, Instrument]:
    """The stored past instruments that this run completes, by their new identity.

    A past instrument is completed when the run needs exactly one identity with an
    exchange for its ISIN and currency, and that identity is not stored yet. With two
    or more it stays past (research R5): choosing one would depend on order.
    """
    found: dict[Identity, Instrument] = {}
    for identity, instrument in stored.items():
        if not identity.is_past:
            continue
        needed = {
            w
            for w in wanted
            if not w.is_past
            and (w.isin, w.currency) == (identity.isin, identity.currency)
        }
        if len(needed) == 1:
            (full,) = needed
            if full not in stored:
                found[full] = instrument
    return found


def resolve(inputs: ResolutionInputs) -> Resolution:
    """Link every source to an instrument, or to the reason it has none (research R3).

    Pure, and the same for any order of the sources. Ids of new instruments are left
    to the store. A stored instrument keeps its id; none is dropped or merged, and a
    past instrument is only completed.
    """
    run = _Run(inputs)
    rows = sorted(inputs.holdings, key=lambda r: _ref_key(r.ref))
    links = [run.holding_link(row) for row in rows]
    by_ref = {row.ref: row for row in rows}
    watched = {entry.identity: entry for entry in inputs.watchlist}
    benchmarked: dict[Identity, list[BenchmarkEntry]] = {}
    for bench in sorted(inputs.benchmarks, key=lambda b: b.market):
        benchmarked.setdefault(bench.instrument.identity, []).append(bench)
    stored = {i.identity: i for i in inputs.stored}

    listings = {link.identity for link in links if link.identity is not None}
    listings.update(watched)
    listings.update(benchmarked)
    # A stored listing stays known when nothing in this run needs it any more, such as
    # a removed watchlist entry: its transactions keep their instrument
    listings.update(i for i in stored if not i.is_past)
    links.extend(run.transaction_links(listings, {i for i in stored if i.is_past}))
    by_transaction = {t.ref: t for t in inputs.transactions}

    linked: dict[Identity, list[Link]] = {}
    for link in links:
        if link.identity is not None:
            linked.setdefault(link.identity, []).append(link)
    needed = {*linked, *watched, *benchmarked}
    held = frozenset(
        link.identity
        for link in links
        if link.identity is not None
        and isinstance(link.source, HoldingRef)
        and by_ref[link.source].is_current
    )
    completed = _completions(needed, stored)
    done = {instrument.identity for instrument in completed.values()}
    listed_markets = inputs.research_markets | inputs.tracked_only_markets
    wanted: dict[Identity, Instrument] = {}
    for identity in sorted(
        {i for i in stored if i not in done} | needed, key=_identity_key
    ):
        known = stored.get(identity) or completed.get(identity)
        its_links = linked.get(identity, [])
        holdings = [
            by_ref[link.source]
            for link in its_links
            if isinstance(link.source, HoldingRef)
        ]
        transactions = [
            by_transaction[link.source]
            for link in its_links
            if isinstance(link.source, TransactionRef)
        ]
        watch = watched.get(identity)
        benches = benchmarked.get(identity, [])
        # Where the holdings, the watchlist and the benchmarks got their ISIN and
        # exchange decides; a transaction speaks only for an instrument without them
        own = [link for link in its_links if isinstance(link.source, HoldingRef)]
        isin_sources = [s for link in own if (s := link.isin_source)]
        exchange_sources = [s for link in own if (s := link.exchange_source)]
        if watch is not None:
            isin_sources.append(Source.WATCHLIST)
            exchange_sources.append(Source.WATCHLIST)
        if benches:
            isin_sources.append(Source.BENCHMARK)
            exchange_sources.append(Source.BENCHMARK)
        if not (own or watch is not None or benches):
            isin_sources = [s for link in its_links if (s := link.isin_source)]
            exchange_sources = [s for link in its_links if (s := link.exchange_source)]
        name = (
            (watch.name if watch is not None else None)
            or (benches[0].instrument.name if benches else None)
            or _newest(holdings, lambda r: r.name)
            or _newest_transaction(transactions, lambda t: t.name)
            or _newest_transaction(transactions, lambda t: t.ticker)
            or (known.name if known is not None else None)
        )
        ticker = (
            _newest(holdings, lambda r: r.ticker)
            or _newest_transaction(transactions, lambda t: t.ticker)
            or (watch.ticker if watch is not None else None)
            or (known.ticker if known is not None else None)
        )
        if identity.mic is not None and identity.mic not in listed_markets:
            run.notes.append(Note(kind=NoteKind.UNLISTED_MARKET, identity=identity))
        wanted[identity] = Instrument(
            id=None if known is None else known.id,
            identity=identity,
            name=name,
            ticker=ticker,
            reference=_reference(
                identity,
                [*holdings, *transactions],
                run.overrides,
                [
                    [b.instrument.reference for b in benches],
                    [watch.reference] if watch is not None else [],
                ],
                run.notes,
            ),
            isin_source=_best(isin_sources) or (known.isin_source if known else None),
            exchange_source=(
                None
                if identity.is_past
                else _best(exchange_sources)
                or (known.exchange_source if known else None)
            ),
            tracked_only=not identity.is_past
            and identity.mic in inputs.tracked_only_markets,
            on_watchlist=watch is not None,
            sleeve=None,
            sleeve_problem=None,
        )
        if identity in held:
            sleeve = assign_sleeve(wanted[identity], inputs.sleeve_rules)
            wanted[identity] = replace(
                wanted[identity], sleeve=sleeve.sleeve, sleeve_problem=sleeve.problem
            )
    isins_wanted = {identity.isin for identity in wanted}
    for entry in inputs.overrides:
        used = entry.position in run.used or (
            entry.match_on == "isin" and entry.match in isins_wanted
        )
        if not used:
            run.notes.append(
                Note(kind=NoteKind.UNUSED_OVERRIDE, position=entry.position)
            )
    return Resolution(
        instruments=tuple(wanted.values()),
        links=tuple(sorted(links, key=lambda link: _ref_key(link.source))),
        held=held,
        benchmarks={e.market: e.instrument.identity for e in inputs.benchmarks},
        notes=tuple(sorted(run.notes, key=_note_key)),
    )
