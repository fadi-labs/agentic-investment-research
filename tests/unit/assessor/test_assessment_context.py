"""The policy results and the input of the assessor for one item (spec 039, R2 to R4).

Over the made-up portfolio R: 100,000 DKK, of which N is 16,000 and D 10,000. No
database, no model.
"""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContext,
    AssessmentContextReader,
    category_inputs,
)
from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
)
from agentic_investment_research.application.research.research_tools import (
    ToolResult,
)
from agentic_investment_research.domain.allowlist import (
    NEVER_SENT,
    DisallowedField,
    Narrowing,
    allowed_for_assessor,
    enforce,
)
from agentic_investment_research.domain.performance.figures import Missing
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryNote,
    StaleData,
    decide_category,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research import InstrumentProfile
from agentic_investment_research.domain.research.research_checks import shape_of_nothing
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.assessor_cases import FACTS, C, D, Rig, U, build_rig
from tests.support.market_data_harness import make_isin
from tests.support.research_fakes import shipped_settings
from tests.support.returns_app import NOW


def profile(identity: Identity) -> InstrumentProfile:
    assert identity.isin is not None
    return InstrumentProfile(
        "Synthetic", identity.isin, identity.mic, identity.currency, "stock"
    )


def read(rig: Rig, identity: Identity, size: str | None = None) -> AssessmentContext:
    reader = AssessmentContextReader(rig.loaded, rig.sources, rig.tools)
    return reader.context(profile(identity), None if size is None else Decimal(size))


@pytest.fixture(scope="module")
def rig() -> Rig:
    return build_rig(shipped_settings())


def of(context: AssessmentContext, identity: Identity, rule: PolicyRule) -> Any:
    return next(
        each
        for each in context.current.results
        if each.rule is rule and each.instrument == identity
    )


def keys(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for name, value in node.items():
            yield name
            yield from keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from keys(value)


def test_a_held_instrument_without_a_size(rig: Rig) -> None:
    context = read(rig, D)
    payload = context.payload

    assert context.held and context.sleeve == "core_stock"
    assert context.after is None
    assert not context.stale and not context.price_missing
    cap = of(context, D, PolicyRule.SINGLE_STOCK_CAP)
    assert cap.status is PolicyStatus.OVER_LIMIT_EXISTING  # 10% against a cap of 7%
    assert payload["instrument"]["isin"] == D.isin
    assert payload["position"] == {"held": True, "sleeve": "core_stock"}
    assert set(payload) == {
        "generated_at",
        "as_of",
        "instrument",
        "position",
        "portfolio",
    }
    assert set(payload["portfolio"]) >= {"exposure", "holdings", "policy"}
    assert "simulation" not in payload["portfolio"]
    rows = payload["portfolio"]["policy"]["results"]
    assert {each["isin"] for each in rows} == {D.isin, None}
    assert context.min_sources == 1 and context.opportunity_mode == "paper"


def test_a_candidate_with_a_size_is_simulated(rig: Rig) -> None:
    context = read(rig, C, "10")

    assert not context.held and context.sleeve == "core_stock"
    assert context.after is not None
    cap = next(
        each
        for each in context.after.results
        if each.instrument == C and each.rule is PolicyRule.SINGLE_STOCK_CAP
    )
    # 10% of 100,000 added: 10,000 of 110,000, above the 7% cap for a new position
    assert cap.status is PolicyStatus.WARN
    assert context.payload["journeys"] == {
        "journey_b": {"amount_pct_of_portfolio": "10.00"}
    }
    assert context.payload["portfolio"]["simulation"]["kind"] == "new_position"
    assert context.payload["position"]["held"] is False


def test_weights_turned_off_reach_the_model_but_not_the_rules(rig: Rig) -> None:
    narrowed = build_rig(
        shipped_settings(),
        privacy__share_with_models={
            "purchase_price_per_share": True,
            "unrealised_gain_pct": True,
            "days_held": True,
            "weights": False,
        },
    )

    context = read(narrowed, D, "5")

    assert "weight_pct" not in set(keys(context.payload))
    enforce(context.payload, allowed_for_assessor(Narrowing(weights=False)))
    assert of(context, D, PolicyRule.SINGLE_STOCK_CAP).value == Decimal("0.1")
    assert context.after is not None


@pytest.mark.parametrize(("identity", "size"), [(D, None), (D, "5"), (C, "10")])
def test_no_size_money_or_account_is_in_the_input(
    rig: Rig, identity: Identity, size: str | None
) -> None:
    context = read(rig, identity, size)
    text = json.dumps(context.payload)

    refused = {name for names in NEVER_SENT.values() for name in names}
    refused |= {"price", "average_purchase_price", "days_held", "value_base"}
    assert not refused & set(keys(context.payload))
    for value in ("100000", "16000", "10000", "regular", "Synthetic savings"):
        assert value not in text
    enforce(context.payload, allowed_for_assessor(Narrowing()))


def test_a_stale_price_is_marked(rig: Rig) -> None:
    later = replace(rig.sources, clock=FrozenClock(NOW + timedelta(days=10)))
    tools = AssessorTools(rig.loaded, later, rig.store)

    context = AssessmentContextReader(rig.loaded, later, tools).context(
        profile(D), None
    )

    assert context.stale


def test_a_candidate_with_no_price_is_missing_it(rig: Rig) -> None:
    context = read(rig, U)

    assert context.price_missing and not context.held
    assert not isinstance(context.current.results, Missing)


def test_the_evidence_is_that_of_the_input(rig: Rig) -> None:
    context = read(rig, C, "10")

    assert any(each.value == Decimal("10.00") for each in context.evidence.numbers)


def test_a_field_outside_the_allowlist_stops_the_input(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = rig.tools.call

    def leaking(name: object, arguments: object) -> object:
        answer = call(name, arguments)
        assert isinstance(answer, ToolResult)
        if name != "get_exposure":
            return answer
        portfolio = {**answer.payload["portfolio"], "price_per_share": "1.00"}
        return replace(answer, payload={**answer.payload, "portfolio": portfolio})

    monkeypatch.setattr(rig.tools, "call", leaking)

    with pytest.raises(DisallowedField, match="portfolio.price_per_share"):
        read(rig, D)


F = Identity(isin=make_isin("US000000001"), mic="XNYS", currency="USD")


def foreign(rate_on: str | None) -> Rig:
    """A candidate in dollars with a current price, and a rate of `rate_on`."""
    rig = build_rig(shipped_settings())
    rig.store.facts[F] = FACTS[C]
    rig.store.add(F, "Synthetic foreign")
    rig.store.price(F, "2026-12-11", "10")
    if rate_on is not None:
        rig.store.rate("USD", rate_on, "7")
    return rig


def test_a_candidate_with_a_current_rate_is_neither_stale_nor_missing() -> None:
    context = read(foreign("2026-12-11"), F)

    assert not context.stale and not context.price_missing
    assert context.stale_data == ()


def test_a_candidate_with_a_stale_rate_is_stale_as_of_the_rate() -> None:
    context = read(foreign("2026-11-02"), F)

    assert context.stale and not context.price_missing
    assert context.stale_data == (StaleData("exchange rate", date(2026, 11, 2)),)


def test_a_candidate_with_no_rate_is_missing_it() -> None:
    context = read(foreign(None), F)

    assert context.price_missing


def test_the_rules_get_the_stale_dates_and_the_given_size_from_the_context() -> None:
    context = read(foreign("2026-11-02"), F)
    shape = shape_of_nothing()
    # A size was given, and no policy after it could be worked out
    sized = replace(context, size_given=True, after=None)

    decision = decide_category(
        category_inputs(sized, Category.CONSIDER_BUYING, shape, context.evidence, False)
    )

    assert decision.stale_data == (StaleData("exchange rate", date(2026, 11, 2)),)
    assert CategoryNote.CAP_NOT_CHECKED_FOR_SIZE not in decision.notes
