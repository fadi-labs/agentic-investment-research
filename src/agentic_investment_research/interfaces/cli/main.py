"""Command-line entry point."""

import argparse
import logging
import os
import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NoReturn
from uuid import uuid4
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel

from agentic_investment_research.application.clock import local_date
from agentic_investment_research.application.database import DatabaseError
from agentic_investment_research.application.health import check_health
from agentic_investment_research.application.log_fields import (
    Command,
    Outcome,
    error_type,
)
from agentic_investment_research.application.progress import Step
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    SettingsError,
    masked,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import (
    Settings,
)
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.application.update.importing import (
    AsOfAnswer,
    ConfirmAsOf,
    HashKeyMissing,
    ImportRunning,
)
from agentic_investment_research.domain.portfolio.portfolio import AsOfSource
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli import status_markdown
from agentic_investment_research.interfaces.cli.render.import_summary import (
    print_summary,
)
from agentic_investment_research.interfaces.cli.render.output import say
from agentic_investment_research.interfaces.cli.render.progress import (
    ProgressLine,
    RateLimitWaits,
)
from agentic_investment_research.interfaces.cli.render.status import (
    price_hint_text,
    print_status,
    terminal_text,
)
from agentic_investment_research.interfaces.composition import (
    CommandSpan,
    load_settings,
    make_clock,
    make_sleeper,
    make_token_check,
    prepare_database,
    prepare_telemetry,
    read_status,
    run_update,
    start_command_log,
    start_command_span,
    status_files,
    write_status_report,
)

_logger = logging.getLogger(__name__)


# Later phases build these (FR-081)
_STUBS: dict[Command, str] = {
    "run": "show what changed since the last run",
    "report": "show a research report",
    "allocate": "suggest how to invest an amount",
    "sell-check": "check what selling a holding would mean",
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


@dataclass(frozen=True)
class _ImportOptions:
    as_of: date | None
    yes: bool
    usage_error: Callable[[str], NoReturn]
    retry_failed: bool = False


_INVALID_DATE = "Give a date as YYYY-MM-DD, not after today."


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a date as YYYY-MM-DD") from None


def _confirm(options: _ImportOptions, today: date) -> ConfirmAsOf:
    """How the snapshot date of a holdings export without one is found."""
    if options.as_of is not None:
        given = options.as_of
        return lambda name, file_date: AsOfAnswer(given, AsOfSource.USER)
    if options.yes:
        return lambda name, file_date: AsOfAnswer(file_date, AsOfSource.FILE_TIME)
    if not sys.stdin.isatty():
        return lambda name, file_date: None

    def ask(name: str, file_date: date) -> AsOfAnswer | None:
        while True:
            say(
                f"Snapshot date for {fmt.shown(name)} [{file_date.isoformat()}]: ",
                end="",
            )
            line = sys.stdin.readline()
            if not line:
                say()
                return None  # end of input
            text = line.strip()
            if not text:
                return AsOfAnswer(file_date, AsOfSource.FILE_TIME)
            with suppress(ValueError):
                typed = date.fromisoformat(text)
                if typed <= today:
                    return AsOfAnswer(typed, AsOfSource.USER)
            say(_INVALID_DATE)

    return ask


def _import(
    loaded: LoadedSettings[Settings],
    options: _ImportOptions,
    span: CommandSpan | None = None,
) -> Outcome:
    clock = make_clock()
    today = local_date(clock, ZoneInfo(loaded.settings.markets.timezone))
    if options.as_of is not None and options.as_of > today:
        options.usage_error("argument --as-of: must not be after today")
    progress = ProgressLine()
    confirm = _confirm(options, today)

    def confirm_as_of(name: str, file_date: date) -> AsOfAnswer | None:
        progress.clear()  # a question may follow
        return confirm(name, file_date)

    waits = RateLimitWaits(progress, make_sleeper())

    try:
        progress(Step.DATABASE)
        prepare_database(loaded)
        summary = run_update(
            loaded,
            confirm_as_of,
            clock,
            on_wait=waits.announce,
            sleeper=waits,
            retry_failed=options.retry_failed,
            on_progress=progress,
        )
    except DatabaseError as error:
        progress.clear()
        print(error, file=sys.stderr)
        return "failed"
    except ImportRunning:
        progress.clear()
        print("Another import is running.", file=sys.stderr)
        return "failed"
    except SettingsError as error:
        progress.clear()
        print(error, file=sys.stderr)
        return "failed"
    except HashKeyMissing as error:
        progress.clear()
        print(error, file=sys.stderr)
        return "failed"
    finally:
        progress.clear()
    if span is not None:
        # Counts only: the rows held for ISIN gaps and the instruments of the run
        gaps = sum(len(outcome.isin_gaps) for outcome in summary.outcomes)
        found = summary.instruments.counts if summary.instruments is not None else {}
        span.set_counts({**found, **({"isin_gaps": gaps} if gaps else {})})
    print_summary(summary, loaded.settings.brokers, status_files(loaded))
    return "ok" if summary.succeeded else "failed"


def _markdown(loaded: LoadedSettings[Settings], report: StatusReport) -> str:
    zone = ZoneInfo(loaded.settings.markets.timezone)
    return status_markdown.render(
        report,
        generated=make_clock().now().astimezone(zone),
        disclaimer=loaded.settings.reports.disclaimer,
        terminal=terminal_text(report),
        price_hints=price_hint_text(report),
    )


def _status(
    loaded: LoadedSettings[Settings],
    span: CommandSpan | None = None,
    *,
    to_file: bool = False,
) -> Outcome:
    progress = ProgressLine()
    try:
        progress(Step.DATABASE)
        prepare_database(loaded)
        progress(Step.STORED_DATA)
        report = read_status(loaded, make_clock())
    except DatabaseError as error:
        progress.clear()
        print(error, file=sys.stderr)
        return "failed"
    finally:
        progress.clear()
    if span is not None and report.reconciliation is not None:
        # Counts only (REQ-023)
        span.set_counts(report.reconciliation.counts)
    if span is not None and report.valuation is not None:
        span.set_counts(report.valuation.counts)
    print_status(report)
    if to_file:
        try:
            path = write_status_report(loaded, _markdown(loaded, report))
        except OSError:
            # Without the error's text, which could hold a full path
            print("The status report could not be written.", file=sys.stderr)
            return "failed"
        say(f"Report written to {path}")
    return "ok"


def _execute(
    command: Command,
    loaded: LoadedSettings[Settings],
    options: _ImportOptions | None = None,
    span: CommandSpan | None = None,
    to_file: bool = False,
) -> Outcome:
    if command in _STUBS:
        print(f"{command} is not implemented yet", file=sys.stderr)
        return "not_implemented"
    outcome: Outcome = "ok"
    if command == "config show":
        _show_config(loaded)
    elif command == "import":
        assert options is not None
        outcome = _import(loaded, options, span)
    elif command == "status":
        outcome = _status(loaded, span, to_file=to_file)
    else:
        clock = make_clock()
        report = check_health(
            loaded,
            prepare_database,
            lambda: make_token_check(loaded, clock),
        )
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


def _run(
    command: Command,
    run_id: str,
    options: _ImportOptions | None = None,
    to_file: bool = False,
) -> int:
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
                outcome = _execute(command, loaded, options, span, to_file)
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
    importing = commands.add_parser(
        "import", help="import the broker exports in the import folder"
    )
    choice = importing.add_mutually_exclusive_group()
    choice.add_argument(
        "--as-of",
        type=_iso_date,
        metavar="YYYY-MM-DD",
        help="the snapshot date of each holdings export without a date",
    )
    choice.add_argument(
        "--yes",
        action="store_true",
        help="accept each such export's modification date without asking",
    )
    importing.add_argument(
        "--retry-failed",
        action="store_true",
        help="try again, in this run only, each price whose last attempt failed "
        "and is still waiting",
    )
    status = commands.add_parser("status", help="show what was imported, and when")
    status.add_argument(
        "--report",
        action="store_true",
        help="also write it as Markdown to status.md in reports.folder",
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

    options = (
        _ImportOptions(
            arguments.as_of, arguments.yes, importing.error, arguments.retry_failed
        )
        if command == "import"
        else None
    )
    run_id = uuid4().hex
    try:
        to_file = command == "status" and arguments.report
        return _run(command, run_id, options, to_file)
    except BaseException as error:
        return _report(error, run_id)
