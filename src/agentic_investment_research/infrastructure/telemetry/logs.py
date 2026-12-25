"""Write log lines that hold only known fields, whatever is logged.

Nothing here reads or searches message text. Each line is built from the field table.
"""

import json
import logging
import os
import sys
import threading
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from time import perf_counter
from traceback import walk_tb
from types import TracebackType

from agentic_investment_research.application.log_fields import (
    Command,
    Event,
    Outcome,
    deployment_names,
    error_type,
    safe_fields,
)
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    LOG_FIELDS,
    LogFieldName,
    LoggingSettings,
    Settings,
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


def start_logging(
    settings: LoggingSettings,
    run_id: str,
    first: logging.LogRecord | None = None,
    models: Collection[str] = (),
) -> None:
    """Send every log call in the process to standard error, as JSON lines.

    The first record is written whatever the level.
    """
    handler = _Handler(settings.level)
    handler.setFormatter(_Formatter(settings.allowed_fields, run_id, models))
    if first:
        # Before other threads can use the handler
        handler.emit(first)
    _replace_handlers(handler)
    logging.getLogger().setLevel(settings.level)


class CommandLog:
    """Starts logging for one command, and writes its first and last line."""

    def __init__(
        self,
        loaded: LoadedSettings[Settings],
        run_id: str,
        logger: logging.Logger,
        command: Command,
    ) -> None:
        started = _CommandRecord(
            logger.name,
            "command_started",
            {"command": command, "profile": loaded.profile},
            {
                "settings_hash": settings_hash(loaded.settings, loaded.broker_mappings),
                "settings_version": SETTINGS_VERSION,
            },
        )
        start_logging(
            loaded.settings.logging,
            run_id,
            started,
            deployment_names(loaded.settings),
        )
        self._logger = logger
        self._command = command
        self._duration_ms = 0

    @contextmanager
    def timed(self) -> Iterator[None]:
        """Measure the command itself, without opening or exporting its span."""
        started = perf_counter()
        try:
            yield
        finally:
            self._duration_ms = int((perf_counter() - started) * 1000)

    def finish(self, outcome: Outcome) -> None:
        """Write the last line, with the measured time."""
        self._logger.handle(
            _CommandRecord(
                self._logger.name,
                "command_finished",
                {"command": self._command, "outcome": outcome},
                {"duration_ms": self._duration_ms},
            )
        )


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


class _CommandRecord(logging.LogRecord):
    """Holds fields that callers may not supply. They can make only plain records."""

    def __init__(
        self,
        logger: str,
        event: Event,
        extra: Mapping[str, str],
        own_fields: Mapping[LogFieldName, str | int],
    ) -> None:
        super().__init__(logger, logging.INFO, "", 0, event, None, None)
        self.__dict__.update(extra)
        self.own_fields = own_fields


def write_line(text: str) -> None:
    """Write to the current standard error, in one call, so that lines do not mix."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


class _Handler(logging.Handler):
    """Has a level too, because the root level does not apply to other loggers' calls."""

    def emit(self, record: logging.LogRecord) -> None:
        # Python's own handlers print the message and its values when this fails
        with suppress(Exception):
            write_line(self.format(record))


class _Formatter(logging.Formatter):
    """Holds the ids itself, so that lines from other threads get them too."""

    def __init__(
        self,
        allowed: Collection[LogFieldName],
        run_id: str,
        models: Collection[str] = (),
    ) -> None:
        super().__init__()
        self._allowed = allowed
        self._run_id = run_id
        self._models = models

    def format(self, record: logging.LogRecord) -> str:
        # Only app code can supply fields
        supplied = (
            {**record.__dict__, "event": record.msg}
            if is_in_app(record.name)
            else {"event": _LIBRARY_MESSAGE}
        )
        created = datetime.fromtimestamp(record.created, UTC)
        fields: dict[LogFieldName, str | int | None] = {
            **safe_fields(supplied, self._allowed, self._models),
            "timestamp": created.isoformat(timespec="microseconds"),
            "level": _LEVELS.get(record.levelno),
            "logger": _logger_name(record.name),
            "run_id": self._run_id,
            "correlation_id": self._run_id,
            **error_fields(record.exc_info[1] if record.exc_info else None),
            **(record.own_fields if isinstance(record, _CommandRecord) else {}),
        }
        return json.dumps(chosen_fields(fields, self._allowed))


def chosen_fields(
    fields: Mapping[LogFieldName, str | int | None], allowed: Collection[LogFieldName]
) -> dict[LogFieldName, str | int]:
    """Return the fields that are allowed and have a value, in the order of the table."""
    return {
        name: value
        for name in LOG_FIELDS
        if name in allowed and (value := fields.get(name)) is not None
    }


def is_in_app(name: str) -> bool:
    """Return whether a logger or tracer belongs to the app's own code."""
    return name.partition(".")[0] == _PACKAGE


def _is_app_module(name: object) -> bool:
    return isinstance(name, str) and is_in_app(name) and name in sys.modules


def _logger_name(name: str) -> str | None:
    if is_in_app(name):
        return name if _is_app_module(name) else None
    first = name.partition(".")[0]
    # A logger can have any name, also a token. Only known names are safe
    return first if first in _PYTHON_LOGGERS or first in sys.modules else None


def error_fields(error: object) -> dict[LogFieldName, str | None]:
    """Describe a real exception without its message, notes, cause or stack trace."""
    if not isinstance(error, BaseException):
        return {}
    places = [
        f"{module}:{line}"
        for frame, line in walk_tb(error.__traceback__)
        if _is_app_module(module := frame.f_globals.get("__name__"))
    ]
    return {
        "error_type": error_type(error),
        "error_location": places[-1] if places else None,
    }
