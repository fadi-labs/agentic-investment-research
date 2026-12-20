# Contract: tool evidence

`collect_evidence(payload: Json) -> ToolEvidence` in `application/research_tool_evidence.py` (not `research_evidence.py`, which is slice 5's document builder). It reads the `ToolResult.payload` of slice 5 (`{tool, instrument, generated_at, data, notes, shortened}`, verified against `application/research_tools.py`, `research_market.py`, `research_evidence.py` and `research_context.py` on `main`). A `ToolError` adds nothing and no gap. **Own instrument only**: the agent calls the walker only for a result whose `instrument.isin` is the trigger's instrument; a result about another instrument adds no reference, number, label, zone or mark, so a claim cannot be sourced from it. If the walker raises, the item ends `check_failed` (path `evidence`) and the error class is logged. The walker never reads `text`, `title`, `notes` or `generated_at`, and ignores any field not listed.

**Sourced fields.** Most entries carry the `Sourced` siblings: `source_ref`, `as_of` or `published_at`, `freshness` (`current`, `stale` or `missing`) and `age_days`. An entry with `freshness: stale` or `missing`, or with an `unavailable` object, becomes a **mark** at its path. A number is evidence only when its entry has a `source_ref` and a time; otherwise it is ignored and the walker records a gap `no_source` at its path.

**Numbers** are decimal strings in the payload (`number(...)`); the walker parses them to `Decimal`. A value that does not parse is ignored with a gap.

| Tool | Fields read | Becomes |
| --- | --- | --- |
| all | `instrument.{isin, currency, source_ref, as_of}` | reference `instrument:<isin>`; the currency tags every `price:` unit of this result |
| `get_price_history` | `data.price_history.{provider, currency, as_of, source_ref, freshness, first_as_of, last_as_of}`, `bars[].{as_of, high, low, close, volume, source_ref}` | references (the history's and each bar's); numbers `price:<currency>` for high, low, close; `count` for volume; dates; mark when `freshness` is not current or `unavailable` is present, on the history and on each of its bars (a bar inherits the freshness of its history; only the history gets a gap) |
| `get_technicals` | `data.indicators[].{name, component, parameters, value, as_of, source_ref, freshness, unavailable}` | references; `value` as `plain` unless the indicator's unit table says percent or price (table in code, one row per configured indicator name, tested against the settings list); marks |
| | `data.structure.market_state.{label, top, bottom, confirmed, sessions, as_of, source_ref, freshness, unavailable}` | label under `labels`; `top` and `bottom` as `price:<currency>`; dates; mark |
| | `data.structure.swings.points[].{kind, session, price, confirmed, label}` and the entry's `as_of`, `source_ref` | swing labels; `price:<currency>` numbers; dates |
| | `data.zones.items[].{bottom, top, role, strength, confirmed, touches[].{price, session, label}}` and the entry's `as_of`, `source_ref`, `freshness` | `ZoneEvidence(bottom, top, as_of)` (the bounds are not added as plain price numbers, so a bound of one zone cannot stand in for a bound of another); `role` and `strength` as labels; `touches` count as `count`, touch prices as `price:<currency>` |
| `get_fundamentals_summary` | `data.fundamentals.figures[].{concept, period_type, period_end, value, unit, source_ref, published_at}`, `unavailable[].{concept, reason, source_ref, as_of}` | references with `published_at`; numbers with the unit mapped by a table (`USD`, `DKK` and other ISO codes to `price:<code>`; `pure` and ratios to `plain`; percent units to `percent`; shares to `count`); `period_end` dates; marks for `unavailable` (the reference `filings:<isin>` with its `as_of`) |
| `get_recent_filings`, `get_announcements`, `get_news` | `data.documents[].{kind, source_ref, published_at, published_reason, filing_type, language}` | references (`evidence:<id>`) with `published_at`; count of documents as `count`; a missing `published_at` is a mark |
| any | `shortened.{left_out, limit, unit}` | `Gap(tool, "shortened", shortened)`; `left_out` and `limit` as `count` |

The trigger adds references `trigger:<id>` and numbers `percent` from `value_pct` and `limit_pct`.

**Labels.** A label is the string of `market_state.label`, a swing `label`, a zone `role` or `strength`, each with the as-of of its entry. The vocabulary the label check scans for (`LABELS`) is read from slice 5's stored enums once, in one place (the structure module that defines the labels), not retyped.

**Units.** A unit string the table does not know becomes `plain`, and a test lists every unit the fundamentals store can hold. A fraction becomes `percent` only where the table says so.

**Tests** (`tests/unit/test_research_tool_evidence.py`): payloads built by slice 5's own tools over fixtures, so a change of shape fails here; a document whose text holds a fake reference, number and label adds none of them; `notes` text with numbers adds none; a stale or `unavailable` entry gives a mark; a number with no `source_ref` gives a gap; two entries with the same reference and different as-of fail loudly.
