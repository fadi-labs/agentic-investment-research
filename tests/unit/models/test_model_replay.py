"""The replay client as the model client's transport (spec 023, T008 and T018).

US6-AS4 and US6-AS5, SC-011. Every recording is made up and written by the test.
"""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from agentic_investment_research.application.transport import (
    JsonValue,
    ModelRequest,
)
from agentic_investment_research.infrastructure.models import request_shape
from agentic_investment_research.infrastructure.models.request_shape import (
    FRAMEWORK_OWNED_FIELDS,
    PROTECTED_FIELDS,
    without_framework_fields,
)
from agentic_investment_research.infrastructure.replay import (
    NoRecording,
    ReplayModelTransport,
)
from tests.support.model_fakes import DEPLOYMENT, call_body

SECRET_VALUE = "SEEDED-FIELD-VALUE-77d1"


def recorded(folder: Path, body: Mapping[str, JsonValue]) -> ReplayModelTransport:
    folder.mkdir(parents=True, exist_ok=True)
    document = {
        "format": 1,
        "synthetic": True,
        "kind": "model",
        "request": {"deployment": DEPLOYMENT, "json": dict(body)},
        "responses": [{"status": 200, "json": {"status": "completed", "output": []}}],
    }
    (folder / "one.json").write_text(json.dumps(document), encoding="utf-8")
    return ReplayModelTransport(folder)


def test_a_listed_field_is_ignored_on_the_incoming_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(request_shape, "FRAMEWORK_OWNED_FIELDS", ("client_trace",))
    transport = recorded(tmp_path, call_body("Made-up."))

    response = transport.send(
        ModelRequest(DEPLOYMENT, {**call_body("Made-up."), "client_trace": "abc"})
    )

    assert response.status == 200


def test_a_recording_that_still_holds_a_listed_field_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(request_shape, "FRAMEWORK_OWNED_FIELDS", ("client_trace",))
    transport = recorded(tmp_path, {**call_body("Made-up."), "client_trace": "old"})

    response = transport.send(ModelRequest(DEPLOYMENT, call_body("Made-up.")))

    assert response.status == 200


def test_the_fingerprint_does_not_change_with_a_listed_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(request_shape, "FRAMEWORK_OWNED_FIELDS", ("client_trace",))
    transport = recorded(tmp_path, call_body("Made-up."))
    other = ModelRequest(DEPLOYMENT, call_body("Another made-up prompt."))

    with pytest.raises(NoRecording) as plain:
        transport.send(other)
    with pytest.raises(NoRecording) as with_field:
        transport.send(ModelRequest(DEPLOYMENT, {**other.json, "client_trace": "abc"}))

    assert str(plain.value) == str(with_field.value)


def test_an_unlisted_new_field_fails_naming_the_field_and_never_its_value(
    tmp_path: Path,
) -> None:
    transport = recorded(tmp_path, call_body("Made-up."))

    with pytest.raises(NoRecording) as failure:
        transport.send(
            ModelRequest(
                DEPLOYMENT, {**call_body("Made-up."), "new_flag": SECRET_VALUE}
            )
        )

    message = str(failure.value)
    assert "new_flag" in message
    assert SECRET_VALUE not in message
    assert "Made-up" not in message
    assert "request " in message  # the fingerprint


def test_a_field_with_an_odd_name_is_not_shown(tmp_path: Path) -> None:
    transport = recorded(tmp_path, call_body("Made-up."))

    with pytest.raises(NoRecording) as failure:
        transport.send(
            ModelRequest(DEPLOYMENT, {**call_body("Made-up."), SECRET_VALUE + " x": 1})
        )

    assert SECRET_VALUE not in str(failure.value)


def test_a_changed_value_names_no_field(tmp_path: Path) -> None:
    transport = recorded(tmp_path, call_body("Made-up."))

    with pytest.raises(NoRecording) as failure:
        transport.send(ModelRequest(DEPLOYMENT, call_body("Another prompt.")))

    assert "fields that no recording" not in str(failure.value)


def test_a_field_that_decides_the_answer_is_never_on_the_list() -> None:
    assert not set(FRAMEWORK_OWNED_FIELDS) & PROTECTED_FIELDS
    assert {
        "model",
        "input",
        "instructions",
        "tools",
        "text",
        "store",
        "reasoning",
        "max_output_tokens",
    } <= PROTECTED_FIELDS


def test_without_framework_fields_leaves_a_body_alone_when_nothing_is_listed() -> None:
    body = call_body("Made-up.")

    assert without_framework_fields(body, ()) == body
    assert without_framework_fields(body, ("stream",)) == {
        key: value for key, value in body.items() if key != "stream"
    }
