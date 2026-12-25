"""A manual live check of the price providers (spec 012, research R14, REQ-028).

Run by the maintainer with their own keys, never by pytest or CI:

    uv run --env-file .env python scripts/smoke_providers.py --live

`--env-file .env` puts the keys of `.env` in the environment, where this script reads
them. A provider whose key is not set is skipped, with a note.

It asks each price provider for a fixed list of public, well-known listings through the
real transport and the adapters' own parsers, then prints a Markdown block for
docs/brd/05. No holding, watchlist entry or setting decides what is asked.

Spec 024 adds the SEC EDGAR step. It runs when AIR_PROVIDERS__SEC_EDGAR_CONTACT is set
and says it is skipped when not; `--probe-rate N` sends N quick requests once, to see
where the SEC pushes back. Without it no request goes faster than the configured rate.

Spec 025 adds the Nasdaq Nordic and Finnhub steps. The Nasdaq step needs no key: it reads
both notice feeds and prints counts, the window and the Copenhagen-entity count, with no
instrument name and no matching. The Finnhub step says it is skipped, and sends nothing,
when AIR_PROVIDERS__FINNHUB_API_KEY is not set. Neither step prints a key, an address,
a headline or a summary.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsProvider,
    FeedInstrument,
    FeedLimits,
    NewsProvider,
)
from agentic_investment_research.application.evidence.filings import (
    FilingsInstrument,
    FilingsProvider,
)
from agentic_investment_research.application.market.market_data import (
    InstrumentRef,
    PriceProvider,
    RequestBudget,
    Sleeper,
    window_end,
    window_start,
)
from agentic_investment_research.application.market.market_requests import (
    send_with_retries,
)
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
    Response,
    TransportFailed,
    TransportTimeout,
)

# Public listings written here on purpose, and never read from settings. ISINs and
# symbols name widely traded securities, not anything of the investor's.
LISTINGS: tuple[tuple[str, str, str, str, str, str], ...] = (
    # provider, symbol, market, currency, ISIN, kind
    ("twelvedata", "KO", "XNYS", "USD", "US1912161007", "large-cap stock"),
    ("twelvedata", "MSFT", "XNAS", "USD", "US5949181045", "large-cap stock"),
    ("twelvedata", "SPY", "XNYS", "USD", "US78462F1030", "broad index ETF"),
    ("eodhd", "NOVO-B.CO", "XCSE", "DKK", "DK0062498333", "large-cap stock"),
    ("eodhd", "KO.US", "XNYS", "USD", "US1912161007", "large-cap stock"),
    ("eodhd", "SPY.US", "XNYS", "USD", "US78462F1030", "broad index ETF"),
)
# A public listing with a split in its past, for the split list check (spec 013, R13)
SPLIT_LISTING = ("eodhd", "AAPL.US", "XNAS", "USD", "US0378331005")
WINDOW_SESSIONS = 260  # not a setting: the default history window, for the probe
# The public company of the SEC step, written here and never read from settings
SEC_LISTING = FilingsInstrument(id=0, isin="US1912161007", market="XNYS", ticker="KO")
SEC_CONTACT_SETTING = "AIR_PROVIDERS__SEC_EDGAR_CONTACT"
SEC_SKIPPED = "SEC EDGAR skipped: no contact set"
SEC_WINDOW_DAYS = 30  # not a setting: the filings of the last 30 days
# Public listings of the Finnhub step, written here and never read from settings. The
# Copenhagen one is asked on purpose, to see whether the free plan serves it
FINNHUB_US = FeedInstrument(id=0, market="XNYS", ticker="KO", name=None)
FINNHUB_COPENHAGEN = FeedInstrument(id=0, market="XCSE", ticker="NOVO-B.CO", name=None)
FINNHUB_KEY_SETTING = "AIR_PROVIDERS__FINNHUB_API_KEY"
FINNHUB_SKIPPED = "Finnhub skipped: no key set"
FEED_WINDOW_DAYS = 30  # not a setting: the news of the last 30 days
FEED_DEPTH_DAYS = (
    400  # not a setting: a period longer than any free plan, to find the depth
)
# Spec 028: the Massive check. Public listings written here, never read from settings:
# a US large-cap stock and a NYSE Arca ETF (Massive names the exchange by MIC).
MASSIVE_LISTINGS: tuple[tuple[str, str, str, str], ...] = (
    # symbol, market, currency, ISIN
    ("KO", "XNYS", "USD", "US1912161007"),
    ("SPY", "ARCX", "USD", "US78462F1030"),
)
MASSIVE_KEY_SETTING = "AIR_PROVIDERS__MASSIVE_API_KEY"
MASSIVE_SKIPPED = "Massive skipped: no key set"
MASSIVE_CALLS_PER_MINUTE = 5  # not a setting: the free plan's limit
MASSIVE_WINDOW_DAYS = 14  # not a setting: a short window is enough to check the parser
KEY_SETTINGS = {
    "twelvedata": "AIR_PROVIDERS__TWELVEDATA_API_KEY",
    "eodhd": "AIR_PROVIDERS__EODHD_API_KEY",
}
WINDOW_DAYS = 14  # not a setting: a short window is enough to check the parser
FULL_HISTORY_FROM = date(1990, 1, 1)  # not a setting: a fixed probe of the depth


@dataclass
class ListingResult:
    provider: str
    symbol: str
    market: str
    kind: str
    parsed: bool = False
    as_of: date | None = None
    volume: bool = False
    note: str = ""


@dataclass
class ProviderResult:
    provider: str
    listings: list[ListingResult] = field(default_factory=list)
    adjust_none_accepted: bool | None = None
    history_rows: int | None = None
    history_from: date | None = None
    # Spec 013: the window request of 260 sessions and the split list of a listing
    window_rows: int | None = None
    window_high_low: bool | None = None  # every bar has a high and a low
    window_volume: bool | None = None  # every bar has a volume
    split_parsed: bool | None = None
    split_events: int | None = None
    split_oldest: date | None = None  # ex-date of the oldest split in the answer


def _splits(result: ProviderResult) -> str:
    if not result.split_parsed:
        return "not parsed"
    text = f"parsed, {result.split_events} events"
    if result.split_oldest is not None:
        text += f", oldest {result.split_oldest}"
    return text


def _yes(value: bool | None) -> str:
    return {True: "present", False: "missing", None: "not checked"}[value]


def window_and_splits(
    adapter: PriceProvider,
    transport: ProviderTransport,
    today: date,
    result: ProviderResult,
) -> None:
    """One window request from about 260 sessions back, and one split list, for a public
    listing. Only what the maintainer needs for docs/brd/05 is kept."""
    provider, symbol, market, currency, isin = SPLIT_LISTING
    instrument = InstrumentRef(isin, market, currency)
    first = today - timedelta(
        days=WINDOW_SESSIONS * 7 // 5
    )  # not a setting: 5 in 7 days
    try:
        response = transport.send(adapter.latest(symbol, instrument, today, first))
        found = adapter.parse_latest(
            response, instrument, currency, today - timedelta(days=1)
        )
    except (TransportFailed, TransportTimeout):
        return
    bars = found.bars or ()
    result.window_rows = len(bars)
    result.window_high_low = bool(bars) and all(
        each.high is not None and each.low is not None for each in bars
    )
    result.window_volume = bool(bars) and all(each.volume is not None for each in bars)
    # The whole split list, not only the window's: a listing whose last split is older
    # than the window would answer an empty list, which proves little. It also shows
    # whether the plan's one year of history limits split lists too
    try:
        listed = adapter.parse_splits(
            adapter_splits(adapter, transport, symbol, FULL_HISTORY_FROM)
        )
    except (TransportFailed, TransportTimeout):
        return
    result.split_parsed = listed.reason is None
    result.split_events = len(listed.events)
    if listed.events:
        result.split_oldest = min(each.ex_date for each in listed.events)


def adapter_splits(
    adapter: PriceProvider, transport: ProviderTransport, symbol: str, first: date
) -> Response:
    return transport.send(adapter.splits(symbol, first))


def missing_keys(keys: dict[str, str]) -> list[str]:
    """The settings of the providers whose key is absent."""
    return [KEY_SETTINGS[p] for p in KEY_SETTINGS if not keys.get(p, "").strip()]


def keyed_providers(keys: dict[str, str]) -> list[str]:
    """The providers whose key is set."""
    return [p for p in KEY_SETTINGS if keys.get(p, "").strip()]


def markdown(results: Sequence[ProviderResult], today: date) -> str:
    lines = [f"### Live smoke check, {today.isoformat()}", ""]
    for result in results:
        lines += [
            f"#### {result.provider}",
            "",
            "| Listing | Market | Kind | Parsed | Latest as-of | Volume |",
            "|---|---|---|---|---|---|",
        ]
        for each in result.listings:
            lines.append(
                f"| {each.symbol} | {each.market} | {each.kind} | "
                f"{'yes' if each.parsed else 'no' + (': ' + each.note if each.note else '')} | "
                f"{each.as_of.isoformat() if each.as_of else '-'} | "
                f"{'yes' if each.volume else 'no'} |"
            )
        accepted = {True: "yes", False: "no", None: "not checked"}[
            result.adjust_none_accepted
        ]
        depth = (
            "not checked"
            if result.history_rows is None
            else f"{result.history_rows} rows from "
            f"{result.history_from.isoformat() if result.history_from else '-'}"
        )
        lines += [
            "",
            f"- `adjust=none` accepted: {accepted}",
            f"- History depth: {depth}",
        ]
        if result.window_rows is not None:
            lines += [
                f"- Window of {WINDOW_SESSIONS} sessions: {result.window_rows} rows, "
                f"high and low {_yes(result.window_high_low)}, "
                f"volume {_yes(result.window_volume)}",
                f"- Split list ({SPLIT_LISTING[1]}, since {FULL_HISTORY_FROM}): "
                + _splits(result),
            ]
        lines.append("")
    return "\n".join(lines)


def check_provider(
    name: str,
    adapter: PriceProvider,
    transport: ProviderTransport,
    today: date,
) -> ProviderResult:
    result = ProviderResult(name)
    for provider, symbol, market, currency, isin, kind in LISTINGS:
        if provider != name:
            continue
        each = ListingResult(name, symbol, market, kind)
        instrument = InstrumentRef(isin, market, currency)
        try:
            response = transport.send(
                adapter.latest(
                    symbol, instrument, today, today - timedelta(days=WINDOW_DAYS)
                )
            )
            # Yesterday at the latest: without a calendar the script cannot tell
            # whether today's session has closed, and a bar of a session still open
            # is never a close (spec 012, edge case "A session still open")
            found = adapter.parse_latest(
                response, instrument, currency, today - timedelta(days=1)
            )
        except (TransportFailed, TransportTimeout) as error:
            each.note = type(error).__name__
        else:
            each.parsed = found.reason is None and found.close is not None
            each.as_of = found.as_of
            each.volume = found.volume is not None
            each.note = "" if found.reason is None else found.reason.value
            # Accepted when any listing parsed: one listing's failure, such as
            # a symbol not found, says nothing about the option
            result.adjust_none_accepted = (
                bool(result.adjust_none_accepted) or each.parsed
            )
        result.listings.append(each)
    return result


def history(name: str, transport: ProviderTransport, result: ProviderResult) -> None:
    """One full-history request, for the depth of what the free plan gives."""
    first = next((p for p in LISTINGS if p[0] == name), None)
    if first is None:
        return
    _, symbol, market, _, _, _ = first
    if name == "twelvedata":
        request = ProviderRequest(
            "twelvedata",
            "GET",
            "/time_series",
            {
                "symbol": symbol,
                "mic_code": market,
                "interval": "1day",
                "start_date": FULL_HISTORY_FROM.isoformat(),
                "outputsize": "5000",
                "adjust": "none",
            },
        )
        key = "datetime"
    else:
        request = ProviderRequest(
            "eodhd",
            "GET",
            f"/eod/{symbol}",
            {"fmt": "json", "order": "a", "from": FULL_HISTORY_FROM.isoformat()},
        )
        key = "date"
    try:
        body = transport.send(request).body
    except (TransportFailed, TransportTimeout):
        return
    dates = sorted(part.split('"')[0] for part in body.split(f'"{key}":"')[1:])
    result.history_rows = len(dates)
    if dates:
        try:
            result.history_from = date.fromisoformat(dates[0])
        except ValueError:
            result.history_from = None


@dataclass
class MassiveCall:
    label: str
    status: str = "not sent"
    ok: bool = False
    detail: str = ""


def check_massive(
    adapter: PriceProvider,
    transport: ProviderTransport,
    today: date,
    sleeper: Sleeper,
) -> list[MassiveCall]:
    """The CUSIP lookup and one window of bars for each public listing, and one split
    list. At most MASSIVE_CALLS_PER_MINUTE calls a minute, with a pause between. Never a
    key and never a holding."""
    pause = 60 / MASSIVE_CALLS_PER_MINUTE
    calls: list[MassiveCall] = []

    def send(call: MassiveCall, request: ProviderRequest) -> Response | None:
        if calls[:-1]:
            sleeper.sleep(pause)
        try:
            response = transport.send(request)
        except (TransportFailed, TransportTimeout) as error:
            call.status = type(error).__name__
            return None
        call.status = str(response.status)
        return response

    for symbol, market, currency, isin in MASSIVE_LISTINGS:
        instrument = InstrumentRef(isin, market, currency)
        lookup = MassiveCall(f"{symbol} CUSIP lookup")
        calls.append(lookup)
        response = send(lookup, adapter.search(isin))
        if response is None:
            continue
        found = adapter.parse_search(response, instrument)
        lookup.ok = found.reason is None and found.symbol is not None
        lookup.detail = (
            "one listing" if lookup.ok else str(found.reason and found.reason.value)
        )
        window = MassiveCall(f"{symbol} window")
        calls.append(window)
        response = send(
            window,
            adapter.latest(
                found.symbol or symbol,
                instrument,
                today,
                today - timedelta(days=MASSIVE_WINDOW_DAYS),
            ),
        )
        if response is None:
            continue
        price = adapter.parse_latest(
            response, instrument, currency, today - timedelta(days=1)
        )
        bars = price.bars
        window.ok = price.reason is None and bool(bars)
        if not window.ok:
            window.detail = str(price.reason and price.reason.value or "no bars")
            continue
        window.detail = (
            f"{len(bars)} rows, {bars[0].as_of} to {bars[-1].as_of}, "
            f"high and low {_yes(all(b.high is not None and b.low is not None for b in bars))}, "
            f"volume {_yes(all(b.volume is not None for b in bars))}"
        )
    splits = MassiveCall(f"{SPLIT_LISTING[1].split('.')[0]} split list")
    calls.append(splits)
    response = send(splits, adapter.splits("AAPL", FULL_HISTORY_FROM))
    if response is not None:
        listed = adapter.parse_splits(response)
        splits.ok = listed.reason is None
        splits.detail = (
            f"parsed, {len(listed.events)} events"
            if splits.ok
            else str(listed.reason and listed.reason.value)
        )
    return calls


def massive_markdown(calls: Sequence[MassiveCall], day: date) -> str:
    lines = [f"#### massive ({day.isoformat()})", ""]
    for each in calls:
        lines.append(
            f"- {each.label}: status {each.status}, "
            f"{each.detail or ('ok' if each.ok else 'not parsed')}"
        )
    lines.append("")
    return "\n".join(lines)


SecStep = Callable[[ProviderTransport, date, "int | None"], "SecResult"]
MassiveStep = Callable[[ProviderTransport, date], "list[MassiveCall]"]


@dataclass
class SecResult:
    matched: bool = False
    filings: int = 0
    oldest_filing: date | None = None
    document_parsed: bool = False
    document_size: int | None = None
    text_length: int | None = None
    facts_parsed: bool = False
    figures: int = 0
    oldest_fact: date | None = None
    rate: str = ""
    probe: tuple[int, int] | None = None  # answered, refused (429)
    notes: list[str] = field(default_factory=list)


class MemoryBudget:
    """A `RequestBudget` for one run of the script: nothing is stored."""

    def __init__(self) -> None:
        self._counts: dict[tuple[str, datetime], int] = {}

    def take(self, provider: str, limit: RateLimit, now: datetime) -> bool:
        key = (provider, window_start(limit, now))
        if self._counts.get(key, 0) >= limit.requests:
            return False
        self._counts[key] = self._counts.get(key, 0) + 1
        return True

    def exhaust(self, provider: str, limit: RateLimit, now: datetime) -> None:
        self._counts[(provider, window_start(limit, now))] = limit.requests

    def next_window(self, limit: RateLimit, now: datetime) -> datetime:
        return window_end(limit, now)

    def prune(self, now: datetime) -> None:
        self._counts.clear()


def check_sec(
    adapter: FilingsProvider,
    transport: ProviderTransport,
    day: date,
    *,
    types: Sequence[str],
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    max_retries: int,
    timeout_seconds: int,
    probe_rate: int | None = None,
    text_limit: int,
) -> SecResult:
    """One fixed public company through the real transport and the adapter's parsers.
    Only counts, dates and sizes are kept: never the contact, an address or any text."""
    limit = adapter.descriptor.rate_limit
    result = SecResult(rate=f"{limit.requests} per {limit.per}")

    def send(request: ProviderRequest | None) -> Response | None:
        if request is None:
            return None
        sent = send_with_retries(
            transport=transport,
            request=request,
            budget=budget,
            sleeper=sleeper,
            clock=clock,
            limit=limit,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
        if sent.response is None:
            result.notes.append(sent.reason.value if sent.reason else "failed")
        return sent.response

    listed = send(adapter.company_directory())
    if listed is None:
        return result
    directory = adapter.parse_company_directory(listed)
    matched = adapter.match(SEC_LISTING, directory.entries)
    if matched.company_id is None:
        result.notes.append(matched.reason.value if matched.reason else "no match")
        return result
    result.matched = True
    company = matched.company_id
    first = day - timedelta(days=SEC_WINDOW_DAYS)
    answer = send(adapter.filings(company, first, day))
    if answer is not None:
        found = adapter.parse_filings(answer, company, first, day, types)
        result.filings = len(found.filings)
        dates = [each.filing_date for each in found.filings if each.filing_date]
        result.oldest_filing = min(dates) if dates else None
        newest = max(
            found.filings,
            key=lambda each: each.published_at or datetime.min.replace(tzinfo=UTC),
            default=None,
        )
        if newest is not None:
            document = send(adapter.document(company, newest))
            if document is not None:
                parsed = adapter.parse_document(document, text_limit)
                result.document_parsed = parsed.text is not None
                # Two sizes: the document as the transport gave it, in characters, and
                # its plain text before the limit cuts it. Never the same by design
                result.document_size = len(document.body)
                result.text_length = parsed.original_size
    answer = send(adapter.facts(company))
    if answer is not None:
        facts = adapter.parse_facts(answer, company, {}, types)
        result.facts_parsed = facts.reason is None
        result.figures = len(facts.facts)
        periods = [each.period_end for each in facts.facts]
        result.oldest_fact = min(periods) if periods else None
    if probe_rate:
        result.probe = probe(adapter.facts(company), transport, probe_rate)
    return result


def probe(
    request: ProviderRequest, transport: ProviderTransport, count: int
) -> tuple[int, int]:
    """`count` requests at once, outside the budget, on the maintainer's word. Returns
    how many were answered and how many were refused for rate."""
    answered = refused = 0
    for _ in range(count):
        try:
            status = transport.send(request).status
        except (TransportFailed, TransportTimeout):
            refused += 1
            continue
        if status == 429:  # not a setting: the status of a rate limit
            refused += 1
        else:
            answered += 1
    return answered, refused


def sec_markdown(result: SecResult, day: date) -> str:
    def yes(value: bool) -> str:
        return "parsed" if value else "not parsed"

    lines = [
        f"#### sec_edgar ({day.isoformat()})",
        "",
        "- User-Agent: `agentic-investment-research <contact>`",
        f"- Company matched by ticker: {'yes' if result.matched else 'no'}",
        f"- Filings of the last {SEC_WINDOW_DAYS} days: {result.filings}"
        + (f", oldest {result.oldest_filing}" if result.oldest_filing else ""),
        f"- Main document: {yes(result.document_parsed)}"
        + (
            f", document {result.document_size} characters as received"
            if result.document_size is not None
            else ""
        )
        + (
            f", plain text {result.text_length} characters"
            if result.text_length is not None
            else ""
        ),
        f"- Company facts: {yes(result.facts_parsed)}, {result.figures} figures"
        + (f", oldest {result.oldest_fact}" if result.oldest_fact else ""),
        f"- Request rate used: {result.rate}",
    ]
    if result.probe is not None:
        lines.append(
            f"- Rate probe: {result.probe[0]} answered, {result.probe[1]} refused"
        )
    if result.notes:
        lines.append(f"- Notes: {', '.join(result.notes)}")
    lines.append("")
    return "\n".join(lines)


FeedStep = Callable[[ProviderTransport, date], str]


@dataclass
class NasdaqFeedResult:
    feed: str
    items: int = 0
    malformed: int = 0
    copenhagen: int = 0
    oldest: datetime | None = None
    newest: datetime | None = None
    doctype: bool = False
    size: int | None = None
    note: str = ""


@dataclass
class FinnhubRun:
    label: str
    status: str = ""
    items: int = 0
    malformed: int = 0
    without_time: int = 0
    oldest: datetime | None = None
    newest: datetime | None = None


def _sent(
    request: ProviderRequest,
    transport: ProviderTransport,
    day: date,
    *,
    adapter_limit: RateLimit,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    max_retries: int,
    timeout_seconds: int,
    max_bytes: int,
) -> tuple[Response | None, str, bool]:
    """One request on the one request path: the answer or the failing answer, the status
    or reason as text, and whether it was a success."""
    sent = send_with_retries(
        transport=transport,
        request=replace(request, max_bytes=max_bytes),
        budget=budget,
        sleeper=sleeper,
        clock=clock,
        limit=adapter_limit,
        max_retries=max_retries,
        timeout_seconds=timeout_seconds,
    )
    if sent.response is not None:
        return sent.response, str(sent.response.status), True
    if sent.failed is not None:
        return sent.failed, str(sent.failed.status), False
    return None, sent.reason.value if sent.reason else "failed", False


def check_nasdaq(
    adapter: AnnouncementsProvider,
    transport: ProviderTransport,
    day: date,
    *,
    limits: FeedLimits,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    max_retries: int,
    timeout_seconds: int,
) -> list[NasdaqFeedResult]:
    """Both notice feeds through the real transport and the adapter's own parser. Counts,
    times and sizes only: no instrument name, no matching, no title or address."""
    from agentic_investment_research.domain.evidence.feeds import normalise_name

    descriptor = adapter.descriptor
    results = []
    for feed in adapter.feeds():
        found = NasdaqFeedResult(feed.feed)
        results.append(found)
        response, status, ok = _sent(
            feed.request,
            transport,
            day,
            adapter_limit=descriptor.rate_limit,
            budget=budget,
            sleeper=sleeper,
            clock=clock,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
            max_bytes=limits.max_response_bytes,
        )
        if response is None or not ok:
            found.note = status
            continue
        found.size = len(response.body)
        found.doctype = "<!doctype" in response.body.lower()
        parsed = adapter.parse_feed(feed.feed, response, limits)
        if parsed.reason is not None:
            found.note = parsed.reason.value
            continue
        found.items = len(parsed.items)
        found.malformed = parsed.malformed  # an item with no usable `guid` id is here
        found.copenhagen = sum(
            1
            for each in parsed.items
            if each.category_entity is not None
            and normalise_name(each.category_entity) in descriptor.entities
        )
        found.oldest, found.newest = parsed.window.oldest, parsed.window.newest
    return results


def nasdaq_markdown(results: Sequence[NasdaqFeedResult], day: date) -> str:
    lines = [f"#### nasdaq_nordic_rss ({day.isoformat()})", ""]
    for each in results:
        lines.append(f"- {each.feed}: {each.items} items, {each.malformed} unusable")
        if each.note:
            lines.append(f"  - Not read: {each.note}")
            continue
        window = (
            f"{each.oldest.isoformat()} to {each.newest.isoformat()}, "
            f"{round((each.newest - each.oldest).total_seconds() / 60)} minutes"
            if each.oldest and each.newest
            else "no item with a time"
        )
        lines += [
            f"  - Window: {window}",
            f"  - Copenhagen entity: {each.copenhagen} items",
            f"  - Response size: {each.size} characters",
            f"  - DOCTYPE present: {'yes' if each.doctype else 'no'}",
        ]
    lines.append("")
    return "\n".join(lines)


def check_finnhub(
    adapter: NewsProvider,
    transport: ProviderTransport,
    day: date,
    *,
    limits: FeedLimits,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    max_retries: int,
    timeout_seconds: int,
) -> list[FinnhubRun]:
    """One fixed US listing for 30 days, one fixed Copenhagen listing to see the plan's
    coverage, and 400 days of the US listing to find the depth. Never a key, an address, a
    headline or a summary."""
    steps = (
        ("US listing, 30 days", FINNHUB_US, FEED_WINDOW_DAYS),
        ("Copenhagen listing, 30 days", FINNHUB_COPENHAGEN, FEED_WINDOW_DAYS),
        ("US listing, 400 days", FINNHUB_US, FEED_DEPTH_DAYS),
    )
    results = []
    for label, listing, days in steps:
        first = day - timedelta(days=days)
        run = FinnhubRun(label)
        results.append(run)
        # `news` builds the request whatever the market: this step looks at coverage
        response, run.status, _ = _sent(
            adapter.news(listing, first, day),
            transport,
            day,
            adapter_limit=adapter.descriptor.rate_limit,
            budget=budget,
            sleeper=sleeper,
            clock=clock,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
            max_bytes=limits.max_response_bytes,
        )
        if response is None:
            continue
        parsed = adapter.parse_news(response, first, day, limits)
        if parsed.reason is not None:
            run.status += f", {parsed.reason.value}"
            continue
        run.items = len(parsed.items)
        run.malformed = parsed.malformed
        run.without_time = sum(1 for each in parsed.items if each.published_at is None)
        run.oldest, run.newest = parsed.window.oldest, parsed.window.newest
    return results


def finnhub_markdown(results: Sequence[FinnhubRun], day: date) -> str:
    lines = [f"#### finnhub ({day.isoformat()})", ""]
    for each in results:
        lines.append(f"- {each.label}: status {each.status}, {each.items} items")
        if each.items or each.malformed:
            span = (
                f"{each.oldest.isoformat()} to {each.newest.isoformat()}"
                if each.oldest and each.newest
                else "no item with a time"
            )
            lines += [
                f"  - Times: {span}",
                f"  - `id` parsed on all but {each.malformed}; `datetime` missing "
                f"on {each.without_time}",
            ]
    lines.append("")
    return "\n".join(lines)


def run(
    argv: Sequence[str],
    *,
    keys: dict[str, str],
    transport: ProviderTransport | None = None,
    adapters: dict[str, PriceProvider] | None = None,
    today: date | None = None,
    out: Callable[[str], None] = print,
    err: Callable[[str], None] | None = None,
    contact: str = "",
    sec: SecStep | None = None,
    nasdaq: FeedStep | None = None,
    finnhub_key: str = "",
    finnhub: FeedStep | None = None,
    massive_key: str = "",
    massive: MassiveStep | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="smoke_providers")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--probe-rate", type=int, default=None)
    parser.add_argument("--provider", choices=["massive"], default=None)
    options = parser.parse_args(list(argv))
    say = err or (lambda text: print(text, file=sys.stderr))
    if not options.live:
        say("Refusing to run: pass --live to call the real providers.")
        return 2
    if options.provider == "massive":
        if not massive_key.strip():
            say(f"Refusing to run: set {MASSIVE_KEY_SETTING}.")
            return 2
        assert transport is not None and massive is not None
        calls = massive(transport, today or datetime.now(UTC).date())
        out(massive_markdown(calls, today or datetime.now(UTC).date()))
        return 0 if all(each.ok for each in calls) else 1
    keyed = keyed_providers(keys)
    has_contact = bool(contact.strip())
    has_finnhub = bool(finnhub_key.strip())
    if not keyed and not has_contact and not has_finnhub:
        say(f"Refusing to run: set {', '.join(missing_keys(keys))}.")
        return 2
    assert transport is not None and adapters is not None
    day = today or datetime.now(UTC).date()
    sec_text = (
        sec_markdown(sec(transport, day, options.probe_rate), day)
        if has_contact and sec is not None
        else SEC_SKIPPED
    )
    nasdaq_text = nasdaq(transport, day) if nasdaq is not None else ""
    # Nothing is sent to Finnhub without its key
    finnhub_text = (
        finnhub(transport, day)
        if has_finnhub and finnhub is not None
        else FINNHUB_SKIPPED
    )
    for name in KEY_SETTINGS:
        if name not in keyed:
            say(f"Skipping {name}: {KEY_SETTINGS[name]} is not set.")
    results = []
    for name, adapter in adapters.items():
        if name not in keyed:
            continue
        result = check_provider(name, adapter, transport, day)
        history(name, transport, result)
        if adapter.descriptor.has_split_list:
            window_and_splits(adapter, transport, day, result)
        results.append(result)
    out(
        markdown(results, day)
        + "\n"
        + sec_text
        + ("\n" + nasdaq_text if nasdaq_text else "")
        + "\n"
        + finnhub_text
    )
    return 0


def wants_massive(argv: Sequence[str]) -> bool:
    """Whether `--provider massive` or `--provider=massive` is among the arguments."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--provider", default=None)
    known, _ = parser.parse_known_args(list(argv))
    return bool(known.provider == "massive")


def main() -> int:
    import os
    import time

    from agentic_investment_research.infrastructure.clock import SystemClock
    from agentic_investment_research.infrastructure.feeds.finnhub import FinnhubNews
    from agentic_investment_research.infrastructure.feeds.nasdaq_nordic_rss import (
        NasdaqNordicRss,
    )
    from agentic_investment_research.infrastructure.filings.sec_edgar import SecEdgar
    from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.massive import (
        MassivePrices,
    )
    from agentic_investment_research.infrastructure.market_data.twelvedata import (
        TwelveDataPrices,
    )
    from agentic_investment_research.interfaces.composition import load_settings

    class Wait:
        def sleep(self, seconds: float) -> None:
            time.sleep(seconds)

    keys = {
        "twelvedata": os.environ.get(KEY_SETTINGS["twelvedata"], ""),
        "eodhd": os.environ.get(KEY_SETTINGS["eodhd"], ""),
    }
    contact = os.environ.get(SEC_CONTACT_SETTING, "")
    massive_key = os.environ.get(MASSIVE_KEY_SETTING, "")
    finnhub_key = os.environ.get(FINNHUB_KEY_SETTING, "")
    if "--live" not in sys.argv[1:] or (
        not wants_massive(sys.argv[1:])
        and not keyed_providers(keys)
        and not contact
        and not finnhub_key.strip()
    ):
        return run(sys.argv[1:], keys=keys)
    settings = load_settings().settings
    providers = settings.providers
    prices = MassivePrices(providers.massive)

    def massive_step(transport: ProviderTransport, day: date) -> list[MassiveCall]:
        return check_massive(prices, transport, day, Wait())

    edgar = SecEdgar(providers.sec_edgar)

    def sec_step(
        transport: ProviderTransport, day: date, probe_rate: int | None
    ) -> SecResult:
        return check_sec(
            edgar,
            transport,
            day,
            types=settings.rules.filing_types_us,
            budget=MemoryBudget(),
            sleeper=Wait(),
            clock=SystemClock(),
            max_retries=providers.sec_edgar.max_retries,
            timeout_seconds=providers.sec_edgar.timeout_seconds,
            probe_rate=probe_rate,
            text_limit=settings.evidence.text_limit_chars,
        )

    limits = FeedLimits(
        text_limit_chars=settings.evidence.text_limit_chars,
        title_limit_chars=settings.evidence.feed_title_limit_chars,
        max_response_bytes=settings.evidence.feed_max_response_bytes,
    )
    rss = NasdaqNordicRss(providers.nasdaq_nordic_rss)
    news = FinnhubNews(providers.finnhub)

    def nasdaq_step(transport: ProviderTransport, day: date) -> str:
        return nasdaq_markdown(
            check_nasdaq(
                rss,
                transport,
                day,
                limits=limits,
                budget=MemoryBudget(),
                sleeper=Wait(),
                clock=SystemClock(),
                max_retries=providers.nasdaq_nordic_rss.max_retries,
                timeout_seconds=providers.nasdaq_nordic_rss.timeout_seconds,
            ),
            day,
        )

    def finnhub_step(transport: ProviderTransport, day: date) -> str:
        return finnhub_markdown(
            check_finnhub(
                news,
                transport,
                day,
                limits=limits,
                budget=MemoryBudget(),
                sleeper=Wait(),
                clock=SystemClock(),
                max_retries=providers.finnhub.max_retries,
                timeout_seconds=providers.finnhub.timeout_seconds,
            ),
            day,
        )

    return run(
        sys.argv[1:],
        keys=keys,
        transport=HttpProviderTransport(providers),
        adapters={
            "twelvedata": TwelveDataPrices(providers.twelvedata),
            "eodhd": EodhdPrices(providers.eodhd),
        },
        contact=contact,
        sec=sec_step,
        nasdaq=nasdaq_step,
        finnhub_key=finnhub_key,
        finnhub=finnhub_step,
        massive_key=massive_key,
        massive=massive_step,
    )


if __name__ == "__main__":
    sys.exit(main())
