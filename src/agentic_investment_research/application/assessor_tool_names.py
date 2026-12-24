"""The names of the assessor tools, once (spec 036).

Imports nothing from the app, so that the log fields can list the same names without a
cycle. The error codes are those of `research_tool_names`.
"""

from typing import Literal, get_args

AssessorToolName = Literal[
    "get_exposure",
    "check_policy",
    "get_risk",
    "simulate_purchase",
    "simulate_sale",
]
ASSESSOR_TOOL_NAMES: tuple[AssessorToolName, ...] = get_args(AssessorToolName)
