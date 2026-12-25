"""Records the golden set's model responses, and keeps its versions (spec 031).

    uv run python -m tests.evaluations.record [case-id ...]   write recordings
    uv run python -m tests.evaluations.record --manifest      update versions and hashes
    uv run python -m tests.evaluations.record --refs CASE     print the source references
    uv run python -m tests.evaluations.record --sizes         print tool result sizes

Nothing here calls a model or the network. The responses of a recording are the answers
written by hand in `answers.json`; the requests are what the application sends, found by
running the real workflow over the stand-ins of the case (research R2). A recording is
generated, never edited by hand.
"""

import argparse
import json
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentic_investment_research.application.research.research_tools import ToolResult
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from tests.evaluations.case_format import (
    Answer,
    GoldenSet,
    GoldenSetError,
    LoadedCase,
    ManifestError,
    load_golden_set,
    read_manifest,
    updated_manifest,
    write_manifest,
)
from tests.evaluations.location import golden_root
from tests.evaluations.runner import run_case
from tests.evaluations.stand_ins import build_stand_ins
from tests.support.research_agent_cases import (
    Capture,
    blocked,
    filtered,
    says_result,
    tool_calls,
)

Document = dict[str, Any]
_TOOLS_WITHOUT_DAYS = frozenset({"get_technicals", "get_fundamentals_summary"})


class RecordError(Exception):
    """A case that cannot be recorded. The message names the case, never content."""


def expand(answer: Answer) -> tuple[int, dict[str, Any]]:
    """The short form of one answer as the service would send it: status and body."""
    if answer.tool_calls is not None:
        return tool_calls(*((each.name, each.arguments) for each in answer.tool_calls))
    if answer.research is not None:
        return says_result(answer.research)
    if answer.critique is not None:
        return says_result(answer.critique)
    if answer.assessment is not None:
        return says_result(answer.assessment)
    if answer.blocked is not None:
        return blocked(answer.blocked)
    return filtered()


def _documents(
    description: str,
    bodies: Sequence[Mapping[str, Any]],
    answers: Sequence[tuple[int, dict[str, Any]]],
) -> dict[str, Document]:
    """One recording for each distinct request, holding the answers it got, in order."""
    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    first: dict[str, Mapping[str, Any]] = {}
    for number, body in enumerate(bodies, start=1):
        key = json.dumps(body, sort_keys=True)
        first.setdefault(key, body)
        grouped.setdefault(key, []).append(answers[min(number, len(answers)) - 1])
    documents: dict[str, Document] = {}
    for number, (key, given) in enumerate(grouped.items(), start=1):
        body = first[key]
        documents[f"{number:02d}.json"] = {
            "format": 1,
            "synthetic": True,
            "kind": "model",
            "description": f"{description} (request {number})",
            "request": {"deployment": body["model"], "json": body},
            "responses": [
                {
                    "status": status,
                    "headers": {"content-type": "application/json"},
                    "json": answer,
                }
                for status, answer in given
            ],
        }
    return documents


def case_documents(loaded: LoadedCase) -> dict[str, Document]:
    """The recordings of a case by file name, as the recorder makes them now. Raises
    `RecordError` when the case does not run, or sends more or fewer requests than it
    has answers."""
    answers = [expand(each) for each in loaded.answers]
    capture = Capture(answers)
    run = run_case(loaded, capture)
    if run.failure is not None:
        raise RecordError(f"{loaded.case.id}: {run.failure}")
    sent, given = len(capture.bodies), len(answers)
    if sent != given:
        raise RecordError(
            f"{loaded.case.id}: the workflow sent {sent} requests, but answers.json "
            f"has {given} answers"
        )
    return _documents(loaded.case.description, capture.bodies, answers)


def recorded_documents(loaded: LoadedCase) -> dict[str, Document]:
    """The recordings on disk, by file name."""
    folder = loaded.recordings
    if not folder.is_dir():
        return {}
    return {
        each.name: json.loads(each.read_text(encoding="utf-8"))
        for each in sorted(folder.iterdir())
    }


def write_case(loaded: LoadedCase) -> list[str]:
    """Write the recordings of a case, replacing what is there. Returns the file names."""
    documents = case_documents(loaded)
    if loaded.recordings.exists():
        shutil.rmtree(loaded.recordings)
    loaded.recordings.mkdir(parents=True)
    for name, document in documents.items():
        # Bytes, so that a line ending never depends on the machine
        text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        (loaded.recordings / name).write_bytes(text.encode("utf-8"))
    return list(documents)


# -- References and sizes ------------------------------------------------------------------


def _payload(run_tools: Any, name: str, isin: str) -> Mapping[str, Any]:
    arguments: dict[str, Any] = {"isin": isin}
    if name not in _TOOLS_WITHOUT_DAYS:
        arguments["days"] = None
    answer = run_tools.call(name, arguments)
    if not isinstance(answer, ToolResult):
        raise RecordError(f"{name}: the tool gave an error")
    return answer.payload


def _nodes(node: Any, path: str = "") -> list[tuple[str, Mapping[str, Any]]]:
    found: list[tuple[str, Mapping[str, Any]]] = []
    if isinstance(node, Mapping):
        if isinstance(node.get("source_ref"), str):
            found.append((path, node))
        for key, child in node.items():
            found.extend(_nodes(child, f"{path}.{key}" if path else str(key)))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            found.extend(_nodes(child, f"{path}[{index}]"))
    return found


_SHOWN = (
    "value",
    "close",
    "label",
    "bottom",
    "top",
    "concept",
    "role",
    "kind",
    "title",
)


def refs_lines(loaded: LoadedCase) -> list[str]:
    """For each tool, the references it returns with their as-of and main values, so that
    answers can be written as literal JSON. The trigger's own reference comes first."""
    stand = build_stand_ins(loaded.case)
    context = stand.context.context(stand.profile, None)
    policy = context.payload["portfolio"]["policy"]["results"]
    lines = [
        f"trigger: trigger:{stand.trigger.id}  as_of {stand.trigger.detected_at.isoformat()}"
    ]
    for name in TOOL_NAMES:
        payload = _payload(stand.tools, name, loaded.case.instrument.isin)
        lines.append(f"{name}:")
        for path, node in _nodes(payload.get("data")):
            as_of = node.get("as_of") or node.get("published_at")
            shown = ", ".join(
                f"{key}={node[key]}" for key in _SHOWN if isinstance(node.get(key), str)
            )
            lines.append(f"  {node['source_ref']}  as_of {as_of}  [{path}] {shown}")
    lines.append("policy results (the assessor copies them):")
    lines.extend(f"  {json.dumps(each)}" for each in policy)
    return lines


def sizes_lines(loaded: LoadedCase) -> list[str]:
    """For each tool of a case: items returned, items left out, and the size in characters
    of the result and of the longest document text before it is cut."""
    stand = build_stand_ins(loaded.case)
    longest = max((len(each.text) for each in loaded.case.data.documents), default=0)
    lines = [f"{loaded.case.id} (longest stored document: {longest} chars)"]
    for name in TOOL_NAMES:
        payload = _payload(stand.tools, name, loaded.case.instrument.isin)
        data = payload.get("data", {})
        items = sum(1 for _ in _nodes(data))
        cut = payload.get("shortened")
        left = 0 if cut is None else cut["left_out"]
        size = len(json.dumps(payload, ensure_ascii=False))
        lines.append(f"  {name}: {items} items, {left} left out, {size} chars")
    return lines


# -- The command ---------------------------------------------------------------------------


def _manifest(root: Path) -> int:
    try:
        golden = load_golden_set(root)
        manifest = updated_manifest(golden, read_manifest(root))
    except (GoldenSetError, ManifestError) as error:
        print(error, file=sys.stderr)
        return 1
    write_manifest(root, manifest)
    print(f"manifest.json: set version {manifest.version}, {len(manifest.cases)} cases")
    return 0


def _chosen(golden: GoldenSet, ids: Sequence[str]) -> list[LoadedCase]:
    if not ids:
        return list(golden.cases)
    unknown = [each for each in ids if each not in {c.case.id for c in golden.cases}]
    if unknown:
        raise RecordError(f"{unknown[0]}: no such case")
    return [golden.get(each) for each in ids]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.evaluations.record")
    parser.add_argument("cases", nargs="*", help="case ids to record; none for all")
    parser.add_argument("--manifest", action="store_true")
    parser.add_argument("--refs", metavar="CASE")
    parser.add_argument("--sizes", action="store_true")
    parser.add_argument("--root", type=Path, default=None, help="another golden set")
    options = parser.parse_args(argv)
    root = options.root or golden_root()
    if options.manifest:
        return _manifest(root)
    try:
        golden = load_golden_set(root)
        if options.refs:
            print("\n".join(refs_lines(_chosen(golden, [options.refs])[0])))
        elif options.sizes:
            for each in _chosen(golden, options.cases):
                print("\n".join(sizes_lines(each)))
        else:
            for each in _chosen(golden, options.cases):
                names = write_case(each)
                print(f"{each.case.id}: {len(names)} recordings")
    except (GoldenSetError, RecordError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
