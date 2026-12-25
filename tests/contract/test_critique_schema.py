"""The contract test on the critique (spec 029, T004, REQ-001, REQ-004, US2-AS8)."""

from typing import Any, get_args

from agentic_investment_research.agents.critic.schema import (
    MAX_DETAIL,
    MAX_ISSUES,
    SCHEMA_VERSION,
    CritiqueResult,
    Issue,
)
from agentic_investment_research.domain.research.critic_loop import IssueType, Verdict
from tests.support.agent_schema_contract import (
    assert_schema_contract,
    field_types,
    fields_hash,
)

# Raised on purpose, together with SCHEMA_VERSION, when the critique's fields change
CRITIQUE_FIELDS_HASH = (
    "cf57dd76ab758b41156a4f91b002c95c715b23a00b1d26c78551d6d3cfd271f8"
)


def good(**changes: Any) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "verdict": "revise",
        "issues": [{"type": "stale_data", "detail": "Made-up detail."}],
        **changes,
    }


GOOD = [
    good(),
    good(verdict="accept", issues=[]),
    good(verdict="reject", issues=[{"type": "other", "detail": "Made-up."}]),
    good(issues=[{"type": "missing_bear_case", "detail": "x" * MAX_DETAIL}]),
]
BAD = [
    good(extra_field="MADE-UP"),
    good(verdict="maybe"),
    good(issues=[{"type": "tone", "detail": "Made-up."}]),
    good(issues=[{"type": "other"}]),
    good(issues=[{"type": "other", "detail": "x" * (MAX_DETAIL + 1)}]),
    good(issues=[{"type": "other", "detail": "Made-up."}] * (MAX_ISSUES + 1)),
    {"verdict": "accept", "issues": []},
    good(schema_version="2"),
]


def test_the_critique_meets_the_contract() -> None:
    assert_schema_contract(
        CritiqueResult, GOOD, BAD, SCHEMA_VERSION, CRITIQUE_FIELDS_HASH
    )


def test_the_pinned_fields_are_the_contract_fields() -> None:
    assert field_types(CritiqueResult) == [
        'issues:"array"',
        'issues[].detail:"string"',
        'issues[].type:"string"',
        'schema_version:"string"',
        'verdict:"string"',
    ]
    assert fields_hash(CritiqueResult) == CRITIQUE_FIELDS_HASH


def test_the_limits_are_those_of_the_contract() -> None:
    assert (MAX_ISSUES, MAX_DETAIL) == (12, 500)


def test_the_schema_literals_are_the_domain_verdicts_and_issue_types() -> None:
    verdicts = get_args(CritiqueResult.model_fields["verdict"].annotation)
    types = get_args(Issue.model_fields["type"].annotation)

    assert list(verdicts) == [each.value for each in Verdict]
    assert list(types) == [each.value for each in IssueType]
