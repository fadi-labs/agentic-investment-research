"""pytest plugin: every test runs with the network guard, and fails if it reached out.

Installed at `pytest_configure` in every process, the main one and each xdist worker.
Each process has its own report file, which Python child processes write their blocked
attempts to (`child/sitecustomize.py`). A setup, call or teardown phase that added an
attempt, here or in a child, fails, even if the code caught the error.

An attempt outside every test, such as in module-level code at import or collection,
fails the whole run instead. An xdist worker passes such attempts on to the main
process through the main process's report file, and the main process fails the run.
"""

import os
import shutil
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

from tests.network_guard import ADVICE, REPORT, attempts, install

CHILD = Path(__file__).parent / "child"
PYTHONPATH = "PYTHONPATH"


class _Guard:
    def __init__(self, main_report: Path | None) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="network-guard-"))
        self.report = self.folder / "attempts.txt"
        self.report.touch()
        # Set in an xdist worker only: where the main process reads children's attempts
        self.main_report = main_report
        self.checked = self.mark()
        self.outside: list[str] = []

    def mark(self) -> tuple[int, int]:
        """Where the attempts so far end, here and in the report file."""
        return len(attempts()), self.report.stat().st_size

    def since(self, mark: tuple[int, int]) -> list[str]:
        here, size = mark
        with self.report.open("rb") as report:
            report.seek(size)
            children = report.read().decode("utf-8").splitlines()
        return attempts()[here:] + children

    def gather(self) -> None:
        """Keep the attempts since the last check, which no test phase reported."""
        self.outside += self.since(self.checked)
        self.checked = self.mark()


_KEY = pytest.StashKey[_Guard]()


def pytest_configure(config: pytest.Config) -> None:
    install(None)
    worker = hasattr(config, "workerinput")
    main_report = os.environ.get(REPORT) if worker else None
    guard = _Guard(Path(main_report) if main_report else None)
    config.stash[_KEY] = guard
    # Python child processes, including xdist workers started after this, inherit both
    saved = {name: os.environ.get(name) for name in (REPORT, PYTHONPATH)}
    os.environ[REPORT] = str(guard.report)
    paths = os.environ.get(PYTHONPATH, "").split(os.pathsep)
    os.environ[PYTHONPATH] = os.pathsep.join(
        [str(CHILD), *(path for path in paths if path and path != str(CHILD))]
    )

    def cleanup() -> None:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        shutil.rmtree(guard.folder, ignore_errors=True)

    config.add_cleanup(cleanup)


def _guarded(item: pytest.Item) -> Generator[None, object, object]:
    guard = item.config.stash[_KEY]
    guard.gather()
    mark = guard.mark()
    try:
        return (yield)
    finally:
        new = guard.since(mark)
        guard.checked = guard.mark()
        if new:
            lines = [f"external network connection blocked: {each}" for each in new]
            pytest.fail("\n".join([*lines, ADVICE]), pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    return (yield from _guarded(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, object, object]:
    return (yield from _guarded(item))


def pytest_collection_finish(session: pytest.Session) -> None:
    session.config.stash[_KEY].gather()


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    guard = session.config.stash[_KEY]
    guard.gather()
    if not guard.outside:
        return
    if guard.main_report is not None:
        with guard.main_report.open("a", encoding="utf-8") as report:
            report.writelines(f"{each}\n" for each in guard.outside)
    elif session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    guard = config.stash[_KEY]
    if not guard.outside or guard.main_report is not None:
        return
    terminalreporter.write_sep("=", "network guard: attempts outside any test")
    for each in guard.outside:
        terminalreporter.write_line(f"external network connection blocked: {each}")
    terminalreporter.write_line(ADVICE)
