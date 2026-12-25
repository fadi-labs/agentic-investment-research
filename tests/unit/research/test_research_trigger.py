"""The trigger built in code from a policy result (spec 027, T004, REQ-016, REQ-017,
US8-AS4)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.research.research_tools import (
    enforce_prompt_payload,
)
from agentic_investment_research.application.research.research_trigger import (
    profile_from_identity,
    prompt_payload,
    trigger_from_policy_result,
)
from agentic_investment_research.domain.allowlist import DisallowedField, Narrowing
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research import (
    HoldingKind,
    InstrumentProfile,
    Trigger,
    validate_trigger,
)
from tests.support.research_fakes import ISIN, SENSITIVE, identity

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
LISTING = Identity(isin=ISIN, mic="XCSE", currency="DKK")


@dataclass(frozen=True)
class Provenance:
    """What a policy result may carry: here an amount and a quantity that must not
    reach the trigger."""

    quantity: str = SENSITIVE["quantity"]
    market_value: str = SENSITIVE["market_value"]


def policy_result(**changes: Any) -> PolicyResult:
    values: dict[str, Any] = {
        "rule": PolicyRule.REVIEW_DROP,
        "instrument": LISTING,
        "value": Decimal("-0.125"),
        "limit": Decimal("-0.10"),
        "status": PolicyStatus.BREACH,
        "severity": "high",
        "reason": f"Held {SENSITIVE['quantity']} shares worth {SENSITIVE['market_value']}",
        "provenance": (Provenance(),),
        "note": SENSITIVE["cash"],
        **changes,
    }
    return PolicyResult(**values)


def trigger(**changes: Any) -> Trigger:
    made = trigger_from_policy_result(
        policy_result(**changes), HoldingKind.HOLDING, NOW, "t-1"
    )
    assert made is not None
    return made


PROFILE = InstrumentProfile("Synthetic Bank A/S", ISIN, "XCSE", "DKK", "stock")


def test_the_trigger_holds_the_rule_percentages_and_status() -> None:
    made = trigger()

    assert made.id == "t-1"
    assert made.instrument == ISIN
    assert made.rule == "review_drop"
    assert made.values == {
        "value_pct": Decimal("-12.5"),
        "limit_pct": Decimal("-10"),
        "status": "breach",
    }
    assert made.detected_at == NOW
    assert made.kind is HoldingKind.HOLDING
    assert validate_trigger(made) == ()


def test_percentages_are_worked_out_in_code_without_an_exponent() -> None:
    made = trigger(value=Decimal("0.10"), limit=Decimal("0.2500"))

    assert str(made.values["value_pct"]) == "10"
    assert str(made.values["limit_pct"]) == "25"


def test_no_limit_gives_no_limit_value() -> None:
    assert "limit_pct" not in trigger(limit=None).values


@pytest.mark.parametrize("changes", [{"instrument": None}, {"value": None}])
def test_a_result_with_no_instrument_or_no_value_gives_no_trigger(
    changes: dict[str, Any],
) -> None:
    assert (
        trigger_from_policy_result(
            policy_result(**changes), HoldingKind.WATCHLIST, NOW, "t-1"
        )
        is None
    )


def test_no_text_amount_or_quantity_of_the_result_reaches_the_trigger() -> None:
    made = trigger()
    payload = prompt_payload(made, PROFILE, Narrowing())

    text = repr(made) + repr(payload)
    for value in SENSITIVE.values():
        assert value not in text


@pytest.mark.parametrize(
    "narrowing",
    [
        Narrowing(),
        Narrowing(False, False, False, False),
        Narrowing(weights=False),
    ],
)
def test_the_prompt_payload_passes_the_allowlist_in_every_narrowing(
    narrowing: Narrowing,
) -> None:
    enforce_prompt_payload(prompt_payload(trigger(), PROFILE, narrowing), narrowing)


def test_the_prompt_payload_says_what_the_model_needs() -> None:
    payload = prompt_payload(trigger(), PROFILE, Narrowing())

    assert payload["instrument"]["isin"] == ISIN
    assert payload["instrument"]["source_ref"] == f"instrument:{ISIN}"
    assert payload["position"] == {"held": True}
    assert payload["generated_at"] == "2026-12-18T10:00:00+00:00"
    (result,) = payload["portfolio"]["policy"]["results"]
    assert result == {"name": "review_drop", "drop_pct": "-12.5", "status": "breach"}
    assert payload["portfolio"]["policy"]["limits"] == [
        {"name": "review_drop", "pct": "-10"}
    ]
    assert "trigger:t-1" in " ".join(payload["notes"])


@pytest.mark.parametrize(
    ("rule", "field", "flag"),
    [
        (PolicyRule.REVIEW_DROP, "drop_pct", "unrealised_gain_pct"),
        (PolicyRule.SINGLE_STOCK_CAP, "weight_pct", "weights"),
    ],
)
def test_a_turned_off_value_is_not_in_the_prompt_payload(
    rule: PolicyRule, field: str, flag: str
) -> None:
    made = trigger(rule=rule, value=Decimal("0.16"), limit=Decimal("0.10"))

    def result_of(narrowing: Narrowing) -> dict[str, Any]:
        payload = prompt_payload(made, PROFILE, narrowing)
        (result,) = payload["portfolio"]["policy"]["results"]
        return result

    off = Narrowing(**{flag: False})

    assert result_of(Narrowing())[field] == "16"
    assert result_of(off) == {"name": rule.value, "status": "breach"}
    assert "16" not in repr(prompt_payload(made, PROFILE, off)["portfolio"])
    with pytest.raises(DisallowedField):
        enforce_prompt_payload(prompt_payload(made, PROFILE, Narrowing()), off)


def test_a_watchlist_item_is_not_held() -> None:
    made = trigger_from_policy_result(
        policy_result(), HoldingKind.WATCHLIST, NOW, "t-2"
    )
    assert made is not None

    assert prompt_payload(made, PROFILE, Narrowing())["position"] == {"held": False}


def test_a_value_outside_the_allowlist_fails_and_is_never_dropped() -> None:
    odd = Trigger(
        "t-3",
        ISIN,
        "review_drop",
        {"unknown_pct": Decimal(1), "status": "breach"},
        NOW,
        HoldingKind.HOLDING,
    )

    with pytest.raises(DisallowedField) as failure:
        enforce_prompt_payload(prompt_payload(odd, PROFILE, Narrowing()), Narrowing())

    assert failure.value.path == "portfolio.policy.results[].unknown_pct"


def test_the_profile_is_built_from_the_identity_with_words_escaped() -> None:
    who = identity(name="A & B <Bank>")

    profile = profile_from_identity(who)

    assert profile == InstrumentProfile(
        "A &amp; B &lt;Bank&gt;", ISIN, "XCSE", "DKK", "stock"
    )
