"""The Markdown status report preserves the complete current-policy projection."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from agentic_investment_research.application.performance.valuation import (
    PolicyStatus,
    ValuationStatus,
)
from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    RateUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import value_portfolio
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyEvaluation,
    PolicyResult,
    PolicyRule,
    ReviewBasis,
)
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyStatus as ResultStatus,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.interfaces.cli.status_markdown import (
    _exposure,
    _policy,
)
from tests.support.market_data_harness import make_isin
from tests.support.valuation_helpers import make_portfolio_p, portfolio_p_input


def test_markdown_policy_includes_provenance_unavailable_and_coverage() -> None:
    identity = Identity(isin=make_isin("DK000000010"), mic="XCSE", currency="DKK")
    current_price = PriceUsed(
        Decimal("80"), "DKK", date(2026, 10, 2), "recorded", Freshness.STALE
    )
    stale_rate = RateUsed(
        "USD", date(2026, 10, 1), "recorded", True, Decimal("7"), Freshness.STALE
    )
    cap = PolicyResult(
        PolicyRule.SINGLE_STOCK_CAP,
        identity,
        Decimal("0.08"),
        Decimal("0.07"),
        ResultStatus.OVER_LIMIT_EXISTING,
        "info",
        stale=True,
        provenance=(current_price, stale_rate),
        note=(
            "classification conflict [stock, etf/broad]; applicable "
            "[single_stock_cap limit 0.07: breach, broad_etf_cap limit 0.08: ok]; "
            "selected single_stock_cap 0.07"
        ),
    )
    review = PolicyResult(
        PolicyRule.REVIEW_DROP,
        identity,
        Decimal("0.20"),
        Decimal("0.10"),
        ResultStatus.WARN,
        "flag",
        review_basis=ReviewBasis(
            sleeve="core_stock",
            basis="purchase_price",
            basis_price=Decimal("100"),
            current_price=Decimal("80"),
            threshold=Decimal("0.10"),
            drop=Decimal("0.20"),
            entry_date=date(2026, 9, 28),
            basis_date=date(2026, 9, 28),
            current_as_of=date(2026, 10, 2),
        ),
    )
    unavailable = PolicyResult(
        PolicyRule.NARROW_ETF_CAP,
        Identity(isin=make_isin("DK000000011"), mic="XCSE", currency="DKK"),
        None,
        Decimal("0.15"),
        ResultStatus.UNAVAILABLE,
        "unavailable",
        reason="price_missing",
    )
    evaluation = PolicyEvaluation(
        on=date(2026, 10, 2),
        settings_hash="synthetic-policy-hash",
        settings_version=11,
        results=(cap, review, unavailable),
        incomplete=True,
        omitted_count=1,
        to_fix=(f"narrow_etf_cap:{make_isin('DK000000011')}:price_missing",),
    )

    text = "\n".join(
        _policy(PolicyStatus(evaluation, {identity: "Synthetic <Stock>"}, False))
    )

    assert "settings version 11; hash synthetic-policy-hash" in text
    assert "| Instrument | Type | Weight | Limit | Status | Note |" in text
    assert (
        "| Instrument | Drop | Review at | Status | Compared with | Price now |" in text
    )
    assert "Synthetic &lt;Stock&gt;" in text
    assert "8.00%" in text and "7.00%" in text
    assert "above limit (info)" in text and "review flag" in text
    assert "recorded as of 2026-10-02" in text
    assert "recorded as of 2026-10-01" in text
    assert "classification conflict" in text
    assert "broad_etf_cap limit 0.08: ok" in text
    assert "selected single_stock_cap 0.07" in text
    assert "100.00 (average cost) | 80.00 (2026-10-02) |" in text
    assert "unavailable" in text and "price_missing" in text
    assert "Incomplete valuation: 1 holding(s) left out." in text
    assert "### To fix" in text and "narrow_etf_cap:" in text
    assert "None" not in text


def test_empty_markdown_policy_says_nothing_to_check() -> None:
    evaluation = PolicyEvaluation(
        on=date(2026, 10, 2),
        settings_hash="synthetic-policy-hash",
        settings_version=11,
        results=(),
    )

    text = "\n".join(_policy(PolicyStatus(evaluation, {}, True)))

    assert "Current investment policy" in text
    assert "settings version 11; hash synthetic-policy-hash" in text
    assert "Nothing to check." in text


def test_markdown_exposure_shows_grouped_listings_and_partial_coverage() -> None:
    portfolio = make_portfolio_p()
    source = portfolio_p_input(portfolio)
    a, b = portfolio.identities["A"], portfolio.identities["B"]
    missing = Missing(ValuationReason.PRICE_MISSING)
    inputs = replace(
        source,
        holdings=tuple(
            replace(
                holding,
                instrument=replace(holding.instrument, isin=a.isin),
                price=missing,
            )
            if holding.instrument == b
            else holding
            for holding in source.holdings
        ),
    )
    valuation = value_portfolio(inputs)
    status = ValuationStatus(
        valuation=valuation,
        names={identity: name for name, identity in portfolio.identities.items()},
        labels={},
        to_fix=(),
        reconciliation_flagged=0,
        empty=False,
    )

    text = "\n".join(_exposure(valuation, status))

    assert "Base value; weight" in text
    assert "2,100.00 DKK" in text
    assert "is incomplete: 1 listing(s) unavailable" in text
    assert "| listing |" not in text and "↳" not in text
