"""The portfolio valuation section of `status`."""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from agentic_investment_research.application.positions import (
    NOT_TAX,
)
from agentic_investment_research.application.valuation import (
    COST_IS_ZERO,
    COST_IS_ZERO_IN_BASE,
    COST_SETTLEMENT_IS_ZERO,
    COST_TRADING_IS_ZERO,
    ValuationStatus,
)
from agentic_investment_research.application.valuation import (
    FixItem as ValuationFixItem,
)
from agentic_investment_research.domain.broker_export import Amount
from agentic_investment_research.domain.figures import (
    Coverage,
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.income import IncomeLine
from agentic_investment_research.domain.ledger import (
    identity_key,
)
from agentic_investment_research.domain.market_data import (
    Freshness,
)
from agentic_investment_research.domain.valuation import (
    HoldingValue,
    Valuation,
    display_weights,
)
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.output import say


def _price_text(price: PriceUsed | Missing) -> str:
    if isinstance(price, Missing):
        return f"price {fmt.gone(price)}"
    return (
        f"price {fmt.n(price.close)} {price.currency} "
        f"({fmt.text(price.source)}, {price.as_of.isoformat()}, {price.freshness.value})"
    )


def _rate_text(rate: RateUsed | Missing | None, base: str) -> str:
    if rate is None:
        return ""
    if isinstance(rate, Missing):
        return f"  rate {fmt.gone(rate)}"
    how = "" if rate.direct else f", stored as {base}/{rate.currency}"
    return (
        f"  rate {rate.stored:f} ({fmt.text(rate.source)}, {rate.as_of.isoformat()}, "
        f"{rate.freshness.value}{how})"
    )


def _exposure_incomplete(coverage: Coverage) -> str:
    return f"  incomplete: {coverage.left_out} left out" if coverage.left_out else ""


def _incomplete(coverage: Coverage) -> str:
    if not coverage.left_out:
        return ""
    return f"  incomplete: {fmt.plural(coverage.left_out, 'holding')} left out"


def _print_cash(found: Valuation, labels: Mapping[str, str]) -> None:
    if not found.cash:
        return
    say("  Cash (outside the portfolio value and the weights)")
    for line in found.cash:
        rate = ""
        if isinstance(line.rate, RateUsed):
            stale = "  stale" if line.rate.freshness is Freshness.STALE else ""
            rate = (
                f"  (rate {line.rate.stored:f}, {line.rate.as_of.isoformat()})" + stale
            )
        label = fmt.text(labels.get(line.account_id, line.account_id))
        say(
            f"    {label}  {line.balance.currency}  {fmt.n(line.balance.value)}  =  "
            f"{fmt.shown_money(line.value_base)}{rate}"
        )


def _print_holding(
    holding: HoldingValue,
    shown_weight: Decimal | None,
    found: Valuation,
    status: ValuationStatus,
) -> None:
    base = found.base
    name = fmt.holding_name(holding.instrument, status.names)
    say(
        f"    {name}  {fmt.figure(holding.quantity)}  {_price_text(holding.price)}"
        f"{_rate_text(holding.rate, base)}"
    )
    for share in holding.accounts if len(holding.accounts) > 1 else ():
        label = fmt.text(status.labels.get(share.account_id, share.account_id))
        say(
            f"      {label}  {fmt.figure(share.quantity)}  {fmt.shown_money(share.value_base)}"
        )
    in_base = holding.instrument.currency == base
    value = fmt.shown_money(holding.value_trading)
    if not in_base and isinstance(holding.value_trading, Amount):
        value += f" = {fmt.shown_money(holding.value_base)}"
    weight = (
        fmt.shown_number(holding.weight)
        if shown_weight is None
        else f"{shown_weight:f}%"
    )
    stale = "  stale" if holding.stale else ""
    say(f"      value {value}  weight {weight}{stale}")
    cost = fmt.shown_money(holding.cost_trading)
    if isinstance(holding.cost_trading, Amount) and not in_base:
        cost += f" = {fmt.shown_money(holding.cost_base)}"
    pct = (
        fmt.shown_number(holding.unrealised_pct, f"{fmt.pct(holding.unrealised_pct)}%")
        if isinstance(holding.unrealised_pct, Decimal)
        else fmt.gone(holding.unrealised_pct)
    )
    unrealised = (
        fmt.gone(holding.unrealised)
        if isinstance(holding.unrealised, Missing)
        else f"{fmt.shown_money(holding.unrealised)} ({pct})"
    )
    say(
        f"      cost {cost}  unrealised {unrealised}  "
        f"price effect {fmt.shown_money(holding.price_effect, code=False)}  "
        f"currency effect {fmt.shown_money(holding.currency_effect, code=False)}"
    )


def _print_totals(found: Valuation) -> None:
    totals = found.returns
    if isinstance(totals.unrealised, Missing):
        say(
            f"  Unrealised  {fmt.gone(totals.unrealised)}{fmt.left_out(totals.unrealised_coverage)}"
        )
        return
    pct = (
        fmt.gone(totals.unrealised_pct)
        if isinstance(totals.unrealised_pct, Missing)
        else f"{fmt.pct(totals.unrealised_pct)}%"
    )
    say(
        f"  Unrealised  {fmt.shown_money(totals.unrealised)} on cost "
        f"{fmt.shown_money(totals.cost_base)} ({pct}){fmt.left_out(totals.unrealised_coverage)}  "
        f"price effect {fmt.shown_money(totals.price_effect, code=False)}  "
        f"currency effect {fmt.shown_money(totals.currency_effect, code=False)}"
        f"{fmt.left_out(totals.effects_coverage)}"
    )


_EXPOSURE_ORDER = ("currency", "sector", "geography", "instrument")


_EXPOSURE_WIDTH = 24  # not a setting: the column where the groups begin


def _print_exposure(found: Valuation, status: ValuationStatus) -> None:
    for dimension in _EXPOSURE_ORDER:
        label = f"Exposure by {dimension}".ljust(_EXPOSURE_WIDTH)
        if isinstance(found.exposure, Missing):
            say(f"  {label}{fmt.gone(found.exposure)}")
            continue
        (each,) = [e for e in found.exposure if e.dimension == dimension]
        shown = display_weights(
            [((g.key, g.instrument), g.weight) for g in each.groups],
            key=lambda pair: (pair[0], identity_key(pair[1]) if pair[1] else ()),
        )
        listing_shown = display_weights(
            [
                (holding.instrument, holding.weight)
                for holding in found.holdings
                if isinstance(holding.weight, Decimal)
            ],
            key=identity_key,
        )
        groups = []
        listing_lines = []
        for group in each.groups:
            name = (
                fmt.holding_name(group.instrument, status.names)
                if group.instrument is not None
                else fmt.text(group.key)
            )
            exposure_value = (
                f" {fmt.shown_money(group.value_base)}"
                if dimension == "instrument"
                else ""
            )
            groups.append(
                f"{name}{exposure_value} {shown[(group.key, group.instrument)]:f}%"
            )
            if dimension == "instrument":
                if group.coverage.incomplete:
                    groups[-1] += f" (incomplete; {group.coverage.left_out} omitted)"
                for listing in group.listings:
                    weight = (
                        fmt.gone(listing.weight)
                        if isinstance(listing.weight, Missing)
                        else f"{listing_shown[listing.instrument]:f}%"
                    )
                    listing_lines.append(
                        f"    {fmt.holding_name(listing.instrument, status.names)} "
                        f"[{listing.instrument.isin} {listing.instrument.mic or 'unknown'} "
                        f"{listing.instrument.currency}]: "
                        f"{fmt.shown_money(listing.value_base)}  weight {weight}"
                    )
        say(f"  {label}{'  '.join(groups)}{_exposure_incomplete(each.coverage)}")
        for line in listing_lines:
            say(line)


def _print_concentration(found: Valuation, status: ValuationStatus) -> None:
    top = found.concentration
    if isinstance(top, Missing):
        say(f"  Concentration  {fmt.gone(top)}")
        return
    covers = (
        f" (covers {fmt.plural(top.covered, 'holding')})" if top.covered < top.n else ""
    )
    weight = (
        fmt.gone(top.top_n_weight)
        if isinstance(top.top_n_weight, Missing)
        else f"{fmt.pct(top.top_n_weight * 100)}%"
    )
    effective = (
        fmt.gone(top.effective_holdings)
        if isinstance(top.effective_holdings, Missing)
        else fmt.pct(top.effective_holdings)
    )
    say(
        f"  Concentration  top {top.n} weight {weight}{covers}  "
        f"effective holdings {effective}{_exposure_incomplete(top.coverage)}"
    )
    if not isinstance(found.exposure, Missing):
        (instrument,) = [
            exposure
            for exposure in found.exposure
            if exposure.dimension == "instrument"
        ]
        by_identity = {group.instrument: group for group in instrument.groups}
        selected = [
            by_identity[identity] for identity in top.top if identity in by_identity
        ]
        shown = display_weights(
            [((group.key, group.instrument), group.weight) for group in selected],
            key=lambda group_key: (
                group_key[0],
                identity_key(group_key[1]) if group_key[1] else (),
            ),
        )
        names = "  ".join(
            f"{fmt.holding_name(group.instrument, status.names)} "
            f"{shown[(group.key, group.instrument)]:f}%"
            for group in selected
            if group.instrument is not None
        )
        say(f"  Top holdings  {names}")


def _income_text(line: IncomeLine) -> str:
    return (
        f"realised {fmt.income_figure(line.realised)}  "
        f"dividends {fmt.income_figure(line.dividends)}  "
        f"tax withheld {fmt.income_figure(line.tax_withheld)}  "
        f"net dividends {fmt.shown_money(line.net_dividends, code=False)}  "
        f"trading fees {fmt.income_figure(line.trading_fees)}"
    )


def _income_stale(line: IncomeLine) -> str:
    """The rates that converted amounts of the line while stale (US7.4)."""
    return "".join(
        f"  stale (rate {fmt.text(each.currency)} {each.as_of.isoformat()})"
        for each in line.stale_rates
    )


def _print_income(found: Valuation, status: ValuationStatus) -> None:
    income = found.income
    fees = income.fee_rows
    has_fees = isinstance(fees.amount, Missing) or fees.amount.value != 0
    if not income.lines and not has_fees:
        return
    say("  Income since the first transaction")
    for line in income.lines:
        name = (
            "not linked to an instrument"
            if line.instrument is None
            else fmt.holding_name(line.instrument, status.names)
        )
        say(f"    {name}  {_income_text(line)}{_income_stale(line)}")
    say(
        f"    Total  {_income_text(income.totals)}  "
        f"fee rows {fmt.income_figure(fees)}{_income_stale(income.totals)}"
    )


_FIX_TEXT: dict[ValuationReason, str] = {
    ValuationReason.COST_NOT_IN_BASE: (
        "the cost was settled in a currency other than the base currency {base}, so "
        "its return cannot be worked out"
    ),
    ValuationReason.MIXED_CURRENCY: (
        "the accounts hold it at costs in different currencies"
    ),
}


def valuation_fix_lines(
    items: Sequence[ValuationFixItem], found: Valuation, status: ValuationStatus
) -> list[str]:
    lines: list[str] = []
    on, base = found.on.isoformat(), found.base
    lines.append("  To fix")
    for item in items:
        name = (
            "not linked to an instrument"
            if item.instrument is None
            else fmt.holding_name(item.instrument, status.names)
        )
        income = item.income_since is not None
        lines.append(f"    {name}  {'income ' if income else ''}{item.reason.value}")
        detail = fmt.text(item.detail or "")
        match item.reason:
            case ValuationReason.PRICE_MISSING:
                lines.append(
                    f"      no price on or before {on}: its market's price source is "
                    f"{detail}; `import` fetches prices"
                )
            case ValuationReason.FX_RATE_MISSING if item.income_since is not None:
                # `import` fetches only the latest rate, so it cannot fix a trade date
                lines.append(
                    f"      no {detail or 'currency'} rate on or before "
                    f"{item.income_since.isoformat()}, the oldest income date without "
                    "one; `import` fetches only the latest rate, so these amounts "
                    "stay left out of the income figures"
                )
            case ValuationReason.FX_RATE_MISSING:
                lines.append(
                    f"      no {detail or 'currency'} rate on or before {on}; `import` "
                    "fetches rates"
                )
            case ValuationReason.CURRENCY_NOT_CONFIGURED:
                lines.append(
                    f"      add {detail} to portfolio.currencies, then run `import`"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_IS_ZERO:
                # The cost is known and is 0: no rebuild reason, no purchase rate
                lines.append(
                    "      the cost is 0, so the purchase rate, the price and "
                    "currency effects and the unrealised percentage cannot be "
                    "worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_IS_ZERO_IN_BASE:
                lines.append(
                    "      the cost is 0, so the unrealised percentage cannot be "
                    "worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_TRADING_IS_ZERO:
                lines.append(
                    "      the trading cost is 0, so the purchase rate and the "
                    "price and currency effects cannot be worked out"
                )
            case ValuationReason.COST_UNAVAILABLE if detail == COST_SETTLEMENT_IS_ZERO:
                lines.append(
                    "      the settlement cost is 0, so the unrealised percentage "
                    "cannot be worked out"
                )
            case ValuationReason.COST_UNAVAILABLE:
                lines.append(f"      {detail}: see Positions and reconciliation")
            case _:
                lines.append(f"      {_FIX_TEXT[item.reason].format(base=base)}")
    return lines


def _print_holdings_part(found: Valuation, status: ValuationStatus) -> None:
    valued = len(found.holdings) - found.portfolio.coverage.left_out
    marks = _incomplete(found.portfolio.coverage)
    if found.portfolio.coverage.stale:
        marks += "  stale"
    say(
        f"  Portfolio value  {fmt.shown_money(found.portfolio.value)}  "
        f"({fmt.plural(valued, 'holding')}){marks}"
    )
    if status.reconciliation_flagged is not None:
        say(
            "  Values rest on the rebuilt positions; the reconciliation flags "
            f"{fmt.plural(status.reconciliation_flagged, 'holding')}"
        )
    _print_cash(found, status.labels)
    if found.holdings:
        shown = display_weights(
            [
                (h.instrument, h.weight)
                for h in found.holdings
                if isinstance(h.weight, Decimal)
            ],
            key=identity_key,
        )
        say("  Holdings")
        for holding in sorted(
            found.holdings,
            key=lambda h: (
                status.names.get(h.instrument, "").casefold(),
                identity_key(h.instrument),
            ),
        ):
            _print_holding(holding, shown.get(holding.instrument), found, status)
        _print_totals(found)
    _print_exposure(found, status)
    _print_concentration(found, status)


def print_valuation(status: ValuationStatus) -> None:
    found = status.valuation
    if found is None:
        say(f"Portfolio valuation ({NOT_TAX})")
    else:
        say(
            f"Portfolio valuation (base {found.base}, valued {found.on.isoformat()}; "
            f"{NOT_TAX})"
        )
    if status.failed:
        say("  Valuation could not be computed.")
        return
    if found is None:
        say("  nothing to value")
        return
    if status.empty:
        # Income outlives the positions: realised return, dividends and fees stay shown
        say("  nothing to value")
    else:
        _print_holdings_part(found, status)
    _print_income(found, status)
    if found.stale_values:
        count = found.stale_values
        verb = "is" if count == 1 else "are"
        noun = "value" if count == 1 else "values"
        say(f"  {count} {noun} {verb} stale")
    if status.to_fix:
        for line in valuation_fix_lines(status.to_fix, found, status):
            say(line)
