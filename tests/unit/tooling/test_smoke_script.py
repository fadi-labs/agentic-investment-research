"""The live smoke script, without any network (spec 012, US9-AS1, US9-AS2, REQ-028)."""

import importlib.util
import json
import re
from datetime import date
from types import ModuleType

import pytest

from agentic_investment_research.application.evidence.feeds import FeedLimits
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.infrastructure.feeds.finnhub import FinnhubNews
from agentic_investment_research.infrastructure.feeds.nasdaq_nordic_rss import (
    NasdaqNordicRss,
)
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from agentic_investment_research.infrastructure.market_data.twelvedata import (
    TwelveDataPrices,
)
from tests.paths import ROOT
from tests.support.market_data_contract import settings
from tests.support.market_data_fakes import FakeTransport, ok

SCRIPT = ROOT / "scripts/smoke_providers.py"
TODAY = date(2026, 12, 11)


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("smoke_providers", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = load()
KEYS = {"twelvedata": "k1", "eodhd": "k2"}


def test_it_refuses_without_live_and_sends_nothing() -> None:
    errors: list[str] = []
    transport = FakeTransport([ok()])

    code = smoke.run([], keys=KEYS, transport=transport, adapters={}, err=errors.append)

    assert code == 2
    assert "--live" in errors[0]
    assert transport.sent == []


def test_it_refuses_without_keys_and_names_each_setting_never_a_value() -> None:
    errors: list[str] = []
    transport = FakeTransport([ok()])

    code = smoke.run(
        ["--live"],
        keys={"twelvedata": "", "eodhd": "  "},
        transport=transport,
        adapters={},
        err=errors.append,
    )

    assert code == 2
    assert "AIR_PROVIDERS__TWELVEDATA_API_KEY" in errors[0]
    assert "AIR_PROVIDERS__EODHD_API_KEY" in errors[0]
    assert transport.sent == []


def test_the_listings_are_constants_for_the_markets_of_the_providers() -> None:
    assert isinstance(smoke.LISTINGS, tuple)
    markets = {(p, m) for p, _, m, _, _, _ in smoke.LISTINGS}
    assert {
        ("twelvedata", "XNYS"),
        ("twelvedata", "XNAS"),
        ("eodhd", "XCSE"),
    } <= markets
    assert any(kind == "broad index ETF" for *_, kind in smoke.LISTINGS)


def answers(request: ProviderRequest) -> Response:
    if request.provider == "twelvedata":
        if request.parameters.get("start_date") == "1990-01-01":
            return ok(
                '{"values":[{"datetime":"2026-12-10"},{"datetime":"2001-03-01"}]}'
            )
        mic_code = {"NYSE": "XNYS", "NASDAQ": "XNGS"}[request.parameters["exchange"]]
        return ok(
            '{"meta":{"currency":"USD","mic_code":"' + mic_code + '"},'
            '"values":[{"datetime":"2026-12-10","close":"10.5","volume":"100"}]}'
        )
    if request.parameters.get("order") == "a":
        return ok('[{"date":"2005-01-03","close":1},{"date":"2026-12-10","close":2}]')
    return ok('[{"date":"2026-12-10","close":160.1}]')


def test_a_live_run_with_canned_answers_prints_a_markdown_block(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out: list[str] = []
    code = smoke.run(
        ["--live"],
        keys=KEYS,
        transport=FakeTransport(answers),
        adapters={
            "twelvedata": TwelveDataPrices(settings()),
            "eodhd": EodhdPrices(settings()),
        },
        today=TODAY,
        out=out.append,
    )

    assert code == 0
    (block,) = out
    assert block.startswith("### Live smoke check, 2026-12-11")
    assert "#### twelvedata" in block
    assert "#### eodhd" in block
    assert "| KO | XNYS | large-cap stock | yes | 2026-12-10 | yes |" in block
    assert "| NOVO-B.CO | XCSE |" in block
    assert "- History depth: 2 rows from 2001-03-01" in block
    assert "- History depth: 2 rows from 2005-01-03" in block
    assert "`adjust=none` accepted: yes" in block
    # EODHD gives no volume in this answer
    assert "| 2026-12-10 | no |" in block


def test_a_listing_that_does_not_parse_is_reported_not_raised() -> None:
    result = smoke.check_provider(
        "twelvedata",
        TwelveDataPrices(settings()),
        FakeTransport([ok("{not json")]),
        TODAY,
    )

    assert all(not each.parsed for each in result.listings)
    assert result.listings[0].note == "invalid_response"
    assert "no: invalid_response" in smoke.markdown([result], TODAY)


def test_one_listing_not_found_does_not_say_the_option_was_refused() -> None:
    # The last Twelve Data listing is on another market: the others parsed
    def answers_with_one_elsewhere(request: ProviderRequest) -> Response:
        if request.parameters.get("symbol") == "SPY":
            return ok(
                '{"meta":{"currency":"USD","mic_code":"ARCX"},'
                '"values":[{"datetime":"2026-12-10","close":"1"}]}'
            )
        return answers(request)

    result = smoke.check_provider(
        "twelvedata",
        TwelveDataPrices(settings()),
        FakeTransport(answers_with_one_elsewhere),
        TODAY,
    )

    assert [each.parsed for each in result.listings] == [True, True, False]
    assert result.adjust_none_accepted is True


def test_a_bar_of_today_is_never_reported_as_the_latest_close() -> None:
    # Today's bar first, as Twelve Data gives it while the market is open
    def answers_with_today(request: ProviderRequest) -> Response:
        mic_code = {"NYSE": "XNYS", "NASDAQ": "XNGS"}[request.parameters["exchange"]]
        return ok(
            '{"meta":{"currency":"USD","mic_code":"' + mic_code + '"},"values":['
            '{"datetime":"2026-12-11","close":"9.99"},'
            '{"datetime":"2026-12-10","close":"10.5"}]}'
        )

    result = smoke.check_provider(
        "twelvedata",
        TwelveDataPrices(settings()),
        FakeTransport(answers_with_today),
        TODAY,
    )

    assert {each.as_of for each in result.listings} == {date(2026, 12, 10)}


def test_a_provider_without_a_key_is_skipped_with_a_note_and_the_other_runs() -> None:
    out: list[str] = []
    notes: list[str] = []
    transport = FakeTransport(answers)

    code = smoke.run(
        ["--live"],
        keys={"twelvedata": "", "eodhd": "k2"},
        transport=transport,
        adapters={
            "twelvedata": TwelveDataPrices(settings()),
            "eodhd": EodhdPrices(settings()),
        },
        today=TODAY,
        out=out.append,
        err=notes.append,
    )

    assert code == 0
    assert {r.provider for r in transport.sent} == {"eodhd"}
    (block,) = out
    assert "#### eodhd" in block
    assert "#### twelvedata" not in block
    assert notes == [
        "Skipping twelvedata: AIR_PROVIDERS__TWELVEDATA_API_KEY is not set."
    ]
    assert "k2" not in block + "".join(notes)


def window_answers(request: ProviderRequest) -> Response:
    """The eodhd window and split list as recorded; the rest as `answers` gives."""
    if request.provider == "eodhd" and request.path.startswith("/splits/"):
        return ok(
            '[{"date":"2014-06-09","split":"7.000000/1.000000"},'
            '{"date":"2020-08-31","split":"4.000000/1.000000"}]'
        )
    if (
        request.provider == "eodhd"
        and request.path == "/eod/AAPL.US"
        and request.parameters.get("order") == "d"
    ):
        return ok(
            '[{"date":"2026-12-10","close":10,"high":11,"low":9,"volume":5},'
            '{"date":"2026-12-09","close":10,"high":11,"low":9,"volume":5}]'
        )
    return answers(request)


def test_the_eodhd_window_and_a_split_list_are_reported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # spec 013, R13: rows, high, low and volume, and whether the split list parses
    out: list[str] = []

    code = smoke.run(
        ["--live"],
        keys=KEYS,
        transport=FakeTransport(window_answers),
        adapters={
            "twelvedata": TwelveDataPrices(settings()),
            "eodhd": EodhdPrices(settings()),
        },
        today=TODAY,
        out=out.append,
    )

    assert code == 0
    (block,) = out
    eodhd = block.split("#### eodhd", 1)[1]
    assert (
        "- Window of 260 sessions: 2 rows, high and low present, volume present"
        in eodhd
    )
    assert (
        "- Split list (AAPL.US, since 1990-01-01): parsed, 2 events, oldest 2014-06-09"
        in eodhd
    )
    assert "Window of 260" not in block.split("#### eodhd", 1)[0]  # not for twelvedata


def test_a_window_with_no_high_is_reported_as_missing() -> None:
    def no_high(request: ProviderRequest) -> Response:
        if request.provider == "eodhd" and request.path == "/eod/AAPL.US":
            if request.parameters.get("order") == "d":
                return ok('[{"date":"2026-12-10","close":10,"volume":5}]')
        return window_answers(request)

    out: list[str] = []

    smoke.run(
        ["--live"],
        keys=KEYS,
        transport=FakeTransport(no_high),
        adapters={"eodhd": EodhdPrices(settings())},
        today=TODAY,
        out=out.append,
    )

    assert "high and low missing, volume present" in out[0]


def test_the_window_request_asks_from_about_260_sessions_back() -> None:
    transport = FakeTransport(window_answers)

    smoke.run(
        ["--live"],
        keys={"twelvedata": "", "eodhd": "k2"},
        transport=transport,
        adapters={"eodhd": EodhdPrices(settings())},
        today=TODAY,
        out=lambda text: None,
    )

    window = [
        r
        for r in transport.sent
        if r.path == "/eod/AAPL.US" and r.parameters.get("order") == "d"
    ]
    assert [r.parameters["from"] for r in window] == ["2025-12-12"]
    splits = [r for r in transport.sent if r.path.startswith("/splits/")]
    assert [r.path for r in splits] == ["/splits/AAPL.US"]
    # The whole split list, not the window's: AAPL's last split is older than a year
    assert [r.parameters["from"] for r in splits] == ["1990-01-01"]


# -- The SEC step (spec 024, T018, US6) ---------------------------------------------

from agentic_investment_research.application.market.market_data import (  # noqa: E402
    ProviderRules,
)
from agentic_investment_research.application.settings.settings_models import (  # noqa: E402
    ProviderSettings,
    RateLimit,
)
from agentic_investment_research.infrastructure.clock import FrozenClock  # noqa: E402
from agentic_investment_research.infrastructure.filings.sec_edgar import (  # noqa: E402
    SecEdgar,
)
from agentic_investment_research.infrastructure.replay import (  # noqa: E402
    ReplayProviderTransport,
)
from tests.support.filings_fakes import NOW, RecordingSleeper  # noqa: E402
from tests.support.market_data_contract import PROVIDERS  # noqa: E402
from tests.support.market_data_fakes import FakeBudget  # noqa: E402
from tests.support.secrets import FAKE_SECRETS, assert_no_secret  # noqa: E402

CONTACT = FAKE_SECRETS["AIR_PROVIDERS__SEC_EDGAR_CONTACT"]
_ = ProviderRules


def sec_step(
    transport: object, sleeper: RecordingSleeper | None = None, text_limit: int = 200000
):  # type: ignore[no-untyped-def]
    adapter = SecEdgar(
        ProviderSettings(
            rate_limit=RateLimit(requests=1000, per="day"),
            timeout_seconds=15,
            max_retries=3,
        )
    )
    clock = FrozenClock(NOW)

    def step(sent: object, day: date, probe_rate: int | None):  # type: ignore[no-untyped-def]
        return smoke.check_sec(
            adapter,
            sent,  # type: ignore[arg-type]
            day,
            types=("10-K", "10-Q", "8-K"),
            budget=FakeBudget(),
            sleeper=sleeper or RecordingSleeper(clock),
            clock=clock,
            max_retries=3,
            timeout_seconds=15,
            probe_rate=probe_rate,
            text_limit=text_limit,
        )

    return step


@pytest.fixture(autouse=True)
def made_up_company(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recordings list a made-up company, not the public one of the script."""
    monkeypatch.setattr(
        smoke,
        "SEC_LISTING",
        smoke.FilingsInstrument(
            id=0, isin="US0000000010", market="XNAS", ticker="NWND"
        ),
    )


def run_sec(*argv: str, contact: str = CONTACT) -> tuple[int, list[str], list[str]]:
    out: list[str] = []
    errors: list[str] = []
    transport = ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok")
    code = smoke.run(
        ["--live", *argv],
        keys={"twelvedata": "", "eodhd": ""},
        transport=transport,
        adapters={},
        today=date(2026, 6, 1),
        out=out.append,
        err=errors.append,
        contact=contact,
        sec=sec_step(transport),
    )
    return code, out, errors


def test_without_a_contact_the_sec_step_is_skipped_and_sends_nothing() -> None:
    errors: list[str] = []
    out: list[str] = []
    transport = FakeTransport([ok()])

    code = smoke.run(
        ["--live"],
        keys={"twelvedata": "k1", "eodhd": ""},
        transport=transport,
        adapters={},
        out=out.append,
        err=errors.append,
        contact="",
        sec=sec_step(transport),
    )

    assert code == 0
    assert "SEC EDGAR skipped: no contact set" in "\n".join(out)
    assert transport.sent == []


def test_with_a_contact_it_matches_the_company_and_reports_counts_only() -> None:
    code, out, _ = run_sec()

    text = "\n".join(out)
    assert code == 0
    assert "Company matched by ticker: yes" in text
    assert "Main document: parsed" in text
    assert "Company facts: parsed" in text
    assert "agentic-investment-research <contact>" in text
    assert "1000 per day" in text
    assert_no_secret(text, [CONTACT])
    for private in ("Synthetic filing", "sec.gov", "Northwind"):
        assert private not in text


def test_the_document_size_and_the_plain_text_length_are_two_different_values() -> None:
    from agentic_investment_research.infrastructure.plain_text import (
        to_plain_text,
    )

    transport = ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok")
    result = sec_step(transport)(transport, date(2026, 6, 1), None)

    bodies = [
        json.loads(path.read_text("utf-8"))["responses"][0]["body"]
        for path in sorted((PROVIDERS / "sec_edgar" / "run-ok").glob("document-*.json"))
    ]
    expected = {(len(body), len(to_plain_text(body))) for body in bodies}
    assert (result.document_size, result.text_length) in expected
    assert result.document_size is not None and result.text_length is not None
    assert result.document_size > result.text_length  # markup is not text


def test_the_block_prints_both_sizes() -> None:
    _, out, _ = run_sec()

    text = "\n".join(out)
    match = re.search(
        r"document (\d+) characters as received, plain text (\d+) characters", text
    )
    assert match is not None
    assert match[1] != match[2]


def test_a_text_limit_cuts_the_text_but_not_the_reported_plain_text_length() -> None:
    transport = ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok")
    full = sec_step(transport)(transport, date(2026, 6, 1), None)
    transport = ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok")
    small = sec_step(transport, text_limit=5)(transport, date(2026, 6, 1), None)

    assert (small.document_size, small.text_length) == (
        full.document_size,
        full.text_length,
    )


def test_the_company_is_written_in_the_script_not_read_from_anything() -> None:
    source = SCRIPT.read_text()

    assert 'ticker="KO"' in source
    assert 'market="XNYS"' in source


def test_a_run_with_no_keys_and_no_contact_still_refuses() -> None:
    errors: list[str] = []

    code = smoke.run(
        ["--live"],
        keys={"twelvedata": "", "eodhd": ""},
        transport=FakeTransport([]),
        adapters={},
        err=errors.append,
        contact=" ",
    )

    assert code == 2
    assert errors


def test_the_probe_runs_only_when_asked() -> None:
    _, plain, _ = run_sec()
    _, probed, _ = run_sec("--probe-rate", "3")

    assert "Rate probe" not in "\n".join(plain)
    assert "Rate probe: 3 answered, 0 refused" in "\n".join(probed)


# Spec 025: the Nasdaq Nordic and Finnhub steps (T019, REQ-023)

FEEDS_DAY = date(2026, 12, 18)
FINNHUB_KEY = FAKE_SECRETS["AIR_PROVIDERS__FINNHUB_API_KEY"]
LIMITS = FeedLimits(
    text_limit_chars=200000, title_limit_chars=300, max_response_bytes=1048576
)


def feed_steps(
    nasdaq_scenario: str = "notices-ok", finnhub_scenario: str = "smoke-ok"
) -> tuple[ReplayProviderTransport, ReplayProviderTransport, object, object]:
    from tests.support.market_data_contract import settings as provider_settings

    nasdaq_transport = ReplayProviderTransport(
        PROVIDERS / "nasdaq_nordic_rss" / nasdaq_scenario
    )
    finnhub_transport = ReplayProviderTransport(
        PROVIDERS / "finnhub" / finnhub_scenario
    )
    clock = FrozenClock(NOW)
    common = {
        "limits": LIMITS,
        "sleeper": RecordingSleeper(clock),
        "clock": clock,
        "max_retries": 3,
        "timeout_seconds": 15,
    }

    def nasdaq(transport: object, day: date) -> str:
        return smoke.nasdaq_markdown(
            smoke.check_nasdaq(
                NasdaqNordicRss(provider_settings()),
                nasdaq_transport,  # type: ignore[arg-type]
                day,
                budget=FakeBudget(),
                **common,
            ),
            day,
        )

    def finnhub(transport: object, day: date) -> str:
        return smoke.finnhub_markdown(
            smoke.check_finnhub(
                FinnhubNews(provider_settings()),
                finnhub_transport,  # type: ignore[arg-type]
                day,
                budget=FakeBudget(),
                **common,
            ),
            day,
        )

    return nasdaq_transport, finnhub_transport, nasdaq, finnhub


def run_feeds(
    *argv: str, key: str = FINNHUB_KEY, nasdaq: bool = True
) -> tuple[int, str, list[str], tuple[object, object]]:
    out: list[str] = []
    errors: list[str] = []
    nasdaq_transport, finnhub_transport, nasdaq_step, finnhub_step = feed_steps()
    code = smoke.run(
        ["--live", *argv],
        keys={"twelvedata": "", "eodhd": ""},
        transport=ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok"),
        adapters={},
        today=FEEDS_DAY,
        out=out.append,
        err=errors.append,
        nasdaq=nasdaq_step if nasdaq else None,  # type: ignore[arg-type]
        finnhub_key=key,
        finnhub=finnhub_step,  # type: ignore[arg-type]
    )
    return code, "\n".join(out), errors, (nasdaq_transport, finnhub_transport)


def test_the_script_still_refuses_without_live_and_sends_nothing_to_the_feeds() -> None:
    errors: list[str] = []
    _, finnhub_transport, nasdaq_step, finnhub_step = feed_steps()

    code = smoke.run(
        [],
        keys=KEYS,
        transport=finnhub_transport,
        adapters={},
        err=errors.append,
        nasdaq=nasdaq_step,
        finnhub_key=FINNHUB_KEY,
        finnhub=finnhub_step,
    )

    assert code == 2 and "--live" in errors[0]
    assert finnhub_transport.received == ()


def test_the_nasdaq_step_prints_counts_the_window_and_the_copenhagen_count_only() -> (
    None
):
    code, text, _, (nasdaq_transport, _) = run_feeds()

    assert code == 0
    assert "#### nasdaq_nordic_rss (2026-12-18)" in text
    assert "- mainMarketNotices: 5 items, 0 unusable" in text
    assert (
        "Window: 2026-12-15T09:00:00+00:00 to 2026-12-17T07:30:00+00:00, 2790 minutes"
        in text
    )
    assert "Copenhagen entity: 3 items" in text
    assert "DOCTYPE present: no" in text
    assert "Response size: " in text
    # Counts only: no instrument name, title, address or matching
    for private in ("Synthetic", "view.news.eu.nasdaq.com", "https://", "unmatched"):
        assert private not in text.split("#### nasdaq_nordic_rss")[1].split("####")[0]
    assert [r.path for r in nasdaq_transport.received] == [  # type: ignore[attr-defined]
        "/news/rss/mainMarketNotices",
        "/news/rss/firstNorthNotices",
    ]


def test_without_a_finnhub_key_the_step_says_so_and_sends_nothing_to_finnhub() -> None:
    code, text, errors, (_, finnhub_transport) = run_feeds(key="  ", nasdaq=True)

    assert code == 2  # nothing at all is set: the script refuses and names the settings
    assert text == "" and errors
    assert finnhub_transport.received == ()  # type: ignore[attr-defined]


def test_a_run_with_another_key_and_no_finnhub_key_prints_the_skip_note() -> None:
    out: list[str] = []
    _, finnhub_transport, nasdaq_step, finnhub_step = feed_steps()

    code = smoke.run(
        ["--live"],
        keys={"twelvedata": "k1", "eodhd": ""},
        transport=ReplayProviderTransport(PROVIDERS / "sec_edgar" / "run-ok"),
        adapters={},
        today=FEEDS_DAY,
        out=out.append,
        err=lambda text: None,
        nasdaq=nasdaq_step,  # type: ignore[arg-type]
        finnhub_key="",
        finnhub=finnhub_step,  # type: ignore[arg-type]
    )

    assert code == 0
    assert "Finnhub skipped: no key set" in "\n".join(out)
    assert finnhub_transport.received == ()


def test_the_finnhub_step_asks_for_three_periods_and_prints_status_counts_and_times() -> (
    None
):
    code, text, _, (_, finnhub_transport) = run_feeds()

    assert code == 0
    block = text.split("#### finnhub")[1]
    assert "- US listing, 30 days: status 200, 2 items" in block
    assert (
        "- Copenhagen listing, 30 days: status 403, plan_not_covered, 0 items" in block
    )
    assert "- US listing, 400 days: status 200, 2 items" in block
    assert "Times: 2026-02-02T" in block  # how far back an answer goes
    assert [dict(r.parameters)["from"] for r in finnhub_transport.received] == [  # type: ignore[attr-defined]
        "2026-11-18",
        "2026-11-18",
        "2025-11-13",
    ]
    assert [dict(r.parameters)["symbol"] for r in finnhub_transport.received] == [  # type: ignore[attr-defined]
        "KO",
        "NOVO-B.CO",
        "KO",
    ]


def test_no_printed_block_holds_the_key_an_address_a_headline_or_a_summary() -> None:
    _, text, errors, (nasdaq_transport, finnhub_transport) = run_feeds()

    assert_no_secret(text + "\n".join(errors), [FINNHUB_KEY])
    for private in (
        "news.example.test",
        "Made-up headline",
        "A made-up summary",
        "https://",
        "token",
    ):
        assert private not in text
    for request in (*nasdaq_transport.received, *finnhub_transport.received):  # type: ignore[attr-defined]
        assert FINNHUB_KEY not in repr(request)


def test_the_listings_of_the_finnhub_step_are_fixed_public_ones_not_settings() -> None:
    assert (smoke.FINNHUB_US.market, smoke.FINNHUB_US.ticker) == ("XNYS", "KO")
    assert smoke.FINNHUB_COPENHAGEN.market == "XCSE"
    assert smoke.FINNHUB_US.name is None and smoke.FINNHUB_COPENHAGEN.name is None
    assert smoke.FINNHUB_KEY_SETTING == "AIR_PROVIDERS__FINNHUB_API_KEY"


def test_pytest_never_runs_the_live_path() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "def main()" in source
    # The live transport is built only inside `main`, which no test calls
    assert source.count("HttpProviderTransport(providers)") == 1
    assert source.index("HttpProviderTransport(providers)") > source.index("def main()")


# Spec 028: the Massive check


class Pauses:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.seconds.append(seconds)


def massive_answers(request: ProviderRequest) -> Response:
    if request.path == "/v3/reference/tickers":
        market = "ARCX" if request.parameters["cusip"] == "78462F103" else "XNYS"
        return ok(
            '{"status":"OK","results":[{"ticker":"SYN","primary_exchange":"'
            + market
            + '","currency_name":"usd"}]}'
        )
    if request.path == "/v3/reference/splits":
        return ok(
            '{"status":"OK","results":[{"execution_date":"2020-08-31",'
            '"split_from":1,"split_to":4}]}'
        )
    return ok(
        '{"status":"OK","results":[{"t":1765929600000,"c":10.5,"h":11,"l":10,"v":100}]}'
    )


def test_massive_needs_live_and_a_key_and_sends_nothing() -> None:
    errors: list[str] = []
    transport = FakeTransport(massive_answers)

    no_live = smoke.run(
        ["--provider", "massive"], keys={}, transport=transport, err=errors.append
    )
    no_key = smoke.run(
        ["--live", "--provider", "massive"],
        keys={},
        transport=transport,
        err=errors.append,
        massive_key=" ",
    )

    assert (no_live, no_key) == (2, 2)
    assert "--live" in errors[0]
    assert "AIR_PROVIDERS__MASSIVE_API_KEY" in errors[1]
    assert transport.sent == []


def test_massive_check_pauses_between_calls_and_prints_fields() -> None:
    pauses = Pauses()
    calls = smoke.check_massive(
        smoke_massive(), FakeTransport(massive_answers), TODAY, pauses
    )

    assert len(calls) == 5
    assert pauses.seconds == [12.0] * 4  # 5 calls a minute
    assert all(each.ok for each in calls)
    text = smoke.massive_markdown(calls, TODAY)
    assert "KO CUSIP lookup: status 200, one listing" in text
    assert "high and low present, volume present" in text
    assert "split list: status 200, parsed, 1 events" in text


def test_a_massive_parse_failure_exits_non_zero_and_prints_no_key() -> None:
    out: list[str] = []
    adapter = smoke_massive()

    code = smoke.run(
        ["--live", "--provider", "massive"],
        keys={},
        transport=FakeTransport([ok("{not json")] * 5),
        today=TODAY,
        out=out.append,
        massive_key="secret-key",
        massive=lambda transport, day: smoke.check_massive(
            adapter, transport, day, Pauses()
        ),
    )

    assert code == 1
    assert "secret-key" not in out[0]


def smoke_massive():  # type: ignore[no-untyped-def]
    from agentic_investment_research.infrastructure.market_data.massive import (
        MassivePrices,
    )

    return MassivePrices(settings())


class Reached(Exception):
    """Raised by the stand-in for `load_settings`: `main` got past its early return."""


@pytest.mark.parametrize(
    "arguments",
    [["--provider", "massive"], ["--provider=massive"]],
    ids=["two words", "with equals"],
)
def test_main_takes_the_massive_check_in_both_forms_of_the_option(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    from agentic_investment_research.interfaces import composition

    def stop() -> None:
        raise Reached

    monkeypatch.setenv(smoke.MASSIVE_KEY_SETTING, "synthetic-key")
    monkeypatch.setattr("sys.argv", ["smoke_providers", "--live", *arguments])
    monkeypatch.setattr(composition, "load_settings", stop)

    with pytest.raises(Reached):
        smoke.main()


def test_the_settings_use_the_one_name_of_the_holdings_export() -> None:
    from agentic_investment_research.application.settings import settings_models
    from agentic_investment_research.domain.market import price_routing

    assert settings_models.HOLDINGS_EXPORT is price_routing.HOLDINGS_EXPORT
    assert not hasattr(settings_models, "_HOLDINGS_EXPORT")
