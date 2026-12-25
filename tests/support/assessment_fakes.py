"""The assessor over made-up stored holdings, for the tests of spec 039.

The portfolio is R of `assessor_cases` with the instrument that the research cases are
about held in it too, so that the real tools and the real context reader answer for it.
`assessment_json` is a sound answer for a context. Nothing is real; no database or model.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from agentic_investment_research.application.assessor.assessment_context import (
    AssessmentContext,
    AssessmentContextReader,
)
from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
)
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.research.research import InstrumentProfile
from tests.support.assessor_cases import FACTS, HELD, Rig, build_rig
from tests.support.research_fakes import ISIN, shipped_settings

RESEARCHED = Identity(isin=ISIN, mic="XCSE", currency="DKK")
_ENTRY_FIELDS = (
    "rule",
    "isin",
    "exchange",
    "status",
    "weight_pct",
    "drop_pct",
    "limit_pct",
)


@dataclass(frozen=True)
class Parts:
    rig: Rig
    tools: AssessorTools
    reader: AssessmentContextReader

    def context(self, profile: InstrumentProfile) -> AssessmentContext:
        return self.reader.context(profile, None)


@cache
def _shipped_parts() -> Parts:
    return _build(shipped_settings())


def _build(settings: Settings, held: tuple[int, int] = (100, 80)) -> Parts:
    rig = build_rig(
        settings,
        held={**HELD, RESEARCHED: held},
        facts={**FACTS, RESEARCHED: ("stock", None, "Financials", "80")},
    )
    reader = AssessmentContextReader(rig.loaded, rig.sources, rig.tools)
    return Parts(rig, rig.tools, reader)


def assessment_parts(
    settings: Settings | None = None, held: tuple[int, int] | None = None
) -> Parts:
    """The assessor tools and the context reader over the made-up holdings. `held` is
    the quantity and average cost of the researched instrument."""
    if held is not None:
        return _build(settings or shipped_settings(), held)
    return _shipped_parts() if settings is None else _build(settings)


def policy_entries(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The policy results of an input as an answer copies them."""
    return [
        {name: each.get(name) for name in _ENTRY_FIELDS}
        for each in payload["portfolio"]["policy"]["results"]
    ]


def assessment_answer(
    payload: Mapping[str, Any], category: str = "watch", **changes: Any
) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "category": category,
        "instrument_view": [
            {"text": "The view is made up.", "claim_indexes": [0], "basis": None}
        ],
        "portfolio_fit": [
            {
                "text": "The fit is made up.",
                "claim_indexes": [],
                "basis": "portfolio",
            }
        ],
        "policy_results": policy_entries(payload),
        "invalidation_conditions": ["A made-up condition."],
        **changes,
    }


def assessment_json(
    payload: Mapping[str, Any], category: str = "watch", **changes: Any
) -> str:
    return json.dumps(assessment_answer(payload, category, **changes))
