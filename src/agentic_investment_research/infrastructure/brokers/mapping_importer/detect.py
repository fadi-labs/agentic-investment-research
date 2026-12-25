"""Recognise an export from its header row, reading nothing past it (research R3).

A file is recognised when exactly one enabled mapping's kind has its header signature
in the file's header row, read with that kind's encoding, separator and header row.
Names are compared after trimming spaces; quoting is read as the parser reads it.
"""

import csv
import re
from collections.abc import Sequence

from agentic_investment_research.application.settings.broker_mapping import (
    HoldingsMapping,
    TransactionsMapping,
)
from agentic_investment_research.application.settings.settings import LoadedMapping
from agentic_investment_research.domain.portfolio.broker_export import ExportKind
from agentic_investment_research.infrastructure.brokers.mapping_importer.decoding import (
    decode_start,
)

PREFIX_SIZE = 64 * 1024  # not a setting: enough for any header row
_LINE_END = re.compile(r"\r\n|\r|\n")


def detect(
    prefix: bytes, mappings: Sequence[LoadedMapping]
) -> tuple[str, ExportKind] | None:
    """The broker and kind of the one matching mapping, or None.

    Only the first `PREFIX_SIZE` bytes are looked at. A header row that does not end
    within them is not read, unless they are the whole file.
    """
    start = prefix[:PREFIX_SIZE]
    whole = len(prefix) < PREFIX_SIZE
    found = [
        (loaded.broker, kind)
        for loaded in mappings
        for kind in ExportKind
        if (section := loaded.mapping.section(kind)) is not None
        and _matches(start, whole, section)
    ]
    return found[0] if len(found) == 1 else None


def _matches(
    start: bytes, whole: bool, section: HoldingsMapping | TransactionsMapping
) -> bool:
    decoded = decode_start(start, section.encoding)
    if decoded is None:
        return False
    text, valid = decoded
    lines = _LINE_END.split(text)
    if not (whole and valid):
        lines = lines[:-1]  # it may be cut off, by the prefix or a bad byte
    if len(lines) < section.header_row:
        return False
    try:
        cells = next(
            csv.reader(
                [lines[section.header_row - 1]],
                delimiter=section.separator,
                quotechar='"',
                doublequote=True,
                strict=True,
            ),
            [],
        )
    except csv.Error:
        return False
    names = {cell.strip() for cell in cells}
    return set(section.detect.headers) <= names
