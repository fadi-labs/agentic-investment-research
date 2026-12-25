"""Stored recent-high evidence failure cases for synthetic policy inputs."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
)
from agentic_investment_research.application.policy.policy import (
    PolicyHistoryRequest,
    StoredPolicyHistory,
    recent_high_inputs,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.figures import PriceUsed
from agentic_investment_research.domain.policy.investment_policy import (
    RecentHighInput,
    evaluate_policy,
)
from tests.support.market_data_fakes import FakeCalendars
from tests.unit.policy.test_investment_policy_reference import ON, reference_input


def review(found: object, identity: object) -> object:
    return next(
        result
        for result in found.results
        if result.instrument == identity and result.rule == "review_drop"
    )


def test_missing_history_after_entry_and_internal_gap_are_unavailable() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = RecentHighInput(
        source="recorded",
        closes=((date(2026, 9, 30), Decimal("100")), (ON, Decimal("80"))),
        sessions=(date(2026, 9, 30), ON),
    )

    first = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    assert review(first, identity).reason == "insufficient_history"

    histories[identity] = RecentHighInput(
        source="recorded",
        closes=(
            (date(2026, 9, 28), Decimal("100")),
            (date(2026, 9, 30), Decimal("90")),
            (ON, Decimal("80")),
        ),
        sessions=(date(2026, 9, 28), date(2026, 9, 29), ON),
    )
    second = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    assert review(second, identity).reason == "history_incomplete"


def test_missing_split_list_and_source_history_have_explicit_reasons() -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    histories = dict(inputs.recent_high_inputs)
    histories[identity] = replace(histories[identity], split_list_available=False)

    pending = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    assert review(pending, identity).reason == "splits_pending"

    histories[identity] = replace(histories[identity], history_available=False)
    absent = evaluate_policy(replace(inputs, recent_high_inputs=histories))
    assert review(absent, identity).reason == "insufficient_history"


class HistoryReader:
    def __init__(self) -> None:
        self.requests: tuple[PolicyHistoryRequest, ...] = ()

    def recent_histories(
        self, requests: tuple[PolicyHistoryRequest, ...]
    ) -> dict[object, StoredPolicyHistory]:
        self.requests = requests
        return {
            request.instrument: StoredPolicyHistory(
                source=request.source,
                closes=((request.first, Decimal("100")), (request.last, Decimal("80"))),
                split_events=(SplitEvent(date(2026, 10, 1), Decimal(2), Decimal(1)),),
                split_list_id=17,
                history_available=True,
                split_list_available=True,
            )
            for request in requests
        }


def test_history_assembly_routes_export_prices_and_requests_the_full_window(
    documented: dict[str, Any],
) -> None:
    inputs, identities = reference_input()
    identity = identities["O1"]
    holdings = tuple(
        replace(
            each,
            price=PriceUsed(Decimal(80), "DKK", ON, "holdings_export", Freshness.FRESH),
        )
        if each.instrument == identity
        else each
        for each in inputs.valuation.holdings
    )
    valuation = replace(inputs.valuation, holdings=holdings)
    history_reader = HistoryReader()
    settings = Settings.model_validate(documented)
    policy = inputs.policy
    built = recent_high_inputs(
        valuation,
        inputs.open_lots,
        inputs.sleeves,
        {identity: 41},
        policy,
        history_reader,
        FakeCalendars({}),
        ValuationConfig.from_settings(settings),
    )

    assert history_reader.requests == (
        PolicyHistoryRequest(
            identity,
            41,
            "eodhd",
            date(2026, 9, 28),
            ON,
        ),
    )
    assert built[identity].source == "eodhd"
    assert built[identity].sessions == (
        date(2026, 9, 28),
        date(2026, 9, 29),
        date(2026, 9, 30),
        date(2026, 10, 1),
        ON,
    )
    assert built[identity].split_list_id == 17
