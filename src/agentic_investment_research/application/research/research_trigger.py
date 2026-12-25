"""The trigger of a research item, and the prompt payload built from it (spec 027).

The trigger is built in code from a Phase 2 policy result: the rule name, the rule's value
and limit as percentages, and the status. Nothing else of the result is taken: not its
`reason` text, its `provenance`, its note or any amount, so nothing here can hold a
quantity, a value in currency or an account (REQ-016, REQ-017).

The prompt payload puts the trigger into the fields that the allowlist of spec 026
already has (`portfolio.policy`, `position.held`, `instrument`, `generated_at`), because
adding a field to the allowlist is not part of this slice. A value that has no place
there stays in the payload under its own name, so the allowlist refuses it and it is
never dropped quietly.

The rule's value is `drop_pct` for the review rule and `weight_pct` for a cap, the
names the allowlist can turn off, and it is left out when `privacy.share_with_models`
turns it off.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.research.research_reader import (
    InstrumentIdentity,
)
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.documents import escape_text
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
)
from agentic_investment_research.domain.research.research import (
    HoldingKind,
    InstrumentProfile,
    Trigger,
)

_PERCENT = Decimal(100)  # not a setting: a fraction written as a percentage
VALUE_KEY = "value_pct"  # not a setting: the names of the values of a policy trigger
LIMIT_KEY = "limit_pct"
STATUS_KEY = "status"


def _percent(fraction: Decimal) -> Decimal:
    """The fraction as a percentage in the shortest plain form: `0.10` is `10`."""
    scaled = fraction * _PERCENT
    if scaled == scaled.to_integral_value():
        return scaled.quantize(Decimal(1))
    return scaled.normalize()


def trigger_from_policy_result(
    result: PolicyResult, kind: HoldingKind, detected_at: datetime, item_id: str
) -> Trigger | None:
    """The trigger of a policy result, or None when it has no instrument or no value."""
    if result.instrument is None or result.value is None:
        return None
    values: dict[str, Decimal | str] = {VALUE_KEY: _percent(result.value)}
    if result.limit is not None:
        values[LIMIT_KEY] = _percent(result.limit)
    values[STATUS_KEY] = result.status.value
    return Trigger(
        id=item_id,
        instrument=result.instrument.isin,
        rule=result.rule.value,
        values=values,
        detected_at=detected_at,
        kind=kind,
    )


def profile_from_identity(who: InstrumentIdentity) -> InstrumentProfile:
    """The public identity of the instrument. Words from outside are escaped like any
    retrieved text."""
    return InstrumentProfile(
        name=None if who.name is None else escape_text(who.name),
        isin=who.isin,
        market=who.exchange,
        currency=who.currency,
        instrument_type=who.instrument_type,
    )


def _text(value: Decimal | str) -> str:
    return f"{value:f}" if isinstance(value, Decimal) else value


def prompt_payload(
    trigger: Trigger, profile: InstrumentProfile, narrowing: Narrowing
) -> dict[str, Any]:
    """The trigger and the profile in the shape of the allowlist."""
    result: dict[str, Any] = {"name": trigger.rule}
    limits: list[dict[str, Any]] = []
    if trigger.rule == PolicyRule.REVIEW_DROP.value:
        value_field, share = "drop_pct", narrowing.unrealised_gain_pct
    else:
        value_field, share = "weight_pct", narrowing.weights
    for key, value in trigger.values.items():
        if key == VALUE_KEY:
            if share:
                result[value_field] = _text(value)
        elif key == STATUS_KEY:
            result[STATUS_KEY] = _text(value)
        elif key == LIMIT_KEY:
            limits.append({"name": trigger.rule, "pct": _text(value)})
        else:
            result[key] = _text(value)  # not on the allowlist: refused, not dropped
    return {
        "generated_at": trigger.detected_at.astimezone(UTC).isoformat(),
        "notes": [
            f"The item was triggered by the rule {trigger.rule}. Its values carry the "
            f"source reference trigger:{trigger.id}."
        ],
        "instrument": {
            "name": profile.name,
            "isin": profile.isin,
            "exchange": profile.market,
            "instrument_type": profile.instrument_type,
            "currency": profile.currency,
            "source_ref": f"instrument:{profile.isin}",
        },
        "position": {"held": trigger.kind is HoldingKind.HOLDING},
        "portfolio": {"policy": {"limits": limits, "results": [result]}},
    }
