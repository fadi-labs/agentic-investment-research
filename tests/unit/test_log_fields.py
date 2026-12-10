from typing import Any

import pytest

from agentic_investment_research.application.log_fields import safe_fields
from agentic_investment_research.application.settings_models import LOG_FIELDS

# The field table in specs/004-cli-logging-tracing/spec.md
TABLE = [
    "timestamp",
    "level",
    "logger",
    "event",
    "run_id",
    "correlation_id",
    "command",
    "profile",
    "settings_hash",
    "settings_version",
    "duration_ms",
    "outcome",
    "error_type",
    "error_location",
]
FITTING = {
    "event": [
        "command_started",
        "command_finished",
        "unexpected_error",
        "trace_export_failed",
        "library_message",
        "unknown_event",
        # spec 009, research R13: an event per file outcome, and retention
        "import_file_imported",
        "import_file_duplicate",
        "import_file_failed",
        "import_file_held",
        "import_retention_finished",
        "import_retention_failed",
        "import_file_time_not_set",
    ],
    "command": [
        "import",
        "run",
        "report",
        "allocate",
        "sell-check",
        "status",
        "scorecard",
        "health",
        "config show",
    ],
    "profile": ["dev", "test", "demo", "prod"],
    "outcome": ["ok", "failed", "not_implemented"],
}


def test_field_names_match_the_table() -> None:
    assert list(LOG_FIELDS) == TABLE


@pytest.mark.parametrize(
    ("field", "value"),
    [(f, value) for f, values in FITTING.items() for value in values],
)
def test_fitting_value_is_kept(field: str, value: str) -> None:
    assert safe_fields({field: value}, TABLE) == {field: value}


class EqualToAll(str):
    """Looks like an accepted value when compared, but is written as its own text."""

    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return hash("ok")


@pytest.mark.parametrize("field", FITTING)
def test_unfitting_value_is_left_out(field: str, fake_values: dict[str, str]) -> None:
    fitting = FITTING[field][0]
    unfitting: list[Any] = [
        *fake_values.values(),
        f"{fitting} {fake_values['amount']}",
        f"{fitting}\n",
        fitting.upper(),
        "",
        EqualToAll(fake_values["token"]),
        int(fake_values["quantity"]),
        True,
        None,
        [fitting],
        {fitting: fitting},
    ]
    expected = {"event": "unknown_event"} if field == "event" else {}

    for value in unfitting:
        assert safe_fields({field: value}, TABLE) == expected


def test_caller_cannot_supply_other_fields(fake_values: dict[str, str]) -> None:
    values = {
        "timestamp": "2026-12-08T18:00:00.000000+00:00",
        "level": "INFO",
        "logger": fake_values["token"],
        "run_id": "0" * 32,
        "correlation_id": "0" * 32,
        "settings_hash": "0" * 64,
        "settings_version": 3,
        "duration_ms": int(fake_values["quantity"]),
        "error_type": fake_values["token"],
        "error_location": "agentic_investment_research.interfaces.cli.main:1",
    }
    assert values.keys() | FITTING.keys() == set(TABLE)

    assert safe_fields({**values, "outcome": "ok"}, TABLE) == {"outcome": "ok"}


@pytest.mark.parametrize("field", FITTING)
def test_field_that_is_not_allowed_is_left_out(field: str) -> None:
    values = {name: fitting[0] for name, fitting in FITTING.items()}
    allowed = [name for name in TABLE if name != field]

    expected = {name: value for name, value in values.items() if name != field}
    assert safe_fields(values, allowed) == expected


def test_field_outside_the_table_is_left_out_even_if_allowed(
    fake_values: dict[str, str],
) -> None:
    assert safe_fields(fake_values, [*TABLE, *fake_values]) == {}
