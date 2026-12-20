# Data model: Research tools and data allowlist

No table, column or migration. Values below are in-memory and become JSON in the tool result.

## Domain (`domain/allowlist.py`, `domain/documents.py`)

- `Narrowing`: `purchase_price_per_share`, `unrealised_gain_pct`, `days_held`, `weights` (bool).
- `ALLOWED`: nested field tree. Top level groups: `instrument` (name, ticker, isin, exchange, instrument_type, sector, country, currency), `market_data` (price_history, indicators, structure, zones, fundamentals, documents), `position` (held, sleeve, weight_pct, unrealised_gain_pct, average_purchase_price, days_held), `portfolio` (exposure, policy, analytics), `journeys`. The six tools use `instrument`, `market_data` and the envelope fields only.
- `DisallowedField(path)`: raised by `enforce`.
- `NEVER_SENT`: the category names of the brd/09 table, used only by tests.
- `Document`: `kind`, `source_ref`, `published_at?`, `title`, `text`; `wrap_document` returns the escaped string.

## Application (`application/research_tools.py`)

- `ToolDefinition`: `name`, `description`, `parameters` (JSON schema, `strict`, all required, optional nullable, `additionalProperties` false).
- `Sourced[T]`: `value`, `source_ref`, `as_of?`, `published_at?`, `freshness` (`current`, `stale`, `missing`).
- `Unavailable`: `reason` (stored text), `needed?`, `available?`.
- `ToolResult`: `tool`, `instrument`, `generated_at`, `data`, `notes`, `shortened` (`{left_out, limit, unit}` or null).
- `ToolError`: `code`, `message`, `argument?`.
- `ResearchTools`: `definitions() -> tuple[ToolDefinition, ...]`, `call(name, arguments) -> ToolResult | ToolError`.

## Port (`application/research_reader.py`)

- `instrument(isin) -> InstrumentIdentity | None`: id and the allowlisted identity fields as stored.
- `evidence(instrument_id, kind, since, limit) -> tuple[EvidenceItem, ...]`: newest `published_at` first, undated last.
- `coverage(instrument_id, kind) -> CoverageNote`: `state`, `reason` and `attempted_at` of the latest stored attempt, or "never fetched" with no row. Subjects: `filings:<instrument id>:filings`, `news:<instrument id>`, and for announcements `announcements:<provider>:feed` with the provider of the instrument's market region (none: `no_announcements_source`). Existing state and reason words only.

## Settings (`research_tools`)

See [contracts/settings.md](contracts/settings.md).
