"""Retrieved text as marked, escaped documents (spec 026, research R3).

A filing, an announcement or a news item is untrusted evidence, never an instruction
(FR-047). It reaches a model only inside one marker, and every `<`, `>` and `&` of the
text and of the attributes is escaped, so nothing inside can look like the marker or end
its document early. The format lives in this one module: if the platform's document
attack detection expects another delimiter, only `wrap_document` and its test change.

Plain Python, standard library only. No setting is read here; the callers cut the text
to its size limit before they pass it in.
"""

import html
import unicodedata
from dataclasses import dataclass

MARKER = "untrusted_document"  # not a setting: the name of the marker element

# Controls that stay in a text: a line break and a tab
_KEPT_CONTROLS = ("\n", "\t")
# `Cc` controls (also the C1 range) and `Cs`, the surrogates that invalid encoding leaves
_REMOVED = ("Cc", "Cs")


def _without_controls(text: str, keep: tuple[str, ...] = ()) -> str:
    return "".join(
        char
        for char in text
        if char in keep or unicodedata.category(char) not in _REMOVED
    )


def escape_text(text: str) -> str:
    """The text with `&`, `<` and `>` escaped and control characters removed, except
    newline and tab. Escaping an escaped text escapes it again, so no text is ever read
    back as markup."""
    return html.escape(_without_controls(text, keep=_KEPT_CONTROLS), quote=False)


def _attribute(value: str) -> str:
    """One line, with control characters removed, escaped, and with its quotes escaped
    too."""
    one_line = " ".join(value.split())  # every kind of white space becomes one space
    return html.escape(_without_controls(one_line), quote=True)


@dataclass(frozen=True)
class DocumentMeta:
    """What a document says about itself. Absent values are left out of the marker."""

    kind: str
    source_ref: str
    title: str
    published_at: str | None = None
    language: str | None = None
    filing_type: str | None = None


def wrap_document(meta: DocumentMeta, text: str) -> str:
    """The document: one opening marker with its attributes, the escaped text, and one
    closing marker. Text that holds the marker, tags, entities or control characters
    cannot end it, because none of `<`, `>` or `&` is left unescaped."""
    attributes = [
        ("kind", meta.kind),
        ("source_ref", meta.source_ref),
        ("published_at", meta.published_at),
        ("language", meta.language),
        ("filing_type", meta.filing_type),
        ("title", meta.title),
    ]
    opening = " ".join(
        f'{name}="{_attribute(value)}"'
        for name, value in attributes
        if value is not None
    )
    return f"<{MARKER} {opening}>\n{escape_text(text)}\n</{MARKER}>"
