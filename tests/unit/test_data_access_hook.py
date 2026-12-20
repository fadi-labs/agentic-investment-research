"""The data-access hook (.claude/rules/data-access.md), run on synthetic tool calls.

The project root is set to a fake folder, so nothing under the real data/ is read. Only
data/ at that root is protected; a data/ folder inside a source package is allowed.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HOOK = ROOT / ".claude/hooks/block_data_access.py"
FAKE_PROJECT = "/work/project"
DATA = "da" + "ta"  # written this way so the folder name is spelled in one place


def run_hook(payload: dict[str, object]) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": FAKE_PROJECT}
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
