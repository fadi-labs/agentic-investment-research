"""The FX and end-of-day price steps of the market data update (spec 012, research R9
and R10)."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from agentic_investment_research.application.market_data import (
    HOLDINGS_EXPORT,
    FxProvider,
    ProviderRules,
    end_of_day,
    subject_of_instrument,
    subject_of_pair,
    today_of,
)
from agentic_investment_research.application.market_fetch import FetchRun
from agentic_investment_research.domain.market_data import (
    FetchState,
    FxRate,
    Note,
    PricePoint,
    Reason,
    Target,
)


def fetch_rates(run: FetchRun, provider: FxProvider) -> None:
    config = run.config
    source = provider.descriptor.name
    rules = config.providers[source]
    current = run.store.current_rates(source)
    for currency in config.currencies:
        if currency == config.base_currency:
            continue  # no pair of a currency with itself
        subject = subject_of_pair(currency, config.base_currency)
        attempt = run.attempts.get((subject, source))
        held = current.get((currency, config.base_currency))
        if run.answered_recently(
            attempt, config.fx_calendar, None if held is None else held.as_of
        ):
            run.skip(source, FetchState.UNCHANGED, None)
            continue
        if source in run.blocked:
            run.record(subject, source, FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
            continue
        _fetch_rate(run, provider, currency, subject, source, rules)


def _fetch_rate(
    run: FetchRun,
    provider: FxProvider,
    currency: str,
    subject: str,
    source: str,
    rules: ProviderRules,
) -> None:
    base = run.config.base_currency
    sent = run.send(provider.latest(currency, base), source, rules)
    if sent.response is None:
        run.fail(subject, source, sent.reason)
        return
    result = provider.parse_latest(
        sent.response,
        currency,
        base,
        today_of(run.calendars, run.now, run.config, run.config.fx_calendar),
    )
    if result.as_of is None or result.rate is None:
        run.fail(subject, source, result.reason or Reason.INVALID_RESPONSE)
        return
    close = run.calendars.close(run.config.fx_calendar, result.as_of)
    added = run.store.add_rate(
        FxRate(
            base=currency,
            quote=base,
            as_of=result.as_of,
            rate=result.rate,
            source=source,
            retrieved_at=run.now,
            published_at=close or end_of_day(result.as_of),
        )
    )
    run.record(subject, source, FetchState.FETCHED if added else FetchState.UNCHANGED)


def fetch_prices(run: FetchRun, targets: Sequence[Target]) -> None:
    by_source: dict[str, list[Target]] = {}
    for target in targets:  # already in the fetch order
        by_source.setdefault(target.source, []).append(target)
    for source in [*run.price_providers, HOLDINGS_EXPORT]:
        for target in by_source.pop(source, []):
            if source == HOLDINGS_EXPORT:
                _holdings_export(run, target)
            else:
                _provider_price(run, target, source)
    for source, rest in by_source.items():
        # Routed to a source that no adapter serves
        for target in rest:
            run.record(
                subject_of_instrument(target.instrument_id),
                source,
                FetchState.NOT_FETCHED,
                Reason.NO_SOURCE,
            )


def _holdings_export(run: FetchRun, target: Target) -> None:
    subject = subject_of_instrument(target.instrument_id)
    source = HOLDINGS_EXPORT
    found = run.store.holdings_export_price(target.instrument_id)
    if found is None:
        run.record(subject, source, FetchState.NOT_FETCHED, Reason.NO_SOURCE)
        return
    if found.currency != target.currency:
        run.record(subject, source, FetchState.FAILED, Reason.CURRENCY_MISMATCH)
        return
    added = _store_price(
        run,
        target,
        source,
        found.as_of,
        found.close,
        None,
        found.currency,
        None,
        retrieved_at=found.retrieved_at,
    )
    run.record(subject, source, FetchState.FETCHED if added else FetchState.UNCHANGED)


def _store_price(
    run: FetchRun,
    target: Target,
    source: str,
    as_of: date,
    close: Decimal,
    volume: int | None,
    currency: str,
    note: Note | None,
    *,
    retrieved_at: datetime | None = None,
) -> bool:
    calendar = run.config.calendars.get(target.market)
    session_close = None if calendar is None else run.calendars.close(calendar, as_of)
    if calendar is not None and session_close is None:
        note = Note.NOT_A_SESSION
    return run.store.add_price(
        PricePoint(
            instrument_id=target.instrument_id,
            as_of=as_of,
            close=close,
            volume=volume,
            currency=currency,
            adjusted=False,
            source=source,
            retrieved_at=retrieved_at or run.now,
            published_at=session_close or end_of_day(as_of),
            note=note,
        )
    )


def _provider_price(run: FetchRun, target: Target, source: str) -> None:
    provider = run.price_providers[source]
    rules = run.config.providers[source]
    subject = subject_of_instrument(target.instrument_id)
    if not rules.has_key:
        run.record(subject, source, FetchState.NOT_FETCHED, Reason.NO_API_KEY)
        return
    if target.market not in provider.descriptor.markets:
        # A market that the provider cannot name: nothing to send, and no symbol
        # override can help, so another route is needed (REQ-021)
        run.record(subject, source, FetchState.NOT_FETCHED, Reason.NO_SOURCE)
        return
    has_override = target.symbol_override is not None or target.override_conflict
    attempt = run.attempts.get((subject, source))
    calendar = run.config.calendars.get(target.market)
    if run.is_backing_off(attempt, with_override=has_override):
        run.skip(source, FetchState.FAILED, None)
        return
    if run.answered_recently(attempt, calendar, target.routed_as_of):
        run.skip(source, FetchState.UNCHANGED, None)
        run.price_current.add(target.instrument_id)
        return
    if target.override_conflict:
        run.record(subject, source, FetchState.FAILED, Reason.AMBIGUOUS_SYMBOL)
        return
    if source in run.blocked:
        run.not_sent(subject, source)
        return
    run.window_request(target, source, subject, count=True)
