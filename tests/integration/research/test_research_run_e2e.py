"""The first end-to-end run: policy, trigger, research, critic (spec 029, T019, REQ-023,
REQ-018, REQ-021, US6-AS1 to AS7).

The synthetic demo portfolio is imported into the throwaway database, the Phase 2 policy
rules run over it, and a rule that fired becomes the trigger of a research item. Public
data of that instrument and the sensitive values of `SENSITIVE` are seeded beside each
other. `ResearchRun` then runs over the real tools, the real model client and the traced
wrappers of the composition, with a transport that answers from a script and keeps every
request. No live model or network is used. Every name and value is made up.

The answers are scripted here and not replayed from a recording, because the requests
hold the results of the real tools over this database, which the recording of another
database could not match.
"""

import asyncio
import json
import logging
import socket
from dataclasses import dataclass
from typing import Any

import pytest

from agentic_investment_research.application.log_fields import deployment_names
from agentic_investment_research.application.market.market_data import MarketDataConfig
from agentic_investment_research.application.research.research_trigger import (
    profile_from_identity,
    trigger_from_policy_result,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.allowlist import NEVER_SENT
from agentic_investment_research.domain.policy.investment_policy import evaluate_policy
from agentic_investment_research.domain.policy.recommendation import Category
from agentic_investment_research.domain.research.item_results import (
    ItemAccepted,
    ItemInsufficient,
)
from agentic_investment_research.domain.research.research import HoldingKind, Reason
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.database.valuation import (
    PostgresValuationReader,
)
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.interfaces.cli.render.item_report import (
    item_report_lines,
)
from agentic_investment_research.interfaces.composition import (
    make_assessment_context_reader,
    make_assessor_tools,
    make_research_run,
)
from agentic_investment_research.orchestration.research_run.steps import ResearchItem
from tests.support.assessment_fakes import assessment_json
from tests.support.demo_support import NOW as DEMO_NOW
from tests.support.demo_support import policy_inputs
from tests.support.model_fakes import make_rig
from tests.support.research_agent_cases import (
    DETECTED_AT,
    ENDPOINT,
    Capture,
    normal_result,
    refs_of,
    says,
    says_result,
    tool_calls,
)
from tests.support.research_fakes import SENSITIVE
from tests.support.research_fakes import identity as stored_identity
from tests.support.research_run_fakes import (
    Sink,
    assert_only_table_fields,
    command_span,
    critique_json,
    issue,
    table_fields_of_records,
)
from tests.support.research_seed import (
    add_bars,
    add_evidence,
    add_fundamentals,
    add_indicators,
    add_structure,
    seed_sensitive,
)
from tests.support.research_support import NO_PERIOD, make_tools, settings_for

# A rule of the demo that fired: the single-position cap of the shipping stock
FIRED_NAME = "Synthetic Shipping A/S"


@dataclass
class Scene:
    db: DatabaseSettings
    item: ResearchItem
    isin: str
    loaded: Any  # the demo's settings, as the assessor's context reads them


@pytest.fixture
def scene(imported_policy_demo: Any) -> Scene:
    """The demo imported, its policy evaluated, public and sensitive data seeded."""
    loaded = imported_policy_demo
    db = loaded.settings.database
    inputs, instruments = policy_inputs(loaded, DEMO_NOW)
    identity, info = instruments[FIRED_NAME]
    fired = [
        each
        for each in evaluate_policy(inputs).results
        if each.instrument == identity and each.status != "ok"
    ]
    assert fired, "the demo rule did not fire"
    trigger = trigger_from_policy_result(
        fired[0], HoldingKind.HOLDING, DETECTED_AT, "e2e-1"
    )
    assert trigger is not None
    key = PostgresValuationReader(db).instruments()[identity].id
    settings = settings_for(db)
    add_bars(db, key)
    add_indicators(db, key)
    add_structure(db, key, MarketDataConfig.from_settings(settings).structure)
    for kind in ("filing", "announcement", "news"):
        add_evidence(db, key, kind)
    add_fundamentals(db, key)
    seed_sensitive(db, identity.isin, "seededbroker")
    stored = PostgresValuationReader(db).instruments()[identity]
    assert stored.name == FIRED_NAME
    profile = profile_from_identity(
        stored_identity(
            key,
            identity.isin,
            name=info.name,
            ticker=None,
            exchange=identity.mic,
            currency=identity.currency,
        )
    )
    return Scene(db, ResearchItem(trigger, profile), identity.isin, loaded)


def result_for(scene: Scene) -> dict[str, Any]:
    """A valid research result over the real tools, with the trigger's own figures."""
    tools = make_tools(scene.db)

    class Holder:
        pass

    holder = Holder()
    holder.tools = tools  # type: ignore[attr-defined]
    refs = refs_of(holder, scene.isin, scene.item.trigger)  # type: ignore[arg-type]
    text = json.dumps(normal_result(refs))
    values = scene.item.trigger.values
    text = text.replace("review_drop", scene.item.trigger.rule)
    text = text.replace("-12.5%", f"{values['value_pct']}%")
    text = text.replace("-10%", f"{values.get('limit_pct', 0)}%")
    answer: dict[str, Any] = json.loads(text)
    return answer


def ask_for(isin: str) -> tuple[int, dict[str, Any]]:
    """An answer that asks for the four tools about the instrument of the item."""
    names = (
        "get_price_history",
        "get_technicals",
        "get_fundamentals_summary",
        "get_news",
    )
    return tool_calls(
        *(
            (
                name,
                {"isin": isin} if name in NO_PERIOD else {"isin": isin, "days": None},
            )
            for name in names
        )
    )


def assessor_parts(scene: Scene) -> tuple[Any, Any]:
    """The assessor's tools and context reader over this database."""
    clock = FrozenClock(DEMO_NOW)
    tools = make_assessor_tools(scene.loaded, clock)
    return tools, make_assessment_context_reader(scene.loaded, clock, tools)


def assessed(scene: Scene) -> tuple[int, dict[str, Any]]:
    """A sound answer of the assessor: it copies the policy results of its input."""
    _, reader = assessor_parts(scene)
    payload = reader.context(scene.item.profile, None).payload
    return says(assessment_json(payload))


def run_case(
    scene: Scene, *after_research: tuple[int, dict[str, Any]]
) -> tuple[Any, Capture, Sink]:
    """The first research run answers with its tools and a result; `after_research` are
    the answers that follow: the critic's, and for a send-back the whole next round."""
    settings = settings_for(scene.db)
    capture = Capture(
        [ask_for(scene.isin), says_result(result_for(scene)), *after_research]
    )
    model = make_rig(settings, capture)
    client = FrameworkModelClient(settings, model.guard, ENDPOINT)
    sink = Sink()
    command = command_span(sink)
    assessor_tools, reader = assessor_parts(scene)
    run = make_research_run(
        settings,
        client,
        make_tools(scene.db),
        assessor_tools,
        reader,
        model.clock,
        command.spans,
    )
    with command.activate():
        result = asyncio.run(run.run([scene.item], model.run_id))
    command.end("ok", None)
    return result, capture, sink


def assert_clean(text: str) -> None:
    for name, value in SENSITIVE.items():
        assert value not in text, name
    for names in NEVER_SENT.values():
        for name in names:
            assert f'"{name}"' not in text, name


def telemetry(sink: Sink, caplog: pytest.LogCaptureFixture) -> str:
    """Every captured log line and exported span, and nothing a model was sent."""
    lines = [
        json.dumps(
            {key: str(value) for key, value in record.__dict__.items() if key != "args"}
        )
        for record in caplog.records
    ]
    return "\n".join([*lines, *(each.to_json() for each in sink.spans)])


def everything(capture: Capture, sink: Sink, caplog: pytest.LogCaptureFixture) -> str:
    bodies = json.dumps(capture.bodies, ensure_ascii=False)
    return "\n".join([bodies, telemetry(sink, caplog)])


def assert_table_fields_only(
    scene: Scene, sink: Sink, caplog: pytest.LogCaptureFixture
) -> None:
    """Every span attribute and every log field of the run is in the table of fields,
    with an accepted value (US6-AS6)."""
    models = deployment_names(settings_for(scene.db))
    spans = assert_only_table_fields(
        (dict(each.attributes or {}) for each in sink.spans), models
    )
    lines = assert_only_table_fields(table_fields_of_records(caplog.records), models)
    assert spans and lines  # something was checked


def assert_no_instrument(text: str, isin: str, name: str = FIRED_NAME) -> None:
    """The instrument's name and ISIN may go to the model, never to a log or a span."""
    assert name not in text
    assert isin not in text


def test_a_fired_rule_ends_accepted_with_facts_and_links(
    scene: Scene, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        result, capture, sink = run_case(
            scene, says(critique_json("accept")), assessed(scene)
        )

    (item,) = result.results
    assert isinstance(item, ItemAccepted)
    assert item.rounds == 1
    assert item.facts.facts and item.facts.links
    # research (two requests), the critic and the assessor
    assert len(capture.bodies) == 4
    assert_clean(everything(capture, sink, caplog))
    assert_no_instrument(telemetry(sink, caplog), scene.isin)
    assert_table_fields_only(scene, sink, caplog)
    assert result.summary.accepted == 1


def test_a_revision_then_an_accept_sends_no_sensitive_value_in_any_request(
    scene: Scene, caplog: pytest.LogCaptureFixture
) -> None:
    revised = {**result_for(scene), "confidence": "low"}
    later = [
        says(critique_json("revise", issue("overconfidence"))),
        ask_for(scene.isin),
        says_result(revised),
        says(critique_json("accept")),
        assessed(scene),
    ]

    with caplog.at_level(logging.DEBUG):
        result, capture, sink = run_case(scene, *later)

    (item,) = result.results
    assert isinstance(item, ItemAccepted)
    assert item.rounds == 2
    # Research (two requests), the critic, the send-back research (two), the critic and
    # the assessor
    assert len(capture.bodies) == 7
    send_back = capture.bodies[3]
    assert len(send_back["input"]) == 2  # the item and the review note
    assert "overconfidence" in json.dumps(send_back)
    # Every request is searched, the send-back and the second review included
    for body in capture.bodies:
        assert_clean(json.dumps(body, ensure_ascii=False))
    assert_clean(everything(capture, sink, caplog))
    assert_no_instrument(telemetry(sink, caplog), scene.isin)
    assert_table_fields_only(scene, sink, caplog)
    assert "send_back" in [each.name for each in sink.spans]


def test_a_rejected_critique_ends_with_the_reason_facts_and_links(
    scene: Scene, caplog: pytest.LogCaptureFixture
) -> None:
    verdict = says(critique_json("reject", issue("unsupported_claim", "0")))

    with caplog.at_level(logging.DEBUG):
        result, capture, sink = run_case(scene, verdict)

    (item,) = result.results
    assert isinstance(item, ItemInsufficient)
    assert [each.reason for each in item.reasons] == [Reason.CRITIC_REJECTED]
    assert item.facts.facts and item.facts.links
    assert_clean(everything(capture, sink, caplog))
    assert_no_instrument(telemetry(sink, caplog), scene.isin)
    assert_table_fields_only(scene, sink, caplog)


def test_the_search_finds_a_value_that_does_leak() -> None:
    with pytest.raises(AssertionError):
        assert_clean(json.dumps({"input": [f"balance {SENSITIVE['cash']}"]}))
    with pytest.raises(AssertionError):
        assert_clean(json.dumps({"input": {"account_number": "x"}}))
    leaking = Sink()
    capture = Capture([])
    capture.bodies.append({"input": SENSITIVE["account_number"]})
    with pytest.raises(AssertionError):
        assert_clean(everything(capture, leaking, _NoLogs()))  # type: ignore[arg-type]
    made_up_isin = "DK0000000019"
    for value in (FIRED_NAME, made_up_isin):
        with pytest.raises(AssertionError):
            assert_no_instrument(
                f'{{"attributes": {{"note": "{value}"}}}}', made_up_isin
            )


class _NoLogs:
    records: list[logging.LogRecord] = []


def test_no_network_call_is_made(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a network call")

    # The database is local and already connected by the fixture; a new connection is
    # allowed, any other destination is not
    real = socket.socket.connect

    def local_only(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "localhost", "::1"):
            refuse()
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)

    result, _, _ = run_case(scene, says(critique_json("accept")), assessed(scene))

    assert isinstance(result.results[0], ItemAccepted)


def test_an_item_goes_from_import_through_the_assessor_to_its_report(
    scene: Scene, caplog: pytest.LogCaptureFixture
) -> None:
    """Spec 039, US5-AS4."""
    _, reader = assessor_parts(scene)
    payload = reader.context(scene.item.profile, None).payload
    dropped = any(
        each["rule"] == "review_drop" and each["status"] == "warn"
        for each in payload["portfolio"]["policy"]["results"]
    )
    # The assessor proposes "watch" and the research has a sourced event: the rules
    # keep it, unless the review drop has fired, which raises it to "review"
    expected = Category.REVIEW if dropped else Category.WATCH

    with caplog.at_level(logging.DEBUG):
        result, capture, sink = run_case(
            scene, says(critique_json("accept")), assessed(scene)
        )
        (item,) = result.results
        lines = item_report_lines(item, scene.loaded.settings.reports.disclaimer)

    assert isinstance(item, ItemAccepted)
    assert item.decision.category is expected
    report = "\n".join(lines)
    names = {Category.WATCH: "Watch", Category.REVIEW: "Review"}
    assert f"## Category\n- {names[expected]}" in report
    assert FIRED_NAME in report
    assert_clean(report)
    assert_clean(everything(capture, sink, caplog))
    assert_no_instrument(telemetry(sink, caplog), scene.isin)
    assert_table_fields_only(scene, sink, caplog)
    assert "assessor" in [each.name for each in sink.spans]
