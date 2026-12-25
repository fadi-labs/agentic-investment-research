"""The recorded cases of the research run and the critic, and the harness that runs them
(spec 029).

Every case is a made-up conversation: the requests are what the real framework client
sends for the agents, and the answers are written here. `write_all` records them under
`tests/fixtures/synthetic/recordings/agents/research_run/` (research then critic, the
whole run) and `.../critic/` (the critic alone, on the normal research result). A test
checks that the files on disk are the ones this module makes, so a change of the
instructions, the tools or the schemas shows up as a failing test and a one-line
re-recording:

    uv run python -m tests.support.research_run_cases

No real data is used and no model or network is called.
"""

import asyncio
import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from agentic_investment_research.agents.critic.agent import CriticAgent, CritiqueOutcome
from agentic_investment_research.agents.portfolio_assessor.agent import AssessorAgent
from agentic_investment_research.agents.research.agent import ResearchAgent
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.application.research.item_facts import ItemFactsReader
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import ModelTransport
from agentic_investment_research.domain.research.item_results import RunResult
from agentic_investment_research.domain.research.research import Trigger
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from agentic_investment_research.interfaces.composition import make_research_run
from agentic_investment_research.orchestration.research_run.run import ResearchRun
from agentic_investment_research.orchestration.research_run.steps import ResearchItem
from tests.paths import TESTS
from tests.support.assessment_fakes import assessment_json, assessment_parts
from tests.support.model_fakes import FakeCallStore, make_rig
from tests.support.model_fakes import Rig as ModelRig
from tests.support.research_agent_cases import (
    CASES,
    ENDPOINT,
    PROFILE,
    SIX,
    TRIGGER,
    Answer,
    Capture,
    Refs,
    ask,
    blocked,
    case_rig,
    filtered,
    incomplete,
    normal_result,
    refs_of,
    refusal,
    says,
    says_result,
    tool_calls,
)
from tests.support.research_agent_fakes import tool_payload
from tests.support.research_fakes import Rig, shipped_settings
from tests.support.research_run_fakes import Sink, command_span, critique_json, issue

AGENTS = TESTS / "fixtures/synthetic/recordings/agents"
RUN_RECORDINGS = AGENTS / "research_run"
CRITIC_RECORDINGS = AGENTS / "critic"


def critic_answer(verdict: str, *issues: Mapping[str, str]) -> Answer:
    return says(critique_json(verdict, *issues))


def assessed_answer(category: str = "watch") -> Answer:
    """A sound answer of the assessor for the researched instrument."""
    payload = assessment_parts().context(PROFILE).payload
    return says(assessment_json(payload, category))


def trigger_with(identifier: str) -> Trigger:
    return replace(TRIGGER, id=identifier)


def refs_for(refs: Refs, identifier: str) -> Refs:
    """The references of another item over the same instrument."""
    return replace(refs, trigger=f"trigger:{identifier}")


def item(identifier: str = "t-1") -> ResearchItem:
    return ResearchItem(trigger_with(identifier), PROFILE)


# -- The cases ------------------------------------------------------------------------


@dataclass(frozen=True)
class RunCase:
    """A made-up conversation of a whole run: the answers of both agents in call order."""

    name: str
    description: str
    answers: Callable[[Refs], Sequence[Answer]]
    item_ids: tuple[str, ...] = ("t-1",)
    edit: Callable[[Rig], None] | None = None
    # The month's spend that each model call finds, in order (the last repeats): the
    # real guard ends a call at the cap without sending a request
    spend: tuple[Decimal, ...] = ()


@dataclass(frozen=True)
class CriticCase:
    """A made-up conversation of the critic alone, over the normal research result."""

    name: str
    description: str
    answer: Answer


def _researched(r: Refs) -> list[Answer]:
    return [ask(*SIX), says_result(normal_result(r))]


def _normal(r: Refs) -> list[Answer]:
    return [*_researched(r), critic_answer("accept"), assessed_answer()]


def _with_a_tool(r: Refs) -> list[Answer]:
    """As `_normal`, with one tool call of the assessor before its answer."""
    return [
        *_researched(r),
        critic_answer("accept"),
        tool_calls(("get_exposure", {})),
        assessed_answer(),
    ]


def _two_items(r: Refs) -> list[Answer]:
    second = refs_for(r, "t-2")
    return [*_normal(r), *_normal(second)]


def _revised(r: Refs) -> Answer:
    """The result of the run after a send-back: the normal one, less confident."""
    return says_result({**normal_result(r), "confidence": "low"})


def _revise(r: Refs) -> list[Answer]:
    return [
        *_researched(r),
        critic_answer("revise", issue("overconfidence", "The confidence is too high.")),
    ]


RUN_CASES: dict[str, RunCase] = {
    "normal": RunCase(
        "normal",
        "Research gives a valid result, the critic accepts it, the assessor answers",
        _with_a_tool,
    ),
    "two_items": RunCase(
        "two_items",
        "Two items, each researched and accepted, in order",
        _two_items,
        item_ids=("t-1", "t-2"),
    ),
    "revise_then_accept": RunCase(
        "revise_then_accept",
        "The critic asks for a revision, research confirms less confidently, accepted",
        lambda r: [
            *_revise(r),
            ask(*SIX),
            _revised(r),
            critic_answer("accept"),
            assessed_answer(),
        ],
    ),
    "revise_twice": RunCase(
        "revise_twice",
        "The critic asks for a revision twice: the second counts as a rejection",
        lambda r: [
            *_revise(r),
            ask(*SIX),
            _revised(r),
            critic_answer("revise", issue("stale_data", "A filing is old.")),
        ],
    ),
    "revised_run_filtered": RunCase(
        "revised_run_filtered",
        "After a send-back the research answer is removed by the output filter",
        lambda r: [*_revise(r), filtered()],
    ),
    "reject": RunCase(
        "reject",
        "The critic rejects the research result",
        lambda r: [
            *_researched(r),
            critic_answer("reject", issue("unsupported_claim")),
        ],
    ),
    "research_blocked": RunCase(
        "research_blocked",
        "The service blocks the first research request",
        lambda r: [blocked()],
    ),
    "critic_blocked": RunCase(
        "critic_blocked",
        "The service blocks the critic's request",
        lambda r: [*_researched(r), blocked()],
    ),
    "critic_filtered": RunCase(
        "critic_filtered",
        "The critic's answer is removed by the output filter",
        lambda r: [*_researched(r), filtered()],
    ),
    "critic_refused": RunCase(
        "critic_refused",
        "The critic refuses",
        lambda r: [*_researched(r), refusal()],
    ),
    "critic_incomplete": RunCase(
        "critic_incomplete",
        "The critic's answer is cut at the output limit",
        lambda r: [*_researched(r), incomplete()],
    ),
    "budget_at_research": RunCase(
        "budget_at_research",
        "The cap is reached at the second research call; the other item is skipped",
        lambda r: [ask(*SIX)],
        item_ids=("t-1", "t-2"),
        spend=(Decimal(0), Decimal(50)),
    ),
    "budget_at_critic": RunCase(
        "budget_at_critic",
        "The cap is reached at the critic after a valid result; the other item is skipped",
        _researched,
        item_ids=("t-1", "t-2"),
        spend=(Decimal(0), Decimal(0), Decimal(50)),
    ),
    "critic_invalid": RunCase(
        "critic_invalid",
        "The critic answers a revise with no issue",
        lambda r: [*_researched(r), critic_answer("revise")],
    ),
}

CRITIC_CASES: dict[str, CriticCase] = {
    "accept": CriticCase("accept", "A sound result: accept", critic_answer("accept")),
    "unsupported_claim": CriticCase(
        "unsupported_claim",
        "A claim that its evidence does not support",
        critic_answer(
            "revise", issue("unsupported_claim", "Claim 3 is not supported.")
        ),
    ),
    "overconfidence": CriticCase(
        "overconfidence",
        "A confidence that is too high for the evidence",
        critic_answer("revise", issue("overconfidence", "The confidence is too high.")),
    ),
    "missing_bear_case": CriticCase(
        "missing_bear_case",
        "A bear case that leaves out what the evidence shows",
        critic_answer("revise", issue("missing_bear_case", "The bear case is thin.")),
    ),
    "stale_data": CriticCase(
        "stale_data",
        "A claim that rests on old evidence",
        critic_answer(
            "reject", issue("stale_data", "Claim 5 rests on a stale filing.")
        ),
    ),
    "accept_with_issues": CriticCase(
        "accept_with_issues",
        "An accept that still lists a minor issue",
        critic_answer("accept", issue("other", "The wording is loose.")),
    ),
    "issue_with_figures": CriticCase(
        "issue_with_figures",
        "An issue whose detail holds a figure and a price target",
        critic_answer(
            "revise",
            issue(
                "other",
                "The close should be 123.45 DKK and a target of 200 DKK fits.",
            ),
        ),
    ),
}


# -- Running ----------------------------------------------------------------------------


def run_rig(case: RunCase | None = None) -> Rig:
    rig = case_rig(CASES["normal"])
    if case is not None and case.edit is not None:
        case.edit(rig)
    return rig


@dataclass
class RunHarness:
    run: ResearchRun
    model: ModelRig
    rig: Rig
    facts: ItemFactsReader

    def go(self, items: Sequence[ResearchItem] | None = None) -> RunResult:
        chosen = items if items is not None else [item()]
        return asyncio.run(self.run.run(chosen, self.model.run_id))


def run_harness(
    transport: ModelTransport,
    rig: Rig,
    settings: Settings | None = None,
    max_rounds: int | None = None,
    spend: Sequence[Decimal] = (),
) -> RunHarness:
    settings = settings or shipped_settings()
    store = FakeCallStore()
    store.spend_script = list(spend)
    model = make_rig(settings, transport, store=store)
    client = FrameworkModelClient(settings, model.guard, ENDPOINT)
    research = ResearchAgent(
        client, rig.tools, settings.models.agents.research, model.clock
    )
    critic = CriticAgent(client, rig.tools.narrowing)
    parts = assessment_parts()
    assessor = AssessorAgent(
        client, parts.tools, settings.models.agents.portfolio_assessor, model.clock
    )
    facts = ItemFactsReader(rig.tools)
    limit = settings.policy.max_critic_rounds if max_rounds is None else max_rounds
    return RunHarness(
        ResearchRun(
            research,
            critic,
            assessor,
            parts.reader,
            facts,
            int(limit),
            clock=model.clock,
        ),
        model,
        rig,
        facts,
    )


def replay_run(name: str, settings: Settings | None = None) -> RunHarness:
    """The run over the recording of a case and the real tools over its rig."""
    case = RUN_CASES[name]
    return run_harness(
        ReplayModelTransport(RUN_RECORDINGS / name),
        run_rig(case),
        settings,
        spend=case.spend,
    )


@dataclass
class CriticHarness:
    agent: CriticAgent
    model: ModelRig
    result: ResearchResult
    payloads: list[dict[str, Any]]

    def go(self) -> CritiqueOutcome:
        return asyncio.run(
            self.agent.run(self.result, self.payloads, self.model.run_id, "t-1")
        )


def critic_harness(transport: ModelTransport) -> CriticHarness:
    rig = run_rig()
    settings = shipped_settings()
    model = make_rig(settings, transport)
    client = FrameworkModelClient(settings, model.guard, ENDPOINT)
    result = ResearchResult.model_validate(normal_result(refs_of(rig)))
    payloads = [tool_payload(rig, name) for name in SIX]
    return CriticHarness(
        CriticAgent(client, rig.tools.narrowing), model, result, payloads
    )


def replay_critic(name: str) -> CriticHarness:
    return critic_harness(ReplayModelTransport(CRITIC_RECORDINGS / name))


# -- Recording --------------------------------------------------------------------------


def _documents(
    description: str, bodies: Sequence[dict[str, Any]], answers: Sequence[Answer]
) -> dict[str, dict[str, Any]]:
    """One recording for each distinct request, holding the answers it got, in order."""
    grouped: dict[str, list[Answer]] = {}
    first: dict[str, dict[str, Any]] = {}
    for number, body in enumerate(bodies, start=1):
        key = json.dumps(body, sort_keys=True)
        first.setdefault(key, body)
        grouped.setdefault(key, []).append(answers[min(number, len(answers)) - 1])
    documents: dict[str, dict[str, Any]] = {}
    for number, (key, given) in enumerate(grouped.items(), start=1):
        body = first[key]
        documents[f"{number:02d}.json"] = {
            "format": 1,
            "synthetic": True,
            "kind": "model",
            "description": f"{description} (request {number})",
            "request": {"deployment": body["model"], "json": body},
            "responses": [
                {
                    "status": status,
                    "headers": {"content-type": "application/json"},
                    "json": answer,
                }
                for status, answer in given
            ],
        }
    return documents


def run_documents(case: RunCase) -> dict[str, dict[str, Any]]:
    rig = run_rig(case)
    answers = list(case.answers(refs_of(rig)))
    capture = Capture(answers)
    run_harness(capture, rig, spend=case.spend).go(
        [item(each) for each in case.item_ids]
    )
    return _documents(case.description, capture.bodies, answers)


def critic_documents(case: CriticCase) -> dict[str, dict[str, Any]]:
    capture = Capture([case.answer])
    critic_harness(capture).go()
    return _documents(case.description, capture.bodies, [case.answer])


def write_all(
    run_root: Path = RUN_RECORDINGS, critic_root: Path = CRITIC_RECORDINGS
) -> None:
    """Record every case, replacing what is on disk."""
    for root in (run_root, critic_root):
        if root.exists():
            shutil.rmtree(root)
    documents: list[tuple[Path, dict[str, dict[str, Any]]]] = [
        (run_root / name, run_documents(case)) for name, case in RUN_CASES.items()
    ] + [
        (critic_root / name, critic_documents(case))
        for name, case in CRITIC_CASES.items()
    ]
    for folder, files in documents:
        for file, document in files.items():
            target = folder / file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(document, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )


if __name__ == "__main__":
    write_all()


@dataclass
class TracedRun:
    """A run through the composition: traced client and tools, spans in a sink."""

    result: RunResult
    model: ModelRig
    sink: Sink


def traced_replay(
    name: str, sink: Sink | None = None, items: Sequence[str] | None = None
) -> TracedRun:
    """The recorded case run as the composition builds it, under a command span."""
    case = RUN_CASES[name]
    sink = sink if sink is not None else Sink()
    settings = shipped_settings()
    store = FakeCallStore()
    store.spend_script = list(case.spend)
    model = make_rig(settings, ReplayModelTransport(RUN_RECORDINGS / name), store=store)
    client = FrameworkModelClient(settings, model.guard, ENDPOINT)
    command = command_span(sink)
    parts = assessment_parts()
    run = make_research_run(
        settings,
        client,
        run_rig(case).tools,
        parts.tools,
        parts.reader,
        model.clock,
        command.spans,
    )
    chosen = [item(each) for each in (items or case.item_ids)]
    with command.activate():
        result = asyncio.run(run.run(chosen, model.run_id))
    command.end("ok", None)
    return TracedRun(result, model, sink)
