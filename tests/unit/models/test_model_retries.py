"""Bounded retries that never repeat a block (spec 023, T013).

US3-AS1 to US3-AS4, US3-AS6, US3-AS7, SC-006. The waits go to a recording sleep, so no
test waits. Expected waits are worked out from the settings: a first wait of 2 seconds
that doubles, or the larger `Retry-After`.
"""

import asyncio
import copy
import json
import threading
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentic_investment_research.application.models.model_calls import CallResult
from agentic_investment_research.application.transport import (
    ModelRequest,
    Response,
    TransportFailed,
    TransportSignInFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
)
from agentic_investment_research.infrastructure.models.transport import (
    HttpModelTransport,
)
from agentic_investment_research.infrastructure.replay import (
    NoRecording,
    RecordingUsedUp,
    ReplayModelTransport,
)
from tests.support.model_fakes import (
    Scripted,
    answer,
    call_body,
    make_rig,
    scenario_body,
    scenario_folder,
    settings_from,
)

Values = dict[str, dict[str, Any]]
OK = answer()
RATE_LIMITED = answer(429, "{}")
SERVER_ERROR = answer(503, "{}")
TIMEOUT = TransportTimeout("slow")
LOST = TransportFailed("lost")


def configured(
    documented: Values,
    *,
    retries: int = 2,
    backoff: Decimal | int = 2,
    timeout: int = 60,
) -> Values:
    documented["models"]["max_retries"] = retries
    documented["models"]["retry_backoff_seconds"] = backoff
    documented["models"]["agents"]["critic"]["timeout_seconds"] = timeout
    return documented


def test_a_timeout_then_a_429_then_a_good_answer_ends_completed_after_three_requests(
    documented: Values,
) -> None:
    transport = Scripted([TIMEOUT, RATE_LIMITED, OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.attempts == 3
    assert len(transport.received) == 3
    assert rig.sleep.waits == [2, 4]  # 2 seconds, doubled
    (record,) = rig.store.records
    assert record.attempts == 3
    assert record.latency_ms == 6000  # the waits are part of the call


def test_every_attempt_sends_the_same_body(documented: Values) -> None:
    transport = Scripted([SERVER_ERROR, SERVER_ERROR, OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    rig.send(call_body("Made-up."))

    first, second, third = (each.json for each in transport.received)
    assert first == second == third


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [("3", 3), ("1", 2), ("2", 2), ("0", 2), ("10", 10)],
)
def test_the_wait_is_the_larger_of_the_backoff_and_retry_after(
    documented: Values, retry_after: str, expected: int
) -> None:
    transport = Scripted([answer(429, "{}", retry_after=retry_after), OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert rig.sleep.waits == [expected]


def test_a_retry_after_that_is_not_a_number_is_ignored(documented: Values) -> None:
    transport = Scripted(
        [answer(429, "{}", retry_after="Wed, 21 Oct 2026 07:28:00 GMT"), OK]
    )
    rig = make_rig(settings_from(configured(documented)), transport)

    rig.send(call_body("Made-up."))

    assert rig.sleep.waits == [2]


def test_a_retry_after_past_the_deadline_ends_the_call_without_waiting(
    documented: Values,
) -> None:
    transport = Scripted([answer(429, "{}", retry_after="500"), OK])
    rig = make_rig(settings_from(configured(documented, timeout=60)), transport)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.TIMEOUT
    assert len(transport.received) == 1
    assert rig.sleep.waits == []


def test_four_failures_with_two_retries_send_exactly_three_requests(
    documented: Values,
) -> None:
    transport = Scripted([TIMEOUT, SERVER_ERROR, RATE_LIMITED, SERVER_ERROR])
    rig = make_rig(settings_from(configured(documented, retries=2)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 3
    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.RATE_LIMIT  # the last one
    assert result.attempts == 3
    assert rig.sleep.waits == [2, 4]


def test_no_retries_means_one_request(documented: Values) -> None:
    transport = Scripted([TIMEOUT, OK])
    rig = make_rig(settings_from(configured(documented, retries=0)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 1
    assert result.failure_reason is FailureReason.TIMEOUT
    assert rig.sleep.waits == []


@pytest.mark.parametrize("error", [TIMEOUT, LOST])
def test_a_timeout_and_a_lost_connection_are_retried(
    documented: Values, error: Exception
) -> None:
    transport = Scripted([error, OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    assert rig.send(call_body("Made-up.")).outcome is ModelOutcome.COMPLETED
    assert len(transport.received) == 2


@pytest.mark.parametrize("status", [500, 502, 503, 599])
def test_every_5xx_is_retried(documented: Values, status: int) -> None:
    transport = Scripted([answer(status, "{}"), OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    assert rig.send(call_body("Made-up.")).outcome is ModelOutcome.COMPLETED


@pytest.mark.parametrize(
    "scenario",
    [
        "blocked-input",
        "filtered-output",
        "refused",
        "incomplete",
        "bad-request",
        "unauthorized",
        "forbidden",
        "unreadable",
    ],
)
def test_a_block_a_refusal_and_other_answers_are_sent_exactly_once(
    documented: Values, scenario: str
) -> None:
    transport = ReplayModelTransport(scenario_folder(scenario))
    rig = make_rig(
        settings_from(configured(documented, retries=5)), transport, with_tokens=False
    )

    result = rig.send(scenario_body(scenario))

    assert len(transport.received) == 1
    assert result.attempts == 1
    assert rig.sleep.waits == []


@pytest.mark.parametrize("status", [400, 403, 404, 422])
def test_another_http_error_is_sent_once(documented: Values, status: int) -> None:
    transport = Scripted([answer(status, "{}"), OK])
    rig = make_rig(settings_from(configured(documented, retries=5)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 1
    assert result.failure_reason is FailureReason.BAD_REQUEST or status == 403


def test_a_missing_recording_is_not_retried(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(configured(documented, retries=5)), transport)

    with pytest.raises(NoRecording):
        rig.send(call_body("A prompt that no recording has."))

    assert len(transport.received) == 1
    assert rig.sleep.waits == []


def test_a_used_up_recording_is_not_retried(documented: Values, tmp_path: Path) -> None:
    body = call_body("Made-up two-step.")
    recording = {
        "format": 1,
        "synthetic": True,
        "kind": "model",
        "request": {"deployment": "gpt-5-mini", "json": body},
        "responses": [{"status": 429, "json": {}}, {"status": 503, "json": {}}],
    }
    (tmp_path / "two.json").write_text(json.dumps(recording), encoding="utf-8")
    transport = ReplayModelTransport(tmp_path)
    rig = make_rig(settings_from(configured(documented, retries=5)), transport)

    with pytest.raises(RecordingUsedUp):
        rig.send(body)

    assert len(transport.received) == 3  # two answers, then the one that failed
    assert rig.sleep.waits == [2, 4]


def test_a_401_gets_one_more_attempt_with_a_fresh_token(documented: Values) -> None:
    transport = Scripted([answer(401, "{}"), OK])
    rig = make_rig(settings_from(configured(documented)), transport)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.attempts == 2
    assert rig.tokens.refreshes == 1
    assert rig.sleep.waits == []


def test_a_second_401_ends_failed_with_sign_in_and_is_not_a_loop(
    documented: Values,
) -> None:
    transport = Scripted([answer(401, "{}")])
    rig = make_rig(settings_from(configured(documented, retries=5)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 2
    assert rig.tokens.refreshes == 1
    assert result.failure_reason is FailureReason.SIGN_IN


def test_a_401_with_no_retries_is_sent_once_and_the_token_is_kept(
    documented: Values,
) -> None:
    transport = Scripted([answer(401, "{}"), OK])
    rig = make_rig(settings_from(configured(documented, retries=0)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 1
    assert rig.tokens.refreshes == 0
    assert result.failure_reason is FailureReason.SIGN_IN


def test_a_failure_to_get_a_token_is_not_retried(documented: Values) -> None:
    transport = Scripted([TransportSignInFailed("no token"), OK])
    rig = make_rig(settings_from(configured(documented, retries=5)), transport)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 1
    assert result.failure_reason is FailureReason.SIGN_IN


def test_attempts_and_waits_end_within_the_timeout_of_the_call(
    documented: Values,
) -> None:
    transport = Scripted([TIMEOUT])
    rig = make_rig(
        settings_from(configured(documented, retries=10, backoff=2, timeout=10)),
        transport,
    )

    result = rig.send(call_body("Made-up."))

    # Waits of 2, 4 and then 8, which would end past the 10 seconds: the third is not
    # taken, so the call ends at 6 seconds with `timeout`
    assert rig.sleep.waits == [2, 4]
    assert len(transport.received) == 3
    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.TIMEOUT
    assert sum(rig.sleep.waits) < 10
    assert result.latency_ms <= 10_000


def test_each_attempt_gets_the_time_that_is_left(documented: Values) -> None:
    transport = Scripted([TIMEOUT, SERVER_ERROR, OK])
    rig = make_rig(
        settings_from(configured(documented, retries=3, backoff=2, timeout=30)),
        transport,
    )

    rig.send(call_body("Made-up."))

    assert [each.timeout_seconds for each in transport.received] == [30.0, 28.0, 24.0]


def test_the_backoff_is_a_setting(documented: Values) -> None:
    transport = Scripted([SERVER_ERROR, SERVER_ERROR, OK])
    rig = make_rig(
        settings_from(configured(documented, backoff=Decimal("0.5"))), transport
    )

    rig.send(call_body("Made-up."))

    assert rig.sleep.waits == [0.5, 1.0]


FAILURES = st.sampled_from(
    [
        ("timeout", TIMEOUT),
        ("lost", LOST),
        ("429", RATE_LIMITED),
        ("503", SERVER_ERROR),
        ("400", answer(400, "{}")),
        ("403", answer(403, "{}")),
        ("401", answer(401, "{}")),
        ("block", answer(400, '{"error": {"code": "content_filter"}}')),
        ("ok", OK),
    ]
)


@given(
    sequence=st.lists(FAILURES, min_size=1, max_size=12),
    retries=st.integers(min_value=0, max_value=5),
    with_tokens=st.booleans(),
)
@settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_the_requests_never_exceed_the_retries_plus_one(
    documented: Values,
    sequence: list[tuple[str, Response | Exception]],
    retries: int,
    with_tokens: bool,
) -> None:
    transport = Scripted([item for _, item in sequence])
    documented = copy.deepcopy(documented)
    rig = make_rig(
        settings_from(configured(documented, retries=retries, timeout=600)),
        transport,
        with_tokens=with_tokens,
    )

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) <= retries + 1
    assert result.attempts == len(transport.received)
    assert len(rig.store.records) == 1
    first = sequence[0][0]
    if first in {"400", "403", "block", "ok"}:
        assert len(transport.received) == 1


def test_a_redirect_is_sent_once_and_ends_failed_redirected(documented: Values) -> None:
    # The real transport on a mock network: one 302, then a 200 that must never be asked
    seen: list[httpx.Request] = []

    def handler(sent: httpx.Request) -> httpx.Response:
        seen.append(sent)
        if len(seen) == 1:
            return httpx.Response(
                302, headers={"location": "https://elsewhere.example.invalid/x"}
            )
        return httpx.Response(200, json={"status": "completed", "output": []})

    class Tokens:
        def bearer(self) -> str:
            return "SEEDED-BEARER-MARKER-77aa"

    sender = HttpModelTransport(
        "https://fake-resource.openai.azure.com/openai/v1/",
        Tokens(),
        httpx.MockTransport(handler),
    )
    rig = make_rig(settings_from(configured(documented, retries=3)), sender)

    result = rig.send(call_body("Made-up."))

    assert len(seen) == 1
    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.REDIRECTED
    assert result.attempts == 1
    assert rig.sleep.waits == []
    (record,) = rig.store.records
    assert record.failure_reason is FailureReason.REDIRECTED


def test_an_attempt_that_outlasts_the_time_limit_is_cut_at_the_limit(
    documented: Values,
) -> None:
    # The transport hangs; the time limit of the call, not the library's per-step
    # timeouts, ends the wait
    release = threading.Event()

    class Hanging:
        def __init__(self) -> None:
            self.received = 0

        def send(self, request: ModelRequest) -> Response:
            self.received += 1
            release.wait(timeout=1.5)
            return OK

    hanging = Hanging()
    rig = make_rig(settings_from(configured(documented, retries=0, timeout=1)), hanging)

    async def timed() -> tuple[CallResult, float]:
        # Measured inside the loop: closing it waits for the blocked thread to end
        started = time.monotonic()
        done = await rig.guard.send(rig.context(), call_body("Made-up."))
        return done.result, time.monotonic() - started

    result, elapsed = asyncio.run(timed())

    release.set()
    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.TIMEOUT
    assert result.attempts == 1
    assert elapsed < 1.4  # cut at about 1 second, not after the 1.5 second block


def test_no_attempt_follows_a_401_when_the_time_limit_has_passed(
    documented: Values,
) -> None:
    holder: list[Any] = []

    def spend_the_time(request: ModelRequest) -> None:
        holder[0].clock.advance(timedelta(seconds=61))

    transport = Scripted([answer(401, "{}"), OK], on_send=spend_the_time)
    rig = make_rig(settings_from(configured(documented, timeout=60)), transport)
    holder.append(rig)

    result = rig.send(call_body("Made-up."))

    assert len(transport.received) == 1  # no request with a zero or negative timeout
    assert rig.tokens.refreshes == 1
    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.TIMEOUT
    assert result.attempts == 1
    assert all((r.timeout_seconds or 0) > 0 for r in transport.received)


def test_the_attempt_after_a_401_gets_only_the_time_that_is_left(
    documented: Values,
) -> None:
    holder: list[Any] = []

    def spend_the_time(request: ModelRequest) -> None:
        if len(holder) == 1:
            holder[0].clock.advance(timedelta(seconds=45))

    transport = Scripted([answer(401, "{}"), OK], on_send=spend_the_time)
    rig = make_rig(settings_from(configured(documented, timeout=60)), transport)
    holder.append(rig)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert [r.timeout_seconds for r in transport.received] == [60, 15]
