"""Where the golden set lives: `evaluation.golden_set_path` of the shipped settings.

The tests never read `config/local/`, so CI and a local run find the same set.
"""

from pathlib import Path

from tests.evaluations.case_format import GoldenSet, load_golden_set
from tests.support.research_fakes import shipped_settings

REPOSITORY = Path(__file__).parents[2]


def golden_root() -> Path:
    return REPOSITORY / shipped_settings().evaluation.golden_set_path


def shipped_golden_set() -> GoldenSet:
    return load_golden_set(golden_root())
