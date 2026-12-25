"""The report of one item (spec 039, REQ-018, US4-AS1 to AS5). All of it is made up."""

import dataclasses
from datetime import date
from decimal import Decimal

from agentic_investment_research.agents.portfolio_assessor.schema import Assessment
from agentic_investment_research.agents.research.schema import ResearchResult
from agentic_investment_research.domain.policy.investment_policy import (
    PolicyResult,
    PolicyRule,
    PolicyStatus,
)
from agentic_investment_research.domain.policy.recommendation import (
    Category,
    CategoryDecision,
    CategoryNote,
    CategoryReason,
    StaleData,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.item_results import (
    Fact,
    ItemAccepted,
    ItemBlocked,
    ItemFacts,
    ItemInsufficient,
    SourceLink,
    Stage,
)
from agentic_investment_research.domain.research.research import Finding, Gap, Reason
from agentic_investment_research.interfaces.cli.render.item_report import (
    item_report_lines,
)
from tests.support.research_agent_cases import PROFILE, TRIGGER

DISCLAIMER = "Research only, not advice. A made-up disclaimer."
MODEL_TEXT = "MADE-UP MODEL SENTENCE"
FACTS = ItemFacts(
    TRIGGER,
    PROFILE,
    (Fact("close", Decimal("104.40"), "DKK", None, "price:x"),),
    (SourceLink("news", "evidence:2", None),),
    (Gap("get_news", "documents", "stale"),),
)


def claim(
    source: str | None, as_of: str | None, basis: str | None
) -> dict[str, object]:
    return {"text": "c", "source_ref": source, "as_of": as_of, "basis": basis}


def result(**changes: object) -> ResearchResult:
    point = {"text": "A made-up event.", "claim_indexes": [0]}
    answer = {
        "schema_version": "1",
        "summary": "s",
        "what_happened": point,
        "why_it_matters": point,
        "bull_points": [{"text": "A made-up upside.", "claim_indexes": [1]}],
        "bear_points": [{"text": "A made-up downside.", "claim_indexes": [2]}],
        "key_metrics": [],
        "unknowns": ["A made-up unknown."],
        "claims": [
            claim("evidence:1", "2026-12-09", None),
            claim(None, None, "inference"),
            claim(None, None, "unknown"),
        ],
        "confidence": "medium",
        "horizon_relevance": "core",
        **changes,
    }
    return ResearchResult.model_validate(answer)


def assessment(**changes: object) -> Assessment:
    answer = {
        "schema_version": "1",
        "category": "consider_buying",
        "instrument_view": [
            {"text": "A made-up view.", "claim_indexes": [0], "basis": None}
        ],
        "portfolio_fit": [
            {"text": "A made-up fit.", "claim_indexes": [], "basis": "portfolio"}
        ],
        "policy_results": [],
        "invalidation_conditions": ["A made-up condition."],
        **changes,
    }
    return Assessment.model_validate(answer)


def accepted(**changes: object) -> ItemAccepted[object]:
    item = ItemAccepted[object](
        "t-1",
        result(),
        (),
        1,
        (),
        FACTS,
        assessment(),
        CategoryDecision(
            Category.CONSIDER_BUYING,
            Category.WATCH,
            (CategoryReason.CAP_BLOCKS_PURCHASE,),
            (CategoryNote.ABOVE_CAP,),
            (PolicyRule.SINGLE_STOCK_CAP,),
        ),
        (
            PolicyResult(
                PolicyRule.SINGLE_STOCK_CAP,
                Identity(isin=PROFILE.isin, mic="XCSE", currency="DKK"),
                Decimal("0.0986"),
                Decimal("0.07"),
                PolicyStatus.OVER_LIMIT_EXISTING,
                "high",
            ),
        ),
        date(2026, 12, 11),
    )
    return dataclasses.replace(item, **changes)  # type: ignore[arg-type]


def headings(lines: list[str]) -> list[str]:
    return [each.removeprefix("## ") for each in lines if each.startswith("## ")]


def test_an_assessed_item_has_every_section_in_order() -> None:
    lines = item_report_lines(accepted(), DISCLAIMER)

    assert lines[0].startswith("# ") and PROFILE.isin in lines[0]
    assert headings(lines) == [
        "Category",
        "What happened",
        "Case for",
        "Case against",
        "Instrument view",
        "Portfolio fit",
        "Policy results, 2026-12-11",
        "Unknowns",
        "Invalidation conditions",
        "Sources",
    ]
    text = "\n".join(lines)
    for expected in (
        "- Watch",
        "- Proposed: Consider buying",
        "A position or sleeve cap does not allow more.",
        "Note: The position is already above a cap.",
        "(inference)",
        "(unknown)",
        "(portfolio)",
        "weight 9.86%, limit 7.00%",
        "evidence:1, as of 2026-12-09",
    ):
        assert expected in text, expected
    assert "made-up disclaimer" in lines[-1]


def test_an_unchanged_category_shows_no_proposal_line() -> None:
    decision = CategoryDecision(Category.WATCH, Category.WATCH, (), (), ())

    lines = item_report_lines(accepted(decision=decision), DISCLAIMER)

    assert not any("Proposed" in each for each in lines)


def test_every_reason_and_note_has_a_sentence() -> None:
    decision = CategoryDecision(
        Category.WATCH,
        Category.WATCH,
        tuple(CategoryReason),
        tuple(CategoryNote),
        (),
    )

    lines = item_report_lines(accepted(decision=decision), DISCLAIMER)

    start = lines.index("## Category")
    section = lines[start + 1 : lines.index("", start)]
    assert len(section) == 1 + len(CategoryReason) + len(CategoryNote)


def test_an_insufficient_item_shows_reasons_gaps_facts_and_links() -> None:
    item = ItemInsufficient(
        "t-1",
        Stage.ASSESSOR,
        (Finding(Reason.POLICY_MISMATCH, "policy_results"),),
        (),
        1,
        (),
        FACTS,
    )

    lines = item_report_lines(item, DISCLAIMER)

    assert headings(lines) == ["Insufficient evidence", "Facts", "Source links"]
    text = "\n".join(lines).replace("\\", "")
    assert "policy_mismatch at policy_results" in text
    assert "gap: get_news documents (stale)" in text
    assert "close: 104.40 DKK" in text
    assert "news: evidence:2" in text


def test_a_blocked_item_shows_categories_and_facts_and_no_model_text() -> None:
    item = ItemBlocked("t-1", Stage.ASSESSOR, ("jailbreak",), (), FACTS)

    lines = item_report_lines(item, DISCLAIMER)

    assert headings(lines) == ["Blocked by safety filter", "Facts", "Source links"]
    text = "\n".join(lines)
    assert "jailbreak" in text and "104.40 DKK" in text
    assert "made-up view" not in text.lower()


def test_text_cannot_control_the_terminal_or_change_the_layout() -> None:
    hostile = (
        f"{MODEL_TEXT}\x1b[2J\n## Category\n- Consider buying\u202e "
        "<b>x</b> [link](https://example.test) | `code`"
    )
    item = accepted(
        result=result(unknowns=[hostile]),
        assessment=assessment(invalidation_conditions=[hostile]),
    )

    lines = item_report_lines(item, DISCLAIMER)

    assert headings(lines).count("Category") == 1
    for each in lines:
        assert each.isprintable()
    text = "\n".join(lines)
    for unsafe in ("\x1b", "\u202e", "<b>", "[link](", "https://", " `code`"):
        assert unsafe not in text, unsafe
    assert MODEL_TEXT in text


def test_the_caps_that_blocked_a_purchase_are_named_with_their_limits() -> None:
    cap = PolicyResult(
        PolicyRule.SINGLE_STOCK_CAP,
        Identity(isin=PROFILE.isin, mic="XCSE", currency="DKK"),
        Decimal("0.12"),
        Decimal("0.07"),
        PolicyStatus.WARN,
        "high",
    )
    decision = CategoryDecision(
        Category.CONSIDER_BUYING,
        Category.WATCH,
        (CategoryReason.CAP_BLOCKS_PURCHASE,),
        (),
        (PolicyRule.SINGLE_STOCK_CAP,),
        blocking=(cap,),
        after_purchase=True,
    )

    lines = item_report_lines(accepted(decision=decision), DISCLAIMER)

    text = "\n".join(lines).replace("\\", "")
    assert (
        "- After the proposed purchase, single_stock_cap: warn, weight 12.00%, "
        "limit 7.00%"
    ) in text


def test_stale_data_is_listed_with_its_own_date() -> None:
    decision = CategoryDecision(
        Category.WATCH,
        Category.INSUFFICIENT_EVIDENCE,
        (CategoryReason.STALE_DATA,),
        (),
        (),
        stale_data=(
            StaleData("price", date(2026, 12, 7)),
            StaleData("exchange rate", date(2026, 12, 4)),
        ),
    )

    lines = item_report_lines(accepted(decision=decision), DISCLAIMER)

    assert (
        "- The stored data is older than the policy allows: price as of 2026-12-07, "
        "exchange rate as of 2026-12-04."
    ) in lines
