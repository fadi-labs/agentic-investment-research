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

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    Concentration,
    ExposureGroupKey,
    HoldingValue,
    Valuation,
    concentration_after_trade,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
    effective_etf_kind,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    Lot,
    PositionState,
    Unavailable,
    identity_key,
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


@dataclass(frozen=True)
class HoldingEvidence:
    """The price and rate one holding was valued on. A cap rests on every holding of the
    portfolio, so its evidence says which holding each price and rate belongs to."""

    instrument: Identity
    price: PriceUsed | Missing
    rate: RateUsed | Missing | None


@dataclass(frozen=True)
class StaleSource:
    """A source and date that make a result stale, and the holdings valued on it.
    `instruments` is empty when the evidence is the result's own."""

    source: str
    as_of: date
    instruments: tuple[Identity, ...] = ()


def _cap_provenance(holdings: Sequence[HoldingValue]) -> tuple[object, ...]:
    return tuple(
        HoldingEvidence(holding.instrument, holding.price, holding.rate)
        for holding in sorted(holdings, key=lambda each: identity_key(each.instrument))
    )


def stale_sources(provenance: Sequence[object]) -> tuple[StaleSource, ...]:
    """What makes a result stale: each source and date once, in the order given, with
    the holdings it was used for. Fresh evidence is left out."""
    found: dict[tuple[str, date], dict[Identity, None]] = {}
    for item in provenance:
        owner = item.instrument if isinstance(item, HoldingEvidence) else None
        used = (item.price, item.rate) if isinstance(item, HoldingEvidence) else (item,)
        for each in used:
            if (
                isinstance(each, (PriceUsed, RateUsed))
                and each.freshness is Freshness.STALE
            ):
                owners = found.setdefault((each.source, each.as_of), {})
                if owner is not None:
                    owners[owner] = None
    return tuple(
        StaleSource(source, as_of, tuple(owners))
        for (source, as_of), owners in found.items()
    )


def own_provenance(result: PolicyResult) -> tuple[object, ...]:
    """The evidence of a result without that of other holdings: a cap also rests on the
    portfolio total, so on every holding. The listings of one ISIN are one position."""
    own = result.instrument
    return tuple(
        item
        for item in result.provenance
        if not isinstance(item, HoldingEvidence)
        or (own is not None and _group_key(item.instrument) == _group_key(own))
    )


def stale_in_total(evaluation: PolicyEvaluation) -> tuple[StaleSource, ...]:
    """The stale sources behind the portfolio total that every cap is a share of, each
    with its holdings."""
    return stale_sources(
        [
            item
            for result in evaluation.results
            for item in result.provenance
            if isinstance(item, HoldingEvidence)
        ]
    )


_TOP_UP_NOTE = "Top-up allowed above the cap with information."  # not a setting
_ABOVE_CAP_NOTE = "Above cap."  # not a setting


def _cap_outcome(
    weight: Decimal,
    limit: Decimal | None,
    scope: str,
    *,
    buying: str | None = None,
) -> tuple[PolicyStatus, str, str | None]:
    """The status, severity and note of a weight against a cap: the one place that
    decides them. `buying` is `new_position` or `top_up` when a simulated purchase
    adds to what the cap measures, else None."""
    if limit is None or weight <= limit:
        return PolicyStatus.OK, "none", None
    if scope == "all_positions":
        return PolicyStatus.BREACH, "breach", None
    if buying == "new_position":
        return PolicyStatus.WARN, "flag", None
    note = _TOP_UP_NOTE if buying == "top_up" else _ABOVE_CAP_NOTE
    return PolicyStatus.OVER_LIMIT_EXISTING, "info", note


def cap_rule_for(
    fields: ReferenceFields, policy: InvestmentPolicy
) -> tuple[PolicyRule, Decimal | None] | None:
    """The position cap that applies to an instrument, or None when its type is
    unknown."""
    if fields.type == "stock":
        return PolicyRule.SINGLE_STOCK_CAP, policy.max_single_stock_weight
    if fields.type != "etf":
        return None
    if effective_etf_kind(fields) == "broad":
        return PolicyRule.BROAD_ETF_CAP, policy.max_broad_etf_weight
    return PolicyRule.NARROW_ETF_CAP, policy.max_narrow_etf_weight


def _missing_type(
    identity: Identity, *, stale: bool = False, provenance: tuple[object, ...] = ()
) -> PolicyResult:
    return PolicyResult(
        PolicyRule.SINGLE_STOCK_CAP,
        identity,
        None,
        None,
        PolicyStatus.UNAVAILABLE,
        "unavailable",
        reason="missing_type",
        stale=stale,
        provenance=provenance,
    )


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
    found = cap_rule_for(reference, policy)
    if found is None:
        return _missing_type(identity)
    rule, limit = found
    return PolicyResult(
        rule,
        identity,
        None,
        limit,
        PolicyStatus.UNAVAILABLE,
        "unavailable",
        reason=_reason_of(value),
    )


def _by_economic_position(
    holdings: Sequence[HoldingValue],
) -> dict[ExposureGroupKey, list[HoldingValue]]:
    """The listings of each economic position: one ISIN, or one listing without it."""
    grouped: dict[ExposureGroupKey, list[HoldingValue]] = {}
    for holding in holdings:
        grouped.setdefault(_group_key(holding.instrument), []).append(holding)
    return grouped


def _group_key(identity: Identity) -> ExposureGroupKey:
    return ExposureGroupKey(identity.isin, identity if identity.isin is None else None)


def _group_weight(
    members: Sequence[HoldingValue], portfolio_value: Amount | Missing
) -> Decimal | Missing:
    for member in members:
        if isinstance(member.value_base, Missing):
            return member.value_base
    if not isinstance(portfolio_value, Amount) or portfolio_value.value <= 0:
        return Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    total = sum(
        (
            member.value_base.value
            for member in members
            if isinstance(member.value_base, Amount)
        ),
        Decimal(0),
    )
    return CONTEXT.divide(total, portfolio_value.value)


def _holding_cap(
    inputs: PolicyEvaluationInput,
    holding: HoldingValue,
    weight: Decimal | Missing,
    denominator_stale: bool,
    provenance: tuple[object, ...],
) -> PolicyResult:
    """The position cap of one listing, against the weight of its economic position."""
    identity = holding.instrument
    stale = holding.stale or denominator_stale
    reference = inputs.reference_fields.get(identity, holding.reference)
    found = cap_rule_for(reference, inputs.policy)
    if found is None:
        return _missing_type(identity, stale=stale, provenance=provenance)
    rule, limit = found
    if isinstance(weight, Missing):
        return PolicyResult(
            rule,
            identity,
            None,
            limit,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason=_reason_of(weight),
            stale=stale,
            provenance=provenance,
        )
    status, severity, _ = _cap_outcome(weight, limit, inputs.policy.limit_scope)
    return PolicyResult(
        rule,
        identity,
        weight,
        limit,
        status,
        severity,
        stale=stale,
        provenance=provenance,
    )


def _sleeve_cap(
    inputs: PolicyEvaluationInput,
    holdings: Sequence[HoldingValue],
    denominator_stale: bool,
    provenance: tuple[object, ...],
    unweighted: frozenset[Identity],
) -> PolicyResult:
    """The cap on the opportunity sleeve as a whole. Unavailable when a holding has no
    sleeve, or an opportunity holding has no weight. `unweighted` are the listings
    whose economic position has no weight, which counts as none of their own."""
    limit = inputs.policy.opportunity_sleeve_cap
    exposure = Decimal(0)
    reason: str | None = None
    preventing = 0
    for holding in holdings:
        sleeve = inputs.sleeves.get(holding.instrument)
        if sleeve is None:
            reason = "no_sleeve"
            preventing += 1
        if sleeve != "opportunity":
            continue
        if isinstance(holding.weight, Decimal) and holding.instrument not in unweighted:
            exposure = EXACT.add(exposure, holding.weight)
        else:
            reason = _reason_of(holding.weight)
            preventing += 1
    if reason is not None:
        return PolicyResult(
            PolicyRule.OPPORTUNITY_SLEEVE_CAP,
            None,
            None,
            limit,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason=reason,
            stale=denominator_stale,
            provenance=provenance,
            note=(
                f"{preventing} valued holding(s) "
                "prevent a complete opportunity-sleeve evaluation."
            ),
        )
    status, severity, _ = _cap_outcome(exposure, limit, inputs.policy.limit_scope)
    return PolicyResult(
        PolicyRule.OPPORTUNITY_SLEEVE_CAP,
        None,
        exposure,
        limit,
        status,
        severity,
        stale=denominator_stale,
        provenance=provenance,
    )


# The order of the rules that a position can have, which also breaks a tie of limits
_POSITION_RULES = (
    PolicyRule.SINGLE_STOCK_CAP,
    PolicyRule.NARROW_ETF_CAP,
    PolicyRule.BROAD_ETF_CAP,
)


def _group_cap(
    inputs: PolicyEvaluationInput,
    key: ExposureGroupKey,
    members: Sequence[HoldingValue],
    member_caps: Sequence[PolicyResult],
) -> PositionCapGroupResult:
    """The caps of one economic position, and the strictest of them, which governs."""
    rule_order = {rule: index for index, rule in enumerate(_POSITION_RULES)}
    applicable: list[PolicyResult] = []
    for rule in sorted(
        {result.rule for result in member_caps}, key=rule_order.__getitem__
    ):
        same = [result for result in member_caps if result.rule is rule]
        applicable.append(
            next(
                (result for result in same if result.reason != "missing_type"),
                same[0],
            )
        )
    listings: list[tuple[Identity, str | None, str | None]] = []
    for member in members:
        fields = inputs.reference_fields.get(member.instrument, member.reference)
        listings.append(
            (
                member.instrument,
                fields.type,
                effective_etf_kind(fields) if fields.type == "etf" else None,
            )
        )
    conflict = len({(type_name, kind) for _, type_name, kind in listings}) > 1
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
        note = _conflict_note(listings, applicable, governing)
    return PositionCapGroupResult(
        key=key,
        listings=tuple(listings),
        applicable_results=tuple(applicable),
        governing_result=replace(
            governing, instrument=members[0].instrument, note=note
        ),
        classification_conflict=conflict,
    )


def _conflict_note(
    listings: Sequence[tuple[Identity, str | None, str | None]],
    applicable: Sequence[PolicyResult],
    governing: PolicyResult,
) -> str:
    details = ", ".join(
        f"{identity.isin}/{identity.mic or 'unknown'}/{identity.currency}:"
        f"{type_name or 'unknown'}"
        f"{('/' + etf_kind) if etf_kind else ''}"
        for identity, type_name, etf_kind in listings
    )
    selected = "no configured cap" if governing.limit is None else governing.rule.value
    outcomes = ", ".join(
        f"{result.rule.value}: {result.status.value}" for result in applicable
    )
    return (
        f"classification conflict [{details}]; applicable [{outcomes}]; "
        f"selected {selected}"
    )


def evaluate_caps(inputs: PolicyEvaluationInput) -> PolicyEvaluation:
    """Evaluate held-position caps and the aggregate opportunity cap."""
    with localcontext(CONTEXT):
        valuation = inputs.valuation
        holdings = tuple(
            sorted(valuation.holdings, key=lambda h: identity_key(h.instrument))
        )
        stale = any(holding.stale for holding in holdings)
        provenance = _cap_provenance(holdings)
        grouped = _by_economic_position(holdings)
        weights = {
            key: _group_weight(members, valuation.portfolio.value)
            for key, members in grouped.items()
        }
        caps = [
            _holding_cap(
                inputs,
                holding,
                weights[_group_key(holding.instrument)],
                stale,
                provenance,
            )
            for holding in holdings
        ]
        groups: list[PositionCapGroupResult] = []
        for key, members in grouped.items():
            identities = {member.instrument for member in members}
            member_caps = [cap for cap in caps if cap.instrument in identities]
            groups.append(_group_cap(inputs, key, members, member_caps))
        results = [group.governing_result for group in groups]
        if holdings:
            unweighted = frozenset(
                cap.instrument
                for cap in caps
                if cap.instrument is not None
                and cap.reason != "missing_type"
                and cap.value is None
            )
            results.append(_sleeve_cap(inputs, holdings, stale, provenance, unweighted))
        return PolicyEvaluation(
            on=inputs.on,
            settings_hash=inputs.policy.settings_hash,
            settings_version=inputs.policy.settings_version,
            results=tuple(results),
            incomplete=valuation.portfolio.coverage.incomplete,
            omitted_count=valuation.portfolio.coverage.left_out,
            cap_groups=tuple(groups),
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


@dataclass(frozen=True)
class _Purchase:
    """What the steps of one simulation share."""

    inputs: PolicyEvaluationInput  # with the candidate's reference fields and sleeve
    candidate: Identity
    amount: Amount
    kind: str
    states: tuple[PositionState, ...]
    held: HoldingValue | None
    value_before: Amount | Missing
    price: PriceUsed | Missing | None
    rate: RateUsed | Missing | None
    stale: bool  # the candidate's price is stale
    denominator: Decimal | None  # the portfolio value after the purchase


def _purchase(
    inputs: PolicyEvaluationInput,
    candidate: Identity,
    amount: Amount,
    candidate_price: PriceUsed | Missing | None,
    candidate_rate: RateUsed | Missing | None,
) -> _Purchase:
    states = tuple(
        state
        for state in inputs.positions
        if state.quantity > 0
        and (
            state.instrument == candidate
            if candidate.isin is None
            else state.instrument.isin == candidate.isin
        )
    )
    kind = "top_up" if states else "new_position"
    valuation = inputs.valuation
    held = next(
        (each for each in valuation.holdings if each.instrument == candidate), None
    )
    price, rate = candidate_price, candidate_rate
    if held is not None:
        value_before = held.value_base
        price = held.price if price is None else price
        rate = held.rate if rate is None else rate
    elif kind == "top_up":
        value_before = Missing(ValuationReason.PRICE_MISSING)
    else:
        value_before = Amount(Decimal(0), inputs.base_currency)
    portfolio_value = valuation.portfolio.value
    return _Purchase(
        inputs=inputs,
        candidate=candidate,
        amount=amount,
        kind=kind,
        states=states,
        held=held,
        value_before=value_before,
        price=price,
        rate=rate,
        stale=isinstance(price, PriceUsed) and price.freshness.value == "stale",
        denominator=(
            EXACT.add(portfolio_value.value, amount.value)
            if isinstance(portfolio_value, Amount)
            else None
        ),
    )


def _review_after(purchase: _Purchase, before: PolicyResult) -> PolicyResult:
    return _simulated_review(
        purchase.inputs,
        purchase.candidate,
        before,
        purchase.states,
        purchase.kind,
        purchase.amount,
        purchase.price,
        purchase.rate,
        purchase.stale,
    )


def _existing_results(
    purchase: _Purchase, before: PolicyEvaluation
) -> list[PolicyResult]:
    """Each result of the portfolio as it is, as it would be after the purchase."""
    inputs, candidate = purchase.inputs, purchase.candidate
    by_identity = {holding.instrument: holding for holding in inputs.valuation.holdings}
    transformed: list[PolicyResult] = []
    for result in before.results:
        if result.rule is PolicyRule.REVIEW_DROP:
            transformed.append(
                _review_after(purchase, result)
                if result.instrument == candidate
                else result
            )
            continue
        if result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP:
            transformed.append(
                _simulated_opportunity_cap(
                    inputs,
                    result,
                    by_identity,
                    inputs.reference_fields,
                    inputs.sleeves,
                    candidate,
                    purchase.amount,
                    purchase.value_before,
                    purchase.denominator,
                    purchase.kind,
                )
            )
            continue
        bought = result.instrument == candidate
        numerator: Amount | Missing
        if bought:
            numerator = purchase.value_before
            if isinstance(numerator, Amount):
                numerator = Amount(
                    EXACT.add(numerator.value, purchase.amount.value),
                    inputs.base_currency,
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
                inputs,
                result,
                numerator,
                purchase.denominator,
                candidate,
                purchase.kind,
                purchase.stale if bought else False,
                by_identity,
            )
        )
    return transformed


def _new_position_results(
    purchase: _Purchase, before: PolicyEvaluation
) -> list[PolicyResult]:
    """The results that a new position adds: its cap, its review, and the sleeve cap
    when the portfolio had none."""
    inputs, candidate = purchase.inputs, purchase.candidate
    holdings = inputs.valuation.holdings
    stale = any(holding.stale for holding in holdings)
    results = [
        _new_position_cap(
            inputs,
            candidate,
            purchase.amount.value,
            purchase.denominator,
            inputs.reference_fields,
            inputs.sleeves,
            stale,
            _cap_provenance(holdings),
        ),
        _review_after(
            purchase,
            _unavailable_review(
                candidate, inputs.sleeves.get(candidate), "price_missing"
            ),
        ),
    ]
    if not any(
        result.rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP for result in before.results
    ):
        results.append(
            _first_opportunity_cap(
                inputs,
                inputs.sleeves.get(candidate),
                purchase.denominator,
                stale,
                _cap_provenance(holdings),
            )
        )
    return results


def _omitted_top_up_results(purchase: _Purchase) -> list[PolicyResult]:
    """A rebuilt top-up may have been omitted from the valued subset. Preserve its
    missing value instead of treating it as a new, zero-valued position."""
    inputs, candidate = purchase.inputs, purchase.candidate
    cap = _unavailable_position_cap(
        candidate,
        inputs.reference_fields.get(candidate, ReferenceFields()),
        purchase.value_before,
        inputs.policy,
    )
    before = _review_result(
        inputs,
        candidate,
        None,
        purchase.states,
        current_price_override=purchase.price,
    )
    return [cap, _review_after(purchase, before)]


def _result_order(result: PolicyResult) -> tuple[bool, tuple[str, str, str], int]:
    return (
        result.instrument is None,
        identity_key(result.instrument) if result.instrument else ("", "", ""),
        1 if result.rule is PolicyRule.REVIEW_DROP else 0,
    )


def _evaluation_after(purchase: _Purchase) -> PolicyEvaluation | None:
    """The portfolio evaluated with the purchase added to the candidate's holding,
    which gives its position caps. None when the holding or a value is missing."""
    inputs = purchase.inputs
    valuation = inputs.valuation
    if (
        purchase.held is None
        or not isinstance(purchase.value_before, Amount)
        or purchase.denominator is None
    ):
        return None
    holdings: list[HoldingValue] = []
    for holding in valuation.holdings:
        value = holding.value_base
        if holding.instrument == purchase.candidate and isinstance(value, Amount):
            value = Amount(
                EXACT.add(value.value, purchase.amount.value), inputs.base_currency
            )
        weight = (
            CONTEXT.divide(value.value, purchase.denominator)
            if isinstance(value, Amount)
            else value
        )
        holdings.append(replace(holding, value_base=value, weight=weight))
    after = replace(
        valuation,
        holdings=tuple(holdings),
        portfolio=replace(
            valuation.portfolio,
            value=Amount(purchase.denominator, inputs.base_currency),
        ),
    )
    return evaluate_policy(replace(inputs, valuation=after))


def _with_position_caps(
    results: Sequence[PolicyResult], evaluated: PolicyEvaluation
) -> list[PolicyResult]:
    """The position caps of the evaluated purchase in place of the estimated ones,
    keeping their notes."""
    other = {PolicyRule.REVIEW_DROP, PolicyRule.OPPORTUNITY_SLEEVE_CAP}
    notes = {
        (result.instrument, result.rule): result.note
        for result in results
        if result.note is not None
    }
    return [
        *(result for result in results if result.rule in other),
        *(
            replace(
                result,
                note=notes.get((result.instrument, result.rule), result.note),
            )
            for result in evaluated.results
            if result.rule not in other
        ),
    ]


def _concentration_after(purchase: _Purchase) -> Concentration | Missing:
    valuation = purchase.inputs.valuation
    if isinstance(purchase.value_before, Missing):
        return purchase.value_before
    if purchase.denominator is None:
        return Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    return concentration_after_trade(
        valuation.holdings,
        purchase.candidate,
        purchase.amount.value,
        purchase.denominator,
        valuation.concentration_n,
        valuation.portfolio.coverage,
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
    simulated = replace(
        inputs,
        reference_fields=(
            inputs.reference_fields if reference_fields is None else reference_fields
        ),
        sleeves=inputs.sleeves if sleeves is None else sleeves,
    )
    purchase = _purchase(simulated, candidate, amount, candidate_price, candidate_rate)
    before = evaluate_policy(simulated)
    results = _existing_results(purchase, before)
    if purchase.kind == "new_position":
        results += _new_position_results(purchase, before)
    elif purchase.held is None:
        results += _omitted_top_up_results(purchase)
    ordered = sorted(results, key=_result_order)
    evaluated = _evaluation_after(purchase)
    if evaluated is not None:
        ordered = sorted(_with_position_caps(ordered, evaluated), key=_result_order)
    after = PolicyEvaluation(
        on=before.on,
        settings_hash=before.settings_hash,
        settings_version=before.settings_version,
        results=tuple(ordered),
        incomplete=before.incomplete,
        omitted_count=before.omitted_count,
        to_fix=_to_fix(ordered),
        cap_groups=before.cap_groups if evaluated is None else evaluated.cap_groups,
    )
    return PurchaseSimulation(
        candidate=candidate,
        amount=amount,
        on=inputs.on,
        kind=purchase.kind,
        before=before,
        after=after,
        before_concentration=inputs.valuation.concentration,
        after_concentration=_concentration_after(purchase),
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
    status, severity, note = _cap_outcome(
        weight,
        current.limit,
        inputs.policy.limit_scope,
        buying=kind if current.instrument == candidate else None,
    )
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
    found = cap_rule_for(references.get(candidate, ReferenceFields()), inputs.policy)
    if found is None:
        return _missing_type(candidate, stale=stale, provenance=provenance)
    rule, limit = found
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
    status, severity, _ = _cap_outcome(
        weight, limit, inputs.policy.limit_scope, buying="new_position"
    )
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


def _first_opportunity_cap(
    inputs: PolicyEvaluationInput,
    sleeve: str | None,
    denominator: Decimal | None,
    stale: bool,
    provenance: tuple[object, ...],
) -> PolicyResult:
    """The sleeve cap after buying into an empty portfolio, which had none before."""
    limit = inputs.policy.opportunity_sleeve_cap
    reason, note = None, None
    if sleeve is None:
        reason, note = "no_sleeve", "1 candidate has no sleeve."
    elif denominator is None or denominator <= 0:
        reason = "portfolio_value_unavailable"
    if reason is not None:
        return PolicyResult(
            PolicyRule.OPPORTUNITY_SLEEVE_CAP,
            None,
            None,
            limit,
            PolicyStatus.UNAVAILABLE,
            "unavailable",
            reason=reason,
            note=note,
        )
    weight = Decimal(1) if sleeve == "opportunity" else Decimal(0)
    status, severity, _ = _cap_outcome(
        weight, limit, inputs.policy.limit_scope, buying="new_position"
    )
    return PolicyResult(
        PolicyRule.OPPORTUNITY_SLEEVE_CAP,
        None,
        weight,
        limit,
        status,
        severity,
        stale=stale,
        provenance=provenance,
    )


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
    if sleeves.get(candidate) == "opportunity" and (
        kind == "new_position" or isinstance(candidate_value, Amount)
    ):
        total = EXACT.add(total, amount.value)
    weight = CONTEXT.divide(total, denominator)
    status, severity, note = _cap_outcome(
        weight,
        inputs.policy.opportunity_sleeve_cap,
        inputs.policy.limit_scope,
        buying=kind if sleeves.get(candidate) == "opportunity" else None,
    )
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
