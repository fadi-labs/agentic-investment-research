"""The guard on the replay client and a fake store (spec 023, T010, T012, T014).

US5-AS3, US5-AS5, US5-AS8, US2-AS8, US4-AS10 and, in the later tests, the outcomes of
US2 and the cost of US4. Expected values come from the spec, never from the code.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.models.model_calls import (
    NoOpenRun,
    canonical_hash,
    month_window,
)
from agentic_investment_research.application.transport import (
    TransportFailed,
    TransportSignInFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    FxQuote,
    ModelOutcome,
    SafetyOutcome,
    TokenUsage,
)
from agentic_investment_research.infrastructure.replay import ReplayModelTransport
from tests.support.model_fakes import (
    AGENT,
    DEPLOYMENT,
    MAX_OUTPUT_TOKENS,
    NOW,
    FakeRates,
    Scripted,
    answer,
    call_body,
    make_rig,
    scenario_body,
    scenario_folder,
    settings_from,
    usd_dkk,
)

Values = dict[str, dict[str, Any]]


def test_a_completed_call_is_recorded_once(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport)

    result = rig.send(scenario_body("completed"))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.text == "Made-up answer."
    assert result.attempts == 1
    assert len(transport.received) == 1
    (record,) = rig.store.records
    assert record.run_id == rig.run_id
    assert (record.agent, record.agent_version) == (AGENT, "1")
    assert record.instructions_hash == "a" * 64
    assert record.model == DEPLOYMENT
    assert record.outcome is ModelOutcome.COMPLETED
    assert record.attempts == 1
    assert record.started_at == NOW
    assert record.input_hash == canonical_hash(scenario_body("completed")["input"])


def test_two_inputs_one_character_apart_give_different_hashes(
    documented: Values,
) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)

    rig.send(call_body("Made-up prompt A."))
    rig.send(call_body("Made-up prompt B."))
    rig.send(call_body("Made-up prompt A."))

    first, second, third = rig.store.records
    assert first.input_hash != second.input_hash
    assert first.input_hash == third.input_hash
    assert len(first.input_hash) == 64


def test_a_caller_cannot_raise_a_limit_or_choose_the_model(
    documented: Values,
) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)
    greedy = {
        **call_body("Made-up."),
        "model": "gpt-9-huge",
        "max_output_tokens": 1_000_000,
        "store": True,
    }

    rig.send(greedy)

    (sent,) = transport.received
    assert sent.deployment == DEPLOYMENT
    assert sent.json["model"] == DEPLOYMENT
    assert sent.json["max_output_tokens"] == MAX_OUTPUT_TOKENS
    assert sent.json["store"] is False
    assert sent.timeout_seconds == 60.0
    assert rig.store.records[0].model == DEPLOYMENT


def test_the_limits_follow_the_agent_of_the_call(documented: Values) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)

    rig.send(call_body("Made-up."), agent="research")

    (sent,) = transport.received
    assert sent.json["max_output_tokens"] == 8000
    assert sent.deployment == "gpt-5-mini"
    rig.send(call_body("Made-up."), agent="triage")
    assert transport.received[1].deployment == "gpt-5-nano"
    assert transport.received[1].json["max_output_tokens"] == 6000


def test_no_open_run_means_no_request(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, open_run=False)

    with pytest.raises(NoOpenRun):
        rig.send(scenario_body("completed"))

    assert transport.received == ()
    assert rig.store.records == []


def test_a_closed_run_is_refused_too(documented: Values) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)
    rig.store.close_run(rig.run_id, NOW)

    with pytest.raises(NoOpenRun):
        rig.send(call_body("Made-up."))

    assert transport.received == []


def test_an_unknown_agent_is_a_programming_error(documented: Values) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)

    with pytest.raises(ValueError, match="unknown agent"):
        rig.send(call_body("Made-up."), agent="nobody")

    assert transport.received == []


@pytest.mark.parametrize("field", ["previous_response_id", "conversation"])
def test_a_continuation_field_is_refused_before_any_request(
    documented: Values, field: str
) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)

    with pytest.raises(ValueError, match="stateless"):
        rig.send({**call_body("Made-up."), field: "resp_1"})

    assert transport.received == []


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TransportTimeout("t"), FailureReason.TIMEOUT),
        (TransportFailed("f"), FailureReason.UNREACHABLE),
        (TransportSignInFailed("s"), FailureReason.SIGN_IN),
    ],
)
def test_a_transport_error_is_a_failed_result_not_an_exception(
    documented: Values, error: Exception, reason: FailureReason
) -> None:
    rig = make_rig(settings_from(documented), Scripted([error]))

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is reason
    assert result.text is None
    (record,) = rig.store.records
    assert record.failure_reason is reason
    assert record.usage is None
    assert record.cost_budget is None


def test_the_guard_gives_back_the_raw_answer_for_the_framework(
    documented: Values,
) -> None:
    rig = make_rig(settings_from(documented), Scripted([answer(429, "{}")]))

    guarded = rig.send_guarded(call_body("Made-up."))

    assert guarded.response is not None
    assert guarded.response.status == 429
    assert guarded.result.failure_reason is FailureReason.RATE_LIMIT


def test_the_result_has_no_content_in_its_repr(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport)

    result = rig.send(scenario_body("completed"))

    assert "Made-up answer" not in repr(result)
    assert result.safety_outcome is SafetyOutcome.PASSED
    assert result.usage == TokenUsage(12_000, 3_000, 500)
    assert Decimal("0") < (result.cost.amount if result.cost else Decimal(0))


# -- Price, rate and cost (T014; US4-AS1, US4-AS4 to US4-AS6, US4-AS9) -------------


def test_the_worked_example_is_stored_with_its_rate_and_date(
    documented: Values,
) -> None:
    # 12,000 input and 3,000 output tokens of gpt-5-mini at 0.25 and 2.00 USD per
    # million, 7 DKK per USD: 9,000 / 1,000,000 x 7 = 0.063 DKK
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=usd_dkk("7"))

    result = rig.send(scenario_body("completed"))

    assert result.cost is not None
    assert result.cost.amount == Decimal("0.063")
    (record,) = rig.store.records
    assert record.cost_budget == Decimal("0.063")
    assert (record.price_currency, record.budget_currency) == ("USD", "DKK")
    assert record.fx is not None
    assert (record.fx.rate, record.fx.as_of) == (Decimal("7"), date(2026, 12, 17))
    assert record.fx.source == "frankfurter"
    assert record.fx.inverted is False
    assert record.usage == TokenUsage(12_000, 3_000, 500)


def test_the_latest_rate_on_or_before_the_local_date_is_used(
    documented: Values,
) -> None:
    rates = FakeRates(
        ("USD", "DKK", FxQuote(Decimal("6.5"), date(2026, 12, 10), "frankfurter")),
        ("USD", "DKK", FxQuote(Decimal("7"), date(2026, 12, 18), "frankfurter")),
        ("USD", "DKK", FxQuote(Decimal("9"), date(2026, 12, 19), "frankfurter")),
    )
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=rates)

    result = rig.send(scenario_body("completed"))

    assert result.cost is not None
    assert result.cost.amount == Decimal("0.063")  # 7, never the later 9
    assert rig.store.records[0].fx is not None
    assert rig.store.records[0].fx.as_of == date(2026, 12, 18)


def test_a_rate_dated_after_the_call_is_never_used(documented: Values) -> None:
    rates = usd_dkk("7", as_of=date(2026, 12, 19))
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=rates)

    result = rig.send(scenario_body("completed"))

    assert result.failure_reason is FailureReason.NO_RATE
    assert transport.received == ()


def test_the_date_of_the_rate_is_the_local_date_of_the_call(documented: Values) -> None:
    transport = Scripted([answer()])
    rig = make_rig(settings_from(documented), transport)
    # 23:30 UTC on 17 December is 00:30 on 18 December in Copenhagen
    rig.clock.set(datetime(2026, 12, 17, 23, 30, tzinfo=UTC))

    rig.send(call_body("Made-up."))

    assert rig.rates.asked == [("USD", "DKK", date(2026, 12, 18))]


def test_an_inverse_rate_is_exact_and_marked(documented: Values) -> None:
    rates = FakeRates(
        ("DKK", "USD", FxQuote(Decimal("0.125"), date(2026, 12, 17), "frankfurter"))
    )
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=rates)

    result = rig.send(scenario_body("completed"))

    # 9,000 / 1,000,000 x (1 / 0.125) = 0.009 x 8 = 0.072
    assert result.cost is not None
    assert result.cost.amount == Decimal("0.072")
    fx = rig.store.records[0].fx
    assert fx is not None
    assert (fx.rate, fx.inverted) == (Decimal("8"), True)


def test_no_rate_sends_nothing_and_is_recorded_with_zero_attempts(
    documented: Values,
) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=FakeRates())

    result = rig.send(scenario_body("completed"))

    assert result.outcome is ModelOutcome.FAILED
    assert result.failure_reason is FailureReason.NO_RATE
    assert result.attempts == 0
    assert result.cost is None
    assert transport.received == ()
    (record,) = rig.store.records
    assert record.attempts == 0
    assert record.cost_budget is None
    assert record.usage is None
    assert record.failure_reason is FailureReason.NO_RATE


def test_giving_a_rate_later_allows_the_call(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=FakeRates())
    assert rig.send(scenario_body("completed")).failure_reason is FailureReason.NO_RATE

    rig.rates.stored.append(
        ("USD", "DKK", FxQuote(Decimal("7"), date(2026, 12, 17), "frankfurter"))
    )

    assert rig.send(scenario_body("completed")).outcome is ModelOutcome.COMPLETED


def test_a_model_without_a_price_sends_nothing(documented: Values) -> None:
    settings = settings_from(documented)
    del settings.models.prices_per_million_tokens["gpt-5-mini"]
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings, transport)

    result = rig.send(scenario_body("completed"))

    assert result.failure_reason is FailureReason.NO_PRICE
    assert result.attempts == 0
    assert transport.received == ()
    (record,) = rig.store.records
    assert (record.attempts, record.cost_budget) == (0, None)
    assert rig.rates.asked == []


def test_equal_currencies_need_no_rate(documented: Values) -> None:
    documented["budget"]["currency"] = "USD"
    transport = ReplayModelTransport(scenario_folder("completed"))
    rig = make_rig(settings_from(documented), transport, rates=FakeRates())

    result = rig.send(scenario_body("completed"))

    assert result.cost is not None
    assert result.cost.amount == Decimal("0.009")
    assert rig.rates.asked == []
    assert rig.store.records[0].fx is None


def test_a_call_with_no_usage_has_no_tokens_and_no_cost_never_zero(
    documented: Values,
) -> None:
    transport = ReplayModelTransport(scenario_folder("no-usage"))
    rig = make_rig(settings_from(documented), transport)

    result = rig.send(scenario_body("no-usage"))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.usage is None
    assert result.cost is None
    (record,) = rig.store.records
    assert (record.usage, record.cost_budget, record.fx) == (None, None, None)


@pytest.mark.parametrize("scenario", ["blocked-input", "unauthorized", "server-error"])
def test_a_call_that_reports_no_usage_adds_nothing_to_the_spend(
    documented: Values, scenario: str
) -> None:
    documented["models"]["max_retries"] = 0
    transport = ReplayModelTransport(scenario_folder(scenario))
    rig = make_rig(settings_from(documented), transport, with_tokens=False)

    rig.send(scenario_body(scenario))

    assert rig.store.records[0].cost_budget is None
    start, end = month_window(NOW, ZoneInfo("Europe/Copenhagen"))
    assert rig.store.month_spend(start, end) == 0


def test_a_filtered_output_with_usage_is_priced(documented: Values) -> None:
    transport = ReplayModelTransport(scenario_folder("filtered-output"))
    rig = make_rig(settings_from(documented), transport)

    result = rig.send(scenario_body("filtered-output"))

    # 100 x 0.25 + 20 x 2.00 = 65, / 1,000,000 x 7 = 0.000455
    assert result.cost is not None
    assert result.cost.amount == Decimal("0.000455")
