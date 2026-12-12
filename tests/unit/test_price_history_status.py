"""What `status` shows of price histories, on fakes and a frozen clock (spec 013, US7).

Every instrument is made up. Nothing is fetched or computed.
"""

from datetime import date
from typing import Any

from agentic_investment_research.application.price_history import (
    PriceHistoryRow,
    StoredHistory,
    price_history_status,
)
from agentic_investment_research.domain.technicals import HistoryState
from tests.market_data_harness import BANK, NOW, THEME, World, instrument

Documented = dict[str, dict[str, Any]]


def status_rows(w: World) -> dict[int, PriceHistoryRow]:
    found = price_history_status(
        store=w.store,
        history_store=w.history_store,
        calendars=w.calendars,
        clock=w.clock,
        config=w.config,
    )
    return {row.instrument_id: row for row in found.rows}


def stored(
    instrument_id: int, *, state: HistoryState, asked_from: date | None
) -> StoredHistory:
    return StoredHistory(
        instrument_id=instrument_id,
        source="eodhd",
        state=state,
        reason=None,
        oldest=None,
        newest=None,
        sessions=0,
        asked_from=asked_from,
        split_list_id=None,
        splits_checked_at=None,
        updated_at=NOW,
    )


def test_a_target_with_no_stored_history_is_shown_not_left_out(
    documented: Documented,
) -> None:
    # US7-AS4, REQ-018: right after upgrading, before any update ran
    w = World(documented, inputs=[BANK, THEME])

    rows = status_rows(w)

    bank = rows[1]
    assert (bank.state, bank.sessions, bank.oldest, bank.newest) == (
        HistoryState.PENDING,
        0,
        None,
        None,
    )
    assert bank.splits_wait is False
    theme = rows[3]  # routed to holdings_export: no provider
    assert (theme.state, theme.sessions) == (HistoryState.NO_SOURCE, 0)


def test_a_pending_history_says_whether_the_window_or_the_split_list_waits(
    documented: Documented,
) -> None:
    # US7-AS2, REQ-018: one bar left by slice 4 does not make it a split list wait
    filled = instrument(BANK, instrument_id=7, isin="DK0000000076")
    w = World(documented, inputs=[BANK, filled])
    w.history_store.save_history_state(
        stored(1, state=HistoryState.PENDING, asked_from=None)
    )
    w.history_store.save_history_state(
        stored(7, state=HistoryState.PENDING, asked_from=date(2025, 11, 24))
    )

    rows = status_rows(w)

    assert rows[1].splits_wait is False
    assert rows[7].splits_wait is True
