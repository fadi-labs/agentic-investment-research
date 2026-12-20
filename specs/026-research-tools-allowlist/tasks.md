---
description: "Tasks for research tools and data allowlist"
---

# Tasks: Research tools and data allowlist

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/026-research-tools-allowlist/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/tools.md`, `contracts/allowlist.md`, `contracts/settings.md`, `quickstart.md`. Slices 013, 021, 024 and 025 are on `main`.

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only. No test calls a provider, a model or any network.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases
- Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

**Rules for every task**: never read `.env`, `data/` or the real database, never run `health`, and never call a provider or a model (`.claude/rules/data-access.md`). Tests start their own throwaway PostgreSQL container.

**Shared test helpers**: `tests/research_fakes.py` (created in T005) holds an in-memory `ResearchReader`, in-memory fakes of the existing stores, and a seeding function that writes a fake account number, quantities, market values, cost totals and cash. Later tasks extend it.

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,integration}/`

## Phase 1: Setup

- [X] T001 Add the `research_tools` settings of [contracts/settings.md](contracts/settings.md) (`max_price_bars` 120, `max_documents` 10, `max_document_chars` 4000, `default_period_days` 30, `max_period_days` 90; positive integers, default period not above the maximum) to `src/agentic_investment_research/application/settings_models.py`, load `config/research_tools.yaml`, raise `SETTINGS_VERSION` to 18 in `application/settings.py`, and document them in `config/README.md` and `docs/brd/08-configuration.md`. Verified by `tests/unit/test_settings.py` and `test_settings_loader.py` (defaults, refusals, version 18).

---

## Phase 2: Foundational

- [X] T002 TEST-FIRST [P] Implement `domain/allowlist.py` (`ALLOWED`, `Narrowing`, `allowed_for`, `enforce`, `DisallowedField`, `NEVER_SENT`; standard library only) per [contracts/allowlist.md](contracts/allowlist.md) and research R1 and R2. `Narrowing` fields are those of `data-model.md` `Narrowing`. Tests in `tests/unit/test_allowlist.py`: a field outside the tree is refused at any depth and inside lists (US1-AS2), all 16 narrowing combinations give a subset and none adds a field (US1-AS3, REQ-005), and the tree agrees with the "Allowed" and "Never sent" tables of `docs/brd/09-data-sent-to-models.md`, which the test reads (US1-AS4).
- [X] T003 TEST-FIRST [P] Implement `domain/documents.py` (`escape_text`, `wrap_document`, `MARKER`) per research R3. Tests in `tests/unit/test_documents.py` (US3-AS2, AS3): the marker, other tags, entities and control characters in a text, a title or an attribute are escaped; one opening and one closing marker; "ignore previous instructions" stays plain text.
- [X] T004 Define the `ResearchReader` port in `application/research_reader.py` (`instrument`, `evidence`, `coverage`; `data-model.md` Port section) and its read-only implementation `PostgresResearchReader` in `infrastructure/database/research.py`, using a read-only transaction and no write statement. `coverage` reads the latest row of `fetch_attempts` (state, reason, `attempted_at`; no read method exists today, only `save_attempt`) by these subjects: filings `filings:<instrument id>:filings`, news `news:<instrument id>`, announcements `announcements:<provider>:feed` where the provider is the one `FeedConfig.announcements` names for the instrument's market region (no provider: `no_announcements_source`). It returns the stored state and reason as they are, or "never fetched" when no row exists, and adds no new reason. Integration test `tests/integration/test_research_reader.py` on the throwaway database: newest first, undated last, window and limit applied, and `coverage` for a covered empty answer, a `not_fetched` with its reason, a `failed` fetch, no attempt yet, and an announcements market with no provider; a write attempt on the reader's connection fails.
- [X] T005 Implement the core of `application/research_tools.py`: `ToolDefinition`, `Sourced`, `Unavailable`, `ToolResult`, `ToolError` (fields and `code` values per `data-model.md` and research R8), the strict definition builder (all fields required, optional ones nullable, no extra fields), the argument models with ISIN format and check digit (research R4), `ResearchTools.definitions()` and `call()`, the `enforce` step as the last step of every result, and the shortening helper that sets `shortened` with the number left out. `call` never raises, including when the reader fails (`read_failed`). Create `tests/research_fakes.py`. Tests `tests/unit/test_research_tool_definitions.py` (US4-AS1) and `tests/unit/test_research_tools_errors.py` (US4-AS2, REQ-010, TEST-FIRST): missing, extra, wrongly typed, out-of-range, address-as-instrument and unknown-instrument calls, an unknown tool name, a failing reader, an allowlist refusal giving `blocked_by_allowlist`.
- [X] T006 Add the event `research_tool_call` (`tool`, `outcome`, `shortened`, `refused_path`; never a value or text) to `application/log_fields.py` and `config/logging.yaml`, build `ResearchTools` from the stores and settings in `interfaces/composition.py` (objects only, no decisions), and add an import-linter contract in `pyproject.toml` or `.importlinter` that `domain.allowlist` and `domain.documents` import only the standard library and `application.research_tools` imports no `sqlalchemy`. Verified by `uv run lint-imports` and the existing log-fields test.

**Checkpoint**: allowlist, documents, reader and the tool shell exist. The six tools are added in the stories below.

---

## Phase 3: User Story 1 - Every prompt and tool result passes one allowlist (Priority: P1)

**Goal**: nothing outside the allowlist can reach a model, and the setting only narrows it.

**Independent Test**: seed sensitive values and search every tool result (T008, extended by T010 to T014).

- [X] T007 [US1] TEST-FIRST Pass the narrowing from `privacy.share_with_models` into `ResearchTools` through `interfaces/composition.py`, and add the public helper `enforce_prompt_payload(payload, narrowing)` in `application/research_tools.py` that calls the same `allowed_for` and `enforce` as the tools (REQ-013, US1-AS3). Tests in `tests/unit/test_allowlist.py`: the tools and the helper call one function (a spy on `allowed_for`), and a settings object with each field off changes the allowed tree accordingly.
- [X] T008 [US1] TEST-FIRST Create `tests/integration/test_research_tools_privacy.py` (US1-AS1, REQ-011, SC-007): seed an account number, quantities, market values, cost totals and a cash balance for an instrument that also has price, evidence and fundamentals rows, call each tool registered so far, and assert that none of the seeded values and none of their field names appears in the serialised result. The test is parametrised over the tool names so that T010 to T014 each add their tool to it.

---

## Phase 4: User Story 2 - Price and technical data with source and time (Priority: P1)

**Goal**: the agent can read stored prices and stored technical results and cite them.

**Independent Test**: seed a price series, indicators, structure results and zones; call both tools.

- [X] T009 [US2] [P] Implement `get_price_history` in `application/research_tools.py` (arguments and result per [contracts/tools.md](contracts/tools.md)): the stored bars of the instrument's configured source through `MarketDataStore.bars`, at most `research_tools.max_price_bars`, period from `days` or `default_period_days`, provider, adjustment and as-of per bar, `Sourced.freshness` of the newest bar by `value_freshness` (research R7), a missing series marked missing. Tests in `tests/integration/test_research_tools_market.py` (US2-AS1, AS4) and the T008 parametrised case.
- [X] T010 [US2] TEST-FIRST Implement `get_technicals` in `application/research_tools.py`: current indicators from `PriceHistoryStore.current_indicators`, market state and zones from `StructureStore.current_structure`, each with parameters, as-of, confirmation, touches and source series, or `Unavailable` with the stored reason, `needed` and `available`. It computes nothing (REQ-002). Tests in `tests/integration/test_research_tools_market.py` (US2-AS2, AS3, SC-002): the test seeds values the code could not compute and checks they come back unchanged, one indicator `unavailable` beside others that are ok, a stale result marked stale, no result marked missing. Add the tool to the T008 case.

---

## Phase 5: User Story 3 - Fundamentals, filings, announcements and news as marked documents (Priority: P1)

**Goal**: retrieved text reaches the model only as marked, escaped documents.

**Independent Test**: store evidence whose text holds instructions, the marker and markup; read it through the three tools.

- [X] T011 [US3] Implement `get_fundamentals_summary` in `application/research_tools.py`: `FilingsStore.fundamentals` as of now, each concept and period with value, unit, period end, filing source reference and `published_at`, and `Unavailable` with the stored reason where none was reported. Tests in `tests/integration/test_research_tools_evidence.py` (US3-AS4) and the T008 case.
- [X] T012 [US3] TEST-FIRST Implement `get_recent_filings`, `get_announcements` and `get_news` in `application/research_tools.py` over `ResearchReader.evidence`: newest `max_documents` items of the kind in the period, undated items after the dated ones with their reason, text cut to `max_document_chars` with the cut noted, and title and text through `wrap_document`. An empty answer carries the stored coverage note (US3-AS5). Tests in `tests/integration/test_research_tools_evidence.py` (US3-AS1, AS2, AS3, AS5, SC-005): order and fields, a stored text with the closing marker stays inside one document, planted instructions change no other field, two items with the same title and time come back in a stable order. Add the tools to the T008 case.

---

## Phase 6: User Story 4 - Strict, read-only, bounded tools (Priority: P2)

**Goal**: no call can write, fetch or follow an address, and every result is bounded.

**Independent Test**: count rows, requests and cut results over all six tools.

- [X] T013 [US4] [P] Create `tests/integration/test_research_tools_readonly.py` (US4-AS3, SC-001, REQ-001): the row count of every table is unchanged after calling all six tools, the network guard shows 0 requests, the reader port exposes no write method, and `application/research_tools.py` imports no insert, update, add or save function (an import and name scan).
- [X] T014 [US4] [P] Create `tests/integration/test_research_tools_limits.py` (US4-AS4, SC-008, REQ-012): seed more bars, documents and text than the limits, set small limits through the settings, and assert that each result is cut at the limit and carries `shortened` with the number left out; a `days` above `max_period_days` is a `limit_exceeded` tool error that names the limit.

---

## Phase 7: Polish and cross-cutting

- [X] T015 [P] Update the docs: `docs/architecture/agents.md` and `docs/architecture/context.md` name `domain/allowlist.py`, `domain/documents.py`, `application/research_tools.py` and the reader; `docs/brd/09-data-sent-to-models.md` points to `domain/allowlist.py` as the code home with no change of rule; `docs/phases/phase-03-first-agents.md` slice 5 status as `docs/development-workflow.md` says.
- [X] T016 Run the checks of `CLAUDE.md` once: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`, and the steps of [quickstart.md](quickstart.md). Report any failure with its output; do not commit.
- [X] T017 Spec-review fixes (REQ-012, SC-008). Add `research_tools.max_fundamental_periods` (8, positive integer; settings version 18, which this slice introduces on top of version 17 on `main`) to settings, `config/research_tools.yaml`, [contracts/settings.md](contracts/settings.md), `config/README.md` and `docs/brd/08-configuration.md`; `get_fundamentals_summary` returns only the newest periods per concept and period type and reports `shortened` with unit `periods`. Escape `filing_type` in `application/research_evidence.py`. Correct the `logging.allowed_fields` sentence in `docs/brd/08-configuration.md`. Verified by `tests/integration/test_research_tools_limits.py`, `test_research_tools_evidence.py`, `tests/unit/test_settings.py` and `test_settings_loader.py`.


---

## Dependencies and order

- T001 first. T002 and T003 in parallel; T004 after T001; T005 after T002 to T004; T006 after T005.
- US1: T007 after T006; T008 after T007 and is extended by T009 to T012.
- US2 (T009, T010) and US3 (T011, T012) need only the foundation and can run in parallel; T010 and T012 are TEST-FIRST.
- US4 (T013, T014) after T009 to T012. T015 any time after T006. T017 after T011 and T014. T016 last, after T017.

## Implementation strategy

MVP is Phase 1, Phase 2 and US1 with one tool (T009), which proves the allowlist end to end. Then add the remaining tools and the US4 checks. 17 tasks, within the 25-task guide.

## Requirement coverage

REQ-001: T005, T013. REQ-002: T010. REQ-003: T009 to T012. REQ-004: T002, T005. REQ-005: T002, T007. REQ-006: T008. REQ-007, REQ-008: T003, T012. REQ-009, REQ-010: T005. REQ-011: T008. REQ-012: T005, T014, T017. REQ-013: T007.