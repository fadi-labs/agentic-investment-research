# Feature Specification: News, Filings and Announcements in Status

**Feature Branch**: `feat/spec-038-status-evidence-section`

**Created**: 2026-12-25

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: the maintainer's request of 2026-12-25, after the first real run of spec 037 | **BRD**: FR-085, FR-012, FR-083 (supporting) | **ADRs**: ADR-0013

**Input**: User description: "Add one section to the status report (status and status --report) showing, per instrument and kind (filings, announcements, news), the data source, the status, when it was last fetched, a history column with the oldest and newest stored item and a count, and a short reason for any issue. Holdings first, watchlist after. Built from stored data only: status sends no requests. A market with no source for a kind gets a row that says so. The \"Not checked\" date ranges are not shown."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. What reaches logs is test-first (constitution, principle II).

## User Scenarios & Testing *(mandatory)*

`import` fetches filings, announcements and news, but its output only counts them. It does not say which instrument has a problem, and `status` says nothing about them.

### User Story 1 - See what each instrument has, and why not (Priority: P1)

The investor runs `status` and sees, for each holding and watchlist instrument and each kind, the source, the state, when it was last fetched and a short reason when something is missing.

**Why this priority**: It answers which instrument a count such as "1 not fetched (company not found)" is about.

**Independent Test**: With stored synthetic fetch results, run `status` and read the section.

**Acceptance Scenarios**:

1. **Given** a holding and a watchlist instrument, **When** the user runs `status`, **Then** the section has one table each for filings, announcements and news, with one row per instrument, holdings first.
2. **Given** an instrument whose last fetch succeeded, **When** the user runs `status`, **Then** its row names the source, the state `fetched` and the date.
3. **Given** a US instrument whose company was not found, **When** the user runs `status`, **Then** its filings row names that instrument with `not fetched` and the reason.
4. **Given** a market with no source for a kind, or one the source does not serve, **When** the user runs `status`, **Then** the row says `not covered` with the reason.
5. **Given** a fetch that failed after an earlier success, **When** the user runs `status`, **Then** the row says `failed` with the reason and keeps the date of the earlier success.
6. **Given** a last success older than `rules.max_lookback_days`, **When** the user runs `status`, **Then** the row says `old`.
7. **Given** a provider that is off, or lacks its key or contact, **When** the user runs `status`, **Then** the row says `off` with the setting to change.
8. **Given** an instrument marked as an ETF, **When** the user runs `status`, **Then** its filings row says `not covered` with the reason that funds have no company filings.
9. **Given** the same instrument, **When** the user runs `import`, **Then** no filings request is made for it and it is counted as not fetched with that reason.

---

### User Story 2 - See how far back the stored history goes (Priority: P1)

Each row shows the oldest and newest stored item and how many there are.

**Why this priority**: The investor judges whether there is enough to decide on a buy.

**Independent Test**: Store synthetic items with known dates and compare the column.

**Acceptance Scenarios**:

1. **Given** stored items for an instrument and kind, **When** the user runs `status`, **Then** the history reads from the oldest to the newest publication date, with the count.
2. **Given** none, **When** the user runs `status`, **Then** the history reads `none`.
3. **Given** a row whose last fetch failed or whose provider is off, **When** items are stored from before, **Then** their history is still shown.

---

### User Story 3 - The same section in the report (Priority: P2)

`status --report` writes the section to `status.md`.

**Why this priority**: The report is what the investor keeps.

**Independent Test**: Write the report and compare its rows with the terminal's.

**Acceptance Scenarios**:

1. **Given** the same stored data, **When** the user runs `status --report`, **Then** the report holds the same rows and values.
2. **Given** the section cannot be read, **When** the user runs either command, **Then** the section says it failed and every other section still shows.

### Edge Cases

- No holdings and no watchlist: the section says there is nothing to show.
- Never fetched and nothing stands in the way: the row says `never fetched`.
- Items without a publication time are counted; the dates come from the others, and with none dated the column shows the count only.
- A US watchlist instrument without a ticker: `not fetched`, with "no ticker" as the reason.
- An instrument both held and watched appears once, with the holdings.
- A shared announcement feed that failed marks every instrument that depends on it.
- A setting changed since the last run (a provider switched off or on): the row follows today's settings.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001**: `status` and `status --report` MUST show one section with a table for each kind (filings, announcements, news) and a row per instrument in each, for the instruments `import` fetches these for.
- **REQ-002**: In each table, holdings MUST come before watchlist instruments.
- **REQ-003**: Each row MUST show the instrument, the source (or none), the state, the date of the last successful fetch (or never), the history and, unless the state is `fetched`, a short reason.
- **REQ-004**: The state MUST be one of `fetched`, `old`, `not fetched`, `failed`, `never fetched`, `off`, `not covered`. `old` means a last success more than `rules.max_lookback_days` ago with no newer problem.
- **REQ-005**: The history MUST give the oldest and newest publication date and the number of stored items of that instrument and kind.
- **REQ-006**: The section MUST be built from stored data and settings only. `status` sends no request and changes nothing.
- **REQ-007**: The section MUST have its own failure boundary.
- **REQ-008**: Logs MUST NOT hold a name, ticker, title or text from this section.
- **REQ-009**: Company filings and fundamentals MUST NOT be asked for an instrument marked as an ETF. `import` and `status` MUST give the same reason. An instrument without a type is treated as today. Announcements and news are unchanged.

### Key Entities

- **Evidence row**: instrument, kind, source, state, reason, last success, oldest and newest date, count. Derived when shown, not stored.

## Non-goals *(mandatory)*

- The "Not checked" date ranges of `import`: they are not stored.
- Fetching, retrying or repairing anything from `status`.
- Titles, links or text of the items, and lists of fundamentals figures.
- New providers or kinds, and benchmarks or sold instruments.
- A database change.
- Fund documents, and guessing that an instrument is an ETF.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The section names held and watched instruments, as `status` does today. It shows no quantity, value or account. The report stays in the local reports folder.
- **Sent to models**: None. Nothing is sent anywhere.
- **Provenance**: Each row names its source and the date of the last successful fetch.
- **Settings**: `rules.max_lookback_days`, `evidence.*`, `providers.*`. No new setting.
- **Running cost**: None.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every "not fetched" or "failed" count that `import` prints, the investor can name the instrument from `status`.
- **SC-002**: 100% of holdings and watchlist instruments have a row for each of the three kinds.
- **SC-003**: `status` sends 0 requests.
- **SC-004**: The terminal and the report agree on every row.

## Assumptions

- The filings row covers filings and fundamentals: the history counts filing documents, and a fundamentals problem appears as its reason.
- "Holdings" and "watchlist" mean what `import` uses today.
- Dates are calendar days in UTC, as elsewhere.
- The history shows what is stored. It does not claim that every day between was checked.
