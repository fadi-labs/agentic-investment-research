"""The category rules of brd/02 (spec 039, contracts/category-rules.md).

Caps come from the real `evaluate_policy` and `simulate_purchase` over a made-up
portfolio; expected categories are those of the contract's table. No model, no database.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from itertools import product
from typing import Any

import pytest

from agentic_investment_research.domain.market.market_data import Freshness
from agentic_investment_research.domain.performance.figures import (
    Missing,
    PriceUsed,
    ValuationReason,
)
from agentic_investment_research.domain.performance.valuation import (
    Coverage,
    HoldingValue,
    PortfolioValue,
    Valuation,
)
from agentic_investment_research.domain.policy.investment_policy import (
    InvestmentPolicy,
    PolicyEvaluation,
    PolicyEvaluationInput,
    PolicyRule,
    PolicyStatus,
    evaluate_policy,
    simulate_purchase,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
    CategoryInputs,
    CategoryNote,
    CategoryReason,
    claim_refs,
    decide_category,
)
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import PositionState
from agentic_investment_research.domain.research.research_checks import (
    ClaimShape,
    PointShape,
    ReferenceInfo,
    ResultShape,
    ToolEvidence,
)

ON = date(2026, 12, 11)
BIG = Identity(isin="DK0000000019", mic="XCSE", currency="DKK")
SMALL = Identity(isin="DK0000000027", mic="XCSE", currency="DKK")
FILLER = Identity(isin="DK0000000035", mic="XCSE", currency="DKK")
NEW = Identity(isin="DK0000000043", mic="XCSE", currency="DKK")


def test_the_values_of_the_enums() -> None:
    assert [each.value for each in Category] == [
        "no_action",
        "watch",
        "review",
        "consider_buying",
        "consider_reducing",
        "insufficient_evidence",
    ]
    assert [each.value for each in CategoryReason] == [
        "stale_data",
        "missing_data",
        "cap_blocks_purchase",
        "cap_unavailable",
        "paper_sleeve",
        "no_sourced_reason",
        "no_sourced_event",
        "no_fired_rule",
        "not_held",
        "rule_fired",
    ]
    assert [each.value for each in CategoryNote] == [
        "above_cap",
        "cap_not_checked_for_size",
        "review_drop_fired",
    ]


def price(close: str) -> PriceUsed:
    return PriceUsed(Decimal(close), "DKK", ON, "eodhd", Freshness.FRESH)


def holding(identity: Identity, value: str, total: str, kind: str) -> HoldingValue:
    amount = Amount(Decimal(value), "DKK")
    return HoldingValue(
        identity,
        ReferenceFields(type=kind, etf_kind="broad" if kind == "etf" else None),
        Decimal(value),
        (),
        price("1"),
        None,
        amount,
        amount,
        Decimal(value) / Decimal(total),
        amount,
        amount,
        amount,
        Decimal(0),
        amount,
        amount,
        False,
    )


def policy(scope: str = "new_positions", mode: str = "paper") -> InvestmentPolicy:
    return InvestmentPolicy(
        max_single_stock_weight=Decimal("0.10"),
        max_broad_etf_weight=None,
        max_narrow_etf_weight=Decimal("0.15"),
        opportunity_sleeve_cap=Decimal("0.15"),
        opportunity_sleeve_mode=mode,
        review_drop_threshold=Decimal("0.10"),
        review_drop_basis={
            "core": "purchase_price",
            "core_stock": "purchase_price",
            "opportunity": "purchase_price",
        },
        max_data_age_trading_days=1,
        limit_scope=scope,
        settings_hash="h",
        settings_version=1,
    )


def inputs(
    scope: str = "new_positions",
    *,
    big: str = "20",
    small: str = "5",
    small_sleeve: str = "core_stock",
    cost: str = "1",
    empty: bool = False,
    new_type: str | None = "stock",
    new_sleeve: str = "core_stock",
) -> PolicyEvaluationInput:
    """A portfolio of 100: BIG, SMALL and a broad ETF. `cost` is BIG's and SMALL's
    average cost against a price of 1, so a cost above 1.12 fires the review rule."""
    total = "100"
    filler = str(100 - Decimal(big) - Decimal(small))
    holdings = (
        ()
        if empty
        else (
            holding(BIG, big, total, "stock"),
            holding(SMALL, small, total, "stock"),
            holding(FILLER, filler, total, "etf"),
        )
    )
    value: Any = Amount(Decimal(0 if empty else 100), "DKK")
    valuation = Valuation(
        on=ON,
        base="DKK",
        settings_hash="h",
        holdings=holdings,
        portfolio=PortfolioValue(value, Coverage()),
        cash=(),
        returns=None,  # type: ignore[arg-type]
        exposure=(),
        concentration=Missing(ValuationReason.NO_PORTFOLIO_VALUE),
        concentration_n=5,
        income=None,  # type: ignore[arg-type]
        unavailable=(),
        stale_values=0,
    )
    positions = tuple(
        PositionState(
            each.instrument,
            ON,
            each.quantity,
            Amount(each.quantity, "DKK"),
            Amount(each.quantity, "DKK"),
            Amount(
                each.quantity * Decimal("1" if each.instrument == FILLER else cost),
                "DKK",
            ),
        )
        for each in holdings
    )
    references = {each.instrument: each.reference for each in holdings}
    references[NEW] = ReferenceFields(type=new_type)
    return PolicyEvaluationInput(
        on=ON,
        base_currency="DKK",
        policy=policy(scope),
        valuation=valuation,
        positions=positions,
        reference_fields=references,
        sleeves={
            BIG: "core_stock",
            SMALL: small_sleeve,
            FILLER: "core",
            NEW: new_sleeve,
        },
    )


def evaluations(
    listing: Identity, amount: str | None, data: PolicyEvaluationInput
) -> tuple[PolicyEvaluation, PolicyEvaluation | None]:
    current = evaluate_policy(data)
    if amount is None:
        return current, None
    simulated = simulate_purchase(
        data,
        listing,
        Amount(Decimal(amount), "DKK"),
        candidate_price=price("1"),
    )
    return current, simulated.after


def make(
    proposed: str,
    listing: Identity = SMALL,
    *,
    amount: str | None = None,
    held: bool | None = None,
    sleeve: str | None = "core_stock",
    mode: str = "paper",
    stale: bool = False,
    price_missing: bool = False,
    events: int = 1,
    reasons: int = 1,
    reduce: int | None = None,
    min_sources: int = 1,
    has_gap: bool = True,
    **portfolio: Any,
) -> CategoryInputs:
    data = inputs(**portfolio)
    current, after = evaluations(listing, amount, data)
    refs = lambda name, count: frozenset(f"{name}:{n}" for n in range(count))  # noqa: E731
    return CategoryInputs(
        proposed=Category(proposed),
        held=listing != NEW if held is None else held,
        sleeve=sleeve,
        current=current,
        after=after,
        listing=listing,
        stale=stale,
        price_missing=price_missing,
        event_refs=refs("event", events),
        buy_reason_refs=refs("buy", reasons),
        reduce_reason_refs=refs("cut", reasons if reduce is None else reduce),
        min_sources=min_sources,
        opportunity_mode=mode,
        has_gap=has_gap,
    )


def decided(proposed: str, listing: Identity = SMALL, **more: Any) -> CategoryDecision:
    return decide_category(make(proposed, listing, **more))


def got(decision: CategoryDecision) -> tuple[str, list[str]]:
    return decision.category.value, [each.value for each in decision.reasons]


# -- Caps (US1-AS1 to AS3, AS6) -----------------------------------------------------------


def test_a_new_position_above_its_cap_is_watched_naming_the_cap() -> None:
    decision = decided("consider_buying", NEW, amount="30")

    assert got(decision) == ("watch", ["cap_blocks_purchase"])
    assert decision.rules == (PolicyRule.SINGLE_STOCK_CAP,)
    assert decision.proposed is Category.CONSIDER_BUYING


def test_a_top_up_above_the_cap_is_allowed_under_new_positions() -> None:
    for amount in (None, "1"):
        decision = decided("consider_buying", BIG, amount=amount)

        assert got(decision) == ("consider_buying", [])
        assert decision.notes == (CategoryNote.ABOVE_CAP,)


def test_under_all_positions_a_top_up_that_would_end_above_a_cap_is_watched() -> None:
    decision = decided("consider_buying", SMALL, amount="20", scope="all_positions")

    assert got(decision) == ("watch", ["cap_blocks_purchase"])


@pytest.mark.parametrize("amount", [None, "1"])
def test_under_all_positions_a_holding_above_its_cap_is_blocked_and_then_reviewed(
    amount: str | None,
) -> None:
    # A current breach is also a fired rule, which raises the downgrade (REQ-012)
    decision = decided("consider_buying", BIG, amount=amount, scope="all_positions")

    assert got(decision) == ("review", ["cap_blocks_purchase", "rule_fired"])


def test_a_purchase_inside_the_caps_stays() -> None:
    assert got(decided("consider_buying", NEW, amount="3")) == ("consider_buying", [])
    assert got(decided("consider_buying", SMALL, amount="1")) == ("consider_buying", [])


def test_a_new_position_without_a_size_stands_and_says_it_was_not_checked() -> None:
    decision = decided("consider_buying", NEW)

    assert got(decision) == ("consider_buying", [])
    assert decision.notes == (CategoryNote.CAP_NOT_CHECKED_FOR_SIZE,)


def test_an_unknown_instrument_type_gives_insufficient_evidence() -> None:
    decision = decided("consider_buying", NEW, amount="3", new_type=None)

    assert got(decision) == ("insufficient_evidence", ["cap_unavailable"])


@pytest.mark.parametrize("amount", [None, "3"])
def test_an_empty_portfolio_cannot_pass_the_cap_checks(amount: str | None) -> None:
    data = make("consider_buying", NEW, empty=True)
    if amount is not None:  # no value to take a share of, so there is no `after`
        data = replace(data, after=None)

    assert got(decide_category(data)) == (
        "insufficient_evidence",
        ["cap_unavailable"],
    )


def test_a_held_instrument_without_a_cap_result_is_insufficient() -> None:
    data = make("consider_buying", NEW, held=True)

    assert got(decide_category(data)) == (
        "insufficient_evidence",
        ["cap_unavailable"],
    )


def test_the_sleeve_cap_counts_only_for_an_opportunity_candidate() -> None:
    # A sleeve full of BIG: 20 against a cap of 15, under all_positions a breach
    over = dict(
        scope="all_positions",
        big="9",
        small="9",
        small_sleeve="opportunity",
        mode="live",
    )
    core = decided("consider_buying", BIG, sleeve="core_stock", **over)
    opportunity = decided(
        "consider_buying",
        SMALL,
        sleeve="opportunity",
        amount="9",
        **{**over, "small": "8"},
    )

    assert got(core) == ("consider_buying", [])
    assert got(opportunity) == ("watch", ["cap_blocks_purchase"])
    assert PolicyRule.OPPORTUNITY_SLEEVE_CAP in opportunity.rules


# -- Sleeve, data and sources (US1-AS4, AS5, AS7 to AS10) ---------------------------------


def test_a_paper_sleeve_is_watched() -> None:
    decision = decided(
        "consider_buying", SMALL, sleeve="opportunity", small_sleeve="opportunity"
    )

    assert got(decision) == ("watch", ["paper_sleeve"])


def test_a_live_sleeve_is_not_held_back() -> None:
    decision = decided(
        "consider_buying",
        SMALL,
        sleeve="opportunity",
        small_sleeve="opportunity",
        mode="live",
    )

    assert got(decision) == ("consider_buying", [])


@pytest.mark.parametrize(("events", "expected"), [(1, ("watch",)), (0, ("no_action",))])
def test_buying_needs_a_sourced_reason(events: int, expected: tuple[str]) -> None:
    decision = decided("consider_buying", reasons=0, events=events)

    assert got(decision) == (expected[0], ["no_sourced_reason"])


@pytest.mark.parametrize(
    "proposed",
    [each.value for each in Category],
)
def test_stale_or_missing_data_gives_insufficient_evidence(proposed: str) -> None:
    assert got(decided(proposed, stale=True)) == (
        "insufficient_evidence",
        ["stale_data"],
    )
    assert got(decided(proposed, price_missing=True)) == (
        "insufficient_evidence",
        ["missing_data"],
    )
    assert got(decided(proposed, stale=True, price_missing=True)) == (
        "insufficient_evidence",
        ["stale_data", "missing_data"],
    )


@pytest.mark.parametrize(("events", "expected"), [(1, "watch"), (0, "no_action")])
def test_a_review_without_a_fired_rule_falls_back(events: int, expected: str) -> None:
    assert got(decided("review", events=events)) == (expected, ["no_fired_rule"])


@pytest.mark.parametrize(("events", "expected"), [(1, "watch"), (0, "no_action")])
def test_reducing_needs_a_reason_or_a_breach(events: int, expected: str) -> None:
    decision = decided("consider_reducing", reduce=0, events=events)

    assert got(decision) == (expected, ["no_sourced_reason"])


def test_reducing_stays_with_a_reason_or_with_a_breach() -> None:
    assert got(decided("consider_reducing")) == ("consider_reducing", [])
    breach = decided("consider_reducing", BIG, reduce=0, scope="all_positions")

    assert breach.category is Category.CONSIDER_REDUCING


def test_reducing_an_instrument_that_is_not_held_falls_back() -> None:
    assert got(decided("consider_reducing", NEW)) == ("watch", ["not_held"])
    assert got(decided("consider_reducing", NEW, reduce=0)) == (
        "watch",
        ["not_held", "no_sourced_reason"],
    )


def test_a_watch_needs_a_sourced_event() -> None:
    assert got(decided("watch", events=0)) == ("no_action", ["no_sourced_event"])
    assert got(decided("watch")) == ("watch", [])


@pytest.mark.parametrize("proposed", ["consider_buying", "consider_reducing", "watch"])
def test_nothing_rests_on_technicals_alone(proposed: str) -> None:
    # Technicals make no event and no reason, so the sets are empty
    decision = decided(proposed, events=0, reasons=0)

    assert decision.category is Category.NO_ACTION


def test_min_sources_sets_how_many_count() -> None:
    assert got(decided("watch", events=1, min_sources=2))[0] == "no_action"
    assert got(decided("watch", events=2, min_sources=2))[0] == "watch"
    assert got(decided("consider_buying", reasons=1, events=2, min_sources=2)) == (
        "watch",
        ["no_sourced_reason"],
    )


def test_a_proposal_of_insufficient_evidence_stays_and_says_a_gap() -> None:
    assert got(decided("insufficient_evidence")) == (
        "insufficient_evidence",
        ["missing_data"],
    )
    assert got(decided("no_action")) == ("no_action", [])


def test_every_reason_is_listed_and_the_lowest_result_wins() -> None:
    watch = decided(
        "consider_buying",
        NEW,
        amount="30",
        sleeve="opportunity",
        new_sleeve="opportunity",
    )
    lowest = decided("consider_buying", NEW, amount="30", reasons=0, events=0)
    unavailable = decided(
        "consider_buying", NEW, amount="3", reasons=0, events=0, new_type=None
    )

    assert got(watch) == ("watch", ["cap_blocks_purchase", "paper_sleeve"])
    assert got(lowest) == ("no_action", ["no_sourced_reason", "cap_blocks_purchase"])
    assert got(unavailable) == (
        "insufficient_evidence",
        ["no_sourced_reason", "cap_unavailable"],
    )


# -- The fired rule (US1-AS11, AS12) ------------------------------------------------------


@pytest.mark.parametrize("proposed", ["no_action", "watch"])
def test_a_fired_review_raises_to_review(proposed: str) -> None:
    decision = decided(proposed, cost="2")

    assert got(decision) == ("review", ["rule_fired"])
    assert decision.rules == (PolicyRule.REVIEW_DROP,)
    assert decision.proposed.value == proposed


def test_a_breach_under_all_positions_is_a_fired_rule() -> None:
    decision = decided("watch", BIG, scope="all_positions")

    assert got(decision) == ("review", ["rule_fired"])
    assert decision.rules == (PolicyRule.SINGLE_STOCK_CAP,)


def test_a_downgrade_is_raised_too() -> None:
    decision = decided("consider_buying", cost="2", reasons=0)

    assert got(decision) == ("review", ["no_sourced_reason", "rule_fired"])


def test_insufficient_evidence_is_never_raised() -> None:
    assert decided("insufficient_evidence", cost="2").category is (
        Category.INSUFFICIENT_EVIDENCE
    )
    assert decided("watch", cost="2", stale=True).category is (
        Category.INSUFFICIENT_EVIDENCE
    )


def test_a_review_of_a_fired_rule_stays_with_the_rule() -> None:
    decision = decided("review", cost="2")

    assert got(decision) == ("review", [])
    assert decision.rules == (PolicyRule.REVIEW_DROP,)


_RANK = {
    Category.INSUFFICIENT_EVIDENCE: 0,
    Category.NO_ACTION: 1,
    Category.WATCH: 2,
}


def test_no_other_input_raises_a_proposal_and_equal_input_gives_equal_output() -> None:
    axes: Mapping[str, tuple[Any, ...]] = {
        "listing": (SMALL, BIG, NEW),
        "amount": (None, "30"),
        "scope": ("new_positions", "all_positions"),
        "cost": ("1", "2"),
        "events": (0, 1),
        "reasons": (0, 1),
        "stale": (False, True),
    }
    for proposed in Category:
        for values in product(*axes.values()):
            chosen = dict(zip(axes, values, strict=True))
            data = make(proposed.value, chosen.pop("listing"), **chosen)
            decision = decide_category(data)

            assert decide_category(data) == decision
            if decision.category is proposed:
                continue
            if decision.category is Category.REVIEW:
                assert CategoryReason.RULE_FIRED in decision.reasons
                continue
            assert decision.category in _RANK, (proposed, chosen)
            assert _RANK[decision.category] <= _RANK.get(proposed, 3)


# -- The sourced references (R6) ----------------------------------------------------------


def shape(
    *refs: str | None, bull: tuple[int, ...], bear: tuple[int, ...]
) -> ResultShape:
    claims = tuple(
        ClaimShape("t", ref, None, None if ref else "inference") for ref in refs
    )
    point = PointShape("", ())
    return ResultShape(
        "",
        point,
        point,
        (PointShape("", bull),),
        (PointShape("", bear),),
        (),
        (),
        claims,
    )


def evidence(**tools: str) -> ToolEvidence:
    return ToolEvidence(
        references={
            ref: ReferenceInfo(tool, "2026-12-10") for ref, tool in tools.items()
        }
    )


def test_events_and_reasons_come_from_the_tool_of_the_source() -> None:
    found = evidence(
        filing="get_recent_filings",
        announcement="get_announcements",
        news="get_news",
        figure="get_fundamentals_summary",
        trigger="trigger",
        price="get_price_history",
        technical="get_technicals",
        identity="instrument",
    )
    refs = [
        "filing",
        "announcement",
        "news",
        "figure",
        "trigger",
        "price",
        "technical",
        "identity",
        "news",
        None,
    ]
    every = tuple(range(len(refs)))

    events, buy, reduce = claim_refs(shape(*refs, bull=every, bear=(3, 4, 5)), found)

    assert events == {"filing", "announcement", "news"}
    assert buy == {"filing", "announcement", "news", "figure"}
    assert reduce == {"figure"}


def test_a_claim_that_no_point_cites_is_no_reason() -> None:
    events, buy, reduce = claim_refs(
        shape("news", bull=(), bear=(7,)), evidence(news="get_news")
    )

    assert events == {"news"}
    assert buy == set() and reduce == set()


def test_a_blocked_purchase_keeps_the_caps_that_blocked_it() -> None:
    decision = decided("consider_buying", NEW, amount="20")

    (cap,) = decision.blocking
    assert cap.rule is PolicyRule.SINGLE_STOCK_CAP
    assert cap.status is PolicyStatus.WARN
    assert decision.after_purchase


def test_a_buy_that_stands_after_a_review_drop_says_so() -> None:
    dropped = make("consider_buying", BIG)
    fired = replace(
        dropped.current,
        results=tuple(
            replace(each, status=PolicyStatus.WARN)
            if each.rule is PolicyRule.REVIEW_DROP
            else each
            for each in dropped.current.results
        ),
    )

    decision = decide_category(replace(dropped, current=fired))

    assert decision.category is Category.CONSIDER_BUYING
    assert CategoryNote.REVIEW_DROP_FIRED in decision.notes


def test_a_given_size_that_could_not_be_simulated_is_not_called_missing() -> None:
    data = replace(make("consider_buying", NEW), size_given=True, after=None)

    decision = decide_category(data)

    assert CategoryNote.CAP_NOT_CHECKED_FOR_SIZE not in decision.notes
    assert got(decision) == ("insufficient_evidence", ["cap_unavailable"])
