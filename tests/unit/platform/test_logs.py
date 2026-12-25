import json
import logging
import os
import subprocess
import sys
import threading
import warnings
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import FrameType
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
    LoggingSettings,
)
from agentic_investment_research.application.update.importing import import_exports
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from agentic_investment_research.interfaces.cli.main import main
from tests.support.importing import planted_import

pytestmark = pytest.mark.usefixtures("restored_process")

APP = main.__module__
SETTINGS_MODELS = LoggingSettings.__module__
# A module that is really imported, because only those names are written
LIBRARY = "yaml.connection"
RUN_ID = "0123456789abcdef0123456789abcdef"
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}

type Start = Callable[..., None]
type Lines = Callable[[], list[dict[str, Any]]]


@pytest.fixture
def start(documented: dict[str, dict[str, Any]]) -> Start:
    def start(level: str = "INFO", without: str = "") -> None:
        values = documented["logging"]
        fields = [field for field in values["allowed_fields"] if field != without]
        settings = {**values, "level": level, "allowed_fields": fields}
        start_logging(LoggingSettings.model_validate(settings), RUN_ID)

    return start


@pytest.fixture
def lines(capsys: pytest.CaptureFixture[str], fake_values: dict[str, str]) -> Lines:
    """Return the log lines, after checking that there is nothing else."""

    def lines() -> list[dict[str, Any]]:
        output = capsys.readouterr()
        assert output.out == ""
        for value in fake_values.values():
            assert value.removesuffix(" DKK") not in output.err
        assert "Traceback" not in output.err
        assert output.err == "" or output.err.endswith("\n")
        return [json.loads(line) for line in output.err.splitlines()]

    return lines


both_levels = pytest.mark.parametrize("level", ["INFO", "DEBUG"])


@both_levels
def test_line_has_the_standard_fields(start: Start, lines: Lines, level: str) -> None:
    start(level)

    logging.getLogger(APP).log(
        getattr(logging, level), "command_finished", extra={"outcome": "ok"}
    )

    (line,) = lines()
    written = datetime.fromisoformat(line.pop("timestamp"))
    assert written.utcoffset() == timedelta(0)
    assert line == {
        "level": level,
        "logger": APP,
        "event": "command_finished",
        "run_id": RUN_ID,
        "correlation_id": RUN_ID,
        "outcome": "ok",
    }


@both_levels
def test_private_extra_fields_are_not_written(
    start: Start, lines: Lines, fake_values: dict[str, str], level: str
) -> None:
    start(level)
    extra = {
        **fake_values,
        "outcome": "ok",
        "error_type": fake_values["token"],
        "error_location": fake_values["token"],
        "duration_ms": int(fake_values["quantity"]),
        "settings_hash": fake_values["token"],
        "run_id": fake_values["token"],
        "event": fake_values["token"],
    }

    for name in (APP, LIBRARY):
        logging.getLogger(name).log(
            getattr(logging, level), "command_finished", extra=extra
        )

    app, library = lines()
    assert app.keys() == STANDARD | {"outcome"}
    assert app["event"] == "command_finished"
    assert app["run_id"] == RUN_ID
    assert app["outcome"] == "ok"
    assert library.keys() == STANDARD
    assert library["event"] == "library_message"
    assert library["logger"] == "yaml"
    assert library["run_id"] == RUN_ID


@pytest.mark.parametrize("name", [APP, LIBRARY])
def test_fields_of_the_adapter_cannot_be_supplied(
    start: Start, lines: Lines, fake_values: dict[str, str], name: str
) -> None:
    start()
    own_fields = {"duration_ms": int(fake_values["quantity"])}

    logging.getLogger(name).info("command_finished", extra={"own_fields": own_fields})

    (line,) = lines()
    assert line.keys() == STANDARD


@both_levels
@pytest.mark.parametrize(
    ("name", "event"), [(APP, "unknown_event"), (LIBRARY, "library_message")]
)
def test_private_values_and_text_are_not_written(
    start: Start,
    lines: Lines,
    fake_values: dict[str, str],
    level: str,
    name: str,
    event: str,
) -> None:
    start(level)
    logger, number = logging.getLogger(name), getattr(logging, level)

    for value in fake_values.values():
        extra = {"outcome": value, "command": f"allocate {value}", "profile": value}
        logger.log(number, f"bought {value}", extra=extra)
        logger.log(number, "bought %s", value, extra=extra)
        logger.log(number, "bought %(value)s", {"value": value}, stack_info=True)

    written = lines()
    assert len(written) == 12
    for line in written:
        assert line.keys() == STANDARD
        assert line["event"] == event


def raise_in(module: str, code: str) -> Exception:
    """Run code as if it were in the module, and return the exception it raises."""

    def fail(text: str) -> None:
        raise ValueError(text)

    try:
        exec(code, {"__name__": module, "fail": fail})
    except Exception as error:
        return error
    raise AssertionError("no exception")


@both_levels
@pytest.mark.parametrize("name", [APP, LIBRARY])
@pytest.mark.parametrize(
    ("module", "location"),
    [
        (APP, {"error_location": f"{APP}:3"}),
        ("synthetic_library", {}),
        ("agentic_investment_research_other", {}),
    ],
)
def test_exception_gives_only_its_type_and_location(
    start: Start,
    lines: Lines,
    fake_values: dict[str, str],
    level: str,
    name: str,
    module: str,
    location: dict[str, str],
) -> None:
    start(level)
    text = " ".join(fake_values.values())
    # `fail` is outside the app, like a library that the app calls
    error = raise_in(module, f"def step():\n\n    fail({text!r})\nstep()")
    error.add_note(text)
    error.__cause__ = KeyError(text)

    logging.getLogger(name).log(
        getattr(logging, level), "unexpected_error", exc_info=error
    )

    (line,) = lines()
    assert line.keys() == STANDARD | {"error_type"} | location.keys()
    assert line["error_type"] == "ValueError"
    assert location.items() <= line.items()


def test_error_fields_come_only_from_a_real_exception(
    start: Start, lines: Lines, fake_values: dict[str, str]
) -> None:
    start()
    token = fake_values["token"]
    logger = logging.getLogger(APP)

    logger.error("unexpected_error", exc_info=True)  # there is none
    logger.error("unexpected_error", exc_info=(token, token, None))  # type: ignore[arg-type]
    logger.error("unexpected_error", exc_info=type(f"{token} x", (Exception,), {})())

    assert [line.keys() for line in lines()] == [STANDARD] * 3


@pytest.mark.parametrize(
    "field",
    ["level", "logger", "command", "profile", "outcome", "error_type"]
    + ["error_location"],
)
def test_field_removed_from_the_setting_is_not_written(
    start: Start, lines: Lines, field: str
) -> None:
    extra = {"command": "health", "profile": "dev", "outcome": "ok"}
    error = raise_in(APP, "1 / 0")

    for without in ("", field):
        start(without=without)
        logging.getLogger(APP).error("unexpected_error", exc_info=error, extra=extra)

    before, after = lines()
    assert before.keys() - after.keys() == {field}


def test_library_with_its_own_level_follows_the_setting(
    start: Start, lines: Lines
) -> None:
    start("WARNING")
    logger = logging.getLogger("synthetic_library.verbose")
    logger.setLevel("DEBUG")

    logger.info("text")
    logger.warning("text")

    assert [line["level"] for line in lines()] == ["WARNING"]


@pytest.mark.parametrize("name", [APP, LIBRARY])
def test_log_call_with_wrong_arguments_is_written_without_them(
    start: Start, lines: Lines, fake_values: dict[str, str], name: str
) -> None:
    start()

    logging.getLogger(name).info("bought %d %d", fake_values["token"])

    (line,) = lines()
    assert line.keys() == STANDARD


@pytest.mark.parametrize("error", [OSError, ValueError, RecursionError])
def test_stream_that_fails_prints_and_raises_nothing(
    start: Start,
    lines: Lines,
    fake_values: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
) -> None:
    attempts = []

    class FailingStream:
        def write(self, text: str) -> None:
            attempts.append(text)
            if len(attempts) == 1:
                raise error(fake_values["token"])

    start()
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", FailingStream())
        logging.getLogger(APP).error("bought %s", fake_values["amount"])

    assert len(attempts) == 1
    assert lines() == []


def test_line_break_in_a_message_gives_one_line(start: Start, lines: Lines) -> None:
    start()

    logging.getLogger(APP).info("command_started\nsecond")
    logging.getLogger(LIBRARY).info("first\nsecond\r third")

    assert [line["event"] for line in lines()] == ["unknown_event", "library_message"]


@pytest.mark.parametrize(
    "name",
    ["synthetic\nlibrary", "synthetic\n", "synthetic library", "synthetic-library"]
    + ["synthetisk_ø", "agentic_investment_research.not a module"],
)
def test_logger_name_that_does_not_fit_is_left_out(
    start: Start, lines: Lines, name: str
) -> None:
    start()

    logging.getLogger(name).info("text")

    (line,) = lines()
    assert line.keys() == STANDARD - {"logger"}


@pytest.mark.parametrize("value", ["token", "account_number"])
@pytest.mark.parametrize("suffix", ["", ".connection"])
def test_library_logger_named_after_a_private_value_is_left_out(
    start: Start, lines: Lines, fake_values: dict[str, str], value: str, suffix: str
) -> None:
    start()

    logging.getLogger(f"{fake_values[value]}{suffix}").warning("text")

    (line,) = lines()
    assert line.keys() == STANDARD - {"logger"}


@pytest.mark.parametrize(
    ("name", "written"),
    [("yaml", "yaml"), (LIBRARY, "yaml")] + [("root", "root"), ("py.warnings", "py")],
)
def test_known_library_logger_is_written(
    start: Start,
    lines: Lines,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    written: str,
) -> None:
    # Pytest has a module with this name, the app does not
    monkeypatch.delitem(sys.modules, "py", raising=False)
    start()

    logging.getLogger(name).warning("text")

    (line,) = lines()
    assert line["logger"] == written


def test_level_outside_the_table_is_left_out(start: Start, lines: Lines) -> None:
    start()

    logging.getLogger(LIBRARY).log(25, "text")

    (line,) = lines()
    assert line.keys() == STANDARD - {"level"}


def fail_in_thread(text: str) -> None:
    thread = threading.Thread(target=raise_error, args=(text,))
    thread.start()
    thread.join()


def fail_in_del(text: str) -> None:
    class Planted:
        def __del__(self) -> None:
            raise_error(text)

    Planted()


def fail_at_top_level(text: str) -> None:
    try:
        raise_error(text)
    except ValueError:
        sys.excepthook(*sys.exc_info())


def raise_error(text: str) -> None:
    raise ValueError(text)


def warn(text: str) -> None:
    warnings.simplefilter("always")
    warnings.warn(text, stacklevel=1)


uncaught = pytest.mark.parametrize(
    "fail", [fail_in_thread, fail_in_del, fail_at_top_level]
)


@uncaught
def test_uncaught_error_is_logged_without_its_text(
    start: Start, lines: Lines, fake_values: dict[str, str], fail: Callable[[str], None]
) -> None:
    silence()
    start("ERROR")

    fail(" ".join(fake_values.values()))

    (line,) = lines()
    assert line.keys() == STANDARD | {"error_type"}
    assert line["level"] == "ERROR"
    assert line["event"] == "unexpected_error"
    assert line["error_type"] == "ValueError"


@uncaught
@pytest.mark.parametrize("kind", [ValueError, KeyboardInterrupt])
def test_uncaught_error_that_cannot_be_logged_prints_and_raises_nothing(
    lines: Lines,
    fake_values: dict[str, str],
    fail: Callable[[str], None],
    kind: type[BaseException],
) -> None:
    attempts = []

    class FailingHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            attempts.append(record)
            raise kind(fake_values["token"])

    silence()
    logging.getLogger().handlers = [FailingHandler()]

    fail(" ".join(fake_values.values()))

    assert len(attempts) == 1
    assert lines() == []


FAIL_AT_SHUTDOWN = """
import importlib
import sys

# First, as in the app: the order of imports decides what Python clears first
import agentic_investment_research.interfaces.cli.main
from agentic_investment_research.application.settings.settings_models import LoggingSettings
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)


class Planted:
    def __init__(self, text):
        self.text = text

    def __del__(self):
        raise ValueError(self.text)


module, settings, run_id, text = sys.argv[1:]
silence()
start_logging(LoggingSettings.model_validate_json(settings), run_id)
importlib.import_module(module).planted = Planted(text)
"""


@pytest.mark.parametrize("module", ["threading", "os", "yaml", SETTINGS_MODELS])
def test_error_at_shutdown_prints_no_stack_trace(
    documented: dict[str, dict[str, Any]], fake_values: dict[str, str], module: str
) -> None:
    """Python clears modules one by one at the end, so the log code may be gone."""
    settings = json.dumps(documented["logging"])
    text = " ".join(fake_values.values())

    result = subprocess.run(
        [sys.executable, "-c", FAIL_AT_SHUTDOWN, module, settings, RUN_ID, text],
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    for value in fake_values.values():
        assert value not in result.stderr
    # Either a log line or nothing. Module names may be unknown by then
    for line in result.stderr.splitlines():
        assert line.startswith("{"), result.stderr
        assert json.loads(line).keys() <= STANDARD | {"error_type"}


def test_thread_that_exits_is_not_an_error(start: Start, lines: Lines) -> None:
    silence()
    start()

    thread = threading.Thread(target=sys.exit)
    thread.start()
    thread.join()

    assert lines() == []


def test_python_warning_is_logged_without_its_text(
    start: Start, lines: Lines, fake_values: dict[str, str]
) -> None:
    silence()
    start()

    warn(" ".join(fake_values.values()))

    (line,) = lines()
    assert line.keys() == STANDARD
    assert line["level"] == "WARNING"
    assert line["event"] == "library_message"


@uncaught
def test_uncaught_error_prints_nothing_before_logging_starts(
    lines: Lines, fail: Callable[[str], None]
) -> None:
    silence()

    fail("text")

    assert lines() == []


def test_messages_and_warnings_print_nothing_before_logging_starts(
    lines: Lines,
) -> None:
    # As in a new process, where Python prints warnings and errors itself
    logging.getLogger().handlers.clear()
    silence()

    logging.getLogger(LIBRARY).critical("text")
    logging.getLogger(APP).critical("unexpected_error")
    warn("text")

    assert lines() == []


def test_library_warning_during_the_handler_swap_is_never_printed_raw(
    start: Start, lines: Lines, fake_values: dict[str, str]
) -> None:
    root, library = logging.getLogger(), logging.getLogger(LIBRARY)
    # In a new process there are no handlers from pytest to hide the gap
    root.handlers[:] = [logging.NullHandler()]
    handler_counts = []

    def log_at_each_step(frame: FrameType, event: str, arg: object) -> Any:
        """Do what another thread could do between any two steps of the swap."""
        if frame.f_globals.get("__name__") not in (silence.__module__, "logging"):
            return None
        frame.f_trace_opcodes = True
        handler_counts.append(len(root.handlers))
        library.warning("bought %s", fake_values["token"])
        return log_at_each_step

    previous = sys.gettrace()
    sys.settrace(log_at_each_step)
    try:
        silence()
        start()
        silence()
    finally:
        sys.settrace(previous)

    assert {line["event"] for line in lines()} == {"library_message"}
    assert set(handler_counts) == {1}


def test_opentelemetry_variables_are_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "a=b")
    monkeypatch.setenv("HOTEL_NAME", "synthetic")
    others = {n: v for n, v in os.environ.items() if not n.startswith("OTEL_")}

    silence()

    assert dict(os.environ) == others
    assert "HOTEL_NAME" in os.environ


# Spec 009: a whole import logs events and outcomes only (US3-AS7, SC-005)

IMPORT_NOW = datetime(2026, 12, 9, 20, 15, tzinfo=UTC)


@both_levels
def test_a_whole_import_logs_no_name_hash_account_or_cell(
    start: Start, lines: Lines, level: str
) -> None:
    planted = planted_import(IMPORT_NOW)
    start(level)

    summary = import_exports(
        folder=planted.folder,
        reader=planted.reader,
        store=planted.store,
        clock=FrozenClock(IMPORT_NOW),
        zone=ZoneInfo("Europe/Copenhagen"),
        confirm_as_of=lambda name, day: None,
        accounts=[
            AccountSettings(id="depot", broker="nordnet", type="regular", label="A")
        ],
        max_file_mb=1,
        imports_days=30,
        overrides=(),
        markets={},
    )

    written = lines()
    assert len(summary.outcomes) == 5
    assert [line["event"] for line in written] == [
        "import_file_imported",
        "import_file_failed",
        "import_file_held",
        "import_file_failed",
        "import_file_failed",
        "import_retention_finished",
    ]
    for line in written:
        assert set(line) == STANDARD | {"outcome"}, line
    text = json.dumps(written)
    for value in planted.secrets:
        assert value not in text, value


# Spec 010, research R13: the counts of a resolution run, and nothing else


COUNTS = {
    "instruments": 14,
    "instruments_new": 2,
    "instruments_completed": 1,
    "instruments_unresolved": 3,
    "links_changed": 9,
    "skipped": 1,
    "isin_gaps": 4,
}


@both_levels
def test_the_resolution_event_has_its_counts_and_no_private_value(
    start: Start, lines: Lines, fake_values: dict[str, str], level: str
) -> None:
    start(level)
    private = {
        **fake_values,
        "holding_name": "Planted Name Ltd",
        "ticker": "PLNT",
        "isin": "DK0000000019",
        "market": "Planted Market",
    }

    logging.getLogger(APP).info("instruments_resolved", extra={**private, **COUNTS})

    (line,) = lines()
    assert line.keys() == STANDARD | COUNTS.keys()
    assert line["event"] == "instruments_resolved"
    assert {name: line[name] for name in COUNTS} == COUNTS
    text = json.dumps(line)
    for value in ("Planted", "PLNT", "DK0000000019"):
        assert value not in text


def test_a_count_that_is_text_is_not_written(
    start: Start, lines: Lines, fake_values: dict[str, str]
) -> None:
    start()

    logging.getLogger(APP).info(
        "instruments_resolved",
        extra={
            "instruments": "Planted Name Ltd",
            "links_changed": fake_values["token"],
        },
    )

    (line,) = lines()
    assert line.keys() == STANDARD


def test_a_count_removed_from_the_setting_is_not_written(
    start: Start, lines: Lines
) -> None:
    start(without="links_changed")

    logging.getLogger(APP).info("instruments_resolved", extra=COUNTS)

    (line,) = lines()
    assert line.keys() == STANDARD | (COUNTS.keys() - {"links_changed"})


def test_a_library_cannot_supply_counts(start: Start, lines: Lines) -> None:
    start()

    logging.getLogger(LIBRARY).info("instruments_resolved", extra=COUNTS)

    (line,) = lines()
    assert line.keys() == STANDARD
