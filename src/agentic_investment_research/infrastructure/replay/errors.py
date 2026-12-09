"""The replay errors. None is an `OSError` or `TimeoutError`, so no retry catches one."""


class ReplayError(Exception):
    """Base of the replay errors. Never retried."""


class RecordingError(ReplayError):
    """A recording file or folder is refused when loading."""


class NoRecording(ReplayError):
    """No recording matches the request."""


class RecordingUsedUp(ReplayError):
    """Every response of a sequence was served."""
