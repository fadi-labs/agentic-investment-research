"""A store or rate failure is a clear error, never hidden (spec 023, REQ-022).

The guard keeps raising, because a paid call that is not recorded would escape the
monthly cap. The error is deliberate and holds no prompt, answer, token or detail of
the failure. Everything here is made up.
"""

import asyncio
from typing import Any

import pytest

from agentic_investment_research.application.models.model_calls import (
    CallRecord,
    ChatMessage,
    ModelCallError,
    ModelCallRequest,
)
from agentic_investment_research.domain.model_calls import ModelOutcome
from agentic_investment_research.infrastructure.models.framework import (
    FrameworkModelClient,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.support.model_fakes import (
    AGENT,
    FakeCallStore,
    FakeRates,
    Scripted,
    answer,
    call_body,
    make_rig,
    scenario_body,
    scenario_folder,
    settings_from,
)

Values = dict[str, dict[str, Any]]
SECRET = "SEEDED-DB-DETAIL-MARKER-7d41"


class BrokenStore(FakeCallStore):
    def __init__(self, broken: str) -> None:
        super().__init__()
        self.broken = broken

    def run_is_open(self, run_id: int) -> bool:
        if self.broken == "run_is_open":
            raise RuntimeError(f"connection {SECRET} lost")
        return super().run_is_open(run_id)

    def month_spend(self, start: Any, end: Any) -> Any:
        if self.broken == "month_spend":
            raise RuntimeError(f"connection {SECRET} lost")
        return super().month_spend(start, end)

    def record_call(self, record: CallRecord) -> None:
        if self.broken == "record_call":
            raise RuntimeError(f"connection {SECRET} lost")
        super().record_call(record)


class BrokenRates(FakeRates):
    def rate(self, base: str, quote: str, on_or_before: Any) -> Any:
        raise RuntimeError(f"connection {SECRET} lost")


def check_clear(error: ModelCallError) -> None:
    text = str(error) + repr(error)
    assert SECRET not in text
    assert error.__cause__ is None
    assert error.__suppress_context__ or error.__context__ is None


@pytest.mark.parametrize("broken", ["run_is_open", "month_spend"])
def test_a_store_that_cannot_be_read_stops_the_call_before_any_request(
    documented: Values, broken: str
) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport, store=BrokenStore(broken))

    with pytest.raises(ModelCallError) as failure:
        rig.send(call_body("Made-up."))

    check_clear(failure.value)
    assert failure.value.step == "store"
    assert failure.value.result is None
    assert transport.received == []


def test_a_rate_source_that_fails_stops_the_call_before_any_request(
    documented: Values,
) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport, rates=BrokenRates())

    with pytest.raises(ModelCallError) as failure:
        rig.send(call_body("Made-up."))

    check_clear(failure.value)
    assert failure.value.step == "rate"
    assert failure.value.result is None
    assert transport.received == []


def test_a_record_that_cannot_be_written_raises_and_keeps_the_completed_result(
    documented: Values,
) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(
        settings_from(documented), transport, store=BrokenStore("record_call")
    )

    with pytest.raises(ModelCallError) as failure:
        rig.send(scenario_body("completed"))

    check_clear(failure.value)
    assert failure.value.step == "store"
    kept = failure.value.result
    assert kept is not None
    assert kept.outcome is ModelOutcome.COMPLETED
    assert kept.text == "Made-up answer."
    assert "Made-up answer" not in str(failure.value) + repr(failure.value)
    assert "Made-up answer" not in repr(kept)


def test_the_framework_client_raises_the_same_error(
    documented: Values,
) -> None:
    documented["models"]["endpoint"] = (
        "https://fake-resource.openai.azure.com/openai/v1/"
    )
    settings = settings_from(documented)
    transport = Scripted([answer()])
    rig = make_rig(settings, transport, store=BrokenStore("month_spend"))
    client = FrameworkModelClient(
        settings, rig.guard, "https://fake-resource.openai.azure.com/openai/v1/"
    )

    with pytest.raises(ModelCallError) as failure:
        asyncio.run(
            client.call(
                rig.context(),
                ModelCallRequest(AGENT, [ChatMessage("user", "Made-up.")]),
            )
        )

    check_clear(failure.value)
    assert transport.received == []
