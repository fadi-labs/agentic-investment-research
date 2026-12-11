# Feature Specification: ISIN required on import

**Feature Branch**: `feat/spec-011-strict-isin-import`

**Created**: 2026-12-11

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Maintainer request on 2026-12-11, following Phase 2 slice 3 (spec 010). Slice 3a in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-006, FR-007 | **ADRs**: ADR-0005

**Input**: User description: "Some holdings (at least for Nordnet) do not have ISIN numbers. Make the importer show an error and not import the file until the user fixes them. In the transactions file all rows have an ISIN apart from interest, withdrawal and deposit, which must not block importing. Errors include links that help find the missing values, such as https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt and https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt and sources for Danish and European instruments." Agreed in conversation: the fix is an instrument override (spec 010), never an edit of the broker's export.

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: a refused file storing nothing and staying in the import folder, a cash movement never blocking, an override or a transaction fill unblocking a row, and the refusal message naming no value in logs.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 008, 009 and 010 keep their meaning: **mapping**, **holding row**, **transaction**, **import batch** (the files one `import` run reads), **override**, **matching text**, **ISIN fill** (spec 010 REQ-005). New here:

- A row has an **ISIN gap** when it has no valid ISIN (blank, or failing the check digit) and none of these gives one: an override that matches the row by name or ticker and sets `isin`; the ISIN fill from the same account's transactions, counting both stored transactions and those in the same import batch.
- A transaction **must carry an ISIN** when its type is buy, sell, dividend, split or corporate_action: the types brd/07 already says need an ISIN, ticker or name. Every other type, such as interest, deposit, withdrawal, fee and tax, never has an ISIN gap, whatever the broker writes.
- A **lookup link** is a web address in the settings, with a short label, where the investor can look up a missing ISIN or exchange.

### User Story 1 - A holdings export with a missing ISIN is refused until fixed (Priority: P1)

When a holdings export has a row with an ISIN gap, `import` stores nothing from that file, leaves it in the import folder and says which rows need an ISIN and how to give one. After the investor adds the override, the next `import` imports the file.

**Why this priority**: a holding without an ISIN cannot become an instrument, so it cannot be priced or valued (spec 010). Stopping at import makes the gap impossible to miss.

**Independent Test**: Put a synthetic holdings export with one blank-ISIN row in the import folder, run `import`, check nothing is stored and the file stays; add the suggested override, run `import` again, check the file is imported.

**Acceptance Scenarios**:

1. **Given** a holdings export with one row whose ISIN is blank, and no override or transaction that gives one, **When** `import` runs, **Then** nothing from that file is stored, the file stays in the import folder untouched (not moved to `failed/`), the message lists the row and the override to add, and the command exits non-zero.
2. **Given** the same file, **When** the investor adds the override the message suggested (with a real ISIN in place of the placeholder) and runs `import` again, **Then** the file is imported and the row resolves to an instrument with that ISIN.
3. **Given** a holdings row whose ISIN fails the check digit, **When** `import` runs, **Then** it is an ISIN gap like a blank one.
4. **Given** a holdings row with a blank ISIN whose name matches transactions of the same account carrying exactly one ISIN in the row's currency, stored before or in the same import batch, **When** `import` runs, **Then** the file is imported and the row is not listed.
5. **Given** a holdings row with a blank ISIN whose name matches transactions with two different ISINs, **When** `import` runs, **Then** it is an ISIN gap, and the message says two ISINs fit and that the override decides.
6. **Given** several files in one import batch and one refused holdings export, **When** `import` runs, **Then** the other files are imported as usual and the summary names the refused file.
7. **Given** a holdings export with several rows with ISIN gaps, **When** `import` runs, **Then** all of them are listed in one message, not one per run.

---

### User Story 2 - Cash movements never block a transactions export (Priority: P1)

A transactions export is refused only for rows that must carry an ISIN. Interest, deposits, withdrawals and other cash rows are imported without one.

**Why this priority**: every transactions export has cash rows without an ISIN; refusing them would block every import.

**Independent Test**: Import a synthetic transactions export where only interest, deposit and withdrawal rows lack an ISIN; then one where a buy lacks one.

**Acceptance Scenarios**:

1. **Given** a transactions export whose interest, deposit and withdrawal rows have no ISIN, and every buy, sell and dividend has one, **When** `import` runs, **Then** the file is imported.
2. **Given** a transactions export with a buy whose ISIN is blank and no override matching its name or ticker, **When** `import` runs, **Then** nothing from that file is stored, the file stays in the import folder, the message lists the row and the override to add, and the command exits non-zero.
3. **Given** a corporate action or spin-off row with a ticker but no ISIN (such as the planted `SYNSP` row of the Nordnet samples), **When** `import` runs, **Then** it is an ISIN gap; **When** an override `{match: {ticker: SYNSP}, isin: …}` is added, **Then** the file is imported.
4. **Given** a row whose broker type maps to a cash type in one broker's mapping, **When** the same rule is applied to another broker, **Then** the decision depends only on the canonical type, never on the broker's own wording.
5. **Given** a fee or tax row that carries a ticker but no ISIN, **When** `import` runs, **Then** it does not block (its type is not one that must carry an ISIN).

---

### User Story 3 - The message helps find the missing ISIN (Priority: P2)

The refusal message gives, for each gap, everything needed to fix it without guessing: what the broker gave, the override to paste, the file to paste it into, and where to look the value up.

**Why this priority**: refusing without a way forward would stop the investor; the fix should take one lookup and one paste per instrument.

**Independent Test**: Trigger a refusal and compare the message with the contract; follow it literally and import again.

**Acceptance Scenarios**:

1. **Given** a refused file, **When** the message is printed, **Then** each gap shows once per instrument (rows with the same broker name, ticker and currency are grouped, with the row count): the file name, the broker's name, ticker and currency as the export gives them, the reason (`missing ISIN`, `invalid ISIN`, `two ISINs fit`), and an override entry to paste with a placeholder for the ISIN.
2. **Given** the active profile, **When** the message names where to add the override, **Then** it names the file the settings are actually read from for that profile, as `status` does (spec 010).
3. **Given** the lookup links in the settings, **When** the message is printed, **Then** it lists each link once, after all gaps, with its label.
4. **Given** the shipped settings, **When** a refusal message is printed, **Then** it lists the Nasdaq US symbol lists (`nasdaqlisted.txt` and `otherlisted.txt`, labelled as giving symbols and exchanges but not ISINs), a European register of ISINs, and the Nasdaq Nordic and Xetra instrument lists.
5. **Given** the investor removes or changes the links in their own settings, **When** a refusal message is printed, **Then** it shows their links, or no links section when the list is empty.

---

### User Story 4 - Nothing private reaches the logs (Priority: P2)

Names, tickers and ISINs may be shown in the terminal to the investor, but logs and traces of a refused import hold only counts.

**Why this priority**: the project never logs holdings (brd/09, NFR-081).

**Independent Test**: Plant names and tickers in a refused file and search every log record and span.

**Acceptance Scenarios**:

1. **Given** a refused file, **When** `import` logs and traces the run, **Then** they hold the number of refused files and of ISIN gaps, and no name, ticker, ISIN, file name or account reference.

### Edge Cases

- **A row already stored before this change**: stored rows are never re-checked or removed; their gaps stay visible in `status` (spec 010).
- **The same file is put back after a refusal without a fix**: it is refused again with the same message; nothing is stored.
- **An override that matches the row but sets no `isin`** (only `type`, say): it does not close the gap.
- **An override by name for a holding and the same name in transactions**: the override's ISIN wins, as in spec 010.
- **A holdings export with an empty market but a valid ISIN**: not refused; a missing exchange is not an ISIN gap and is handled by `status` (spec 010).
- **A header-only holdings export**: has no rows, so no gaps; imported as before (spec 009).
- **A transactions export in the same batch that is itself refused**: its rows do not fill holdings ISINs, because nothing from it is stored.
- **Two overrides that match one row and give different ISINs**: the row is an ISIN gap with reason `conflicting_overrides`, for a holding and a transaction alike; the message asks the investor to keep one. Two that give the same ISIN close the gap.
- **A transactions file of another account in the same batch**: its rows do not fill holdings ISINs, because it is held for another account and nothing from it is stored as the account's.
- **A file that is already imported** (`duplicate`): it is not checked again.
- **No terminal**: the message is the same; the command never asks for an ISIN.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-006, FR-007): `import` MUST check every holdings export and transactions export for ISIN gaps after all files of the import batch are read and before any of them is stored, so that a transactions file in the same batch can fill a holdings ISIN.
- **REQ-002** (FR-006): A holdings row MUST have an ISIN gap when it has no valid ISIN, no override matching it by name or ticker sets `isin`, and the ISIN fill (spec 010 REQ-005) over the account's stored transactions and the batch's accepted transactions gives no single ISIN. A transactions file of the batch is accepted only when its account references agree with the stored account reference and with those of the other files of the same broker in the batch. A row whose matching overrides set two or more different ISINs MUST also have an ISIN gap, with reason `conflicting_overrides`; overrides that agree on the ISIN close it.
- **REQ-003** (FR-006): A transaction MUST have an ISIN gap only when its canonical type is buy, sell, dividend, split or corporate_action, it has no valid ISIN, and no override matching it by name or ticker sets `isin`. Overrides matching it that set two or more different ISINs MUST NOT close the gap: it has reason `conflicting_overrides`. No other canonical type MUST ever have an ISIN gap. The decision MUST NOT depend on the broker's own type text.
- **REQ-004** (FR-007): A file with at least one ISIN gap MUST be refused: nothing from it stored, the file left in the import folder unchanged (not moved to `failed/` or `processed/`), and the command MUST exit non-zero after handling the other files, as for the other refusals of spec 009.
- **REQ-005** (FR-006): The refusal message MUST list every gap of every refused file, grouped per file and per instrument (broker name, ticker, currency), with the row count, the reason, an override entry to paste with a placeholder for the ISIN, and the file to paste it into, named as `status` names it for the active profile.
- **REQ-006** (supporting, brd/08): A new list of lookup links, each with a label and a web address, MUST be a setting, validated at start-up (a label of plain text and an `https` address), shipped with the defaults of User Story 3, scenario 4, and shown once at the end of every refusal message. An empty list MUST show no links section. The settings version MUST go up.
- **REQ-007** (brd/09, NFR-081): Logs and traces of `import` MUST hold only counts of refused files and ISIN gaps, never a name, ticker, ISIN, file name or account reference. The terminal message MAY name the broker's name, ticker and currency.
- **REQ-008** (FR-006): Rows stored before this change MUST NOT be re-checked or changed. `status` MUST keep listing their gaps as in spec 010.
- **REQ-009** (supporting): The synthetic samples, the demo portfolio and their tests MUST import with the overrides they need; the samples MUST keep at least one row with an ISIN gap per kind (blank, invalid, two ISINs fit, a corporate action) for the refusal tests.
- **REQ-010** (supporting): brd/07 (refusal rule), brd/08 (the lookup links setting, settings version), the README ("Fixing unresolved instruments") and the import contract MUST be updated to match.

### Key Entities

- **ISIN gap**: a row of a file being imported that must carry an ISIN and has none that the row, an override or the ISIN fill gives. Not stored; only reported.
- **Lookup link**: a label and an `https` address in the settings, shown in refusal messages.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every planted ISIN gap (blank, invalid, two ISINs fit, corporate action without ISIN), `import` stores 0 rows from the file, leaves it in the import folder, and exits non-zero.
- **SC-002**: Adding the override the message suggests (with a real ISIN) and running `import` once more imports each refused file, with no other step and no edit of the export.
- **SC-003**: A transactions export whose only rows without an ISIN are interest, deposits, withdrawals, fees and taxes imports with 0 refusals.
- **SC-004**: One `import` run lists 100% of the gaps of every refused file, so no gap is found only on a later run.
- **SC-005**: Planted names, tickers, ISINs and file names appear 0 times in log records and spans of a refused `import`.
- **SC-006**: The synthetic samples with their overrides, and the demo portfolio, import with 0 refusals.

## Assumptions

- **The fix is an override, never an edit of the export.** Editing a broker file breaks its hash and duplicate detection and would be needed again for every new export; the override in `instrument_overrides` (spec 010) is kept once.
- **The rule is always on.** There is no flag or setting to import a file with ISIN gaps; the maintainer asked for the import to be blocked until fixed.
- **Only the ISIN is required at import.** A missing exchange (unknown or empty market) or currency is still handled after import by `status` (spec 010), because the market map and overrides already cover it and the row's ISIN is the value the investor cannot derive.
- **The types that must carry an ISIN are those brd/07 already lists** (buy, sell, dividend, split, corporate_action). Fees and taxes: none appear in the maintainer's exports; they follow the type rule and never block. If a broker later ties fees to an instrument, that is a mapping change.
- **Transfers of securities** (`transfer_in`, `transfer_out`, such as the outgoing legs of a Nordnet exchange) do not block in this spec; they follow the type rule. Reconciliation (slice 6) shows any that matter.
- **The refused file stays in the import folder**, like the missing-date and account refusals of spec 009, because the fix is in the settings and the same file should then import.
- **The default lookup links** are public pages: the two Nasdaq US symbol lists, ESMA's register of financial instruments (FIRDS) for ISINs of instruments traded in the EU, including Danish ones, and the Nasdaq Nordic and Xetra instrument lists. The exact addresses are confirmed during planning. The Nasdaq US lists give symbols and exchanges but no ISINs, and their label says so.
- **A blank Nordnet holding ISIN is never filled from transactions.** Nordnet holdings give a name and its transactions give a ticker, and a name is never matched to a ticker, so no transaction fits; an override is the fix. The fill is exercised with the example broker, whose holdings and transactions both give name and ticker.
- **A gap may be reported before an account mismatch.** When two files of one batch carry different account references, the gaps of the files are found first and the account mismatch only when the file is stored; accepted.
- **A database error while loading the stored fill candidates** ends the whole `import` through the unexpected-error path instead of failing each file. Nothing is stored or moved at that point, so no data is at risk; accepted.
- **Added as slice 3a** of Phase 2 on approval (2026-12-11), depending on slice 3.
