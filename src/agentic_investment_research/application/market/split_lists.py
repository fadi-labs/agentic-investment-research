"""The stored split lists, and the rule that says whether a list serves a price date
(spec 034, research R5, REQ-006; spec 035, research R3).

The returns and the risk measures share it, so that one function loads the lists, one
decides whether a list is usable for the date of a price, and one finds the ledger's
share changes. Nothing here fetches, writes or logs.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from agentic_investment_research.application.market.market_data import MarketDataStore
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStore,
    subject_of_splits,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.domain.market.market_data import FetchState, PricePoint
from agentic_investment_research.domain.market.price_routing import current_source
from agentic_investment_research.domain.market.technicals import SplitEvent
from agentic_investment_research.domain.portfolio.broker_export import TransactionType
from agentic_investment_research.domain.portfolio.instruments import Identity


@dataclass(frozen=True)
class SplitListRules:
    """What loading the lists reads from the settings, as values."""

    zone: ZoneInfo
    routing: Mapping[str, tuple[str, ...]]  # market or `fallback` to the price sources
    # The sources that cannot signal a split, whose list has an age
    unsignalled: frozenset[str]


@dataclass(frozen=True)
class SplitLists:
    """Per instrument the listed splits of its stored lists, one per ex-date; the
    instruments whose source, the one that serves them as the price history judges it,
    has a stored list, also one with no split, with the date it was retrieved when that
    source cannot signal a split and None when it can; and those where that source was
    asked for the list again and did not answer."""

    events: Mapping[int, tuple[SplitEvent, ...]]
    listed: Mapping[int, date | None]
    awaited: frozenset[int]

    def usable(self, number: int | None, priced: date, max_age_days: int) -> bool:
        """Whether the list serves a price dated `priced` (spec 034, REQ-014).

        With no list, or one retrieved too long before `priced`, a split would read as a
        price move. Each date of a figure is checked, so its newest price decides.
        """
        if number is None or number not in self.listed:
            return False
        retrieved = self.listed[number]
        return retrieved is None or (priced - retrieved).days < max_age_days


def split_lists(
    numbers: Mapping[Identity, int],
    points: Mapping[int, tuple[PricePoint, ...]],
    history: PriceHistoryStore,
    market: MarketDataStore,
    rules: SplitListRules,
) -> SplitLists:
    """The stored split lists of the instruments, from what is stored only."""
    states = history.history_states()
    events: dict[int, dict[date, SplitEvent]] = {}
    stored: dict[tuple[int, str], date] = {}
    for (number, source), state in sorted(states.items()):
        if state.split_list_id is None:
            continue
        found = history.split_list(state.split_list_id)
        if found is None:
            continue
        # Also an unchanged answer is a new retrieval, which the state records
        checked = state.splits_checked_at or found.retrieved_at
        stored[(number, source)] = checked.astimezone(rules.zone).date()
        for event in found.events:
            events.setdefault(number, {}).setdefault(event.ex_date, event)
    listed: dict[int, date | None] = {}
    awaited: set[int] = set()
    attempts = market.attempts()
    for identity, number in numbers.items():
        newest: dict[str, date] = {}
        for point in points.get(number, ()):
            newest[point.source] = max(
                point.as_of, newest.get(point.source, point.as_of)
            )
        source = current_source(
            rules.routing.get(identity.mic or "", rules.routing["fallback"]), newest
        )
        # Prices from the holdings export only say nothing of splits
        if newest and (number, source) in stored:
            aged = source in rules.unsignalled
            listed[number] = stored[(number, source)] if aged else None
        attempt = attempts.get((subject_of_splits(number), source))
        if attempt is not None and attempt.state in (
            FetchState.FAILED,
            FetchState.NOT_FETCHED,
        ):
            awaited.add(number)
    return SplitLists(
        events={number: tuple(found.values()) for number, found in events.items()},
        listed=listed,
        awaited=frozenset(awaited),
    )


def share_changes(rebuilds: Sequence[AccountRebuild]) -> dict[Identity, set[date]]:
    """The dates of the `split` rows and corporate events of each instrument."""
    found: dict[Identity, set[date]] = {}
    for each in rebuilds:
        moved = {move.source for move in each.rebuilt.moves}
        for entry in each.entries:
            row = entry.row
            if entry.instrument is None or row.dedup_key in each.rebuilt.cash_only:
                continue
            event = row.type in (
                TransactionType.TRANSFER_IN,
                TransactionType.TRANSFER_OUT,
            )
            if row.type is TransactionType.SPLIT or (
                event and row.amount.value == 0 and row.dedup_key not in moved
            ):
                found.setdefault(entry.instrument, set()).add(row.trade_date)
    return found
