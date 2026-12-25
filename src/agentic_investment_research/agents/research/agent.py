"""The research agent: one item, one bounded tool loop, one outcome (spec 027).

The agent depends on the `ModelClient` port and on a small port for the tools, never on
the framework. It builds the first input from the trigger and the profile through the
allowlist, answers the model's tool requests with slice 5's tools, and when the model
gives its answer it parses it, runs every check in code and asks `end_state` how the item
ends. Nothing is repaired, retried or re-asked, and no model text is stored, logged or
returned in an outcome (REQ-012, REQ-023).
"""

import json
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from agentic_investment_research.agents.research.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.research.review import (
    ReviewNote,
    review_message,
)
from agentic_investment_research.agents.research.schema import (
    SCHEMA_VERSION,
    Claim,
    KeyMetric,
    Point,
    ResearchResult,
    result_shape,
)
from agentic_investment_research.agents.schema_contract import strict_schema
from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import AgentName, Event
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ChatMessage,
    InputItem,
    ModelCallRequest,
    ModelClient,
    OutputSchema,
    ToolCallItem,
    ToolResultItem,
    canonical_hash,
)
from agentic_investment_research.application.research.research_tool_evidence import (
    ResearchToolsPort,
    collect_evidence,
    payload_isin,
    trigger_evidence,
)
from agentic_investment_research.application.research.research_tools import (
    ToolError,
    ToolResult,
    enforce_prompt_payload,
)
from agentic_investment_research.application.research.research_trigger import (
    prompt_payload,
)
from agentic_investment_research.application.settings.settings_models import (
    AgentSettings,
)
from agentic_investment_research.domain.allowlist import DisallowedField
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.domain.research.research import (
    Blocked,
    CallMeta,
    Finding,
    InstrumentProfile,
    InsufficientEvidence,
    Reason,
    Researched,
    Trigger,
    validate_trigger,
)
from agentic_investment_research.domain.research.research_checks import (
    EndKind,
    ToolEvidence,
    end_state,
    run_checks,
)

AGENT_NAME = AgentName.RESEARCH.value
type ResearchOutcome = Researched[ResearchResult] | InsufficientEvidence | Blocked

_logger = logging.getLogger(__name__)
_ITEM: Event = "research_item"
_UNEXPECTED: Event = "unexpected_error"
_OUTPUT_PATH = "output"  # not a setting: the path of an answer that is not JSON
_UNKNOWN_PATH = "?"  # not a setting: a path segment that is not a field of the schema
_PROMPT_PREFIX = "prompt."  # not a setting: the path of a field the allowlist refused
_NO_CALL = "not_called"  # not a setting: the outcome of an item that sent no request
_INVALID_ARGUMENTS = ToolError(
    "invalid_arguments", "The arguments must be a JSON object."
)
_FIELD_NAMES = frozenset(
    name
    for model in (ResearchResult, Claim, Point, KeyMetric)
    for name in model.model_fields
)


def _schema_path(location: tuple[int | str, ...]) -> str:
    """The path of a schema failure: field names of the schema and positions only. A name
    that the model made up is never repeated."""
    path = ""
    for part in location:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            name = part if part in _FIELD_NAMES else _UNKNOWN_PATH
            path += f".{name}" if path else name
    return path or _OUTPUT_PATH


def _parse(text: str | None) -> tuple[ResearchResult | None, tuple[Finding, ...]]:
    """The answer as a `ResearchResult`, or `schema_invalid` with field paths only."""
    if text is None:
        return None, (Finding(Reason.SCHEMA_INVALID, _OUTPUT_PATH),)
    try:
        return ResearchResult.model_validate_json(text), ()
    except ValidationError as error:
        paths = dict.fromkeys(
            _schema_path(each["loc"]) for each in error.errors(include_input=False)
        )
        return None, tuple(Finding(Reason.SCHEMA_INVALID, path) for path in paths)


class ResearchAgent:
    """Researches one trigger. It keeps no state between items."""

    def __init__(
        self,
        client: ModelClient,
        tools: ResearchToolsPort,
        settings: AgentSettings,
        clock: Clock,
    ) -> None:
        self._client = client
        self._tools = tools
        self._settings = settings
        self._clock = clock

    def __repr__(self) -> str:
        return "ResearchAgent()"

    async def run(
        self,
        trigger: Trigger,
        profile: InstrumentProfile,
        run_id: int,
        review: ReviewNote | None = None,
    ) -> ResearchOutcome:
        """The outcome of one item: a validated result, "Insufficient evidence" with
        reasons, or a block. Raises only for a programming error or when slice 2 cannot
        record a call (`ModelCallError`), never for what a model answered.

        A `review` is a critic's note for a run after a send-back: one more marked
        message. It changes no tool, schema, limit or check (spec 029, REQ-008)."""
        invalid = validate_trigger(trigger)
        if profile.isin != trigger.instrument and not invalid:
            invalid = (Finding(Reason.INVALID_TRIGGER, "profile.isin"),)
        if invalid:
            return self._ended(trigger, _Run(), invalid)
        text = self._first_input(trigger, profile)
        if isinstance(text, Finding):
            return self._ended(trigger, _Run(), (text,))
        return await self._loop(trigger, run_id, text, review)

    # -- the input --------------------------------------------------------------------

    def _first_input(
        self, trigger: Trigger, profile: InstrumentProfile
    ) -> str | Finding:
        payload = prompt_payload(trigger, profile, self._tools.narrowing)
        try:
            enforce_prompt_payload(payload, self._tools.narrowing)
        except DisallowedField as refused:
            return Finding(Reason.CHECK_FAILED, f"{_PROMPT_PREFIX}{refused.path}")
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    def _request(self, items: list[InputItem]) -> ModelCallRequest:
        return ModelCallRequest(
            agent=AGENT_NAME,
            input=tuple(items),
            instructions=instructions_text(),
            tools=[each.as_json() for each in self._tools.definitions()],
            schema=OutputSchema(
                "ResearchResult",
                strict_schema(ResearchResult),
            ),
        )

    # -- the loop ---------------------------------------------------------------------

    async def _loop(
        self, trigger: Trigger, run_id: int, text: str, review: ReviewNote | None
    ) -> ResearchOutcome:
        messages = [ChatMessage("user", text)]
        if review is not None:
            messages.append(ChatMessage("user", review_message(review)))
        items: list[InputItem] = list(messages)
        state = _Run(
            input_hash=canonical_hash(
                [{"role": each.role, "content": each.content} for each in messages]
            ),
            evidence=trigger_evidence(trigger),
        )
        context = CallContext(
            run_id,
            AGENT_NAME,
            INSTRUCTIONS_VERSION,
            instructions_hash(),
            SCHEMA_VERSION,
        )
        deadline = self._clock.now() + timedelta(
            seconds=float(self._settings.timeout_seconds)
        )
        while True:
            if self._clock.now() >= deadline:
                state.limit = Reason.TIMEOUT
                break
            result = await self._client.call(context, self._request(items))
            state.model_calls += 1
            state.last = result
            if result.outcome is not ModelOutcome.COMPLETED or not result.requests:
                break
            if self._answer_requests(trigger, result, items, state, deadline):
                break
        return self._finish(trigger, state)

    def _answer_requests(
        self,
        trigger: Trigger,
        result: CallResult,
        items: list[InputItem],
        state: "_Run",
        deadline: datetime,
    ) -> bool:
        """Run the model's tool requests in order. True when a limit ended the item."""
        for request in result.requests:
            if state.tool_calls >= int(self._settings.max_tool_calls):
                state.limit = Reason.TOOL_LIMIT
                return True
            if self._clock.now() >= deadline:
                state.limit = Reason.TIMEOUT
                return True
            answer = self._run_tool(request.name, request.arguments)
            state.tool_calls += 1
            if isinstance(answer, ToolResult):
                self._add_evidence(trigger, answer, state)
            items.append(ToolCallItem(request.call_id, request.name, request.arguments))
            items.append(ToolResultItem(request.call_id, answer.json()))
        return False

    def _run_tool(self, name: str, arguments: str) -> ToolResult | ToolError:
        try:
            parsed = json.loads(arguments)
        except ValueError:
            return _INVALID_ARGUMENTS
        return self._tools.call(name, parsed)

    @staticmethod
    def _add_evidence(trigger: Trigger, answer: ToolResult, state: "_Run") -> None:
        """Only a result about the item's own instrument is evidence. A result about
        another instrument is left out whole, whatever its source references say."""
        if payload_isin(answer.payload) != trigger.instrument:
            return
        state.payloads.append(answer.payload)
        try:
            state.evidence = state.evidence.merge(collect_evidence(answer.payload))
        except Exception as error:  # a conflict or a shape that the walker cannot read
            state.evidence_failed = True
            _log_check_error(error)

    # -- the end ----------------------------------------------------------------------

    def _finish(self, trigger: Trigger, state: "_Run") -> ResearchOutcome:
        last = state.last
        findings: list[Finding] = []
        result: ResearchResult | None = None
        if state.evidence_failed:
            findings.append(Finding(Reason.CHECK_FAILED, "evidence"))
        if (
            state.limit is None
            and last is not None
            and last.outcome is ModelOutcome.COMPLETED
        ):
            result, schema = _parse(last.text)
            findings.extend(schema)
            if result is not None:
                findings.extend(
                    run_checks(
                        result_shape(result),
                        state.evidence,
                        on_error=_log_check_error,
                    )
                )
        return self._ended(trigger, state, tuple(findings), result)

    def _ended(
        self,
        trigger: Trigger,
        state: "_Run",
        findings: tuple[Finding, ...],
        result: ResearchResult | None = None,
    ) -> ResearchOutcome:
        last = state.last
        end = end_state(
            last.outcome if last is not None else ModelOutcome.COMPLETED,
            findings,
            gaps=state.evidence.gaps,
            failure=None if last is None else last.failure_reason,
            limit=state.limit,
        )
        call = CallMeta(
            agent=AGENT_NAME,
            version=INSTRUCTIONS_VERSION,
            instructions_hash=instructions_hash(),
            schema_version=SCHEMA_VERSION,
            input_hash=state.input_hash,
            model_calls=state.model_calls,
            tool_calls=state.tool_calls,
            outcome=_NO_CALL if last is None else last.outcome.value,
        )
        outcome: ResearchOutcome
        if end.kind is EndKind.RESEARCHED and result is not None:
            outcome = Researched(result, call, tuple(state.payloads))
        elif end.kind is EndKind.BLOCKED:
            categories = () if last is None else last.categories
            outcome = Blocked(trigger.id, categories, call)
        else:
            reasons = end.reasons or (Finding(Reason.CHECK_FAILED, "result"),)
            outcome = InsufficientEvidence(trigger.id, reasons, end.gaps, call)
        self._log(outcome)
        return outcome

    @staticmethod
    def _log(outcome: ResearchOutcome) -> None:
        """Names, counts and codes, never a value or a text: one line for an item, and
        for an item that lacks evidence one line for each of its reasons."""
        if isinstance(outcome, Researched):
            _logger.info(_ITEM, extra={"outcome": "ok"})
        elif isinstance(outcome, Blocked):
            _logger.info(_ITEM, extra={"outcome": "blocked"})
        else:
            for each in outcome.reasons:
                extra: dict[str, object] = {
                    "outcome": "failed",
                    "reason": each.reason.value,
                    "gaps": len(outcome.gaps),
                }
                if each.path.startswith(_PROMPT_PREFIX):
                    # The path of a refused field, which is a name and never a value
                    extra["refused_path"] = each.path.removeprefix(_PROMPT_PREFIX)
                _logger.info(_ITEM, extra=extra)


def _log_check_error(error: Exception) -> None:
    """A check or the evidence walker that raised: the class and the place only. The message of a bug can hold
    anything the check was given, so the log formatter drops it and so does this."""
    _logger.error(_UNEXPECTED, exc_info=error.with_traceback(None))


class _Run:
    """What one item has collected so far. A new one for each item."""

    def __init__(
        self, input_hash: str = "", evidence: ToolEvidence | None = None
    ) -> None:
        self.input_hash = input_hash
        self.evidence = evidence if evidence is not None else ToolEvidence()
        self.model_calls = 0
        self.tool_calls = 0
        self.last: CallResult | None = None
        self.limit: Reason | None = None
        self.evidence_failed = False
        self.payloads: list[Mapping[str, Any]] = []
