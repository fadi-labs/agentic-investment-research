"""`import` runs the market data update after resolution, under its lock (spec 012, US8).

The demo portfolio is made up. Providers answer from recordings, and nothing sleeps.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from agentic_investment_research.application.market.market_data import HOLDINGS_EXPORT
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    RateLimit,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.application.update.importing import (
    AsOfAnswer,
    ImportSummary,
)
from agentic_investment_research.domain.portfolio.portfolio import AsOfSource
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.market_data import (
    PostgresMarketDataStore,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from agentic_investment_research.interfaces import composition
from tests.integration.demo_support import (
    DEMO,
    NORDNET_AS_OF,
    export_only_xetra,  # noqa: F401  (a fixture)
    give,
    loaded,  # noqa: F401  (a fixture of the demo tests)
)
from tests.support.market_data_contract import PROVIDERS
from tests.support.market_data_fakes import FakeTransport, RecordingSleeper

# A Friday: the recordings of the demo have the close of Thursday 2026-10-01
NOW = datetime(2026, 10, 2, 9, tzinfo=UTC)
DEMO_FILES = (
    DEMO / "nordnet/transactions-2026-h1.csv",
    DEMO / "nordnet/transactions-2026-q2-q3.csv",
    DEMO / "nordnet/holdings.csv",
)


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Made-up API keys: the replays check none, but a provider without one is skipped."""
    monkeypatch.setenv("AIR_PROVIDERS__EODHD_API_KEY", "made-up-eodhd-key")
    monkeypatch.setenv("AIR_PROVIDERS__MASSIVE_API_KEY", "made-up-massive-key")


def confirm(name: str, file_date: date) -> AsOfAnswer:
    return AsOfAnswer(NORDNET_AS_OF, AsOfSource.USER)


def replayed() -> ReplayProviderTransport:
    return ReplayProviderTransport(PROVIDERS / "demo")


def import_demo(
    loaded_settings: LoadedSettings[Settings],
    transport: Any = None,
    sleeper: RecordingSleeper | None = None,
    waits: list[tuple[str, int]] | None = None,
) -> ImportSummary:
    return composition.run_update(
        loaded_settings,
        confirm,
        FrozenClock(NOW),
        transport=transport or replayed(),
        sleeper=sleeper or RecordingSleeper(),
        on_wait=None if waits is None else lambda p, s: waits.append((p, s)),
    )


@pytest.mark.usefixtures("export_only_xetra")
def test_import_fetches_the_demo_prices_and_rates_from_the_recordings(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # US8-AS1
    give(root, *DEMO_FILES)
    transport = replayed()

    summary = import_demo(loaded, transport)

    assert summary.market_data_failed is False
    found = summary.market_data
    assert found is not None
    assert found.sources["frankfurter"].fetched == 2
    # The Nordnet holdings and two candidates: nine provider-routed synthetic symbols,
    # eight in Copenhagen (EODHD) and the US one at Massive (spec 028). Nothing is
    # routed to Twelve Data (US7-AS3).
    assert found.sources["eodhd"].fetched == 8
    assert found.sources["massive"].fetched == 1
    assert "twelvedata" not in found.sources
    # The Xetra ETF has no provider by default, so its holdings price is used
    assert found.sources[HOLDINGS_EXPORT].fetched >= 1
    assert not found.needs_attention
    store = PostgresMarketDataStore(loaded.settings.database)
    prices = {
        t.isin: store.current_prices({t.instrument_id: "eodhd"}).get(t.instrument_id)
        for t in store.target_inputs()
    }
    shipping = prices["DK0000000118"]
    assert shipping is not None
    assert (shipping.close, shipping.as_of, shipping.currency) == (
        Decimal("560.00"),
        date(2026, 10, 1),
        "DKK",
    )
    # Nothing but made-up symbols, ISINs and currencies left the process
    for request in transport.received:
        assert set(request.parameters) <= {
            "symbol",
            "mic_code",
            "exchange",
            "interval",
            "outputsize",
            "adjust",
            "fmt",
            "order",
            "from",
            "base",
            "symbols",
            "adjusted",  # Massive: raw bars
            "sort",
            "limit",
            "ticker",
        }


def test_import_with_an_empty_folder_still_updates_market_data(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # REQ-024: the update also runs when no file was imported
    give(root, *DEMO_FILES)
    import_demo(loaded)
    (root / "data/imports").mkdir(parents=True, exist_ok=True)

    summary = import_demo(loaded)

    assert summary.outcomes == ()
    assert summary.market_data is not None
    assert summary.market_data.sources["frankfurter"].unchanged == 2


def test_a_second_import_sends_nothing_and_stores_nothing(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # SC-005 through the whole command
    give(root, *DEMO_FILES)
    import_demo(loaded)
    counted = PostgresMarketDataStore(loaded.settings.database)
    before = len(counted.current_prices({}))
    transport = replayed()

    summary = import_demo(loaded, transport)

    assert len(transport.received) == 0
    assert summary.market_data is not None
    assert all(each.fetched == 0 for each in summary.market_data.sources.values())
    assert len(counted.current_prices({})) == before


def test_a_failing_provider_is_reported_and_does_not_fail_the_import(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # US6-AS8: the exit code is the files' alone
    give(root, *DEMO_FILES)

    def answers(request: ProviderRequest) -> Response:
        if request.provider == "eodhd":
            return Response(500, {}, "")
        return replayed().send(request)

    summary = import_demo(loaded, FakeTransport(answers))

    assert summary.succeeded
    assert summary.market_data is not None
    assert summary.market_data.sources["eodhd"].failed == 5
    assert summary.market_data.sources["eodhd"].not_fetched
    assert summary.market_data.needs_attention


def test_an_update_that_raises_is_caught_and_logged_by_type_only(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    give(root, *DEMO_FILES)

    class Broken:
        def send(self, request: ProviderRequest) -> Response:
            raise RuntimeError("secret-looking text 9182736455")

    summary = import_demo(loaded, Broken())

    assert summary.succeeded  # the files are as they were
    # The failures of single requests are outcomes, so only a failure of the whole
    # update is `market_data_failed`: a RuntimeError is one
    assert summary.market_data_failed is True
    # Logged by type and place only: the message of a record holds no text of the error
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert errors
    assert all("9182736455" not in r.getMessage() for r in errors)
    assert errors[0].exc_info is not None
    assert errors[0].exc_info[1].__traceback__ is None  # type and place, no frames


def test_the_wait_for_a_minute_limit_is_reported(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    give(root, *DEMO_FILES)
    waits: list[tuple[str, int]] = []
    sleeper = RecordingSleeper()
    settings = loaded.settings
    providers = settings.providers.model_copy(
        update={
            "frankfurter": settings.providers.frankfurter.model_copy(
                update={"rate_limit": RateLimit(requests=1, per="minute")}
            )
        }
    )
    tight = LoadedSettings(
        settings=settings.model_copy(update={"providers": providers}),
        **{k: v for k, v in vars(loaded).items() if k != "settings"},
    )

    import_demo(tight, sleeper=sleeper, waits=waits)

    assert [p for p, _ in waits] == ["frankfurter"]
    assert len(sleeper.waits) == 1


@pytest.mark.usefixtures("export_only_xetra")
def test_import_then_status_show_the_histories_and_the_indicators(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
) -> None:
    # Provider records hold one or four bars; the added policy histories remain limited.
    give(root, *DEMO_FILES)

    summary = import_demo(loaded)

    found = summary.market_data
    assert found is not None
    assert summary.market_data_failed is False
    assert found.history["eodhd"].backfilled == 8
    assert found.history["eodhd"].split_lists == 8
    assert found.history["massive"].backfilled == 1
    assert found.history["massive"].split_lists == 1
    # 14 values for each of the 9 histories: one bar is too few for every one of them.
    assert found.indicators["eodhd"].computed == 0
    assert found.indicators["eodhd"].unavailable == 112
    assert found.indicators["massive"].computed == 0
    assert found.indicators["massive"].unavailable == 14
    assert found.history_failed is False
    assert found.indicators_failed is False

    report = composition.read_status(loaded, FrozenClock(NOW))

    assert report.price_history is not None
    rows = {row.source: [] for row in report.price_history.rows}
    for row in report.price_history.rows:
        rows[row.source].append(row)
    assert {row.state.value for row in rows["eodhd"]} == {"limited"}
    assert sorted(row.sessions for row in rows["eodhd"]) == [1] * 4 + [4] * 4
    assert {row.state.value for row in rows["massive"]} == {"limited"}
    assert [row.sessions for row in rows["massive"]] == [1]
    assert {row.state.value for row in rows[HOLDINGS_EXPORT]} == {"no_source"}
    assert all(row.ok + row.unavailable == 14 for row in report.price_history.rows)


@pytest.mark.usefixtures("export_only_xetra")
def test_a_failing_history_step_is_reported_and_does_not_fail_the_import(
    root: Path,
    loaded: LoadedSettings[Settings],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # REQ-017: the prices stay stored, the exit code is as it was
    give(root, *DEMO_FILES)

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("secret-looking text 5647382910")

    monkeypatch.setattr(
        "agentic_investment_research.application.market.price_history.finish_histories",
        broken,
    )
    monkeypatch.setattr(
        "agentic_investment_research.application.market.price_history."
        "compute_and_store_indicators",
        broken,
    )

    summary = import_demo(loaded)

    assert summary.succeeded
    assert summary.market_data_failed is False
    found = summary.market_data
    assert found is not None
    assert found.history_failed is True
    assert found.indicators_failed is True
    assert found.sources["eodhd"].fetched == 8  # the prices were stored
    assert found.sources["massive"].fetched == 1
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 2
    assert all("5647382910" not in r.getMessage() for r in errors)
    assert all(r.exc_info and r.exc_info[1].__traceback__ is None for r in errors)
