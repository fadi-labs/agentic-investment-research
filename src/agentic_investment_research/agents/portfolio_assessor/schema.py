"""`Assessment`, the strict output of the portfolio assessor (spec 039,
contracts/assessment.md).

Strict mode asks every field to be required, so a statement says `null` for a basis it
does not have; that it has claim indexes or a basis, and not both, is a check in code
(`checks.py`). A field added or changed needs a new `SCHEMA_VERSION`; the contract test
pins the fields. The `category` literal lists the values of `Category` in order: a
Literal keeps the schema's field types as pinned, and a test fails when they differ.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

SCHEMA_VERSION = "1"  # not a setting: raised on purpose when a field changes


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Statement(_Strict):
    """One material statement: what research claims it rests on, or what it is."""

    text: str
    claim_indexes: list[int]
    basis: Literal["portfolio", "inference", "unknown"] | None


class PolicyEntry(_Strict):
    """One current policy result, copied from the input. Figures are decimal strings."""

    rule: str
    isin: str | None
    exchange: str | None
    status: str
    weight_pct: str | None
    drop_pct: str | None
    limit_pct: str | None


class Assessment(_Strict):
    schema_version: Literal["1"]
    category: Literal[
        "no_action",
        "watch",
        "review",
        "consider_buying",
        "consider_reducing",
        "insufficient_evidence",
    ]
    instrument_view: list[Statement]
    portfolio_fit: list[Statement]
    policy_results: list[PolicyEntry]
    invalidation_conditions: list[str]

    @field_validator("instrument_view", "portfolio_fit")
    @classmethod
    def _at_least_one(cls, value: list[Statement]) -> list[Statement]:
        if not value:
            raise ValueError("at least one statement")
        return value
