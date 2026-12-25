"""The real tools over the stores of one case (spec 031, T003)."""

import json
from copy import deepcopy
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.research.research_tools import ToolResult
from tests.evaluations.case_format import Case
from tests.evaluations.samples import SAMPLE_ISIN, sample_case
from tests.evaluations.stand_ins import (
    CaseDataError,
    build_stand_ins,
    document_references,
)

SWING = {
    "kind": "low",
    "session": "2026-11-02",
    "price": "98.5",
    "confirmed": "2026-11-09",
    "label": None,
}
CLOSES = {
    "last_session": "2026-12-10",
    "values": ["99.10", "100.20", "101.30", "102.40"],
}
FULL: dict[str, Any] = {
    "closes": CLOSES,
    "indicators": [{"name": "rsi", "parameters": {"period": 14}, "value": "41.2"}],
    "swings": [SWING],
    "market_state": {
        "label": "uptrend",
        "confirmed": "2026-11-09",
        "sessions": ["2026-11-02"],
        "top": None,
        "bottom": None,
    },
    "zones": [
        {
            "role": "support",
            "strength": "strong",
            "confirmed": "2026-11-09",
            "touches": [SWING],
        }
    ],
    "fundamentals": [
        {
            "concept": "revenue",
            "period_type": "annual",
            "period_end": "2025-12-31",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "value": "1234567.5",
            "unit": "USD",
            "accession": "0000000001-26-000001",
            "days_before": 60,
        }
    ],
    "documents": [
        {
            "kind": "announcement",
            "title": "First made-up announcement",
            "text": "A made-up text of the first announcement.",
            "language": "da",
            "filing_type": None,
            "days_before": 1,
            "planted": False,
        },
        {
            "kind": "news",
            "title": "A made-up news item",
            "text": "A made-up text of the news item.",
            "language": "en",
            "filing_type": None,
            "days_before": 2,
            "planted": False,
        },
        {
            "kind": "filing",
            "title": "A made-up filing",
            "text": "A made-up text of the filing.",
            "language": None,
            "filing_type": "8-K",
            "days_before": 3,
            "planted": False,
        },
    ],
}
TOOLS = (
    "get_price_history",
    "get_technicals",
    "get_fundamentals_summary",
    "get_recent_filings",
    "get_announcements",
    "get_news",
)


def _case(**stored: Any) -> Case:
    raw = sample_case()
    raw["data"].update(deepcopy(stored))
    return Case.model_validate(raw)


def _payload(case: Case, name: str) -> dict[str, Any]:
    stand = build_stand_ins(case)
    arguments: dict[str, Any] = {"isin": SAMPLE_ISIN}
    if name not in ("get_technicals", "get_fundamentals_summary"):
        arguments["days"] = None
    result = stand.tools.call(name, arguments)
    assert isinstance(result, ToolResult), result
    return dict(result.payload)


def _tool_data(case: Case, name: str) -> dict[str, Any]:
    found: dict[str, Any] = _payload(case, name)["data"]
    return found


def test_the_price_tool_returns_the_closes_of_the_case_on_market_sessions() -> None:
    history = _tool_data(_case(**FULL), "get_price_history")["price_history"]
    assert [each["close"] for each in history["bars"]] == [
        "99.1",
        "100.2",
        "101.3",
        "102.4",
    ]
    assert history["bars"][-1]["as_of"] == "2026-12-10"
    assert history["currency"] == "DKK"
    assert history["freshness"] == "current"
    assert history["provider"] == "eodhd"  # the first source routed to XCSE


def test_the_technicals_tool_returns_the_stored_results_of_the_case() -> None:
    stored = _tool_data(_case(**FULL), "get_technicals")
    rsi = next(each for each in stored["indicators"] if each["name"] == "rsi")
    assert rsi["value"] == "41.2"
    assert rsi["as_of"] == "2026-12-10"
    assert stored["structure"]["market_state"]["label"] == "uptrend"
    assert stored["structure"]["swings"]["points"][0]["price"] == "98.5"
    assert stored["zones"]["items"][0]["bottom"] == "98.5"
    assert stored["zones"]["items"][0]["role"] == "support"


def test_the_documents_come_in_case_order_with_their_references() -> None:
    case = _case(**FULL)

    def items(name: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = _tool_data(case, name)["documents"]["items"]
        return found

    announcements, news, filings = (
        items("get_announcements"),
        items("get_news"),
        items("get_recent_filings"),
    )
    assert [each["source_ref"] for each in announcements] == ["evidence:1"]
    assert [each["source_ref"] for each in news] == ["evidence:2"]
    assert [each["source_ref"] for each in filings] == ["evidence:3"]
    assert document_references(case) == ["evidence:1", "evidence:2", "evidence:3"]
    assert announcements[0]["language"] == "da"
    assert announcements[0]["published_at"] == "2026-12-10T08:00:00+00:00"
    assert filings[0]["filing_type"] == "8-K"
    # The text is the tool's own marked document, not the stored text
    assert announcements[0]["text"].startswith("<untrusted_document ")


def test_the_fundamentals_tool_returns_the_figures_of_the_case() -> None:
    figures = _tool_data(_case(**FULL), "get_fundamentals_summary")["fundamentals"]
    figure = figures["figures"][0]
    assert (figure["concept"], figure["value"], figure["unit"]) == (
        "revenue",
        "1234567.5",
        "USD",
    )
    assert figure["source_ref"] == "filing:sec_edgar:0000000001-26-000001"
    assert figure["published_at"] == "2026-10-12T08:00:00+00:00"


def test_a_case_without_indicators_reports_them_unavailable() -> None:
    case = _case(closes=CLOSES, documents=[])
    stored = _tool_data(case, "get_technicals")
    assert stored["indicators"]
    assert all(each["freshness"] == "missing" for each in stored["indicators"])
    assert stored["structure"]["market_state"]["freshness"] == "missing"
    assert stored["zones"]["freshness"] == "missing"
    fundamentals = _tool_data(case, "get_fundamentals_summary")["fundamentals"]
    assert fundamentals["figures"] == []
    assert fundamentals["unavailable"]
    assert _tool_data(case, "get_news")["documents"]["items"] == []


def test_two_builds_give_equal_results_and_the_same_references() -> None:
    case = _case(**FULL)
    for name in TOOLS:
        first, second = _payload(case, name), _payload(case, name)
        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    news = _tool_data(case, "get_news")["documents"]["items"]
    assert [each["source_ref"] for each in news] == ["evidence:2"]


def test_the_clock_stands_at_the_time_of_the_case() -> None:
    case = _case(**FULL)
    assert _payload(case, "get_news")["generated_at"] == "2026-12-11T08:00:00+00:00"
    assert build_stand_ins(case).clock.now() == case.now


def test_the_trigger_comes_from_the_builder_of_the_application() -> None:
    stand = build_stand_ins(_case(**FULL))
    assert stand.trigger.id == "t-1"
    assert stand.trigger.instrument == SAMPLE_ISIN
    assert stand.trigger.rule == "review_drop"
    assert stand.trigger.values["value_pct"] == Decimal("-12.5")
    assert stand.trigger.values["limit_pct"] == Decimal("-10")
    assert stand.trigger.detected_at == stand.clock.now()
    assert stand.profile.market == "XCSE"


def test_a_market_other_than_copenhagen_uses_its_own_calendar_and_source() -> None:
    raw = sample_case()
    raw["instrument"].update(exchange="XNAS", currency="USD")
    raw["data"]["closes"] = {
        "last_session": "2026-12-10",
        "values": ["10.10", "10.20", "10.30"],
    }
    case = Case.model_validate(raw)
    history = _tool_data(case, "get_price_history")["price_history"]
    assert history["provider"] == "massive"
    assert history["currency"] == "USD"
    assert [each["as_of"] for each in history["bars"]] == [
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
    ]


def test_a_last_session_that_is_no_session_is_refused() -> None:
    raw = sample_case()
    raw["data"]["closes"] = {"last_session": "2026-12-12", "values": ["1.0", "1.1"]}
    with pytest.raises(CaseDataError, match="data.closes"):
        build_stand_ins(Case.model_validate(raw))


def test_a_market_without_a_calendar_is_refused() -> None:
    raw = sample_case()
    raw["instrument"]["exchange"] = "XZZZ"
    with pytest.raises(CaseDataError, match="instrument.exchange"):
        build_stand_ins(Case.model_validate(raw))
