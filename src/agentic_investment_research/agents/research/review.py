"""The review note of a send-back (spec 029, research R4).

The critic's issues reach the research agent as one more message of the first request. The
text is model text, so it is escaped and wrapped as a marked document by
`domain.documents`, like any retrieved text: the deployment's document attack detection
scans it, and nothing in it can end the document or look like an instruction of ours. It
is not an allowlist field because it holds nothing about the portfolio or the instrument.
It cannot change the tools, the schema, the limits or the checks, which are set in code.
"""

from dataclasses import dataclass

from agentic_investment_research.domain.documents import DocumentMeta, wrap_document
from agentic_investment_research.domain.research.critic_loop import Issue

_KIND = "critic_review"  # not a setting: the kind attribute of the marked document


@dataclass(frozen=True)
class ReviewNote:
    """The round of the research run that follows a send-back, and the issues to fix."""

    round: int
    issues: tuple[Issue, ...]

    def __repr__(self) -> str:
        return f"ReviewNote(round={self.round}, issues={len(self.issues)})"


def review_message(note: ReviewNote) -> str:
    """The note as one marked, escaped document."""
    lines = [f"Round {note.round}. The critic found these issues in your last result:"]
    lines.extend(f"- {each.type.value}: {each.detail}" for each in note.issues)
    return wrap_document(
        DocumentMeta(
            kind=_KIND,
            source_ref=f"review:{note.round}",
            title=f"Review for round {note.round}",
        ),
        "\n".join(lines),
    )
