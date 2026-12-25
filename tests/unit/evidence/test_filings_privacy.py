"""What a filings update says about itself, and what it keeps out of every message
(spec 024, T017, REQ-019, SC-008). Every name and number below is made up."""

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

from agentic_investment_research.application.evidence.filings import FilingsConfig
from agentic_investment_research.application.log_fields import (
    COUNT_FIELDS,
    Event,
    safe_fields,
)
from agentic_investment_research.application.settings.settings_models import (
    ProvidersSettings,
)
from agentic_investment_research.application.transport import TransportFailed
from tests.support.filings_fakes import FakeFilingsStore, OverTheWire, build
from tests.support.secrets import FAKE_SECRETS, assert_no_secret
from tests.unit.evidence.test_filings_update import FIRST, LAST, US, replay

CONTACT = FAKE_SECRETS["AIR_PROVIDERS__SEC_EDGAR_CONTACT"]
SEEN = (
    "NWND",  # the ticker
    "Northwind Synthetic Corp",  # the company name
    "1234567",  # the company number
    "0001234567-26-000010",  # a filing number
    "Synthetic filing",  # the filing text
    "sec.gov",  # an address
    "/submissions/",
    "company_tickers",
)


def test_the_event_is_a_known_one_with_counts_only() -> None:
    event: Event = "filings_update"

    assert event in Event.__args__  # type: ignore[attr-defined]
    for name in ("companies_matched", "filings_stored", "filings_unchanged"):
        assert name in COUNT_FIELDS
    kept = safe_fields(
        {"event": event, "companies_matched": 2, "filings_stored": 3, "failed": 0},
        {"event", "companies_matched", "filings_stored", "failed"},
    )
    assert kept["companies_matched"] == 2
    assert kept["filings_stored"] == 3


def test_one_event_is_logged_for_a_run_with_the_counts() -> None:
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logger = logging.getLogger("agentic_investment_research")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        built = build(replay("run-ok"))
        built.update.run([US], date(2026, 1, 1), LAST)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)

    events = [r for r in records if r.getMessage() == "filings_update"]
    assert len(events) == 1
    found = events[0].__dict__
    assert found["companies_matched"] == 1
    assert found["filings_stored"] == 6
    assert found["filings_unchanged"] == 0
    assert found["failed"] == 0
    assert found["not_fetched"] == 0


def test_nothing_private_is_in_the_logs_the_results_or_the_config() -> None:
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logger = logging.getLogger()
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        built = build(replay("run-ok"))
        results = built.update.run([US], date(2026, 1, 1), LAST)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)

    logged = "\n".join(
        f"{r.getMessage()} {sorted(r.__dict__.items(), key=str)}"
        for r in records
        if r.name.startswith("agentic_investment_research")
    )
    assert "filings_update" in logged
    for private in SEEN:
        assert private not in logged
    assert_no_secret(logged, [CONTACT])
    for result in results:
        assert_no_secret(repr(result), [CONTACT])
        assert "Synthetic filing" not in repr(result)


def test_the_contact_is_not_in_the_config_of_the_use_case() -> None:
    config: FilingsConfig = build().update._config  # noqa: SLF001 - what is held
    assert_no_secret(repr(config), [CONTACT])


def test_an_error_names_no_private_value() -> None:
    built = build(replay("run-ok"))

    with pytest.raises(ValueError) as failure:
        built.update.run([US], LAST, FIRST)

    assert_no_secret(str(failure.value), [CONTACT])
    for private in SEEN:
        assert private not in str(failure.value)


# The contact, followed through a run on the real transport (T017, REQ-016, SC-006)


@pytest.fixture
def providers(documented: dict[str, dict[str, Any]]) -> ProvidersSettings:
    return ProvidersSettings.model_validate(
        {**documented["providers"], "sec_edgar_contact": CONTACT}
    )


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    return exporter


def held(store: FakeFilingsStore) -> str:
    """Every table row of the store, as text."""
    return repr(vars(store))


def shown(caplog: pytest.LogCaptureFixture, spans: InMemorySpanExporter) -> list[str]:
    """Every log record and trace attribute that was captured, as text."""
    found = []
    for record in caplog.records:
        found += [record.getMessage(), repr(vars(record))]
    for span in spans.get_finished_spans():
        found += [span.name, repr(dict(span.attributes or {}))]
    return found


def test_the_contact_goes_in_the_user_agent_of_every_request_and_in_nothing_else(
    providers: ProvidersSettings,
    caplog: pytest.LogCaptureFixture,
    spans: InMemorySpanExporter,
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    wire = OverTheWire(replay("run-ok"), providers)
    built = build(wire)

    results = built.update.run([US], date(2026, 1, 1), LAST)

    # The run is real: figures and filings were stored from the replay
    assert len(built.store.items) == 6 and built.store.rows
    # Where it must be: every request of the SEC carries it
    assert len(wire.requests) > 6
    for request in wire.requests:
        assert CONTACT in request.headers["user-agent"]
        assert CONTACT not in str(request.url)
        assert request.content == b""
    # Where it must not be
    everything = [
        repr(results),
        held(built.store),
        repr(built.update._config),  # noqa: SLF001 - what the use case holds
        repr(wire.transport.__dict__.get("_client")),
        *shown(caplog, spans),
    ]
    assert_no_secret("\n".join(everything), [CONTACT])


def test_the_config_of_the_use_case_built_from_settings_holds_no_contact(
    documented: dict[str, dict[str, Any]],
) -> None:
    from agentic_investment_research.application.evidence.filings import FilingsConfig
    from tests.unit.interfaces.test_composition import loaded

    value = loaded(documented, "dev")
    with_contact = value.settings.providers.model_copy(
        update={"sec_edgar_contact": SecretStr(CONTACT)}
    )
    settings = value.settings.model_copy(update={"providers": with_contact})

    config = FilingsConfig.from_settings(settings)

    assert config.contacts == {"sec_edgar"}
    assert_no_secret(repr(config), [CONTACT])
    assert_no_secret(repr(with_contact), [CONTACT])  # masked wherever it is shown


def test_a_failure_of_the_transport_names_no_contact_in_the_result_log_or_error(
    providers: ProvidersSettings,
    caplog: pytest.LogCaptureFixture,
    spans: InMemorySpanExporter,
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)

    def broken(request: httpx.Request) -> httpx.Response:
        # A library error whose text holds the headers, as some do
        raise httpx.ConnectError(f"cannot reach {request.headers['user-agent']}")

    wire = OverTheWire(replay("run-ok"), providers)
    wire.transport._client = httpx.Client(  # noqa: SLF001 - swap the wire only
        transport=httpx.MockTransport(broken), follow_redirects=False
    )
    built = build(wire)

    results = built.update.run([US], date(2026, 1, 1), LAST)

    assert all(r.state.value in {"failed", "not_fetched"} for r in results)
    with pytest.raises(TransportFailed) as error:
        wire.send(_any_request())
    assert_no_secret(str(error.value) + repr(error.value), [CONTACT])
    assert error.value.__cause__ is None
    assert_no_secret(
        "\n".join([repr(results), held(built.store), *shown(caplog, spans)]),
        [CONTACT],
    )


def _any_request() -> Any:
    from agentic_investment_research.application.transport import ProviderRequest

    return ProviderRequest(
        "sec_edgar", "GET", "/files/company_tickers.json", area="archives"
    )
