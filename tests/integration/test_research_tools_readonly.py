"""No tool call writes, fetches or opens an address (spec 026, T013, US4-AS3, SC-001,
REQ-001)."""

import ast
import inspect
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from agentic_investment_research.application.evidence import feeds, filings
from agentic_investment_research.application.market import (
    market_data,
    price_history,
    structure,
)
from agentic_investment_research.application.portfolio import instruments
from agentic_investment_research.application.research import (
    research_context,
    research_evidence,
    research_market,
    research_reader,
    research_tools,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from tests.integration.research_support import (
    arguments_of,
    make_tools,
)
from tests.network_guard import attempts
from tests.support.research_fakes import ISIN, shipped_settings
from tests.support.research_seed import add_all_public, seed_sensitive

MODULES = (research_tools, research_context, research_market, research_evidence)
READS = {"bars", "current_indicators", "current_structure", "fundamentals"}


def row_counts(db: DatabaseSettings) -> dict[str, int]:
    with psycopg.connect(
        host=db.host, port=db.port, user="test", password="test", dbname=db.name
    ) as connection:
        tables = [
            row[0]
            for row in connection.execute(
                "select table_name from information_schema.tables "
                "where table_schema = 'public' and table_type = 'BASE TABLE' "
                "order by table_name"
            ).fetchall()
        ]
        return {
            table: connection.execute(f'select count(*) from "{table}"').fetchone()[0]  # type: ignore[index]
            for table in tables
        }


def test_a_call_of_every_tool_changes_no_row_of_any_table(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    add_all_public(migrated, shipped_settings())
    seed_sensitive(migrated)
    tools = make_tools(migrated)
    before = row_counts(migrated)
    assert before["evidence_items"] > 0 and before["price_points"] > 0
    assert before["snapshot_holdings"] > 0

    for name in TOOL_NAMES:
        for days in (None, 1, 90):
            arguments = arguments_of(name, ISIN, days)
            assert not hasattr(tools.call(name, arguments), "code")
        # And calls that fail
        tools.call(
            name,
            {
                "isin": "US0000000036",
                **{k: v for k, v in arguments.items() if k != "isin"},
            },
        )
        tools.call(name, {})

    assert row_counts(migrated) == before


def test_a_call_of_every_tool_makes_no_request_and_opens_no_address(
    migrated: DatabaseSettings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    add_all_public(migrated, shipped_settings())
    tools = make_tools(migrated)
    sent: list[object] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        sent.append(args)
        raise AssertionError("a tool sent a request")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    guarded = len(attempts())

    for name in TOOL_NAMES:
        tools.call(name, arguments_of(name, ISIN))
        # An address in place of an instrument is refused before anything is read
        tools.call(name, {**arguments_of(name, ISIN), "isin": "https://example.test/x"})

    assert sent == []
    assert len(attempts()) == guarded  # the network guard saw nothing either


def test_no_tool_takes_an_address_or_a_path() -> None:
    for each in make_tools_definitions():
        for name in each.parameters["properties"]:
            assert name in {"isin", "days"}


def make_tools_definitions() -> Any:
    from tests.support.research_fakes import build_rig

    return build_rig(shipped_settings()).tools.definitions()


def test_the_read_protocols_list_reads_only() -> None:
    names = {
        name
        for protocol in (
            research_context.BarReads,
            research_context.IndicatorReads,
            research_context.StructureReads,
            research_context.FundamentalReads,
            research_reader.ResearchReader,
        )
        for name, member in inspect.getmembers(protocol, inspect.isfunction)
        if not name.startswith("_")
    }

    assert READS < names
    assert names == READS | {
        "instrument",
        "evidence",
        "coverage",
        "fundamental_gaps",
    }
    forbidden = (
        "add",
        "save",
        "insert",
        "update",
        "delete",
        "replace",
        "write",
        "store",
    )
    for name in names:
        assert not name.startswith(forbidden), name


def write_methods() -> set[str]:
    """Every method of the app's store ports that is not a read of the research tools."""
    ports = (
        market_data.MarketDataStore,
        price_history.PriceHistoryStore,
        structure.StructureStore,
        filings.FilingsStore,
        feeds.FeedStore,
        instruments.InstrumentStore,
    )
    names = {
        name
        for port in ports
        for name, _ in inspect.getmembers(port, inspect.isfunction)
        if not name.startswith("_")
    }
    return names - READS


def test_the_tool_modules_use_no_write_method_and_import_none() -> None:
    forbidden = write_methods() | {"save_attempt", "add_fundamentals", "add_filing"}
    assert {"add_bars", "save_attempt", "add_indicator_values", "write"} <= forbidden
    for module in MODULES:
        tree = ast.parse(Path(inspect.getfile(module)).read_text(encoding="utf-8"))
        used: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.ImportFrom | ast.Import):
                used |= {alias.name.split(".")[-1] for alias in node.names}
        assert not used & forbidden, (module.__name__, used & forbidden)


def test_the_tool_modules_import_no_provider_transport_or_database_code() -> None:
    banned = (
        "sqlalchemy",
        "psycopg",
        "httpx",
        "infrastructure",
        ".transport",
        "market_requests",
        "_update",
    )
    for module in MODULES:
        tree = ast.parse(Path(inspect.getfile(module)).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                where = node.module or ""
                assert not any(part in where for part in banned), (
                    module.__name__,
                    where,
                )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(part in alias.name for part in banned)
