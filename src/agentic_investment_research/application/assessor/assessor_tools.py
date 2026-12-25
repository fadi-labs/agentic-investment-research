"""The five read-only assessor tools and the one entry that calls them (spec 036).

`AssessorTools.call(name, arguments)` returns a `ToolResult` or a `ToolError` and never
raises. The tools are apart from the research tools: the research agent gets none of
them. Every figure comes from the valuation, policy, risk and simulation services over
stored data, and leaves as a percentage of the portfolio, a ratio or a code; a size
never enters or leaves. Code turns `weight_pct` into the amount of a purchase or the
share of a sale. Every result goes through the allowlist as its last step. Nothing is
written, fetched or stored.

Logs hold the tool name, the outcome, a count and the path of a refused field, never an
instrument, a weight or another figure (REQ-012).
"""

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    ValidationInfo,
    field_validator,
)

from agentic_investment_research.application.assessor.assessor_results import (
    Payload,
    add_portfolio_risk,
    concentration_part,
    correlation_rows,
    effect_part,
    exposure_part,
    holding_risk_row,
    holdings_part,
    percent,
    policy_part,
    policy_results,
    shown,
)
from agentic_investment_research.application.assessor_tool_names import (
    ASSESSOR_TOOL_NAMES,
    AssessorToolName,
)
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    risk_series,
    risk_status,
)
from agentic_investment_research.application.policy.policy import (
    ValuationCandidateEvidenceReader,
    simulate_purchase,
)
from agentic_investment_research.application.policy.simulation import (
    EffectFailed,
    SimulationSources,
    portfolio_inputs,
    simulate_purchase_with_effect,
    simulate_sale_with_effect,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.research.research_context import (
    ToolFailure,
    iso,
)
from agentic_investment_research.application.research.research_reader import (
    InstrumentIdentity,
)
from agentic_investment_research.application.research.research_tools import (
    ToolDefinition,
    ToolError,
    ToolResult,
    identity_payload,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.allowlist import (
    DisallowedField,
    Narrowing,
    allowed_for_assessor,
    enforce,
)
from agentic_investment_research.domain.performance.figures import (
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.performance.risk import (
    HoldingRisk,
    RiskInput,
    TradeEffect,
    holding_risk,
)
from agentic_investment_research.domain.performance.valuation import (
    HoldingValue,
    Valuation,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyEvaluationInput,
    evaluate_policy,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    isin_is_valid,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    identity_key,
)

_logger = logging.getLogger(__name__)
_CALL: Event = "assessor_tool_call"
_UNEXPECTED_ERROR: Event = "unexpected_error"
_MAX_ECHO = 50  # not a setting: the longest argument name that an error repeats
_ISIN_PATTERN = "^[A-Z]{2}[A-Z0-9]{9}[0-9]$"  # not a setting: the form of an ISIN
_EXCHANGE_PATTERN = "^[A-Z0-9]{4}$"  # not a setting: the form of a market code
_HUNDRED = Decimal(100)  # not a setting: a percentage is 100 times a ratio
_ONE = Decimal(1)
_ZERO = Decimal(0)
_NOTHING = "There is nothing to measure."  # not a setting


class ListingReader(Protocol):
    """The stored listings of an ISIN. It reads only."""

    def listings(self, isin: str) -> tuple[InstrumentIdentity, ...]:
        """Every listing, a listed one before a past one, then the oldest. Empty when
        the app does not know the ISIN."""
        ...


# The arguments. All fields are required; an optional one may be null (REQ-010)


def _isin(value: str | None) -> str | None:
    if value is not None and not isin_is_valid(value):
        raise ValueError("not an ISIN")
    return value


def _market_code(value: str | None) -> str | None:
    if value is not None and re.fullmatch(_EXCHANGE_PATTERN, value) is None:
        raise ValueError("not a market code")
    return value


def _weight(value: object) -> Decimal | None:
    """A JSON number as a `Decimal` of its text, above 0 and at most 100 (R3)."""
    if value is None:
        return None
    if type(value) not in (int, float):
        raise ValueError("not a number")
    found = Decimal(str(value))
    if not found.is_finite() or not _ZERO < found <= _HUNDRED:
        raise ValueError("out of range")
    return found


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _Named(_Arguments):
    isin: str
    exchange: str | None

    _an_isin = field_validator("isin")(_isin)
    _a_market_code = field_validator("exchange")(_market_code)


class _Check(_Named):
    weight_pct: Decimal | None

    _number = field_validator("weight_pct", mode="before")(_weight)


class _Trade(_Named):
    weight_pct: Decimal

    _number = field_validator("weight_pct", mode="before")(_weight)


class _Risk(_Arguments):
    isin: str | None
    exchange: str | None

    _an_isin = field_validator("isin")(_isin)
    _a_market_code = field_validator("exchange")(_market_code)

    @field_validator("exchange")
    @classmethod
    def _needs_an_isin(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None and "isin" in info.data and info.data["isin"] is None:
            raise ValueError("an exchange without an ISIN")
        return value


_MODELS: dict[AssessorToolName, type[_Arguments]] = {
    "get_exposure": _Arguments,
    "check_policy": _Check,
    "get_risk": _Risk,
    "simulate_purchase": _Trade,
    "simulate_sale": _Trade,
}
_DESCRIPTIONS: dict[AssessorToolName, str] = {
    "get_exposure": (
        "Read the portfolio's exposure by currency, sector and region and each held "
        "instrument with its sleeve, weight and unrealised gain, in percent. No amount "
        "or quantity is returned. Stored data only."
    ),
    "check_policy": (
        "Read the investment policy results of an instrument and of the whole "
        "portfolio, in percent: with `weight_pct`, as they would be after buying that "
        "much; with null, as they are now. Nothing is changed."
    ),
    "get_risk": (
        "Read volatility, maximum drawdown, beta, correlations and concentration of "
        "the portfolio, and with an ISIN those of that instrument. Stored data only."
    ),
    "simulate_purchase": (
        "Simulate buying an instrument for `weight_pct` percent of the current "
        "portfolio value and read the policy results, concentration and risk before "
        "and after. Nothing is bought or stored."
    ),
    "simulate_sale": (
        "Simulate selling a held listing for `weight_pct` percent of the current "
        "portfolio value, at most its weight, and read the policy results, "
        "concentration and risk before and after. Nothing is sold or stored."
    ),
}


def _properties(name: AssessorToolName) -> Payload:
    fields = _MODELS[name].model_fields
    found: Payload = {}
    if "isin" in fields:
        optional = name == "get_risk"
        found["isin"] = {
            "type": ["string", "null"] if optional else "string",
            "pattern": _ISIN_PATTERN,
            "description": (
                "The ISIN of an instrument the app knows, such as DK0000000019"
                + (", or null for the portfolio alone." if optional else ".")
            ),
        }
        found["exchange"] = {
            "type": ["string", "null"],
            "pattern": _EXCHANGE_PATTERN,
            "description": (
                "The market code of the listing, such as XCSE; needed only when the "  # not a setting: an example in a text for the model
                "ISIN has more than one listing, else null."
            ),
        }
    if "weight_pct" in fields:
        optional = name == "check_policy"
        found["weight_pct"] = {
            "type": ["number", "null"] if optional else "number",
            "exclusiveMinimum": 0,
            "maximum": 100,  # not a setting: all of the portfolio, in percent
            "description": (
                "The size of the trade as a percentage of the current portfolio value"
                + (", or null for the current results." if optional else ".")
            ),
        }
    return found


def _definition(name: AssessorToolName) -> ToolDefinition:
    properties = _properties(name)
    return ToolDefinition(
        name=name,
        description=_DESCRIPTIONS[name],
        parameters={
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    )


def _refused(argument: str, message: str) -> ToolFailure:
    return ToolFailure("invalid_arguments", message, argument)


_MESSAGES = {
    "isin": (
        "isin must be the ISIN of an instrument, for example DK0000000019, and not a "
        "name, a ticker or an address."
    ),
    "exchange": (
        "exchange must be a four-character market code such as XCSE, or null. It can "  # not a setting: an example in a text for the model
        "only be given with an isin."
    ),
    "weight_pct": "weight_pct must be a number above 0 and at most 100.",
}


def _invalid(error: ValidationError) -> ToolFailure:
    """The first problem of the arguments, named by argument and never by value."""
    first = error.errors(include_input=False, include_url=False)[0]
    loc = first["loc"]
    name = loc[0] if loc and isinstance(loc[0], str) else None
    if name is None or not name.isidentifier() or len(name) > _MAX_ECHO:
        return ToolFailure(
            "invalid_arguments", "An argument that is not defined was given."
        )
    if first["type"] == "missing":
        return _refused(name, f"{name} is required.")
    if first["type"] == "extra_forbidden":
        return _refused(name, f"{name} is not an argument of this tool.")
    return _refused(name, _MESSAGES.get(name, f"{name} has the wrong type."))


@dataclass(frozen=True)
class _Listing:
    """The listing that a name means, and its stored identity."""

    listing: Identity
    identity: InstrumentIdentity


@dataclass(frozen=True)
class _Portfolio:
    """The stored portfolio of one call."""

    inputs: PolicyEvaluationInput
    rebuilds: Sequence[AccountRebuild]
    valuation: Valuation

    @property
    def held(self) -> Mapping[Identity, HoldingValue]:
        return {each.instrument: each for each in self.valuation.holdings}

    @property
    def value(self) -> Decimal | None:
        """The portfolio value, when there is one to take a part of."""
        value = self.valuation.portfolio.value
        if isinstance(value, Amount) and value.value > 0:
            return value.value
        return None


def _identity_of(who: InstrumentIdentity) -> Identity:
    return Identity(isin=who.isin, mic=who.exchange, currency=who.currency)


def _choose(
    listings: Sequence[InstrumentIdentity],
    exchange: str | None,
    held: Mapping[Identity, HoldingValue],
    *,
    selling: bool,
    every: bool,
) -> _Listing:
    """The listing meant (research R4): the one held listing, else the one known one.
    A sale needs a held one. With `every`, the results cover all listings, so more than
    one match is not an error and the first of them names the instrument."""
    matching = [
        each for each in listings if exchange is None or each.exchange == exchange
    ]
    if not matching:
        raise _refused("exchange", "The app knows no such listing of this ISIN.")
    owned = [each for each in matching if _identity_of(each) in held]
    if selling and not owned:
        raise _refused("isin", "The instrument is not held, so it cannot be sold.")
    if len(owned) == 1:
        chosen = owned[0]
    elif len(matching) == 1 or every:
        chosen = matching[0]
    else:
        raise _refused(
            "exchange",
            "The ISIN has more than one listing: give the exchange of the one meant.",
        )
    return _Listing(_identity_of(chosen), chosen)


def purchase_amount(portfolio_value: Decimal, weight_pct: Decimal) -> Decimal:
    """The amount that is `weight_pct` of the portfolio value (research R3)."""
    part = EXACT.multiply(portfolio_value, weight_pct)
    return part.scaleb(-2, context=EXACT)  # not a setting: a percentage is hundredths


def _sale_share(
    portfolio_value: Decimal,
    listing_value: Decimal,
    weight: Decimal,
    weight_pct: Decimal,
) -> Decimal:
    """The share of the holding that is `weight_pct` of the portfolio value. The weight
    as shown sells all of it, and so does a value between the exact weight and the shown
    one; above the shown one there is nothing to sell (research R3)."""
    as_shown = Decimal(percent(weight))
    if weight_pct > as_shown:
        raise _refused(
            "weight_pct", "weight_pct is above the weight of the listing that is sold."
        )
    if weight_pct == as_shown:
        return _ONE
    share = CONTEXT.divide(
        EXACT.multiply(portfolio_value, weight_pct),
        EXACT.multiply(listing_value, _HUNDRED),
    )
    return min(share, _ONE)


def _ratio(part: Decimal, whole: Decimal) -> Decimal:
    return CONTEXT.divide(part, whole) if whole > 0 else _ZERO


class AssessorTools:
    """The tools, over stored data only. Built once from the stores and the settings."""

    def __init__(
        self,
        loaded: LoadedSettings[Settings],
        sources: SimulationSources,
        listings: ListingReader,
    ) -> None:
        self._loaded = loaded
        self._sources = sources
        self._listings = listings
        settings = loaded.settings
        self._narrowing = Narrowing(**dict(settings.privacy.share_with_models))
        self._limit = settings.research_tools.max_holdings

    @property
    def narrowing(self) -> Narrowing:
        return self._narrowing

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(_definition(name) for name in ASSESSOR_TOOL_NAMES)

    def call(self, name: object, arguments: object) -> ToolResult | ToolError:
        """Run one tool. A bad call, an unknown instrument, a failed read and a field
        outside the allowlist each give a `ToolError`; nothing is raised."""
        tool = next((each for each in ASSESSOR_TOOL_NAMES if each == name), None)
        refused: str | None = None
        result: ToolResult | ToolError
        try:
            result = self._run(tool, arguments)
        except DisallowedField as refusal:
            refused = refusal.path
            result = ToolError(
                "blocked_by_allowlist",
                "The result held a field that is not on the allowlist, so none of it "
                "is returned.",
            )
        except ToolFailure as failure:
            result = ToolError(failure.code, failure.message, failure.argument)
        except Exception as error:
            _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
            result = ToolError("read_failed", "A stored value could not be read.")
        self._record(tool, result, refused)
        return result

    def _record(
        self,
        tool: AssessorToolName | None,
        result: ToolResult | ToolError,
        refused: str | None,
    ) -> None:
        extra: dict[str, object] = {
            "outcome": "ok" if isinstance(result, ToolResult) else "failed"
        }
        if tool is not None:
            extra["tool"] = tool
        if refused is not None:
            extra["refused_path"] = refused
        if isinstance(result, ToolResult):
            cut = result.payload["shortened"]
            if cut is not None:
                extra["shortened"] = cut["left_out"]
        _logger.info(_CALL, extra=extra)

    def _run(self, tool: AssessorToolName | None, arguments: object) -> ToolResult:
        if tool is None:
            raise ToolFailure(
                "unknown_tool", "No tool has this name. Use one of the listed tools."
            )
        if not isinstance(arguments, Mapping):
            raise ToolFailure("invalid_arguments", "The arguments must be an object.")
        try:
            parsed = _MODELS[tool].model_validate(dict(arguments))
        except ValidationError as error:
            raise _invalid(error) from None

        isin: str | None = getattr(parsed, "isin", None)
        weight_pct: Decimal | None = getattr(parsed, "weight_pct", None)
        listings: tuple[InstrumentIdentity, ...] = ()
        if isin is not None:
            listings = self._listings.listings(isin)
            if not listings:
                raise ToolFailure(
                    "unknown_instrument",
                    "The app does not know an instrument with this ISIN.",
                    "isin",
                )
        portfolio = _Portfolio(*portfolio_inputs(self._loaded, self._sources))
        named: _Listing | None = None
        if isin is not None:
            named = _choose(
                listings,
                getattr(parsed, "exchange", None),
                portfolio.held,
                selling=tool == "simulate_sale",
                every=tool == "check_policy" and weight_pct is None,
            )

        coverage = portfolio.valuation.portfolio.coverage
        part: Payload = {
            "incomplete": coverage.incomplete,
            "omitted_count": coverage.left_out,
            "stale": bool(coverage.stale),
        }
        if portfolio.value is None:
            part["unavailable"] = {"reason": ValuationReason.NO_PORTFOLIO_VALUE.value}
        payload: Payload = {
            "tool": tool,
            "generated_at": iso(self._sources.clock.now()),
            "as_of": iso(portfolio.valuation.on),
            "instrument": None if named is None else identity_payload(named.identity),
            "portfolio": part,
            "notes": [] if portfolio.valuation.holdings else [_NOTHING],
            "shortened": None,
        }
        left_out = 0
        if tool == "get_exposure":
            left_out = self._exposure(portfolio, part)
        elif tool == "get_risk":
            left_out = self._risk(portfolio, part, named)
        else:
            assert named is not None
            if tool == "check_policy":
                self._check(portfolio, part, named.listing, weight_pct)
            else:
                assert weight_pct is not None
                if tool == "simulate_purchase":
                    self._purchase(portfolio, part, named.listing, weight_pct)
                else:
                    self._sale(portfolio, payload, named.listing, weight_pct)
        if left_out:
            payload["shortened"] = {
                "left_out": left_out,
                "limit": self._limit,
                "unit": "holdings",
            }
        # The last step of every result: nothing outside the allowlist leaves
        enforce(payload, allowed_for_assessor(self._narrowing))
        return ToolResult(payload)

    # Exposure

    def _exposure(self, portfolio: _Portfolio, part: Payload) -> int:
        valuation = portfolio.valuation
        names = {
            identity: info.name
            for identity, info in self._sources.valuation.instruments().items()
            if info.name is not None
        }
        if self._narrowing.weights:
            part["exposure"] = exposure_part(valuation)
        part["holdings"], left_out = holdings_part(
            valuation,
            names,
            dict(portfolio.inputs.sleeves),
            self._narrowing,
            self._limit,
        )
        return left_out

    # Risk

    def _risk(
        self, portfolio: _Portfolio, part: Payload, named: _Listing | None
    ) -> int:
        sources = self._sources
        config = RiskConfig.from_settings(
            self._loaded.settings, sources.price_providers
        )
        status = risk_status(
            portfolio.rebuilds,
            portfolio.valuation,
            sources.valuation,
            sources.history,
            sources.market,
            sources.calendars,
            config,
            sources.clock,
        )
        result = status.result
        analytics: Payload = {}
        if result is not None:
            analytics = concentration_part(portfolio.valuation, self._narrowing)
            add_portfolio_risk(analytics, result.portfolio, self._narrowing)

        left_out = 0
        if named is not None:
            row = next(
                (
                    each
                    for each in (() if result is None else result.holdings)
                    if each.instrument == named.listing
                ),
                None,
            )
            if row is None:
                row = self._candidate_risk(portfolio, named.listing, config)
            analytics["holdings"] = [holding_risk_row(row)]
        elif result is not None:
            held = portfolio.held

            def largest_first(row: HoldingRisk) -> tuple[bool, Decimal, Any]:
                value = held[row.instrument].value_base
                return (
                    isinstance(value, Missing),
                    _ZERO if isinstance(value, Missing) else -value.value,
                    identity_key(row.instrument),
                )

            rows = sorted(result.holdings, key=largest_first)
            kept = rows[: self._limit]
            left_out = len(rows) - len(kept)
            if not self._narrowing.weights:  # the order would show which is largest
                kept.sort(key=lambda row: identity_key(row.instrument))
            analytics["holdings"] = [holding_risk_row(each) for each in kept]
            analytics["correlations"] = correlation_rows(
                result.matrix, [each.instrument for each in kept]
            )
        if analytics:
            part["analytics"] = analytics
        return left_out

    def _candidate_risk(
        self, portfolio: _Portfolio, listing: Identity, config: RiskConfig
    ) -> HoldingRisk:
        """The row of a listing that is not held: it is added at a value of 0 to a
        second input, from which only its own row is read, so that it moves no
        portfolio figure (research R5)."""
        sources = self._sources
        held = portfolio.held
        benchmarks = sources.valuation.benchmarks()
        series = risk_series(
            portfolio.rebuilds,
            [*held, listing, *benchmarks.values()],
            sources.valuation,
            sources.history,
            sources.market,
            sources.calendars,
            config,
            sources.clock,
        )
        weights: dict[Identity, Decimal | None] = {
            identity: (
                holding.value_base.value
                if isinstance(holding.value_base, Amount)
                else None
            )
            for identity, holding in held.items()
        }
        weights[listing] = _ZERO
        data = RiskInput(
            on=portfolio.valuation.on,
            window=config.window,
            min_history=config.min_history,
            series={each: series[each] for each in weights},
            weights=weights,
            benchmarks={
                exchange: series[identity]
                for exchange, identity in benchmarks.items()
                if identity in series
            },
        )
        return holding_risk(data, listing)

    # Policy and trades

    def _check(
        self,
        portfolio: _Portfolio,
        part: Payload,
        listing: Identity,
        weight_pct: Decimal | None,
    ) -> None:
        if weight_pct is None:
            evaluation = evaluate_policy(portfolio.inputs)
            part.update(policy_part(evaluation, self._narrowing, listing.isin, None))
            return
        if portfolio.value is None:
            return
        settings = self._loaded.settings
        sources = self._sources
        simulated = simulate_purchase(
            settings,
            portfolio.inputs,
            listing,
            Amount(
                purchase_amount(portfolio.value, weight_pct),
                portfolio.valuation.base,
            ),
            candidate_reader=ValuationCandidateEvidenceReader(
                sources.valuation, settings, sources.calendars, sources.clock
            ),
        )
        part.update(
            policy_part(simulated.after, self._narrowing, listing.isin, listing)
        )

    def _side(
        self,
        evaluation: PolicyEvaluation,
        listing: Identity,
        name: str,
        weight: Decimal | Missing,
    ) -> Payload:
        """One side of a simulation: the policy results and the listing's weight."""
        found: Payload = {
            "results": policy_results(
                evaluation, self._narrowing, listing.isin, listing
            )
        }
        if not self._narrowing.weights:
            return found
        if isinstance(weight, Missing):
            found["unavailable"] = {name: weight.reason.value}
        else:
            found[name] = percent(weight)
        return found

    def _simulation(
        self,
        part: Payload,
        kind: str,
        listing: Identity,
        before: tuple[PolicyEvaluation, Decimal | Missing],
        after: tuple[PolicyEvaluation, Decimal | Missing],
    ) -> None:
        part["simulation"] = {
            "kind": kind,
            "before": self._side(before[0], listing, "before_weight_pct", before[1]),
            "after": self._side(after[0], listing, "after_weight_pct", after[1]),
        }

    def _effect(
        self,
        portfolio: _Portfolio,
        part: Payload,
        effect: TradeEffect | EffectFailed,
    ) -> None:
        if isinstance(effect, EffectFailed):
            part["analytics"] = {"failed": True}
            return
        top_n = self._loaded.settings.analytics.concentration.top_n
        part["analytics"] = effect_part(
            effect,
            top_n,
            self._narrowing,
            bool(portfolio.valuation.portfolio.coverage.stale),
        )

    def _purchase(
        self,
        portfolio: _Portfolio,
        part: Payload,
        listing: Identity,
        weight_pct: Decimal,
    ) -> None:
        total = portfolio.value
        if total is None:
            return
        amount = purchase_amount(total, weight_pct)
        simulated = simulate_purchase_with_effect(
            self._loaded,
            self._sources,
            listing,
            Amount(amount, portfolio.valuation.base),
        )
        holding = portfolio.held.get(listing)
        value: Decimal | Missing = _ZERO
        if holding is not None:
            value = (
                holding.value_base.value
                if isinstance(holding.value_base, Amount)
                else holding.value_base
            )
        before: Decimal | Missing = value
        after: Decimal | Missing = value
        if not isinstance(value, Missing):
            before = _ratio(value, total)
            after = _ratio(EXACT.add(value, amount), EXACT.add(total, amount))
        policy = simulated.policy
        self._simulation(
            part,
            policy.kind,
            listing,
            (policy.before, before),
            (policy.after, after),
        )
        self._effect(portfolio, part, simulated.effect)

    def _sale(
        self,
        portfolio: _Portfolio,
        payload: Payload,
        listing: Identity,
        weight_pct: Decimal,
    ) -> None:
        part: Payload = payload["portfolio"]
        total = portfolio.value
        if total is None:
            return  # `no_portfolio_value` is already said
        holding = portfolio.held[listing]
        value = holding.value_base
        if isinstance(value, Missing):
            # Without its value there is no weight to turn into a share
            part["unavailable"] = {"reason": value.reason.value}
            return
        weight = holding.weight
        if isinstance(weight, Missing):
            return
        share = _sale_share(total, value.value, weight, weight_pct)
        simulated = simulate_sale_with_effect(
            self._loaded, self._sources, listing, share
        )
        sold = EXACT.multiply(share, value.value)
        policy = simulated.policy
        self._simulation(
            part,
            "sale",
            listing,
            (policy.before, weight),
            (
                policy.after,
                _ratio(EXACT.subtract(value.value, sold), EXACT.subtract(total, sold)),
            ),
        )
        self._effect(portfolio, part, simulated.effect)
        journey: Payload = {"part_of_portfolio_pct": shown(weight_pct)}
        if self._narrowing.weights:
            journey["part_of_holding_pct"] = percent(share)
        payload["journeys"] = {"journey_c": journey}
