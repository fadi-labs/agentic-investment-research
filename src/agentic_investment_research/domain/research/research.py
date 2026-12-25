"""The values of the research agent (spec 027, data-model.md).

Plain Python, standard library only. Nothing here holds text that a model wrote: a reason
is a code, a path names a field and never holds its value, and the outcomes carry codes,
names and counts. The result itself is a pydantic type of the agent and is only carried.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal


class HoldingKind(StrEnum):
    HOLDING = "holding"
    WATCHLIST = "watchlist"


class Reason(StrEnum):
    """Why an item ends as "Insufficient evidence". One list; the rest is derived."""

    REFUSED = "refused"
    OUTPUT_TRUNCATED = "output_truncated"
    SAFETY_FILTER = "safety_filter"
    SAFETY_FILTER_INPUT = "safety_filter_input"
    MODEL_FAILED = "model_failed"
    BUDGET_REACHED = "budget_reached"
    TOOL_LIMIT = "tool_limit"
    TIMEOUT = "timeout"
    SCHEMA_INVALID = "schema_invalid"
    UNSOURCED_CLAIM = "unsourced_claim"
    AS_OF_MISMATCH = "as_of_mismatch"
    BAD_CLAIM_SHAPE = "bad_claim_shape"
    UNMATCHED_NUMBER = "unmatched_number"
    UNMATCHED_LABEL = "unmatched_label"
    UNMATCHED_ZONE = "unmatched_zone"
    TECHNICAL_ONLY_BASIS = "technical_only_basis"
    PRICE_PREDICTION = "price_prediction"
    STALE_OR_MISSING_STATED = "stale_or_missing_stated"
    INVALID_TRIGGER = "invalid_trigger"
    CHECK_FAILED = "check_failed"
    # Spec 029: the critic and the workflow
    CRITIC_REJECTED = "critic_rejected"
    CRITIQUE_INVALID = "critique_invalid"
    WORKFLOW_FAILED = "workflow_failed"
    # Spec 039: the assessor's policy results differ from the application's
    POLICY_MISMATCH = "policy_mismatch"


@dataclass(frozen=True)
class Finding:
    """One failed check: its reason and the path of the field, such as
    `claims[3].source_ref`. Never a value or a text."""

    reason: Reason
    path: str


Mark = Literal["unavailable", "stale", "missing", "shortened"]


@dataclass(frozen=True)
class Gap:
    """Something a tool said it could not give: names and paths only."""

    tool: str
    path: str
    mark: Mark


@dataclass(frozen=True)
class InstrumentProfile:
    """The allowlisted public identity of the instrument."""

    name: str | None
    isin: str
    market: str | None
    currency: str
    instrument_type: str | None


@dataclass(frozen=True)
class Trigger:
    """Why an item is researched: the smallest value the agent needs (REQ-017).

    `instrument` is the ISIN. `values` holds percentages (`Decimal`, keys ending in
    `_pct`) and `status`; never an amount, a quantity or an account.
    """

    id: str
    instrument: str
    rule: str
    values: Mapping[str, Decimal | str]
    detected_at: datetime
    kind: HoldingKind


@dataclass(frozen=True)
class CallMeta:
    """What is recorded about the item's model calls, with no prompt or text."""

    agent: str
    version: str
    instructions_hash: str
    schema_version: str
    input_hash: str
    model_calls: int
    tool_calls: int
    outcome: str  # the outcome of the last model call, as slice 2 names it


@dataclass(frozen=True)
class Researched[T]:
    """A validated result, only when no finding exists."""

    result: T
    call: CallMeta
    # The tool results about the item's instrument that the run saw, for the critic's
    # input (spec 029). In memory only: never in a `repr`, record or log
    evidence_items: tuple[Mapping[str, Any], ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class InsufficientEvidence:
    item_id: str
    reasons: tuple[Finding, ...]
    gaps: tuple[Gap, ...]
    call: CallMeta


@dataclass(frozen=True)
class Blocked:
    item_id: str
    categories: tuple[str, ...]
    call: CallMeta


_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
_ITEM_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PERCENT_KEY = re.compile(r"[a-z]+(?:_[a-z]+)*_pct")
_STATUS_KEY = "status"  # not a setting: the name of the policy status in `values`


_ORDER = (
    "trigger.id",
    "trigger.instrument",
    "trigger.rule",
    "trigger.detected_at",
    "trigger.kind",
)


def _value_problem(key: str, value: object) -> bool:
    if key == _STATUS_KEY:
        return not isinstance(value, str)
    return not _PERCENT_KEY.fullmatch(key) or not isinstance(value, Decimal)


def validate_trigger(trigger: Trigger) -> tuple[Finding, ...]:
    """The problems of a trigger, by path. Empty when it is valid (REQ-001)."""
    found: list[str] = []
    if not _ITEM_ID.fullmatch(trigger.id):
        found.append("trigger.id")
    if not _ISIN.fullmatch(trigger.instrument):
        found.append("trigger.instrument")
    if not trigger.rule.strip():
        found.append("trigger.rule")
    if trigger.detected_at.tzinfo is None or trigger.detected_at.utcoffset() is None:
        found.append("trigger.detected_at")
    if not isinstance(trigger.kind, HoldingKind):
        found.append("trigger.kind")
    found.extend(
        f"trigger.values.{key}"
        for key, value in trigger.values.items()
        if _value_problem(key, value)
    )
    order = {path: index for index, path in enumerate(_ORDER)}
    ordered = sorted(found, key=lambda path: order.get(path, len(order)))
    return tuple(Finding(Reason.INVALID_TRIGGER, path) for path in ordered)
