"""Results are cut at the limits of the settings and say so (spec 026, T014, US4-AS4,
SC-008, REQ-012)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.research.research_tools import ToolError
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
)
from agentic_investment_research.domain.evidence.filings import (
    Concept,
    Fundamental,
    PeriodType,
)
from agentic_investment_research.infrastructure.database.evidence import (
    PostgresFilingsStore,
)
from tests.integration.research_support import (
    make_tools,
    result_of,
)
from tests.support.research_fakes import ISIN, OTHER_ISIN
from tests.support.research_seed import (
    DAY,
    NOW,
    add_annual_revenue,
    add_bars,
    add_evidence,
    add_instrument,
)

CUT = "x" * 100


def payload(
    db: DatabaseSettings, name: Any, days: int | None = None, **edits: Any
) -> Any:
    return result_of(make_tools(db, **edits), name, days=days).payload


# Fundamentals


def add_figures(
    db: DatabaseSettings,
    key: int,
    concept: Concept,
    period_type: PeriodType,
    period_ends: list[date],
) -> None:
    PostgresFilingsStore(db).add_fundamentals(
        [
            Fundamental(
                instrument_id=key,
                source="sec_edgar",
                concept=concept,
                value=Decimal("1.5"),
                unit="USD",
                source_tag="Tag",
                period_start=end.replace(day=1),
                period_end=end,
                period_type=period_type,
                fiscal_year=end.year,
                fiscal_period="FY" if period_type is PeriodType.ANNUAL else "Q",
                provider_item_id=f"0000000002-{concept.value}-{end.isoformat()}",
                published_at=NOW - 60 * DAY,
                published_reason=None,
                retrieved_at=NOW - 59 * DAY,
            )
            for end in period_ends
        ]
    )


def test_the_fundamentals_cut_applies_to_each_concept_and_period_type_on_its_own(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated, OTHER_ISIN, mic="XNYS", currency="USD")
    add_annual_revenue(migrated, key, [2019, 2020, 2021, 2022, 2023])  # 5 periods
    add_figures(
        migrated,
        key,
        Concept.NET_INCOME,
        PeriodType.ANNUAL,
        [date(2021, 12, 31), date(2022, 12, 31), date(2023, 12, 31)],  # 3 periods
    )
    add_figures(
        migrated,
        key,
        Concept.REVENUE,
        PeriodType.QUARTERLY,
        [date(2023, m, 28) for m in (3, 6, 9, 12)],  # 4 periods
    )

    found = result_of(
        make_tools(migrated, research_tools__max_fundamental_periods=2),
        "get_fundamentals_summary",
        isin=OTHER_ISIN,
    ).payload

    kept = sorted(
        (each["concept"], each["period_type"], each["period_end"])
        for each in found["data"]["fundamentals"]["figures"]
    )
    assert kept == [
        ("net_income", "annual", "2022-12-31"),
        ("net_income", "annual", "2023-12-31"),
        ("revenue", "annual", "2022-12-31"),
        ("revenue", "annual", "2023-12-31"),
        ("revenue", "quarterly", "2023-09-28"),
        ("revenue", "quarterly", "2023-12-28"),
    ]  # each series keeps its own newest two
    # 3 revenue annual + 1 net income annual + 2 revenue quarterly left out
    assert found["shortened"] == {"left_out": 6, "limit": 2, "unit": "periods"}


def test_fundamentals_are_cut_to_the_newest_periods_and_the_number_left_out_is_stated(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated, OTHER_ISIN, mic="XNYS", currency="USD")
    add_annual_revenue(migrated, key, [2019, 2020, 2021, 2022, 2023])

    found = result_of(
        make_tools(migrated, research_tools__max_fundamental_periods=2),
        "get_fundamentals_summary",
        isin=OTHER_ISIN,
    ).payload

    figures = found["data"]["fundamentals"]["figures"]
    assert [each["period_end"] for each in figures] == ["2023-12-31", "2022-12-31"]
    assert found["shortened"] == {"left_out": 3, "limit": 2, "unit": "periods"}


def test_fundamentals_at_or_under_the_limit_are_not_shortened(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated, OTHER_ISIN, mic="XNYS", currency="USD")
    add_annual_revenue(migrated, key, [2022, 2023])

    found = result_of(
        make_tools(migrated, research_tools__max_fundamental_periods=2),
        "get_fundamentals_summary",
        isin=OTHER_ISIN,
    ).payload

    assert len(found["data"]["fundamentals"]["figures"]) == 2
    assert found["shortened"] is None


# Bars


def test_price_bars_are_cut_to_the_newest_and_the_number_left_out_is_stated(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_bars(migrated, key)

    found = payload(migrated, "get_price_history", research_tools__max_price_bars=5)

    bars = found["data"]["price_history"]["bars"]
    assert [b["as_of"] for b in bars] == [
        "2026-12-04",
        "2026-12-07",
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
    ]  # the newest five
    # 22 bars lie in the default 30 days
    assert found["shortened"] == {"left_out": 17, "limit": 5, "unit": "bars"}


def test_a_result_at_the_limit_is_not_shortened(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_bars(migrated, key)

    found = payload(migrated, "get_price_history", research_tools__max_price_bars=22)

    assert len(found["data"]["price_history"]["bars"]) == 22
    assert found["shortened"] is None


def test_the_default_limit_cuts_a_long_period_at_120_bars(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_bars(migrated, key, count=140)

    found = payload(
        migrated,
        "get_price_history",
        days=90,
        research_tools__max_period_days=400,
    )

    # 90 days hold about 64 weekdays: under the limit
    assert found["shortened"] is None
    found = payload(
        migrated, "get_price_history", days=400, research_tools__max_period_days=400
    )
    assert len(found["data"]["price_history"]["bars"]) == 120
    assert found["shortened"] == {"left_out": 20, "limit": 120, "unit": "bars"}


# Documents and text


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("get_recent_filings", "filing"),
        ("get_announcements", "announcement"),
        ("get_news", "news"),
    ],
)
def test_documents_are_cut_to_the_limit_and_the_number_left_out_is_stated(
    migrated: DatabaseSettings,  # noqa: F811
    name: str,
    kind: str,
) -> None:
    key = add_instrument(migrated)
    add_evidence(migrated, key, kind, count=5, hostile=False)

    found = payload(migrated, name, research_tools__max_documents=2)

    items = found["data"]["documents"]["items"]
    assert [each["title"] for each in items] == [
        f"Synthetic {kind} 0",
        f"Synthetic {kind} 1",
    ]  # the newest two
    assert found["shortened"] == {"left_out": 3, "limit": 2, "unit": "documents"}


def test_text_is_cut_before_it_is_escaped_and_the_cut_is_stated(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_evidence(migrated, key, "news", count=1, text="<" * 100 + CUT)

    found = payload(migrated, "get_news", research_tools__max_document_chars=20)

    (item,) = found["data"]["documents"]["items"]
    body = item["text"].splitlines()[1]
    # 20 characters of the stored text, then each is escaped: `<` is `&lt;`
    assert body == "&lt;" * 20
    assert item["text_cut"] == {"kept_chars": 20, "original_chars": 200}
    # The documents were not left out, so the list itself is not shortened
    assert found["shortened"] is None


def test_a_text_within_the_limit_has_no_cut_note(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    key = add_instrument(migrated)
    add_evidence(migrated, key, "news", count=1, text="x" * 20)

    found = payload(migrated, "get_news", research_tools__max_document_chars=20)

    (item,) = found["data"]["documents"]["items"]
    assert "text_cut" not in item


def test_a_title_is_cut_at_the_same_limit(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    from agentic_investment_research.infrastructure.database.evidence import (
        PostgresFeedStore,
    )
    from tests.support.research_fakes import evidence_item

    key = add_instrument(migrated)
    PostgresFeedStore(migrated).add_item(evidence_item("news", key, title="T" * 90))

    found = payload(migrated, "get_news", research_tools__max_document_chars=30)

    (item,) = found["data"]["documents"]["items"]
    assert item["title"] == "T" * 30


# The period


def test_the_default_period_is_a_setting(migrated: DatabaseSettings) -> None:  # noqa: F811
    key = add_instrument(migrated)
    add_bars(migrated, key)

    found = payload(
        migrated, "get_price_history", research_tools__default_period_days=3
    )

    assert [b["as_of"] for b in found["data"]["price_history"]["bars"]] == [
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
    ]


@pytest.mark.parametrize(
    "name",
    ["get_price_history", "get_recent_filings", "get_announcements", "get_news"],
)
def test_days_above_the_largest_period_are_a_tool_error_that_names_the_limit(
    migrated: DatabaseSettings,  # noqa: F811
    name: str,
) -> None:
    add_instrument(migrated)
    tools = make_tools(migrated, research_tools__max_period_days=45)

    found = tools.call(name, {"isin": ISIN, "days": 46})
    accepted = tools.call(name, {"isin": ISIN, "days": 45})

    assert isinstance(found, ToolError)
    assert (found.code, found.argument) == ("limit_exceeded", "days")
    assert "research_tools.max_period_days" in found.message
    assert "45" in found.message
    assert not isinstance(accepted, ToolError)


def test_every_result_is_within_its_limits(
    migrated: DatabaseSettings,  # noqa: F811
) -> None:
    from tests.support.research_fakes import shipped_settings
    from tests.support.research_seed import add_all_public

    add_all_public(migrated, shipped_settings())
    edits = {
        "research_tools__max_price_bars": 3,
        "research_tools__max_documents": 1,
        "research_tools__max_document_chars": 15,
    }
    tools = make_tools(migrated, **edits)

    bars = result_of(tools, "get_price_history").payload["data"]["price_history"][
        "bars"
    ]
    assert len(bars) <= 3
    for name in ("get_recent_filings", "get_announcements", "get_news"):
        found = result_of(tools, name).payload
        items = found["data"]["documents"]["items"]
        assert len(items) <= 1
        assert found["shortened"] == {"left_out": 2, "limit": 1, "unit": "documents"}
        for item in items:
            assert item["text_cut"]["kept_chars"] <= 15
