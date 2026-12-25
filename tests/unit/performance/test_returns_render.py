"""The `Returns` section as printed and in the report (spec 034, contracts/cli.md).
Every name and figure is made up."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.domain.performance.returns import (
    BenchmarkReturn,
    Gap,
    PeriodBlock,
    PeriodReturn,
    ReturnReason,
    Xirr,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.interfaces.cli.render.returns import returns_lines
from agentic_investment_research.interfaces.cli.status_markdown import (
    TerminalText,
    render,
)
from tests.support.ledger_helpers import A, B

START = date(2025, 12, 23)
END = date(2026, 12, 23)
NAMES = {A: "Example A", B: "Example B"}


def line(
    instrument: Identity | None,
    twr: Any,
    xirr: Any = None,
    *,
    start: date = START,
    period: str = "1y",
    partial: bool = False,
    benchmarks: tuple[BenchmarkReturn, ...] = (),
) -> PeriodReturn:
    return PeriodReturn(instrument, period, start, END, twr, xirr, partial, benchmarks)


def against(value: str, difference: str, exchange: str = "XNAS") -> BenchmarkReturn:
    return BenchmarkReturn(exchange, Decimal(value), Decimal(difference))


def status(
    *blocks: PeriodBlock, flagged: int | None = None, **more: Any
) -> ReturnsStatus:
    return ReturnsStatus(blocks, NAMES, "DKK", flagged, empty=not blocks, **more)


def example() -> ReturnsStatus:
    one = PeriodBlock(
        "1y",
        START,
        END,
        line(
            None,
            Decimal("12.4"),
            Xirr(Decimal("11.0199"), per_year=True),
            benchmarks=(against("9.8", "2.6"),),
        ),
        (
            line(A, Decimal("21"), benchmarks=(against("9.8", "11.2"),)),
            line(B, Gap(ReturnReason.PRICE_MISSING, START, instrument=B)),
        ),
    )
    all_time = PeriodBlock(
        "since_start",
        date(2025, 3, 13),
        END,
        line(
            None,
            Gap(ReturnReason.PRICE_MISSING, date(2025, 3, 13), instrument=B),
            Gap(ReturnReason.PRICE_MISSING, date(2025, 3, 13), instrument=B),
            period="since_start",
            start=date(2025, 3, 13),
        ),
        (),
    )
    return status(one, all_time)


def test_the_section_reads_as_the_contract_shows() -> None:
    assert returns_lines(example()) == [
        "Returns",
        "  Securities only, cash excluded. Dividends net of withheld tax and trade "
        "fees included.",
        "  In DKK, so currency moves count. Benchmarks are price returns, without "
        "dividends.",
        "  1y  2025-12-23 to 2026-12-23",
        "    Portfolio     TWR 12.40%   XIRR 11.02% per year",
        "      vs XNAS benchmark 9.80% (+2.60 points)",
        "    Example A     TWR 21.00%   vs benchmark 9.80% (+11.20 points)",
        "    Example B     unavailable: no price on 2025-12-23",
        "  since_start  2025-03-13 to 2026-12-23",
        "    Portfolio     unavailable: no price for Example B on 2025-03-13",
    ]


def test_every_reason_and_benchmark_state_has_words() -> None:
    reasons = [
        line(A, Gap(reason, START, "USD/DKK", A), partial=False)
        for reason in ReturnReason
    ]
    none = BenchmarkReturn(None, Gap(ReturnReason.NO_BENCHMARK), None)
    short = BenchmarkReturn("XNYS", Gap(ReturnReason.BENCHMARK_HISTORY), None)
    portfolio = line(
        None,
        Decimal("-5.5"),
        Xirr(Decimal("-1.234"), per_year=False),
        benchmarks=(none, short),
    )
    shown = returns_lines(
        status(PeriodBlock("1y", START, END, portfolio, tuple(reasons)))
    )

    text = "\n".join(shown)
    assert "TWR -5.50%   XIRR -1.23% for the period" in text
    assert "vs benchmark unavailable: no benchmark is set" in text
    assert "vs XNYS benchmark unavailable: not enough benchmark history" in text
    assert "no USD/DKK rate on 2025-12-23" in text
    assert "_" not in "".join(shown[3:])  # no reason shows its code


def test_a_holding_not_held_all_period_and_a_later_start_say_so() -> None:
    partial = line(
        A,
        Decimal("1"),
        partial=True,
        benchmarks=(against("0.5", "0.5"),),
    )
    later = line(
        B,
        Decimal("2"),
        start=date(2026, 1, 5),
        benchmarks=(BenchmarkReturn(None, Gap(ReturnReason.NO_BENCHMARK), None),),
    )
    portfolio = line(None, Decimal("1"), Gap(ReturnReason.NO_SOLUTION))
    shown = returns_lines(
        status(PeriodBlock("since_start", START, END, portfolio, (partial, later)))
    )

    assert "XIRR unavailable: no single money-weighted rate" in shown[4]
    assert shown[5].endswith("(+0.50 points)  (not held all period)")
    assert shown[6].endswith(
        "vs benchmark unavailable: no benchmark is set  (from 2026-01-05)"
    )


def test_flagged_holdings_empty_and_failed() -> None:
    shown = returns_lines(status(*example().blocks, flagged=2))
    assert "  The reconciliation flags 2 holdings." in shown
    assert not any("flags" in each for each in returns_lines(example()))

    assert returns_lines(status()) == ["Returns", "  Nothing to measure yet."]
    failed = ReturnsStatus((), {}, "DKK", None, empty=False, failed=True)
    assert returns_lines(failed) == ["Returns", "  Returns could not be computed."]


def test_two_listings_of_one_name_show_their_exchange() -> None:
    other = Identity(isin=A.isin, mic="XNYS", currency="USD")
    holdings = (line(A, Decimal("1")), line(other, Decimal("2")))
    found = ReturnsStatus(
        (PeriodBlock("1y", START, END, line(None, Decimal("1")), holdings),),
        {A: "Example A", other: "Example A"},
        "DKK",
        None,
        empty=False,
    )

    text = "\n".join(returns_lines(found))

    assert f"Example A ({A.mic})" in text and "Example A (XNYS)" in text


def document(found: ReturnsStatus) -> str:
    return render(
        StatusReport((), 0, returns=found),
        generated=datetime(2026, 12, 23, tzinfo=UTC),
        disclaimer="Research only.",
        terminal=TerminalText(),
    )


def test_the_report_has_the_same_section_with_escaped_names() -> None:
    found = example()
    hostile = ReturnsStatus(
        found.blocks, {A: "Ex|ample <b>", B: "Example B"}, "DKK", None, empty=False
    )

    text = document(hostile)

    assert "## Returns" in text
    assert "Securities only, cash excluded." in text
    assert "### 1y: 2025-12-23 to 2026-12-23" in text
    assert "| Portfolio | 12.40% | 11.02% per year | XNAS 9.80% | +2.60 |" in text
    assert "Ex\\|ample" in text and "<b>" not in text
    assert "no price for Example B on 2025-03-13" in text


def test_the_report_says_when_there_is_nothing_or_it_failed() -> None:
    assert "## Returns\n\nNothing to measure yet." in document(status())
    failed = document(ReturnsStatus((), {}, "DKK", None, empty=False, failed=True))
    assert "Returns could not be computed." in failed
    assert "- [ ] Returns could not be computed" in failed


def test_a_name_in_a_reason_cannot_control_the_terminal() -> None:
    hostile = "Ex\x1b[2Jample\nB"
    portfolio = line(None, Gap(ReturnReason.PRICE_MISSING, START, instrument=B))
    found = ReturnsStatus(
        (PeriodBlock("1y", START, END, portfolio, (line(B, Decimal("1")),)),),
        {B: hostile},
        "DKK",
        None,
        empty=False,
    )

    shown = returns_lines(found)

    assert all(text.isprintable() for text in shown)
    assert r"no price for Ex\x1b[2Jample\nB on 2025-12-23" in shown[4]


def test_a_line_without_a_return_shows_its_reason_only() -> None:
    # US5-AS1: no benchmark figures beside it, in either output
    gap = Gap(ReturnReason.PRICE_MISSING, START)
    compared = (against("9.8", "2.6"),)
    block = PeriodBlock(
        "1y",
        START,
        END,
        line(None, gap, gap, benchmarks=compared),
        (line(A, gap, benchmarks=compared),),
    )
    found = status(block)

    assert returns_lines(found)[4:] == [
        "    Portfolio     unavailable: no price on 2025-12-23",
        "    Example A     unavailable: no price on 2025-12-23",
    ]
    text = document(found)
    assert "| Portfolio | unavailable: no price on 2025-12-23 |  |  |  |  |" in text
    assert "9.80%" not in text
