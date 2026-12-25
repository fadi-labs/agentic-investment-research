"""A bad call gets a tool error and never an exception (spec 026, T005, REQ-010, SC-006,
US4-AS2). Every name and value is made up."""

import logging
from typing import Any

import pytest

from agentic_investment_research.application.research import research_tools
from agentic_investment_research.application.research.research_context import Output
from agentic_investment_research.application.research.research_tools import (
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.research_tool_names import (
    ERROR_CODES,
    TOOL_NAMES,
)
from tests.support.research_fakes import (
    ISIN,
    Rig,
    build_rig,
    identity,
    shipped_settings,
)

WITH_DAYS = ["get_price_history", "get_recent_filings", "get_announcements", "get_news"]
SECRET = "SECRET-VALUE-0042"


@pytest.fixture
def rig() -> Rig:
    return build_rig(shipped_settings(), identity())


def error(result: ToolResult | ToolError) -> ToolError:
    assert isinstance(result, ToolError), result
    assert result.code in ERROR_CODES
    return result


def call(rig: Rig, name: str, arguments: Any) -> ToolError:
    return error(rig.tools.call(name, arguments))


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_missing_isin_is_named(rig: Rig, name: str) -> None:
    arguments: dict[str, Any] = {"days": None} if name in WITH_DAYS else {}

    found = call(rig, name, arguments)

    assert (found.code, found.argument) == ("invalid_arguments", "isin")
    assert "isin" in found.message


@pytest.mark.parametrize("name", WITH_DAYS)
def test_a_missing_days_is_named(rig: Rig, name: str) -> None:
    found = call(rig, name, {"isin": ISIN})

    assert (found.code, found.argument) == ("invalid_arguments", "days")


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_an_extra_argument_is_refused_by_name(rig: Rig, name: str) -> None:
    arguments: dict[str, Any] = {"isin": ISIN, "url": SECRET}
    if name in WITH_DAYS:
        arguments["days"] = None

    found = call(rig, name, arguments)

    assert (found.code, found.argument) == ("invalid_arguments", "url")
    assert SECRET not in found.message


@pytest.mark.parametrize(
    "isin",
    [
        5,
        None,
        ["DK0000000019"],
        "",
        "dk0000000019",  # not upper case
        "DK000000001",  # too short
        "DK0000000010",  # a wrong check digit
        "https://example.test/feed?key=" + SECRET,
        "file:///etc/passwd",
        "www.example.test",
        "Synthetic Bank A/S",  # a name is not an instrument argument
        "SYNB",  # nor a ticker
        "DK0000000019\n",
    ],
)
def test_an_instrument_that_is_not_an_isin_is_refused_and_never_echoed(
    rig: Rig, isin: Any
) -> None:
    found = call(rig, "get_technicals", {"isin": isin})

    assert (found.code, found.argument) == ("invalid_arguments", "isin")
    assert SECRET not in found.message
    assert "example.test" not in found.message
    assert rig.reader.calls == 0  # nothing was looked up


@pytest.mark.parametrize("days", ["30", 30.0, True, [30], {"days": 30}])
@pytest.mark.parametrize("name", WITH_DAYS)
def test_days_of_the_wrong_type_are_refused(rig: Rig, name: str, days: Any) -> None:
    found = call(rig, name, {"isin": ISIN, "days": days})

    assert (found.code, found.argument) == ("invalid_arguments", "days")


@pytest.mark.parametrize("days", [0, -1, -90])
@pytest.mark.parametrize("name", WITH_DAYS)
def test_days_out_of_range_are_refused(rig: Rig, name: str, days: int) -> None:
    found = call(rig, name, {"isin": ISIN, "days": days})

    assert (found.code, found.argument) == ("invalid_arguments", "days")


@pytest.mark.parametrize("name", WITH_DAYS)
def test_days_above_the_largest_period_name_the_limit(rig: Rig, name: str) -> None:
    found = call(rig, name, {"isin": ISIN, "days": 91})

    assert (found.code, found.argument) == ("limit_exceeded", "days")
    assert "research_tools.max_period_days" in found.message
    assert "90" in found.message


@pytest.mark.parametrize("arguments", [None, "isin", ["isin"], 5, ISIN, (ISIN,)])
def test_arguments_that_are_not_an_object_are_refused(rig: Rig, arguments: Any) -> None:
    found = call(rig, "get_technicals", arguments)

    assert found.code == "invalid_arguments"
    assert found.argument is None


@pytest.mark.parametrize(
    "name", ["get_everything", "", "GET_NEWS", SECRET, "x" * 500, 5, None]
)
def test_an_unknown_tool_is_named_without_echoing_a_long_or_odd_name(
    rig: Rig, name: Any
) -> None:
    found = call(rig, name, {"isin": ISIN})

    assert found.code == "unknown_tool"
    assert len(found.message) < 200
    assert "x" * 100 not in found.message


def test_an_unknown_instrument_is_a_tool_error(rig: Rig) -> None:
    found = call(rig, "get_technicals", {"isin": "US0000000036"})

    assert (found.code, found.argument) == ("unknown_instrument", "isin")
    assert "US0000000036" not in found.message


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_failing_reader_gives_read_failed_and_no_stored_text(
    rig: Rig, name: str
) -> None:
    rig.reader.fail = True
    arguments: dict[str, Any] = {"isin": ISIN}
    if name in WITH_DAYS:
        arguments["days"] = None

    found = call(rig, name, arguments)

    assert found.code == "read_failed"
    assert "secret" not in found.message.lower()


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_failing_store_gives_read_failed(rig: Rig, name: str) -> None:
    def explode(*args: object, **kwargs: object) -> Any:
        raise RuntimeError(SECRET)

    rig.prices.bars = explode  # type: ignore[method-assign]
    rig.history.current_indicators = explode  # type: ignore[method-assign]
    rig.structure.current_structure = explode  # type: ignore[method-assign]
    rig.filings.fundamentals = explode  # type: ignore[method-assign]
    rig.reader.evidence = explode  # type: ignore[method-assign]
    arguments: dict[str, Any] = {"isin": ISIN}
    if name in WITH_DAYS:
        arguments["days"] = None

    found = call(rig, name, arguments)

    assert found.code == "read_failed"
    assert SECRET not in found.message


def test_a_field_outside_the_allowlist_is_blocked_and_logged_by_path_only(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def leaking(*args: object, **kwargs: object) -> Output:
        return Output({"price_history": {"quantity": SECRET}})

    monkeypatch.setitem(research_tools.HANDLERS, "get_price_history", leaking)
    caplog.set_level(logging.INFO)

    found = call(rig, "get_price_history", {"isin": ISIN, "days": None})

    assert found.code == "blocked_by_allowlist"
    assert SECRET not in found.message
    assert SECRET not in caplog.text
    (record,) = [r for r in caplog.records if r.getMessage() == "research_tool_call"]
    assert record.__dict__["refused_path"] == "data.price_history.quantity"
    assert record.__dict__["tool"] == "get_price_history"
    assert record.__dict__["outcome"] == "failed"


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_no_bad_call_raises(rig: Rig, name: str) -> None:
    for arguments in (
        None,
        {},
        {"isin": 5},
        {"isin": ISIN, "x": 1, "days": "a"},
        [],
        "x",
    ):
        assert isinstance(rig.tools.call(name, arguments), ToolError)


def test_a_tool_error_is_plain_json_with_the_error_only(rig: Rig) -> None:
    found = call(rig, "get_technicals", {})

    assert found.payload == {
        "error": {
            "code": "invalid_arguments",
            "message": found.message,
            "argument": "isin",
        }
    }


def test_a_good_call_logs_one_event_with_the_tool_and_counts_only(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    result = rig.tools.call("get_technicals", {"isin": ISIN})

    assert isinstance(result, ToolResult)
    (record,) = [r for r in caplog.records if r.getMessage() == "research_tool_call"]
    fields = {
        k: v
        for k, v in record.__dict__.items()
        if k in ("tool", "outcome", "shortened", "refused_path")
    }
    assert fields == {"tool": "get_technicals", "outcome": "ok"}
