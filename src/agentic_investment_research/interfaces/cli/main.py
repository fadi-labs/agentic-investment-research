"""Command-line entry point."""

import argparse
import io
import logging
import os
import sys
import textwrap
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stdout, suppress
from dataclasses import dataclass, replace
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
from agentic_investment_research.application.importing import (
    AsOfAnswer,
    ConfirmAsOf,
    FileOutcome,
    HashKeyMissing,
    HeldReason,
    ImportRunning,
    ImportSummary,
    Note,
)
from agentic_investment_research.application.importing import (
    Outcome as FileResult,
)
from agentic_investment_research.application.instruments import (
    InstrumentLine,
    InstrumentStatus,
    ResolutionSummary,
    StatusFiles,
    UnresolvedGroup,
)
from agentic_investment_research.application.log_fields import (
    Command,
    Outcome,
    error_type,
)
from agentic_investment_research.application.market_data import (
    HOLDINGS_EXPORT,
    HistorySummary,
    MarketDataStatus,
    MarketDataSummary,
    SourceSummary,
)
from agentic_investment_research.application.positions import (
    NOT_TAX,
    AccountReconciliation,
    FixItem,
    FixKind,
    ReconciliationStatus,
)
from agentic_investment_research.application.price_history import (
    PriceHistoryStatus,
)
from agentic_investment_research.application.settings import (
    SETTINGS_VERSION,
    LoadedSettings,
    SettingsError,
    masked,
    settings_hash,
)
from agentic_investment_research.application.settings_models import (
    BrokersSettings,
    Settings,
)
from agentic_investment_research.application.status import KindStatus, StatusReport
from agentic_investment_research.application.structure import (
    StructureStatus,
    StructureStatusRow,
)
from agentic_investment_research.application.valuation import (
    COST_IS_ZERO,
    COST_IS_ZERO_IN_BASE,
    COST_SETTLEMENT_IS_ZERO,
    COST_TRADING_IS_ZERO,
    ValuationStatus,
)
from agentic_investment_research.application.valuation import (
    FixItem as ValuationFixItem,
)
from agentic_investment_research.application.valuation import (
    PolicyStatus as PolicyStatusReport,
)
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import (
    Coverage,
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.income import IncomeLine
from agentic_investment_research.domain.instruments import (
    GapGroup,
    Identity,
    IsinGapReason,
    OverrideGap,
    group_gaps,
    suggest_override,
)
from agentic_investment_research.domain.investment_policy import (
    PolicyResult,
    PolicyStatus,
)
from agentic_investment_research.domain.ledger import (
    identity_key,
)
from agentic_investment_research.domain.market_data import (
    Freshness,
    Group,
)
from agentic_investment_research.domain.portfolio import AsOfSource, FailureReason
from agentic_investment_research.domain.reconciliation import (
    ReconcileFeeBasis,
    ReconcileFlag,
    Reconciliation,
)
from agentic_investment_research.domain.technicals import HistoryState
from agentic_investment_research.domain.valuation import (
    HoldingValue,
    Valuation,
    display_weights,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli import status_markdown
from agentic_investment_research.interfaces.cli.status_markdown import TerminalText
from agentic_investment_research.interfaces.composition import (
    CommandSpan,
    load_settings,
    make_clock,
    prepare_database,
    prepare_telemetry,
    read_status,
    run_import,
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
_HELD = {
    HeldReason.NO_ACCOUNT: "no account for {broker} in portfolio.accounts",
    HeldReason.OTHER_ACCOUNT: "the export belongs to another {broker} account "
    "(account {account}), which is not supported yet, or "
    "AIR_BROKERS__ACCOUNT_HASH_KEY has changed",
    HeldReason.NO_SNAPSHOT_DATE: "no snapshot date: run in a terminal, or give "
    "--as-of or --yes",
    HeldReason.UNREADABLE: "could not be read (open in another program?)",
}
_NOTES = {
    Note.NOT_CURRENT: "not the current snapshot, a later one exists",
    Note.NOT_MOVED: "could not be moved; the next import records it again",
    Note.NO_REPORT: "moved to failed, but its error report could not be written",
}


def _say(text: str = "", end: str = "\n") -> None:
    """Print, escaping what the terminal cannot show."""
    encoding = sys.stdout.encoding or "utf-8"
    shown = text.encode(encoding, "backslashreplace").decode(encoding)
    print(shown, end=end, flush=not end)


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
            _say(
                f"Snapshot date for {fmt.shown(name)} [{file_date.isoformat()}]: ",
                end="",
            )
            line = sys.stdin.readline()
            if not line:
                _say()
                return None  # end of input
            text = line.strip()
            if not text:
                return AsOfAnswer(file_date, AsOfSource.FILE_TIME)
            with suppress(ValueError):
                typed = date.fromisoformat(text)
                if typed <= today:
                    return AsOfAnswer(typed, AsOfSource.USER)
            _say(_INVALID_DATE)

    return ask


def _file_line(outcome: FileOutcome, brokers: BrokersSettings) -> str:
    known = outcome.broker is not None and outcome.kind is not None
    parts = [f"{outcome.broker} {outcome.kind}"] if known else []
    result = outcome.outcome
    if result is FileResult.IMPORTED:
        counts = [f"imported, {outcome.rows_new} new"]
        if outcome.rows_duplicate:
            counts.append(f"{outcome.rows_duplicate} duplicate")
        if outcome.warnings:
            counts.append(fmt.plural(len(outcome.warnings), "warning"))
        text = ", ".join(counts)
    elif result is FileResult.DUPLICATE:
        text = "duplicate file"
    elif result is FileResult.HELD:
        assert outcome.held is not None
        if outcome.held is HeldReason.ISIN_GAPS:
            rows = len(outcome.isin_gaps)
            reason = (
                f"{fmt.plural(rows, 'row')} {'needs' if rows == 1 else 'need'} an ISIN"
            )
        else:
            reason = _HELD[outcome.held].format(
                broker=outcome.broker, account=outcome.account_id
            )
        text = f"held back: {reason}"
    else:
        reasons = {
            FailureReason.TOO_LARGE: f"larger than {brokers.max_file_mb} MB",
            FailureReason.UNRECOGNISED: "matched no enabled mapping",
            FailureReason.INVALID_ROWS: fmt.plural(outcome.error_count, "error"),
            FailureReason.INTERNAL_ERROR: "internal error",
        }
        text = ", ".join(
            ["failed"] + ([reasons[outcome.reason]] if outcome.reason else [])
        )
        if outcome.report:
            text += f"; report {outcome.report}"
    notes = "".join(f"; {_NOTES[note]}" for note in outcome.notes)
    return f"{fmt.shown(outcome.name)}: {', '.join([*parts, text])}{notes}"


def _instruments_line(found: ResolutionSummary) -> str:
    text = f"Instruments: {found.in_use} in use"
    if found.changed:
        text += f", {found.new} new, {found.completed} completed"
    else:
        text += ", no changes"
    if found.unresolved:
        text += f", {found.unresolved} unresolved. Run status for details."
    else:
        text += "."
    return text


def _source_counts(name: str, found: SourceSummary) -> str:
    """`5 fetched, 3 already current, 1 failed`, in that order and without zeros."""
    parts = []
    if found.fetched:
        parts.append(
            f"{found.fetched} {'stored' if name == HOLDINGS_EXPORT else 'fetched'}"
        )
    if found.unchanged:
        parts.append(f"{found.unchanged} already current")
    parts += [
        f"{count} not fetched ({reason.value.replace('_', ' ')})"
        for reason, count in found.not_fetched.items()
    ]
    if found.failed:
        parts.append(f"{found.failed} failed")
    return ", ".join(parts)


def _print_market_data_lines(found: MarketDataSummary) -> None:
    if not found.sources:
        _say("Market data: nothing to fetch.")
        return
    _say("Market data:")
    names = {name: fmt.source_text(name) for name in found.sources}
    width = max(len(text) for text in names.values())
    for name, each in found.sources.items():
        counts = _source_counts(name, each)
        _say(f"  {names[name].ljust(width)}  {counts}".rstrip())


def _history_counts(found: HistorySummary) -> str:
    """`12 backfilled, 3 extended, 2 pending (rate limit), 1 failed`, without zeros."""
    parts = []
    if found.backfilled:
        parts.append(f"{found.backfilled} backfilled")
    if found.extended:
        parts.append(f"{found.extended} extended")
    parts += [
        f"{count} pending ({fmt.reason_text(reason)})"
        for reason, count in found.pending.items()
    ]
    if found.failed:
        parts.append(f"{found.failed} failed")
    return ", ".join(parts) or "already up to date"


def _print_history_lines(found: MarketDataSummary) -> None:
    """The `Price history:` and `Indicators:` lines (spec 013, contracts/cli.md)."""
    if found.history_failed:
        _say("Price history could not be updated.")
    elif not found.history:
        _say("Price history: nothing to fetch.")
    else:
        _say("Price history:")
        names = {name: fmt.source_text(name) for name in found.history}
        width = max(len(text) for text in names.values())
        for name, each in found.history.items():
            _say(f"  {names[name].ljust(width)}  {_history_counts(each)}")
            if each.split_lists:
                lists = f"split lists: {each.split_lists} fetched"
                if each.splits_signalled:
                    lists += f", {each.splits_signalled} after a split signal"
                _say(f"  {' ' * width}  {lists}")
    if found.indicators_failed:
        _say("Indicators could not be computed.")
    elif found.indicators:
        computed = sum(each.computed for each in found.indicators.values())
        unavailable = sum(each.unavailable for each in found.indicators.values())
        stored = sum(each.already_stored for each in found.indicators.values())
        parts = [
            f"{count} {word}"
            for count, word in (
                (computed, "computed"),
                (unavailable, "unavailable"),
                (stored, "already stored"),
            )
            if count
        ]
        _say(f"Indicators: {', '.join(parts) or 'nothing new'}")


def _print_structure_lines(found: MarketDataSummary) -> None:
    """The `Structure:` block of `import` (spec 021, contracts/cli.md)."""
    if found.structure_failed:
        _say("Structure could not be computed.")
        return
    if not found.structure:
        return
    _say("Structure:")
    names = {name: fmt.source_text(name) for name in found.structure}
    width = max(len(text) for text in names.values())
    for name, each in found.structure.items():
        parts = [
            f"{count} {word}"
            for count, word in (
                (each.computed, "computed"),
                (each.unavailable, "unavailable"),
                (each.already_stored, "already stored"),
                (each.failed, "failed"),
            )
            if count
        ]
        _say(f"  {names[name].ljust(width)}   {', '.join(parts)}")


def _gap_line(group: GapGroup) -> str:
    """`"Name"  USD  missing_isin  (2 rows, buy)`: the name in quotes, else the ticker."""
    label = fmt.quoted(group.name) or ([fmt.text(group.ticker)] if group.ticker else [])
    reason = group.reason.value
    if group.reason is IsinGapReason.AMBIGUOUS_ISIN:
        reason += f": {group.fits} ISINs fit; the override decides"
    more = []
    if group.rows > 1:
        more.append(f"{group.rows} rows")
    more += [kind.value for kind in group.types]
    parts = [
        *label,
        *([group.currency] if group.currency else []),
        reason,
        *([f"({', '.join(more)})"] if more else []),
    ]
    return f"  {'  '.join(parts)}"


def _print_isin_gaps(outcome: FileOutcome) -> None:
    """The rows of a file held back for ISIN gaps, once per instrument, each with the
    override that closes it (contracts/cli.md)."""
    for group in group_gaps(outcome.isin_gaps):
        _say(_gap_line(group))
        if group.reason is IsinGapReason.CONFLICTING_OVERRIDES:
            _say(f"    {_CONFLICT_HINT}")
            continue
        missing = ("isin",) if group.market_known else ("isin", "exchange")
        override = suggest_override(
            OverrideGap(name=group.name, ticker=group.ticker, missing=missing)
        )
        if override is None:
            _say(f"    {_NO_MATCH}")
        else:
            _say(f"    - {fmt.text(override)}")


def _print_gap_closing(files: StatusFiles, brokers: BrokersSettings) -> None:
    """Said once per run, after every held file: where to add the overrides, and where
    to look the ISINs up."""
    _say("")
    _say(f"Add these to {files.overrides} and run import again.")
    if files.overrides.startswith(_PROFILE_FOLDER):
        _say(
            f"Entries added to {files.overrides} go under instrument_overrides: instruments:"
        )
    _say("The files stay in the import folder; nothing from them was stored.")
    if brokers.lookup_links:
        _say("")
        _say("Where to look up an ISIN or exchange:")
        for link in brokers.lookup_links:
            _say(f"  {link.label}  {link.url}")


def _print_summary(
    summary: ImportSummary, brokers: BrokersSettings, files: StatusFiles
) -> None:
    if summary.folder_created:
        _say(
            f"Created {brokers.import_folder}. Save your broker exports there, then "
            "run import again."
        )
    for outcome in summary.outcomes:
        _say(_file_line(outcome, brokers))
        for warning in outcome.warnings:
            _say(f"  {warning}")
        _print_isin_gaps(outcome)
    if any(outcome.isin_gaps for outcome in summary.outcomes):
        _print_gap_closing(files, brokers)
    if summary.instruments_failed:
        _say("Instruments could not be resolved.")
    elif summary.instruments is not None:
        _say(_instruments_line(summary.instruments))
    if summary.market_data_failed:
        _say("Market data could not be updated.")
    elif summary.market_data is not None:
        _print_market_data_lines(summary.market_data)
        _print_history_lines(summary.market_data)
        _print_structure_lines(summary.market_data)
        if summary.market_data.needs_attention:
            _say("Run status for details.")
    if summary.outcomes:
        line = (
            f"Imported {summary.count(FileResult.IMPORTED)}, "
            f"duplicate {summary.count(FileResult.DUPLICATE)}, "
            f"failed {summary.count(FileResult.FAILED)}, "
            f"held back {summary.count(FileResult.HELD)}."
        )
    else:
        line = f"Nothing to import in {brokers.import_folder}."
    retention = summary.retention
    if retention is not None:
        line += f" Deleted {retention.deleted} old files."
    _say(line)
    if retention is not None and retention.not_deleted:
        _say(f"Could not delete {retention.not_deleted} old files.")


def _say_wait(provider: str, seconds: int) -> None:
    """Said while a per-minute limit is waited for, so a pause is not a hang."""
    _say(f"  waiting for the {fmt.text(provider)} rate limit (about {seconds} s)")


def _import(
    loaded: LoadedSettings[Settings],
    options: _ImportOptions,
    span: CommandSpan | None = None,
) -> Outcome:
    clock = make_clock()
    today = local_date(clock, ZoneInfo(loaded.settings.markets.timezone))
    if options.as_of is not None and options.as_of > today:
        options.usage_error("argument --as-of: must not be after today")
    try:
        prepare_database(loaded)
    except DatabaseError as error:
        print(error, file=sys.stderr)
        return "failed"
    try:
        summary = run_import(
            loaded,
            _confirm(options, today),
            clock,
            on_wait=_say_wait,
            retry_failed=options.retry_failed,
        )
    except ImportRunning:
        print("Another import is running.", file=sys.stderr)
        return "failed"
    except HashKeyMissing as error:
        print(error, file=sys.stderr)
        return "failed"
    if span is not None:
        # Counts only: the rows held for ISIN gaps and the instruments of the run
        gaps = sum(len(outcome.isin_gaps) for outcome in summary.outcomes)
        found = summary.instruments.counts if summary.instruments is not None else {}
        span.set_counts({**found, **({"isin_gaps": gaps} if gaps else {})})
    _print_summary(summary, loaded.settings.brokers, status_files(loaded))
    return "ok" if summary.succeeded else "failed"


def _kind_line(status: KindStatus) -> str:
    if status.last is None:
        parts = ["no imports yet"]
    else:
        assert status.age_days is not None
        parts = [
            f"last {status.last:%Y-%m-%d %H:%M}",
            fmt.age(status.age_days),
            f"{status.rows_new} new",
            f"{status.rows_duplicate} duplicate",
        ]
        if status.as_of is not None:
            parts.append(f"snapshot as of {status.as_of.isoformat()}")
    if status.failed_since:
        since = " since" if status.last is not None else ""
        parts.append(f"{status.failed_since} failed{since}")
    return f"    {status.kind:<14}{', '.join(parts)}"


def _print_imports(report: StatusReport) -> None:
    _say("Imports")
    if report.no_accounts:
        _say("  No accounts in portfolio.accounts.")
        return
    for account in report.accounts:
        _say(f"  {account.id} ({account.label}, {account.type})")
        for kind in account.kinds:
            _say(_kind_line(kind))
    if report.unknown_failed:
        files = fmt.plural(report.unknown_failed, "file")
        its = "its" if report.unknown_failed == 1 else "their"
        _say(f"  {files} failed before {its} broker was known since the last import.")


def _row_counts(group: UnresolvedGroup) -> str:
    parts = []
    if group.holding_rows:
        parts.append(fmt.plural(group.holding_rows, "holding row"))
    if group.transactions:
        parts.append(fmt.plural(group.transactions, "transaction"))
    return (
        f"  ({', '.join(parts)})" if group.holding_rows + group.transactions > 1 else ""
    )


_NO_MATCH = "nothing to match an override on: no name and no ticker"
_CONFLICT_HINT = "overrides that match it give different ISINs: keep one"
_PROFILE_FOLDER = "config/profiles/"  # not a setting: where profile files are
_PROFILE_NOTE = (  # not a setting: help text
    "    Entries added to {file} go under instrument_overrides: instruments:"
)


def _print_unresolved(group: UnresolvedGroup, files: StatusFiles) -> bool:
    """Print a group; whether it names the overrides file to add an entry to."""
    reason = group.reason.value
    if group.market is not None:
        reason += f' "{fmt.text(group.market)}"'
    parts = [
        f"{group.broker} {group.kind}",
        *fmt.quoted(group.name),
        *([fmt.text(group.ticker)] if group.ticker else []),
        *([group.currency] if group.currency else []),
        reason,
    ]
    _say(f"    {'  '.join(parts)}{_row_counts(group)}")
    names_file = False
    disabled = group.broker not in files.mappings
    if group.market is not None and not disabled:
        _say(
            f'      add "{fmt.text(group.market)}" to the markets map of '
            f"{files.mapping(group.broker)}, or:"
        )
    elif group.override is not None:
        _say(f"      add to {files.overrides}:")
        names_file = True
    if group.hint is not None:
        _say(f"      {group.hint}")
    if group.override is not None:
        _say(f"        - {fmt.text(group.override)}")
    if group.market is not None and disabled:
        _say(
            f"      {group.broker} is not enabled: its mapping applies once it is "
            "enabled again"
        )
    return names_file


def _print_gap(line: InstrumentLine, rest: str, override: str | None) -> None:
    _say(f"    {fmt.instrument_text(line)}{rest}")
    if override is not None:
        _say(f"        - {fmt.text(override)}")


def _entries(positions: Sequence[int]) -> str:
    return ", ".join(f"entry {n}" for n in positions)


def _print_instruments(found: InstrumentStatus) -> None:
    _say("Instruments")
    if found.empty:
        _say("  none yet")
        return
    if found.import_running:
        _say("  Import running: instruments may be out of date.")
    _say(
        f"  {found.held} held, {found.on_watchlist} on the watchlist, "
        f"{fmt.plural(found.benchmarks, 'benchmark')}, "
        f"{fmt.plural(found.past, 'past instrument')}"
    )
    if found.unresolved:
        _say(f"  Unresolved ({len(found.unresolved)}):")
        names_file = [_print_unresolved(g, found.files) for g in found.unresolved]
        # Said once, after the groups, as it holds for every `add to` line
        if any(names_file) and found.files.overrides.startswith(_PROFILE_FOLDER):
            _say(_PROFILE_NOTE.format(file=found.files.overrides))
    if found.invalid_isins:
        _say(f"  Not valid ISIN from the broker ({len(found.invalid_isins)}):")
        for invalid in found.invalid_isins:
            _say(
                f"    {'  '.join([f'{invalid.broker} {invalid.kind}', *fmt.quoted(invalid.name)])}"
            )
    if found.replaced_isins:
        _say(f"  Overrides that replaced a broker ISIN ({len(found.replaced_isins)}):")
        for line in found.replaced_isins:
            _say(f"    {fmt.instrument_text(line)}")
    if found.no_sleeve:
        _say(f"  No sleeve ({len(found.no_sleeve)}):")
        for gap in found.no_sleeve:
            rest = f"  {gap.problem.value}"
            if gap.rule_key is not None:
                rest += f": add {gap.rule_key} to portfolio.sleeve_rules"
            if gap.tags:
                rest += f": {fmt.joined([fmt.text(t) for t in gap.tags])}"
            _print_gap(gap.instrument, rest, gap.override)
    if found.etf_without_kind:
        _say(
            "  ETF without etf_kind, treated as narrow "
            f"({len(found.etf_without_kind)}):"
        )
        for etf in found.etf_without_kind:
            _print_gap(etf.instrument, "", etf.override)
    if found.past_needing_exchange:
        _say(
            "  Past instruments that need an exchange "
            f"({len(found.past_needing_exchange)}):"
        )
        for past in found.past_needing_exchange:
            _say(f"    {past.isin} {past.currency}  listed on {fmt.joined(past.mics)}")
            if past.override is not None:
                _say(f"        - {past.override}")
    if found.conflicting_overrides:
        _say(
            f"  Overrides that conflict ({len(found.conflicting_overrides)}): "
            f"{_entries(found.conflicting_overrides)}"
        )
    if found.unused_overrides:
        _say(
            f"  Overrides that match nothing ({len(found.unused_overrides)}): "
            f"{_entries(found.unused_overrides)}"
        )
    if found.disagreements:
        _say(f"  Fields that two sources set differently ({len(found.disagreements)}):")
        for item in found.disagreements:
            decides, *differ = item.sources
            _say(
                f"    {fmt.instrument_text(item.instrument)}  {item.field}: "
                f"{decides} differs from {fmt.joined(differ)}"
            )
    if found.unlisted_markets:
        shown = ", ".join(
            f"{mic} ({fmt.plural(count, 'instrument')})"
            for mic, count in found.unlisted_markets
        )
        _say(f"  Markets not in the settings ({len(found.unlisted_markets)}): {shown}")
    if found.markets_without_benchmark:
        _say(
            "  Markets without a benchmark: "
            f"{', '.join(found.markets_without_benchmark)}"
        )


def _aligned(cells: Sequence[Sequence[str]], notes: Sequence[str]) -> list[str]:
    """Rows of columns, each padded to the widest, and then their note."""
    widths = [max(len(row[n]) for row in cells) for n in range(len(cells[0]) - 1)]
    lines = []
    for row, note in zip(cells, notes, strict=True):
        padded = [cell.ljust(width) for cell, width in zip(row, widths, strict=False)]
        line = "  ".join([*padded, row[-1]])
        lines.append(f"    {line}{'  ' + note if note else ''}")
    return lines


def _print_prices(found: MarketDataStatus, files: StatusFiles | None) -> None:
    _say(f"  Prices ({len(found.prices)}):")
    cells = [
        [
            *(fmt.quoted(row.name) or [fmt.text(row.isin)]),
            fmt.text(row.market),
            fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
            fmt.source_text(row.source),
            row.freshness.value,
        ]
        for row in found.prices
    ]
    lines = _aligned(cells, [fmt.price_note(row) for row in found.prices])
    for row, line in zip(found.prices, lines, strict=True):
        _say(line)
        for hint in fmt.price_hints(row, files):
            _say(f"        {hint}")


def _print_market_data(found: MarketDataStatus, files: StatusFiles | None) -> None:
    if found.empty:
        _say("Market data")
        _say("  none yet")
        return
    _say(f"Market data (fresh = at most {found.max_age_days} trading day old)")
    if found.prices:
        _print_prices(found, files)
    if found.benchmarks_not_chosen:
        _say(f"  Benchmarks not chosen: {', '.join(found.benchmarks_not_chosen)}")
    if found.fx:
        _say(f"  FX rates ({len(found.fx)}):")
        cells = [
            [
                f"{row.base}→{row.quote}",
                fmt.NO_DATE if row.as_of is None else row.as_of.isoformat(),
                fmt.source_text(row.source),
                row.freshness.value,
            ]
            for row in found.fx
        ]
        notes = [
            fmt.attempt_text(row.attempt_state, row.attempt_reason, row.freshness)
            for row in found.fx
        ]
        for line in _aligned(cells, notes):
            _say(line)
    if found.currencies_without_rate:
        shown = ", ".join(
            f"{fmt.text(currency)} ({fmt.plural(count, 'instrument')})"
            for currency, count in found.currencies_without_rate
        )
        _say(f"  Currencies without a configured rate: {shown}")
    if found.missing_keys:
        shown = ", ".join(
            f"{key.variable} in .env ({fmt.plural(key.instruments, 'instrument')})"
            for key in found.missing_keys
        )
        _say(f"  Missing API keys: {shown}")


def _print_price_history(found: PriceHistoryStatus) -> None:
    if found.empty:
        _say("Price history and indicators")
        _say("  none yet")
        return
    _say(f"Price history and indicators (window = {found.history_days} sessions)")
    cells = [
        [
            *(fmt.quoted(row.name) or [fmt.text(row.isin)]),
            fmt.text(row.market),
            fmt.history_state_text(row.state),
            f"{row.sessions}/{found.history_days}",
            fmt.NO_DATE
            if row.oldest is None or row.newest is None
            else f"{row.oldest.isoformat()} → {row.newest.isoformat()}",
            fmt.indicator_counts(row),
        ]
        for row in found.rows
    ]
    notes = []
    for row in found.rows:
        if row.group is Group.BENCHMARK:
            markets = ", ".join(fmt.text(m) for m in row.benchmark_markets)
            notes.append(f"(benchmark {markets})")
        elif row.group is Group.WATCHLIST:
            notes.append("(watchlist)")
        else:
            notes.append("")
    for row, line in zip(found.rows, _aligned(cells, notes), strict=True):
        _say(line)
        if row.state is HistoryState.FAILED:
            reason = "" if row.reason is None else f": {row.reason.value}"
            _say(f"        last attempt failed{reason}")
            if row.retry_after is not None:
                _say(
                    "        run import --retry-failed to try again now "
                    f"(otherwise on {row.retry_after.isoformat()})"
                )
            continue
        hint = fmt.history_hint(row)
        if hint is not None:
            _say(f"        {hint}")


_NO_ORIGINAL = "fill in original_isin and cost_fraction"
_FIX_HELP = {
    FixKind.HELD_WITHOUT_HISTORY: (
        "the holdings show it but the ledger never bought it: export the account's "
        "transactions from its start and import them"
    ),
    FixKind.COST_UNKNOWN: (
        "shares moved in from another broker: their cost is unknown, so cost basis "
        "and realised results for this instrument stay unavailable"
    ),
    FixKind.HISTORY_INCOMPLETE: (
        "a sale of more shares than the ledger holds: export the account's "
        "transactions from its start and import them"
    ),
}


def _say_not_applied(account: AccountReconciliation) -> None:
    counts = ", ".join(
        f"{count} {reason.value}"
        for reason, count in account.not_applied_counts.items()
    )
    _say(f"    not applied: {counts or 0}")


def _reconcile_lines(
    account: AccountReconciliation, names: Mapping[Identity, str]
) -> None:
    found = account.reconciliation
    if not isinstance(found, Reconciliation):
        _say(
            f"  {fmt.text(account.label)} ({fmt.text(account.broker)})  "
            "no holdings snapshot: nothing to reconcile"
        )
        _say_not_applied(account)
        return
    _say(
        f"  {fmt.text(account.label)} ({fmt.text(account.broker)})  "
        f"reconciled with holdings of {found.as_of.isoformat()}"
    )
    compared = [
        line
        for line in found.lines
        if line.flag is not ReconcileFlag.INSTRUMENT_UNRESOLVED
    ]
    matched = sum(line.flag is ReconcileFlag.MATCH for line in compared)
    _say(f"    {matched} of {len(compared)} holdings match")
    fee_summary = fmt.reconcile_fee_summary(compared)
    if fee_summary is not None:
        _say(f"    {fee_summary}")
    for line in found.lines:
        if (
            line.flag is ReconcileFlag.MATCH
            and line.fee_basis is not ReconcileFeeBasis.FEES_EXCLUDED
        ):
            continue
        mic = (
            fmt.NO_DATE
            if line.instrument is None
            else line.instrument.mic or fmt.NO_DATE
        )
        market = "" if line.instrument is None else f"{fmt.text(mic)}  "
        _say(
            f"    {fmt.line_name(line, names)}  {market}{line.flag.value}  "
            f"{fmt.flag_figures(line)}"
        )
    _say_not_applied(account)


def _print_fix(item: FixItem, allocations_file: str) -> None:
    name = "".join(fmt.quoted(item.name)) or (
        fmt.text(item.instrument.isin) if item.instrument else fmt.NO_DATE
    )
    when = "" if item.on is None else f"  {item.on.isoformat()}"
    _say(f"    {name}  {item.kind.value}{when}")
    if item.kind is FixKind.ALLOCATION_MISSING:
        assert item.entry is not None
        fill = (
            "filling in cost_fraction"
            if "original_isin: ," not in item.entry
            else _NO_ORIGINAL
        )
        carry_on = (
            "; add an entry for each except the line that carries on, which keeps "
            "the rest"
            if item.several
            else ""
        )
        _say(
            "      the cost of the original line cannot be split without the "
            f"fraction; add to {allocations_file}, {fill}{carry_on}:"
        )
        _say(f"        {item.entry}")
    elif item.kind is FixKind.ALLOCATION_INCOMPLETE:
        original = "" if item.instrument is None else fmt.text(item.instrument.isin)
        total = "" if item.total is None else f" {item.total:f}"
        _say(
            f"      the fractions from {original} sum to{total}: they must sum to "
            "exactly 1 when every incoming line has an entry, and to less than 1 "
            "otherwise, so the line without an entry keeps the rest "
            f"(in {allocations_file})"
        )
    else:
        _say(f"      {_FIX_HELP[item.kind]}")


def _print_reconciliation(found: ReconciliationStatus) -> None:
    _say(f"Positions and reconciliation (cost basis: {found.method}; {NOT_TAX})")
    if found.failed:
        _say("  Reconciliation could not be computed.")
        return
    if found.empty:
        _say("  nothing to reconcile")
        return
    for account in found.accounts:
        _reconcile_lines(account, found.names)
    _print_reconciliation_fixes(found)


def _print_reconciliation_fixes(found: ReconciliationStatus) -> None:
    items = sorted(
        (item for account in found.accounts for item in account.to_fix),
        key=lambda item: list(FixKind).index(item.kind),
    )
    if not items and not found.unused_allocations:
        return
    _say("  To fix")
    for item in items:
        _print_fix(item, found.allocations_file)
    for position in found.unused_allocations:
        _say(f"    cost_allocations entry {position} matches no event")


# Portfolio valuation (spec 016, contracts/cli.md)


def _price_text(price: PriceUsed | Missing) -> str:
    if isinstance(price, Missing):
        return f"price {fmt.gone(price)}"
    return (
        f"price {fmt.n(price.close)} {price.currency} "
        f"({fmt.text(price.source)}, {price.as_of.isoformat()}, {price.freshness.value})"
    )


def _rate_text(rate: RateUsed | Missing | None, base: str) -> str:
    if rate is None:
        return ""
    if isinstance(rate, Missing):
        return f"  rate {fmt.gone(rate)}"
    how = "" if rate.direct else f", stored as {base}/{rate.currency}"
    return (
        f"  rate {rate.stored:f} ({fmt.text(rate.source)}, {rate.as_of.isoformat()}, "
        f"{rate.freshness.value}{how})"
    )


def _exposure_incomplete(coverage: Coverage) -> str:
    return f"  incomplete: {coverage.left_out} left out" if coverage.left_out else ""


def _incomplete(coverage: Coverage) -> str:
    if not coverage.left_out:
        return ""
    return f"  incomplete: {fmt.plural(coverage.left_out, 'holding')} left out"


def _print_cash(found: Valuation, labels: Mapping[str, str]) -> None:
    if not found.cash:
        return
    _say("  Cash (outside the portfolio value and the weights)")
    for line in found.cash:
        rate = ""
        if isinstance(line.rate, RateUsed):
            stale = "  stale" if line.rate.freshness is Freshness.STALE else ""
            rate = (
                f"  (rate {line.rate.stored:f}, {line.rate.as_of.isoformat()})" + stale
            )
        label = fmt.text(labels.get(line.account_id, line.account_id))
        _say(
            f"    {label}  {line.balance.currency}  {fmt.n(line.balance.value)}  =  "
            f"{fmt.shown_money(line.value_base)}{rate}"
        )


def _print_holding(
    holding: HoldingValue,
    shown_weight: Decimal | None,
    found: Valuation,
    status: ValuationStatus,
) -> None:
    base = found.base
    name = fmt.holding_name(holding.instrument, status.names)
    _say(
        f"    {name}  {fmt.figure(holding.quantity)}  {_price_text(holding.price)}"
        f"{_rate_text(holding.rate, base)}"
    )
    for share in holding.accounts if len(holding.accounts) > 1 else ():
        label = fmt.text(status.labels.get(share.account_id, share.account_id))
        _say(
            f"      {label}  {fmt.figure(share.quantity)}  {fmt.shown_money(share.value_base)}"
        )
    in_base = holding.instrument.currency == base
    value = fmt.shown_money(holding.value_trading)
    if not in_base and isinstance(holding.value_trading, Amount):
        value += f" = {fmt.shown_money(holding.value_base)}"
    weight = (
        fmt.shown_number(holding.weight)
        if shown_weight is None
        else f"{shown_weight:f}%"
    )
    stale = "  stale" if holding.stale else ""
    _say(f"      value {value}  weight {weight}{stale}")
    cost = fmt.shown_money(holding.cost_trading)
    if isinstance(holding.cost_trading, Amount) and not in_base:
        cost += f" = {fmt.shown_money(holding.cost_base)}"
    pct = (
        fmt.shown_number(holding.unrealised_pct, f"{fmt.pct(holding.unrealised_pct)}%")
        if isinstance(holding.unrealised_pct, Decimal)
        else fmt.gone(holding.unrealised_pct)
    )
    unrealised = (
        fmt.gone(holding.unrealised)
        if isinstance(holding.unrealised, Missing)
        else f"{fmt.shown_money(holding.unrealised)} ({pct})"
    )
    _say(
        f"      cost {cost}  unrealised {unrealised}  "
        f"price effect {fmt.shown_money(holding.price_effect, code=False)}  "
        f"currency effect {fmt.shown_money(holding.currency_effect, code=False)}"
    )


def _print_totals(found: Valuation) -> None:
    totals = found.returns
    if isinstance(totals.unrealised, Missing):
        _say(
            f"  Unrealised  {fmt.gone(totals.unrealised)}{fmt.left_out(totals.unrealised_coverage)}"
        )
        return
    pct = (
        fmt.gone(totals.unrealised_pct)
        if isinstance(totals.unrealised_pct, Missing)
        else f"{fmt.pct(totals.unrealised_pct)}%"
    )
    _say(
        f"  Unrealised  {fmt.shown_money(totals.unrealised)} on cost "
        f"{fmt.shown_money(totals.cost_base)} ({pct}){fmt.left_out(totals.unrealised_coverage)}  "
        f"price effect {fmt.shown_money(totals.price_effect, code=False)}  "
        f"currency effect {fmt.shown_money(totals.currency_effect, code=False)}"
        f"{fmt.left_out(totals.effects_coverage)}"
    )


_EXPOSURE_ORDER = ("currency", "sector", "geography", "instrument")
_EXPOSURE_WIDTH = 24  # not a setting: the column where the groups begin


def _print_exposure(found: Valuation, status: ValuationStatus) -> None:
    for dimension in _EXPOSURE_ORDER:
        label = f"Exposure by {dimension}".ljust(_EXPOSURE_WIDTH)
        if isinstance(found.exposure, Missing):
            _say(f"  {label}{fmt.gone(found.exposure)}")
            continue
        (each,) = [e for e in found.exposure if e.dimension == dimension]
        shown = display_weights(
            [((g.key, g.instrument), g.weight) for g in each.groups],
            key=lambda pair: (pair[0], identity_key(pair[1]) if pair[1] else ()),
        )
        listing_shown = display_weights(
            [
                (holding.instrument, holding.weight)
                for holding in found.holdings
                if isinstance(holding.weight, Decimal)
            ],
            key=identity_key,
        )
        groups = []
        listing_lines = []
        for group in each.groups:
            name = (
                fmt.holding_name(group.instrument, status.names)
                if group.instrument is not None
                else fmt.text(group.key)
            )
            exposure_value = (
                f" {fmt.shown_money(group.value_base)}"
                if dimension == "instrument"
                else ""
            )
            groups.append(
                f"{name}{exposure_value} {shown[(group.key, group.instrument)]:f}%"
            )
            if dimension == "instrument":
                if group.coverage.incomplete:
                    groups[-1] += f" (incomplete; {group.coverage.left_out} omitted)"
                for listing in group.listings:
                    weight = (
                        fmt.gone(listing.weight)
                        if isinstance(listing.weight, Missing)
                        else f"{listing_shown[listing.instrument]:f}%"
                    )
                    listing_lines.append(
                        f"    {fmt.holding_name(listing.instrument, status.names)} "
                        f"[{listing.instrument.isin} {listing.instrument.mic or 'unknown'} "
                        f"{listing.instrument.currency}]: "
                        f"{fmt.shown_money(listing.value_base)}  weight {weight}"
                    )
        _say(f"  {label}{'  '.join(groups)}{_exposure_incomplete(each.coverage)}")
        for line in listing_lines:
            _say(line)


def _print_concentration(found: Valuation, status: ValuationStatus) -> None:
    top = found.concentration
    if isinstance(top, Missing):
        _say(f"  Concentration  {fmt.gone(top)}")
        return
    covers = (
        f" (covers {fmt.plural(top.covered, 'holding')})" if top.covered < top.n else ""
    )
    weight = (
        fmt.gone(top.top_n_weight)
        if isinstance(top.top_n_weight, Missing)
        else f"{fmt.pct(top.top_n_weight * 100)}%"
    )
    effective = (
        fmt.gone(top.effective_holdings)
        if isinstance(top.effective_holdings, Missing)
        else fmt.pct(top.effective_holdings)
    )
    _say(
        f"  Concentration  top {top.n} weight {weight}{covers}  "
        f"effective holdings {effective}{_exposure_incomplete(top.coverage)}"
    )
    if not isinstance(found.exposure, Missing):
        (instrument,) = [
            exposure
            for exposure in found.exposure
            if exposure.dimension == "instrument"
        ]
        by_identity = {group.instrument: group for group in instrument.groups}
        selected = [
            by_identity[identity] for identity in top.top if identity in by_identity
        ]
        shown = display_weights(
            [((group.key, group.instrument), group.weight) for group in selected],
            key=lambda group_key: (
                group_key[0],
                identity_key(group_key[1]) if group_key[1] else (),
            ),
        )
        names = "  ".join(
            f"{fmt.holding_name(group.instrument, status.names)} "
            f"{shown[(group.key, group.instrument)]:f}%"
            for group in selected
            if group.instrument is not None
        )
        _say(f"  Top holdings  {names}")


def _income_text(line: IncomeLine) -> str:
    return (
        f"realised {fmt.income_figure(line.realised)}  "
        f"dividends {fmt.income_figure(line.dividends)}  "
        f"tax withheld {fmt.income_figure(line.tax_withheld)}  "
        f"net dividends {fmt.shown_money(line.net_dividends, code=False)}  "
        f"trading fees {fmt.income_figure(line.trading_fees)}"
    )


def _income_stale(line: IncomeLine) -> str:
    """The rates that converted amounts of the line while stale (US7.4)."""
    return "".join(
        f"  stale (rate {fmt.text(each.currency)} {each.as_of.isoformat()})"
        for each in line.stale_rates
    )


def _print_income(found: Valuation, status: ValuationStatus) -> None:
    income = found.income
    fees = income.fee_rows
    has_fees = isinstance(fees.amount, Missing) or fees.amount.value != 0
    if not income.lines and not has_fees:
        return
    _say("  Income since the first transaction")
    for line in income.lines:
        name = (
            "not linked to an instrument"
            if line.instrument is None
            else fmt.holding_name(line.instrument, status.names)
        )
        _say(f"    {name}  {_income_text(line)}{_income_stale(line)}")
    _say(
        f"    Total  {_income_text(income.totals)}  "
        f"fee rows {fmt.income_figure(fees)}{_income_stale(income.totals)}"
    )


_FIX_TEXT: dict[ValuationReason, str] = {
    ValuationReason.COST_NOT_IN_BASE: (
        "the cost was settled in a currency other than the base currency {base}, so "
        "its return cannot be worked out"
    ),
    ValuationReason.MIXED_CURRENCY: (
        "the accounts hold it at costs in different currencies"
    ),
}


def _print_valuation_fix(
    items: Sequence[ValuationFixItem], found: Valuation, status: ValuationStatus
) -> None:
    on, base = found.on.isoformat(), found.base
    _say("  To fix")
    for item in items:
        name = (
            "not linked to an instrument"
            if item.instrument is None
            else fmt.holding_name(item.instrument, status.names)
        )
        income = item.income_since is not None
        _say(f"    {name}  {'income ' if income else ''}{item.reason.value}")
        detail = fmt.text(item.detail or "")
        match item.reason:
            case ValuationReason.PRICE_MISSING:
                _say(
                    f"      no price on or before {on}: its market's price source is "
                    f"{detail}; `import` fetches prices"
                )
            case ValuationReason.FX_RATE_MISSING if item.income_since is not None:
                # `import` fetches only the latest rate, so it cannot fix a trade date
                _say(
                    f"      no {detail or 'currency'} rate on or before "
                    f"{item.income_since.isoformat()}, the oldest income date without "
                    "one; `import` fetches only the latest rate, so these amounts "
                    "stay left out of the income figures"
                )
            case ValuationReason.FX_RATE_MISSING:
                _say(
                    f"      no {detail or 'currency'} rate on or before {on}; `import` "
                    "fetches rates"
                )
            case ValuationReason.CURRENCY_NOT_CONFIGURED:
                _say(f"      add {detail} to portfolio.currencies, then run `import`")
            case ValuationReason.COST_UNAVAILABLE if detail == COST_IS_ZERO:
                # The cost is known and is 0: no rebuild reason, no purchase rate
                _say(
                    "      the cost is 0, so the purchase rate, the price and "
                    "currency effects and the unrealised percentage cannot be "
                    "worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_IS_ZERO_IN_BASE:
                _say(
                    "      the cost is 0, so the unrealised percentage cannot be "
                    "worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_TRADING_IS_ZERO:
                _say(
                    "      the trading cost is 0, so the purchase rate and the "
                    "price and currency effects cannot be worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_SETTLEMENT_IS_ZERO:
                _say(
                    "      the settlement cost is 0, so the unrealised percentage "
                    "cannot be worked out"
                )
            case ValuationReason.COST_UNAVAILABLE:
                _say(f"      {detail}: see Positions and reconciliation")
            case _:
                _say(f"      {_FIX_TEXT[item.reason].format(base=base)}")


def _print_holdings_part(found: Valuation, status: ValuationStatus) -> None:
    valued = len(found.holdings) - found.portfolio.coverage.left_out
    marks = _incomplete(found.portfolio.coverage)
    if found.portfolio.coverage.stale:
        marks += "  stale"
    _say(
        f"  Portfolio value  {fmt.shown_money(found.portfolio.value)}  "
        f"({fmt.plural(valued, 'holding')}){marks}"
    )
    if status.reconciliation_flagged is not None:
        _say(
            "  Values rest on the rebuilt positions; the reconciliation flags "
            f"{fmt.plural(status.reconciliation_flagged, 'holding')}"
        )
    _print_cash(found, status.labels)
    if found.holdings:
        shown = display_weights(
            [
                (h.instrument, h.weight)
                for h in found.holdings
                if isinstance(h.weight, Decimal)
            ],
            key=identity_key,
        )
        _say("  Holdings")
        for holding in sorted(
            found.holdings,
            key=lambda h: (
                status.names.get(h.instrument, "").casefold(),
                identity_key(h.instrument),
            ),
        ):
            _print_holding(holding, shown.get(holding.instrument), found, status)
        _print_totals(found)
    _print_exposure(found, status)
    _print_concentration(found, status)


def _print_valuation(status: ValuationStatus) -> None:
    found = status.valuation
    if found is None:
        _say(f"Portfolio valuation ({NOT_TAX})")
    else:
        _say(
            f"Portfolio valuation (base {found.base}, valued {found.on.isoformat()}; "
            f"{NOT_TAX})"
        )
    if status.failed:
        _say("  Valuation could not be computed.")
        return
    if found is None:
        _say("  nothing to value")
        return
    if status.empty:
        # Income outlives the positions: realised return, dividends and fees stay shown
        _say("  nothing to value")
    else:
        _print_holdings_part(found, status)
    _print_income(found, status)
    if found.stale_values:
        count = found.stale_values
        verb = "is" if count == 1 else "are"
        noun = "value" if count == 1 else "values"
        _say(f"  {count} {noun} {verb} stale")
    if status.to_fix:
        _print_valuation_fix(status.to_fix, found, status)


def _policy_value(result: PolicyResult) -> str:
    if result.value is None:
        return "unavailable"
    return fmt.policy_pct(result.value)


def _print_policy(status: PolicyStatusReport) -> None:
    evaluation = status.evaluation
    _say("Current investment policy")
    _say(
        f"  Valued {evaluation.on.isoformat()}; settings version "
        f"{evaluation.settings_version}; hash {evaluation.settings_hash}"
    )
    if status.empty or not evaluation.results:
        _say("  nothing to check")
        return
    for result in evaluation.results:
        if result.instrument is None:
            subject = "Portfolio"
        else:
            subject = fmt.holding_name(result.instrument, status.names)
        if result.status is PolicyStatus.UNAVAILABLE:
            line = f"  {subject}: {result.rule.value} unavailable ({result.reason})"
            if result.note:
                line += f" ({result.note})"
        else:
            value = _policy_value(result)
            if result.rule.value == "review_drop":
                basis = result.review_basis
                details = ""
                if basis is not None:
                    details = (
                        f"; {basis.sleeve or 'no sleeve'} {basis.basis or 'no basis'}"
                        f"; basis {basis.basis_price!s}; current {basis.current_price!s}"
                    )
                    if basis.entry_date is not None:
                        details += f"; entry {basis.entry_date.isoformat()}"
                    if basis.basis_date is not None:
                        details += f"; basis date {basis.basis_date.isoformat()}"
                    if basis.current_as_of is not None:
                        details += f"; current as of {basis.current_as_of.isoformat()}"
                    if basis.source is not None:
                        details += f"; source {fmt.source_text(basis.source)}"
                line = (
                    f"  {subject}: {result.rule.value} {value}; "
                    f"threshold {fmt.policy_pct(result.limit or Decimal(0))}; "
                    f"{result.status.value}{details}"
                )
            else:
                limit = (
                    "no limit"
                    if result.limit is None
                    else f"limit {fmt.policy_pct(result.limit)}"
                )
                status_text = (
                    "over_limit_existing — info (above cap)"
                    if result.status is PolicyStatus.OVER_LIMIT_EXISTING
                    else result.status.value
                )
                line = (
                    f"  {subject}: {result.rule.value} {value}; {limit}; {status_text}"
                )
                if result.note:
                    line += f" ({result.note})"
        if result.stale:
            line += " [stale]"
            dates = [
                f"{item.source} as of {item.as_of.isoformat()}"
                for item in result.provenance
                if isinstance(item, (PriceUsed, RateUsed))
            ]
            if dates:
                line += f" ({', '.join(dates)})"
        _say(line)
    if evaluation.incomplete:
        _say(f"  Incomplete valuation: {evaluation.omitted_count} holding(s) left out")
    if evaluation.to_fix:
        _say("  To fix:")
        for item in evaluation.to_fix:
            _say(f"    - {fmt.text(item)}")


def _print_structure(found: StructureStatus) -> None:
    _say("Market structure")
    if found.empty:
        _say("  none yet")
        return
    name_width = max(len(_structure_name(row)) for row in found.rows)
    market_width = max(len(fmt.text(row.market)) for row in found.rows)
    for row in found.rows:
        parts = [
            _structure_name(row).ljust(name_width),
            fmt.text(row.market).ljust(market_width),
            fmt.structure_state(row),
        ]
        if row.as_of is not None:
            parts.append(f"as of {row.as_of.isoformat()}")
        confirmed = fmt.structure_confirmed(row)
        if confirmed is not None:
            parts.append(f"confirmed {confirmed.isoformat()}")
        if row.stale:
            parts.append("stale")
        if row.group is Group.BENCHMARK:
            markets = ", ".join(fmt.text(m) for m in row.benchmark_markets)
            parts.append(f"(benchmark {markets})")
        elif row.group is Group.WATCHLIST:
            parts.append("(watchlist)")
        _say(f"  {'  '.join(parts)}")
        for line in fmt.structure_zones(row):
            _say(f"        {line}")


def _structure_name(row: StructureStatusRow) -> str:
    return " ".join(fmt.quoted(row.name)) or fmt.text(row.isin)


def _print_status(report: StatusReport) -> None:
    _print_imports(report)
    if report.instruments is not None:
        _print_instruments(report.instruments)
    if report.market_data is not None:
        files = None if report.instruments is None else report.instruments.files
        _print_market_data(report.market_data, files)
    if report.price_history is not None:
        _print_price_history(report.price_history)
    if report.structure is not None:
        _print_structure(report.structure)
    if report.reconciliation is not None:
        _print_reconciliation(report.reconciliation)
    if report.valuation is not None:
        _print_valuation(report.valuation)
    if report.policy is not None:
        _print_policy(report.policy)


def _captured(show: Callable[[], None]) -> str:
    """What a section prints, without its heading line."""
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        show()
    return textwrap.dedent(buffer.getvalue().partition("\n")[2])


def _markdown(loaded: LoadedSettings[Settings], report: StatusReport) -> str:
    instruments = report.instruments
    reconciliation = report.reconciliation
    valuation = report.valuation
    market = report.market_data
    fixes = TerminalText()
    if instruments is not None and not instruments.empty:
        fixes = replace(
            fixes, instruments=_captured(lambda: _print_instruments(instruments))
        )
    if reconciliation is not None and not (
        reconciliation.failed or reconciliation.empty
    ):
        # A heading line comes first when there is anything to fix
        fixes = replace(
            fixes,
            reconciliation_fixes=_captured(
                lambda: _print_reconciliation_fixes(reconciliation)
            ),
        )
    if valuation is not None and valuation.valuation is not None and valuation.to_fix:
        found = valuation.valuation
        fixes = replace(
            fixes,
            valuation_fixes=_captured(
                lambda: _print_valuation_fix(valuation.to_fix, found, valuation)
            ),
        )
    hints = []
    if market is not None:
        files = None if instruments is None else instruments.files
        for row in market.prices:
            lines = fmt.price_hints(row, files)
            if lines:
                name = fmt.text(row.name or row.isin)
                hints += [f"{name} ({fmt.text(row.market)})"]
                hints += [f"  {line}" for line in lines]
    zone = ZoneInfo(loaded.settings.markets.timezone)
    return status_markdown.render(
        report,
        generated=make_clock().now().astimezone(zone),
        disclaimer=loaded.settings.reports.disclaimer,
        terminal=fixes,
        price_hints="\n".join(hints),
    )


def _status(
    loaded: LoadedSettings[Settings],
    span: CommandSpan | None = None,
    *,
    to_file: bool = False,
) -> Outcome:
    try:
        prepare_database(loaded)
    except DatabaseError as error:
        print(error, file=sys.stderr)
        return "failed"
    report = read_status(loaded, make_clock())
    if span is not None and report.reconciliation is not None:
        # Counts only (REQ-023)
        span.set_counts(report.reconciliation.counts)
    if span is not None and report.valuation is not None:
        span.set_counts(report.valuation.counts)
    _print_status(report)
    if to_file:
        try:
            path = write_status_report(loaded, _markdown(loaded, report))
        except OSError:
            # Without the error's text, which could hold a full path
            print("The status report could not be written.", file=sys.stderr)
            return "failed"
        _say(f"Report written to {path}")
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
