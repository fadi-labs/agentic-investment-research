"""The versioned instructions of the portfolio assessor (spec 039, REQ-001).

The text is a file, so a change is a visible diff. The version is raised on purpose when
the text changes, and the hash is worked out in code over the bytes with newlines
normalised, as for the research agent. Both are recorded on every call; the text never is.
"""

from importlib.resources import files

from agentic_investment_research.agents.research.instructions import (
    hash_of,
    normalise,
)

INSTRUCTIONS_VERSION = "1"  # not a setting: raised with the text, on purpose
_FILE = "instructions.md"


def _bytes() -> bytes:
    return files(__package__).joinpath(_FILE).read_bytes()


def instructions_text() -> str:
    """The instructions as sent to the model."""
    return normalise(_bytes()).decode("utf-8")


def instructions_hash() -> str:
    """SHA-256 of the instructions, newlines normalised."""
    return hash_of(_bytes())
