"""The research run: items in order, one workflow each (spec 029, contracts/workflow.md).

All behaviour is in framework-free code: the steps of `steps.py` and, for the shape of a
run, this module. The workflow engine only moves an item from one step to the next.
"""

import logging
from collections.abc import Sequence
from datetime import datetime

from agentic_investment_research.agents.critic.agent import CriticAgent
from agentic_investment_research.agents.portfolio_assessor.agent import AssessorAgent
from agentic_investment_research.agents.research.agent import ResearchAgent
from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContextSource,
)
from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event, Outcome
from agentic_investment_research.application.models.model_calls import (
    ModelCallError,
    ModelUnavailable,
)
from agentic_investment_research.application.models.spans import (
    AgentRuns,
    NoAgentRuns,
    NoSpans,
    SpanHandle,
    Spans,
)
from agentic_investment_research.application.models.traced import RunAccumulator
from agentic_investment_research.application.research.item_facts import ItemFactsSource
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemInsufficient,
    ItemResult,
    RunResult,
    RunSummary,
)
from agentic_investment_research.orchestration.research_run.framework import (
    run_item_workflow,
)
from agentic_investment_research.orchestration.research_run.steps import (
    ItemState,
    ResearchItem,
    Steps,
    failed,
    item_result_name,
    reached_budget,
    refused,
    result_reasons,
    skipped,
    unavailable,
)

_logger = logging.getLogger(__name__)
_ITEM: Event = "research_run_item"
_FINISHED: Event = "research_run_finished"
_OK: Outcome = "ok"
_ITEM_OUTCOMES: dict[str, Outcome] = {"accepted": "ok", "blocked": "blocked"}
_MS_PER_SECOND = 1000  # not a setting: a unit


class ResearchRun:
    """Runs research, the critic and, after an accept, the assessor for each item, in
    the order given.

    `max_rounds` is `policy.max_critic_rounds`, read by the composition; no caller can
    pass another value to `run`. It raises only for a programming error or when slice 2
    cannot record a call (`ModelCallError`), never for what a model or a tool did.

    The `accumulator` is the one that the traced client and tools of the composition add
    to; it is reset at the start of each run and read for the totals of the result.
    """

    def __init__(
        self,
        research: ResearchAgent,
        critic: CriticAgent,
        assessor: AssessorAgent,
        context: AssessmentContextSource,
        facts: ItemFactsSource,
        max_rounds: int,
        clock: Clock,
        spans: Spans | None = None,
        accumulator: RunAccumulator | None = None,
        agent_runs: AgentRuns | None = None,
    ) -> None:
        self._spans = spans if spans is not None else NoSpans()
        self._steps = Steps(
            research,
            critic,
            assessor,
            context,
            facts,
            max_rounds,
            self._spans,
            agent_runs if agent_runs is not None else NoAgentRuns(),
        )
        self._accumulator = accumulator if accumulator is not None else RunAccumulator()
        self._clock = clock

    def __repr__(self) -> str:
        return "ResearchRun()"

    @property
    def max_rounds(self) -> int:
        """The limit of send-backs, as the composition read it from the settings."""
        return self._steps.max_rounds

    def _now(self) -> datetime:
        return self._clock.now()

    def _elapsed_ms(self, since: datetime) -> int:
        return max(0, int((self._now() - since).total_seconds() * _MS_PER_SECOND))

    async def run(self, items: Sequence[ResearchItem], run_id: int) -> RunResult:
        self._accumulator.reset()
        started = self._now()
        results: list[ItemResult] = []
        capped = False  # set when a call ends at the budget cap (REQ-014)
        with self._spans.span("workflow") as workflow:
            for item in items:
                if capped:
                    results.append(self._skipped(item, run_id))
                else:
                    results.append(await self._item(item, run_id))
                    capped = reached_budget(results[-1])
            summary = self._summary(results, self._elapsed_ms(started))
            workflow.set(**_totals(summary), outcome=_OK)
        _logger.info(_FINISHED, extra={**_totals(summary), "outcome": _OK})
        return RunResult(tuple(results), summary)

    def _skipped(self, item: ResearchItem, run_id: int) -> ItemResult:
        started = self._now()
        with self._spans.span("item") as span:
            result = skipped(self._steps, ItemState(item, run_id))
            self._end(span, result, started)
        return result

    async def _item(self, item: ResearchItem, run_id: int) -> ItemResult:
        """One item inside its own failure boundary (REQ-017): an unexpected error ends
        only this item. A call that could not be recorded stops the whole run."""
        state = ItemState(item, run_id)
        started = self._now()
        with self._spans.span("item") as span:
            try:
                result = refused(self._steps, state) or await run_item_workflow(
                    self._steps, state
                )
            except ModelCallError:
                raise
            except ModelUnavailable as error:
                self._accumulator.failures += 1
                result = unavailable(self._steps, state, error)
            except Exception as error:
                self._accumulator.failures += 1
                result = failed(self._steps, state, error)
            self._end(span, result, started)
        return result

    def _end(self, span: SpanHandle, result: ItemResult, started: datetime) -> None:
        """The fields of an item's span and its log lines: names and counts only."""
        name = item_result_name(result)
        rounds = 0 if isinstance(result, ItemBlocked) else result.rounds
        fields: dict[str, str | int] = {
            "item_result": name,
            "outcome": _ITEM_OUTCOMES.get(name, "failed"),
            "duration_ms": self._elapsed_ms(started),
        }
        if rounds >= 1:
            fields["round"] = rounds
        reasons = result_reasons(result)
        if reasons:
            fields["reason"] = reasons[0]
        span.set(**fields)
        # One line for each reason of an item that was not accepted, else one line
        for reason in reasons or (None,):
            extra = {**fields, **({} if reason is None else {"reason": reason})}
            _logger.info(_ITEM, extra=extra)

    def _summary(self, results: Sequence[ItemResult], duration_ms: int) -> RunSummary:
        total = self._accumulator
        return RunSummary(
            items=len(results),
            accepted=sum(isinstance(each, ItemAccepted) for each in results),
            insufficient=sum(isinstance(each, ItemInsufficient) for each in results),
            blocked=sum(isinstance(each, ItemBlocked) for each in results),
            duration_ms=duration_ms,
            input_tokens=total.input_tokens,
            output_tokens=total.output_tokens,
            cost_micro=total.cost_micro,
            model_calls=total.model_calls,
            tool_calls=total.tool_calls,
            failures=total.failures,
        )


def _totals(summary: RunSummary) -> dict[str, str | int]:
    """The totals of a run as fields of the table: counts, tokens and cost only."""
    return {
        "items": summary.items,
        "input_tokens": summary.input_tokens,
        "output_tokens": summary.output_tokens,
        "cost_micro": summary.cost_micro,
        "model_calls": summary.model_calls,
        "tool_calls": summary.tool_calls,
        "failed": summary.failures,
        "duration_ms": summary.duration_ms,
    }
