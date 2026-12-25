"""The events, commands and outcomes that logs and traces may contain.

App code logs with `logging.getLogger(__name__)`, an event as the message, and other
fields in `extra`. Only values listed here are ever written.
"""

import re
from collections.abc import Collection, Mapping
from enum import StrEnum
from typing import Literal, get_args

from agentic_investment_research.application.assessor_tool_names import (
    ASSESSOR_TOOL_NAMES,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.application.settings.settings import PROFILES
from agentic_investment_research.application.settings.settings_models import (
    FeedProviderName,
    FilingsProviderName,
    LogFieldName,
    PriceProviderName,
    Settings,
)
from agentic_investment_research.domain.evidence.feeds import FeedReason
from agentic_investment_research.domain.evidence.filings import FilingsReason
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.domain.performance.returns import ReturnReason
from agentic_investment_research.domain.performance.risk import RiskReason
from agentic_investment_research.domain.policy.recommendation import Category
from agentic_investment_research.domain.research.critic_loop import Verdict
from agentic_investment_research.domain.research.research import (
    Reason as ResearchReason,
)

Event = Literal[
    "command_started",
    "command_finished",
    "unexpected_error",
    "trace_export_failed",
    "library_message",
    "unknown_event",
    # One per file handled by `import`, and its retention step
    "import_file_imported",
    "import_file_duplicate",
    "import_file_failed",
    "import_file_held",
    "import_retention_finished",
    "import_retention_failed",
    # A moved file or report whose modification time could not be set
    "import_file_time_not_set",
    # One per resolution run of instruments, with counts only
    "instruments_resolved",
    # Spec 012: one per source of a market data update, with counts only, and one per
    # request sent, with its outcome only
    "market_data_updated",
    "market_data_request",
    # Spec 013: one per provider with a history in an update, and one per update for
    # the indicators, with counts only
    "price_history_updated",
    "indicators_computed",
    # Spec 021: one per source of an update, with counts only
    "structure_computed",
    # Spec 015: one per `status` run with an account, with counts only
    "positions_reconciled",
    # Spec 016: one per `status` run with an account, with counts only
    "portfolio_valued",
    # Spec 023: the month's model spend reached the warn level, with no amount
    "model_spend_warning",
    # Spec 024: one per filings update, with counts only
    "filings_update",
    # Spec 025: one per announcements update and one per news update, with counts only
    "announcements_update",
    "news_update",
    # Spec 026: one per research tool call, with the tool and counts only
    "research_tool_call",
    # Spec 036: one per assessor tool call, with the tool, outcome and a count only
    "assessor_tool_call",
    # Spec 027: one per research item, or one per reason of an item that ends as
    # "Insufficient evidence", with its outcome, reason and a count
    "research_item",
    # Spec 029: one per item of a research run, and one per run, with names and counts
    "research_run_item",
    "research_run_finished",
    # Spec 034: one per update that had a year of exchange rates due, and one per
    # reason of the returns of a `status` run and one summary, with counts only
    "rate_history_updated",
    "returns_computed",
    # Spec 035: one summary of the risk of a `status` run and one per reason, counts only
    "risk_computed",
]
Command = Literal[
    "import",
    "run",
    "report",
    "allocate",
    "sell-check",
    "status",
    "scorecard",
    "health",
    "config show",
]
COMMANDS: tuple[Command, ...] = get_args(Command)
# "blocked" is spec 027: an item whose input a content filter stopped
Outcome = Literal["ok", "failed", "not_implemented", "blocked"]
# The sources of market data, which are the names of providers and one more
Provider = Literal[
    PriceProviderName,
    "frankfurter",  # not a setting: the names of the sources
    "holdings_export",  # not a setting: the names of the sources
    FilingsProviderName,
    FeedProviderName,
]


# The agents whose calls, steps and spans carry the `agent` field (spec 029)
class AgentName(StrEnum):
    """The one list of agents: the key of `models.agents` and the record's name."""

    RESEARCH = "research"
    CRITIC = "critic"
    PORTFOLIO_ASSESSOR = "portfolio_assessor"


AGENT_NAMES: tuple[str, ...] = tuple(each.value for each in AgentName)
ItemResultName = Literal["accepted", "insufficient_evidence", "blocked"]

_UNKNOWN_EVENT: Event = "unknown_event"
# The only fields that callers can supply. The form of a value cannot prove what it
# means, so a new one needs a fixed list too.
_ACCEPTED: dict[LogFieldName, tuple[str, ...]] = {
    "event": get_args(Event),
    "tool": (*TOOL_NAMES, *ASSESSOR_TOOL_NAMES),
    "command": COMMANDS,
    "profile": PROFILES,
    "outcome": get_args(Outcome),
    "provider": get_args(Provider),
    "agent": AGENT_NAMES,
    "verdict": tuple(verdict.value for verdict in Verdict),
    "item_result": get_args(ItemResultName),
    "category": tuple(each.value for each in Category),
    "reason": (
        *(reason.value for reason in Reason),
        *(reason.value for reason in FilingsReason),
        *(reason.value for reason in FeedReason),
        *(reason.value for reason in ResearchReason),
        *(reason.value for reason in ReturnReason),
        *(reason.value for reason in RiskReason),
    ),
}
# The counts of one resolution run (`skipped` is 0 or 1), the ISIN gaps of an import,
# and the counts and durations of market data (spec 012). A count is a plain whole
# number, which holds no name, ISIN or amount; anything else under these names is
# left out.
COUNT_FIELDS: tuple[LogFieldName, ...] = (
    "instruments",
    "instruments_new",
    "instruments_completed",
    "instruments_unresolved",
    "links_changed",
    "skipped",
    "isin_gaps",
    "attempt",
    "requests",
    "waited_ms",
    "fetched",
    "unchanged",
    "not_fetched",
    "failed",
    "backfilled",
    "extended",
    "pending",
    "split_lists",
    "splits_signalled",
    "computed",
    "unavailable",
    "already_stored",
    "accounts",
    "transactions",
    "not_applied",
    "flagged",
    "matched",
    "holdings",
    "stale",
    "companies_matched",
    "filings_stored",
    "filings_unchanged",
    "stored",
    "unmatched",
    "ambiguous",
    "other_market",
    "malformed",
    "changed_upstream",
    "gaps",
    "shortened",
    "periods",
    "duration_ms",
)
_MAX_COUNT = 1_000_000  # not a setting: the largest number that is taken for a count
_MAX_TOKENS = (
    2_147_483_647  # not a setting: the largest whole number of a 32-bit column
)
_MAX_ROUND = 100  # not a setting: the largest critic round that is taken for one
# Whole numbers of the research run (spec 029), each with its own range. Anything else
# under these names is left out
_RANGES: dict[LogFieldName, tuple[int, int]] = {
    "input_tokens": (0, _MAX_TOKENS),
    "output_tokens": (0, _MAX_TOKENS),
    "cost_micro": (0, _MAX_TOKENS),
    "round": (1, _MAX_ROUND),
    "items": (0, _MAX_COUNT),
    "model_calls": (0, _MAX_COUNT),
    "tool_calls": (0, _MAX_COUNT),
}
# The path of a field that the allowlist refused (spec 026): names of fields in dots and
# `[]` only. A name is code, never data, so a path that is not of this form is left out
_PATH = re.compile(r"[a-z_]+(?:\.[a-z_]+|\[\])*")
_MAX_PATH = 200  # not a setting: the longest path that is taken for one


def safe_fields(
    values: Mapping[str, object],
    allowed: Collection[str],
    models: Collection[str] = (),
) -> dict[LogFieldName, str | int]:
    """Return the supplied fields that are allowed and have an accepted value.

    `models` are the deployment names of the settings: a `model` is kept only when it is
    one of them, whatever its form.
    """
    fields: dict[LogFieldName, str | int] = {}
    for name, (low, high) in _RANGES.items():
        if name in allowed and name in values:
            value = values[name]
            if type(value) is int and low <= value <= high:
                fields[name] = value
    if "model" in allowed and "model" in values:
        model = values["model"]
        if type(model) is str and model in models:
            fields["model"] = model
    for name in COUNT_FIELDS:
        if name in allowed and name in values:
            value = values[name]
            if type(value) is int and 0 <= value <= _MAX_COUNT:
                fields[name] = value
    if "refused_path" in allowed and "refused_path" in values:
        path = values["refused_path"]
        if type(path) is str and len(path) <= _MAX_PATH and _PATH.fullmatch(path):
            fields["refused_path"] = path
    for name, accepted in _ACCEPTED.items():
        if name not in allowed or name not in values:
            continue
        value = values[name]
        # Not `isinstance`, because a subclass can change how it compares
        if type(value) is str and value in accepted:
            fields[name] = value
        elif name == "event":
            fields[name] = _UNKNOWN_EVENT
    return fields


def deployment_names(settings: Settings) -> frozenset[str]:
    """The deployment names of the settings: the only values of the `model` field."""
    agents = settings.models.agents
    return frozenset(getattr(agents, name).model for name in type(agents).model_fields)


def error_type(error: BaseException) -> str | None:
    """Return the class name, unless it is free text. Code can make such a class."""
    name = type(error).__name__
    return name if name.isidentifier() else None
