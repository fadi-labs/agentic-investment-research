"""HTML to plain text with the standard library (spec 024, research R4).

Scripts, styles, titles and comments are dropped, the end of a block becomes a line break,
white space is collapsed, entities are unescaped and NUL is removed. The text is read as
data: nothing in it is followed or run.
"""

import re
from html.parser import HTMLParser

# Tags that end a line
_BLOCKS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tr",
        "ul",
    }
)
# Tags whose content is not text of the document
_SKIPPED = frozenset({"script", "style", "title"})
_SPACE = re.compile(r"\s+")


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag in _SKIPPED:
            self._skipping += 1
        elif tag in _BLOCKS:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: object) -> None:
        if tag in _BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            self._skipping = max(0, self._skipping - 1)
        elif tag in _BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._parts.append(data)

    def text(self) -> str:
        lines = (
            _SPACE.sub(" ", line).strip() for line in "".join(self._parts).split("\n")
        )
        return "\n".join(line for line in lines if line)


def to_plain_text(body: str) -> str:
    """The plain text of an HTML or text body. A body with no tags comes back with its
    white space collapsed and its lines kept."""
    reader = _Reader()
    reader.feed(body.replace("\x00", ""))
    reader.close()
    return reader.text()
