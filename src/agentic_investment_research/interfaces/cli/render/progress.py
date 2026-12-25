"""The one line that says what a long command is doing."""

import math
import sys

from agentic_investment_research.application.market.market_data import Sleeper
from agentic_investment_research.application.progress import Step
from agentic_investment_research.interfaces.cli import formatting as fmt
from agentic_investment_research.interfaces.cli.render.import_summary import say_wait

_TEXT: dict[Step, str] = {
    Step.DATABASE: "Checking the database",
    Step.STORED_DATA: "Reading stored data",
    Step.READING_FILES: "Reading files",
    Step.SAVING_FILES: "Saving files",
    Step.INSTRUMENTS: "Resolving instruments",
    Step.FX_RATES: "Updating FX rates",
    Step.PRICES: "Updating prices",
    Step.HISTORIES: "Updating price histories",
    Step.INDICATORS: "Computing indicators and structure",
    Step.FILINGS: "Updating filings",
    Step.ANNOUNCEMENTS: "Updating announcements",
    Step.NEWS: "Updating news",
}


class ProgressLine:
    """Rewritten in place on standard error, and only on a terminal.

    The cursor is left at the start of the line, so that a log line, which other code
    writes without knowing of this one, begins there and not after it.
    """

    def __init__(self) -> None:
        self._shown = 0  # the length of the text on the line
        self._step = ""  # the last step and its count

    @property
    def visible(self) -> bool:
        return sys.stderr is not None and sys.stderr.isatty()

    def __call__(self, step: Step, item: int = 0, total: int = 0) -> None:
        count = f" {item}/{total}" if total else ""
        self._step = f"{_TEXT[step]}{count}"
        self._show(f"{self._step}...")

    def waiting(self, seconds: int) -> None:
        """The last step, with the time until the wait is over."""
        self._show(f"{self._step}, resuming in {fmt.duration_text(seconds)}...")

    def resume(self) -> None:
        """The last step again, after a wait."""
        self._show(f"{self._step}...")

    def _show(self, text: str) -> None:
        self._write(text.ljust(self._shown))
        self._shown = len(text)

    def clear(self) -> None:
        """Remove the line. Call it before anything else is printed."""
        if self._shown:
            self._write(" " * self._shown)
            self._shown = 0

    def _write(self, text: str) -> None:
        if not self.visible:
            return
        sys.stderr.write(f"\r{text}\r")
        sys.stderr.flush()


class RateLimitWaits:
    """Says each wait for a per-minute limit, and counts it down on the progress line.

    It is both the `on_wait` callback and the `Sleeper` of a run. Only an announced
    wait is counted down: the short pause before a retry is not. Without a terminal
    the wait is one sleep.
    """

    def __init__(self, line: ProgressLine, sleeper: Sleeper) -> None:
        self._line = line
        self._sleeper = sleeper
        self._announced = False

    def announce(self, provider: str, seconds: int) -> None:
        self._line.clear()
        say_wait(provider, seconds)
        self._announced = True

    def sleep(self, seconds: float) -> None:
        announced, self._announced = self._announced, False
        if not (announced and self._line.visible):
            self._sleeper.sleep(seconds)
            return
        left = seconds
        while left > 0:
            self._line.waiting(math.ceil(left))
            slice_ = min(1.0, left)  # not a setting: how often the line changes
            self._sleeper.sleep(slice_)
            left -= slice_
        self._line.resume()
