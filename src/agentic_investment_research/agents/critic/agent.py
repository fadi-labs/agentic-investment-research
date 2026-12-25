"""The critic agent: one call, no tools, one typed outcome (spec 029, contracts/critique.md).

The agent depends on the `ModelClient` port, never on the framework. It reviews a validated
research result and the evidence it cited, parses the answer against the strict schema,
checks that a `revise` or a `reject` names an issue, and asks spec 027's `end_state` how the
review ends. Nothing is repaired, re-asked or retried, and no model text is logged, stored
or returned in an end (REQ-001 to REQ-004).
"""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from agentic_investment_research.agents.critic.instructions import (
    INSTRUCTIONS_VERSION,
    instructions_hash,
    instructions_text,
)
from agentic_investment_research.agents.critic.schema import (
    SCHEMA_VERSION,
    CritiqueResult,
    Issue,
)
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.agents.schema_contract import strict_schema
from agentic_investment_research.application.log_fields import AgentName, Event
from agentic_investment_research.application.models.model_calls import (
    CallContext,
    CallResult,
    ChatMessage,
    ModelCallRequest,
    ModelClient,
    OutputSchema,
    canonical_hash,
)
from agentic_investment_research.application.research.critic_input import critic_payload
from agentic_investment_research.domain.allowlist import DisallowedField, Narrowing
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.domain.research.critic_loop import (
    IssueType,
    Verdict,
    validate_issues,
)
from agentic_investment_research.domain.research.research import (
    Blocked,
    CallMeta,
    Finding,
    InsufficientEvidence,
    Reason,
)
from agentic_investment_research.domain.research.research_checks import (
    EndKind,
    end_state,
)

AGENT_NAME = AgentName.CRITIC.value
_ITEM: Event = "research_item"
_OUTPUT_PATH = "output"  # not a setting: the path of an answer that is not JSON
_UNKNOWN_PATH = "?"  # not a setting: a path segment that is not a field of the schema
_PROMPT_PREFIX = "prompt."  # not a setting: the path of a field the allowlist refused
_FIELD_NAMES = frozenset(
    name for model in (CritiqueResult, Issue) for name in model.model_fields
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Critiqued:
    # `result.issues[].detail` is model text: not in a `repr`
    result: CritiqueResult = field(repr=False)
    call: CallMeta

    @property
    def verdict(self) -> Verdict:
        return Verdict(self.result.verdict)

    @property
    def issue_types(self) -> tuple[IssueType, ...]:
        return tuple(IssueType(each.type) for each in self.result.issues)


type CritiqueOutcome = Critiqued | InsufficientEvidence | Blocked


def _schema_path(location: tuple[int | str, ...]) -> str:
    """Field names of the schema and positions only: a name the model made up is never
    repeated."""
    path = ""
    for part in location:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            name = part if part in _FIELD_NAMES else _UNKNOWN_PATH
            path += f".{name}" if path else name
    return path or _OUTPUT_PATH


def _unknown_values(critique: CritiqueResult) -> tuple[Finding, ...]:
    """A verdict or an issue type that the domain does not know, as `critique_invalid`
    with the field's path. The schema and the domain enums are tested to agree, so this
    only guards against a drift: it ends the item in a typed way rather than raising."""
    found: list[Finding] = []
    if critique.verdict not in Verdict:
        found.append(Finding(Reason.CRITIQUE_INVALID, "verdict"))
    for index, each in enumerate(critique.issues):
        if each.type not in IssueType:
            found.append(Finding(Reason.CRITIQUE_INVALID, f"issues[{index}].type"))
    return tuple(found)


def _parse(text: str | None) -> tuple[CritiqueResult | None, tuple[Finding, ...]]:
    if text is None:
        return None, (Finding(Reason.CRITIQUE_INVALID, _OUTPUT_PATH),)
    try:
        critique = CritiqueResult.model_validate_json(text)
    except ValidationError as error:
        paths = dict.fromkeys(
            _schema_path(each["loc"]) for each in error.errors(include_input=False)
        )
        return None, tuple(Finding(Reason.CRITIQUE_INVALID, path) for path in paths)
    unknown = _unknown_values(critique)
    return (None, unknown) if unknown else (critique, ())


class CriticAgent:
    """Reviews one research result. It keeps no state between items."""

    def __init__(self, client: ModelClient, narrowing: Narrowing) -> None:
        # The model, limits and effort of `models.agents.critic` are applied by the
        # client from `request.agent`: nothing of them is set here
        self._client = client
        self._narrowing = narrowing

    def __repr__(self) -> str:
        return "CriticAgent()"

    async def run(
        self,
        result: ResearchResult,
        evidence_items: Sequence[Mapping[str, Any]],
        run_id: int,
        item_id: str,
    ) -> CritiqueOutcome:
        """The outcome of one review. Raises only for a programming error or when slice 2
        cannot record a call (`ModelCallError`), never for what a model answered."""
        try:
            payload = critic_payload(
                result.model_dump(mode="json"), evidence_items, self._narrowing
            )
        except DisallowedField as refused:
            finding = Finding(Reason.CHECK_FAILED, f"{_PROMPT_PREFIX}{refused.path}")
            return self._ended(item_id, None, 0, "", (finding,), None)
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        input_hash = canonical_hash([{"role": "user", "content": text}])
        context = CallContext(
            run_id,
            AGENT_NAME,
            INSTRUCTIONS_VERSION,
            instructions_hash(),
            SCHEMA_VERSION,
        )
        request = ModelCallRequest(
            agent=AGENT_NAME,
            input=(ChatMessage("user", text),),
            instructions=instructions_text(),
            tools=(),
            schema=OutputSchema("CritiqueResult", strict_schema(CritiqueResult)),
        )
        call = await self._client.call(context, request)
        critique: CritiqueResult | None = None
        findings: tuple[Finding, ...] = ()
        if call.outcome is ModelOutcome.COMPLETED:
            critique, findings = _parse(call.text)
            if critique is not None:
                findings = validate_issues(
                    Verdict(critique.verdict),
                    [IssueType(each.type) for each in critique.issues],
                )
        return self._ended(item_id, call, 1, input_hash, findings, critique)

    def _ended(
        self,
        item_id: str,
        call: CallResult | None,
        model_calls: int,
        input_hash: str,
        findings: tuple[Finding, ...],
        critique: CritiqueResult | None,
    ) -> CritiqueOutcome:
        end = end_state(
            call.outcome if call is not None else ModelOutcome.COMPLETED,
            findings,
            failure=None if call is None else call.failure_reason,
        )
        meta = CallMeta(
            agent=AGENT_NAME,
            version=INSTRUCTIONS_VERSION,
            instructions_hash=instructions_hash(),
            schema_version=SCHEMA_VERSION,
            input_hash=input_hash,
            model_calls=model_calls,
            tool_calls=0,
            outcome="not_called" if call is None else call.outcome.value,
        )
        outcome: CritiqueOutcome
        if end.kind is EndKind.RESEARCHED and critique is not None:
            outcome = Critiqued(critique, meta)
        elif end.kind is EndKind.BLOCKED:
            outcome = Blocked(item_id, () if call is None else call.categories, meta)
        else:
            reasons = end.reasons or (Finding(Reason.CHECK_FAILED, "result"),)
            outcome = InsufficientEvidence(item_id, reasons, (), meta)
        self._log(outcome)
        return outcome

    @staticmethod
    def _log(outcome: CritiqueOutcome) -> None:
        """Names, counts and codes only, never a value or a text."""
        if isinstance(outcome, Critiqued):
            _logger.info(
                _ITEM,
                extra={
                    "outcome": "ok",
                    "agent": AGENT_NAME,
                    "verdict": outcome.verdict.value,
                },
            )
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
