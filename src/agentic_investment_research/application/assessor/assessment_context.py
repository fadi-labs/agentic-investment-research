"""What the assessor and the category rules read for one item (spec 039, R2 to R4).

The application works out the policy results itself, from the stored data: the current
ones and, with a proposed size, those after a purchase of that size, with the service that
the purchase simulation tool uses. They never come from the model or its tool calls, so
the rules and the report do not depend on what the model asked for or on
`privacy.share_with_models`.

The model's input is built from the assessor tools themselves, so there is one serializer
and one allowlist. These calls are not the model's and count against no limit. Nothing is
logged here and nothing is stored.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from agentic_investment_research.application.assessor.assessor_evidence import (
    assessor_evidence,
)
from agentic_investment_research.application.assessor.assessor_results import shown
from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
    purchase_amount,
)
from agentic_investment_research.application.policy.policy import (
    ValuationCandidateEvidenceReader,
    simulate_purchase,
)
from agentic_investment_research.application.policy.simulation import (
    SimulationSources,
    portfolio_inputs,
)
from agentic_investment_research.application.research.research_context import iso
from agentic_investment_research.application.research.research_tools import ToolError
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.allowlist import (
    Narrowing,
    allowed_for_assessor,
    enforce,
)
from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    evaluate_policy,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryInputs,
    StaleData,
    claim_refs,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research import InstrumentProfile
from agentic_investment_research.domain.research.research_checks import (
    ResultShape,
    ToolEvidence,
)

type Payload = dict[str, Any]


@dataclass(frozen=True)
class AssessmentContext:
    """What is known about one item before the assessor runs. In memory only: no `repr`
    shows the instrument or a figure. `min_sources` and `opportunity_mode` are the two
    policy settings that the category rules read."""

    listing: Identity = field(repr=False)
    held: bool
    sleeve: str | None
    current: PolicyEvaluation = field(repr=False)
    after: PolicyEvaluation | None = field(repr=False)
    stale: bool
    price_missing: bool
    as_of: date
    payload: Mapping[str, Any] = field(repr=False)
    evidence: ToolEvidence = field(repr=False)
    min_sources: int
    opportunity_mode: str
    size_given: bool = False
    stale_data: tuple[StaleData, ...] = ()


class AssessmentContextSource(Protocol):
    """What the workflow needs of the reader."""

    def context(
        self, profile: InstrumentProfile, proposed_weight_pct: Decimal | None
    ) -> AssessmentContext:
        """A failed read raises; the workflow ends the item as `workflow_failed`."""
        ...


def _stale_data(
    price: PriceUsed | Missing, rate: RateUsed | Missing | None
) -> tuple[StaleData, ...]:
    return tuple(
        StaleData(name, each.as_of)
        for name, each in (("price", price), ("exchange rate", rate))
        if isinstance(each, PriceUsed | RateUsed) and each.freshness is Freshness.STALE
    )


class AssessmentContextReader:
    """Builds the context from the stored data. It keeps no state between items."""

    def __init__(
        self,
        loaded: LoadedSettings[Settings],
        sources: SimulationSources,
        tools: AssessorTools,
    ) -> None:
        self._loaded = loaded
        self._sources = sources
        self._tools = tools

    def __repr__(self) -> str:
        return "AssessmentContextReader()"

    def context(
        self, profile: InstrumentProfile, proposed_weight_pct: Decimal | None
    ) -> AssessmentContext:
        settings = self._loaded.settings
        sources = self._sources
        listing = Identity(
            isin=profile.isin, mic=profile.market, currency=profile.currency
        )
        inputs, _, valuation = portfolio_inputs(self._loaded, sources)
        candidates = ValuationCandidateEvidenceReader(
            sources.valuation, settings, sources.calendars, sources.clock
        )
        same_isin = [
            each for each in valuation.holdings if each.instrument.isin == profile.isin
        ]
        holding = next(
            (each for each in same_isin if each.instrument == listing),
            same_isin[0] if same_isin else None,
        )
        held = holding is not None or any(
            each.instrument.isin == profile.isin and each.quantity > 0
            for each in inputs.positions
        )
        price: PriceUsed | Missing
        rate: RateUsed | Missing | None
        if holding is not None:
            price, rate = holding.price, holding.rate
            sleeve = inputs.sleeves.get(holding.instrument)
            stale = holding.stale or bool(_stale_data(price, rate))
        else:
            found = candidates.candidate_evidence(listing, inputs.on)
            price, rate, sleeve = found.price, found.rate, found.sleeve
            stale = bool(_stale_data(price, rate))

        after: PolicyEvaluation | None = None
        value = valuation.portfolio.value
        if (
            proposed_weight_pct is not None
            and isinstance(value, Amount)
            and value.value > 0
        ):
            amount = purchase_amount(value.value, proposed_weight_pct)
            after = simulate_purchase(
                settings,
                inputs,
                listing,
                Amount(amount, valuation.base),
                candidate_reader=candidates,
            ).after

        payload = self._payload(listing, held, sleeve, proposed_weight_pct)
        return AssessmentContext(
            listing=listing,
            held=held,
            sleeve=sleeve,
            current=evaluate_policy(inputs),
            after=after,
            stale=stale,
            price_missing=isinstance(price, Missing) or isinstance(rate, Missing),
            as_of=valuation.on,
            payload=payload,
            evidence=assessor_evidence(payload),
            min_sources=int(settings.policy.min_sources_per_material_claim),
            opportunity_mode=settings.policy.opportunity_sleeve_mode,
            size_given=proposed_weight_pct is not None,
            stale_data=_stale_data(price, rate),
        )

    def _tool(self, name: str, **arguments: object) -> Payload:
        result = self._tools.call(name, arguments)
        if isinstance(result, ToolError):
            raise RuntimeError(f"{name} failed with {result.code}")
        return dict(result.payload)

    def _payload(
        self,
        listing: Identity,
        held: bool,
        sleeve: str | None,
        proposed_weight_pct: Decimal | None,
    ) -> Payload:
        """The first message of the assessor (contracts/assessment.md)."""
        named = {"isin": listing.isin, "exchange": listing.mic}
        exposure = self._tool("get_exposure")
        policy = self._tool("check_policy", **named, weight_pct=None)
        portfolio: Payload = {**exposure["portfolio"], **policy["portfolio"]}
        payload: Payload = {
            "generated_at": iso(self._sources.clock.now()),
            "as_of": exposure["as_of"],
            "instrument": policy["instrument"],
            "position": {"held": held, "sleeve": sleeve},
            "portfolio": portfolio,
        }
        if proposed_weight_pct is not None:
            # A tool takes a JSON number, never a `Decimal`
            simulated = self._tool(
                "simulate_purchase", **named, weight_pct=float(proposed_weight_pct)
            )
            simulation = simulated["portfolio"].get("simulation")
            if simulation is not None:
                portfolio["simulation"] = simulation
            payload["journeys"] = {
                "journey_b": {"amount_pct_of_portfolio": shown(proposed_weight_pct)}
            }
        narrowing: Narrowing = self._tools.narrowing
        enforce(payload, allowed_for_assessor(narrowing))
        return payload


def category_inputs(
    context: AssessmentContext,
    proposed: Category,
    shape: ResultShape,
    evidence: ToolEvidence,
    has_gap: bool,
) -> CategoryInputs:
    """What the category rules read, from the context and the research result. The step
    of the run and the layer-1 check of the golden set both call it."""
    events, buying, reducing = claim_refs(shape, evidence)
    return CategoryInputs(
        proposed=proposed,
        held=context.held,
        sleeve=context.sleeve,
        current=context.current,
        after=context.after,
        listing=context.listing,
        stale=context.stale,
        price_missing=context.price_missing,
        event_refs=events,
        buy_reason_refs=buying,
        reduce_reason_refs=reducing,
        min_sources=context.min_sources,
        opportunity_mode=context.opportunity_mode,
        has_gap=has_gap,
        size_given=context.size_given,
        stale_data=context.stale_data,
    )
