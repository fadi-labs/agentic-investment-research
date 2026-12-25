"""Simulate the sale of part or all of one held listing (spec 035, REQ-010, REQ-011;
research R7).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
The inputs are changed and the policy is evaluated again, so the rules for existing
holdings, `policy.limit_scope` and the combined ISIN caps come for free, and nothing in
the purchase simulation changes. Nothing is stored: a simulation is a function of its
input.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from agentic_investment_research.domain.performance.figures import (
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    Concentration,
    HoldingValue,
    concentration_after_trade,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyEvaluationInput,
    evaluate_policy,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    Figure,
    Lot,
    Unavailable,
)

_ONE = Decimal(1)


@dataclass(frozen=True)
class SaleSimulation:
    """The policy evaluation and the concentration before and after selling a share of
    one held listing."""

    instrument: Identity
    share: Decimal
    on: date
    before: PolicyEvaluation
    after: PolicyEvaluation
    before_concentration: Concentration | Missing
    after_concentration: Concentration | Missing


def _scaled(figure: Figure, numerator: Decimal, denominator: Decimal) -> Figure:
    """The part of a figure that stays: one quotient, as the rebuild scales a lot."""
    if isinstance(figure, Unavailable):
        return figure
    if numerator == denominator:
        return figure
    return Amount(
        CONTEXT.divide(EXACT.multiply(figure.value, numerator), denominator),
        figure.currency,
    )


def _take_from_oldest(lots: Sequence[Lot], quantity: Decimal) -> tuple[Lot, ...]:
    """The open lots after `quantity` shares left the oldest first, as the rebuild takes
    them under either cost method."""
    found: list[Lot] = []
    left = quantity
    for lot in sorted(lots, key=lambda each: (each.trade_date, each.source)):
        if left <= 0 or lot.remaining_quantity <= 0:
            found.append(lot)
            continue
        taken = min(lot.remaining_quantity, left)
        stays = EXACT.subtract(lot.remaining_quantity, taken)
        left = EXACT.subtract(left, taken)
        if stays <= 0:
            continue  # the lot is used up
        found.append(
            replace(
                lot,
                remaining_quantity=stays,
                remaining_cost_trading=_scaled(
                    lot.remaining_cost_trading, stays, lot.remaining_quantity
                ),
                remaining_cost_settlement=_scaled(
                    lot.remaining_cost_settlement, stays, lot.remaining_quantity
                ),
            )
        )
    return tuple(found)


def _reweighted(holding: HoldingValue, total: Decimal | None) -> HoldingValue:
    """The holding at its weight in the portfolio value after the sale."""
    value = holding.value_base
    if not isinstance(value, Amount):
        return holding
    if total is None or total <= 0:
        return replace(holding, weight=Missing(ValuationReason.NO_PORTFOLIO_VALUE))
    return replace(holding, weight=CONTEXT.divide(value.value, total))


def _after(
    inputs: PolicyEvaluationInput, holding: HoldingValue, share: Decimal
) -> tuple[PolicyEvaluationInput, Decimal | None]:
    """The inputs with the sale applied: the sold value leaves the invested portfolio,
    the other values are unchanged, a sold-out listing is dropped and the sold shares
    leave the oldest open lots. The positions of a partial sale stay as they are, so
    that the average purchase price per share does not move."""
    valuation = inputs.valuation
    instrument = holding.instrument
    base = inputs.base_currency
    value = holding.value_base
    total = valuation.portfolio.value
    sold = EXACT.multiply(share, value.value) if isinstance(value, Amount) else None
    after_total = (
        EXACT.subtract(total.value, sold)
        if isinstance(total, Amount) and sold is not None
        else (total.value if isinstance(total, Amount) else None)
    )
    sold_out = share >= _ONE
    holdings = []
    for each in valuation.holdings:
        if each.instrument != instrument:
            holdings.append(_reweighted(each, after_total))
            continue
        if sold_out:
            continue
        if sold is None:
            # Without a value nothing is known to leave: the holding keeps its reason
            holdings.append(each)
            continue
        assert isinstance(value, Amount)
        holdings.append(
            _reweighted(
                replace(
                    each,
                    value_base=Amount(EXACT.subtract(value.value, sold), base),
                ),
                after_total,
            )
        )
    coverage = valuation.portfolio.coverage
    if sold_out and sold is None:
        coverage = replace(coverage, left_out=max(coverage.left_out - 1, 0))
    positions = tuple(
        state
        for state in inputs.positions
        if not sold_out or state.instrument != instrument
    )
    lots: dict[Identity, tuple[Lot, ...]] = dict(inputs.open_lots)
    if sold_out:
        lots.pop(instrument, None)
    elif instrument in lots:
        lots[instrument] = _take_from_oldest(
            lots[instrument], EXACT.multiply(share, holding.quantity)
        )
    return (
        replace(
            inputs,
            valuation=replace(
                valuation,
                holdings=tuple(holdings),
                portfolio=replace(
                    valuation.portfolio,
                    value=(total if after_total is None else Amount(after_total, base)),
                    coverage=coverage,
                ),
            ),
            positions=positions,
            open_lots=lots,
        ),
        after_total,
    )


def simulate_sale(
    inputs: PolicyEvaluationInput, instrument: Identity, share: Decimal
) -> SaleSimulation:
    """Simulate selling a share of one held listing, without changing anything.

    `share` is a finite number above 0 and at most 1, and the listing must be held:
    anything else is refused before anything is evaluated.
    """
    if (
        not isinstance(share, Decimal)
        or not share.is_finite()
        or share <= 0
        or share > _ONE
    ):
        raise ValueError("share must be a finite number above 0 and at most 1")
    valuation = inputs.valuation
    holding = next(
        (each for each in valuation.holdings if each.instrument == instrument), None
    )
    if holding is None:
        raise ValueError("the listing must be held")
    after_inputs, after_total = _after(inputs, holding, share)
    sold = (
        EXACT.multiply(share, holding.value_base.value)
        if isinstance(holding.value_base, Amount)
        else Decimal(0)
    )
    after_holdings, amount = valuation.holdings, -sold
    coverage = valuation.portfolio.coverage
    if share >= _ONE and not isinstance(holding.value_base, Amount):
        # Nothing of it is left to count, and no value is known to take away
        after_holdings = after_inputs.valuation.holdings
        coverage = after_inputs.valuation.portfolio.coverage
    return SaleSimulation(
        instrument=instrument,
        share=share,
        on=inputs.on,
        before=evaluate_policy(inputs),
        after=evaluate_policy(after_inputs),
        before_concentration=valuation.concentration,
        after_concentration=concentration_after_trade(
            after_holdings,
            instrument,
            amount,
            after_total if after_total is not None else Decimal(0),
            valuation.concentration_n,
            coverage,
        ),
    )
