"""What `status` shows of price histories, on fakes and a frozen clock (spec 013, US7).

Every instrument is made up. Nothing is fetched or computed.
"""

from datetime import date
from typing import Any

from agentic_investment_research.application.market.market_data import (
    FetchAttempt,
    first_session,
    subject_of_instrument,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryRow,
    StoredHistory,
    price_history_status,
)
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.domain.market.technicals import HistoryState
from tests.support.market_data_harness import (
    BANK,
    NOW,
    UNROUTED,
    World,
    euronext,
    instrument,
)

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
    w = World(documented, inputs=[BANK, UNROUTED], **euronext(documented))

    rows = status_rows(w)

    bank = rows[1]
    assert (bank.state, bank.sessions, bank.oldest, bank.newest) == (
        HistoryState.PENDING,
        0,
        None,
        None,
    )
    assert bank.splits_wait is False
    theme = rows[3]  # on Euronext, routed to holdings_export: no provider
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


def test_the_split_list_waits_only_once_the_current_window_was_filled(
    documented: Documented,
) -> None:
    # US7-AS2, REQ-018: after `history_days` is raised, the longer window waits
    w = World(documented, inputs=[BANK])
    first = first_session(w.calendars, NOW, w.config, w.config.calendars.get("XCSE"))
    state = stored(1, state=HistoryState.PENDING, asked_from=first)
    w.history_store.save_history_state(state)
    assert status_rows(w)[1].splits_wait is True

    raised = World(
        documented,
        inputs=[BANK],
        history_store=w.history_store,
        technicals__history_days=300,
    )

    assert status_rows(raised)[1].splits_wait is False


def test_with_no_stored_history_a_missing_api_key_is_shown_as_the_update_would(
    documented: Documented,
) -> None:
    # US7-AS4: the update would store `pending (no_api_key)`
    w = World(documented, inputs=[BANK], keys=("twelvedata",))

    bank = status_rows(w)[1]

    assert (bank.state, bank.reason) == (HistoryState.PENDING, Reason.NO_API_KEY)


def test_with_no_stored_history_a_market_the_provider_cannot_name_has_no_source(
    documented: Documented,
) -> None:
    # US7-AS4: the price request already recorded that no source serves the market
    w = World(documented, inputs=[BANK])
    w.store.save_attempt(
        FetchAttempt(
            subject=subject_of_instrument(1),
            source="eodhd",
            attempted_at=NOW,
            state=FetchState.NOT_FETCHED,
            reason=Reason.NO_SOURCE,
        )
    )

    bank = status_rows(w)[1]

    assert (bank.state, bank.reason) == (HistoryState.NO_SOURCE, Reason.NO_SOURCE)
