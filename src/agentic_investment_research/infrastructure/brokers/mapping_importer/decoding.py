"""Turn the bytes of an export into text, strictly (research R6)."""

import codecs
from typing import Literal

from agentic_investment_research.domain.broker_export import ExportKind, RowError

Encoding = Literal["auto", "utf-8", "utf-16"]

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


def decode(data: bytes, encoding: Encoding, kind: ExportKind) -> str:
    """Return the text without a byte-order mark, or raise `FileProblem`."""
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
    try:
        return body.decode(codec, errors="strict")
    except UnicodeDecodeError:
        # `from None`: the original error quotes the bytes
        shown = "utf-16" if codec.startswith("utf-16") else codec
        raise FileProblem(RowError(kind, None, None, f"not valid {shown}")) from None
