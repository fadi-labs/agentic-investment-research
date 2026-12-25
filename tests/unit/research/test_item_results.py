"""The typed results of an item (spec 029, data-model.md, REQ-015, US4-AS9)."""

import dataclasses
import typing
from datetime import UTC, date, datetime
from decimal import Decimal

from agentic_investment_research.application.log_fields import safe_fields
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
)
from agentic_investment_research.domain.research.critic_loop import (
    Issue,
    IssueType,
    Verdict,
)
from agentic_investment_research.domain.research.item_results import (
    Critique,
    Fact,
    ItemAccepted,
    ItemBlocked,
    ItemFacts,
    ItemInsufficient,
    ItemResult,
    RunResult,
    RunSummary,
    SourceLink,
    Stage,
)
from agentic_investment_research.domain.research.research import (
    CallMeta,
    Finding,
    Gap,
    HoldingKind,
    InstrumentProfile,
    Reason,
    Trigger,
)

SECRET = "MADE-UP ISSUE DETAIL 4242"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)


def meta(agent: str = "research") -> CallMeta:
    return CallMeta(agent, "1", "h", "1", "i", 1, 0, "completed")


def facts() -> ItemFacts:
    return ItemFacts(
        trigger=Trigger(
            "t-1",
            "DK0000000001",
            "review_drop",
            {"change_pct": Decimal("-12.5")},
            NOW,
            HoldingKind.HOLDING,
        ),
        profile=InstrumentProfile(
            "Made-up A/S", "DK0000000001", "XCSE", "DKK", "stock"
        ),
        facts=(Fact("close", Decimal("91.5"), "DKK", NOW, "bar:1"),),
        links=(SourceLink("news", "news:1", NOW),),
        gaps=(Gap("get_technicals", "indicators", "unavailable"),),
    )


def critique() -> Critique:
    return Critique(Verdict.REVISE, (Issue(IssueType.STALE_DATA, SECRET),))


def every_result() -> list[ItemResult]:
    return [
        ItemAccepted(
            "t-1",
            object(),
            (critique(),),
            1,
            (meta(),),
            facts(),
            object(),
            CategoryDecision(Category.WATCH, Category.WATCH, (), (), ()),
            (),
            date(2026, 12, 11),
        ),
        ItemInsufficient(
            "t-1",
            Stage.CRITIC,
            (Finding(Reason.CRITIC_REJECTED, "issues"),),
            (IssueType.STALE_DATA,),
            1,
            (meta(),),
            facts(),
        ),
        ItemBlocked("t-1", Stage.RESEARCH, ("jailbreak",), (meta(),), facts()),
    ]


def test_the_result_set_is_closed() -> None:
    kinds = {
        typing.get_origin(each) or each
        for each in typing.get_args(ItemResult.__value__)
    }
    assert kinds == {
        ItemAccepted,
        ItemInsufficient,
        ItemBlocked,
    }
    assert {each.value for each in Stage} == {
        "research",
        "critic",
        "assessor",
        "workflow",
    }


def test_no_field_of_a_non_accepted_result_can_hold_model_text() -> None:
    allowed = {
        "item_id": str,
        "stage": Stage,
        "reasons": tuple[Finding, ...],
        "issue_types": tuple[IssueType, ...],
        "rounds": int,
        "calls": tuple[CallMeta, ...],
        "facts": ItemFacts,
        "categories": tuple[str, ...],
    }
    for kind in (ItemInsufficient, ItemBlocked):
        hints = typing.get_type_hints(kind)
        assert hints
        for name, hint in hints.items():
            assert allowed[name] == hint, (kind.__name__, name)


def test_repr_of_every_type_shows_no_detail_or_result() -> None:
    shown = [repr(each) for each in every_result()]
    shown += [repr(critique()), repr(Issue(IssueType.OTHER, SECRET)), repr(facts())]
    for text in shown:
        assert SECRET not in text
    assert "object object" not in repr(every_result()[0])


def test_facts_repr_holds_counts_not_figures_or_identity() -> None:
    text = repr(facts())
    assert "DK0000000001" not in text
    assert "91.5" not in text
    assert "Made-up" not in text


def test_a_run_result_keeps_the_order_and_the_totals() -> None:
    summary = RunSummary(3, 1, 1, 1, 10, 100, 50, 7, 4, 6, 0)
    result = RunResult(tuple(every_result()), summary)
    assert [type(each) for each in result.results] == [
        ItemAccepted,
        ItemInsufficient,
        ItemBlocked,
    ]
    assert result.summary.items == 3


def test_issue_details_are_the_only_model_text_and_they_are_in_critiques() -> None:
    names = {
        kind.__name__: [each.name for each in dataclasses.fields(kind)]
        for kind in (Critique, Issue)
    }
    assert names == {"Critique": ["verdict", "issues"], "Issue": ["type", "detail"]}


def test_the_new_reasons_pass_the_log_field_list_without_a_second_list() -> None:
    for reason in (
        Reason.CRITIC_REJECTED,
        Reason.CRITIQUE_INVALID,
        Reason.WORKFLOW_FAILED,
    ):
        fields = safe_fields({"reason": reason.value}, {"reason"})
        assert fields == {"reason": reason.value}
    assert safe_fields({"reason": "made_up_reason"}, {"reason"}) == {}
