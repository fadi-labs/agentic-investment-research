"""Value the rebuilt positions in the base currency (spec 016, data-model.md).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
Prices, rates and their freshness come in as values, chosen and judged by the
application. Sums and products are exact (`EXACT`); each quotient rounds once, at 34
digits (`CONTEXT`), so the invariants of US6 hold by construction (research R2).

Nothing is stored. A valuation is a function of its input, so it can be repeated.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum
from typing import Any

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Coverage as Coverage,
)
from agentic_investment_research.domain.performance.figures import (
    Missing as Missing,
)
from agentic_investment_research.domain.performance.figures import (
    Money as Money,
)
from agentic_investment_research.domain.performance.figures import (
    Num as Num,
)
from agentic_investment_research.domain.performance.figures import (
    PriceUsed as PriceUsed,
)
from agentic_investment_research.domain.performance.figures import (
    RateUsed as RateUsed,
)
from agentic_investment_research.domain.performance.figures import (
    ValuationReason as ValuationReason,
)
from agentic_investment_research.domain.performance.figures import to_base
from agentic_investment_research.domain.performance.income import (
    IncomeFigure,
    IncomeInput,
    IncomeItem,
    IncomeLine,
    IncomeSummary,
    summarise_income,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    CashBalance,
    Figure,
    PositionState,
    Unavailable,
    identity_key,
)

_CENT = Decimal("0.01")  # not a setting: display rounds to two decimals (R13)


def round_money(value: Decimal) -> Decimal:
    """Half-even to two decimals. For display only. A value that rounds to nothing has
    no sign: `-0.00` is not shown."""
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN, context=EXACT)
    return rounded.copy_abs() if not rounded else rounded


def round_percent(value: Decimal) -> Decimal:
    """Half-even to two decimals. For display only. A value that rounds to nothing has
    no sign: `-0.00` is not shown."""
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN, context=EXACT)
    return rounded.copy_abs() if not rounded else rounded


_PLACES = 2  # not a setting: a weight shows two decimals of a percent
_BASIS = Decimal(10_000)  # not a setting: hundredths of a percent in a whole


def display_weights[K](
    weights: Sequence[tuple[K, Decimal]], key: Callable[[K], Any]
) -> dict[K, Decimal]:
    """Weights as percentages with two decimals that add up (REQ-009, research R13).

    The largest-remainder rule: each weight is cut to hundredths of a percent, and the
    hundredths still missing to reach the sum of the weights, rounded half-even to
    hundredths, go one each to the largest remainders, ties by `key`. The weights are
    never rounded one by one. Weights that sum to 1 read 100.00 in all.
    """
    scaled = [(k, EXACT.multiply(w, _BASIS)) for k, w in weights]
    floors = {k: int(s.to_integral_value(ROUND_FLOOR)) for k, s in scaled}
    target = int(_sum(s for _, s in scaled).to_integral_value(ROUND_HALF_EVEN))
    missing = max(0, min(target - sum(floors.values()), len(scaled)))
    by_remainder = sorted(
        scaled,
        key=lambda item: (-(item[1] - floors[item[0]]), key(item[0])),
    )
    for k, _ in by_remainder[:missing]:
        floors[k] += 1
    return {k: Decimal(floors[k]).scaleb(-_PLACES, context=EXACT) for k, _ in scaled}


# Inputs, built by the application


@dataclass(frozen=True)
class AccountPosition:
    """One account's rebuilt position at the end of the valuation date."""

    account_id: str
    state: PositionState


@dataclass(frozen=True)
class HoldingInput:
    """One instrument with a quantity above 0 over all accounts (REQ-001).

    `price` is `Missing(price_missing)` without a usable candidate. `rate` is None in
    the base currency, else `Missing(fx_rate_missing or currency_not_configured)`
    without one.
    """

    instrument: Identity
    reference: ReferenceFields
    positions: tuple[AccountPosition, ...]
    price: PriceUsed | Missing
    rate: RateUsed | Missing | None


@dataclass(frozen=True)
class CashInput:
    """The rebuilt cash of one account in one currency at the end of the date,
    converted by the application. `rate` is None in the base currency."""

    account_id: str
    balance: CashBalance
    base_value: Money
    rate: RateUsed | Missing | None


@dataclass(frozen=True)
class ValuationInput:
    on: date
    base: str
    top_n: int
    settings_hash: str
    holdings: tuple[HoldingInput, ...]
    cash: tuple[CashInput, ...] = ()
    income: IncomeInput = ()


# Results


@dataclass(frozen=True)
class AccountShare:
    """The account split of a holding (US4-AS6)."""

    account_id: str
    quantity: Decimal
    value_base: Money


@dataclass(frozen=True)
class HoldingValue:
    """One holding. Every figure is a number or `Missing`, never both."""

    instrument: Identity
    reference: ReferenceFields
    quantity: Decimal
    accounts: tuple[AccountShare, ...]
    price: PriceUsed | Missing
    rate: RateUsed | Missing | None
    value_trading: Money
    value_base: Money
    weight: Num
    cost_trading: Money
    cost_base: Money
    unrealised: Money
    unrealised_pct: Num  # in percent
    price_effect: Money
    currency_effect: Money
    stale: bool


@dataclass(frozen=True)
class PortfolioValue:
    value: Money
    coverage: Coverage


@dataclass(frozen=True)
class CashLine:
    """Outside the portfolio value, the weights, the exposure and the concentration. A
    negative balance is shown as it is."""

    account_id: str
    balance: Amount
    value_base: Money
    rate: RateUsed | Missing | None


@dataclass(frozen=True)
class ExposureGroup:
    key: str  # `unknown` when the field is unset
    weight: Decimal
    holdings: int
    instrument: Identity | None = None  # set for the dimension `instrument`
    listings: tuple[HoldingValue, ...] = ()
    coverage: Coverage = Coverage()
    value_base: Money = Missing(ValuationReason.NO_PORTFOLIO_VALUE)


@dataclass(frozen=True)
class ExposureGroupKey:
    """Stable economic grouping key; no-ISIN instruments stay singletons."""

    isin: str | None
    instrument: Identity | None = None


@dataclass(frozen=True)
class ListingExposure:
    """A listing-level valuation retained beneath its derived group."""

    holding: HoldingValue


@dataclass(frozen=True)
class InstrumentExposureGroup:
    key: ExposureGroupKey
    listings: tuple[ListingExposure, ...]
    value_base: Money
    weight: Num
    coverage: Coverage


def group_exposures(
    holdings: Sequence[HoldingValue],
) -> tuple[InstrumentExposureGroup, ...]:
    """Group available and unavailable listing values without merging holdings."""
    groups: dict[ExposureGroupKey, list[HoldingValue]] = {}
    for holding in holdings:
        key = ExposureGroupKey(
            holding.instrument.isin,
            holding.instrument if holding.instrument.isin is None else None,
        )
        groups.setdefault(key, []).append(holding)
    output: list[InstrumentExposureGroup] = []
    for key, members in groups.items():
        members.sort(key=lambda each: identity_key(each.instrument))
        available = [each for each in members if isinstance(each.value_base, Amount)]
        omitted = [each for each in members if isinstance(each.value_base, Missing)]
        value: Money
        weight: Num
        if available:
            first_value = available[0].value_base
            assert isinstance(first_value, Amount)
            value = Amount(
                _sum(
                    each.value_base.value
                    for each in available
                    if isinstance(each.value_base, Amount)
                ),
                first_value.currency,
            )
            weight = _sum(
                each.weight for each in available if isinstance(each.weight, Decimal)
            )
        else:
            value = members[0].value_base
            weight = (
                value
                if isinstance(value, Missing)
                else Missing(ValuationReason.NO_PORTFOLIO_VALUE)
            )
        output.append(
            InstrumentExposureGroup(
                key=key,
                listings=tuple(ListingExposure(each) for each in members),
                value_base=value,
                weight=weight,
                coverage=Coverage(
                    left_out=len(omitted), stale=sum(each.stale for each in available)
                ),
            )
        )
    return tuple(
        sorted(
            output,
            key=lambda group: (
                group.key.isin is None,
                group.key.isin or "",
                identity_key(group.key.instrument)
                if group.key.instrument
                else ("", "", ""),
            ),
        )
    )


@dataclass(frozen=True)
class Exposure:
    dimension: str  # instrument, currency, sector or geography
    groups: tuple[ExposureGroup, ...]
    coverage: Coverage


@dataclass(frozen=True)
class Concentration:
    n: int
    covered: int
    top_n_weight: Num
    top: tuple[Identity, ...]
    effective_holdings: Num
    coverage: Coverage


@dataclass(frozen=True)
class ReturnTotals:
    unrealised: Money
    cost_base: Money
    unrealised_pct: Num  # in percent
    unrealised_coverage: Coverage
    price_effect: Money
    currency_effect: Money
    effects_coverage: Coverage


class UnavailableFigure(StrEnum):
    VALUE = "value"
    VALUE_BASE = "value_base"
    COST = "cost"
    UNREALISED = "unrealised"
    EFFECTS = "effects"
    PERCENT = "percent"
    CASH = "cash"
    INCOME = "income"


@dataclass(frozen=True)
class UnavailableItem:
    """One unavailable figure, for the `To fix` list (REQ-006)."""

    instrument: Identity | None
    figure: UnavailableFigure
    missing: Missing
    currency: str | None = None
    on: date | None = None  # the trade date of an income amount


@dataclass(frozen=True)
class Valuation:
    on: date
    base: str
    settings_hash: str
    holdings: tuple[HoldingValue, ...]
    portfolio: PortfolioValue
    cash: tuple[CashLine, ...]
    returns: ReturnTotals
    exposure: tuple[Exposure, ...] | Missing
    concentration: Concentration | Missing
    concentration_n: int
    income: IncomeSummary
    unavailable: tuple[UnavailableItem, ...]
    stale_values: int


# The valuation (research R2, R11)

_ZERO = Decimal(0)
_HUNDRED = Decimal(100)  # not a setting: a percentage is 100 times a ratio
_PENDING = Missing(ValuationReason.NO_PORTFOLIO_VALUE)


def _sum(values: Iterable[Decimal]) -> Decimal:
    """A sum with no rounding."""
    total = _ZERO
    for value in values:
        total = EXACT.add(total, value)
    return total


def _stale(price: PriceUsed | Missing, rate: RateUsed | Missing | None) -> bool:
    return (isinstance(price, PriceUsed) and price.freshness is Freshness.STALE) or (
        isinstance(rate, RateUsed) and rate.freshness is Freshness.STALE
    )


def _value_trading(quantity: Decimal, price: PriceUsed | Missing) -> Money:
    if isinstance(price, Missing):
        return price
    return Amount(EXACT.multiply(quantity, price.close), price.currency)


def _summed_cost(figures: Sequence[Figure]) -> Money:
    """The costs of the accounts, summed when every account has one, in one currency
    (research R11). Otherwise the first unavailable reason in account order, or a mixed
    currency."""
    amounts: list[Amount] = []
    for figure in figures:
        if isinstance(figure, Unavailable):
            return Missing(ValuationReason.COST_UNAVAILABLE, figure.reason)
        amounts.append(figure)
    if len({a.currency for a in amounts}) > 1:
        return Missing(ValuationReason.MIXED_CURRENCY)
    return Amount(_sum(a.value for a in amounts), amounts[0].currency)


def _cost_in_base(cost: Money, base: str) -> Money:
    """The settlement cost, when it is in the base currency (REQ-012). A cost paid over
    many dates is never converted at one rate."""
    if isinstance(cost, Missing):
        return cost
    if cost.currency != base:
        return Missing(ValuationReason.COST_NOT_IN_BASE)
    return cost


def _unrealised(value_base: Money, cost_base: Money) -> Money:
    """Market value minus cost, exact. The value's reason comes first."""
    if isinstance(value_base, Missing):
        return value_base
    if isinstance(cost_base, Missing):
        return cost_base
    return Amount(
        EXACT.subtract(value_base.value, cost_base.value), value_base.currency
    )


def _percent(unrealised: Money, cost_base: Money) -> Num:
    """The return as a percentage of the cost: one quotient."""
    if isinstance(unrealised, Missing):
        return unrealised
    assert isinstance(cost_base, Amount)
    if cost_base.value == 0:
        return Missing(ValuationReason.COST_UNAVAILABLE)
    return CONTEXT.divide(EXACT.multiply(unrealised.value, _HUNDRED), cost_base.value)


def _effects(
    value_trading: Money,
    cost_trading: Money,
    cost_base: Money,
    unrealised: Money,
    base: str,
) -> tuple[Money, Money]:
    """The price effect and the currency effect (REQ-015, research R4).

    The purchase rate is the cost in the base currency over the cost in the trading
    currency. The price effect is (value - cost) in the trading currency times it, an
    exact product. The currency effect is the unrealised return less the price effect,
    an exact difference, so the two sum to the return exactly. Without an input both
    are unavailable with its reason.
    """
    if isinstance(unrealised, Missing):
        return unrealised, unrealised
    assert isinstance(value_trading, Amount) and isinstance(cost_base, Amount)
    if value_trading.currency == base:
        return unrealised, Amount(_ZERO, base)
    if isinstance(cost_trading, Missing):
        return cost_trading, cost_trading
    if cost_trading.currency != value_trading.currency:
        missing = Missing(ValuationReason.MIXED_CURRENCY)
        return missing, missing
    if cost_trading.value == 0:
        missing = Missing(ValuationReason.COST_UNAVAILABLE)
        return missing, missing
    purchase_rate = CONTEXT.divide(cost_base.value, cost_trading.value)
    price_effect = Amount(
        EXACT.multiply(
            EXACT.subtract(value_trading.value, cost_trading.value), purchase_rate
        ),
        base,
    )
    return price_effect, Amount(
        EXACT.subtract(unrealised.value, price_effect.value), base
    )


def _holding(item: HoldingInput, base: str) -> HoldingValue:
    # In account order, so that the result never depends on the order of the input
    positions = sorted(item.positions, key=lambda each: each.account_id)
    quantity = _sum(each.state.quantity for each in positions)
    value_trading = _value_trading(quantity, item.price)
    value_base = to_base(value_trading, item.rate, base)
    shares = tuple(
        AccountShare(
            each.account_id,
            each.state.quantity,
            to_base(_value_trading(each.state.quantity, item.price), item.rate, base),
        )
        for each in positions
    )
    cost_trading = _summed_cost([each.state.cost_trading for each in positions])
    cost_base = _cost_in_base(
        _summed_cost([each.state.cost_settlement for each in positions]), base
    )
    unrealised = _unrealised(value_base, cost_base)
    price_effect, currency_effect = _effects(
        value_trading, cost_trading, cost_base, unrealised, base
    )
    return HoldingValue(
        instrument=item.instrument,
        reference=item.reference,
        quantity=quantity,
        accounts=shares,
        price=item.price,
        rate=item.rate,
        value_trading=value_trading,
        value_base=value_base,
        weight=_PENDING,
        cost_trading=cost_trading,
        cost_base=cost_base,
        unrealised=unrealised,
        unrealised_pct=_percent(unrealised, cost_base),
        price_effect=price_effect,
        currency_effect=currency_effect,
        stale=_stale(item.price, item.rate),
    )


def _unavailable(
    holdings: Sequence[HoldingValue],
    cash: Sequence[CashLine],
    income: Sequence[IncomeItem],
    base: str,
) -> tuple[UnavailableItem, ...]:
    found: list[UnavailableItem] = []
    for each in holdings:
        # A figure that rests on one already listed, with the same reason, is not
        # listed again: a missing price also leaves the return and the effects out
        listed: set[Missing] = set()
        figures = (
            (
                UnavailableFigure.VALUE,
                each.value_trading,
                each.instrument.currency,
            ),
            (
                UnavailableFigure.VALUE_BASE,
                each.value_base,
                each.instrument.currency,
            ),
            (
                UnavailableFigure.COST,
                each.cost_base
                if isinstance(each.cost_base, Missing)
                else each.cost_trading,
                None,
            ),
            (UnavailableFigure.UNREALISED, each.unrealised, None),
            (UnavailableFigure.EFFECTS, each.price_effect, None),
            # A cost of 0 in the base currency leaves only the percentage out
            (UnavailableFigure.PERCENT, each.unrealised_pct, None),
        )
        for figure, value, currency in figures:
            if isinstance(value, Missing) and value not in listed:
                listed.add(value)
                found.append(UnavailableItem(each.instrument, figure, value, currency))
    for line in cash:
        if isinstance(line.value_base, Missing):
            found.append(
                UnavailableItem(
                    None,
                    UnavailableFigure.CASH,
                    line.value_base,
                    line.balance.currency,
                )
            )
    for item in income:
        converted = to_base(item.row.amount, item.rate, base)
        if isinstance(converted, Missing):
            currency = (
                item.row.amount.currency
                if isinstance(item.row.amount, Amount)
                else None
            )
            found.append(
                UnavailableItem(
                    item.row.instrument,
                    UnavailableFigure.INCOME,
                    converted,
                    currency,
                    item.row.trade_date,
                )
            )
    order = list(UnavailableFigure)
    reasons = list(ValuationReason)
    return tuple(
        sorted(
            found,
            key=lambda i: (
                identity_key(i.instrument) if i.instrument else ("", "", ""),
                order.index(i.figure),
                reasons.index(i.missing.reason),
                i.currency or "",
            ),
        )
    )


def value_portfolio(inputs: ValuationInput) -> Valuation:
    """Value the holdings in the base currency. Pure: the same input gives the same
    result, in any order of its holdings (US6-AS7)."""
    with localcontext(CONTEXT):
        return _value(inputs)


def _value(inputs: ValuationInput) -> Valuation:
    base = inputs.base
    holdings = tuple(
        sorted(
            (_holding(each, base) for each in inputs.holdings),
            key=lambda h: identity_key(h.instrument),
        )
    )
    valued = [h for h in holdings if isinstance(h.value_base, Amount)]
    total = _sum(h.value_base.value for h in valued if isinstance(h.value_base, Amount))
    # With holdings and none valued there is no total: unavailable with the first
    # reason, as the return totals do, never an amount of 0 (REQ-006)
    nothing_valued: Money = Amount(total, base)
    if holdings and not valued:
        nothing_valued = next(
            h.value_base for h in holdings if isinstance(h.value_base, Missing)
        )
    portfolio = PortfolioValue(
        value=nothing_valued,
        coverage=Coverage(
            left_out=len(holdings) - len(valued),
            stale=sum(h.stale for h in valued),
        ),
    )
    holdings = tuple(_weighted(h, total) for h in holdings)
    exposure: tuple[Exposure, ...] | Missing
    concentration: Concentration | Missing
    if total <= 0:
        exposure = concentration = Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    else:
        exposure = tuple(
            _exposure(holdings, dimension, portfolio.coverage)
            for dimension in _DIMENSIONS
        )
        weighted = [h for h in holdings if isinstance(h.weight, Decimal)]
        concentration = _concentration(
            weighted, total, inputs.top_n, portfolio.coverage
        )
    cash = tuple(
        sorted(
            (
                CashLine(
                    each.account_id,
                    Amount(each.balance.balance, each.balance.currency),
                    each.base_value,
                    each.rate,
                )
                for each in inputs.cash
            ),
            key=lambda c: (c.account_id, c.balance.currency),
        )
    )
    unavailable = _unavailable(holdings, cash, inputs.income, base)
    stale_cash = sum(
        isinstance(c.rate, RateUsed) and c.rate.freshness is Freshness.STALE
        for c in cash
    )
    return Valuation(
        on=inputs.on,
        base=base,
        settings_hash=inputs.settings_hash,
        holdings=holdings,
        portfolio=portfolio,
        cash=cash,
        returns=_totals(holdings, base),
        exposure=exposure,
        concentration=concentration,
        concentration_n=inputs.top_n,
        income=summarise_income(inputs.income, base),
        unavailable=unavailable,
        stale_values=sum(h.stale for h in holdings)
        + stale_cash
        + sum(
            isinstance(i.rate, RateUsed) and i.rate.freshness is Freshness.STALE
            for i in inputs.income
        ),
    )


def _totals(holdings: Sequence[HoldingValue], base: str) -> ReturnTotals:
    """The totals over the holdings that have the figure, with what they leave out."""
    have = [h for h in holdings if isinstance(h.unrealised, Amount)]
    left = Coverage(
        left_out=len(holdings) - len(have), stale=sum(h.stale for h in have)
    )
    unrealised: Money
    cost: Money
    pct: Num
    if holdings and not have:
        unrealised = cost = next(
            h.unrealised for h in holdings if isinstance(h.unrealised, Missing)
        )
        pct = unrealised
    else:
        unrealised = Amount(
            _sum(h.unrealised.value for h in have if isinstance(h.unrealised, Amount)),
            base,
        )
        cost = Amount(
            _sum(h.cost_base.value for h in have if isinstance(h.cost_base, Amount)),
            base,
        )
        pct = _percent(unrealised, cost)
    split = [h for h in holdings if isinstance(h.price_effect, Amount)]
    price_total: Money
    currency_total: Money
    if holdings and not split:
        price_total = currency_total = next(
            h.price_effect for h in holdings if isinstance(h.price_effect, Missing)
        )
    else:
        price_total = Amount(
            _sum(
                h.price_effect.value
                for h in split
                if isinstance(h.price_effect, Amount)
            ),
            base,
        )
        currency_total = Amount(
            _sum(
                h.currency_effect.value
                for h in split
                if isinstance(h.currency_effect, Amount)
            ),
            base,
        )
    return ReturnTotals(
        unrealised=unrealised,
        cost_base=cost,
        unrealised_pct=pct,
        unrealised_coverage=left,
        price_effect=price_total,
        currency_effect=currency_total,
        effects_coverage=Coverage(
            left_out=len(holdings) - len(split), stale=sum(h.stale for h in split)
        ),
    )


_UNKNOWN = "unknown"  # not a setting: the group of a holding without the field
_DIMENSIONS = ("instrument", "currency", "sector", "geography")


def _group_key(holding: HoldingValue, dimension: str) -> str:
    match dimension:
        case "instrument":
            return holding.instrument.isin
        case "currency":
            return holding.instrument.currency
        case "sector":
            return holding.reference.sector or _UNKNOWN
        case _:
            return holding.reference.country or _UNKNOWN


def _exposure(
    holdings: Sequence[HoldingValue], dimension: str, coverage: Coverage
) -> Exposure:
    """The exact sum of the weights of each group (research R12). Descending weight,
    then name, with `unknown` last."""
    groups: dict[tuple[str, Identity | None], list[HoldingValue]] = {}
    valued = [each for each in holdings if isinstance(each.weight, Decimal)]
    if dimension == "instrument":
        covered_keys = {
            (
                each.instrument.isin or _UNKNOWN,
                each.instrument if each.instrument.isin is None else None,
            )
            for each in valued
        }
        candidates = [
            each
            for each in holdings
            if (
                each.instrument.isin or _UNKNOWN,
                each.instrument if each.instrument.isin is None else None,
            )
            in covered_keys
        ]
    else:
        candidates = valued
    for each in candidates:
        if dimension == "instrument":
            identity = each.instrument if each.instrument.isin is None else None
            key = each.instrument.isin or _UNKNOWN
            groups.setdefault((key, identity), []).append(each)
        else:
            assert isinstance(each.weight, Decimal)
            groups.setdefault((_group_key(each, dimension), None), []).append(each)
    ordered = sorted(
        groups.items(),
        key=lambda pair: (
            pair[0][0] == _UNKNOWN,
            -_sum(h.weight for h in pair[1] if isinstance(h.weight, Decimal)),
            pair[0][0],
            identity_key(pair[0][1]) if pair[0][1] else ("", "", ""),
        ),
    )
    return Exposure(
        dimension=dimension,
        groups=tuple(
            _exposure_group(key, identity, weights, dimension)
            for (key, identity), weights in ordered
        ),
        coverage=coverage,
    )


def _exposure_group(
    key: str,
    identity: Identity | None,
    holdings: Sequence[HoldingValue],
    dimension: str,
) -> ExposureGroup:
    valued = [holding for holding in holdings if isinstance(holding.value_base, Amount)]
    if valued:
        first_value = valued[0].value_base
        assert isinstance(first_value, Amount)
        value_base: Money = Amount(
            _sum(
                holding.value_base.value
                for holding in valued
                if isinstance(holding.value_base, Amount)
            ),
            first_value.currency,
        )
    else:
        missing = next(
            (
                holding.value_base
                for holding in holdings
                if isinstance(holding.value_base, Missing)
            ),
            Missing(ValuationReason.NO_PORTFOLIO_VALUE),
        )
        assert isinstance(missing, Missing)
        value_base = missing
    return ExposureGroup(
        key=key,
        weight=_sum(
            holding.weight
            for holding in holdings
            if isinstance(holding.weight, Decimal)
        ),
        holdings=sum(isinstance(holding.weight, Decimal) for holding in holdings),
        instrument=(holdings[0].instrument if dimension == "instrument" else identity),
        listings=tuple(holdings),
        coverage=Coverage(
            left_out=sum(
                isinstance(holding.value_base, Missing) for holding in holdings
            ),
            stale=sum(holding.stale for holding in valued),
        ),
        value_base=value_base,
    )


def _concentration(
    valued: Sequence[HoldingValue], total: Decimal, n: int, coverage: Coverage
) -> Concentration:
    """The top-N weight and the effective number of holdings, each one quotient of exact
    values (research R12)."""
    groups = group_exposures(valued)
    values = _group_values(groups)
    return _concentration_values(values, total, n, coverage)


def concentration_of(
    values: Mapping[Identity, Decimal],
    n: int,
    coverage: Coverage | None = None,
) -> Concentration | Missing:
    """The top-N weight and the effective number of holdings of the values of each
    listing, with the listings of one ISIN counted as one holding."""
    shown = Coverage() if coverage is None else coverage
    groups: dict[ExposureGroupKey, tuple[Identity, Decimal]] = {}
    for identity in sorted(values, key=identity_key):
        key = ExposureGroupKey(
            identity.isin, identity if identity.isin is None else None
        )
        known = groups.get(key)
        groups[key] = (
            identity if known is None else known[0],
            EXACT.add(Decimal(0) if known is None else known[1], values[identity]),
        )
    total = _sum(value for _, value in groups.values())
    if not groups or total <= 0:
        return Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    return _concentration_values(
        [(identity, value) for identity, value in groups.values()], total, n, shown
    )


def concentration_after_trade(
    holdings: Sequence[HoldingValue],
    instrument: Identity,
    amount: Decimal,
    total: Decimal,
    n: int,
    coverage: Coverage,
) -> Concentration | Missing:
    """Recalculate concentration after a trade of a signed base-currency amount in one
    listing: a purchase adds, a sale takes away. A group that reaches 0 is dropped, and a
    portfolio value of 0 or less has no concentration (research R7)."""
    if total <= 0:
        return Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    groups = group_exposures(holdings)
    values = _group_values(groups)
    key = ExposureGroupKey(
        instrument.isin, instrument if instrument.isin is None else None
    )
    group = next((each for each in groups if each.key == key), None)
    if group is not None:
        if isinstance(group.value_base, Missing):
            return group.value_base
        representative = group.listings[0].holding.instrument
        index = next(
            index
            for index, (identity, _) in enumerate(values)
            if identity == representative
        )
        identity, value = values[index]
        changed = EXACT.add(value, amount)
        if changed > 0:
            values[index] = (identity, changed)
        else:
            # The whole position left
            values.pop(index)
    elif amount > 0:
        values.append((instrument, amount))
    if not values:
        return Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    return _concentration_values(values, total, n, coverage)


def _group_values(
    groups: Sequence[InstrumentExposureGroup],
) -> list[tuple[Identity, Decimal]]:
    return [
        (group.listings[0].holding.instrument, group.value_base.value)
        for group in groups
        if group.listings and isinstance(group.value_base, Amount)
    ]


def _concentration_values(
    values: Sequence[tuple[Identity, Decimal]],
    total: Decimal,
    n: int,
    coverage: Coverage,
) -> Concentration:
    ranked = sorted(values, key=lambda pair: (-pair[1], identity_key(pair[0])))
    top = ranked[: max(n, 0)]
    squares = _sum(EXACT.multiply(v, v) for _, v in values)
    return Concentration(
        n=n,
        covered=len(top),
        top_n_weight=CONTEXT.divide(_sum(v for _, v in top), total),
        top=tuple(i for i, _ in top),
        effective_holdings=CONTEXT.divide(EXACT.multiply(total, total), squares),
        coverage=coverage,
    )


def _weighted(holding: HoldingValue, total: Decimal) -> HoldingValue:
    """The weight: one quotient. A holding without a value has none, and when the
    portfolio value is 0 or less there are no weights (REQ-010)."""
    value = holding.value_base
    if isinstance(value, Missing):
        return replace(holding, weight=value)
    if total <= 0:
        return replace(holding, weight=Missing(ValuationReason.NO_PORTFOLIO_VALUE))
    return replace(holding, weight=CONTEXT.divide(value.value, total))


def _empty_line(base: str) -> IncomeLine:
    zero = IncomeFigure(Amount(_ZERO, base))
    return IncomeLine(None, zero, zero, zero, zero)
