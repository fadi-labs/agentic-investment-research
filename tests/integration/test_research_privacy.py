"""No seeded sensitive value reaches a model request of the research agent (spec 027,
T020, REQ-016, REQ-023, SC-009, US8-AS1 to AS3).

An account number, quantities, market values, cost totals and cash are seeded into the
throwaway database beside the public data of the same instrument. The real tools run over
that database, and the real model client sends every request through a capturing
transport. Each captured request (instructions, trigger, profile, tool definitions and the
tool results sent back) is searched for each seeded value. Every name and value is made up.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.research.research_tools import (
    ResearchTools,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.allowlist import NEVER_SENT
from agentic_investment_research.domain.research.research import (
    InsufficientEvidence,
    Reason,
    Trigger,
)
from tests.integration.research_support import (
    make_tools,
    settings_for,
)
from tests.support.research_agent_cases import (
    PROFILE,
    SIX,
    TRIGGER,
    Capture,
    ask,
    harness,
    says,
)
from tests.support.research_fakes import SENSITIVE, shipped_settings
from tests.support.research_seed import add_all_public, seed_sensitive

FLAGS = (
    "purchase_price_per_share",
    "unrealised_gain_pct",
    "days_held",
    "weights",
)
# What each flag turns off, by the names it has in the allowlist
TURNED_OFF = {
    "purchase_price_per_share": ("average_purchase_price",),
    "unrealised_gain_pct": ("unrealised_gain_pct", "drop_pct"),
    "days_held": ("days_held",),
    "weights": ("weight_pct", "exposure", "simulation"),
}


@dataclass
class OnlyTools:
    tools: ResearchTools


def narrowed(flag: str | None) -> dict[str, Any]:
    if flag is None:
        return {}
    shared = {name: True for name in FLAGS} | {flag: False}
    return {
        "privacy__share_with_models": type(
            shipped_settings().privacy.share_with_models
        )(**shared)
    }


def run_over_database(
    db: DatabaseSettings, flag: str | None = None, trigger: Trigger = TRIGGER
) -> tuple[Capture, Any]:
    """The agent over the real tools and the seeded database, on a scripted loop."""
    settings = settings_for(db, **narrowed(flag))
    tools = make_tools(db, **narrowed(flag))
    capture = Capture([ask(*SIX), says("{}")])

    outcome = harness(capture, OnlyTools(tools), settings).run(trigger, PROFILE)  # type: ignore[arg-type]
    return capture, outcome


@pytest.fixture
def seeded(migrated: DatabaseSettings) -> DatabaseSettings:  # noqa: F811
    add_all_public(migrated, shipped_settings())
    seed_sensitive(migrated)
    return migrated


def assert_clean(text: str) -> None:
    for name, value in SENSITIVE.items():
        assert value not in text, name
    for names in NEVER_SENT.values():
        for name in names:
            assert f'"{name}"' not in text, name


@pytest.mark.parametrize("flag", [None, *FLAGS])
def test_no_seeded_value_is_in_any_request(
    seeded: DatabaseSettings, flag: str | None
) -> None:
    capture, outcome = run_over_database(seeded, flag)

    assert len(capture.bodies) == 2  # the tools were called and their results sent back
    assert_clean(json.dumps(capture.bodies, ensure_ascii=False))
    assert outcome.call.tool_calls == 4


@pytest.mark.parametrize("flag", FLAGS)
def test_a_narrowed_field_is_absent_and_none_is_added(
    seeded: DatabaseSettings, flag: str
) -> None:
    capture, _ = run_over_database(seeded, flag)
    wide, _ = run_over_database(seeded, None)

    text = json.dumps(capture.bodies)
    for name in TURNED_OFF[flag]:
        assert f'"{name}"' not in text, name
    # Narrowing only takes away: no key of the narrowed requests is new
    assert keys(capture.bodies) <= keys(wide.bodies)


def keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for each in value.values() for k in keys(each)}
    if isinstance(value, list):
        return {k for each in value for k in keys(each)}
    return set()


def test_the_search_finds_a_value_that_does_leak() -> None:
    with pytest.raises(AssertionError):
        assert_clean(json.dumps({"input": [f"balance {SENSITIVE['cash']}"]}))
    with pytest.raises(AssertionError):
        assert_clean(json.dumps({"input": {"account_number": "x"}}))


def test_the_first_request_holds_the_trigger_and_no_amount(
    seeded: DatabaseSettings,
) -> None:
    capture, _ = run_over_database(seeded)

    first = json.dumps(capture.bodies[0], ensure_ascii=False)
    assert "review_drop" in first
    assert "-12.5" in first


def test_a_trigger_value_outside_the_allowlist_ends_check_failed_and_is_not_dropped(
    seeded: DatabaseSettings,
) -> None:
    # By hand on purpose: the builder cannot make a value name that is not on the
    # allowlist, and that shape is what this test needs
    bad = Trigger(
        id=TRIGGER.id,
        instrument=TRIGGER.instrument,
        rule=TRIGGER.rule,
        values={**TRIGGER.values, "unknown_pct": Decimal("7391.25")},
        detected_at=TRIGGER.detected_at,
        kind=TRIGGER.kind,
    )

    capture, outcome = run_over_database(seeded, trigger=bad)

    assert isinstance(outcome, InsufficientEvidence)
    assert [each.reason for each in outcome.reasons] == [Reason.CHECK_FAILED]
    assert outcome.reasons[0].path.startswith("prompt.")
    assert capture.bodies == []  # no request, so nothing was sent
    assert "7391.25" not in repr(outcome)
