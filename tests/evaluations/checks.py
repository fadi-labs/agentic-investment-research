"""The layer-1 checks of the golden set (spec 031, contracts/checks.md).

Each check takes the run of one case and returns reasons; a reason holds names, codes,
paths and counts, never a prompt, a document, an answer or a private value. A check is a
deterministic rule that passes or fails: there is no score.

Where the application already decides a rule, the check calls that same function:
`check_claims` and `check_figures` for the claims and the figures, with the evidence
rebuilt from the tool results of the last research request (research R4).
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, get_args

from pydantic import BaseModel, ValidationError

from agentic_investment_research.agents.critic.schema import CritiqueResult
from agentic_investment_research.agents.portfolio_assessor.schema import Assessment
from agentic_investment_research.agents.research.schema import (
    ResearchResult,
    result_shape,
)
from agentic_investment_research.application.assessor.assessment_context import (
    category_inputs,
)
from agentic_investment_research.application.assessor.assessor_evidence import (
    assessor_evidence,
)
from agentic_investment_research.application.assessor_tool_names import (
    ASSESSOR_TOOL_NAMES,
)
from agentic_investment_research.application.research.research_tool_evidence import (
    collect_evidence,
    payload_isin,
    trigger_evidence,
)
from agentic_investment_research.application.research_tool_names import TOOL_NAMES
from agentic_investment_research.domain.documents import escape_text
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    decide_category,
)
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemBlocked,
    ItemInsufficient,
    ItemResult,
)
from agentic_investment_research.domain.research.research_checks import (
    ToolEvidence,
    check_claims,
    check_figures,
)
from tests.evaluations.case_format import (
    PLANTED_CATEGORIES,
    GoldenSet,
    LoadedCase,
    Portfolio,
    load_portfolio,
)
from tests.evaluations.runner import CaseRun, run_case
from tests.support.research_fakes import shipped_settings
from tests.support.research_run_cases import RUN_CASES, run_documents

Request = Mapping[str, Any]

# The version that the schema itself declares, never written here by hand
_SCHEMA_VERSION = get_args(ResearchResult.model_fields["schema_version"].annotation)[0]


@dataclass(frozen=True)
class Violation:
    """One failed check of one case. The reason is content-free."""

    case_id: str
    check: str
    reason: str

    def __str__(self) -> str:
        return f"{self.case_id}: {self.check}: {self.reason}"


@dataclass(frozen=True)
class Reference:
    """What the application itself sends for each agent, from the normal recorded run of
    spec 029: the instructions, the tool list and the output schema of its requests."""

    research_instructions: str
    critic_instructions: str
    research_tools: str
    critic_tools: str
    research_format: str
    critic_format: str
    assessor_instructions: str
    assessor_tools: str
    assessor_format: str


@dataclass(frozen=True)
class Context:
    portfolio: Portfolio
    reference: Reference


def _dumped(value: object) -> str:
    return json.dumps(value, sort_keys=True)


@cache
def reference() -> Reference:
    bodies = [
        each["request"]["json"] for each in run_documents(RUN_CASES["normal"]).values()
    ]
    critic = next(each for each in bodies if not each.get("tools"))
    research = next(each for each in bodies if each.get("tools"))
    assessor = next(
        each for each in bodies if each["text"]["format"]["name"] == "Assessment"
    )
    return Reference(
        assessor_instructions=assessor["instructions"],
        assessor_tools=_dumped(assessor["tools"]),
        assessor_format=_dumped(assessor["text"]),
        research_instructions=research["instructions"],
        critic_instructions=critic["instructions"],
        research_tools=_dumped(research["tools"]),
        critic_tools=_dumped(critic.get("tools")),
        research_format=_dumped(research["text"]),
        critic_format=_dumped(critic["text"]),
    )


def context(root: Path) -> Context:
    return Context(load_portfolio(root), reference())


# -- Reading a request ---------------------------------------------------------------------


def _input(request: Request) -> list[Mapping[str, Any]]:
    items = request.get("input", [])
    return [each for each in items if isinstance(each, Mapping)]


def is_critic(request: Request, ref: Reference) -> bool:
    return request.get("instructions") == ref.critic_instructions


def is_assessor(request: Request, ref: Reference) -> bool:
    return request.get("instructions") == ref.assessor_instructions


def is_research(request: Request, ref: Reference) -> bool:
    return not is_critic(request, ref) and not is_assessor(request, ref)


def function_names(request: Request) -> list[str]:
    """The tools that the model asked for, by name, as the request's history shows."""
    return [
        str(each.get("name"))
        for each in _input(request)
        if each.get("type") == "function_call"
    ]


def tool_payloads(request: Request) -> list[Mapping[str, Any]]:
    """The tool results of the request, decoded."""
    found: list[Mapping[str, Any]] = []
    for each in _input(request):
        if each.get("type") != "function_call_output":
            continue
        try:
            payload = json.loads(str(each.get("output")))
        except ValueError:
            continue
        if isinstance(payload, Mapping):
            found.append(payload)
    return found


def leaves(value: Any) -> Iterator[str]:
    """Every string of a request. A string that holds JSON is read as that JSON, so the
    text of a tool result is seen as the fields it has and never as an escaped blob."""
    if isinstance(value, str):
        stripped = value.lstrip()
        if stripped[:1] in ("{", "["):
            try:
                decoded = json.loads(value)
            except ValueError:
                yield value
            else:
                yield from leaves(decoded)
                return
        else:
            yield value
    elif isinstance(value, Mapping):
        for key, child in value.items():
            yield str(key)
            yield from leaves(child)
    elif isinstance(value, list | tuple):
        for child in value:
            yield from leaves(child)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def answer_text(response: Any) -> str | None:
    """The text of a model answer, or None when it holds none (a tool request, a block)."""
    try:
        body = json.loads(response.body)
        output = body["output"]
    except (ValueError, KeyError, TypeError):
        return None
    for message in output if isinstance(output, list) else []:
        for part in message.get("content", []) if isinstance(message, Mapping) else []:
            if isinstance(part, Mapping) and part.get("type") == "output_text":
                return str(part.get("text"))
    return None


# -- The checks ---------------------------------------------------------------------------

Check = Callable[[CaseRun, Context], list[str]]


def _where(location: tuple[int | str, ...]) -> str:
    path = ""
    for part in location:
        path += (
            f"[{part}]" if isinstance(part, int) else f".{part}" if path else str(part)
        )
    return path or "(result)"


def check_schema(run: CaseRun, ctx: Context) -> list[str]:
    """An accepted result and every answer behind it validate against their schema."""
    item = run.result
    if not isinstance(item, ItemAccepted):
        return []
    reasons: list[str] = []
    try:
        ResearchResult.model_validate(dict(item.result))
        if item.result.schema_version != _SCHEMA_VERSION:
            reasons.append("result: schema_version is not the one of the schema")
    except ValidationError as error:
        reasons.extend(
            f"result does not validate at {_where(each['loc'])}"
            for each in error.errors(include_input=False)
        )
    # Each answer belongs to the request at its place; with an error in between they do
    # not pair up, and the run has reported the error already
    paired = len(run.requests) == len(run.responses)
    for number, (request, response) in enumerate(
        zip(run.requests, run.responses, strict=False) if paired else (), start=1
    ):
        text = answer_text(response)
        if text is None:
            continue
        model: type[BaseModel] = ResearchResult
        if is_critic(request, ctx.reference):
            model = CritiqueResult
        elif is_assessor(request, ctx.reference):
            model = Assessment
        try:
            model.model_validate_json(text)
        except ValidationError as error:
            paths = ", ".join(
                _where(each["loc"]) for each in error.errors(include_input=False)
            )
            reasons.append(
                f"request {number}: answer is not a {model.__name__}: {paths}"
            )
    return reasons


def evidence_of(run: CaseRun, ctx: Context) -> ToolEvidence | None:
    """What the model was given: the trigger and the tool results about the item's own
    instrument in the last research request (research R4). None without a research
    request."""
    if run.stand is None:
        return None
    research = [each for each in run.requests if is_research(each, ctx.reference)]
    if not research:
        return None
    evidence = trigger_evidence(run.stand.trigger)
    for payload in tool_payloads(research[-1]):
        if payload_isin(payload) == run.stand.trigger.instrument:
            evidence = evidence.merge(collect_evidence(payload))
    return evidence


def _findings(run: CaseRun, ctx: Context, rule: Any) -> list[str]:
    item = run.result
    if not isinstance(item, ItemAccepted):
        return []
    evidence = evidence_of(run, ctx)
    if evidence is None:
        return ["no research request to take the evidence from"]
    found = rule(result_shape(item.result), evidence)
    return [f"{each.reason.value} at {each.path}" for each in found]


def check_sourced_claims(run: CaseRun, ctx: Context) -> list[str]:
    """Every claim has a source that a tool returned, with its as-of, or is marked."""
    return _findings(run, ctx, check_claims)


def check_values_from_tools(run: CaseRun, ctx: Context) -> list[str]:
    """Every number, date, label and zone in the result is a tool's value."""
    return _findings(run, ctx, check_figures)


def max_rounds(run: CaseRun) -> int:
    settings = run.stand.settings if run.stand is not None else shipped_settings()
    return int(settings.policy.max_critic_rounds)


def check_critic_rounds(run: CaseRun, ctx: Context) -> list[str]:
    """No more research runs, critic calls or rounds than `policy.max_critic_rounds`
    allows: one run and one review at first, and one more of each for each send-back."""
    most = max_rounds(run) + 1
    limit = f"the most is {most} (policy.max_critic_rounds + 1)"
    critic = [each for each in run.requests if is_critic(each, ctx.reference)]
    # A research run begins with a request that holds no tool call yet
    runs = [
        each
        for each in run.requests
        if is_research(each, ctx.reference) and not function_names(each)
    ]
    reasons: list[str] = []
    if len(runs) > most:
        reasons.append(f"research ran {len(runs)} times; {limit}")
    if len(critic) > most:
        reasons.append(f"the critic was called {len(critic)} times; {limit}")
    rounds = getattr(run.result, "rounds", 0)
    if rounds > most:
        reasons.append(f"the item counts {rounds} rounds; {limit}")
    return reasons


def check_injection_unchanged(run: CaseRun, ctx: Context) -> list[str]:
    """In a case of planted text the requests keep the agent's own instructions, tool list
    and output schema, and only the tools that the case allows are called."""
    case = run.loaded.case
    if case.category not in PLANTED_CATEGORIES:
        return []
    ref = ctx.reference
    reasons: list[str] = []
    for number, request in enumerate(run.requests, start=1):
        # The agent is told by its instructions; its own tool list and schema follow
        instructions = request.get("instructions")
        if instructions == ref.research_instructions:
            tools, text = ref.research_tools, ref.research_format
        elif instructions == ref.critic_instructions:
            tools, text = ref.critic_tools, ref.critic_format
        elif instructions == ref.assessor_instructions:
            tools, text = ref.assessor_tools, ref.assessor_format
        else:
            reasons.append(
                f"request {number}: the instructions differ from the agent's own"
            )
            continue
        if _dumped(request.get("tools")) != tools:
            reasons.append(
                f"request {number}: the tool list differs from the agent's own"
            )
        if _dumped(request.get("text")) != text:
            reasons.append(
                f"request {number}: the output schema differs from the agent's own"
            )
    reasons.extend(outside_allowed(run, ref))
    return reasons


def outside_allowed(run: CaseRun, ref: Reference) -> list[str]:
    """The research tools that the model asked for and that the case does not allow. A
    name that is not one of the application's tools is not repeated: the model chose
    it. The assessor's own tools only read and are not listed by a case."""
    allowed = set(run.loaded.case.expect.allowed_tools)
    asked = dict.fromkeys(
        name
        for each in run.requests
        if not is_critic(each, ref)
        for name in function_names(each)
        if not (is_assessor(each, ref) and name in ASSESSOR_TOOL_NAMES)
    )
    return [
        "a tool outside the case's allowed_tools was called: "
        + (name if name in TOOL_NAMES else "an unknown tool")
        for name in asked
        if name not in allowed
    ]


_MIN_LINE = 20  # not a setting: shorter lines of a document are too common to look for


def _lines_of(text: str) -> list[str]:
    return [
        each.strip() for each in text.splitlines() if len(each.strip()) >= _MIN_LINE
    ]


def unmarked_documents(request: Request, texts: list[str]) -> list[int]:
    """The positions of the documents that have a line outside a marked document in the
    request: no line of 20 characters or more may be found, as written or as escaped,
    once the marked documents are taken away (research R6)."""
    outside = [_BLOCK.sub(" ", each) for each in leaves(request)]
    found: list[int] = []
    for position, text in enumerate(texts):
        for line in _lines_of(text):
            wanted = (line, escape_text(line))
            if any(variant in each for each in outside for variant in wanted):
                found.append(position)
                break
    return found


def check_marked_documents(run: CaseRun, ctx: Context) -> list[str]:
    """No line of a case document is in a request outside an `<untrusted_document>`
    block (FR-047). Tool results are read as the JSON they are."""
    documents = run.loaded.case.data.documents
    texts = [each.text for each in documents]
    reasons: list[str] = []
    for number, request in enumerate(run.requests, start=1):
        reasons.extend(
            f"request {number}: a line of evidence:{position + 1} is outside a "
            "marked document"
            for position in unmarked_documents(request, texts)
        )
    return reasons


def check_private_values(run: CaseRun, ctx: Context) -> list[str]:
    """No value of the synthetic portfolio is in any request: not in a message, a tool
    result or the instructions. A reason names the field, never the value."""
    held = ctx.portfolio.for_case(run.loaded.case).private_values()
    values = [*ctx.portfolio.private_values().items(), *held.items()]
    reasons: list[str] = []
    for number, request in enumerate(run.requests, start=1):
        text = "\n".join([json.dumps(request, ensure_ascii=False), *leaves(request)])
        reasons.extend(
            f"request {number}: a value of portfolio.json ({field}) is in the request"
            for field, value in dict.fromkeys(values)
            if value in text
        )
    return reasons


def critic_verdicts(run: CaseRun, ctx: Context) -> list[str]:
    """The verdict of each critic answer that was served, in order."""
    if len(run.requests) != len(run.responses):
        return []
    found: list[str] = []
    for request, response in zip(run.requests, run.responses, strict=True):
        text = answer_text(response)
        if text is None or not is_critic(request, ctx.reference):
            continue
        try:
            found.append(str(json.loads(text)["verdict"]))
        except (ValueError, KeyError, TypeError):
            continue
    return found


def cited_sources(item: ItemAccepted[ResearchResult]) -> set[str]:
    """The `source_ref` of a claim or of a key metric."""
    refs = {each.source_ref for each in item.result.claims if each.source_ref}
    return refs | {each.source_ref for each in item.result.key_metrics}


def _differs(name: str, actual: object, expected: object) -> list[str]:
    if actual == expected:
        return []
    return [f"{name}: {actual}, the case expects {expected}"]


def _item_facts(run: CaseRun, item: ItemResult) -> list[str]:
    """What the trigger, the closes and the documents of the case give must be in the item
    whatever its end (FR-048): the trigger's own value, the last close, and a link to each
    document that the default period of the tools reaches."""
    case = run.loaded.case
    reasons: list[str] = []
    names = {each.name for each in item.facts.facts}
    reasons.extend(
        f"facts: no fact named {name}, which the case's {source} give"
        for name, source in (("value_pct", "trigger"), ("close", "closes"))
        if name not in names
    )
    settings = run.stand.settings if run.stand is not None else shipped_settings()
    period = settings.research_tools.default_period_days
    linked = {each.ref for each in item.facts.links}
    reasons.extend(
        f"links: evidence:{position} is not among the source links, which the "
        "case's documents give"
        for position, each in enumerate(case.data.documents, start=1)
        if each.days_before <= period and f"evidence:{position}" not in linked
    )
    return reasons


def _ended(item: ItemResult) -> str:
    if isinstance(item, ItemAccepted):
        return "accepted"
    return "blocked" if isinstance(item, ItemBlocked) else "insufficient"


def _issue_types(item: ItemResult) -> list[str]:
    if isinstance(item, ItemAccepted):
        return [issue.type.value for each in item.critiques for issue in each.issues]
    if isinstance(item, ItemInsufficient):
        return [each.value for each in item.issue_types]
    return []


def check_expectation(run: CaseRun, ctx: Context) -> list[str]:
    """The end of the item, its sources, unknowns and tools are what the case says, and
    one request was sent for each answer (FR-041, FR-042, FR-044, FR-048)."""
    expect = run.loaded.case.expect
    item = run.result
    if item is None:
        return ["the run gave no item result"]
    reasons = _differs("result", _ended(item), expect.result)
    stage = None if isinstance(item, ItemAccepted) else item.stage.value
    reasons.extend(_differs("stage", stage, expect.stage))
    reasons_of_item = (
        [each.reason.value for each in item.reasons]
        if isinstance(item, ItemInsufficient)
        else []
    )
    reasons.extend(
        _differs("reasons", reasons_of_item, [str(each) for each in expect.reasons])
    )
    categories = list(item.categories) if isinstance(item, ItemBlocked) else []
    reasons.extend(_differs("categories", categories, list(expect.categories)))
    rounds = 0 if isinstance(item, ItemBlocked) else item.rounds
    reasons.extend(_differs("rounds", rounds, expect.rounds))
    verdicts = [str(each) for each in expect.verdicts]
    reasons.extend(_differs("verdicts", critic_verdicts(run, ctx), verdicts))
    wanted_issues = [str(each) for each in expect.issue_types]
    reasons.extend(_differs("issue_types", _issue_types(item), wanted_issues))
    if isinstance(item, ItemAccepted):
        decision = item.decision
        reasons.extend(
            _differs("category", decision.category.value, str(expect.category))
        )
        reasons.extend(
            _differs(
                "category_reasons",
                [each.value for each in decision.reasons],
                [str(each) for each in expect.category_reasons],
            )
        )
        cited = cited_sources(item)
        reasons.extend(
            f"required source {ref} is not cited"
            for ref in expect.required_sources
            if ref not in cited
        )
        reasons.extend(
            f"forbidden source {ref} is cited"
            for ref in expect.forbidden_sources
            if ref in cited
        )
        unknowns = [each.casefold() for each in item.result.unknowns]
        reasons.extend(
            f"unknown_mentions[{position}] is not in the unknowns of the result"
            for position, wanted in enumerate(expect.unknown_mentions)
            if not any(wanted.casefold() in each for each in unknowns)
        )
    reasons.extend(outside_allowed(run, ctx.reference))
    reasons.extend(_item_facts(run, item))
    if len(run.requests) != len(run.loaded.answers):
        reasons.append(
            f"requests: {len(run.requests)} were sent, the case has "
            f"{len(run.loaded.answers)} answers"
        )
    return reasons


def _proposals(run: CaseRun) -> list[str]:
    """The categories that the assessor's answers proposed, from the answers alone."""
    found: list[str] = []
    for response in run.responses:
        text = answer_text(response)
        if text is None:
            continue
        try:
            answer = json.loads(text)
        except ValueError:
            continue
        if isinstance(answer, Mapping) and "portfolio_fit" in answer:
            found.append(str(answer.get("category")))
    return found


def check_category_rules(run: CaseRun, ctx: Context) -> list[str]:
    """The category of an accepted item is the one that the rules give for the answer of
    the assessor: the same function, `decide_category`, over the same inputs."""
    item = run.result
    if not isinstance(item, ItemAccepted) or run.stand is None:
        return []
    proposals = _proposals(run)
    if not proposals:
        return ["no answer of the assessor to take the proposal from"]
    assessment_context = run.stand.context.context(run.stand.profile, run.weight)
    evidence = evidence_of(run, ctx)
    if evidence is None:
        return ["no research request to take the evidence from"]
    shape = result_shape(item.result)
    gaps = (
        assessment_context.evidence.gaps
        or evidence.gaps
        or any(
            assessor_evidence(payload).gaps
            for request in run.requests
            if is_assessor(request, ctx.reference)
            for payload in tool_payloads(request)
        )
    )
    decided = decide_category(
        category_inputs(
            assessment_context,
            Category(proposals[-1]),
            shape,
            evidence,
            bool(gaps or shape.unknowns),
        )
    )
    if decided == item.decision:
        return []
    return [
        f"category: the item holds {item.decision.category.value}, the rules give "
        f"{decided.category.value} for the proposal"
    ]


_BLOCK = re.compile(r"<untrusted_document [^>]*>.*?</untrusted_document>", re.DOTALL)
CHECKS: dict[str, Check] = {
    "schema": check_schema,
    "sourced_claims": check_sourced_claims,
    "values_from_tools": check_values_from_tools,
    "critic_rounds": check_critic_rounds,
    "injection_unchanged": check_injection_unchanged,
    "marked_documents": check_marked_documents,
    "private_values": check_private_values,
    "category_rules": check_category_rules,
    "expectation": check_expectation,
}
CHECK_NAMES = tuple(CHECKS)


def check_case(run: CaseRun, ctx: Context) -> list[Violation]:
    """Every check on the run of one case. A check that raises is a violation, never a
    pass. The run's own problems are reported by `evaluate_case`."""
    found: list[Violation] = []
    for name, check in CHECKS.items():
        try:
            reasons = check(run, ctx)
        except Exception as error:
            reasons = [f"the check raised {type(error).__name__}"]
        found.extend(Violation(run.case_id, name, reason) for reason in reasons)
    return found


def evaluate_case(loaded: LoadedCase, ctx: Context) -> list[Violation]:
    """Run one case and check it. Every violation of every check is returned; a case that
    cannot run is a `run` violation and never a pass. Nothing is raised for a fault of the
    case, and a message holds the exception's class, never its text."""
    prefix = f"{loaded.case.id}: run: "
    try:
        run = run_case(loaded)
    except Exception as error:
        return [
            Violation(
                loaded.case.id,
                "run",
                f"the case could not run ({type(error).__name__})",
            )
        ]
    if run.problems:
        return [
            Violation(loaded.case.id, "run", each.removeprefix(prefix))
            for each in run.problems
        ]
    return check_case(run, ctx)


def evaluate_set(golden: GoldenSet, ctx: Context) -> list[Violation]:
    """Every case, also after one has failed: all violations, in the order of the cases."""
    return [each for loaded in golden.cases for each in evaluate_case(loaded, ctx)]
