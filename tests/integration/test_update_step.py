"""`import` brings prices, rates, filings, announcements and news up to date, stores
nothing twice, names what was not checked and keeps failures apart (spec 037).

The demo portfolio and every provider answer are made up, the clock is frozen and nothing
sleeps or reaches the network.
"""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path

import pytest

from agentic_investment_research.application.evidence.filings import Section
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.application.update.importing import ImportSummary
from agentic_investment_research.domain.evidence.feeds import FeedGap
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.interfaces import composition
from agentic_investment_research.interfaces.cli.render.evidence import evidence_lines
from tests.integration.conftest import Query
from tests.integration.demo_support import DEMO, confirm, give
from tests.support.market_data_fakes import RecordingSleeper
from tests.support.secrets import FAKE_SECRETS

NOW = datetime(2026, 10, 2, 9, tzinfo=UTC)  # a Friday
FILES = (
    DEMO / "nordnet/transactions-2026-h1.csv",
    DEMO / "nordnet/transactions-2026-q2-q3.csv",
    DEMO / "nordnet/holdings.csv",
)
# A made-up US watchlist candidate, beside the two Copenhagen ones of the demo profile
US_CANDIDATE = "US0000000127"
HELD, WATCHED = "SYNSOFT", "SYNCUS"
COMPANIES = {HELD: "0000000001", WATCHED: "0000000002"}
MARKET = ("eodhd", "massive", "frankfurter", "twelvedata")
# What a rerun must not store again
TABLES = (
    "transactions",
    "portfolio_snapshots",
    "price_points",
    "fx_rates",
    "evidence_items",
    "fundamentals",
)


def _weekday_before(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _json(body: object, status: int = 200) -> Response:
    return Response(status, {"content-type": "application/json"}, json.dumps(body))


class Providers:
    """Every provider, answering from made-up data as of `now`. `broken` gives a
    provider the status to answer with."""

    def __init__(
        self, now: datetime = NOW, *, broken: dict[str, int] | None = None
    ) -> None:
        self.close = _weekday_before(now.date())
        self.published = datetime.combine(
            self.close, datetime.min.time(), tzinfo=UTC
        ) + timedelta(hours=12)
        self.broken = broken or {}
        self.sent: list[ProviderRequest] = []

    def send(self, request: ProviderRequest) -> Response:
        self.sent.append(request)
        if request.provider in self.broken:
            return _json({}, self.broken[request.provider])
        answer = getattr(self, f"_{request.provider}")
        return answer(request)  # type: ignore[no-any-return]

    def requests(self, provider: str) -> list[ProviderRequest]:
        return [each for each in self.sent if each.provider == provider]

    def _eodhd(self, request: ProviderRequest) -> Response:
        if request.path.startswith("/splits/"):
            return _json([])
        close = 100 + self.close.day
        return _json([{"date": str(self.close), "close": close, "volume": 1000}])

    def _massive(self, request: ProviderRequest) -> Response:
        if not request.path.startswith("/v2/"):
            return _json({"status": "OK", "results": []})
        at = datetime.combine(self.close, datetime.min.time(), tzinfo=UTC)
        bar = {"t": int(at.timestamp() + 4 * 3600) * 1000, "c": 88.4, "v": 90000}
        return _json({"status": "OK", "resultsCount": 1, "results": [bar]})

    def _frankfurter(self, request: ProviderRequest) -> Response:
        base = request.parameters["base"]
        rates = {"DKK": 6.8 if base == "USD" else 7.46}
        body: dict[str, object] = {"amount": 1.0, "base": base}
        if ".." not in request.path:
            return _json({**body, "date": str(self.close), "rates": rates})
        start = request.path.strip("/").split("..")[0]
        return _json(
            {
                **body,
                "start_date": start,
                "end_date": str(self.close),
                "rates": {str(self.close): rates},
            }
        )

    def _sec_edgar(self, request: ProviderRequest) -> Response:
        path = request.path
        if path.endswith("company_tickers.json"):
            return _json(
                {
                    str(number): {
                        "cik_str": int(company),
                        "ticker": ticker,
                        "title": f"Synthetic {ticker} Corp",
                    }
                    for number, (ticker, company) in enumerate(COMPANIES.items())
                }
            )
        if path.startswith("/submissions/"):
            company = path.split("CIK")[1].removesuffix(".json")
            recent = {
                "accessionNumber": [f"{company}-26-000001"],
                "filingDate": [str(self.close)],
                "acceptanceDateTime": [f"{self.close}T12:00:00.000Z"],
                "form": ["8-K"],
                "primaryDocument": ["made-up.htm"],
            }
            return _json({"name": "Synthetic Corp", "filings": {"recent": recent}})
        if path.startswith("/api/xbrl/"):
            company = path.split("CIK")[1].removesuffix(".json")
            fact = {
                "start": "2026-04-01",
                "end": "2026-06-30",
                "val": 1000,
                "accn": f"{company}-26-000001",
                "fy": 2026,
                "fp": "Q2",
                "form": "8-K",
                "filed": str(self.close),
            }
            revenue = {"units": {"USD": [fact]}}
            return _json({"facts": {"us-gaap": {"Revenues": revenue}}})
        return Response(200, {"content-type": "text/html"}, "<p>Made-up filing</p>")

    def _nasdaq_nordic_rss(self, request: ProviderRequest) -> Response:
        items = ""
        # Both feeds hold items: an empty feed cannot show how far back it reaches
        feed = request.path.rsplit("/", 1)[1]
        names = ("Synthetic Unknown A/S",)
        if feed == "mainMarketNotices":
            names = ("Synthetic Shipping A/S", "Synthetic Candidate Stock")
        for number, name in enumerate(names):
            tag = "a" if feed == "mainMarketNotices" else "b"
            key = f"{tag}{number}{self.close:%m%d}"  # the adapter reads hex ids
            link = f"https://view.news.eu.nasdaq.com/view?id={key}"
            items += (
                f"<item><title>Notice of {name}</title><link>{link}</link>"
                "<description>A made-up notice</description>"
                "<category domain='https://example.test/rss/company'>"
                "Nasdaq Copenhagen A/S</category>"
                f"<pubDate>{format_datetime(self.published)}</pubDate>"
                f"<guid>{link}</guid></item>"
            )
        body = (
            "<?xml version='1.0' encoding='UTF-8'?><rss version='2.0'><channel>"
            f"<title>Made-up</title><language>en</language>{items}</channel></rss>"
        )
        return Response(200, {"content-type": "application/rss+xml"}, body)

    def _finnhub(self, request: ProviderRequest) -> Response:
        symbol = request.parameters["symbol"]
        item = {
            "category": "company",
            "datetime": int(self.published.timestamp()),
            "headline": f"A made-up headline about {symbol}",
            "id": sum(symbol.encode()),
            "source": "Made-up wire",
            "summary": "A made-up summary.",
            "url": f"https://news.example.test/{symbol}",
        }
        return _json([item])


def _limit(monkeypatch: pytest.MonkeyPatch, provider: str, requests: int) -> None:
    value = {
        "rate_limit": {"requests": requests, "per": "day"},
        "timeout_seconds": 15,
        "max_retries": 0,
    }
    monkeypatch.setenv(f"AIR_PROVIDERS__{provider.upper()}", json.dumps(value))


@pytest.fixture
def installed(
    root: Path,
    loaded: LoadedSettings[Settings],
    monkeypatch: pytest.MonkeyPatch,
) -> LoadedSettings[Settings]:
    """The demo installation with made-up keys, contact, every feed provider on, and a
    US candidate on the watchlist."""
    for name in (
        "AIR_PROVIDERS__SEC_EDGAR_CONTACT",
        "AIR_PROVIDERS__FINNHUB_API_KEY",
    ):
        monkeypatch.setenv(name, FAKE_SECRETS[name])
    monkeypatch.setenv("AIR_PROVIDERS__EODHD_API_KEY", "made-up-eodhd-key")
    monkeypatch.setenv("AIR_PROVIDERS__MASSIVE_API_KEY", "made-up-massive-key")
    monkeypatch.setenv(
        "AIR_EVIDENCE__ENABLED_PROVIDERS", '["nasdaq_nordic_rss", "finnhub"]'
    )
    # The clock is frozen, so a real per-minute limit would never be free again
    for provider in ("eodhd", "massive", "nasdaq_nordic_rss", "finnhub", "sec_edgar"):
        _limit(monkeypatch, provider, 1000)
    profile = root / "config/profiles/demo.yaml"
    text = profile.read_text(encoding="utf-8")
    text = text.replace(
        "watchlist:\n  max_size: 40\n  instruments:\n",
        "watchlist:\n  max_size: 40\n  instruments:\n"
        f"    - {{name: Synthetic US Candidate, isin: {US_CANDIDATE}, "
        f"exchange: XNAS, currency: USD, tags: [], type: stock, ticker: {WATCHED}}}\n",
    ).replace(
        "instrument_overrides:\n  instruments:\n",
        "instrument_overrides:\n  instruments:\n"
        f"    - {{match: {{isin: {US_CANDIDATE}}}, type: stock, "
        f"symbols: {{eodhd: {WATCHED}.US, massive: {WATCHED}}}}}\n",
    )
    profile.write_text(text, encoding="utf-8")
    return composition.load_settings()


def run(
    loaded: LoadedSettings[Settings], providers: Providers, now: datetime = NOW
) -> ImportSummary:
    return composition.run_update(
        loaded,
        confirm,
        FrozenClock(now),
        transport=providers,
        sleeper=RecordingSleeper(),
    )


def counts(loaded: LoadedSettings[Settings], query: Query) -> dict[str, object]:
    name = loaded.settings.database.name
    return {
        table: query(name, f"select count(*) from {table}")[0][0] for table in TABLES
    }


def stored_evidence(
    loaded: LoadedSettings[Settings], query: Query
) -> set[tuple[object, ...]]:
    return set(
        query(
            loaded.settings.database.name,
            "select i.isin, e.kind, e.source from evidence_items e "
            "join instruments i on i.id = e.instrument_id",
        )
    )


# US1: everything up to date


def test_a_new_file_and_then_no_file_fetch_every_kind(
    root: Path, installed: LoadedSettings[Settings], query: Query
) -> None:
    # US1-AS1, REQ-007, REQ-014, SC-001
    give(root, *FILES)

    summary = run(installed, Providers())

    assert summary.succeeded
    assert summary.count(summary.outcomes[0].outcome) == 3
    evidence = summary.evidence
    assert evidence is not None and evidence.failed == frozenset()
    # The new holding is included, and the Copenhagen holding and candidate. US1-AS5:
    # the US candidate was never held, and its watchlist ticker gets filings and news
    assert stored_evidence(installed, query) == {
        (US_CANDIDATE, "filing", "sec_edgar"),
        (US_CANDIDATE, "news", "finnhub"),
        ("US0000000119", "filing", "sec_edgar"),
        ("US0000000119", "news", "finnhub"),
        ("DK0000000118", "announcement", "nasdaq_nordic_rss"),
        ("DK0000000175", "announcement", "nasdaq_nordic_rss"),
    }
    name = installed.settings.database.name
    assert query(
        name,
        "select count(*) from evidence_items where source = '' "
        "or published_at is null or retrieved_at is null",
    ) == [(0,)]
    assert query(name, "select count(*) from fundamentals") != [(0,)]
    store = PostgresMarketDataStore(installed.settings.database)
    priced = {
        t.isin for t in store.target_inputs() if t.current_as_of == date(2026, 10, 1)
    }
    assert {"US0000000119", "DK0000000118", "DK0000000175", US_CANDIDATE} <= priced
    assert query(name, "select count(*) from fx_rates") != [(0,)]

    # US1-AS2: no new file, and all fetching still happens
    providers = Providers()

    again = run(installed, providers)

    assert again.outcomes == ()
    assert {each.provider for each in providers.sent} >= {
        "sec_edgar",
        "finnhub",
        "nasdaq_nordic_rss",
    }


# US2: nothing twice, and gaps are visible


def test_reruns_store_nothing_twice_and_a_long_break_is_named(
    root: Path, installed: LoadedSettings[Settings], query: Query
) -> None:
    give(root, *FILES)
    run(installed, Providers())
    before = counts(installed, query)

    # US2-AS1, SC-002
    second = run(installed, Providers())

    assert counts(installed, query) == before
    assert second.evidence is not None
    assert "Not checked:" not in evidence_lines(second.evidence)

    # US2-AS2: a newer close replaces the older price as current
    later = datetime(2026, 10, 7, 9, tzinfo=UTC)
    run(installed, Providers(later), later)

    store = PostgresMarketDataStore(installed.settings.database)
    held = next(t for t in store.target_inputs() if t.isin == "DK0000000118")
    price = store.current_prices({held.instrument_id: "eodhd"})[held.instrument_id]
    assert (price.as_of, price.close) == (date(2026, 10, 6), Decimal(106))

    # US2-AS3, SC-003: 20 days after the last success, with a look-back of 14
    after = later + timedelta(days=20)

    found = run(installed, Providers(after), after)

    assert found.evidence is not None
    lines = evidence_lines(found.evidence)
    unchecked = lines[lines.index("Not checked:") + 1 :]
    assert "  news (finnhub): 2026-10-07 to 2026-10-12, 2 instruments" in unchecked
    assert "  filings (sec_edgar): 2026-10-07 to 2026-10-12, 2 instruments" in unchecked


# US3: a failing or limited source does not spoil the rest


def test_a_failed_and_a_limited_source_keep_their_earlier_success(
    root: Path, installed: LoadedSettings[Settings], query: Query
) -> None:
    # US3-AS1, US3-AS2, REQ-004, REQ-012, SC-004
    give(root, *FILES)
    run(installed, Providers())
    later = NOW + timedelta(days=3)

    summary = run(
        installed,
        Providers(later, broken={"finnhub": 500, "sec_edgar": 429}),
        later,
    )

    assert summary.succeeded  # the exit code is unchanged
    evidence = summary.evidence
    assert evidence is not None and evidence.failed == frozenset()
    assert evidence.news is not None and evidence.filings is not None
    assert {(each.state, each.reason) for each in evidence.news} >= {
        (FetchState.FAILED, Reason.HTTP_ERROR)
    }
    assert any(each.reason is Reason.RATE_LIMIT for each in evidence.filings)
    assert evidence.announcements is not None
    assert [each.stored for each in evidence.announcements.providers] == [2]
    assert summary.market_data is not None
    assert summary.market_data.sources["frankfurter"].fetched == 2
    lines = evidence_lines(evidence)
    assert any(
        line.startswith("News (finnhub):") and "failed (http error)" in line
        for line in lines
    )

    recovered = NOW + timedelta(days=5)
    providers = Providers(recovered)

    again = run(installed, providers, recovered)

    assert {each.parameters["from"] for each in providers.requests("finnhub")} == {
        "2026-10-02"
    }
    assert again.evidence is not None and again.evidence.filings is not None
    periods = {
        each.period.first
        for each in again.evidence.filings
        if each.section is Section.FILINGS and each.period is not None
    }
    assert periods == {NOW.date()}


def _symbols(requests: Sequence[ProviderRequest]) -> list[str]:
    return [each.parameters["symbol"] for each in requests]


def test_holdings_are_requested_first_when_a_limit_binds(
    root: Path,
    installed: LoadedSettings[Settings],
    query: Query,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # US3-AS3, REQ-011, SC-005
    give(root, *FILES)
    run(installed, Providers())
    # A later day: budgets are new and every price is due again
    later = NOW + timedelta(days=5)
    # News: one request. Filings: the filing list and the figures of one company,
    # as the company list and the documents are stored. Prices: one for each of the seven instruments held at EODHD
    _limit(monkeypatch, "finnhub", 1)
    _limit(monkeypatch, "sec_edgar", 2)
    _limit(monkeypatch, "eodhd", 7)
    limited = composition.load_settings()
    providers = Providers(later)

    summary = run(limited, providers, later)

    assert _symbols(providers.requests("finnhub")) == [HELD]
    paths = [each.path for each in providers.requests("sec_edgar")]
    assert any(COMPANIES[HELD] in path for path in paths)
    assert not any(COMPANIES[WATCHED] in path for path in paths)
    prices = [each.path for each in providers.requests("eodhd")]
    assert not any(
        name in path for path in prices for name in ("SYNCCAND", "SYNOCAND", WATCHED)
    )
    assert summary.evidence is not None
    lines = evidence_lines(summary.evidence)
    for kind in ("News (finnhub):", "Filings (sec_edgar):"):
        (line,) = [each for each in lines if each.startswith(kind)]
        assert "1 not fetched (rate limit)" in line
    assert summary.market_data is not None
    assert summary.market_data.sources["eodhd"].not_fetched[Reason.RATE_LIMIT] >= 2


def test_the_look_back_gap_of_a_filing_is_the_days_the_limit_cut(
    root: Path, installed: LoadedSettings[Settings], query: Query
) -> None:
    give(root, *FILES)
    run(installed, Providers())
    after = NOW + timedelta(days=20)

    summary = run(installed, Providers(after), after)

    assert summary.evidence is not None and summary.evidence.filings is not None
    gaps = {
        each.period.unchecked
        for each in summary.evidence.filings
        if each.section is Section.FILINGS and each.period is not None
    }
    assert FeedGap(date(2026, 10, 2), date(2026, 10, 7)) in gaps
