"""Simulate a purchase or a sale from stored data only (spec 035, REQ-012, REQ-013;
research R6, R8 and R10).

No command: slice 3's tools and slice 6 call these. Both read the stored positions,
prices, rates and split lists through ports and write nothing: no stored change, no
request, no order, no cash, fee or tax. The policy inputs come from `policy_inputs`, the
one assembly `status` uses, so that current and simulated evaluation see the same data.
The policy result and the trade effect fail apart: a failed effect says so and keeps the
policy results.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    MarketCalendars,
    MarketDataStore,
    ProviderDescriptor,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStore,
)
from agentic_investment_research.application.performance.returns import ReturnsReader
from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    risk_series,
)
from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
    valuation_status,
)
from agentic_investment_research.application.policy.policy import (
    PolicyHistoryReader,
    ValuationCandidateEvidenceReader,
    policy_inputs,
)
from agentic_investment_research.application.policy.policy import (
    simulate_purchase as simulate_policy_purchase,
)
from agentic_investment_research.application.portfolio.positions import (
    AccountRebuild,
    PositionsConfig,
    PositionsReader,
    rebuild_accounts,
    today_in,
)
from agentic_investment_research.application.settings.settings import (
    LoadedSettings,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.performance.risk import (
    RiskInput,
    RiskSeries,
    TradeEffect,
    trade_effect,
)
from agentic_investment_research.domain.performance.valuation import Valuation
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluationInput,
    PurchaseSimulation,
)
from agentic_investment_research.domain.policy.sale_simulation import (
    SaleSimulation,
    simulate_sale,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import EXACT

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"
_ONE = Decimal(1)


@dataclass(frozen=True)
class SimulationSources:
    """The stored data that a simulation reads. Reads only."""

    positions: PositionsReader
    valuation: ReturnsReader  # the valuation's reads and those of the returns
    market: MarketDataStore
    history: PriceHistoryStore
    calendars: MarketCalendars
    clock: Clock
    policy_history: PolicyHistoryReader | None = None
    # What each price provider says about itself, for the split lists
    price_providers: Mapping[str, ProviderDescriptor] = field(default_factory=dict)


@dataclass(frozen=True)
class EffectFailed:
    """The risk and concentration figures of a simulation could not be worked out. The
    policy results stand (research R10)."""


@dataclass(frozen=True)
class SimulatedPurchase:
    """A purchase simulation: the policy results, and what the trade does to the risk
    and the concentration."""

    policy: PurchaseSimulation
    effect: TradeEffect | EffectFailed


@dataclass(frozen=True)
class SimulatedSale:
    """A sale simulation: the policy results, and what the trade does to the risk and
    the concentration."""

    policy: SaleSimulation
    effect: TradeEffect | EffectFailed


def portfolio_inputs(
    loaded: LoadedSettings[Settings], sources: SimulationSources
) -> tuple[PolicyEvaluationInput, Sequence[AccountRebuild], Valuation]:
    """The policy inputs of the portfolio as held today, from stored data only."""
    settings = loaded.settings
    positions_config = PositionsConfig.from_settings(settings)
    rebuilds = rebuild_accounts(
        sources.positions,
        settings.portfolio.accounts,
        loaded.broker_mappings,
        positions_config,
        today_in(sources.clock, positions_config),
    )
    valued = valuation_status(
        rebuilds,
        sources.valuation,
        sources.calendars,
        ValuationConfig.from_settings(settings),
        sources.clock,
        None,
        settings_hash(settings, loaded.broker_mappings),
    )
    if valued.valuation is None:
        raise ValueError("the portfolio could not be valued")
    return (
        policy_inputs(
            settings,
            effective_hash=settings_hash(settings, loaded.broker_mappings),
            valuation=valued.valuation,
            instruments=sources.valuation.instruments(),
            rebuilds=rebuilds,
            calendars=sources.calendars,
            policy_history_reader=sources.policy_history,
        ),
        rebuilds,
        valued.valuation,
    )


def _refuse_share(share: Decimal) -> None:
    if (
        not isinstance(share, Decimal)
        or not share.is_finite()
        or share <= 0
        or share > _ONE
    ):
        raise ValueError("share must be a finite number above 0 and at most 1")


def _refuse_amount(amount: Amount) -> None:
    if (
        not isinstance(amount, Amount)
        or not amount.value.is_finite()
        or amount.value <= 0
    ):
        raise ValueError("amount must be a finite positive base-currency amount")


def _held_values(valuation: Valuation) -> dict[Identity, Decimal | None]:
    """The value of each held listing, or None when the valuation has none."""
    return {
        holding.instrument: (
            holding.value_base.value if isinstance(holding.value_base, Amount) else None
        )
        for holding in valuation.holdings
    }


def _after_a_sale(
    values: Mapping[Identity, Decimal | None], listing: Identity, share: Decimal
) -> dict[Identity, Decimal | None]:
    """The values after a share of one listing left: the sold value leaves the invested
    portfolio and the other values are unchanged."""
    found: dict[Identity, Decimal | None] = {}
    for instrument, value in values.items():
        if instrument != listing:
            found[instrument] = value
            continue
        if share < _ONE:
            found[instrument] = (
                None
                if value is None
                else EXACT.subtract(value, EXACT.multiply(share, value))
            )
    return found


def _after_a_purchase(
    values: Mapping[Identity, Decimal | None], listing: Identity, amount: Decimal
) -> dict[Identity, Decimal | None]:
    """The values after a purchase: the amount adds to what is held of the listing.
    A held listing without a value stays without one."""
    held = values.get(listing, Decimal(0))
    return {**values, listing: None if held is None else EXACT.add(held, amount)}


def _risk_input(
    valuation: Valuation,
    series: Mapping[Identity, RiskSeries],
    values: Mapping[Identity, Decimal | None],
    config: RiskConfig,
) -> RiskInput:
    # A listing without a value that left in full is no longer one the figures omit
    gone = sum(
        value is None and instrument not in values
        for instrument, value in _held_values(valuation).items()
    )
    omitted = max(valuation.portfolio.coverage.left_out - gone, 0)
    return RiskInput(
        on=valuation.on,
        window=config.window,
        min_history=config.min_history,
        series={
            instrument: series[instrument]
            for instrument in values
            if instrument in series
        },
        weights=dict(values),
        benchmarks={},
        incomplete=omitted > 0,
        omitted_count=omitted,
    )


def _effect(
    loaded: LoadedSettings[Settings],
    sources: SimulationSources,
    valuation: Valuation,
    rebuilds: Sequence[AccountRebuild],
    listing: Identity,
    after: Mapping[Identity, Decimal | None],
) -> TradeEffect:
    """The risk and the concentration before and after a trade in one listing, from the
    stored series of the holdings and of the traded listing."""
    settings = loaded.settings
    config = RiskConfig.from_settings(settings, sources.price_providers)
    held = _held_values(valuation)
    wanted = list(dict.fromkeys([*held, listing]))
    series = risk_series(
        rebuilds,
        wanted,
        sources.valuation,
        sources.history,
        sources.market,
        sources.calendars,
        config,
        sources.clock,
    )
    return trade_effect(
        _risk_input(valuation, series, held, config),
        _risk_input(valuation, series, after, config),
        listing,
        settings.analytics.concentration.top_n,
    )


def simulate_sale_with_effect(
    loaded: LoadedSettings[Settings],
    sources: SimulationSources,
    listing: Identity,
    share: Decimal,
) -> SimulatedSale:
    """The policy results and the trade effect of selling a share of one held listing.

    A share outside (0, 1] is refused before anything is read; a listing that is not
    held is refused before anything is evaluated. Nothing is stored.
    """
    _refuse_share(share)
    inputs, rebuilds, valuation = portfolio_inputs(loaded, sources)
    policy = simulate_sale(inputs, listing, share)
    try:
        effect: TradeEffect | EffectFailed = _effect(
            loaded,
            sources,
            valuation,
            rebuilds,
            listing,
            _after_a_sale(_held_values(valuation), listing, share),
        )
    except Exception as error:
        # Only the type and place are logged; the policy results stand
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        effect = EffectFailed()
    return SimulatedSale(policy=policy, effect=effect)


def simulate_purchase_with_effect(
    loaded: LoadedSettings[Settings],
    sources: SimulationSources,
    listing: Identity,
    amount: Amount,
) -> SimulatedPurchase:
    """The policy results and the trade effect of buying a base-currency amount of one
    listing. A bad amount is refused before anything is read. Nothing is stored."""
    _refuse_amount(amount)
    settings = loaded.settings
    inputs, rebuilds, valuation = portfolio_inputs(loaded, sources)
    policy = simulate_policy_purchase(
        settings,
        inputs,
        listing,
        amount,
        candidate_reader=ValuationCandidateEvidenceReader(
            sources.valuation, settings, sources.calendars, sources.clock
        ),
    )
    try:
        effect: TradeEffect | EffectFailed = _effect(
            loaded,
            sources,
            valuation,
            rebuilds,
            listing,
            _after_a_purchase(_held_values(valuation), listing, amount.value),
        )
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        effect = EffectFailed()
    return SimulatedPurchase(policy=policy, effect=effect)
