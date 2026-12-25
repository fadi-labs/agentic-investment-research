# Feature Specification: Shared Update Step

**Feature Branch**: `feat/spec-037-shared-update-step`

**Created**: 2026-12-24

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 4, slice 4 in `docs/phases/phase-04-portfolio-aware-assessment.md` | **BRD**: FR-085, FR-009, FR-012, FR-014, FR-026, NFR-020 | **ADRs**: ADR-0013, ADR-0018

**Input**: User description: "Phase 4, slice 4 \"Shared update step\" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the one update use case that allocate, sell-check and later run start with: import new broker files, then fetch prices, FX, filings, announcements and news since each source was last fetched successfully, at most rules.max_lookback_days back, holdings first when a rate limit binds, storing nothing twice and reporting the period checked and any gap. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-085, FR-009, FR-012, FR-014, FR-026, NFR-020, ADR-0013, ADR-0018."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

Today `import` reads broker files and updates prices and exchange rates. Filings, announcements and news can be fetched, but no command does it. This slice makes one update step that does all of it. `import` runs and shows it until `allocate`, `sell-check` and `run` start with it.

### User Story 1 - One step brings everything up to date (Priority: P1)

The investor runs `import`. New broker files are stored, then prices, exchange rates, filings, announcements and news are fetched for what they hold and watch. The output says which period was checked.

**Why this priority**: Every later command assesses on this information. Without it, research has no filings or news.

**Independent Test**: Run `import` with a new synthetic broker file and recorded provider answers, then check what is stored and printed.

**Acceptance Scenarios**:

1. **Given** a new broker file, a holding and a watchlist instrument with all providers enabled, **When** the user runs `import`, **Then** the file is imported first, and then prices up to each market's last close, exchange rates, filings, announcements and news are fetched and stored for both instruments, the new holding included.
2. **Given** no new broker file, **When** the user runs `import`, **Then** all fetching still happens.
3. **Given** a source last fetched successfully 3 days ago and `rules.max_lookback_days` of 14, **When** the step runs, **Then** that source is asked from the date of that fetch, and the output names that period.
4. **Given** a source never fetched before, **When** the step runs, **Then** it is asked `rules.max_lookback_days` back (filings and fundamentals: `evidence.lookback_days`) and no gap is named.
5. **Given** a US watchlist instrument that was never held and whose entry has a `ticker`, **When** the step runs, **Then** its filings are matched and its news is asked for by that ticker.

---

### User Story 2 - Nothing twice, and gaps are visible (Priority: P1)

The investor runs the step as often as they like. Nothing is duplicated. After a long break, the output names the period that was not checked.

**Why this priority**: A silent gap would make later research look complete when it is not.

**Independent Test**: With a frozen clock, run the step twice, then advance the clock beyond the look-back and run again.

**Acceptance Scenarios**:

1. **Given** a finished update and nothing new at the providers, **When** the step runs again, **Then** no broker row, price, rate, filing, figure, announcement or news item is stored a second time.
2. **Given** a stored price and a newer market close since, **When** the step runs, **Then** the newer close is fetched and the older price is not presented as current.
3. **Given** a source last fetched successfully 20 days ago and a look-back of 14, **When** the step runs, **Then** it is asked 14 days back and the output names the 6 days not checked, with the source.
4. **Given** a feed or news answer that does not reach back to the start of the period, **When** the step runs, **Then** the uncovered part is named as a gap.

---

### User Story 3 - A failing or limited source does not spoil the rest (Priority: P2)

One provider is down or out of requests. The others are still fetched, the output says what was not, and the next run picks up from where that source last succeeded.

**Why this priority**: Free providers fail and limit often.

**Independent Test**: Replay a failure and a rate limit for one source and check the others, the stored last success and the next run's period.

**Acceptance Scenarios**:

1. **Given** the news provider fails, **When** the step runs, **Then** filings, announcements, prices and rates are still fetched, and the output says news failed and why.
2. **Given** a source that failed or was not fetched, **When** the step runs again, **Then** its period starts at its earlier successful fetch, not at the failed attempt.
3. **Given** a rate limit that allows fewer requests than are due, **When** the step runs, **Then** every holding is requested before any watchlist instrument, and the output counts what was not fetched.
4. **Given** one kind of update stops with an unexpected error, **When** the step runs, **Then** the imports stay stored, the other kinds still run, and only the error's type and place are logged.

### Edge Cases

- An instrument added to holdings or watchlist since the last run has never been checked: it looks back the full period, also where one feed serves several instruments. The look-back limit names no gap for it. Days of its period that a provider's answer could not reach are named for it.
- A provider that is off (`evidence.enabled_providers`), has no key or contact, or does not cover a market is reported with that reason. It is not a gap and nothing is sent. When it is switched on, it continues from its last success, and a gap is named if that is too old; without one it counts as never fetched.
- Two runs on the same day: the period includes the day of the last success again, and known items are not stored again.
- A last success later than the current time (clock changed) is treated as fetched now, never as a period in the future.
- An item without a publication time keeps the reason it has none, as today.
- No holdings and no watchlist: files are imported and the output says there is nothing to fetch.
- A US watchlist entry without a `ticker`, for an instrument no broker file names, gets no filings or news, and they are counted as not fetched with a reason.
- A second update while one is running prints `Another import is running.`

## Clarifications

### Session 2026-12-24

- Q: How far back does the first filings fetch go? A: `evidence.lookback_days` (400) on an instrument's first fetch, like the price history backfill; after that since the last success, at most `rules.max_lookback_days`. FR-085's "also on the first run" no longer covers filings, so this slice adds a decision-log row and corrects FR-085 and `docs/brd/08-configuration.md`.
- Q: A watchlist entry has no ticker, so a US instrument that is only watched gets no filings or news. How is that solved? A: A watchlist entry takes an optional `ticker`. The investor needs filings and news on the watchlist to decide what to buy.
- Q: A shared feed does not reach back to the start of a new instrument's period. Is that a gap for it? A: Yes, those days were not checked for it. A gap is never counted for an instrument that was already checked on those days. Periods are whole days, so the day of the last success may still be named when the answer does not reach the start of it.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-085, FR-009): System MUST provide one update step that first imports new broker files and resolves instruments, then updates prices, price history, exchange rates, indicators and structure, filings and fundamentals, announcements and news. Later commands MUST be able to run the same step and get its result without printing it.
- **REQ-002** (FR-009): `import` MUST run the whole step and show its result.
- **REQ-003** (FR-085): Filings, announcements and news MUST be fetched for holdings and watchlist instruments. An instrument imported in this run MUST be included.
- **REQ-004** (FR-085): System MUST keep the time of the last successful fetch per source, and per instrument where a source is asked per instrument. A failed or skipped fetch MUST NOT move it.
- **REQ-005** (FR-085): Announcements and news MUST be asked from the date of the last successful fetch, and never further back than `rules.max_lookback_days`, also on the first fetch.
- **REQ-006** (FR-085): The first successful fetch of an instrument's filings and fundamentals MUST cover `evidence.lookback_days` (400). Later fetches MUST start at the date of the last successful one and go back at most `rules.max_lookback_days`, with a gap named when that limit cuts the period. A failed or skipped first fetch leaves the instrument not yet fetched.
- **REQ-007** (FR-085, FR-026): Prices and exchange rates MUST be fetched up to each market's last close. The history backfill they already have (FR-026) is not cut to the look-back.
- **REQ-008** (FR-085, FR-014): A rerun with nothing new MUST store nothing twice. A cached price MUST NOT be reused once a newer close is available.
- **REQ-009** (FR-085): The output MUST name the period checked for each kind of source.
- **REQ-010** (FR-085): The output MUST name each gap: the days between a last success and the start of the period when the look-back limit cut it, and any part of a period that a provider's answer could not reach. A gap MUST count only the instruments that were not checked on the days it names, the day of the last success excepted (see Clarifications).
- **REQ-011** (FR-085, FR-014): Where a rate limit binds, holdings MUST be requested before buy candidates (the watchlist). The existing price order (holdings, benchmarks, watchlist) stays.
- **REQ-012** (NFR-020): Every external call MUST keep its timeout, bounded retries and explicit state and reason.
- **REQ-013** (NFR-020, supporting): Each kind of update MUST have its own failure boundary. It says that it failed and never hides another's result or undoes the imports. A source failure does not change the exit code.
- **REQ-014** (FR-012): Every stored item MUST keep its source, the time it became public and the time it was retrieved.

- **REQ-015** (FR-085): A watchlist entry MUST accept an optional `ticker`, used for its instrument when no broker file gives one. A ticker from a broker file wins.

### Key Entities

- **Fetch attempt**: per subject and source, the latest attempt, its state and reason, and the time of the last successful one.
- **Update result**: what was imported, and per kind of source the counts, states, period checked and gaps.
- **Evidence item** and **fundamental**: as in `docs/architecture/domain-model.md`, unchanged.

## Non-goals *(mandatory)*

- Event detection and triggers (FR-030 to FR-035, Phase 5).
- Run step state and resuming (FR-086, Phase 5).
- The database backup before the first update of a day (NFR-023, Phase 5).
- `allocate`, `sell-check` (slices 6 and 7) and `run`.
- New providers, or new kinds of information.
- Fetching anything for benchmarks or sold instruments beyond what is fetched today.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Broker files and holdings, handled as today. Providers are sent only public listing identifiers and dates, never quantities, values or accounts, and no request reveals a transaction date. Logs hold counts, provider names, states, reasons and durations only.
- **Sent to models**: None. The step calls no model.
- **Provenance**: Source, publication time and retrieval time on every item and rate (FR-012, ADR-0013).
- **Settings**: `rules.max_lookback_days`, `evidence.*`, `providers.*`, `watchlist`. No new business value outside settings.
- **Running cost**: No model cost. Free provider plans; their rate limits and budgets cap the requests. `import` now sends more requests and takes longer.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: One command brings all six kinds (broker files, prices, exchange rates, filings, announcements, news) up to date for every holding and watchlist instrument that a provider covers.
- **SC-002**: A second run with nothing new stores 0 items.
- **SC-003**: 100% of gaps longer than the look-back are named in the output with their source and dates, and every run names the period checked.
- **SC-004**: With one source failing, all other sources are still fetched, and the failed source's last success is unchanged.
- **SC-005**: Under a binding rate limit, no watchlist instrument is requested while a holding is still waiting.

## Assumptions

- "Since last fetched" is by calendar day, the day of the last success included.
- "Buy candidates" are the watchlist instruments; this slice ranks nothing.
- `import` always runs the whole step; there is no option to skip the evidence fetch.
- The progress display and `--retry-failed` of `import` keep working; `--retry-failed` still concerns prices only.
- The period and gaps are shown from the run's result and are not stored for `status`.
