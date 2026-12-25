"""PreToolUse hook for Bash and PowerShell: the git rules in .claude/rules/git-policy.md.

Blocks what the rule forbids outright: amending, skipping hooks, force pushes, committing
or pushing on main, staging with -A or ".", changing the hooks path, and any commit,
push or branch switch by a sub-agent. Commit and push requests from the user are not
blocked here; the ask rules in .claude/settings.json prompt for those.

A command passed to a shell (bash -c, sh -c, powershell -Command, cmd /c) is checked
too. Exit 2 blocks the call and sends the reason back to the agent. Stdlib only.
"""

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shell_text import is_punctuation, program_name, tokenize

FORCE_FLAGS = {"--force", "-f", "--force-with-lease"}
SUBAGENT_FORBIDDEN = {"commit", "push", "checkout", "switch"}
MAIN_REFS = {"main", "refs/heads/main"}
# A shell and the flag that gives it a command string to run.
SHELL_FLAGS = {
    "sh": {"-c"},
    "bash": {"-c"},
    "zsh": {"-c"},
    "dash": {"-c"},
    "powershell": {"-Command", "-c"},
    "pwsh": {"-Command", "-c"},
    "cmd": {"/c", "/C"},
}


def block(message: str) -> None:
    print(f"Blocked by .claude/hooks/block_git_policy.py: {message}", file=sys.stderr)
    sys.exit(2)


def current_branch() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def git_commands(tokens: list[str]) -> list[tuple[str, list[str]]]:
    """Each git command in the line as (subcommand, arguments)."""
    commands: list[tuple[str, list[str]]] = []
    for index, token in enumerate(tokens):
        if program_name(token) != "git":
            continue
        rest: list[str] = []
        for follower in tokens[index + 1 :]:
            if is_punctuation(follower) and not set(follower) & set("<>"):
                break
            rest.append(follower)
        # Skip global options: "-C <path>" and "-c <name=value>" take a value.
        position = 0
        while position < len(rest) and rest[position].startswith("-"):
            position += 2 if rest[position] in ("-C", "-c") else 1
        if position < len(rest):
            commands.append((rest[position], rest[position + 1 :]))
    return commands


def shell_commands(tokens: list[str]) -> list[str]:
    """The command strings handed to a shell, such as the text after bash -c."""
    found: list[str] = []
    for index, token in enumerate(tokens[:-2]):
        name = program_name(token)
        if name in SHELL_FLAGS and tokens[index + 1] in SHELL_FLAGS[name]:
            found.append(tokens[index + 2])
    return found


def check_command(command: str, subagent: bool, powershell: bool) -> None:
    tokens = tokenize(command, powershell)

    if any("core.hooksPath" in token for token in tokens):
        block("do not change the git hooks path; the hooks enforce git-policy.md.")

    for inner in shell_commands(tokens):
        shell = "powershell" in command.lower() or "pwsh" in command.lower()
        check_command(inner, subagent, shell)

    for subcommand, args in git_commands(tokens):
        if subagent and subcommand in SUBAGENT_FORBIDDEN:
            block("sub-agents never commit, push or switch branches (git-policy.md).")
        if subcommand == "commit":
            if "--amend" in args:
                block("do not amend commits without the user's explicit request.")
            if "--no-verify" in args or "-n" in args:
                block("never skip hooks with --no-verify.")
            if current_branch() == "main":
                block("never commit on main; create a conforming branch first.")
        elif subcommand == "add":
            if any(arg in ("-A", "--all", ".", "*") for arg in args):
                block("stage files by name, never with git add -A or git add '.'.")
        elif subcommand == "push":
            if any(
                arg in FORCE_FLAGS or arg.startswith("--force-with-lease=")
                for arg in args
            ):
                block("force pushes need the user's explicit request.")
            if "--no-verify" in args:
                block("never skip hooks with --no-verify.")
            # The destination is the part after the last ":" in a refspec such as
            # HEAD:refs/heads/main, or the whole argument when there is no ":".
            pushes_main = any(arg.split(":")[-1] in MAIN_REFS for arg in args)
            if current_branch() == "main" or pushes_main:
                block("never push main; push a feature branch and open a pull request.")


def main() -> None:
    payload = json.load(sys.stdin)
    tool = payload.get("tool_name")
    if tool not in ("Bash", "PowerShell"):
        sys.exit(0)
    command = str((payload.get("tool_input") or {}).get("command", ""))
    # The field names for a sub-agent's call are not verified yet; see the notes.
    subagent = bool(payload.get("agent_id") or payload.get("agent_type"))
    check_command(command, subagent, tool == "PowerShell")
    sys.exit(0)


if __name__ == "__main__":
    main()
