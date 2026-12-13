"""Command-line entry point."""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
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
    PriceRow,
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
    PriceHistoryRow,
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
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import (
    Coverage,
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.income import IncomeFigure, IncomeLine
from agentic_investment_research.domain.instruments import (
    GapGroup,
    Identity,
    IsinGapReason,
    OverrideGap,
    group_gaps,
    suggest_override,
)
from agentic_investment_research.domain.ledger import (
    Figure,
    NotAppliedReason,
    Unavailable,
    identity_key,
)
from agentic_investment_research.domain.market_data import (
    FetchState,
    Freshness,
    Group,
    Reason,
)
from agentic_investment_research.domain.portfolio import AsOfSource, FailureReason
from agentic_investment_research.domain.reconciliation import (
    ReconcileFlag,
    ReconcileLine,
    Reconciliation,
)
from agentic_investment_research.domain.technicals import HistoryState
from agentic_investment_research.domain.valuation import (
    HoldingValue,
    Valuation,
    display_weights,
    round_money,
    round_percent,
)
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


def _shown(name: str) -> str:
    """A file name, with characters that could control the terminal escaped."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in name)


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
                f"Snapshot date for {_shown(name)} [{file_date.isoformat()}]: ", end=""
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


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _file_line(outcome: FileOutcome, brokers: BrokersSettings) -> str:
    known = outcome.broker is not None and outcome.kind is not None
    parts = [f"{outcome.broker} {outcome.kind}"] if known else []
    result = outcome.outcome
    if result is FileResult.IMPORTED:
        counts = [f"imported, {outcome.rows_new} new"]
        if outcome.rows_duplicate:
            counts.append(f"{outcome.rows_duplicate} duplicate")
        if outcome.warnings:
            counts.append(_plural(len(outcome.warnings), "warning"))
        text = ", ".join(counts)
    elif result is FileResult.DUPLICATE:
        text = "duplicate file"
    elif result is FileResult.HELD:
        assert outcome.held is not None
        if outcome.held is HeldReason.ISIN_GAPS:
            rows = len(outcome.isin_gaps)
            reason = (
                f"{_plural(rows, 'row')} {'needs' if rows == 1 else 'need'} an ISIN"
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
            FailureReason.INVALID_ROWS: _plural(outcome.error_count, "error"),
            FailureReason.INTERNAL_ERROR: "internal error",
        }
        text = ", ".join(
            ["failed"] + ([reasons[outcome.reason]] if outcome.reason else [])
        )
        if outcome.report:
            text += f"; report {outcome.report}"
    notes = "".join(f"; {_NOTES[note]}" for note in outcome.notes)
    return f"{_shown(outcome.name)}: {', '.join([*parts, text])}{notes}"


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
    names = {name: _source_text(name) for name in found.sources}
    width = max(len(text) for text in names.values())
    for name, each in found.sources.items():
        counts = _source_counts(name, each)
        _say(f"  {names[name].ljust(width)}  {counts}".rstrip())


def _reason_text(reason: Reason | None) -> str:
    """`rate limit`; a pending history with no reason waits for its split list."""
    return "split list" if reason is None else reason.value.replace("_", " ")


def _history_counts(found: HistorySummary) -> str:
    """`12 backfilled, 3 extended, 2 pending (rate limit), 1 failed`, without zeros."""
    parts = []
    if found.backfilled:
        parts.append(f"{found.backfilled} backfilled")
    if found.extended:
        parts.append(f"{found.extended} extended")
    parts += [
        f"{count} pending ({_reason_text(reason)})"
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
        names = {name: _source_text(name) for name in found.history}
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


def _gap_line(group: GapGroup) -> str:
    """`"Name"  USD  missing_isin  (2 rows, buy)`: the name in quotes, else the ticker."""
    label = _quoted(group.name) or ([_text(group.ticker)] if group.ticker else [])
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
            _say(f"    - {_text(override)}")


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
    _say(f"  waiting for the {_text(provider)} rate limit (about {seconds} s)")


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


def _age(days: int) -> str:
    return "today" if days == 0 else f"{_plural(days, 'day')} ago"


def _kind_line(status: KindStatus) -> str:
    if status.last is None:
        parts = ["no imports yet"]
    else:
        assert status.age_days is not None
        parts = [
            f"last {status.last:%Y-%m-%d %H:%M}",
            _age(status.age_days),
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
        files = _plural(report.unknown_failed, "file")
        its = "its" if report.unknown_failed == 1 else "their"
        _say(f"  {files} failed before {its} broker was known since the last import.")


def _text(value: str) -> str:
    """Broker text for the terminal, with control characters escaped."""
    return _shown(value)


def _quoted(value: str | None) -> list[str]:
    return [] if not value else [f'"{_text(value)}"']


def _joined(names: Sequence[str]) -> str:
    """`a`, `a and b` or `a, b and c`."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _instrument_text(line: InstrumentLine) -> str:
    listed = f"{line.isin} {line.mic}" if line.mic else f"{line.isin} {line.currency}"
    return "  ".join([*_quoted(line.name), listed])


def _row_counts(group: UnresolvedGroup) -> str:
    parts = []
    if group.holding_rows:
        parts.append(_plural(group.holding_rows, "holding row"))
    if group.transactions:
        parts.append(_plural(group.transactions, "transaction"))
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
        reason += f' "{_text(group.market)}"'
    parts = [
        f"{group.broker} {group.kind}",
        *_quoted(group.name),
        *([_text(group.ticker)] if group.ticker else []),
        *([group.currency] if group.currency else []),
        reason,
    ]
    _say(f"    {'  '.join(parts)}{_row_counts(group)}")
    names_file = False
    disabled = group.broker not in files.mappings
    if group.market is not None and not disabled:
        _say(
            f'      add "{_text(group.market)}" to the markets map of '
            f"{files.mapping(group.broker)}, or:"
        )
    elif group.override is not None:
        _say(f"      add to {files.overrides}:")
        names_file = True
    if group.hint is not None:
        _say(f"      {group.hint}")
    if group.override is not None:
        _say(f"        - {_text(group.override)}")
    if group.market is not None and disabled:
        _say(
            f"      {group.broker} is not enabled: its mapping applies once it is "
            "enabled again"
        )
    return names_file


def _print_gap(line: InstrumentLine, rest: str, override: str | None) -> None:
    _say(f"    {_instrument_text(line)}{rest}")
    if override is not None:
        _say(f"        - {_text(override)}")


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
        f"{_plural(found.benchmarks, 'benchmark')}, "
        f"{_plural(found.past, 'past instrument')}"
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
                f"    {'  '.join([f'{invalid.broker} {invalid.kind}', *_quoted(invalid.name)])}"
            )
    if found.replaced_isins:
        _say(f"  Overrides that replaced a broker ISIN ({len(found.replaced_isins)}):")
        for line in found.replaced_isins:
            _say(f"    {_instrument_text(line)}")
    if found.no_sleeve:
        _say(f"  No sleeve ({len(found.no_sleeve)}):")
        for gap in found.no_sleeve:
            rest = f"  {gap.problem.value}"
            if gap.rule_key is not None:
                rest += f": add {gap.rule_key} to portfolio.sleeve_rules"
            if gap.tags:
                rest += f": {_joined([_text(t) for t in gap.tags])}"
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
            _say(f"    {past.isin} {past.currency}  listed on {_joined(past.mics)}")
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
                f"    {_instrument_text(item.instrument)}  {item.field}: "
                f"{decides} differs from {_joined(differ)}"
            )
    if found.unlisted_markets:
        shown = ", ".join(
            f"{mic} ({_plural(count, 'instrument')})"
            for mic, count in found.unlisted_markets
        )
        _say(f"  Markets not in the settings ({len(found.unlisted_markets)}): {shown}")
    if found.markets_without_benchmark:
        _say(
            "  Markets without a benchmark: "
            f"{', '.join(found.markets_without_benchmark)}"
        )


_NO_DATE = "—"  # not a setting: the dash that stands for a missing value
_HOLDINGS_EXPORT = "holdings export"  # not a setting: how the source is named
_NEEDS_SYMBOL = (Reason.SYMBOL_NOT_FOUND, Reason.NOT_FOUND)


def _source_text(source: str | None) -> str:
    if source is None:
        return _NO_DATE
    return _HOLDINGS_EXPORT if source == HOLDINGS_EXPORT else source


def _attempt_text(
    state: FetchState | None, reason: Reason | None, freshness: Freshness
) -> str:
    """Why the value is missing, or that the last attempt did not answer."""
    if state is None or reason is None:
        return ""
    label = "not fetched" if state is FetchState.NOT_FETCHED else state.value
    if freshness is Freshness.MISSING:
        return f"{label}: {reason.value}"
    return f"last attempt {label}: {reason.value}"


def _price_note(row: PriceRow) -> str:
    text = _attempt_text(row.attempt_state, row.attempt_reason, row.freshness)
    if row.attempt_reason is Reason.NO_SOURCE:
        market = _text(row.market)
        if row.routed_source != HOLDINGS_EXPORT:
            why = (
                f"{_text(row.routed_source)} does not serve {market}, route {market} "
                "to another provider in providers.prices.routing"
            )
        elif row.group is Group.HOLDING:
            why = "the holdings export has no price"
        else:
            why = f"not held, and {market} has no provider"
        text = f"no_source: {why}"
    if row.group is Group.BENCHMARK:
        markets = ", ".join(_text(m) for m in row.benchmark_markets)
        text += f"{'  ' if text else ''}(benchmark {markets})"
    elif row.group is Group.WATCHLIST:
        text += f"{'  ' if text else ''}(watchlist)"
    return text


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
            *(_quoted(row.name) or [_text(row.isin)]),
            _text(row.market),
            _NO_DATE if row.as_of is None else row.as_of.isoformat(),
            _source_text(row.source),
            row.freshness.value,
        ]
        for row in found.prices
    ]
    lines = _aligned(cells, [_price_note(row) for row in found.prices])
    for row, line in zip(found.prices, lines, strict=True):
        _say(line)
        hinted = False
        if (
            row.attempt_state is FetchState.FAILED
            and row.attempt_reason in _NEEDS_SYMBOL
            and row.routed_source != HOLDINGS_EXPORT
        ):
            where = files.overrides if files is not None else "the overrides file"
            _say(f"        add to {where}:")
            _say(
                f"          - {{match: {{isin: {_text(row.isin)}}}, "
                f"symbols: {{{row.routed_source}: <symbol>}}}}"
            )
            hinted = True
        if row.retry_after is not None:
            lead = "or run" if hinted else "run"
            _say(
                f"        {lead} import --retry-failed to try again now "
                f"(otherwise on {row.retry_after.isoformat()})"
            )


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
                _NO_DATE if row.as_of is None else row.as_of.isoformat(),
                _source_text(row.source),
                row.freshness.value,
            ]
            for row in found.fx
        ]
        notes = [
            _attempt_text(row.attempt_state, row.attempt_reason, row.freshness)
            for row in found.fx
        ]
        for line in _aligned(cells, notes):
            _say(line)
    if found.currencies_without_rate:
        shown = ", ".join(
            f"{_text(currency)} ({_plural(count, 'instrument')})"
            for currency, count in found.currencies_without_rate
        )
        _say(f"  Currencies without a configured rate: {shown}")
    if found.missing_keys:
        shown = ", ".join(
            f"{key.variable} in .env ({_plural(key.instruments, 'instrument')})"
            for key in found.missing_keys
        )
        _say(f"  Missing API keys: {shown}")


_HISTORY_HINTS = {
    HistoryState.LIMITED: "the provider has no older sessions; the window fills as "
    "days pass",
}


def _history_hint(row: PriceHistoryRow) -> str | None:
    """The line under a row that needs an explanation or an action."""
    match row.state:
        case HistoryState.LIMITED:
            return _HISTORY_HINTS[HistoryState.LIMITED]
        case HistoryState.NO_SOURCE:
            market = _text(row.market)
            return (
                f"{market} has no price provider: route it in "
                "providers.prices.routing for history"
            )
        case HistoryState.PENDING if row.reason is Reason.NO_API_KEY:
            return "waits for an API key, see Missing API keys above"
        case HistoryState.PENDING:
            # `splits_wait`: the window is filled, so only the split list is missing
            what = "split list" if row.splits_wait else "history"
            if row.reason is None:
                # Never asked for, e.g. a target added since the last import
                return f"the {what} is due: the next import asks for it"
            if row.reason is Reason.RATE_LIMIT:
                provider = _source_text(row.source)
                return (
                    f"the {what} waits for the {provider} rate limit: "
                    "continues on the next import"
                )
            return (
                f"the {what} waits ({_reason_text(row.reason)}): "
                "continues on the next import"
            )
        case _:
            return None


def _history_state_text(state: HistoryState) -> str:
    return state.value.replace("_", " ")


def _indicator_counts(row: PriceHistoryRow) -> str:
    """`1 session with no bar  12 ok, 1 unavailable (no_benchmark)`."""
    parts = []
    if row.ok:
        parts.append(f"{row.ok} ok")
    if row.unavailable:
        why = f" ({row.unavailable_reason})" if row.unavailable_reason else ""
        parts.append(f"{row.unavailable} unavailable{why}")
    counts = ", ".join(parts) or "no values yet"
    if row.missing_sessions:
        return f"{_plural(row.missing_sessions, 'session')} with no bar  {counts}"
    return counts


def _print_price_history(found: PriceHistoryStatus) -> None:
    if found.empty:
        _say("Price history and indicators")
        _say("  none yet")
        return
    _say(f"Price history and indicators (window = {found.history_days} sessions)")
    cells = [
        [
            *(_quoted(row.name) or [_text(row.isin)]),
            _text(row.market),
            _history_state_text(row.state),
            f"{row.sessions}/{found.history_days}",
            _NO_DATE
            if row.oldest is None or row.newest is None
            else f"{row.oldest.isoformat()} → {row.newest.isoformat()}",
            _indicator_counts(row),
        ]
        for row in found.rows
    ]
    notes = []
    for row in found.rows:
        if row.group is Group.BENCHMARK:
            markets = ", ".join(_text(m) for m in row.benchmark_markets)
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
        hint = _history_hint(row)
        if hint is not None:
            _say(f"        {hint}")


_CENTS = Decimal("0.01")  # not a setting: amounts are shown to two decimals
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


def _figure(value: Decimal) -> str:
    """A quantity as stored, never in scientific form."""
    return f"{value:f}"


def _shown_amount(figure: Figure | None) -> str:
    if not isinstance(figure, Amount):
        return _NO_DATE
    return f"{figure.value.quantize(_CENTS, ROUND_HALF_EVEN):f} {figure.currency}"


def _signed(value: Decimal) -> str:
    return f"{value:+f}"


def _flag_figures(line: ReconcileLine) -> str:
    flag = line.flag
    if flag is ReconcileFlag.QUANTITY_DIFFERENCE:
        assert line.rebuilt_quantity is not None
        assert line.snapshot_quantity is not None
        assert line.quantity_difference is not None
        return (
            f"rebuilt {_figure(line.rebuilt_quantity)}  "
            f"holdings {_figure(line.snapshot_quantity)}  "
            f"difference {_signed(line.quantity_difference)}"
        )
    if flag is ReconcileFlag.VALUE_DIFFERENCE:
        pct = line.value_difference_pct
        shown = (
            _NO_DATE if pct is None else f"{pct.quantize(_CENTS, ROUND_HALF_EVEN):+f}%"
        )
        return (
            f"cost {_shown_amount(line.rebuilt_cost)}  "
            f"holdings {_shown_amount(line.snapshot_cost)}  difference {shown}"
        )
    if flag is ReconcileFlag.HELD_WITHOUT_HISTORY:
        assert line.snapshot_quantity is not None
        return f"holdings {_figure(line.snapshot_quantity)}"
    if flag is ReconcileFlag.NOT_IN_HOLDINGS:
        assert line.rebuilt_quantity is not None
        return f"rebuilt {_figure(line.rebuilt_quantity)}"
    if flag is ReconcileFlag.COST_UNAVAILABLE:
        reasons = [
            figure.reason.value
            for figure in (line.rebuilt_cost, line.snapshot_cost)
            if isinstance(figure, Unavailable)
        ]
        # Both are amounts, so they are in two currencies
        reason = reasons[0] if reasons else NotAppliedReason.MIXED_CURRENCY.value
        return f"quantities agree; cost unavailable ({reason})"
    return "see Instruments"  # instrument_unresolved


def _line_name(line: ReconcileLine, names: Mapping[Identity, str]) -> str:
    if line.instrument is None:
        return "".join(_quoted(line.name)) or _NO_DATE
    return "".join(_quoted(names.get(line.instrument))) or _text(line.instrument.isin)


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
            f"  {_text(account.label)} ({_text(account.broker)})  "
            "no holdings snapshot: nothing to reconcile"
        )
        _say_not_applied(account)
        return
    _say(
        f"  {_text(account.label)} ({_text(account.broker)})  "
        f"reconciled with holdings of {found.as_of.isoformat()}"
    )
    compared = [
        line
        for line in found.lines
        if line.flag is not ReconcileFlag.INSTRUMENT_UNRESOLVED
    ]
    matched = sum(line.flag is ReconcileFlag.MATCH for line in compared)
    _say(f"    {matched} of {len(compared)} holdings match")
    for line in found.lines:
        if line.flag is ReconcileFlag.MATCH:
            continue
        mic = _NO_DATE if line.instrument is None else line.instrument.mic or _NO_DATE
        market = "" if line.instrument is None else f"{_text(mic)}  "
        _say(
            f"    {_line_name(line, names)}  {market}{line.flag.value}  "
            f"{_flag_figures(line)}"
        )
    _say_not_applied(account)


def _print_fix(item: FixItem, allocations_file: str) -> None:
    name = "".join(_quoted(item.name)) or (
        _text(item.instrument.isin) if item.instrument else _NO_DATE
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
        original = "" if item.instrument is None else _text(item.instrument.isin)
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

_UNAVAILABLE = "unavailable"  # not a setting: how a figure that is not known reads


def _n(value: Decimal) -> str:
    """Money without its currency: half-even to two decimals, with separators."""
    return f"{round_money(value):,f}"


def _pct(value: Decimal) -> str:
    return f"{round_percent(value):f}"


def _gone(missing: Missing) -> str:
    """`unavailable (reason)`, with the rebuild's reason for a cost."""
    detail = "" if missing.detail is None else f": {missing.detail.value}"
    return f"{_UNAVAILABLE} ({missing.reason.value}{detail})"


def _shown_money(figure: Amount | Missing, *, code: bool = True) -> str:
    if isinstance(figure, Missing):
        return _gone(figure)
    text = _n(figure.value)
    return f"{text} {figure.currency}" if code else text


def _shown_number(figure: Decimal | Missing, shown: str | None = None) -> str:
    if isinstance(figure, Missing):
        return _gone(figure)
    return shown if shown is not None else _pct(figure)


def _price_text(price: PriceUsed | Missing) -> str:
    if isinstance(price, Missing):
        return f"price {_gone(price)}"
    return (
        f"price {_n(price.close)} {price.currency} "
        f"({_text(price.source)}, {price.as_of.isoformat()}, {price.freshness.value})"
    )


def _rate_text(rate: RateUsed | Missing | None, base: str) -> str:
    if rate is None:
        return ""
    if isinstance(rate, Missing):
        return f"  rate {_gone(rate)}"
    how = "" if rate.direct else f", stored as {base}/{rate.currency}"
    return (
        f"  rate {rate.stored:f} ({_text(rate.source)}, {rate.as_of.isoformat()}, "
        f"{rate.freshness.value}{how})"
    )


def _holding_name(holding: Identity, names: Mapping[Identity, str]) -> str:
    return "".join(_quoted(names.get(holding))) or _text(holding.isin)


def _exposure_incomplete(coverage: Coverage) -> str:
    return f"  incomplete: {coverage.left_out} left out" if coverage.left_out else ""


def _left_out(coverage: Coverage) -> str:
    return f"  ({coverage.left_out} left out)" if coverage.left_out else ""


def _incomplete(coverage: Coverage) -> str:
    if not coverage.left_out:
        return ""
    return f"  incomplete: {_plural(coverage.left_out, 'holding')} left out"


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
        label = _text(labels.get(line.account_id, line.account_id))
        _say(
            f"    {label}  {line.balance.currency}  {_n(line.balance.value)}  =  "
            f"{_shown_money(line.value_base)}{rate}"
        )


def _print_holding(
    holding: HoldingValue,
    shown_weight: Decimal | None,
    found: Valuation,
    status: ValuationStatus,
) -> None:
    base = found.base
    name = _holding_name(holding.instrument, status.names)
    _say(
        f"    {name}  {_figure(holding.quantity)}  {_price_text(holding.price)}"
        f"{_rate_text(holding.rate, base)}"
    )
    for share in holding.accounts if len(holding.accounts) > 1 else ():
        label = _text(status.labels.get(share.account_id, share.account_id))
        _say(
            f"      {label}  {_figure(share.quantity)}  {_shown_money(share.value_base)}"
        )
    in_base = holding.instrument.currency == base
    value = _shown_money(holding.value_trading)
    if not in_base and isinstance(holding.value_trading, Amount):
        value += f" = {_shown_money(holding.value_base)}"
    weight = (
        _shown_number(holding.weight) if shown_weight is None else f"{shown_weight:f}%"
    )
    stale = "  stale" if holding.stale else ""
    _say(f"      value {value}  weight {weight}{stale}")
    cost = _shown_money(holding.cost_trading)
    if isinstance(holding.cost_trading, Amount) and not in_base:
        cost += f" = {_shown_money(holding.cost_base)}"
    pct = (
        _shown_number(holding.unrealised_pct, f"{_pct(holding.unrealised_pct)}%")
        if isinstance(holding.unrealised_pct, Decimal)
        else _gone(holding.unrealised_pct)
    )
    unrealised = (
        _gone(holding.unrealised)
        if isinstance(holding.unrealised, Missing)
        else f"{_shown_money(holding.unrealised)} ({pct})"
    )
    _say(
        f"      cost {cost}  unrealised {unrealised}  "
        f"price effect {_shown_money(holding.price_effect, code=False)}  "
        f"currency effect {_shown_money(holding.currency_effect, code=False)}"
    )


def _print_totals(found: Valuation) -> None:
    totals = found.returns
    if isinstance(totals.unrealised, Missing):
        _say(
            f"  Unrealised  {_gone(totals.unrealised)}{_left_out(totals.unrealised_coverage)}"
        )
        return
    pct = (
        _gone(totals.unrealised_pct)
        if isinstance(totals.unrealised_pct, Missing)
        else f"{_pct(totals.unrealised_pct)}%"
    )
    _say(
        f"  Unrealised  {_shown_money(totals.unrealised)} on cost "
        f"{_shown_money(totals.cost_base)} ({pct}){_left_out(totals.unrealised_coverage)}  "
        f"price effect {_shown_money(totals.price_effect, code=False)}  "
        f"currency effect {_shown_money(totals.currency_effect, code=False)}"
        f"{_left_out(totals.effects_coverage)}"
    )


_EXPOSURE_ORDER = ("currency", "sector", "geography", "instrument")
_EXPOSURE_WIDTH = 24  # not a setting: the column where the groups begin


def _print_exposure(found: Valuation, status: ValuationStatus) -> None:
    for dimension in _EXPOSURE_ORDER:
        label = f"Exposure by {dimension}".ljust(_EXPOSURE_WIDTH)
        if isinstance(found.exposure, Missing):
            _say(f"  {label}{_gone(found.exposure)}")
            continue
        (each,) = [e for e in found.exposure if e.dimension == dimension]
        shown = display_weights(
            [((g.key, g.instrument), g.weight) for g in each.groups],
            key=lambda pair: (pair[0], identity_key(pair[1]) if pair[1] else ()),
        )
        groups = []
        for group in each.groups:
            name = (
                _holding_name(group.instrument, status.names)
                if group.instrument is not None
                else _text(group.key)
            )
            groups.append(f"{name} {shown[(group.key, group.instrument)]:f}%")
        _say(f"  {label}{'  '.join(groups)}{_exposure_incomplete(each.coverage)}")


def _print_concentration(found: Valuation) -> None:
    top = found.concentration
    if isinstance(top, Missing):
        _say(f"  Concentration  {_gone(top)}")
        return
    covers = (
        f" (covers {_plural(top.covered, 'holding')})" if top.covered < top.n else ""
    )
    weight = (
        _gone(top.top_n_weight)
        if isinstance(top.top_n_weight, Missing)
        else f"{_pct(top.top_n_weight * 100)}%"
    )
    effective = (
        _gone(top.effective_holdings)
        if isinstance(top.effective_holdings, Missing)
        else _pct(top.effective_holdings)
    )
    _say(
        f"  Concentration  top {top.n} weight {weight}{covers}  "
        f"effective holdings {effective}{_exposure_incomplete(top.coverage)}"
    )


def _income_figure(figure: IncomeFigure) -> str:
    amount = _shown_money(figure.amount, code=False)
    return f"{amount}{_left_out(figure.coverage)}"


def _income_text(line: IncomeLine) -> str:
    return (
        f"realised {_income_figure(line.realised)}  "
        f"dividends {_income_figure(line.dividends)}  "
        f"tax withheld {_income_figure(line.tax_withheld)}  "
        f"net dividends {_shown_money(line.net_dividends, code=False)}  "
        f"trading fees {_income_figure(line.trading_fees)}"
    )


def _income_stale(line: IncomeLine) -> str:
    """The rates that converted amounts of the line while stale (US7.4)."""
    return "".join(
        f"  stale (rate {_text(each.currency)} {each.as_of.isoformat()})"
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
            else _holding_name(line.instrument, status.names)
        )
        _say(f"    {name}  {_income_text(line)}{_income_stale(line)}")
    _say(
        f"    Total  {_income_text(income.totals)}  "
        f"fee rows {_income_figure(fees)}{_income_stale(income.totals)}"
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
            else _holding_name(item.instrument, status.names)
        )
        income = item.income_since is not None
        _say(f"    {name}  {'income ' if income else ''}{item.reason.value}")
        detail = _text(item.detail or "")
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
        f"  Portfolio value  {_shown_money(found.portfolio.value)}  "
        f"({_plural(valued, 'holding')}){marks}"
    )
    if status.reconciliation_flagged is not None:
        _say(
            "  Values rest on the rebuilt positions; the reconciliation flags "
            f"{_plural(status.reconciliation_flagged, 'holding')}"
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
    _print_concentration(found)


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


def _print_status(report: StatusReport) -> None:
    _print_imports(report)
    if report.instruments is not None:
        _print_instruments(report.instruments)
    if report.market_data is not None:
        files = None if report.instruments is None else report.instruments.files
        _print_market_data(report.market_data, files)
    if report.price_history is not None:
        _print_price_history(report.price_history)
    if report.reconciliation is not None:
        _print_reconciliation(report.reconciliation)
    if report.valuation is not None:
        _print_valuation(report.valuation)


def _status(
    loaded: LoadedSettings[Settings], span: CommandSpan | None = None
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
    return "ok"


def _execute(
    command: Command,
    loaded: LoadedSettings[Settings],
    options: _ImportOptions | None = None,
    span: CommandSpan | None = None,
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
        outcome = _status(loaded, span)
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


def _run(command: Command, run_id: str, options: _ImportOptions | None = None) -> int:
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
                outcome = _execute(command, loaded, options, span)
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
    commands.add_parser("status", help="show what was imported, and when")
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
        return _run(command, run_id, options)
    except BaseException as error:
        return _report(error, run_id)
