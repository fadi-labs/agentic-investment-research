"""Tool requests through the guard (spec 027, T005, contracts/client-extension.md).

The caller gets the arguments in the result. No record, log line, error message or
`repr` has them, for each outcome. The existing tests of spec 023 pass unchanged.
"""

import json
import logging
from typing import Any

import pytest

from agentic_investment_research.application.models.model_calls import (
    CallRecord,
    ModelCallError,
    ToolRequest,
)
from agentic_investment_research.application.transport import Response
from agentic_investment_research.domain.model_calls import ModelOutcome
from tests.support.model_fakes import (
    FakeCallStore,
    Scripted,
    answer,
    call_body,
    make_rig,
    settings_from,
)

Values = dict[str, dict[str, Any]]
MARKER = "MADE-UP ARGUMENT 91c2"


def with_request(status: str = "completed", **more: Any) -> Response:
    body = {
        "status": status,
        "output": [
            {
                "type": "function_call",
                "id": "fc_1",
                "call_id": "call_1",
                "name": "get_news",
                "arguments": f'{{"query":"{MARKER}"}}',
                "status": "completed",
            }
        ],
        **more,
    }
    return answer(200, json.dumps(body))


def test_the_caller_gets_the_request_with_its_arguments(documented: Values) -> None:
    rig = make_rig(settings_from(documented), Scripted([with_request()]))

    result = rig.send(call_body("Made-up prompt."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.requests == (
        ToolRequest("call_1", "get_news", f'{{"query":"{MARKER}"}}'),
    )
    assert result.tool_calls == ("get_news",)


def test_the_record_keeps_the_name_and_count_and_never_the_arguments(
    documented: Values,
) -> None:
    rig = make_rig(settings_from(documented), Scripted([with_request()]))

    rig.send(call_body("Made-up prompt."))

    (record,) = rig.store.records
    assert record.tool_calls == ("get_news",)
    assert MARKER not in repr(record)
    assert not any(isinstance(value, ToolRequest) for value in vars(record).values())


@pytest.mark.parametrize("status", ["completed", "incomplete", "failed"])
def test_no_log_line_or_repr_holds_the_arguments_for_each_outcome(
    documented: Values, caplog: pytest.LogCaptureFixture, status: str
) -> None:
    caplog.set_level(logging.DEBUG)
    rig = make_rig(settings_from(documented), Scripted([with_request(status)]))

    result = rig.send(call_body("Made-up prompt."))

    assert MARKER not in repr(result)
    assert MARKER not in caplog.text
    assert all(MARKER not in str(each.__dict__) for each in caplog.records)
    assert MARKER not in repr(rig.store.records)


class BrokenStore(FakeCallStore):
    def record_call(self, record: CallRecord) -> None:
        raise RuntimeError("the store is down")


def test_a_store_failure_keeps_the_result_and_leaks_no_arguments(
    documented: Values,
) -> None:
    rig = make_rig(
        settings_from(documented), Scripted([with_request()]), store=BrokenStore()
    )

    with pytest.raises(ModelCallError) as failure:
        rig.send(call_body("Made-up prompt."))

    assert MARKER not in str(failure.value)
    assert MARKER not in repr(failure.value)
    assert failure.value.result is not None
    assert failure.value.result.requests[0].call_id == "call_1"
    assert MARKER not in repr(failure.value.result)


def test_a_call_with_no_request_has_none(documented: Values) -> None:
    rig = make_rig(settings_from(documented), Scripted([answer()]))

    assert rig.send(call_body("Made-up prompt.")).requests == ()
