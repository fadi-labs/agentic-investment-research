"""The contract test on the assessment (spec 039, REQ-002, US2-AS5)."""

from typing import Any, get_args

from agentic_investment_research.agents.portfolio_assessor.schema import (
    SCHEMA_VERSION,
    Assessment,
)
from agentic_investment_research.domain.policy.recommendation import Category
from tests.support.agent_schema_contract import assert_schema_contract

# Raised on purpose, together with SCHEMA_VERSION, when the assessment's fields change
ASSESSMENT_FIELDS_HASH = (
    "5c2daefb7569aa68c21ae6d66d7a4cce0f5e1198b96c38a7cc6eb2448b69af9f"
)

STATEMENT = {"text": "Made-up.", "claim_indexes": [0], "basis": None}
ENTRY = {
    "rule": "review_drop",
    "isin": "DK0000000019",
    "exchange": "XCSE",
    "status": "ok",
    "weight_pct": None,
    "drop_pct": "0.00",
    "limit_pct": "10.00",
}


def good(**changes: Any) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "category": "watch",
        "instrument_view": [STATEMENT],
        "portfolio_fit": [{**STATEMENT, "claim_indexes": [], "basis": "portfolio"}],
        "policy_results": [ENTRY],
        "invalidation_conditions": [],
        **changes,
    }


def without(name: str) -> dict[str, Any]:
    found = good()
    del found[name]
    return found


GOOD = [good(), *(good(category=each.value) for each in Category)]
BAD = [
    good(paper_trade=True),
    good(category="buy"),
    good(instrument_view=[]),
    good(portfolio_fit=[]),
    good(instrument_view=[{**STATEMENT, "basis": "fact"}]),
    good(policy_results=[{**ENTRY, "stale": False}]),
    good(policy_results=[{"rule": "review_drop", "status": "ok"}]),
    good(schema_version="2"),
    without("invalidation_conditions"),
]


def test_the_assessment_meets_the_contract() -> None:
    assert_schema_contract(
        Assessment, GOOD, BAD, SCHEMA_VERSION, ASSESSMENT_FIELDS_HASH
    )


def test_the_category_literal_is_the_domain_categories() -> None:
    values = get_args(Assessment.model_fields["category"].annotation)

    assert list(values) == [each.value for each in Category]
    assert "paper_trade" not in Assessment.model_fields
