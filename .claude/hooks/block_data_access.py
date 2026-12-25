"""PreToolUse hook: enforce .claude/rules/data-access.md.

Reads the tool call as JSON on stdin. Exit 2 blocks the call and sends the
message on stderr back to the agent. Exit 0 allows it.

Covers what prefix-based permission rules cannot see: paths in the middle of
a Bash or PowerShell command, and Glob/Grep paths (Glob(path) and Grep rules are not matched
by file permission checks). Only the data/ folder at the project root is
protected; a data/ folder inside a source package is not. Stdlib only, so it
runs with `uv run --no-project`.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shell_text import is_punctuation, program_name, tokenize

# "data/" at the project root: at the start of a token, or after a quote, bracket
# or space. A "/" before it means a nested folder, which is allowed.
ROOT_DATA_RE = re.compile(r"(^|[^A-Za-z0-9_./\-])(\./)?data/")
ENV_NAME_EXAMPLE = ".env.example"
APP_NAME = "agentic-investment-research"
DB_TOOLS = {"psql", "pg_dump", "pg_restore", "pgcli"}
# Commands that read or change files. A bare "data" argument is blocked only
# with one of these, so `pytest -k data` still runs.
FILE_VERBS = {
    "ls",
    "cat",
    "cp",
    "mv",
    "rm",
    "find",
    "grep",
    "rg",
    "head",
    "tail",
    "less",
    "more",
    "du",
    "tree",
    "stat",
    "rsync",
    "tar",
    "zip",
    "unzip",
    "sed",
    "awk",
    "wc",
    "file",
    "sort",
    "cut",
    "diff",
    "cmp",
    "xargs",
    "type",
    "dir",
    "copy",
    "move",
    "del",
    "open",
    "cd",
    "pushd",
    "for",
    "foreach",
    "get-childitem",
    "gci",
    "get-content",
    "gc",
    "get-item",
    "gi",
    "set-location",
    "sl",
    "push-location",
    "copy-item",
    "cpi",
    "move-item",
    "mi",
    "remove-item",
    "ri",
    "rmdir",
    "rd",
    "erase",
    "rename-item",
    "ren",
    "rni",
    "new-item",
    "ni",
    "set-content",
    "add-content",
    "ac",
    "clear-content",
    "out-file",
    "select-string",
    "sls",
    "test-path",
    "resolve-path",
    "import-csv",
    "compress-archive",
    "invoke-item",
    "ii",
    "robocopy",
    "xcopy",
}


def block(message: str) -> None:
    print(f"Blocked by .claude/hooks/block_data_access.py: {message}", file=sys.stderr)
    sys.exit(2)


def normalise(value: str) -> str:
    return value.replace("\\", "/")


def project_root() -> str:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    return normalise(root).rstrip("/")


def relative(value: str) -> str:
    """The path relative to the project root, when it is inside the project."""
    n = normalise(value)
    root = project_root()
    if n.lower().startswith(root.lower() + "/"):
        return n[len(root) + 1 :]
    return n


def drive_form(value: str) -> str:
    """One spelling of a path: `/c/x` (Git Bash) and `C:\\x` both give `c:/x`."""
    n = normalise(value).rstrip("/").lower()
    return re.sub(r"^/([a-z])(?=/|$)", r"\1:", n)


def is_project_root(value: str) -> bool:
    """The repository folder may have the app's name; naming it does not run the app."""
    return "/" in normalise(value) and drive_form(value) == drive_form(project_root())


def is_env_file(value: str) -> bool:
    name = os.path.basename(relative(value))
    if name == ENV_NAME_EXAMPLE:
        return False
    return name == ".env" or name.startswith(".env.")


def check_path(value: str) -> None:
    rel = relative(value)
    if ROOT_DATA_RE.search(rel) or rel.rstrip("/") in ("data", "./data"):
        block(f"'{value}' is under data/, which agents must never touch.")
    if is_env_file(value):
        block(f"'{value}' is a .env file. Only .env.example may be read.")


def commands_in(tokens: list[str]) -> list[list[str]]:
    """The separate commands in a line. A pipeline counts as one command."""
    commands: list[list[str]] = [[]]
    for token in tokens:
        pipe = "|" in token and "||" not in token
        if is_punctuation(token) and set(token) & set(";&|\n") and not pipe:
            commands.append([])
        else:
            commands[-1].append(token)
    return commands


def touches_bare_data(tokens: list[str]) -> bool:
    """A file verb and the bare folder name in the same command."""
    words = [re.sub(r"^-\w+:", "", t) for t in tokens]
    bare = any(relative(w).rstrip("/").lower() in ("data", "./data") for w in words)
    return bare and any(program_name(t) in FILE_VERBS for t in tokens)


def check_command(command: str, powershell: bool) -> None:
    tokens = tokenize(command, powershell)
    if powershell:
        # "a,b" is a list of two paths.
        tokens = [part for token in tokens for part in token.split(",") if part]
    rel_tokens = [relative(token) for token in tokens]
    basenames = {program_name(t) for t in rel_tokens}

    for token, rel in zip(tokens, rel_tokens, strict=True):
        if ROOT_DATA_RE.search(rel):
            block(f"command touches data/: {token!r}.")
        if is_env_file(token):
            block(f"command reads a .env file: {token!r}.")

    if any(touches_bare_data(part) for part in commands_in(tokens)):
        block("command lists, searches or changes the data directory.")

    if basenames & DB_TOOLS:
        block("database clients are not allowed for agents.")
    if "docker" in basenames:
        if "exec" in tokens:
            block("docker exec is not allowed for agents.")
        if "compose" in tokens and "down" in tokens and "--volumes" in tokens:
            block("removing the database volume is not allowed.")
        if "volume" in tokens and "rm" in tokens:
            block("removing docker volumes is not allowed.")
        if "compose" in tokens and "up" in tokens:
            block("running the Compose stack is not allowed for agents.")
    if any(
        program_name(rel) == APP_NAME and not is_project_root(token)
        for token, rel in zip(tokens, rel_tokens, strict=True)
    ):
        block("running the app is not allowed for agents.")


def main() -> None:
    payload = json.load(sys.stdin)
    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}

    if tool in ("Bash", "PowerShell"):
        check_command(str(tool_input.get("command", "")), tool == "PowerShell")
    elif tool in ("Read", "Edit", "Write", "NotebookEdit"):
        for key in ("file_path", "notebook_path"):
            if tool_input.get(key):
                check_path(str(tool_input[key]))
    elif tool in ("Glob", "Grep"):
        for key in ("path", "pattern"):
            # Grep's pattern is a regex over file contents, not a path.
            if key == "pattern" and tool == "Grep":
                continue
            if tool_input.get(key):
                check_path(str(tool_input[key]))
    sys.exit(0)


if __name__ == "__main__":
    main()
