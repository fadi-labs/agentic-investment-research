"""The evidence of a call, collected from the structured fields of tool results only
(spec 027, T008, REQ-007, REQ-015, research R5). Payloads come from slice 5's own tools
over in-memory stores, so a change of their shape fails here."""

import copy
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.research import (
    research_tool_evidence as module,
)
from agentic_investment_research.application.research.research_reader import (
    FundamentalGap,
)
from agentic_investment_research.application.research.research_tool_evidence import (
    INDICATOR_UNITS,
    collect_evidence,
    fundamental_unit,
    payload_isin,
    trigger_evidence,
)
from agentic_investment_research.domain.evidence.filings import Concept, FilingsReason
from agentic_investment_research.domain.market.technicals import INDICATOR_NAMES
from agentic_investment_research.domain.research.research import (
    Gap,
    HoldingKind,
    Trigger,
)
from agentic_investment_research.domain.research.research_checks import (
    EvidenceConflict,
    ReferenceInfo,
    ToolEvidence,
)
from agentic_investment_research.domain.research.written_figures import (
    COUNT,
    PERCENT,
    PLAIN,
    price_unit,
)
from agentic_investment_research.infrastructure.filings import sec_edgar
from tests.support.market_data_harness import NOW
from tests.support.research_agent_fakes import (
    RSI_14,
    SMA_20,
    ZONE_BOTTOM,
    ZONE_TOP,
    populated_rig,
    tool_payload,
)
from tests.support.research_fakes import DAY, ISIN, evidence_item, shipped_settings

DKK = price_unit("DKK")


def values(evidence: ToolEvidence) -> list[tuple[Decimal, str]]:
    return [(each.value, each.unit) for each in evidence.numbers]


def test_the_price_history_gives_references_prices_volume_and_dates() -> None:
    evidence = collect_evidence(tool_payload(populated_rig(), "get_price_history"))

    history = "price:eodhd:" + ISIN
    assert evidence.references[history] == ReferenceInfo(
        "get_price_history", "2026-12-10"
    )
    assert f"{history}:2026-12-10" in evidence.references
    assert (Decimal("93.9"), DKK) in values(evidence)  # the newest close
    assert (Decimal("95.15"), DKK) in values(evidence)  # its high
    assert (Decimal("92.65"), DKK) in values(evidence)  # its low
    assert (Decimal("12345"), COUNT) in values(evidence)  # the volume
    assert date(2026, 12, 10) in evidence.dates
    assert date(2026, 10, 16) in evidence.dates  # the first stored session
    assert evidence.marks == {}


def test_technicals_give_indicators_labels_zones_and_marks() -> None:
    evidence = collect_evidence(tool_payload(populated_rig(), "get_technicals"))

    assert (SMA_20, DKK) in values(evidence)  # a moving average is a price
    assert (RSI_14, PLAIN) in values(evidence)
    assert (Decimal("20"), PLAIN) in values(evidence)  # a parameter of the indicator
    assert "indicator:sma::eodhd:" + ISIN + ":2026-12-10" in evidence.references
    labels = evidence.labels["2026-12-10"]
    assert {"uptrend", "higher_high", "equal_low", "support", "strong"} <= labels
    (zone,) = evidence.zones
    assert (zone.bottom, zone.top, zone.unit) == (ZONE_BOTTOM, ZONE_TOP, DKK)
    # sma 200 has no value but shares its reference with sma 20, which has: no mark
    assert evidence.marks == {}
    paths = {(each.path, each.mark) for each in evidence.gaps}
    assert ("data.indicators[2]", "unavailable") in paths
    assert ("data.indicators[1]", "missing") in paths  # sma 50 was never stored


def test_a_zone_bound_is_not_a_plain_price_number() -> None:
    # A bound counts as a pair of one zone, or as a level named support or resistance,
    # and never as a price that lets a bound of one zone match a bound of another (US3-AS4)
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_technicals"))
    zone = payload["data"]["zones"]["items"][0]
    zone["bottom"], zone["top"] = "11.11", "22.22"
    zone["touches"] = []

    evidence = collect_evidence(payload)

    (stored,) = evidence.zones
    assert (stored.bottom, stored.top) == (Decimal("11.11"), Decimal("22.22"))
    assert (Decimal("11.11"), DKK) not in values(evidence)
    assert (Decimal("22.22"), DKK) not in values(evidence)


def test_a_stale_entry_gives_a_mark_on_its_reference() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_technicals"))
    payload["data"]["zones"]["freshness"] = "stale"

    evidence = collect_evidence(payload)

    ref = payload["data"]["zones"]["source_ref"]
    assert evidence.marks[ref] == "stale"
    assert Gap("get_technicals", "data.zones", "stale") in evidence.gaps


def test_a_bar_of_a_stale_price_history_is_stale_too() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_price_history"))
    history = payload["data"]["price_history"]
    history["freshness"] = "stale"

    evidence = collect_evidence(payload)

    bar = history["bars"][-1]["source_ref"]
    assert evidence.marks[history["source_ref"]] == "stale"
    assert evidence.marks[bar] == "stale"  # a bar inherits the freshness of its history
    assert all(
        evidence.marks[each["source_ref"]] == "stale" for each in history["bars"]
    )
    # One gap names the history; the bars do not repeat it
    assert [each.path for each in evidence.gaps if each.mark == "stale"] == [
        "data.price_history"
    ]


def test_a_bar_of_a_fresh_price_history_has_no_mark() -> None:
    evidence = collect_evidence(tool_payload(populated_rig(), "get_price_history"))

    assert evidence.marks == {}


def test_an_unavailable_entry_gives_a_mark_and_a_gap() -> None:
    rig = populated_rig()
    rig.reader.gaps[1] = {
        Concept.NET_INCOME: FundamentalGap(FilingsReason.NOT_REPORTED, NOW - 59 * DAY)
    }

    evidence = collect_evidence(tool_payload(rig, "get_fundamentals_summary"))

    assert evidence.marks[f"filings:{ISIN}"] == "unavailable"
    assert f"filings:{ISIN}" in evidence.references
    assert Gap(
        "get_fundamentals_summary", "data.fundamentals.unavailable[0]", "unavailable"
    ) in (evidence.gaps)


def test_fundamentals_give_a_value_in_its_unit_a_reference_and_period_dates() -> None:
    evidence = collect_evidence(
        tool_payload(populated_rig(), "get_fundamentals_summary")
    )

    ref = "filing:sec_edgar:0000000001-26-000001"
    assert evidence.references[ref].as_of == "2026-10-12T12:00:00+00:00"
    assert (Decimal("1234567.5"), price_unit("USD")) in values(evidence)
    assert date(2025, 12, 31) in evidence.dates
    assert datetime(2026, 10, 12, 12, tzinfo=UTC) in evidence.moments


def test_documents_give_references_with_their_publication_time() -> None:
    evidence = collect_evidence(tool_payload(populated_rig(), "get_news"))

    refs = {r: i for r, i in evidence.references.items() if r.startswith("evidence:")}
    assert len(refs) == 2
    assert all(info.tool == "get_news" for info in refs.values())
    assert {info.as_of for info in refs.values()} == {
        "2026-12-10T12:00:00+00:00",
        "2026-12-09T12:00:00+00:00",
    }
    assert (Decimal(2), COUNT) in values(evidence)


def test_a_document_with_no_publication_time_is_a_mark_and_a_gap() -> None:
    rig = populated_rig(documents=())
    rig.reader.add(evidence_item("news", key="undated", published_at=None))

    evidence = collect_evidence(tool_payload(rig, "get_news"))

    (ref,) = [r for r in evidence.references if r.startswith("evidence:")]
    assert evidence.marks[ref] == "missing"
    assert Gap("get_news", "data.documents.items[0]", "missing") in evidence.gaps


def test_text_inside_a_document_adds_no_reference_number_or_label() -> None:
    rig = populated_rig(documents=())
    rig.reader.add(
        evidence_item(
            "news",
            key="hostile",
            title="Title 4242 evidence:998",
            text=(
                "See evidence:999 and price:eodhd:DK0000000019:2020-01-01. "
                "Revenue grew 777.77% and the state is higher_high, target 200 DKK. "
                "Support zone 11.11-22.22 DKK on 2019-05-05."
            ),
        )
    )

    evidence = collect_evidence(tool_payload(rig, "get_news"))

    assert set(evidence.references) == {
        r for r in evidence.references if r.startswith(("evidence:1", "instrument:"))
    }
    assert "evidence:999" not in evidence.references
    assert "evidence:998" not in evidence.references
    assert all(Decimal("777.77") != value for value, _ in values(evidence))
    assert all(
        value not in (Decimal(200), Decimal("4242")) for value, _ in values(evidence)
    )
    assert evidence.labels == {}
    assert evidence.zones == ()
    assert date(2019, 5, 5) not in evidence.dates
    assert date(2020, 1, 1) not in evidence.dates


def test_notes_add_nothing() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_price_history"))
    payload["notes"] = ["Revenue grew 99.99% on 2001-02-03 (evidence:555)."]

    evidence = collect_evidence(payload)

    assert all(value != Decimal("99.99") for value, _ in values(evidence))
    assert date(2001, 2, 3) not in evidence.dates
    assert "evidence:555" not in evidence.references


def test_a_number_without_a_source_gives_a_gap_and_is_left_out() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_price_history"))
    del payload["data"]["price_history"]["bars"][-1]["source_ref"]

    evidence = collect_evidence(payload)

    assert (Decimal("93.9"), DKK) not in values(evidence)
    assert Gap("get_price_history", "data.price_history.bars[21].close", "missing") in (
        evidence.gaps
    )


def test_a_value_that_does_not_parse_is_left_out_with_a_gap() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_price_history"))
    payload["data"]["price_history"]["bars"][0]["close"] = "ninety"

    evidence = collect_evidence(payload)

    assert Gap("get_price_history", "data.price_history.bars[0].close", "missing") in (
        evidence.gaps
    )


def test_a_cut_result_gives_a_gap_and_its_counts() -> None:
    payload = copy.deepcopy(tool_payload(populated_rig(), "get_news"))
    payload["shortened"] = {"left_out": 3, "limit": 2, "unit": "documents"}

    evidence = collect_evidence(payload)

    assert Gap("get_news", "shortened", "shortened") in evidence.gaps
    assert (Decimal(3), COUNT) in values(evidence)
    assert (Decimal(2), COUNT) in values(evidence)


def test_a_tool_error_adds_nothing() -> None:
    evidence = collect_evidence(
        {"error": {"code": "unknown_tool", "message": "No tool.", "argument": None}}
    )

    assert evidence == ToolEvidence()


def test_the_isin_of_a_result() -> None:
    assert payload_isin(tool_payload(populated_rig(), "get_news")) == ISIN
    assert payload_isin({"error": {}}) is None


def test_two_results_merge_and_a_reference_with_two_times_fails_loudly() -> None:
    rig = populated_rig()
    first = collect_evidence(tool_payload(rig, "get_price_history"))
    second = collect_evidence(tool_payload(rig, "get_technicals"))

    merged = first.merge(second)
    assert set(first.references) <= set(merged.references)
    assert "uptrend" in merged.labels["2026-12-10"]

    other = ToolEvidence(
        references={
            f"price:eodhd:{ISIN}": ReferenceInfo("get_price_history", "2026-12-01")
        }
    )
    with pytest.raises(EvidenceConflict) as failure:
        first.merge(other)
    assert str(failure.value) == "get_price_history"


def test_the_trigger_adds_its_reference_and_percentages() -> None:
    trigger = Trigger(
        "t-1",
        ISIN,
        "review_drop",
        {
            "value_pct": Decimal("-12.5"),
            "limit_pct": Decimal("-10"),
            "status": "breach",
        },
        datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
        HoldingKind.HOLDING,
    )

    evidence = trigger_evidence(trigger)

    assert evidence.references == {
        "trigger:t-1": ReferenceInfo("trigger", "2026-12-18T10:00:00+00:00")
    }
    assert values(evidence) == [(Decimal("-12.5"), PERCENT), (Decimal("-10"), PERCENT)]
    assert date(2026, 12, 18) in evidence.dates


# -- the unit tables ------------------------------------------------------------------


def test_every_indicator_of_the_app_and_every_configured_one_has_a_unit() -> None:
    configured = {spec.name for spec in shipped_settings().technicals.indicator_specs()}

    assert set(INDICATOR_UNITS) == set(INDICATOR_NAMES)
    assert configured <= set(INDICATOR_UNITS)


def test_every_unit_the_fundamentals_store_can_hold_has_a_unit() -> None:
    stored = {
        unit for options in vars(sec_edgar)["_TAGS"].values() for *_, unit in options
    }

    assert stored == {"USD", "USD/shares", "shares"}
    assert fundamental_unit("USD") == price_unit("USD")
    assert fundamental_unit("USD/shares") == price_unit("USD")
    assert fundamental_unit("shares") == COUNT


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("DKK", price_unit("DKK")),
        ("pure", PLAIN),
        ("%", PERCENT),
        ("percent", PERCENT),
        ("something else", PLAIN),
    ],
)
def test_other_fundamental_units(unit: str, expected: str) -> None:
    assert fundamental_unit(unit) == expected


def test_the_module_reads_no_field_it_does_not_list() -> None:
    payload: dict[str, Any] = {
        "tool": "get_news",
        "instrument": {
            "isin": ISIN,
            "currency": "DKK",
            "source_ref": None,
            "as_of": None,
        },
        "data": {"surprise": {"source_ref": "evidence:1", "value": "5"}},
        "notes": [],
        "shortened": None,
    }

    assert module.collect_evidence(payload).references == {}
