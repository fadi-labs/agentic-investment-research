"""Sale simulations on synthetic reference portfolio R (spec 035, US3; REQ-010,
REQ-011). Every expected value is worked out by hand."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Coverage,
    Missing,
    PriceUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingInput,
    ValuationInput,
    concentration_after_trade,
    value_portfolio,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluationInput,
    PolicyRule,
    RecentHighInput,
    evaluate_policy,
)
from agentic_investment_research.domain.policy.sale_simulation import simulate_sale
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import CONTEXT, LedgerEntry
from tests.support.ledger_helpers import build, entry
from tests.support.market_data_harness import make_isin
from tests.unit.policy.test_investment_policy_reference import (
    ON,
    policy,
    reference_input,
)

SESSIONS = (
    date(2026, 9, 28),
    date(2026, 9, 29),
    date(2026, 9, 30),
    date(2026, 10, 1),
    ON,
)
# The high of the whole period is 120, that of the newer lot's period 100
CLOSES = (
    (date(2026, 9, 28), Decimal("120")),
    (date(2026, 9, 29), Decimal("110")),
    (date(2026, 9, 30), Decimal("100")),
    (date(2026, 10, 1), Decimal("95")),
    (ON, Decimal("80")),
)
OLD = Identity(isin=make_isin("DK000000081"), mic="XCSE", currency="DKK")
NEW = Identity(isin=make_isin("DK000000082"), mic="XCSE", currency="DKK")


def two_lots() -> list[LedgerEntry]:
    """Two purchases of the same listing, 50 shares each, a week apart."""
    return [
        entry(
            "buy",
            "2026-09-28",
            "b1",
            instrument=OLD,
            quantity="50",
            price="100 DKK",
            amount="-5000 DKK",
        ),
        entry(
            "buy",
            "2026-09-30",
            "b2",
            instrument=OLD,
            quantity="50",
            price="100 DKK",
            amount="-5000 DKK",
        ),
    ]


def inputs_of(
    entries: Sequence[LedgerEntry],
    *,
    method: str = "average",
    price: str = "80",
    sleeve: str = "opportunity",
    limit_scope: str = "new_positions",
    threshold: str = "0.10",
) -> PolicyEvaluationInput:
    """One listing, from a rebuilt ledger: its valuation, positions and open lots."""
    rebuilt = build(entries, method, until=ON)
    states = rebuilt.positions_on(ON)
    valuation = value_portfolio(
        ValuationInput(
            on=ON,
            base="DKK",
            top_n=5,
            settings_hash="synthetic-policy-hash",
            holdings=tuple(
                HoldingInput(
                    state.instrument,
                    ReferenceFields(type="stock"),
                    (AccountPosition("synthetic", state),),
                    PriceUsed(Decimal(price), "DKK", ON, "recorded", Freshness.FRESH),
                    None,
                )
                for state in states
            ),
        )
    )
    references = {
        holding.instrument: holding.reference for holding in valuation.holdings
    }
    return PolicyEvaluationInput(
        on=ON,
        base_currency="DKK",
        policy=replace(
            policy(limit_scope=limit_scope),
            review_drop_threshold=Decimal(threshold),
        ),
        valuation=valuation,
        positions=states,
        reference_fields=references,
        sleeves={each: sleeve for each in references},
        recent_high_inputs={
            each: RecentHighInput(source="recorded", closes=CLOSES, sessions=SESSIONS)
            for each in references
        },
        open_lots={
            each: tuple(
                lot
                for lot in rebuilt.lots
                if lot.instrument == each and lot.remaining_quantity > 0
            )
            for each in references
        },
    )


def result_of(evaluation: object, rule: PolicyRule) -> object:
    return next(each for each in evaluation.results if each.rule is rule)


def review_of(evaluation: object) -> object:
    return result_of(evaluation, PolicyRule.REVIEW_DROP)


# The concentration after a trade (T010)


def test_a_purchase_adds_to_the_group_of_the_listing() -> None:
    inputs, identities = reference_input()
    valuation = inputs.valuation
    total = valuation.portfolio.value
    assert isinstance(total, Amount)
    candidate = identities["S"]

    found = concentration_after_trade(
        valuation.holdings,
        candidate,
        Decimal("1000"),
        total.value + Decimal("1000"),
        5,
        valuation.portfolio.coverage,
    )

    assert not isinstance(found, Missing)
    # The group of S goes from 8,000 to 9,000 of 101,000; the five largest are
    # 48,000 + 16,000 + 10,000 + 10,000 + 9,000
    assert found.top_n_weight == CONTEXT.divide(Decimal("93000"), Decimal("101000"))
    assert candidate in found.top


def test_a_full_sale_drops_the_group_and_keeps_the_rest() -> None:
    inputs, identities = reference_input()
    valuation = inputs.valuation
    total = valuation.portfolio.value
    assert isinstance(total, Amount)
    sold = identities["N"]
    value = next(
        holding.value_base
        for holding in valuation.holdings
        if holding.instrument == sold
    )
    assert isinstance(value, Amount)

    found = concentration_after_trade(
        valuation.holdings,
        sold,
        -value.value,
        total.value - value.value,
        5,
        valuation.portfolio.coverage,
    )

    assert not isinstance(found, Missing)
    assert sold not in found.top
    assert found.top_n_weight == Decimal(1)
    assert found.effective_holdings == CONTEXT.divide(
        Decimal("84000") ** 2,
        sum(
            each.value_base.value**2
            for each in valuation.holdings
            if each.instrument != sold and isinstance(each.value_base, Amount)
        ),
    )


def test_a_total_of_zero_is_no_portfolio_value() -> None:
    inputs, identities = reference_input()
    valuation = inputs.valuation
    total = valuation.portfolio.value
    assert isinstance(total, Amount)

    found = concentration_after_trade(
        valuation.holdings,
        identities["S"],
        -Decimal("8000"),
        Decimal(0),
        5,
        valuation.portfolio.coverage,
    )

    assert found == Missing(ValuationReason.NO_PORTFOLIO_VALUE)


# The sale simulation (T011)


def test_a_full_sale_leaves_the_other_weights_over_the_new_total() -> None:
    # US3-AS1: all of N, 16,000 of 100,000
    inputs, identities = reference_input()
    sold = identities["N"]

    simulation = simulate_sale(inputs, sold, Decimal(1))

    assert simulation.instrument == sold
    assert simulation.share == Decimal(1)
    assert simulation.on == ON
    assert simulation.before == evaluate_policy(inputs)
    assert not any(result.instrument == sold for result in simulation.after.results)
    for result in simulation.after.results:
        if result.instrument is None or result.rule is PolicyRule.REVIEW_DROP:
            continue
        value = next(
            holding.value_base
            for holding in inputs.valuation.holdings
            if holding.instrument == result.instrument
        )
        assert isinstance(value, Amount)
        assert result.value == CONTEXT.divide(value.value, Decimal(84000))


def test_a_half_sale_moves_the_cap_and_keeps_the_review_drop() -> None:
    # US3-AS2: half of D, 5,000 of 95,000, review drop unchanged at 20%
    inputs, identities = reference_input()
    sold = identities["D"]

    simulation = simulate_sale(inputs, sold, Decimal("0.5"))

    cap = next(
        result
        for result in simulation.after.results
        if result.instrument == sold and result.rule is PolicyRule.SINGLE_STOCK_CAP
    )
    assert cap.value == CONTEXT.divide(Decimal(5000), Decimal(95000))
    review = next(
        result
        for result in simulation.after.results
        if result.instrument == sold and result.rule is PolicyRule.REVIEW_DROP
    )
    assert review.value == Decimal("0.2")
    assert review.status.value == "warn"


@pytest.mark.parametrize(
    ("scope", "expected"),
    [("new_positions", "over_limit_existing"), ("all_positions", "breach")],
)
def test_a_holding_still_above_its_cap_is_never_a_warn(
    scope: str, expected: str
) -> None:
    # US3-AS3: S is 8% of 100,000 and 7.26% of 99,200 after a tenth is sold
    inputs, identities = reference_input(limit_scope=scope)
    sold = identities["S"]

    simulation = simulate_sale(inputs, sold, Decimal("0.1"))

    cap = next(
        result
        for result in simulation.after.results
        if result.instrument == sold and result.rule is PolicyRule.SINGLE_STOCK_CAP
    )
    assert cap.value == CONTEXT.divide(Decimal(7200), Decimal(99200))
    assert cap.status.value == expected


@pytest.mark.parametrize("share", [Decimal(0), Decimal("-0.5"), Decimal("1.5")])
def test_a_share_outside_the_range_is_refused(share: Decimal) -> None:
    # US3-AS5
    inputs, identities = reference_input()

    with pytest.raises(ValueError, match="share"):
        simulate_sale(inputs, identities["N"], share)


def test_an_instrument_that_is_not_held_is_refused() -> None:
    # US3-AS5
    inputs, _ = reference_input()
    other = Identity(isin=make_isin("DK000000091"), mic="XCSE", currency="DKK")

    with pytest.raises(ValueError, match="held"):
        simulate_sale(inputs, other, Decimal(1))


def test_the_only_holding_sold_in_full_leaves_nothing_to_check() -> None:
    # US3-AS6
    inputs = inputs_of(two_lots(), sleeve="core_stock")

    simulation = simulate_sale(inputs, OLD, Decimal(1))

    assert simulation.after.results == ()
    assert simulation.after_concentration == Missing(ValuationReason.NO_PORTFOLIO_VALUE)


def test_a_sale_run_twice_gives_the_same_results() -> None:
    # US3-AS7
    inputs, identities = reference_input()
    before = inputs

    first = simulate_sale(inputs, identities["N"], Decimal("0.25"))
    second = simulate_sale(inputs, identities["N"], Decimal("0.25"))

    assert first == second
    assert inputs == before


# The oldest lots leave first (T012)


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_a_sale_that_uses_up_the_older_lot_moves_the_recent_high(method: str) -> None:
    # US3-AS4: the high is looked for from the newer lot's date only
    inputs = inputs_of(two_lots(), method=method)

    before = review_of(evaluate_policy(inputs))
    simulation = simulate_sale(inputs, OLD, Decimal("0.5"))
    after = review_of(simulation.after)

    assert before.review_basis.entry_date == date(2026, 9, 28)
    assert before.review_basis.basis_price == Decimal("120")
    assert after.review_basis.entry_date == date(2026, 9, 30)
    assert after.review_basis.basis_price == Decimal("100")
    assert after.value == Decimal("0.2")


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_the_average_purchase_price_per_share_does_not_change(method: str) -> None:
    # US3-AS4: under either cost method
    inputs = inputs_of(two_lots(), method=method, sleeve="core_stock")

    before = review_of(evaluate_policy(inputs))
    simulation = simulate_sale(inputs, OLD, Decimal("0.5"))
    after = review_of(simulation.after)

    assert before.review_basis.basis == "purchase_price"
    assert after.review_basis.basis_price == before.review_basis.basis_price
    assert after.value == before.value


@pytest.mark.parametrize("method", ["average", "fifo"])
def test_the_drop_at_exactly_the_threshold_does_not_move(method: str) -> None:
    # 100 bought, 90 now: a drop of exactly 10%
    inputs = inputs_of(two_lots(), method=method, price="90", sleeve="core_stock")

    before = review_of(evaluate_policy(inputs))
    simulation = simulate_sale(inputs, OLD, Decimal("0.5"))
    after = review_of(simulation.after)

    assert before.value == Decimal("0.1") and before.status.value == "warn"
    assert after.value == Decimal("0.1") and after.status.value == "warn"


def test_a_sale_smaller_than_the_older_lot_keeps_the_entry_date() -> None:
    inputs = inputs_of(two_lots())

    simulation = simulate_sale(inputs, OLD, Decimal("0.25"))
    after = review_of(simulation.after)

    assert after.review_basis.entry_date == date(2026, 9, 28)
    assert after.review_basis.basis_price == Decimal("120")


def test_a_listing_without_a_value_keeps_its_own_results() -> None:
    inputs = inputs_of(two_lots(), sleeve="core_stock")
    unvalued = replace(
        inputs,
        valuation=replace(
            inputs.valuation,
            holdings=tuple(
                replace(
                    holding,
                    value_base=Missing(ValuationReason.PRICE_MISSING),
                    weight=Missing(ValuationReason.PRICE_MISSING),
                )
                for holding in inputs.valuation.holdings
            ),
        ),
    )

    simulation = simulate_sale(unvalued, OLD, Decimal("0.5"))

    assert simulation.after.results
    assert simulation.after_concentration == Missing(ValuationReason.PRICE_MISSING)


def test_a_full_sale_of_a_listing_without_a_value_removes_it() -> None:
    inputs = inputs_of(two_lots(), sleeve="core_stock")
    missing = Missing(ValuationReason.PRICE_MISSING)
    valuation = inputs.valuation
    unvalued = replace(
        inputs,
        valuation=replace(
            valuation,
            holdings=tuple(
                replace(each, value_base=missing, weight=missing)
                for each in valuation.holdings
            ),
            portfolio=replace(valuation.portfolio, coverage=Coverage(left_out=1)),
        ),
    )

    simulation = simulate_sale(unvalued, OLD, Decimal(1))

    assert not any(each.instrument == OLD for each in simulation.after.results)
    assert not simulation.after.incomplete
