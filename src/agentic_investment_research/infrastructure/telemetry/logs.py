"""Write log lines that hold only known fields, whatever is logged.

Nothing here reads or searches message text. Each line is built from the field table.
"""

import json
import logging
import os
import sys
import threading
from collections.abc import Collection
from contextlib import suppress
from datetime import UTC, datetime
from traceback import walk_tb
from types import TracebackType

from agentic_investment_research.application.log_fields import Event, safe_fields
from agentic_investment_research.application.settings_models import (
    LOG_FIELDS,
    LogFieldName,
    LoggingSettings,
)

_logger = logging.getLogger(__name__)
_PACKAGE = __name__.partition(".")[0]
_UNEXPECTED_ERROR: Event = "unexpected_error"
_LIBRARY_MESSAGE: Event = "library_message"
_LEVELS = {
    logging.DEBUG: "DEBUG",
    logging.INFO: "INFO",
    logging.WARNING: "WARNING",
    logging.ERROR: "ERROR",
    logging.CRITICAL: "CRITICAL",
}
# The root logger, and `py.warnings`
_PYTHON_LOGGERS = ("root", "py")


def silence() -> None:
    """Print nothing until logging starts, and keep Python from printing errors itself.

    Call this before OpenTelemetry is imported, which reads some `OTEL_*` variables then.
    """
    _replace_handlers(logging.NullHandler())
    logging.captureWarnings(True)
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_uncaught_in_thread
    sys.unraisablehook = _log_unraisable
    for name in [name for name in os.environ if name.startswith("OTEL_")]:
        del os.environ[name]


def start_logging(settings: LoggingSettings, run_id: str) -> None:
    """Send every log call in the process to standard error, as JSON lines."""
    handler = _Handler(settings.level)
    handler.setFormatter(_Formatter(settings.allowed_fields, run_id))
    _replace_handlers(handler)
    logging.getLogger().setLevel(settings.level)


# Python clears module globals at shutdown, so everything in a hook can fail, even calling
# another function here. It then prints a stack trace, unless the hook itself catches it.


def _log_uncaught(
    kind: type[BaseException], error: BaseException, trace: TracebackType | None
) -> None:
    try:
        _log_error(error)
    except BaseException:
        pass


def _log_uncaught_in_thread(uncaught: threading.ExceptHookArgs) -> None:
    try:
        # Python ignores this one too: it is how a thread ends itself
        if not issubclass(uncaught.exc_type, SystemExit):
            _log_error(uncaught.exc_value)
    except BaseException:
        pass


def _log_unraisable(unraisable: "sys.UnraisableHookArgs") -> None:
    try:
        _log_error(unraisable.exc_value)
    except BaseException:
        pass


def _log_error(error: BaseException | None) -> None:
    _logger.error(_UNEXPECTED_ERROR, exc_info=error)


def _replace_handlers(handler: logging.Handler) -> None:
    # In one step: without a handler, Python prints the raw text of other threads' calls
    logging.getLogger().handlers = [handler]


class _Handler(logging.Handler):
    """Has a level too, because the root level does not apply to other loggers' calls."""

    def emit(self, record: logging.LogRecord) -> None:
        # Python's own handlers print the message and its values when this fails
        with suppress(Exception):
            # The current stream, and in one call, so that lines do not mix
            sys.stderr.write(f"{self.format(record)}\n")
            sys.stderr.flush()


class _Formatter(logging.Formatter):
    """Holds the ids itself, so that lines from other threads get them too."""

    def __init__(self, allowed: Collection[LogFieldName], run_id: str) -> None:
        super().__init__()
        self._allowed = allowed
        self._run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        # Only app code can supply fields
        supplied = (
            {**record.__dict__, "event": record.msg}
            if _is_in_app(record.name)
            else {"event": _LIBRARY_MESSAGE}
        )
        created = datetime.fromtimestamp(record.created, UTC)
        fields: dict[LogFieldName, str | None] = {
            **safe_fields(supplied, self._allowed),
            "timestamp": created.isoformat(timespec="microseconds"),
            "level": _LEVELS.get(record.levelno),
            "logger": _logger_name(record.name),
            "run_id": self._run_id,
            "correlation_id": self._run_id,
            **_error_fields(record.exc_info[1] if record.exc_info else None),
        }
        return json.dumps(
            {
                name: fields[name]
                for name in LOG_FIELDS
                if name in self._allowed and fields.get(name) is not None
            }
        )


def _is_in_app(name: str) -> bool:
    return name.partition(".")[0] == _PACKAGE


def _is_app_module(name: object) -> bool:
    return isinstance(name, str) and _is_in_app(name) and name in sys.modules


def _logger_name(name: str) -> str | None:
    if _is_in_app(name):
        return name if _is_app_module(name) else None
    first = name.partition(".")[0]
    # A logger can have any name, also a token. Only known names are safe
    return first if first in _PYTHON_LOGGERS or first in sys.modules else None


def _error_fields(error: object) -> dict[LogFieldName, str | None]:
    """Describe a real exception without its message, notes, cause or stack trace."""
    if not isinstance(error, BaseException):
        return {}
    name = type(error).__name__
    places = [
        f"{module}:{line}"
        for frame, line in walk_tb(error.__traceback__)
        if _is_app_module(module := frame.f_globals.get("__name__"))
    ]
    return {
        "error_type": name if name.isidentifier() else None,
        "error_location": places[-1] if places else None,
    }
