"""Price history on PostgreSQL: history states and split lists (spec 013, data-model.md).

Nothing here logs or traces, and no error text is read. `split_lists` and `split_events`
only gain rows; a list that is stored already is not stored again.
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on, insert

from agentic_investment_research.application.market.price_history import (
    IndicatorRow,
    SplitList,
    StoredHistory,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.domain.market.technicals import (
    HistoryState,
    IndicatorResult,
    SplitEvent,
    Unavailable,
    parameters_key,
    split_list_key,
)
from agentic_investment_research.infrastructure.database.market_data import (
    Connected,
    as_utc,
)
from agentic_investment_research.infrastructure.database.tables import (
    indicator_values,
    price_histories,
    split_events,
    split_lists,
)


class PostgresPriceHistoryStore(Connected):
    """A `PriceHistoryStore`. Each call has its own connection and transaction."""

    def history_states(self) -> dict[tuple[int, str], StoredHistory]:
        with self._connect() as connection:
            return {
                (row.instrument_id, row.source): StoredHistory(
                    instrument_id=row.instrument_id,
                    source=row.source,
                    state=HistoryState(row.state),
                    reason=None if row.reason is None else Reason(row.reason),
                    oldest=row.oldest,
                    newest=row.newest,
                    sessions=row.sessions,
                    asked_from=row.asked_from,
                    split_list_id=row.split_list_id,
                    splits_checked_at=(
                        None
                        if row.splits_checked_at is None
                        else as_utc(row.splits_checked_at)
                    ),
                    updated_at=as_utc(row.updated_at),
                )
                for row in connection.execute(select(price_histories))
            }

    def save_history_state(self, state: StoredHistory) -> None:
        values = {
            "instrument_id": state.instrument_id,
            "source": state.source,
            "state": state.state.value,
            "reason": None if state.reason is None else state.reason.value,
            "oldest": state.oldest,
            "newest": state.newest,
            "sessions": state.sessions,
            "asked_from": state.asked_from,
            "split_list_id": state.split_list_id,
            "splits_checked_at": state.splits_checked_at,
            "updated_at": state.updated_at,
        }
        statement = insert(price_histories).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["instrument_id", "source"],
            set_={
                k: v for k, v in values.items() if k not in ("instrument_id", "source")
            },
        )
        with self._connect() as connection, connection.begin():
            connection.execute(statement)

    def add_split_list(
        self,
        instrument_id: int,
        source: str,
        events: Sequence[SplitEvent],
        retrieved_at: datetime,
    ) -> int:
        key = split_list_key(events)
        statement = (
            insert(split_lists)
            .values(
                instrument_id=instrument_id,
                source=source,
                retrieved_at=retrieved_at,
                content_key=key,
            )
            .on_conflict_do_nothing()
            .returning(split_lists.c.id)
        )
        with self._connect() as connection, connection.begin():
            added = connection.execute(statement).first()
            if added is not None:
                if events:
                    connection.execute(
                        insert(split_events),
                        [
                            {
                                "split_list_id": added.id,
                                "ex_date": event.ex_date,
                                "ratio_new": event.new,
                                "ratio_old": event.old,
                            }
                            for event in events
                        ],
                    )
                return int(added.id)
            existing = connection.execute(
                select(split_lists.c.id).where(
                    split_lists.c.instrument_id == instrument_id,
                    split_lists.c.source == source,
                    split_lists.c.content_key == key,
                )
            ).one()
            return int(existing.id)

    def split_list(self, list_id: int) -> SplitList | None:
        with self._connect() as connection:
            row = connection.execute(
                select(split_lists).where(split_lists.c.id == list_id)
            ).first()
            if row is None:
                return None
            events = tuple(
                SplitEvent(each.ex_date, each.ratio_new, each.ratio_old)
                for each in connection.execute(
                    select(split_events)
                    .where(split_events.c.split_list_id == list_id)
                    .order_by(split_events.c.ex_date)
                )
            )
        return SplitList(
            id=row.id,
            instrument_id=row.instrument_id,
            source=row.source,
            retrieved_at=as_utc(row.retrieved_at),
            events=events,
        )

    def add_indicator_values(self, rows: Sequence[IndicatorRow]) -> int:
        if not rows:
            return 0
        values = [
            {
                "instrument_id": each.instrument_id,
                "as_of": each.as_of,
                "name": each.result.name,
                "component": each.result.component,
                "parameters": dict(each.result.parameters),
                "parameters_key": parameters_key(each.result.parameters),
                "status": each.result.status,
                "reason": None
                if each.result.reason is None
                else each.result.reason.value,
                "needed": each.result.needed,
                "available": each.result.available,
                "value": each.result.value,
                "source_series": dict(each.source_series),
                "series_key": each.series_key,
                "computed_at": each.computed_at,
            }
            for each in rows
        ]
        statement = (
            insert(indicator_values)
            .values(values)
            .on_conflict_do_nothing()
            .returning(indicator_values.c.id)
        )
        with self._connect() as connection, connection.begin():
            return len(connection.execute(statement).all())

    def current_indicators(self, *, adjusted: bool) -> tuple[IndicatorRow, ...]:
        adjustment = indicator_values.c.source_series["adjustment"].as_string()
        statement = (
            select(indicator_values)
            .where(
                adjustment.is_distinct_from("none")
                if adjusted
                else adjustment == "none"
            )
            .ext(
                distinct_on(
                    indicator_values.c.instrument_id,
                    indicator_values.c.name,
                    indicator_values.c.component,
                    indicator_values.c.parameters_key,
                )
            )
            .order_by(
                indicator_values.c.instrument_id,
                indicator_values.c.name,
                indicator_values.c.component,
                indicator_values.c.parameters_key,
                indicator_values.c.as_of.desc(),
                indicator_values.c.computed_at.desc(),
                indicator_values.c.id.desc(),
            )
        )
        with self._connect() as connection:
            return tuple(
                IndicatorRow(
                    instrument_id=row.instrument_id,
                    as_of=row.as_of,
                    result=IndicatorResult(
                        name=row.name,
                        parameters=tuple(
                            (str(key), int(number))
                            for key, number in row.parameters.items()
                        ),
                        component=row.component,
                        value=row.value,
                        reason=None if row.reason is None else Unavailable(row.reason),
                        needed=row.needed,
                        available=row.available,
                    ),
                    source_series=row.source_series,
                    series_key=row.series_key,
                    computed_at=as_utc(row.computed_at),
                )
                for row in connection.execute(statement)
            )
