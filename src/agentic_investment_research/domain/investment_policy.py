"""Pure investment-policy calculations (spec 019).

The domain receives immutable settings and valuation evidence. It does not read settings,
storage, clocks, calendars, or environment variables.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum
from types import MappingProxyType

from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.instruments import (
    Identity,
    ReferenceFields,
    effective_etf_kind,
)
from agentic_investment_research.domain.ledger import (
    CONTEXT,
    EXACT,
    Lot,
    PositionState,
    Unavailable,
    identity_key,
)
from agentic_investment_research.domain.technicals import SplitEvent
from agentic_investment_research.domain.valuation import (
    Concentration,
    ExposureGroupKey,
    HoldingValue,
    Valuation,
    concentration_after_purchase,
)

type ReviewBasisName = str
type PolicyStatusName = str


class PolicyRule(StrEnum):
    SINGLE_STOCK_CAP = "single_stock_cap"
    BROAD_ETF_CAP = "broad_etf_cap"
    NARROW_ETF_CAP = "narrow_etf_cap"
    OPPORTUNITY_SLEEVE_CAP = "opportunity_sleeve_cap"
    REVIEW_DROP = "review_drop"


class PolicyStatus(StrEnum):
    OK = "ok"
    WARN = "warn"
    BREACH = "breach"
    OVER_LIMIT_EXISTING = "over_limit_existing"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class InvestmentPolicy:
    max_single_stock_weight: Decimal
    max_broad_etf_weight: Decimal | None
    max_narrow_etf_weight: Decimal
    opportunity_sleeve_cap: Decimal
    opportunity_sleeve_mode: str
    review_drop_threshold: Decimal
    review_drop_basis: Mapping[str, ReviewBasisName]
    max_data_age_trading_days: int
    limit_scope: str
    settings_hash: str
    settings_version: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "review_drop_basis", MappingProxyType(dict(self.review_drop_basis))
        )
        if self.limit_scope not in {"new_positions", "all_positions"}:
            raise ValueError("limit_scope must be new_positions or all_positions")
        if set(self.review_drop_basis) != {"core", "core_stock", "opportunity"}:
            raise ValueError("review_drop_basis must define each policy sleeve")


@dataclass(frozen=True)
class ReviewBasis:
    sleeve: str | None
    basis: ReviewBasisName | None
    basis_price: Decimal | None
    current_price: Decimal | None
    threshold: Decimal | None
    drop: Decimal | None
    entry_date: date | None = None
    basis_date: date | None = None
    current_as_of: date | None = None
    source: str | None = None
    split_list_id: int | None = None


@dataclass(frozen=True)
class PolicyResult:
    rule: PolicyRule
    instrument: Identity | None
    value: Decimal | None
    limit: Decimal | None
    status: PolicyStatus
    severity: str
    reason: str | None = None
    stale: bool = False
    provenance: tuple[object, ...] = ()
    review_basis: ReviewBasis | None = None
    note: str | None = None


@dataclass(frozen=True)
class PositionCapGroupResult:
    """One economic position's cap outcomes and the rule that governs its status."""

    key: ExposureGroupKey
    listings: tuple[tuple[Identity, str | None, str | None], ...]
    applicable_results: tuple[PolicyResult, ...]
    governing_result: PolicyResult
    classification_conflict: bool


@dataclass(frozen=True)
class PolicyEvaluation:
    on: date
    settings_hash: str
    settings_version: int
    results: tuple[PolicyResult, ...]
    incomplete: bool = False
    omitted_count: int = 0
    to_fix: tuple[str, ...] = ()
    cap_groups: tuple[PositionCapGroupResult, ...] = ()


@dataclass(frozen=True)
class PolicyEvaluationInput:
    on: date
    base_currency: str
    policy: InvestmentPolicy
    valuation: Valuation
    positions: tuple[PositionState, ...]
    reference_fields: Mapping[Identity, ReferenceFields]
    sleeves: Mapping[Identity, str | None]
    recent_high_inputs: Mapping[Identity, "RecentHighInput"] = field(
        default_factory=dict
    )
    open_lots: Mapping[Identity, tuple[Lot, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class RecentHighInput:
    source: str | None
    closes: tuple[tuple[date, Decimal], ...]
    sessions: tuple[date, ...]
    split_events: tuple[SplitEvent, ...] = ()
    split_list_id: int | None = None
    split_list_available: bool = True
    history_available: bool = True


@dataclass(frozen=True)
class PurchaseSimulation:
    candidate: Identity
    amount: Amount
    on: date
    kind: str
    before: PolicyEvaluation
    after: PolicyEvaluation
    before_concentration: Concentration | Missing
    after_concentration: Concentration | Missing


def _reason_of(value: object) -> str:
    reason = getattr(value, "reason", None)
    if reason is not None:
        return str(getattr(reason, "value", reason))
    return "value_unavailable"


def _cap_provenance(holdings: Sequence[HoldingValue]) -> tuple[object, ...]:
    return tuple(
        evidence
        for holding in sorted(holdings, key=lambda each: identity_key(each.instrument))
        for evidence in (holding.price, holding.rate)
        if evidence is not None
    )


def _cap_status(value: Decimal, limit: Decimal, scope: str) -> tuple[PolicyStatus, str]:
    if value <= limit:
        return PolicyStatus.OK, "none"
    if scope == "all_positions":
        return PolicyStatus.BREACH, "breach"
    return PolicyStatus.OVER_LIMIT_EXISTING, "info"


def _to_fix(results: Sequence[PolicyResult]) -> tuple[str, ...]:
    return tuple(
        f"{result.rule.value}:{result.instrument.isin if result.instrument else 'portfolio'}:{result.reason}"
        for result in results
        if result.status is PolicyStatus.UNAVAILABLE and result.reason is not None
    )


def _unavailable_position_cap(
    identity: Identity,
    reference: ReferenceFields,
    value: Amount | Missing,
    policy: InvestmentPolicy,
) -> PolicyResult:
    rule: PolicyRule
    limit: Decimal | None
    if reference.type == "stock":
        rule, limit = PolicyRule.SINGLE_STOCK_CAP, policy.max_single_stock_weight
    elif reference.type == "etf":
        rule, limit = (
            (
                PolicyRule.BROAD_ETF_CAP,
                policy.max_broad_etf_weight,
            )
            if effective_etf_kind(reference) == "broad"
            else (
                PolicyRule.NARROW_ETF_CAP,
                policy.max_narrow_etf_weight,
            )
        )
    else:
        return PolicyResult(
            PolicyRule.SINGLE_STOCK_CAP,
            identity,
            None,
            None,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason="missing_type",
        )
    return PolicyResult(
        rule,
        identity,
        None,
        limit,
        PolicyStatus.UNAVAILABLE,
        "unavailable",
        reason=_reason_of(value),
    )


def evaluate_caps(inputs: PolicyEvaluationInput) -> PolicyEvaluation:
    """Evaluate held-position caps and the aggregate opportunity cap."""
    with localcontext(CONTEXT):
        valuation = inputs.valuation
        holdings = tuple(
            sorted(valuation.holdings, key=lambda h: identity_key(h.instrument))
        )
        denominator_stale = any(h.stale for h in holdings)
        denominator_provenance = _cap_provenance(holdings)
        grouped_holdings: dict[ExposureGroupKey, list[HoldingValue]] = {}
        for holding in holdings:
            key = ExposureGroupKey(
                holding.instrument.isin,
                holding.instrument if holding.instrument.isin is None else None,
            )
            grouped_holdings.setdefault(key, []).append(holding)
        cap_weights: dict[ExposureGroupKey, Decimal | Missing] = {}
        for key, members in grouped_holdings.items():
            unavailable = next(
                (
                    member.value_base
                    for member in members
                    if isinstance(member.value_base, Missing)
                ),
                None,
            )
            portfolio_value = valuation.portfolio.value
            if isinstance(unavailable, Missing):
                cap_weights[key] = unavailable
            elif not isinstance(portfolio_value, Amount) or portfolio_value.value <= 0:
                cap_weights[key] = Missing(ValuationReason.NO_PORTFOLIO_VALUE)
            else:
                group_value = sum(
                    (
                        member.value_base.value
                        for member in members
                        if isinstance(member.value_base, Amount)
                    ),
                    Decimal(0),
                )
                cap_weights[key] = CONTEXT.divide(group_value, portfolio_value.value)
        results: list[PolicyResult] = []
        opportunity_weights: list[Decimal] = []
        opportunity_missing: str | None = None
        opportunity_missing_count = 0

        for holding in holdings:
            identity = holding.instrument
            group_key = ExposureGroupKey(
                identity.isin, identity if identity.isin is None else None
            )
            cap_weight = cap_weights[group_key]
            reference = inputs.reference_fields.get(identity, holding.reference)
            sleeve = inputs.sleeves.get(identity)
            if sleeve is None:
                opportunity_missing = "no_sleeve"
                opportunity_missing_count += 1
            rule: PolicyRule
            limit: Decimal | None
            if reference.type == "stock":
                rule, limit = (
                    PolicyRule.SINGLE_STOCK_CAP,
                    inputs.policy.max_single_stock_weight,
                )
            elif reference.type == "etf":
                if reference.etf_kind == "broad":
                    rule, limit = (
                        PolicyRule.BROAD_ETF_CAP,
                        inputs.policy.max_broad_etf_weight,
                    )
                else:
                    rule, limit = (
                        PolicyRule.NARROW_ETF_CAP,
                        inputs.policy.max_narrow_etf_weight,
                    )
            else:
                results.append(
                    PolicyResult(
                        PolicyRule.SINGLE_STOCK_CAP,
                        identity,
                        None,
                        None,
                        PolicyStatus.UNAVAILABLE,
                        "unavailable",
                        reason="missing_type",
                        stale=holding.stale or denominator_stale,
                        provenance=denominator_provenance,
                    )
                )
                if sleeve == "opportunity":
                    if isinstance(holding.weight, Missing):
                        opportunity_missing = _reason_of(holding.weight)
                        opportunity_missing_count += 1
                    else:
                        opportunity_weights.append(holding.weight)
                continue

            if isinstance(cap_weight, Missing):
                results.append(
                    PolicyResult(
                        rule,
                        identity,
                        None,
                        limit,
                        PolicyStatus.UNAVAILABLE,
                        "unavailable",
                        reason=_reason_of(cap_weight),
                        stale=holding.stale or denominator_stale,
                        provenance=denominator_provenance,
                    )
                )
                if sleeve == "opportunity":
                    opportunity_missing = _reason_of(holding.weight)
                    opportunity_missing_count += 1
                continue
            status, severity = (
                (PolicyStatus.OK, "none")
                if limit is None
                else _cap_status(cap_weight, limit, inputs.policy.limit_scope)
            )
            results.append(
                PolicyResult(
                    rule,
                    identity,
                    cap_weight,
                    limit,
                    status,
                    severity,
                    stale=holding.stale or denominator_stale,
                    provenance=denominator_provenance,
                )
            )
            if sleeve == "opportunity":
                if isinstance(holding.weight, Decimal):
                    opportunity_weights.append(holding.weight)
                else:
                    opportunity_missing = _reason_of(holding.weight)
                    opportunity_missing_count += 1

        if holdings:
            if opportunity_missing is not None:
                aggregate = PolicyResult(
                    PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                    None,
                    None,
                    inputs.policy.opportunity_sleeve_cap,
                    PolicyStatus.UNAVAILABLE,
                    "unavailable",
                    reason=opportunity_missing,
                    stale=denominator_stale,
                    provenance=denominator_provenance,
                    note=(
                        f"{opportunity_missing_count} valued holding(s) "
                        "prevent a complete opportunity-sleeve evaluation."
                    ),
                )
            else:
                exposure = Decimal(0)
                for weight in opportunity_weights:
                    exposure = EXACT.add(exposure, weight)
                status, severity = _cap_status(
                    exposure,
                    inputs.policy.opportunity_sleeve_cap,
                    inputs.policy.limit_scope,
                )
                aggregate = PolicyResult(
                    PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                    None,
                    exposure,
                    inputs.policy.opportunity_sleeve_cap,
                    status,
                    severity,
                    stale=denominator_stale,
                    provenance=denominator_provenance,
                )
            results.append(aggregate)

        raw_caps = [
            result
            for result in results
            if result.rule
            in {
                PolicyRule.SINGLE_STOCK_CAP,
                PolicyRule.BROAD_ETF_CAP,
                PolicyRule.NARROW_ETF_CAP,
            }
        ]
        aggregates = [
            result
            for result in results
            if result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP
        ]
        group_results: list[PositionCapGroupResult] = []
        grouped_caps: list[PolicyResult] = []
        rule_order = {
            rule: index
            for index, rule in enumerate(
                (
                    PolicyRule.SINGLE_STOCK_CAP,
                    PolicyRule.NARROW_ETF_CAP,
                    PolicyRule.BROAD_ETF_CAP,
                )
            )
        }
        for key, members in grouped_holdings.items():
            identities = tuple(member.instrument for member in members)
            member_caps = [
                result for result in raw_caps if result.instrument in identities
            ]
            applicable: list[PolicyResult] = []
            for rule in sorted(
                {result.rule for result in member_caps}, key=rule_order.__getitem__
            ):
                candidates = [result for result in member_caps if result.rule is rule]
                applicable.append(
                    next(
                        (
                            result
                            for result in candidates
                            if result.reason != "missing_type"
                        ),
                        candidates[0],
                    )
                )
            listings = tuple(
                (
                    member.instrument,
                    (
                        ref := inputs.reference_fields.get(
                            member.instrument, member.reference
                        )
                    ).type,
                    effective_etf_kind(ref) if ref.type == "etf" else None,
                )
                for member in members
            )
            classifications = {
                (type_name, etf_kind) for _, type_name, etf_kind in listings
            }
            conflict = len(classifications) > 1
            if not applicable:
                applicable = [next(result for result in member_caps)]
            constrained = [result for result in applicable if result.limit is not None]
            governing = min(
                constrained or applicable,
                key=lambda result: (
                    result.limit if result.limit is not None else Decimal("Infinity"),
                    rule_order[result.rule],
                ),
            )
            note = governing.note
            if conflict:
                details = ", ".join(
                    f"{identity.isin}/{identity.mic or 'unknown'}/{identity.currency}:"
                    f"{type_name or 'unknown'}"
                    f"{('/' + etf_kind) if etf_kind else ''}"
                    for identity, type_name, etf_kind in listings
                )
                selected = (
                    "no configured cap"
                    if governing.limit is None
                    else governing.rule.value
                )
                outcomes = ", ".join(
                    f"{result.rule.value}: {result.status.value}"
                    for result in applicable
                )
                note = (
                    f"classification conflict [{details}]; applicable [{outcomes}]; "
                    f"selected {selected}"
                )
            governing = replace(
                governing,
                instrument=members[0].instrument,
                note=note,
            )
            group_results.append(
                PositionCapGroupResult(
                    key=key,
                    listings=listings,
                    applicable_results=tuple(applicable),
                    governing_result=governing,
                    classification_conflict=conflict,
                )
            )
            grouped_caps.append(governing)

        return PolicyEvaluation(
            on=inputs.on,
            settings_hash=inputs.policy.settings_hash,
            settings_version=inputs.policy.settings_version,
            results=tuple((*grouped_caps, *aggregates)),
            incomplete=valuation.portfolio.coverage.incomplete,
            omitted_count=valuation.portfolio.coverage.left_out,
            cap_groups=tuple(group_results),
        )


def evaluate_policy(inputs: PolicyEvaluationInput) -> PolicyEvaluation:
    """Evaluate all current policy rules, in stable identity/rule order."""
    with localcontext(CONTEXT):
        caps = evaluate_caps(inputs)
        by_identity = {
            holding.instrument: holding for holding in inputs.valuation.holdings
        }
        states: dict[Identity, list[PositionState]] = {}
        for state in inputs.positions:
            if state.quantity > 0:
                states.setdefault(state.instrument, []).append(state)
        cap_results = {
            result.instrument: result
            for result in caps.results
            if result.instrument is not None
        }
        reviews: list[PolicyResult] = []
        for identity in sorted(by_identity, key=identity_key):
            reviews.append(
                _review_result(
                    inputs, identity, by_identity[identity], states.get(identity, [])
                )
            )
        position_results = []
        for identity in sorted(by_identity, key=identity_key):
            cap = cap_results.get(identity)
            if cap is not None:
                position_results.append(cap)
            position_results.append(
                next(r for r in reviews if r.instrument == identity)
            )
        aggregate = [
            result
            for result in caps.results
            if result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP
        ]
        all_results = (*position_results, *aggregate)
        return PolicyEvaluation(
            on=caps.on,
            settings_hash=caps.settings_hash,
            settings_version=caps.settings_version,
            results=all_results,
            incomplete=caps.incomplete,
            omitted_count=caps.omitted_count,
            to_fix=_to_fix(all_results),
            cap_groups=caps.cap_groups,
        )


def simulate_purchase(
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Amount,
    *,
    reference_fields: Mapping[Identity, ReferenceFields] | None = None,
    sleeves: Mapping[Identity, str | None] | None = None,
    candidate_price: PriceUsed | Missing | None = None,
    candidate_rate: RateUsed | Missing | None = None,
) -> PurchaseSimulation:
    """Simulate a positive base-currency purchase without changing portfolio data."""
    if (
        not isinstance(amount, Amount)
        or not amount.value.is_finite()
        or amount.value <= 0
    ):
        raise ValueError("amount must be a finite positive base-currency amount")
    if amount.currency != inputs.base_currency:
        raise ValueError("amount must use the portfolio base currency")
    references = (
        inputs.reference_fields if reference_fields is None else reference_fields
    )
    sleeve_map = inputs.sleeves if sleeves is None else sleeves
    simulation_inputs = replace(inputs, reference_fields=references, sleeves=sleeve_map)
    states = [
        state
        for state in inputs.positions
        if state.quantity > 0
        and (
            state.instrument == candidate
            if candidate.isin is None
            else state.instrument.isin == candidate.isin
        )
    ]
    kind = "top_up" if states else "new_position"
    valuation = inputs.valuation
    before = evaluate_policy(simulation_inputs)
    held = next(
        (each for each in valuation.holdings if each.instrument == candidate), None
    )
    if held is None:
        value_before: Amount | Missing = (
            Missing(ValuationReason.PRICE_MISSING)
            if kind == "top_up"
            else Amount(Decimal(0), inputs.base_currency)
        )
        current_price = candidate_price
        current_rate = candidate_rate
        candidate_stale = isinstance(current_price, PriceUsed) and (
            current_price.freshness.value == "stale"
        )
    else:
        value_before = held.value_base
        current_price = held.price if candidate_price is None else candidate_price
        current_rate = held.rate if candidate_rate is None else candidate_rate
        candidate_stale = isinstance(current_price, PriceUsed) and (
            current_price.freshness.value == "stale"
        )

    portfolio_value = valuation.portfolio.value
    after_total = (
        Amount(EXACT.add(portfolio_value.value, amount.value), inputs.base_currency)
        if isinstance(portfolio_value, Amount)
        else portfolio_value
    )
    denominator = after_total.value if isinstance(after_total, Amount) else None
    transformed: list[PolicyResult] = []
    by_identity = {holding.instrument: holding for holding in valuation.holdings}
    for result in before.results:
        if result.rule is PolicyRule.REVIEW_DROP:
            if result.instrument == candidate:
                transformed.append(
                    _simulated_review(
                        simulation_inputs,
                        candidate,
                        result,
                        states,
                        kind,
                        amount,
                        current_price,
                        current_rate,
                        candidate_stale,
                    )
                )
            else:
                transformed.append(result)
            continue
        if result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP:
            transformed.append(
                _simulated_opportunity_cap(
                    simulation_inputs,
                    result,
                    by_identity,
                    references,
                    sleeve_map,
                    candidate,
                    amount,
                    value_before,
                    denominator,
                    kind,
                )
            )
            continue
        if result.instrument == candidate:
            numerator: Amount | Missing = value_before
            if isinstance(numerator, Amount):
                numerator = Amount(
                    EXACT.add(numerator.value, amount.value), inputs.base_currency
                )
        else:
            assert result.instrument is not None
            found = by_identity.get(result.instrument)
            numerator = (
                Missing(ValuationReason.PRICE_MISSING)
                if found is None
                else found.value_base
            )
        transformed.append(
            _simulated_position_cap(
                simulation_inputs,
                result,
                numerator,
                denominator,
                candidate,
                kind,
                candidate_stale if result.instrument == candidate else False,
                by_identity,
            )
        )
    if kind == "new_position":
        denominator_stale = any(holding.stale for holding in valuation.holdings)
        transformed.append(
            _new_position_cap(
                simulation_inputs,
                candidate,
                amount.value,
                denominator,
                references,
                sleeve_map,
                denominator_stale,
                _cap_provenance(valuation.holdings),
            )
        )
        transformed.append(
            _simulated_review(
                simulation_inputs,
                candidate,
                _unavailable_review(
                    candidate, sleeve_map.get(candidate), "price_missing"
                ),
                states,
                kind,
                amount,
                current_price,
                current_rate,
                candidate_stale,
            )
        )
        if not any(
            result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP
            for result in before.results
        ):
            candidate_sleeve = sleeve_map.get(candidate)
            if candidate_sleeve is None:
                transformed.append(
                    PolicyResult(
                        PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                        None,
                        None,
                        inputs.policy.opportunity_sleeve_cap,
                        PolicyStatus.UNAVAILABLE,
                        "unavailable",
                        reason="no_sleeve",
                        note="1 candidate has no sleeve.",
                    )
                )
            elif denominator is None or denominator <= 0:
                transformed.append(
                    PolicyResult(
                        PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                        None,
                        None,
                        inputs.policy.opportunity_sleeve_cap,
                        PolicyStatus.UNAVAILABLE,
                        "unavailable",
                        reason="portfolio_value_unavailable",
                    )
                )
            else:
                weight = _empty_opportunity_weight(candidate_sleeve)
                status, severity = _empty_opportunity_status(
                    inputs.policy, candidate_sleeve
                )
                transformed.append(
                    PolicyResult(
                        PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                        None,
                        weight,
                        inputs.policy.opportunity_sleeve_cap,
                        status,
                        severity,
                        stale=denominator_stale,
                        provenance=_cap_provenance(valuation.holdings),
                    )
                )
    elif held is None:
        # A rebuilt top-up may have been omitted from the valued subset. Preserve its
        # missing value instead of treating it as a new, zero-valued position.
        references_for_candidate = references.get(candidate, ReferenceFields())
        missing_cap = _unavailable_position_cap(
            candidate, references_for_candidate, value_before, inputs.policy
        )
        transformed.append(missing_cap)
        candidate_before_review = _review_result(
            simulation_inputs,
            candidate,
            None,
            states,
            current_price_override=current_price,
        )
        transformed.append(
            _simulated_review(
                simulation_inputs,
                candidate,
                candidate_before_review,
                states,
                kind,
                amount,
                current_price,
                current_rate,
                candidate_stale,
            )
        )
    ordered = tuple(
        sorted(
            transformed,
            key=lambda result: (
                result.instrument is None,
                identity_key(result.instrument) if result.instrument else ("", "", ""),
                1 if result.rule is PolicyRule.REVIEW_DROP else 0,
            ),
        )
    )
    simulated_caps: PolicyEvaluation | None = None
    if (
        held is not None
        and isinstance(value_before, Amount)
        and denominator is not None
    ):
        after_holdings: list[HoldingValue] = []
        for holding in valuation.holdings:
            value = holding.value_base
            if holding.instrument == candidate and isinstance(value, Amount):
                value = Amount(
                    EXACT.add(value.value, amount.value), inputs.base_currency
                )
            simulated_weight = (
                CONTEXT.divide(value.value, denominator)
                if isinstance(value, Amount)
                else value
            )
            after_holdings.append(
                replace(holding, value_base=value, weight=simulated_weight)
            )
        after_valuation = replace(
            valuation,
            holdings=tuple(after_holdings),
            portfolio=replace(
                valuation.portfolio,
                value=Amount(denominator, inputs.base_currency),
            ),
        )
        simulated_caps = evaluate_policy(
            replace(simulation_inputs, valuation=after_valuation)
        )
        prior_cap_notes = {
            (result.instrument, result.rule): result.note
            for result in transformed
            if result.note is not None
        }
        ordered = tuple(
            sorted(
                (
                    *(
                        result
                        for result in ordered
                        if result.rule
                        in {
                            PolicyRule.REVIEW_DROP,
                            PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                        }
                    ),
                    *(
                        replace(
                            result,
                            note=prior_cap_notes.get(
                                (result.instrument, result.rule), result.note
                            ),
                        )
                        for result in simulated_caps.results
                        if result.rule
                        not in {
                            PolicyRule.REVIEW_DROP,
                            PolicyRule.OPPORTUNITY_SLEEVE_CAP,
                        }
                    ),
                ),
                key=lambda result: (
                    result.instrument is None,
                    identity_key(result.instrument)
                    if result.instrument
                    else ("", "", ""),
                    1 if result.rule is PolicyRule.REVIEW_DROP else 0,
                ),
            )
        )
    after = PolicyEvaluation(
        on=before.on,
        settings_hash=before.settings_hash,
        settings_version=before.settings_version,
        results=ordered,
        incomplete=before.incomplete,
        omitted_count=before.omitted_count,
        to_fix=_to_fix(ordered),
        cap_groups=(
            before.cap_groups if simulated_caps is None else simulated_caps.cap_groups
        ),
    )
    after_concentration: Concentration | Missing
    if isinstance(value_before, Missing):
        after_concentration = value_before
    elif denominator is None:
        after_concentration = Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    else:
        after_concentration = concentration_after_purchase(
            valuation.holdings,
            candidate,
            amount.value,
            denominator,
            valuation.concentration_n,
            valuation.portfolio.coverage,
        )
    return PurchaseSimulation(
        candidate=candidate,
        amount=amount,
        on=inputs.on,
        kind=kind,
        before=before,
        after=after,
        before_concentration=valuation.concentration,
        after_concentration=after_concentration,
    )


def _simulated_position_cap(
    inputs: PolicyEvaluationInput,
    current: PolicyResult,
    value: Amount | Missing,
    denominator: Decimal | None,
    candidate: Identity,
    kind: str,
    candidate_stale: bool,
    holdings: Mapping[Identity, HoldingValue],
) -> PolicyResult:
    if current.reason == "missing_type":
        return current
    if isinstance(value, Missing) or denominator is None or denominator <= 0:
        reason = (
            _reason_of(value)
            if isinstance(value, Missing)
            else "portfolio_value_unavailable"
        )
        return replace(
            current,
            value=None,
            status=PolicyStatus.UNAVAILABLE,
            severity="unavailable",
            reason=reason,
            stale=current.stale or candidate_stale,
        )
    weight = CONTEXT.divide(value.value, denominator)
    if current.limit is None or weight <= current.limit:
        status, severity, note = PolicyStatus.OK, "none", None
    elif inputs.policy.limit_scope == "all_positions":
        status, severity, note = PolicyStatus.BREACH, "breach", None
    elif current.instrument == candidate and kind == "new_position":
        status, severity, note = PolicyStatus.WARN, "flag", None
    elif current.instrument == candidate and kind == "top_up":
        status, severity, note = (
            PolicyStatus.OVER_LIMIT_EXISTING,
            "info",
            "Top-up allowed above the cap with information.",
        )
    else:
        status, severity, note = PolicyStatus.OVER_LIMIT_EXISTING, "info", "Above cap."
    holding = (
        holdings.get(current.instrument) if current.instrument is not None else None
    )
    stale = (
        bool(holding is not None and holding.stale)
        or candidate_stale
        or any(each.stale for each in inputs.valuation.holdings)
    )
    return replace(
        current,
        value=weight,
        status=status,
        severity=severity,
        reason=None,
        stale=stale,
        note=note,
    )


def _new_position_cap(
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Decimal,
    denominator: Decimal | None,
    references: Mapping[Identity, ReferenceFields],
    sleeves: Mapping[Identity, str | None],
    stale: bool,
    provenance: tuple[object, ...],
) -> PolicyResult:
    fields = references.get(candidate, ReferenceFields())
    rule: PolicyRule
    limit: Decimal | None
    if fields.type == "stock":
        rule, limit = PolicyRule.SINGLE_STOCK_CAP, inputs.policy.max_single_stock_weight
    elif fields.type == "etf":
        if effective_etf_kind(fields) == "broad":
            rule, limit = PolicyRule.BROAD_ETF_CAP, inputs.policy.max_broad_etf_weight
        else:
            rule, limit = PolicyRule.NARROW_ETF_CAP, inputs.policy.max_narrow_etf_weight
    else:
        return PolicyResult(
            PolicyRule.SINGLE_STOCK_CAP,
            candidate,
            None,
            None,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason="missing_type",
            stale=stale,
            provenance=provenance,
        )
    if denominator is None or denominator <= 0:
        return PolicyResult(
            rule,
            candidate,
            None,
            limit,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason="portfolio_value_unavailable",
            stale=stale,
            provenance=provenance,
        )
    weight = CONTEXT.divide(amount, denominator)
    if limit is None or weight <= limit:
        status, severity = PolicyStatus.OK, "none"
    elif inputs.policy.limit_scope == "all_positions":
        status, severity = PolicyStatus.BREACH, "breach"
    else:
        status, severity = PolicyStatus.WARN, "flag"
    return PolicyResult(
        rule,
        candidate,
        weight,
        limit,
        status,
        severity,
        stale=stale,
        provenance=provenance,
    )


def _empty_opportunity_weight(sleeve: str | None) -> Decimal:
    return Decimal(1) if sleeve == "opportunity" else Decimal(0)


def _empty_opportunity_status(
    policy: InvestmentPolicy, sleeve: str | None
) -> tuple[PolicyStatus, str]:
    weight = _empty_opportunity_weight(sleeve)
    if weight <= policy.opportunity_sleeve_cap:
        return PolicyStatus.OK, "none"
    if policy.limit_scope == "all_positions":
        return PolicyStatus.BREACH, "breach"
    if sleeve == "opportunity":
        return PolicyStatus.WARN, "flag"
    return PolicyStatus.OK, "none"


def _simulated_opportunity_cap(
    inputs: PolicyEvaluationInput,
    current: PolicyResult,
    holdings: Mapping[Identity, HoldingValue],
    references: Mapping[Identity, ReferenceFields],
    sleeves: Mapping[Identity, str | None],
    candidate: Identity,
    amount: Amount,
    candidate_value: Amount | Missing,
    denominator: Decimal | None,
    kind: str,
) -> PolicyResult:
    missing_sleeves = sum(sleeves.get(identity) is None for identity in holdings)
    if missing_sleeves:
        return replace(
            current,
            value=None,
            status=PolicyStatus.UNAVAILABLE,
            severity="unavailable",
            reason="no_sleeve",
            stale=any(holding.stale for holding in inputs.valuation.holdings),
            provenance=_cap_provenance(inputs.valuation.holdings),
            note=(
                f"{missing_sleeves} valued holding(s) have no "
                "opportunity-sleeve classification."
            ),
        )
    if sleeves.get(candidate) is None:
        return replace(
            current,
            value=None,
            status=PolicyStatus.UNAVAILABLE,
            severity="unavailable",
            reason="no_sleeve",
            note="1 candidate has no sleeve.",
        )
    if denominator is None or denominator <= 0:
        return replace(
            current,
            value=None,
            status=PolicyStatus.UNAVAILABLE,
            severity="unavailable",
            reason="portfolio_value_unavailable",
        )
    total = Decimal(0)
    stale = any(holding.stale for holding in inputs.valuation.holdings)
    for identity, holding in holdings.items():
        sleeve = sleeves.get(identity)
        value = holding.value_base
        if sleeve != "opportunity":
            continue
        if isinstance(value, Missing):
            return replace(
                current,
                value=None,
                status=PolicyStatus.UNAVAILABLE,
                severity="unavailable",
                reason=_reason_of(value),
            )
        total = EXACT.add(total, value.value)
    if (
        kind == "top_up"
        and sleeves.get(candidate) == "opportunity"
        and isinstance(candidate_value, Missing)
    ):
        return replace(
            current,
            value=None,
            status=PolicyStatus.UNAVAILABLE,
            severity="unavailable",
            reason=_reason_of(candidate_value),
            stale=stale,
            provenance=_cap_provenance(inputs.valuation.holdings),
        )
    if sleeves.get(candidate) == "opportunity":
        if kind == "new_position":
            total = EXACT.add(total, amount.value)
        elif isinstance(candidate_value, Amount):
            total = EXACT.add(total, amount.value)
    weight = CONTEXT.divide(total, denominator)
    limit = inputs.policy.opportunity_sleeve_cap
    if weight <= limit:
        status, severity, note = PolicyStatus.OK, "none", None
    elif inputs.policy.limit_scope == "all_positions":
        status, severity, note = PolicyStatus.BREACH, "breach", None
    elif kind == "new_position" and sleeves.get(candidate) == "opportunity":
        status, severity, note = PolicyStatus.WARN, "flag", None
    elif kind == "top_up" and sleeves.get(candidate) == "opportunity":
        status, severity, note = (
            PolicyStatus.OVER_LIMIT_EXISTING,
            "info",
            "Top-up allowed above the cap with information.",
        )
    else:
        status, severity, note = PolicyStatus.OVER_LIMIT_EXISTING, "info", "Above cap."
    return replace(
        current,
        value=weight,
        status=status,
        severity=severity,
        stale=stale,
        provenance=_cap_provenance(inputs.valuation.holdings),
        note=note,
    )


def _simulated_review(
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    before: PolicyResult,
    states: Sequence[PositionState],
    kind: str,
    amount: Amount,
    price: PriceUsed | Missing | None,
    rate: RateUsed | Missing | None,
    stale: bool,
) -> PolicyResult:
    sleeve = inputs.sleeves.get(candidate)
    if sleeve is None:
        return _unavailable_review(
            candidate,
            None,
            "no_sleeve",
            threshold=inputs.policy.review_drop_threshold,
            stale=stale,
            provenance=(price,) if price is not None else (),
        )
    if (
        kind == "top_up"
        and before.review_basis is not None
        and before.review_basis.basis != "purchase_price"
    ):
        return before
    basis = inputs.policy.review_drop_basis.get(sleeve)
    threshold = inputs.policy.review_drop_threshold
    if not isinstance(price, PriceUsed):
        return _unavailable_review(
            candidate,
            sleeve,
            "price_missing",
            basis=basis,
            threshold=threshold,
            stale=stale,
        )
    if kind == "new_position":
        review_basis = ReviewBasis(
            sleeve=sleeve,
            basis=basis,
            basis_price=price.close,
            current_price=price.close,
            threshold=threshold,
            drop=Decimal(0),
            entry_date=inputs.on,
            basis_date=inputs.on,
            current_as_of=price.as_of,
        )
        return PolicyResult(
            PolicyRule.REVIEW_DROP,
            candidate,
            Decimal(0),
            threshold,
            PolicyStatus.OK,
            "none",
            stale=stale or price.freshness.value == "stale",
            provenance=(price,),
            review_basis=review_basis,
        )
    if not states:
        return _unavailable_review(
            candidate,
            sleeve,
            "cost_unavailable",
            basis=basis,
            threshold=threshold,
            stale=stale,
        )
    quantity = Decimal(0)
    for state in states:
        quantity = EXACT.add(quantity, state.quantity)
    cost = Decimal(0)
    for state in states:
        if isinstance(state.average_cost_trading, Unavailable):
            return _unavailable_review(
                candidate,
                sleeve,
                "cost_unavailable",
                basis=basis,
                threshold=threshold,
                stale=stale,
            )
        cost = EXACT.add(cost, state.average_cost_trading.value)
    rate_stale = False
    if candidate.currency == inputs.base_currency:
        trading_amount = amount.value
    elif isinstance(rate, RateUsed):
        rate_stale = rate.freshness.value == "stale"
        trading_amount = (
            CONTEXT.divide(amount.value, rate.stored)
            if rate.direct
            else EXACT.multiply(amount.value, rate.stored)
        )
    else:
        return _unavailable_review(
            candidate,
            sleeve,
            "fx_rate_missing",
            basis=basis,
            threshold=threshold,
            stale=stale,
        )
    execution = price.close
    denominator = EXACT.add(EXACT.multiply(quantity, execution), trading_amount)
    numerator_basis = EXACT.add(cost, trading_amount)
    after_basis = CONTEXT.divide(
        EXACT.multiply(numerator_basis, execution), denominator
    )
    drop = max(
        Decimal(0),
        CONTEXT.divide(
            EXACT.subtract(cost, EXACT.multiply(quantity, execution)),
            numerator_basis,
        ),
    )
    status = PolicyStatus.WARN if drop >= threshold else PolicyStatus.OK
    review_basis = ReviewBasis(
        sleeve=sleeve,
        basis=basis,
        basis_price=after_basis,
        current_price=execution,
        threshold=threshold,
        drop=drop,
        entry_date=before.review_basis.entry_date if before.review_basis else None,
        basis_date=inputs.on,
        current_as_of=price.as_of,
    )
    return PolicyResult(
        PolicyRule.REVIEW_DROP,
        candidate,
        drop,
        threshold,
        status,
        "flag" if status is PolicyStatus.WARN else "none",
        stale=stale or rate_stale or price.freshness.value == "stale",
        provenance=(price, rate, after_basis),
        review_basis=review_basis,
    )


def _unavailable_review(
    identity: Identity,
    sleeve: str | None,
    reason: str,
    *,
    basis: str | None = None,
    price: Decimal | None = None,
    current: Decimal | None = None,
    threshold: Decimal | None = None,
    current_as_of: date | None = None,
    stale: bool = False,
    provenance: tuple[object, ...] = (),
) -> PolicyResult:
    return PolicyResult(
        PolicyRule.REVIEW_DROP,
        identity,
        None,
        threshold,
        PolicyStatus.UNAVAILABLE,
        "unavailable",
        reason=reason,
        stale=stale,
        provenance=provenance,
        review_basis=ReviewBasis(
            sleeve=sleeve,
            basis=basis,
            basis_price=price,
            current_price=current,
            threshold=threshold,
            drop=None,
            current_as_of=current_as_of,
        ),
    )


def _review_result(
    inputs: PolicyEvaluationInput,
    identity: Identity,
    holding: HoldingValue | None,
    states: Sequence[PositionState],
    *,
    current_price_override: PriceUsed | Missing | None = None,
) -> PolicyResult:
    """Calculate one review drop from purchase cost or stored recent-high evidence."""
    price = holding.price if holding is not None else current_price_override
    if price is None:
        return _unavailable_review(
            identity,
            inputs.sleeves.get(identity),
            "price_missing",
            threshold=inputs.policy.review_drop_threshold,
        )
    stale = isinstance(price, PriceUsed) and price.freshness.value == "stale"
    sleeve = inputs.sleeves.get(identity)
    threshold = inputs.policy.review_drop_threshold
    if sleeve is None:
        return _unavailable_review(
            identity, None, "no_sleeve", threshold=threshold, stale=stale
        )
    basis = inputs.policy.review_drop_basis.get(sleeve)
    if basis is None:
        return _unavailable_review(
            identity, sleeve, "no_sleeve", threshold=threshold, stale=stale
        )
    if isinstance(price, Missing):
        return _unavailable_review(
            identity,
            sleeve,
            "price_missing",
            basis=basis,
            threshold=threshold,
            stale=stale,
            provenance=(price,),
        )
    assert isinstance(price, PriceUsed)
    basis_price: Decimal | None = None
    basis_date: date | None = None
    entry_date: date | None = None
    source: str | None = None
    split_list_id: int | None = None
    if basis == "purchase_price":
        if not states:
            return _unavailable_review(
                identity,
                sleeve,
                "cost_unavailable",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price,),
            )
        total_cost = Decimal(0)
        total_quantity = Decimal(0)
        for state in states:
            cost = state.average_cost_trading
            if isinstance(cost, Unavailable):
                return _unavailable_review(
                    identity,
                    sleeve,
                    "cost_unavailable",
                    basis=basis,
                    threshold=threshold,
                    current=price.close,
                    current_as_of=price.as_of,
                    stale=stale,
                    provenance=(price, cost.reason.value),
                )
            total_cost = EXACT.add(total_cost, cost.value)
            total_quantity = EXACT.add(total_quantity, state.quantity)
        if total_quantity <= 0 or total_cost <= 0:
            return _unavailable_review(
                identity,
                sleeve,
                "invalid_basis",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price,),
            )
        basis_price = CONTEXT.divide(total_cost, total_quantity)
        basis_date = min((state.on for state in states), default=None)
    else:
        history = inputs.recent_high_inputs.get(identity)
        if history is None or not history.history_available:
            return _unavailable_review(
                identity,
                sleeve,
                "insufficient_history",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price,),
            )
        open_lots = [
            lot
            for lot in inputs.open_lots.get(identity, ())
            if lot.remaining_quantity > 0
        ]
        entry_date = min((lot.trade_date for lot in open_lots), default=None)
        if entry_date is None:
            return _unavailable_review(
                identity,
                sleeve,
                "insufficient_history",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price,),
            )
        if not history.split_list_available:
            return _unavailable_review(
                identity,
                sleeve,
                "splits_pending",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price, history.source),
            )
        if not history.closes or min(day for day, _ in history.closes) > entry_date:
            return _unavailable_review(
                identity,
                sleeve,
                "insufficient_history",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price, history.source),
            )
        wanted_sessions = tuple(
            day for day in history.sessions if entry_date <= day <= price.as_of
        )
        available = {
            day: close
            for day, close in history.closes
            if entry_date <= day <= price.as_of
        }
        if not wanted_sessions or any(
            day not in available for day in wanted_sessions if day != price.as_of
        ):
            return _unavailable_review(
                identity,
                sleeve,
                "history_incomplete",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price, history.source),
            )
        if price.as_of not in wanted_sessions:
            return _unavailable_review(
                identity,
                sleeve,
                "history_incomplete",
                basis=basis,
                threshold=threshold,
                current=price.close,
                current_as_of=price.as_of,
                stale=stale,
                provenance=(price, history.source),
            )
        adjusted = []
        for day, close in available.items():
            value = close
            for event in history.split_events:
                if day < event.ex_date <= price.as_of:
                    value = CONTEXT.divide(EXACT.multiply(value, event.old), event.new)
            adjusted.append((day, value))
        adjusted.append((price.as_of, price.close))
        basis_date, basis_price = max(adjusted, key=lambda pair: (pair[1], pair[0]))
        source = history.source
        split_list_id = history.split_list_id
    if basis_price is None or basis_price <= 0:
        return _unavailable_review(
            identity,
            sleeve,
            "invalid_basis",
            basis=basis,
            price=basis_price,
            current=price.close,
            threshold=threshold,
            current_as_of=price.as_of,
            stale=stale,
            provenance=(price,),
        )
    drop = max(
        Decimal(0),
        CONTEXT.divide(EXACT.subtract(basis_price, price.close), basis_price),
    )
    status = PolicyStatus.WARN if drop >= threshold else PolicyStatus.OK
    review_basis = ReviewBasis(
        sleeve=sleeve,
        basis=basis,
        basis_price=basis_price,
        current_price=price.close,
        threshold=threshold,
        drop=drop,
        entry_date=entry_date,
        basis_date=basis_date,
        current_as_of=price.as_of,
        source=source,
        split_list_id=split_list_id,
    )
    return PolicyResult(
        PolicyRule.REVIEW_DROP,
        identity,
        drop,
        threshold,
        status,
        "flag" if status is PolicyStatus.WARN else "none",
        stale=stale,
        provenance=(price, basis_price, basis_date, source, split_list_id),
        review_basis=review_basis,
    )
