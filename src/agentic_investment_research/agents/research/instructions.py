"""The versioned instructions of the research agent (spec 027, REQ-015, REQ-018).

The text is a file, so a change is a visible diff. The version is raised on purpose when
the text changes, and the hash is worked out in code over the bytes with newlines
normalised, so a checkout on Windows gives the same hash. Both are recorded on every call
(`agent_calls`); the text itself never is.
"""

import hashlib
from importlib.resources import files

INSTRUCTIONS_VERSION = "1"  # not a setting: raised with the text, on purpose
_FILE = "instructions.md"


def normalise(raw: bytes) -> bytes:
    """The bytes with every kind of line ending turned into `\\n`."""
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def hash_of(raw: bytes) -> str:
    """SHA-256 of instructions as bytes, newlines normalised."""
    return hashlib.sha256(normalise(raw)).hexdigest()


def _bytes() -> bytes:
    return files(__package__).joinpath(_FILE).read_bytes()


def instructions_text() -> str:
    """The instructions as sent to the model."""
    return normalise(_bytes()).decode("utf-8")


def instructions_hash() -> str:
    """SHA-256 of the instructions, newlines normalised."""
    return hash_of(_bytes())
