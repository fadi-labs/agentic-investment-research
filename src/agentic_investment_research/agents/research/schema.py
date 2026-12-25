"""`ResearchResult`, the strict output of the research agent (spec 027, data-model.md).

The shapes of `docs/architecture/agents.md`. Money and quantities are decimal strings,
never floats. Strict mode asks every field to be required, so a claim says `null` for what
it does not have; that exactly one of a source and a basis is present is a check in code
(`check_claims`), not a rule of the schema.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from agentic_investment_research.domain.research.research_checks import (
    ClaimShape,
    MetricShape,
    PointShape,
    ResultShape,
)

SCHEMA_VERSION = "1"  # not a setting: raised on purpose when a field changes


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Claim(_Strict):
    """One statement with its source and as-of time, or a mark that it is an inference
    or unknown."""

    text: str
    source_ref: str | None
    as_of: str | None
    basis: Literal["inference", "unknown"] | None


class Point(_Strict):
    """A statement that lists the claims it rests on, by position."""

    text: str
    claim_indexes: list[int]


class KeyMetric(_Strict):
    """A value that a tool returned, with its unit and source."""

    name: str
    value: str  # a decimal string
    unit: str
    source_ref: str
    as_of: str


class ResearchResult(_Strict):
    schema_version: Literal["1"]
    summary: str
    what_happened: Point
    why_it_matters: Point
    bull_points: list[Point]
    bear_points: list[Point]
    key_metrics: list[KeyMetric]
    unknowns: list[str]
    claims: list[Claim]
    confidence: Literal["low", "medium", "high"]
    horizon_relevance: Literal["core", "opportunity", "both"]


def result_shape(result: ResearchResult) -> ResultShape:
    """The checked view of a result: plain values for the pure checks of the domain."""

    def point(each: Point) -> PointShape:
        return PointShape(each.text, tuple(each.claim_indexes))

    return ResultShape(
        summary=result.summary,
        what_happened=point(result.what_happened),
        why_it_matters=point(result.why_it_matters),
        bull_points=tuple(point(each) for each in result.bull_points),
        bear_points=tuple(point(each) for each in result.bear_points),
        key_metrics=tuple(
            MetricShape(m.name, m.value, m.unit, m.source_ref, m.as_of)
            for m in result.key_metrics
        ),
        unknowns=tuple(result.unknowns),
        claims=tuple(
            ClaimShape(c.text, c.source_ref, c.as_of, c.basis) for c in result.claims
        ),
    )
