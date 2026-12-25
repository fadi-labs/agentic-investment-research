"""Shared fakes of the research run tests (spec 029): scripted critic answers, a fake
facts source and a span sink. Every name, number and text is made up."""

import asyncio
import json
import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan

from agentic_investment_research.agents.critic.agent import CriticAgent
from agentic_investment_research.agents.portfolio_assessor.agent import AssessorAgent
from agentic_investment_research.agents.research.agent import ResearchAgent
from agentic_investment_research.application.log_fields import safe_fields
from agentic_investment_research.application.models.model_calls import CallResult
from agentic_investment_research.application.research.item_facts import ItemFactsSource
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import LOG_FIELDS
from agentic_investment_research.domain.research.item_results import (
    Fact,
    ItemFacts,
    ItemResult,
    SourceLink,
)
from agentic_investment_research.domain.research.research import (
    Gap,
    InstrumentProfile,
    Trigger,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.traces import CommandSpan
from agentic_investment_research.orchestration.research_run.run import ResearchRun
from agentic_investment_research.orchestration.research_run.steps import ResearchItem
from tests.support.assessment_fakes import assessment_json, assessment_parts
from tests.support.market_data_harness import NOW
from tests.support.research_agent_cases import (
    CASES,
    PROFILE,
    SIX,
    TRIGGER,
    case_rig,
    normal_result,
    refs_of,
)
from tests.support.research_agent_fakes import ScriptedClient, text_result, tools_result
from tests.support.research_fakes import ISIN, shipped_settings

ISSUE_DETAIL = "MADE-UP ISSUE DETAIL"

# Fields of the table that no fixed list or range covers: ids, hashes and code places
_UNLISTED_FIELDS = frozenset(
    {
        "run_id",
        "correlation_id",
        "settings_hash",
        "settings_version",
        "timestamp",
        "error_type",
        "error_location",
    }
)
# What a log record has before any caller adds a field, and what the handlers add
_RECORD_OWN = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "taskName",
    "message",
    "asctime",
}


def table_fields_of_records(
    records: Iterable[logging.LogRecord],
) -> list[dict[str, Any]]:
    """The fields that app code added to its log records, and the event of each."""
    found: list[dict[str, Any]] = []
    for record in records:
        if not record.name.startswith("agentic_investment_research"):
            continue
        extras = {
            name: value
            for name, value in record.__dict__.items()
            if name not in _RECORD_OWN
        }
        found.append({**extras, "event": record.getMessage()})
    return found


def assert_only_table_fields(
    fields_of_each: Iterable[Mapping[str, Any]], models: Collection[str]
) -> int:
    """Every span attribute and log field is a name of the table of fields (spec 029,
    US6-AS6), and each value that has a fixed list or range is accepted by it. Returns
    how many were checked. Names only in the failure message, never a value."""
    count = 0
    for fields in fields_of_each:
        count += 1
        unknown = sorted(set(fields) - set(LOG_FIELDS))
        assert not unknown, f"fields outside the table: {unknown}"
        kept = safe_fields(fields, LOG_FIELDS, models)
        for name, value in fields.items():
            if name in _UNLISTED_FIELDS:
                continue
            assert name in kept and kept[name] == value, f"value of {name} refused"
    return count


def issue(kind: str = "stale_data", detail: str = ISSUE_DETAIL) -> dict[str, str]:
    return {"type": kind, "detail": detail}


def critique_json(
    verdict: str = "accept", *issues: Mapping[str, str], **changes: Any
) -> str:
    """The text of a critic's answer."""
    return json.dumps(
        {"schema_version": "1", "verdict": verdict, "issues": list(issues), **changes}
    )


def critic_says(verdict: str = "accept", *issues: Mapping[str, str]) -> CallResult:
    return text_result(critique_json(verdict, *issues))


def assessed(category: str = "watch", **changes: Any) -> CallResult:
    """A sound answer of the assessor for the researched instrument."""
    payload = assessment_parts().context(PROFILE).payload
    return text_result(assessment_json(payload, category, **changes))


def facts_of(trigger: Trigger, profile: InstrumentProfile) -> ItemFacts:
    when = datetime(2026, 12, 10, tzinfo=UTC)
    return ItemFacts(
        trigger=trigger,
        profile=profile,
        facts=(Fact("close", Decimal("91.5"), "DKK", when, "price:made-up:1"),),
        links=(SourceLink("news", "evidence:1", when),),
        gaps=(Gap("get_technicals", "indicators", "unavailable"),),
    )


@dataclass
class FakeFacts:
    """An `ItemFactsSource` that returns fixed facts and counts its calls."""

    raises: Exception | None = None
    calls: list[str] = field(default_factory=list)

    def facts(self, trigger: Trigger, profile: InstrumentProfile) -> ItemFacts:
        self.calls.append(trigger.id)
        if self.raises is not None:
            raise self.raises
        return facts_of(trigger, profile)


# -- A run over a scripted client (no replay) -----------------------------------------


def research_script(identifier: str = "t-1") -> list[Any]:
    """The answers of one research run: the tool calls, then a valid result."""
    rig = case_rig(CASES["normal"])
    calls = tuple(
        (f"c{index}", name, json.dumps({"isin": ISIN, "days": None}))
        for index, name in enumerate(SIX, start=1)
    )
    # Technicals and fundamentals take no `days`
    calls = tuple(
        (
            call_id,
            name,
            json.dumps({"isin": ISIN})
            if name in ("get_technicals", "get_fundamentals_summary")
            else arguments,
        )
        for call_id, name, arguments in calls
    )
    return [
        tools_result(*calls),
        text_result(
            json.dumps(
                normal_result(replace(refs_of(rig), trigger=f"trigger:{identifier}"))
            )
        ),
    ]


class Rigged:
    def __init__(
        self,
        script: list[Any],
        facts: ItemFactsSource | None = None,
        on_call: Any = None,
        rounds: int = 1,
        context: Any = None,
        parts: Any = None,
    ) -> None:
        rig = case_rig(CASES["normal"])
        settings = shipped_settings()
        self.client = ScriptedClient(script, on_call=on_call)
        self.facts = facts or FakeFacts()
        research = ResearchAgent(
            self.client, rig.tools, settings.models.agents.research, FrozenClock(NOW)
        )
        critic = CriticAgent(self.client, rig.tools.narrowing)
        parts = parts or assessment_parts()
        assessor = AssessorAgent(
            self.client,
            parts.tools,
            settings.models.agents.portfolio_assessor,
            FrozenClock(NOW),
        )
        self.run = ResearchRun(
            research,
            critic,
            assessor,
            context or parts.reader,
            self.facts,
            rounds,
            clock=FrozenClock(NOW),
        )

    def go(self, *ids: str) -> list[ItemResult]:
        items = [
            ResearchItem(replace(TRIGGER, id=each), PROFILE)
            for each in (ids or ("t-1",))
        ]
        return list(asyncio.run(self.run.run(items, 1)).results)


def after_research(*critic: Any, identifier: str = "t-1") -> list[Any]:
    return [*research_script(identifier), *critic]


# -- Spans -----------------------------------------------------------------------------


@dataclass
class Sink:
    """Keeps each rebuilt span, in the order they end."""

    spans: list[ReadableSpan] = field(default_factory=list)

    def __call__(self, span: ReadableSpan) -> None:
        self.spans.append(span)

    def named(self, name: str) -> list[ReadableSpan]:
        return [each for each in self.spans if each.name == name]

    def parent_of(self, span: ReadableSpan) -> ReadableSpan | None:
        wanted = span.parent.span_id if span.parent else None
        return next(
            (each for each in self.spans if each.context.span_id == wanted), None
        )


def command_span(sink: Sink) -> CommandSpan:
    loaded = LoadedSettings(settings=shipped_settings(), profile="dev")
    return CommandSpan(loaded, "r" * 32, "status", sink)
