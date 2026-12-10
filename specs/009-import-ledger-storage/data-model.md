# Data model: Import command and ledger storage

Domain entities in `domain/portfolio.py`, and the tables of migration `0002` that store them. Canonical rows (`HoldingRow`, `TransactionRow`, `Amount`) are from spec 008 and stay in `domain/broker_export.py`.

## Domain

| Entity | Fields | Rules |
| --- | --- | --- |
| `ImportStatus` | `imported`, `duplicate`, `failed` | |
| `FailureReason` | `too_large`, `unrecognised`, `invalid_rows`, `internal_error` | Only with `failed`. `internal_error`: an unexpected error while handling the file, which fails only that file |
| `AsOfSource` | `export`, `file_time`, `user` | |
| `Account` | `id` (settings id), `broker`, `type` (settings), `account_ref: str \| None` (keyed hash) | Built from `portfolio.accounts` and the stored row for the broker. One per broker |
| `ImportFile` | `id`, `broker?`, `kind?`, `mapping_version?`, `file_hash?`, `received_at` (UTC), `status`, `reason?`, `rows_new`, `rows_duplicate`, `error_count`, `warnings: tuple[RowWarning, ...]` | `reason` set exactly when `failed`. `file_hash` absent only for `too_large` and `unrecognised`. `broker`, `kind`, `mapping_version` absent only for `too_large` and `unrecognised`. An `internal_error` keeps what was known when it came: `broker`, `kind` and `mapping_version` together once the file was recognised, and `file_hash` once it was read. Counts are 0 for `failed` and `duplicate` files. A warning about the whole file, such as an empty holdings export, has no row (`RowWarning.row` is `None`) |
| `PortfolioSnapshot` | `id`, `account_broker`, `as_of: date`, `as_of_source`, `import_file_id`, `imported_at` (UTC), `holdings: tuple[HoldingRow, ...]` | Immutable. May be empty |
| `Transaction` | `account_broker`, `import_file_id`, `row: TransactionRow` | Immutable. `row.dedup_key` unique per account |

### Pure functions

| Function | Returns | Tested cases |
| --- | --- | --- |
| `snapshot_as_of(rows)` | the one date, `None` when no row has one, or a `RowError` on the first row whose `as_of` differs | all equal, none, mixed, some empty |
| `check_account(stored_ref, refs_in_file)` | `ok`, `set(ref)` or `other_account` | no refs, first ref, same ref, different ref, two refs in one file |
| `changed_fields(stored, new)` | sorted canonical field names that differ, ignoring `row_number` | identical, one field, amount currency only, `cancelled_on` set later |
| `repeated_ids(rows)` | a `RowError` per row whose `broker_txn_id` dedup key repeats in the file | none, one repeat |
| `current_snapshot(snapshots)` | latest `as_of`, then latest `imported_at` | tie on date, older export imported later |
| `is_expired(modified, now, days)` | whether a file is older than the retention limit | just under, exactly, just over |

## Tables (migration `0002_import_ledger`)

Every number column is `numeric` without precision or scale, every currency `char(3)`, every time `timestamptz` (R10).

### `accounts`

| Column | Type | Rule |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `broker` | text | unique, not null |
| `account_ref` | text | null until first seen; set once (trigger) |
| `created_at` | timestamptz | not null |

### `import_files`

| Column | Type | Rule |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `account_id` | bigint | references `accounts`, null when the broker is unknown |
| `broker`, `kind` | text | null for `too_large` and `unrecognised`, and for `internal_error` before recognition; set together with `mapping_version`; `kind` in (`holdings`, `transactions`) |
| `mapping_version` | integer | as `broker` |
| `file_hash` | char(64) | lower-case hex SHA-256; null for `too_large` and `unrecognised`, and for `internal_error` before the file was read; set only with `broker` |
| `received_at` | timestamptz | not null |
| `status` | text | in (`imported`, `duplicate`, `failed`) |
| `reason` | text | in (`too_large`, `unrecognised`, `invalid_rows`, `internal_error`); not null exactly when `failed` |
| `rows_new`, `rows_duplicate`, `error_count` | integer | not null, 0 or more |
| `warnings` | jsonb | list of `{"row": int or null, "reason": text}`; `row` is null for a warning about the whole file |

Unique index on `file_hash` where `status = 'imported'` (a file is imported once). No file name column.

### `portfolio_snapshots`

| Column | Type | Rule |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `account_id` | bigint | references `accounts`, not null |
| `import_file_id` | bigint | references `import_files`, unique, not null |
| `as_of` | date | not null |
| `as_of_source` | text | in (`export`, `file_time`, `user`) |
| `imported_at` | timestamptz | not null |

Index on `(account_id, as_of, imported_at)` for the current snapshot.

### `snapshot_holdings`

| Column | Type | Rule |
| --- | --- | --- |
| `snapshot_id` | bigint | references `portfolio_snapshots`, not null |
| `row_number` | integer | not null; primary key with `snapshot_id` |
| `name` | text | not null |
| `isin`, `ticker`, `exchange` | text | instrument hints as given |
| `currency` | char(3) | not null |
| `quantity` | numeric | not null |
| `avg_cost`, `avg_cost_currency` | numeric, char(3) | not null |
| `last_price`, `last_price_currency` | numeric, char(3) | both null or both set |

`account_ref` and `as_of` of a holding row are not repeated per row: they are on the account and the snapshot.

### `transactions`

| Column | Type | Rule |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `account_id` | bigint | references `accounts`, not null |
| `import_file_id` | bigint | references `import_files`, not null |
| `row_number` | integer | the row in its file; provenance only, not compared |
| `dedup_key` | text | not null; unique with `account_id` |
| `broker_txn_id` | text | |
| `trade_date` | date | not null |
| `settle_date`, `booking_date`, `cancelled_on` | date | |
| `type` | text | one of the 13 canonical types |
| `reversal` | boolean | not null |
| `isin`, `ticker`, `name` | text | instrument hints as given |
| `quantity` | numeric | |
| `amount`, `amount_currency` | numeric, char(3) | not null |
| `price`, `fees`, `brokerage`, `cost_basis`, `realised_result` | numeric | each with its `<field>_currency` char(3); both null or both set |
| `fx_rate` | numeric | |
| `fx_direction` | text | in (`amount_per_price`, `price_per_amount`); set exactly when `fx_rate` is |
| `pair_ref` | text[] | |
| `text` | text | kept locally, never logged or sent to a model |

No instrument id yet (slice 3 adds it in its own migration).

### Immutability

A trigger function `refuse_change()` raises on `UPDATE` or `DELETE` of `import_files`, `portfolio_snapshots`, `snapshot_holdings` and `transactions`. On `accounts`, an update is allowed only when it sets `account_ref` from null (R9).

## State of a file

```mermaid
stateDiagram-v2
  [*] --> InFolder
  InFolder --> Failed: too large / unrecognised / row errors
  InFolder --> Held: no account / other account / no snapshot date
  InFolder --> Processed: imported / duplicate
  Held --> InFolder: next run
  Failed --> [*]: retention
  Processed --> [*]: retention
```

`Failed` and `Processed` each record one `ImportFile`. `Held` records nothing.
