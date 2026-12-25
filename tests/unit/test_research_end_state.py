"""`end_state` and `run_checks` (spec 027, T009, REQ-012, REQ-022, US4-AS1 to AS3).

One row for each of the seven outcomes of spec 023, so a new outcome fails here.
"""

import pytest

from agentic_investment_research.domain.model_calls import FailureReason, ModelOutcome
from agentic_investment_research.domain.research.research import Finding, Gap, Reason
from agentic_investment_research.domain.research.research_checks import (
    EndKind,
    ResultShape,
    ToolEvidence,
    end_state,
    run_checks,
    shape_of_nothing,
)

PATH = "outcome"
FINDING = Finding(Reason.UNSOURCED_CLAIM, "claims[0].source_ref")
OTHER = Finding(Reason.UNMATCHED_NUMBER, "summary")


@pytest.mark.parametrize(
    ("outcome", "kind", "reasons"),
    [
        (ModelOutcome.COMPLETED, EndKind.RESEARCHED, ()),
        (ModelOutcome.BLOCKED_INPUT, EndKind.BLOCKED, ()),
        (
            ModelOutcome.BUDGET_REACHED,
            EndKind.INSUFFICIENT,
            (Finding(Reason.BUDGET_REACHED, PATH),),
        ),
        (
            ModelOutcome.REFUSED,
            EndKind.INSUFFICIENT,
            (Finding(Reason.REFUSED, PATH),),
        ),
        (
            ModelOutcome.INCOMPLETE,
            EndKind.INSUFFICIENT,
            (Finding(Reason.OUTPUT_TRUNCATED, PATH),),
        ),
        (
            ModelOutcome.FILTERED_OUTPUT,
            EndKind.INSUFFICIENT,
            (Finding(Reason.SAFETY_FILTER, PATH),),
        ),
        (
            ModelOutcome.FAILED,
            EndKind.INSUFFICIENT,
            (Finding(Reason.MODEL_FAILED, PATH),),
        ),
    ],
)
def test_each_model_outcome_has_one_end(
    outcome: ModelOutcome, kind: EndKind, reasons: tuple[Finding, ...]
) -> None:
    ended = end_state(outcome, ())

    assert (ended.kind, ended.reasons) == (kind, reasons)


def test_every_outcome_of_the_model_client_is_covered_by_a_row() -> None:
    for outcome in ModelOutcome:
        end_state(outcome, ())  # a new outcome that the function does not know fails


def test_a_failed_call_with_the_timeout_reason_ends_as_timeout() -> None:
    ended = end_state(ModelOutcome.FAILED, (), failure=FailureReason.TIMEOUT)

    assert ended.reasons == (Finding(Reason.TIMEOUT, PATH),)


@pytest.mark.parametrize(
    "failure", [FailureReason.RATE_LIMIT, FailureReason.SERVICE_ERROR, None]
)
def test_another_failed_reason_ends_as_model_failed(
    failure: FailureReason | None,
) -> None:
    ended = end_state(ModelOutcome.FAILED, (), failure=failure)

    assert ended.reasons == (Finding(Reason.MODEL_FAILED, PATH),)


def test_findings_with_a_completed_outcome_end_as_insufficient_evidence() -> None:
    ended = end_state(ModelOutcome.COMPLETED, (FINDING,))

    assert ended.kind is EndKind.INSUFFICIENT
    assert ended.reasons == (FINDING,)


def test_several_reasons_are_listed_together_in_order() -> None:
    ended = end_state(ModelOutcome.COMPLETED, (FINDING, OTHER))

    assert ended.reasons == (FINDING, OTHER)


@pytest.mark.parametrize("limit", [Reason.TOOL_LIMIT, Reason.TIMEOUT])
def test_a_limit_reason_wins_and_comes_first(limit: Reason) -> None:
    ended = end_state(ModelOutcome.COMPLETED, (FINDING,), limit=limit)

    assert ended.kind is EndKind.INSUFFICIENT
    assert ended.reasons == (Finding(limit, PATH), FINDING)


def test_a_limit_wins_over_a_block() -> None:
    ended = end_state(ModelOutcome.BLOCKED_INPUT, (), limit=Reason.TIMEOUT)

    assert ended.kind is EndKind.INSUFFICIENT


def test_the_gaps_are_carried_through() -> None:
    gap = Gap("get_news", "data.documents.items[0]", "missing")

    assert end_state(ModelOutcome.REFUSED, (), gaps=(gap,)).gaps == (gap,)


def test_no_result_holds_model_text() -> None:
    ended = end_state(ModelOutcome.COMPLETED, (FINDING,))

    assert all(
        isinstance(each.reason, Reason) and isinstance(each.path, str)
        for each in ended.reasons
    )
    assert set(vars(ended)) == {"kind", "reasons", "gaps"}


# -- run_checks -----------------------------------------------------------------------


def one(finding: Finding):  # type: ignore[no-untyped-def]
    def check(shape: ResultShape, evidence: ToolEvidence) -> tuple[Finding, ...]:
        return (finding,)

    return check


def boom(shape: ResultShape, evidence: ToolEvidence) -> tuple[Finding, ...]:
    raise RuntimeError("SECRET text of a bug 77d1")


def test_every_check_runs_and_all_findings_are_collected() -> None:
    found = run_checks(
        shape_of_nothing(),
        ToolEvidence(),
        (("a", one(FINDING)), ("b", one(OTHER))),
    )

    assert found == (FINDING, OTHER)


def test_a_check_that_raises_becomes_check_failed_and_does_not_hide_another() -> None:
    found = run_checks(
        shape_of_nothing(),
        ToolEvidence(),
        (("first", boom), ("second", one(OTHER))),
    )

    assert found == (Finding(Reason.CHECK_FAILED, "first"), OTHER)
    assert "SECRET" not in repr(found)


def test_no_check_at_all_is_no_finding() -> None:
    assert run_checks(shape_of_nothing(), ToolEvidence(), ()) == ()


def test_a_check_that_raises_is_reported_to_the_hook_with_the_error_only() -> None:
    seen: list[BaseException] = []

    found = run_checks(
        shape_of_nothing(),
        ToolEvidence(),
        (("first", boom), ("second", one(OTHER))),
        seen.append,
    )

    assert found == (Finding(Reason.CHECK_FAILED, "first"), OTHER)
    assert [type(each) for each in seen] == [RuntimeError]


def test_no_hook_is_called_when_no_check_raises() -> None:
    seen: list[BaseException] = []

    run_checks(shape_of_nothing(), ToolEvidence(), (("a", one(FINDING)),), seen.append)

    assert seen == []
