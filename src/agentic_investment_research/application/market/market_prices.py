"""The FX and end-of-day price steps of the market data update (spec 012, research R9
and R10)."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    FxProvider,
    ProviderRules,
    end_of_day,
    subject_of_instrument,
    subject_of_pair,
    today_of,
)
from agentic_investment_research.application.market.market_fetch import FetchRun
from agentic_investment_research.application.progress import Step
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    FxRate,
    Note,
    PricePoint,
    Reason,
    Target,
)
from agentic_investment_research.domain.market.price_routing import (
    FALLBACK_REASONS,
    Availability,
    Choice,
    next_provider,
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
    """Serve each target once, in the fetch order (holdings, benchmarks, watchlist),
    whichever provider ends up serving it, so that a limit that binds leaves the
    watchlist without a price and never a holding (spec 028, REQ-007)."""
    # already in the fetch order
    for number, target in enumerate(targets, start=1):
        run.on_progress(Step.PRICES, number, len(targets))
        _serve(run, target)


def _serve(run: FetchRun, target: Target) -> None:
    """Ask the providers of the target's list in turn, as `next_provider` decides.

    A failure that is one of `FALLBACK_REASONS` moves on to the next entry, and the
    earlier provider's attempt keeps its own reason. The first answer, or the first
    price that is current already, ends the target. A wait that did not fit counts as
    refused only when the target stays unfetched (spec 028, REQ-009)."""
    run.allowance.begin_target()
    refused = _serve_in_turn(run, target)
    served = target.instrument_id in run.served
    run.allowance.end_target(served)
    if refused and not served:
        run.allowance.refused = True


def _serve_in_turn(run: FetchRun, target: Target) -> bool:
    """The turns of `_serve`. True when a wait did not fit for an entry passed over."""
    tried: list[str] = []
    noted: set[str] = set()
    refused = False
    while True:
        providers = {
            name: run.availability(name, target)
            for name in target.routes
            if name != HOLDINGS_EXPORT and name not in tried
        }
        choice = next_provider(
            target.routes, providers, run.allowance.left, tried=tried
        )
        refused = refused or _wait_refused(run, target, providers, choice)
        if choice.provider is None:
            _nothing_left(run, target, choice, tried, noted)
            return refused
        _note_skips(run, target, choice, noted)
        tried.append(choice.provider)
        if choice.provider == HOLDINGS_EXPORT:
            failure = _holdings_export(run, target)
        else:
            failure = _provider_price(run, target, choice.provider)
        if failure is None:
            run.served[target.instrument_id] = choice.provider
            return refused
        if failure not in FALLBACK_REASONS:
            return refused


def _note_skips(run: FetchRun, target: Target, choice: Choice, noted: set[str]) -> None:
    """Record each entry passed over for a later one that serves, with its reason, and
    count it under that entry (REQ-013). Each entry once per target."""
    subject = subject_of_instrument(target.instrument_id)
    for name, reason in choice.skipped:
        if name in noted:
            continue
        noted.add(name)
        if reason is Reason.RATE_LIMIT:
            run.not_sent(subject, name)
        else:
            run.record(subject, name, FetchState.NOT_FETCHED, reason)


def _wait_refused(
    run: FetchRun,
    target: Target,
    providers: dict[str, Availability],
    choice: Choice,
) -> bool:
    """Whether a wait did not fit for an entry before the chosen one: the report says
    that the cap was used up, if the target then stays unfetched."""
    for name in target.routes:
        if name == choice.provider:
            return False
        each = providers.get(name)
        if (
            each is not None
            and each.skip is None
            and not each.cached
            and each.remaining == 0
            and each.wait_seconds is not None
            and each.wait_seconds > run.allowance.left
        ):
            return True
    return False


def _nothing_left(
    run: FetchRun,
    target: Target,
    choice: Choice,
    tried: Sequence[str],
    noted: set[str],
) -> None:
    """No entry can serve the target. With none tried it is `not fetched` with the
    reason of the skips (REQ-013); after a failure it stays as that failure, unless a
    limit stopped the next entry."""
    reason = choice.reason or Reason.NO_SOURCE
    if tried and reason is not Reason.RATE_LIMIT:
        return
    source = next(
        (name for name, why in reversed(choice.skipped) if why is reason),
        target.routes[-1],
    )
    if source in noted:
        return
    subject = subject_of_instrument(target.instrument_id)
    if reason is Reason.RATE_LIMIT:
        run.not_sent(subject, source)
    else:
        run.record(subject, source, FetchState.NOT_FETCHED, reason)


def _holdings_export(run: FetchRun, target: Target) -> Reason | None:
    """The stored price of the holdings export. None when it serves the target."""
    subject = subject_of_instrument(target.instrument_id)
    source = HOLDINGS_EXPORT
    found = run.store.holdings_export_price(target.instrument_id)
    if found is None:
        run.record(subject, source, FetchState.NOT_FETCHED, Reason.NO_SOURCE)
        return Reason.NO_SOURCE
    if found.currency != target.currency:
        run.record(subject, source, FetchState.FAILED, Reason.CURRENCY_MISMATCH)
        return Reason.CURRENCY_MISMATCH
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
    return None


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


def _provider_price(run: FetchRun, target: Target, source: str) -> Reason | None:
    """Ask one provider for the target, with its own attempt, backoff, cache rule and
    symbol override. None when it served the target, else the reason that it did not."""
    subject = subject_of_instrument(target.instrument_id)
    has_override = target.override_for(source) is not None or target.conflicts_for(
        source
    )
    attempt = run.attempts.get((subject, source))
    calendar = run.config.calendars.get(target.market)
    if run.is_backing_off(attempt, with_override=has_override):
        run.skip(source, FetchState.FAILED, None)
        return (attempt.reason if attempt else None) or Reason.INVALID_RESPONSE
    if run.answered_recently(attempt, calendar, target.as_of_of(source)):
        run.skip(source, FetchState.UNCHANGED, None)
        run.price_current.add(target.instrument_id)
        return None
    if target.conflicts_for(source):
        run.record(subject, source, FetchState.FAILED, Reason.AMBIGUOUS_SYMBOL)
        return Reason.AMBIGUOUS_SYMBOL
    return run.window_request(target, source, subject, count=True)
