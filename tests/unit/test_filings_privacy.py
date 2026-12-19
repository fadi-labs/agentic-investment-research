"""What a filings update says about itself, and what it keeps out of every message
(spec 024, T017, REQ-019, SC-008). Every name and number below is made up."""

import logging
from datetime import date

import pytest

from agentic_investment_research.application.filings import FilingsConfig
from agentic_investment_research.application.log_fields import (
    COUNT_FIELDS,
    Event,
    safe_fields,
)
from tests.filings_fakes import build
from tests.secrets import FAKE_SECRETS, assert_no_secret
from tests.unit.test_filings_update import FIRST, LAST, US, replay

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
