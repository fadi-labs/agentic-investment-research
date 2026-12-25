"""Portfolio P and its variants, valued in memory (spec 016, T010 to T016).

Every instrument, quantity, price, rate and amount is made up. Expected values are the
spec's hand-calculated numbers, read from `portfolio-p.json`, never from what the code
returns.
"""

import random
from dataclasses import replace
from decimal import Decimal

import pytest

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.conversion import RateQuote
from agentic_investment_research.domain.performance.figures import (
    Coverage,
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    AccountPosition,
    HoldingValue,
    UnavailableFigure,
    Valuation,
    ValuationInput,
    display_weights,
    group_exposures,
    round_percent,
    value_portfolio,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.ledger import NotAppliedReason
from tests.support.valuation_helpers import (
    TOLERANCE,
    PortfolioP,
    V,
    cash_input,
    edited,
    fraction,
    holding_of,
    make_portfolio_p,
    portfolio_p_input,
    price_used,
    quotient,
    rate_used,
)

DKK = "DKK"


@pytest.fixture
def p() -> PortfolioP:
    return make_portfolio_p()


def valued(p: PortfolioP, **edits: object) -> Valuation:
    return value_portfolio(portfolio_p_input(p, **edits))  # type: ignore[arg-type]


def one(found: Valuation, p: PortfolioP, name: str) -> HoldingValue:
    wanted = p.identities[name]
    return next(h for h in found.holdings if h.instrument == wanted)


def money(text: str, currency: str = DKK) -> Amount:
    return Amount(Decimal(text), currency)


def test_isin_group_keeps_listings_and_sums_only_available_values(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    a, b = p.identities["A"], p.identities["B"]
    joined = tuple(
        replace(item, instrument=replace(item.instrument, isin=a.isin))
        if item.instrument == b
        else item
        for item in base.holdings
    )
    found = value_portfolio(replace(base, holdings=joined))

    groups = group_exposures(found.holdings)
    group = next(each for each in groups if each.key.isin == a.isin)
    assert len(group.listings) == 2
    assert isinstance(group.value_base, Amount)
    assert group.value_base.value == Decimal("4245")
    assert group.coverage.left_out == 0
    assert [each.holding.instrument for each in group.listings] == sorted(
        (replace(a, isin=a.isin), replace(b, isin=a.isin)),
        key=lambda identity: (identity.isin, identity.mic or "", identity.currency),
    )
    assert not isinstance(found.concentration, Missing)
    assert found.concentration.top_n_weight == Decimal(1)
    assert found.concentration.covered == 2
    assert found.concentration.effective_holdings == quotient(
        Decimal(12451) ** 2, Decimal(4245) ** 2 + Decimal(8206) ** 2
    )

    unavailable_b = replace(
        next(item for item in joined if item.instrument.mic == "XNAS"),
        price=Missing(ValuationReason.PRICE_MISSING),
    )
    partial = value_portfolio(
        replace(
            base,
            holdings=tuple(
                unavailable_b if item.instrument.mic == "XNAS" else item
                for item in joined
            ),
        )
    )
    assert not isinstance(partial.exposure, Missing)
    instrument_exposure = next(
        each for each in partial.exposure if each.dimension == "instrument"
    )
    partial_group = next(
        each for each in instrument_exposure.groups if each.key == a.isin
    )
    assert partial_group.coverage.left_out == 1
    assert len(partial_group.listings) == 2
    assert partial_group.weight == quotient(Decimal(2100), Decimal(10306))


# T010: market value (US1)


def test_us1_as1_the_market_values_and_the_portfolio_value(p: PortfolioP) -> None:
    want = p.expected["us1_as1"]

    found = valued(p)

    for name in ("A", "B", "E"):
        holding = one(found, p, name)
        assert holding.quantity == Decimal(want["quantity"][name])
        assert holding.value_trading == Amount(
            Decimal(want["value_trading"][name]), p.identities[name].currency
        )
        assert holding.value_base == money(want["value_base"][name])
    assert found.portfolio.value == money(want["portfolio"])
    assert found.portfolio.coverage == Coverage(left_out=0, stale=0)
    assert found.on == V and found.base == DKK


def test_us1_as1_the_holdings_are_sorted_by_identity_key(p: PortfolioP) -> None:
    found = valued(p)

    isins = [h.instrument.isin for h in found.holdings]
    assert isins == sorted(isins)


def test_us1_as2_each_value_carries_its_sources_dates_and_freshness(
    p: PortfolioP,
) -> None:
    found = valued(p)

    a, b, e = (one(found, p, n) for n in ("A", "B", "E"))
    assert a.price == PriceUsed(Decimal(140), DKK, V, "eodhd", Freshness.FRESH)
    assert a.rate is None  # the base currency needs no rate
    assert b.price == PriceUsed(Decimal(55), "USD", V, "eodhd", Freshness.FRESH)
    assert b.rate == RateUsed(
        "USD", V, "frankfurter", True, Decimal("6.50"), Freshness.FRESH
    )
    assert e.rate == RateUsed(
        "EUR", V, "frankfurter", True, Decimal("7.46"), Freshness.FRESH
    )


def test_us1_as4_a_holding_without_a_price_is_unavailable_and_listed(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.PRICE_MISSING)
    found = value_portfolio(edited(portfolio_p_input(p), "B", p, price=missing))

    b = one(found, p, "B")
    assert b.price == missing
    assert b.value_trading == missing
    assert b.value_base == missing
    assert Amount(Decimal(0), DKK) != b.value_base  # never 0
    assert found.portfolio.value == money("10306")
    assert found.portfolio.coverage.left_out == 1
    listed = [(u.instrument, u.figure, u.missing) for u in found.unavailable]
    assert (p.identities["B"], UnavailableFigure.VALUE, missing) in listed


def test_us1_as5_a_missing_rate_leaves_the_trading_value_and_not_the_base_value(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.FX_RATE_MISSING)
    found = value_portfolio(edited(portfolio_p_input(p), "B", p, rate=missing))

    b = one(found, p, "B")
    assert b.value_trading == Amount(Decimal(330), "USD")
    assert b.value_base == missing
    assert found.portfolio.value == money("10306")
    assert found.portfolio.coverage.left_out == 1
    figures = {
        (u.instrument, u.figure, u.missing, u.currency) for u in found.unavailable
    }
    assert (p.identities["B"], UnavailableFigure.VALUE_BASE, missing, "USD") in figures


def test_a_currency_that_is_not_configured_is_unavailable_with_its_reason(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.CURRENCY_NOT_CONFIGURED)
    found = value_portfolio(edited(portfolio_p_input(p), "E", p, rate=missing))

    assert one(found, p, "E").value_base == missing
    assert one(found, p, "E").value_trading == Amount(Decimal(1100), "EUR")


def test_us1_as6_a_stale_price_marks_the_holding_and_the_portfolio(
    p: PortfolioP,
) -> None:
    stale = price_used("110", "EUR", "holdings_export", "2026-12-10", Freshness.STALE)
    found = value_portfolio(edited(portfolio_p_input(p), "E", p, price=stale))

    assert one(found, p, "E").stale is True
    assert one(found, p, "E").value_base == money("8206")  # shown, with its figures
    assert one(found, p, "A").stale is False
    assert found.portfolio.coverage == Coverage(left_out=0, stale=1)
    assert found.stale_values == 1


def test_a_stale_rate_marks_the_holding_too(p: PortfolioP) -> None:
    base = portfolio_p_input(p)
    old = replace(holding_of(base, "B", p).rate, freshness=Freshness.STALE)  # type: ignore[type-var]

    found = value_portfolio(edited(base, "B", p, rate=old))

    assert one(found, p, "B").stale is True
    assert found.stale_values == 1


def test_us1_as9_nothing_to_value_is_value_zero_and_not_an_error() -> None:
    empty = replace(portfolio_p_input(), holdings=())

    found = value_portfolio(empty)

    assert found.holdings == ()
    assert found.portfolio.value == money("0")
    assert found.portfolio.coverage == Coverage()
    assert found.cash == ()
    assert found.unavailable == ()


def test_fractional_quantities_are_valued_exactly_as_stored(p: PortfolioP) -> None:
    base = portfolio_p_input(p)
    a = holding_of(base, "A", p)
    state = replace(a.positions[0].state, quantity=Decimal("0.333333"))
    odd = edited(
        base,
        "A",
        p,
        positions=(AccountPosition("depot", state),),
        price=price_used("12.345678", DKK),
    )

    found = value_portfolio(odd)

    # 0.333333 x 12.345678 = 4.115221884774, all digits kept
    assert one(found, p, "A").value_base == money("4.115221884774")


def test_one_instrument_in_two_accounts_is_one_holding_with_the_account_split(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    b = holding_of(base, "B", p)
    state = b.positions[0].state
    first = replace(state, quantity=Decimal(2))
    second = replace(state, quantity=Decimal(4))
    two = edited(
        base,
        "B",
        p,
        positions=(AccountPosition("depot", first), AccountPosition("pension", second)),
    )

    found = value_portfolio(two)

    holding = one(found, p, "B")
    assert len([h for h in found.holdings if h.instrument == p.identities["B"]]) == 1
    assert holding.quantity == Decimal(6)
    assert holding.value_base == money("2145")
    assert [(s.account_id, s.quantity, s.value_base) for s in holding.accounts] == [
        ("depot", Decimal(2), money("715")),
        ("pension", Decimal(4), money("1430")),
    ]


def test_a_negative_cash_balance_is_shown_as_it_is_and_is_outside_the_value(
    p: PortfolioP,
) -> None:
    rate = RateUsed("USD", V, "frankfurter", True, Decimal("6.50"), Freshness.FRESH)
    cash = (
        cash_input("depot", "USD", "-10", money("-65"), rate),
        cash_input("depot", "DKK", "1234.56", money("1234.56")),
    )

    found = value_portfolio(replace(portfolio_p_input(p), cash=cash))

    assert [(c.account_id, c.balance, c.value_base) for c in found.cash] == [
        ("depot", Amount(Decimal("1234.56"), DKK), money("1234.56")),
        ("depot", Amount(Decimal(-10), "USD"), money("-65")),
    ]
    assert found.portfolio.value == money("12451")  # cash is not in it


def test_cash_without_a_rate_is_unavailable_and_listed(p: PortfolioP) -> None:
    missing = Missing(ValuationReason.FX_RATE_MISSING)
    cash = (cash_input("depot", "USD", "5", missing, missing),)

    found = value_portfolio(replace(portfolio_p_input(p), cash=cash))

    assert found.cash[0].value_base == missing
    assert [(u.figure, u.missing, u.currency) for u in found.unavailable] == [
        (UnavailableFigure.CASH, missing, "USD")
    ]


def test_the_unavailable_list_is_sorted_and_two_runs_agree(p: PortfolioP) -> None:
    miss_price = Missing(ValuationReason.PRICE_MISSING)
    miss_rate = Missing(ValuationReason.FX_RATE_MISSING)
    base = edited(portfolio_p_input(p), "B", p, price=miss_price)
    base = edited(base, "E", p, rate=miss_rate)

    first = value_portfolio(base)
    second = value_portfolio(replace(base, holdings=tuple(reversed(base.holdings))))

    assert first == second
    keys = [(u.instrument.isin if u.instrument else "") for u in first.unavailable]
    assert keys == sorted(keys)


def test_the_unrealised_return_of_a_holding_without_a_value_gives_the_value_reason(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.PRICE_MISSING)
    found = value_portfolio(edited(portfolio_p_input(p), "B", p, price=missing))

    assert one(found, p, "B").unrealised == missing
    assert one(found, p, "B").cost_base == money("2060.4")


def test_a_cost_that_is_unavailable_keeps_the_value_and_gives_the_rebuilds_reason(
    p: PortfolioP,
) -> None:
    # US3-AS5 values part: the position keeps its value
    from agentic_investment_research.domain.portfolio.ledger import Unavailable

    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    unknown = replace(
        state,
        cost_trading=Unavailable(NotAppliedReason.COST_UNKNOWN),
        cost_settlement=Unavailable(NotAppliedReason.COST_UNKNOWN),
    )

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", unknown),))
    )

    b = one(found, p, "B")
    assert b.value_base == money("2145")
    expected = Missing(ValuationReason.COST_UNAVAILABLE, NotAppliedReason.COST_UNKNOWN)
    assert b.cost_trading == expected and b.cost_base == expected
    assert b.unrealised == expected


# T012: weights (US2)


def weights_of(found: Valuation, p: PortfolioP) -> dict[str, object]:
    return {p.name_of(h.instrument): h.weight for h in found.holdings}


def test_us2_as1_the_weights_are_exact_quotients_at_34_digits(p: PortfolioP) -> None:
    want = p.expected["us2_as1"]

    found = valued(p)

    assert weights_of(found, p) == {name: fraction(text) for name, text in want.items()}
    total = sum(fraction(text) for text in want.values())
    assert abs(total - 1) <= TOLERANCE


def test_us2_as2_the_displayed_weights_read_16_86_17_23_and_65_91(
    p: PortfolioP,
) -> None:
    want = p.expected["us2_as2"]
    found = valued(p)
    weights = [(p.name_of(h.instrument), h.weight) for h in found.holdings]

    shown = display_weights(weights, key=lambda name: name)  # type: ignore[arg-type]

    assert {k: str(v) for k, v in shown.items()} == want
    assert sum(shown.values()) == Decimal("100.00")
    # Rounding each on its own would read 16.87 and add up to 100.01
    each = [round_percent(w * 100) for _, w in weights]  # type: ignore[operator]
    assert Decimal("16.87") in each and sum(each) == Decimal("100.01")


def test_us2_as3_a_holding_without_a_value_has_no_weight_and_the_rest_are_incomplete(
    p: PortfolioP,
) -> None:
    want = p.expected["us2_as3"]
    missing = Missing(ValuationReason.PRICE_MISSING)

    found = value_portfolio(edited(portfolio_p_input(p), "B", p, price=missing))

    assert found.portfolio.value == money(want["portfolio"])
    assert found.portfolio.coverage.left_out == want["left_out"]
    weights = weights_of(found, p)
    assert weights["B"] == missing  # never a stand-in
    assert weights["A"] == fraction(want["weights"]["A"])
    assert weights["E"] == fraction(want["weights"]["E"])


def test_a_portfolio_value_of_zero_or_less_gives_no_weights(p: PortfolioP) -> None:
    nothing = Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    base = portfolio_p_input(p)
    a = holding_of(base, "A", p)
    state = replace(a.positions[0].state, quantity=Decimal(0))
    # A holding of 0 shares is outside the input rule, but the value is then 0
    zero = replace(
        base,
        holdings=(replace(a, positions=(AccountPosition("depot", state),)),),
    )

    found = value_portfolio(zero)

    assert found.portfolio.value == money("0")
    assert [h.weight for h in found.holdings] == [nothing]
    assert found.exposure == nothing and found.concentration == nothing


def test_a_single_holding_has_weight_one(p: PortfolioP) -> None:
    only = replace(
        portfolio_p_input(p), holdings=(holding_of(portfolio_p_input(p), "A", p),)
    )

    found = value_portfolio(only)

    assert [h.weight for h in found.holdings] == [Decimal(1)]


def test_display_a_single_holding_shows_100_00() -> None:
    assert display_weights([("x", Decimal(1))], key=str) == {"x": Decimal("100.00")}
    assert str(display_weights([("x", Decimal(1))], key=str)["x"]) == "100.00"


def test_display_equal_remainders_are_broken_by_the_key() -> None:
    third = quotient(1, 3)
    weights = [("c", third), ("a", third), ("b", third)]

    shown = display_weights(weights, key=lambda k: k)

    # 33.33 each leaves one hundredth to give: the lowest key gets it
    assert shown == {
        "a": Decimal("33.34"),
        "b": Decimal("33.33"),
        "c": Decimal("33.33"),
    }
    assert sum(shown.values()) == Decimal("100.00")
    assert display_weights(list(reversed(weights)), key=lambda k: k) == shown


def test_display_a_weight_that_is_exact_in_hundredths_is_not_changed() -> None:
    shown = display_weights(
        [("x", Decimal("0.2575")), ("y", Decimal("0.7425"))], key=lambda k: k
    )

    assert shown == {"x": Decimal("25.75"), "y": Decimal("74.25")}


def test_display_weights_that_sum_to_less_than_one_are_not_made_up_to_100() -> None:
    # The target is the sum of the weights, never a hundredth that they do not hold
    shown = display_weights(
        [("x", Decimal("0.5")), ("y", Decimal("0.25"))], key=lambda k: k
    )

    assert shown == {"x": Decimal("50.00"), "y": Decimal("25.00")}


def test_display_nothing_gives_nothing() -> None:
    assert display_weights([], key=str) == {}


# T013: costs and unrealised return (US3)


def test_us3_as1_the_unrealised_returns_per_holding_and_in_total(p: PortfolioP) -> None:
    want = p.expected["us3_as1"]

    found = valued(p)

    for name in ("A", "B", "E"):
        holding = one(found, p, name)
        assert holding.cost_base == money(want["cost_base"][name])
        assert holding.unrealised == money(want["unrealised"][name])
        assert isinstance(holding.unrealised_pct, Decimal)
        assert round_percent(holding.unrealised_pct) == Decimal(
            want["unrealised_pct"][name]
        )
    # A percentage is one quotient: 40,650 / 1,693.5 for A
    assert one(found, p, "A").unrealised_pct == quotient("40650", "1693.5")
    totals = found.returns
    assert totals.unrealised == money(want["total_unrealised"])
    assert totals.cost_base == money(want["total_cost"])
    assert isinstance(totals.unrealised_pct, Decimal)
    assert round_percent(totals.unrealised_pct) == Decimal(want["total_pct"])
    assert totals.unrealised_coverage == Coverage(left_out=0, stale=0)


def test_us3_as1_the_cost_in_the_trading_currency_is_kept(p: PortfolioP) -> None:
    found = valued(p)

    assert one(found, p, "B").cost_trading == Amount(Decimal("303"), "USD")
    assert one(found, p, "E").cost_trading == Amount(Decimal("1000"), "EUR")
    assert one(found, p, "A").cost_trading == money("1693.5")


def unknown_cost(p: PortfolioP, name: str = "B") -> object:
    from agentic_investment_research.domain.portfolio.ledger import Unavailable

    base = portfolio_p_input(p)
    state = holding_of(base, name, p).positions[0].state
    unknown = replace(
        state,
        cost_trading=Unavailable(NotAppliedReason.COST_UNKNOWN),
        cost_settlement=Unavailable(NotAppliedReason.COST_UNKNOWN),
    )
    return edited(base, name, p, positions=(AccountPosition("depot", unknown),))


def test_us3_as5_a_position_without_a_cost_keeps_its_value_and_weight(
    p: PortfolioP,
) -> None:
    found = value_portfolio(unknown_cost(p))  # type: ignore[arg-type]

    b = one(found, p, "B")
    expected = Missing(ValuationReason.COST_UNAVAILABLE, NotAppliedReason.COST_UNKNOWN)
    assert b.value_base == money("2145")
    assert b.weight == fraction("2145/12451")
    assert b.unrealised == expected
    assert b.unrealised_pct == expected
    assert found.returns.unrealised == money("1162.5")  # A and E only
    assert found.returns.cost_base == money("9143.5")
    assert found.returns.unrealised_coverage.left_out == 1
    assert (p.identities["B"], UnavailableFigure.COST, expected) in [
        (u.instrument, u.figure, u.missing) for u in found.unavailable
    ]


def test_a_cost_settled_in_another_currency_is_not_in_the_base_currency(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    in_usd = replace(state, cost_settlement=Amount(Decimal("303"), "USD"))

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", in_usd),))
    )

    b = one(found, p, "B")
    missing = Missing(ValuationReason.COST_NOT_IN_BASE)
    assert b.cost_trading == Amount(Decimal("303"), "USD")
    assert b.cost_base == missing
    assert b.unrealised == missing
    assert found.returns.unrealised_coverage.left_out == 1


def test_costs_in_two_accounts_are_summed_when_they_share_a_currency(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    first = replace(
        state,
        quantity=Decimal(2),
        cost_trading=Amount(Decimal(101), "USD"),
        cost_settlement=money("686.8"),
    )
    second = replace(
        state,
        quantity=Decimal(4),
        cost_trading=Amount(Decimal(202), "USD"),
        cost_settlement=money("1373.6"),
    )

    found = value_portfolio(
        edited(
            base,
            "B",
            p,
            positions=(AccountPosition("a", first), AccountPosition("b", second)),
        )
    )

    b = one(found, p, "B")
    assert b.cost_trading == Amount(Decimal(303), "USD")
    assert b.cost_base == money("2060.4")
    assert b.unrealised == money("84.6")


def test_costs_in_two_currencies_across_two_accounts_are_a_mixed_currency(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    first = replace(
        state,
        quantity=Decimal(2),
        cost_trading=Amount(Decimal(101), "USD"),
        cost_settlement=money("686.8"),
    )
    second = replace(
        state,
        quantity=Decimal(4),
        cost_trading=Amount(Decimal(190), "EUR"),
        cost_settlement=Amount(Decimal(1400), "SEK"),
    )

    found = value_portfolio(
        edited(
            base,
            "B",
            p,
            positions=(AccountPosition("a", first), AccountPosition("b", second)),
        )
    )

    b = one(found, p, "B")
    missing = Missing(ValuationReason.MIXED_CURRENCY)
    assert b.cost_trading == missing
    assert b.cost_base == missing
    assert b.unrealised == missing


def test_a_cost_of_zero_gives_no_percentage_but_keeps_the_amount(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "A", p).positions[0].state
    free = replace(state, cost_trading=money("0"), cost_settlement=money("0"))

    found = value_portfolio(
        edited(base, "A", p, positions=(AccountPosition("depot", free),))
    )

    a = one(found, p, "A")
    assert a.unrealised == money("2100")
    assert a.unrealised_pct == Missing(ValuationReason.COST_UNAVAILABLE)


def test_totals_with_every_holding_left_out_are_unavailable_not_zero(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    everything = replace(
        base,
        holdings=tuple(
            replace(h, price=Missing(ValuationReason.PRICE_MISSING))
            for h in base.holdings
        ),
    )

    found = value_portfolio(everything)

    assert found.returns.unrealised == Missing(ValuationReason.PRICE_MISSING)
    assert found.returns.unrealised_coverage.left_out == 3
    # Review finding 2 (REQ-006): not an amount of 0, as the totals above
    assert found.portfolio.value == Missing(ValuationReason.PRICE_MISSING)


# T015: exposure and concentration (US4)


def groups_of(found: Valuation, dimension: str) -> dict[str, Decimal]:
    assert not isinstance(found.exposure, Missing)
    (each,) = [e for e in found.exposure if e.dimension == dimension]
    return {g.key: g.weight for g in each.groups}


def shown(found: Valuation, dimension: str) -> dict[str, str]:
    weights = groups_of(found, dimension)
    percent = display_weights(list(weights.items()), key=lambda k: k)
    return {k: str(v) for k, v in percent.items()}


def test_exposure_has_the_four_dimensions_in_order(p: PortfolioP) -> None:
    found = valued(p)

    assert not isinstance(found.exposure, Missing)
    assert [e.dimension for e in found.exposure] == [
        "instrument",
        "currency",
        "sector",
        "geography",
    ]


def test_us4_as1_exposure_by_trading_currency(p: PortfolioP) -> None:
    want = p.expected["us4_as1"]

    found = valued(p)

    weights = groups_of(found, "currency")
    assert weights == {k: fraction(want[k]) for k in ("DKK", "USD", "EUR")}
    assert shown(found, "currency") == want["display"]


def test_us4_as1_the_groups_are_in_descending_weight(p: PortfolioP) -> None:
    found = valued(p)

    assert list(groups_of(found, "currency")) == ["EUR", "USD", "DKK"]


def test_us4_as2_exposure_by_sector_has_unknown_last_and_by_geography(
    p: PortfolioP,
) -> None:
    want = p.expected["us4_as2"]

    found = valued(p)

    assert shown(found, "sector") == want["sector"]
    assert list(groups_of(found, "sector")) == ["Technology", "Industrials", "unknown"]
    assert shown(found, "geography") == want["geography"]
    assert list(groups_of(found, "geography")) == ["IE", "US", "DK"]


def test_exposure_by_instrument_has_one_group_per_instrument(p: PortfolioP) -> None:
    found = valued(p)

    assert not isinstance(found.exposure, Missing)
    (by_instrument,) = [e for e in found.exposure if e.dimension == "instrument"]
    assert [(g.instrument, g.weight, g.holdings) for g in by_instrument.groups] == [
        (p.identities["E"], fraction("8206/12451"), 1),
        (p.identities["B"], fraction("2145/12451"), 1),
        (p.identities["A"], fraction("2100/12451"), 1),
    ]


def test_us4_as3_the_top_two_weight_is_83_13(p: PortfolioP) -> None:
    want = p.expected["us4_as3"]

    found = valued(p)

    assert not isinstance(found.concentration, Missing)
    top = found.concentration
    assert (top.n, top.covered) == (2, 2)
    assert top.top_n_weight == quotient("10351", "12451")  # (8,206 + 2,145) / 12,451
    assert isinstance(top.top_n_weight, Decimal)
    assert round_percent(top.top_n_weight * 100) == Decimal(want["top_2"])
    assert top.top == (p.identities["E"], p.identities["B"])


def test_us4_as3_with_the_default_of_five_and_three_holdings_it_covers_three(
    p: PortfolioP,
) -> None:
    want = p.expected["us4_as3"]

    found = valued(p, top_n=5)

    assert not isinstance(found.concentration, Missing)
    top = found.concentration
    assert (top.n, top.covered) == (5, want["top_5_covers"])
    assert top.top_n_weight == Decimal(1)
    assert round_percent(Decimal(1) * 100) == Decimal(want["top_5"])


def test_us4_as4_the_effective_number_of_holdings_is_2_03(p: PortfolioP) -> None:
    want = p.expected["us4_as4"]

    found = valued(p)

    assert not isinstance(found.concentration, Missing)
    effective = found.concentration.effective_holdings
    # 12,451^2 / (2,100^2 + 2,145^2 + 8,206^2) at 34 digits
    assert effective == quotient("155027401", "76349461")
    assert isinstance(effective, Decimal)
    assert round_percent(effective) == Decimal(want["effective"])


def equal_at_the_second_place(p: PortfolioP) -> ValuationInput:
    """A and B with the same value, 2,100 DKK each, and E large."""
    base = portfolio_p_input(p)
    b = holding_of(base, "B", p)
    # 5 x 65.625 USD at a rate of 6.4 is exactly 2,100.00 DKK
    state = replace(b.positions[0].state, quantity=Decimal(5))
    return edited(
        base,
        "B",
        p,
        positions=(AccountPosition("depot", state),),
        price=price_used("65.625", "USD"),
        rate=rate_used(quote_of("USD", "6.4")),
    )


def quote_of(currency: str, stored: str) -> RateQuote:
    from tests.support.valuation_helpers import at

    return RateQuote(
        currency=currency,
        as_of=V,
        per_unit=Decimal(stored),
        direct=True,
        source="frankfurter",
        retrieved_at=at(V),
        stored=Decimal(stored),
    )


def test_us4_as5_equal_values_at_the_nth_place_give_the_same_result_in_any_order(
    p: PortfolioP,
) -> None:
    tied = equal_at_the_second_place(p)
    # E is 8,206, then A and B are both 2,100: top 2 holds E and one of them
    results = set()
    for seed in range(8):
        holdings = list(tied.holdings)
        random.Random(seed).shuffle(holdings)
        found = value_portfolio(replace(tied, holdings=tuple(holdings), top_n=2))
        assert not isinstance(found.concentration, Missing)
        results.add((found.concentration.top_n_weight, found.concentration.top))

    assert len(results) == 1
    (weight, top) = results.pop()
    assert weight == quotient(
        "10306", "12406"
    )  # (8,206 + 2,100) / (8,206 + 2,100 + 2,100)
    # A and B are equal, so the listed one is chosen by instrument id: A's ISIN is lower
    assert top == (p.identities["E"], p.identities["A"])


def test_us4_as6_an_instrument_in_two_accounts_appears_once_with_its_split(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    a = holding_of(base, "A", p)
    state = a.positions[0].state
    two = edited(
        base,
        "A",
        p,
        positions=(
            AccountPosition("depot", replace(state, quantity=Decimal(5))),
            AccountPosition("pension", replace(state, quantity=Decimal(10))),
        ),
    )

    found = value_portfolio(two)

    assert not isinstance(found.exposure, Missing)
    (by_instrument,) = [e for e in found.exposure if e.dimension == "instrument"]
    assert [g.instrument for g in by_instrument.groups].count(p.identities["A"]) == 1
    assert groups_of(found, "currency")["DKK"] == fraction("2100/12451")
    assert [(s.account_id, s.quantity) for s in one(found, p, "A").accounts] == [
        ("depot", Decimal(5)),
        ("pension", Decimal(10)),
    ]


def test_group_tie_at_nth_position_uses_stable_isin_order(p: PortfolioP) -> None:
    base = portfolio_p_input(p, top_n=1)
    a, b, e = p.identities["A"], p.identities["B"], p.identities["E"]
    holdings = tuple(
        replace(item, instrument=replace(item.instrument, isin=a.isin))
        if item.instrument == b
        else replace(
            item,
            instrument=replace(item.instrument, currency="DKK"),
            price=price_used("424.5", "DKK"),
            rate=None,
        )
        if item.instrument == e
        else item
        for item in base.holdings
    )

    found = value_portfolio(replace(base, holdings=holdings))
    reversed_found = value_portfolio(replace(base, holdings=tuple(reversed(holdings))))

    assert not isinstance(found.concentration, Missing)
    assert found.concentration.top_n_weight == Decimal("0.5")
    assert found.concentration.covered == 1
    assert found.concentration.top == (a,)
    assert found.concentration.effective_holdings == Decimal(2)
    assert reversed_found.concentration == found.concentration


def test_us4_as7_a_holding_left_out_is_counted_in_each_figure(p: PortfolioP) -> None:
    missing = Missing(ValuationReason.PRICE_MISSING)

    found = value_portfolio(edited(portfolio_p_input(p), "B", p, price=missing))

    assert not isinstance(found.exposure, Missing)
    assert all(e.coverage.left_out == 1 for e in found.exposure)
    assert not isinstance(found.concentration, Missing)
    assert found.concentration.coverage.left_out == 1
    # Worked out over the holdings that have a value
    assert groups_of(found, "currency") == {
        "EUR": fraction("8206/10306"),
        "DKK": fraction("2100/10306"),
    }
    assert found.concentration.top_n_weight == Decimal(1)  # top 2 of the two valued
    assert found.concentration.effective_holdings == quotient(
        str(10306**2), str(2100**2 + 8206**2)
    )


def test_a_single_holding_is_all_of_each_figure(p: PortfolioP) -> None:
    only = replace(
        portfolio_p_input(p), holdings=(holding_of(portfolio_p_input(p), "A", p),)
    )

    found = value_portfolio(only)

    assert groups_of(found, "currency") == {"DKK": Decimal(1)}
    assert not isinstance(found.concentration, Missing)
    assert found.concentration.top_n_weight == Decimal(1)
    assert found.concentration.effective_holdings == Decimal(1)
    assert (found.concentration.n, found.concentration.covered) == (2, 1)


def test_exposure_and_concentration_stale_counts_follow_the_portfolio(
    p: PortfolioP,
) -> None:
    stale = price_used("110", "EUR", "holdings_export", "2026-12-10", Freshness.STALE)

    found = value_portfolio(edited(portfolio_p_input(p), "E", p, price=stale))

    assert not isinstance(found.exposure, Missing)
    assert all(e.coverage.stale == 1 for e in found.exposure)
    assert not isinstance(found.concentration, Missing)
    assert found.concentration.coverage.stale == 1


def test_exposure_and_concentration_are_unavailable_without_a_portfolio_value(
    p: PortfolioP,
) -> None:
    nothing = Missing(ValuationReason.NO_PORTFOLIO_VALUE)

    found = value_portfolio(replace(portfolio_p_input(p), holdings=()))

    assert found.exposure == nothing
    assert found.concentration == nothing


# T016: price effect and currency effect (US5)


def effects(found: Valuation, p: PortfolioP, name: str) -> tuple[object, object]:
    holding = one(found, p, name)
    return holding.price_effect, holding.currency_effect


def test_us5_as1_b_splits_into_183_60_and_minus_99(p: PortfolioP) -> None:
    want = p.expected["us5_as1"]["B"]

    found = valued(p)

    # (330 - 303) x 6.80 and 330 x (6.50 - 6.80)
    assert effects(found, p, "B") == (
        money(want["price_effect"]),
        money(want["currency_effect"]),
    )


def test_us5_as2_e_splits_into_745_and_11(p: PortfolioP) -> None:
    want = p.expected["us5_as2"]["E"]

    assert effects(valued(p), p, "E") == (
        money(want["price_effect"]),
        money(want["currency_effect"]),
    )


def test_us5_as3_a_holding_in_the_base_currency_has_no_currency_effect(
    p: PortfolioP,
) -> None:
    want = p.expected["us5_as3"]["A"]

    found = valued(p)

    assert effects(found, p, "A") == (
        money(want["price_effect"]),
        money(want["currency_effect"]),
    )
    assert one(found, p, "A").price_effect == one(found, p, "A").unrealised


def test_us5_as4_the_totals_sum_to_the_total_unrealised_return(p: PortfolioP) -> None:
    want = p.expected["us5_as4"]

    found = valued(p)

    totals = found.returns
    assert totals.price_effect == money(want["price_effect"])
    assert totals.currency_effect == money(want["currency_effect"])
    assert totals.unrealised == money(want["unrealised"])
    assert isinstance(totals.price_effect, Amount)
    assert isinstance(totals.currency_effect, Amount)
    assert isinstance(totals.unrealised, Amount)
    assert (
        totals.price_effect.value + totals.currency_effect.value
        == totals.unrealised.value
    )
    assert totals.effects_coverage == Coverage(left_out=0, stale=0)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("rate", Missing(ValuationReason.FX_RATE_MISSING)),
        ("price", Missing(ValuationReason.PRICE_MISSING)),
    ],
)
def test_us5_as5_a_missing_rate_or_price_makes_both_effects_unavailable(
    p: PortfolioP, change: str, reason: Missing
) -> None:
    found = value_portfolio(edited(portfolio_p_input(p), "B", p, **{change: reason}))

    assert effects(found, p, "B") == (reason, reason)
    # Left out of the totals, which count it: A and E only
    assert found.returns.price_effect == money("1151.5")  # 406.5 + 745
    assert found.returns.currency_effect == money("11")
    assert found.returns.effects_coverage.left_out == 1


def test_us5_as5_a_missing_cost_makes_both_effects_unavailable_with_its_reason(
    p: PortfolioP,
) -> None:
    found = value_portfolio(unknown_cost(p))  # type: ignore[arg-type]

    expected = Missing(ValuationReason.COST_UNAVAILABLE, NotAppliedReason.COST_UNKNOWN)
    assert effects(found, p, "B") == (expected, expected)
    assert found.returns.effects_coverage.left_out == 1
    assert (p.identities["B"], UnavailableFigure.COST, expected) in [
        (u.instrument, u.figure, u.missing) for u in found.unavailable
    ]


def test_us5_as5_a_cost_not_in_the_base_currency_makes_both_effects_unavailable(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    in_usd = replace(state, cost_settlement=Amount(Decimal("303"), "USD"))

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", in_usd),))
    )

    missing = Missing(ValuationReason.COST_NOT_IN_BASE)
    assert effects(found, p, "B") == (missing, missing)


def test_a_cost_in_another_currency_than_the_price_is_a_mixed_currency(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    odd = replace(state, cost_trading=Amount(Decimal("303"), "EUR"))

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", odd),))
    )

    missing = Missing(ValuationReason.MIXED_CURRENCY)
    assert effects(found, p, "B") == (missing, missing)
    assert (p.identities["B"], UnavailableFigure.EFFECTS, missing) in [
        (u.instrument, u.figure, u.missing) for u in found.unavailable
    ]


def test_a_foreign_cost_of_zero_gives_no_purchase_rate(p: PortfolioP) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    free = replace(
        state,
        cost_trading=Amount(Decimal(0), "USD"),
        cost_settlement=money("0"),
    )

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", free),))
    )

    missing = Missing(ValuationReason.COST_UNAVAILABLE)
    assert effects(found, p, "B") == (missing, missing)


def test_the_effects_sum_exactly_when_the_purchase_rate_does_not_divide_evenly(
    p: PortfolioP,
) -> None:
    # 20 / 7 is not exact, so the purchase rate is rounded once
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    odd = replace(
        state,
        cost_trading=Amount(Decimal(7), "USD"),
        cost_settlement=money("20"),
    )

    found = value_portfolio(
        edited(base, "B", p, positions=(AccountPosition("depot", odd),))
    )

    b = one(found, p, "B")
    assert isinstance(b.price_effect, Amount) and isinstance(b.currency_effect, Amount)
    assert isinstance(b.unrealised, Amount)
    assert b.price_effect.value + b.currency_effect.value == b.unrealised.value
    # The price effect is (330 - 7) x (20 / 7) = 6,460 / 7 to within the precision
    assert abs(b.price_effect.value - Decimal(6460) / 7) < Decimal("1e-20")


# REQ-004: a rate stored the other way round divides, wherever it is used


def _stored_dkk_to_usd(p: PortfolioP) -> RateUsed:
    """B's rate stored as DKK -> USD: one DKK is 0.2 USD, so one USD is 5 DKK."""
    from agentic_investment_research.domain.performance.conversion import RateBook
    from tests.support.valuation_helpers import fx

    book = RateBook.from_rates(DKK, {"USD"}, "frankfurter", [fx(DKK, "USD", V, "0.2")])
    quote = book.rate("USD", V)
    assert isinstance(quote, RateQuote)
    return rate_used(quote)


def test_req004_a_value_in_a_pair_stored_dkk_to_usd_is_divided_by_the_stored_rate(
    p: PortfolioP,
) -> None:
    inverted = _stored_dkk_to_usd(p)
    assert inverted.direct is False

    found = value_portfolio(edited(portfolio_p_input(p), "B", p, rate=inverted))

    b = one(found, p, "B")
    # 6 x 55 = 330 USD, and 330 / 0.2 = 1,650 DKK (a multiplication would give 66)
    assert b.value_trading == Amount(Decimal(330), "USD")
    assert b.value_base == money("1650")
    # A 2,100 + B 1,650 + E 8,206
    assert found.portfolio.value == money("11956")


def test_req004_an_account_share_in_an_inverted_pair_is_divided_too(
    p: PortfolioP,
) -> None:
    base = portfolio_p_input(p)
    state = holding_of(base, "B", p).positions[0].state
    two = edited(
        base,
        "B",
        p,
        rate=_stored_dkk_to_usd(p),
        positions=(
            AccountPosition("depot", replace(state, quantity=Decimal(2))),
            AccountPosition("pension", replace(state, quantity=Decimal(4))),
        ),
    )

    holding = one(value_portfolio(two), p, "B")

    # 2 x 55 / 0.2 = 550 and 4 x 55 / 0.2 = 1,100, which add up to the holding's 1,650
    assert [(s.account_id, s.value_base) for s in holding.accounts] == [
        ("depot", money("550")),
        ("pension", money("1100")),
    ]
    assert holding.value_base == money("1650")


def test_req006_when_no_holding_has_a_base_value_the_portfolio_value_is_unavailable(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.PRICE_MISSING)
    found = portfolio_p_input(p)
    for name in ("A", "B", "E"):
        found = edited(found, name, p, price=missing)

    result = value_portfolio(found)

    # Never an amount of 0: nothing was valued, so there is no total to show
    assert result.portfolio.value == missing
    assert result.portfolio.coverage == Coverage(left_out=3)
    assert result.concentration == Missing(ValuationReason.NO_PORTFOLIO_VALUE)
    assert result.exposure == Missing(ValuationReason.NO_PORTFOLIO_VALUE)


def test_req006_a_portfolio_with_one_valued_holding_keeps_its_amount(
    p: PortfolioP,
) -> None:
    missing = Missing(ValuationReason.PRICE_MISSING)
    found = edited(portfolio_p_input(p), "B", p, price=missing)
    found = edited(found, "E", p, price=missing)

    assert value_portfolio(found).portfolio.value == money("2100")
