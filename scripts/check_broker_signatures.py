"""Find broker header signatures outside the synthetic fixtures (threat T5).

A file contains a signature when one of its lines, split by that kind's separator, has
every header of the signature as a field, after trimming spaces and double quotes. The
mappings come from config/brokers/ and config/local/brokers/, enabled or not, or from
the folders given with --mappings. Run from the repository root:

    uv run python scripts/check_broker_signatures.py [--staged] [--mappings FOLDER ...]

Exit codes: 0 no hit, 1 a hit, 2 a mapping or git cannot be used. Nothing from a
file's content is printed. It needs no settings, so it works when they are invalid.
"""

import argparse
import codecs
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from agentic_investment_research.infrastructure.settings.yaml_values import (
    YamlError,
    parse_yaml,
)

FOLDERS = ("config/brokers", "config/local/brokers")
SYNTHETIC = "tests/fixtures/synthetic/"
KINDS = ("holdings", "transactions")
HINT = (
    "Real broker exports must not be committed. Synthetic samples belong in "
    "tests/fixtures/synthetic/."
)
_MARKS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
_TRIMMED = ' \t"'


@dataclass(frozen=True)
class Signature:
    broker: str
    kind: str
    separator: str
    headers: frozenset[str]


class Stop(Exception):
    """The check cannot run. The message names a file or command, no content."""


def read_mapping(path: Path, shown: str) -> list[Signature]:
    """Return the signatures of one mapping file, or raise `Stop`."""

    def stop(reason: str) -> Stop:
        return Stop(f"{shown}: cannot be read as a mapping: {reason}")

    try:
        values = parse_yaml(path.read_text(encoding="utf-8-sig"))
    except YamlError as error:
        raise stop(str(error)) from None
    except (OSError, UnicodeDecodeError):
        raise stop("cannot be read as UTF-8 text") from None
    if not isinstance(values, dict):
        raise stop("must be a map")
    signatures = []
    for kind in KINDS:
        section = values.get(kind)
        if section is None:
            continue
        detect = section.get("detect") if isinstance(section, dict) else None
        headers = detect.get("headers") if isinstance(detect, dict) else None
        if not (
            isinstance(headers, list)
            and len(headers) >= 2
            and all(isinstance(h, str) and h for h in headers)
        ):
            raise stop(
                f"{kind}.detect.headers: must be a list of at least two header names"
            )
        separator = section.get("separator")
        if not (isinstance(separator, str) and len(separator) == 1):
            raise stop(f"{kind}.separator: must be one character")
        signatures.append(Signature(path.stem, kind, separator, frozenset(headers)))
    if not signatures:
        raise stop("must describe holdings or transactions")
    return signatures


def mapping_files(folders: list[str]) -> list[str]:
    """The mapping files in the folders that exist, relative to the repository."""
    found = []
    for folder in folders:
        path = Path(folder)
        if path.is_dir():
            found += sorted(
                f"{folder.rstrip('/')}/{file.name}"
                for file in path.iterdir()
                if file.suffix == ".yaml" and file.is_file()
            )
    return found


def git(*arguments: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", *arguments], capture_output=True, check=False, timeout=600
        )
    except (OSError, subprocess.TimeoutExpired):
        raise Stop(f"git {arguments[0]} could not be run") from None
    if result.returncode != 0:
        raise Stop(f"git {arguments[0]} failed with exit code {result.returncode}")
    return result.stdout


def names(listed: bytes) -> list[str]:
    return [
        name.decode("utf-8", "surrogateescape") for name in listed.split(b"\0") if name
    ]


def decoded(data: bytes) -> str:
    """Read a file with a byte-order mark in its encoding, any other as UTF-8."""
    for mark, encoding in _MARKS:
        if data.startswith(mark):
            return data[len(mark) :].decode(encoding, errors="replace")
    return data.decode("utf-8", errors="replace")


def hits(text: str, signatures: list[Signature]) -> list[Signature]:
    found = []
    for signature in signatures:
        for line in text.splitlines():
            fields = {
                field.strip(_TRIMMED) for field in line.split(signature.separator)
            }
            if signature.headers <= fields:
                found.append(signature)
                break
    return found


def check(staged: bool, folders: list[str]) -> int:
    mappings = mapping_files(folders)
    signatures = [s for path in mappings for s in read_mapping(Path(path), path)]
    if staged:
        changed = git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")
        files = names(changed)
    else:
        files = names(git("ls-files", "-z"))
    lines = []
    for name in files:
        if name.startswith(SYNTHETIC) or name in mappings:
            continue
        if staged:
            # The staged content, so that a later change to the file cannot hide it
            data = git("show", f":{name}")
        else:
            path = Path(name)
            if not path.is_file():
                continue  # removed from the working tree, or a submodule
            try:
                data = path.read_bytes()
            except OSError:
                raise Stop(f"{name}: cannot be read") from None
        for signature in hits(decoded(data), signatures):
            lines.append(
                f"{name}: contains the header of a {signature.broker} "
                f"{signature.kind} export"
            )
    if not lines:
        return 0
    print("\n".join([*lines, HINT]))
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--staged",
        action="store_true",
        help="check the staged content of changed files",
    )
    parser.add_argument(
        "--mappings",
        nargs="+",
        metavar="FOLDER",
        help="use the mappings in these folders instead of the default ones",
    )
    arguments = parser.parse_args()
    try:
        return check(arguments.staged, arguments.mappings or list(FOLDERS))
    except Stop as stop:
        print(stop, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
