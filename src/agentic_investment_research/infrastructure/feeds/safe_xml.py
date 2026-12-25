"""Reading a feed as data: no document type, no entity, no instruction (spec 025, R2).

A feed needs no document type, so any text that has one (or an entity declaration) is
refused before the parser exists. Without a document type there is no entity to declare:
no external entity and no expansion to limit. The standard library parses the rest, and
a processing instruction or an entity that is not built in is also refused. Nothing here
makes a request or reads a file, and no error holds a part of the document.
"""

import re
import xml.etree.ElementTree as ET

from agentic_investment_research.domain.market.market_data import Reason

# Case-insensitive: XML names are case-sensitive, but a lenient reader must not be
# given the chance
_DECLARATION = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)


class InvalidFeed(Exception):
    """The document cannot be read as a feed. The message holds none of its content."""

    reason = Reason.INVALID_RESPONSE

    def __init__(self, message: str) -> None:
        super().__init__(message)


class _Builder(ET.TreeBuilder):
    def pi(self, target: str, data: str | None = None) -> ET.Element:
        raise InvalidFeed("a processing instruction is not accepted")


def parse(text: str) -> ET.Element:
    """The root element of the feed, or `InvalidFeed`."""
    if _DECLARATION.search(text):
        raise InvalidFeed("a document type or entity declaration is not accepted")
    try:
        parser = ET.XMLParser(target=_Builder())
        parser.feed(text)
        root = parser.close()
    except InvalidFeed:
        raise
    except (ET.ParseError, ValueError, RecursionError):
        # Not `from`: the library's message can hold a part of the document
        raise InvalidFeed("the document is not well-formed") from None
    if not isinstance(root, ET.Element):
        raise InvalidFeed("the document has no root")
    return root
