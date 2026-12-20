"""The names of the research tools and of their error codes, once (spec 026).

Imports nothing from the app, so that the log fields can list the same names without a
cycle.
"""

from typing import Literal, get_args

ToolName = Literal[
    "get_price_history",
    "get_technicals",
    "get_fundamentals_summary",
    "get_recent_filings",
    "get_announcements",
    "get_news",
]
TOOL_NAMES: tuple[ToolName, ...] = get_args(ToolName)

ErrorCode = Literal[
    "invalid_arguments",
    "unknown_tool",
    "unknown_instrument",
    "limit_exceeded",
    "read_failed",
    "blocked_by_allowlist",
]
ERROR_CODES: tuple[ErrorCode, ...] = get_args(ErrorCode)
