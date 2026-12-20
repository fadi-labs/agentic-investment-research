# Data model: Research agent

No table and no migration. Everything here is a value type in `domain` or `agents`. Stored data is slice 2's `agent_calls` row, which already holds agent name, version, instructions hash, schema version, input hash, tool-call names and count, tokens, cost, latency and outcome.

## Domain (`domain/research.py`)

| Type | Fields | Rules |
| --- | --- | --- |
| `HoldingKind` | `holding`, `watchlist` | |
| `Trigger` | `id: str`, `instrument: InstrumentRef`, `rule: str`, `values: Mapping[str, Decimal or str]`, `detected_at: datetime`, `kind: HoldingKind` | `detected_at` timezone-aware. `values` keys are `value_pct`, `limit_pct`, `status` for a policy trigger. No amount, quantity or account. Invalid → `invalid_trigger` |
| `InstrumentProfile` | the allowlisted identity: name, ISIN, market, currency, type | Built through the allowlist, never from a position |
| `Reason` | `refused`, `output_truncated`, `safety_filter`, `safety_filter_input`, `model_failed`, `budget_reached`, `tool_limit`, `timeout`, `schema_invalid`, `unsourced_claim`, `as_of_mismatch`, `bad_claim_shape`, `unmatched_number`, `unmatched_label`, `unmatched_zone`, `technical_only_basis`, `price_prediction`, `stale_or_missing_stated`, `invalid_trigger`, `check_failed` | One list; the rest is derived |
| `Finding` | `reason: Reason`, `path: str` | `path` such as `claims[3].source_ref` or `bull_points[0]`; never a value or text |
| `Gap` | `tool: str`, `path: str`, `mark: unavailable or stale or missing or shortened` | Names and paths only |
| `Researched` | `result: ResearchResult`, `call: CallMeta` | Only when no finding exists |
| `InsufficientEvidence` | `item_id`, `reasons: tuple[Finding, ...]`, `gaps: tuple[Gap, ...]`, `call: CallMeta` | No model text |
| `Blocked` | `item_id`, `categories: tuple[str, ...]`, `call: CallMeta` | Categories from slice 2; no content |
| `CallMeta` | agent, version, instructions hash, schema version, input hash, model calls, tool calls, outcome | |

## Figures (`domain/written_figures.py`)

| Type | Fields |
| --- | --- |
| `Unit` | `percent`, `price:<ISO code>`, `price:KR` (a written `kr` or krone word, which matches a price in DKK, SEK or NOK), `count`, `plain` |
| `Figure` | `value: Decimal`, `decimals: int`, `unit: Unit`, `position: int` (offset of the first character, including a minus sign, for the path and the pair reading), `end: int` (offset after the number), `valid: bool` (False for a badly grouped number such as `1,23,456`: it never matches anything) |
| `PeriodYear` | `year: int`, `position: int`: the year inside a period label (`Q3-2025`, `FY2025`, `FY25-26`), read by `parse_period_years`; it is exempt only when a returned date has that year (the rule of a plain year) |
| `DateFigure` | `value: date or datetime`, `precision` |

## Checks (`domain/research_checks.py`)

| Type | Fields |
| --- | --- |
| `Evidenced` | one value a tool returned: `value: Decimal`, `unit`, `tool`, `source_ref`, `as_of` |
| `ToolEvidence` | `references: Mapping[str, ReferenceInfo(tool, as_of)]`, `numbers: tuple[Evidenced, ...]`, `labels: Mapping[str, frozenset[str]]` (as-of to labels), `zones: tuple[ZoneEvidence(bottom, top, unit, as_of, source_ref)]`, `dates: frozenset[date]`, `marks: Mapping[source reference, mark]`, `gaps: tuple[Gap, ...]` |
| `ResultShape` | the checked view of a `ResearchResult`: texts by path, claims, points with claim indexes, key metrics |

## Agent (`agents/research/schema.py`), schema_version `"1"`

| Type | Fields |
| --- | --- |
| `Claim` | `text: str`, `source_ref: str or null`, `as_of: str or null`, `basis: "inference" or "unknown" or null` |
| `Point` | `text: str`, `claim_indexes: list[int]` |
| `KeyMetric` | `name: str`, `value: str`, `unit: str`, `source_ref: str`, `as_of: str` |
| `ResearchResult` | `schema_version: "1"`, `summary: str`, `what_happened: Point`, `why_it_matters: Point`, `bull_points: list[Point]`, `bear_points: list[Point]`, `key_metrics: list[KeyMetric]`, `unknowns: list[str]`, `claims: list[Claim]`, `confidence: "low" or "medium" or "high"`, `horizon_relevance: "core" or "opportunity" or "both"` |

Validation beyond the schema (in `check_claims`): a claim has either both `source_ref` and `as_of` or a `basis`, never both, never neither; every `claim_indexes` entry is in range; a fact `Point` lists at least one claim.

## Slice 2 additions (`application/model_calls.py`)

| Type | Fields |
| --- | --- |
| `ToolRequest` | `call_id: str`, `name: str`, `arguments: str` (JSON text). Out of `repr`; never stored or logged |
| `ToolCallItem` | `call_id`, `name`, `arguments` (input item) |
| `ToolResultItem` | `call_id`, `output: str` (JSON text of the tool result) |
| `CallResult.requests` | `tuple[ToolRequest, ...]`, empty by default |
