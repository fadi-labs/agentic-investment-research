# Contract: error report

Written beside a file moved to `failed/`, named `<moved file name>.error.txt`, UTF-8 with `\n` line ends. It holds no cell content, because every line comes from fixed text, the mapping's identity, or `RowError.__str__` (spec 008), which never includes a cell.

```text
Import failed: <reason text>
Broker: <broker>            (only when recognised)
Kind: <kind>                (only when recognised)
Mapping version: <n>        (only when recognised)
Errors: <count>             (only for invalid_rows)
<one RowError per line>     (only for invalid_rows)
```

| Reason | Reason text | Extra lines |
| --- | --- | --- |
| `too_large` | `larger than <max_file_mb> MB (brokers.max_file_mb); not read` | none |
| `unrecognised` | `matched no enabled mapping. Checked: <broker> <kind>, ...` | none |
| `invalid_rows` | `<n> errors; nothing was stored` | the errors |
| `internal_error` | `internal error; nothing was stored` | none. The error's own text is never written, because it may quote the file |

Example:

```text
Import failed: 2 errors; nothing was stored
Broker: nordnet
Kind: transactions
Mapping version: 1
Errors: 2
transactions, row 7, Beløb: not a number in the mapping's style
transactions, row 12, Id: repeated transaction id
```

Tests check, for every planted fault sample, that no planted cell value appears in the report.
