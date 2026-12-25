"""Policy evaluation and simulation do not log sensitive finance data."""

import logging
from decimal import Decimal

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import PriceUsed
from agentic_investment_research.domain.policy.investment_policy import (
    evaluate_policy,
    simulate_purchase,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import ON, reference_input


def test_evaluation_and_simulation_emit_no_sensitive_log_fields(
    caplog: object,
) -> None:
    inputs, _ = reference_input()
    candidate = Identity(isin=make_isin("DK000000017"), mic="XCSE", currency="DKK")
    references = dict(inputs.reference_fields)
    references[candidate] = ReferenceFields(type="stock")
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = "core_stock"
    caplog.set_level(logging.DEBUG)  # type: ignore[attr-defined]

    evaluate_policy(inputs)
    simulate_purchase(
        inputs,
        candidate,
        Amount(Decimal("73921846.25"), "DKK"),
        reference_fields=references,
        sleeves=sleeves,
        candidate_price=PriceUsed(
            Decimal("918273.45"), "DKK", ON, "recorded", Freshness.FRESH
        ),
    )
    held = next(
        state
        for state in inputs.positions
        if inputs.reference_fields[state.instrument].type == "stock"
    )
    alternate = Identity(
        isin=held.instrument.isin,
        mic="XNAS",
        currency="USD",
    )
    simulate_purchase(
        inputs,
        alternate,
        Amount(Decimal("918273.45"), "DKK"),
        reference_fields={
            **inputs.reference_fields,
            alternate: ReferenceFields(type="stock"),
        },
        sleeves={**inputs.sleeves, alternate: "core_stock"},
        candidate_price=PriceUsed(
            Decimal("918273.45"), "USD", ON, "recorded", Freshness.FRESH
        ),
    )

    assert caplog.text == ""  # type: ignore[attr-defined]
