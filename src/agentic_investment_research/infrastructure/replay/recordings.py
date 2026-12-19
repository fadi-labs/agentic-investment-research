"""Loading a folder of recordings, in the format of `docs/architecture/recordings.md`.

Loading is all or nothing: every file is read and checked before any is used, and the
first problem refuses the folder with a message that names the file.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agentic_investment_research.application.transport import (
    JsonValue,
    ModelRequest,
    ProviderRequest,
)
from agentic_investment_research.infrastructure.models.request_shape import (
    without_framework_fields,
)
from agentic_investment_research.infrastructure.replay.errors import RecordingError

type Kind = Literal["provider", "model"]

FORMAT = 1
KINDS: tuple[Kind, ...] = ("provider", "model")
_FINGERPRINT_DIGITS = 12
_LOWEST_STATUS, _HIGHEST_STATUS = 100, 599
_TOP_KEYS = {"format", "synthetic", "kind", "description", "request", "responses"}
_REQUEST_KEYS: dict[Kind, set[str]] = {
    "provider": {"provider", "method", "path", "parameters", "body"},
    "model": {"deployment", "json"},
}
_RESPONSE_KEYS = {"status", "headers", "body", "json"}
_METHODS = ("GET", "POST")
# Field names that hold credentials, without case, "-" and "_" (research R13 of spec 007)
_CREDENTIALS = frozenset(
    {
        "authorization",
        "apikey",
        "xapikey",
        "apitoken",
        "token",
        "accesstoken",
        "password",
        "secret",
        "clientsecret",
        "certificate",
        "ocpapimsubscriptionkey",
        "cookie",
        "setcookie",
    }
)


@dataclass(frozen=True)
class RecordedResponse:
    """An HTTP response with its body as text, or a timeout (`status` is None)."""

    status: int | None
    headers: Mapping[str, str]
    body: str

    @property
    def timeout(self) -> bool:
        return self.status is None


@dataclass(frozen=True)
class Recording:
    file: Path
    kind: Kind
    responses: tuple[RecordedResponse, ...]


class _Refused(Exception):
    """A problem in one file, before the file name is added."""


def canonical(request: Mapping[str, JsonValue]) -> str:
    """The text two requests are compared by: sorted keys, no spaces, types kept."""
    return json.dumps(
        request, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def fingerprint(canonical_text: str) -> str:
    """A short name for a request, which does not show its content."""
    digest = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
    return digest[:_FINGERPRINT_DIGITS]


def provider_form(request: ProviderRequest) -> dict[str, JsonValue]:
    """A provider request as the JSON object it is matched by."""
    return {
        "provider": request.provider,
        "method": request.method,
        "path": request.path,
        "parameters": dict(request.parameters),
        "body": request.body,
    }


def model_form(request: ModelRequest) -> dict[str, JsonValue]:
    """A model request as the JSON object it is matched by.

    The framework-owned fields are left out here and in a recording's request, so the
    fingerprint of an error is the same after a harmless framework update.
    """
    return {
        "deployment": request.deployment,
        "json": without_framework_fields(request.json),
    }


def load(folder: Path, kind: Kind) -> dict[str, Recording]:
    """Read every recording under the folder, keyed by its canonical request."""
    if not folder.is_dir():
        raise RecordingError(f"{folder}: not a folder of recordings")
    found: dict[str, Recording] = {}
    for file in sorted(path for path in folder.rglob("*") if not path.is_dir()):
        try:
            request, recording = _read(file, kind)
        except _Refused as problem:
            raise RecordingError(f"{file}: {problem}") from None
        text = canonical(request)
        if text in found:
            raise RecordingError(f"{file}: same request as {found[text].file}")
        found[text] = recording
    return found


def _read(file: Path, kind: Kind) -> tuple[dict[str, JsonValue], Recording]:
    if file.suffix != ".json":
        raise _Refused("not a recording file; only .json files are allowed here")
    data = _parse(file.read_bytes())
    top = _object(data, "")
    if "format" not in top or type(top["format"]) is not int or top["format"] != FORMAT:
        given = json.dumps(top["format"]) if "format" in top else "(none given)"
        raise _Refused(
            f"unknown recording format {given}; this version reads format {FORMAT}"
        )
    if top.get("synthetic") is not True:
        raise _Refused(
            'not marked synthetic: recordings must be made up ("synthetic": true)'
        )
    _check_keys(top, "", _TOP_KEYS, {"kind", "request", "responses"})
    if top["kind"] not in KINDS:
        raise _Refused('kind: must be "provider" or "model"')
    if top["kind"] != kind:
        raise _Refused(
            f"is a {top['kind']} recording; this client replays {kind} recordings"
        )
    if "description" in top:
        _text(top["description"], "description")
    _refuse_credentials(top["request"], "request")
    _refuse_credentials(top["responses"], "responses")
    request = _request(top["request"], kind)
    responses = _list(top["responses"], "responses")
    if not responses:
        raise _Refused("responses: at least one response is needed")
    recorded = tuple(
        _response(response, f"responses[{number}]")
        for number, response in enumerate(responses)
    )
    return request, Recording(file=file, kind=kind, responses=recorded)


def _parse(content: bytes) -> JsonValue:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _Refused(f"not valid JSON: not UTF-8 at byte {error.start}") from None
    try:
        value: JsonValue = json.loads(text, parse_constant=_no_constant)
    except json.JSONDecodeError as error:
        # Not the error's own text, which quotes the document
        raise _Refused(
            f"not valid JSON: {error.msg} at line {error.lineno} column {error.colno}"
        ) from None
    except ValueError:
        raise _Refused("not valid JSON: NaN and Infinity are not JSON") from None
    return value


def _no_constant(name: str) -> JsonValue:
    raise ValueError(name)


def _request(value: JsonValue, kind: Kind) -> dict[str, JsonValue]:
    request = _object(value, "request")
    if kind == "provider":
        _check_keys(
            request, "request", _REQUEST_KEYS[kind], {"provider", "method", "path"}
        )
        _text(request["provider"], "request.provider")
        if request["method"] not in _METHODS:
            raise _Refused('request.method: must be "GET" or "POST"')
        path = _text(request["path"], "request.path")
        if not path.startswith("/"):
            raise _Refused('request.path: must start with "/"')
        # Errors show the path, so it must never hold a query string
        if "?" in path or "#" in path:
            raise _Refused(
                'request.path: put query parameters in "parameters", not in the path'
            )
        parameters = _texts(request.get("parameters", {}), "request.parameters")
        body = request.get("body")
        if body is not None:
            _text(body, "request.body")
        return {
            "provider": request["provider"],
            "method": request["method"],
            "path": request["path"],
            "parameters": dict(parameters),
            "body": body,
        }
    _check_keys(request, "request", _REQUEST_KEYS[kind], {"deployment", "json"})
    _text(request["deployment"], "request.deployment")
    return {
        "deployment": request["deployment"],
        "json": without_framework_fields(_object(request["json"], "request.json")),
    }


def _response(value: JsonValue, path: str) -> RecordedResponse:
    response = _object(value, path)
    if "timeout" in response:
        if response != {"timeout": True}:
            raise _Refused(f'{path}: a timeout is only {{"timeout": true}}')
        return RecordedResponse(status=None, headers={}, body="")
    _check_keys(response, path, _RESPONSE_KEYS, {"status"})
    status = response["status"]
    if type(status) is not int or not _LOWEST_STATUS <= status <= _HIGHEST_STATUS:
        raise _Refused(
            f"{path}.status: must be a whole number from "
            f"{_LOWEST_STATUS} to {_HIGHEST_STATUS}"
        )
    headers = _texts(response.get("headers", {}), f"{path}.headers")
    if ("body" in response) == ("json" in response):
        raise _Refused(f"{path}: give either body or json, not both or neither")
    if "body" in response:
        body = _text(response["body"], f"{path}.body")
    else:
        body = json.dumps(response["json"], separators=(",", ":"), ensure_ascii=False)
    return RecordedResponse(status=status, headers=dict(headers), body=body)


def _refuse_credentials(value: JsonValue, path: str) -> None:
    """Refuse a credential's field name anywhere, so none is ever recorded."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower().replace("-", "").replace("_", "") in _CREDENTIALS:
                raise _Refused(f"{path}.{key}: credentials must not be recorded")
            _refuse_credentials(item, f"{path}.{key}")
    elif isinstance(value, list):
        for number, item in enumerate(value):
            _refuse_credentials(item, f"{path}[{number}]")


def _check_keys(
    value: dict[str, JsonValue], path: str, allowed: set[str], required: set[str]
) -> None:
    prefix = f"{path}." if path else ""
    for key in value:
        if key not in allowed:
            raise _Refused(f"{prefix}{key}: unknown key")
    for key in sorted(required):
        if key not in value:
            raise _Refused(f"{prefix}{key}: missing")


def _object(value: JsonValue, path: str) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise _Refused(f"{path or 'the file'}: must be an object")
    return value


def _list(value: JsonValue, path: str) -> list[JsonValue]:
    if not isinstance(value, list):
        raise _Refused(f"{path}: must be a list")
    return value


def _text(value: JsonValue, path: str) -> str:
    if not isinstance(value, str):
        raise _Refused(f"{path}: must be text")
    return value


def _texts(value: JsonValue, path: str) -> dict[str, str]:
    mapping = _object(value, path)
    for key, item in mapping.items():
        _text(item, f"{path}.{key}")
    return {key: str(item) for key, item in mapping.items()}
