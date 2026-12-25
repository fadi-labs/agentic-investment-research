"""Helpers for the tests of the valuation (spec 016).

Every instrument, ISIN, quantity, price, rate and amount is made up. Expected values are
worked out by hand, never taken from what the code returns.
"""

import json
import random
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Any

from hypothesis import strategies as st

from agentic_investment_research.domain.market.market_data import Freshness, FxRate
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
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    CashInput,
    HoldingInput,
    ValuationInput,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import (
    CashBalance,
    LedgerEntry,
    NotAppliedReason,
    PositionState,
    Rebuild,
    Unavailable,
    rebuild,
)
from tests.paths import TESTS
from tests.support.ledger_helpers import config, entry
from tests.support.market_data_harness import make_isin

PORTFOLIO_P = TESTS / "fixtures/synthetic/valuation/portfolio-p.json"

# The invariants that pass through quotients are checked within this tolerance, far below
# any displayed digit. It is not a setting (research R3): a quotient at 34 digits is off
# by at most 5e-34 relative, and n weights or four conversions add up to far less.
TOLERANCE = Decimal("1e-30")  # not a setting

BASE = "DKK"
V = date(2026, 12, 11)  # the valuation date of portfolio P


def day(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def at(value: str | date, hour: int = 12) -> datetime:
    """A timezone-aware moment on a date."""
    return datetime.combine(day(value), time(hour), tzinfo=UTC)


def later(moment: datetime, hours: int) -> datetime:
    return moment + timedelta(hours=hours)


def fx(
    base: str,
    quote: str,
    on: str | date,
    rate: str,
    source: str = "frankfurter",
    retrieved: datetime | None = None,
) -> FxRate:
    """One stored rate: one `base` is worth `rate` of `quote`."""
    when = retrieved or at(on)
    return FxRate(
        base=base,
        quote=quote,
        as_of=day(on),
        rate=Decimal(rate),
        source=source,
        retrieved_at=when,
        published_at=when,
    )


def amount(text: str) -> Amount:
    """`"100 DKK"` as an amount."""
    value, currency = text.split()
    return Amount(Decimal(value), currency)


def load_portfolio_p() -> dict[str, Any]:
    return json.loads(PORTFOLIO_P.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def fraction(text: str) -> Decimal:
    """`"2100/12451"` at the working precision of 34 digits, rounded once."""
    top, bottom = text.split("/")
    return Context(prec=34, rounding=ROUND_HALF_EVEN).divide(
        Decimal(top), Decimal(bottom)
    )


# Portfolio P as a valuation input


@dataclass(frozen=True)
class PortfolioP:
    """The reference portfolio: identities, ledger, rebuild and rate book."""

    fixture: dict[str, Any]
    identities: dict[str, Identity]
    references: dict[str, ReferenceFields]
    entries: list[LedgerEntry]
    rebuilt: Rebuild
    book: RateBook

    @property
    def expected(self) -> dict[str, Any]:
        return self.fixture["expected"]  # type: ignore[no-any-return]

    def name_of(self, identity: Identity) -> str:
        return {v: k for k, v in self.identities.items()}[identity]


def price_used(
    close: str,
    currency: str,
    source: str = "eodhd",
    as_of: str | date = V,
    freshness: Freshness = Freshness.FRESH,
) -> PriceUsed:
    return PriceUsed(
        close=Decimal(close),
        currency=currency,
        as_of=day(as_of),
        source=source,
        freshness=freshness,
    )


def rate_used(quote: RateQuote, freshness: Freshness = Freshness.FRESH) -> RateUsed:
    return RateUsed(
        currency=quote.currency,
        as_of=quote.as_of,
        source=quote.source,
        direct=quote.direct,
        stored=quote.stored,
        freshness=freshness,
    )


def make_portfolio_p() -> PortfolioP:
    data = load_portfolio_p()
    identities: dict[str, Identity] = {}
    references: dict[str, ReferenceFields] = {}
    for name, each in data["instruments"].items():
        identities[name] = Identity(
            isin=each["isin"], mic=each["mic"], currency=each["currency"]
        )
        references[name] = ReferenceFields(
            type=each.get("type"),
            etf_kind=each.get("etf_kind"),
            sector=each.get("sector"),
            country=each.get("country"),
        )
    entries = [
        entry(
            row["type"],
            row["date"],
            row["key"],
            instrument=identities[row["instrument"]],
            quantity=row.get("quantity"),
            price=row.get("price"),
            fees=row.get("fees"),
            amount=row.get("amount", "0 DKK"),
            fx=row.get("fx"),
        )
        for row in data["ledger"]
    ]
    rates = [
        fx(r["base"], r["quote"], r["as_of"], r["rate"], r["source"])
        for r in data["rates"]
    ]
    return PortfolioP(
        fixture=data,
        identities=identities,
        references=references,
        entries=entries,
        rebuilt=rebuild(entries, config("average"), day(data["valuation_date"])),
        book=RateBook.from_rates(
            data["base"], {"USD", "EUR", "DKK"}, "frankfurter", rates
        ),
    )


def portfolio_p_input(
    p: PortfolioP | None = None, *, top_n: int = 2, account: str = "depot"
) -> ValuationInput:
    """Portfolio P valued on V, one account, everything fresh."""
    found = p or make_portfolio_p()
    on = day(found.fixture["valuation_date"])
    prices = {r["instrument"]: r for r in found.fixture["prices"]}
    holdings = []
    for state in found.rebuilt.positions_on(on):
        name = found.name_of(state.instrument)
        each = prices[name]
        currency = state.instrument.currency
        quote = None if currency == BASE else found.book.rate(currency, on)
        holdings.append(
            HoldingInput(
                instrument=state.instrument,
                reference=found.references[name],
                positions=(AccountPosition(account, state),),
                price=price_used(
                    each["close"], each["currency"], each["source"], each["as_of"]
                ),
                rate=None if quote is None else rate_used(quote),  # type: ignore[arg-type]
            )
        )
    return ValuationInput(
        on=on,
        base=BASE,
        top_n=top_n,
        settings_hash="0" * 64,
        holdings=tuple(holdings),
    )


def holding_of(found: ValuationInput, name: str, p: PortfolioP) -> HoldingInput:
    wanted = p.identities[name]
    return next(h for h in found.holdings if h.instrument == wanted)


def edited(
    found: ValuationInput, name: str, p: PortfolioP, **changes: Any
) -> ValuationInput:
    """The input with one holding changed."""
    wanted = p.identities[name]
    return replace(
        found,
        holdings=tuple(
            replace(h, **changes) if h.instrument == wanted else h
            for h in found.holdings
        ),
    )


def cash_input(
    account: str,
    currency: str,
    balance: str,
    base_value: Amount | Missing,
    rate: RateUsed | Missing | None = None,
) -> CashInput:
    return CashInput(
        account_id=account,
        balance=CashBalance(currency=currency, on=V, balance=Decimal(balance)),
        base_value=base_value,
        rate=rate,
    )


def exact(text: str) -> Decimal:
    return Decimal(text)


QUOTIENT = Context(prec=34, rounding=ROUND_HALF_EVEN)


def quotient(top: str | Decimal, bottom: str | Decimal) -> Decimal:
    """One quotient at 34 digits, the way a weight is worked out."""
    return QUOTIENT.divide(Decimal(top), Decimal(bottom))


def by_name(p: PortfolioP, mapping: Mapping[Identity, Any]) -> dict[str, Any]:
    return {p.name_of(k): v for k, v in mapping.items()}


# Generated portfolios (research R16)

ACCOUNT_IDS = ("a1", "a2", "a3")
FOREIGN = ("USD", "EUR", "SEK")
SOURCES = ("eodhd", "twelvedata", "holdings_export")
SECTORS = ("Technology", "Health", None)
COUNTRIES = ("DK", "US", None)


def _fresh(as_of: date, on: date) -> Freshness:
    """A made-up rule, the same for every run: older than two days is stale."""
    return Freshness.STALE if (on - as_of).days > 2 else Freshness.FRESH


@st.composite
def decimals(draw: st.DrawFn, low: str, high: str, places: int = 6) -> Decimal:
    """A decimal between `low` and `high` with at most `places` decimals."""
    scale = 10**places
    lowest = int(Decimal(low) * scale)
    highest = int(Decimal(high) * scale)
    return Decimal(draw(st.integers(lowest, highest))).scaleb(-places)


@dataclass(frozen=True)
class HoldingSpec:
    identity: Identity
    reference: ReferenceFields
    positions: tuple[AccountPosition, ...]
    candidates: tuple[PriceCandidate, ...]


@dataclass(frozen=True)
class Scenario:
    """Generated stored rows. `build` chooses prices and rates the way the application
    does, so that duplicates on one date reach the same rules."""

    on: date
    top_n: int
    foreign: tuple[str, ...]
    rates: tuple[FxRate, ...]
    holdings: tuple[HoldingSpec, ...]

    def build(self, seed: int | None = None) -> ValuationInput:
        """The valuation input. With a seed, every list is shuffled first."""
        rng = random.Random(seed)

        def mixed[T](items: tuple[T, ...]) -> list[T]:
            found = list(items)
            if seed is not None:
                rng.shuffle(found)
            return found

        book = RateBook.from_rates(
            BASE, {BASE, *self.foreign}, "frankfurter", mixed(self.rates)
        )
        holdings = []
        for spec in mixed(self.holdings):
            currency = spec.identity.currency
            chosen = choose_price(mixed(spec.candidates), self.on, currency, "eodhd")
            price: PriceUsed | Missing = (
                Missing(ValuationReason.PRICE_MISSING)
                if chosen is None
                else PriceUsed(
                    chosen.close,
                    chosen.currency,
                    chosen.as_of,
                    chosen.source,
                    _fresh(chosen.as_of, self.on),
                )
            )
            rate: RateUsed | Missing | None = None
            if currency != BASE:
                quote = book.rate(currency, self.on)
                rate = (
                    quote
                    if isinstance(quote, Missing)
                    else rate_used(quote, _fresh(quote.as_of, self.on))
                )
            holdings.append(
                HoldingInput(
                    instrument=spec.identity,
                    reference=spec.reference,
                    positions=tuple(mixed(spec.positions)),
                    price=price,
                    rate=rate,
                )
            )
        return ValuationInput(
            on=self.on,
            base=BASE,
            top_n=self.top_n,
            settings_hash="0" * 64,
            holdings=tuple(holdings),
        )


@st.composite
def fx_rows(draw: st.DrawFn, foreign: tuple[str, ...], on: date) -> tuple[FxRate, ...]:
    rows: list[FxRate] = []
    for currency in foreign:
        for _ in range(draw(st.integers(0, 3))):  # 0: the rate is missing
            when = on - timedelta(days=draw(st.integers(-1, 5)))  # -1: after `on`
            value = draw(decimals("0.01", "100", 6))
            inverted = draw(st.booleans())
            rows.append(
                fx(
                    BASE if inverted else currency,
                    currency if inverted else BASE,
                    when,
                    str(value),
                    draw(st.sampled_from(["frankfurter", "other"])),
                    at(when, draw(st.integers(0, 23))),
                )
            )
    return tuple(rows)


@st.composite
def scenarios(draw: st.DrawFn, max_holdings: int = 30) -> Scenario:
    on = V
    foreign = tuple(draw(st.lists(st.sampled_from(FOREIGN), unique=True, max_size=3)))
    rates = draw(fx_rows(foreign, on))
    accounts = ACCOUNT_IDS[: draw(st.integers(1, 3))]
    held: list[HoldingSpec] = []
    for number in range(draw(st.integers(1, max_holdings))):
        currency = draw(st.sampled_from([BASE, *foreign]))
        identity = Identity(
            isin=make_isin(f"DK{number:09d}"), mic="XCSE", currency=currency
        )
        price0 = draw(decimals("0.01", "1000", 6))
        reference = ReferenceFields(
            sector=draw(st.sampled_from(SECTORS)),
            country=draw(st.sampled_from(COUNTRIES)),
        )
        purchase_rate = (
            Decimal(1) if currency == BASE else draw(decimals("0.01", "100", 4))
        )
        positions = []
        for account in draw(
            st.lists(st.sampled_from(accounts), unique=True, min_size=1)
        ):
            quantity = draw(decimals("0.000001", "1000", 6))
            factor = draw(decimals("0.5", "2", 2))
            cost_trading = (quantity * price0 * factor).quantize(Decimal("0.000001"))
            cost_trading = max(cost_trading, Decimal("0.000001"))
            unknown = draw(st.integers(0, 9)) == 0
            positions.append(
                AccountPosition(
                    account,
                    PositionState(
                        instrument=identity,
                        on=on,
                        quantity=quantity,
                        cost_trading=(
                            Unavailable(NotAppliedReason.COST_UNKNOWN)
                            if unknown
                            else Amount(cost_trading, currency)
                        ),
                        cost_settlement=(
                            Unavailable(NotAppliedReason.COST_UNKNOWN)
                            if unknown
                            else Amount(
                                (cost_trading * purchase_rate).quantize(
                                    Decimal("0.000001")
                                ),
                                BASE,
                            )
                        ),
                        average_cost_trading=Amount(cost_trading, currency),
                    ),
                )
            )
        candidates = []
        for _ in range(draw(st.integers(0, 3))):  # 0: the price is missing
            when = on - timedelta(days=draw(st.integers(-1, 4)))
            candidates.append(
                PriceCandidate(
                    as_of=when,
                    close=(price0 * draw(decimals("0.5", "2", 2))).quantize(
                        Decimal("0.000001")
                    )
                    or Decimal("0.000001"),
                    currency=draw(st.sampled_from([currency, currency, "XXX"])),
                    source=draw(st.sampled_from(SOURCES)),
                    retrieved_at=at(when, draw(st.integers(0, 23))),
                )
            )
        held.append(
            HoldingSpec(identity, reference, tuple(positions), tuple(candidates))
        )
    return Scenario(on, draw(st.integers(1, 6)), foreign, rates, tuple(held))
