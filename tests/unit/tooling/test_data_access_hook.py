"""The data-access hook (.claude/rules/data-access.md), run on synthetic tool calls.

The project root is set to a fake folder, so nothing under the real data/ is read. Only
data/ at that root is protected; a data/ folder inside a source package is allowed.
"""

import json
import os
import subprocess
import sys

import pytest

from tests.paths import ROOT

HOOK = ROOT / ".claude/hooks/block_data_access.py"
FAKE_PROJECT = "/work/project"
# A checkout folder has the app's name
APP = "agentic-investment-research"
CHECKOUT = f"/c/work/{APP}"
DATA = "da" + "ta"  # written this way so the folder name is spelled in one place


def run_hook(
    payload: dict[str, object], project: str = FAKE_PROJECT
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": project}
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Read", "tool_input": {"file_path": f"{DATA}/holdings.csv"}},
        {
            "tool_name": "Read",
            "tool_input": {"file_path": f"{FAKE_PROJECT}/{DATA}/x.csv"},
        },
        {
            "tool_name": "Read",
            "tool_input": {"file_path": f"{FAKE_PROJECT}\\{DATA}\\x.csv"},
        },
        {"tool_name": "Read", "tool_input": {"file_path": ".env"}},
        {"tool_name": "Read", "tool_input": {"file_path": ".env.prod.bak"}},
        {"tool_name": "Edit", "tool_input": {"file_path": ".env.local"}},
        {"tool_name": "Glob", "tool_input": {"pattern": "*", "path": DATA}},
        {"tool_name": "Grep", "tool_input": {"pattern": "x", "path": f"./{DATA}/sub"}},
        {"tool_name": "Bash", "tool_input": {"command": f"ls {DATA}/"}},
        {"tool_name": "Bash", "tool_input": {"command": f"ls {DATA}"}},
        {"tool_name": "Bash", "tool_input": {"command": f"cp -r {DATA} /tmp/x"}},
        {
            "tool_name": "Bash",
            "tool_input": {"command": f"python -c \"open('{DATA}/x.csv')\""},
        },
        {"tool_name": "Bash", "tool_input": {"command": "cat .env.prod.bak"}},
        {"tool_name": "Bash", "tool_input": {"command": "psql -h localhost"}},
        {"tool_name": "Bash", "tool_input": {"command": "docker exec -it postgres sh"}},
        {
            "tool_name": "Bash",
            "tool_input": {"command": "docker compose down --volumes"},
        },
        {
            "tool_name": "Bash",
            "tool_input": {"command": "uv run agentic-investment-research health"},
        },
    ],
)
def test_blocks_protected_access(payload: dict[str, object]) -> None:
    result = run_hook(payload)
    assert result.returncode == 2, result.stderr


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Bash", "tool_input": {"command": "uv run pytest -k data"}},
        {"tool_name": "Read", "tool_input": {"file_path": ".env.example"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat .env.example"}},
        {"tool_name": "Read", "tool_input": {"file_path": "src/app/x.py"}},
        {"tool_name": "Read", "tool_input": {"file_path": f"src/app/{DATA}/loader.py"}},
        {"tool_name": "Glob", "tool_input": {"pattern": f"src/**/{DATA}/*.py"}},
        {"tool_name": "Grep", "tool_input": {"pattern": DATA, "path": "src"}},
        {"tool_name": "Bash", "tool_input": {"command": "ls metadata/"}},
        {"tool_name": "Bash", "tool_input": {"command": "docker compose ps"}},
    ],
)
def test_allows_ordinary_access(payload: dict[str, object]) -> None:
    result = run_hook(payload)
    assert result.returncode == 0, result.stderr


def run_in_checkout(command: str, project: str) -> subprocess.CompletedProcess[str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    return run_hook(payload, project)


# The project root as Claude Code may give it, in either spelling
SPELLINGS = [CHECKOUT, f"C:\\work\\{APP}"]


@pytest.mark.parametrize("project", SPELLINGS)
@pytest.mark.parametrize(
    "command", [f"cd {CHECKOUT} && git status", f"git -C {CHECKOUT}/ status"]
)
def test_naming_a_checkout_called_like_the_app_is_allowed(
    command: str, project: str
) -> None:
    result = run_in_checkout(command, project)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("project", SPELLINGS)
@pytest.mark.parametrize(
    "command",
    [
        f"cd {CHECKOUT} && uv run {APP} status",
        f"{CHECKOUT}/.venv/Scripts/{APP} health",
        APP,
    ],
)
def test_running_the_app_in_such_a_checkout_is_blocked(
    command: str, project: str
) -> None:
    result = run_in_checkout(command, project)
    assert result.returncode == 2, result.stderr


def bash(command: str) -> dict[str, object]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def pwsh(command: str) -> dict[str, object]:
    return {"tool_name": "PowerShell", "tool_input": {"command": command}}


PROSE = f"The {DATA} is read from {DATA}/ and .env, never with psql or docker exec."


@pytest.mark.parametrize(
    "payload",
    [
        bash(f"cat > specs/a.md <<'EOF'\n{PROSE}\nEOF"),
        bash(f"mkdir -p specs && cat <<'EOF' > specs/a.md\n{PROSE}\nEOF\ngit status"),
        bash(f"tee -a notes.md <<EOF\n{PROSE}\nEOF"),
        bash(f"git commit -m \"$(cat <<'EOF'\ndocs: x\n\n{PROSE}\nEOF\n)\""),
        bash(f"cat README.md; uv run pytest -k {DATA}"),
        pwsh(f"@'\n{PROSE}\n'@ | Set-Content -Encoding utf8 specs/a.md"),
        pwsh(f"git commit -m @'\n{PROSE}\n'@"),
        pwsh(f"uv run pytest -k {DATA}"),
        pwsh("Get-ChildItem src\\app"),
    ],
)
def test_allows_text_that_is_not_run(payload: dict[str, object]) -> None:
    result = run_hook(payload)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "payload",
    [
        bash(f"bash <<'EOF'\ncat {DATA}/x.csv\nEOF"),
        bash(f"python - <<'EOF'\nopen('{DATA}/x.csv')\nEOF"),
        bash(f"cat <<'EOF' | bash\nls {DATA}\nEOF"),
        bash(f"cat <<EOF > a.txt\n$(cat {DATA}/x.csv)\nEOF"),
        bash(f"cat > {DATA}/x.csv <<'EOF'\n1\nEOF"),
        bash(f"cat > a.txt <<'EOF'\nx\nEOF\nls {DATA}"),
        bash(f"bash -c \"$(cat <<'EOF'\nls {DATA}/\nEOF\n)\""),
        bash(f"cd {DATA} && ls"),
        bash(f"echo {DATA} | xargs ls"),
        pwsh(f"Get-Content .\\{DATA}\\x.csv"),
        pwsh(f"Get-ChildItem {DATA}"),
        pwsh(f"gci -Path:{DATA}"),
        pwsh(f"Remove-Item src,{DATA} -Recurse"),
        pwsh(f"@'\nls {DATA}/\n'@ | Invoke-Expression"),
        pwsh(f"@'\nx\n'@ | Set-Content {DATA}\\x.csv"),
        pwsh("Get-Content .env"),
        pwsh("psql.exe -h localhost"),
        pwsh(f"uv run {APP} health"),
    ],
)
def test_blocks_commands_that_reach_protected_things(
    payload: dict[str, object],
) -> None:
    result = run_hook(payload)
    assert result.returncode == 2, result.stderr
