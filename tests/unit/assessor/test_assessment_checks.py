"""The checks of an assessment (spec 039, contracts/assessment.md, "Checks").

Each row of the table has a case. Everything is made up.
"""

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.agents.portfolio_assessor.checks import (
    check_assessment,
)
from agentic_investment_research.domain.research.research import Finding, Gap, Reason
from agentic_investment_research.domain.research.research_checks import (
    ClaimShape,
    Evidenced,
    PointShape,
    ResultShape,
    ToolEvidence,
)
from agentic_investment_research.domain.research.written_figures import PERCENT

AS_OF = date(2026, 12, 11)
INPUT = [
    {
        "rule": "single_stock_cap",
        "isin": "DK0000000019",
        "exchange": "XCSE",
        "status": "over_limit_existing",
        "weight_pct": "10.00",
        "limit_pct": "7.00",
        "reason": None,
        "stale": False,
        "as_of": "2026-12-11",
    },
    {
        "rule": "review_drop",
        "isin": "DK0000000019",
        "exchange": "XCSE",
        "status": "ok",
        "drop_pct": "0.00",
        "limit_pct": "10.00",
        "reason": None,
        "stale": False,
        "as_of": "2026-12-11",
    },
]


def entries() -> list[dict[str, Any]]:
    return [
        {
            "rule": each["rule"],
            "isin": each["isin"],
            "exchange": each["exchange"],
            "status": each["status"],
            "weight_pct": each.get("weight_pct"),
            "drop_pct": each.get("drop_pct"),
            "limit_pct": each["limit_pct"],
        }
        for each in INPUT
    ]


def statement(
    text: str = "Made-up view.",
    indexes: tuple[int, ...] = (0,),
    basis: str | None = None,
) -> dict[str, Any]:
    return {"text": text, "claim_indexes": list(indexes), "basis": basis}


def answer(**changes: Any) -> str:
    return json.dumps(
        {
            "schema_version": "1",
            "category": "watch",
            "instrument_view": [statement()],
            "portfolio_fit": [statement("The weight is 10.00%.", (), "portfolio")],
            "policy_results": entries(),
            "invalidation_conditions": [],
            **changes,
        }
    )


def shape(unknowns: tuple[str, ...] = ()) -> ResultShape:
    point = PointShape("", ())
    claims = (ClaimShape("A claim.", "evidence:1", "2026-12-09", None),)
    return ResultShape("", point, point, (), (), (), unknowns, claims)


EVIDENCE = ToolEvidence(
    numbers=(
        Evidenced(Decimal("10.00"), PERCENT, "get_exposure", "tool:x", "2026-12-11"),
    ),
    dates=frozenset({AS_OF}),
)


def run(
    text: str | None,
    *,
    evidence: ToolEvidence = EVIDENCE,
    unknowns: tuple[str, ...] = (),
) -> tuple[Finding, ...]:
    _, findings = check_assessment(
        text,
        input_results=INPUT,
        evidence=evidence,
        research=shape(unknowns),
        as_of=AS_OF,
    )
    return findings


def test_a_sound_answer_has_no_finding() -> None:
    assessment, findings = check_assessment(
        answer(),
        input_results=INPUT,
        evidence=EVIDENCE,
        research=shape(),
        as_of=AS_OF,
    )

    assert findings == () and assessment is not None


def test_entries_in_another_order_are_accepted() -> None:
    assert run(answer(policy_results=entries()[::-1])) == ()


def test_an_equal_figure_written_shorter_is_accepted() -> None:
    changed = entries()
    changed[0]["weight_pct"] = "10"

    assert run(answer(policy_results=changed)) == ()


@pytest.mark.parametrize("text", [None, "not json", '{"category": "watch"}'])
def test_an_answer_that_is_not_the_schema(text: str | None) -> None:
    assert {each.reason for each in run(text)} == {Reason.SCHEMA_INVALID}


def test_an_unknown_field_name_is_never_repeated() -> None:
    found = run(answer(**{"Made-up secret": 1}))

    assert found == (Finding(Reason.SCHEMA_INVALID, "?"),)


@pytest.mark.parametrize(
    "bad",
    [
        statement(indexes=(), basis=None),
        statement(indexes=(0,), basis="inference"),
        statement(indexes=(1,)),
        statement(indexes=(-1,)),
    ],
)
def test_a_statement_needs_claims_or_a_basis(bad: dict[str, Any]) -> None:
    for field in ("instrument_view", "portfolio_fit"):
        found = run(answer(**{field: [bad]}))

        assert found == (Finding(Reason.BAD_CLAIM_SHAPE, f"{field}[0]"),)


@pytest.mark.parametrize("basis", ["inference", "unknown"])
def test_a_statement_marked_inference_or_unknown_is_accepted(basis: str) -> None:
    assert run(answer(instrument_view=[statement(indexes=(), basis=basis)])) == ()


def test_a_portfolio_basis_is_only_for_the_portfolio_fit() -> None:
    found = run(answer(instrument_view=[statement(indexes=(), basis="portfolio")]))

    assert found == (Finding(Reason.BAD_CLAIM_SHAPE, "instrument_view[0].basis"),)


def altered(**changes: Any) -> list[dict[str, Any]]:
    found = entries()
    found[0].update(changes)
    return found


@pytest.mark.parametrize(
    "results",
    [
        entries()[:1],
        [*entries(), entries()[0]],
        altered(status="ok"),
        altered(weight_pct="9.00"),
        altered(weight_pct=None),
        altered(weight_pct="ten"),
        altered(isin="DK0000000027"),
        altered(limit_pct="8.00"),
    ],
)
def test_other_policy_results_are_a_mismatch(results: list[dict[str, Any]]) -> None:
    assert run(answer(policy_results=results)) == (
        Finding(Reason.POLICY_MISMATCH, "policy_results"),
    )


@pytest.mark.parametrize(
    ("changes", "reason", "path"),
    [
        (
            {"instrument_view": [statement("A weight of 11.00%.")]},
            Reason.UNMATCHED_NUMBER,
            "instrument_view[0].text",
        ),
        (
            {"portfolio_fit": [statement("Since 2026-01-05.")]},
            Reason.UNMATCHED_NUMBER,
            "portfolio_fit[0].text",
        ),
        (
            {"invalidation_conditions": ["A fall of 33.30% would."]},
            Reason.UNMATCHED_NUMBER,
            "invalidation_conditions[0]",
        ),
        (
            {"instrument_view": [statement("The market is in a downtrend.")]},
            Reason.UNMATCHED_LABEL,
            "instrument_view[0].text",
        ),
        (
            {"instrument_view": [statement("It trades at 10-11 DKK.")]},
            Reason.UNMATCHED_ZONE,
            "instrument_view[0].text",
        ),
        (
            {"invalidation_conditions": ["The price will rise."]},
            Reason.PRICE_PREDICTION,
            "invalidation_conditions[0]",
        ),
    ],
)
def test_texts_hold_only_what_was_given(
    changes: dict[str, Any], reason: Reason, path: str
) -> None:
    assert Finding(reason, path) in run(answer(**changes))


def test_insufficient_evidence_needs_a_gap_or_an_unknown() -> None:
    proposed = answer(category="insufficient_evidence")
    gap = ToolEvidence(
        numbers=EVIDENCE.numbers, gaps=(Gap("get_risk", "x", "unavailable"),)
    )

    assert run(proposed) == (Finding(Reason.CHECK_FAILED, "category"),)
    assert run(proposed, evidence=gap) == ()
    assert run(proposed, unknowns=("A made-up unknown.",)) == ()
