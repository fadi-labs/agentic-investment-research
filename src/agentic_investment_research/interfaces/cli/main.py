"""Command-line entry point."""

import argparse
import logging
import os
import sys
from contextlib import suppress
from decimal import Decimal
from uuid import uuid4

import yaml
from pydantic import BaseModel

from agentic_investment_research.application.health import check_health
from agentic_investment_research.application.log_fields import (
    Command,
    Outcome,
    error_type,
)
from agentic_investment_research.application.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    SettingsError,
    masked,
    settings_hash,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.interfaces.composition import (
    load_settings,
    prepare_database,
    prepare_telemetry,
    start_command_log,
    start_command_span,
)

_logger = logging.getLogger(__name__)

# Later phases build these (FR-081)
_STUBS: dict[Command, str] = {
    "import": "import broker files",
    "run": "show what changed since the last run",
    "report": "show a research report",
    "allocate": "suggest how to invest an amount",
    "sell-check": "check what selling a holding would mean",
    "status": "show the latest runs and the age of the data",
    "scorecard": "show how earlier research turned out",
}


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data: object) -> bool:
        return True


def _represent_decimal(dumper: _Dumper, value: Decimal) -> yaml.ScalarNode:
    """Print the number as written, so 0.10 stays 0.10."""
    text = f"{value:f}"
    kind = "float" if "." in text else "int"
    return dumper.represent_scalar(f"tag:yaml.org,2002:{kind}", text)


_Dumper.add_representer(Decimal, _represent_decimal)


def _show_config(loaded: LoadedSettings[BaseModel]) -> None:
    values = yaml.dump(
        masked(loaded.settings), Dumper=_Dumper, allow_unicode=True, sort_keys=False
    )
    mappings = "".join(
        f"# broker mapping: {m.broker}, version {m.mapping.version}, {m.source}\n"
        for m in loaded.broker_mappings
    )
    text = (
        f"# profile: {loaded.profile}\n"
        f"# settings version: {SETTINGS_VERSION}\n"
        f"# settings hash: {settings_hash(loaded.settings, loaded.broker_mappings)}\n"
        f"{mappings}"
        f"{values}"
    )
    # Escape characters the terminal cannot show
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding), end="")


def _execute(command: Command, loaded: LoadedSettings[Settings]) -> Outcome:
    if command in _STUBS:
        print(f"{command} is not implemented yet", file=sys.stderr)
        return "not_implemented"
    outcome: Outcome = "ok"
    if command == "config show":
        _show_config(loaded)
    else:
        report = check_health(loaded, prepare_database)
        for check in report.checks:
            print(check.line())
        outcome = "ok" if report.passed else "failed"
    # Otherwise Python writes the output at exit, too late to report an error
    sys.stdout.flush()
    return outcome


def _drop_unwritable_output() -> None:
    """Keep Python from failing at exit, when it writes what is left of the output."""
    try:
        sys.stdout.flush()
    except BaseException as error:
        # Fails if there is no standard output, or a test has replaced it
        with suppress(Exception):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        # Ctrl+C
        if not isinstance(error, Exception):
            raise


def _report(error: BaseException, run_id: str) -> int:
    """Report what stopped the program without its text, and return the exit code."""
    if isinstance(error, KeyboardInterrupt):
        return 130
    # With anything else, such as `sys.exit("text")`, Python would print it
    if isinstance(error, SystemExit) and isinstance(error.code, int | None):
        return error.code or 0
    _logger.error("unexpected_error", exc_info=error)
    name = error_type(error) or "Exception"
    print(f"Unexpected error: {name} (run id {run_id})", file=sys.stderr)
    return 1


def _run(command: Command, run_id: str) -> int:
    prepare_telemetry()
    try:
        loaded = load_settings()
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 1
    log = start_command_log(loaded, run_id, _logger, command)
    outcome: Outcome
    span = failure = None
    try:
        span = start_command_span(loaded, run_id, command)
        with log.timed():
            try:
                outcome = _execute(command, loaded)
            except BaseException:
                _drop_unwritable_output()
                raise
        code = 0 if outcome == "ok" else 1
    except BaseException as error:
        code = _report(error, run_id)
        outcome = "failed" if code else "ok"
        failure = error if code else None
    try:
        if span:
            span.end(outcome, failure)
    except BaseException as error:
        # Ctrl+C while the export waits. A failed export raises nothing
        code = _report(error, run_id)
        outcome = "failed"
    log.finish(outcome)
    return code


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentic-investment-research")
    commands = parser.add_subparsers(dest="command", required=True)
    for stub, description in _STUBS.items():
        # No options of its own: argparse would show the value of `--help=20000`
        commands.add_parser(
            stub, help=f"{description} (not implemented yet)", add_help=False
        )
    commands.add_parser(
        "health",
        help="check the settings, the database, the provider keys and Foundry",
    )
    config = commands.add_parser("config", help="work with the settings")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("show", help="print the effective settings")
    arguments, others = parser.parse_known_args()
    if arguments.command in _STUBS:
        if "-h" in others or "--help" in others:
            commands.choices[arguments.command].print_help()
            parser.exit()
    elif others:
        parser.error(f"unrecognized arguments: {' '.join(others)}")
    command: Command = (
        "config show" if arguments.command == "config" else arguments.command
    )

    run_id = uuid4().hex
    try:
        return _run(command, run_id)
    except BaseException as error:
        return _report(error, run_id)
