"""The portfolio assessor: one accepted research result, one bounded tool loop, one
typed outcome (spec 039, contracts/assessment.md).

The agent depends on the `ModelClient` port and on a small port for its tools, never on
the framework. It sends the input that the application built and, as a second message,
the accepted research result as escaped evidence, answers the model's tool requests with
the five assessor tools, and checks the answer in code. Nothing is repaired, re-asked or
retried, and no model text or figure is logged or returned in an end.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from agentic_investment_research.agents.portfolio_assessor.checks import (
    check_assessment,
)
from agentic_investment_research.agents.portfolio_assessor.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.portfolio_assessor.schema import (
    SCHEMA_VERSION,
    Assessment,
)
from agentic_investment_research.agents.research.schema import (
    ResearchResult,
    result_shape,
)
from agentic_investment_research.agents.schema_contract import strict_schema
from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContext,
)
from agentic_investment_research.application.assessor.assessor_evidence import (
    assessor_evidence,
    cited_evidence,
)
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
from agentic_investment_research.application.research.critic_input import (
    escaped_result,
)
from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.settings.settings_models import (
    AgentSettings,
)
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.domain.research.research import (
    Blocked,
    CallMeta,
    Finding,
    InsufficientEvidence,
    Reason,
)
from agentic_investment_research.domain.research.research_checks import (
    EndKind,
    ToolEvidence,
    end_state,
)

AGENT_NAME = AgentName.PORTFOLIO_ASSESSOR.value
_ITEM: Event = "research_item"
_UNEXPECTED: Event = "unexpected_error"
_NO_CALL = "not_called"  # not a setting: the outcome of an item that sent no request
_INVALID_ARGUMENTS = ToolError(
    "invalid_arguments", "The arguments must be a JSON object."
)
_logger = logging.getLogger(__name__)


class AssessorToolsPort(Protocol):
    """What the agent needs of the assessor tools; `AssessorTools` satisfies it."""

    def definitions(self) -> tuple[ToolDefinition, ...]: ...

    def call(self, name: object, arguments: object) -> ToolResult | ToolError: ...


@dataclass(frozen=True)
class Assessed:
    """A validated assessment. `has_gap` says that a tool or the research listed a gap,
    which the category rules read."""

    assessment: Assessment = field(repr=False)
    call: CallMeta
    has_gap: bool


type AssessmentOutcome = Assessed | InsufficientEvidence | Blocked


class _Run:
    """What one item has collected so far. A new one for each item."""

    def __init__(self, input_hash: str, evidence: ToolEvidence) -> None:
        self.input_hash = input_hash
        self.evidence = evidence
        self.model_calls = 0
        self.tool_calls = 0
        self.last: CallResult | None = None
        self.limit: Reason | None = None
        self.evidence_failed = False


def _cited(result: ResearchResult) -> frozenset[str]:
    return frozenset(
        [
            *(each.source_ref for each in result.claims if each.source_ref),
            *(each.source_ref for each in result.key_metrics),
        ]
    )


def _log_error(error: Exception) -> None:
    """The class and the place only: a message can hold what a walker was given."""
    _logger.error(_UNEXPECTED, exc_info=error.with_traceback(None))


class AssessorAgent:
    """Assesses one accepted result. It keeps no state between items."""

    def __init__(
        self,
        client: ModelClient,
        tools: AssessorToolsPort,
        settings: AgentSettings,
        clock: Clock,
    ) -> None:
        self._client = client
        self._tools = tools
        self._settings = settings
        self._clock = clock

    def __repr__(self) -> str:
        return "AssessorAgent()"

    async def run(
        self,
        context: AssessmentContext,
        research: ResearchResult,
        research_evidence: ToolEvidence,
        run_id: int,
        item_id: str,
    ) -> AssessmentOutcome:
        """The outcome of one item. Raises only for a programming error or when a call
        cannot be recorded (`ModelCallError`), never for what a model answered."""
        messages = [
            ChatMessage("user", _json(context.payload)),
            ChatMessage(
                "user",
                _json(
                    {
                        "evidence": {
                            "research_result": escaped_result(
                                research.model_dump(mode="json")
                            )
                        }
                    }
                ),
            ),
        ]
        state = _Run(
            canonical_hash(
                [{"role": each.role, "content": each.content} for each in messages]
            ),
            context.evidence.merge(cited_evidence(research_evidence, _cited(research))),
        )
        await self._loop(run_id, list(messages), state)
        return self._finish(item_id, context, research, state)

    def _request(self, items: list[InputItem]) -> ModelCallRequest:
        return ModelCallRequest(
            agent=AGENT_NAME,
            input=tuple(items),
            instructions=instructions_text(),
            tools=[each.as_json() for each in self._tools.definitions()],
            schema=OutputSchema("Assessment", strict_schema(Assessment)),
        )

    async def _loop(self, run_id: int, items: list[InputItem], state: _Run) -> None:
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
                return
            result = await self._client.call(context, self._request(items))
            state.model_calls += 1
            state.last = result
            if result.outcome is not ModelOutcome.COMPLETED or not result.requests:
                return
            if self._answer_requests(result, items, state, deadline):
                return

    def _answer_requests(
        self,
        result: CallResult,
        items: list[InputItem],
        state: _Run,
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
                self._add_evidence(answer, state)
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
    def _add_evidence(answer: ToolResult, state: _Run) -> None:
        try:
            state.evidence = state.evidence.merge(assessor_evidence(answer.payload))
        except Exception as error:  # a shape that the walker cannot read
            state.evidence_failed = True
            _log_error(error)

    def _finish(
        self,
        item_id: str,
        context: AssessmentContext,
        research: ResearchResult,
        state: _Run,
    ) -> AssessmentOutcome:
        last = state.last
        findings: list[Finding] = []
        assessment: Assessment | None = None
        shape = result_shape(research)
        if state.evidence_failed:
            findings.append(Finding(Reason.CHECK_FAILED, "evidence"))
        if (
            state.limit is None
            and last is not None
            and last.outcome is ModelOutcome.COMPLETED
        ):
            try:
                assessment, found = check_assessment(
                    last.text,
                    input_results=context.payload["portfolio"]["policy"]["results"],
                    evidence=state.evidence,
                    research=shape,
                    as_of=context.as_of,
                )
                findings.extend(found)
            except Exception as error:  # a check that raises never passes
                _log_error(error)
                findings.append(Finding(Reason.CHECK_FAILED, "assessment"))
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
        outcome: AssessmentOutcome
        if end.kind is EndKind.RESEARCHED and assessment is not None:
            outcome = Assessed(
                assessment, call, bool(state.evidence.gaps or shape.unknowns)
            )
        elif end.kind is EndKind.BLOCKED:
            categories = () if last is None else last.categories
            outcome = Blocked(item_id, categories, call)
        else:
            reasons = end.reasons or (Finding(Reason.CHECK_FAILED, "result"),)
            outcome = InsufficientEvidence(item_id, reasons, end.gaps, call)
        self._log(outcome)
        return outcome

    @staticmethod
    def _log(outcome: AssessmentOutcome) -> None:
        """Names, counts and codes only, never a value or a text."""
        if isinstance(outcome, Assessed):
            _logger.info(_ITEM, extra={"outcome": "ok", "agent": AGENT_NAME})
        elif isinstance(outcome, Blocked):
            _logger.info(_ITEM, extra={"outcome": "blocked", "agent": AGENT_NAME})
        else:
            for each in outcome.reasons:
                _logger.info(
                    _ITEM,
                    extra={
                        "outcome": "failed",
                        "reason": each.reason.value,
                        "agent": AGENT_NAME,
                    },
                )


def _json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
