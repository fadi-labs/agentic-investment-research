"""Every golden case through the real workflow on recorded responses (spec 031).

One test for each case folder. It runs the case, applies the eight checks, and its
recordings must equal what the recorder makes now, so none is stale or unused. The messages
hold the case id, the check and a content-free reason.
"""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.domain.research.item_results import ItemAccepted
from tests.evaluations import checks, record
from tests.evaluations.case_format import (
    GoldenSetError,
    LoadedCase,
    load_golden_set,
)
from tests.evaluations.checks import context, evaluate_case, evaluate_set
from tests.evaluations.location import golden_root, shipped_golden_set
from tests.evaluations.runner import record_hint, run_case

try:
    CASES: list[LoadedCase] = list(shipped_golden_set().cases)
    LOAD_ERROR: str | None = None
except GoldenSetError as error:
    CASES, LOAD_ERROR = [], str(error)

CASE = "carlsberg-offer-normal"


def stale_recordings(loaded: LoadedCase) -> list[str]:
    """Recordings that differ from what the recorder makes now, or that no answer uses."""
    case_id = loaded.case.id
    try:
        expected = record.case_documents(loaded)
    except record.RecordError as error:
        return [f"{error}"]
    found = record.recorded_documents(loaded)
    changed = sorted(name for name in expected if found.get(name) != expected[name])
    unused = sorted(set(found) - set(expected))
    problems = []
    if changed:
        problems.append(
            f"{case_id}: recordings: stale or missing files {', '.join(changed)}; "
            f"{record_hint(case_id)}"
        )
    if unused:
        problems.append(
            f"{case_id}: recordings: files that no answer uses {', '.join(unused)}; "
            f"{record_hint(case_id)}"
        )
    return problems


def test_the_golden_set_loads() -> None:
    assert LOAD_ERROR is None, LOAD_ERROR
    assert CASES, "the golden set has no cases"


@pytest.mark.parametrize("loaded", CASES, ids=[each.case.id for each in CASES])
def test_case(loaded: LoadedCase) -> None:
    problems = [str(each) for each in evaluate_case(loaded, context(golden_root()))]
    if not any(": run: " in each for each in problems):
        problems.extend(stale_recordings(loaded))
    assert not problems, "\n".join(problems)


# -- Reporting (spec 031, US3-AS9 and AS10) -------------------------------------------------


def copied(root: Path, source: str, name: str, **changes: Any) -> LoadedCase:
    """A copy of a golden case under another id in a temporary set, with changes to its
    `case.json` (dotted names reach into it). The recordings are copied as they are."""
    target = root / "cases" / name
    shutil.copytree(golden_root() / "cases" / source, target)
    path = target / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    case["id"] = name
    for dotted, value in changes.items():
        node = case
        *parents, last = dotted.split(".")
        for part in parents:
            node = node[part]
        node[last] = value
    path.write_text(json.dumps(case, indent=2, ensure_ascii=False), encoding="utf-8")
    return load_golden_set(root).get(name)


def test_every_violation_of_one_case_is_in_one_failure(tmp_path: Path) -> None:
    loaded = copied(
        tmp_path,
        CASE,
        "two-faults",
        **{"expect.rounds": 3, "expect.unknown_mentions": ["something unsaid"]},
    )
    violations = evaluate_case(loaded, context(golden_root()))
    assert [str(each) for each in violations] == [
        "two-faults: expectation: rounds: 1, the case expects 3",
        "two-faults: expectation: unknown_mentions[0] is not in the unknowns of the result",
    ]


def test_violations_of_different_checks_are_reported_together() -> None:
    run = run_case(shipped_golden_set().get(CASE))
    line = run.loaded.case.data.documents[1].text.splitlines()[0]
    first = {
        **run.requests[0],
        "instructions": run.requests[0]["instructions"] + " 4821.5",
        "input": [
            *run.requests[0]["input"],
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": line}],
            },
        ],
    }
    item = run.result
    assert isinstance(item, ItemAccepted)
    wrong = ResearchResult.model_construct(
        **{**dict(item.result), "schema_version": "2"}
    )
    bad = replace(
        run, requests=[first, *run.requests[1:]], result=replace(item, result=wrong)
    )
    found = checks.check_case(bad, context(golden_root()))
    assert {"schema", "marked_documents", "private_values"} <= {
        each.check for each in found
    }
    assert all(str(each).startswith(f"{CASE}: ") for each in found)
    assert not any(line in str(each) or "4821.5" in str(each) for each in found)


def test_a_broken_case_fails_and_the_others_still_run(tmp_path: Path) -> None:
    copied(tmp_path, CASE, "good-case")
    copied(tmp_path, CASE, "unrunnable-case", **{"instrument.exchange": "XZZZ"})
    copied(tmp_path, CASE, "wrong-case", **{"expect.rounds": 2})
    golden = load_golden_set(tmp_path)
    violations = evaluate_set(golden, context(golden_root()))
    by_case = {each.case_id: [] for each in violations}  # type: dict[str, list[Violation]]
    for each in violations:
        by_case[each.case_id].append(each)
    assert "good-case" not in by_case
    assert [str(each) for each in by_case["unrunnable-case"]] == [
        "unrunnable-case: run: the case could not run (CaseDataError)"
    ]
    assert by_case["wrong-case"][0].check == "expectation"
    assert "rounds: 1, the case expects 2" in by_case["wrong-case"][0].reason


def test_a_case_without_recordings_is_never_counted_as_passed(tmp_path: Path) -> None:
    loaded = copied(tmp_path, CASE, "no-recordings")
    shutil.rmtree(loaded.recordings)
    violations = evaluate_case(loaded, context(golden_root()))
    assert violations and {each.check for each in violations} == {"run"}
    assert all(record_hint("no-recordings") in each.reason for each in violations), [
        str(each) for each in violations
    ]


def test_an_unexpected_error_is_a_violation_with_the_class_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(loaded: LoadedCase) -> None:
        raise RuntimeError("MADE-UP SECRET TEXT OF THE ERROR")

    monkeypatch.setattr(checks, "run_case", explode)
    loaded = copied(tmp_path, CASE, "exploding-case")
    violations = evaluate_case(loaded, context(golden_root()))
    assert [str(each) for each in violations] == [
        "exploding-case: run: the case could not run (RuntimeError)"
    ]


def test_a_check_that_raises_is_a_violation_and_not_a_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(run: Any, ctx: Any) -> list[str]:
        raise RuntimeError("MADE-UP SECRET TEXT OF THE ERROR")

    monkeypatch.setitem(checks.CHECKS, "schema", explode)
    run = run_case(shipped_golden_set().get(CASE))
    found = checks.check_case(run, context(golden_root()))
    assert [str(each) for each in found] == [
        f"{CASE}: schema: the check raised RuntimeError"
    ]
