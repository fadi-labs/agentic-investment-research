"""The model of a broker mapping file, with every rule within one file (ADR-0011).

A mapping is settings, not domain data. Errors say what is expected at a key path and
never contain a value from the mapping, such as a header name or a column position.
"""

import re
from collections.abc import Callable, Iterable
from typing import Annotated, Any, ClassVar, Literal, LiteralString

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Discriminator,
    Field,
    Strict,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails, PydanticCustomError

from agentic_investment_research.application.settings.settings_models import (
    Market,
    OnlyTrue,
    SettingsModel,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    AMOUNT_FIELDS,
    CURRENCY_FIELDS,
    FIELDS,
    NUMBER_FIELDS,
    REQUIRED_FIELDS,
    ExportKind,
    FxDirection,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import match_text

type Location = tuple[str | int, ...]
type Problem = tuple[Location, str]

# How Pydantic marks the member of a union in an error's location
_TAGS = {"[name]", "[position]", "[type]", "[reversal]", "[id]", "[fingerprint]"}


def _choice(
    accepted: Iterable[object], error: LiteralString, expected: LiteralString
) -> BeforeValidator:
    """Accept one of the values. The message describes them; a tab is invisible."""
    choices = list(accepted)

    def validate(value: object) -> object:
        # Not `in`, which would accept 1 for True
        if any(type(value) is type(c) and value == c for c in choices):
            return value
        raise PydanticCustomError(error, expected)

    return BeforeValidator(validate)


def _whole_number(value: object) -> object:
    """Accept a whole number of 1 or more. `Field(ge=1)` would name the input."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    raise PydanticCustomError("whole_number", "must be a whole number, 1 or more")


def _without_repeats(value: list[Any]) -> list[Any]:
    if len(set(map(repr, value))) < len(value):
        raise PydanticCustomError("duplicate", "must not repeat an entry")
    return value


_DATE_PATTERN = re.compile(r"%(?P<a>\w)(?P<s>[^%\w])%(?P<b>\w)(?P=s)%(?P<c>\w)")


def _date_format(value: object) -> object:
    parts = _DATE_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if value == "iso" or (
        parts and sorted(parts.group("a", "b", "c")) == ["Y", "d", "m"]
    ):
        return value
    raise PydanticCustomError(
        "date_format",
        "must be iso, or %d, %m and %Y once each with one separator, such as %d-%m-%Y",
    )


def _broker_name(value: object) -> object:
    if isinstance(value, str) and re.fullmatch("[a-z0-9_]+", value):
        return value
    raise PydanticCustomError("broker", "must be lower-case letters, digits and _")


def _file_name(value: object) -> object:
    if isinstance(value, str) and re.fullmatch(r"[^/\\]+", value):
        return value
    raise PydanticCustomError(
        "file_name", "must be a file name pattern with * and ?, without a folder"
    )


def _canonical_target(value: TransactionType) -> TransactionType:
    if value is TransactionType.UNCLASSIFIED:
        raise PydanticCustomError(
            "unclassified", "must not be unclassified, which unlisted types become"
        )
    return value


def _tag(map_tag: str, other_tag: str) -> Discriminator:
    """Choose the member of a union by whether the value is a map."""
    return Discriminator(
        lambda value: map_tag if isinstance(value, dict | SettingsModel) else other_tag
    )


_Text = Annotated[str, Field(min_length=1)]
_WholeNumber = Annotated[int, BeforeValidator(_whole_number)]
# Lax, so that the text in the file becomes the enum
_Type = Annotated[TransactionType, Strict(False)]
_Target = Annotated[_Type, AfterValidator(_canonical_target)]
SignRule = Literal["as_is", "negate", "positive", "negative"]
Encoding = Literal["auto", "utf-8", "utf-16"]


class ColumnByPosition(SettingsModel):
    """A column counted from 1, with the header expected there."""

    position: _WholeNumber
    header: _Text


# A header name, or a position with the header expected there
Column = Annotated[
    Annotated[_Text, Tag("[name]")] | Annotated[ColumnByPosition, Tag("[position]")],
    _tag("[position]", "[name]"),
]


class Detect(SettingsModel):
    headers: Annotated[
        list[_Text],
        Field(min_length=2),  # not a setting: a signature has two headers or more
        AfterValidator(_without_repeats),
    ]
    file_name: Annotated[str, BeforeValidator(_file_name)] | None = None


class ReversalTarget(SettingsModel):
    """A broker type whose rows cancel an earlier row of `type`."""

    type: _Target
    reversal: OnlyTrue


TypeTarget = Annotated[
    Annotated[_Target, Tag("[type]")] | Annotated[ReversalTarget, Tag("[reversal]")],
    _tag("[reversal]", "[type]"),
]


class Sensitive(SettingsModel):
    hash: list[Column] = []
    drop: list[Column] = []


class Fingerprint(SettingsModel):
    fingerprint: Annotated[
        list[_Text], Field(min_length=1), AfterValidator(_without_repeats)
    ]


class Cancellation(SettingsModel):
    pair_on: Annotated[list[Column], Field(min_length=1)]


class ReconciliationMapping(SettingsModel):
    """Broker-specific reconciliation allowances."""

    accept_fee_excluded_cost: bool = False


class _KindMapping(SettingsModel):
    """The keys of either export kind."""

    kind: ClassVar[ExportKind]

    detect: Detect
    encoding: Encoding
    separator: Annotated[
        str,
        _choice(["\t", ";", ",", "|"], "separator", 'must be "\\t", ";", "," or "|"'),
    ]
    decimal: Annotated[str, _choice([",", "."], "decimal", 'must be "," or "."')]
    thousands: Annotated[
        str | None,
        _choice([".", ",", " ", None], "thousands", 'must be ".", ",", " " or null'),
    ]
    date_format: Annotated[str, BeforeValidator(_date_format)]
    header_row: _WholeNumber
    columns: dict[str, Column]
    # One currency field, or several: the first one the row fills is used
    currency_of: dict[str, str | Annotated[list[str], Field(min_length=1)]]
    # Amounts left out, with a warning, when the row fills none of their currencies
    drop_without_currency: list[str] = []
    sensitive: Sensitive | None = None

    @model_validator(mode="after")
    def _rules(self) -> "_KindMapping":
        problems = list(self.problems())
        if problems:
            # One error with every problem, so that one message lists them all
            raise PydanticCustomError(
                "mapping_rules", "breaks a rule of the mapping", {"problems": problems}
            )
        return self

    def problems(self) -> Iterable[Problem]:
        """Each broken rule, with its path relative to the kind."""
        yield from self._field_problems()
        yield from self._currency_problems()
        if self.thousands is not None and self.thousands in (
            self.decimal,
            self.separator,
        ):
            yield ("thousands",), "must differ from decimal and separator"
        yield from self._column_problems()
        yield from self._sensitive_problems()

    def read_columns(self) -> list[Column]:
        """The columns the mapping reads besides `columns`."""
        return []

    def _column_problems(self) -> Iterable[Problem]:
        # Only as written: a name and a position can be compared only with a header
        bound = [(f, c) for f, c in self.columns.items() if f in FIELDS[self.kind]]
        for index, (field, column) in enumerate(bound):
            other = next((f for f, c in bound[:index] if same_column(c, column)), None)
            if other is not None:
                yield (
                    ("columns", field),
                    f"must not bind the same column as {other}",
                )

    def _sensitive_problems(self) -> Iterable[Problem]:
        hashed = self.sensitive.hash if self.sensitive else []
        dropped = self.sensitive.drop if self.sensitive else []
        account = self.columns.get("account_ref")
        if account is not None and not _contains(hashed, account):
            yield ("sensitive", "hash"), "must contain the column bound to account_ref"
        if not all(_contains(self.columns.values(), c) for c in hashed):
            yield ("sensitive", "hash"), "must list only columns bound in columns"
        read = [*self.columns.values(), *self.read_columns()]
        if any(_contains(read, c) for c in dropped):
            yield (
                ("sensitive", "drop"),
                "must not list a column that the mapping reads",
            )

    def _field_problems(self) -> Iterable[Problem]:
        if not self.columns.keys() <= FIELDS[self.kind]:
            yield ("columns",), f"must contain only canonical fields of {self.kind}"
        for field in sorted(REQUIRED_FIELDS[self.kind] - self.columns.keys()):
            yield ("columns",), f"must bind {field}"

    def _currency_problems(self) -> Iterable[Problem]:
        amounts = AMOUNT_FIELDS & FIELDS[self.kind]
        for field in sorted(amounts & self.columns.keys()):
            if field not in self.currency_of:
                yield ("currency_of",), f"must give the currency of {field}"
        for field in self.currency_of:
            if field not in amounts or field not in self.columns:
                yield (
                    ("currency_of", field),
                    "must be an amount field that is bound in columns",
                )
            elif not all(
                name in CURRENCY_FIELDS and name in self.columns
                for name in self.currency_fields(field)
            ):
                yield (
                    ("currency_of", field),
                    "must name a currency field that is bound in columns",
                )
        optional = amounts - REQUIRED_FIELDS[self.kind]
        if any(
            field not in optional or field not in self.currency_of
            for field in self.drop_without_currency
        ):
            yield (
                ("drop_without_currency",),
                "must list only optional amount fields that are in currency_of",
            )

    def currency_fields(self, field: str) -> list[str]:
        """The currency fields of an amount field, in the order they are tried."""
        named = self.currency_of[field]
        return [named] if isinstance(named, str) else named


class HoldingsMapping(_KindMapping):
    kind: ClassVar[ExportKind] = ExportKind.HOLDINGS


class TransactionsMapping(_KindMapping):
    kind: ClassVar[ExportKind] = ExportKind.TRANSACTIONS

    types: Annotated[dict[_Text, TypeTarget], Field(min_length=1)]
    signs: dict[_Type, dict[str, SignRule]] | None = None
    fx_direction: Annotated[FxDirection, Strict(False)] | None = None
    dedup: Annotated[
        Annotated[Literal["broker_txn_id"], Tag("[id]")]
        | Annotated[Fingerprint, Tag("[fingerprint]")],
        _tag("[fingerprint]", "[id]"),
    ]
    cancellation: Cancellation | None = None

    def read_columns(self) -> list[Column]:
        return self.cancellation.pair_on if self.cancellation else []

    def problems(self) -> Iterable[Problem]:
        yield from super().problems()
        yield from self._type_problems()
        bound = self.columns.keys()
        if "fx_rate" in bound and self.fx_direction is None:
            yield ("fx_direction",), "must be set when fx_rate is bound"
        if "fx_rate" not in bound and self.fx_direction is not None:
            yield ("fx_direction",), "must not be set unless fx_rate is bound"
        yield from self._dedup_problems()
        for kind, rules in (self.signs or {}).items():
            if not rules.keys() <= NUMBER_FIELDS:
                yield (
                    ("signs", str(kind)),
                    "must name only quantity, fx_rate and amount fields",
                )

    def _type_problems(self) -> Iterable[Problem]:
        seen: set[str] = set()
        for name in self.types:
            normalised = type_key(name)
            if normalised in seen:
                yield (
                    ("types", name),
                    "must not repeat another type in a different case",
                )
            seen.add(normalised)

    def _dedup_problems(self) -> Iterable[Problem]:
        bound = self.columns.keys() & FIELDS[self.kind]
        if self.dedup == "broker_txn_id":
            if "broker_txn_id" not in bound:
                yield (
                    ("dedup",),
                    "must be a fingerprint unless broker_txn_id is bound in columns",
                )
            return
        fields = self.dedup.fingerprint
        if not {"trade_date", "type", "amount"} <= set(fields):
            yield (
                ("dedup", "fingerprint"),
                "must include trade_date, type and amount",
            )
        if not set(fields) <= bound:
            yield (
                ("dedup", "fingerprint"),
                "must list only fields bound in columns",
            )


def type_key(name: str) -> str:
    """Broker types match regardless of case and surrounding spaces."""
    return name.strip().casefold()


def same_column(first: Column, second: Column) -> bool:
    """Tell whether two columns are the same as written: same name or position."""
    if isinstance(first, str) or isinstance(second, str):
        return first == second
    return first.position == second.position


def _contains(columns: Iterable[Column], column: Column) -> bool:
    return any(same_column(c, column) for c in columns)


class BrokerMapping(SettingsModel):
    broker: Annotated[str, BeforeValidator(_broker_name)]
    version: _WholeNumber
    # The broker's text for an exchange, to its MIC (spec 010, research R12)
    markets: Annotated[dict[_Text, Market], Field(min_length=1)]
    reconciliation: ReconciliationMapping | None = None
    holdings: HoldingsMapping | None = None
    transactions: TransactionsMapping | None = None

    @field_validator("markets")
    @classmethod
    def _markets_differ(cls, value: dict[str, str]) -> dict[str, str]:
        if len({match_text(text) for text in value}) < len(value):
            raise PydanticCustomError(
                "market_text",
                "must not hold two market texts that differ only in case or spaces",
            )
        return value

    @model_validator(mode="after")
    def _has_a_kind(self) -> "BrokerMapping":
        if self.holdings is None and self.transactions is None:
            raise PydanticCustomError(
                "no_kind", "must describe holdings, transactions or both"
            )
        return self

    def section(self, kind: ExportKind) -> HoldingsMapping | TransactionsMapping | None:
        return self.holdings if kind is ExportKind.HOLDINGS else self.transactions


# Keys that are safe to show: the mapping's own keys and the canonical vocabulary
_KNOWN_KEYS = (
    {
        name
        for model in (
            BrokerMapping,
            HoldingsMapping,
            TransactionsMapping,
            Detect,
            ColumnByPosition,
            ReversalTarget,
            Sensitive,
            Fingerprint,
            Cancellation,
            ReconciliationMapping,
        )
        for name in model.model_fields
    }
    | FIELDS[ExportKind.HOLDINGS]
    | FIELDS[ExportKind.TRANSACTIONS]
    | {str(t) for t in TransactionType}
)
# A broker type may be named: it is the broker's vocabulary, not the investor's data
_TYPE_NAME = re.compile(r"[\w .-]{1,40}")  # not a setting: as in the parse warnings
_REASONS = {
    "missing": "missing",
    "extra_forbidden": "unknown key",
    "string_type": "must be text",
    "int_type": "must be a whole number",
    "bool_type": "must be true or false",
    "dict_type": "must be a map",
    "model_type": "must be a map",
    "list_type": "must be a list",
    "string_too_short": "must not be empty",
}


def describe(
    error: ValidationError, skip: Callable[[ErrorDetails], bool] = lambda _: False
) -> list[str]:
    """Return each problem as `<key path>: <reason>`, without values.

    `skip` leaves out errors that were already reported another way.
    """
    lines: list[str] = []
    for details in error.errors():
        if details["type"] == "mapping_rules":
            problems: list[Problem] = details["ctx"]["problems"]
            lines += [problem_at((*details["loc"], *path), r) for path, r in problems]
        elif not skip(details):
            lines.append(problem_at(details["loc"], _reason(details)))
    return list(dict.fromkeys(lines))


def _reason(details: ErrorDetails) -> str:
    kind = details["type"]
    if kind in _REASONS:
        return _REASONS[kind]
    ctx = details.get("ctx", {})
    if kind == "too_short":
        return f"must have at least {ctx['min_length']} entries"
    if kind in ("enum", "literal_error"):
        return f"must be {ctx['expected']}".replace("'", "")
    return details["msg"].replace("Input should", "must")


def problem_at(location: Iterable[str | int], reason: str) -> str:
    """Join the path, up to the first key that could be a value from the mapping."""
    shown: list[str] = []
    for part in location:
        if part in _TAGS or part == "[key]":
            continue
        if isinstance(part, int):
            shown.append(str(part))
        elif (
            part in _KNOWN_KEYS
            or (shown[-1:] == ["types"] and _TYPE_NAME.fullmatch(part))
            # A key that no model knows, but not one in a map whose keys are free
            or (reason == "unknown key" and re.fullmatch(r"\w+", part))
        ):
            shown.append(part)
        else:
            reason = (
                "contains an unknown key"
                if reason == "unknown key"
                else f"contains an entry that {reason}"
            )
            break
    return ": ".join(filter(None, [".".join(shown), reason]))
