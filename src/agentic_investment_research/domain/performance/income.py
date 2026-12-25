"""Realised return, dividends, tax withheld and fees, in the base currency (spec 016).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
The rows come from one account's ledger and its rebuild, the rates from the application
(research R9, R10). Costs are positive amounts. A dividend is signed, so that a reversal
nets to 0.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.conversion import (
    RateBook,
    RateQuote,
)
from agentic_investment_research.domain.performance.figures import (
    Coverage,
    Missing,
    Money,
    RateUsed,
    ValuationReason,
    to_base,
)
from agentic_investment_research.domain.portfolio.broker_export import (
    Amount,
    TransactionType,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    EXACT,
    LedgerEntry,
    Rebuild,
    Unavailable,
    identity_key,
)


class IncomeKind(StrEnum):
    REALISED = "realised"
    DIVIDEND = "dividend"
    TAX_WITHHELD = "tax_withheld"
    TRADING_FEE = "trading_fee"
    FEE_ROW = "fee_row"


@dataclass(frozen=True)
class IncomeRow:
    """One amount, in the currency of its row, with the signs already turned: costs are
    positive. `instrument` is None for a row with no instrument link."""

    account_id: str
    kind: IncomeKind
    instrument: Identity | None
    trade_date: date
    amount: Amount | Missing


@dataclass(frozen=True)
class IncomeItem:
    """A row with the rate that converts it, chosen at its trade date by the
    application. `rate` is None when the row is in the base currency."""

    row: IncomeRow
    rate: RateUsed | Missing | None = None


type IncomeInput = tuple[IncomeItem, ...]


@dataclass(frozen=True)
class IncomeFigure:
    """A sum in the base currency, with what it leaves out. It is `Missing` only when
    every amount it was made of is unavailable."""

    amount: Money
    coverage: Coverage = Coverage()


@dataclass(frozen=True)
class StaleRate:
    """The oldest stale rate that converted amounts of one currency in a line."""

    currency: str
    as_of: date


@dataclass(frozen=True)
class IncomeLine:
    """One instrument, closed positions included. `instrument` None is the line
    `not linked to an instrument`, and also the total. `stale_rates` names, per
    currency in order, the oldest stale rate that converted an amount of the line."""

    instrument: Identity | None
    realised: IncomeFigure
    dividends: IncomeFigure
    tax_withheld: IncomeFigure
    trading_fees: IncomeFigure
    stale_rates: tuple[StaleRate, ...] = ()

    @property
    def net_dividends(self) -> Money:
        """Gross dividends less the tax withheld on them (US3-AS4)."""
        gross, tax = self.dividends.amount, self.tax_withheld.amount
        if isinstance(gross, Missing):
            return gross
        if isinstance(tax, Missing):
            return tax
        return Amount(EXACT.subtract(gross.value, tax.value), gross.currency)


@dataclass(frozen=True)
class IncomeSummary:
    lines: tuple[IncomeLine, ...]
    fee_rows: IncomeFigure
    totals: IncomeLine


_ZERO = Decimal(0)
_KINDS = list(IncomeKind)


def _realised(figure: object) -> Amount | Missing:
    if isinstance(figure, Unavailable):
        return Missing(ValuationReason.COST_UNAVAILABLE, figure.reason)
    assert isinstance(figure, Amount)
    return figure


def _negated(amount: Amount) -> Amount:
    return Amount(EXACT.minus(amount.value), amount.currency)


def income_rows(
    entries: Iterable[LedgerEntry],
    rebuilt: Rebuild,
    on: date,
    account_id: str = "",
) -> tuple[IncomeRow, ...]:
    """The amounts of one account dated on or before `on` (research R9, R10):

    - each realised result, in the settlement currency;
    - each dividend, signed, so that a reversal nets to 0;
    - each tax withheld and each `fee` row, turned into a positive cost;
    - the fees of a `buy` or `sell` that the rebuild applied as a trade. A cancelled
      trade counts in cash only, so it adds no fee.

    Interest, deposits and withdrawals are not part of it.
    """
    rows: list[IncomeRow] = [
        IncomeRow(
            account_id,
            IncomeKind.REALISED,
            result.instrument,
            result.trade_date,
            _realised(result.result_settlement),
        )
        for result in rebuilt.realised
        if result.trade_date <= on
    ]
    for each in entries:
        row = each.row
        if row.trade_date > on:
            continue
        kind: IncomeKind
        amount: Amount
        match row.type:
            case TransactionType.DIVIDEND:
                kind, amount = IncomeKind.DIVIDEND, row.amount
            case TransactionType.TAX_WITHHELD:
                kind, amount = IncomeKind.TAX_WITHHELD, _negated(row.amount)
            case TransactionType.FEE:
                kind, amount = IncomeKind.FEE_ROW, _negated(row.amount)
            case TransactionType.BUY | TransactionType.SELL:
                if row.dedup_key in rebuilt.cash_only:
                    continue
                fee = row.fees if row.fees is not None else row.brokerage
                if fee is None:
                    continue
                kind, amount = IncomeKind.TRADING_FEE, fee
            case _:
                continue
        rows.append(
            IncomeRow(account_id, kind, each.instrument, row.trade_date, amount)
        )
    return tuple(
        sorted(
            rows,
            key=lambda r: (
                r.account_id,
                _KINDS.index(r.kind),
                identity_key(r.instrument) if r.instrument else ("~", "", ""),
                r.trade_date,
                r.amount.currency if isinstance(r.amount, Amount) else "",
                r.amount.value if isinstance(r.amount, Amount) else _ZERO,
            ),
        )
    )


def with_rates(
    rows: Iterable[IncomeRow],
    book: RateBook,
    judge: Callable[[RateQuote, date], Freshness],
) -> IncomeInput:
    """Give each row the rate of its trade date. `judge` works out the freshness of the
    rate at that date (research R7). A row in the base currency has no rate."""
    items = []
    for row in rows:
        rate: RateUsed | Missing | None = None
        if isinstance(row.amount, Amount) and row.amount.currency != book.base:
            quote = book.rate(row.amount.currency, row.trade_date)
            rate = (
                quote
                if isinstance(quote, Missing)
                else RateUsed(
                    currency=quote.currency,
                    as_of=quote.as_of,
                    source=quote.source,
                    direct=quote.direct,
                    stored=quote.stored,
                    freshness=judge(quote, row.trade_date),
                )
            )
        items.append(IncomeItem(row, rate))
    return tuple(items)


def _figure(items: Sequence[IncomeItem], base: str) -> IncomeFigure:
    total = _ZERO
    left = stale = 0
    first: Missing | None = None
    for item in items:
        converted = to_base(item.row.amount, item.rate, base)
        if isinstance(converted, Missing):
            left += 1
            first = first or converted
            continue
        total = EXACT.add(total, converted.value)
        stale += isinstance(item.rate, RateUsed) and (
            item.rate.freshness is Freshness.STALE
        )
    coverage = Coverage(left_out=left, stale=stale)
    if first is not None and left == len(items):
        return IncomeFigure(first, coverage)
    return IncomeFigure(Amount(total, base), coverage)


def _stale_rates(items: Iterable[IncomeItem], base: str) -> tuple[StaleRate, ...]:
    """The oldest stale rate per currency, among the amounts that were converted."""
    oldest: dict[str, date] = {}
    for item in items:
        rate = item.rate
        if (
            isinstance(rate, RateUsed)
            and rate.freshness is Freshness.STALE
            and not isinstance(to_base(item.row.amount, rate, base), Missing)
        ):
            oldest[rate.currency] = min(
                rate.as_of, oldest.get(rate.currency, rate.as_of)
            )
    return tuple(StaleRate(c, d) for c, d in sorted(oldest.items()))


def _line(
    items: Sequence[IncomeItem], base: str, instrument: Identity | None
) -> IncomeLine:
    def of(kind: IncomeKind) -> IncomeFigure:
        return _figure([i for i in items if i.row.kind is kind], base)

    return IncomeLine(
        instrument,
        realised=of(IncomeKind.REALISED),
        dividends=of(IncomeKind.DIVIDEND),
        tax_withheld=of(IncomeKind.TAX_WITHHELD),
        trading_fees=of(IncomeKind.TRADING_FEE),
        stale_rates=_stale_rates(items, base),
    )


def summarise_income(items: Iterable[IncomeItem], base: str) -> IncomeSummary:
    """The amounts per instrument and in total, in the base currency. An amount with no
    rate is left out and counted (US3-AS6). A figure of nothing but such amounts is
    unavailable, never 0."""
    every = list(items)
    linked = [i for i in every if i.row.kind is not IncomeKind.FEE_ROW]
    by_instrument: dict[Identity | None, list[IncomeItem]] = {}
    for item in linked:
        by_instrument.setdefault(item.row.instrument, []).append(item)
    lines = tuple(
        _line(group, base, instrument)
        for instrument, group in sorted(
            by_instrument.items(),
            key=lambda pair: (
                (1, ("", "", "")) if pair[0] is None else (0, identity_key(pair[0]))
            ),
        )
    )
    return IncomeSummary(
        lines=lines,
        fee_rows=_figure([i for i in every if i.row.kind is IncomeKind.FEE_ROW], base),
        # The total line also shows the fee rows, so their rates count in its mark
        totals=replace(
            _line(linked, base, None), stale_rates=_stale_rates(every, base)
        ),
    )
