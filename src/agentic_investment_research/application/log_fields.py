"""The events, commands and outcomes that logs and traces may contain.

App code logs with `logging.getLogger(__name__)`, an event as the message, and other
fields in `extra`. Only values listed here are ever written.
"""

from collections.abc import Collection, Mapping
from typing import Literal, get_args

from agentic_investment_research.application.settings import PROFILES
from agentic_investment_research.application.settings_models import LogFieldName

Event = Literal[
    "command_started",
    "command_finished",
    "unexpected_error",
    "trace_export_failed",
    "library_message",
    "unknown_event",
    # One per file handled by `import`, and its retention step
    "import_file_imported",
    "import_file_duplicate",
    "import_file_failed",
    "import_file_held",
    "import_retention_finished",
    "import_retention_failed",
    # A moved file or report whose modification time could not be set
    "import_file_time_not_set",
]
Command = Literal[
    "import",
    "run",
    "report",
    "allocate",
    "sell-check",
    "status",
    "scorecard",
    "health",
    "config show",
]
COMMANDS: tuple[Command, ...] = get_args(Command)
Outcome = Literal["ok", "failed", "not_implemented"]

_UNKNOWN_EVENT: Event = "unknown_event"
# The only fields that callers can supply. The form of a value cannot prove what it
# means, so a new one needs a fixed list too.
_ACCEPTED: dict[LogFieldName, tuple[str, ...]] = {
    "event": get_args(Event),
    "command": COMMANDS,
    "profile": PROFILES,
    "outcome": get_args(Outcome),
}


def safe_fields(
    values: Mapping[str, object], allowed: Collection[str]
) -> dict[LogFieldName, str]:
    """Return the supplied fields that are allowed and have an accepted value."""
    fields: dict[LogFieldName, str] = {}
    for name, accepted in _ACCEPTED.items():
        if name not in allowed or name not in values:
            continue
        value = values[name]
        # Not `isinstance`, because a subclass can change how it compares
        if type(value) is str and value in accepted:
            fields[name] = value
        elif name == "event":
            fields[name] = _UNKNOWN_EVENT
    return fields


def error_type(error: BaseException) -> str | None:
    """Return the class name, unless it is free text. Code can make such a class."""
    name = type(error).__name__
    return name if name.isidentifier() else None
