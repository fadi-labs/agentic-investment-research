"""Turn the bytes of an export into text, strictly (research R6)."""

import codecs
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from agentic_investment_research.domain.portfolio.broker_export import (
    ExportKind,
    RowError,
)

Encoding = Literal["auto", "utf-8", "utf-16"]

_BYTE_LINE_END = re.compile(rb"\r\n|\r|\n")

# Longest first is not needed: no mark here starts another
_MARKS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


class FileProblem(Exception):
    """The whole file cannot be read. The error holds no content of the file."""

    def __init__(self, error: RowError) -> None:
        super().__init__(str(error))
        self.error = error


def _mark(data: bytes) -> tuple[bytes, str] | None:
    return next(((m, c) for m, c in _MARKS if data.startswith(m)), None)


@dataclass(frozen=True)
class Decoded:
    """The text of a file, and the lines that held bytes which are not text.

    On those lines each bad byte is replaced, so that the lines around them keep
    their place; a parser must not read them.
    """

    text: str
    bad_lines: frozenset[int]  # counting every line of the file from 1
    shown: str  # the encoding, as errors name it


def decode(
    data: bytes, encoding: Encoding, kind: ExportKind, header_row: int = 1
) -> str:
    """Return the text without a byte-order mark, or raise `FileProblem`.

    Any bad byte fails: one after the header row names its row.
    """
    decoded = decode_rows(data, encoding, kind, header_row)
    if decoded.bad_lines:
        first = min(decoded.bad_lines)
        raise FileProblem(RowError(kind, first, None, f"not valid {decoded.shown}"))
    return decoded.text


def decode_rows(
    data: bytes, encoding: Encoding, kind: ExportKind, header_row: int = 1
) -> Decoded:
    """Return the text without a byte-order mark, marking each line after the header
    row that holds bad bytes. A bad byte in or before the header row raises
    `FileProblem`, as the file cannot be read.

    Each line is decoded on its own, so that a bad byte spoils only its line: in
    UTF-16 a stray single byte shifts what follows, and the next line end is found
    again past it.
    """
    mark = _mark(data)
    if encoding == "auto":
        codec = mark[1] if mark else "utf-8"
    elif encoding == "utf-8":
        codec = "utf-8"
        if mark and mark[1] != codec:
            mark = None  # not a mark in UTF-8, so decoding fails
    else:
        # Without a mark, Python guesses the byte order and can give wrong text
        if mark is None or mark[1] == "utf-8":
            raise FileProblem(
                RowError(kind, None, None, "utf-16 needs a byte-order mark")
            )
        codec = mark[1]
    body = data[len(mark[0]) :] if mark else data
    shown = "utf-16" if codec.startswith("utf-16") else codec
    try:
        return Decoded(body.decode(codec, errors="strict"), frozenset(), shown)
    except UnicodeDecodeError:
        pass  # read line by line below; the error quotes the bytes, so it is dropped
    pieces: list[str] = []
    bad: set[int] = set()
    lines = _utf8_lines(body) if codec == "utf-8" else _utf16_lines(body, codec)
    for number, (content, end) in enumerate(lines, start=1):
        if _valid(content, codec):
            text = content.decode(codec)
        elif number <= header_row:
            raise FileProblem(RowError(kind, None, None, f"not valid {shown}"))
        else:
            bad.add(number)
            text = content.decode(codec, errors="replace")
        pieces.append(text + end.decode(codec))
    return Decoded("".join(pieces), frozenset(bad), shown)


def _valid(content: bytes, codec: str) -> bool:
    try:
        content.decode(codec, errors="strict")
    except UnicodeDecodeError:
        return False
    return True


def _utf8_lines(body: bytes) -> Iterator[tuple[bytes, bytes]]:
    """Each line and its end. A bad byte in UTF-8 is never a line end."""
    start = 0
    for end in _BYTE_LINE_END.finditer(body):
        yield body[start : end.start()], end.group()
        start = end.end()
    if start < len(body):
        yield body[start:], b""


def _utf16_lines(body: bytes, codec: str) -> Iterator[tuple[bytes, bytes]]:
    """Each line and its end, by two-byte units from the line's start.

    A line that is not valid may hold a stray byte, after which the units are
    shifted: its end is then the first line end one byte off.
    """
    cr, lf = ("\r".encode(codec), "\n".encode(codec))
    size = len(body)
    start = 0
    while start < size:
        end = _unit_index(body, start, size, (cr, lf), step_from=start)
        if not _valid(body[start:end], codec):
            shifted = _unit_index(body, start + 1, end, (cr, lf), step_from=start + 1)
            end = min(end, shifted)
        if end + 2 > size:
            yield body[start:], b""
            return
        unit = body[end : end + 2]
        if unit == cr and body[end + 2 : end + 4] == lf:
            unit = cr + lf
        yield body[start:end], unit
        start = end + len(unit)


def _unit_index(
    body: bytes, start: int, stop: int, units: tuple[bytes, ...], step_from: int
) -> int:
    """Where the first of `units` is, at an even distance from `step_from`, between
    `start` and `stop`; `stop` when there is none."""
    for index in range(start, stop - 1, 2):
        if body[index : index + 2] in units:
            return index
    return stop


def decode_start(data: bytes, encoding: Encoding) -> tuple[str, bool] | None:
    """Decode the start of a file as `decode` would, as far as it is valid text.

    Return the text and whether it reaches the end of `data`: a character cut off at
    the end is left out, and the text stops before the first invalid byte. None when
    the encoding cannot apply, such as UTF-16 without a byte-order mark.
    """
    mark = _mark(data)
    if encoding == "auto":
        codec = mark[1] if mark else "utf-8"
    elif encoding == "utf-8":
        codec = "utf-8"
        if mark and mark[1] != codec:
            mark = None
    else:
        if mark is None or mark[1] == "utf-8":
            return None
        codec = mark[1]
    body = data[len(mark[0]) :] if mark else data
    decoder = codecs.getincrementaldecoder(codec)(errors="strict")
    try:
        return str(decoder.decode(body, final=False)), True
    except UnicodeDecodeError as error:
        start = error.start
    # Only what comes before is read, so that a bad byte in a later row, which the
    # parser reports with its row number, does not hide the header row
    return str(codecs.getincrementaldecoder(codec)().decode(body[:start])), False
