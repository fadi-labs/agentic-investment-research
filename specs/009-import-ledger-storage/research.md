# Research: Import command and ledger storage

Decisions behind [plan.md](plan.md). Each has the decision, the reason and what else was weighed. No item was left open.

## R1. Where the parts live

- **Decision**: entities and the rules that need no I/O go in `domain/portfolio.py`: `Account`, `ImportFile`, `ImportStatus`, `FailureReason`, `AsOfSource`, `PortfolioSnapshot`, `Transaction`, and pure functions for the snapshot date, the account check and the fields that differ between a stored and a new transaction. The `import` and `status` use cases and their ports go in `application/importing.py` and `application/status.py`. The adapters go in `infrastructure`: the folder (`infrastructure/brokers/import_folder.py`), header detection (`infrastructure/brokers/mapping_importer/detect.py`), and the repositories (`infrastructure/database/ledger.py`, with tables in `infrastructure/database/tables.py`). Only `interfaces/composition.py` creates them.
- **Rationale**: follows `docs/architecture/context.md` and the import-linter contracts. The domain rules can then be tested without a database or files, test-first.
- **Alternatives**: the use case in `infrastructure`, beside the parser. Rejected: `application` is where use cases live, and `status` and the Phase 4 update step need the same use case.

## R2. Ports

- **Decision**: three ports in `application/importing.py`, as `Protocol`s:
  - `ImportFolder`: list the candidate files, file size, read the header prefix, read all bytes, modification time, move to processed or failed (setting the modification time), write an error report, and delete old files.
  - `ExportReader`: `detect(prefix) -> (broker, kind) | None` over the enabled mappings, and `parse(broker, kind, data) -> ParseResult`.
  - `LedgerStore`: `exclusive()` (a context that holds the one-import lock), `unit_of_work()` (one database transaction), and in it: `account(broker)`, `create_account(broker)`, `set_account_ref(account, ref)`, `imported_hash_exists(hash)`, `add_import_file(...)`, `add_snapshot(...)`, `stored_transactions(account, keys)`, `add_transactions(...)`. `status` reads through a fourth port, `StatusReader`, from the same adapter.
- **Rationale**: each port is the smallest set the use case needs. Tests of the use case use in-memory fakes; the PostgreSQL adapter has its own integration tests (NFR-055).
- **Alternatives**: one generic repository per table. More code with no caller that needs it (principle IX).

## R3. Recognising a file

- **Decision**: `detect` reads at most the first 64 KiB of a file (`# not a setting: enough for any header row`). For each enabled mapping and kind it decodes that prefix with the kind's encoding rule (reusing `decoding.py`, without failing on a cut-off last character), takes the line at `header_row`, splits it with the kind's separator and quoting, trims names, and checks the signature. Exactly one match recognises the file. A header row past the prefix, or no match, is `unrecognised`. Mapping validation (spec 008) already forbids one signature being part of another, so two matches cannot happen; if they did, the file is `unrecognised` too.
- **Rationale**: T13 asks that nothing past the header row is read. The parser reads the whole file only after this step. A limit in bytes, not lines, bounds the read for a file with no line breaks.
- **Alternatives**: reuse `scripts/check_broker_signatures.py`. It is a script outside the package and searches every line; the import needs the header row only.

## R4. Order of steps for one file

1. Size above `brokers.max_file_mb` → `failed`, `too_large`, nothing read.
2. Read the header prefix and detect → `failed`, `unrecognised` if no match.
3. Find the broker's account in `portfolio.accounts`; none → held back (`no_account`).
4. Read the whole file, hash the bytes read (SHA-256).
5. If an `imported` `ImportFile` has that hash → record `duplicate`, move to processed.
6. Parse. Errors → `failed`, `invalid_rows`, error report.
7. Account check on the rows' `account_ref` values (R7) → held back if another account.
8. Holdings without a date: ask for the date (R8) → held back if no answer is possible.
9. Store in one database transaction (R5), then move to processed.

- **Rationale**: the cheap checks first, and nothing is read before it must be. Setup problems are found before anything is stored. A held-back file creates no `ImportFile`, because nothing was decided about the file itself and it will be tried again; the command's summary and exit code report it.
- **Alternative**: record held-back files as `failed`. Rejected: `status` would count them as failures, and the domain model has no `held` status.

## R5. Storing a file all or nothing

- **Decision**: steps 5 and 9 run inside one database transaction that also inserts the `ImportFile`. The file is moved only after the commit. A crash after the commit leaves the file in the import folder; the next run finds its hash and records a `duplicate` (spec, User Story 2.8).
- **Rationale**: REQ-008. A file move cannot be part of a database transaction, so the order makes the database the source of truth and the move safe to repeat.

## R6. De-duplication and changed rows

- **Decision**: `transactions` has a unique constraint on `(account_id, dedup_key)`. In the file's transaction, the adapter loads the stored rows whose keys appear in the file, the domain function `changed_fields(stored, new)` names the canonical fields that differ, and only the new keys are inserted. A changed row is a duplicate with a warning `changed row: <field names>`. The unique constraint is a second guard against a bug.
- **Duplicate keys inside one file**: for `broker_txn_id`, two rows with the same id in one file are an `invalid_rows` error ("repeated transaction id"), with the second row's number. For fingerprints, the occurrence number (spec 008) already keeps them apart. A repeat of an id first seen in a row with an error is not reported (see the known limitation in R12).
- **Rationale**: FR-002 and FR-005 with an append-only ledger. Comparing on canonical fields is what "the same ledger" means in the spec.
- **Alternatives**: `INSERT ... ON CONFLICT DO NOTHING` alone. It cannot tell a changed row from an identical one, which the spec requires.

## R7. The account check

- **Decision**: the `accounts` table has one row per broker (`broker` unique) and a nullable `account_ref`. The settings id, type and label are not stored; they are read from `portfolio.accounts` by broker each time, so a renamed id takes effect at once (User Story 4.6). The domain function `check_account(stored_ref, refs_in_file)` returns `ok`, `set` (store the first ref seen) or `other_account` (more than one distinct ref in the file, or one that differs from the stored one).
- **Settings rule**: `PortfolioSettings` gets a validator "must not repeat a broker" on `accounts`, beside the existing one for ids. It is within one area, so it needs no cross-area check.
- **Rationale**: open question 1 and decision-log row 8. Storing nothing from settings keeps one source of truth.
- **Alternatives**: key accounts by settings id. A renamed id would then look like a new account, and its rows would split.

## R8. The snapshot date

- **Decision**: the domain function `snapshot_as_of(rows)` returns the one `as_of` of the rows, or `None` when no row has one. Rows with different dates, or with a date on some rows only, are an `invalid_rows` error on the first differing row, column `as_of`. When it is `None`, the use case asks the interfaces through a callback `confirm_as_of(file_date) -> date | None`:
  - `--as-of DATE` answers with that date; `--yes` with `file_date`.
  - Otherwise, in a terminal (`sys.stdin.isatty()`), the CLI prompts `Snapshot date for <file name> [YYYY-MM-DD]:`, where Enter keeps the default. A date that is not ISO or is after today (Europe/Copenhagen, from the clock and `markets.timezone`) is refused and asked again.
  - Without a terminal it answers `None`, and the file is held back.
  - `file_date` is the file's modification time converted to a date in `markets.timezone`.
- `AsOfSource` records `export`, `file_time` (accepted with Enter or `--yes`) or `user` (typed, or `--as-of`).
- **Rationale**: REQ-004 and the spec's assumption that no date is guessed. The callback keeps terminal I/O in `interfaces`.
- **Edge**: `--as-of` and `--yes` apply to every holdings file without a date in that run. Both together is a usage error.

## R9. Immutability in the database

- **Decision**: the migration adds a trigger on `portfolio_snapshots`, `snapshot_holdings`, `transactions` and `import_files` that raises on `UPDATE` and `DELETE`. Only `accounts.account_ref` may change, once, from null.
- **Rationale**: REQ-004 and REQ-005 say never changed or deleted. The trigger turns a future bug into an error rather than a silent change, and costs one function. Tests use a new database each, so they need no delete.
- **Alternatives**: rely on the repository having no update method. Kept as well, but it does not stop a later migration or script.

## R10. Exact numbers and currencies in PostgreSQL

- **Decision**: every number column is `numeric` with no precision or scale, every currency `char(3)`, every date `date`, every time `timestamptz`. `pair_ref` is `text[]`. Warnings on `import_files` are `jsonb`, a list of `{"row": n, "reason": "..."}` from `RowWarning` (which already holds no cell content).
- **Rationale**: unconstrained `numeric` keeps the value and the scale written (`1.50` stays `1.50`), so a `Decimal` makes the round trip exactly, which REQ-001 and SC-001 test.

## R11. One import at a time

- **Decision**: `LedgerStore.exclusive()` takes a PostgreSQL session advisory lock with `pg_try_advisory_lock` on a fixed key (`# not a setting`), different from the migration lock. If it is taken, `import` stops before touching any file, with "Another import is running."
- **Rationale**: the Edge Case "two imports at once". The pattern already exists in `startup.py`.

## R12. Moving files, error reports and retention

- **Decision**: moves use `os.replace` when the target folder is on the same drive, else copy and delete. A name clash adds ` (1)`, ` (2)` and so on before the extension. After the move, `os.utime` sets the modification time to the clock's now, which starts the retention age (User Story 6). The error report is written beside the moved file as `<moved name>.error.txt`, UTF-8, from `RowError.__str__`, with the broker, kind and mapping version where known. Missing folders are created.
- **Retention** runs at the end of every `import`, also with nothing to import. It looks only at files directly in `processed/` and `failed/`, deletes those whose modification time is older than `retention.imports_days` days before the clock's now, and counts what it could not delete. It never deletes a file moved in the same run, or that file's error report, whatever its modification time: if `os.utime` fails after a move, the file keeps its old time and would otherwise be deleted before the investor sees it. Such a file is deleted by a later run once its own time is past the limit.
- **Rationale**: NFR-013. Using the modification time needs no database record per file, and an error report ages with its file.
- **Known limitation (accepted by the maintainer)**: the repeated-id check runs only on rows the parser read without error. When the first copy of a broker id is in a row with an error, a later repeat of that id is not reported until the first row is fixed. The file still fails and nothing is stored.
- **Hidden files** (name starting with `.`) in the import folder are skipped, so `.gitkeep` and editor files stay.

## R13. Logs and traces

- **Decision**: no new log field. New events in `log_fields.Event`: `import_file_imported`, `import_file_duplicate`, `import_file_failed`, `import_file_held`, `import_retention_finished`, `import_retention_failed` and `import_file_time_not_set` (the modification time could not be set after a move; the move still counts). Each is logged with the fields that exist today. No new span attribute.
- **Rationale**: the log fields are a fixed table (brd/08) and every new field would need a fixed list of accepted values. The spec allows broker, kind, mapping version, outcome and counts at most; logging fewer is within it, and the terminal summary shows the rest.
- **Alternatives**: add `broker` and `export_kind` fields. Broker names come from mapping files, a list that is not fixed in code, so they could not be checked against one.

## R14. `status`

- **Decision**: `status` prepares the database like `health` and prints a table: for each account in `portfolio.accounts` whose broker is enabled, and each kind its mapping has: the last `imported` file's received time (Europe/Copenhagen, minutes), its age in whole days, its new and duplicate counts, the current snapshot's `as_of` for holdings, and the number of `failed` files of that broker and kind received after it. A last line gives the number of failed files with no broker since the last import of any kind: `unrecognised`, `too_large`, and `internal_error` before recognition (spec review decision), so that no failure is hidden. With no imports: "no imports yet".
- **Rationale**: User Story 5. These numbers are counts and dates, never amounts.

## R15. Property test

- **Decision**: add Hypothesis to the dev dependency group, pinned to an exact version in `pyproject.toml` and `uv.lock` like the other tools. The test generates a synthetic transaction history (both de-duplication styles), splits it into overlapping exports, imports them in a generated order into the in-memory fake store, and compares with importing the whole history once. A smaller integration test runs every order of three overlapping Nordnet files against PostgreSQL.
- **Rationale**: the phase asks for a property test, and slices 6 and 7 need Hypothesis too. A dev-only test library is not a runtime dependency and needs no ADR (ADR-0016 covers the runtime stack).
- **Alternatives**: `itertools.permutations` over fixed files only. It does not search for the cases a property test finds, such as identical fingerprint rows split across files.

## R16. The demo portfolio

- **Decision**: `tests/fixtures/synthetic/demo/` holds `nordnet/holdings.csv`, `nordnet/transactions-2026-h1.csv` and `nordnet/transactions-2026-q2-q3.csv` (overlapping by one quarter), `examplebroker/holdings.csv` and `examplebroker/transactions.csv`, and a `README.md` that lists the accounts, the `portfolio.accounts` entries a test uses, the instruments, currencies and periods. The data is consistent: the holdings equal what the transactions add up to, so slice 6 can plant a difference later. The test settings enable `examplebroker` by giving the loaded settings its mapping from the fixtures, never through `config/`.
- **Rationale**: User Story 7 and Q1 (option A). The T5 check accepts the files, because they are under `tests/fixtures/synthetic/`.

## R17. No ADR needed

ADR-0003 (PostgreSQL, SQLAlchemy, Alembic) and ADR-0011 are followed as written. The second-account rule follows open question 1 and decision-log row 8. Nothing here is costly to reverse: the tables are new and hold only imported data, which can be imported again.
