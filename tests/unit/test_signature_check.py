"""The check that keeps real broker exports out of git (threat T5, User Story 6).

Each test runs the script in a temporary git repository, with synthetic files only.
"""

import codecs
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "scripts/check_broker_signatures.py"
SAMPLES = ROOT / "tests/fixtures/synthetic/brokers"
HINT = (
    "Real broker exports must not be committed. Synthetic samples belong in "
    "tests/fixtures/synthetic/."
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(repo: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository with the shipped Nordnet mapping and nothing else."""
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "core.autocrlf", "false")
    mapping = tmp_path / "config/brokers/nordnet.yaml"
    mapping.parent.mkdir(parents=True)
    shutil.copy(ROOT / "config/brokers/nordnet.yaml", mapping)
    git(tmp_path, "add", "config")
    return tmp_path


def run(repo: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def track(repo: Path, path: str, data: bytes) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)
    git(repo, "add", path)


def sample(name: str) -> bytes:
    return (SAMPLES / "nordnet" / name).read_bytes()


def as_utf8(data: bytes) -> bytes:
    return data[2:].decode("utf-16-le").encode("utf-8")


def assert_no_content(output: str) -> None:
    for value in ("Synthetic Bank", "Synthetic US", "12345678", "DK0000000001", "Navn"):
        assert value not in output


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (sample("holdings.csv"), "holdings"),
        (as_utf8(sample("holdings.csv")), "holdings"),
        (sample("transactions.csv"), "transactions"),
        (codecs.BOM_UTF8 + sample("transactions.csv"), "transactions"),
    ],
    ids=["utf-16", "utf-8", "transactions", "utf-8 with mark"],
)
def test_export_outside_the_fixtures_fails(repo: Path, data: bytes, kind: str) -> None:
    track(repo, "notes/export.csv", data)

    result = run(repo)

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        f"notes/export.csv: contains the header of a nordnet {kind} export",
        HINT,
    ]
    assert_no_content(result.stdout + result.stderr)


def test_every_file_with_a_hit_is_named(repo: Path) -> None:
    track(repo, "a.txt", sample("holdings.csv"))
    track(repo, "data-copy/tx.txt", sample("transactions.csv"))
    track(repo, "data-copy/clean.txt", b"Navn and Market, in prose\n")

    result = run(repo)

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "a.txt: contains the header of a nordnet holdings export",
        "data-copy/tx.txt: contains the header of a nordnet transactions export",
        HINT,
    ]


def test_header_in_quotes_and_spaces_is_found(repo: Path) -> None:
    headers = ["Navn", "GAK/gns. kurs", "Seneste kurs", "Belåningsværdi DKK", "Market"]
    line = "\t".join(f' "{name}" ' for name in ["Extra", *headers])
    track(repo, "notes/quoted.tsv", f"preamble\n{line}\n".encode())

    assert run(repo).returncode == 1


def test_same_file_in_the_synthetic_fixtures_passes(repo: Path) -> None:
    track(
        repo,
        "tests/fixtures/synthetic/brokers/nordnet/holdings.csv",
        sample("holdings.csv"),
    )
    track(repo, "tests/fixtures/synthetic/x/tx.csv", sample("transactions.csv"))

    result = run(repo)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_prose_that_names_every_header_passes(repo: Path) -> None:
    headers = ["Id", "Bogføringsdag", "Handelsdag", "Valørdag", "Transaktionstype"]
    headers.append("Makuleringsdato")
    prose = (
        f"Columns: {', '.join(f'`{h}`' for h in headers)}.\n"
        f"| {' | '.join(headers)} |\n" + "".join(f"- {h}\n" for h in headers)
    )
    track(repo, "docs/brokers.md", prose.encode())
    track(repo, "copy-of-brd.md", (ROOT / "docs/brd/07-broker-import.md").read_bytes())

    assert run(repo).returncode == 0


def test_signature_split_over_lines_passes(repo: Path) -> None:
    headers = ["Navn", "GAK/gns. kurs", "Seneste kurs", "Belåningsværdi DKK", "Market"]
    track(
        repo,
        "notes/split.tsv",
        ("\t".join(headers[:2]) + "\n" + "\t".join(headers[2:])).encode(),
    )

    assert run(repo).returncode == 0


def test_mapping_file_itself_is_skipped(repo: Path) -> None:
    signature = ["Account no.", "Trade date", "Transaction kind", "Net amount"]
    mapping = (SAMPLES / "examplebroker/examplebroker.yaml").read_text(encoding="utf-8")
    # A comment that holds the whole signature, as the export would
    mapping = f"#;{';'.join(signature)}\n{mapping}"
    track(repo, "config/brokers/examplebroker.yaml", mapping.encode())

    assert run(repo).returncode == 0

    track(repo, "notes/copy.yaml", mapping.encode())
    result = run(repo)
    assert result.stdout.splitlines() == [
        "notes/copy.yaml: contains the header of a examplebroker transactions export",
        HINT,
    ]


def test_untracked_file_is_not_checked(repo: Path) -> None:
    (repo / "notes").mkdir()
    (repo / "notes/export.csv").write_bytes(sample("holdings.csv"))

    assert run(repo).returncode == 0


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("broker: [nordnet\n", "line 2: not valid YAML"),
        ("- Plantedvalue\n", "must be a map"),
        (
            "holdings:\n  detect:\n    headers: Plantedvalue\n  separator: ';'\n",
            "holdings.detect.headers: must be a list of at least two header names",
        ),
        (
            "holdings:\n  detect:\n    headers: [A, B]\n  separator: ';;'\n",
            "holdings.separator: must be one character",
        ),
        ("broker: nordnet\nversion: 1\n", "must describe holdings or transactions"),
    ],
)
def test_unreadable_mapping_fails_the_check(repo: Path, text: str, reason: str) -> None:
    track(repo, "config/brokers/nordnet.yaml", text.encode())

    result = run(repo)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.splitlines() == [
        f"config/brokers/nordnet.yaml: cannot be read as a mapping: {reason}"
    ]
    assert "Plantedvalue" not in result.stderr


def test_mappings_option_replaces_the_folders(repo: Path, tmp_path: Path) -> None:
    track(repo, "notes/export.csv", sample("holdings.csv"))
    other = repo / "other"
    other.mkdir()
    shutil.copy(SAMPLES / "examplebroker/examplebroker.yaml", other)

    assert run(repo, "--mappings", "other").returncode == 0
    assert run(repo, "--mappings", "other", "config/brokers").returncode == 1


def test_outside_a_repository_git_fails(tmp_path: Path) -> None:
    folder = tmp_path / "not-a-repo"
    (folder / "config/brokers").mkdir(parents=True)
    shutil.copy(ROOT / "config/brokers/nordnet.yaml", folder / "config/brokers")

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)},
    )

    assert result.returncode == 2
    assert result.stderr.startswith("git ls-files failed with exit code ")


def test_delivered_repository_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


# T019: staged content, the pre-commit hook and local mappings


def test_staged_content_is_checked_not_the_working_tree(repo: Path) -> None:
    track(repo, "notes/export.csv", sample("holdings.csv"))
    (repo / "notes/export.csv").write_bytes(b"clean now\n")

    result = run(repo, "--staged")

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "notes/export.csv: contains the header of a nordnet holdings export",
        HINT,
    ]


def test_signature_only_in_the_working_tree_passes_when_staged(repo: Path) -> None:
    track(repo, "notes/export.csv", b"clean when staged\n")
    (repo / "notes/export.csv").write_bytes(sample("holdings.csv"))

    assert run(repo, "--staged").returncode == 0
    # Without --staged, the working tree is checked
    assert run(repo).returncode == 1


def test_only_staged_files_are_checked(repo: Path) -> None:
    track(repo, "notes/export.csv", sample("holdings.csv"))
    git(repo, "commit", "--quiet", "--no-verify", "-m", "synthetic setup")
    track(repo, "notes/other.txt", b"clean\n")

    assert run(repo, "--staged").returncode == 0


def test_signature_of_a_local_mapping_is_caught(repo: Path) -> None:
    local = repo / "config/local/brokers"
    local.mkdir(parents=True)
    shutil.copy(SAMPLES / "examplebroker/examplebroker.yaml", local)
    track(
        repo,
        "notes/tx.csv",
        (SAMPLES / "examplebroker/transactions.csv").read_bytes(),
    )

    result = run(repo, "--staged")

    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == (
        "notes/tx.csv: contains the header of a examplebroker transactions export"
    )


@pytest.mark.skipif(shutil.which("uv") is None, reason="the hook runs uv")
def test_hook_refuses_a_commit_with_a_signature(repo: Path) -> None:
    (repo / "scripts").mkdir()
    shutil.copy2(SCRIPT, repo / "scripts")
    (repo / ".githooks").mkdir()
    shutil.copy2(ROOT / ".githooks/pre-commit", repo / ".githooks")
    git(repo, "config", "core.hooksPath", ".githooks")
    # The hook's `uv run` uses this project's environment, which has the package.
    # UV_FROZEN cannot be combined with UV_LOCKED, which CI sets.
    environment = {k: v for k, v in os.environ.items() if k != "UV_LOCKED"}
    environment |= {"UV_PROJECT": str(ROOT), "UV_FROZEN": "1"}

    def commit() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "commit", "--quiet", "-m", "synthetic"],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

    track(repo, "notes/export.csv", sample("holdings.csv"))
    refused = commit()

    assert refused.returncode != 0
    assert (
        "notes/export.csv: contains the header of a nordnet holdings export"
        in refused.stdout + refused.stderr
    )
    log = subprocess.run(
        ["git", "rev-list", "--all"], cwd=repo, capture_output=True, text=True
    )
    assert log.stdout == ""

    git(repo, "rm", "--cached", "--quiet", "notes/export.csv")
    track(repo, "notes/clean.txt", b"nothing to hide\n")
    assert commit().returncode == 0


def test_hook_runs_the_check_on_staged_files() -> None:
    hook = (ROOT / ".githooks/pre-commit").read_bytes()

    assert hook.startswith(b"#!/bin/sh\n")
    assert b"\r" not in hook
    assert hook.rstrip().endswith(
        b"exec uv run python scripts/check_broker_signatures.py --staged"
    )
