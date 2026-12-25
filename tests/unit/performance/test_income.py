"""Realised return, dividends, tax withheld and fees (spec 016, T014).

Every instrument, quantity, price, rate and amount is made up. Expected values are the
spec's hand-calculated numbers (US3-AS2 to US3-AS7), never from what the code returns.
"""

from datetime import date
from decimal import Decimal

import pytest

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.conversion import (
    RateBook,
    RateQuote,
)
from agentic_investment_research.domain.performance.figures import (
    Coverage,
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.performance.income import (
    IncomeFigure,
    IncomeItem,
    IncomeKind,
    IncomeLine,
    IncomeSummary,
    StaleRate,
    income_rows,
    summarise_income,
    with_rates,
)
from agentic_investment_research.domain.performance.valuation import value_portfolio
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.ledger import (
    NotAppliedReason,
    rebuild,
)
from tests.support.ledger_helpers import (
    B,
    build,
    case_entries,
    config,
    entry,
    load_cases,
)
from tests.support.valuation_helpers import (
    BASE,
    PortfolioP,
    V,
    day,
    fx,
    make_portfolio_p,
    portfolio_p_input,
    rate_used,
)

DKK = "DKK"


@pytest.fixture
def p() -> PortfolioP:
    return make_portfolio_p()


def money(text: str, currency: str = DKK) -> Amount:
    return Amount(Decimal(text), currency)


def figure(value: str, left_out: int = 0, stale: int = 0) -> IncomeFigure:
    return IncomeFigure(money(value), Coverage(left_out, stale))


def summary_of(p: PortfolioP, on: date = V) -> IncomeSummary:
    rows = income_rows(p.entries, p.rebuilt, on)
    items = with_rates(rows, p.book, lambda quote, at: Freshness.FRESH)
    return summarise_income(items, BASE)


def line_of(found: IncomeSummary, p: PortfolioP, name: str) -> IncomeLine:
    wanted = p.identities[name]
    return next(line for line in found.lines if line.instrument == wanted)


def test_us3_as2_the_realised_return_per_instrument_and_in_total(p: PortfolioP) -> None:
    want = p.expected["us3_as2"]

    found = summary_of(p)

    assert line_of(found, p, "A").realised.amount == money(want["realised"]["A"])
    assert line_of(found, p, "B").realised.amount == money(want["realised"]["B"])
    assert found.totals.realised.amount == money(want["total"])


def test_us3_as3_the_trading_fees_per_instrument_and_in_total(p: PortfolioP) -> None:
    want = p.expected["us3_as3"]

    found = summary_of(p)

    assert line_of(found, p, "A").trading_fees.amount == money(
        want["trading_fees"]["A"]
    )
    assert line_of(found, p, "B").trading_fees.amount == money(
        want["trading_fees"]["B"]
    )
    assert found.totals.trading_fees.amount == money(want["total"])
    # E was bought with no fees, so it has no fee line at all
    assert {line.instrument for line in found.lines} == {
        p.identities["A"],
        p.identities["B"],
    }


def test_us3_as3_a_fee_row_is_on_its_own_line_and_not_in_the_trading_fees(
    p: PortfolioP,
) -> None:
    fee = entry("fee", "2026-04-01", "fee1", amount="-12.50 DKK")
    rows = income_rows([*p.entries, fee], rebuild([*p.entries, fee], config(), V), V)

    found = summarise_income(
        with_rates(rows, p.book, lambda q, at: Freshness.FRESH), BASE
    )

    assert found.fee_rows == figure("12.50")
    assert found.totals.trading_fees.amount == money("156")
    # The row has no instrument, and it is not a line of its own
    assert all(line.instrument is not None for line in found.lines)


def test_us3_as4_gross_dividends_tax_withheld_and_net(p: PortfolioP) -> None:
    want = p.expected["us3_as4"]

    found = summary_of(p)

    b = line_of(found, p, "B")
    assert b.dividends.amount == money(want["gross"])
    assert b.tax_withheld.amount == money(want["tax_withheld"])
    assert b.net_dividends == money(want["net"])
    assert found.totals.dividends.amount == money(want["gross"])
    assert found.totals.tax_withheld.amount == money(want["tax_withheld"])
    assert found.totals.net_dividends == money(want["net"])


def test_rows_dated_after_the_date_are_left_out(p: PortfolioP) -> None:
    found = summary_of(p, on=day("2026-02-01"))

    # Before the sales and the dividend: only the buys' fees
    assert found.totals.realised.amount == money("0")
    assert found.totals.dividends.amount == money("0")
    assert line_of(found, p, "A").trading_fees.amount == money("58")
    assert line_of(found, p, "B").trading_fees.amount == money("34")


def foreign_dividend(amount: str, on: str, book: RateBook) -> IncomeSummary:
    rows = income_rows(
        [entry("dividend", on, "d9", instrument=B, amount=amount)],
        build([entry("dividend", on, "d9", instrument=B, amount=amount)]),
        day("2026-12-11"),
    )
    return summarise_income(with_rates(rows, book, lambda q, at: Freshness.FRESH), BASE)


def test_us3_as6_a_foreign_dividend_uses_the_rate_of_its_trade_date() -> None:
    book = RateBook.from_rates(
        BASE,
        {"USD"},
        "frankfurter",
        [
            fx("USD", "DKK", "2026-03-10", "6.50"),
            fx("USD", "DKK", "2026-12-01", "7.00"),
        ],
    )

    found = foreign_dividend("30 USD", "2026-03-10", book)

    assert found.totals.dividends.amount == money("195")  # 30 x 6.50, not x 7.00


def test_us3_as6_without_a_rate_the_amount_is_unavailable_and_counted() -> None:
    book = RateBook.from_rates(
        BASE, {"USD"}, "frankfurter", [fx("USD", "DKK", "2026-12-01", "7.00")]
    )

    found = foreign_dividend("30 USD", "2026-03-10", book)

    missing = Missing(ValuationReason.FX_RATE_MISSING)
    # Every amount of the figure is unavailable, so it is not a 0
    assert found.totals.dividends == IncomeFigure(missing, Coverage(left_out=1))
    assert found.lines[0].dividends == IncomeFigure(missing, Coverage(left_out=1))


def test_us3_as6_a_total_leaves_out_what_it_cannot_convert_and_says_how_many() -> None:
    book = RateBook.from_rates(
        BASE, {"USD"}, "frankfurter", [fx("USD", "DKK", "2026-03-10", "6.50")]
    )
    entries = [
        entry("dividend", "2026-03-10", "d1", instrument=B, amount="30 USD"),
        entry(
            "dividend", "2026-03-01", "d2", instrument=B, amount="10 USD"
        ),  # no rate yet
        entry("dividend", "2026-03-11", "d3", instrument=B, amount="5 DKK"),
    ]

    rows = income_rows(entries, build(entries), day("2026-12-11"))
    found = summarise_income(
        with_rates(rows, book, lambda q, at: Freshness.FRESH), BASE
    )

    assert found.totals.dividends == IncomeFigure(money("200"), Coverage(left_out=1))


def test_the_freshness_of_a_trade_date_rate_is_judged_at_that_date() -> None:
    book = RateBook.from_rates(
        BASE, {"USD"}, "frankfurter", [fx("USD", "DKK", "2026-03-10", "6.50")]
    )
    asked: list[tuple[RateQuote, date]] = []

    def judge(quote: RateQuote, at: date) -> Freshness:
        asked.append((quote, at))
        return Freshness.STALE

    entries = [entry("dividend", "2026-03-12", "d1", instrument=B, amount="30 USD")]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    items = with_rates(rows, book, judge)
    found = summarise_income(items, BASE)

    assert [(q.currency, at) for q, at in asked] == [("USD", date(2026, 3, 12))]
    assert found.totals.dividends == IncomeFigure(money("195"), Coverage(stale=1))
    rate = items[0].rate
    assert rate is not None and not isinstance(rate, Missing)
    assert rate == rate_used(asked[0][0], Freshness.STALE)


def test_us3_as7_a_closed_position_keeps_its_realised_dividends_and_fees() -> None:
    entries = [
        entry("buy", "2026-01-05", "b1", instrument=B, quantity="10", price="50 USD",
              fees="29 DKK", amount="-3279 DKK", fx="6.5"),
        entry("dividend", "2026-02-01", "d1", instrument=B, amount="100 DKK"),
        entry("sell", "2026-03-01", "s1", instrument=B, quantity="-10", price="60 USD",
              fees="29 DKK", amount="3871 DKK", fx="6.5"),
    ]  # fmt: skip
    rebuilt = build(entries)
    book = RateBook.from_rates(BASE, {"USD"}, "frankfurter", [])
    items = with_rates(
        income_rows(entries, rebuilt, day("2026-12-11")),
        book,
        lambda q, at: Freshness.FRESH,
    )
    inputs = portfolio_p_input()
    from dataclasses import replace

    found = value_portfolio(replace(inputs, holdings=(), income=items))

    (line,) = found.income.lines
    assert line.instrument == B
    assert line.realised.amount == money("592")  # 3871 - 3279
    assert line.dividends.amount == money("100")
    assert line.trading_fees.amount == money("58")
    assert found.holdings == ()


def test_a_cancelled_buy_adds_no_trading_fee() -> None:
    entries = case_entries(load_cases()["us3_cancelled_buy"])
    rebuilt = build(entries)

    rows = income_rows(entries, rebuilt, day("2026-12-11"))

    assert [r for r in rows if r.kind is IncomeKind.TRADING_FEE] == []


def test_an_unpaired_cancellation_adds_no_trading_fee() -> None:
    entries = [
        entry("buy", "2026-03-02", "o1", instrument=B, quantity="10", price="50 USD",
              fees="29 DKK", amount="-1029 DKK", cancelled_on="2026-03-03", pair_ref=("N1",)),
        entry("buy", "2026-03-04", "b2", instrument=B, quantity="1", price="50 USD",
              fees="7 DKK", amount="-100 DKK"),
    ]  # fmt: skip

    rows = income_rows(entries, build(entries), day("2026-12-11"))

    fees = [r.amount for r in rows if r.kind is IncomeKind.TRADING_FEE]
    assert fees == [money("7")]


def test_a_dividend_reversal_nets_to_zero() -> None:
    entries = case_entries(load_cases()["us3_dividend_reversal"])

    rows = income_rows(entries, build(entries), day("2026-12-11"))
    found = summarise_income(
        with_rates(
            rows,
            RateBook.from_rates(BASE, set(), "frankfurter", []),
            lambda q, at: Freshness.FRESH,
        ),
        BASE,
    )

    assert found.totals.dividends.amount == money("0")
    assert [r.amount for r in rows if r.kind is IncomeKind.DIVIDEND] == [
        money("50"),
        money("-50"),
    ]


def test_a_dividend_with_no_instrument_counts_in_the_total_on_its_own_line() -> None:
    entries = [entry("dividend", "2026-03-10", "d1", amount="40 DKK")]

    rows = income_rows(entries, build(entries), day("2026-12-11"))
    found = summarise_income(
        with_rates(
            rows,
            RateBook.from_rates(BASE, set(), "frankfurter", []),
            lambda q, at: Freshness.FRESH,
        ),
        BASE,
    )

    (line,) = found.lines
    assert line.instrument is None
    assert line.dividends.amount == money("40")
    assert found.totals.dividends.amount == money("40")


def test_interest_deposits_and_withdrawals_are_left_out() -> None:
    entries = [
        entry("interest", "2026-03-10", "i1", amount="3 DKK"),
        entry("deposit", "2026-03-10", "i2", amount="1000 DKK"),
        entry("withdrawal", "2026-03-10", "i3", amount="-500 DKK"),
    ]

    assert income_rows(entries, build(entries), day("2026-12-11")) == ()


def test_an_unavailable_realised_result_is_left_out_with_its_reason() -> None:
    # A sale of shares that were never bought has no cost: history_incomplete
    entries = [
        entry("sell", "2026-03-01", "s1", instrument=B, quantity="-4", price="60 USD",
              fees="0 DKK", amount="1560 DKK", fx="6.5"),
    ]  # fmt: skip
    rebuilt = build(entries)

    rows = income_rows(entries, rebuilt, day("2026-12-11"))

    realised = [r for r in rows if r.kind is IncomeKind.REALISED]
    assert len(realised) == 1
    amount = realised[0].amount
    assert isinstance(amount, Missing)
    assert amount.reason is ValuationReason.COST_UNAVAILABLE
    assert isinstance(amount.detail, NotAppliedReason)
    found = summarise_income([IncomeItem(r) for r in realised], BASE)
    assert found.totals.realised == IncomeFigure(amount, Coverage(left_out=1))


def test_the_lines_are_sorted_with_the_unlinked_line_last(p: PortfolioP) -> None:
    unlinked = entry("dividend", "2026-03-10", "dx", amount="1 DKK")
    entries = [*p.entries, unlinked]

    rows = income_rows(entries, rebuild(entries, config(), V), V)
    found = summarise_income(
        with_rates(rows, p.book, lambda q, at: Freshness.FRESH), BASE
    )

    isins = [line.instrument.isin if line.instrument else "~" for line in found.lines]
    assert isins == sorted(isins)
    assert isins[-1] == "~"


def test_an_income_amount_without_a_rate_is_listed_as_unavailable_and_stale_ones_counted() -> (
    None
):
    from dataclasses import replace

    from agentic_investment_research.domain.performance.valuation import (
        UnavailableFigure,
    )

    book = RateBook.from_rates(
        BASE, {"USD"}, "frankfurter", [fx("USD", "DKK", "2026-03-10", "6.50")]
    )
    entries = [
        entry("dividend", "2026-03-10", "d1", instrument=B, amount="30 USD"),
        entry("dividend", "2026-03-01", "d2", instrument=B, amount="10 USD"),
    ]
    rows = income_rows(entries, build(entries), day("2026-12-11"))
    items = with_rates(rows, book, lambda q, at: Freshness.STALE)

    found = value_portfolio(replace(portfolio_p_input(), holdings=(), income=items))

    missing = Missing(ValuationReason.FX_RATE_MISSING)
    assert [
        (u.instrument, u.figure, u.missing, u.currency) for u in found.unavailable
    ] == [(B, UnavailableFigure.INCOME, missing, "USD")]
    assert found.stale_values == 1  # the one that was converted, with a stale rate


# Stale trade-date rates are named on the line (US7-AS4, contract "Income")


def _judge_before(cut: str):  # type: ignore[no-untyped-def]
    """A made-up rule: a rate dated before `cut` is stale."""
    return lambda quote, at: (
        Freshness.STALE if quote.as_of < day(cut) else Freshness.FRESH
    )


def _stale_book() -> RateBook:
    return RateBook.from_rates(
        BASE,
        {"USD", "EUR"},
        "frankfurter",
        [
            fx("USD", "DKK", "2026-03-10", "6.50"),
            fx("USD", "DKK", "2026-03-20", "6.60"),
            fx("EUR", "DKK", "2026-03-05", "7.40"),
        ],
    )


def test_us7_as4_a_line_names_the_oldest_stale_rate_of_each_currency() -> None:
    entries = [
        entry("dividend", "2026-03-12", "d1", instrument=B, amount="30 USD"),  # 03-10
        entry("dividend", "2026-03-25", "d2", instrument=B, amount="10 USD"),  # 03-20
        entry("dividend", "2026-03-26", "d3", instrument=B, amount="5 EUR"),  # 03-05
    ]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, _stale_book(), _judge_before("2026-03-30")), BASE
    )

    want = (StaleRate("EUR", date(2026, 3, 5)), StaleRate("USD", date(2026, 3, 10)))
    assert found.lines[0].stale_rates == want
    assert found.totals.stale_rates == want


def test_us7_as4_only_a_stale_rate_is_named() -> None:
    entries = [
        entry("dividend", "2026-03-12", "d1", instrument=B, amount="30 USD"),  # 03-10
        entry("dividend", "2026-03-25", "d2", instrument=B, amount="10 USD"),  # 03-20
    ]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, _stale_book(), _judge_before("2026-03-15")), BASE
    )

    # The 03-20 rate is fresh, so the oldest stale one is the 03-10 rate
    assert found.lines[0].stale_rates == (StaleRate("USD", date(2026, 3, 10)),)
    assert found.lines[0].dividends.coverage == Coverage(stale=1)


def test_us7_as4_a_line_with_fresh_rates_or_base_amounts_names_none() -> None:
    entries = [
        entry("dividend", "2026-03-12", "d1", instrument=B, amount="30 USD"),
        entry("dividend", "2026-03-12", "d2", instrument=B, amount="5 DKK"),
    ]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, _stale_book(), lambda q, at: Freshness.FRESH), BASE
    )

    assert found.lines[0].stale_rates == ()
    assert found.totals.stale_rates == ()


def test_us7_as4_an_amount_without_a_rate_names_no_stale_rate() -> None:
    entries = [entry("dividend", "2026-03-01", "d1", instrument=B, amount="30 USD")]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, _stale_book(), lambda q, at: Freshness.STALE), BASE
    )

    assert found.lines[0].stale_rates == ()  # no rate, so nothing converted


def test_us7_as4_a_stale_fee_row_marks_the_total_only() -> None:
    entries = [entry("fee", "2026-03-12", "f1", amount="-5 USD")]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, _stale_book(), _judge_before("2026-03-30")), BASE
    )

    assert found.lines == ()
    assert found.totals.stale_rates == (StaleRate("USD", date(2026, 3, 10)),)


def test_req004_an_income_amount_in_a_pair_stored_dkk_to_usd_is_divided() -> None:
    book = RateBook.from_rates(
        BASE, {"USD"}, "frankfurter", [fx("DKK", "USD", "2026-03-10", "0.2")]
    )
    entries = [entry("dividend", "2026-03-10", "d1", instrument=B, amount="10 USD")]
    rows = income_rows(entries, build(entries), day("2026-12-11"))

    found = summarise_income(
        with_rates(rows, book, lambda q, at: Freshness.FRESH), BASE
    )

    # 10 / 0.2 = 50 DKK (a multiplication would give 2)
    assert found.totals.dividends.amount == money("50")
    assert found.lines[0].dividends.amount == money("50")
