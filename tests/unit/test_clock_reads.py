"""Code in four layers gets the time from a clock it is given, never by reading it.

Follows the imports of `datetime` and `time`, so a call on a `Clock`, also named `now`,
is not found. Measuring elapsed time (`time.monotonic`, `time.perf_counter`) is allowed.
"""

import ast
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PACKAGE = ROOT / "src/agentic_investment_research"
LAYERS = ("domain", "application", "agents", "orchestration")

CLASS_READS = frozenset({"now", "utcnow", "today"})
TIME_READS = frozenset(
    {"time", "time_ns", "localtime", "gmtime", "ctime", "asctime", "strftime"}
)
CLASSES = frozenset({"datetime", "date"})


def find_reads(package: Path) -> list[str]:
    """Return `file: line N` for each direct read of the current date or time."""
    return [
        f"{path.relative_to(package).as_posix()}: line {line}"
        for layer in LAYERS
        for path in sorted((package / layer).rglob("*.py"))
        for line in reads_in(path.read_bytes())
    ]


def reads_in(code: bytes) -> list[int]:
    tree = ast.parse(code)
    datetime_modules: set[str] = set()
    time_modules: set[str] = set()
    classes: set[str] = set()
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name
                if alias.name == "datetime":
                    datetime_modules.add(bound)
                elif alias.name == "time":
                    time_modules.add(bound)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module == "datetime" and alias.name in CLASSES:
                    classes.add(alias.asname or alias.name)
                elif node.module == "time" and alias.name in TIME_READS:
                    lines.append(node.lineno)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = node.value
        if node.attr in CLASS_READS and (
            (isinstance(owner, ast.Name) and owner.id in classes)
            or (
                isinstance(owner, ast.Attribute)
                and owner.attr in CLASSES
                and isinstance(owner.value, ast.Name)
                and owner.value.id in datetime_modules
            )
        ):
            lines.append(node.lineno)
        elif (
            node.attr in TIME_READS
            and isinstance(owner, ast.Name)
            and owner.id in time_modules
        ):
            lines.append(node.lineno)
    return sorted(lines)


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """A copy of the real package to plant reads in."""
    copy = tmp_path / "agentic_investment_research"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


def plant(package: Path, path: str, code: str) -> None:
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(code, encoding="utf-8")


def test_delivered_code_reads_no_clock() -> None:
    # Otherwise the check could pass because it looked in the wrong place
    assert all((PACKAGE / layer).is_dir() for layer in LAYERS)
    assert (PACKAGE / "application/clock.py").is_file()

    assert find_reads(PACKAGE) == []


def test_a_planted_read_in_each_layer_is_found(package: Path) -> None:
    plant(
        package,
        "domain/planted.py",
        "from datetime import UTC, datetime\n\nx = datetime.now(UTC)\n",
    )
    plant(
        package,
        "application/planted.py",
        "from datetime import date\n\n\ndef today():\n    return date.today()\n",
    )
    plant(
        package,
        "agents/deeper/planted.py",
        "import datetime as dt\n\ny = dt.datetime.now(dt.UTC)\n",
    )
    plant(package, "orchestration/planted.py", "from time import time\n")

    assert find_reads(package) == [
        "domain/planted.py: line 3",
        "application/planted.py: line 5",
        "agents/deeper/planted.py: line 3",
        "orchestration/planted.py: line 1",
    ]


@pytest.mark.parametrize(
    ("code", "line"),
    [
        ("import datetime\nx = datetime.datetime.utcnow()", 2),
        ("import datetime\nx = datetime.date.today()", 2),
        ("from datetime import datetime as moment\nx = moment.now()", 2),
        ("from datetime import datetime\nread = datetime.now", 2),
        ("import time\nx = time.time()", 2),
        ("import time as clock_module\nx = clock_module.time_ns()", 2),
        ("import time\nx = time.strftime('%Y')", 2),
        ("from time import localtime as here", 1),
        ("import os\nfrom time import gmtime", 2),
    ],
)
def test_other_ways_to_read_the_time_are_found(
    package: Path, code: str, line: int
) -> None:
    plant(package, "domain/planted.py", f"{code}\n")

    assert find_reads(package) == [f"domain/planted.py: line {line}"]


@pytest.mark.parametrize(
    "code",
    [
        "def f(clock):\n    return clock.now()",
        "import time\nstarted = time.monotonic()\nx = time.perf_counter()",
        "import time\ntime.sleep(0)",
        "from time import monotonic, perf_counter\n",
        "from datetime import UTC, datetime\nx = datetime(2026, 1, 1, tzinfo=UTC)",
        "from datetime import datetime\nx = datetime.fromisoformat('2026-01-01')",
        "class Today:\n    def now(self):\n        return 0\nx = Today().now()",
    ],
)
def test_allowed_code_is_not_found(package: Path, code: str) -> None:
    plant(package, "domain/planted.py", f"{code}\n")

    assert find_reads(package) == []


def test_other_layers_are_not_checked(package: Path) -> None:
    code = "from datetime import UTC, datetime\nx = datetime.now(UTC)\n"
    plant(package, "infrastructure/planted.py", code)
    plant(package, "interfaces/planted.py", code)

    assert find_reads(package) == []
