"""The git rules in .claude/rules/git-policy.md, checked on synthetic messages and names.

The agent guard is also run on synthetic tool calls. None of these tests changes git state.
"""

import importlib.util
import json
import subprocess
import sys
from types import ModuleType

import pytest

from tests.paths import ROOT

SPEC = ROOT / "scripts/check_git_policy.py"
GUARD = ROOT / ".claude/hooks/block_git_policy.py"


def load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_git_policy", SPEC)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()

TEMPLATE_BODY = """## Description

- change

**Spec:** none

## Type of Change

## Testing

## Checklist

## AI Review Notes
"""


@pytest.mark.parametrize(
    "subject",
    [
        "feat(config): add typed settings",
        "chore: update dependencies",
        "fix(auth): handle expired sessions",
        "docs(phases): add price provider fallback slice",
        "Merge branch 'main' into feat/x",
    ],
)
def test_accepts_conforming_subjects(subject: str) -> None:
    assert checker.subject_errors(subject) == []


@pytest.mark.parametrize(
    "subject",
    [
        "Feat: add x",
        "feat: Add x",
        "feat: add x.",
        "feat(config): add settings for spec 002",
        "feat: add x (#54)",
        "feat: this commit adds x",
        "update: add x",
        "feat: " + "a" * 80,
    ],
)
def test_rejects_non_conforming_subjects(subject: str) -> None:
    assert checker.subject_errors(subject) != []


@pytest.mark.parametrize(
    "name",
    [
        "feat/spec-002-typed-settings",
        "fix/42-expired-sessions",
        "docs/update-readme",
        "chore/ci-cache",
    ],
)
def test_accepts_conforming_branches(name: str) -> None:
    assert checker.branch_errors(name) == []


@pytest.mark.parametrize(
    "name",
    ["main", "fadi-labs/claude-setup", "feat/spec-2-x", "Feat/x", "feat"],
)
def test_rejects_non_conforming_branches(name: str) -> None:
    assert checker.branch_errors(name) != []


def test_detached_head_is_not_checked() -> None:
    assert checker.branch_errors("HEAD") == []


def test_slice_commit_needs_both_footers() -> None:
    branch = "feat/spec-002-typed-settings"
    good = "feat(config): add typed settings\n\nSpec: 002-typed-settings\nRefs: FR-091, FR-096\n"
    missing_refs = "feat(config): add typed settings\n\nSpec: 002-typed-settings\n"
    wrong_spec = "feat(config): add typed settings\n\nSpec: 003-other\nRefs: FR-091\n"
    assert checker.commit_errors(good, branch) == []
    assert checker.commit_errors(missing_refs, branch) != []
    assert checker.commit_errors(wrong_spec, branch) != []


def test_ordinary_branch_needs_no_footers() -> None:
    assert (
        checker.commit_errors("fix(auth): handle expired sessions\n", "fix/42-expired")
        == []
    )


def test_commit_on_main_is_refused() -> None:
    assert checker.commit_errors("fix(auth): handle expired sessions\n", "main") != []


def test_as_requested_by_is_refused() -> None:
    message = "fix(auth): handle expired sessions\n\nAs requested by the user.\n"
    assert checker.commit_errors(message, "fix/42-expired") != []


def test_git_template_comments_are_ignored() -> None:
    message = "# Please enter the commit message\nfix(auth): handle expired sessions\n"
    assert checker.commit_errors(message, "fix/42-expired") == []


def test_pr_with_template_and_closes_passes() -> None:
    body = TEMPLATE_BODY + "\nCloses #42\n"
    commits = [
        ("fix(auth): handle expired sessions", "fix(auth): handle expired sessions\n")
    ]
    assert (
        checker.pr_errors(
            "fix(auth): handle expired sessions", "fix/42-expired", body, commits
        )
        == []
    )


def test_pr_missing_template_heading_is_refused() -> None:
    body = TEMPLATE_BODY.replace("## Checklist", "## Checks")
    errors = checker.pr_errors(
        "fix(auth): handle expired sessions", "fix/expired", body, []
    )
    assert any("Checklist" in error for error in errors)


def test_issue_branch_needs_closes_link() -> None:
    errors = checker.pr_errors(
        "fix(auth): handle expired sessions", "fix/42-expired", TEMPLATE_BODY, []
    )
    assert any("Closes #42" in error for error in errors)


def run_guard(payload: dict[str, object]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(GUARD)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "command",
    [
        "git add -A",
        "git add .",
        "git commit --amend -m x",
        "git commit --no-verify -m x",
        "git push --force origin feat/x",
        "git push --force-with-lease origin feat/x",
        "git -c core.hooksPath=/dev/null commit -m x",
        "git push origin main",
        "git push origin HEAD:refs/heads/main",
        "git push origin HEAD:main",
        "bash -c 'git push --force origin x'",
        'sh -c "git commit --amend -m x"',
        'powershell -Command "git add -A"',
    ],
)
def test_guard_blocks_forbidden_git_forms(command: str) -> None:
    result = run_guard({"tool_name": "Bash", "tool_input": {"command": command}})
    assert result.returncode == 2, result.stderr


@pytest.mark.parametrize(
    "command", ["git status --short", "git diff", "git add src/x.py"]
)
def test_guard_allows_ordinary_git(command: str) -> None:
    result = run_guard({"tool_name": "Bash", "tool_input": {"command": command}})
    assert result.returncode == 0, result.stderr


def test_guard_blocks_subagent_commit() -> None:
    result = run_guard(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "git commit -m x"},
            "agent_id": "a1",
        }
    )
    assert result.returncode == 2, result.stderr


@pytest.mark.parametrize(
    ("tool", "command"),
    [
        ("Bash", "git add .; git status"),
        ("Bash", "git status\ngit add -A"),
        ("PowerShell", "git add -A"),
        ("PowerShell", "git status; git push --force origin feat/x"),
        ("PowerShell", '& "C:\\Git\\bin\\git.exe" commit --amend -m x'),
    ],
)
def test_guard_blocks_forbidden_git_in_either_shell(tool: str, command: str) -> None:
    result = run_guard({"tool_name": tool, "tool_input": {"command": command}})
    assert result.returncode == 2, result.stderr


def test_guard_ignores_git_commands_written_to_a_file() -> None:
    command = "cat > notes.md <<'EOF'\nNever run git add -A or git push --force.\nEOF"
    result = run_guard({"tool_name": "Bash", "tool_input": {"command": command}})
    assert result.returncode == 0, result.stderr
