"""Writing to the terminal."""

import sys
from collections.abc import Sequence


def say(text: str = "", end: str = "\n") -> None:
    """Print, escaping what the terminal cannot show."""
    encoding = sys.stdout.encoding or "utf-8"
    shown = text.encode(encoding, "backslashreplace").decode(encoding)
    print(shown, end=end, flush=not end)


def aligned(cells: Sequence[Sequence[str]], notes: Sequence[str]) -> list[str]:
    """Rows of columns, each padded to the widest, and then their note."""
    widths = [max(len(row[n]) for row in cells) for n in range(len(cells[0]) - 1)]
    lines = []
    for row, note in zip(cells, notes, strict=True):
        padded = [cell.ljust(width) for cell, width in zip(row, widths, strict=False)]
        line = "  ".join([*padded, row[-1]])
        lines.append(f"    {line}{'  ' + note if note else ''}")
    return lines
