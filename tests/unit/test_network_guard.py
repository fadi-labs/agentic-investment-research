"""The network guard: tests, and Python processes they start, cannot reach the network.

Planted network targets are 192.0.2.1 (TEST-NET-1, never routed) and `example.invalid`
(a reserved name that never resolves), so nothing leaves the machine even if the guard
were broken.
"""

import os
import socket
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

from tests.network_guard import ADVICE, is_local

ROOT = Path(__file__).parents[2]
TARGET = ("192.0.2.1", 443)


def guarded_python(code: str) -> subprocess.CompletedProcess[str]:
    """Run code in a fresh Python that has only this repository on its path.

    Not guarded by this test run, so that its own blocked attempts are not counted
    against this test.
    """
    environ = {
        name: value
        for name, value in os.environ.items()
        if name not in ("NETWORK_GUARD_REPORT", "PYTHONPATH")
    }
    environ["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    ("event", "arguments"),
    [
        ("socket.connect", (None, "/var/run/docker.sock")),
        ("socket.connect", (None, b"\0abstract")),
        ("socket.sendmsg", (None, None)),
        ("socket.getaddrinfo", (None, 5432, 0, 0, 0, 0)),
        ("socket.getaddrinfo", ("localhost", 5432, 0, 0, 0, 0)),
        ("socket.getaddrinfo", ("LocalHost", 5432, 0, 0, 0, 0)),
        ("socket.getaddrinfo", (b"localhost", 5432, 0, 0, 0, 0)),
        ("socket.gethostbyname", ("localhost",)),
        ("socket.connect", (None, ("127.0.0.1", 5432))),
        ("socket.connect", (None, ("127.1.2.3", 80))),
        ("socket.connect", (None, ("::1", 80, 0, 0))),
        ("socket.connect", (None, ("::ffff:127.0.0.1", 80, 0, 0))),
        ("socket.sendto", (None, ("127.0.0.1", 53))),
        ("socket.getnameinfo", (("127.0.0.1", 80), 0)),
        ("socket.gethostbyaddr", ("::1",)),
        ("open", ("/etc/hosts", "r", 0)),
    ],
)
def test_local_addresses_are_allowed(event: str, arguments: tuple[object, ...]) -> None:
    assert is_local(event, arguments)


@pytest.mark.parametrize(
    ("event", "arguments"),
    [
        ("socket.connect", (None, ("0.0.0.0", 80))),
        ("socket.connect", (None, ("", 80))),
        ("socket.connect", (None, ("192.0.2.1", 443))),
        ("socket.connect", (None, ("2001:db8::1", 443, 0, 0))),
        ("socket.getaddrinfo", ("192.0.2.1", 443, 0, 0, 0, 0)),
        ("socket.getaddrinfo", ("example.invalid", 80, 0, 0, 0, 0)),
        ("socket.getaddrinfo", ("localhost.example.invalid", 80, 0, 0, 0, 0)),
        ("socket.getaddrinfo", (socket.gethostname(), 80, 0, 0, 0, 0)),
        ("socket.gethostbyname", ("example.invalid",)),
        ("socket.gethostbyname_ex", ("example.invalid",)),
        ("socket.gethostbyaddr", ("192.0.2.1",)),
        ("socket.getnameinfo", (("192.0.2.1", 443), 0)),
        ("socket.sendto", (None, ("192.0.2.1", 53))),
        ("socket.sendmsg", (None, ("192.0.2.1", 53))),
    ],
)
def test_other_addresses_are_external(
    event: str, arguments: tuple[object, ...]
) -> None:
    assert not is_local(event, arguments)


def test_installed_guard_stops_and_lists_each_attempt() -> None:
    code = """
import socket
from tests.network_guard import ExternalConnectionError, attempts, install



def raw_connect():
    with socket.socket() as sock:
        sock.settimeout(1)
        sock.connect(("192.0.2.1", 443))


install(None)
for attempt in (
    lambda: socket.create_connection(("192.0.2.1", 443), timeout=1),
    raw_connect,
    lambda: socket.getaddrinfo("example.invalid", 80),
):
    try:
        attempt()
    except ExternalConnectionError as error:
        print(type(error).__name__, str(error).replace("\\n", " | "))
with socket.create_server(("127.0.0.1", 0)) as server:
    socket.create_connection(server.getsockname(), timeout=1).close()
print(attempts())
"""
    result = guarded_python(code)

    assert result.returncode == 0, result.stderr
    blocked = "ExternalConnectionError external network connection blocked:"
    advice = " | tests must not reach the network; use the replay clients"
    assert result.stdout.splitlines() == [
        f"{blocked} 192.0.2.1:443 (socket.getaddrinfo){advice}",
        f"{blocked} 192.0.2.1:443 (socket.connect){advice}",
        f"{blocked} example.invalid:80 (socket.getaddrinfo){advice}",
        "['192.0.2.1:443 (socket.getaddrinfo)', '192.0.2.1:443 (socket.connect)', "
        "'example.invalid:80 (socket.getaddrinfo)']",
    ]


PLANTED = """
import socket
import subprocess
import sys

import pytest

TARGET = ("192.0.2.1", 443)


def connect():
    socket.create_connection(TARGET, timeout=1).close()


def lookup():
    socket.getaddrinfo("example.invalid", 80)


def caught(attempt):
    try:
        attempt()
    except BaseException:
        pass


def listener():
    return socket.create_server(("127.0.0.1", 0))


@pytest.fixture
def reaches_out():
    caught(connect)


@pytest.fixture
def reaches_out_afterwards():
    yield
    caught(lookup)


def test_quiet():
    assert sum([1, 2]) == 3


def test_connect():
    connect()


def test_lookup():
    lookup()


def test_connect_caught():
    caught(connect)


def test_lookup_caught():
    caught(lookup)


def test_local():
    with listener() as server:
        port = server.getsockname()[1]
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        (*_, address), *_ = socket.getaddrinfo("localhost", port, socket.AF_INET)
        socket.create_connection(address, timeout=1).close()


def test_in_setup(reaches_out):
    pass


def test_in_teardown(reaches_out_afterwards):
    pass


def python(code):
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)


def test_child_connects():
    python(
        "import socket\\n"
        "try:\\n"
        "    socket.create_connection(('192.0.2.1', 443), timeout=1)\\n"
        "except Exception:\\n"
        "    pass\\n"
    )


def test_child_local():
    with listener() as server:
        port = server.getsockname()[1]
        python(
            "import socket\\n"
            f"socket.create_connection(('127.0.0.1', {port}), timeout=1).close()\\n"
        )
"""
BLOCKED = "external network connection blocked: "
CONNECT = f"{BLOCKED}192.0.2.1:443 (socket.getaddrinfo)"
LOOKUP = f"{BLOCKED}example.invalid:80 (socket.getaddrinfo)"
# Each planted test: what pytest reports for it, and the text its failure holds
EXPECTED = {
    "test_quiet": ("passed", ""),
    "test_connect": ("failed", CONNECT),
    "test_lookup": ("failed", LOOKUP),
    "test_connect_caught": ("failed", CONNECT),
    "test_lookup_caught": ("failed", LOOKUP),
    "test_local": ("passed", ""),
    "test_in_setup": ("error", CONNECT),
    "test_in_teardown": ("error", LOOKUP),
    "test_child_connects": ("failed", CONNECT),
    "test_child_local": ("passed", ""),
}


def run_planted(folder: Path, *options: str) -> dict[str, tuple[str, str]]:
    """Run the planted tests in a new pytest with the guard plugin, as CI would."""
    (folder / "test_planted.py").write_text(PLANTED, encoding="utf-8")
    report = folder / "report.xml"
    environ = dict(os.environ)
    environ["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT), *filter(None, [environ.get("PYTHONPATH")])]
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.network_guard.plugin"]
        + ["-p", "no:cacheprovider", "--rootdir", str(folder)]
        + [f"--junitxml={report}", *options, "test_planted.py"],
        cwd=folder,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert report.is_file(), result.stdout + result.stderr
    outcomes: dict[str, tuple[str, str]] = {}
    for case in ElementTree.parse(report).iter("testcase"):
        problems = [each for each in case if each.tag in ("failure", "error")]
        outcome = problems[0].tag.replace("failure", "failed") if problems else "passed"
        text = "\n".join(
            f"{each.get('message', '')}\n{each.text or ''}" for each in problems
        )
        outcomes[str(case.get("name"))] = (outcome, text)
    return outcomes


@pytest.mark.parametrize("options", [(), ("-n", "2")], ids=["one process", "workers"])
def test_planted_tests_fail_when_they_reach_out(
    tmp_path: Path, options: tuple[str, ...]
) -> None:
    outcomes = run_planted(tmp_path, *options)

    assert set(outcomes) == set(EXPECTED)
    for name, (outcome, text) in EXPECTED.items():
        assert outcomes[name][0] == outcome, (name, outcomes[name])
        assert text in outcomes[name][1], (name, outcomes[name])
        if text:
            assert ADVICE in outcomes[name][1], (name, outcomes[name])


def test_this_suite_runs_with_the_guard(pytestconfig: pytest.Config) -> None:
    assert pytestconfig.pluginmanager.has_plugin("tests.network_guard.plugin")
    assert sys._network_guard_state.installed  # type: ignore[attr-defined]


AT_IMPORT = """
import socket

try:
    socket.create_connection(("192.0.2.1", 443), timeout=1)
except Exception:
    pass


def test_quiet():
    pass
"""


@pytest.mark.parametrize("options", [(), ("-n", "2")], ids=["one process", "workers"])
def test_an_attempt_outside_any_test_fails_the_run(
    tmp_path: Path, options: tuple[str, ...]
) -> None:
    (tmp_path / "test_at_import.py").write_text(AT_IMPORT, encoding="utf-8")
    environ = dict(os.environ)
    environ["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT), *filter(None, [environ.get("PYTHONPATH")])]
    )

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.network_guard.plugin"]
        + ["-p", "no:cacheprovider", "--rootdir", str(tmp_path)]
        + [*options, "test_at_import.py"],
        cwd=tmp_path,
        env=environ,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert f"{CONNECT}\n" in output, output
    assert ADVICE in output, output
