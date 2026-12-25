"""The assessor tools' results in percent, on the reference portfolio R (spec 036, T006
to T008, T010, T011, T013, T014). Expected values are those of the spec or worked out by
hand: R is 100,000 with S 8,000, D 10,000, B 48,000, N 16,000, O1 10,000 and O2 8,000."""

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from agentic_investment_research.application.assessor.assessor_results import (
    add_portfolio_risk,
    policy_result,
)
from agentic_investment_research.application.performance.risk import (
    RiskConfig,
    risk_status,
)
from agentic_investment_research.application.policy.simulation import portfolio_inputs
from agentic_investment_research.domain.allowlist import Narrowing
from agentic_investment_research.domain.performance.risk import RiskReason
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from tests.support.assessor_cases import (
    D2,
    HELD,
    O1,
    O2,
    B,
    C,
    D,
    N,
    Rig,
    S,
    U,
    build_rig,
)

Documented = dict[str, dict[str, Any]]
CODE = re.compile(r"[a-z]+(_[a-z]+)*")
ON = date(2026, 12, 11)


@pytest.fixture
def rig(documented: Documented) -> Rig:
    return build_rig(documented)


def check(rig: Rig, identity: Identity, weight: float | None = None) -> dict[str, Any]:
    return rig.result(
        "check_policy", isin=identity.isin, exchange=None, weight_pct=weight
    )


def trade(rig: Rig, name: str, identity: Identity, weight: float) -> dict[str, Any]:
    return rig.result(name, isin=identity.isin, exchange=None, weight_pct=weight)


def rules(results: list[dict[str, Any]]) -> dict[tuple[str, str | None], Any]:
    return {(each["rule"], each["isin"]): each for each in results}


# T006: the policy result serializer


@pytest.mark.parametrize("rule", list(PolicyRule))
@pytest.mark.parametrize("status", list(PolicyStatus))
def test_every_rule_and_status_is_written_in_percent(
    rule: PolicyRule, status: PolicyStatus
) -> None:
    unavailable = status is PolicyStatus.UNAVAILABLE
    result = PolicyResult(
        rule,
        None if rule is PolicyRule.OPPORTUNITY_SLEEVE_CAP else D,
        None if unavailable else Decimal("0.16005"),
        Decimal("0.15"),
        status,
        "flag",
        reason="price_missing" if unavailable else None,
        stale=True,
        note="value 4711 DKK",
        provenance=(Decimal("4711"),),
    )

    found = policy_result(result, ON, Narrowing())

    value = "drop_pct" if rule is PolicyRule.REVIEW_DROP else "weight_pct"
    expected = {
        "rule": rule.value,
        "isin": None if result.instrument is None else D.isin,
        "exchange": None if result.instrument is None else "XCSE",
        "status": status.value,
        "limit_pct": "15.00",
        "reason": result.reason,
        "stale": True,
        "as_of": "2026-12-11",
    }
    if not unavailable:
        expected[value] = "16.01"  # half up
    assert found == expected


def test_a_value_that_is_turned_off_is_left_out() -> None:
    cap = PolicyResult(
        PolicyRule.SINGLE_STOCK_CAP,
        D,
        Decimal("0.1"),
        Decimal("0.07"),
        PolicyStatus.WARN,
        "flag",
    )
    review = PolicyResult(
        PolicyRule.REVIEW_DROP,
        D,
        Decimal("0.2"),
        Decimal("0.1"),
        PolicyStatus.WARN,
        "flag",
    )

    off = Narrowing(weights=False)
    assert "weight_pct" not in policy_result(cap, ON, off)
    assert policy_result(review, ON, off)["drop_pct"] == "20.00"
    off = Narrowing(unrealised_gain_pct=False)
    assert "drop_pct" not in policy_result(review, ON, off)
    assert policy_result(cap, ON, off)["weight_pct"] == "10.00"
    assert policy_result(review, ON, off)["status"] == "warn"


def test_every_reason_of_a_result_has_the_form_of_a_code(
    documented: Documented,
) -> None:
    rig = build_rig(documented)
    found = []
    for identity in (U, O1):
        found += check(rig, identity)["portfolio"]["policy"]["results"]
        found += check(rig, identity, 5)["portfolio"]["policy"]["results"]
    reasons = [each["reason"] for each in found if each["reason"] is not None]

    assert reasons
    assert all(CODE.fullmatch(each) for each in reasons)


# T007: get_exposure (US1-AS1, AS4, AS5, AS6)


def holdings_of(result: Mapping[str, Any]) -> dict[str, Any]:
    return {each["isin"]: each for each in result["portfolio"]["holdings"]}


def test_the_exposure_of_r_is_in_percent(rig: Rig) -> None:
    found = rig.result("get_exposure")

    exposure = found["portfolio"]["exposure"]
    assert exposure["by_currency"] == [
        {"name": "DKK", "weight_pct": "100.00", "stale": False}
    ]
    assert exposure["by_region"] == [
        {"name": "DK", "weight_pct": "100.00", "stale": False}
    ]
    assert {e["name"]: e["weight_pct"] for e in exposure["by_sector"]} == {
        "Industrials": "8.00",
        "Financials": "10.00",
        "Technology": "26.00",
        "Health": "8.00",
        "unknown": "48.00",
    }
    held = holdings_of(found)
    assert held[N.isin]["weight_pct"] == "16.00"
    assert held[D.isin]["weight_pct"] == "10.00"
    assert held[B.isin]["sector"] == "unknown"
    (listing,) = held[D.isin]["listings"]
    # D cost 12,500 and is worth 10,000
    assert listing == {
        "exchange": "XCSE",
        "currency": "DKK",
        "held": True,
        "sleeve": "core_stock",
        "weight_pct": "10.00",
        "unrealised_gain_pct": "-20.00",
        "as_of": "2026-12-11",
        "stale": False,
        "reason": None,
    }
    assert [each["isin"] for each in found["portfolio"]["holdings"]][:2] == [
        B.isin,
        N.isin,
    ]
    assert found["portfolio"]["incomplete"] is False
    assert found["portfolio"]["omitted_count"] == 0
    assert found["shortened"] is None


def test_two_listings_of_one_isin_are_one_holding(documented: Documented) -> None:
    # 125 and 125 shares at 80: two listings of 10,000 each, of 110,000
    rig = build_rig(documented, held={**HELD, D2: (125, 100)})

    held = holdings_of(rig.result("get_exposure"))

    assert len(held) == 6
    assert held[D.isin]["weight_pct"] == "18.18"
    assert [each["weight_pct"] for each in held[D.isin]["listings"]] == [
        "9.09",
        "9.09",
    ]


def test_a_holding_without_a_price_is_shown_with_its_reason(
    documented: Documented,
) -> None:
    rig = build_rig(documented, held={**HELD, U: (10, 100)})
    rig.store.points = [
        each for each in rig.store.points if each.instrument_id != rig.store.ids[U]
    ]

    found = rig.result("get_exposure")

    held = holdings_of(found)[U.isin]
    assert "weight_pct" not in held
    (listing,) = held["listings"]
    assert listing["reason"] == "price_missing"
    assert "weight_pct" not in listing and "unrealised_gain_pct" not in listing
    assert found["portfolio"]["incomplete"] is True
    assert found["portfolio"]["omitted_count"] == 1


def test_more_holdings_than_the_limit_are_cut_and_counted(
    documented: Documented,
) -> None:
    rig = build_rig(documented, research_tools__max_holdings=2)

    found = rig.result("get_exposure")

    assert [each["isin"] for each in found["portfolio"]["holdings"]] == [
        B.isin,
        N.isin,
    ]
    assert found["shortened"] == {"left_out": 4, "limit": 2, "unit": "holdings"}


def test_weights_turned_off_leave_out_the_exposure_and_every_weight(
    documented: Documented,
) -> None:
    rig = build_rig(documented, privacy__share_with_models__weights=False)

    found = rig.result("get_exposure")

    assert "exposure" not in found["portfolio"]
    assert "weight_pct" not in str(found)
    assert holdings_of(found)[D.isin]["listings"][0]["unrealised_gain_pct"] == "-20.00"


@pytest.mark.parametrize("limit", [50, 3])
def test_weights_turned_off_leave_no_ranking_in_the_order_of_rows(
    documented: Documented, limit: int
) -> None:
    on = build_rig(documented, research_tools__max_holdings=limit)
    off = build_rig(
        documented,
        research_tools__max_holdings=limit,
        privacy__share_with_models__weights=False,
    )

    def listing(each: Mapping[str, Any]) -> tuple[str, str]:
        return each["isin"], each["exchange"]

    def holding_rows(rig: Rig) -> list[str]:
        found = rig.result("get_exposure")["portfolio"]["holdings"]
        return [each["isin"] for each in found]

    shown = risk(off)["portfolio"]["analytics"]
    rows = [listing(each) for each in shown["holdings"]]
    pairs = [
        (listing(each["first"]), listing(each["second"]))
        for each in shown["correlations"]
    ]
    by_weight = risk(on)["portfolio"]["analytics"]["holdings"]

    # Ordered by identity, and the limit keeps the same holdings as with weights on
    assert holding_rows(off) == sorted(holding_rows(on))
    assert rows == sorted(listing(each) for each in by_weight)
    assert pairs == sorted(pairs)
    assert all(first < second for first, second in pairs)
    # The order with weights on is by size, so the two differ on R
    assert [listing(each) for each in by_weight] != rows


def test_weights_turned_off_order_the_listings_of_a_holding_by_exchange(
    documented: Documented,
) -> None:
    rig = build_rig(documented, privacy__share_with_models__weights=False)

    for each in rig.result("get_exposure")["portfolio"]["holdings"]:
        exchanges = [listing["exchange"] for listing in each["listings"]]
        assert exchanges == sorted(exchanges)


@pytest.mark.parametrize("name", ["get_exposure", "check_policy", "get_risk"])
def test_an_empty_portfolio_has_nothing_to_measure(
    documented: Documented, name: str
) -> None:
    rig = build_rig(documented, held={})
    given = {
        "get_exposure": {},
        "check_policy": {"isin": C.isin, "exchange": None, "weight_pct": None},
        "get_risk": {"isin": None, "exchange": None},
    }[name]

    found = rig.result(name, **given)

    assert found["portfolio"]["unavailable"] == {"reason": "no_portfolio_value"}
    assert found["notes"] == ["There is nothing to measure."]


# T008: check_policy without a weight (US1-AS2)


def test_the_policy_results_of_n_are_those_of_status(rig: Rig) -> None:
    results = check(rig, N)["portfolio"]["policy"]["results"]

    assert rules(results) == {
        ("narrow_etf_cap", N.isin): {
            "rule": "narrow_etf_cap",
            "isin": N.isin,
            "exchange": "XCSE",
            "status": "over_limit_existing",
            "weight_pct": "16.00",
            "limit_pct": "15.00",
            "reason": None,
            "stale": False,
            "as_of": "2026-12-11",
        },
        ("review_drop", N.isin): {
            "rule": "review_drop",
            "isin": N.isin,
            "exchange": "XCSE",
            "status": "ok",
            "drop_pct": "0.00",
            "limit_pct": "10.00",
            "reason": None,
            "stale": False,
            "as_of": "2026-12-11",
        },
        ("opportunity_sleeve_cap", None): {
            "rule": "opportunity_sleeve_cap",
            "isin": None,
            "exchange": None,
            "status": "over_limit_existing",
            "weight_pct": "18.00",
            "limit_pct": "15.00",
            "reason": None,
            "stale": False,
            "as_of": "2026-12-11",
        },
    }


def test_both_listings_of_an_isin_are_checked(documented: Documented) -> None:
    rig = build_rig(documented, held={**HELD, D2: (125, 100)})

    results = check(rig, D)["portfolio"]["policy"]["results"]

    assert sorted((each["rule"], each["exchange"]) for each in results) == [
        ("opportunity_sleeve_cap", None),
        ("review_drop", "XCSE"),
        ("review_drop", "XNYS"),
        ("single_stock_cap", "XCSE"),
    ]
    cap = rules(results)[("single_stock_cap", D.isin)]
    assert cap["weight_pct"] == "18.18"


def test_an_instrument_not_held_has_the_portfolio_results_only(rig: Rig) -> None:
    results = check(rig, C)["portfolio"]["policy"]["results"]

    assert [each["rule"] for each in results] == ["opportunity_sleeve_cap"]


# T010: simulations (US2-AS1 to AS3, AS5 to AS7)


def weights(result: Mapping[str, Any]) -> tuple[str, str]:
    simulation = result["portfolio"]["simulation"]
    return (
        simulation["before"]["before_weight_pct"],
        simulation["after"]["after_weight_pct"],
    )


def test_a_purchase_of_10_percent_ends_at_9_09(rig: Rig) -> None:
    found = trade(rig, "simulate_purchase", C, 10)

    assert weights(found) == ("0.00", "9.09")
    assert found["portfolio"]["simulation"]["kind"] == "new_position"
    after = rules(found["portfolio"]["simulation"]["after"]["results"])
    cap = after[("single_stock_cap", C.isin)]
    # 10,000 of 110,000, a new position above its cap
    assert (cap["weight_pct"], cap["status"]) == ("9.09", "warn")
    assert after[("opportunity_sleeve_cap", None)]["weight_pct"] == "16.36"
    before = rules(found["portfolio"]["simulation"]["before"]["results"])
    assert list(before) == [("opportunity_sleeve_cap", None)]
    assert "10000" not in str(found) and "10,000" not in str(found)
    assert "journeys" not in found


def test_a_sale_of_5_percent_of_d_sells_half_of_it(rig: Rig) -> None:
    found = trade(rig, "simulate_sale", D, 5)

    assert weights(found) == ("10.00", "5.26")
    assert found["journeys"] == {
        "journey_c": {
            "part_of_holding_pct": "50.00",
            "part_of_portfolio_pct": "5.00",
        }
    }
    assert found["portfolio"]["simulation"]["kind"] == "sale"
    after = rules(found["portfolio"]["simulation"]["after"]["results"])
    assert after[("single_stock_cap", D.isin)]["weight_pct"] == "5.26"


def test_a_sale_of_all_of_n_leaves_no_result_of_it(rig: Rig) -> None:
    found = trade(rig, "simulate_sale", N, 16.00)

    assert weights(found) == ("16.00", "0.00")
    assert found["journeys"]["journey_c"]["part_of_holding_pct"] == "100.00"
    after = found["portfolio"]["simulation"]["after"]["results"]
    assert after and all(each["isin"] != N.isin for each in after)


def test_weights_off_leave_out_the_part_of_the_holding(
    documented: Documented,
) -> None:
    rig = build_rig(documented, privacy__share_with_models__weights=False)

    found = trade(rig, "simulate_sale", D, 5)

    assert found["journeys"] == {"journey_c": {"part_of_portfolio_pct": "5.00"}}
    assert "weight_pct" not in str(found)
    after = found["portfolio"]["simulation"]["after"]["results"]
    assert all({"status", "limit_pct"} <= set(each) for each in after)


@pytest.mark.parametrize("name", ["simulate_purchase", "simulate_sale"])
def test_a_trade_gives_the_concentration_and_risk_before_and_after(
    rig: Rig, name: str
) -> None:
    identity = C if name == "simulate_purchase" else D

    analytics = trade(rig, name, identity, 5)["portfolio"]["analytics"]

    assert analytics["top_n"] == 5
    for side in ("before", "after"):
        assert {
            "volatility_pct",
            "to_portfolio",
            "top_n_weight_pct",
            "effective_holdings",
        } <= set(analytics[side])
    assert "failed" not in analytics
    # B, N, D, O1 and S or O2 are 92,000 of R
    assert analytics["before"]["top_n_weight_pct"] == "92.00"


def test_buying_a_correlated_candidate_raises_volatility(rig: Rig) -> None:
    analytics = trade(rig, "simulate_purchase", C, 10)["portfolio"]["analytics"]

    before, after = analytics["before"], analytics["after"]
    assert Decimal(after["volatility_pct"]) > Decimal(before["volatility_pct"])
    assert Decimal(before["to_portfolio"]) > Decimal("0.9")


def test_a_candidate_without_prices_has_reasons_not_figures(rig: Rig) -> None:
    found = trade(rig, "simulate_purchase", U, 10)

    after = found["portfolio"]["analytics"]["after"]
    assert after["unavailable"]["volatility_pct"] == "insufficient_history"
    assert after["unavailable"]["to_portfolio"] == "insufficient_history"
    assert "volatility_pct" not in after and "to_portfolio" not in after
    results = found["portfolio"]["simulation"]["after"]["results"]
    assert "price_missing" in {each["reason"] for each in results}


def test_a_failed_effect_keeps_the_policy_results(documented: Documented) -> None:
    rig = build_rig(documented, broken=True)

    found = trade(rig, "simulate_sale", D, 5)

    assert found["portfolio"]["analytics"] == {"failed": True}
    assert found["portfolio"]["simulation"]["after"]["results"]


# T011: check_policy with a weight (US1-AS3)


@pytest.mark.parametrize("identity", [C, D], ids=["not-held", "held"])
def test_check_policy_with_a_weight_equals_the_after_results_of_a_purchase(
    rig: Rig, identity: Identity
) -> None:
    checked = check(rig, identity, 10)["portfolio"]["policy"]["results"]
    bought = trade(rig, "simulate_purchase", identity, 10)

    assert checked == bought["portfolio"]["simulation"]["after"]["results"]
    assert any(each["isin"] == identity.isin for each in checked)


# T013: get_risk without an instrument (US3-AS1, AS3)


def stored_risk(rig: Rig) -> Any:
    inputs, rebuilds, valuation = portfolio_inputs(rig.loaded, rig.sources)
    return risk_status(
        rebuilds,
        valuation,
        rig.sources.valuation,
        rig.sources.history,
        rig.sources.market,
        rig.sources.calendars,
        RiskConfig.from_settings(rig.loaded.settings, {}),
        rig.sources.clock,
    ).result


def risk(rig: Rig, identity: Identity | None = None) -> dict[str, Any]:
    isin = None if identity is None else identity.isin
    return rig.result("get_risk", isin=isin, exchange=None)


def test_the_risk_of_r(rig: Rig) -> None:
    analytics = risk(rig)["portfolio"]["analytics"]
    stored = stored_risk(rig)

    two = Decimal("0.01")
    assert analytics["volatility_pct"] == str(stored.portfolio.volatility.quantize(two))
    assert analytics["max_drawdown_pct"] == str(
        stored.portfolio.max_drawdown.quantize(two)
    )
    assert analytics["top_n_weight_pct"] == "92.00"
    # 100,000 squared over the sum of the squared values
    assert analytics["effective_holdings"] == "3.46"
    assert analytics["window"] == {
        "returns_used": 7,
        "window_asked": rig.loaded.settings.analytics.risk_window_days,
        "first": "2026-12-02",
        "last": "2026-12-11",
    }
    (beta,) = analytics["betas"]
    assert beta["exchange"] == "XCSE" and beta["beta"]
    assert analytics["weight_left_out_pct"] == "0.00"
    assert analytics["left_out"] == []
    assert len(analytics["holdings"]) == 6
    assert analytics["holdings"][0]["isin"] == B.isin
    assert {"volatility_pct", "max_drawdown_pct", "beta", "to_rest"} <= set(
        analytics["holdings"][0]
    )
    pairs = [
        frozenset((each["first"]["isin"], each["second"]["isin"]))
        for each in analytics["correlations"]
    ]
    assert len(pairs) == len(set(pairs)) == 15  # each pair of six once
    assert all(each["value"] == "1.00" for each in analytics["correlations"])


def test_a_figure_that_cannot_be_known_has_its_reason_and_the_others_stand(
    rig: Rig,
) -> None:
    rig.store.marks = {}

    analytics = risk(rig)["portfolio"]["analytics"]

    (beta,) = analytics["betas"]
    assert beta["unavailable"] == {"beta": "no_benchmark"}
    assert "beta" not in beta
    assert analytics["volatility_pct"]
    assert all(
        each["unavailable"] == {"beta": "no_benchmark"}
        for each in analytics["holdings"]
    )


def test_too_little_history_is_named_for_every_figure(documented: Documented) -> None:
    rig = build_rig(documented, analytics__min_history_days=20)

    analytics = risk(rig)["portfolio"]["analytics"]

    assert analytics["unavailable"]["volatility_pct"] == str(
        RiskReason.NO_COVERED_HOLDINGS
    )
    assert analytics["left_out"][0]["reason"] == "insufficient_history"
    assert analytics["top_n_weight_pct"] == "92.00"


def test_the_holding_rows_and_the_matrix_are_limited(documented: Documented) -> None:
    rig = build_rig(documented, research_tools__max_holdings=3)

    found = risk(rig)

    analytics = found["portfolio"]["analytics"]
    assert [each["isin"] for each in analytics["holdings"]][:2] == [B.isin, N.isin]
    assert len(analytics["holdings"]) == 3
    assert len(analytics["correlations"]) == 3
    assert found["shortened"] == {"left_out": 3, "limit": 3, "unit": "holdings"}


# T014: get_risk for an instrument (US3-AS2, R4, R5)


@pytest.mark.parametrize("identity", [D, S, O2])
def test_a_held_instrument_has_its_row_beside_the_portfolio(
    rig: Rig, identity: Identity
) -> None:
    whole = risk(rig)["portfolio"]["analytics"]

    analytics = risk(rig, identity)["portfolio"]["analytics"]

    (row,) = analytics["holdings"]
    assert row == next(
        each for each in whole["holdings"] if each["isin"] == identity.isin
    )
    assert analytics["volatility_pct"] == whole["volatility_pct"]
    assert "correlations" not in analytics


def test_a_candidate_leaves_the_portfolio_figures_alone(
    documented: Documented,
) -> None:
    # The candidate has 5 closes where the holdings have 8
    rig = build_rig(documented, candidate_days=5)
    whole = risk(rig)["portfolio"]["analytics"]

    analytics = risk(rig, C)["portfolio"]["analytics"]

    figures = ("volatility_pct", "max_drawdown_pct", "betas", "window", "left_out")
    assert {name: analytics[name] for name in figures} == {
        name: whole[name] for name in figures
    }
    assert analytics["window"]["returns_used"] == 7
    (row,) = analytics["holdings"]
    assert row["isin"] == C.isin
    assert row["window"]["returns_used"] == 4
    assert row["volatility_pct"] and row["to_rest"] and row["beta"]


def test_a_candidate_without_prices_has_the_reason_on_its_row(rig: Rig) -> None:
    (row,) = risk(rig, U)["portfolio"]["analytics"]["holdings"]

    assert row["unavailable"] == dict.fromkeys(
        ("volatility_pct", "max_drawdown_pct", "beta", "to_rest"),
        "insufficient_history",
    )


# Stale marks, price dates and escaping (REQ-007, SC-005, edge cases)


def aged(rig: Rig, identity: Identity, newest: date) -> Rig:
    """The listing has no price after `newest`."""
    number = rig.store.ids[identity]
    rig.store.points = [
        each
        for each in rig.store.points
        if each.instrument_id != number or each.as_of <= newest
    ]
    return rig


BEFORE_ALL = date(2000, 1, 1)  # so that no price is left


def test_a_stale_price_is_dated_by_its_own_day_and_marked(rig: Rig) -> None:
    aged(rig, D, date(2026, 12, 8))

    found = rig.result("get_exposure")

    held = holdings_of(found)
    (stale,) = held[D.isin]["listings"]
    (fresh,) = held[N.isin]["listings"]
    assert found["as_of"] == "2026-12-11"
    assert (stale["as_of"], stale["stale"]) == ("2026-12-08", True)
    assert (fresh["as_of"], fresh["stale"]) == ("2026-12-11", False)
    assert found["portfolio"]["stale"] is True
    exposure = found["portfolio"]["exposure"]
    assert {e["name"]: e["stale"] for e in exposure["by_sector"]} == {
        "Industrials": False,
        "Financials": True,
        "Technology": False,
        "Health": False,
        "unknown": False,
    }


def test_fresh_prices_are_not_marked_stale(rig: Rig) -> None:
    found = rig.result("get_exposure")
    analytics = rig.result("get_risk", isin=None, exchange=None)["portfolio"]

    assert found["portfolio"]["stale"] is False
    assert analytics["stale"] is False
    assert analytics["analytics"]["stale"] is False
    assert not any(each["stale"] for each in analytics["analytics"]["holdings"])


def test_the_risk_figures_of_a_stale_series_are_marked(rig: Rig) -> None:
    aged(rig, D, date(2026, 12, 8))

    analytics = rig.result("get_risk", isin=None, exchange=None)["portfolio"][
        "analytics"
    ]

    assert analytics["stale"] is True
    rows = {each["isin"]: each["stale"] for each in analytics["holdings"]}
    assert rows[D.isin] is True
    assert rows[N.isin] is False


def test_the_two_sides_of_a_trade_are_marked_stale(rig: Rig) -> None:
    aged(rig, D, date(2026, 12, 8))

    found = trade(rig, "simulate_purchase", N, 5)["portfolio"]

    assert found["analytics"]["before"]["stale"] is True
    assert found["analytics"]["after"]["stale"] is True


@pytest.mark.parametrize("name", ["simulate_purchase", "simulate_sale"])
def test_a_stale_holding_without_a_series_marks_both_sides_of_a_trade(
    documented: Documented, name: str
) -> None:
    # U has one old price: no series of risk covers it, but its value is in the
    # weights behind top-N and effective holdings
    rig = build_rig(documented, held={**HELD, U: (10, 100)})
    aged(rig, U, BEFORE_ALL).store.price(U, "2026-12-04", "50")

    analytics = trade(rig, name, N, 5)["portfolio"]["analytics"]

    assert analytics["before"]["stale"] is True
    assert analytics["after"]["stale"] is True


def test_the_portfolio_risk_keeps_the_mark_of_its_series() -> None:
    # The series alone is stale: nothing of the valuation marks this target
    risk = SimpleNamespace(
        volatility=Decimal(1),
        max_drawdown=Decimal(1),
        betas=(),
        weight_left_out=Decimal(0),
        left_out=(),
        window=None,
        stale=True,
    )
    target: dict[str, Any] = {"stale": False}

    add_portfolio_risk(target, risk, Narrowing())  # type: ignore[arg-type]

    assert target["stale"] is True


@pytest.mark.parametrize("limit", [50, 2], ids=["shown", "cut"])
def test_a_stale_holding_marks_the_weights_and_the_concentration(
    documented: Documented, limit: int
) -> None:
    # U is the smallest holding, with one old price: no series of risk covers it
    rig = build_rig(
        documented,
        held={**HELD, U: (10, 100)},
        research_tools__max_holdings=limit,
    )
    aged(rig, U, BEFORE_ALL).store.price(U, "2026-12-04", "50")

    exposure = rig.result("get_exposure")
    risk = rig.result("get_risk", isin=None, exchange=None)

    assert (U.isin in holdings_of(exposure)) is (limit == 50)
    assert exposure["portfolio"]["stale"] is True
    assert risk["portfolio"]["stale"] is True
    assert risk["portfolio"]["analytics"]["stale"] is True


def test_names_and_sectors_from_outside_are_escaped(rig: Rig) -> None:
    rig.store.facts[D] = ("stock", None, "Fin <b> & co", "80")

    found = rig.result("get_exposure")

    held = holdings_of(found)[D.isin]
    escaped = "Fin &lt;b&gt; &amp; co"
    assert held["name"] == f"Synthetic &lt;{D.isin}&gt;"
    assert held["sector"] == escaped
    names = [e["name"] for e in found["portfolio"]["exposure"]["by_sector"]]
    assert escaped in names


# Selling a holding without a value (spec, edge cases)


def test_selling_a_held_listing_without_a_price_simulates_nothing(
    documented: Documented,
) -> None:
    rig = build_rig(documented, held={**HELD, U: (10, 100)})
    aged(rig, U, BEFORE_ALL)

    found = trade(rig, "simulate_sale", U, 1)

    assert found["portfolio"]["unavailable"] == {"reason": "price_missing"}
    assert not {"simulation", "analytics"} & set(found["portfolio"])
    assert "journeys" not in found


def test_selling_the_only_holding_without_a_price_has_no_portfolio_value(
    documented: Documented,
) -> None:
    rig = build_rig(documented, held={U: (10, 100)})
    aged(rig, U, BEFORE_ALL)

    found = trade(rig, "simulate_sale", U, 1)

    assert found["portfolio"]["unavailable"] == {"reason": "no_portfolio_value"}
    assert not {"simulation", "analytics"} & set(found["portfolio"])
    assert "journeys" not in found


# Which listing the envelope names (contract)


def test_of_two_held_listings_check_policy_names_the_first(
    documented: Documented,
) -> None:
    rig = build_rig(documented, held={**HELD, D2: (125, 100)})

    assert check(rig, D)["instrument"]["exchange"] == "XCSE"


def test_check_policy_names_the_one_held_of_several_listings(
    documented: Documented,
) -> None:
    others = {each: row for each, row in HELD.items() if each != D}
    rig = build_rig(documented, held={**others, D2: (125, 100)})

    assert check(rig, D)["instrument"]["exchange"] == "XNYS"
