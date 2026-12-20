# Contract: tool evidence

`collect_evidence(envelope) -> ToolEvidence` in `application/research_evidence.py`. It reads only the fields below, from slice 5's envelope `{tool, instrument, generated_at, data, notes, shortened}`. It never reads `text` or `title` of a document, and ignores any other field. An `{error: ...}` envelope adds nothing and no gap.

| Tool | Fields read | Becomes |
| --- | --- | --- |
| `get_price_history` | `data.bars[].{as_of, open, high, low, close, volume, source_ref}`, `provider`, `adjustment`, `freshness`; `shortened` | references (as-of per bar); numbers `price:<currency>` for OHLC, `count` for volume; mark for `freshness: stale` |
| `get_technicals` | `data.indicators[].{name, component, parameters, value, unavailable, as_of, source_ref}`, `data.market_state`, `data.zones[].{bottom, top, role, strength, touches, confirmed}` | references; numbers (`plain` for indicator values unless the tool names a unit, `price:<currency>` for zone bounds, `count` for touches); labels of `market_state`, `role` and `strength` with the as-of; zones; marks for `unavailable` and `stale` |
| `get_fundamentals_summary` | `data.figures[].{concept, period_type, period_end, value, unit, source_ref, published_at}`, `unavailable` | references with `published_at`; numbers with the figure's `unit` mapped to a tag; marks |
| `get_recent_filings`, `get_announcements`, `get_news` | `data.documents[].{kind, source_ref, published_at, filing_type, language}` | references with `published_at`; no numbers; count of documents as `count` evidence |
| any | `shortened.{left_out, unit}`, `notes[]` | `Gap(tool, path, shortened)`; the count `left_out` as `count` |

Also: `generated_at` is not a reference. The trigger adds references `trigger:<id>` and numbers `percent` from `value_pct` and `limit_pct`.

A unit string the table does not know (fundamentals `unit`) becomes `plain` and a test lists each known unit. A fraction is stored as percent only for fields the tool defines as percentage; the table is explicit, never guessed.

Tests (`tests/unit/test_research_evidence.py`): a document whose text holds a fake reference, a fake number and a fake label adds none of them; a missing field adds a gap, not an exception; two tools with the same reference string keep the first tool (and a test fails loudly if their as-of differ).
