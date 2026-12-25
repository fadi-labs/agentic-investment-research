"""Market structure results on PostgreSQL (spec 021, data-model.md).

Nothing here logs or traces, and no error text is read. `structure_results` only gains
rows. The content is JSON whose prices are decimal strings, built from and read into the
typed domain values.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, fields
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on, insert

from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.domain.market.structure import (
    Content,
    MarketState,
    PriceZone,
    ResultKind,
    StructureParameters,
    StructureReason,
    StructureResult,
    SwingPoint,
    structure_parameters_key,
)
from agentic_investment_research.domain.market.technicals import canonical_number
from agentic_investment_research.domain.market.zone_strength import (
    CountedTouch,
    StrengthReason,
    ZoneAssessment,
)
from agentic_investment_research.infrastructure.database.market_data import (
    Connected,
    as_utc,
)
from agentic_investment_research.infrastructure.database.tables import (
    structure_results,
)


def _swing_json(point: SwingPoint) -> dict[str, Any]:
    return {
        "kind": point.kind,
        "session": point.session.isoformat(),
        "price": canonical_number(point.price),
        "confirmed": point.confirmed.isoformat(),
        "label": point.label,
    }


def _swing_of(found: Mapping[str, Any]) -> SwingPoint:
    return SwingPoint(
        kind=found["kind"],
        session=date.fromisoformat(found["session"]),
        price=Decimal(found["price"]),
        confirmed=date.fromisoformat(found["confirmed"]),
        label=found["label"],
    )


def _assessment_json(found: ZoneAssessment | None) -> dict[str, Any] | None:
    if found is None:
        return None
    return {
        "last_break": None
        if found.last_break is None
        else found.last_break.isoformat(),
        "counted": [
            {
                "session": each.session.isoformat(),
                "rejection": canonical_number(each.rejection),
            }
            for each in found.counted
        ],
        "typical_rejection": canonical_number(found.typical_rejection),
        "reasons": [each.value for each in found.reasons],
    }


def _assessment_of(found: Mapping[str, Any] | None) -> ZoneAssessment | None:
    """The assessment of a zone, or `None` for a zone stored under the rule of spec 021,
    which has none (spec 032, research R3)."""
    if found is None:
        return None
    last_break, typical = found["last_break"], found["typical_rejection"]
    return ZoneAssessment(
        last_break=None if last_break is None else date.fromisoformat(last_break),
        counted=tuple(
            CountedTouch(
                date.fromisoformat(each["session"]),
                None if each["rejection"] is None else Decimal(each["rejection"]),
            )
            for each in found["counted"]
        ),
        typical_rejection=None if typical is None else Decimal(typical),
        reasons=tuple(StrengthReason(each) for each in found["reasons"]),
    )


def _zone_json(zone: PriceZone) -> dict[str, Any]:
    return {
        "bottom": canonical_number(zone.bottom),
        "top": canonical_number(zone.top),
        "touch_count": len(zone.touches),
        "role": zone.role,
        "strength": zone.strength,
        "confirmed": zone.confirmed.isoformat(),
        "touches": [_swing_json(each) for each in zone.touches],
        "assessment": _assessment_json(zone.assessment),
    }


def _zone_of(found: Mapping[str, Any]) -> PriceZone:
    return PriceZone(
        bottom=Decimal(found["bottom"]),
        top=Decimal(found["top"]),
        touches=tuple(_swing_of(each) for each in found["touches"]),
        role=found["role"],
        confirmed=date.fromisoformat(found["confirmed"]),
        strength=found["strength"],
        assessment=_assessment_of(found.get("assessment")),
    )


def _state_json(state: MarketState) -> dict[str, Any]:
    return {
        "label": state.label,
        "confirmed": None if state.confirmed is None else state.confirmed.isoformat(),
        "sessions": [each.isoformat() for each in state.sessions],
        "top": canonical_number(state.top),
        "bottom": canonical_number(state.bottom),
    }


def _state_of(found: Mapping[str, Any]) -> MarketState:
    confirmed, top, bottom = found["confirmed"], found["top"], found["bottom"]
    return MarketState(
        label=found["label"],
        confirmed=None if confirmed is None else date.fromisoformat(confirmed),
        sessions=tuple(date.fromisoformat(each) for each in found["sessions"]),
        top=None if top is None else Decimal(top),
        bottom=None if bottom is None else Decimal(bottom),
    )


def _content_json(content: Content | None) -> Any:
    if content is None:
        return None
    if isinstance(content, MarketState):
        return _state_json(content)
    return [
        _swing_json(each) if isinstance(each, SwingPoint) else _zone_json(each)
        for each in content
    ]


def _content_of(kind: ResultKind, found: Any) -> Content | None:
    if found is None:
        return None
    if kind == "market_state":
        return _state_of(found)
    if kind == "swings":
        return tuple(_swing_of(each) for each in found)
    return tuple(_zone_of(each) for each in found)


def _parameters_json(parameters: StructureParameters) -> dict[str, Any]:
    return {
        name: canonical_number(value) if isinstance(value, Decimal) else value
        for name, value in asdict(parameters).items()
    }


def _parameters_of(found: Mapping[str, Any]) -> StructureParameters:
    # The percentages are stored as strings, the counts as numbers
    values: dict[str, Any] = {
        name: Decimal(value) if isinstance(value, str) else value
        for name, value in found.items()
    }
    # A row of the rule of spec 021 lacks the values of spec 032 (research R3)
    for field in fields(StructureParameters):
        values.setdefault(field.name, None)
    return StructureParameters(**values)


class PostgresStructureStore(Connected):
    """A `StructureStore`. Each call has its own connection and transaction."""

    def add_structure_results(self, rows: Sequence[StructureRow]) -> int:
        if not rows:
            return 0
        values = [
            {
                "instrument_id": each.instrument_id,
                "as_of": each.as_of,
                "kind": each.result.kind,
                "status": each.result.status,
                "reason": None
                if each.result.reason is None
                else each.result.reason.value,
                "needed": each.result.needed,
                "available": each.result.available,
                "parameters": _parameters_json(each.parameters),
                "parameters_key": structure_parameters_key(each.parameters),
                "content": _content_json(each.result.content),
                "source_series": dict(each.source_series),
                "series_key": each.series_key,
                "computed_at": each.computed_at,
            }
            for each in rows
        ]
        statement = (
            insert(structure_results)
            .values(values)
            .on_conflict_do_nothing()
            .returning(structure_results.c.id)
        )
        with self._connect() as connection, connection.begin():
            return len(connection.execute(statement).all())

    def current_structure(
        self, *, adjusted: bool, parameters_key: str
    ) -> tuple[StructureRow, ...]:
        table = structure_results
        adjustment = table.c.source_series["adjustment"].as_string()
        statement = (
            select(table)
            .where(
                adjustment.is_distinct_from("none")
                if adjusted
                else adjustment == "none",
                table.c.parameters_key == parameters_key,
            )
            .ext(distinct_on(table.c.instrument_id, table.c.kind))
            .order_by(
                table.c.instrument_id,
                table.c.kind,
                table.c.as_of.desc(),
                table.c.computed_at.desc(),
                table.c.id.desc(),
            )
        )
        with self._connect() as connection:
            return tuple(
                StructureRow(
                    instrument_id=row.instrument_id,
                    as_of=row.as_of,
                    result=StructureResult(
                        kind=row.kind,
                        content=_content_of(row.kind, row.content),
                        reason=None
                        if row.reason is None
                        else StructureReason(row.reason),
                        needed=row.needed,
                        available=row.available,
                    ),
                    parameters=_parameters_of(row.parameters),
                    source_series=row.source_series,
                    series_key=row.series_key,
                    computed_at=as_utc(row.computed_at),
                )
                for row in connection.execute(statement)
            )
