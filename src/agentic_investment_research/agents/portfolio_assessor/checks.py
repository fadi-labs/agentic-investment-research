"""The checks of an assessment, in code (spec 039, contracts/assessment.md "Checks").

The answer is parsed against the strict schema, then each rule runs and every failure is
a finding: a reason code and the path of a field, never a value or a text. Nothing is
repaired, re-asked or retried. The figures, dates, labels and zones of every text must be
in the evidence: the assessor's input, the results of the tools it called, and the
accepted research result cut to what it cites.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from agentic_investment_research.agents.portfolio_assessor.schema import (
    Assessment,
    PolicyEntry,
    Statement,
)
from agentic_investment_research.domain.research.research import Finding, Reason
from agentic_investment_research.domain.research.research_checks import (
    ResultShape,
    ToolEvidence,
    check_predictions,
    check_texts,
    days_of,
)

_OUTPUT_PATH = "output"  # not a setting: the path of an answer that is not JSON
_UNKNOWN_PATH = "?"  # not a setting: a path segment that is not a field of the schema
_PORTFOLIO = "portfolio"  # not a setting: the basis of a portfolio statement
_FIELD_NAMES = frozenset(
    name
    for model in (Assessment, Statement, PolicyEntry)
    for name in model.model_fields
)
_FIGURES = ("weight_pct", "drop_pct", "limit_pct")  # not a setting: of a result


def _schema_path(location: tuple[int | str, ...]) -> str:
    """Field names of the schema and positions only: a name the model made up is never
    repeated."""
    path = ""
    for part in location:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            name = part if part in _FIELD_NAMES else _UNKNOWN_PATH
            path += f".{name}" if path else name
    return path or _OUTPUT_PATH


def _parse(text: str | None) -> tuple[Assessment | None, tuple[Finding, ...]]:
    if text is None:
        return None, (Finding(Reason.SCHEMA_INVALID, _OUTPUT_PATH),)
    try:
        return Assessment.model_validate_json(text), ()
    except ValidationError as error:
        paths = dict.fromkeys(
            _schema_path(each["loc"]) for each in error.errors(include_input=False)
        )
        return None, tuple(Finding(Reason.SCHEMA_INVALID, path) for path in paths)


def _statements(assessment: Assessment) -> list[tuple[str, str, Statement]]:
    return [
        (field, f"{field}[{index}]", each)
        for field, items in (
            ("instrument_view", assessment.instrument_view),
            ("portfolio_fit", assessment.portfolio_fit),
        )
        for index, each in enumerate(items)
    ]


def _shape_findings(assessment: Assessment, claims: int) -> list[Finding]:
    found: list[Finding] = []
    for field, path, each in _statements(assessment):
        indexed = bool(each.claim_indexes)
        if indexed == (each.basis is not None) or any(
            not 0 <= index < claims for index in each.claim_indexes
        ):
            found.append(Finding(Reason.BAD_CLAIM_SHAPE, path))
        elif each.basis == _PORTFOLIO and field != "portfolio_fit":
            found.append(Finding(Reason.BAD_CLAIM_SHAPE, f"{path}.basis"))
    return found


def _figure(value: object) -> Decimal | str | None:
    """A figure by its value, so that `10` equals `10.00`; other text as written."""
    if not isinstance(value, str):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return value


def _key(entry: Mapping[str, Any]) -> tuple[object, ...]:
    return (
        entry.get("rule"),
        entry.get("isin"),
        entry.get("exchange"),
        entry.get("status"),
        *(_figure(entry.get(name)) for name in _FIGURES),
    )


def _text_findings(
    assessment: Assessment,
    evidence: ToolEvidence,
    research: ResultShape,
    as_of: date,
) -> list[Finding]:
    every = days_of(
        as_of.isoformat(),
        *(each.as_of for each in research.claims),
        *(each.as_of for each in research.key_metrics),
    )
    texts: list[tuple[str, str, frozenset[date]]] = []
    for _, path, each in _statements(assessment):
        cited = days_of(
            *(
                research.claims[index].as_of
                for index in each.claim_indexes
                if 0 <= index < len(research.claims)
            )
        )
        texts.append((f"{path}.text", each.text, cited or every))
    texts.extend(
        (f"invalidation_conditions[{index}]", each, every)
        for index, each in enumerate(assessment.invalidation_conditions)
    )
    return [
        *check_texts(texts, evidence),
        *check_predictions([(path, text) for path, text, _ in texts]),
    ]


def check_assessment(
    text: str | None,
    *,
    input_results: Sequence[Mapping[str, Any]],
    evidence: ToolEvidence,
    research: ResultShape,
    as_of: date,
) -> tuple[Assessment | None, tuple[Finding, ...]]:
    """The parsed assessment and every finding. `input_results` are the current policy
    results of the input, which the answer must copy."""
    assessment, findings = _parse(text)
    if assessment is None:
        return None, findings
    found = _shape_findings(assessment, len(research.claims))
    given = Counter(_key(each) for each in input_results)
    copied = Counter(_key(each.model_dump()) for each in assessment.policy_results)
    if given != copied:
        found.append(Finding(Reason.POLICY_MISMATCH, "policy_results"))
    found.extend(_text_findings(assessment, evidence, research, as_of))
    if (
        assessment.category == "insufficient_evidence"
        and not evidence.gaps
        and not research.unknowns
    ):
        found.append(Finding(Reason.CHECK_FAILED, "category"))
    return assessment, tuple(found)
