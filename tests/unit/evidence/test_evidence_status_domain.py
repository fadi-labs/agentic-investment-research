"""The state of one row of the evidence section (spec 038, data-model.md "State rule")."""

from datetime import date, timedelta

import pytest

from agentic_investment_research.domain.evidence.evidence_status import (
    Attempt,
    EvidenceState,
    Standing,
    evidence_state,
)
from agentic_investment_research.domain.evidence.filings import (
    FeedReason,
    FilingsReason,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason

TODAY = date(2026, 12, 25)
LIMIT = 14
FREE = Standing("synthetic_source")
RECENT = TODAY - timedelta(days=1)
LONG_AGO = TODAY - timedelta(days=30)


def blocked(state: EvidenceState, reason: str) -> Standing:
    return Standing("synthetic_source", (state, reason))


def failed(reason: str) -> Attempt:
    return Attempt(FetchState.FAILED, reason)


def skipped(reason: str) -> Attempt:
    return Attempt(FetchState.NOT_FETCHED, reason)


@pytest.mark.parametrize(
    ("standing", "attempt", "success", "state", "reason"),
    [
        pytest.param(
            Standing(
                None,
                (EvidenceState.NOT_COVERED, FeedReason.NO_ANNOUNCEMENTS_SOURCE),
            ),
            None,
            None,
            EvidenceState.NOT_COVERED,
            "no_announcements_source",
            id="no-source",
        ),
        pytest.param(
            blocked(EvidenceState.NOT_COVERED, FeedReason.MARKET_NOT_SERVED),
            None,
            None,
            EvidenceState.NOT_COVERED,
            "market_not_served",
            id="market-not-served",
        ),
        pytest.param(
            FREE,
            skipped(FeedReason.PLAN_NOT_COVERED),
            RECENT,
            EvidenceState.NOT_COVERED,
            "plan_not_covered",
            id="plan-not-covered",
        ),
        pytest.param(
            blocked(EvidenceState.OFF, FeedReason.DISABLED),
            None,
            RECENT,
            EvidenceState.OFF,
            "disabled",
            id="provider-off",
        ),
        pytest.param(
            blocked(EvidenceState.OFF, FilingsReason.NO_CONTACT),
            None,
            None,
            EvidenceState.OFF,
            "no_contact",
            id="no-contact",
        ),
        pytest.param(
            blocked(EvidenceState.OFF, Reason.NO_API_KEY),
            None,
            None,
            EvidenceState.OFF,
            "no_api_key",
            id="no-key",
        ),
        pytest.param(
            blocked(EvidenceState.NOT_FETCHED, FeedReason.NO_TICKER),
            None,
            None,
            EvidenceState.NOT_FETCHED,
            "no_ticker",
            id="no-ticker",
        ),
        pytest.param(
            FREE,
            failed(Reason.TIMEOUT),
            RECENT,
            EvidenceState.FAILED,
            "timeout",
            id="failed",
        ),
        pytest.param(
            FREE,
            skipped(FilingsReason.COMPANY_NOT_FOUND),
            None,
            EvidenceState.NOT_FETCHED,
            "company_not_found",
            id="not-fetched",
        ),
        pytest.param(
            FREE,
            None,
            None,
            EvidenceState.NEVER_FETCHED,
            "run import",
            id="never-fetched",
        ),
        pytest.param(
            FREE,
            None,
            LONG_AGO,
            EvidenceState.OLD,
            "last fetched 30 days ago",
            id="old",
        ),
        pytest.param(
            FREE,
            Attempt(FetchState.UNCHANGED, None),
            RECENT,
            EvidenceState.FETCHED,
            None,
            id="fetched",
        ),
        # The order between the rows
        pytest.param(
            blocked(EvidenceState.OFF, FeedReason.DISABLED),
            failed(Reason.TIMEOUT),
            LONG_AGO,
            EvidenceState.OFF,
            "disabled",
            id="today's-settings-before-a-failure",
        ),
        pytest.param(
            blocked(EvidenceState.OFF, FeedReason.DISABLED),
            skipped(FeedReason.PLAN_NOT_COVERED),
            None,
            EvidenceState.OFF,
            "disabled",
            id="today's-settings-before-a-plan-answer",
        ),
        pytest.param(
            FREE,
            failed(Reason.TIMEOUT),
            LONG_AGO,
            EvidenceState.FAILED,
            "timeout",
            id="a-problem-before-old",
        ),
        pytest.param(
            FREE,
            failed(Reason.TIMEOUT),
            None,
            EvidenceState.FAILED,
            "timeout",
            id="a-problem-before-never",
        ),
        # A stored reason that today's settings no longer hold is ignored
        pytest.param(
            FREE,
            skipped(FeedReason.DISABLED),
            None,
            EvidenceState.NEVER_FETCHED,
            "run import",
            id="stale-off",
        ),
        pytest.param(
            FREE,
            skipped(FilingsReason.NO_CONTACT),
            RECENT,
            EvidenceState.FETCHED,
            None,
            id="stale-contact",
        ),
        pytest.param(
            FREE,
            skipped(Reason.NO_API_KEY),
            LONG_AGO,
            EvidenceState.OLD,
            "last fetched 30 days ago",
            id="stale-key",
        ),
        pytest.param(
            FREE,
            skipped(FeedReason.NO_TICKER),
            None,
            EvidenceState.NEVER_FETCHED,
            "run import",
            id="stale-ticker",
        ),
    ],
)
def test_the_state_rule(
    standing: Standing,
    attempt: Attempt | None,
    success: date | None,
    state: EvidenceState,
    reason: str | None,
) -> None:
    found = evidence_state(standing, attempt, success, TODAY, LIMIT)

    assert found == (state, reason)


def test_a_success_at_the_limit_is_fetched_and_one_day_past_it_is_old() -> None:
    at_limit = TODAY - timedelta(days=LIMIT)

    assert evidence_state(FREE, None, at_limit, TODAY, LIMIT) == (
        EvidenceState.FETCHED,
        None,
    )
    assert evidence_state(FREE, None, at_limit - timedelta(days=1), TODAY, LIMIT) == (
        EvidenceState.OLD,
        "last fetched 15 days ago",
    )
