# Feature Specification: Import command and ledger storage

**Feature Branch**: `feat/spec-009-import-ledger-storage`

**Created**: 2026-12-09

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 2 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-001, FR-002, FR-004, FR-005, FR-009 (`import` part), FR-081 (`import`, first part of `status`), NFR-013, NFR-022, NFR-055 | **ADRs**: ADR-0003, ADR-0011 | **Threats**: T13

**Input**: User description: "Phase 2, slice 2 "Import command and ledger storage" from docs/phases/phase-02-data-foundation.md. Make the import command read the import folder, detect broker and export kind from the header signature, and store immutable holdings snapshots and an append-only, de-duplicated transaction ledger in PostgreSQL, moving files to processed/ or failed/ with an error report. Add the domain entities, migration and repositories, the first part of the status command, retention of old export files, and a synthetic demo portfolio. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-001, FR-002, FR-004, FR-005, FR-009, FR-081, NFR-013, NFR-022, NFR-055, ADR-0011."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: de-duplication and idempotency, the all-or-nothing rule for a file, keeping the current snapshot, exact amounts and currencies through storage, the account check, retention deleting only what it should, and keeping values, file names and account numbers out of the database, error reports, logs and traces where this spec forbids them. Repositories and the import are tested against a real PostgreSQL (NFR-055).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. Terms from spec 008 keep their meaning: an **export**, its **kind** (`holdings` or `transactions`), a **mapping**, a **canonical row**, the **parser**, the **header signature** and `dedup_key`. New here:

- The **import folder** is `brokers.import_folder`. Only files directly in it are imported; subfolders, including `processed/` and `failed/`, are not searched. Hidden files (name starting with `.`) are ignored.
- A file is **recognised** when exactly one enabled mapping's kind has its header signature in the file's header row, read with that kind's encoding and header row (spec 008, User Story 6 defines "contains a signature").
- A file's **hash** is the SHA-256 of its bytes.
- An **error report** is a text file written beside a file moved to `failed/`, named after it with `.error.txt` added. It holds the broker, kind and mapping version where known, the reason, and each error with its row number, column and reason. It never holds a cell's content.
- The **current snapshot** of an account is its snapshot with the latest `as_of`; between snapshots with the same `as_of`, the one imported last.
- The **ledger** is all stored transactions. Two ledgers are **the same** when they hold the same transactions per account, compared on every canonical field and `dedup_key`, ignoring which file and when each row was imported.

Each file is handled on its own and in one database transaction: it is stored whole or not at all, and a failure in one file does not stop the others, except where a story says the command stops.

### User Story 1 - Import my Nordnet exports (Priority: P1)

The investor saves a Nordnet holdings export and a transactions export in the import folder and runs `import`. The holdings become a new snapshot, the transactions join the ledger, and both files move to `processed/`.

**Why this priority**: Every later slice works on stored snapshots and the ledger (FR-001, FR-002, FR-009).

**Independent Test**: With the synthetic Nordnet samples in a temporary import folder, an empty test database and one Nordnet account in `portfolio.accounts`, run `import` and read back what was stored.

**Acceptance Scenarios**:

1. **Given** the synthetic Nordnet holdings and transactions samples in the import folder, **When** `import` runs, **Then** each is recognised as `nordnet` and its kind, the holdings become one snapshot and the transactions become ledger rows, both files move to `processed/`, and the command exits 0 and prints, per file, the broker, kind, outcome and its new and duplicate row counts.
2. **Given** that import, **When** the stored rows are read back, **Then** every holding row and transaction row equals the parser's canonical row field by field, including each amount as an exact decimal with its currency, the reversal mark, `pair_ref`, `fx_rate` with its direction, `dedup_key` and the free text. Instrument hints (`isin`, `ticker`, `name`, `exchange`) are stored as the broker gave them, and no instrument is resolved.
3. **Given** a stored file, **When** its `ImportFile` is read back, **Then** it holds the broker, kind, mapping version, file hash, received time (UTC), status `imported`, the new and duplicate row counts and the warnings, and neither the file name nor any of its contents.
4. **Given** the Nordnet holdings export, which has no date, **When** `import` runs in a terminal, **Then** it asks for the snapshot date with the file's modification date (Europe/Copenhagen) offered as the default. Accepting keeps it; typing a date in ISO form replaces it.
5. **Given** `import --as-of 2026-12-01`, **When** a holdings export without a date is imported, **Then** the snapshot's `as_of` is 2026-12-01 and nothing is asked. `import --yes` accepts the file time without asking.
6. **Given** a holdings export without a date and no terminal to ask in, and neither `--as-of` nor `--yes`, **When** `import` runs, **Then** that file stays in the import folder untouched, nothing is stored for it, the message says how to give the date, the other files are imported, and the command exits non-zero.
7. **Given** an export that has a date for its rows, **When** it is imported, **Then** that date is `as_of` and nothing is asked.
8. **Given** a cancelled purchase and its `ANNULLERET KØB` partner in the transactions sample, **When** they are imported, **Then** both are stored, the partner as a reversal, with their shared `pair_ref` and `cancelled_on`. Pairing them is slice 6.
9. **Given** an `unclassified` row, **When** it is imported, **Then** it is stored with type `unclassified` and its warning is kept on the `ImportFile`.

---

### User Story 2 - Import again without double counting (Priority: P1)

Saving the same export twice, or an export that overlaps the last one, never stores a row twice (FR-005, NFR-022).

**Why this priority**: A duplicated purchase or dividend would corrupt positions, cost basis and every later number.

**Independent Test**: Import synthetic exports again, in overlapping pieces and in different orders, and compare the stored ledgers.

**Acceptance Scenarios**:

1. **Given** a file already imported, **When** a byte-identical copy is imported, **Then** no snapshot or transaction is added, a second `ImportFile` is recorded with status `duplicate` and 0 new rows, the copy moves to `processed/`, and the command exits 0.
2. **Given** a transactions export for January to March already imported, **When** one for February to April is imported, **Then** only the April rows, and any February or March rows not in the first file, are added. The new and duplicate counts on the `ImportFile` add up to the rows in the file.
3. **Given** transactions de-duplicated by `broker_txn_id`, **When** a row's `dedup_key` is already stored for that account, **Then** the row is not added.
4. **Given** a broker that de-duplicates on a fingerprint, and a file with two identical rows, **When** an overlapping file with the same two rows and a third identical one is imported, **Then** the ledger holds three such rows, not five.
5. **Given** any split of one synthetic transaction history into overlapping exports, **When** they are imported in every order (property test), **Then** the ledgers are the same.
6. **Given** a holdings export with a different hash from an earlier one, **When** it is imported, **Then** a new snapshot is created and the earlier snapshot is unchanged. Snapshots are never updated or deleted.
7. **Given** a stored transaction and a later export whose row has the same `dedup_key` but a different value in some field (for example `cancelled_on` set after a cancellation), **When** it is imported, **Then** the stored row is kept unchanged, the row counts as a duplicate, and the `ImportFile` carries a warning with the row number and the names of the fields that differ, never their values.
8. **Given** a crash or lost connection after a file's rows are stored but before the file is moved, **When** `import` runs again, **Then** the file is recognised by its hash as already imported, recorded as `duplicate` and moved. Nothing is stored twice.

---

### User Story 3 - Reject a bad file without harm (Priority: P1)

A file that is too large, unrecognised or malformed is set aside with a report the investor can act on, and nothing already stored changes (FR-004, FR-009, T13).

**Why this priority**: A half-imported file or an overwritten snapshot would give wrong numbers without anyone noticing.

**Independent Test**: Plant one faulty synthetic file at a time beside a good one and check the database, both folders, the error report, logs and spans.

**Acceptance Scenarios**:

1. **Given** a file larger than `brokers.max_file_mb`, **When** `import` runs, **Then** it moves to `failed/` with an error report that gives the size limit, and not a byte of it is read.
2. **Given** a file whose header row matches no enabled mapping, such as a text file or an export of a broker that is not enabled, **When** `import` runs, **Then** it moves to `failed/` with a report saying it matched no enabled mapping, and nothing past its header row is read. The report lists the enabled brokers and kinds it was checked against.
3. **Given** a recognised file with any row error (bad number, bad date, missing required field, wrong field count, header problem or encoding problem from spec 008), **When** `import` runs, **Then** nothing from it is stored, the account's current snapshot and ledger stay exactly as they were, the file moves to `failed/`, and its error report lists every error with its row number, column and reason, and no cell content.
4. **Given** a failed file, **When** its `ImportFile` is read back, **Then** it has status `failed`, the broker, kind and mapping version where known, the file hash where the file was read, the number of errors, and a reason code (`too_large`, `unrecognised`, `invalid_rows`), with no file name and no content.
5. **Given** a file that failed, **When** the same file is put back in the import folder after the cause is fixed (for example a corrected mapping), **Then** it is imported normally; an earlier `failed` record with the same hash does not make it a duplicate.
6. **Given** one bad file and one good file in the import folder, **When** `import` runs, **Then** the good one is imported, the bad one fails, and the command exits non-zero and prints a summary of both.
7. **Given** any import, **When** logs and traces are captured, **Then** they hold only the broker, kind, mapping version, outcome and counts. No file name, path below the import folder, hash, account number, account hash or cell content appears in them.

---

### User Story 4 - One account per broker (Priority: P1)

Every file goes to its broker's one account in `portfolio.accounts`, and the account number is kept only as its keyed hash (open question 1 in the phase file).

**Why this priority**: Rows stored under the wrong account would mix two portfolios, and an account number in clear would break the privacy rules (brd/09).

**Independent Test**: Import synthetic files with and without an account column under different `portfolio.accounts` settings.

**Acceptance Scenarios**:

1. **Given** one account in `portfolio.accounts` with `broker: nordnet`, **When** Nordnet files are imported, **Then** every snapshot and transaction belongs to it. The `Account` stores the account's id, broker, type and the account hash from the first export that has one; never the account number.
2. **Given** a holdings export without an account column, **When** it is imported, **Then** it goes to the broker's account, whether or not an account hash is stored yet.
3. **Given** a stored account hash, **When** an export carries a different one, or more than one distinct one in the same file, **Then** that file stays in the import folder, nothing from it is stored, and the message says the export belongs to another account of the broker, which is not supported yet, or that `AIR_BROKERS__ACCOUNT_HASH_KEY` has changed. It names the broker and account id, never a number or hash. The command exits non-zero after handling the other files.
4. **Given** no account in `portfolio.accounts` for a recognised file's broker, **When** `import` runs, **Then** that file stays in the import folder, nothing from it is stored, and the message names `portfolio.accounts` and the broker.
5. **Given** two accounts in `portfolio.accounts` with the same broker, **When** any command starts, **Then** settings validation fails with a message naming `portfolio.accounts`, like any other settings error, because several accounts per broker are not supported yet (decision-log row 8).
6. **Given** an account's `id` changed in settings after an import, **When** `import` or `status` runs, **Then** the stored account keeps its rows and takes the new id, type and label, because the stored account is found by its broker, not by its id.

---

### User Story 5 - See what was imported (Priority: P2)

`status` shows, for each account and export kind, when it was last imported and what that import added (FR-081, first part of `status`).

**Why this priority**: The investor needs to see whether the portfolio is current before later slices value it, but the import works without it.

**Independent Test**: Run `status` on an empty test database, then after importing the demo portfolio.

**Acceptance Scenarios**:

1. **Given** an empty database and one configured account, **When** `status` runs, **Then** it exits 0 and shows the account with "no imports yet" for each kind its broker's mapping has.
2. **Given** imports for an account, **When** `status` runs, **Then** for each kind it shows the time of the last `imported` file (Europe/Copenhagen), its age in days, and its new and duplicate row counts, and for holdings the current snapshot's `as_of`.
3. **Given** later `duplicate` or `failed` records, **When** `status` runs, **Then** the last import shown is still the last `imported` one, and the number of files that failed since it is shown beside it.
4. **Given** any database contents, **When** `status` runs, **Then** it shows the account id and label from settings, never an account number or hash, and no holding, amount or quantity.
5. **Given** a database that cannot be reached, **When** `status` runs, **Then** it exits non-zero with the same database message as `health`.

---

### User Story 6 - Old exports are deleted (Priority: P2)

Raw exports do not stay on disk longer than `retention.imports_days` (NFR-013).

**Why this priority**: Exports hold the whole portfolio and an account number. They are only needed until they are stored.

**Independent Test**: Plant files with set modification times in `processed/` and `failed/` and run `import` with an empty import folder.

The age of a file in `processed/` or `failed/` counts from when `import` moved it there: the move sets the file's modification time to the move time. A file the investor put there by hand counts from its own modification time. A file moved by the current run, and its error report, are never deleted by that run's retention, even when its modification time could not be set.

**Acceptance Scenarios**:

1. **Given** files in `processed/` and `failed/`, including error reports, older than `retention.imports_days`, **When** `import` runs, even with nothing to import, **Then** they are deleted, and the command prints how many.
2. **Given** files newer than the limit, files in the import folder itself, and subfolders of `processed/` and `failed/`, **When** `import` runs, **Then** none of them is touched.
3. **Given** a file that cannot be deleted, **When** retention runs, **Then** the others are still deleted, and the command warns with the count of files it could not delete, without their names in logs.
4. **Given** deleted exports, **When** the database is read, **Then** their `ImportFile` records, snapshots and transactions are still there.

---

### User Story 7 - A synthetic demo portfolio (Priority: P2)

For the maintainer: synthetic exports that later slices and the Phase 3 and 5 end-to-end tests import as a realistic portfolio.

**Why this priority**: Later slices need one shared, realistic data set, but this slice's own tests can use the spec 008 samples.

**Independent Test**: An integration test imports the demo portfolio and the examplebroker samples into the test database.

**Acceptance Scenarios**:

1. **Given** the demo portfolio in `tests/fixtures/synthetic/demo/`, **When** it is imported into an empty test database with its settings, **Then** every file is imported with no errors, and its README lists the accounts, instruments, currencies and periods it holds.
2. **Given** the demo portfolio, **Then** it holds two accounts: one Nordnet account, with holdings and transactions exports in the Nordnet format, and one examplebroker account, with holdings and transactions exports in the examplebroker format. Together they have stocks and ETFs traded in DKK, USD and EUR, deposits, dividends with tax withheld, a sale, a cancelled purchase and its partner, and two transactions exports whose periods overlap.
3. **Given** the examplebroker samples from spec 008 and an examplebroker account in the test settings, **When** they are imported, **Then** they are stored with no code change, de-duplicated on the fingerprint.
4. **Given** the demo exports, **When** the T5 check from spec 008 runs, **Then** it passes, because they are under `tests/fixtures/synthetic/`.

### Edge Cases

- **Empty import folder**: `import` stores nothing, runs retention, prints that there was nothing to import and exits 0.
- **Missing folders**: a missing `processed/` or `failed/` folder is created. A missing import folder is created too, and the message says where to save exports.
- **Name clash on move**: if `processed/` or `failed/` already has a file with that name, the moved file gets a numbered suffix before its extension; nothing is overwritten.
- **Header-only holdings export**: gives an empty snapshot, which becomes current, and a warning. It means the account holds nothing.
- **Older holdings export imported later**: it is stored as a snapshot but does not become current, because its `as_of` is earlier. The command says so.
- **A date in the future**: an `--as-of` or typed date after today is refused and asked again (or the command stops when not in a terminal).
- **Changed row under a fingerprint**: when a broker without a transaction id changes a row's fingerprint field between exports, the new version is a new row. The mapping's fingerprint fields decide this, and slice 6's reconciliation shows any difference.
- **Hash key missing**: `import` stops before touching any file when an enabled mapping hashes a column and `AIR_BROKERS__ACCOUNT_HASH_KEY` is not set, naming the variable (spec 008). Files stay in the import folder.
- **Two imports at once**: a second `import` while one is running stops at once with a message, and touches no file.
- **A file that changes while it is read** (still being saved): its hash is taken from the bytes that were parsed, so a later complete copy has another hash and is imported again normally. The incomplete one fails or imports as what it was.
- **Database down**: `import` stops before touching any file, with the `health` database message.
- **Move fails after storing**: the file stays in the import folder and the next run records it as `duplicate` (User Story 2, scenario 8).

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-001, FR-002): The domain MUST have `Account`, `ImportFile`, `PortfolioSnapshot` with its holding rows, and `Transaction`, with the fields in `docs/architecture/domain-model.md` plus the canonical fields of spec 008 (currencies, reversal, `pair_ref`, `fx_direction`, `brokerage`, `booking_date`, `text`, instrument hints). A database migration MUST add their tables, and repositories MUST read and write them.
- **REQ-002** (FR-009): `import` MUST read every file directly in `brokers.import_folder` and recognise its broker and kind from the header signature of exactly one enabled mapping, reading nothing past the header row to do so.
- **REQ-003** (FR-009, T13): A file larger than `brokers.max_file_mb` MUST move to `failed/` unread. A file that matches no enabled mapping MUST move to `failed/` without reading past its header row. Both get an error report.
- **REQ-004** (FR-001): A holdings export MUST create a new, immutable `PortfolioSnapshot` for the broker's account, with `as_of` from the export, or else the file's modification date confirmed or replaced by the user (User Story 1, scenarios 4 to 6).
- **REQ-005** (FR-002): Transactions MUST be appended only. A row whose `dedup_key` is already stored for the account MUST NOT be added, and a stored transaction MUST NEVER be changed or deleted. A reversal MUST be stored as its own row marked as a reversal.
- **REQ-006** (FR-005, NFR-022): A file whose hash matches an earlier `imported` file MUST store nothing and be recorded as `duplicate`. Overlapping exports MUST add only rows not already stored, and any import order of the same exports MUST give the same ledger.
- **REQ-007** (FR-004, T13): A recognised file with any error MUST store nothing and move to `failed/` with an error report listing every error by row number, column and reason. The current snapshot and the ledger MUST stay unchanged.
- **REQ-008** (FR-004): Each file MUST be stored in one database transaction, including its `ImportFile`, before it is moved. A run that stops at any point MUST leave each file either fully stored or not stored at all.
- **REQ-009** (FR-009): An imported or duplicate file MUST move to `brokers.processed_folder`, and a failed file to `brokers.failed_folder`, without overwriting an existing file. A file held back for a setup problem (no account, another account, no snapshot date) MUST stay in the import folder.
- **REQ-010** (FR-001, FR-002, brd/09): Only the file hash MUST be stored, never the file name or contents. The account number MUST be stored only as its keyed hash. Logs and traces MUST hold only the broker, kind, mapping version, outcome and counts.
- **REQ-011** (FR-001, FR-002): Each file MUST go to its broker's one account in `portfolio.accounts`. An export carrying an account hash other than the stored one MUST be held back with the message in User Story 4. Settings with two accounts for one broker MUST fail validation.
- **REQ-012** (FR-001, FR-002): Every `ImportFile` MUST record the broker, kind and mapping version where known, the file hash where the file was read, the received time in UTC, its status (`imported`, `duplicate`, `failed`), a reason code when failed, its new and duplicate row counts, and its warnings (kind, row number, reason).
- **REQ-013** (NFR-013): `import` MUST delete files in `processed/` and `failed/` older than `retention.imports_days`, as defined in User Story 6, and nothing else.
- **REQ-014** (FR-081): `status` MUST show, per configured account and export kind, the last imported file's time and age, its new and duplicate row counts, the current snapshot's `as_of`, and the failures since, and MUST work on an empty database.
- **REQ-015** (FR-081): `import` MUST print a per-file summary (broker, kind, outcome, counts, and the error report's location for a failed file) and exit 0 only when every file was imported or was a duplicate.
- **REQ-016** (NFR-055): Repositories and the import MUST have integration tests against a real PostgreSQL. The de-duplication and order-independence MUST have a property test.
- **REQ-017** (supporting): A synthetic demo portfolio MUST exist under `tests/fixtures/synthetic/demo/` as in User Story 7, with a README, and an integration test MUST import it and the examplebroker samples.
- **REQ-018** (supporting): brd/07 (including `--as-of` and `--yes`), brd/08 (the one-account rule), the domain model (new fields), the threat model (T13, error reports) and the README (how to import) MUST be updated to match this spec.

### Key Entities

- **Account**: id (from `portfolio.accounts`), broker, type, the keyed account hash once seen. The id, type and label come from settings.
- **ImportFile**: one per file handled: broker, kind, mapping version, file hash, received time, status, reason code, row counts, warnings. No file name, no contents.
- **PortfolioSnapshot**: account, `as_of`, where `as_of` came from (export, file time, user), its `ImportFile`, and its holding rows (canonical holding fields with currencies and instrument hints). Never changed.
- **Transaction**: account, `ImportFile`, `dedup_key` unique per account, every canonical transaction field with its currency, the reversal mark and `pair_ref`, and no instrument id yet. Never changed or deleted.

## Non-goals *(mandatory)*

- Instrument resolution, instrument ids and MIC codes (slice 3). Instrument hints are stored as the broker gave them.
- Positions, lots, cost basis, cash, pairing cancellations and reconciliation (slice 6).
- Prices, FX and fetching market data after import (slice 4).
- The update step that checks the import folder when `run`, `allocate` or `sell-check` starts, and its period tracking (FR-085, Phase 4).
- Several accounts per broker (decision-log row 8), and a re-key step for `AIR_BROKERS__ACCOUNT_HASH_KEY`.
- The stale-portfolio warning (FR-066, Phase 5); `status` shows the age only.
- `status` sections for instruments, prices, history, reconciliation and policy (slices 3 to 8), and runs (later phases).
- A file watcher (ADR-0018), code adapters for other formats, and demo mode (FR-082, Phase 5).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The database now holds holdings, transactions and amounts. It is local (ADR-0003) and holds no account number, only its keyed hash, and no file name. Raw exports stay in the git-ignored import folder and are deleted after `retention.imports_days`. Error reports, logs and traces hold no cell content. Fixtures and the demo portfolio are synthetic, and the T5 check guards the rest.
- **Sent to models**: None, no model is called.
- **Provenance**: Each snapshot and transaction points to its `ImportFile`, which holds the broker, kind, mapping version, file hash and received time. Each snapshot records where its `as_of` came from.
- **Settings**: Uses `brokers.enabled`, `import_folder`, `processed_folder`, `failed_folder`, `max_file_mb`, `account_hash_key`, `portfolio.accounts` and `retention.imports_days`. Adds a validation rule: at most one account per broker. No new setting.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The synthetic Nordnet samples, the examplebroker samples and the demo portfolio import with 0 differences between stored rows and the parser's canonical rows in any field.
- **SC-002**: Importing every file a second time adds 0 snapshots and 0 transactions, and records each as `duplicate`.
- **SC-003**: Every import order of a set of overlapping synthetic exports gives the same ledger, in a property test.
- **SC-004**: Each planted bad file (too large, unrecognised, each row fault) stores 0 rows, changes 0 stored rows, moves to `failed/` with a report naming every error's row and column, and the report holds 0 planted cell values.
- **SC-005**: A planted account number, file name and every planted cell value appear 0 times in the database (outside the stored canonical fields), in error reports, log records and spans.
- **SC-006**: Retention deletes 100% of files older than the limit in `processed/` and `failed/`, and 0 other files.
- **SC-007**: `status` exits 0 on an empty database and, after importing the demo portfolio, shows each account and kind with its last import, age and counts.
- **SC-008**: Stopping the import at any point between files and re-running it leaves 0 partly stored files and 0 duplicated rows.

## Assumptions

- **The snapshot date is a date, not a time.** Holdings exports describe a day. The file's modification time is turned into a date in Europe/Copenhagen (`markets.timezone`), and the snapshot also keeps the UTC time it was imported.
- **Confirming the file time.** In a terminal `import` asks; `--as-of` and `--yes` serve scripts and tests. Without a terminal and without either, the file waits in the import folder, so no date is ever guessed.
- **Duplicates by hash only against imported files.** A failed file can be fixed and tried again, so its hash does not block a later import.
- **Changed rows keep the first version.** The ledger is append-only, so a later export that changes a stored row only adds a warning. For Nordnet the cancellation is still complete, because the `ANNULLERET KØB` row carries it, and slice 6 pairs on `pair_ref`. The order-independence property holds for exports that agree on the rows they share, as exports of one history do.
- **Setup problems hold a file back, file problems fail it.** A missing account, another account or a missing snapshot date are fixed in settings or by the user, so the file waits in the import folder. A file that is too large, unrecognised or malformed moves to `failed/`.
- **One account per broker is checked in settings too**, so the investor learns about it before importing. The rule is removed when several accounts per broker are built.
- **The account hash is stored on the first export that has one.** Nordnet's holdings export has none, so the account may exist for a while without a hash.
- **Error reports live beside the failed file** and are deleted with it by retention, so no file name reaches the database.
- **The demo's two accounts are at two brokers.** The phase file asked for two Nordnet accounts, but that conflicts with open question 1 and Nordnet's holdings export has no account column. The demo has one Nordnet account and one examplebroker account instead, which keeps one account per broker and also tests a second broker. examplebroker is a test-only broker, so the demo's settings enable it only in tests, never in a real installation. Decided by the maintainer on 2026-12-09.
- **Retention runs in `import` only**, because no other command touches the import folder in this slice.
