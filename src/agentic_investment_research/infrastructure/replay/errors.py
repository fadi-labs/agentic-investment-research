"""The replay errors. None is an `OSError` or `TimeoutError`, so no retry catches one."""

from agentic_investment_research.application.models.model_calls import ModelUnavailable


class ReplayError(Exception):
    """Base of the replay errors. Never retried."""


class RecordingError(ReplayError):
    """A recording file or folder is refused when loading."""


class NoRecording(ReplayError, ModelUnavailable):
    """No recording matches the request."""


class RecordingUsedUp(ReplayError, ModelUnavailable):
    """Every response of a sequence was served."""
