"""The research tools over stored prices, technical results and fundamentals (spec 026).

Each function reads stored rows and writes them out as text and whole numbers, with their
source reference and time. Nothing here computes, estimates or fetches a value
(REQ-002, ADR-0005): a missing value is marked missing, and a result with no value is
`unavailable` with the reason that was stored.
"""

from collections.abc import Mapping
from dataclasses import asdict
from datetime import timedelta
from typing import Any

from agentic_investment_research.application.market.market_data import HOLDINGS_EXPORT
from agentic_investment_research.application.market.price_history import IndicatorRow
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.research.research_context import (
    Json,
    Output,
    Sourced,
    ToolContext,
    Unavailable,
    iso,
    judged,
    missing,
    number,
    parameters_of,
    period_days,
    shortened,
)
from agentic_investment_research.application.research.research_reader import (
    InstrumentIdentity,
)
from agentic_investment_research.domain.documents import escape_text
from agentic_investment_research.domain.evidence.filings import Concept, FundamentalKey
from agentic_investment_research.domain.market.price_routing import current_source
from agentic_investment_research.domain.market.structure import (
    MarketState,
    PriceZone,
    ResultKind,
    StructureParameters,
    SwingPoint,
    structure_parameters_key,
)
from agentic_investment_research.domain.market.technicals import result_keys

_NOT_STORED = "not_stored"  # not a setting: the reason of a value that was never stored
_SERIES_KEYS = ("provider", "adjustment", "first", "last", "retrieved_at")


def price_history(
    ctx: ToolContext, identity: InstrumentIdentity, days: int | None
) -> Output:
    """The stored bars of the current source for the period, the newest
    `research_tools.max_price_bars` at most. The current source is the provider of the
    instrument's routing list with the newest stored price (spec 028)."""
    period = period_days(days, ctx.limits)
    if identity.exchange is None:
        return Output(
            {"price_history": {**missing("no_source"), "provider": None}},
            ["The instrument has no exchange, so no price source is routed to it."],
        )
    routes = ctx.config.routes(identity.exchange)
    by_source = {
        name: ctx.bars.bars(identity.instrument_id, name, None)
        for name in routes
        if name != HOLDINGS_EXPORT
    }
    source = current_source(
        routes, {name: bars[-1].as_of for name, bars in by_source.items() if bars}
    )
    stored = by_source.get(source, ())
    if not stored:
        return Output(
            {"price_history": {**missing("no_stored_bars"), "provider": source}},
            [f"No bar of {source} is stored for this instrument."],
        )
    newest = stored[-1]
    since = ctx.now.date() - timedelta(days=period)
    inside = [bar for bar in stored if bar.as_of >= since]
    kept = inside[-ctx.limits.max_price_bars :]
    notes: list[str] = []
    if not inside:
        notes.append(
            f"No stored bar lies in the last {period} days. Stored bars run from "
            f"{stored[0].as_of.isoformat()} to {newest.as_of.isoformat()}."
        )
    freshness, age = judged(ctx, identity, newest.as_of)
    reference = f"price:{source}:{identity.isin}"
    history: Json = {
        "provider": source,
        "adjustment": "adjusted" if newest.adjusted else "unadjusted",
        "currency": newest.currency,
        "as_of": iso(newest.as_of),
        "source_ref": reference,
        "freshness": freshness,
        "age_days": age,
        "first_as_of": iso(stored[0].as_of),
        "last_as_of": iso(newest.as_of),
        "bars": [
            {
                "as_of": iso(bar.as_of),
                "high": number(bar.high),
                "low": number(bar.low),
                "close": number(bar.close),
                "volume": None if bar.volume is None else str(bar.volume),
                "source_ref": f"{reference}:{bar.as_of.isoformat()}",
            }
            for bar in kept
        ],
    }
    return Output(
        {"price_history": history},
        notes,
        shortened(len(inside) - len(kept), ctx.limits.max_price_bars, "bars"),
    )


# Technicals


def _series(source: Mapping[str, Any]) -> Json:
    return {
        key: source[key] for key in _SERIES_KEYS if isinstance(source.get(key), str)
    }


def _stored_value(
    ctx: ToolContext,
    identity: InstrumentIdentity,
    kind: str,
    row: IndicatorRow | StructureRow,
) -> Json:
    """The fields that every stored technical result has."""
    series = _series(row.source_series)
    freshness, age = judged(ctx, identity, row.as_of)
    reference = (
        f"{kind}:{series.get('provider', 'unknown')}:{identity.isin}"
        f":{row.as_of.isoformat()}"
    )
    return {
        **Sourced(reference, freshness, row.as_of, age_days=age).json(),
        "series": series,
    }


def _indicator(
    ctx: ToolContext, identity: InstrumentIdentity, row: IndicatorRow
) -> Json:
    result = row.result
    entry: Json = {
        "name": result.name,
        "component": result.component,
        "parameters": parameters_of(result.parameters),
        **_stored_value(
            ctx, identity, f"indicator:{result.name}:{result.component}", row
        ),
    }
    if result.value is not None:
        entry["value"] = number(result.value)
    else:
        assert result.reason is not None
        entry["unavailable"] = Unavailable(
            result.reason.value, result.needed, result.available
        ).json()
    return entry


def _indicators(ctx: ToolContext, identity: InstrumentIdentity) -> list[Json]:
    stored = {
        (row.result.name, row.result.component, row.result.parameters): row
        for row in ctx.indicators.current_indicators(
            adjusted=ctx.config.use_adjusted_prices
        )
        if row.instrument_id == identity.instrument_id
    }
    found: list[Json] = []
    # Every configured indicator is listed: one with no stored result is marked missing
    for spec in ctx.config.indicators:
        for name, component in result_keys([spec]):
            row = stored.pop((name, component, spec.parameters), None)
            if row is None:
                found.append(
                    {
                        "name": name,
                        "component": component,
                        "parameters": parameters_of(spec.parameters),
                        **missing(_NOT_STORED),
                    }
                )
            else:
                found.append(_indicator(ctx, identity, row))
    # Results stored under settings that have changed since are still stored results
    found.extend(
        _indicator(ctx, identity, row)
        for row in sorted(
            stored.values(), key=lambda row: (row.result.name, row.result.component)
        )
    )
    return found


def _swing(point: SwingPoint) -> Json:
    return {
        "kind": point.kind,
        "session": iso(point.session),
        "price": number(point.price),
        "confirmed": iso(point.confirmed),
        "label": point.label,
    }


def _structure_parameters(parameters: StructureParameters) -> list[Json]:
    return parameters_of(tuple(asdict(parameters).items()))


def _structure_entry(
    ctx: ToolContext, identity: InstrumentIdentity, row: StructureRow
) -> Json:
    result = row.result
    entry: Json = {
        **_stored_value(ctx, identity, f"structure:{result.kind}", row),
        "parameters": _structure_parameters(row.parameters),
    }
    content = result.content
    if result.reason is not None:
        entry["unavailable"] = Unavailable(
            result.reason.value, result.needed, result.available
        ).json()
    elif isinstance(content, MarketState):
        entry.update(
            label=content.label,
            confirmed=iso(content.confirmed),
            sessions=[iso(day) for day in content.sessions],
            top=number(content.top),
            bottom=number(content.bottom),
        )
    elif result.kind == "swings":
        assert isinstance(content, tuple)
        entry["points"] = [_swing(point) for point in content]  # type: ignore[arg-type]
    else:
        assert isinstance(content, tuple)
        entry["items"] = [_zone(zone) for zone in content]  # type: ignore[arg-type]
    return entry


def _zone(zone: PriceZone) -> Json:
    return {
        "bottom": number(zone.bottom),
        "top": number(zone.top),
        "role": zone.role,
        "strength": zone.strength,
        "confirmed": iso(zone.confirmed),
        "touches": [_swing(point) for point in zone.touches],
    }


def technicals(ctx: ToolContext, identity: InstrumentIdentity) -> Output:
    """The stored indicators, market state, swing labels and zones, as stored."""
    rows = {
        row.result.kind: row
        for row in ctx.structure.current_structure(
            adjusted=ctx.config.use_adjusted_prices,
            parameters_key=structure_parameters_key(ctx.config.structure),
        )
        if row.instrument_id == identity.instrument_id
    }

    def entry(kind: ResultKind) -> Json:
        row = rows.get(kind)
        return (
            missing(_NOT_STORED)
            if row is None
            else _structure_entry(ctx, identity, row)
        )

    data: Json = {
        "indicators": _indicators(ctx, identity),
        "structure": {"market_state": entry("market_state"), "swings": entry("swings")},
        "zones": entry("zones"),
    }
    return Output(data)


# Fundamentals


def fundamentals_summary(ctx: ToolContext, identity: InstrumentIdentity) -> Output:
    """The stored figures as of now, the newest `research_tools.max_fundamental_periods`
    periods of each concept and period type at most, and why a concept has none."""
    stored = ctx.fundamentals.fundamentals(identity.instrument_id, ctx.now)
    order = list(Concept)

    def position(key: FundamentalKey) -> tuple[int, str, int]:
        concept, period_type, period_end = key
        return order.index(concept), period_type.value, -period_end.toordinal()

    figures: list[Json] = []
    seen: dict[tuple[Concept, str], int] = {}
    left_out = 0
    for key in sorted(stored, key=position):
        row = stored[key]
        series = (key[0], key[1].value)
        seen[series] = seen.get(series, 0) + 1
        if seen[series] > ctx.limits.max_fundamental_periods:
            left_out += 1  # the newest come first, so this one is older than those kept
            continue
        figures.append(
            {
                "concept": row.concept.value,
                "period_type": row.period_type.value,
                "period_end": iso(row.period_end),
                "value": number(row.value),
                # A provider's word, so it is escaped like any other retrieved text
                "unit": escape_text(row.unit),
                "source_ref": f"filing:{row.source}:{row.provider_item_id}",
                "published_at": iso(row.published_at),
            }
        )
    covered = {key[0] for key in stored}
    gaps = ctx.reader.fundamental_gaps(identity.instrument_id)
    unavailable: list[Json] = []
    for concept in order:
        if concept in covered:
            continue
        gap = gaps.get(concept)
        unavailable.append(
            {
                "concept": concept.value,
                "reason": _NOT_STORED if gap is None else gap.reason.value,
                "source_ref": None if gap is None else f"filings:{identity.isin}",
                "as_of": None if gap is None else iso(gap.recorded_at.date()),
            }
        )
    return Output(
        {"fundamentals": {"figures": figures, "unavailable": unavailable}},
        [],
        shortened(left_out, ctx.limits.max_fundamental_periods, "periods"),
    )
