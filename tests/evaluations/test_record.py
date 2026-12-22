"""The recorder: answers.json to recordings (spec 031, T004)."""

import json
from pathlib import Path

import pytest

from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.evaluations import record
from tests.evaluations.case_format import load_golden_set
from tests.evaluations.samples import SAMPLE_ID, SAMPLE_ISIN, sample_case, write_case

TOOL_THEN_FILTERED = [
    {
        "tool_calls": [
            {
                "name": "get_price_history",
                "arguments": {"isin": SAMPLE_ISIN, "days": None},
            },
            {
                "name": "get_announcements",
                "arguments": {"isin": SAMPLE_ISIN, "days": None},
            },
        ]
    },
    {"filtered": True},
]


def _loaded(root: Path):  # type: ignore[no-untyped-def]
    return load_golden_set(root).get(SAMPLE_ID)


def test_the_files_load_in_the_replay_client(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    names = record.write_case(_loaded(tmp_path))
    assert names == ["01.json", "02.json"]
    folder = tmp_path / "cases" / SAMPLE_ID / "recordings"
    assert sorted(each.name for each in folder.iterdir()) == names
    ReplayModelTransport(folder)  # raises when a file is refused
    second = json.loads((folder / "02.json").read_text(encoding="utf-8"))
    assert second["synthetic"] is True and second["kind"] == "model"
    assert second["responses"][0]["json"]["incomplete_details"] == {
        "reason": "content_filter"
    }


def test_the_second_request_holds_what_the_tools_returned(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    record.write_case(_loaded(tmp_path))
    folder = tmp_path / "cases" / SAMPLE_ID / "recordings"
    second = json.loads((folder / "02.json").read_text(encoding="utf-8"))
    text = json.dumps(second["request"]["json"])
    assert "function_call_output" in text
    assert "untrusted_document" in text
    assert "evidence:1" in text


def test_a_second_write_is_byte_identical(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    loaded = _loaded(tmp_path)
    record.write_case(loaded)
    folder = loaded.recordings
    before = {each.name: each.read_bytes() for each in folder.iterdir()}
    record.write_case(loaded)
    assert {each.name: each.read_bytes() for each in folder.iterdir()} == before
    assert b"\r\n" not in b"".join(before.values())


def test_a_recording_that_no_answer_makes_any_more_is_removed(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    loaded = _loaded(tmp_path)
    record.write_case(loaded)
    (loaded.recordings / "99.json").write_text("{}", encoding="utf-8")
    record.write_case(loaded)
    assert not (loaded.recordings / "99.json").exists()


def test_the_recorded_documents_equal_what_is_on_disk(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    loaded = _loaded(tmp_path)
    assert record.recorded_documents(loaded) == {}
    record.write_case(loaded)
    assert record.recorded_documents(loaded) == record.case_documents(loaded)


def test_more_answers_than_requests_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), [*TOOL_THEN_FILTERED, {"filtered": True}])
    with pytest.raises(record.RecordError, match=f"{SAMPLE_ID}: the workflow sent 2"):
        record.case_documents(_loaded(tmp_path))


def test_fewer_answers_than_requests_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED[:1])
    with pytest.raises(
        record.RecordError, match=r"sent \d+ requests, but answers.json has 1 answers"
    ):
        record.case_documents(_loaded(tmp_path))


def test_a_case_that_cannot_run_is_refused_without_content(tmp_path: Path) -> None:
    case = sample_case()
    case["instrument"]["exchange"] = "XZZZ"
    write_case(tmp_path, case, TOOL_THEN_FILTERED)
    with pytest.raises(
        record.RecordError, match=f"{SAMPLE_ID}: the case could not run"
    ):
        record.case_documents(_loaded(tmp_path))


def test_the_command_records_one_case_or_all(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    assert record.main([SAMPLE_ID, "--root", str(tmp_path)]) == 0
    assert f"{SAMPLE_ID}: 2 recordings" in capsys.readouterr().out
    assert record.main(["--root", str(tmp_path)]) == 0
    assert record.main(["nowhere", "--root", str(tmp_path)]) == 1
    assert "nowhere: no such case" in capsys.readouterr().err


def test_the_refs_command_prints_the_references_of_the_tools(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    assert record.main(["--refs", SAMPLE_ID, "--root", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "trigger:t-1" in printed
    assert f"price:eodhd:{SAMPLE_ISIN}:2026-12-10" in printed
    assert "evidence:1" in printed


def test_the_sizes_command_prints_items_cuts_and_sizes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_case(tmp_path, sample_case(), TOOL_THEN_FILTERED)
    assert record.main(["--sizes", "--root", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert f"{SAMPLE_ID} (longest stored document:" in printed
    assert "get_price_history: " in printed and "left out" in printed
