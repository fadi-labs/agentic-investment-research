"""Value the rebuilt positions for `status` (spec 016).

The arithmetic is pure domain code. This module reads the stored prices, rates and
snapshot prices through a port, chooses and dates them, works out their freshness with
the spec 012 rule, and shapes what `status` prints. It reads only, never calls a provider
and logs nothing: the caller logs counts only (research R15).
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.application.market.market_data import (
    MarketCalendars,
    value_freshness,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import FxRate, PricePoint
from agentic_investment_research.domain.market.price_routing import HOLDINGS_EXPORT
from agentic_investment_research.domain.performance.conversion import (
    PriceCandidate,
    RateBook,
    RateQuote,
    choose_price,
)
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.income import (
    IncomeRow,
    income_rows,
    with_rates,
)
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    CashInput,
    HoldingInput,
    Valuation,
    ValuationInput,
    value_portfolio,
)
from agentic_investment_research.domain.policy.investment_policy import PolicyEvaluation
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import identity_key

_DAY_END = time.max  # not a setting: the last moment of a date


@dataclass(frozen=True)
class InstrumentInfo:
    """A stored instrument. `name` is for the terminal only."""

    id: int
    name: str | None
    mic: str | None
    reference: ReferenceFields
    sleeve: str | None = None


@dataclass(frozen=True)
class SnapshotPrice:
    """The last price of a linked holding row in an account's current snapshot."""

    instrument: Identity
    close: Decimal
    currency: str
    as_of: date
    imported_at: datetime


class ValuationReader(Protocol):
    """Reads what the valuation needs. Reads only, one query for each call (R17)."""

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        """Every stored instrument, with its reference fields."""
        ...

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        """Per instrument, the unadjusted points on the newest `as_of` on or before
        `on`, all of them on that date."""
        ...

    def snapshot_prices(self, broker: str) -> tuple[SnapshotPrice, ...]:
        """The last prices of the linked holding rows in the account's current
        snapshot."""
        ...

    def base_rates(self, base: str, on: date) -> tuple[FxRate, ...]:
        """Every stored rate with `base` on one side, dated on or before `on`."""
        ...


@dataclass(frozen=True)
class ValuationConfig:
    """What the valuation reads from the settings, as values."""

    base: str
    currencies: tuple[str, ...]
    fx_source: str
    fx_calendar: str
    calendars: Mapping[str, str]  # market to calendar name
    routing: Mapping[str, tuple[str, ...]]  # market or `fallback` to the price sources
    max_age: int
    top_n: int
    zone: ZoneInfo

    @classmethod
    def from_settings(cls, settings: Settings) -> "ValuationConfig":
        providers = settings.providers
        return cls(
            base=settings.portfolio.base_currency,
            currencies=tuple(settings.portfolio.currencies),
            fx_source=providers.fx,
            fx_calendar=providers.fx_calendar,
            calendars=dict(settings.markets.exchange_calendars),
            routing={
                market: tuple(names)
                for market, names in providers.prices.routing.items()
            },
            max_age=settings.policy.max_data_age_trading_days,
            top_n=settings.analytics.concentration.top_n,
            zone=ZoneInfo(settings.markets.timezone),
        )

    def primary(self, market: str | None) -> str:
        """The first price source of a market: its entry, else `fallback`. It only
        breaks a tie, so a newer price from a later source of the list still wins."""
        return self.routing.get(market or "", self.routing["fallback"])[0]


@dataclass(frozen=True)
class FixItem:
    """Something to fix, one per holding and reason (research R14). `detail` is the
    routed price source, the pair, the currency, or the rebuild's reason."""

    reason: ValuationReason
    instrument: Identity | None
    name: str | None  # for the terminal only
    detail: str | None
    # Income only: the oldest trade date without a rate (an income item is separate)
    income_since: date | None = None


# The detail of a cost_unavailable item whose cost is known to be 0: no rebuild reason
COST_IS_ZERO = "cost_is_zero"
COST_IS_ZERO_IN_BASE = "cost_is_zero_in_base"
COST_TRADING_IS_ZERO = "cost_trading_is_zero"
COST_SETTLEMENT_IS_ZERO = "cost_settlement_is_zero"


@dataclass(frozen=True)
class ValuationStatus:
    """What `status` prints of the valuation."""

    valuation: Valuation | None
    names: Mapping[Identity, str]  # terminal only
    labels: Mapping[str, str]  # account id to its label, terminal only
    to_fix: tuple[FixItem, ...]
    # The reconciliation's flagged count, None when no account was reconciled
    reconciliation_flagged: int | None
    empty: bool  # nothing to value: no position and no cash
    failed: bool = False
    policy: "PolicyStatus | None" = None
    policy_failed: bool = False  # valued, but the policy could not be checked

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line and the span: counts only (research R15)."""
        found = self.valuation
        return {
            "accounts": len(self.labels),
            "holdings": 0 if found is None else len(found.holdings),
            "unavailable": 0 if found is None else len(found.unavailable),
            "stale": 0 if found is None else found.stale_values,
        }


@dataclass(frozen=True)
class PolicyStatus:
    """Current policy evaluation attached to `status`, never stored."""

    evaluation: PolicyEvaluation
    names: Mapping[Identity, str]
    empty: bool


def _zero_cost(found: Valuation, instrument: Identity | None, base: str) -> str:
    """Which cost is known to be 0, from the holding's figures that are unavailable
    because of it: the effects need the trading cost, the percentage the settlement
    cost. In the base currency both costs are the same one, and only the percentage
    rests on it."""
    held = next((h for h in found.holdings if h.instrument == instrument), None)
    if held is None:
        return COST_IS_ZERO
    cost = ValuationReason.COST_UNAVAILABLE
    if (
        isinstance(held.value_trading, Amount)
        and held.value_trading.currency == base
        and held.unrealised_pct == Missing(cost)
    ):
        return COST_IS_ZERO_IN_BASE
    settlement = held.unrealised_pct == Missing(cost)
    trading = held.price_effect == Missing(cost) or (
        settlement
        and isinstance(held.cost_trading, Amount)
        and held.cost_trading.value == 0
    )
    if trading and not settlement:
        return COST_TRADING_IS_ZERO
    if settlement and not trading:
        return COST_SETTLEMENT_IS_ZERO
    return COST_IS_ZERO


def _fix_items(
    found: Valuation, names: Mapping[Identity, str], config: ValuationConfig
) -> tuple[FixItem, ...]:
    """One item per holding and reason, in `ValuationReason` order (research R14). An
    item without a holding (cash, income) is one per reason and currency."""
    # An income amount without a rate at its trade date is an item of its own, apart
    # from the holding's, naming the oldest date without a rate
    items: dict[tuple[ValuationReason, Identity | None, str, bool], FixItem] = {}
    for each in found.unavailable:
        reason = each.missing.reason
        if reason is ValuationReason.NO_PORTFOLIO_VALUE:
            continue
        detail: str | None = None
        match reason:
            case ValuationReason.PRICE_MISSING:
                detail = config.primary(
                    each.instrument.mic if each.instrument else None
                )
            case ValuationReason.FX_RATE_MISSING:
                detail = f"{each.currency}/{config.base}" if each.currency else None
            case ValuationReason.CURRENCY_NOT_CONFIGURED:
                detail = each.currency
            case ValuationReason.COST_UNAVAILABLE:
                detail = (
                    each.missing.detail.value
                    if each.missing.detail
                    else _zero_cost(found, each.instrument, config.base)
                )
            case _:
                pass
        income = reason is ValuationReason.FX_RATE_MISSING and each.on is not None
        key = (reason, each.instrument, each.currency or "", income)
        known = items.get(key)
        since = each.on if income else None
        if known is not None and known.income_since is not None and since is not None:
            since = min(known.income_since, since)
        items[key] = FixItem(
            reason,
            each.instrument,
            None if each.instrument is None else names.get(each.instrument),
            detail,
            since,
        )
    order = list(ValuationReason)
    return tuple(
        sorted(
            items.values(),
            key=lambda i: (
                i.income_since is not None,  # income items follow the holding items
                order.index(i.reason),
                (i.name or "").casefold(),
                identity_key(i.instrument) if i.instrument else ("", "", ""),
                i.detail or "",
            ),
        )
    )


def _end_of(day: date) -> datetime:
    return datetime.combine(day, _DAY_END, tzinfo=UTC)


def price_used(
    chosen: PriceCandidate | None,
    mic: str | None,
    calendars: MarketCalendars,
    config: ValuationConfig,
    now: datetime,
) -> PriceUsed | Missing:
    if chosen is None:
        return Missing(ValuationReason.PRICE_MISSING)
    calendar = config.calendars.get(mic) if mic else None
    return PriceUsed(
        close=chosen.close,
        currency=chosen.currency,
        as_of=chosen.as_of,
        source=chosen.source,
        freshness=value_freshness(
            calendars, calendar, chosen.as_of, now, config.max_age
        ),
    )


def rate_used(
    quote: RateQuote | Missing,
    calendars: MarketCalendars,
    config: ValuationConfig,
    until: datetime,
) -> RateUsed | Missing:
    if isinstance(quote, Missing):
        return quote
    return RateUsed(
        currency=quote.currency,
        as_of=quote.as_of,
        source=quote.source,
        direct=quote.direct,
        stored=quote.stored,
        freshness=value_freshness(
            calendars, config.fx_calendar, quote.as_of, until, config.max_age
        ),
    )


def price_candidates(
    instrument_id: int | None,
    stored: Mapping[int, tuple[PricePoint, ...]],
    snapshots: Sequence[SnapshotPrice],
) -> list[PriceCandidate]:
    found = [
        PriceCandidate(p.as_of, p.close, p.currency, p.source, p.retrieved_at)
        for p in (stored.get(instrument_id, ()) if instrument_id is not None else ())
        if not p.adjusted
    ]
    found.extend(
        PriceCandidate(s.as_of, s.close, s.currency, HOLDINGS_EXPORT, s.imported_at)
        for s in snapshots
    )
    return found


def valuation_status(
    rebuilds: Sequence[AccountRebuild],
    reader: ValuationReader,
    calendars: MarketCalendars,
    config: ValuationConfig,
    clock: Clock,
    flagged: int | None,
    settings_hash: str,
) -> ValuationStatus:
    """Value the shared rebuilds at the end of today in `markets.timezone`. Reads only,
    and never calls a provider.

    The price used is the newest stored or snapshot price, the rate is the newest stored
    base-currency rate, both on or before the date (research R5, R6). Freshness is
    judged here with the spec 012 rule and passed in as values (research R7).
    """
    now = clock.now()
    on = local_date(clock, config.zone)
    labels = {each.account.id: each.account.label for each in rebuilds}
    known = reader.instruments()
    names = {
        identity: info.name for identity, info in known.items() if info.name is not None
    }

    held: dict[Identity, list[AccountPosition]] = defaultdict(list)
    for each in rebuilds:
        for state in each.rebuilt.positions_on(on):
            held[state.instrument].append(AccountPosition(each.account.id, state))
    holders: dict[Identity, set[str]] = {
        identity: {position.account_id for position in positions}
        for identity, positions in held.items()
    }
    ids = sorted({known[i].id for i in held if i in known})
    stored = reader.stored_prices(ids, on) if ids else {}
    snapshots: dict[Identity, list[SnapshotPrice]] = defaultdict(list)
    for each in rebuilds:
        for found in reader.snapshot_prices(each.account.broker):
            if each.account.id in holders.get(found.instrument, set()):
                snapshots[found.instrument].append(found)
    book = RateBook.from_rates(
        config.base,
        config.currencies,
        config.fx_source,
        reader.base_rates(config.base, on),
    )

    holdings = []
    for identity in sorted(held, key=identity_key):
        info = known.get(identity)
        candidates = price_candidates(
            None if info is None else info.id, stored, snapshots.get(identity, [])
        )
        chosen = choose_price(
            candidates, on, identity.currency, config.primary(identity.mic)
        )
        rate: RateUsed | Missing | None = (
            None
            if identity.currency == config.base
            else rate_used(book.rate(identity.currency, on), calendars, config, now)
        )
        holdings.append(
            HoldingInput(
                instrument=identity,
                reference=ReferenceFields() if info is None else info.reference,
                positions=tuple(held[identity]),
                price=price_used(chosen, identity.mic, calendars, config, now),
                rate=rate,
            )
        )

    cash: list[CashInput] = []
    rows: list[IncomeRow] = []
    for each in rebuilds:
        for balance in each.rebuilt.cash_on(on):
            if balance.balance == 0:
                continue  # nothing held in that currency
            converted = book.to_base(Amount(balance.balance, balance.currency), on)
            if isinstance(converted, Missing):
                value: Amount | Missing = converted
                used: RateUsed | Missing | None = converted
            else:
                value = converted[0]
                used = (
                    None
                    if converted[1] is None
                    else rate_used(converted[1], calendars, config, now)
                )
            cash.append(CashInput(each.account.id, balance, value, used))
        rows.extend(income_rows(each.entries, each.rebuilt, on, each.account.id))
    income = with_rates(
        rows,
        book,
        lambda quote, at: value_freshness(
            calendars, config.fx_calendar, quote.as_of, _end_of(at), config.max_age
        ),
    )

    valuation = value_portfolio(
        ValuationInput(
            on=on,
            base=config.base,
            top_n=config.top_n,
            settings_hash=settings_hash,
            holdings=tuple(holdings),
            cash=tuple(cash),
            income=income,
        )
    )
    return ValuationStatus(
        valuation=valuation,
        names=names,
        labels=labels,
        to_fix=_fix_items(valuation, names, config),
        reconciliation_flagged=flagged,
        empty=not held and not cash,
    )
