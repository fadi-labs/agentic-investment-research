"""Domain results as the percentages of an assessor tool result (spec 036,
data-model.md, research R6, R8 and R9).

Pure functions: no I/O and no logging. Each takes what a service returned and writes only
percentages of portfolio, ratios, counts, dates, identities and codes: never an amount, a
quantity, a price or a count of days, and never the `note`, `to_fix`, `provenance` or
review basis of a policy result. A figure that `privacy.share_with_models` turns off is
left out here, and the allowlist refuses it if a function forgets. A figure that cannot
be worked out is left out and named with its reason, never estimated.
"""

from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.documents import escape_text
from agentic_investment_research.domain.performance.figures import Missing, PriceUsed
from agentic_investment_research.domain.performance.risk import (
    BenchmarkBeta,
    CorrelationMatrix,
    Figure,
    HoldingRisk,
    PortfolioRisk,
    RiskGap,
    TradeEffect,
    TradeSide,
    Window,
)
from agentic_investment_research.domain.performance.valuation import (
    HoldingValue,
    Valuation,
    group_exposures,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyResult,
    PolicyRule,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import EXACT

type Payload = dict[str, Any]

_CENT = Decimal("0.01")  # not a setting: a result shows two decimals
_HUNDRED = Decimal(100)  # not a setting: a percentage is 100 times a ratio
_UNKNOWN = "unknown"  # not a setting: a holding without a sector
# The valuation's dimension and the name the result has for it
_EXPOSURE = {
    "currency": "by_currency",
    "sector": "by_sector",
    "geography": "by_region",
}


def shown(value: Decimal) -> str:
    """Two decimals, half up (research R3): the form in which every percentage, beta
    and correlation is written, and against which a sale's weight is compared."""
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_UP, context=EXACT)
    return f"{rounded.copy_abs() if not rounded else rounded:f}"


def percent(ratio: Decimal) -> str:
    """A ratio such as 0.16 as the percentage `16.00`."""
    return shown(EXACT.multiply(ratio, _HUNDRED))


def _put(target: Payload, name: str, figure: Figure, *, ratio: bool = False) -> None:
    """The figure under its name, or its reason under `unavailable`: never both."""
    if isinstance(figure, RiskGap):
        target.setdefault("unavailable", {})[name] = figure.reason.value
    else:
        target[name] = percent(figure) if ratio else shown(figure)


# Policy results (REQ-005, REQ-007, R6, R8)


def policy_result(result: PolicyResult, on: date, narrowing: Narrowing) -> Payload:
    """Rule, status, reason code, value, limit and as-of date. The value of a cap is a
    weight and that of the review rule a drop, each with its own field."""
    identity = result.instrument
    found: Payload = {
        "rule": result.rule.value,
        "isin": None if identity is None else identity.isin,
        "exchange": None if identity is None else identity.mic,
        "status": result.status.value,
    }
    if result.rule is PolicyRule.REVIEW_DROP:
        name, share = "drop_pct", narrowing.unrealised_gain_pct
    else:
        name, share = "weight_pct", narrowing.weights
    if share and result.value is not None:
        found[name] = percent(result.value)
    if result.limit is not None:
        found["limit_pct"] = percent(result.limit)
    found["reason"] = result.reason
    found["stale"] = result.stale
    found["as_of"] = on.isoformat()
    return found


def policy_results(
    evaluation: PolicyEvaluation,
    narrowing: Narrowing,
    isin: str,
    listing: Identity | None,
) -> list[Payload]:
    """The results that concern the named instrument, and the portfolio-wide ones
    (contracts, "Which policy results"). A position cap covers every listing of an ISIN,
    whichever of them it is written for; a review is that of one listing, or of every
    listing of the ISIN when `listing` is None."""

    def concerns(result: PolicyResult) -> bool:
        if result.instrument is None:
            return True
        if result.instrument.isin != isin:
            return False
        if result.rule is PolicyRule.REVIEW_DROP and listing is not None:
            return result.instrument == listing
        return True

    return [
        policy_result(each, evaluation.on, narrowing)
        for each in evaluation.results
        if concerns(each)
    ]


def policy_part(
    evaluation: PolicyEvaluation,
    narrowing: Narrowing,
    isin: str,
    listing: Identity | None,
) -> Payload:
    return {
        "policy": {
            "results": policy_results(evaluation, narrowing, isin, listing),
        }
    }


# Exposure and holdings (REQ-002, REQ-007)


def _listing(
    holding: HoldingValue, sleeve: str | None, on: date, narrowing: Narrowing
) -> Payload:
    price = holding.price
    found: Payload = {
        "exchange": holding.instrument.mic,
        "currency": holding.instrument.currency,
        "held": True,
        "sleeve": sleeve,
        "as_of": (price.as_of if isinstance(price, PriceUsed) else on).isoformat(),
        "stale": holding.stale,
    }
    reason: str | None = None
    if isinstance(holding.weight, Missing):
        reason = holding.weight.reason.value
    elif narrowing.weights:
        found["weight_pct"] = percent(holding.weight)
    if isinstance(holding.unrealised_pct, Missing):
        reason = reason or holding.unrealised_pct.reason.value
    elif narrowing.unrealised_gain_pct:
        found["unrealised_gain_pct"] = shown(holding.unrealised_pct)
    found["reason"] = reason
    return found


def exposure_part(valuation: Valuation) -> Payload:
    """Exposure by currency, sector and region, as the valuation grouped it."""
    if isinstance(valuation.exposure, Missing):
        return {}
    return {
        _EXPOSURE[each.dimension]: [
            {
                "name": escape_text(group.key),
                "weight_pct": percent(group.weight),
                "stale": bool(group.coverage.stale),
            }
            for group in each.groups
        ]
        for each in valuation.exposure
        if each.dimension in _EXPOSURE
    }


def holdings_part(
    valuation: Valuation,
    names: dict[Identity, str],
    sleeves: dict[Identity, str | None],
    narrowing: Narrowing,
    limit: int,
) -> tuple[list[Payload], int]:
    """One row per ISIN with its listings, at most `limit` of the largest weights, and
    the number of rows left out. Largest first, or by ISIN and exchange with weights off,
    so that the order shows no size."""
    groups = sorted(
        group_exposures(valuation.holdings),
        key=lambda group: (
            isinstance(group.weight, Missing),
            Decimal(0) if isinstance(group.weight, Missing) else -group.weight,
            group.key.isin or "",
        ),
    )
    kept = groups[:limit]
    if not narrowing.weights:
        kept = sorted(kept, key=lambda group: group.key.isin or "")
    rows = []
    for group in kept:
        members = [each.holding for each in group.listings]
        first = members[0]
        name = names.get(first.instrument)
        sector = next(
            (each.reference.sector for each in members if each.reference.sector), None
        )
        row: Payload = {
            "isin": first.instrument.isin,
            "name": None if name is None else escape_text(name),
            "sector": _UNKNOWN if sector is None else escape_text(sector),
            "listings": [
                _listing(each, sleeves.get(each.instrument), valuation.on, narrowing)
                for each in members
            ],
        }
        if narrowing.weights and not isinstance(group.weight, Missing):
            row["weight_pct"] = percent(group.weight)
        rows.append(row)
    return rows, max(len(groups) - limit, 0)


# Risk (REQ-006, REQ-007)


def _window(window: Window | None) -> Payload | None:
    if window is None:
        return None
    return {
        "returns_used": window.returns_used,
        "window_asked": window.window_asked,
        "first": None if window.first is None else window.first.isoformat(),
        "last": None if window.last is None else window.last.isoformat(),
    }


def _beta(each: BenchmarkBeta) -> Payload:
    found: Payload = {"exchange": each.exchange, "window": _window(each.window)}
    _put(found, "beta", each.beta)
    return found


def concentration_part(valuation: Valuation, narrowing: Narrowing) -> Payload:
    """The top-N weight and the effective number of holdings of the valuation."""
    # Any stale value moves the total, so it marks these figures, held or cut
    found: Payload = {
        "top_n": valuation.concentration_n,
        "stale": bool(valuation.portfolio.coverage.stale),
    }
    concentration = valuation.concentration
    figures: list[tuple[str, Decimal | Missing, bool]]
    if isinstance(concentration, Missing):
        figures = [
            ("top_n_weight_pct", concentration, True),
            ("effective_holdings", concentration, False),
        ]
    else:
        figures = [
            ("top_n_weight_pct", concentration.top_n_weight, True),
            ("effective_holdings", concentration.effective_holdings, False),
        ]
    for name, figure, ratio in figures:
        if name == "top_n_weight_pct" and not narrowing.weights:
            continue
        if isinstance(figure, Missing):
            found.setdefault("unavailable", {})[name] = figure.reason.value
        else:
            found[name] = percent(figure) if ratio else shown(figure)
    return found


def add_portfolio_risk(
    target: Payload, risk: PortfolioRisk, narrowing: Narrowing
) -> None:
    """Volatility, maximum drawdown, beta per benchmark, the window and what the figures
    leave out. A mark that the target has from the valuation stays."""
    _put(target, "volatility_pct", risk.volatility)
    _put(target, "max_drawdown_pct", risk.max_drawdown)
    target["betas"] = [_beta(each) for each in risk.betas]
    if narrowing.weights:
        target["weight_left_out_pct"] = percent(risk.weight_left_out)
    target["left_out"] = [
        {
            "isin": each.instrument.isin,
            "exchange": each.instrument.mic,
            "reason": each.reason.value,
        }
        for each in risk.left_out
    ]
    target["window"] = _window(risk.window)
    target["stale"] = risk.stale or target.get("stale", False)


def holding_risk_row(holding: HoldingRisk) -> Payload:
    found: Payload = {
        "isin": holding.instrument.isin,
        "exchange": holding.instrument.mic,
        "window": _window(holding.window),
        "stale": holding.stale,
    }
    _put(found, "volatility_pct", holding.volatility)
    _put(found, "max_drawdown_pct", holding.max_drawdown)
    _put(found, "beta", holding.beta.beta)
    _put(found, "to_rest", holding.to_rest)
    return found


def correlation_rows(
    matrix: CorrelationMatrix, listings: Sequence[Identity]
) -> list[Payload]:
    """Each pair of the listings once, in their order."""
    rows = []
    for position, first in enumerate(listings):
        for second in listings[position + 1 :]:
            cell = matrix.cells[(first, second)]
            row: Payload = {
                "first": {"isin": first.isin, "exchange": first.mic},
                "second": {"isin": second.isin, "exchange": second.mic},
                "returns_used": cell.returns_used,
            }
            _put(row, "value", cell.figure)
            rows.append(row)
    return rows


# The effect of a trade


def _side(side: TradeSide, narrowing: Narrowing, stale_value: bool) -> Payload:
    # A stale value moves every weight, also that of a holding with no return series
    found: Payload = {"stale": side.stale or stale_value}
    _put(found, "volatility_pct", side.volatility)
    _put(found, "to_portfolio", side.to_portfolio)
    _put(found, "effective_holdings", side.effective_holdings)
    if narrowing.weights:
        _put(found, "top_n_weight_pct", side.top_n_weight, ratio=True)
        found["weight_left_out_pct"] = percent(side.weight_left_out)
    return found


def effect_part(
    effect: TradeEffect, top_n: int, narrowing: Narrowing, stale_value: bool
) -> Payload:
    """Both sides of a trade. `stale_value` is the mark of the portfolio value."""
    return {
        "top_n": top_n,
        "window": _window(effect.window),
        "before": _side(effect.before, narrowing, stale_value),
        "after": _side(effect.after, narrowing, stale_value),
    }
