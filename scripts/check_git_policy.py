"""Checks the commit, branch and pull request rules in .claude/rules/git-policy.md.

The commit-msg and pre-push git hooks in .githooks/ and the git-policy CI job all call
this file, so the rules live in one place. Stdlib only.

    commit-msg FILE --branch NAME      one commit message, read from FILE
    branch NAME                        a branch name
    pr --title T --head REF --body-file F --base SHA --head-sha SHA
                                       a pull request and the commits in it

Prints each failure to stderr and exits 1. Exits 0 when every check passes.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

TYPES = ("feat", "fix", "chore", "docs", "refactor", "test", "ci", "perf", "build")
TYPE_PATTERN = "|".join(TYPES)
SUBJECT_RE = re.compile(rf"^({TYPE_PATTERN})(\([a-z0-9][a-z0-9_./-]*\))?!?: ([a-z].*)$")
# GitHub appends "(#54)" to squash commits on main, so this check runs on the PR title
# and the commits in a PR, never on main itself.
NUMBER_RE = re.compile(r"#\d+|\b(spec|phase|slice|fr|issue)[- ]?\d+\b", re.IGNORECASE)
AUTO_SUBJECT_PREFIXES = ("Merge ", "Revert ", "fixup! ", "squash! ")
MAX_SUBJECT = 72
BRANCH_RE = re.compile(rf"^({TYPE_PATTERN})/(.+)$")
SPEC_NAME_RE = re.compile(r"^spec-(\d{3})-[a-z0-9][a-z0-9-]*$")
PLAIN_NAME_RE = re.compile(r"^(\d+-)?[a-z0-9][a-z0-9-]*$")
SPEC_FOOTER_RE = re.compile(r"^Spec: (\d{3})-[a-z0-9][a-z0-9-]*$", re.MULTILINE)
REFS_FOOTER_RE = re.compile(r"^Refs: FR-\d+", re.MULTILINE)
ISSUE_BRANCH_RE = re.compile(rf"^({TYPE_PATTERN})/(\d+)-")
TEMPLATE_HEADINGS = (
    "## Description",
    "## Type of Change",
    "## Testing",
    "## Checklist",
    "## AI Review Notes",
)
RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"


def subject_errors(subject: str) -> list[str]:
    """Rules for a commit subject or a PR title."""
    if subject.startswith(AUTO_SUBJECT_PREFIXES):
        return []
    errors: list[str] = []
    if len(subject) > MAX_SUBJECT:
        errors.append(
            f"subject is {len(subject)} characters; the limit is {MAX_SUBJECT}"
        )
    match = SUBJECT_RE.match(subject)
    if match is None:
        errors.append(
            "subject must be '<type>[(scope)]: <description>' with type one of "
            f"{', '.join(TYPES)} and a lowercase description"
        )
        return errors
    description = match.group(3)
    if description.endswith("."):
        errors.append("subject must not end with a full stop")
    if NUMBER_RE.search(subject):
        errors.append("subject must not contain spec, phase, slice or issue numbers")
    if re.match(r"(this commit|i |we |now |currently )", description):
        errors.append(
            "description must not start with 'this commit', 'I', 'we', 'now' or 'currently'"
        )
    return errors


def branch_errors(name: str) -> list[str]:
    """Rules for a branch name. A detached HEAD (during a rebase, say) is not checked."""
    if name in ("HEAD", ""):
        return []
    if name == "main":
        return ["main is not a branch to commit on or push; use a feature branch"]
    match = BRANCH_RE.match(name)
    if match is None:
        return [
            f"branch '{name}' must be '<type>/<name>', type one of {', '.join(TYPES)}"
        ]
    rest = match.group(2)
    if rest.startswith("spec-"):
        if SPEC_NAME_RE.match(rest) is None:
            return [f"branch '{name}' must be '<type>/spec-<nnn>-<name>' in lowercase"]
    elif PLAIN_NAME_RE.match(rest) is None:
        return [
            f"branch '{name}' must be '<type>/<name>' or '<type>/<issue>-<name>' in lowercase"
        ]
    return []


def spec_footer_errors(message: str, branch: str) -> list[str]:
    """Slice branches need the Spec and Refs footers on every commit."""
    match = BRANCH_RE.match(branch)
    if match is None:
        return []
    spec = SPEC_NAME_RE.match(match.group(2))
    if spec is None:
        return []
    errors: list[str] = []
    footer = SPEC_FOOTER_RE.search(message)
    if footer is None:
        errors.append("slice commit needs a 'Spec: <nnn>-<name>' footer")
    elif footer.group(1) != spec.group(1):
        errors.append(
            f"'Spec:' footer must start with the branch number {spec.group(1)}"
        )
    if REFS_FOOTER_RE.search(message) is None:
        errors.append("slice commit needs a 'Refs: FR-<nnn>' footer")
    return errors


def commit_errors(message: str, branch: str) -> list[str]:
    """Rules for one commit message, made on the given branch."""
    # Git's template comments (lines starting with '#') are not part of the message.
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    subject = lines[0] if lines else ""
    if not subject.strip():
        return ["commit message is empty"]
    if subject.startswith(AUTO_SUBJECT_PREFIXES):
        return []
    errors = subject_errors(subject) + branch_errors(branch)
    errors += spec_footer_errors(message, branch)
    if re.search(r"as requested by", message, re.IGNORECASE):
        errors.append(
            "message must not say 'as requested by'; use a Co-authored-by trailer"
        )
    return errors


def pr_errors(
    title: str, head: str, body: str, commits: Sequence[tuple[str, str]]
) -> list[str]:
    """Rules for a pull request: its title, branch, commits and description."""
    errors = [f"PR title: {error}" for error in subject_errors(title)]
    errors += [f"branch: {error}" for error in branch_errors(head)]
    for subject, message in commits:
        problems = subject_errors(subject) + spec_footer_errors(message, head)
        errors += [f"commit '{subject}': {problem}" for problem in problems]
    missing = [heading for heading in TEMPLATE_HEADINGS if heading not in body]
    if missing:
        errors.append(
            "description must keep the template headings: " + ", ".join(missing)
        )
    issue = ISSUE_BRANCH_RE.match(head)
    if issue is not None:
        number = issue.group(2)
        if re.search(rf"\bCloses #{number}\b", body) is None:
            errors.append(
                f"branch names issue #{number}, so the description needs 'Closes #{number}'"
            )
    return errors


def commits_between(base: str, head: str) -> list[tuple[str, str]]:
    """(subject, full message) for each commit in base..head, oldest first in git's order."""
    output = subprocess.run(
        ["git", "log", f"{base}..{head}", f"--format=%H{FIELD_SEP}%B{RECORD_SEP}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    commits: list[tuple[str, str]] = []
    for record in output.split(RECORD_SEP):
        _, _, message = record.strip("\n").partition(FIELD_SEP)
        message = message.strip("\n")
        if message:
            commits.append((message.splitlines()[0], message))
    return commits


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    commit = subparsers.add_parser("commit-msg")
    commit.add_argument("file")
    commit.add_argument("--branch", required=True)
    branch = subparsers.add_parser("branch")
    branch.add_argument("name")
    pr = subparsers.add_parser("pr")
    for option in ("--title", "--head", "--body-file", "--base", "--head-sha"):
        pr.add_argument(option, required=True)
    args = parser.parse_args(argv)

    if args.command == "commit-msg":
        errors = commit_errors(Path(args.file).read_text(encoding="utf-8"), args.branch)
    elif args.command == "branch":
        errors = branch_errors(args.name)
    else:
        body = Path(args.body_file).read_text(encoding="utf-8")
        errors = pr_errors(
            args.title, args.head, body, commits_between(args.base, args.head_sha)
        )
    for error in errors:
        print(f"git-policy: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
