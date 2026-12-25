"""Application adapters and use cases for policy evaluation."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    MarketCalendars,
)
from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    ValuationConfig,
    ValuationReader,
    price_candidates,
    price_used,
    rate_used,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.settings.settings import (
    SETTINGS_VERSION,
    settings_hash,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.conversion import (
    RateBook,
    choose_price,
)
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import Valuation
from agentic_investment_research.domain.policy.investment_policy import (
    InvestmentPolicy,
    PolicyEvaluationInput,
    PurchaseSimulation,
    RecentHighInput,
)
from agentic_investment_research.domain.policy.investment_policy import (
    simulate_purchase as simulate_purchase_domain,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
    assign_sleeve_fields,
)
from agentic_investment_research.domain.portfolio.ledger import Lot

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"


@dataclass(frozen=True)
class PolicyHistoryRequest:
    instrument: Identity
    instrument_id: int
    source: str
    first: date
    last: date


@dataclass(frozen=True)
class StoredPolicyHistory:
    source: str
    closes: tuple[tuple[date, Decimal], ...]
    split_events: tuple[SplitEvent, ...]
    split_list_id: int | None
    history_available: bool
    split_list_available: bool


class PolicyHistoryReader(Protocol):
    """Read-only source-specific price and newest split evidence."""

    def recent_histories(
        self, requests: tuple[PolicyHistoryRequest, ...]
    ) -> Mapping[Identity, StoredPolicyHistory]: ...


@dataclass(frozen=True)
class StoredCandidateEvidence:
    reference: ReferenceFields
    sleeve: str | None
    price: PriceUsed | Missing
    rate: RateUsed | Missing | None


class CandidateEvidenceReader(Protocol):
    def candidate_evidence(
        self, identity: Identity, on: date
    ) -> StoredCandidateEvidence: ...


@dataclass
class ValuationCandidateEvidenceReader:
    """Resolve candidate evidence from the existing stored valuation sources only."""

    reader: ValuationReader
    settings: Settings
    calendars: MarketCalendars
    clock: Clock

    def candidate_evidence(
        self, identity: Identity, on: date
    ) -> StoredCandidateEvidence:
        config = ValuationConfig.from_settings(self.settings)
        info = self.reader.instruments().get(identity)
        if info is None:
            missing = Missing(ValuationReason.PRICE_MISSING)
            return StoredCandidateEvidence(ReferenceFields(), None, missing, missing)
        stored = self.reader.stored_prices((info.id,), on)
        candidates = price_candidates(info.id, stored, ())
        chosen = choose_price(
            candidates, on, identity.currency, config.primary(identity.mic)
        )
        now = self.clock.now()
        price = price_used(chosen, identity.mic, self.calendars, config, now)
        book = RateBook.from_rates(
            config.base,
            config.currencies,
            config.fx_source,
            self.reader.base_rates(config.base, on),
        )
        rate = (
            None
            if identity.currency == config.base
            else rate_used(
                book.rate(identity.currency, on),
                self.calendars,
                config,
                now,
            )
        )
        sleeve = assign_sleeve_fields(
            identity, info.reference, self.settings.portfolio.sleeve_rules
        ).sleeve
        return StoredCandidateEvidence(info.reference, sleeve, price, rate)


def policy_inputs(
    settings: Settings,
    *,
    effective_hash: str,
    valuation: Valuation,
    instruments: Mapping[Identity, InstrumentInfo],
    rebuilds: Sequence[AccountRebuild],
    calendars: MarketCalendars,
    policy_history_reader: PolicyHistoryReader | None = None,
) -> PolicyEvaluationInput:
    """Everything the policy is evaluated on, from stored data only (spec 035, research
    R8): the valuation, the rebuilt positions, the open lots and the recent-high
    evidence. `status` and both simulations use this one assembly, so that current and
    simulated evaluation see the same data.

    A recent-high read that fails is logged by its type and place, and leaves the
    evidence empty: the review results that need it say so.
    """
    policy = investment_policy(settings, effective_hash=effective_hash)
    references = {
        holding.instrument: holding.reference for holding in valuation.holdings
    }
    sleeves = {
        identity: assign_sleeve_fields(
            identity, info.reference, settings.portfolio.sleeve_rules
        ).sleeve
        for identity, info in instruments.items()
        if identity in references
    }
    open_lots = {
        identity: tuple(
            lot
            for account in rebuilds
            for lot in account.rebuilt.lots
            if lot.instrument == identity and lot.remaining_quantity > 0
        )
        for identity in references
    }
    recent: Mapping[Identity, RecentHighInput] = {}
    if policy_history_reader is not None:
        try:
            recent = recent_high_inputs(
                valuation,
                open_lots,
                sleeves,
                {identity: info.id for identity, info in instruments.items()},
                policy,
                policy_history_reader,
                calendars,
                ValuationConfig.from_settings(settings),
            )
        except Exception as error:
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
    return PolicyEvaluationInput(
        on=valuation.on,
        base_currency=valuation.base,
        policy=policy,
        valuation=valuation,
        positions=tuple(
            state
            for account in rebuilds
            for state in account.rebuilt.positions_on(valuation.on)
        ),
        reference_fields=references,
        sleeves=sleeves,
        recent_high_inputs=recent,
        open_lots=open_lots,
    )


def recent_high_inputs(
    valuation: Valuation,
    open_lots: Mapping[Identity, tuple[Lot, ...]],
    sleeves: Mapping[Identity, str | None],
    instruments: Mapping[Identity, int],
    policy: InvestmentPolicy,
    reader: PolicyHistoryReader,
    calendars: MarketCalendars,
    config: ValuationConfig,
) -> Mapping[Identity, RecentHighInput]:
    """Assemble stored, provider-consistent history and market-session evidence."""
    holding_by_identity = {
        holding.instrument: holding for holding in valuation.holdings
    }
    requests = []
    for identity, holding in holding_by_identity.items():
        sleeve = sleeves.get(identity)
        if sleeve is None or policy.review_drop_basis.get(sleeve) != "recent_high":
            continue
        open_dates = [
            lot.trade_date
            for lot in open_lots.get(identity, ())
            if lot.remaining_quantity > 0
        ]
        if not open_dates or identity not in instruments:
            continue
        price = holding.price
        if not isinstance(price, PriceUsed):
            continue
        source = (
            config.primary(identity.mic)
            if price.source == HOLDINGS_EXPORT
            else price.source
        )
        requests.append(
            PolicyHistoryRequest(
                identity,
                instruments[identity],
                source,
                min(open_dates),
                price.as_of,
            )
        )
    stored = reader.recent_histories(tuple(requests))
    result: dict[Identity, RecentHighInput] = {}
    for request in requests:
        evidence = stored.get(request.instrument)
        calendar = config.calendars.get(request.instrument.mic or "")
        sessions = (
            ()
            if calendar is None
            else calendars.sessions_between(calendar, request.first, request.last)
        )
        result[request.instrument] = RecentHighInput(
            source=request.source if evidence is None else evidence.source,
            closes=() if evidence is None else evidence.closes,
            sessions=sessions,
            split_events=() if evidence is None else evidence.split_events,
            split_list_id=None if evidence is None else evidence.split_list_id,
            split_list_available=False
            if evidence is None
            else evidence.split_list_available,
            history_available=False if evidence is None else evidence.history_available,
        )
    return result


def investment_policy(
    settings: Settings, *, effective_hash: str | None = None
) -> InvestmentPolicy:
    """Snapshot only policy settings and effective settings provenance."""
    policy = settings.policy
    return InvestmentPolicy(
        max_single_stock_weight=policy.max_single_stock_weight,
        max_broad_etf_weight=policy.max_broad_etf_weight,
        max_narrow_etf_weight=policy.max_narrow_etf_weight,
        opportunity_sleeve_cap=policy.opportunity_sleeve_cap,
        opportunity_sleeve_mode=policy.opportunity_sleeve_mode,
        review_drop_threshold=policy.review_drop_threshold,
        review_drop_basis={
            "core": policy.review_drop_basis.core,
            "core_stock": policy.review_drop_basis.core_stock,
            "opportunity": policy.review_drop_basis.opportunity,
        },
        max_data_age_trading_days=policy.max_data_age_trading_days,
        limit_scope=policy.limit_scope,
        settings_hash=effective_hash or settings_hash(settings),
        settings_version=SETTINGS_VERSION,
    )


def simulate_purchase(
    settings: Settings,
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Amount,
    *,
    candidate_reader: CandidateEvidenceReader,
) -> PurchaseSimulation:
    """Read the candidate's stored evidence and run a read-only simulation."""
    if not isinstance(amount, Amount):
        raise ValueError("amount must be a finite positive base-currency amount")
    if not amount.value.is_finite() or amount.value <= 0:
        raise ValueError("amount must be a finite positive base-currency amount")
    if amount.currency != settings.portfolio.base_currency:
        raise ValueError("amount must use the portfolio base currency")
    if inputs.base_currency != settings.portfolio.base_currency:
        raise ValueError("policy inputs must use the portfolio base currency")
    evidence = candidate_reader.candidate_evidence(candidate, inputs.on)
    references = dict(inputs.reference_fields)
    references[candidate] = evidence.reference
    sleeves = dict(inputs.sleeves)
    sleeves[candidate] = evidence.sleeve
    effective = replace(inputs, reference_fields=references, sleeves=sleeves)
    return simulate_purchase_domain(
        effective,
        candidate,
        amount,
        candidate_price=evidence.price,
        candidate_rate=evidence.rate,
    )
