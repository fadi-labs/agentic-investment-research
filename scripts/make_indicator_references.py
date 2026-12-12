# /// script
# requires-python = ">=3.13"
# dependencies = ["TA-Lib==0.8.4", "numpy==2.5.5"]
# ///
"""Make the independent reference values for the technical indicators (spec 013, R9).

Run by hand, outside the project environment:

    uv run scripts/make_indicator_references.py

TA-Lib and numpy come from the metadata above and are never a project dependency: the
package and the tests do not import them. The output is deterministic, so running the
script twice leaves `git status` as it was.

What it writes:

- `tests/fixtures/synthetic/technicals/reference-series.json`: a made-up series of 300
  sessions with a 2-for-1 split, a 1-for-4 reverse split, a flat stretch of 15 sessions,
  a day with no volume and a weekday with no session; the split-adjusted window of 260
  sessions; and the reference values of every indicator on it. SMA, EMA, MACD, RSI and
  ATR come from TA-Lib. The 52-week range, the volume ratio and relative strength are
  not in TA-Lib: they are worked out here with `fractions.Fraction`, in code that shares
  nothing with the package.
- Window recordings for the EODHD adapter tests under
  `tests/fixtures/synthetic/recordings/providers/eodhd/`: `history-full`,
  `history-short` (249 rows) and `history-after-split` (the volumes before the 2-for-1
  split doubled, as EODHD rewrites them after a split).

Every instrument, price and volume is made up.
"""

import json
import random
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy
import talib

ROOT = Path(__file__).resolve().parents[1]
TECHNICALS = ROOT / "tests/fixtures/synthetic/technicals"
EODHD = ROOT / "tests/fixtures/synthetic/recordings/providers/eodhd"

SEED = 20261211
LAST_SESSION = date(2026, 12, 10)  # the latest closed session of the test clock
BARS = 300
HISTORY_DAYS = 260
SHORT_ROWS = 249
MISSING_INDEX = 120  # the weekday without a session, counted in bars from the oldest
REVERSE_INDEX = 90  # the ex-date of the 1-for-4 reverse split
FORWARD_INDEX = 200  # the ex-date of the 2-for-1 split
FLAT_FROM, FLAT_COUNT = 40, 15
ZERO_VOLUME_INDEX = 60
SYMBOL = "SYN.CO"
WEEK_52 = timedelta(days=364)

# (new, old) of each split, by the index of its ex-date
SPLITS = {REVERSE_INDEX: (1, 4), FORWARD_INDEX: (2, 1)}

COMMAND = "uv run scripts/make_indicator_references.py"
# The parameters of the default `technicals.yaml`
SMA_PERIODS = (20, 50, 200)
EMA_PERIODS = (12, 26)
MACD = (12, 26, 9)
RSI_PERIOD = 14
ATR_PERIOD = 14
VOLUME_PERIOD = 20
LOOKBACK = 63


def weekdays_ending(last: date, count: int) -> list[date]:
    days: list[date] = []
    day = last
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


def session_dates() -> list[date]:
    """300 sessions: the weekdays, less one that had no session."""
    days = weekdays_ending(LAST_SESSION, BARS + 1)
    del days[MISSING_INDEX]
    return days


def walk(rng: random.Random, start: int, step: int) -> list[int]:
    """A random walk of even whole cents, so that every scaling stays whole."""
    value = start
    found = []
    for _ in range(BARS):
        value = max(2_000, value + 2 * rng.randint(-step, step))
        found.append(value)
    return found


def multiplier(index: int) -> Fraction:
    """Raw price over split-adjusted price at the bar of the index: the product of
    the ratios of the splits after it."""
    product = Fraction(1)
    for ex_index, (new, old) in SPLITS.items():
        if index < ex_index:
            product *= Fraction(new, old)
    return product


def cents(value: Fraction) -> str:
    whole = value * 100
    assert whole.denominator == 1, value
    return f"{int(whole) / 100:.2f}"


def make_series(
    rng: random.Random, start: int, step: int, *, with_splits: bool
) -> list[dict[str, Any]]:
    """Bars as the provider gives them: raw prices, and a volume that is already
    split-adjusted (an even number of shares, so that it can be halved)."""
    closes = walk(rng, start, step)
    days = session_dates()
    bars = []
    for index, adjusted_close in enumerate(closes):
        if FLAT_FROM <= index < FLAT_FROM + FLAT_COUNT:
            adjusted_close = closes[FLAT_FROM]
            closes[index] = adjusted_close
        high = adjusted_close + 2 * rng.randint(1, 60)
        low = max(2, adjusted_close - 2 * rng.randint(1, 60))
        volume = 2 * rng.randint(1_000, 9_000)
        if index == ZERO_VOLUME_INDEX:
            volume = 0
        factor = multiplier(index) if with_splits else Fraction(1)
        bars.append(
            {
                "date": days[index],
                "high": factor * Fraction(high, 100),
                "low": factor * Fraction(low, 100),
                "close": factor * Fraction(adjusted_close, 100),
                "volume": volume,
            }
        )
    return bars


# Split adjustment, independent of the package: prices divided by the ratio of every split
# after the bar. The volume is already adjusted by the provider


def adjusted(
    bars: list[dict[str, Any]], splits: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    found = []
    for bar in bars:
        factor = Fraction(1)
        for split in splits:
            if bar["date"] < split["date"]:
                factor *= Fraction(split["new"], split["old"])
        found.append(
            {
                "date": bar["date"],
                "high": bar["high"] / factor,
                "low": bar["low"] / factor,
                "close": bar["close"] / factor,
                "volume": bar["volume"],
            }
        )
    return found


# Indicators that TA-Lib has


def arrays(window: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        name: numpy.array([float(bar[name]) for bar in window], dtype="float64")
        for name in ("high", "low", "close")
    }


def last(values: Any) -> str | None:
    value = float(values[-1])
    return None if value != value else f"{value:.10f}"  # NaN is not a value


def talib_cases(window: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each indicator on the whole window, on exactly the bars it needs, and one bar
    short of that (TA-Lib gives NaN there, which is `null`)."""
    cases: list[dict[str, Any]] = []

    def add(
        name: str,
        parameters: dict[str, int],
        need: int,
        compute: Any,
        components: tuple[str, ...] = ("",),
    ) -> None:
        for bars in (len(window), need, need - 1):
            data = arrays(window[-bars:])
            outputs = compute(data)
            if len(components) == 1:
                outputs = (outputs,)
            for component, output in zip(components, outputs, strict=True):
                cases.append(
                    {
                        "name": name,
                        "component": component,
                        "parameters": parameters,
                        "bars": bars,
                        "value": last(output),
                    }
                )

    for period in SMA_PERIODS:
        add(
            "sma",
            {"period": period},
            period,
            lambda d, p=period: talib.SMA(d["close"], timeperiod=p),
        )
    for period in EMA_PERIODS:
        add(
            "ema",
            {"period": period},
            period,
            lambda d, p=period: talib.EMA(d["close"], timeperiod=p),
        )
    fast, slow, signal = MACD
    add(
        "macd",
        {"fast": fast, "slow": slow, "signal": signal},
        slow + signal - 1,
        lambda d: talib.MACD(
            d["close"], fastperiod=fast, slowperiod=slow, signalperiod=signal
        ),
        ("line", "signal", "histogram"),
    )
    add(
        "rsi",
        {"period": RSI_PERIOD},
        RSI_PERIOD + 1,
        lambda d: talib.RSI(d["close"], timeperiod=RSI_PERIOD),
    )
    add(
        "atr",
        {"period": ATR_PERIOD},
        ATR_PERIOD + 1,
        lambda d: talib.ATR(d["high"], d["low"], d["close"], timeperiod=ATR_PERIOD),
    )
    return cases


# Indicators that TA-Lib has not: worked out with exact fractions


def exact(value: Fraction) -> str:
    """A fraction written to 12 decimals, which is more than any test compares."""
    sign = "-" if value < 0 else ""
    scaled = abs(value) * 10**12
    rounded = (scaled.numerator * 2 + scaled.denominator) // (scaled.denominator * 2)
    whole, part = divmod(rounded, 10**12)
    return f"{sign}{whole}.{part:012d}"


def range_cases(window: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cases = []
    for bars in (len(window), len(window) - 1):
        used = window[-bars:]
        as_of = used[-1]["date"]
        start = as_of - WEEK_52
        # Bars from the start of the 52 weeks. The history must reach back to it
        reaches = used[0]["date"] <= start
        inside = [bar for bar in used if bar["date"] >= start]
        high = max(bar["high"] for bar in inside)
        low = min(bar["low"] for bar in inside)
        close = used[-1]["close"]
        values = {
            "from_high": (close / high - 1) * 100,
            "from_low": (close / low - 1) * 100,
        }
        for component, value in values.items():
            cases.append(
                {
                    "name": "range_52w",
                    "component": component,
                    "parameters": {},
                    "bars": bars,
                    "value": exact(value) if reaches else None,
                }
            )
    return cases


def volume_cases(window: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cases = []
    for bars in (len(window), VOLUME_PERIOD + 1, VOLUME_PERIOD):
        used = window[-bars:]
        value = None
        if bars >= VOLUME_PERIOD + 1:
            before = used[-VOLUME_PERIOD - 1 : -1]
            mean = Fraction(sum(bar["volume"] for bar in before), VOLUME_PERIOD)
            value = exact(Fraction(used[-1]["volume"]) / mean)
        cases.append(
            {
                "name": "volume_ratio",
                "component": "",
                "parameters": {"period": VOLUME_PERIOD},
                "bars": bars,
                "value": value,
            }
        )
    return cases


def relative_cases(
    window: list[dict[str, Any]], benchmark: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    cases = []
    for bars in (len(window), LOOKBACK + 1, LOOKBACK):
        mine, theirs = window[-bars:], benchmark[-bars:]
        value = None
        if bars >= LOOKBACK + 1:
            r_i = mine[-1]["close"] / mine[-1 - LOOKBACK]["close"] - 1
            r_b = theirs[-1]["close"] / theirs[-1 - LOOKBACK]["close"] - 1
            value = exact(((1 + r_i) / (1 + r_b) - 1) * 100)
        cases.append(
            {
                "name": "relative_strength",
                "component": "",
                "parameters": {"lookback_days": LOOKBACK},
                "bars": bars,
                "value": value,
            }
        )
    return cases


# Writing


def decimal_text(value: Fraction) -> str:
    """The exact decimal of a fraction whose denominator has only the factors 2 and 5."""
    for places in range(0, 8):
        scaled = value * 10**places
        if scaled.denominator == 1:
            return f"{int(scaled) / 10**places:.{max(places, 2)}f}"
    raise AssertionError(value)


def bar_row(bar: dict[str, Any]) -> list[Any]:
    return [
        bar["date"].isoformat(),
        decimal_text(bar["high"]),
        decimal_text(bar["low"]),
        decimal_text(bar["close"]),
        bar["volume"],
    ]


def dump_rows(rows: list[list[Any]], indent: str) -> str:
    inner = ",\n".join(f"{indent}  {json.dumps(row)}" for row in rows)
    return f"[\n{inner}\n{indent}]"


def dump(document: dict[str, Any]) -> str:
    """Pretty JSON with one bar per line."""
    parts = []
    for key, value in document.items():
        if key in ("raw_bars", "window", "benchmark_window"):
            text = dump_rows(value, "  ")
        elif key == "cases":
            inner = ",\n".join(f"    {json.dumps(case)}" for case in value)
            text = f"[\n{inner}\n  ]"
        else:
            text = json.dumps(value, indent=2).replace("\n", "\n  ")
        parts.append(f"  {json.dumps(key)}: {text}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def eod_body(bars: list[dict[str, Any]]) -> str:
    """The rows of an EODHD answer, newest first, with raw prices."""
    rows = []
    for bar in reversed(bars):
        close = bar["close"]
        rows.append(
            "{"
            f'"date":"{bar["date"].isoformat()}",'
            f'"open":{decimal_text(close)},'
            f'"high":{decimal_text(bar["high"])},'
            f'"low":{decimal_text(bar["low"])},'
            f'"close":{decimal_text(close)},'
            f'"adjusted_close":{decimal_text(close - Fraction(1))},'
            f'"volume":{bar["volume"]}'
            "}"
        )
    return "[" + ",".join(rows) + "]"


def recording(scenario: str, description: str, first: date, body: str) -> None:
    folder = EODHD / scenario
    folder.mkdir(parents=True, exist_ok=True)
    document = {
        "format": 1,
        "synthetic": True,
        "kind": "provider",
        "description": description,
        "request": {
            "provider": "eodhd",
            "method": "GET",
            "path": f"/eod/{SYMBOL}",
            "parameters": {"fmt": "json", "order": "d", "from": first.isoformat()},
        },
        "responses": [
            {
                "status": 200,
                "headers": {"content-type": "application/json"},
                "body": body,
            }
        ],
    }
    (folder / "eod.json").write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8"
    )


def version() -> str:
    return str(talib.__version__)


def main() -> None:
    rng = random.Random(SEED)
    days = session_dates()
    raw = make_series(rng, 10_000, 120, with_splits=True)
    benchmark_raw = make_series(rng, 50_000, 300, with_splits=False)
    splits = [
        {"date": days[index], "new": new, "old": old}
        for index, (new, old) in sorted(SPLITS.items())
    ]
    window = adjusted(raw, splits)[-HISTORY_DAYS:]
    benchmark = adjusted(benchmark_raw, [])[-HISTORY_DAYS:]
    first = window[0]["date"]

    cases = (
        talib_cases(window)
        + range_cases(window)
        + volume_cases(window)
        + relative_cases(window, benchmark)
    )
    document = {
        "provenance": {
            "synthetic": True,
            "history_days": HISTORY_DAYS,
            "talib": {
                "library": "TA-Lib",
                "version": version(),
                "used_for": "sma, ema, macd, rsi, atr (values rounded to 10 decimals)",
                "convention": (
                    "EMA seeded with the SMA of the first n closes; MACD with both EMAs "
                    "starting at the s-th close; Wilder smoothing for RSI and ATR"
                ),
            },
            "fractions": {
                "library": "Python fractions.Fraction (standard library)",
                "used_for": "range_52w, volume_ratio, relative_strength, and the "
                "split adjustment of the window (values rounded to 12 decimals)",
            },
            "script": "scripts/make_indicator_references.py",
            "command": COMMAND,
            "seed": SEED,
            "how_to_read": (
                "`raw_bars` are as the provider gives them: raw prices and a volume "
                "that is already split-adjusted. `window` is the split-adjusted window "
                "(the newest history_days bars). Each case is computed on the last "
                "`bars` bars of `window` (relative strength: of `window` and "
                "`benchmark_window`); `value` null means one bar too few. "
                "Bar rows are [date, high, low, close, volume]."
            ),
            "plants": {
                "splits": "ex-dates in `splits`; ratio new over old",
                "flat_stretch": f"{FLAT_COUNT} sessions with one close",
                "zero_volume_day": days[ZERO_VOLUME_INDEX].isoformat(),
                "weekday_without_session": [
                    d.isoformat()
                    for d in weekdays_ending(LAST_SESSION, BARS + 1)
                    if d not in days
                ],
            },
        },
        "splits": [
            {"date": s["date"].isoformat(), "new": str(s["new"]), "old": str(s["old"])}
            for s in splits
        ],
        "first_session": first.isoformat(),
        "raw_bars": [bar_row(bar) for bar in raw],
        "window": [bar_row(bar) for bar in window],
        "benchmark_window": [bar_row(bar) for bar in benchmark],
        "cases": [{**case, "parameters": dict(case["parameters"])} for case in cases],
    }
    TECHNICALS.mkdir(parents=True, exist_ok=True)
    (TECHNICALS / "reference-series.json").write_text(dump(document), encoding="utf-8")

    # The recordings. In `history-full` the provider has not yet rewritten the volumes
    # before the 2-for-1 split: they are half of what `history-after-split` gives
    ex_forward = days[FORWARD_INDEX]
    full = _pre_split(raw, ex_forward)
    recording(
        "history-full",
        "Made-up daily rows of the made-up SYN.CO: 300 sessions, newest first",
        first,
        eod_body(full),
    )
    recording(
        "history-short",
        "Made-up daily rows of the made-up SYN.CO: only 249 sessions exist",
        first,
        eod_body(full[-SHORT_ROWS:]),
    )
    recording(
        "history-after-split",
        "The same sessions after the provider rewrote the volumes before the "
        "2-for-1 split",
        first,
        eod_body(raw),
    )


def _pre_split(raw: list[dict[str, Any]], ex_forward: date) -> list[dict[str, Any]]:
    """The bars as given before the provider rewrote the volumes of the sessions before
    the 2-for-1 split: half of what it gives afterwards."""
    return [
        {
            **bar,
            "volume": bar["volume"] // 2 if bar["date"] < ex_forward else bar["volume"],
        }
        for bar in raw
    ]


if __name__ == "__main__":
    main()
