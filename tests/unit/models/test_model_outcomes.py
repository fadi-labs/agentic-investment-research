"""One recorded answer for each outcome, through `classify` (spec 023, T005).

US2-AS1 to US2-AS6 and US2-AS8, SC-007. Every answer is a recording made up for the
test; the expected outcomes come from the outcome table of `contracts/model-client.md`.
"""

import pytest

from agentic_investment_research.application.models.model_responses import (
    Classified,
    classify,
    sanitise_category,
)
from agentic_investment_research.application.transport import ModelRequest, Response
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
    SafetyOutcome,
    TokenUsage,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.support.model_fakes import DEPLOYMENT, scenario_body, scenario_folder


def recorded(name: str) -> Response:
    transport = ReplayModelTransport(scenario_folder(name))
    return transport.send(ModelRequest(DEPLOYMENT, scenario_body(name)))


def classified(name: str) -> Classified:
    return classify(recorded(name))


def test_a_normal_answer_is_completed_and_returns_its_text() -> None:
    result = classified("completed")

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.safety is SafetyOutcome.PASSED
    assert result.text == "Made-up answer."
    assert result.failure_reason is None
    assert result.transient is False


def test_the_usage_is_read_with_reasoning_as_a_detail() -> None:
    assert classified("completed").usage == TokenUsage(12_000, 3_000, 500)


def test_an_answer_with_no_usage_has_none_never_zero() -> None:
    result = classified("no-usage")

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.usage is None


def test_annotations_without_a_block_are_annotated() -> None:
    result = classified("annotated")

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.safety is SafetyOutcome.ANNOTATED
    assert result.categories == ()
    assert result.text == "Made-up answer."


def test_a_400_with_content_filter_is_a_block_with_its_categories() -> None:
    result = classified("blocked-input")

    assert result.outcome is ModelOutcome.BLOCKED_INPUT
    assert result.safety is SafetyOutcome.BLOCKED_INPUT
    assert result.categories == ("jailbreak",)
    assert result.text is None
    assert result.transient is False
    assert result.failure_reason is None


def test_a_category_with_other_characters_is_stored_as_unknown() -> None:
    result = classified("blocked-unknown-category")

    assert result.categories == ("unknown", "indirect_attack")


def test_a_cut_output_is_filtered_and_returns_no_partial_text() -> None:
    result = classified("filtered-output")

    assert result.outcome is ModelOutcome.FILTERED_OUTPUT
    assert result.safety is SafetyOutcome.FILTERED_OUTPUT
    assert result.categories == ("hate",)
    assert result.text is None


def test_a_refusal_is_refused_and_its_text_is_not_kept() -> None:
    result = classified("refused")

    assert result.outcome is ModelOutcome.REFUSED
    assert result.text is None
    assert "refusal" not in repr(result).lower()


def test_a_refusal_wins_over_text() -> None:
    result = classified("refused-with-text")

    assert result.outcome is ModelOutcome.REFUSED
    assert result.text is None


def test_a_cut_at_the_limit_is_incomplete_with_its_partial_text() -> None:
    result = classified("incomplete")

    assert result.outcome is ModelOutcome.INCOMPLETE
    assert result.text == "Made-up partial answer"
    assert result.usage == TokenUsage(50, 4_000, 3_900)


def test_tool_calls_are_names_only() -> None:
    result = classified("tool-call")

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.tool_calls == ("get_news",)
    assert "MADE-UP ARGUMENT" not in repr(result)


@pytest.mark.parametrize(
    ("scenario", "reason", "transient"),
    [
        ("unauthorized", FailureReason.SIGN_IN, False),
        ("forbidden", FailureReason.PERMISSION, False),
        ("rate-limited", FailureReason.RATE_LIMIT, True),
        ("server-error", FailureReason.SERVICE_ERROR, True),
        ("bad-request", FailureReason.BAD_REQUEST, False),
        ("unreadable", FailureReason.UNREADABLE_ANSWER, False),
        ("unknown-status", FailureReason.UNREADABLE_ANSWER, False),
    ],
)
def test_a_service_problem_is_failed_with_a_reason_from_the_list(
    scenario: str, reason: FailureReason, transient: bool
) -> None:
    result = classified(scenario)

    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is reason
    assert result.safety is SafetyOutcome.PASSED
    assert result.text is None
    assert result.usage is None
    assert result.transient is transient


@pytest.mark.parametrize("status", [404, 409, 422])
def test_another_4xx_is_a_bad_request_and_is_not_transient(status: int) -> None:
    result = classify(Response(status, {}, "{}"))

    assert result.failure_reason is FailureReason.BAD_REQUEST
    assert result.transient is False


@pytest.mark.parametrize("status", [500, 502, 599])
def test_every_5xx_is_a_transient_service_error(status: int) -> None:
    result = classify(Response(status, {}, ""))

    assert result.failure_reason is FailureReason.SERVICE_ERROR
    assert result.transient is True


@pytest.mark.parametrize("body", ["", "[]", "42", "null", '"text"'])
def test_a_200_that_is_not_an_object_is_unreadable(body: str) -> None:
    result = classify(Response(200, {}, body))

    assert result.failure_reason is FailureReason.UNREADABLE_ANSWER


@pytest.mark.parametrize("status", [100, 301, 302])
def test_a_status_that_is_no_answer_is_unreadable(status: int) -> None:
    assert (
        classify(Response(status, {}, "{}")).failure_reason
        is FailureReason.UNREADABLE_ANSWER
    )


def test_a_400_without_a_readable_body_is_a_bad_request_never_a_block() -> None:
    assert classify(Response(400, {}, "not json")).outcome is ModelOutcome.FAILED
    assert classify(Response(400, {}, '{"error": "content_filter"}')).outcome is (
        ModelOutcome.FAILED
    )


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("hate", "hate"),
        ("indirect_attack", "indirect_attack"),
        ("Violence2", "Violence2"),
        ("self-harm", "unknown"),
        ("a b", "unknown"),
        ("", "unknown"),
        ("x" * 65, "unknown"),
        ("line\nbreak", "unknown"),
        ("hate!", "unknown"),
        (None, "unknown"),
        (3, "unknown"),
    ],
)
def test_category_names_are_cut_to_letters_digits_and_underscores(
    name: object, kept: str
) -> None:
    assert sanitise_category(name) == kept


@pytest.mark.parametrize(
    "scenario",
    [
        "completed",
        "annotated",
        "blocked-input",
        "blocked-unknown-category",
        "filtered-output",
        "refused",
        "refused-with-text",
        "incomplete",
        "tool-call",
        "bad-request",
        "unreadable",
    ],
)
def test_no_answer_text_is_in_the_repr_of_the_result(scenario: str) -> None:
    text = repr(classified(scenario))

    for content in (
        "Made-up answer",
        "Made-up partial",
        "MADE-UP PARTIAL",
        "Made-up refusal",
        "Made-up text",
        "Made-up: ",
        "new-category",
        "MADE-UP ARGUMENT",
    ):
        assert content not in text


def test_every_outcome_but_budget_reached_has_a_recording() -> None:
    reached = {
        classified(name).outcome
        for name in (
            "completed",
            "blocked-input",
            "filtered-output",
            "refused",
            "incomplete",
            "unauthorized",
        )
    }

    assert reached == set(ModelOutcome) - {ModelOutcome.BUDGET_REACHED}


def test_usage_without_reasoning_details_has_reasoning_none_never_zero() -> None:
    body = (
        '{"status":"completed","output":[],'
        '"usage":{"input_tokens":10,"output_tokens":20}}'
    )

    result = classify(Response(200, {}, body))

    assert result.usage == TokenUsage(10, 20, None)
    assert result.usage is not None
    assert result.usage.reasoning_tokens is None


def test_reasoning_tokens_of_zero_are_kept_as_zero() -> None:
    body = (
        '{"status":"completed","output":[],"usage":{"input_tokens":10,'
        '"output_tokens":20,"output_tokens_details":{"reasoning_tokens":0}}}'
    )

    result = classify(Response(200, {}, body))

    assert result.usage == TokenUsage(10, 20, 0)
