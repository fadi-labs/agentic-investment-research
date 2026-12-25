"""A small world for the market data use case: made-up instruments, settings, answers
of the three providers, calendars, a frozen clock and fakes that never sleep (spec 012).

Used by the unit tests with in-memory fakes and by the integration tests with PostgreSQL.
"""

import copy
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

from pydantic import SecretStr

from agentic_investment_research.application.market.market_data import (
    MarketDataConfig,
    MarketDataStore,
    MarketDataSummary,
    PriceProvider,
    RequestBudget,
    TargetInput,
)
from agentic_investment_research.application.market.market_update import (
    update_market_data,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStore,
)
from agentic_investment_research.application.market.structure import StructureStore
from agentic_investment_research.application.progress import Step
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
    Response,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from agentic_investment_research.infrastructure.market_data.frankfurter import (
    FrankfurterRates,
)
from agentic_investment_research.infrastructure.market_data.massive import (
    MassivePrices,
)
from agentic_investment_research.infrastructure.market_data.twelvedata import (
    TwelveDataPrices,
)
from tests.support.market_data_fakes import (
    FakeBudget,
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
    FakeStructureStore,
    FakeTransport,
    RecordingSleeper,
    ok,
)

# Friday 2026-12-11, 12:00 UTC: Copenhagen has not closed yet today (16:00 UTC in
# winter), and Thursday's close is the latest closed session of every market
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
CLOSES = {
    "XCSE": (16, 0),
    "XPAR": (16, 30),
    "XNYS": (21, 0),
    "XNAS": (21, 0),
    "XETR": (16, 30),
    "ECB": (15, 0),
}

# Made-up instruments, with valid check digits
BANK = TargetInput(
    instrument_id=1,
    isin="DK0000000019",
    mic="XCSE",
    currency="DKK",
    name="Synthetic Bank A/S",
    ticker=None,
    held=True,
    benchmark_markets=(),
    on_watchlist=False,
    current_as_of=None,
)
TECH = TargetInput(
    instrument_id=2,
    isin="US0000000010",
    mic="XNAS",
    currency="USD",
    name="Synthetic Tech Inc",
    ticker="SYNT",
    held=True,
    benchmark_markets=(),
    on_watchlist=False,
    current_as_of=None,
)
THEME = TargetInput(
    instrument_id=3,
    isin="IE0000000012",
    mic="XETR",
    currency="EUR",
    name="Synthetic Theme ETF",
    ticker=None,
    held=True,
    benchmark_markets=(),
    on_watchlist=False,
    current_as_of=None,
)
# The same made-up ETF on Euronext, a market with a calendar and no price route
UNROUTED = replace(THEME, mic="XPAR")
MOTORS = TargetInput(
    instrument_id=4,
    isin="US0000000036",
    mic="XNYS",
    currency="USD",
    name="Synthetic Motors Inc",
    ticker=None,
    held=True,
    benchmark_markets=(),
    on_watchlist=False,
    current_as_of=None,
)


def instrument(base: TargetInput, **changes: Any) -> TargetInput:
    return TargetInput(**{**vars(base), **changes})


def settings_with(
    documented: Mapping[str, Mapping[str, Any]] | Settings,
    *,
    keys: Sequence[str] = ("twelvedata", "eodhd", "massive"),
    **edits: Any,
) -> Settings:
    """The documented defaults, with API keys and edits at dotted paths, such as
    `providers__eodhd__rate_limit={"requests": 3, "per": "day"}` (`__` is a dot)."""
    if isinstance(documented, Settings):
        documented = documented.model_dump()
    values: dict[str, dict[str, Any]] = copy.deepcopy(
        {area: dict(entries) for area, entries in documented.items()}
    )
    for provider in keys:
        values["providers"][f"{provider}_api_key"] = SecretStr(f"key-for-{provider}")
    # The slice 4 tests are about prices: no split list request unless asked for
    edits.setdefault("technicals__use_adjusted_prices", False)
    for path, value in edits.items():
        *parents, last = path.split("__")
        target: Any = values
        for part in parents:
            target = target[part]
        target[last] = value
    return Settings.model_validate(values)


def td_body(
    close: str = "215.30",
    *,
    currency: str = "USD",
    day: str = "2026-12-10",
    volume: str | None = "1234500",
    mic_code: str = "XNGS",
) -> str:
    row: dict[str, Any] = {"datetime": day, "close": close}
    if volume is not None:
        row["volume"] = volume
    meta = {"currency": currency, "mic_code": mic_code}
    return json.dumps({"meta": meta, "values": [row], "status": "ok"})


def eod_body(close: str = "160.10", *, day: str = "2026-12-10") -> str:
    # Written as text, so that the number keeps its digits
    return f'[{{"date":"{day}","close":{close},"volume":654300}}]'


def massive_body(
    close: str = "215.30", *, day: str = "2026-12-10", volume: int = 1234500
) -> str:
    """One raw bar, timed at 05:00 UTC of the session day as the provider gives it."""
    year, month, number = map(int, day.split("-"))
    time_ms = int(datetime(year, month, number, 5, tzinfo=UTC).timestamp()) * 1000
    return (
        f'{{"status":"OK","resultsCount":1,"results":[{{"t":{time_ms},'
        f'"c":{close},"v":{volume}}}]}}'
    )


def massive_search_body(*listings: tuple[str, str, str]) -> str:
    """Listings as (ticker, primary exchange, currency)."""
    rows = [
        {"ticker": ticker, "primary_exchange": exchange, "currency_name": currency}
        for ticker, exchange, currency in listings
    ]
    return json.dumps({"status": "OK", "results": rows})


def fx_body(base: str, rate: str, *, day: str = "2026-12-10") -> str:
    return f'{{"base":"{base}","date":"{day}","rates":{{"DKK":{rate}}}}}'


RATES = {"USD": "6.8123", "EUR": "7.4693"}


DAY = "2026-12-10"  # the session that `good_answers` gives: Thursday


def answers_for_day(day: str) -> Callable[[ProviderRequest], Response]:
    """Answers for every request that a made-up portfolio may cause, as the three
    providers give them, with the session of the given day as the newest."""

    def answers(request: ProviderRequest) -> Response:
        parameters = request.parameters
        if request.provider == "frankfurter":
            base = parameters["base"]
            return ok(fx_body(base, RATES[base], day=day))
        if request.provider == "twelvedata" and request.path == "/time_series":
            # The segment code Twelve Data gives for a Nasdaq listing
            mic_code = {"NASDAQ": "XNGS", "NYSE": "XNYS"}[parameters["exchange"]]
            return ok(td_body(mic_code=mic_code, day=day))
        if request.provider == "eodhd" and request.path.startswith("/eod/"):
            return ok(eod_body(day=day))
        if request.provider == "eodhd" and request.path.startswith("/splits/"):
            return ok("[]")  # a split list with no split
        if request.provider == "massive" and request.path.startswith("/v2/aggs/"):
            return ok(massive_body(day=day))
        if request.provider == "massive" and request.path == "/v3/reference/splits":
            return ok('{"status":"OK","results":[]}')  # no split
        raise AssertionError(f"no answer for {request.provider} {request.path}")

    return answers


good_answers = answers_for_day(DAY)


def euronext(documented: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Settings with a calendar for Euronext, so the unrouted instrument has one."""
    calendars = {**documented["markets"]["exchange_calendars"], "XPAR": "XPAR"}
    return {"markets__exchange_calendars": calendars}


class World:
    """The parts of an update. Build one, change what a test needs, and `run()`."""

    def __init__(
        self,
        documented: Mapping[str, Mapping[str, Any]] | Settings,
        *,
        inputs: Sequence[TargetInput] = (),
        answers: Callable[[ProviderRequest], Any] | Sequence[Any] | None = None,
        store: MarketDataStore | None = None,
        history_store: PriceHistoryStore | None = None,
        structure_store: StructureStore | None = None,
        budget: RequestBudget | None = None,
        transport: ProviderTransport | None = None,
        now: datetime = NOW,
        keys: Sequence[str] = ("twelvedata", "eodhd", "massive"),
        holidays: Mapping[str, Sequence[date]] | None = None,
        **edits: Any,
    ) -> None:
        self.settings = settings_with(documented, keys=keys, **edits)
        self.config = MarketDataConfig.from_settings(self.settings)
        self.clock = FrozenClock(now)
        self.store: Any = store if store is not None else FakeStore(inputs)
        self.history_store: Any = (
            history_store if history_store is not None else FakePriceHistoryStore()
        )
        self.structure_store: Any = (
            structure_store if structure_store is not None else FakeStructureStore()
        )
        self.budget: Any = budget if budget is not None else FakeBudget()
        closed = {"XCSE": [date(2026, 12, 24), date(2026, 12, 25)]}
        for market, days in (holidays or {}).items():
            closed[market] = [*closed.get(market, []), *days]
        self.calendars = FakeCalendars(CLOSES, closed)
        self.sleeper = RecordingSleeper(self.clock)
        self.transport: Any = (
            transport
            if transport is not None
            else FakeTransport(good_answers if answers is None else answers)  # type: ignore[arg-type]
        )
        providers = self.settings.providers
        self.price_providers: dict[str, PriceProvider] = {
            "twelvedata": TwelveDataPrices(providers.twelvedata),
            "eodhd": EodhdPrices(providers.eodhd),
            "massive": MassivePrices(providers.massive),
        }
        self.fx = FrankfurterRates(providers.frankfurter)
        self.waited: list[tuple[str, int]] = []
        self.steps: list[tuple[Step, int, int]] = []

    def run(self, *, retry_failed: bool = False) -> MarketDataSummary:
        return update_market_data(
            store=self.store,
            budget=self.budget,
            calendars=self.calendars,
            transport=self.transport,
            sleeper=self.sleeper,
            clock=self.clock,
            config=self.config,
            price_providers=self.price_providers,
            fx_provider=self.fx,
            history_store=self.history_store,
            structure_store=self.structure_store,
            retry_failed=retry_failed,
            on_progress=lambda *step: self.steps.append(step),
            on_wait=lambda provider, seconds: self.waited.append((provider, seconds)),
        )

    def requests(self, provider: str | None = None) -> list[ProviderRequest]:
        sent: list[ProviderRequest] = self.transport.sent
        return [r for r in sent if provider is None or r.provider == provider]

    def price_requests(self, provider: str | None = None) -> list[ProviderRequest]:
        """The requests without the split lists, which holdings and benchmarks get
        whatever the adjusted prices setting says (spec 034, REQ-014)."""
        return [r for r in self.requests(provider) if "/splits" not in r.path]


def overrides(*entries: tuple[str, Mapping[str, str]]) -> dict[str, Any]:
    """`instrument_overrides` settings that match ISINs and give their symbols."""
    return {
        "instruments": [
            {"match": {"isin": isin}, "symbols": dict(symbols)}
            for isin, symbols in entries
        ]
    }


# Symbols for the made-up instruments, as an override gives them
SYMBOLS = overrides(
    ("DK0000000019", {"eodhd": "SYN.CO"}),
    ("US0000000010", {"twelvedata": "SYNT", "eodhd": "SYNT.US", "massive": "SYNT"}),
    ("US0000000036", {"twelvedata": "SYNM", "eodhd": "SYNM.US", "massive": "SYNM"}),
)


# Routes the US markets to Twelve Data, as a user with a plan that allows display may
TWELVEDATA_US: dict[str, Any] = {
    "providers__prices__routing": {
        "XNYS": ["twelvedata"],
        "XNAS": ["twelvedata"],
        "XCSE": ["eodhd"],
        "fallback": ["holdings_export"],
    }
}


def eod_search_body(*listings: tuple[str, str, str]) -> str:
    """Listings as (code, exchange, currency)."""
    rows = ",".join(
        f'{{"Code":"{code}","Exchange":"{exchange}","Currency":"{currency}"}}'
        for code, exchange, currency in listings
    )
    return f"[{rows}]"


def td_search_body(*listings: tuple[str, str, str]) -> str:
    """Listings as (symbol, mic_code, currency)."""
    rows = [
        {"symbol": symbol, "mic_code": mic, "currency": currency}
        for symbol, mic, currency in listings
    ]
    return json.dumps({"data": rows, "status": "ok"})


def with_searches(
    search_answers: Mapping[str, str],
    base: Callable[[ProviderRequest], Response] = good_answers,
) -> Callable[[ProviderRequest], Response]:
    """Answers search requests from the given bodies by provider, and others as `base`."""

    def answers(request: ProviderRequest) -> Response:
        if (
            request.path.startswith("/search/")
            or request.path == "/symbol_search"
            or request.path == "/v3/reference/tickers"
        ):
            return ok(search_answers[request.provider])
        return base(request)

    return answers


def make_isin(body: str) -> str:
    """An ISIN with a valid check digit for an 11 character body, such as `DK000000012`."""
    digits = "".join(str(int(c, 36)) for c in body)
    total = 0
    for position, char in enumerate(reversed(digits)):
        number = int(char)
        if position % 2 == 0:
            number *= 2
            number = number - 9 if number > 9 else number
        total += number
    return f"{body}{(10 - total % 10) % 10}"
