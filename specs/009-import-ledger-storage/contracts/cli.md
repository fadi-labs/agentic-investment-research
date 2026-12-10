# Contract: `import` and `status` commands

Both commands load and validate the settings and mappings first (spec 008), then prepare the database like `health`. A settings error or a `DatabaseError` prints its fixed text and exits 1 before any file is touched. Terminal output may name files in the import folder; logs and traces never do (R13).

## `import`

```text
agentic-investment-research import [--as-of YYYY-MM-DD | --yes]
```

| Option | Meaning |
| --- | --- |
| `--as-of DATE` | Snapshot date for every holdings export without a date in this run. ISO form; not after today in `markets.timezone` |
| `--yes` | Accept each such file's modification date without asking |

Both together, or a bad or future date, is a usage error (exit 2, argparse) before anything runs.

### Stops before touching any file (exit 1)

| Cause | Message |
| --- | --- |
| Another `import` holds the lock | `Another import is running.` |
| An enabled mapping hashes a column and the key is not set | names `AIR_BROKERS__ACCOUNT_HASH_KEY` (spec 008 text) |

### Output

One line per file, in name order, then a summary:

```text
holdings.csv: nordnet holdings, imported, 14 new
transactions.csv: nordnet transactions, imported, 120 new, 37 duplicate, 1 warning
copy.csv: nordnet transactions, duplicate file
notes.txt: failed, matched no enabled mapping; report data/imports/failed/notes.txt.error.txt
big.csv: failed, larger than 20 MB; report data/imports/failed/big.csv.error.txt
bad.csv: nordnet transactions, failed, 3 errors; report data/imports/failed/bad.csv.error.txt
other.csv: nordnet holdings, held back: no account for nordnet in portfolio.accounts
old.csv: nordnet holdings, imported, 9 new; not the current snapshot, a later one exists
Imported 3, duplicate 1, failed 3, held back 1. Deleted 2 old files.
```

- Held-back reasons: `no account for <broker> in portfolio.accounts`; `the export belongs to another <broker> account (account <id>), which is not supported yet, or AIR_BROKERS__ACCOUNT_HASH_KEY has changed`; `no snapshot date: run in a terminal, or give --as-of or --yes`; `could not be read (open in another program?)`, when the file system refuses to give the file's size, bytes or time. A held-back file has no `ImportFile`.
- An unexpected error fails only its file: `<name>: <broker> <kind>, failed, internal error; report <place>`, with the broker and kind when known. Its text is never shown or logged.
- A failed file that moved but whose report could not be written ends with `; moved to failed, but its error report could not be written`; one that could not be moved ends with `; could not be moved; the next import records it again`.
- Warnings are listed under their file as `  <kind>, row <n>: <reason>`. A warning about the whole file, with no row (an empty holdings snapshot), is listed as `  <kind>: <reason>`.
- An empty import folder prints `Nothing to import in <folder>.` and the retention line.
- Retention failures add `Could not delete <n> old files.`

### Exit codes

| Code | When |
| --- | --- |
| 0 | Every file was imported or a duplicate, or there was nothing to import. Warnings and retention failures do not change it |
| 1 | Any file failed or was held back, or the command stopped |
| 2 | Usage error |
| 130 | Ctrl+C. Files already stored stay stored; the current one is stored whole or not at all |

### Prompt

Only for a holdings export without a date, in a terminal, without `--as-of` or `--yes`:

```text
Snapshot date for holdings.csv [2026-12-08]:
```

Enter keeps the default (`file_time`); an ISO date replaces it (`user`). Anything else, or a future date, prints `Give a date as YYYY-MM-DD, not after today.` and asks again. End of input holds the file back.

## `status`

```text
agentic-investment-research status
```

```text
Imports
  nordnet (Nordnet depot, regular)
    holdings      last 2026-12-08 21:14, 1 day ago, 14 new, 0 duplicate, snapshot as of 2026-12-08
    transactions  last 2026-12-08 21:14, 1 day ago, 120 new, 37 duplicate, 1 failed since
  examplebroker (Example account, pension)
    holdings      no imports yet
    transactions  no imports yet
  2 files failed before their broker was known since the last import.
```

- One block per account in `portfolio.accounts` whose broker is enabled: `<id> (<label>, <type>)`; one line per kind the mapping has.
- The last line counts the failed files of no known broker received since the last import of any kind: too large, unrecognised, or an internal error before the file was recognised. It is left out when there are none.
- Times in `markets.timezone`, to the minute. Age in whole days from the clock's local date.
- No account number, account hash, amount, quantity or holding is printed.
- With no accounts configured: `No accounts in portfolio.accounts.` Exit 0.
- Later slices add sections below `Imports`.

Exit 0 when the database could be read, else 1 with the `health` database text.
