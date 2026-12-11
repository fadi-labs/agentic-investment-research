"""The live smoke script, without any network (spec 012, US9-AS1, US9-AS2, REQ-028)."""

import importlib.util
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.infrastructure.market_data.eodhd import EodhdPrices
from agentic_investment_research.infrastructure.market_data.twelvedata import (
    TwelveDataPrices,
)
from tests.market_data_contract import settings
from tests.market_data_fakes import FakeTransport, ok

SCRIPT = Path(__file__).parents[2] / "scripts/smoke_providers.py"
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
        if request.parameters.get("outputsize") == "5000":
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
