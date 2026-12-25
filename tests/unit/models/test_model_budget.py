"""The month of the spend and the budget checks (spec 023, T006 and T015).

US4-AS8 and, for the guard, US4-AS7, US2-AS7, US3-AS5 and SC-010.
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agentic_investment_research.application.models.model_calls import (
    canonical_hash,
    month_window,
)
from agentic_investment_research.domain.model_calls import (
    FailureReason,
    ModelOutcome,
)
from tests.support.model_fakes import (
    NOW,
    FakeCallStore,
    Scripted,
    answer,
    call_body,
    make_rig,
    settings_from,
)

COPENHAGEN = ZoneInfo("Europe/Copenhagen")


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def test_a_local_month_starts_before_the_utc_month() -> None:
    # 2026-12-15 in Copenhagen (UTC+1): December begins at 2026-11-30 23:00 UTC
    start, end = month_window(utc(2026, 12, 15, 12), COPENHAGEN)

    assert start == utc(2026, 11, 30, 23)
    assert end == utc(2026, 12, 31, 23)


def test_the_month_changes_at_local_midnight() -> None:
    # 23:30 UTC on 30 November is 00:30 on 1 December in Copenhagen
    after, _ = month_window(utc(2026, 11, 30, 23, 30), COPENHAGEN)
    before, _ = month_window(utc(2026, 11, 30, 22, 59, 59), COPENHAGEN)

    assert after == utc(2026, 11, 30, 23)
    assert before == utc(2026, 10, 31, 23)


def test_the_end_of_a_month_is_the_start_of_the_next() -> None:
    _, end = month_window(utc(2026, 11, 10), COPENHAGEN)
    start, _ = month_window(end, COPENHAGEN)

    assert start == end


def test_a_leap_february_has_29_days() -> None:
    start, end = month_window(utc(2028, 2, 10, 12), COPENHAGEN)

    assert start == utc(2028, 1, 31, 23)
    assert end == utc(2028, 2, 29, 23)
    assert (end - start).days == 29


def test_a_plain_february_has_28_days() -> None:
    start, end = month_window(utc(2027, 2, 10, 12), COPENHAGEN)

    assert (end - start).days == 28


def test_the_daylight_saving_change_moves_the_start_by_the_offset_of_that_day() -> None:
    # Clocks go forward on 2026-03-29: March starts at UTC+1, April at UTC+2
    march_start, march_end = month_window(utc(2026, 3, 15), COPENHAGEN)
    april_start, _ = month_window(utc(2026, 4, 15), COPENHAGEN)

    assert march_start == utc(2026, 2, 28, 23)
    assert march_end == april_start == utc(2026, 3, 31, 22)
    # The month is one hour shorter than 31 whole days
    assert (march_end - march_start).total_seconds() == 31 * 24 * 3600 - 3600


def test_the_utc_zone_gives_the_utc_month() -> None:
    start, end = month_window(utc(2026, 12, 18), ZoneInfo("UTC"))

    assert (start, end) == (utc(2026, 12, 1), utc(2027, 1, 1))


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        month_window(datetime(2026, 12, 18), COPENHAGEN)  # noqa: DTZ001


def test_the_same_input_gives_the_same_hash_and_one_character_changes_it() -> None:
    first = canonical_hash({"input": "Made-up text.", "n": 1})

    assert first == canonical_hash({"n": 1, "input": "Made-up text."})
    assert first != canonical_hash({"input": "Made-up text,", "n": 1})
    assert len(first) == 64
    assert "Made-up" not in first


# -- The cap and the warn level, before every attempt (T015) -----------------------

Values = dict[str, dict[str, Any]]
# budget.model_monthly_cap is 50 and model_monthly_warn_at is 40 (DKK)
OK = answer(
    body='{"status": "completed", "output": [], "usage": '
    '{"input_tokens": 1000000, "output_tokens": 0}}'
)  # 1,000,000 x 0.25 / 1,000,000 x 7 = 1.75 DKK


def rig_with_spend(documented: Values, spend: str, *replies: Any):  # type: ignore[no-untyped-def]
    transport = Scripted(list(replies) or [OK])
    store = FakeCallStore(Decimal(spend))
    return make_rig(settings_from(documented), transport, store=store), transport


def test_below_the_warn_level_there_is_no_warning(documented: Values) -> None:
    rig, transport = rig_with_spend(documented, "39.99")

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.warning is None
    assert len(transport.received) == 1


def test_exactly_at_the_warn_level_the_call_is_made_with_a_warning(
    documented: Values,
) -> None:
    rig, transport = rig_with_spend(documented, "40")

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert len(transport.received) == 1
    assert result.warning is not None
    assert "40" in result.warning and "50" in result.warning
    assert "DKK" in result.warning


def test_between_the_warn_level_and_the_cap_the_call_is_made(
    documented: Values,
) -> None:
    rig, transport = rig_with_spend(documented, "49.99")

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert result.warning is not None
    assert len(transport.received) == 1


@pytest.mark.parametrize("spend", ["50", "50.01", "1000"])
def test_at_or_above_the_cap_nothing_is_sent(documented: Values, spend: str) -> None:
    rig, transport = rig_with_spend(documented, spend)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.BUDGET_REACHED
    assert result.attempts == 0
    assert result.failure_reason is None
    assert result.warning is not None
    assert transport.received == []
    (record,) = rig.store.records
    assert record.outcome is ModelOutcome.BUDGET_REACHED
    assert (record.attempts, record.cost_budget, record.usage) == (0, None, None)


def test_a_retry_that_finds_the_cap_reached_sends_nothing(documented: Values) -> None:
    transport = Scripted([answer(503, "{}"), OK])
    store = FakeCallStore()
    store.spend_script = [Decimal("10"), Decimal("50")]  # the second read is the retry
    rig = make_rig(settings_from(documented), transport, store=store)

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.BUDGET_REACHED
    assert len(transport.received) == 1
    assert result.attempts == 1  # the one request that was sent
    assert len(store.spend_reads) == 2


def test_the_spend_is_read_before_every_attempt(documented: Values) -> None:
    transport = Scripted([answer(503, "{}"), answer(429, "{}"), OK])
    store = FakeCallStore()
    rig = make_rig(settings_from(documented), transport, store=store)

    rig.send(call_body("Made-up."))

    assert len(store.spend_reads) == 3


def test_the_warning_is_given_once_even_when_the_spend_is_read_again(
    documented: Values,
) -> None:
    transport = Scripted([answer(503, "{}"), OK])
    store = FakeCallStore()
    store.spend_script = [Decimal("41"), Decimal("42")]
    rig = make_rig(settings_from(documented), transport, store=store)

    result = rig.send(call_body("Made-up."))

    assert result.warning is not None
    assert "41" in result.warning


def test_calls_of_the_previous_month_are_not_counted(documented: Values) -> None:
    transport = Scripted([OK])
    store = FakeCallStore()
    rig = make_rig(settings_from(documented), transport, store=store)
    start, end = month_window(NOW, ZoneInfo("Europe/Copenhagen"))
    rig.send(call_body("Made-up."))
    old = store.records[0]
    # A costly call that started one second before this month began
    store.records[0] = old.__class__(
        **{
            **vars(old),
            "started_at": start - timedelta(seconds=1),
            "cost_budget": Decimal(60),
        }
    )

    result = rig.send(call_body("Made-up."))

    assert result.outcome is ModelOutcome.COMPLETED
    assert store.spend_reads[-1] == (start, end)


def test_one_call_may_pass_the_cap_by_its_own_cost_and_the_next_is_refused(
    documented: Values,
) -> None:
    big = answer(
        body='{"status": "completed", "output": [], "usage": '
        '{"input_tokens": 20000000, "output_tokens": 0}}'
    )  # 20,000,000 x 0.25 / 1,000,000 x 7 = 35 DKK
    transport = Scripted([big])
    store = FakeCallStore(Decimal("20"))
    rig = make_rig(settings_from(documented), transport, store=store)

    first = rig.send(call_body("Made-up."))
    second = rig.send(call_body("Made-up."))

    assert first.outcome is ModelOutcome.COMPLETED  # 20 + 35 = 55, past the cap of 50
    assert first.cost is not None and first.cost.amount == Decimal("35")
    assert second.outcome is ModelOutcome.BUDGET_REACHED
    assert len(transport.received) == 1


def test_the_warning_is_one_log_event_with_no_amount(
    documented: Values, caplog: pytest.LogCaptureFixture
) -> None:
    rig, _ = rig_with_spend(documented, "44.44")
    caplog.set_level(logging.INFO)

    rig.send(call_body("Made-up."))

    warnings = [r for r in caplog.records if r.getMessage() == "model_spend_warning"]
    assert len(warnings) == 1
    assert "44.44" not in repr(vars(warnings[0]))
    # Only what a record has by itself: no field was added for the amounts
    assert set(vars(warnings[0])) - set(vars(logging.makeLogRecord({}))) <= {"message"}


def test_the_cap_check_does_not_hide_a_missing_price_or_rate(
    documented: Values,
) -> None:
    rig, transport = rig_with_spend(documented, "60")
    rig.rates.stored.clear()

    result = rig.send(call_body("Made-up."))

    # The price and rate are checked first: the call could not be made either way
    assert result.failure_reason is FailureReason.NO_RATE
    assert transport.received == []
