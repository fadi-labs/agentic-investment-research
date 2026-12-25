"""What `import` prints."""

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    HistorySummary,
    MarketDataSummary,
    SourceSummary,
)
from agentic_investment_research.application.portfolio.instruments import (
    ResolutionSummary,
    StatusFiles,
)
from agentic_investment_research.application.settings.settings_models import (
    BrokersSettings,
)
from agentic_investment_research.application.update.importing import (
    FileOutcome,
    HeldReason,
    ImportSummary,
    Note,
)
from agentic_investment_research.application.update.importing import (
    Outcome as FileResult,
)
from agentic_investment_research.domain.portfolio.instruments import (
    GapGroup,
    IsinGapReason,
    OverrideGap,
    group_gaps,
    suggest_override,
)
from agentic_investment_research.domain.portfolio.portfolio import FailureReason
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.evidence import (
    evidence_lines,
)
from agentic_investment_research.interfaces.cli.render.output import say
from agentic_investment_research.interfaces.cli.render.overrides import (
    CONFLICT_HINT,
    NO_MATCH,
    PROFILE_FOLDER,
)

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
        say("Market data: nothing to fetch.")
        return
    say("Market data:")
    names = {name: fmt.source_text(name) for name in found.sources}
    width = max(len(text) for text in names.values())
    for name, each in found.sources.items():
        counts = _source_counts(name, each)
        say(f"  {names[name].ljust(width)}  {counts}".rstrip())
    waited = _waited_line(found)
    if waited is not None:
        say(waited)


def rate_history_line(found: MarketDataSummary) -> str | None:
    """`  Rate history: USD 2 years fetched; EUR failed (timeout)` (spec 034,
    contracts/cli.md). None when no year was due."""
    if found.rate_history_failed:
        return "  Rate history could not be updated."
    parts = []
    for each in found.rate_history:
        done = [f"{fmt.plural(each.years, 'year')} fetched"] if each.years else []
        if each.failed:
            why = fmt.reason_text(each.reason) if each.reason else "unexpected error"
            done.append(f"failed ({why})")
        parts.append(f"{fmt.text(each.currency)} {', '.join(done)}")
    return f"  Rate history: {'; '.join(parts)}" if parts else None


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
        say("Price history could not be updated.")
    elif not found.history:
        say("Price history: nothing to fetch.")
    else:
        say("Price history:")
        names = {name: fmt.source_text(name) for name in found.history}
        width = max(len(text) for text in names.values())
        for name, each in found.history.items():
            say(f"  {names[name].ljust(width)}  {_history_counts(each)}")
            if each.split_lists:
                lists = f"split lists: {each.split_lists} fetched"
                if each.splits_signalled:
                    lists += f", {each.splits_signalled} after a split signal"
                say(f"  {' ' * width}  {lists}")
    if found.indicators_failed:
        say("Indicators could not be computed.")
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
        say(f"Indicators: {', '.join(parts) or 'nothing new'}")


def _print_structure_lines(found: MarketDataSummary) -> None:
    """The `Structure:` block of `import` (spec 021, contracts/cli.md)."""
    if found.structure_failed:
        say("Structure could not be computed.")
        return
    if not found.structure:
        return
    say("Structure:")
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
        say(f"  {names[name].ljust(width)}   {', '.join(parts)}")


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
        say(_gap_line(group))
        if group.reason is IsinGapReason.CONFLICTING_OVERRIDES:
            say(f"    {CONFLICT_HINT}")
            continue
        missing = ("isin",) if group.market_known else ("isin", "exchange")
        override = suggest_override(
            OverrideGap(name=group.name, ticker=group.ticker, missing=missing)
        )
        if override is None:
            say(f"    {NO_MATCH}")
        else:
            say(f"    - {fmt.text(override)}")


def _print_gap_closing(files: StatusFiles, brokers: BrokersSettings) -> None:
    """Said once per run, after every held file: where to add the overrides, and where
    to look the ISINs up."""
    say("")
    say(f"Add these to {files.overrides} and run import again.")
    if files.overrides.startswith(PROFILE_FOLDER):
        say(
            f"Entries added to {files.overrides} go under instrument_overrides: instruments:"
        )
    say("The files stay in the import folder; nothing from them was stored.")
    if brokers.lookup_links:
        say("")
        say("Where to look up an ISIN or exchange:")
        for link in brokers.lookup_links:
            say(f"  {link.label}  {link.url}")


def print_summary(
    summary: ImportSummary, brokers: BrokersSettings, files: StatusFiles
) -> None:
    if summary.folder_created:
        say(
            f"Created {brokers.import_folder}. Save your broker exports there, then "
            "run import again."
        )
    for outcome in summary.outcomes:
        say(_file_line(outcome, brokers))
        for warning in outcome.warnings:
            say(f"  {warning}")
        _print_isin_gaps(outcome)
    if any(outcome.isin_gaps for outcome in summary.outcomes):
        _print_gap_closing(files, brokers)
    if summary.instruments_failed:
        say("Instruments could not be resolved.")
    elif summary.instruments is not None:
        say(_instruments_line(summary.instruments))
    if summary.market_data_failed:
        say("Market data could not be updated.")
    elif summary.market_data is not None:
        _print_market_data_lines(summary.market_data)
        rates = rate_history_line(summary.market_data)
        if rates is not None:
            say(rates)
        _print_history_lines(summary.market_data)
        _print_structure_lines(summary.market_data)
        if summary.market_data.needs_attention:
            say("Run status for details.")
    if summary.evidence is not None:
        # Only after a market data update that had something to fetch
        if summary.market_data is not None and summary.market_data.sources:
            say("Prices and rates: up to each market's last close.")
        for line in evidence_lines(summary.evidence):
            say(line)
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
    say(line)
    if retention is not None and retention.not_deleted:
        say(f"Could not delete {retention.not_deleted} old files.")


def say_wait(provider: str, seconds: int) -> None:
    """Said before a per-minute limit is waited for, and flushed, so a pause is not a
    hang. Every update that waits for a limit uses it (contracts/cli.md)."""
    say(
        f"  {fmt.text(provider)}: rate limit reached, waiting "
        f"{fmt.duration_text(seconds)} before the next call\n",
        end="",
    )


def _waited_line(found: MarketDataSummary) -> str | None:
    """The total time waited for rate limits, only after a wait happened."""
    if not found.waited_seconds:
        return None
    waited = fmt.duration_text(found.waited_seconds)
    cap = fmt.duration_text(found.wait_cap_seconds)
    if found.wait_refused:
        return (
            f"  Waited {waited} for rate limits "
            f"(cap {cap} used up, the rest is not fetched)"
        )
    return f"  Waited {waited} for rate limits (cap {cap})."
