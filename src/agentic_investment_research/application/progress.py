"""The steps that a long command reports while it works. Step names and counts only:
never a file name, instrument or amount."""

from collections.abc import Callable
from enum import StrEnum


class Step(StrEnum):
    DATABASE = "database"
    STORED_DATA = "stored_data"
    READING_FILES = "reading_files"
    SAVING_FILES = "saving_files"
    INSTRUMENTS = "instruments"
    FX_RATES = "fx_rates"
    PRICES = "prices"
    HISTORIES = "histories"
    INDICATORS = "indicators"
    FILINGS = "filings"
    ANNOUNCEMENTS = "announcements"
    NEWS = "news"


# The step, the item being worked on and how many there are; 0 and 0 for no count
Progress = Callable[[Step, int, int], None]


def no_progress(step: Step, item: int, total: int) -> None:
    """Report nothing."""
