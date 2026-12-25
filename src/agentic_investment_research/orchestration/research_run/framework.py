"""The workflow graph of one item, on the Agent Framework's engine (ADR-0022).

The only file of `orchestration/` that imports `agent_framework`. The executors do nothing
but call the framework-free functions of `steps.py` and pass a message on: all behaviour,
and the one rule for the loop, are there and in `domain.critic_loop`. The engine makes no
model call; every call is ours, through the `ModelClient` port.
"""

from dataclasses import dataclass

from agent_framework import (
    Executor,
    Workflow,
    WorkflowBuilder,
    WorkflowContext,
    handler,
)

from agentic_investment_research.agents.critic.agent import Critiqued
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemInsufficient,
    ItemResult,
    Stage,
)
from agentic_investment_research.domain.research.research import Researched
from agentic_investment_research.orchestration.research_run.steps import (
    Accept,
    Ended,
    ItemState,
    SendBack,
    Steps,
    assess_step,
    critic_step,
    decide_step,
    finish,
    research_step,
)


@dataclass
class Start:
    """An item to research (again, after a send-back)."""

    state: ItemState


@dataclass
class ToCritic:
    state: ItemState
    researched: Researched[ResearchResult]


@dataclass
class ToDecide:
    state: ItemState
    critiqued: Critiqued
    researched: Researched[ResearchResult]


@dataclass
class ToAssess:
    state: ItemState
    accepted: Accept
    researched: Researched[ResearchResult]


@dataclass
class Done:
    """An end of the item, and the stage it happened in."""

    state: ItemState
    end: Ended
    stage: Stage


class Research(Executor):
    def __init__(self, steps: Steps) -> None:
        super().__init__(id="research")
        self._steps = steps

    @handler
    async def run(
        self, message: Start, context: WorkflowContext[ToCritic | Done]
    ) -> None:
        state = message.state
        outcome = await research_step(self._steps, state)
        if isinstance(outcome, Researched):
            await context.send_message(ToCritic(state, outcome))
        else:
            await context.send_message(Done(state, outcome, Stage.RESEARCH))


class Critique(Executor):
    def __init__(self, steps: Steps) -> None:
        super().__init__(id="critique")
        self._steps = steps

    @handler
    async def run(
        self, message: ToCritic, context: WorkflowContext[ToDecide | Done]
    ) -> None:
        outcome = await critic_step(self._steps, message.state, message.researched)
        if isinstance(outcome, Critiqued):
            await context.send_message(
                ToDecide(message.state, outcome, message.researched)
            )
        else:
            await context.send_message(Done(message.state, outcome, Stage.CRITIC))


class Decide(Executor):
    def __init__(self, steps: Steps) -> None:
        super().__init__(id="decide")
        self._steps = steps

    @handler
    async def run(
        self, message: ToDecide, context: WorkflowContext[Start | ToAssess | Done]
    ) -> None:
        end = decide_step(
            self._steps, message.state, message.critiqued, message.researched
        )
        if isinstance(end, SendBack):
            await context.send_message(Start(message.state))
        elif isinstance(end, Accept):
            await context.send_message(ToAssess(message.state, end, message.researched))
        else:
            await context.send_message(Done(message.state, end, Stage.CRITIC))


class Assess(Executor):
    def __init__(self, steps: Steps) -> None:
        super().__init__(id="assess")
        self._steps = steps

    @handler
    async def run(self, message: ToAssess, context: WorkflowContext[Done]) -> None:
        end = await assess_step(
            self._steps, message.state, message.accepted, message.researched
        )
        await context.send_message(Done(message.state, end, Stage.ASSESSOR))


class Finish(Executor):
    def __init__(self, steps: Steps) -> None:
        super().__init__(id="finish")
        self._steps = steps

    @handler
    async def run(
        self,
        message: Done,
        context: WorkflowContext[
            Done, ItemAccepted[object] | ItemInsufficient | ItemBlocked
        ],
    ) -> None:
        await context.yield_output(
            finish(self._steps, message.state, message.end, message.stage)
        )


_SUPERSTEPS_PER_ROUND = 3  # not a setting: research, critique and decide
_SUPERSTEP_MARGIN = 10  # not a setting: assess, finish and room to spare


def max_supersteps(max_rounds: int) -> int:
    """The engine's limit of iterations for an item: every round of the limit, the first
    run included, takes three supersteps, so the limit of `policy.max_critic_rounds`
    ends the loop (as `critic_rejected`) and never the engine's own default limit."""
    return _SUPERSTEPS_PER_ROUND * (max_rounds + 1) + _SUPERSTEP_MARGIN


def build_item_workflow(steps: Steps) -> Workflow:
    """The graph: research, critique, decide, assess (after an accept) and finish."""
    research, critique = Research(steps), Critique(steps)
    decide, assess, last = Decide(steps), Assess(steps), Finish(steps)
    return (
        WorkflowBuilder(
            max_iterations=max_supersteps(steps.max_rounds), start_executor=research
        )
        .add_edge(research, critique, condition=lambda m: isinstance(m, ToCritic))
        .add_edge(research, last, condition=lambda m: isinstance(m, Done))
        .add_edge(critique, decide, condition=lambda m: isinstance(m, ToDecide))
        .add_edge(critique, last, condition=lambda m: isinstance(m, Done))
        .add_edge(decide, research, condition=lambda m: isinstance(m, Start))
        .add_edge(decide, assess, condition=lambda m: isinstance(m, ToAssess))
        .add_edge(decide, last, condition=lambda m: isinstance(m, Done))
        .add_edge(assess, last)
        .build()
    )


async def run_item_workflow(steps: Steps, state: ItemState) -> ItemResult:
    """Run one item through its graph and return its typed result."""
    result = await build_item_workflow(steps).run(Start(state))
    outputs = result.get_outputs()
    if len(outputs) != 1:
        raise RuntimeError("the item workflow gave no single result")
    item: ItemResult = outputs[0]
    return item
