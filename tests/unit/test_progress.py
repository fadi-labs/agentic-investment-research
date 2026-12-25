"""The progress line of `import` and `status`."""

import io
import sys

import pytest

from agentic_investment_research.application.progress import Step
from agentic_investment_research.interfaces.cli.render.progress import (
    ProgressLine,
    RateLimitWaits,
)


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_every_step_has_a_text(monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    line = ProgressLine()

    for step in Step:
        line(step)

    assert terminal.getvalue().count("...") == len(Step)


def test_a_step_replaces_the_one_before_and_clear_removes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    line = ProgressLine()

    line(Step.PRICES, 7, 23)
    line(Step.INSTRUMENTS)
    line.clear()
    line.clear()

    first = "Updating prices 7/23..."
    second = "Resolving instruments...".ljust(len(first))
    blank = " " * len("Resolving instruments...")
    assert terminal.getvalue() == f"\r{first}\r\r{second}\r\r{blank}\r"


def test_nothing_is_written_without_a_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    line = ProgressLine()

    line(Step.DATABASE)
    line.clear()

    assert capsys.readouterr() == ("", "")


class _Sleeper:
    def __init__(self) -> None:
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


def test_an_announced_wait_is_counted_down(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    sleeper = _Sleeper()
    line = ProgressLine()
    waits = RateLimitWaits(line, sleeper)
    line(Step.PRICES, 7, 23)

    waits.announce("massive", 2)
    waits.sleep(2.5)

    assert sleeper.slept == [1.0, 1.0, 0.5]
    written = terminal.getvalue()
    for left in ("3 s", "2 s", "1 s"):
        assert f"Updating prices 7/23, resuming in {left}..." in written
    assert written.rstrip(" \r").endswith("Updating prices 7/23...")
    assert "massive: rate limit reached" in capsys.readouterr().out


def test_a_retry_pause_is_not_counted_down(monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    sleeper = _Sleeper()

    RateLimitWaits(ProgressLine(), sleeper).sleep(4.0)

    assert sleeper.slept == [4.0]
    assert terminal.getvalue() == ""


def test_a_wait_without_a_terminal_is_one_sleep() -> None:
    sleeper = _Sleeper()
    waits = RateLimitWaits(ProgressLine(), sleeper)

    waits.announce("massive", 60)
    waits.sleep(60.0)

    assert sleeper.slept == [60.0]


@pytest.mark.parametrize(
    ("step", "count", "text"),
    [
        (Step.FILINGS, (2, 5), "Updating filings 2/5..."),
        (Step.ANNOUNCEMENTS, (0, 0), "Updating announcements..."),
        (Step.NEWS, (1, 3), "Updating news 1/3..."),
    ],
)
def test_the_evidence_steps_read_as_the_contract_says(
    step: Step,
    count: tuple[int, int],
    text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)

    ProgressLine()(step, *count)

    assert terminal.getvalue() == f"\r{text}\r"
