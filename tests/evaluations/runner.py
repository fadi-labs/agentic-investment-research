"""Runs one case through the research and critic workflow on recorded responses (spec 031).

`make_research_run` of the application builds the run: the real agents, tools, model
client and checks. Only the transport (a replay of the case's recordings, or a script that
the recorder gives), the stored data and the clock are stand-ins.

Every `ReplayError` is noted, even when the workflow catches it and ends the item as
`model_failed`: a recording that is missing or stale must fail the case, never end as an
item that a case could expect (research R3). The notes and the messages hold names and
codes, never the content of a request.
"""

import asyncio
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.transport import (
    ModelRequest,
    ModelTransport,
    Response,
)
from agentic_investment_research.domain.research.item_results import ItemResult
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from agentic_investment_research.infrastructure.replay.errors import ReplayError
from agentic_investment_research.interfaces.composition import make_research_run
from agentic_investment_research.orchestration.research_run.steps import ResearchItem
from tests.evaluations.case_format import (
    PORTFOLIO_FILE,
    LoadedCase,
    Portfolio,
    load_portfolio,
)
from tests.evaluations.stand_ins import StandIns, build_stand_ins
from tests.support.model_fakes import FakeCallStore, make_rig
from tests.support.research_agent_cases import ENDPOINT
from tests.support.research_fakes import shipped_settings

RECORD_COMMAND = "uv run python -m tests.evaluations.record"


def record_hint(case_id: str) -> str:
    return f"record again with: {RECORD_COMMAND} {case_id}"


class NotingTransport:
    """A `ModelTransport` that keeps every request and response, and every replay error,
    and passes them on."""

    def __init__(self, inner: ModelTransport) -> None:
        self._inner = inner
        self.requests: list[ModelRequest] = []
        self.responses: list[Response] = []
        self.errors: list[str] = []

    def send(self, request: ModelRequest) -> Response:
        self.requests.append(request)
        try:
            response = self._inner.send(request)
        except ReplayError as error:
            self.errors.append(str(error))
            raise
        self.responses.append(response)
        return response


@dataclass
class CaseRun:
    """What one case did: the end of its item, the requests it sent and what was served."""

    loaded: LoadedCase
    stand: StandIns | None = None
    result: ItemResult | None = None
    weight: Decimal | None = None  # the proposed size of the case
    requests: list[dict[str, Any]] = field(default_factory=list)
    responses: list[Response] = field(default_factory=list)
    replay_errors: list[str] = field(default_factory=list)
    # Why the case could not run: a class name or a field path, never content
    failure: str | None = None

    @property
    def case_id(self) -> str:
        return self.loaded.case.id

    @property
    def problems(self) -> list[str]:
        """The reasons that the case failed to run, each with the case id and, for a
        recording, the command that records it again. Empty when it ran."""
        found = [
            f"{self.case_id}: run: {error}; {record_hint(self.case_id)}"
            for error in self.replay_errors
        ]
        if self.failure is not None:
            hint = (
                f"; {record_hint(self.case_id)}" if "recording" in self.failure else ""
            )
            found.append(f"{self.case_id}: run: {self.failure}{hint}")
        if not found and self.result is None:
            found.append(f"{self.case_id}: run: the run gave no item result")
        return found


def _failure(error: Exception) -> str:
    """A refused folder of recordings names its file; any other error, its class only."""
    if isinstance(error, ReplayError):
        return f"recordings could not be loaded: {error}"
    return f"the case could not run ({type(error).__name__})"


def _portfolio(loaded: LoadedCase) -> Portfolio | None:
    """The portfolio of the case's own golden set; the shipped one for a set without."""
    root = loaded.folder.parent.parent
    return load_portfolio(root) if (root / PORTFOLIO_FILE).is_file() else None


def _weight(loaded: LoadedCase) -> Decimal | None:
    size = loaded.case.proposed_weight_pct
    return None if size is None else Decimal(size)


def run_case(
    loaded: LoadedCase,
    transport: ModelTransport | None = None,
    settings: Settings | None = None,
) -> CaseRun:
    """Run one case. Never raises for a fault of the case or its recordings: the run
    says why in `failure` and `replay_errors`."""
    run = CaseRun(loaded, weight=_weight(loaded))
    settings = settings or shipped_settings()
    try:
        run.stand = build_stand_ins(loaded.case, settings, _portfolio(loaded))
        noting = NotingTransport(transport or ReplayModelTransport(loaded.recordings))
    except Exception as error:
        run.failure = _failure(error)
        return run
    try:
        model = make_rig(settings, noting, store=FakeCallStore())
        client = FrameworkModelClient(settings, model.guard, ENDPOINT)
        workflow = make_research_run(
            settings,
            client,
            run.stand.tools,
            run.stand.assessor_tools,
            run.stand.context,
            run.stand.clock,
        )
        item = ResearchItem(
            run.stand.trigger,
            run.stand.profile,
            run.weight,
        )
        results = asyncio.run(workflow.run([item], model.run_id)).results
        run.result = results[0] if results else None
    except Exception as error:
        run.failure = _failure(error)
    run.requests = [dict(each.json) for each in noting.requests]
    run.responses = list(noting.responses)
    run.replay_errors = list(noting.errors)
    return run
