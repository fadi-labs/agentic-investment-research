"""Market data on PostgreSQL: the store and the request budget (spec 012, R8 and R11).

Nothing here logs or traces, and no error text is read. `price_points` and `fx_rates`
only gain rows, and a value that is stored already is not stored again.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import Connection, Row, Select, case, delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    FetchAttempt,
    HistoryFetch,
    HoldingsPrice,
    StoredSymbol,
    TargetInput,
    window_end,
    window_start,
)
from agentic_investment_research.application.settings.settings_models import (
    DatabaseSettings,
    RateLimit,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    FxRate,
    Note,
    PricePoint,
    Reason,
    current_value,
)
from agentic_investment_research.infrastructure.database.connection import connect
from agentic_investment_research.infrastructure.database.tables import (
    benchmarks,
    fetch_attempts,
    fx_history_fetches,
    fx_rates,
    instrument_links,
    instruments,
    portfolio_snapshots,
    price_points,
    provider_symbols,
    request_windows,
    snapshot_holdings,
    transactions,
)

# Windows older than this are deleted (research R8)
_KEEP_WINDOWS = timedelta(days=2)  # not a setting: how long request counts are kept


class Connected:
    def __init__(self, settings: DatabaseSettings) -> None:
        self._settings = settings

    def _connect(self) -> Connection:
        settings = self._settings
        return connect(settings, settings.name, settings.connect_timeout_seconds)


class PostgresMarketDataStore(Connected):
    """A `MarketDataStore`. Each call has its own connection and transaction."""

    # Reads

    def target_inputs(self) -> tuple[TargetInput, ...]:
        with self._connect() as connection:
            held = _held_ids(connection)
            by_market = _benchmark_markets(connection)
            by_source = _latest_by_source(connection)
            return tuple(
                _target_input(row, held, by_market, by_source)
                for row in connection.execute(_priceable())
                if row.id in held or row.id in by_market or row.on_watchlist
            )

    def past_inputs(self) -> tuple[TargetInput, ...]:
        moved = (
            select(
                instrument_links.c.instrument_id,
                func.max(transactions.c.trade_date).label("last_moved"),
            )
            .join(transactions, transactions.c.id == instrument_links.c.transaction_id)
            .group_by(instrument_links.c.instrument_id)
        )
        with self._connect() as connection:
            held = _held_ids(connection)
            by_market = _benchmark_markets(connection)
            by_source = _latest_by_source(connection)
            last = {
                row.instrument_id: row.last_moved for row in connection.execute(moved)
            }
            return tuple(
                replace(
                    _target_input(row, held, by_market, by_source),
                    last_moved=last[row.id],
                )
                for row in connection.execute(_priceable())
                if row.id in last and row.id not in held and row.id not in by_market
            )

    def symbol(self, instrument_id: int, provider: str) -> StoredSymbol | None:
        with self._connect() as connection:
            row = connection.execute(
                select(provider_symbols).where(
                    provider_symbols.c.instrument_id == instrument_id,
                    provider_symbols.c.provider == provider,
                )
            ).first()
        if row is None:
            return None
        return StoredSymbol(
            symbol=row.symbol,
            listing_currency=row.listing_currency,
            origin=cast(Literal["search", "override"], row.origin),
            found_at=as_utc(row.found_at),
        )

    def attempts(self) -> dict[tuple[str, str], FetchAttempt]:
        with self._connect() as connection:
            return {
                (row.subject, row.source): _attempt(row)
                for row in connection.execute(
                    # Not the attempts of other kinds of fetch (spec 024)
                    select(fetch_attempts).where(
                        fetch_attempts.c.subject.op("~")(
                            "^(instrument|history|splits|fx):"
                        )
                    )
                )
            }

    def holdings_export_price(self, instrument_id: int) -> HoldingsPrice | None:
        query = (
            select(
                snapshot_holdings.c.last_price,
                snapshot_holdings.c.last_price_currency,
                portfolio_snapshots.c.as_of,
                portfolio_snapshots.c.imported_at,
            )
            .select_from(instrument_links)
            .join(
                snapshot_holdings,
                (snapshot_holdings.c.snapshot_id == instrument_links.c.snapshot_id)
                & (snapshot_holdings.c.row_number == instrument_links.c.row_number),
            )
            .join(
                portfolio_snapshots,
                portfolio_snapshots.c.id == snapshot_holdings.c.snapshot_id,
            )
            .where(instrument_links.c.instrument_id == instrument_id)
            .order_by(
                portfolio_snapshots.c.as_of.desc(),
                portfolio_snapshots.c.imported_at.desc(),
                portfolio_snapshots.c.id.desc(),
            )
            .limit(1)
        )
        with self._connect() as connection:
            row = connection.execute(query).first()
        # The latest snapshot decides: an older price is not carried forward
        if row is None or row.last_price is None:
            return None
        return HoldingsPrice(
            close=row.last_price,
            currency=row.last_price_currency,
            as_of=row.as_of,
            retrieved_at=as_utc(row.imported_at),
        )

    def current_prices(self, routed: Mapping[int, str]) -> dict[int, PricePoint]:
        latest = (
            select(
                price_points.c.instrument_id,
                func.max(price_points.c.as_of).label("latest"),
            )
            .group_by(price_points.c.instrument_id)
            .subquery()
        )
        query = select(price_points).join(
            latest,
            (latest.c.instrument_id == price_points.c.instrument_id)
            & (latest.c.latest == price_points.c.as_of),
        )
        by_instrument: dict[int, list[PricePoint]] = defaultdict(list)
        with self._connect() as connection:
            for row in connection.execute(query):
                by_instrument[row.instrument_id].append(price_point(row))
        current = {
            key: current_value(points, routed.get(key, ""))
            for key, points in by_instrument.items()
        }
        return {key: point for key, point in current.items() if point is not None}

    def current_rates(self, routed: str) -> dict[tuple[str, str], FxRate]:
        latest = (
            select(
                fx_rates.c.base,
                fx_rates.c.quote,
                func.max(fx_rates.c.as_of).label("latest"),
            )
            .group_by(fx_rates.c.base, fx_rates.c.quote)
            .subquery()
        )
        query = select(fx_rates).join(
            latest,
            (latest.c.base == fx_rates.c.base)
            & (latest.c.quote == fx_rates.c.quote)
            & (latest.c.latest == fx_rates.c.as_of),
        )
        by_pair: dict[tuple[str, str], list[FxRate]] = defaultdict(list)
        with self._connect() as connection:
            for row in connection.execute(query):
                by_pair[(row.base, row.quote)].append(fx_rate(row))
        current = {
            pair: current_value(rates, routed) for pair, rates in by_pair.items()
        }
        return {pair: rate for pair, rate in current.items() if rate is not None}

    # Writes

    def save_symbol(
        self,
        instrument_id: int,
        provider: str,
        symbol: str,
        listing_currency: str | None,
        origin: Literal["search", "override"],
        found_at: datetime,
    ) -> None:
        values = {
            "instrument_id": instrument_id,
            "provider": provider,
            "symbol": symbol,
            "listing_currency": listing_currency,
            "origin": origin,
            "found_at": found_at,
        }
        statement = insert(provider_symbols).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["instrument_id", "provider"],
            set_={
                k: v
                for k, v in values.items()
                if k not in ("instrument_id", "provider")
            },
        )
        with self._connect() as connection, connection.begin():
            connection.execute(statement)

    def save_attempt(self, attempt: FetchAttempt) -> None:
        values = {
            "subject": attempt.subject,
            "source": attempt.source,
            "attempted_at": attempt.attempted_at,
            "state": attempt.state.value,
            "reason": None if attempt.reason is None else attempt.reason.value,
            "retrieved_at": attempt.retrieved_at,
            "overrides_hash": attempt.overrides_hash,
        }
        statement = insert(fetch_attempts).values(**values)
        excluded = statement.excluded
        answered = excluded.state.in_(
            [FetchState.FETCHED.value, FetchState.UNCHANGED.value]
        )
        statement = statement.on_conflict_do_update(
            index_elements=["subject", "source"],
            set_={
                "attempted_at": excluded.attempted_at,
                "state": excluded.state,
                "reason": excluded.reason,
                # A failure or a skip keeps the time of the last answer
                "retrieved_at": case(
                    (answered, excluded.retrieved_at),
                    else_=fetch_attempts.c.retrieved_at,
                ),
                "overrides_hash": excluded.overrides_hash,
            },
        )
        with self._connect() as connection, connection.begin():
            connection.execute(statement)

    def add_price(self, point: PricePoint) -> bool:
        statement = (
            insert(price_points)
            .values(**_values(point))
            .on_conflict_do_nothing()
            .returning(price_points.c.id)
        )
        with self._connect() as connection, connection.begin():
            return connection.execute(statement).first() is not None

    def add_bars(self, points: Sequence[PricePoint]) -> int:
        if not points:
            return 0
        statement = (
            insert(price_points)
            .values([_values(point) for point in points])
            .on_conflict_do_nothing()
            .returning(price_points.c.id)
        )
        with self._connect() as connection, connection.begin():
            return len(connection.execute(statement).all())

    def bars(
        self, instrument_id: int, source: str, since: date | None
    ) -> tuple[PricePoint, ...]:
        if source == HOLDINGS_EXPORT:
            return ()  # a price from a snapshot is not a bar
        query = (
            select(price_points)
            .where(
                price_points.c.instrument_id == instrument_id,
                price_points.c.source == source,
            )
            .ext(distinct_on(price_points.c.as_of))
            .order_by(
                price_points.c.as_of,
                price_points.c.retrieved_at.desc(),
                price_points.c.id.desc(),
            )
        )
        if since is not None:
            query = query.where(price_points.c.as_of >= since)
        with self._connect() as connection:
            return tuple(price_point(row) for row in connection.execute(query))

    def add_rate(self, rate: FxRate) -> bool:
        statement = (
            insert(fx_rates)
            .values(**_rate_values(rate))
            .on_conflict_do_nothing()
            .returning(fx_rates.c.id)
        )
        with self._connect() as connection, connection.begin():
            return connection.execute(statement).first() is not None

    def history_fetches(self, source: str) -> tuple[HistoryFetch, ...]:
        query = (
            select(fx_history_fetches)
            .where(fx_history_fetches.c.source == source)
            .order_by(fx_history_fetches.c.id)
        )
        with self._connect() as connection:
            return tuple(
                HistoryFetch(
                    base=row.base,
                    quote=row.quote,
                    source=row.source,
                    year=row.year,
                    last_as_of=row.last_as_of,
                    complete=row.complete,
                    fetched_at=as_utc(row.fetched_at),
                )
                for row in connection.execute(query)
            )

    def first_transaction_date(self) -> date | None:
        with self._connect() as connection:
            return cast(
                date | None,
                connection.execute(
                    select(func.min(transactions.c.trade_date))
                ).scalar(),
            )

    def add_rate_history(self, rates: Sequence[FxRate], fetch: HistoryFetch) -> int:
        statement = (
            insert(fx_rates)
            .values([_rate_values(rate) for rate in rates])
            .on_conflict_do_nothing()
            .returning(fx_rates.c.id)
        )
        with self._connect() as connection, connection.begin():
            added = len(connection.execute(statement).all()) if rates else 0
            connection.execute(
                insert(fx_history_fetches).values(
                    base=fetch.base,
                    quote=fetch.quote,
                    source=fetch.source,
                    year=fetch.year,
                    last_as_of=fetch.last_as_of,
                    complete=fetch.complete,
                    fetched_at=fetch.fetched_at,
                )
            )
        return added


class PostgresRequestBudget(Connected):
    """A `RequestBudget`: one atomic statement per request, so that commands that run
    at the same time never go over a limit (research R8)."""

    def take(self, provider: str, limit: RateLimit, now: datetime) -> bool:
        values = {
            "provider": provider,
            "window_start": window_start(limit, now),
            "requests": 1,
        }
        statement = (
            insert(request_windows)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["provider", "window_start"],
                set_={"requests": request_windows.c.requests + 1},
                where=request_windows.c.requests < limit.requests,
            )
            .returning(request_windows.c.requests)
        )
        with self._connect() as connection, connection.begin():
            return connection.execute(statement).first() is not None

    def exhaust(self, provider: str, limit: RateLimit, now: datetime) -> None:
        statement = insert(request_windows).values(
            provider=provider,
            window_start=window_start(limit, now),
            requests=limit.requests,
        )
        statement = statement.on_conflict_do_update(
            index_elements=["provider", "window_start"],
            set_={
                "requests": func.greatest(
                    request_windows.c.requests, statement.excluded.requests
                )
            },
        )
        with self._connect() as connection, connection.begin():
            connection.execute(statement)

    def remaining(self, provider: str, limit: RateLimit, now: datetime) -> int:
        query = select(request_windows.c.requests).where(
            request_windows.c.provider == provider,
            request_windows.c.window_start == window_start(limit, now),
        )
        with self._connect() as connection:
            used = connection.execute(query).scalar()
        return max(0, limit.requests - (used or 0))

    def next_window(self, limit: RateLimit, now: datetime) -> datetime:
        return window_end(limit, now)

    def prune(self, now: datetime) -> None:
        with self._connect() as connection, connection.begin():
            connection.execute(
                delete(request_windows).where(
                    request_windows.c.window_start < now - _KEEP_WINDOWS
                )
            )


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _priceable() -> Select[Any]:
    """The instruments with a market, by id."""
    return (
        select(instruments)
        .where(instruments.c.mic.is_not(None))
        .order_by(instruments.c.id)
    )


def _benchmark_markets(connection: Connection) -> dict[int, list[str]]:
    """The markets each instrument is the benchmark of."""
    found: dict[int, list[str]] = defaultdict(list)
    for row in connection.execute(select(benchmarks).order_by(benchmarks.c.market)):
        found[row.instrument_id].append(row.market)
    return found


def _latest_by_source(connection: Connection) -> dict[int, dict[str, date]]:
    """The latest stored price date of each instrument per source."""
    found: dict[int, dict[str, date]] = defaultdict(dict)
    for row in connection.execute(
        select(
            price_points.c.instrument_id,
            price_points.c.source,
            func.max(price_points.c.as_of).label("latest"),
        ).group_by(price_points.c.instrument_id, price_points.c.source)
    ):
        found[row.instrument_id][row.source] = row.latest
    return found


def _target_input(
    row: Row[Any],
    held: set[int],
    by_market: Mapping[int, Sequence[str]],
    by_source: Mapping[int, Mapping[str, date]],
) -> TargetInput:
    dates = by_source.get(row.id, {})
    return TargetInput(
        instrument_id=row.id,
        isin=row.isin,
        mic=row.mic,
        currency=row.currency,
        name=row.name,
        ticker=row.ticker,
        held=row.id in held,
        benchmark_markets=tuple(by_market.get(row.id, ())),
        on_watchlist=row.on_watchlist,
        current_as_of=max(dates.values()) if dates else None,
        as_of_by_source=dict(dates),
        type=row.type,
    )


def _held_ids(connection: Connection) -> set[int]:
    """Instruments linked to a row of an account's current snapshot: the latest by
    date, and on the same date the last imported, as in the ledger."""
    ranked = select(
        portfolio_snapshots.c.id,
        func.row_number()
        .over(
            partition_by=portfolio_snapshots.c.account_id,
            order_by=[
                portfolio_snapshots.c.as_of.desc(),
                portfolio_snapshots.c.imported_at.desc(),
                portfolio_snapshots.c.id.desc(),
            ],
        )
        .label("rank"),
    ).subquery()
    query = (
        select(instrument_links.c.instrument_id)
        .join(ranked, ranked.c.id == instrument_links.c.snapshot_id)
        .where(ranked.c.rank == 1, instrument_links.c.instrument_id.is_not(None))
        .distinct()
    )
    return {row.instrument_id for row in connection.execute(query)}


def _attempt(row: Row[Any]) -> FetchAttempt:
    return FetchAttempt(
        subject=row.subject,
        source=row.source,
        attempted_at=as_utc(row.attempted_at),
        state=FetchState(row.state),
        reason=None if row.reason is None else Reason(row.reason),
        retrieved_at=None if row.retrieved_at is None else as_utc(row.retrieved_at),
        overrides_hash=row.overrides_hash,
    )


def _rate_values(rate: FxRate) -> dict[str, Any]:
    return {
        "base": rate.base,
        "quote": rate.quote,
        "as_of": rate.as_of,
        "rate": rate.rate,
        "source": rate.source,
        "retrieved_at": rate.retrieved_at,
        "published_at": rate.published_at,
    }


def _values(point: PricePoint) -> dict[str, Any]:
    return {
        "instrument_id": point.instrument_id,
        "as_of": point.as_of,
        "close": point.close,
        "high": point.high,
        "low": point.low,
        "volume": point.volume,
        "currency": point.currency,
        "adjusted": point.adjusted,
        "volume_adjusted": point.volume_adjusted,
        "source": point.source,
        "retrieved_at": point.retrieved_at,
        "published_at": point.published_at,
        "note": None if point.note is None else point.note.value,
    }


def price_point(row: Row[Any]) -> PricePoint:
    return PricePoint(
        instrument_id=row.instrument_id,
        as_of=row.as_of,
        close=row.close,
        volume=row.volume,
        currency=row.currency,
        adjusted=row.adjusted,
        source=row.source,
        retrieved_at=as_utc(row.retrieved_at),
        published_at=as_utc(row.published_at),
        note=None if row.note is None else Note(row.note),
        high=row.high,
        low=row.low,
        volume_adjusted=row.volume_adjusted,
    )


def fx_rate(row: Row[Any]) -> FxRate:
    return FxRate(
        base=row.base,
        quote=row.quote,
        as_of=row.as_of,
        rate=row.rate,
        source=row.source,
        retrieved_at=as_utc(row.retrieved_at),
        published_at=as_utc(row.published_at),
    )
