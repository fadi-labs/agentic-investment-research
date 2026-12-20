# Implementation Plan: Research tools and data allowlist

**Branch**: `feat/spec-026-research-tools-allowlist` | **Date**: 2026-12-19 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/026-research-tools-allowlist/spec.md`

## Summary

One pure `domain` module holds the allowlist: a fixed tree of permitted fields that mirrors the "Allowed" table of brd/09, the narrowing by `privacy.share_with_models`, and `enforce`, which refuses any field not in the tree. A second pure module marks and escapes documents. `application` holds the six tools: each has a strict definition, reads stored data through existing stores plus one new read port for evidence, builds a typed result, and passes it through `enforce` before it is returned. A single `ResearchTools.call(name, arguments)` entry returns a result or a tool error and never raises. No new table and no migration: the tools read what slices 013, 021, 024 and 025 stored. Result sizes come from a new `research_tools` settings block.

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: none new. Standard library `html` for escaping, `json`, `hashlib`; existing `pydantic` for argument validation

**Storage**: PostgreSQL, read only. No migration. One new read-only port, `ResearchReader`, with a Postgres implementation over `evidence_items`, `instruments` and `fetch_attempts`

**Testing**: pytest. Allowlist, narrowing, marker and escaping are pure and test-first. Tool tests run on the throwaway PostgreSQL container with seeded synthetic data and seeded sensitive values. The network guard is on; no model is called

**Target Platform**: Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. Reads are bounded by the size settings

**Constraints**: read-only (no insert, update or delete is reachable from a tool); no network; no address accepted as an instrument; a result never holds a field outside the allowlist; no raise to the caller

**Scale/Scope**: 2 domain modules, 2 application modules, 1 infrastructure module, 1 settings block, about 7 test files

**Unresolved facts**: how the Foundry guardrail recognises a "document" for document attack detection (research R3). The plan isolates the marker in one function so a change touches one place. No `NEEDS CLARIFICATION` blocks design.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Tools return stored numbers as typed values; none is computed or estimated here. No model call |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: allowlist and narrowing, seeded sensitive values, marker and escaping, read-only, bad arguments |
| III. Private by default | Pass. The allowlist is the control. Tool results hold no account, quantity, value, cost or cash. Fixtures are made up. Logs hold the tool name, counts and field paths of a refusal, never values or text |
| IV. Configuration over constants | Pass. Size limits are settings. The allowlist itself is code on purpose (brd/09: a security control in code); the constants left carry `# not a setting:` |
| V. Layered modular monolith | Pass. `domain` imports nothing. `application` receives ports. `interfaces/composition.py` only builds the objects |
| VI. Evidence with provenance | Pass. Every value has source reference and time; stale and missing are marked |
| VII. Untrusted input, read-only tools | Pass. Retrieved text only inside escaped documents. Tools have no write path |
| VIII. Bounded and idempotent | Pass. Size limits; a read has no side effect |
| IX. One slice at a time | Pass. No agent, no weight tool, no spotlighting, no fetch |

ADR-0005 (deterministic finance), ADR-0012 (guardrails with document attack detection) and ADR-0017/0015 are followed. No ADR is contradicted.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/allowlist.py` (new) | `ALLOWED`, the field tree of brd/09; `Narrowing` (four booleans as values); `allowed_for(narrowing)`; `enforce(payload, allowed)` raising `DisallowedField(path)`; `NEVER_SENT`, the category names of the brd/09 table, used by tests |
| `domain/documents.py` (new) | `escape_text`, `wrap_document(meta, text)`, `MARKER`. Escapes `&`, `<`, `>` so the marker cannot occur inside a text or a title |
| `application/research_tools.py` (new) | Tool definitions, argument models, `ResearchTools.call`, result and error types, size handling |
| `application/research_reader.py` (new) | `ResearchReader` port: `instrument(isin)`, `evidence(instrument_id, kind, since, limit)`, `coverage(instrument_id, kind)` |
| `application/settings_models.py`, `settings.py`, `config/research_tools.yaml`, `config/README.md`, `docs/brd/08-configuration.md` | The `research_tools` block; `SETTINGS_VERSION` 18 ([contracts/settings.md](contracts/settings.md)) |
| `application/log_fields.py`, `config/logging.yaml` | Event `research_tool_call` with `tool`, `outcome`, `shortened`, `refused_path` |
| `infrastructure/database/research.py` (new) | `PostgresResearchReader`, read-only (connection with no write statements) |
| `interfaces/composition.py` | Builds `ResearchTools` from the stores and settings; nothing else |
| `.importlinter` contract | `domain.allowlist` and `domain.documents` import only the standard library |
| `docs/architecture/agents.md`, `context.md`, `docs/brd/09-data-sent-to-models.md` | Point to `domain/allowlist.py` as the code home; no rule change |
| `docs/phases/phase-03-first-agents.md` | Slice 5 status and spec link |

The price, indicator, structure, fundamentals and attempt reads reuse `MarketDataStore.bars`, `PriceHistoryStore.current_indicators`, `StructureStore.current_structure`, `FilingsStore.fundamentals` and `MarketDataStore.attempts`. No store is changed.

### Behaviour

- **One entry**: `call(name, arguments)` validates the arguments against the tool's model (unknown name, extra or missing field, wrong type, out of range, malformed ISIN: tool error). It resolves the instrument by ISIN through the reader; an unknown one is a tool error `unknown_instrument`.
- **Result envelope**: `{tool, instrument {allowlisted identity}, generated_at, data, notes[], shortened}` where every value in `data` is a `Sourced` object `{value, source_ref, as_of | published_at, freshness}` or `{unavailable, reason}`.
- **Allowlist**: the envelope is converted to plain JSON values and passed to `enforce` with `allowed_for(narrowing)` before it is returned. A refusal becomes tool error `internal_blocked`, is logged by path only, and fails every test that hits it. There is no code path that returns an unchecked result.
- **Narrowing**: the setting turns off `purchase_price_per_share`, `unrealised_gain_pct`, `days_held` or `weights` entries in the tree. The six tools carry none of them; the same `allowed_for` serves slice 6's prompt builder (REQ-013).
- **get_price_history**: arguments `isin`, `days`. Stored bars of the configured source, newest `max_price_bars` at most, with provider, adjustment, as-of per bar, and freshness of the newest. Cut: `shortened` with the number left out.
- **get_technicals**: arguments `isin`. Current indicators, market state and zones from the three stores, with parameters, as-of, confirmation and touches, or `unavailable` with the stored reason. Freshness uses the market-data stale rule.
- **get_fundamentals_summary**: arguments `isin`. `FilingsStore.fundamentals` as of now: each concept and period with value, unit, period end and filing source reference and `published_at`, the newest `max_fundamental_periods` at most per concept and period type; the cut is `shortened` with the number of periods left out (unit "periods"); `unavailable` with the stored reason otherwise.
- **get_recent_filings, get_announcements, get_news**: arguments `isin`, `days`. The newest `max_documents` evidence items of the kind published inside the period, each wrapped as a document with text cut to `max_document_chars`. Items without `published_at` are listed with their reason after the dated ones. Empty answers carry the stored coverage or attempt status.
- **Instrument identity**: name, ticker, ISIN, exchange, type, sector, country and currency where stored; missing ones are marked, not omitted.
- **Read only**: the reader's connection runs in a read-only transaction; a test also checks that no tool imports an insert or update function.

### Spec amendments (the spec is Draft; amended in this step)

None needed. The assumptions of the spec hold: the marker format and the size-limit values are decided here ([research.md](research.md) R3, R6).

## Tests (every scenario has one; test-first marked TF)

| Spec | Test file | What it proves |
| --- | --- | --- |
| US1-AS2, AS4, SC-004 (TF) | `tests/unit/test_allowlist.py` | A field outside the tree is refused at any depth; each "Never sent" category is refused; the tree and the brd/09 table agree (the test reads the Markdown table) |
| US1-AS3, REQ-005 (TF) | same | Each narrowing combination removes only its fields; no setting value adds one |
| US3-AS2, AS3, SC-005 (TF) | `tests/unit/test_documents.py` | The marker, tags, entities and control characters in a text or title are escaped; the document has one opening and one closing marker; instructions stay text |
| US4-AS1 | `tests/unit/test_research_tool_definitions.py` | All fields required, optional ones nullable, no extra fields, for the six definitions |
| US4-AS2, SC-006 (TF) | `tests/unit/test_research_tools_errors.py` | Missing, extra, wrongly typed, out-of-range, address-as-instrument and unknown-instrument calls give tool errors; none raises, including a reader that fails |
| US1-AS1, SC-007 (TF) | `tests/integration/test_research_tools_privacy.py` | An account number, quantities, market values, cost totals and cash are seeded; each tool's serialised result is searched for each value and for the field names |
| US2, SC-002, SC-003 | `tests/integration/test_research_tools_market.py` | Price history and technicals from seeded rows: sources, as-of, parameters, confirmation and touches, `unavailable` with reason, stale and missing marks, nothing computed (the test seeds values the code could not compute and checks they come back unchanged) |
| US3, SC-005 | `tests/integration/test_research_tools_evidence.py` | Fundamentals and the three document tools: order, dates, undated items, empty answers with status, planted instructions and markers |
| US4-AS3, SC-001 | same, `test_research_tools_readonly.py` | Row counts of every table unchanged after all calls; network guard shows 0 requests |
| US4-AS4, SC-008 | `tests/integration/test_research_tools_limits.py` | Bars, fundamental periods (per concept and period type), documents and text cut at the settings with the `shortened` note and the number left out |
| REQ-013 | `tests/unit/test_allowlist.py` | `allowed_for` is the one function the tools and the prompt-builder helper call |
| Settings | `tests/unit/test_settings.py`, `test_settings_loader.py` | Defaults, refusals, version 18 |
| Layering | `lint-imports` | `domain` modules import only the standard library; `application` imports no `sqlalchemy` |

## Open points

- **Foundry document marking** (R3): if the platform expects a specific delimiter or message part for document attack detection, only `wrap_document` and its test change. The maintainer's live check belongs to slice 9.
- **Sector and country**: stored identity may lack them; they are marked missing, and no provider is called.
