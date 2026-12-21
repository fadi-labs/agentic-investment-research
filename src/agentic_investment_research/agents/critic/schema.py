"""`CritiqueResult`, the strict output of the critic agent (spec 029, contracts/critique.md).

Strict mode refuses length keywords, so the limits (at most 12 issues, at most 500
characters of detail) are checks in code that leave no keyword in the schema. A field
added or changed needs a new `SCHEMA_VERSION`; the contract test pins the fields.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

SCHEMA_VERSION = "1"  # not a setting: raised on purpose when a field changes
MAX_ISSUES = 12  # not a setting: bounds the review note, a schema limit
MAX_DETAIL = 500  # not a setting: bounds the review note, a schema limit


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Issue(_Strict):
    """One problem. `detail` is model text: never logged, recorded or used as evidence.

    The `type` and `verdict` literals must list the values of `IssueType` and `Verdict`
    of `domain.critic_loop`, in order: a Literal is what keeps the schema's field types
    as pinned, and the contract test fails when the two lists differ."""

    type: Literal[
        "unsupported_claim",
        "overconfidence",
        "missing_bear_case",
        "stale_data",
        "other",
    ]
    detail: str

    @field_validator("detail")
    @classmethod
    def _short(cls, value: str) -> str:
        if len(value) > MAX_DETAIL:
            raise ValueError("too long")
        return value


class CritiqueResult(_Strict):
    schema_version: Literal["1"]
    verdict: Literal["accept", "revise", "reject"]
    issues: list[Issue]

    @field_validator("issues")
    @classmethod
    def _few(cls, value: list[Issue]) -> list[Issue]:
        if len(value) > MAX_ISSUES:
            raise ValueError("too many")
        return value
