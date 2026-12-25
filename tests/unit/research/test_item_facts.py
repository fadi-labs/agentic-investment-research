"""The facts and links of an item (spec 029, T007, REQ-016, US4-AS7, US1-AS5)."""

import logging
from decimal import Decimal

import pytest

from agentic_investment_research.application.research.item_facts import ItemFactsReader
from agentic_investment_research.application.research.research_tools import (
    ToolError,
    ToolResult,
)
from tests.support.research_agent_cases import PROFILE, TRIGGER, plant_news, refs_of
from tests.support.research_agent_fakes import FakeTools, populated_rig, tool_payload

NAMES = {each.name for each in populated_rig().tools.definitions()}


def test_the_same_facts_and_links_come_back_for_every_call() -> None:
    rig = populated_rig()
    reader = ItemFactsReader(rig.tools)

    first = reader.facts(TRIGGER, PROFILE)
    second = reader.facts(TRIGGER, PROFILE)

    assert first == second
    assert first.facts and first.links


def test_the_facts_are_the_figures_the_tools_returned() -> None:
    rig = populated_rig()
    refs = refs_of(rig)

    facts = ItemFactsReader(rig.tools).facts(TRIGGER, PROFILE)

    by_name = {each.name: each for each in facts.facts}
    assert by_name["close"].value == Decimal(refs.close)
    assert by_name["close"].unit == "DKK"
    assert by_name["close"].source_ref == refs.bar
    assert by_name["revenue"].value == Decimal(refs.revenue)
    assert by_name["revenue"].unit == "USD"
    assert by_name["market_state"].value == "uptrend"
    assert by_name["rsi(14)"].source_ref == refs.rsi
    assert by_name["value_pct"].source_ref == refs.trigger
    assert by_name["value_pct"].value == Decimal("-12.5")
    assert by_name["limit_pct"].value == Decimal("-10")


def test_the_links_are_the_stored_references_of_filings_announcements_and_news() -> (
    None
):
    rig = populated_rig()

    facts = ItemFactsReader(rig.tools).facts(TRIGGER, PROFILE)

    kinds = {each.kind for each in facts.links}
    assert kinds == {"filing", "announcement", "news"}
    stored = {
        item["source_ref"]
        for name in ("get_recent_filings", "get_announcements", "get_news")
        for item in tool_payload(rig, name)["data"]["documents"]["items"]
    }
    assert {each.ref for each in facts.links} == stored
    assert all(each.published_at is not None for each in facts.links)


def test_missing_data_is_listed_as_a_gap_and_never_filled() -> None:
    rig = populated_rig(technicals=False, documents=())

    facts = ItemFactsReader(rig.tools).facts(TRIGGER, PROFILE)

    assert facts.links == ()
    assert not [each for each in facts.facts if each.name in ("rsi", "market_state")]
    assert any(each.tool == "get_technicals" for each in facts.gaps)


def test_document_text_never_reaches_a_fact() -> None:
    rig = populated_rig(documents=("filing", "announcement"))
    plant_news(rig)

    facts = ItemFactsReader(rig.tools).facts(TRIGGER, PROFILE)

    shown = repr(facts.facts) + repr(facts.links) + repr(facts.gaps)
    assert "MADE-UP PLANT" not in shown
    assert "Plain text" not in shown


def test_a_tool_that_raises_gives_a_gap_and_a_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Failing(FakeTools):
        def call(self, name: object, arguments: object) -> ToolResult | ToolError:
            raise RuntimeError("MADE-UP INTERNAL TEXT")

    tools = Failing()

    with caplog.at_level(logging.ERROR):
        facts = ItemFactsReader(tools).facts(TRIGGER, PROFILE)

    assert {each.tool for each in facts.gaps} == NAMES
    assert {each.mark for each in facts.gaps} == {"unavailable"}
    assert [each.name for each in facts.facts] == ["value_pct", "limit_pct"]
    assert len(caplog.records) == len(NAMES)
    assert {each.getMessage() for each in caplog.records} == {"unexpected_error"}


def test_a_tool_error_is_a_gap() -> None:
    tools = FakeTools(
        answers={name: ToolError("read_failed", "The read failed.") for name in NAMES}
    )

    facts = ItemFactsReader(tools).facts(TRIGGER, PROFILE)

    assert len(facts.gaps) == len(NAMES)


def test_a_tool_that_needs_an_argument_code_cannot_know_gives_a_gap() -> None:
    class NeedsMore(FakeTools):
        def definitions(self):  # type: ignore[no-untyped-def]
            made = super().definitions()
            first = made[0]
            parameters = {
                **first.parameters,
                "properties": {**first.parameters["properties"], "ticker": {}},
            }
            return (type(first)(first.name, first.description, parameters), *made[1:])

    tools = NeedsMore()

    facts = ItemFactsReader(tools).facts(TRIGGER, PROFILE)

    assert any(
        each.tool == "get_price_history" and each.mark == "missing"
        for each in facts.gaps
    )
    assert ("get_price_history", {"isin": TRIGGER.instrument}) not in [
        (name, arguments) for name, arguments in tools.calls
    ]
