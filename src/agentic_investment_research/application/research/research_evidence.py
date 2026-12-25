"""The research tools over stored filings, announcements and news (spec 026).

Retrieved text is untrusted evidence, never an instruction (FR-047, threat T3). Each item
comes as one document: its text inside one marker, with `&`, `<` and `>` escaped in the
text, the title and the attributes, so nothing inside can end the document or change any
other field of the result (REQ-007, REQ-008). The text is cut to
`research_tools.max_document_chars` before it is escaped.
"""

from datetime import timedelta

from agentic_investment_research.application.research.research_context import (
    Json,
    Output,
    ToolContext,
    iso,
    period_days,
    shortened,
)
from agentic_investment_research.application.research.research_reader import (
    EvidenceKind,
    InstrumentIdentity,
    StoredEvidence,
)
from agentic_investment_research.domain.documents import (
    DocumentMeta,
    escape_text,
    wrap_document,
)

_NEVER_FETCHED = "never_fetched"  # not a setting: the state of a kind with no attempt


def _document(ctx: ToolContext, stored: StoredEvidence) -> Json:
    item = stored.item
    limit = ctx.limits.max_document_chars
    reference = f"evidence:{stored.id}"
    published = iso(item.published_at)
    title = item.title[:limit]
    entry: Json = {
        "kind": item.kind,
        "title": escape_text(title),
        "source_ref": reference,
        "published_at": published,
        "published_reason": (
            None if item.published_reason is None else item.published_reason.value
        ),
        # A provider's word, so it is escaped like any other retrieved text
        "filing_type": (
            None if item.filing_type is None else escape_text(item.filing_type)
        ),
        "language": None if item.language is None else item.language.value,
        "text": None,
        "text_reason": None if item.text_reason is None else item.text_reason.value,
    }
    if item.text is None:
        return entry
    body = item.text[:limit]
    cut = len(item.text) > limit or bool(item.truncated)
    if cut:
        # A stored text may have been cut already: its size before that cut is the
        # one that counts
        original = max(len(item.text), item.original_size or 0)
        entry["text_cut"] = {"kept_chars": len(body), "original_chars": original}
    entry["text"] = wrap_document(
        DocumentMeta(
            kind=item.kind,
            source_ref=reference,
            title=title,
            published_at=published,
            language=entry["language"],
            filing_type=item.filing_type,
        ),
        body,
    )
    return entry


def documents(
    ctx: ToolContext,
    identity: InstrumentIdentity,
    kind: EvidenceKind,
    days: int | None,
) -> Output:
    """The newest stored documents of the kind published in the period, and for an
    empty answer the stored coverage note."""
    period = period_days(days, ctx.limits)
    since = ctx.now - timedelta(days=period)
    page = ctx.reader.evidence(
        identity.instrument_id, kind, since, ctx.limits.max_documents
    )
    section: Json = {"kind": kind, "items": [_document(ctx, e) for e in page.items]}
    notes: list[str] = []
    if not page.items:
        note = ctx.reader.coverage(identity.instrument_id, kind)
        section["coverage"] = {
            "state": _NEVER_FETCHED if note.state is None else note.state.value,
            "reason": note.reason,
            "attempted_at": iso(note.attempted_at),
            "source_ref": note.subject,
        }
        notes.append(f"No {kind} is stored for the last {period} days.")
    if any(each.item.published_at is None for each in page.items):
        notes.append("Items with no publication time are listed after the dated ones.")
    return Output(
        {"documents": section},
        notes,
        shortened(page.total - len(page.items), ctx.limits.max_documents, "documents"),
    )
