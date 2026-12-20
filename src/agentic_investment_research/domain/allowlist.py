"""The one allowlist of the fields a prompt or a tool result may contain (spec 026).

It mirrors the "Allowed" table of `docs/brd/09-data-sent-to-models.md`, which calls it a
security control in code. Prompt builders and the research tools both call `enforce` as
the last step before data can reach a model, so no second list exists (REQ-013).

Plain Python, standard library only. The domain never reads settings: the four values of
`privacy.share_with_models` come in as `Narrowing`, and `allowed_for` can only take
fields out (REQ-005). `enforce` refuses what is not on the list and never drops it, so a
field that was not meant to leave fails a test instead of vanishing.

A tree is a mapping of field names to either a child mapping or `None`, a leaf that holds
a string, a whole number, a boolean or nothing. A list shares the mapping of its element.
Strings are not scanned for values: whoever builds them is responsible for their content.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

type Allowed = Mapping[str, "Allowed | None"]

_LEAF = None  # not a setting: a field that holds a plain value


def _group(*leaves: str, **groups: "Allowed | None") -> dict[str, "Allowed | None"]:
    """A mapping with these leaves and these child groups."""
    tree: dict[str, Allowed | None] = dict.fromkeys(leaves, _LEAF)
    tree.update(groups)
    return tree


# Shared shapes. Each value of a result says where it came from and when it is true or
# became public (REQ-003), and a missing one says why, in `unavailable`
_UNAVAILABLE = _group("reason", "needed", "available")
_SERIES = _group("provider", "adjustment", "first", "last", "retrieved_at")
_PARAMETER = _group("name", "value")
_SOURCED = ("as_of", "published_at", "source_ref", "freshness", "age_days")
_SWING = _group("kind", "session", "price", "confirmed", "label")
_RESULT = {
    "parameters": _PARAMETER,
    "series": _SERIES,
    "unavailable": _UNAVAILABLE,
}

_MARKET_DATA = _group(
    price_history=_group(
        "provider",
        "adjustment",
        "currency",
        "as_of",
        "source_ref",
        "freshness",
        "age_days",
        "first_as_of",
        "last_as_of",
        bars=_group("as_of", "high", "low", "close", "volume", "source_ref"),
        unavailable=_UNAVAILABLE,
    ),
    indicators=_group(
        "name",
        "component",
        "value",
        *_SOURCED,
        **_RESULT,
    ),
    structure=_group(
        market_state=_group(
            "label",
            "confirmed",
            "sessions",
            "top",
            "bottom",
            *_SOURCED,
            **_RESULT,
        ),
        swings=_group(*_SOURCED, points=_SWING, **_RESULT),
    ),
    zones=_group(
        *_SOURCED,
        items=_group(
            "bottom",
            "top",
            "role",
            "strength",
            "confirmed",
            touches=_SWING,
        ),
        **_RESULT,
    ),
    fundamentals=_group(
        figures=_group(
            "concept",
            "period_type",
            "period_end",
            "value",
            "unit",
            *_SOURCED,
        ),
        unavailable=_group("concept", "reason", "source_ref", "as_of"),
    ),
    documents=_group(
        "kind",
        items=_group(
            "kind",
            "title",
            "source_ref",
            "published_at",
            "published_reason",
            "filing_type",
            "language",
            "text",
            "text_reason",
            text_cut=_group("kept_chars", "original_chars"),
        ),
        coverage=_group("state", "reason", "attempted_at", "source_ref"),
    ),
)

_ENTRY = _group("name", "pct")
_ANALYTICS = (
    "twr_pct",
    "mwr_pct",
    "volatility_pct",
    "max_drawdown_pct",
    "beta",
    "top5_weight_pct",
    "effective_holdings",
)
_CORRELATIONS = _group("with", "value")
_ANALYTICS_VALUES = _group(*_ANALYTICS, correlations=_CORRELATIONS)

ALLOWED: Allowed = _group(
    # The envelope of a tool result
    "tool",
    "generated_at",
    "notes",
    shortened=_group("left_out", "limit", "unit"),
    data=_MARKET_DATA,
    # Instrument identity
    instrument=_group(
        "name",
        "ticker",
        "isin",
        "exchange",
        "instrument_type",
        "sector",
        "country",
        "currency",
        "missing",
        "source_ref",
        "as_of",
    ),
    # Public market data, as the `data` of a tool result
    market_data=_MARKET_DATA,
    # Position, per instrument, in relative terms only
    position=_group(
        "held",
        "sleeve",
        "weight_pct",
        "unrealised_gain_pct",
        "average_purchase_price",
        "days_held",
    ),
    # Portfolio context and analytics, in percent
    portfolio=_group(
        exposure=_group(
            by_currency=_ENTRY,
            by_sector=_ENTRY,
            by_region=_ENTRY,
        ),
        policy=_group(
            limits=_group("name", "pct"),
            results=_group("name", "pct", "status"),
        ),
        simulation=_group(before=_ENTRY, after=_ENTRY),
        analytics=_group(
            *_ANALYTICS,
            correlations=_CORRELATIONS,
            before=_ANALYTICS_VALUES,
            after=_ANALYTICS_VALUES,
        ),
    ),
    journeys=_group(
        journey_b=_group("amount_pct_of_portfolio"),
        journey_c=_group("part_of_holding_pct", "part_of_portfolio_pct"),
    ),
)

# The categories of the "Allowed" table of brd/09 and the paths of the tree that hold
# each. A test reads the table and fails when the two differ.
ALLOWED_CATEGORIES: Mapping[str, tuple[str, ...]] = {
    "Instrument identity": ("instrument",),
    "Public market data": ("market_data",),
    "Position, per instrument": ("position",),
    "Portfolio context": (
        "portfolio.exposure",
        "portfolio.policy",
        "portfolio.simulation",
    ),
    "Portfolio analytics": ("portfolio.analytics",),
    "Journey B": ("journeys.journey_b",),
    "Journey C": ("journeys.journey_c",),
}

# The categories of the "Never sent" table of brd/09, each with field names that must
# be refused wherever they appear. Used only by tests: nothing is checked against these
# names at run time, because the tree is a list of what is allowed.
NEVER_SENT: Mapping[str, tuple[str, ...]] = {
    "Identity": (
        "account_number",
        "account_id",
        "account_label",
        "user_name",
        "email",
        "api_key",
    ),
    "Size": ("quantity", "market_value", "amount", "total_portfolio_value"),
    "Money flows": (
        "cost_basis",
        "realised_gain",
        "cash_balance",
        "dividend_amount",
        "fees",
    ),
    "Raw data": ("transactions", "broker_export", "contract_note_number", "lots"),
}


@dataclass(frozen=True)
class Narrowing:
    """The four values of `privacy.share_with_models`. True keeps the fields."""

    purchase_price_per_share: bool = True
    unrealised_gain_pct: bool = True
    days_held: bool = True
    weights: bool = True


# What each value turns off, as paths of the tree. `weights` takes the weight of the
# position and the two groups made of weights of the portfolio.
_TURNED_OFF: Mapping[str, tuple[str, ...]] = {
    "purchase_price_per_share": ("position.average_purchase_price",),
    "unrealised_gain_pct": ("position.unrealised_gain_pct",),
    "days_held": ("position.days_held",),
    "weights": (
        "position.weight_pct",
        "portfolio.exposure",
        "portfolio.simulation",
    ),
}


def _without(tree: Allowed, path: Sequence[str]) -> dict[str, "Allowed | None"]:
    """A copy of the tree with the path taken out. Nothing is ever added."""
    first, *rest = path
    copy: dict[str, Allowed | None] = {}
    for name, child in tree.items():
        if name != first:
            copy[name] = child
        elif rest and child is not None:
            copy[name] = _without(child, rest)
    return copy


def allowed_for(narrowing: Narrowing) -> Allowed:
    """The tree with the fields that the narrowing turns off taken out. Always a subset
    of `ALLOWED`; no value of the setting adds a field (REQ-005)."""
    tree: Allowed = ALLOWED
    for flag, paths in _TURNED_OFF.items():
        if not getattr(narrowing, flag):
            for path in paths:
                tree = _without(tree, path.split("."))
    return {name: child for name, child in tree.items()}


class DisallowedField(Exception):
    """A payload has a field that is not on the allowlist. The message is the path of
    the field and nothing else: never a value."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


def _walk(value: object, node: Allowed | None, path: str) -> None:
    if isinstance(value, Mapping):
        if node is None:
            raise DisallowedField(path)  # an object where a plain value belongs
        for name in value:
            if not isinstance(name, str) or name not in node:
                raise DisallowedField(_join(path, str(name)))
            _walk(value[name], node[name], _join(path, name))
    elif isinstance(value, list | tuple):
        for item in value:
            _walk(item, node, f"{path}[]")
    elif value is None:
        return
    elif isinstance(value, str | int):
        # `bool` is an `int`. A float, a `Decimal` and bytes are not JSON text or whole
        # numbers, so they are refused rather than guessed at
        if node is not None:
            raise DisallowedField(path)  # a plain value where a group belongs
    else:
        raise DisallowedField(path)


def enforce(payload: object, allowed: Allowed) -> None:
    """Raise `DisallowedField` with the path of the first field of the payload that is
    not in the tree, at any depth and inside lists. Returns nothing: the payload is
    never changed."""
    _walk(payload, allowed, "")
