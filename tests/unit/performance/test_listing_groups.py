"""Derived instrument groups over synthetic listing values."""

import json
from dataclasses import replace
from decimal import Decimal

from agentic_investment_research.domain.performance.figures import (
    Missing,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    ExposureGroupKey,
    group_exposures,
    value_portfolio,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from tests.paths import TESTS
from tests.support.valuation_helpers import (
    make_portfolio_p,
    portfolio_p_input,
    quotient,
)

FIXTURE = TESTS / "fixtures/synthetic/valuation/listings.json"


def build_reference():
    portfolio = make_portfolio_p()
    source = portfolio_p_input(portfolio)
    a, b = portfolio.identities["A"], portfolio.identities["B"]
    joined = tuple(
        replace(
            item,
            instrument=replace(item.instrument, isin=a.isin),
        )
        if item.instrument == b
        else item
        for item in source.holdings
    )
    return portfolio, source.__class__(**{**source.__dict__, "holdings": joined}), a


def test_synthetic_listing_fixture_has_exact_group_value_and_currency_weights() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    portfolio, inputs, identity = build_reference()
    found = value_portfolio(inputs)
    groups = group_exposures(found.holdings)
    group = next(each for each in groups if each.key == ExposureGroupKey(identity.isin))
    expected = fixture["expected"]

    assert group.value_base == Amount(Decimal(expected["group_value_base"]), "DKK")
    assert group.weight == quotient(*expected["group_weight"].split("/"))
    assert len(group.listings) == expected["listing_count"]
    assert [listing.holding.instrument.currency for listing in group.listings] == [
        row["currency"] for row in fixture["listings"]
    ]
    assert not isinstance(found.exposure, Missing)
    currency = next(each for each in found.exposure if each.dimension == "currency")
    assert {each.key: each.weight for each in currency.groups} == {
        code: quotient(*weight.split("/"))
        for code, weight in expected["currency_weights"].items()
    }


def test_distinct_instrument_identities_remain_singleton_groups() -> None:
    portfolio = make_portfolio_p()
    found = value_portfolio(portfolio_p_input(portfolio))
    groups = group_exposures(found.holdings)

    for identity in (portfolio.identities["A"], portfolio.identities["B"]):
        group = next(each for each in groups if each.key.isin == identity.isin)
        assert len(group.listings) == 1
        assert group.key.instrument is None


def test_unavailable_group_member_is_retained_and_marks_partial_coverage() -> None:
    portfolio, source, identity = build_reference()
    b = portfolio.identities["B"]
    missing = Missing(ValuationReason.PRICE_MISSING)
    holdings = tuple(
        replace(item, price=missing) if item.instrument.mic == b.mic else item
        for item in source.holdings
    )
    found = value_portfolio(replace(source, holdings=holdings))
    group = next(
        each
        for each in group_exposures(found.holdings)
        if each.key == ExposureGroupKey(identity.isin)
    )

    assert group.coverage.left_out == 1
    assert group.value_base == Amount(Decimal("2100"), "DKK")
    assert isinstance(group.listings[1].holding.value_base, Missing)
    assert group.listings[1].holding.value_base.reason is ValuationReason.PRICE_MISSING
