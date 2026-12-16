"""Build the app image from a copy of the project with planted personal files."""

import json
from collections.abc import Iterator
from uuid import uuid4

import pytest

from tests.integration.stack import ROOT, copy_project, docker

ACCOUNT = (
    "AIR_PORTFOLIO__ACCOUNTS="
    "[{id: main, broker: nordnet, type: regular, label: Synthetic}]"
)

# Personal files and secrets that must never reach the image
PLANTED = [
    ".env",
    ".env.local",
    "data/x.csv",
    "config/local/policy.yaml",
    "cert.pem",
    "config/.env",
    "config/cert.pem",
    "config/identity.pfx",
    "src/private.key",
]


@pytest.fixture(scope="session")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the image once per worker, with a random tag, and remove it afterwards."""
    project = copy_project(tmp_path_factory.mktemp("image"))
    for path in PLANTED:
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text("synthetic", encoding="utf-8")
    tag = f"air-test-{uuid4().hex[:12]}:local"
    built = docker("build", "--tag", tag, str(project), timeout=900)
    assert built.returncode == 0, built.stderr
    yield tag
    docker("image", "rm", "--force", tag)


def run_in(image: str, *command: str, entrypoint: str = "") -> tuple[int, str, str]:
    options = ["--entrypoint", entrypoint] if entrypoint else []
    result = docker("run", "--rm", "--network", "none", *options, image, *command)
    return result.returncode, result.stdout, result.stderr


def test_runs_as_a_user_that_is_not_root(image: str) -> None:
    inspected = json.loads(docker("image", "inspect", image).stdout)

    assert inspected[0]["Config"]["User"] == "10001:10001"
    code, output, _ = run_in(image, "-u", entrypoint="id")
    assert code == 0
    assert output.strip() == "10001"


def test_holds_only_the_app_and_its_default_settings(image: str) -> None:
    code, output, _ = run_in(image, "-A", "/app", entrypoint="ls")
    assert code == 0
    assert sorted(output.split()) == [".venv", "config"]

    code, output, _ = run_in(image, "/app/config", entrypoint="ls")
    defaults = sorted(path.name for path in (ROOT / "config").iterdir())
    assert sorted(output.split()) == [name for name in defaults if name != "local"]


def test_holds_none_of_the_planted_files(image: str) -> None:
    # The build copies files only into /app. httpx (spec 012) brings certifi's public CA
    # bundle, which is a library file and no planted secret
    find = (
        r"find /app \( -name '.env*' -o -name 'x.csv' "
        r"-o \( -name '*.pem' ! -path '*/site-packages/certifi/cacert.pem' \) "
        r"-o -name '*.pfx' -o -name '*.key' -o -path /app/config/local "
        r"-o -path /app/data \) -print"
    )
    code, output, errors = run_in(image, "-c", find, entrypoint="sh")

    assert (code, errors) == (0, "")
    assert output == ""


def test_health_fails_without_a_database_on_a_read_only_file_system(
    image: str,
) -> None:
    result = docker(
        "run", "--rm", "--network", "none", "--read-only", "-e", ACCOUNT, image
    )

    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert len(lines) == 6
    assert lines[0].startswith("configuration: ok ")
    assert lines[1].startswith("database: failed. ")
    events = [json.loads(line)["event"] for line in result.stderr.splitlines()]
    assert events == ["command_started", "command_finished"]
