"""What `status` shows of market structure, on fakes and a frozen clock (spec 021, US6).

Every instrument and price is made up. Nothing is fetched, computed or written.
"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.status import StatusReport
from agentic_investment_research.application.structure import (
    StructureRow,
    StructureStatus,
    structure_status,
)
from agentic_investment_research.domain.structure import (
    MarketState,
    PriceZone,
    StructureReason,
    StructureResult,
    SwingPoint,
)
from agentic_investment_research.interfaces.cli.formatting import ZONES_EXPLAINED
from agentic_investment_research.interfaces.cli.render.status import print_status
from agentic_investment_research.interfaces.cli.status_markdown import _structure
from tests.market_data_harness import BANK, NOW, TECH, World, instrument

Documented = dict[str, dict[str, Any]]
# NOW is Friday 2026-12-11 12:00: Thursday's close is the latest
THURSDAY = date(2026, 12, 10)
OLD = date(2026, 12, 3)
WATCHED = instrument(
    BANK,
    instrument_id=4,
    isin="DK0000000043",
    name="Synthetic Watch Co",
    held=False,
    on_watchlist=True,
)
BENCH = instrument(
    BANK,
    instrument_id=5,
    isin="DK0000000050",
    name="Synthetic Index",
    held=False,
    benchmark_markets=("XCSE",),
)


def zone(bottom: str, top: str, role: str, strong: bool = False) -> PriceZone:
    touches = tuple(
        SwingPoint("low", date(2026, 11, day), Decimal(price), date(2026, 11, day))
        for day, price in ((2, bottom), (3, top), (4, top))[: 3 if strong else 2]
    )
    return PriceZone(
        Decimal(bottom),
        Decimal(top),
        touches,
        role,  # type: ignore[arg-type]
        date(2026, 11, 3),
        "strong" if strong else None,
    )


UPTREND = MarketState("uptrend", date(2026, 12, 4), (date(2026, 11, 2),))
RANGE = MarketState(
    "range",
    date(2026, 12, 9),
    (date(2026, 11, 2),),
    top=Decimal("110.004"),
    bottom=Decimal("95"),
)


def put(
    w: World,
    instrument_id: int,
    state: StructureResult,
    zones: StructureResult,
    as_of: date = THURSDAY,
    computed_at: datetime = NOW,
    adjustment: str = "split",
) -> None:
    w.structure_store.add_structure_results(
        [
            StructureRow(
                instrument_id,
                as_of,
                result,
                w.config.structure,
                {"provider": "eodhd", "adjustment": adjustment},
                "a" * 64,
                computed_at,
            )
            for result in (state, zones)
        ]
    )


def seeded(documented: Documented) -> World:
    w = World(
        documented,
        inputs=[BANK, TECH, WATCHED, BENCH],
        technicals__use_adjusted_prices=True,
    )
    put(
        w,
        1,
        StructureResult("market_state", UPTREND),
        StructureResult(
            "zones",
            (
                zone("100", "101", "support"),
                zone("130", "131", "resistance", strong=True),
            ),
        ),
    )
    short = {
        "reason": StructureReason.INSUFFICIENT_HISTORY,
        "needed": 60,
        "available": 59,
    }
    put(
        w,
        2,
        StructureResult("market_state", **short),  # type: ignore[arg-type]
        StructureResult("zones", **short),  # type: ignore[arg-type]
        as_of=OLD,
    )
    put(w, 5, StructureResult("market_state", RANGE), StructureResult("zones", ()))
    return w


def status_of(w: World) -> StructureStatus:
    return structure_status(
        store=w.store,
        structure_store=w.structure_store,
        calendars=w.calendars,
        clock=w.clock,
        config=w.config,
    )


def terminal(status: StructureStatus, capsys: pytest.CaptureFixture[str]) -> list[str]:
    print_status(StatusReport((), 0, no_accounts=True, structure=status))
    out = capsys.readouterr().out
    return out[out.index("Market structure") :].splitlines()


def test_each_target_shows_its_state_and_zones_in_the_terminal(
    documented: Documented, capsys: pytest.CaptureFixture[str]
) -> None:
    # US6-AS1 to US6-AS3
    lines = terminal(status_of(seeded(documented)), capsys)

    assert [line.split() for line in lines] == [
        line.split()
        for line in [
            "Market structure",
            '  "Synthetic Bank A/S"  XCSE  uptrend  as of 2026-12-10  '
            "confirmed 2026-12-04",
            "        support     100.00 – 101.00  2 touches",
            "        resistance  130.00 – 131.00  3 touches  strong",
            '  "Synthetic Index"  XCSE  range 95.00 – 110.00  as of 2026-12-10  '
            "confirmed 2026-12-09  (benchmark XCSE)",
            "        no zones",
            # Nothing available goes last, and a shared reason is said once
            '  "Synthetic Tech Inc"  XNAS  unavailable (insufficient_history: '
            "needs 60, has 59)  as of 2026-12-03  stale",
            '  "Synthetic Watch Co"  XCSE  none computed  (watchlist)',
            f"  {ZONES_EXPLAINED}",
        ]
    ]


def test_too_few_swings_affect_the_state_line_only(
    documented: Documented, capsys: pytest.CaptureFixture[str]
) -> None:
    w = World(documented, inputs=[BANK], technicals__use_adjusted_prices=True)
    put(
        w,
        1,
        StructureResult("market_state", reason=StructureReason.INSUFFICIENT_SWINGS),
        StructureResult("zones", ()),
    )

    lines = terminal(status_of(w), capsys)

    assert "unavailable (insufficient_swings)  as of 2026-12-10" in lines[1]
    assert "confirmed" not in lines[1]
    assert lines[2].strip() == "no zones"


def test_the_report_has_the_same_content(documented: Documented) -> None:
    text = "\n".join(_structure(status_of(seeded(documented))))

    assert text.startswith("## Market structure\n")
    for expected in (
        "uptrend",
        "2026\\-12\\-04",
        "Support (below)",
        "| 100.00 – 101.00 (2 touches) | — | 130.00 – 131.00 (3 touches, strong) |",
        "strong",
        "insufficient\\_history",
        "stale",
        "range 95.00",
        "no zones",
        "none computed",
        "watchlist",
    ):
        assert expected.replace("\\", "") in text.replace("\\", ""), expected


def test_the_zones_of_a_role_share_a_cell_with_the_nearest_first(
    documented: Documented, capsys: pytest.CaptureFixture[str]
) -> None:
    w = World(documented, inputs=[BANK], technicals__use_adjusted_prices=True)
    zones = (
        zone("90", "91", "support"),
        zone("100", "101", "support", strong=True),
        zone("110", "112", "at_price"),
        zone("130", "131", "resistance"),
        zone("140", "142", "resistance"),
    )
    put(w, 1, StructureResult("market_state", UPTREND), StructureResult("zones", zones))
    status = status_of(w)

    assert (
        "| 100.00 – 101.00 (3 touches, strong)<br>90.00 – 91.00 (2 touches) "
        "| 110.00 – 112.00 (2 touches) "
        "| 130.00 – 131.00 (2 touches)<br>140.00 – 142.00 (2 touches) |"
    ) in "\n".join(_structure(status))
    lines = [line.split() for line in terminal(status, capsys)]
    assert [line[0] for line in lines[2:7]] == [
        "support",
        "support",
        "at",
        "resistance",
        "resistance",
    ]
    assert (lines[2][1], lines[3][1]) == ("100.00", "90.00")
    assert (lines[5][1], lines[6][1]) == ("130.00", "140.00")


def test_the_report_has_no_market_column_and_wraps_long_names(
    documented: Documented,
) -> None:
    status = status_of(seeded(documented))
    long = replace(status.rows[0], name="Synthetic Northern Shipping & Logistics A/S")

    text = "\n".join(_structure(replace(status, rows=(long,))))

    assert "| Instrument | State | Support (below) |" in text
    assert "| Synthetic Northern<br>Shipping &amp; Logistics<br>A/S | uptrend |" in text


def test_a_target_with_zones_but_no_state_comes_before_one_with_nothing(
    documented: Documented,
) -> None:
    w = World(documented, inputs=[BANK, TECH], technicals__use_adjusted_prices=True)
    no_history = StructureReason.NO_HISTORY
    put(
        w,
        1,
        StructureResult("market_state", reason=no_history),
        StructureResult("zones", reason=no_history),
    )
    put(
        w,
        2,
        StructureResult("market_state", reason=StructureReason.INSUFFICIENT_SWINGS),
        StructureResult("zones", (zone("50", "51", "support"),)),
    )

    rows = [line for line in _structure(status_of(w)) if line.startswith("| Synthetic")]

    assert ["Tech" in row for row in rows] == [True, False]


def test_with_no_targets_it_says_none_yet(
    documented: Documented, capsys: pytest.CaptureFixture[str]
) -> None:
    status = status_of(World(documented))

    assert terminal(status, capsys)[:2] == ["Market structure", "  none yet"]
    assert "None yet." in _structure(status)


def test_status_writes_and_requests_nothing(documented: Documented) -> None:
    w = seeded(documented)
    before = list(w.structure_store.results)

    status_of(w)

    assert w.structure_store.results == before
    assert w.requests() == []
    assert w.history_store.indicators == []


def test_only_results_of_the_current_settings_are_shown(
    documented: Documented,
) -> None:
    w = seeded(documented)
    w2 = World(
        documented,
        inputs=[BANK],
        structure_store=w.structure_store,
        technicals__use_adjusted_prices=True,
        technicals__structure__zones__width_pct=Decimal("2.5"),
    )

    (row,) = status_of(w2).rows

    assert (row.state, row.zones, row.as_of, row.stale) == (None, None, None, False)


def test_no_section_without_a_structure_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    print_status(StatusReport((), 0, no_accounts=True))

    assert "Market structure" not in capsys.readouterr().out
