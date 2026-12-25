"""The announcements and news ports are market-neutral (spec 025, REQ-001)."""

import re
from datetime import UTC, datetime
from pathlib import Path

from agentic_investment_research.application.evidence.feeds import (
    ANNOUNCEMENT_REGIONS,
    FeedConfig,
    FeedInstrument,
    FeedSender,
    SendState,
    announcement_region_of,
    failure_state,
    news_region_of,
    record_attempt,
)
from agentic_investment_research.application.evidence.filings import (
    FILINGS_REGIONS,
    region_of,
)
from agentic_investment_research.application.settings.settings_models import (
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.evidence.feeds import FeedItem, FeedReason
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.feeds_fakes import FakeFeedStore, FakeNewsProvider
from tests.support.market_data_fakes import FakeBudget, RecordingSleeper

APPLICATION = Path("src/agentic_investment_research/application")


def test_announcements_have_one_region_and_it_is_copenhagen() -> None:
    assert dict(ANNOUNCEMENT_REGIONS) == {"XCSE": "dk"}
    assert announcement_region_of("XCSE") == "dk"
    assert announcement_region_of("XNAS") is None


def test_news_markets_come_from_the_region_table_of_filings() -> None:
    for market in FILINGS_REGIONS:
        assert news_region_of(market) == region_of(market) == "us"
    assert news_region_of("XCSE") is None


def test_no_provider_or_feed_word_is_in_the_application_layer() -> None:
    words = re.compile(r"\b(?:nasdaq|finnhub|rss|guid|pubdate)", re.IGNORECASE)
    found = {
        f"{path.name}: {word}"
        for path in APPLICATION.glob("*.py")
        for word in words.findall(path.read_text(encoding="utf-8"))
        # Spec 025 only: the other modules name the providers of earlier specs
        if path.name in {"feeds.py", "announcements_update.py", "news_update.py"}
    }

    assert found == set()


def test_the_feed_modules_import_no_http_library() -> None:
    for name in ("feeds.py", "announcements_update.py", "news_update.py"):
        path = APPLICATION / name
        if path.exists():
            assert "httpx" not in path.read_text(encoding="utf-8"), name


def test_a_rate_limit_is_a_skip_and_any_other_reason_a_failure() -> None:
    assert failure_state(Reason.RATE_LIMIT) == (
        FetchState.NOT_FETCHED,
        Reason.RATE_LIMIT,
    )
    assert failure_state(Reason.TIMEOUT) == (FetchState.FAILED, Reason.TIMEOUT)
    assert failure_state(FeedReason.PLAN_NOT_COVERED) == (
        FetchState.FAILED,
        FeedReason.PLAN_NOT_COVERED,
    )
    assert failure_state(None) == (FetchState.FAILED, Reason.INVALID_RESPONSE)


NOW = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)


def test_an_attempt_sets_the_time_of_the_answer_only_when_it_answered() -> None:
    store = FakeFeedStore()

    for state in FetchState:
        record_attempt(store, subject="news:1", source="fake", at=NOW, state=state)

    answered = {a.state: a.retrieved_at for a in store.attempts}
    assert answered == {
        FetchState.FETCHED: NOW,
        FetchState.UNCHANGED: NOW,
        FetchState.FAILED: None,
        FetchState.NOT_FETCHED: None,
    }
    assert all(a.subject == "news:1" for a in store.attempts)


def test_the_sender_caps_the_answer_and_blocks_the_rest_after_a_429(
    documented: dict[str, dict[str, object]],
) -> None:
    settings = Settings.model_validate(
        {
            **documented,
            "evidence": {**documented["evidence"], "feed_max_response_bytes": 777},
        }
    )
    config = FeedConfig.from_settings(settings)
    seen: list[ProviderRequest] = []

    class Transport:
        def __init__(self) -> None:
            self.status = 200

        def send(self, request: ProviderRequest) -> Response:
            seen.append(request)
            return Response(self.status, {}, "")

    transport = Transport()
    clock = FrozenClock(NOW)
    sender = FeedSender(
        transport=transport,
        budget=FakeBudget(),
        sleeper=RecordingSleeper(clock),
        clock=clock,
        config=config,
    )
    state = SendState()

    first = sender.send(state, ProviderRequest("finnhub", "GET", "/a"), "finnhub")
    transport.status = 429
    second = sender.send(state, ProviderRequest("finnhub", "GET", "/b"), "finnhub")
    third = sender.send(state, ProviderRequest("finnhub", "GET", "/c"), "finnhub")

    assert first is not None and first.response is not None
    assert second is not None and second.reason is Reason.RATE_LIMIT
    assert third is None  # nothing is sent once a limit was reached
    assert [r.path for r in seen] == ["/a", "/b"]
    assert {r.max_bytes for r in seen} == {777}
    assert state.blocked


def test_the_config_reads_the_settings_as_values(
    documented: dict[str, dict[str, object]],
) -> None:
    settings = Settings.model_validate(
        {
            **documented,
            "evidence": {
                **documented["evidence"],
                "enabled_providers": ["finnhub"],
            },
            "providers": {**documented["providers"], "finnhub_api_key": "FakeKeyQz"},
        }
    )

    config = FeedConfig.from_settings(settings)

    assert config.announcements == {"dk": "nasdaq_nordic_rss"}
    assert config.news == "finnhub"
    assert config.enabled == {"finnhub"}
    assert config.rules["finnhub"].has_key is True
    assert config.rules["nasdaq_nordic_rss"].has_key is True  # it needs none
    assert config.limits.text_limit_chars == 200000
    assert config.limits.title_limit_chars == 300
    assert config.limits.max_response_bytes == 1048576
    assert config.lookback_days == 14
    assert (
        FeedConfig.from_settings(Settings.model_validate(documented))
        .rules["finnhub"]
        .has_key
        is False
    )


def test_an_instrument_holds_no_quantity_value_or_account() -> None:
    assert set(FeedInstrument.__dataclass_fields__) == {
        "id",
        "market",
        "ticker",
        "name",
    }


def test_a_fake_news_provider_answers_the_port() -> None:
    provider = FakeNewsProvider()

    assert provider.descriptor.regions == {"us"}
    assert provider.covers(FeedInstrument(1, "XNAS", "SYNT", "Synthetic")) is None


def test_an_item_with_no_text_is_evidence_with_the_reason_text_unavailable() -> None:
    from agentic_investment_research.application.evidence.feeds import evidence_item
    from agentic_investment_research.domain.evidence.filings import FilingsReason
    from tests.support.feeds_fakes import feed_item

    base = feed_item("n1", "A headline")
    bare = FeedItem(
        **{
            **base.__dict__,
            "text": None,
            "truncated": None,
            "original_size": None,
        }
    )

    record = evidence_item("news", 4, "finnhub", bare, NOW)

    assert (record.text, record.text_reason) == (None, FilingsReason.TEXT_UNAVAILABLE)
    assert (record.truncated, record.original_size) == (None, None)
    assert record.kind == "news"
    assert record.retrieved_at == NOW
    assert record.published_at == base.published_at
    assert evidence_item("news", 4, "finnhub", base, NOW).text_reason is None


def test_a_time_that_is_missing_is_never_the_time_of_the_retrieval() -> None:
    from agentic_investment_research.application.evidence.feeds import evidence_item
    from tests.support.feeds_fakes import feed_item

    record = evidence_item("announcement", 1, "x", feed_item("n2", "T", None), NOW)

    assert record.published_at is None
    assert record.published_reason is FeedReason.NO_PUBLICATION_TIME
