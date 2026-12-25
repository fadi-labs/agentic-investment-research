"""The `Risk` section as printed and in the report (spec 035, contracts/status.md).
Every name and figure is made up."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

from agentic_investment_research.application.performance.risk import RiskStatus
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.domain.performance.risk import (
    BenchmarkBeta,
    CorrelationCell,
    CorrelationMatrix,
    HoldingRisk,
    LeftOut,
    PortfolioRisk,
    RiskGap,
    RiskReason,
    RiskResult,
    Window,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.interfaces.cli.render.risk import (
    pair_lines,
    risk_lines,
)
from agentic_investment_research.interfaces.cli.status_markdown import (
    TerminalText,
    render,
)
from tests.support.ledger_helpers import A, B
from tests.support.market_data_harness import make_isin

FIRST = date(2025, 12, 1)
LAST = date(2026, 12, 22)
NAMES = {A: "Synthetic A", B: "Synthetic B"}
WINDOW = Window(252, 252, FIRST, LAST)
PENDING = RiskGap(RiskReason.SPLITS_PENDING)


def example(names: dict[object, str] | None = None) -> RiskStatus:
    portfolio = PortfolioRisk(
        window=WINDOW,
        volatility=Decimal("18.325"),
        max_drawdown=Decimal("10.9"),
        betas=(BenchmarkBeta("XNAS", Decimal("1.1"), WINDOW),),
        weight_left_out=Decimal("0.4"),
        left_out=(LeftOut(B, RiskReason.SPLITS_PENDING),),
        incomplete=True,
        omitted_count=1,
        stale=True,
    )
    holdings = (
        HoldingRisk(
            A,
            WINDOW,
            Decimal("22.1"),
            Decimal(12),
            BenchmarkBeta("XNAS", Decimal("1.2"), WINDOW),
            RiskGap(RiskReason.NO_OTHER_HOLDINGS),
            stale=True,
        ),
        HoldingRisk(
            B,
            None,
            PENDING,
            PENDING,
            BenchmarkBeta("XNAS", PENDING, None),
            PENDING,
            stale=False,
        ),
    )
    one = CorrelationCell(Decimal(1), 252)
    none = CorrelationCell(PENDING, 0)
    matrix = CorrelationMatrix(
        (A, B), {(A, A): one, (A, B): none, (B, A): none, (B, B): one}, 252
    )
    return RiskStatus(
        RiskResult(portfolio, holdings, matrix),
        names or NAMES,  # type: ignore[arg-type]
        "DKK",
        empty=False,
    )


def document(found: RiskStatus) -> str:
    return render(
        StatusReport((), 0, risk=found),
        disclaimer="Synthetic disclaimer",
        generated=datetime(2026, 12, 23, tzinfo=UTC),
        price_hints="",
        terminal=TerminalText(),
    )


def test_the_section_shows_the_figures_and_the_basis() -> None:
    # US5-AS1, REQ-014: two decimals, marks, reasons and a numbered matrix
    text = "\n".join(risk_lines(example()))

    assert text.startswith("Risk\n  Basis: today's holdings at today's weights")
    assert "in DKK so currency moves" in text
    assert "price returns without dividends" in text
    assert "volatility 18.32%   max drawdown 10.90%   beta XNAS 1.10" in text
    assert "(stale)  (incomplete (1 left out))" in text
    assert "252 of 252 returns, 2025-12-01 to 2026-12-22" in text
    assert "left out 40.00%: Synthetic B (splits_pending)" in text
    row = next(each for each in text.splitlines() if each.startswith("  [1] Syn"))
    assert row.split()[3:] == [
        "22.10%",
        "12.00%",
        "1.20",
        "no_other_holdings",
        "252",
        "(stale)",
    ]
    assert "[2] Synthetic B   unavailable (splits_pending)" in text
    grid = text.splitlines()
    start = next(n for n, x in enumerate(grid) if x.startswith("  Correlations"))
    assert [line.split() for line in grid[start : start + 3]] == [
        ["Correlations", "[1]", "[2]"],
        ["[1]", "1.00", "-"],
        ["[2]", "-", "1.00"],
    ]


def test_empty_and_failed() -> None:
    empty = RiskStatus(None, {}, "DKK", empty=True)
    failed = RiskStatus(None, {}, "DKK", empty=False, failed=True)

    assert risk_lines(empty) == ["Risk", "  Nothing to measure."]
    assert risk_lines(failed) == ["Risk", "  Risk could not be worked out."]
    assert "## Risk\n\nNothing to measure." in document(empty)
    assert "- [ ] Risk could not be worked out" in document(failed)


def test_the_report_has_the_same_section_with_escaped_names() -> None:
    text = document(example({A: "Syn|thetic <b>", B: "Synthetic B"}))

    assert "## Risk" in text
    assert "Syn\\|thetic" in text and "<b>" not in text
    assert "volatility 18.32%" in text
    assert "unavailable (splits\\_pending)" in text or "splits_pending" in text
    assert "Correlations" in text


def test_a_figure_with_its_own_window_says_its_count_and_dates() -> None:
    # REQ-003: beta, correlation to the rest and matrix pairs carry their own window
    short = Window(70, 252, date(2026, 9, 1), LAST, limited_by=B)
    found = example()
    assert found.result is not None
    holding = replace(
        found.result.holdings[0],
        beta=BenchmarkBeta("XNAS", Decimal("1.2"), short),
        to_rest=Decimal("0.5"),
        to_rest_window=short,
    )
    cell = CorrelationCell(Decimal("0.5"), 70, B, date(2026, 9, 1), LAST)
    matrix = replace(
        found.result.matrix,
        cells={**found.result.matrix.cells, (A, B): cell, (B, A): cell},
    )
    portfolio = replace(
        found.result.portfolio, betas=(BenchmarkBeta("XNAS", Decimal(1), short),)
    )
    result = replace(
        found.result,
        portfolio=portfolio,
        holdings=(holding, found.result.holdings[1]),
        matrix=matrix,
    )
    changed = replace(found, result=result)

    text = "\n".join(risk_lines(changed))
    own = "70 of 252 returns, 2026-09-01 to 2026-12-22"

    assert f"beta XNAS: {own}" in text
    assert f"(beta {own}, limited by Synthetic B)" in text
    assert f"(to rest {own}, limited by Synthetic B)" in text
    assert f"[1]-[2]: {own}, limited by Synthetic B" in text
    assert f"\\[1\\]-\\[2\\]: {own}" in document(changed)


def test_an_unavailable_pair_says_why_below_the_matrix() -> None:
    text = "\n".join(risk_lines(example()))

    assert "[1]-[2]: unavailable (splits_pending)" in text


def test_the_list_below_the_matrix_is_short() -> None:
    # One line for the listings without a series, and one per shared window
    listings = [
        Identity(isin=make_isin(f"DK00000010{n}"), mic="XCSE", currency="DKK")
        for n in range(7)
    ]
    usable = listings[4:]
    cells = {
        (first, second): (
            CorrelationCell(Decimal("0.5"), 252, None, FIRST, LAST)
            if first in usable and second in usable
            else CorrelationCell(PENDING, 0)
        )
        for first in listings
        for second in listings
    }
    cells[(listings[0], listings[0])] = CorrelationCell(PENDING, 0)
    found = example()
    assert found.result is not None
    portfolio = replace(found.result.portfolio, window=Window(70, 252, FIRST, LAST))
    result = replace(
        found.result,
        portfolio=portfolio,
        matrix=CorrelationMatrix(tuple(listings), cells, 252),
    )

    lines = pair_lines(result, {each: each.isin for each in listings})

    assert lines == [
        "[1] to [4]: no correlations, see the reasons above",
        f"[5]-[6], [5]-[7], [6]-[7]: 252 of 252 returns, {FIRST} to {LAST}",
    ]
