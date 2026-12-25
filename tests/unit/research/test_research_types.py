"""The value types of the research agent (spec 027, T003, data-model.md)."""

from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from agentic_investment_research.domain.research.research import (
    Blocked,
    CallMeta,
    Finding,
    Gap,
    HoldingKind,
    InstrumentProfile,
    InsufficientEvidence,
    Reason,
    Researched,
    Trigger,
    validate_trigger,
)

ISIN = "DK0000000019"
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def trigger(**changes: object) -> Trigger:
    values: dict[str, object] = {
        "id": "t-1",
        "instrument": ISIN,
        "rule": "review_drop",
        "values": {
            "value_pct": Decimal("-12.5"),
            "limit_pct": Decimal("-10"),
            "status": "breach",
        },
        "detected_at": NOW,
        "kind": HoldingKind.HOLDING,
        **changes,
    }
    return Trigger(**values)  # type: ignore[arg-type]


def test_a_valid_trigger_has_no_finding() -> None:
    assert validate_trigger(trigger()) == ()


@pytest.mark.parametrize(
    ("changes", "path"),
    [
        ({"detected_at": datetime(2026, 12, 18, 10, 0)}, "trigger.detected_at"),  # noqa: DTZ001
        ({"id": ""}, "trigger.id"),
        ({"id": "has a space"}, "trigger.id"),
        ({"rule": " "}, "trigger.rule"),
        ({"instrument": "not an isin"}, "trigger.instrument"),
        ({"instrument": "dk0000000019"}, "trigger.instrument"),
        ({"kind": "owned"}, "trigger.kind"),
        ({"values": {"value_pct": 12.5}}, "trigger.values.value_pct"),
        ({"values": {"value_pct": True}}, "trigger.values.value_pct"),
        ({"values": {"amount": Decimal(5)}}, "trigger.values.amount"),
        ({"values": {"quantity_pct_x": "1"}}, "trigger.values.quantity_pct_x"),
        ({"values": {"Account": "x"}}, "trigger.values.Account"),
        ({"values": {"status": Decimal(1)}}, "trigger.values.status"),
    ],
)
def test_an_invalid_trigger_is_reported_by_path_only(
    changes: dict[str, object], path: str
) -> None:
    findings = validate_trigger(trigger(**changes))

    assert findings == (Finding(Reason.INVALID_TRIGGER, path),)


def test_a_trigger_with_several_problems_lists_each() -> None:
    findings = validate_trigger(trigger(id="", rule=""))

    assert [each.path for each in findings] == ["trigger.id", "trigger.rule"]


def test_a_value_is_never_in_the_finding() -> None:
    findings = validate_trigger(trigger(values={"amount": Decimal("7391.25")}))

    assert "7391" not in repr(findings)


def test_the_reasons_are_the_listed_codes_once() -> None:
    assert [reason.value for reason in Reason] == [
        "refused",
        "output_truncated",
        "safety_filter",
        "safety_filter_input",
        "model_failed",
        "budget_reached",
        "tool_limit",
        "timeout",
        "schema_invalid",
        "unsourced_claim",
        "as_of_mismatch",
        "bad_claim_shape",
        "unmatched_number",
        "unmatched_label",
        "unmatched_zone",
        "technical_only_basis",
        "price_prediction",
        "stale_or_missing_stated",
        "invalid_trigger",
        "check_failed",
        "critic_rejected",
        "critique_invalid",
        "workflow_failed",
        "policy_mismatch",
    ]


def test_the_holding_kinds() -> None:
    assert [kind.value for kind in HoldingKind] == ["holding", "watchlist"]


def test_an_end_holds_names_codes_and_counts_and_no_text() -> None:
    names = {field.name for field in fields(InsufficientEvidence)}
    assert names == {"item_id", "reasons", "gaps", "call"}
    assert {field.name for field in fields(Blocked)} == {
        "item_id",
        "categories",
        "call",
    }
    assert {field.name for field in fields(Gap)} == {"tool", "path", "mark"}
    assert {field.name for field in fields(Finding)} == {"reason", "path"}


def test_a_researched_outcome_carries_its_result_and_call() -> None:
    call = CallMeta("research", "1", "h" * 64, "1", "i" * 64, 2, 1, "completed")

    outcome = Researched(result="the result", call=call)

    assert outcome.result == "the result"
    assert outcome.call.model_calls == 2


def test_a_profile_is_the_public_identity() -> None:
    profile = InstrumentProfile("Synthetic Bank A/S", ISIN, "XCSE", "DKK", "stock")

    assert {field.name for field in fields(profile)} == {
        "name",
        "isin",
        "market",
        "currency",
        "instrument_type",
    }
