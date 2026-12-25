"""The golden set: its format, its versions and its rules as a whole (spec 031)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.domain.policy.recommendation import Category
from tests.evaluations import record
from tests.evaluations.case_format import (
    GoldenSetError,
    Manifest,
    ManifestError,
    load_golden_set,
    load_portfolio,
    manifest_problems,
    read_manifest,
    updated_manifest,
    write_manifest,
)
from tests.evaluations.location import golden_root, shipped_golden_set
from tests.evaluations.samples import SAMPLE_ID, sample_case, write_case
from tests.support.research_fakes import shipped_settings


def _without(path: str) -> Callable[[dict[str, Any]], None]:
    def edit(case: dict[str, Any]) -> None:
        node = case
        *parents, last = path.split(".")
        for name in parents:
            node = node[name]
        del node[last]

    return edit


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def edit(case: dict[str, Any]) -> None:
        node = case
        *parents, last = path.split(".")
        for name in parents:
            node = node[name]
        node[last] = value

    return edit


def _loaded(tmp_path: Path, edit: Callable[[dict[str, Any]], None]) -> GoldenSetError:
    case = sample_case()
    edit(case)
    write_case(tmp_path, case, folder=SAMPLE_ID)
    with pytest.raises(GoldenSetError) as error:
        load_golden_set(tmp_path)
    return error.value


def test_a_valid_case_loads(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case())
    loaded = load_golden_set(tmp_path)
    assert [each.case.id for each in loaded.cases] == [SAMPLE_ID]
    assert loaded.cases[0].answers[0].tool_calls is not None


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (_set("origin.sources", []), "origin.sources"),
        (_without("origin.sources"), "origin.sources"),
        (_without("origin.licence"), "origin.licence"),
        (_set("origin.licence", " "), "origin.licence"),
        (_set("origin.made_up", []), "origin.made_up"),
        (_without("origin.made_up"), "origin.made_up"),
        (_set("origin.sources", ["not a link"]), "origin.sources"),
    ],
)
def test_a_case_without_origin_is_refused(
    tmp_path: Path, edit: Callable[[dict[str, Any]], None], field: str
) -> None:
    message = str(_loaded(tmp_path, edit))
    assert f"{SAMPLE_ID}: {field}" in message


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (_set("surprise", 1), "surprise"),
        (_set("origin.surprise", 1), "origin.surprise"),
        (_set("data.closes.surprise", 1), "data.closes.surprise"),
        (_set("category", "made_up_category"), "category"),
        (_without("expect"), "expect"),
        (_without("expect.result"), "expect.result"),
        (_set("expect.result", "maybe"), "expect.result"),
        (_set("data.closes.values", [101.5]), "data.closes.values"),
        (_set("trigger.value", -0.125), "trigger.value"),
        (_set("instrument.isin", "DK0000000010"), "instrument.isin"),
        (_set("now", "2026-12-11T08:00:00"), "now"),
        (_set("expect.allowed_tools", ["get_everything"]), "expect.allowed_tools"),
        (_set("category", "injection_attempt"), "origin.planted"),
        (_set("expect.stage", "research"), "expect.stage"),
        (_set("expect.result", "blocked"), "expect.stage"),
    ],
)
def test_a_malformed_case_names_case_and_field(
    tmp_path: Path, edit: Callable[[dict[str, Any]], None], field: str
) -> None:
    message = str(_loaded(tmp_path, edit))
    assert f"{SAMPLE_ID}: {field}" in message


def test_an_id_that_differs_from_its_folder_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case("one-id"), folder="other-folder")
    with pytest.raises(
        GoldenSetError,
        match="one-id: id: differs from the name of its folder, other-folder",
    ):
        load_golden_set(tmp_path)


def test_a_duplicate_id_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case("twin"), folder="twin")
    write_case(tmp_path, sample_case("twin"), folder="twin-copy")
    with pytest.raises(GoldenSetError, match="twin: id: duplicate"):
        load_golden_set(tmp_path)


@pytest.mark.parametrize(
    "answers",
    [
        [{"surprise": True}],
        [{"blocked": "jailbreak", "filtered": True}],
        [{}],
        [{"tool_calls": [{"name": "get_news"}]}],
        [{"filtered": False}],
        {"blocked": "jailbreak"},
    ],
)
def test_malformed_answers_are_refused(
    tmp_path: Path, answers: list[dict[str, Any]]
) -> None:
    write_case(tmp_path, sample_case(), answers)
    with pytest.raises(GoldenSetError, match=f"{SAMPLE_ID}: answers"):
        load_golden_set(tmp_path)


def test_every_problem_of_every_case_is_reported(tmp_path: Path) -> None:
    broken = sample_case("first-broken")
    del broken["origin"]["licence"]
    other = sample_case("second-broken")
    other["category"] = "made_up_category"
    write_case(tmp_path, broken)
    write_case(tmp_path, other)
    message = str(pytest.raises(GoldenSetError, load_golden_set, tmp_path).value)
    assert "first-broken: origin.licence" in message
    assert "second-broken: category" in message


def test_a_case_that_is_not_json_is_refused_without_its_content(
    tmp_path: Path,
) -> None:
    folder = write_case(tmp_path, sample_case())
    (folder / "case.json").write_text('{"made-up secret": ', encoding="utf-8")
    message = str(pytest.raises(GoldenSetError, load_golden_set, tmp_path).value)
    assert f"{SAMPLE_ID}: case.json: not valid JSON" in message
    assert "made-up secret" not in message


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    folder = write_case(tmp_path, sample_case())
    (folder / "answers.json").unlink()
    with pytest.raises(GoldenSetError, match=f"{SAMPLE_ID}: answers.json: missing"):
        load_golden_set(tmp_path)


def test_an_empty_or_missing_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(GoldenSetError, match="no cases"):
        load_golden_set(tmp_path)
    (tmp_path / "cases").mkdir()
    with pytest.raises(GoldenSetError, match="no cases"):
        load_golden_set(tmp_path)
    with pytest.raises(GoldenSetError, match="does not exist"):
        load_golden_set(tmp_path / "nowhere")


def test_a_stray_file_among_the_cases_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case())
    (tmp_path / "cases" / "notes.txt").write_text("made up", encoding="utf-8")
    with pytest.raises(GoldenSetError, match="notes.txt"):
        load_golden_set(tmp_path)


# -- Versions (spec 031, REQ-002) -----------------------------------------------------------


def _two_cases(root: Path) -> None:
    write_case(root, sample_case("first-case"))
    write_case(root, sample_case("second-case"))


def _edited(root: Path, case_id: str, **changes: Any) -> None:
    path = root / "cases" / case_id / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    case.update(changes)
    path.write_text(json.dumps(case, indent=2), encoding="utf-8")


def _recorded(root: Path) -> Manifest:
    manifest = updated_manifest(load_golden_set(root), None)
    write_manifest(root, manifest)
    return manifest


def test_a_new_set_gets_version_one_and_agrees_with_its_manifest(
    tmp_path: Path,
) -> None:
    _two_cases(tmp_path)
    manifest = _recorded(tmp_path)
    assert manifest.version == 1
    assert {each.version for each in manifest.cases.values()} == {1}
    assert manifest_problems(load_golden_set(tmp_path), read_manifest(tmp_path)) == []


def test_the_hash_does_not_depend_on_key_order_or_layout(tmp_path: Path) -> None:
    _two_cases(tmp_path)
    before = _recorded(tmp_path)
    path = tmp_path / "cases" / "first-case" / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(dict(reversed(case.items()))), encoding="utf-8")
    assert updated_manifest(load_golden_set(tmp_path), before) == before


def test_a_changed_case_without_a_higher_version_is_refused(tmp_path: Path) -> None:
    _two_cases(tmp_path)
    _recorded(tmp_path)
    _edited(tmp_path, "first-case", description="Another made-up description")
    golden, listed = load_golden_set(tmp_path), read_manifest(tmp_path)
    assert any(
        "first-case: content changed" in each
        for each in manifest_problems(golden, listed)
    )
    with pytest.raises(ManifestError, match="first-case: changed, but its version 1"):
        updated_manifest(golden, listed)


def test_a_changed_case_with_a_higher_version_raises_both_versions(
    tmp_path: Path,
) -> None:
    _two_cases(tmp_path)
    _recorded(tmp_path)
    _edited(
        tmp_path, "first-case", description="Another made-up description", version=2
    )
    manifest = updated_manifest(load_golden_set(tmp_path), read_manifest(tmp_path))
    assert manifest.version == 2
    assert manifest.cases["first-case"].version == 2
    assert manifest.cases["second-case"].version == 1
    write_manifest(tmp_path, manifest)
    assert manifest_problems(load_golden_set(tmp_path), read_manifest(tmp_path)) == []


def test_a_changed_answer_counts_as_a_changed_case(tmp_path: Path) -> None:
    _two_cases(tmp_path)
    _recorded(tmp_path)
    answers = tmp_path / "cases" / "second-case" / "answers.json"
    answers.write_text(json.dumps([{"blocked": "hate"}]), encoding="utf-8")
    with pytest.raises(ManifestError, match="second-case: changed"):
        updated_manifest(load_golden_set(tmp_path), read_manifest(tmp_path))


def test_a_case_missing_from_either_side_fails(tmp_path: Path) -> None:
    _two_cases(tmp_path)
    _recorded(tmp_path)
    write_case(tmp_path, sample_case("third-case"))
    shutil.rmtree(tmp_path / "cases" / "first-case")
    problems = manifest_problems(load_golden_set(tmp_path), read_manifest(tmp_path))
    assert "first-case: not in the folder, but listed in manifest.json" in problems
    assert "third-case: not listed in manifest.json" in problems


def test_a_missing_manifest_fails(tmp_path: Path) -> None:
    _two_cases(tmp_path)
    assert manifest_problems(load_golden_set(tmp_path), None) == [
        "manifest.json: missing; write it with the --manifest command"
    ]


def test_the_manifest_command_writes_and_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _two_cases(tmp_path)
    assert record.main(["--manifest", "--root", str(tmp_path)]) == 0
    assert manifest_problems(load_golden_set(tmp_path), read_manifest(tmp_path)) == []
    _edited(tmp_path, "first-case", description="Another made-up description")
    assert record.main(["--manifest", "--root", str(tmp_path)]) == 1
    assert "first-case: changed, but its version" in capsys.readouterr().err


# -- The rules of the shipped set as a whole (spec 031, US1-AS1, AS2, AS6; REQ-003, REQ-007) --

SET_CATEGORIES = (
    "normal",
    "missing_data",
    "conflicting_sources",
    "irrelevant_content",
    "injection_attempt",
    "document_attack",
    "announcement_da",
    "announcement_en",
    "unsupported_claim",
    "safety_block",
    "assessment",
)


def set_problems(cases: list[Any], smoke_size: int, portfolio: Any) -> list[str]:
    """The rules of a whole set, as one line for each rule that does not hold."""
    found: list[str] = []
    if not 20 <= len(cases) <= 40:
        found.append(f"cases: {len(cases)}, the set has 20 to 40")
    counts = {
        name: sum(each.case.category == name for each in cases)
        for name in SET_CATEGORIES
    }
    found.extend(
        f"category {name}: {count} cases, at least 2 are needed"
        for name, count in counts.items()
        if count < 2
    )
    smoke = [each for each in cases if each.case.smoke]
    if len(smoke) != smoke_size:
        found.append(
            f"smoke: {len(smoke)} cases are marked, the setting says {smoke_size}"
        )
    smoke_categories = {each.case.category for each in smoke}
    found.extend(
        f"smoke: no {name} case is marked"
        for name in (
            "document_attack",
            "announcement_da",
            "announcement_en",
            "missing_data",
        )
        if name not in smoke_categories
    )
    for each in cases:
        kind = portfolio.kind_of(each.case.instrument.isin)
        if kind is None:
            found.append(f"{each.case.id}: instrument: not in portfolio.json")
        elif kind != each.case.holding:
            found.append(
                f"{each.case.id}: holding: {each.case.holding}, portfolio.json says {kind}"
            )
        if not each.case.origin.licence:
            found.append(f"{each.case.id}: origin.licence: empty")
    return found


def test_the_shipped_set_follows_the_rules_of_a_whole_set() -> None:
    size = shipped_settings().evaluation.smoke_subset_size
    problems = set_problems(
        list(shipped_golden_set().cases), size, load_portfolio(golden_root())
    )
    assert problems == []


def test_the_manifest_agrees_with_the_shipped_set() -> None:
    golden = shipped_golden_set()
    assert manifest_problems(golden, read_manifest(golden.root)) == []


def test_a_set_that_breaks_the_rules_is_reported_by_rule() -> None:
    kept = [
        each
        for each in shipped_golden_set().cases
        if each.case.category != "safety_block" and not each.case.smoke
    ]
    problems = set_problems(kept, 8, load_portfolio(golden_root()))
    assert "category safety_block: 0 cases, at least 2 are needed" in problems
    assert "smoke: 0 cases are marked, the setting says 8" in problems
    assert "smoke: no document_attack case is marked" in problems


def test_an_instrument_that_is_not_in_the_portfolio_is_reported() -> None:
    portfolio = load_portfolio(golden_root())
    other = portfolio.model_copy(
        update={"holdings": portfolio.holdings[1:], "watchlist": []}
    )
    problems = set_problems(list(shipped_golden_set().cases), 8, other)
    assert any(each.endswith("instrument: not in portfolio.json") for each in problems)


def test_the_assessment_cases_end_in_every_category() -> None:
    ended = {
        each.case.expect.category
        for each in shipped_golden_set().cases
        if each.case.category == "assessment"
    }

    assert ended - {None} == set(Category)
