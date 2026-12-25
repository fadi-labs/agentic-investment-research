"""The input of the critic: a research result and the evidence it cites (spec 029, R6).

The evidence is what the research agent's tools returned in the run, cut to the items
that a claim or a key metric cites. An item is isolated by its source reference; a reference
that no payload lets be isolated adds nothing. Every slice
keeps the shape of a tool result and passes the allowlist, narrowed as the tools are, so a
field that is not allowed fails the build and is never dropped. Document text keeps its
marker and is escaped; the strings of the result, which a model wrote, are escaped too.
No trigger value, position or portfolio field is in the input.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from agentic_investment_research.domain.allowlist import (
    Narrowing,
    allowed_for,
    enforce,
)
from agentic_investment_research.domain.documents import (
    MARKER,
    DocumentMeta,
    escape_text,
    wrap_document,
)

_TRIGGER_PREFIX = "trigger:"  # not a setting: the reference of the trigger's own values
# not a setting: the fields of a node that are not values of the evidence
_NOT_VALUES = frozenset(
    {
        "source_ref",
        "as_of",
        "published_at",
        "freshness",
        "age_days",
        "text",
        "title",
        "text_reason",
        "published_reason",
    }
)

type Json = Mapping[str, Any]
type Path = tuple[str | int, ...]


def escaped_result(value: Any) -> Any:
    """The result with every string escaped, so no text can look like a marker."""
    if isinstance(value, str):
        return escape_text(value)
    if isinstance(value, Mapping):
        return {key: escaped_result(each) for key, each in value.items()}
    if isinstance(value, list | tuple):
        return [escaped_result(each) for each in value]
    return value


def cited_references(result: Json) -> tuple[str, ...]:
    """The references that a claim or a key metric cites, in order, once each."""
    found: list[str] = []
    for section in ("claims", "key_metrics"):
        entries = result.get(section)
        for entry in entries if isinstance(entries, list) else []:
            ref = entry.get("source_ref") if isinstance(entry, Mapping) else None
            if isinstance(ref, str) and not ref.startswith(_TRIGGER_PREFIX):
                found.append(ref)
    return tuple(dict.fromkeys(found))


def _nodes(node: Any, path: Path) -> list[tuple[Path, Json]]:
    """Every mapping of `data` that has a source reference, with its path."""
    found: list[tuple[Path, Json]] = []
    if isinstance(node, Mapping):
        if isinstance(node.get("source_ref"), str):
            found.append((path, node))
        for key, child in node.items():
            found.extend(_nodes(child, (*path, key)))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            found.extend(_nodes(child, (*path, index)))
    return found


def _scalars(node: Json) -> dict[str, Any]:
    return {
        key: value
        for key, value in node.items()
        if key not in _NOT_VALUES and not isinstance(value, Mapping | list)
    }


def _slice(path: Path, node: Json) -> dict[str, Any]:
    """The node alone, in the place it has in `data`, so it keeps the shape of a tool
    result. Lists and groups inside it are left out: they are other items."""
    kept: Any = {
        key: value
        for key, value in node.items()
        if not isinstance(value, Mapping | list)
    }
    for step in reversed(path):
        kept = {step: kept} if isinstance(step, str) else [kept]
    return dict(kept)


def _marks(node: Json) -> list[str]:
    marks: list[str] = []
    freshness = node.get("freshness")
    if freshness in ("stale", "missing"):
        marks.append(str(freshness))
    if node.get("unavailable"):
        marks.append("unavailable")
    return marks


def _document(node: Json, ref: str) -> str | None:
    text = node.get("text")
    if not isinstance(text, str):
        return None
    if text.startswith(f"<{MARKER} "):
        return text  # the tool already marked and escaped it
    title = node.get("title")
    kind = node.get("kind")
    return wrap_document(
        DocumentMeta(
            kind=kind if isinstance(kind, str) else "document",
            source_ref=ref,
            title=title if isinstance(title, str) else "",
            published_at=_text_or_none(node.get("published_at")),
        ),
        text,
    )


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _entry(ref: str, node: Json, path: Path, tool: str) -> dict[str, Any]:
    as_of = node.get("as_of") or node.get("published_at")
    return {
        "ref": ref,
        "tool": tool,
        "as_of": as_of if isinstance(as_of, str) else None,
        "marks": _marks(node),
        "values": _scalars(node),
        "document": _document(node, ref),
        "path": ".".join(str(step) for step in path),
    }


def _isolated(ref: str, items: Sequence[Json], allowed: Any) -> dict[str, Any] | None:
    """The item with this reference, from the first payload that has it as a node."""
    for payload in items:
        tool = payload.get("tool")
        for path, node in _nodes(payload.get("data"), ()):
            if node.get("source_ref") == ref:
                enforce({"tool": tool, "data": _slice(path, node)}, allowed)
                return _entry(ref, node, path, str(tool))
    return None


def _evidence(
    result: Json, items: Sequence[Json], narrowing: Narrowing
) -> list[dict[str, Any]]:
    allowed = allowed_for(narrowing)
    evidence: list[dict[str, Any]] = []
    for ref in cited_references(result):
        # A reference that no node isolates adds nothing: there is no whole-result use
        found = _isolated(ref, items, allowed)
        if found is not None:
            evidence.append(found)
    return evidence


def critic_payload(
    result: Json, evidence_items: Sequence[Json], narrowing: Narrowing
) -> dict[str, Any]:
    """The one user message of the critic, as a mapping. Raises `DisallowedField` with a
    path when a slice of the evidence holds a field that the allowlist does not."""
    return {
        "research_result": escaped_result(result),
        "evidence": _evidence(result, evidence_items, narrowing),
    }
