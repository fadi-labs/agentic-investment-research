"""Loading recordings: the format in `docs/architecture/recordings.md`, strictly."""

import copy
import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.transport import (
    ModelRequest,
    ProviderRequest,
)
from agentic_investment_research.infrastructure.replay import RecordingError
from agentic_investment_research.infrastructure.replay.recordings import (
    Kind,
    canonical,
    fingerprint,
    load,
    model_form,
    provider_form,
)
from tests.paths import ROOT
from tests.support.recordings_files import direct_copy, groups
from tests.support.secrets import FAKE_SECRETS, assert_no_secret


def provider() -> dict[str, Any]:
    return {
        "format": 1,
        "synthetic": True,
        "kind": "provider",
        "description": "Made up",
        "request": {
            "provider": "synthprovider",
            "method": "GET",
            "path": "/quotes",
            "parameters": {"symbol": "SYNTH", "interval": "1day"},
            "body": "made-up body",
        },
        "responses": [
            {"status": 200, "headers": {"content-type": "text/plain"}, "body": "ok"}
        ],
    }


def model() -> dict[str, Any]:
    return {
        "format": 1,
        "synthetic": True,
        "kind": "model",
        "request": {
            "deployment": "synth-deployment",
            "json": {"model": "synth-deployment", "input": "Made-up prompt"},
        },
        "responses": [{"status": 200, "json": {"id": "resp_synthetic_0"}}],
    }


def write(folder: Path, name: str, recording: object) -> Path:
    file = folder / name
    file.parent.mkdir(parents=True, exist_ok=True)
    text = recording if isinstance(recording, str) else json.dumps(recording)
    file.write_text(text, encoding="utf-8")
    return file


def refusal(folder: Path, kind: Kind) -> str:
    with pytest.raises(RecordingError) as raised:
        load(folder, kind)
    return str(raised.value)


def changed(recording: dict[str, Any], path: str, value: object) -> dict[str, Any]:
    """A copy with the value at a dotted path replaced, or removed for `...`."""
    result = copy.deepcopy(recording)
    *parents, last = path.split(".")
    target: Any = result
    for part in parents:
        target = target[int(part)] if isinstance(target, list) else target[part]
    if value is ...:
        del target[last]
    else:
        target[int(last) if isinstance(target, list) else last] = value
    return result


# The refused-when-loading table of the format, except `synthetic` and credentials
REFUSED: list[tuple[str, Callable[[], dict[str, Any]], str, object, str]] = [
    ("format missing", provider, "format", ..., "unknown recording format"),
    ("format 2", provider, "format", 2, "unknown recording format 2; this version"),
    ("format true", provider, "format", True, "unknown recording format true"),
    ("format text", provider, "format", "1", "unknown recording format"),
    ("kind unknown", provider, "kind", "news", 'kind: must be "provider" or "model"'),
    ("kind missing", provider, "kind", ..., "kind: missing"),
    ("unknown top key", provider, "extra", 1, "extra: unknown key"),
    (
        "unknown request key",
        provider,
        "request.headers",
        {},
        "request.headers: unknown",
    ),
    ("unknown model key", model, "request.extra", 1, "request.extra: unknown key"),
    (
        "unknown response key",
        provider,
        "responses.0.reason",
        "x",
        "responses[0].reason: unknown key",
    ),
    ("request missing", provider, "request", ..., "request: missing"),
    ("path missing", provider, "request.path", ..., "request.path: missing"),
    ("deployment missing", model, "request.deployment", ..., "request.deployment"),
    ("model json missing", model, "request.json", ..., "request.json: missing"),
    ("provider not text", provider, "request.provider", 5, "request.provider: must"),
    ("method", provider, "request.method", "PUT", "request.method: must be"),
    ("path relative", provider, "request.path", "quotes", "request.path: must start"),
    (
        "parameter not text",
        provider,
        "request.parameters.symbol",
        1,
        "request.parameters.symbol: must be text",
    ),
    ("parameters list", provider, "request.parameters", [], "request.parameters:"),
    ("body not text", provider, "request.body", {"a": 1}, "request.body: must be"),
    ("model json list", model, "request.json", [], "request.json: must be an object"),
    ("description", provider, "description", 3, "description: must be text"),
    ("request not object", provider, "request", [], "request: must be an object"),
    ("responses not list", provider, "responses", {}, "responses: must be a list"),
    ("responses empty", provider, "responses", [], "responses: at least one response"),
    ("response not object", provider, "responses.0", 200, "responses[0]: must be"),
    ("status missing", provider, "responses.0.status", ..., "responses[0].status"),
    ("status text", provider, "responses.0.status", "200", "responses[0].status"),
    ("status true", provider, "responses.0.status", True, "responses[0].status"),
    ("status 99", provider, "responses.0.status", 99, "from 100 to 599"),
    ("status 600", provider, "responses.0.status", 600, "from 100 to 599"),
    ("header not text", provider, "responses.0.headers.x", 1, "responses[0].headers.x"),
    ("both bodies", provider, "responses.0.json", {}, "responses[0]: give either"),
    ("no body", provider, "responses.0.body", ..., "responses[0]: give either"),
    (
        "timeout with status",
        provider,
        "responses.0",
        {"timeout": True, "status": 200},
        'responses[0]: a timeout is only {"timeout": true}',
    ),
    (
        "timeout false",
        model,
        "responses.0",
        {"timeout": False},
        "responses[0]: a timeout is only",
    ),
]


@pytest.mark.parametrize(
    ("make", "path", "value", "message"),
    [case[1:] for case in REFUSED],
    ids=[case[0] for case in REFUSED],
)
def test_malformed_recording_is_refused_naming_the_file(
    tmp_path: Path,
    make: Callable[[], dict[str, Any]],
    path: str,
    value: object,
    message: str,
) -> None:
    recording = changed(make(), path, value)
    file = write(tmp_path, "bad.json", recording)

    text = refusal(tmp_path, recording.get("kind", "provider"))

    assert text.startswith(f"{file}: ")
    assert message in text


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            "{not json",
            "not valid JSON: Expecting property name enclosed in double quotes"
            " at line 1 column 2",
        ),
        ('{"format": NaN}', "not valid JSON: NaN and Infinity are not JSON"),
        ("", "not valid JSON: Expecting value at line 1 column 1"),
        ("[]", "the file: must be an object"),
    ],
)
def test_invalid_json_is_refused_without_its_content(
    tmp_path: Path, content: str, message: str
) -> None:
    file = write(tmp_path, "bad.json", content)

    assert refusal(tmp_path, "provider") == f"{file}: {message}"


def test_text_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "latin.json"
    file.write_bytes(b'{"description": "caf\xe9"}')

    assert refusal(tmp_path, "provider") == (
        f"{file}: not valid JSON: not UTF-8 at byte 20"
    )


def test_a_file_that_is_not_json_is_refused(tmp_path: Path) -> None:
    write(tmp_path, "good.json", provider())
    file = write(tmp_path, "notes.txt", "made up")

    assert refusal(tmp_path, "provider") == (
        f"{file}: not a recording file; only .json files are allowed here"
    )


@pytest.mark.parametrize(("make", "kind"), [(provider, "model"), (model, "provider")])
def test_wrong_kind_for_the_client_is_refused(
    tmp_path: Path, make: Callable[[], dict[str, Any]], kind: Kind
) -> None:
    recording = make()
    file = write(tmp_path, "other.json", recording)

    assert refusal(tmp_path, kind) == (
        f"{file}: is a {recording['kind']} recording; "
        f"this client replays {kind} recordings"
    )


def test_two_files_with_the_same_request_are_refused_naming_both(
    tmp_path: Path,
) -> None:
    first = write(tmp_path, "a.json", provider())
    reordered = provider()
    reordered["request"] = dict(reversed(reordered["request"].items()))
    reordered["request"]["parameters"] = {"interval": "1day", "symbol": "SYNTH"}
    reordered["responses"] = [{"status": 500, "body": "different"}]
    second = write(tmp_path, "sub/b.json", reordered)

    assert refusal(tmp_path, "provider") == f"{second}: same request as {first}"


def test_one_bad_file_refuses_the_whole_folder(tmp_path: Path) -> None:
    write(tmp_path, "a.json", provider())
    write(tmp_path, "b.json", changed(provider(), "request.path", "/other"))
    bad = write(tmp_path, "c.json", changed(provider(), "format", 2))

    assert refusal(tmp_path, "provider").startswith(f"{bad}: ")


def test_an_empty_folder_loads_as_no_recordings(tmp_path: Path) -> None:
    assert load(tmp_path, "provider") == {}


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "missing"

    assert refusal(folder, "model") == f"{folder}: not a folder of recordings"


def test_sub_folders_are_loaded(tmp_path: Path) -> None:
    write(tmp_path, "deep/er/one.json", provider())

    (recording,) = load(tmp_path, "provider").values()

    assert recording.file == tmp_path / "deep/er/one.json"


def test_responses_are_kept_in_order_with_json_as_compact_text(
    tmp_path: Path,
) -> None:
    recording = model()
    recording["responses"] = [
        {"timeout": True},
        {"status": 200, "json": {"b": 1, "a": "fjärd", "c": [1.0, True, None]}},
    ]
    write(tmp_path, "m.json", recording)

    ((key, loaded),) = load(tmp_path, "model").items()

    assert loaded.responses[0].timeout
    assert not loaded.responses[1].timeout
    assert loaded.responses[1].status == 200
    assert loaded.responses[1].headers == {}
    assert loaded.responses[1].body == '{"b":1,"a":"fjärd","c":[1.0,true,null]}'
    assert key == canonical(
        model_form(ModelRequest("synth-deployment", recording["request"]["json"]))
    )


def test_canonical_form_ignores_key_and_parameter_order() -> None:
    first = ProviderRequest("p", "GET", "/x", {"a": "1", "b": "2"})
    second = ProviderRequest("p", "GET", "/x", {"b": "2", "a": "1"})
    nested = ModelRequest("d", {"input": [{"role": "user", "x": 1}], "model": "m"})
    nested_reordered = ModelRequest(
        "d", {"model": "m", "input": [{"x": 1, "role": "user"}]}
    )

    assert canonical(provider_form(first)) == canonical(provider_form(second))
    assert canonical(model_form(nested)) == canonical(model_form(nested_reordered))


@pytest.mark.parametrize(("one", "other"), [(1, 1.0), (1, True), (1.0, True)])
def test_canonical_form_keeps_number_types(one: object, other: object) -> None:
    def form(value: object) -> str:
        return canonical(model_form(ModelRequest("d", {"temperature": value})))  # type: ignore[dict-item]

    assert form(one) != form(other)


def test_canonical_form_keeps_list_order() -> None:
    first = ModelRequest("d", {"input": ["a", "b"]})
    second = ModelRequest("d", {"input": ["b", "a"]})

    assert canonical(model_form(first)) != canonical(model_form(second))


def test_written_out_defaults_give_the_same_form(tmp_path: Path) -> None:
    short = provider()
    del short["request"]["parameters"], short["request"]["body"]
    write(tmp_path / "short", "r.json", short)
    full = provider()
    full["request"]["parameters"], full["request"]["body"] = {}, None
    write(tmp_path / "full", "r.json", full)

    (short_key,) = load(tmp_path / "short", "provider")
    (full_key,) = load(tmp_path / "full", "provider")

    assert short_key == full_key
    assert short_key == canonical(
        provider_form(ProviderRequest("synthprovider", "GET", "/quotes"))
    )


def test_fingerprint_is_12_lowercase_hex_digits_and_stable() -> None:
    text = canonical(provider_form(ProviderRequest("p", "GET", "/x", {"a": "1"})))
    other = canonical(provider_form(ProviderRequest("p", "GET", "/x", {"a": "2"})))

    assert re.fullmatch(r"[0-9a-f]{12}", fingerprint(text))
    assert fingerprint(text) == fingerprint(text)
    assert fingerprint(text) != fingerprint(other)


NOT_SYNTHETIC = 'not marked synthetic: recordings must be made up ("synthetic": true)'


@pytest.mark.parametrize("value", [..., False, "true", 1, None])
def test_a_recording_not_marked_synthetic_is_refused(
    tmp_path: Path, value: object
) -> None:
    file = write(tmp_path, "real.json", changed(provider(), "synthetic", value))

    assert refusal(tmp_path, "provider") == f"{file}: {NOT_SYNTHETIC}"


CREDENTIAL_NAMES = [
    "Authorization",
    "apikey",
    "api_key",
    "API-Key",
    "x-api-key",
    "X_Api_Key",
    "apiToken",
    "api-token",
    "token",
    "access_token",
    "Access-Token",
    "password",
    "secret",
    "client_secret",
    "Client-Secret",
    "certificate",
    "Ocp-Apim-Subscription-Key",
    "cookie",
    "Set-Cookie",
    "set_cookie",
]
# Where a credential could be written: the recording, the path and the key path
PLACES: list[tuple[Callable[[], dict[str, Any]], str, str]] = [
    (provider, "request.parameters.{name}", "request.parameters.{name}"),
    (provider, "responses.0.headers.{name}", "responses[0].headers.{name}"),
    (model, "request.json.{name}", "request.json.{name}"),
    (model, "request.json.metadata", "request.json.metadata.{name}"),
    (model, "responses.0.json.{name}", "responses[0].json.{name}"),
    (model, "responses.0.json.items", "responses[0].json.items[1].{name}"),
]


@pytest.mark.parametrize("name", CREDENTIAL_NAMES)
@pytest.mark.parametrize(
    ("make", "path", "key_path"), PLACES, ids=[place[1] for place in PLACES]
)
def test_a_credential_field_is_refused(
    tmp_path: Path,
    make: Callable[[], dict[str, Any]],
    path: str,
    key_path: str,
    name: str,
) -> None:
    value: object = "made-up value"
    if path.endswith("metadata"):
        value = {name: "made-up value"}
    elif path.endswith("items"):
        value = [{"ok": 1}, {name: "made-up value"}]
    file = write(tmp_path, "c.json", changed(make(), path.format(name=name), value))

    assert refusal(tmp_path, make()["kind"]) == (
        f"{file}: {key_path.format(name=name)}: credentials must not be recorded"
    )


@pytest.mark.parametrize("name", ["tokens_used", "input_tokens", "secretary", "path"])
def test_a_harmless_key_like_a_credential_is_accepted(
    tmp_path: Path, name: str
) -> None:
    recording = changed(model(), f"responses.0.json.{name}", 1)
    recording = changed(recording, f"request.json.{name}", "made up")
    write(tmp_path, "ok.json", recording)

    assert len(load(tmp_path, "model")) == 1


DOCUMENTED = ROOT / "docs/architecture/recordings.md"


def test_documented_examples_follow_the_one_format(tmp_path: Path) -> None:
    blocks = re.findall(
        r"^```json\n(.*?)^```$", DOCUMENTED.read_text(encoding="utf-8"), re.S | re.M
    )
    kinds = []
    for number, block in enumerate(blocks):
        kind = json.loads(block)["kind"]
        kinds.append(kind)
        folder = tmp_path / str(number)
        write(folder, "example.json", block)

        assert len(load(folder, kind)) == 1

    assert sorted(kinds) == ["model", "provider"]


FIXTURES = ROOT / "tests/fixtures/synthetic/recordings"
GOLDEN_CASES = ROOT / "evaluation_datasets/golden/cases"
# Each root and the kind of client that loads it. The agents' recordings (spec 027) are
# model recordings, one folder for each case; so are the critic and research run ones
# (spec 029)
FOLDERS: list[tuple[Kind, Path]] = [
    ("provider", FIXTURES / "providers"),
    ("model", FIXTURES / "models"),
    ("model", FIXTURES / "agents/research"),
    ("model", FIXTURES / "agents/critic"),
    ("model", FIXTURES / "agents/research_run"),
]


def fixture_files() -> list[Path]:
    return sorted(path for path in FIXTURES.rglob("*") if path.is_file())


def loaded_groups(tmp_path: Path) -> list[tuple[Kind, Path, set[str]]]:
    """Every folder that holds fixtures, loaded on its own with its kind's client, as
    (kind, folder, names of the files that loaded). Scenario folders have their own
    client, because they may answer the same request differently (research R15)."""
    found = []
    for kind, root in FOLDERS:
        for folder in groups(root):
            copied = direct_copy(folder, tmp_path / kind)
            names = {load_file.file.name for load_file in load(copied, kind).values()}
            found.append((kind, folder, names))
    return found


def test_every_fixture_loads_with_its_folders_client(tmp_path: Path) -> None:
    loaded = sorted(
        folder / name for _, folder, names in loaded_groups(tmp_path) for name in names
    )

    assert loaded == fixture_files()
    assert {path.parent for path in fixture_files()} >= {
        FIXTURES / "providers",
        FIXTURES / "models",
    }


def test_every_fixture_is_marked_synthetic() -> None:
    for path in fixture_files():
        assert json.loads(path.read_text(encoding="utf-8"))["synthetic"] is True, path


def test_no_fixture_holds_a_fake_secret() -> None:
    for path in fixture_files():
        assert_no_secret(path.read_text(encoding="utf-8"), FAKE_SECRETS.values())


def test_fixtures_cover_each_recorded_outcome(tmp_path: Path) -> None:
    def recordings(kind: Kind) -> list[Any]:
        return [
            recording
            for each_kind, folder, _ in loaded_groups(tmp_path)
            if each_kind == kind
            for recording in load(
                direct_copy(folder, tmp_path / "again"), kind
            ).values()
        ]

    def outcomes(kind: Kind) -> list[list[object]]:
        return [
            [None if each.timeout else each.status for each in recording.responses]
            for recording in recordings(kind)
        ]

    def bodies(kind: Kind) -> list[str]:
        return [
            each.body for recording in recordings(kind) for each in recording.responses
        ]

    assert {tuple(each) for each in outcomes("provider")} >= {
        (200,),
        (500,),
        (429,),
        (None,),
    }
    assert {tuple(each) for each in outcomes("model")} >= {
        (200,),
        (400,),
        (None,),
        (None, 200),
    }
    assert any('"code":"content_filter"' in body for body in bodies("model"))
    assert any(
        '"status":"incomplete","incomplete_details":{"reason":"content_filter"}' in body
        for body in bodies("model")
    )


def is_golden_recording(path: Path) -> bool:
    """`<golden set>/cases/<id>/recordings/<file>.json` (spec 031)."""
    return path.parent.name == "recordings" and path.parents[2] == GOLDEN_CASES


def candidate_files() -> list[Path]:
    """The JSON files a recording could hide in, outside the places that hold them.

    Every tracked file, and the untracked ones under `tests/`, `src/` and
    `evaluation_datasets/`, which a commit would add next. Git only reads here.
    """

    def listed(*arguments: str) -> set[Path]:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", *arguments],
            capture_output=True,
            check=True,
            timeout=60,
        )
        names = result.stdout.decode("utf-8").split("\0")
        return {ROOT / name for name in names if name}

    tracked = listed("--", "*.json")
    untracked = listed(
        "--others", "--exclude-standard", "--", "tests", "src", "evaluation_datasets"
    )
    return sorted(
        path
        for path in tracked | {path for path in untracked if path.suffix == ".json"}
        if path.is_file()
        and not path.is_relative_to(FIXTURES)
        and not is_golden_recording(path)
    )


def misplaced(paths: list[Path]) -> list[Path]:
    """The files among these that have the shape of a recording."""
    found = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(data, dict) and {"format", "kind", "responses"} <= data.keys():
            found.append(path)
    return found


def test_recordings_live_only_in_the_fixtures_and_golden_cases() -> None:
    assert misplaced(candidate_files()) == []


def test_every_golden_recording_is_synthetic_and_holds_no_fake_secret() -> None:
    files = sorted(GOLDEN_CASES.glob("*/recordings/*.json"))

    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert json.loads(text)["synthetic"] is True, path
        assert_no_secret(text, FAKE_SECRETS.values())


def test_every_tracked_json_file_is_searched() -> None:
    files = candidate_files()

    assert ROOT / ".specify/integration.json" in files
    assert not any(path.is_relative_to(FIXTURES) for path in files)


def test_a_recording_shaped_file_is_found(tmp_path: Path) -> None:
    shaped = write(tmp_path, "shaped.json", provider())
    write(tmp_path, "other.json", {"format": 1, "kind": "x"})
    write(tmp_path, "list.json", [1])
    write(tmp_path, "broken.json", "{")

    assert misplaced(sorted(tmp_path.iterdir())) == [shaped]


@pytest.mark.parametrize("path", ["/time_series?apikey=x", "/a#b", "/q?", "/#"])
def test_a_query_string_in_the_path_is_refused(tmp_path: Path, path: str) -> None:
    file = write(tmp_path, "query.json", changed(provider(), "request.path", path))

    assert refusal(tmp_path, "provider") == (
        f'{file}: request.path: put query parameters in "parameters", not in the path'
    )


def test_a_path_with_an_instrument_code_is_accepted(tmp_path: Path) -> None:
    write(tmp_path, "eod.json", changed(provider(), "request.path", "/eod/SYNTH.CO"))

    (recording,) = load(tmp_path, "provider").values()

    assert recording.file == tmp_path / "eod.json"
