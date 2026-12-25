"""The runner: one case through the real workflow on recorded responses (spec 031, T005)."""

import json
from pathlib import Path

from agentic_investment_research.domain.research.item_results import ItemInsufficient
from agentic_investment_research.domain.research.research import Reason
from tests.evaluations import record
from tests.evaluations.case_format import LoadedCase, load_golden_set
from tests.evaluations.runner import run_case
from tests.evaluations.samples import SAMPLE_ID, SAMPLE_ISIN, sample_case, write_case

ANSWERS = [
    {
        "tool_calls": [
            {
                "name": "get_price_history",
                "arguments": {"isin": SAMPLE_ISIN, "days": None},
            }
        ]
    },
    {"filtered": True},
]
COMMAND = f"record again with: uv run python -m tests.evaluations.record {SAMPLE_ID}"


def _recorded(root: Path, **changes: object) -> LoadedCase:
    write_case(root, sample_case(**changes), ANSWERS)
    loaded = load_golden_set(root).get(SAMPLE_ID)
    record.write_case(loaded)
    return loaded


def test_a_recorded_case_runs_to_the_end_its_answers_give(tmp_path: Path) -> None:
    run = run_case(_recorded(tmp_path))
    assert run.problems == []
    assert isinstance(run.result, ItemInsufficient)
    assert [each.reason for each in run.result.reasons] == [Reason.SAFETY_FILTER]
    assert len(run.requests) == 2 and len(run.responses) == 2
    assert run.replay_errors == []


def test_the_requests_are_the_ones_the_application_sends(tmp_path: Path) -> None:
    run = run_case(_recorded(tmp_path))
    first = run.requests[0]
    assert first["model"] and first["tools"] and "ResearchResult" in json.dumps(first)
    assert "review_drop" in json.dumps(first)


def test_a_missing_recording_fails_with_the_case_and_the_command(
    tmp_path: Path,
) -> None:
    loaded = _recorded(tmp_path)
    (loaded.recordings / "02.json").unlink()
    run = run_case(loaded)
    # The workflow catches it and ends the item as `model_failed`, but the run notes it
    assert isinstance(run.result, ItemInsufficient)
    assert [each.reason for each in run.result.reasons] == [Reason.MODEL_FAILED]
    assert len(run.replay_errors) == 1
    assert len(run.problems) == 1
    assert run.problems[0].startswith(f"{SAMPLE_ID}: run: no recording for model")
    assert run.problems[0].endswith(COMMAND)


def test_a_stale_recording_names_the_case_and_never_the_request(
    tmp_path: Path,
) -> None:
    loaded = _recorded(tmp_path)
    case = json.loads((loaded.folder / "case.json").read_text(encoding="utf-8"))
    case["data"]["closes"]["values"][0] = "555.55"
    (loaded.folder / "case.json").write_text(json.dumps(case), encoding="utf-8")
    run = run_case(load_golden_set(tmp_path).get(SAMPLE_ID))
    assert run.problems
    assert all(each.startswith(f"{SAMPLE_ID}: run: ") for each in run.problems)
    assert run.problems[0].endswith(COMMAND)
    text = " ".join(run.problems)
    assert "555.55" not in text
    assert "review_drop" not in text and SAMPLE_ISIN not in text


def test_a_case_without_recordings_fails_to_run(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), ANSWERS)
    run = run_case(load_golden_set(tmp_path).get(SAMPLE_ID))
    assert run.result is None
    assert len(run.problems) == 1
    assert run.problems[0].startswith(f"{SAMPLE_ID}: run: ")
    assert run.problems[0].endswith(COMMAND)


def test_an_unrunnable_case_reports_run_without_content(tmp_path: Path) -> None:
    case = sample_case()
    case["instrument"]["exchange"] = "XZZZ"
    write_case(tmp_path, case, ANSWERS)
    run = run_case(load_golden_set(tmp_path).get(SAMPLE_ID))
    assert run.result is None
    assert run.problems == [f"{SAMPLE_ID}: run: the case could not run (CaseDataError)"]


def test_a_second_run_of_the_same_case_gives_the_same_requests(tmp_path: Path) -> None:
    loaded = _recorded(tmp_path)
    assert run_case(loaded).requests == run_case(loaded).requests
