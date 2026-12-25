"""Read-only price-history and split evidence for policy review calculations."""

from collections import defaultdict
from collections.abc import Mapping

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import distinct_on

from agentic_investment_research.application.policy.policy import (
    PolicyHistoryRequest,
    StoredPolicyHistory,
)
from agentic_investment_research.domain.market.market_data import PricePoint
from agentic_investment_research.domain.market.technicals import (
    HistoryState,
    SplitEvent,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.database.market_data import (
    Connected,
    price_point,
)
from agentic_investment_research.infrastructure.database.tables import (
    price_histories,
    price_points,
    split_events,
    split_lists,
)


class PostgresPolicyReader(Connected):
    """Fetch stored recent-high inputs without writes or provider access."""

    def recent_histories(
        self, requests: tuple[PolicyHistoryRequest, ...]
    ) -> Mapping[Identity, StoredPolicyHistory]:
        if not requests:
            return {}
        pair_filters = [
            and_(
                price_histories.c.instrument_id == item.instrument_id,
                price_histories.c.source == item.source,
            )
            for item in requests
        ]
        bars_filters = [
            and_(
                price_points.c.instrument_id == item.instrument_id,
                price_points.c.source == item.source,
                price_points.c.as_of >= item.first,
                price_points.c.as_of <= item.last,
                price_points.c.adjusted.is_(False),
            )
            for item in requests
        ]
        with self._connect() as connection, connection.begin():
            connection.exec_driver_sql("set transaction read only")
            states = {
                (row.instrument_id, row.source): row
                for row in connection.execute(
                    select(price_histories).where(or_(*pair_filters))
                )
            }
            bars: dict[tuple[int, str], list[PricePoint]] = defaultdict(list)
            for row in connection.execute(
                select(price_points)
                .where(or_(*bars_filters))
                .ext(
                    distinct_on(
                        price_points.c.instrument_id,
                        price_points.c.source,
                        price_points.c.as_of,
                    )
                )
                .order_by(
                    price_points.c.instrument_id,
                    price_points.c.source,
                    price_points.c.as_of,
                    price_points.c.retrieved_at.desc(),
                    price_points.c.id.desc(),
                )
            ):
                point = price_point(row)
                bars[(point.instrument_id, point.source)].append(point)
            split_ids = {
                row.split_list_id
                for row in states.values()
                if row.split_list_id is not None
            }
            split_sources = {}
            if split_ids:
                split_sources = {
                    row.id: row
                    for row in connection.execute(
                        select(split_lists).where(split_lists.c.id.in_(split_ids))
                    )
                }
            events_by_list: dict[int, list[SplitEvent]] = defaultdict(list)
            if split_ids:
                for row in connection.execute(
                    select(split_events)
                    .where(split_events.c.split_list_id.in_(split_ids))
                    .order_by(split_events.c.split_list_id, split_events.c.ex_date)
                ):
                    events_by_list[row.split_list_id].append(
                        SplitEvent(row.ex_date, row.ratio_new, row.ratio_old)
                    )

        result = {}
        for request in requests:
            key = (request.instrument_id, request.source)
            state = states.get(key)
            split_id = None if state is None else state.split_list_id
            split_row = split_sources.get(split_id) if split_id is not None else None
            points = bars.get(key, [])
            result[request.instrument] = StoredPolicyHistory(
                source=request.source,
                closes=tuple((point.as_of, point.close) for point in points),
                split_events=(
                    () if split_id is None else tuple(events_by_list.get(split_id, ()))
                ),
                split_list_id=split_id,
                history_available=state is not None
                and HistoryState(state.state) is not HistoryState.NO_SOURCE
                and bool(points),
                split_list_available=split_row is not None,
            )
        return result
