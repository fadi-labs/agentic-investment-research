"""A manual live check of the price providers (spec 012, research R14, REQ-028).

Run by the maintainer with their own keys, never by pytest or CI:

    uv run --env-file .env python scripts/smoke_providers.py --live

`--env-file .env` puts the keys of `.env` in the environment, where this script reads
them. A provider whose key is not set is skipped, with a note.

It asks each price provider for a fixed list of public, well-known listings through the
real transport and the adapters' own parsers, then prints a Markdown block for
docs/brd/05. No holding, watchlist entry or setting decides what is asked.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from agentic_investment_research.application.market_data import (
    InstrumentRef,
    PriceProvider,
)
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


def run(
    argv: Sequence[str],
    *,
    keys: dict[str, str],
    transport: ProviderTransport | None = None,
    adapters: dict[str, PriceProvider] | None = None,
    today: date | None = None,
    out: Callable[[str], None] = print,
    err: Callable[[str], None] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="smoke_providers")
    parser.add_argument("--live", action="store_true")
    options = parser.parse_args(list(argv))
    say = err or (lambda text: print(text, file=sys.stderr))
    if not options.live:
        say("Refusing to run: pass --live to call the real providers.")
        return 2
    keyed = keyed_providers(keys)
    if not keyed:
        say(f"Refusing to run: set {', '.join(missing_keys(keys))}.")
        return 2
    assert transport is not None and adapters is not None
    for name in KEY_SETTINGS:
        if name not in keyed:
            say(f"Skipping {name}: {KEY_SETTINGS[name]} is not set.")
    day = today or datetime.now(UTC).date()
    results = []
    for name, adapter in adapters.items():
        if name not in keyed:
            continue
        result = check_provider(name, adapter, transport, day)
        history(name, transport, result)
        if adapter.descriptor.has_split_list:
            window_and_splits(adapter, transport, day, result)
        results.append(result)
    out(markdown(results, day))
    return 0


def main() -> int:
    import os

    from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
    from agentic_investment_research.infrastructure.market_data.http import (
        HttpProviderTransport,
    )
    from agentic_investment_research.infrastructure.market_data.twelvedata import (
        TwelveDataPrices,
    )
    from agentic_investment_research.interfaces.composition import load_settings

    keys = {
        "twelvedata": os.environ.get(KEY_SETTINGS["twelvedata"], ""),
        "eodhd": os.environ.get(KEY_SETTINGS["eodhd"], ""),
    }
    if "--live" not in sys.argv[1:] or not keyed_providers(keys):
        return run(sys.argv[1:], keys=keys)
    providers = load_settings().settings.providers
    return run(
        sys.argv[1:],
        keys=keys,
        transport=HttpProviderTransport(providers),
        adapters={
            "twelvedata": TwelveDataPrices(providers.twelvedata),
            "eodhd": EodhdPrices(providers.eodhd),
        },
    )


if __name__ == "__main__":
    sys.exit(main())
