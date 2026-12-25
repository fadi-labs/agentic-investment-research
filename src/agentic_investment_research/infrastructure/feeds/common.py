"""What the announcements and news adapters share: plain text, the hash of an item and
the text that is kept (spec 025, research R4)."""

import hashlib
import json

from agentic_investment_research.domain.evidence.filings import cut_text
from agentic_investment_research.infrastructure.plain_text import to_plain_text

_MOST_PASSES = 3  # not a setting: how many times encoded markup is peeled off


def plain(text: str) -> str:
    """Plain text with no markup. Encoded markup (`&amp;lt;b&amp;gt;`) is one level
    deeper than the parser reads, so the text is reduced until it stops changing."""
    for _ in range(_MOST_PASSES):
        reduced = to_plain_text(text)
        if reduced == text:
            break
        text = reduced
    return text


def canonical_hash(value: object) -> str:
    """SHA-256 of the canonical JSON of the raw fields of an item as received."""
    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def limited(text: str, limit: int) -> tuple[str, bool, int]:
    """The text cut at `limit` characters, whether it was cut, and its size before."""
    return cut_text(text, limit)
