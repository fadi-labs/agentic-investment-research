"""What the announcements and news updates say about themselves, and what they keep out of
every message (spec 025, T017, REQ-019, REQ-025, SC-008). Every name and number is made
up."""

import logging
from datetime import date
from typing import Any

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from pydantic import SecretStr

from agentic_investment_research.application.evidence.feeds import (
    FeedConfig,
    FeedInstrument,
)
from agentic_investment_research.application.log_fields import (
    COUNT_FIELDS,
    Event,
    safe_fields,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    TransportFailed,
)
from agentic_investment_research.infrastructure.feeds.finnhub import FinnhubNews
from agentic_investment_research.infrastructure.feeds.nasdaq_nordic_rss import (
    NasdaqNordicRss,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from tests.support.feeds_fakes import (
    FeedsOverTheWire,
    build_announcements,
    build_news,
    feed_config,
)
from tests.support.market_data_contract import PROVIDERS, settings
from tests.support.secrets import FAKE_SECRETS, assert_no_secret

KEY = FAKE_SECRETS["AIR_PROVIDERS__FINNHUB_API_KEY"]
NASDAQ, FINNHUB = "nasdaq_nordic_rss", "finnhub"
DAIRY = FeedInstrument(1, "XCSE", None, "Synthetic Dairy A/S")
TECH = FeedInstrument(2, "XNAS", "SYNU", "Synthetic Tech Inc.")
SEEN = (
    "SYNU",  # a ticker
    "Synthetic Dairy",  # an instrument name
    "Synthetic Tech",
    "raises its outlook",  # a headline
    "A made-up summary",  # a text marker
    "view.news.eu.nasdaq.com",  # an address
    "news.example.test",
    "finnhub.io",
    "/company-news",
)
NEW_COUNTS = (
    "stored",
    "unmatched",
    "ambiguous",
    "other_market",
    "malformed",
    "changed_upstream",
    "gaps",
)


@pytest.fixture
def records() -> Any:
    found: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = found.append  # type: ignore[method-assign]
    logger = logging.getLogger()
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    yield found
    logger.removeHandler(handler)
    logger.setLevel(previous)


def logged(records: list[logging.LogRecord]) -> str:
    return "\n".join(
        f"{r.getMessage()} {sorted(r.__dict__.items(), key=str)}"
        for r in records
        if r.name.startswith("agentic_investment_research")
    )


def announcements_over(scenario: str, wire: bool = False) -> Any:
    replay = ReplayProviderTransport(PROVIDERS / NASDAQ / scenario)
    return build_announcements(
        FeedsOverTheWire(replay) if wire else replay,
        providers={NASDAQ: NasdaqNordicRss(settings())},
        announcements=NASDAQ,
    )


def news_over(scenario: str, key: str | None = KEY) -> Any:
    wire = FeedsOverTheWire(
        ReplayProviderTransport(PROVIDERS / FINNHUB / scenario), key
    )
    return build_news(
        wire,
        providers={FINNHUB: FinnhubNews(settings())},
        config=feed_config(news=FINNHUB),
    )


# The events and their fields


def test_both_events_are_known_and_their_fields_are_counts_only() -> None:
    for event in ("announcements_update", "news_update"):
        assert event in Event.__args__  # type: ignore[attr-defined]
    for name in NEW_COUNTS:
        assert name in COUNT_FIELDS
    kept = safe_fields(
        {"event": "news_update", "stored": 3, "gaps": 1, "failed": 0, "ambiguous": "x"},
        {"event", "stored", "gaps", "failed", "ambiguous"},
    )
    assert kept == {"event": "news_update", "stored": 3, "gaps": 1, "failed": 0}


def test_a_count_that_is_not_a_plain_whole_number_is_left_out() -> None:
    values = {name: "Synthetic Dairy A/S" for name in NEW_COUNTS}

    assert safe_fields(values, set(NEW_COUNTS)) == {}
    assert (
        safe_fields({"stored": -1, "gaps": 10**9, "malformed": True}, set(NEW_COUNTS))
        == {}
    )


def test_the_feed_reasons_are_accepted_as_reasons_and_free_text_is_not() -> None:
    allowed = {"reason"}

    assert safe_fields({"reason": "plan_not_covered"}, allowed) == {
        "reason": "plan_not_covered"
    }
    assert safe_fields({"reason": "market_not_served"}, allowed) == {
        "reason": "market_not_served"
    }
    assert safe_fields({"reason": "Synthetic Dairy A/S"}, allowed) == {}


def test_one_announcements_event_is_logged_per_run_with_the_counts(
    records: Any,
) -> None:
    built = announcements_over("notices-ok")

    built.update.run([DAIRY])

    events = [r for r in records if r.getMessage() == "announcements_update"]
    assert len(events) == 1
    found = events[0].__dict__
    assert found["stored"] == 1
    for name in ("unchanged", "unmatched", "ambiguous", "other_market", "malformed"):
        assert isinstance(found[name], int)
    assert found["changed_upstream"] == 0
    assert found["gaps"] == 2  # both feeds start inside the period
    assert (found["failed"], found["not_fetched"]) == (0, 0)
    assert {name for name in found if name in COUNT_FIELDS} >= set(NEW_COUNTS)


def test_one_news_event_is_logged_per_run_with_the_counts(records: Any) -> None:
    built = news_over("news-ok")

    built.update.run([TECH])

    events = [r for r in records if r.getMessage() == "news_update"]
    assert len(events) == 1
    found = events[0].__dict__
    assert (found["stored"], found["unchanged"], found["malformed"]) == (3, 0, 0)
    assert (found["changed_upstream"], found["gaps"]) == (0, 0)
    assert (found["failed"], found["not_fetched"]) == (0, 0)


def test_a_failed_and_a_not_fetched_instrument_are_counted_not_named(
    records: Any,
) -> None:
    built = news_over("news-unauthorised-401")

    built.update.run([TECH, FeedInstrument(3, "XCSE", "SYND", "Synthetic Dairy A/S")])

    (event,) = [r for r in records if r.getMessage() == "news_update"]
    assert (event.__dict__["failed"], event.__dict__["not_fetched"]) == (1, 1)


# Nothing private anywhere


def test_nothing_private_is_in_the_logs_the_results_or_the_attempts_of_either_run(
    records: Any,
) -> None:
    notices = announcements_over("notices-ok", wire=True)
    stories = news_over("news-ok")

    result = notices.update.run([DAIRY])
    results = stories.update.run([TECH])

    everything = "\n".join(
        [logged(records), repr(result), repr(results), repr(notices.store.attempts)]
        + [repr(stories.store.attempts)]
    )
    assert "announcements_update" in everything and "news_update" in everything
    for private in SEEN:
        assert private not in everything, private
    assert_no_secret(everything, [KEY])


def test_the_key_is_sent_as_the_token_of_the_news_request_and_is_nowhere_else(
    records: Any,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    caplog.set_level(logging.DEBUG)
    built = news_over("news-ok")

    results = built.update.run([TECH])

    (sent,) = built.transport.requests
    assert dict(sent.url.params)["token"] == KEY  # where it must be
    spans = [
        repr((span.name, dict(span.attributes or {})))
        for span in exporter.get_finished_spans()
    ]
    everything = "\n".join(
        [
            repr(results),
            repr(built.store.items),
            repr(built.store.attempts),
            repr(built.update._config),  # noqa: SLF001 - what the use case holds
            repr(built.transport.transport.__dict__.get("_client")),
            logged(records),
            *[repr(vars(r)) for r in caplog.records],
            *spans,
        ]
    )
    assert_no_secret(everything, [KEY])
    assert all(KEY not in item.url for item in built.store.items.values())


def test_a_transport_error_that_holds_the_address_names_no_key_in_the_result_log_or_error(
    records: Any,
) -> None:
    wire = FeedsOverTheWire(
        ReplayProviderTransport(PROVIDERS / FINNHUB / "news-ok"), KEY
    )

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    wire.transport._client = httpx.Client(  # noqa: SLF001 - swap the wire only
        transport=httpx.MockTransport(broken), follow_redirects=False
    )
    built = build_news(
        wire.transport,
        providers={FINNHUB: FinnhubNews(settings())},
        config=feed_config(news=FINNHUB),
    )

    results = built.update.run([TECH])

    assert [r.state.value for r in results] == ["failed"]
    with pytest.raises(TransportFailed) as error:
        wire.transport.send(ProviderRequest(FINNHUB, "GET", "/company-news"))
    assert_no_secret(str(error.value) + repr(error.value), [KEY])
    assert error.value.__cause__ is None
    assert_no_secret(
        "\n".join([repr(results), repr(built.store.attempts), logged(records)]), [KEY]
    )


def test_the_config_of_the_use_case_built_from_settings_holds_no_key(
    documented: dict[str, dict[str, Any]],
) -> None:
    from tests.unit.interfaces.test_composition import loaded

    value = loaded(documented, "dev")
    with_key = value.settings.providers.model_copy(
        update={"finnhub_api_key": SecretStr(KEY)}
    )
    settings_with_key = value.settings.model_copy(update={"providers": with_key})

    config = FeedConfig.from_settings(settings_with_key)

    assert config.rules["finnhub"].has_key is True
    assert_no_secret(repr(config), [KEY])
    assert_no_secret(repr(with_key), [KEY])  # masked wherever it is shown


def test_an_error_of_a_bad_period_names_no_private_value() -> None:
    built = news_over("news-ok")

    with pytest.raises(ValueError) as failure:
        built.update.run([TECH], date(2026, 12, 18), date(2026, 12, 4))

    assert_no_secret(str(failure.value), [KEY])
    for private in SEEN:
        assert private not in str(failure.value)
