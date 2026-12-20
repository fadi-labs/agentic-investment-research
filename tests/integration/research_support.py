"""Builders for the research tool tests on the throwaway database (spec 026)."""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

from agentic_investment_research.application.research_tool_names import (
    TOOL_NAMES,
    ToolName,
)
from agentic_investment_research.application.research_tools import (
    ResearchTools,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.settings_models import (
    DatabaseSettings,
    Settings,
)
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.startup import prepare_database
from agentic_investment_research.interfaces.composition import make_research_tools
from tests.market_data_harness import NOW
from tests.research_fakes import ISIN, shipped_settings

NO_PERIOD = ("get_technicals", "get_fundamentals_summary")


@pytest.fixture
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    prepare_database(settings)
    return settings


def settings_for(db: DatabaseSettings, **edits: Any) -> Settings:
    return shipped_settings(**edits).model_copy(update={"database": db})


def make_tools(
    db: DatabaseSettings, now: datetime = NOW, **edits: Any
) -> ResearchTools:
    """The tools as `interfaces/composition.py` builds them, over this database."""
    return make_research_tools(settings_for(db, **edits), FrozenClock(now))


def arguments_of(
    name: ToolName, isin: str = ISIN, days: int | None = None
) -> dict[str, Any]:
    return {"isin": isin} if name in NO_PERIOD else {"isin": isin, "days": days}


def result_of(
    tools: ResearchTools, name: ToolName, isin: str = ISIN, days: int | None = None
) -> ToolResult:
    found = tools.call(name, arguments_of(name, isin, days))
    assert isinstance(found, ToolResult), (
        found.payload if isinstance(found, ToolError) else found
    )
    return found


def every_result(
    tools: ResearchTools, isin: str = ISIN
) -> Iterator[tuple[ToolName, ToolResult]]:
    for name in TOOL_NAMES:
        yield name, result_of(tools, name, isin)


def keys_of(value: object) -> set[str]:
    """Every key of every object in the value."""
    if isinstance(value, dict):
        return set(value) | {k for each in value.values() for k in keys_of(each)}
    if isinstance(value, list):
        return {k for each in value for k in keys_of(each)}
    return set()


def text_of(result: ToolResult) -> str:
    return json.dumps(result.payload, ensure_ascii=False)
