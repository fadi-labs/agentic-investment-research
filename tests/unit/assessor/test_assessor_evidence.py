"""What the assessor tools and the research result give as evidence (spec 039, R5).

The payloads are those of the real five tools over the made-up portfolio R. No database,
no model.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.assessor.assessor_evidence import (
    assessor_evidence,
    cited_evidence,
)
from agentic_investment_research.domain.research.research_checks import (
    Evidenced,
    ReferenceInfo,
    ToolEvidence,
    ZoneEvidence,
    check_texts,
)
from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
)
from tests.support.assessor_cases import MARKET, C, D, Rig, build_rig
from tests.support.research_fakes import shipped_settings


@pytest.fixture(scope="module")
def rig() -> Rig:
    return build_rig(shipped_settings())


def named(isin: str, **more: Any) -> dict[str, Any]:
    return {"isin": isin, "exchange": None, **more}


CALLS = (
    ("get_exposure", {}),
    ("check_policy", named(D.isin, weight_pct=None)),
    ("get_risk", named(D.isin)),
    ("simulate_purchase", named(C.isin, weight_pct=10)),
    ("simulate_sale", named(D.isin, weight_pct=5)),
)


def numbers(evidence: ToolEvidence) -> set[tuple[Decimal, str]]:
    return {(each.value, each.unit) for each in evidence.numbers}


@pytest.mark.parametrize(("name", "arguments"), CALLS)
def test_every_percentage_of_a_result_is_a_percent_figure(
    rig: Rig, name: str, arguments: dict[str, Any]
) -> None:
    payload = rig.result(name, **arguments)
    evidence = assessor_evidence(payload)

    def percentages(node: Any) -> list[str]:
        if isinstance(node, dict):
            return [
                value
                for key, value in node.items()
                if "pct" in key.split("_") and isinstance(value, str)
            ] + [each for value in node.values() for each in percentages(value)]
        if isinstance(node, list):
            return [each for value in node for each in percentages(value)]
        return []

    wanted = percentages(payload)
    assert wanted
    assert {(Decimal(each), PERCENT) for each in wanted} <= numbers(evidence)
    assert date.fromisoformat(payload["as_of"]) in evidence.dates


def test_ratios_are_plain_and_counts_are_counts(rig: Rig) -> None:
    payload = rig.result("get_risk", **named(D.isin))
    evidence = assessor_evidence(payload)
    analytics = payload["portfolio"]["analytics"]

    assert (Decimal(analytics["holdings"][0]["beta"]), PLAIN) in numbers(evidence)
    assert (Decimal(analytics["effective_holdings"]), PLAIN) in numbers(evidence)
    assert (Decimal(analytics["top_n"]), COUNT) in numbers(evidence)
    assert (Decimal(analytics["window"]["returns_used"]), COUNT) in numbers(evidence)
    assert date.fromisoformat(analytics["window"]["first"]) in evidence.dates
    assert MARKET  # the benchmark of the beta


def test_unavailable_and_stale_marks_are_gaps(rig: Rig) -> None:
    clean = assessor_evidence(rig.result("get_exposure"))
    assert clean.gaps == ()

    stale = assessor_evidence(
        {
            "tool": "get_exposure",
            "as_of": "2026-12-11",
            "portfolio": {
                "incomplete": True,
                "stale": True,
                "unavailable": {"reason": "no_portfolio_value"},
                "holdings": [{"listings": [{"reason": "price_missing"}]}],
                "policy": {"results": [{"status": "unavailable"}]},
            },
        }
    )

    assert {each.mark for each in stale.gaps} == {"missing", "stale", "unavailable"}
    assert {each.tool for each in stale.gaps} == {"get_exposure"}


def test_names_and_notes_are_not_evidence(rig: Rig) -> None:
    payload = {
        "tool": "get_exposure",
        "as_of": "2026-12-11",
        "generated_at": "2026-12-12T08:00:00+00:00",
        "notes": ["4711 words"],
        "instrument": {"isin": D.isin, "name": "Fund 4712 &lt;x&gt;"},
        "portfolio": {
            "holdings": [{"isin": D.isin, "name": "Fund 4713", "sector": "S 4714"}]
        },
    }

    evidence = assessor_evidence(payload)

    assert evidence.numbers == ()
    assert date(2026, 12, 12) not in evidence.dates


def test_a_written_figure_must_be_in_the_evidence(rig: Rig) -> None:
    payload = rig.result("check_policy", **named(D.isin, weight_pct=None))
    evidence = assessor_evidence(payload)
    weight = next(
        each["weight_pct"]
        for each in payload["portfolio"]["policy"]["results"]
        if each["isin"] == D.isin and "weight_pct" in each
    )

    assert check_texts([("a", f"A weight of {weight}%.", frozenset())], evidence) == ()
    assert check_texts([("a", "A weight of 63.21%.", frozenset())], evidence)


def test_research_evidence_is_cut_to_the_cited_references() -> None:
    evidence = ToolEvidence(
        references={
            "evidence:1": ReferenceInfo("get_news", "2026-12-09"),
            "evidence:2": ReferenceInfo("get_news", "2026-12-08"),
        },
        numbers=(
            Evidenced(Decimal("1.5"), PLAIN, "get_news", "evidence:1", "2026-12-09"),
            Evidenced(Decimal("2.5"), PLAIN, "get_news", "evidence:2", "2026-12-08"),
        ),
        labels={
            "2026-12-09": frozenset({"downtrend"}),
            "2026-12-08": frozenset({"uptrend"}),
        },
        zones=(
            ZoneEvidence(Decimal(1), Decimal(2), PLAIN, "2026-12-08", "evidence:2"),
        ),
        dates=frozenset({date(2026, 12, 9), date(2026, 12, 8), date(2026, 1, 1)}),
    )

    cut = cited_evidence(evidence, ("evidence:1", "evidence:9"))

    assert set(cut.references) == {"evidence:1"}
    assert [each.value for each in cut.numbers] == [Decimal("1.5")]
    assert cut.labels == {"2026-12-09": frozenset({"downtrend"})}
    assert cut.zones == ()
    assert cut.dates == {date(2026, 12, 9)}
