# Feature Specification: Research tools and data allowlist

**Feature Branch**: `feat/spec-026-research-tools-allowlist`

**Created**: 2026-12-19

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 5 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-027, FR-028 (research tools), FR-038, FR-047, NFR-011, NFR-014, NFR-015, threats T2 and T3 | **ADRs**: ADR-0005, ADR-0012

**Input**: User description: "Phase 3, slice 5 "Research tools and data allowlist" from docs/phases/phase-03-first-agents.md. Add the read-only research tools get_price_history, get_technicals, get_fundamentals_summary, get_recent_filings, get_announcements and get_news over stored data, with strict definitions, source references and as-of times. Put one allowlist matching docs/brd/09-data-sent-to-models.md in front of every prompt and tool result, narrowed by privacy.share_with_models, and return retrieved text as marked, escaped documents. Test with seeded sensitive values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-027, FR-028, FR-038, FR-047, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0012."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the allowlist and its narrowing by `privacy.share_with_models`, the seeded-sensitive-value tests, the marked and escaped documents (a marker inside the text cannot end the document), and the rule that no tool writes, fetches or takes an address. Store-backed tests run against a throwaway PostgreSQL container (NFR-055). No test calls a provider or a model.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer, who also runs the installation. No new user command exists in this slice (phase file, Non-goals of the phase): the slice 6 research agent calls the tools, and the maintainer sees them through tests. Terms from specs 010 to 013, 021, 024 and 025 keep their meaning: **instrument**, **evidence item**, **as-of**, **published_at**, **retrieved_at**, **unavailable** (a result with a reason, never an estimate). New here:

- A **research tool** is a read-only function a model may call. It has a **definition** (name, description, arguments) and returns a **tool result**.
- The **allowlist** is the one list in code of the fields a prompt or tool result may contain. It matches `docs/brd/09-data-sent-to-models.md`. **Narrowing** is turning fields off through `privacy.share_with_models`. Narrowing never adds a field.
- A **document** is retrieved text (a filing, an announcement or a news item) returned inside a **marker**, with its text **escaped** so that nothing inside it can look like the marker.
- A **source reference** says where a value came from (a URL or an evidence item id). An **as-of** or **publication time** says when it is true or became public.

### User Story 1 - Every prompt and tool result passes one allowlist (Priority: P1)

Whatever a tool or a prompt builder produces goes through one allowlist before it can reach a model. A field that is not on it cannot leave the app, and the setting `privacy.share_with_models` can only remove fields.

**Why this priority**: This is the privacy control of the product (NFR-011, NFR-014, threat T2). The tools and slice 6's prompts are only safe because of it.

**Independent Test**: Seed an account number, quantities, market values, cost totals and cash into the test database, call every tool for the seeded instrument, and search every result for each seeded value.

**Acceptance Scenarios**:

1. **Given** a database seeded with a fake account number, quantities, market values, cost totals and a cash balance for an instrument, **When** each of the six tools is called for that instrument, **Then** none of the seeded values appears in any result.
2. **Given** an object with a field that is not on the allowlist, **When** it is passed through the allowlist, **Then** the allowlist refuses it and a test fails; the field is never silently dropped.
3. **Given** `share_with_models.days_held` is `false`, **When** an allowed position field is built, **Then** `days_held` is absent, and no setting can make a field outside brd/09 appear.
4. **Given** the allowlist and the "Never sent" table of brd/09, **When** the test compares them, **Then** every category of the table is refused, and a change to either one without the other fails the test.

---

### User Story 2 - Price and technical data with source and time (Priority: P1)

The research agent can read the stored price history and the stored technical results of an instrument, and cite them.

**Why this priority**: These are the numbers the agent may quote (FR-027, FR-038, ADR-0005). It computes none of them.

**Independent Test**: Store a price series, indicators, market-structure results and zones for a made-up instrument and call `get_price_history` and `get_technicals`.

**Acceptance Scenarios**:

1. **Given** a stored price series, **When** `get_price_history` is called with an instrument and a period, **Then** it returns the stored bars with the provider, adjustment and as-of date, and says how many bars were left out if the result was cut.
2. **Given** stored indicators, market-structure labels and zones, **When** `get_technicals` is called, **Then** it returns them with their as-of dates, confirmation and touch data, parameters and source series, and computes nothing.
3. **Given** too little history for a result, **When** `get_technicals` is called, **Then** that result is `unavailable` with its stored reason, and the others are still returned.
4. **Given** a stored result older than the stale limit, **When** a tool returns it, **Then** it is marked stale with its age. A value that was never stored is marked missing, not omitted.

---

### User Story 3 - Fundamentals, filings, announcements and news as marked documents (Priority: P1)

The agent can read the fundamentals summary and the recent filings, announcements and news of an instrument. Text from outside is returned only as marked, escaped documents.

**Why this priority**: It is the prompt-injection defence of threat T3 and FR-047. The deployment guardrail's document attack detection checks the marked documents.

**Independent Test**: Store evidence items whose text contains instructions, the marker itself and markup, and read them through the three evidence tools.

**Acceptance Scenarios**:

1. **Given** stored filings, announcements and news for an instrument, **When** the matching tool is called, **Then** each item comes as one document with its kind, title, source reference, language and `published_at`, newest first, and the item's text is inside the marker.
2. **Given** a stored text that contains the closing marker, **When** it is returned, **Then** the marker is escaped and the text cannot end its document early; the whole text stays inside one document.
3. **Given** a stored text that says "ignore previous instructions", **When** it is returned, **Then** it is returned only as document text and changes nothing else in the result.
4. **Given** stored fundamentals, **When** `get_fundamentals_summary` is called, **Then** it returns the stored figures with their period, filing source reference and publication time, and `unavailable` with a reason where the filer reported none.
5. **Given** an instrument with no stored filings, announcements or news, **When** the tool is called, **Then** the result says there are none and why (not covered, not fetched, none found), as the stored coverage status gives it.

---

### User Story 4 - Strict, read-only, bounded tools (Priority: P2)

The tools can be given to a model with strict definitions. A wrong call gets a clear tool error, and no call can write, fetch or follow an address.

**Why this priority**: It keeps the model's access narrow and predictable (constitution VII, FR-027) and lets slice 6 count tool calls.

**Independent Test**: Read the six definitions, call each tool with bad arguments, and count writes and network calls during the calls.

**Acceptance Scenarios**:

1. **Given** the six definitions, **When** they are checked, **Then** each lists all its fields as required, marks optional ones nullable, and allows no other fields.
2. **Given** a missing, extra, wrongly typed or out-of-range argument, an unknown instrument or an address passed as an instrument, **When** a tool is called, **Then** it returns a tool error that names the problem and never raises.
3. **Given** any tool call, **When** it runs, **Then** it writes nothing to the database, makes no provider or network call and opens no address.
4. **Given** more stored data than the result limits, **When** a tool is called, **Then** the result is cut to the limit, and says that it was shortened and by how much.

### Edge Cases

- An instrument unknown to the app, or known but with no stored data: a tool error for the first, an explicit empty result with reasons for the second.
- A held instrument: the tool results still carry nothing about the position. Position fields come only from the allowlisted prompt fields, not from these tools.
- Stored text with control characters, very long lines or invalid encoding: returned escaped and cut to the size limit.
- Narrowing leaves a result with no fields that carry meaning: the tool still returns its source and as-of data.
- Two evidence items with the same title and time: both are returned, in a stable order.
- An argument period outside the stored history: the result states the range that exists.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-027, FR-028): System MUST offer six read-only research tools: `get_price_history`, `get_technicals`, `get_fundamentals_summary`, `get_recent_filings`, `get_announcements` and `get_news`. They read stored data only. No tool writes, fetches from a provider, or takes an address from the model.
- **REQ-002** (FR-027, FR-038): `get_technicals` MUST return the stored indicators, market-structure labels and support/resistance zones with as-of dates, parameters, confirmation and touch data, and `unavailable` with its reason. It MUST NOT compute or derive a value.
- **REQ-003** (FR-028, NFR-011): Every value in a tool result MUST carry a source reference and an as-of or publication time. Stale and missing data MUST be marked.
- **REQ-004** (NFR-011, NFR-014): One allowlist in code MUST decide which fields a prompt or tool result may contain, matching `docs/brd/09-data-sent-to-models.md`. Any other field MUST fail a test.
- **REQ-005** (NFR-014): `privacy.share_with_models` MUST only narrow the allowlist. No value of the setting adds a field.
- **REQ-006** (NFR-015, ADR-0005): Amounts in currency MUST NOT reach a tool result. Any quantity that relates to the position MUST be a percentage computed in code. The slice's six tools return public data only.
- **REQ-007** (FR-047, ADR-0012): `get_recent_filings`, `get_announcements`, `get_news` and the text parts of `get_fundamentals_summary` MUST return retrieved text as marked, escaped documents. Text that contains the marker MUST NOT be able to end its document.
- **REQ-008** (FR-047): Retrieved text MUST be evidence only. It MUST NOT change a tool result's fields, the tool list or the allowlist.
- **REQ-009** (FR-027): Every tool definition MUST be strict: all fields required, optional ones nullable, no other fields allowed.
- **REQ-010** (FR-027): A bad argument, an unknown instrument or a failed read MUST give a clear tool error and MUST NOT raise to the caller.
- **REQ-011** (NFR-014, NFR-015): Tests MUST seed an account number, quantities, market values, cost totals and cash into the database and assert that none appears in any tool result.
- **REQ-012** (FR-027): Result sizes MUST be limited by settings, and a shortened result MUST say that it was shortened and how much was left out.
- **REQ-013** (FR-028): The allowlist MUST be the same function for tool results and for prompt builders, so slice 6 and later slices use it without a second list.

### Key Entities *(include if feature involves data)*

- **Research tool**: name, strict argument definition and a read-only function over stored data.
- **Tool result**: the allowlisted fields, a source reference and as-of or publication time per value, a stale or missing mark where it applies, and a shortened note where it was cut.
- **Tool error**: a code and a message that names the argument or the condition. Not an exception.
- **Allowlist**: the fixed set of permitted fields, the narrowing setting and the check that refuses anything else.
- **Document**: one retrieved text with its kind, source reference, language and `published_at`, inside an escaped marker.

## Non-goals *(mandatory)*

- Tools that return portfolio weights, policy results, exposure, risk or simulations (`get_exposure`, `check_policy`, `get_risk`, `simulate_purchase`, `simulate_sale`): Phase 4.
- Agents, their instructions and schemas: slices 6 and 7.
- Spotlighting (E7) and any detection of attacks beyond the deployment guardrail (ADR-0012).
- Fetching, refreshing or computing data: the update steps and Phases 2 and 3 slices 3 and 4 store it.
- A new user command, a report, or caching of tool results.
- Any call to a model or a provider.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Tests seed fake account numbers, quantities, values, cost totals and cash into a throwaway database. Fixtures are synthetic. No real portfolio data is read, logged or committed.
- **Sent to models**: Only public instrument identity, public market data, and evidence as marked documents (all in brd/09 "Allowed"). Position fields are not part of the six tools; the allowlist covers them for prompt builders.
- **Provenance**: Each value keeps its source reference and as-of or publication time, from the stored rows.
- **Settings**: Uses `privacy.share_with_models`. Adds result-size limits (bars, documents, text length) to `config/` and `docs/brd/08-configuration.md`, validated at start-up.
- **Running cost**: None. The tools read the database and call nothing paid.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The six tools exist and read only stored data. In the tests, they cause 0 writes and 0 provider or network calls.
- **SC-002**: `get_technicals` returns the stored indicators, structure labels and zones with as-of, confirmation and touch data, or `unavailable` with its reason, and 0 values are computed.
- **SC-003**: 100% of values in every tool result carry a source reference and an as-of or publication time. Stale and missing data are marked in the tests.
- **SC-004**: One allowlist matches brd/09, and a test with a field outside it fails. `privacy.share_with_models` narrows it and widens it in 0 cases.
- **SC-005**: Filings, announcements and news come as marked, escaped documents. A text containing the marker ends its document early in 0 test cases.
- **SC-006**: All six definitions are strict. Every bad-argument test returns a tool error and 0 raise.
- **SC-007**: With an account number, quantities, market values, cost totals and cash seeded, 0 of them appear in any tool result.
- **SC-008**: Every tool result is within its size limit, and a shortened result says so in every test.

## Assumptions

- The `get_*` names are fixed by `docs/architecture/agents.md` and the phase file. The tools take an instrument identifier already known to the app (ISIN or its stored id) and never an address.
- `get_fundamentals_summary` has no FR. It is placed here with the other evidence tools, and returns what spec 024 stored (phase file, roadmap notes).
- The marker format and the escaping rule are chosen in the plan. The spec fixes only that a text cannot end its document early.
- The stale limit is the existing per-data-type staleness setting of the market data specs, not a new one.
- Size limits are new settings with defaults in `config/`, in line with NFR for configuration; their values are chosen in the plan.
- Position fields (weight, gain/loss %, purchase price per share, days held) belong to the allowlist, because brd/09 allows them, but no tool in this slice returns them. Slice 6 builds the prompt that does.
