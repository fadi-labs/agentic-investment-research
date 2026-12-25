"""What `status` shows of prices and FX rates (spec 012, REQ-025). Nothing here fetches
or writes."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.market.market_data import (
    FetchAttempt,
    MarketCalendars,
    MarketDataConfig,
    MarketDataStore,
    build_targets,
    failure_wait_ends,
    subject_of_instrument,
    subject_of_pair,
    value_freshness,
)
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Freshness,
    Group,
    Reason,
)

_ATTEMPT_SHOWN = (FetchState.FAILED, FetchState.NOT_FETCHED)


@dataclass(frozen=True)
class PriceRow:
    instrument_id: int
    name: str | None
    isin: str
    market: str
    group: Group
    benchmark_markets: tuple[str, ...]
    routed_source: str
    as_of: date | None
    source: str | None  # of the current value
    freshness: Freshness
    attempt_state: FetchState | None  # only a failed or not fetched last attempt
    attempt_reason: Reason | None
    retry_after: date | None = None  # the day a failure's wait ends, while it waits
    attempt_provider: str | None = None  # the provider of that last attempt


@dataclass(frozen=True)
class FxRow:
    base: str
    quote: str
    as_of: date | None
    source: str | None
    freshness: Freshness
    attempt_state: FetchState | None
    attempt_reason: Reason | None


@dataclass(frozen=True)
class MissingKey:
    variable: str  # the environment variable that sets it
    instruments: int


@dataclass(frozen=True)
class MarketDataStatus:
    max_age_days: int
    prices: tuple[PriceRow, ...]
    fx: tuple[FxRow, ...]
    benchmarks_not_chosen: tuple[str, ...]
    currencies_without_rate: tuple[tuple[str, int], ...]  # currency, instruments
    missing_keys: tuple[MissingKey, ...]
    # The markets of the targets and their provider lists, in order (spec 028)
    routing: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def empty(self) -> bool:
        """Nothing stored and no target: only pairs that never had a value or an attempt."""
        return not self.prices and all(
            row.freshness is Freshness.MISSING and row.attempt_state is None
            for row in self.fx
        )


def _shown(attempt: FetchAttempt | None) -> tuple[FetchState | None, Reason | None]:
    if attempt is None or attempt.state not in _ATTEMPT_SHOWN:
        return None, None
    return attempt.state, attempt.reason


def _last_attempt(
    attempts: dict[tuple[str, str], FetchAttempt],
    subject: str,
    routes: tuple[str, ...],
    source: str,
) -> FetchAttempt | None:
    """The latest attempt at any provider of the target's list, or at the provider that
    holds its data. A provider tried later in the list is the later attempt."""
    found = [
        attempts[(subject, name)]
        for name in (*routes, source)
        if (subject, name) in attempts
    ]
    return max(found, key=lambda each: each.attempted_at, default=None)


def _key_variable(provider: str) -> str:
    return f"AIR_PROVIDERS__{provider}_API_KEY".upper()


def market_data_status(
    *,
    store: MarketDataStore,
    calendars: MarketCalendars,
    clock: Clock,
    config: MarketDataConfig,
) -> MarketDataStatus:
    """The current value of each target and each configured currency pair, with its
    freshness at the time of the call and the last attempt when it did not answer."""
    now = clock.now()
    attempts = store.attempts()
    targets = build_targets(store.target_inputs(), config)
    inputs = {each.instrument_id: each for each in store.target_inputs()}
    current = store.current_prices({t.instrument_id: t.source for t in targets})
    rows = []
    for target in targets:
        value = current.get(target.instrument_id)
        each = inputs[target.instrument_id]
        subject = subject_of_instrument(target.instrument_id)
        last = _last_attempt(attempts, subject, target.routes, target.source)
        state, reason = _shown(last)
        ends = failure_wait_ends(
            last,
            now,
            config,
            with_override=target.override_for(target.source) is not None
            or target.conflicts_for(target.source),
        )
        rows.append(
            PriceRow(
                instrument_id=target.instrument_id,
                name=each.name,
                isin=target.isin,
                market=target.market,
                group=target.group,
                benchmark_markets=each.benchmark_markets,
                routed_source=target.source,
                as_of=None if value is None else value.as_of,
                source=None if value is None else value.source,
                freshness=(
                    Freshness.MISSING
                    if value is None
                    else value_freshness(
                        calendars,
                        config.calendars.get(target.market),
                        value.as_of,
                        now,
                        config.max_age_days,
                    )
                ),
                attempt_state=state,
                attempt_reason=reason,
                attempt_provider=None if last is None or state is None else last.source,
                retry_after=(
                    None
                    if ends is None
                    else ends.astimezone(ZoneInfo(config.timezone)).date()
                ),
            )
        )
    rows.sort(key=lambda r: (r.group, (r.name or r.isin).casefold(), r.instrument_id))

    rates = store.current_rates(config.fx_source)
    pairs = []
    for currency in config.currencies:
        if currency == config.base_currency:
            continue
        found = rates.get((currency, config.base_currency))
        state, reason = _shown(
            attempts.get(
                (subject_of_pair(currency, config.base_currency), config.fx_source)
            )
        )
        pairs.append(
            FxRow(
                base=currency,
                quote=config.base_currency,
                as_of=None if found is None else found.as_of,
                source=None if found is None else found.source,
                freshness=(
                    Freshness.MISSING
                    if found is None
                    else value_freshness(
                        calendars,
                        config.fx_calendar,
                        found.as_of,
                        now,
                        config.max_age_days,
                    )
                ),
                attempt_state=state,
                attempt_reason=reason,
            )
        )

    configured = {config.base_currency, *config.currencies}
    unconfigured = Counter(t.currency for t in targets if t.currency not in configured)
    unkeyed = Counter(
        t.source
        for t in targets
        if t.source in config.providers
        and t.source != config.fx_source
        and not config.providers[t.source].has_key
    )
    return MarketDataStatus(
        max_age_days=config.max_age_days,
        prices=tuple(rows),
        fx=tuple(pairs),
        benchmarks_not_chosen=config.benchmark_markets_unset,
        currencies_without_rate=tuple(sorted(unconfigured.items())),
        missing_keys=tuple(
            MissingKey(_key_variable(name), count)
            for name, count in sorted(unkeyed.items())
        ),
        routing=tuple(
            (market, config.routes(market))
            for market in sorted({t.market for t in targets})
        ),
    )
