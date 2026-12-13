"""Writes report files. They hold real portfolio data, so their folder is git-ignored."""

import os
import tempfile
from pathlib import Path


def write_report(folder: Path, name: str, text: str) -> None:
    """Write the file, replacing an earlier one only when the new one is complete.

    Raises `OSError`; no partial file is left behind.
    """
    folder.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=f".{name}.", suffix=".tmp")
    try:
        with open(
            handle, "w", encoding="utf-8", errors="backslashreplace", newline="\n"
        ) as file:
            file.write(text)
        os.replace(temporary, folder / name)
    finally:
        Path(temporary).unlink(missing_ok=True)
